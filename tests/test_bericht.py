"""Wochen- und Monatsbericht und CSV-Export des Verlaufs (1.15).

* history: Kennzahlen „r“ im 5-Minuten-Punkt (Betragsklassen, Maximum, GPS-Fix, Clients), Sicherung behält sie.
* report: Zeitraum (von/bis, Vorgaben, Grenzen, Sommerzeit), Kennzahlen, Quellen nur nach Kategorie, Ereignistitel
  nur gefiltert, Rückfall für ältere 5-Minuten-Punkte ohne „r“.
* Abnahme: Monatsbericht für einen Replay-Datensatz (tests/ui/seed_bericht.py) stimmt mit den Werten der Zeitleiste
  (Tagesberichte, Zustandsband) und mit den Rohpunkten überein.
* CSV: feste Spalten, beide Trennzeichen mit csv.reader lesbar, Formel-Injektion, Stufen und Grenzen, Schlussprüfung
  des Datenschutzfilters ohne Fund.
* HTTP: /api/v1/history?format=csv und /api/v1/report mit Recht read; Schlüssel mit Recht summary bekommt 403.
"""

import base64
import csv
import datetime
import http.client
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402

import apikeys  # noqa: E402
import apiv1  # noqa: E402
import backup  # noqa: E402
import daystats  # noqa: E402
import egress  # noqa: E402
import events  # noqa: E402
import history  # noqa: E402
import report  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import timeline  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "ui"))
import seed_bericht  # noqa: E402

STEP = 120
KINDS = {"GPS": "GPS", "PPS": "GPS + PPS"}


def kind_of(name):
    return KINDS.get(name, "Referenzuhr")


def local_midnight(now):
    lt = time.localtime(now)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


class TempData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = settings.DATA_DIR
        settings.DATA_DIR = os.path.join(self.tmp, "data")
        os.makedirs(settings.DATA_DIR)
        timeline.reset_cache()
        report.reset()

    def tearDown(self):
        store.close_all()
        settings.DATA_DIR = self.saved
        timeline.reset_cache()
        report.reset()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self):
        return history.History(None, os.path.join(settings.DATA_DIR, "history.json.gz"))


class RollupReportCountsTest(unittest.TestCase):
    def test_offset_classes(self):
        self.assertEqual(history.offset_class(0.0), 0)
        self.assertEqual(history.offset_class(9.99e-7), 0)
        self.assertEqual(history.offset_class(1e-6), 1)
        self.assertEqual(history.offset_class(-0.00099), 9)
        self.assertEqual(history.offset_class(0.001), 10)
        self.assertEqual(history.offset_class(5.0), len(history.REPORT_EDGES))
        self.assertIn(1e-3, history.REPORT_EDGES)
        self.assertIn(1e-2, history.REPORT_EDGES)

    def test_counts(self):
        chunk = [{"t": 0, "offset": 2e-6, "clients": 4, "gps": {"mode": 3}},
                 {"t": 10, "offset": -0.003, "clients": 9, "gps": {"mode": 1}},
                 {"t": 20, "offset": None, "gps": {"mode": None}},
                 {"t": 30, "offset": 4e-7}]
        r = history.report_counts(chunk)
        self.assertEqual(r["n"], 3)
        self.assertEqual(r["x"], 0.003)
        self.assertEqual((r["b0"], r["b2"], r["b11"]), (1, 1, 1))
        self.assertEqual((r["g"], r["f"], r["c"]), (3, 1, 9))
        self.assertLessEqual(set(r), history.REPORT_KEYS)

    def test_rollup_point_carries_r(self):
        merged = history._rollup_point([{"t": 0, "offset": 1e-5}, {"t": 10, "offset": 2e-5}])
        self.assertEqual(merged["r"]["n"], 2)
        self.assertEqual(merged["r"]["x"], 2e-5)

    def test_backup_keeps_r(self):
        self.assertEqual(backup._SAMPLE_R, history.REPORT_KEYS)
        text = json.dumps({"t": 0, "offset": 1e-5, "z": {"g": 2}, "r": {"n": 2, "x": 1e-5, "b3": 2, "c": 4}})
        self.assertEqual(json.loads(backup.sample_json(text))["r"], {"n": 2, "x": 1e-5, "b3": 2, "c": 4})


class PeriodTest(unittest.TestCase):
    NOW = time.mktime((2026, 12, 4, 15, 0, 0, 0, 0, -1))

    def test_default_week(self):
        span = report.period(None, None, self.NOW)
        self.assertEqual((span["from"], span["to"], span["days"]), ("2026-11-27", "2026-12-03", 7))
        self.assertEqual(span["start"], time.mktime((2026, 11, 27, 0, 0, 0, 0, 0, -1)))
        self.assertEqual(span["end"], time.mktime((2026, 12, 4, 0, 0, 0, 0, 0, -1)))

    def test_presets(self):
        self.assertEqual(report.preset("month", self.NOW), (datetime.date(2026, 11, 4), datetime.date(2026, 12, 3)))
        self.assertEqual(report.preset("last_month", self.NOW),
                         (datetime.date(2026, 11, 1), datetime.date(2026, 11, 30)))

    def test_today_ends_now(self):
        span = report.period("2026-12-01", "2026-12-31", self.NOW)
        self.assertEqual((span["to"], span["end"]), ("2026-12-04", self.NOW))

    def test_rejects(self):
        for von, bis in (("2026-11-01", None), ("01.11.2026", "2026-11-02"), ("2026-02-30", "2026-03-01"),
                         ("2026-11-10", "2026-11-01"), ("2026-10-01", "2026-11-30"), ("2027-01-01", "2027-01-02"),
                         ("2026-11-01'; --", "2026-11-02")):
            with self.subTest(von=von, bis=bis), self.assertRaises(report.ReportError):
                report.period(von, bis, self.NOW)

    def test_dst_days(self):
        with mock.patch.dict(os.environ, {"TZ": "Europe/Berlin"}):
            time.tzset()
            try:
                days = report.day_list("2026-10-24", "2026-10-26")
                self.assertEqual([round((b - a) / 3600) for _d, a, b in days], [24, 25, 24])
            finally:
                os.environ.pop("TZ", None)
        time.tzset()


class ReplayMonthTest(unittest.TestCase):
    """Abnahme: Monatsbericht für den Replay-Datensatz stimmt mit der Zeitleiste und den Rohpunkten überein."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.saved = settings.DATA_DIR
        settings.DATA_DIR = os.path.join(cls.tmp, "data")
        timeline.reset_cache()
        report.reset()
        cls.now = int(local_midnight(time.time()) + 6 * 3600)
        seed_bericht.seed(settings.DATA_DIR, 33, now=cls.now, step=STEP)
        cls.hist = history.History(None, os.path.join(settings.DATA_DIR, "history.json.gz"))
        cls.raw = seed_bericht.samples(33, cls.now, STEP)
        first, last = report.preset("month", cls.now)
        cls.report = report.build(cls.hist, first.isoformat(), last.isoformat(), cls.now, kind_of,
                                  scrub=server.report_titles)

    @classmethod
    def tearDownClass(cls):
        store.close_all()
        settings.DATA_DIR = cls.saved
        timeline.reset_cache()
        report.reset()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def raw_in(self, start, end):
        return [s for s in self.raw if start <= s["t"] < end]

    def test_matches_daily_reports(self):
        rep = self.report
        self.assertEqual(rep["days"], 30)
        self.assertFalse(rep["estimated"])
        covered = synced = gps_s = 0.0
        worst, devices = 0.0, 0
        for entry in rep["days_detail"]:
            start = report._local_midnight(datetime.date.fromisoformat(entry["day"]))
            end = report._local_midnight(datetime.date.fromisoformat(entry["day"]) + datetime.timedelta(days=1))
            daily = timeline.daily_report(self.hist, start, end)
            with self.subTest(day=entry["day"]):
                self.assertAlmostEqual(entry["synced_pct"], daily["synced_pct"], places=6)
                self.assertEqual(entry["max_offset_s"], daily["worst_offset"])
                self.assertAlmostEqual(entry["gps_pct"], 100.0 * daily["gps_hours"] * 3600 / daily["covered_s"], places=6)
                self.assertEqual(entry["covered_s"], daily["covered_s"])
            covered += daily["covered_s"]
            synced += daily["synced_pct"] * daily["covered_s"] / 100.0
            gps_s += daily["gps_hours"] * 3600
            worst = max(worst, daily["worst_offset"])
            devices = max(devices, daily["devices"])
        self.assertAlmostEqual(rep["synced_pct"], 100.0 * synced / covered, places=6)
        self.assertAlmostEqual(rep["gps_pct"], 100.0 * gps_s / covered, places=6)
        self.assertEqual(rep["max_offset_s"], worst)
        self.assertEqual(rep["clients"]["max"], devices)
        self.assertLess(rep["synced_pct"], 100.0)     # der Datensatz hat Holdover

    def test_matches_raw_samples(self):
        rep = self.report
        raw = self.raw_in(rep["start"], rep["end"])
        offsets = [abs(s["offset"]) for s in raw]
        self.assertEqual(rep["samples"], len(raw))
        self.assertAlmostEqual(rep["within_1ms_pct"], 100.0 * sum(o < 1e-3 for o in offsets) / len(raw), places=9)
        self.assertAlmostEqual(rep["within_10ms_pct"], 100.0 * sum(o < 1e-2 for o in offsets) / len(raw), places=9)
        exact_p99 = sorted(offsets)[math.ceil(0.99 * len(offsets)) - 1]
        self.assertGreaterEqual(rep["p99_offset_s"], exact_p99)              # Obergrenze der Klasse …
        self.assertLessEqual(rep["p99_offset_s"], exact_p99 * 2.5 + 1e-12)   # … höchstens eine 1-2-5-Stufe darüber
        holdover = sum(1 for s in raw if not any(v.get("s") == "*" for v in s["sources"].values()))
        self.assertAlmostEqual(rep["holdover_s"], holdover * STEP, delta=1e-6)
        self.assertGreater(rep["holdover_count"], 0)
        self.assertEqual(sum(p["to"] - p["from"] for p in rep["holdover_periods"]), holdover * STEP)

    def test_band_matches_timeline(self):
        tl = timeline.build(self.hist, now=self.report["end"] - 1)
        last = self.report["band"][-1]
        offset = int(tl["start"] - last["start"]) // report.BUCKET
        overlap = tl["states"][:len(last["states"]) - offset]
        self.assertGreater(len(overlap), 200)
        self.assertEqual(last["states"][offset:offset + len(overlap)], overlap)
        self.assertTrue(all(len(day["states"]) == 288 for day in self.report["band"]))
        self.assertIn("h", "".join(day["states"] for day in self.report["band"]))

    def test_events_and_restarts(self):
        rep = self.report
        expected = [r for r in seed_bericht.event_rows(33, self.now, STEP)
                    if rep["start"] <= r[0] < rep["end"] and r[1] == "startup"]
        self.assertEqual(rep["restarts"], len(expected))
        titles = [e["title"] for e in rep["events"]]
        self.assertIn("GPS-Fix verloren", titles)
        dump = json.dumps(rep, ensure_ascii=False)
        # Kein Quellenname, keine Client-Adresse – auch nicht im Titel eines Ereignisses.
        for text in ("192.168.20.17", "203.0.113.9", "192.0.2.1"):
            self.assertNotIn(text, dump)

    def test_sources_by_category(self):
        labels = {s["label"]: s for s in self.report["sources"]}
        self.assertEqual(set(labels), {"GPS", "PPS", "NTP 1", "NTP 2"})
        self.assertLess(labels["NTP 2"]["available_pct"], 90)       # nachts drei Stunden ohne Antwort
        self.assertEqual(labels["NTP 2"]["longest_s"], 3 * 3600)
        self.assertEqual(labels["NTP 1"]["outages"], 0)
        self.assertGreater(labels["GPS"]["outages"], 0)

    def test_no_leaks(self):
        self.assertEqual(egress.check_no_leaks(self.report), [])

    def test_cache(self):
        a = report.cached(self.hist, self.report["from"], self.report["to"], self.now, kind_of)
        b = report.cached(self.hist, self.report["from"], self.report["to"], self.now, kind_of)
        self.assertFalse(a["cached"])
        self.assertTrue(b["cached"])
        self.assertEqual(a["synced_pct"], self.report["synced_pct"])


class EstimatedTest(TempData):
    def test_old_rollup_without_r(self):
        hist = self.make()
        now = int(local_midnight(time.time()))
        for i in range(288):
            hist.add({"t": now - 86400 + i * 300, "offset": 2e-3 if i < 100 else 2e-6, "clients": 5,
                      "sources": {"GPS": {"o": 0, "s": "*", "k": "#"}}})
        hist.save(force=True)
        with store.transaction(hist.db_path) as conn:
            rows = conn.execute("SELECT b, json FROM samples_5m").fetchall()
            for b, text in rows:
                point = json.loads(text)
                point.pop("r", None)
                conn.execute("UPDATE samples_5m SET json = ? WHERE b = ?", (json.dumps(point), b))
        day = time.strftime("%Y-%m-%d", time.localtime(now - 43200))
        rep = report.build(hist, day, day, now + 10, kind_of)
        self.assertTrue(rep["estimated"])
        self.assertAlmostEqual(rep["within_1ms_pct"], 100.0 * 188 / 288)
        self.assertAlmostEqual(rep["max_offset_s"], 2e-3)
        self.assertEqual(rep["clients"]["max"], 5)

    def test_empty(self):
        rep = report.build(self.make(), None, None, time.time())
        self.assertEqual(rep["samples"], 0)
        self.assertIsNone(rep["synced_pct"])
        self.assertIsNone(rep["p99_offset_s"])
        self.assertEqual(rep["sources"], [])


class SourceTableTest(unittest.TestCase):
    UP = {"o": 0.0, "s": "+", "k": "^"}
    DOWN = {"o": 0, "s": "?", "k": "^"}

    def table(self, *lists):
        rows = report.source_table([(i, {"sources": s}) for i, s in enumerate(lists)], kind_of)
        return {r["label"]: (r["available_pct"], r["outages"], r["down_s"]) for r in rows}

    def test_removed_source_is_no_outage(self):
        a, b = "192.168.1.10", "192.168.1.11"
        rows = self.table(*[{a: self.UP, b: self.UP}] * 4, *[{b: self.UP}] * 4)
        self.assertEqual(rows, {"NTP 1": (100.0, 0, 0), "NTP 2": (100.0, 0, 0)})
        # Noch gelistet, aber ohne Messung: Ausfall bis zum Entfernen.
        rows = self.table(*[{a: self.UP, b: self.UP}] * 2, *[{a: self.DOWN, b: self.UP}] * 2, *[{b: self.UP}] * 4)
        self.assertEqual(rows["NTP 1"], (50.0, 1, 2 * report.BUCKET))

    def test_listed_or_all_missing_at_end_stays_outage(self):
        a, b = "192.168.1.10", "192.168.1.11"
        self.assertEqual(self.table({a: self.UP}, {a: self.DOWN}), {"NTP": (50.0, 1, report.BUCKET)})
        rows = self.table({a: self.UP, b: self.UP}, {b: self.UP}, {}, {})
        self.assertEqual(rows, {"NTP 1": (100.0, 0, 0), "NTP 2": (50.0, 1, 2 * report.BUCKET)})

    # --- Ein Server bekommt nach einem Neustart eine andere Adresse und später wieder die alte -------------------
    A, B, C = "192.0.2.1", "192.0.2.2", "198.51.100.3"
    NAMES = {A: "zeit.example.net", B: "zeit.example.net"}

    def named(self, *lists, names=None, pools=()):
        rows = report.source_table([(i, {"sources": s}) for i, s in enumerate(lists)], kind_of,
                                   names=(self.NAMES if names is None else names).get, pools=set(pools))
        return sorted((r["available_pct"], r["outages"], r["down_s"], r["longest_s"]) for r in rows)

    def test_address_change_is_no_outage(self):
        a, b, c = {self.A: self.UP}, {self.B: self.UP}, {self.C: self.UP}
        lists = [{**a, **c}] * 5 + [{**a, **b, **c}] + [{**b, **c}] * 20 + [{**a, **c}] * 5
        self.assertEqual(self.named(*lists), [(100.0, 0, 0, 0)] * 2)            # ein Server, eine Zeile
        # Alter Verlauf ohne Namen: zwei Zeilen, aber kein Ausfall.
        self.assertEqual(self.named(*lists, names={}), [(100.0, 0, 0, 0)] * 3)

    def test_real_outage_still_counts(self):
        a, b, c = {self.A: self.UP}, {self.B: self.UP}, {self.C: self.UP}
        down = {self.B: self.DOWN}
        # Unter der neuen Adresse keine Antwort.
        rows = self.named(*[{**a, **c}] * 5, *[{**b, **c}] * 5, *[{**down, **c}] * 5, *[{**a, **c}] * 5)
        self.assertEqual(rows, [(75.0, 1, 5 * report.BUCKET, 5 * report.BUCKET), (100.0, 0, 0, 0)])
        # Fehlt ohne Ersatz.
        for names in (self.NAMES, {}):
            rows = self.named(*[{**a, **c}] * 5, *[c] * 5, *[{**a, **c}] * 10, names=names)
            self.assertEqual(rows, [(75.0, 1, 5 * report.BUCKET, 5 * report.BUCKET), (100.0, 0, 0, 0)])
        # Der andere heißt nachweislich anders: kein Ersatz.
        rows = self.named(*[{**a, **c}] * 5, *[{**b, **c}] * 5, *[{**a, **c}] * 10,
                          names={self.A: "eins.example.net", self.B: "zwei.example.net"})
        self.assertEqual(rows[0], (75.0, 1, 5 * report.BUCKET, 5 * report.BUCKET))
        # chronyd aus: alle Quellen fehlen, das zählt für jede.
        rows = self.named(*[{**a, **c}] * 5, *[{}] * 5, *[{**b, **c}] * 10)
        self.assertEqual(rows, [(75.0, 1, 5 * report.BUCKET, 5 * report.BUCKET)] * 2)

    def test_pool_members_stay_separate(self):
        a, b = {self.A: self.UP}, {self.B: self.DOWN}
        rows = self.named(*[{**a, **b}] * 4, pools=["zeit.example.net"])
        self.assertEqual([r[0] for r in rows], [0.0, 100.0])


class SourceTableInReportTest(TempData):
    """Der fertige Bericht nimmt die gemerkten Namen je Adresse (sourcereport)."""

    def test_report_uses_remembered_names(self):
        now = int(time.time())
        hist = self.make()
        for t in range(now - 6 * 3600, now, 60):
            name = "192.0.2.2" if now - 4 * 3600 <= t < now - 2 * 3600 else "192.0.2.1"
            hist.add({"t": t, "offset": 1e-6, "sources": {name: {"o": 0.0, "s": "*", "k": "^", "j": 1e-5}}})
        with mock.patch("sourcereport._cached_name", {"192.0.2.1": "zeit.example.net",
                                                      "192.0.2.2": "zeit.example.net"}.get):
            day = datetime.date.fromtimestamp
            rows = report.build(hist, str(day(now - 6 * 3600)), str(day(now)), now)["sources"]
        self.assertEqual([(r["available_pct"], r["outages"]) for r in rows], [(100.0, 0)])
        self.assertNotIn("example.net", json.dumps(rows))


class CsvTest(TempData):
    def setUp(self):
        super().setUp()
        self.now = int(time.time())
        seed_bericht.seed(settings.DATA_DIR, 3, now=self.now, step=STEP)
        self.hist = self.make()

    def parse(self, text, sep):
        delimiter, decimal = egress.REPORT_SEPARATORS[sep]
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        self.assertEqual(rows[0], list(egress.REPORT_CSV_COLUMNS))
        self.assertTrue(all(len(r) == 7 for r in rows))
        for row in rows[1:]:
            datetime.datetime.strptime(row[0], "%Y-%m-%dT%H:%M:%SZ")
            for cell in row[1:4] + row[5:]:
                if cell:
                    float(cell.replace(decimal, ".") if decimal == "," else cell)
        return rows

    def test_both_separators(self):
        rows = report.csv_rows(self.hist, self.now - 2 * 86400, self.now, 3600, kind_of)
        self.assertGreaterEqual(len(rows), 47)
        comma = egress.report_csv(rows, "comma")
        semi = egress.report_csv(rows, "semicolon")
        a, b = self.parse(comma, "comma"), self.parse(semi, "semicolon")
        self.assertEqual(len(a), len(b))
        self.assertIn(".", a[5][2])
        self.assertIn(",", b[5][2])
        self.assertNotIn(".", "".join(b[5][1:]))
        self.assertEqual(float(a[5][1]), float(b[5][1].replace(",", ".")))
        self.assertEqual({r[4] for r in a[1:]} - set(egress.REPORT_SOURCE_KINDS), set())
        self.assertIn("GPS", {r[4] for r in a[1:]})
        for text in (comma, semi):
            self.assertEqual(egress.check_no_leaks(text), [])
            self.assertEqual(egress.backstop({"verlauf.csv": text.encode()}), [])
            for word in ("lat", "lon", "hdop", "used", "seen", "satell", "client", "192.0.2", "203.0.113"):
                self.assertNotIn(word, text.lower())

    def test_weighted_mean(self):
        rows = report.csv_rows(self.hist, self.now - 86400, self.now, 3600, kind_of)
        row = rows[3]
        raw = [s for s in seed_bericht.samples(3, self.now, STEP) if row["t"] <= s["t"] < row["t"] + 3600]
        self.assertAlmostEqual(row["offset_s"], sum(s["offset"] for s in raw) / len(raw), places=12)
        self.assertIn(row["gps_fix_pct"], (0.0, 100.0))

    def test_steps_and_limits(self):
        self.assertEqual(report.parse_step(None), 3600)
        for bad in ("60", "abc", "-300", "3600.5"):
            with self.subTest(step=bad), self.assertRaises(report.ReportError):
                report.parse_step(bad)
        with self.assertRaises(report.ReportError):
            report.csv_span({"range": str(100 * 86400)})
        with self.assertRaises(report.ReportError):
            report.csv_span({"range": "nan"})
        with self.assertRaises(report.ReportError):
            report.csv_rows(self.hist, self.now - 40 * 86400, self.now, 300)
        self.assertLessEqual(len(report.csv_rows(self.hist, self.now - 3 * 86400, self.now, 300)), report.CSV_MAX_ROWS)

    def test_large_values_leave_cell_empty(self):
        base = {"t": 1764800000, "offset_s": 1e-6, "error_bound_s": 1e-5, "source_kind": "PTP", "gps_fix_pct": None}
        for sep in ("comma", "semicolon"):
            for extra in ({"ptp_offset_ns": 1.7e18, "freq_ppm": 1.0}, {"ptp_offset_ns": -1.735e18, "freq_ppm": -12.3},
                          {"ptp_offset_ns": 2e12, "freq_ppm": -1234567.0}, {"ptp_offset_ns": 123456789012, "freq_ppm": 1.0}, {"ptp_offset_ns": 5, "freq_ppm": 1e9},
                          {"ptp_offset_ns": 5, "freq_ppm": 1.0, "gps_fix_pct": 150.0, "offset_s": 1e300}):
                with self.subTest(sep=sep, row=extra):
                    row = {**base, **extra}
                    cells = self.parse(egress.report_csv([row], sep), sep)[1]
                    by = dict(zip(egress.REPORT_CSV_COLUMNS, cells))
                    for column in ("ptp_offset_ns", "freq_ppm", "gps_fix_pct"):
                        value = row.get(column)
                        if value is not None and (abs(value) > egress.REPORT_LIMITS.get(column, 100) or value < 0
                                                  and column == "gps_fix_pct"):
                            self.assertEqual(by[column], "", column)
                        elif value is not None:
                            self.assertNotEqual(by[column], "", column)
        cells = egress.report_csv([{**base, "ptp_offset_ns": -99_999_999_999, "freq_ppm": 999_998.5}]).split("\r\n")[1]
        self.assertTrue(cells.endswith(",-99999999999"), cells)
        self.assertIn(",999998.500,", cells)

    def test_ptp_outlier_not_in_mean(self):
        class Fake:
            def rollup_points(self, start, end):
                b0 = int(start) // report.BUCKET + 1
                for i in range(13):
                    offset = -1.7e18 if i == 4 else 25
                    yield b0 + i, {"offset": 1e-6, "freq": -1e7 if i == 5 else 2.0, "ptp": {"offset_ns": offset}}

        start = 1764800000 - 1764800000 % 3600
        rows = report.csv_rows(Fake(), start, start + 4 * 3600, 86400)
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["ptp_offset_ns"], 25.0)
        self.assertAlmostEqual(rows[0]["freq_ppm"], 2.0)
        self.assertIn(",25", egress.report_csv(rows))

    def test_form_error_is_not_privacy(self):
        with self.assertRaises(egress.ReportRejected) as caught:
            egress.report_csv([{"t": 0, "offset_s": "x"}])
        self.assertFalse(caught.exception.privacy)
        with mock.patch.object(egress, "check_no_leaks", return_value=[{"kind": "coord"}]), \
                self.assertRaises(egress.ReportRejected) as caught:
            egress.report_csv([{"t": 0}])
        self.assertTrue(caught.exception.privacy)

    def test_windows_follow_local_days(self):
        with mock.patch.dict(os.environ, {"TZ": "Europe/Berlin"}):
            time.tzset()
            try:
                now = int(time.mktime((2026, 12, 4, 12, 0, 0, 0, 0, -1)))
                tmp = tempfile.mkdtemp()
                try:
                    seed_bericht.seed(tmp, 5, now=now, step=STEP)
                    hist = history.History(None, os.path.join(tmp, "history.json.gz"))
                    span = report.csv_span({"von": "2026-12-01", "bis": "2026-12-02"}, now)
                    days = report.csv_rows(hist, span["start"], span["end"], 86400, kind_of)
                    self.assertEqual([r["t"] for r in days], [span["start"], span["start"] + 86400])
                    self.assertEqual(egress.report_csv(days).split("\r\n")[1][:20], "2026-11-30T23:00:00Z")
                    quarters = report.csv_rows(hist, span["start"], span["end"], 21600, kind_of)
                    self.assertEqual([r["t"] for r in quarters], [span["start"] + i * 21600 for i in range(8)])
                    # Sommerzeitende: Tageszeilen von Mitternacht zu Mitternacht (25 Stunden)
                    self.assertEqual(report._window(int(time.mktime((2026, 10, 25, 23, 30, 0, 0, 0, -1))), 86400, {}),
                                     int(time.mktime((2026, 10, 25, 0, 0, 0, 0, 0, -1))))
                    self.assertEqual(report._window(int(time.mktime((2026, 10, 25, 5, 10, 0, 0, 0, -1))), 3600, {})
                                     % 3600, 0)
                finally:
                    store.close_all()
                    shutil.rmtree(tmp, ignore_errors=True)
            finally:
                os.environ.pop("TZ", None)
        time.tzset()

    def test_formula_injection(self):
        for start in ("=", "+", "-", "@", "\t", "\r"):
            with self.subTest(start=start):
                self.assertEqual(egress.csv_text_cell(start + "1+1"), "'" + start + "1+1")
        self.assertEqual(egress.csv_text_cell("GPS"), "GPS")
        with self.assertRaises(egress.ReportRejected):
            egress.report_csv([{"t": 0, "source_kind": "=HYPERLINK(1)"}])

    def test_fixed_columns(self):
        for row in ({"t": 0, "lat": 48.1}, {"t": 0, "satellites": 9}, {"t": 0, "hdop": 0.9},
                    {"t": 0, "offset_s": "1e-3"}, {"t": 0, "freq_ppm": float("nan")}, {"offset_s": 1.0}):
            with self.subTest(row=row), self.assertRaises(egress.ReportRejected):
                egress.report_csv([row])
        with self.assertRaises(egress.ReportRejected):
            egress.report_csv([], "tab")
        self.assertIn("report", egress.PURPOSES)


class StyleTest(unittest.TestCase):
    def test_date_fields_follow_theme(self):
        css = (ROOT / "app" / "static" / "app.css").read_text(encoding="utf-8")
        shared = next(line for line in css.splitlines() if line.startswith('input[type="text"]'))
        self.assertIn('input[type="date"]', shared)
        for theme in ("dark", "light"):
            self.assertRegex(css, rf':root\[data-theme="{theme}"\] \{{\s*--bg: #[0-9a-f]+;\s*color-scheme: {theme};')


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        now = int(time.time())
        seed_bericht.seed(cls.tmp.name, 9, now=now, step=STEP)
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": "geheim123"}),
            # Zustand der Uhr nicht von einem früheren Testmodul übernehmen.
            mock.patch.dict(events._CLOCK, plausible=None, at=None, noted=False, held=False),
        ]
        for patch in cls.patches:
            patch.start()
        cls.hist_patch = mock.patch.object(server, "HISTORY",
                                           history.History(None, os.path.join(cls.tmp.name, "history.json.gz")))
        cls.hist_patch.start()
        os.environ.pop("WEB_READONLY", None)
        report.reset()
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.summary_key = apikeys.create("Andere Instanz", "summary")[1]
        cls.read_key = apikeys.create("Lesen", "read")[1]
        cls.clock_key = apikeys.create("Uhr", "clock")[1]

    @classmethod
    def tearDownClass(cls):
        stop_http_server(cls.httpd)
        cls.hist_patch.stop()
        for patch in reversed(cls.patches):
            patch.stop()
        store.close_all()
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        report.reset()
        cls.tmp.cleanup()

    def request(self, path, token=None, basic=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if basic:
            headers["Authorization"] = "Basic " + base64.b64encode(b"admin:geheim123").decode()
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        head = dict(resp.getheaders())
        conn.close()
        return resp.status, raw, head

    def test_csv(self):
        for sep, delimiter in (("comma", ","), ("semicolon", ";")):
            with self.subTest(sep=sep):
                status, raw, head = self.request(f"/api/v1/history?format=csv&step=3600&range=172800&sep={sep}",
                                                 self.read_key)
                self.assertEqual(status, 200, raw[:200])
                self.assertTrue(head["Content-Type"].startswith("text/csv"))
                self.assertIn("attachment", head["Content-Disposition"])
                self.assertEqual(head["Cache-Control"], "no-store")
                rows = list(csv.reader(io.StringIO(raw.decode()), delimiter=delimiter))
                self.assertEqual(rows[0], list(egress.REPORT_CSV_COLUMNS))
                self.assertGreaterEqual(len(rows), 48)
                self.assertTrue(all(len(r) == 7 for r in rows))

    def test_csv_dates_and_errors(self):
        today = time.strftime("%Y-%m-%d")
        status, raw, _ = self.request(f"/api/history?format=csv&step=300&von={today}&bis={today}", basic=True)
        self.assertEqual(status, 200, raw[:200])
        for query in ("format=csv&step=7", "format=csv&sep=tab", "format=xml", "format=csv&range=99999999",
                      "format=csv&von=2026-01-01"):
            with self.subTest(query=query):
                status, raw, _ = self.request(f"/api/v1/history?{query}", self.read_key)
                self.assertEqual(status, 400, raw)
                self.assertEqual(json.loads(raw)["code"], "VALIDATION")

    def test_report(self):
        status, raw, _ = self.request("/api/v1/report", self.read_key)
        self.assertEqual(status, 200, raw[:300])
        data = json.loads(raw)
        self.assertEqual(data["days"], 7)
        entry = next(e for e in apiv1.ENDPOINTS if e["path"] == "/report")
        self.assertLessEqual(set(entry["response_keys"]), set(data))
        self.assertNotIn("192.168.20.17", raw.decode())
        status, raw, _ = self.request("/api/report?von=2026-11-10&bis=2026-11-01", basic=True)
        self.assertEqual(status, 400)

    def test_summary_and_clock_keys_forbidden(self):
        for key in (self.summary_key, self.clock_key):
            for path in ("/api/v1/history?format=csv", "/api/v1/report", "/api/report", "/api/history?format=csv",
                         "/api/history/days", "/api/v1/history/days"):
                with self.subTest(path=path):
                    status, raw, _ = self.request(path, key)
                    self.assertEqual(status, 403, raw)
                    self.assertEqual(json.loads(raw)["code"], "FORBIDDEN_SCOPE")

    def test_history_days(self):
        self.assertGreater(daystats.update(server.HISTORY), 5)
        for path in ("/api/history/days", "/api/v1/history/days"):
            with self.subTest(path=path):
                status, raw, _ = self.request(path, self.read_key)
                self.assertEqual(status, 200, raw[:300])
                data = json.loads(raw)
                entry = next(e for e in apiv1.ENDPOINTS if e["path"] == "/history/days")
                self.assertEqual(set(entry["response_keys"]), set(data))
                self.assertEqual(data["report_from"], data["first_day"])
                self.assertEqual(set(data["days"][0]), set(daystats.COLUMNS))
                self.assertLess(data["days"][-1]["day"], data["today"])
                for needle in ("192.", "sources", "GPS"):
                    self.assertNotIn(needle, raw.decode())
        self.assertEqual(self.request("/api/history/days")[0], 401)

    def test_csv_form_error_message(self):
        for privacy, word in ((False, "unerwarteten Wert"), (True, "Datenschutzfilter")):
            with self.subTest(privacy=privacy), mock.patch.object(
                    egress, "report_csv", side_effect=egress.ReportRejected("x", privacy=privacy)):
                status, raw, _ = self.request("/api/v1/history?format=csv&range=3600", self.read_key)
                self.assertEqual(status, 500)
                self.assertIn(word, json.loads(raw)["error"])

    def test_requires_login(self):
        status, _raw, _ = self.request("/api/v1/history?format=csv")
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class PageTest(unittest.TestCase):
    """Diagnose → Bericht (pages/report.js) im echten JS-Interpreter mit DOM-Attrappe und deutschem Katalog."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.saved = settings.DATA_DIR
        settings.DATA_DIR = os.path.join(cls.tmp, "data")
        report.reset()
        now = int(local_midnight(time.time()) + 3 * 3600)
        seed_bericht.seed(settings.DATA_DIR, 9, now=now, step=STEP)
        hist = history.History(None, os.path.join(settings.DATA_DIR, "history.json.gz"))
        cls.data = report.build(hist, None, None, now, kind_of, scrub=server.report_titles)

    @classmethod
    def tearDownClass(cls):
        store.close_all()
        settings.DATA_DIR = cls.saved
        report.reset()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_js(self, body):
        from test_frontend_states import DOM
        js = ROOT / "app" / "static" / "js"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dom.mjs").write_text(DOM, encoding="utf-8")
            script = Path(tmp) / "run.mjs"
            script.write_text('import { text, withAttr, ctx } from "./dom.mjs";\n'
                              f'const JS = {json.dumps(js.resolve().as_uri())};\n' + body, encoding="utf-8")
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60,
                                    env={**os.environ, "TZ": "UTC"})
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_helpers(self):
        out = self.run_js("""
const page = await import(JS + "/pages/report.js");
console.log(JSON.stringify({
  week: page.presetRange("week", "2026-12-04"), month: page.presetRange("month", "2026-03-01"),
  last: page.presetRange("last_month", "2026-03-15"), lastJan: page.presetRange("last_month", "2026-01-10"),
  query: page.parseQuery("von=2026-11-01&bis=2026-11-30"), bad: page.parseQuery("von=1.11.2026&bis=x"),
  url: page.reportUrl({ von: "2026-11-01", bis: "2026-11-30" }), plain: page.reportUrl({ von: "", bis: "" }),
  csv: page.csvHref({ von: "2026-11-01", bis: "2026-11-30" }, 900, "semicolon"),
  csvComma: page.csvHref({ von: "", bis: "" }, 3600, "comma"),
  names: [page.csvFilename('attachment; filename="ntp-gui-verlauf-20261201-20261202-3600s.csv"'),
    page.csvFilename('attachment; filename="../x y.csv"'), page.csvFilename(null)],
  widths: [page.chartWidth(390), page.chartWidth(1440), page.chartWidth(undefined)],
  ys: [page.logY(1), page.logY(1e-7), page.logY(1e-9), page.logY(-1e-3)],
}));
""")
        self.assertEqual(out["week"], {"von": "2026-11-27", "bis": "2026-12-03"})
        self.assertEqual(out["month"], {"von": "2026-01-30", "bis": "2026-02-28"})
        self.assertEqual(out["last"], {"von": "2026-02-01", "bis": "2026-02-28"})
        self.assertEqual(out["lastJan"], {"von": "2025-12-01", "bis": "2025-12-31"})
        # Dieselben Vorgaben wie der Server
        now = time.mktime((2026, 12, 4, 12, 0, 0, 0, 0, -1))
        self.assertEqual(out["week"]["von"], report.preset("week", now)[0].isoformat())
        self.assertEqual(out["query"], {"von": "2026-11-01", "bis": "2026-11-30"})
        self.assertEqual(out["bad"], {"von": "", "bis": ""})
        self.assertEqual(out["url"], "/api/report?von=2026-11-01&bis=2026-11-30")
        self.assertEqual(out["plain"], "/api/report")
        self.assertEqual(out["csv"], "/api/v1/history?format=csv&step=900&von=2026-11-01&bis=2026-11-30&sep=semicolon")
        self.assertEqual(out["csvComma"], "/api/v1/history?format=csv&step=3600")
        self.assertEqual(out["names"], ["ntp-gui-verlauf-20261201-20261202-3600s.csv", "ntp-gui-verlauf.csv",
                                        "ntp-gui-verlauf.csv"])
        self.assertEqual(out["widths"], [340, 720, 720])
        top, bottom, clipped, neg = out["ys"]
        self.assertLess(top, bottom)
        self.assertEqual(bottom, clipped)
        self.assertGreater(neg, top)

    def test_csv_download_errors(self):
        catalog = (ROOT / "app" / "static" / "i18n" / "de.json").read_text(encoding="utf-8")
        out = self.run_js(f"""
const i18n = await import(JS + "/i18n.js");
i18n._setCatalogs({{ de: {catalog} }}, "de");
const page = await import(JS + "/pages/report.js");
const ui = await import(JS + "/ui.js");
const slot = document.createElement("div");
const button = document.createElement("a");
const answers = [
  {{ ok: false, status: 400, headers: {{ get: () => null }},
     json: async () => ({{ error: "zu viele Zeilen (höchstens 10000)", code: "VALIDATION" }}) }},
  {{ ok: false, status: 401, headers: {{ get: () => null }}, json: async () => ({{ error: "Anmeldung nötig", code: "UNAUTHORIZED" }}) }},
];
const seen = [];
let calls = 0;
globalThis.fetch = async (url) => {{ calls += 1; if (!answers.length) throw new Error("Failed to fetch"); return answers.shift(); }};
for (let i = 0; i < 3; i += 1) {{
  await page.downloadCsv("/api/v1/history?format=csv&step=300", slot, button);
  seen.push({{ text: text(slot), busy: button.getAttribute("aria-busy") }});
}}
console.log(JSON.stringify({{ seen, calls }}));
""")
        self.assertEqual(out["calls"], 3)
        first, second, third = out["seen"]
        self.assertIn("CSV-Export fehlgeschlagen", first["text"])
        self.assertIn("zu viele Zeilen", first["text"])
        self.assertIn("CSV-Export fehlgeschlagen", second["text"])
        self.assertIn("CSV-Export fehlgeschlagen", third["text"])
        self.assertNotIn("Failed to fetch", third["text"])
        self.assertTrue(all(s["busy"] is None for s in out["seen"]))

    def test_calendar_card(self):
        """Die Karte steht auch dann da, wenn der Bericht scheitert. Ein Klick öffnet den Bericht nur, solange der
        Verlauf so weit reicht."""
        catalog = (ROOT / "app" / "static" / "i18n" / "de.json").read_text(encoding="utf-8")
        day = {"synced_pct": 100, "holdover_pct": 0, "coverage_pct": 100, "max_offset_s": 1e-4}
        days = {"days": [{"day": "2026-11-08", **day}, {"day": "2026-11-09", **day}, {"day": "2026-11-10", **day}],
                "first_day": "2026-11-08", "today": "2026-11-11", "report_from": "2026-11-09"}
        out = self.run_js(f"""
const P = Element.prototype;
const append = P.append;
P.append = function (...nodes) {{ append.apply(this, nodes); for (const n of nodes) if (n && typeof n === "object") n.parent = this; }};
P.addEventListener = function (type, fn) {{ ((this.handlers ??= {{}})[type] ??= []).push(fn); }};
P.closest = function (sel) {{ let n = this; while (n && !(n.attrs && sel.slice(1, -1) in n.attrs)) n = n.parent; return n || null; }};
const i18n = await import(JS + "/i18n.js");
i18n._setCatalogs({{ de: {catalog} }}, "de");
const page = await import(JS + "/pages/report.js");
const days = {json.dumps(days)};
const urls = [];
const answer = (key, url) => {{ urls.push(url); return url === "/api/history/days" ? days : undefined; }};
const nodes = page.render(ctx({{ data: answer, dataError: () => ({{ status: 500, code: "INTERNAL", message: "kaputt" }}) }}));
const click = (day) => {{
  window.location.hash = "#/system/bericht";
  const cell = withAttr(nodes, "data-day", day)[0];
  for (let n = cell; n; n = n.parent) for (const fn of n.handlers?.click || []) fn({{ target: cell }});
  return [window.location.hash, text(withAttr(nodes, "class", "kalender-status"))];
}};
const waiting = page.render(ctx({{ data: (key, url) => url === "/api/history/days" ? undefined : null }}));
console.log(JSON.stringify({{ old: click("2026-11-08"), fresh: click("2026-11-10"), urls, waiting: text(waiting) }}));
""")
        self.assertEqual(out["old"][0], "#/system/bericht")
        self.assertIn("nur noch die Tageswerte", out["old"][1])
        self.assertEqual(out["fresh"], ["#/system/bericht?von=2026-11-10&bis=2026-11-10", ""])
        self.assertIn("/api/history/days", out["urls"])
        self.assertIn("Lade Jahreskalender", out["waiting"])

    def test_calendar_asks_again_after_first_start(self):
        """Leerer Kalender trotz älterem Verlauf: Der Server rechnet noch. Die Seite fragt mit wachsendem Abstand
        nach, bis Tage da sind – und nur, solange die Karte zu sehen ist."""
        catalog = (ROOT / "app" / "static" / "i18n" / "de.json").read_text(encoding="utf-8")
        out = self.run_js(f"""
const i18n = await import(JS + "/i18n.js");
i18n._setCatalogs({{ de: {catalog} }}, "de");
const timers = [];
globalThis.setTimeout = (fn, ms) => {{ timers.push([fn, ms]); return timers.length; }};
let shown = true;
document.querySelector = (sel) => (sel === ".kalender-card" && shown ? {{}} : null);
const page = await import(JS + "/pages/report.js");
const empty = {{ days: [], first_day: null, today: "2026-11-11", report_from: "2026-11-09" }};
const day = {{ day: "2026-11-10", synced_pct: 100, holdover_pct: 0, coverage_pct: 100, max_offset_s: 1e-4 }};
let days = empty, expired = 0;
const c = ctx({{ data: (key, url) => (url === "/api/history/days" ? days : null), expire: (key) => {{ expired += key === "history-days"; }} }});
const waits = [];
const draw = () => {{ const n = timers.length; page.render(c); page.render(c); return timers.slice(n).map((x) => x[1]); }};
const fire = () => timers[timers.length - 1][0]();
waits.push(draw()); fire(); waits.push(draw()); fire(); waits.push(draw());
const asked = expired;
shown = false; fire();                                    // andere Seite: nicht mehr fragen
const gone = expired;
shown = true; waits.push(draw());                         // zurück: wieder von vorn
document.hidden = true; fire(); const hidden = expired; document.hidden = false;
days = {{ ...empty, days: [day], first_day: day.day }}; fire();
waits.push(draw());                                       // Tage da: Ruhe
days = {{ ...empty, report_from: "2026-11-11" }}; waits.push(draw());   // neue Installation: nichts zu rechnen
days = {{ ...empty, report_from: null }}; waits.push(draw());
console.log(JSON.stringify({{ waits, asked, gone, hidden }}));
""")
        self.assertEqual(out["waits"], [[5000], [10000], [20000], [5000], [], [], []])
        self.assertEqual((out["asked"], out["gone"], out["hidden"]), (2, 2, 2))

    def test_urteil_in_einem_satz(self):
        """Ein Satz unter der Überschrift: gut, schlecht oder zu wenig Daten. 99,96 % steht nie als 100 % da."""
        catalog = (ROOT / "app" / "static" / "i18n" / "de.json").read_text(encoding="utf-8")
        out = self.run_js(f"""
const i18n = await import(JS + "/i18n.js");
i18n._setCatalogs({{ de: {catalog} }}, "de");
const page = await import(JS + "/pages/report.js");
const make = (values, extra = {{}}) => ({{ samples: 9, coverage_pct: 100, max_offset_s: 22e-6, start: 0, end: 7 * 86400, days: values.length,
  from: "2026-12-15", to: "2026-12-21",
  days_detail: values.map((v, i) => ({{ day: `2026-12-${{15 + i}}`, synced_pct: v, coverage_pct: v === null ? 0 : 100 }})),
  band: values.map((v, i) => ({{ day: `2026-12-${{15 + i}}`, start: i * 86400, states: "gg" }})), thresholds: {{ within: [0.001, 0.01] }}, ...extra }});
const say = (values, extra) => page.verdictText(make(values, extra));
const full = [100, 100, 100, 100, 100, 100, 100];
const nodes = page.render(ctx({{ data: (key) => (key === "report" ? make([100, 100, 99.96, 99.999, 100, 91, null]) : null) }}));
const sparse = make([100, 100]);
sparse.days_detail[0].coverage_pct = 19;
const thin = page.render(ctx({{ data: (key) => (key === "report" ? sparse : null) }}));
console.log(JSON.stringify({{ thin: withAttr(thin, "class", "bericht-band-pct").map(text), good: say(full), nearly: say([100, 99.5]), noMax: say(full, {{ max_offset_s: null }}),
  bad: say([100, 98, 100, 100, 100, 91, 100]), one: say([100, 100, 100, 100, 100, 91, 100]), single: say([91]),
  gaps: say([100, 100, 100, 100, null]), little: say(full, {{ coverage_pct: 12 }}), empty: say(full, {{ samples: 0 }}), blank: say([null, null]),
  pcts: withAttr(nodes, "class", "bericht-band-pct").map(text), head: text(withAttr(nodes, "class", "bericht-verdict")),
  within: i18n.t("pages.report.chart_offset_sub") }}));
""")
        nb = "\u00a0"
        self.assertEqual(out["good"], "Durchgehend synchron, nie mehr als 22 µs daneben.")
        self.assertEqual(out["nearly"], "Fast durchgehend synchron, nie mehr als 22 µs daneben.")
        self.assertEqual(out["noMax"], "Durchgehend synchron.")
        self.assertEqual(out["bad"], f"An 2 von 7 Tagen nicht durchgehend synchron, am schlechtesten am 20.12. (91{nb}%).")
        self.assertEqual(out["one"], f"An einem von 7 Tagen nicht durchgehend synchron: am 20.12. (91{nb}%).")
        self.assertEqual(out["single"], f"Nicht durchgehend synchron (91{nb}%).")
        self.assertEqual(out["gaps"], "Durchgehend synchron, nie mehr als 22 µs daneben. Ein Tag ohne genug Daten.")
        for key in ("little", "empty", "blank"):
            self.assertEqual(out[key], "Zu wenig Daten für ein Urteil.")
        self.assertEqual(out["pcts"], [f"100{nb}%", f"100{nb}%", f"99,96{nb}%", f"99,99{nb}%", f"100{nb}%", f"91{nb}%", "–"])
        self.assertIn("An einem von 7 Tagen", out["head"])
        self.assertEqual(out["thin"], ["–", f"100{nb}%"], "kein Prozentwert bei zu wenig Aufzeichnung")
        self.assertRegex(out["within"], "1 ms ist sehr gut.*10 ms für Heimgeräte gut", "Linien erklärt der Untertitel")

    def test_render(self):
        catalog = (ROOT / "app" / "static" / "i18n" / "de.json").read_text(encoding="utf-8")
        out = self.run_js(f"""
const i18n = await import(JS + "/i18n.js");
i18n._setCatalogs({{ de: {catalog} }}, "de");
const page = await import(JS + "/pages/report.js");
const data = {json.dumps(self.data)};
const nodes = page.render(ctx({{ data: () => data }}));
const loading = page.render(ctx());
const failed = page.render(ctx({{ dataError: () => ({{ status: 400, code: "VALIDATION", message: "bis liegt vor von" }}) }}));
console.log(JSON.stringify({{ text: text(nodes), loading: text(loading), failed: text(failed),
  bands: withAttr(nodes, "class", "bericht-band-row").length, charts: withAttr(nodes, "viewBox", "0 0 ").length,
  csv: withAttr(nodes, "href", "/api/v1/history?format=csv").map((n) => n.attrs.href) }}));
""")
        text = out["text"]
        for word in ("Kennzahlen", "Synchron", "Innerhalb 1 ms", "P99", "Holdover", "Neustarts", "GPS verfügbar",
                     "Zustand je Tag", "Werte je Tag", "Quellen", "Ereignisse", "CSV herunterladen"):
            self.assertIn(word, text)
        self.assertEqual(out["bands"], 7)
        self.assertEqual(out["charts"], 1)
        self.assertEqual(out["csv"], [f"/api/v1/history?format=csv&step=3600&von={self.data['from']}&bis={self.data['to']}"])
        self.assertNotRegex(text, r"\d\.\d+ (?:s|ms)\b")            # deutsches Komma
        self.assertNotIn("192.168.20.17", text)
        self.assertIn("Bericht wird berechnet", out["loading"])
        self.assertIn("bis liegt vor von", out["failed"])
        self.assertIn("Jahreskalender", text)
        self.assertIn("Jahreskalender", out["failed"])
