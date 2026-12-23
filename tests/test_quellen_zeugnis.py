"""Quellen-Zeugnis (1.14): Auswertung je Quelle über 7/30 Tage, Hinweise, API und Dashboard-Bausteine.

* history: Zähler je Quelle im 5-Minuten-Punkt (SOURCE_COUNTS), source_buckets aus SQLite und im Speicher gleich.
* sourcereport: Erreichbarkeit, Anteile, Versatz gegen den Median aller Netzquellen, IQR, Lücken, Note,
  Pool-Gruppen, Zwischenspeicher (stündlich), Leerzustand „noch keine Daten, erste Auswertung nach 1 h“.
* Abnahme: Replay mit einer um +5 ms verstellten Quelle – das Zeugnis markiert sie und ein Hinweis erscheint.
* insights: hoher Falseticker-Anteil, systematischer Versatz, geringe Erreichbarkeit, nur eine Netzquelle.
* HTTP: GET /api/v1/sources/report mit Recht read; summary-Schlüssel 403; days nur 7 oder 30.
* Antwortzeit: 30-Tage-Verlauf ohne Zwischenspeicher (großzügige Grenze für CI), mit unter 20 ms.
"""

import base64
import http.client
import json
import os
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
import history  # noqa: E402
import insights  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import sourcereport  # noqa: E402
import store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "ui"))
import seed_zeugnis  # noqa: E402

NOW = 1_790_000_000
SHIFTED = "198.51.100.7"


def point(t, sources):
    return {"t": t, "offset": 1e-6, "sources": sources}


def net(o, s="+", **extra):
    return {"o": o, "s": s, "k": "^", "j": 1e-5, **extra}


def memory_history(samples):
    hist = history.History(None)
    for sample in samples:
        hist.add(sample)
    return hist


def report_from(samples, days=7, now=NOW):
    return sourcereport.compute(memory_history(samples).source_buckets(now - days * 86400, now), days, now)


def steady(hours, step=60, extra=None, now=NOW):
    """Drei gute Netzquellen und optional mehr, `hours` Stunden lang."""
    out = []
    for i in range(int(hours * 3600 / step)):
        t = now - int(hours * 3600) + i * step
        sources = {"a": net(0.0001, "*"), "b": net(-0.0001), "c": net(0.0)}
        if extra:
            sources.update(extra(i, t))
        out.append(point(t, sources))
    return out


class RollupCountsTest(unittest.TestCase):
    def test_counts_per_source(self):
        chunk = [point(300 + i * 10, {"a": net(0.001, "*" if i < 6 else "x"),
                                      "b": net(0.0, "?", n=1) if i < 4 else net(0.002, "~")})
                 for i in range(10)]
        merged = history._rollup_point(chunk)
        a, b = merged["sources"]["a"], merged["sources"]["b"]
        self.assertEqual((a["c"], a["m"], a["a"], a["f"]), (10, 10, 6, 4))
        self.assertNotIn("p", a)
        self.assertEqual((b["c"], b["m"], b["u"]), (10, 6, 6))
        self.assertIn("z", merged)

    def test_single_point_is_not_mutated(self):
        sample = point(300, {"a": net(0.001)})
        before = json.dumps(sample, sort_keys=True)
        merged = history._rollup_point([sample])
        self.assertEqual(json.dumps(sample, sort_keys=True), before)
        self.assertEqual(merged["sources"]["a"]["c"], 1)

    def test_backup_keeps_counts(self):
        merged = history._rollup_point([point(300 + i, {"a": net(0.001, "*")}) for i in range(3)])
        text = history._dumps(merged)
        self.assertTrue(backup._sample_ok(json.loads(text)), text)
        self.assertEqual(backup.sample_json(text), text)
        self.assertLessEqual(set(history.SOURCE_COUNTS.values()) | {"c", "m"}, backup._SAMPLE_SOURCE)


class SourceBucketsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        store.close_all()
        self.tmp.cleanup()

    def test_sqlite_equals_memory_and_sees_pending(self):
        samples = steady(2, step=30)
        hist = history.History(None, path=os.path.join(self.tmp.name, "history.json.gz"))
        self.assertEqual(hist.backend, "sqlite")
        for sample in samples[:-20]:
            hist.add(sample)
        hist.save(force=True)
        for sample in samples[-20:]:
            hist.add(sample)   # noch im Puffer
        rows = hist.source_buckets(NOW - 86400, NOW)
        mem = memory_history(samples).source_buckets(NOW - 86400, NOW)
        self.assertEqual([b for b, _ in rows], [b for b, _ in mem])
        for (b1, s1), (b2, s2) in zip(rows, mem):
            for name in s2:
                self.assertEqual({k: s1[name].get(k) for k in ("c", "m", "a", "p")},
                                 {k: s2[name].get(k) for k in ("c", "m", "a", "p")}, (b1, name))
        report = sourcereport.compute(rows, 7, NOW)
        self.assertEqual(report["status"], "ok")
        # Pufferpunkte zählen mit: das letzte Fenster ist dabei.
        self.assertEqual(rows[-1][0], (NOW - 30) // 300)


class ComputeTest(unittest.TestCase):
    def test_empty_without_history(self):
        for samples in ([], steady(0.5)):
            report = report_from(samples)
            self.assertEqual(report["status"], "empty")
            self.assertEqual(report["message"], "noch keine Daten, erste Auswertung nach 1 h")
            self.assertEqual(report["sources"], [])
            self.assertEqual(insights.source_report_insights(report), [])

    def test_shifted_source_is_marked(self):
        """Abnahme: Replay mit einer um +5 ms verstellten Quelle."""
        samples = steady(24, extra=lambda i, t: {SHIFTED: net(0.005 + (i % 3) * 1e-5, "x")})
        report = report_from(samples)
        src = {s["name"]: s for s in report["sources"]}
        bad = src[SHIFTED]
        self.assertAlmostEqual(bad["offset_median_s"], 0.005, delta=5e-5)
        self.assertEqual(bad["falseticker_pct"], 100.0)
        self.assertGreaterEqual(bad["grade"], 4)
        self.assertIn("offset", bad["flags"])
        self.assertIn("falseticker", bad["flags"])
        for name in ("a", "b", "c"):
            self.assertLessEqual(src[name]["grade"], 2, src[name])
            self.assertLessEqual(abs(src[name]["offset_median_s"]), 0.00025)
        hints = insights.source_report_insights(report)
        keys = {h["key"] for h in hints}
        self.assertIn(f"report_offset:{SHIFTED}", keys)
        self.assertIn(f"report_falseticker:{SHIFTED}", keys)
        offset_hint = next(h for h in hints if h["key"] == f"report_offset:{SHIFTED}")
        self.assertEqual(offset_hint["level"], "info")
        self.assertRegex(offset_hint["text"], r"\+5(,\d+)? ms")
        self.assertTrue(all(h["action"] == "sources" for h in hints))
        self.assertFalse(any(k.endswith((":a", ":b", ":c")) for k in keys))

    def test_bad_report_alone_keeps_verdict_good(self):
        """Ein schlechtes Zeugnis (Versatz, Falseticker, Erreichbarkeit unter 50 %) färbt Ampel und Urteil nicht."""
        import summary
        report = {"status": "ok", "days": 7, "tolerance_s": 0.001, "net_sources": 1, "sources": [
            {"name": "X", "kind": "net", "enough_data": True, "falseticker_pct": 60.0, "offset_median_s": 0.02,
             "reach_pct": 10.0, "gaps": 40}]}
        hints = insights.source_report_insights(report)
        self.assertEqual({h["key"] for h in hints},
                         {"report_falseticker:X", "report_offset:X", "report_reach:X", "report_single_source"})
        self.assertTrue(all(h["level"] == "info" for h in hints), hints)
        tracking = {"synchronised": True, "stratum": 2}
        self.assertEqual(summary.overall(tracking, hints), ("good", "good", 0))

    def test_seeded_replay(self):
        """Der Verlauf des Rundgangs (seed_zeugnis.py): +5 ms markiert, nachts unerreichbare Quelle mit Lücken."""
        samples = seed_zeugnis.samples(7, NOW)
        report = report_from(samples)
        src = {s["name"]: s for s in report["sources"]}
        self.assertAlmostEqual(src[SHIFTED]["offset_median_s"], 0.005, delta=0.0003)
        self.assertEqual(src[SHIFTED]["grade"], 5)
        night = src["203.0.113.9"]
        self.assertAlmostEqual(night["reach_pct"], 100 * 19 / 24, delta=1.5)
        self.assertGreaterEqual(night["gaps"], 6)
        self.assertEqual(night["longest_gap_s"], 5 * 3600)
        self.assertIn("reach", night["flags"])
        self.assertEqual(src["GPS"]["kind"], "refclock")
        self.assertEqual(src["GPS"]["selected_pct"], 100.0)
        self.assertTrue(report["majority"])
        keys = {h["key"] for h in insights.source_report_insights(report)}
        self.assertIn("report_reach:203.0.113.9", keys)
        self.assertNotIn("report_single_source", keys)

    def test_two_sources_no_deviation(self):
        samples = []
        for i in range(120):
            samples.append(point(NOW - 7200 + i * 60, {"a": net(0.0), "b": net(0.005)}))
        report = report_from(samples)
        for src in report["sources"]:
            self.assertIsNone(src["offset_median_s"])
            self.assertEqual(src["offset_points"], 0)
        self.assertFalse(report["majority"])

    def test_single_net_source_hint(self):
        samples = [point(NOW - 7200 + i * 60, {"a": net(0.0, "*"), "GPS": {"o": 0.03, "s": "-", "k": "#"}})
                   for i in range(120)]
        report = report_from(samples)
        self.assertEqual(report["net_sources"], 1)
        hints = insights.source_report_insights(report)
        single = [h for h in hints if h["key"] == "report_single_source"]
        self.assertEqual(len(single), 1)
        self.assertEqual(single[0]["title"], "Nur eine Netzquelle: Fehler fallen nicht auf")
        gps = next(s for s in report["sources"] if s["name"] == "GPS")
        self.assertIsNone(gps["offset_median_s"])   # gegen eine einzelne Netzquelle wird nicht verglichen
        self.assertFalse(any(h["key"].endswith(":GPS") for h in hints))  # Hinweise nur für Netzquellen

    def test_three_net_sources_one_shifted(self):
        """Genau drei Netzquellen, eine um +5 ms verstellt: nur sie wird markiert, die beiden guten nicht."""
        samples = [point(NOW - 86400 + i * 60, {"a": net(0.0001, "*"), "b": net(-0.0001),
                                                 "X": net(0.005, "x")}) for i in range(1440)]
        report = report_from(samples)
        src = {s["name"]: s for s in report["sources"]}
        self.assertAlmostEqual(src["X"]["offset_median_s"], 0.0049, delta=1e-4)
        self.assertIn("offset", src["X"]["flags"])
        for name in ("a", "b"):
            self.assertLessEqual(src[name]["grade"], 2, src[name])
            self.assertNotIn("offset", src[name]["flags"])
            self.assertLessEqual(abs(src[name]["offset_median_s"]), 0.00025)
        keys = {h["key"] for h in insights.source_report_insights(report)}
        self.assertEqual(keys, {"report_offset:X", "report_falseticker:X"})

    def test_refclock_against_single_net_source(self):
        """GPS und eine Netzquelle mit asymmetrischem Weg: kein Versatz, keine schlechtere Note für das GPS."""
        samples = [point(NOW - 86400 + i * 60, {"a": net(0.003), "GPS": {"o": 1e-6, "s": "*", "k": "#"}})
                   for i in range(1440)]
        src = {s["name"]: s for s in report_from(samples)["sources"]}
        self.assertIsNone(src["GPS"]["offset_median_s"])
        self.assertIsNone(src["a"]["offset_median_s"])
        self.assertEqual(src["GPS"]["grade"], 1)

    def test_refclock_offset_shown_not_graded(self):
        """PPS stellt die Uhr, die Netzquellen liegen gemeinsam 1,5 ms daneben: Versatz sichtbar, Note bleibt gut."""
        samples = [point(NOW - 86400 + i * 60, {
            "A": net(-0.0015), "B": net(-0.0014), "C": net(-0.0016), "D": net(-0.0015),
            "PPS": {"o": 1e-7, "s": "*", "k": "#"}}) for i in range(1440)]
        src = {s["name"]: s for s in report_from(samples)["sources"]}
        pps = src["PPS"]
        self.assertAlmostEqual(pps["offset_median_s"], 0.0015, delta=1e-4)
        self.assertFalse(pps["offset_graded"])
        self.assertEqual(pps["grade"], 1)
        self.assertNotIn("offset", pps["flags"])
        self.assertTrue(src["A"]["offset_graded"])
        # Streuung gegen das Netz zählt bei der Referenzuhr ebenfalls nicht.
        rows = [(b, {"A": net(0.0), "B": net(0.0), "C": net(0.0),
                     "PPS": {"o": 0.02 if b % 2 else -0.02, "s": "*", "k": "#"}}) for b in range(48)]
        pps = next(s for s in sourcereport.compute(rows, 7, NOW)["sources"] if s["name"] == "PPS")
        self.assertGreater(pps["offset_iqr_s"], 0.005)
        self.assertEqual((pps["grade"], pps["flags"]), (1, []))

    def test_removed_source_no_hint(self):
        """Eine entfernte Quelle steht noch im Zeugnis, bekommt aber keinen Hinweis mehr."""
        report = report_from(steady(24, extra=lambda i, t: {SHIFTED: net(0.005, "x")} if i < 720 else {}))
        keys = {h["key"] for h in insights.source_report_insights(report)}
        self.assertIn(f"report_offset:{SHIFTED}", keys)
        self.assertTrue(any(s["name"] == SHIFTED for s in report["sources"]))
        self.assertEqual(insights.source_report_insights(report, {"a", "b", "c"}), [])
        keys = {h["key"] for h in insights.source_report_insights(report, {"a", "b", "c", SHIFTED})}
        self.assertIn(f"report_offset:{SHIFTED}", keys)

    def test_bad_counters_from_backup(self):
        """Text, negative, bool- und Unendlich-Zähler (z. B. aus einer Sicherung) brechen die Auswertung nicht ab."""
        bad = ({"m": "x", "a": "7"}, {"m": -5, "a": -1, "p": True}, {"m": float("inf"), "f": "1"},
               {"m": [1], "u": {"x": 1}})
        rows = []
        for b in range(40):
            entries = {"a": net(0.0001, c=30, m=30, a=30), "b": net(-0.0001, c=30, m=30, p=30),
                       "c": net(0.0, c=30, m=30, p=30), "d": net(0.0, c=30, **bad[b % len(bad)])}
            rows.append((b, entries))
        report = sourcereport.compute(rows, 7, NOW)
        src = {s["name"]: s for s in report["sources"]}
        self.assertEqual(src["a"]["selected_pct"], 100.0)
        self.assertEqual(src["d"]["reach_pct"], 0.0)
        for key in ("selected_pct", "combined_pct", "falseticker_pct", "unusable_pct"):
            self.assertEqual(src["d"][key], 0.0)

    def test_gaps_and_absent_windows(self):
        # Quelle d fehlt in zwei Stunden ganz (nicht in den Messpunkten) und ist eine Stunde ohne Messung.
        def extra(i, t):
            hour = i // 60
            if hour in (2, 3):
                return {}
            if hour == 5:
                return {"d": net(0.0, "?", n=1)}
            return {"d": net(0.0)}
        report = report_from(steady(8, extra=extra))
        d = next(s for s in report["sources"] if s["name"] == "d")
        self.assertEqual(d["gaps"], 2)
        self.assertAlmostEqual(d["longest_gap_s"], 7200, delta=300)  # Fenstergrenzen
        self.assertAlmostEqual(d["reach_pct"], 62.5, delta=1.5)
        self.assertAlmostEqual(d["hours"], 8.0, delta=0.1)

    def test_legacy_rollup_rows(self):
        """5-Minuten-Punkte von vor 1.14 (ohne Zähler) zählen mit Zustand und Offset."""
        rows = []
        for b in range(24):
            rows.append((b, {"a": {"o": 0.0001, "s": "*", "k": "^"}, "b": {"o": -0.0001, "s": "+", "k": "^"},
                             "c": {"o": 0.0, "s": "+", "k": "^"},
                             "x": {"o": None if b % 4 == 0 else 0.004, "s": "x", "k": "^"}}))
        report = sourcereport.compute(rows, 7, NOW)
        x = next(s for s in report["sources"] if s["name"] == "x")
        self.assertEqual(x["reach_pct"], 75.0)
        self.assertEqual(x["falseticker_pct"], 100.0)
        self.assertAlmostEqual(x["offset_median_s"], 0.004)
        a = next(s for s in report["sources"] if s["name"] == "a")
        self.assertEqual(a["selected_pct"], 100.0)

    def test_garbage_is_ignored(self):
        rows = [(b, {"a": net(0.0, c=10, m=99, a=-5), "b": "kaputt", "c": net(float("nan"))}) for b in range(20)]
        report = sourcereport.compute(rows, 7, NOW)
        a = next(s for s in report["sources"] if s["name"] == "a")
        self.assertEqual(a["reach_pct"], 100.0)
        self.assertEqual(a["selected_pct"], 0.0)
        c = next(s for s in report["sources"] if s["name"] == "c")
        self.assertEqual(c["reach_pct"], 0.0)

    def test_grade_rules(self):
        base = {"reach_pct": 100.0, "falseticker_pct": 0.0, "unusable_pct": 0.0, "offset_median_s": 0.0,
                "offset_iqr_s": 0.0, "gaps": 0}
        self.assertEqual(sourcereport.grade(base, 7), (1, []))
        cases = [({"reach_pct": 98.0}, 2, []), ({"reach_pct": 90.0}, 3, ["reach"]), ({"reach_pct": 40.0}, 5, ["reach"]),
                 ({"falseticker_pct": 10.0}, 3, ["falseticker"]), ({"unusable_pct": 30.0}, 3, ["jitter"]),
                 ({"offset_median_s": -0.0005}, 2, []), ({"offset_median_s": 0.002}, 4, ["offset"]),
                 ({"offset_median_s": 0.02}, 5, ["offset"]), ({"offset_iqr_s": 0.006}, 3, ["spread"]),
                 ({"gaps": 20}, 3, ["gaps"]), ({"offset_median_s": None, "offset_iqr_s": None}, 1, [])]
        for change, note, flags in cases:
            with self.subTest(change=change):
                self.assertEqual(sourcereport.grade({**base, **change}, 7), (note, flags))

    def test_median(self):
        for values, expected in (([1, 2, 3], 2), ([1, 2, 3, 10], 2.5), ([5], 5), ([0, 4, 1, 3, 2], 2)):
            self.assertEqual(sourcereport._median(values), expected)

    def test_median_without(self):
        for values, own in (([1, 2, 3], 2), ([1, 2, 3, 10], 10), ([5, 5, 5, 6], 5), ([0, 1, 2, 3, 4], 0)):
            ordered = sorted(values)
            rest = list(ordered)
            rest.remove(own)
            self.assertEqual(sourcereport._median_without(ordered, own), sourcereport._median(rest))


class DecorateAndCacheTest(unittest.TestCase):
    def setUp(self):
        sourcereport.reset()

    def tearDown(self):
        sourcereport.reset()

    def test_pool_groups(self):
        names = {"192.0.2.21": "pool.example.org", "192.0.2.22": "pool.example.org", "192.0.2.1": "ntp.example.net"}
        report = report_from(seed_zeugnis.samples(1, NOW))
        out = sourcereport.decorate(report, names.get, {"pool.example.org"})
        groups = out["groups"]
        self.assertEqual(groups, [{"name": "pool.example.org", "members": ["192.0.2.21", "192.0.2.22"]}])
        by = {s["name"]: s for s in out["sources"]}
        self.assertEqual(by["192.0.2.1"]["hostname"], "ntp.example.net")
        self.assertIsNone(by["192.0.2.1"]["group"])
        self.assertIsNone(by["GPS"]["hostname"])
        # Geteilter Name ohne Eintrag als Pool gruppiert trotzdem; ein einzelner nicht.
        shared = sourcereport.decorate(report_from(seed_zeugnis.samples(1, NOW)), names.get, set())
        self.assertEqual([g["name"] for g in shared["groups"]], ["pool.example.org"])

    def test_cache_hourly(self):
        hist = memory_history(steady(3))
        calls = []
        original = hist.source_buckets
        hist.source_buckets = lambda lo, hi: calls.append(1) or original(lo, hi)
        first = sourcereport.build(hist, 7, now=NOW, names=lambda n: None, pools=set())
        self.assertFalse(first["cached"])
        started = time.perf_counter()
        second = sourcereport.build(hist, 7, now=NOW, names=lambda n: None, pools=set())
        self.assertLess(time.perf_counter() - started, 0.02)
        self.assertTrue(second["cached"])
        self.assertEqual(len(calls), 1)
        self.assertIsNotNone(sourcereport.cached(7))
        self.assertIsNone(sourcereport.cached(30))
        with mock.patch.object(sourcereport.time, "monotonic", return_value=time.monotonic() + 3601):
            self.assertFalse(sourcereport.build(hist, 7, now=NOW, names=lambda n: None, pools=set())["cached"])
        self.assertEqual(len(calls), 2)

    def test_empty_rechecked_sooner(self):
        hist = memory_history([])
        sourcereport.build(hist, 7, now=NOW, names=lambda n: None, pools=set())
        with mock.patch.object(sourcereport.time, "monotonic", return_value=time.monotonic() + 301):
            self.assertFalse(sourcereport.build(hist, 7, now=NOW, names=lambda n: None, pools=set())["cached"])

    def test_warm_in_background(self):
        hist = memory_history(steady(2, now=int(time.time())))
        sourcereport.warm(hist)
        for _ in range(100):
            if sourcereport.cached(7):
                break
            time.sleep(0.02)
        self.assertEqual(sourcereport.cached(7)["status"], "ok")

    def test_warm_never_raises(self):
        class Broken:
            def source_buckets(self, lo, hi):
                raise RuntimeError("kaputt")
        sourcereport.warm(Broken())
        for _ in range(100):
            if not sourcereport._WARMING.is_set():
                break
            time.sleep(0.02)
        self.assertIsNone(sourcereport.cached(7))

    def test_warm_waits_after_failure(self):
        """Nach einem Fehlschlag nicht in jedem Messtakt neu rechnen, erst nach der Sperrfrist."""
        calls = []

        class Broken:
            def source_buckets(self, lo, hi):
                calls.append(1)
                raise RuntimeError("kaputt")

        def settle():
            for _ in range(100):
                if not sourcereport._WARMING.is_set():
                    return
                time.sleep(0.02)

        with mock.patch("builtins.print"):
            for _ in range(3):
                sourcereport.warm(Broken())
                settle()
            self.assertEqual(len(calls), 1)
            later = time.monotonic() + sourcereport.EMPTY_CACHE_SECONDS + 1
            with mock.patch.object(sourcereport.time, "monotonic", return_value=later):
                sourcereport.warm(Broken())
                settle()
        self.assertEqual(len(calls), 2)
        sourcereport.reset()
        self.assertEqual(sourcereport._STATE["failed_until"], 0.0)

    def test_reset_during_compute_not_overwritten(self):
        """Läuft beim Einspielen einer Sicherung gerade eine Auswertung, legt sie den alten Stand nicht ab."""
        hist = memory_history(steady(3))
        original = hist.source_buckets

        def slow(lo, hi):
            sourcereport.reset()   # Sicherung eingespielt, während die Auswertung liest
            return original(lo, hi)
        hist.source_buckets = slow
        out = sourcereport.build(hist, 7, now=NOW, names=lambda n: None, pools=set())
        self.assertEqual(out["status"], "ok")
        self.assertIsNone(sourcereport.cached(7))
        hist.source_buckets = original
        sourcereport.build(hist, 7, now=NOW, names=lambda n: None, pools=set())
        self.assertIsNotNone(sourcereport.cached(7))

    def test_parse_days(self):
        self.assertEqual(sourcereport.parse_days(None), 7)
        self.assertEqual(sourcereport.parse_days("30"), 30)
        for bad in ("8", "x", "-7", "7.5"):
            self.assertIsNone(sourcereport.parse_days(bad))
        with self.assertRaises(ValueError):
            sourcereport.build(memory_history([]), 8)

    def test_status_uses_cache_only(self):
        with mock.patch.object(sourcereport, "build", side_effect=AssertionError("rechnet")):
            self.assertEqual(server._report_insights(), [])
        report = report_from(steady(24, extra=lambda i, t: {SHIFTED: net(0.005, "x")}))
        with sourcereport._CACHE_LOCK:
            sourcereport._CACHE[7] = (time.monotonic(), report)
        keys = {h["key"] for h in server._report_insights()}
        self.assertIn(f"report_offset:{SHIFTED}", keys)
        # Nur Quellen, die chrony gerade kennt; meldet chrony keine, wird nicht gefiltert.
        current = [{"name": n} for n in ("a", "b", "c")]
        self.assertEqual(server._report_insights(current), [])
        keys = {h["key"] for h in server._report_insights(current + [{"name": SHIFTED}])}
        self.assertIn(f"report_offset:{SHIFTED}", keys)
        self.assertIn(f"report_offset:{SHIFTED}", {h["key"] for h in server._report_insights([])})


class PerformanceTest(unittest.TestCase):
    """30 Tage im Abstand von 10 s, sechs Quellen. Die Grenze für die Auswertung ohne Zwischenspeicher ist hier
    großzügig (CI-Rechner schwanken); den Wert auf dem Referenzsystem misst docs/messblatt-pi.md (Abschnitt 6)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.hist = history.History(None, path=os.path.join(cls.tmp.name, "history.json.gz"))
        now = int(time.time())
        rows = []
        names = ["192.0.2.%d" % i for i in range(1, 6)]
        for i in range(30 * 8640):
            t = now - 30 * 86400 + i * 10
            sources = {name: {"o": 0.005 if k == 2 else 1e-4 * (i % 7 - 3), "s": "x" if k == 2 else "+", "k": "^"}
                       for k, name in enumerate(names)}
            sources["GPS"] = {"o": 2e-6, "s": "*", "k": "#"}
            rows.append((t, history._dumps({"t": t, "offset": 1e-6, "sources": sources})))
        with store.transaction(cls.hist.db_path) as conn:
            conn.executemany("INSERT INTO samples(t, json) VALUES(?, ?)", rows)
        history._backfill_rollup(cls.hist.db_path)

    @classmethod
    def tearDownClass(cls):
        store.close_all()
        cls.tmp.cleanup()
        sourcereport.reset()

    def test_thirty_days(self):
        sourcereport.reset()
        started = time.perf_counter()
        report = sourcereport.build(self.hist, 30, names=lambda n: None, pools=set())
        uncached = time.perf_counter() - started
        started = time.perf_counter()
        again = sourcereport.build(self.hist, 30, names=lambda n: None, pools=set())
        cached = time.perf_counter() - started
        self.assertEqual(report["status"], "ok")
        self.assertGreater(report["coverage_pct"], 99)
        self.assertTrue(again["cached"])
        self.assertLess(uncached, 3.0)
        self.assertLess(cached, 0.02)
        shifted = next(s for s in report["sources"] if s["name"] == "192.0.2.3")
        self.assertIn("offset", shifted["flags"])


class ReportHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.object(server, "HISTORY", memory_history(steady(3, now=int(time.time())))),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": "geheim123"}),
        ]
        for patch in cls.patches:
            patch.start()
        os.environ.pop("WEB_READONLY", None)
        sourcereport.reset()
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.summary_key = apikeys.create("Andere Instanz", "summary")[1]
        cls.read_key = apikeys.create("Lesen", "read")[1]

    @classmethod
    def tearDownClass(cls):
        stop_http_server(cls.httpd)
        for patch in reversed(cls.patches):
            patch.stop()
        store.close_all()
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        sourcereport.reset()
        cls.tmp.cleanup()

    def request(self, path, token=None, basic=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if basic:
            headers["Authorization"] = "Basic " + base64.b64encode(b"admin:geheim123").decode()
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            return resp.status, json.loads(raw)
        except ValueError:
            return resp.status, raw

    def test_read_key_and_login(self):
        for path in ("/api/v1/sources/report", "/api/sources/report?days=30"):
            status, payload = self.request(path, self.read_key)
            self.assertEqual(status, 200, payload)
            self.assertEqual(payload["status"], "ok")
            self.assertIn(payload["days"], (7, 30))
            self.assertLessEqual(set(next(e for e in apiv1.ENDPOINTS if e["path"] == "/sources/report")
                                     ["response_keys"]), set(payload))
        self.assertEqual(self.request("/api/v1/sources/report", basic=True)[0], 200)

    def test_summary_key_forbidden(self):
        status, payload = self.request("/api/v1/sources/report", self.summary_key)
        self.assertEqual(status, 403)
        self.assertIn("summary", payload.get("error", ""))

    def test_without_login_401_and_bad_days(self):
        self.assertEqual(self.request("/api/v1/sources/report")[0], 401)
        status, payload = self.request("/api/v1/sources/report?days=8", self.read_key)
        self.assertEqual(status, 400)
        self.assertIn("7 oder 30", payload["error"])

    def test_scope_and_description(self):
        self.assertEqual(apiv1.required_scope("GET", "/api/v1/sources/report"), "read")
        self.assertEqual(apiv1.resolve("/api/v1/sources/report"), "/api/sources/report")
        self.assertIn("/api/v1/sources/report", [e["path"] for e in apiv1.describe()["endpoints"]])


class FrontendTest(unittest.TestCase):
    def test_page_and_texts(self):
        page = (ROOT / "app/static/js/pages/sources.js").read_text(encoding="utf-8")
        self.assertIn("reportCard(ctx)", page)
        self.assertIn("/api/sources/report?days=", page)
        de = json.loads((ROOT / "app/static/i18n/de.json").read_text(encoding="utf-8"))
        en = json.loads((ROOT / "app/static/i18n/en.json").read_text(encoding="utf-8"))
        report = de["pages"]["sources"]["report"]
        self.assertEqual(report["empty"], "Noch keine Daten. Die erste Bewertung kommt nach einer Stunde.")
        self.assertEqual(report["title"], "Quellen-Bewertung")
        self.assertEqual(set(report["grade"]), {"1", "2", "3", "4", "5"})
        self.assertEqual(set(report["flag"]), set(en["pages"]["sources"]["report"]["flag"]))
        self.assertEqual(report["grade"], {str(k): v for k, v in sourcereport.GRADE_LABELS.items()})

    def test_docs(self):
        self.assertIn("/api/v1/sources/report", (ROOT / "docs" / "handbuch" / "api.md").read_text(encoding="utf-8"))
        self.assertIn("Quellen-Bewertung",
                      (ROOT / "docs" / "handbuch" / "uhrqualitaet.md").read_text(encoding="utf-8"))
        sheet = (ROOT / "docs/messblatt-pi.md").read_text(encoding="utf-8")
        self.assertIn("sources/report?days=30", sheet)


if __name__ == "__main__":
    unittest.main()
