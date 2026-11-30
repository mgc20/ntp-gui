"""Ehrlicher Zustand (1.13): Verlaufspunkte einer Quelle ohne Messung (Reach 0, „?“/„x“ ohne Messreihe)
gehen nicht in Mittelwerte ein – weder beim Verdichten in Python noch per SQL noch in samples_5m. Sonst
zöge ein Ausfall oder eine Erholung innerhalb eines Fensters den Offset Richtung 0.
"""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import backup  # noqa: E402
import history  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
from test_store import TempDataDir  # noqa: E402

REAL = 0.004


def point(t, measured, state=None, flag=False):
    entry = {"o": REAL if measured else 0.0, "s": state or ("*" if measured else "?"), "k": "^"}
    if flag:
        entry["n"] = 1
    return {"t": t, "offset": 1e-6, "sources": {"a": entry}}


class KennzeichenTest(unittest.TestCase):
    def test_source_has_measurement(self):
        ok = {"state": "*", "reach": 255, "samples": 8, "offset": REAL}
        self.assertTrue(history.source_has_measurement(ok))
        self.assertFalse(history.source_has_measurement(dict(ok, reach=0)))
        self.assertFalse(history.source_has_measurement(dict(ok, state="?", samples=0)))
        self.assertFalse(history.source_has_measurement(dict(ok, state="x", samples=None)))
        # „?“ mit Messreihe (z. B. kurz nach dem Start): echte Messung, wie in der Tabelle.
        self.assertTrue(history.source_has_measurement(dict(ok, state="?", samples=2, reach=3)))

    def test_point_measured(self):
        self.assertTrue(history.point_measured({"o": REAL, "s": "*"}))
        self.assertTrue(history.point_measured({"o": REAL, "s": "?"}))
        self.assertTrue(history.point_measured({"o": 0.0, "s": "*"}))
        self.assertFalse(history.point_measured({"o": 0.0, "s": "?"}))
        self.assertFalse(history.point_measured({"o": 0.0, "s": "x"}))
        self.assertFalse(history.point_measured({"o": REAL, "s": "?", "n": 1}))
        self.assertFalse(history.point_measured(None))

    def test_sicherung_behaelt_kennzeichen(self):
        text = json.dumps({"t": 1, "sources": {"a": {"o": 0.0, "s": "?", "k": "^", "n": 1}}},
                          separators=(",", ":"))
        self.assertEqual(backup.sample_json(text), text)

    def test_collect_sample_setzt_kennzeichen(self):
        import chrony
        import events
        import gps
        import ptp
        import server
        sources = [{"name": "a", "offset": REAL, "state": "*", "mode": "^", "reach": 255, "samples": 8},
                   {"name": "b", "offset": 0.0, "state": "?", "mode": "^", "reach": 0, "samples": 0}]
        patches = [mock.patch.object(chrony, "tracking", return_value={}),
                   mock.patch.object(chrony, "serverstats", return_value={}),
                   mock.patch.object(chrony, "clients", return_value=[]),
                   mock.patch.object(chrony, "merged_sources", return_value=sources),
                   mock.patch.object(gps, "enabled", return_value=False),
                   mock.patch.object(ptp, "enabled", return_value=False),
                   mock.patch.object(server.pistate, "severity", return_value=None),
                   mock.patch.object(events, "emit")]
        for patch in patches:
            patch.start()
        try:
            sample = server.collect_sample()
        finally:
            for patch in reversed(patches):
                patch.stop()
        self.assertNotIn("n", sample["sources"]["a"])
        self.assertEqual(sample["sources"]["b"]["n"], 1)


class DownsampleTest(unittest.TestCase):
    def test_erholung_im_fenster(self):
        data = [point(i, measured=i >= 6) for i in range(10)]
        out = history.downsample(data, 2)
        self.assertEqual(out[-1]["sources"]["a"]["s"], "*")
        self.assertAlmostEqual(out[-1]["sources"]["a"]["o"], REAL)
        self.assertIsNone(out[0]["sources"]["a"]["o"])      # Fenster ganz ohne Messung: keine Zahl

    def test_ausfall_im_fenster(self):
        data = [point(i, measured=i < 6, state=None if i < 6 else "x") for i in range(10)]
        out = history.downsample(data, 2)
        self.assertAlmostEqual(out[-1]["sources"]["a"]["o"], REAL)

    def test_kennzeichen_zaehlt(self):
        data = [point(i, measured=True, state="?", flag=i % 2 == 0) for i in range(4)]
        data[1]["sources"]["a"]["o"] = 0.002
        data[3]["sources"]["a"]["o"] = 0.002
        out = history.downsample(data, 1)
        self.assertAlmostEqual(out[0]["sources"]["a"]["o"], 0.002)


class SqlVerdichtungTest(TempDataDir):
    def make(self):
        return history.History(8640, os.path.join(settings.DATA_DIR, "history.json.gz"))

    def check(self, out):
        values = [p["sources"]["a"]["o"] for p in out if "a" in (p.get("sources") or {})]
        self.assertTrue(values)
        for value in values:
            self.assertTrue(value is None or abs(value - REAL) < 1e-9, values)
        self.assertTrue(any(v is not None for v in values))

    def test_query_mittelt_nur_messungen(self):
        h = self.make()
        # Abwechselnd 7 Punkte mit und 5 ohne Messung – jedes Fenster enthält beides.
        for i in range(2400):
            h.add(point(100_000 + i * 10, measured=(i % 12) < 7, state=None if (i % 12) < 7 else "?"))
        h.save(force=True)
        out = h.query(None, 100)
        self.assertLess(len(out), 2400)
        self.check(out)

    def test_rollup_mittelt_nur_messungen(self):
        h = self.make()
        rows = []
        for i in range(40_000):
            t = 100_000 + i * 10
            sample = point(t, measured=(i % 60) < 35, flag=(i % 60) >= 35)
            rows.append((t, json.dumps(sample)))
        with store.transaction() as conn:
            conn.executemany("INSERT INTO samples(t, json) VALUES(?, ?)", rows)
        self.assertGreater(history._backfill_rollup(store.path()), 1000)
        stored = [json.loads(text)["sources"]["a"]["o"] for (text,) in store.query("SELECT json FROM samples_5m")]
        self.assertTrue(all(v is None or abs(v - REAL) < 1e-9 for v in stored))
        self.check(h.query(None, 600))


if __name__ == "__main__":
    unittest.main()
