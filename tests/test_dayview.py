"""Tagesbild der Übersicht (app/dayview.py): GET /api/overview/day.

Echte Werte in 5-Minuten-Abschnitten, Lücken bleiben None, Zählerrücksprünge ergeben keine Anfragen, Wochenmuster nach
Ortszeit, Zwischenspeicher, Leserecht und keine privaten Angaben in der Antwort.
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import apiv1  # noqa: E402
import dayview  # noqa: E402
import history  # noqa: E402
import store  # noqa: E402

NOW = 1_783_000_200   # Beginn eines 5-Minuten-Abschnitts plus 0 s


def point(t, served=None, **extra):
    return {"t": t, "offset": 1e-5, "freq": 1.5, "served": served, "stratum": 1,
            "sources": {"GPS": {"o": 2e-6, "s": "*", "k": "#", "j": 1e-6},
                        "192.0.2.1": {"o": 1e-4, "s": "+", "k": "^", "j": 1e-5}},
            "gps": {"used": 9, "seen": 12, "hdop": 1, "snr": 33.0, "mode": 3, "cn4": 40}, **extra}


class DayviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(store.close_all)
        self.addCleanup(dayview.reset)
        dayview.reset()

    def hist(self, samples):
        hist = history.History(None, path=os.path.join(self.tmp.name, "history.json.gz"))
        with store.transaction(hist.db_path) as conn:
            conn.executemany("INSERT INTO samples(t, json) VALUES(?, ?)", [(s["t"], history._dumps(s)) for s in samples])
        history._backfill_rollup(hist.db_path)
        return hist

    def test_werte_und_luecken(self):
        first = NOW - NOW % 300 - 3600
        rows = [point(t, served=(t - first) // 6) for t in range(first, NOW, 60) if not first + 1200 <= t < first + 2400]
        rows[-1].pop("temp", None)
        got = dayview.day(self.hist(rows), now=NOW)
        series = got["series"]
        base = (first - got["start"]) // 300
        self.assertEqual((got["count"], got["bucket"]), (288, 300))
        self.assertTrue(all(len(values) == 288 for values in series.values()))
        self.assertEqual(series["offset"][:base], [None] * base)          # vor dem ersten Messpunkt: nichts erfunden
        self.assertEqual(series["offset"][base], 1e-5)
        self.assertEqual(series["offset"][base + 4:base + 8], [None] * 4)   # Lücke bleibt Lücke
        self.assertEqual(series["temp"], [None] * 288)                   # kein Sensor
        self.assertEqual(series["rate"][base + 1], 10.0)                  # 10 je Minute
        self.assertIsNone(series["rate"][base + 8], "über die Lücke hinweg gibt es keine Rate")
        self.assertEqual(series["rate"][base + 9], 10.0)
        gps = got["sources"]["GPS"]
        self.assertEqual((gps["kind"], got["sources"]["192.0.2.1"]["kind"]), ("refclock", "net"))
        self.assertEqual(gps["states"][base], "*")
        self.assertEqual(gps["states"][base + 4], " ")

    def test_ohne_messung_und_ohne_fix(self):
        rows = []
        for t in range(NOW - 900, NOW, 60):
            row = point(t)
            row["sources"]["GPS"] = {"o": 0.0, "s": "?", "k": "#", "j": 0.0, "n": 1}
            row["gps"] = {"used": 0, "seen": 2, "snr": 12.0, "mode": 1}
            rows.append(row)
        got = dayview.day(self.hist(rows), now=NOW)
        at = (NOW - 600 - got["start"]) // 300
        self.assertEqual(got["sources"]["GPS"]["states"][at], "?")
        self.assertIsNone(got["sources"]["GPS"]["offsets"][at])
        self.assertEqual(got["series"]["fix"][at], 0)
        self.assertIsNone(got["series"]["snr"][at], "ohne Fix kein Signalwert")
        self.assertIsNone(got["series"]["rate"][at], "ohne Zählerstand keine Anfragen")

    def test_zaehlerruecksprung(self):
        got = dayview.rates([(1, 300, 100), (2, 600, 150), (3, 900, 10), (4, 1200, 40), (5, 1500, None), (6, 1800, 50), (9, 2701, 60)])
        self.assertEqual(got, {2: (50.0, 300.0), 4: (30.0, 300.0)})

    def test_woche_in_ortszeit(self):
        with mock.patch.dict(os.environ, {"TZ": "Europe/Berlin"}):
            time.tzset()
            try:
                now = int(time.mktime((2026, 7, 1, 15, 30, 0, 0, 0, -1)))
                rows = [point(t, served=(t - (now - 86400)) // 10) for t in range(now - 86400, now, 60)]
                hist = self.hist(rows)
                got = dayview.week(hist, now=now)["days"]
            finally:
                os.environ.pop("TZ", None)
                time.tzset()
        self.assertEqual([d["date"] for d in got][0::6], ["2026-06-25", "2026-07-01"])
        self.assertEqual(got[-1]["weekday"], 2)
        self.assertEqual(got[-1]["hours"][3], 6.0)
        self.assertEqual(got[-1]["hours"][16:], [None] * 8, "die Zukunft bleibt leer")
        self.assertEqual(got[-2]["hours"][14], None, "vor dem Verlauf")
        self.assertEqual(got[-2]["hours"][17], 6.0)
        self.assertEqual(got[0]["hours"], [None] * 24)

    def test_zwischenspeicher(self):
        hist = self.hist([point(t, served=t) for t in range(int(time.time()) - 1200, int(time.time()), 60)])
        with mock.patch.object(hist, "rollup_points", wraps=hist.rollup_points) as day, \
                mock.patch.object(hist, "rollup_values", wraps=hist.rollup_values) as week:
            dayview.build(hist)
            dayview.build(hist)
            self.assertEqual((day.call_count, week.call_count), (1, 1))
            dayview.reset()
            dayview.build(hist)
            self.assertEqual((day.call_count, week.call_count), (2, 2))

    def test_ohne_sqlite(self):
        hist = history.History(8640, None)
        now = int(time.time())
        for t in range(now - 1800, now, 60):
            hist.add(point(t, served=t - now + 1800))
        got = dayview.build(hist)
        self.assertGreater(got["day"]["measured"], 4)
        self.assertIn(60.0, got["day"]["series"]["rate"])

    def test_leerer_verlauf(self):
        got = dayview.build(self.hist([]))
        self.assertEqual((got["day"]["measured"], got["day"]["sources"]), (0, {}))
        self.assertEqual(len(got["week"]["days"]), 7)

    def test_antwort_ohne_private_angaben(self):
        rows = [point(t, served=t, clients=4) for t in range(int(time.time()) - 900, int(time.time()), 60)]
        text = json.dumps(dayview.build(self.hist(rows)))
        for word in ("used", "seen", "hdop", "cn4", "clients", "lat", "lon", "azimuth"):
            self.assertNotIn(f'"{word}"', text)

    def test_leserecht_und_doku(self):
        self.assertEqual(apiv1.resolve("/api/v1/overview/day"), "/api/overview/day")
        self.assertEqual(apiv1.required_scope("GET", "/api/overview/day"), "read")
        self.assertIn("/api/overview/day", (ROOT / "docs" / "handbuch" / "api.md").read_text(encoding="utf-8"))
        server = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        self.assertIn('path == "/api/overview/day"', server)
        self.assertIn("dayview.reset()", server)


if __name__ == "__main__":
    unittest.main()
