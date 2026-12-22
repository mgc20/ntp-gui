"""Tageswerte für den Jahreskalender (app/daystats.py).

* Rechnung: Anteile, Abdeckung und Maximum je Tag wie im Bericht, Tage mit 23 und 25 Stunden, Lücke, langes
  Messintervall.
* Nachfüllen genau einmal, höchstens MAX_DAYS Zeilen, unabhängig von der Aufbewahrung des Verlaufs.
* Uhr falsch, Uhr springt vor und zurück: nichts gerechnet, nichts Echtes gelöscht.
* Ohne SQLite leere Antwort; Fehler und eine eingespielte Sicherung halten nichts auf.
"""

import datetime
import json
import os
import shutil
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

import daystats  # noqa: E402
import events  # noqa: E402
import history  # noqa: E402
import report  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

GOOD = {"sources": {"192.168.1.5": {"o": 1e-5, "s": "*", "k": "^"}}, "offset": 1e-5}
WARN = {**GOOD, "offset": -0.006}
FREE = {"sources": {"192.168.1.5": {"o": 1e-5, "s": "?", "k": "^"}}, "offset": 2e-5}
CRIT = {**GOOD, "offset": 0.2}


def at(year, month, day, hour=0, minute=0):
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


class Base(unittest.TestCase):
    TZ = "Europe/Berlin"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = mock.patch.dict(os.environ, {"TZ": self.TZ})
        env.start()
        self.addCleanup(time.tzset)   # läuft nach env.stop
        self.addCleanup(env.stop)
        time.tzset()
        for patch in (mock.patch.object(settings, "DATA_DIR", os.path.join(self.tmp, "data")),
                      mock.patch.dict(events._CLOCK, {"plausible": None, "at": None, "held": False, "noted": False})):
            patch.start()
            self.addCleanup(patch.stop)
        os.makedirs(settings.DATA_DIR)
        daystats.reset()
        self.addCleanup(daystats.reset)
        self.addCleanup(store.close_all)
        self.addCleanup(daystats.wait_idle, 10)
        self.hist = history.History(None, os.path.join(settings.DATA_DIR, "history.json.gz"))
        self.assertEqual(self.hist.backend, "sqlite")

    def fill(self, start, end, sample=GOOD, step=100):
        """Messpunkte alle step Sekunden in [start, end) direkt in Datenbank und Verdichtung schreiben."""
        rows = [(t, json.dumps({"t": t, **sample})) for t in range(int(start), int(end), step)]
        with store.transaction(self.hist.db_path) as conn:
            conn.executemany("INSERT OR REPLACE INTO samples(t, json) VALUES(?, ?)", rows)
            history._update_rollup(conn, {t // history.ROLLUP_SECONDS for t, _ in rows})

    def rows(self):
        daystats._ensure(self.hist.db_path)
        return {row[0]: dict(zip(daystats.COLUMNS, row)) for row in store.query(
            f"SELECT {', '.join(daystats.COLUMNS)} FROM history_days ORDER BY day", (), self.hist.db_path)}

    def put(self, days, value=100.0):
        daystats._ensure(self.hist.db_path)
        with store.transaction(self.hist.db_path) as conn:
            conn.executemany("INSERT INTO history_days VALUES(?, ?, 0, 100, 0.001)", [(d, value) for d in days])

    @staticmethod
    def clock(state):
        events._CLOCK.update(plausible=state, at=time.monotonic())
        if state is not None:
            events._CLOCK["held"] = False


class ComputeTest(Base):
    def test_values_match_the_report(self):
        day = at(2026, 11, 10)
        self.fill(day, day + 12 * 3600)
        self.fill(day + 12 * 3600, day + 18 * 3600, WARN)
        self.fill(day + 18 * 3600, day + 21 * 3600, FREE)
        self.fill(day + 21 * 3600, day + 24 * 3600, CRIT)
        now = at(2026, 11, 11, 9)
        self.assertEqual(daystats.update(self.hist, now), 1)
        row = self.rows()["2026-11-10"]
        self.assertAlmostEqual(row["synced_pct"], 75.0)
        self.assertAlmostEqual(row["holdover_pct"], 12.5)
        self.assertAlmostEqual(row["coverage_pct"], 100.0)
        self.assertEqual(row["max_offset_s"], 0.2)
        detail = report.build(self.hist, "2026-11-10", "2026-11-10", now)["days_detail"][0]
        for key in ("synced_pct", "coverage_pct", "max_offset_s"):
            self.assertEqual(row[key], detail[key], key)
        self.assertAlmostEqual(row["holdover_pct"], 100.0 * detail["holdover_s"] / detail["covered_s"])

    def test_day_with_23_and_25_hours(self):
        for date, hours in ((datetime.date(2026, 3, 29), 23), (datetime.date(2026, 10, 25), 25)):
            with self.subTest(hours=hours):
                start = at(date.year, date.month, date.day)
                following = date + datetime.timedelta(days=1)
                end = at(following.year, following.month, following.day)
                self.assertEqual(end - start, hours * 3600)
                # Die Tage daneben sind schlecht: Kein Punkt darf auf den falschen Tag fallen.
                self.fill(start - 7200, start, CRIT)
                self.fill(start, end)
                self.fill(end, end + 7200, CRIT)
                daystats.update(self.hist, end + 7200)
                row = self.rows()[date.isoformat()]
                self.assertEqual((row["synced_pct"], row["max_offset_s"]), (100.0, 1e-5))
                self.assertAlmostEqual(row["coverage_pct"], 100.0)

    def test_gap_within_a_day(self):
        day = at(2026, 11, 10)
        self.fill(day, day + 3 * 3600)
        self.fill(day + 21 * 3600, day + 24 * 3600)
        daystats.update(self.hist, at(2026, 11, 11, 9))
        row = self.rows()["2026-11-10"]
        self.assertAlmostEqual(row["coverage_pct"], 25.0)
        self.assertEqual(row["synced_pct"], 100.0)

    def test_day_without_samples_has_no_row(self):
        self.fill(at(2026, 11, 10), at(2026, 11, 11))
        self.fill(at(2026, 11, 13), at(2026, 11, 14))
        daystats.update(self.hist, at(2026, 11, 14, 9))
        self.assertEqual(list(self.rows()), ["2026-11-10", "2026-11-13"])

    def test_longest_interval_still_counts_as_covered(self):
        day = at(2026, 11, 10)
        self.fill(day, day + 86400, step=601)   # 600 s Messintervall plus Dauer der Messung
        daystats.update(self.hist, at(2026, 11, 11, 9))
        self.assertGreater(self.rows()["2026-11-10"]["coverage_pct"], 98.0)

    def test_restart_with_a_long_interval_keeps_the_coverage(self):
        day = at(2026, 11, 10)
        self.fill(day, day + 86400, step=600)
        self.fill(day + 43230, day + 43231)   # zweiter Messpunkt im selben Fenster
        daystats.update(self.hist, at(2026, 11, 11, 9))
        self.assertGreater(self.rows()["2026-11-10"]["coverage_pct"], 98.0)

    def test_interval_changed_during_the_day(self):
        day = at(2026, 11, 10)
        self.fill(day, day + 43200, step=600)
        self.fill(day + 43200, day + 86400, step=100)
        daystats.update(self.hist, at(2026, 11, 11, 9))
        self.assertAlmostEqual(self.rows()["2026-11-10"]["coverage_pct"], 100.0)

    def test_long_interval_does_not_bridge_an_outage(self):
        day = at(2026, 11, 10)
        self.fill(day, day + 6 * 3600, step=600)
        self.fill(day + 18 * 3600, day + 86400, step=600)
        daystats.update(self.hist, at(2026, 11, 11, 9))
        self.assertAlmostEqual(self.rows()["2026-11-10"]["coverage_pct"], 50.0)

    def test_samples_still_in_the_buffer_count(self):
        day = at(2026, 11, 10)
        self.fill(day, day + 43200)
        for t in range(int(day) + 43200, int(day) + 86400, 100):
            self.hist.add({"t": t, **GOOD})
        daystats.update(self.hist, at(2026, 11, 11, 9))
        self.assertAlmostEqual(self.rows()["2026-11-10"]["coverage_pct"], 100.0)


class UpdateTest(Base):
    def test_backfills_only_once(self):
        self.fill(at(2026, 11, 8, 12), at(2026, 11, 11, 9), step=300)
        now = at(2026, 11, 11, 9)
        with mock.patch.object(daystats, "compute", wraps=daystats.compute) as compute:
            self.assertEqual(daystats.update(self.hist, now), 3)
            self.assertEqual(compute.call_count, 3)
            self.assertEqual(daystats.update(self.hist, now + 600), 0)
            self.assertEqual(compute.call_count, 3)
            daystats.reset()   # wie nach einem Neustart: alle Zeilen da, nichts zu rechnen
            self.assertEqual(daystats.update(self.hist, now + 1200), 0)
            self.assertEqual(compute.call_count, 3)
        rows = self.rows()
        self.assertEqual(list(rows), ["2026-11-08", "2026-11-09", "2026-11-10"])
        self.assertAlmostEqual(rows["2026-11-08"]["coverage_pct"], 50.0)

    def test_empty_days_are_not_examined_again(self):
        self.fill(at(2026, 11, 1), at(2026, 11, 2), step=300)
        now = at(2026, 11, 11, 9)
        daystats.update(self.hist, now)
        with mock.patch.object(daystats, "compute", side_effect=AssertionError):
            daystats.update(self.hist, now + 600)

    def test_stored_day_is_not_changed(self):
        self.fill(at(2026, 11, 9), at(2026, 11, 11), CRIT, step=300)
        self.put(["2026-11-09"], 42.0)
        self.assertEqual(daystats.update(self.hist, at(2026, 11, 11, 9)), 1)
        self.assertEqual(self.rows()["2026-11-09"]["synced_pct"], 42.0)

    def test_yesterday_waits_until_it_is_complete(self):
        self.fill(at(2026, 11, 10), at(2026, 11, 11), step=300)
        midnight = at(2026, 11, 11)
        self.assertEqual(daystats.update(self.hist, midnight - 60), 0)
        self.assertEqual(daystats.update(self.hist, midnight + daystats.SETTLE - 1), 0)
        self.assertEqual(daystats.update(self.hist, midnight + daystats.SETTLE), 1)

    def test_rows_outlive_the_history(self):
        self.put(["2026-01-05"])
        self.fill(at(2026, 11, 10), at(2026, 11, 11), step=300)
        daystats.update(self.hist, at(2026, 11, 11, 9))
        self.assertEqual(list(self.rows()), ["2026-01-05", "2026-11-10"])

    def test_at_most_400_rows(self):
        end = datetime.date(2026, 11, 10)
        self.put([(end - datetime.timedelta(days=i)).isoformat() for i in range(1, 401)])
        self.fill(at(2026, 11, 10), at(2026, 11, 11), step=300)
        self.assertEqual(daystats.update(self.hist, at(2026, 11, 11, 9)), 1)
        rows = list(self.rows())
        self.assertEqual(len(rows), 400)
        self.assertEqual(rows[-1], "2026-11-10")
        self.assertEqual(rows[0], (end - datetime.timedelta(days=399)).isoformat())

    def test_longer_history_stays_within_400_days(self):
        # Verlauf mit mehr als 400 Tagen: Die älteren werden gar nicht erst gerechnet.
        for days_back in (450, 400, 1):
            date = datetime.date(2026, 11, 11) - datetime.timedelta(days=days_back)
            self.fill(at(date.year, date.month, date.day, 6), at(date.year, date.month, date.day, 7), step=300)
        self.assertEqual(daystats.update(self.hist, at(2026, 11, 11, 9)), 2)
        self.assertEqual(daystats.update(self.hist, at(2026, 11, 11, 10)), 0)

    def test_surplus_rows_after_a_restore_go(self):
        end = datetime.date(2026, 11, 10)
        self.put([(end - datetime.timedelta(days=i)).isoformat() for i in range(450)])
        daystats.update(self.hist, at(2026, 11, 11, 9))
        self.assertEqual(len(self.rows()), 400)


class ClockTest(Base):
    def test_implausible_clock_neither_computes_nor_deletes(self):
        end = datetime.date(2026, 11, 10)
        days = [(end + datetime.timedelta(days=5 - i)).isoformat() for i in range(450)]
        self.put(days)
        self.fill(at(2024, 5, 1), at(2024, 5, 2), step=300)
        self.clock(False)
        self.assertEqual(daystats.update(self.hist, at(2024, 5, 3, 9)), 0)
        self.assertEqual(sorted(self.rows()), sorted(days))

    def test_clock_turning_bad_while_computing(self):
        self.fill(at(2026, 11, 10), at(2026, 11, 11), step=300)
        original = daystats.compute

        def compute(*args):
            self.clock(False)
            return original(*args)
        with mock.patch.object(daystats, "compute", side_effect=compute):
            self.assertEqual(daystats.update(self.hist, at(2026, 11, 11, 9)), 0)
        self.assertEqual(self.rows(), {})
        self.clock(True)
        self.assertEqual(daystats.update(self.hist, at(2026, 11, 11, 9)), 1)

    def test_jump_far_ahead_keeps_the_calendar(self):
        # Zwei Jahre vor, und chrony hält das für richtig (die Quelle selbst geht falsch).
        end = datetime.date(2026, 11, 10)
        days = [(end - datetime.timedelta(days=i)).isoformat() for i in range(300)]
        self.put(days)
        self.fill(at(2028, 11, 10), at(2028, 11, 11), step=300)
        self.clock(True)
        daystats.update(self.hist, at(2028, 11, 11, 9))
        self.assertEqual(len(self.rows()), 301)
        self.assertLessEqual(set(days), set(self.rows()))

    def test_jump_ahead_and_back_recomputes_the_day(self):
        self.fill(at(2026, 11, 10), at(2026, 11, 10, 12), step=300)
        # Uhr geht einen Tag vor: Der laufende Tag sieht abgeschlossen aus.
        daystats.update(self.hist, at(2026, 11, 11, 12))
        self.assertAlmostEqual(self.rows()["2026-11-10"]["coverage_pct"], 50.0, delta=1)
        # Zurück, Stand noch unbekannt: nicht löschen, aber auch nicht ausgeben.
        now = at(2026, 11, 10, 12)
        daystats.update(self.hist, now)
        self.assertIn("2026-11-10", self.rows())
        self.assertEqual(daystats.payload(self.hist, now)["days"], [])
        self.clock(True)
        daystats.update(self.hist, now)
        self.assertEqual(self.rows(), {})
        self.fill(at(2026, 11, 10, 12), at(2026, 11, 11), step=300)
        self.assertEqual(daystats.update(self.hist, at(2026, 11, 11, 9)), 1)
        self.assertAlmostEqual(self.rows()["2026-11-10"]["coverage_pct"], 100.0)

    def test_clock_far_behind(self):
        self.put(["2026-11-09"])
        self.fill(at(2026, 11, 10), at(2026, 11, 11), step=300)
        self.assertEqual(daystats.update(self.hist, 0.0), 0)
        self.assertEqual(list(self.rows()), ["2026-11-09"])


class TickTest(Base):
    def test_checks_at_most_every_ten_minutes(self):
        mono = [1000.0]
        with mock.patch.object(daystats, "update") as update, \
                mock.patch.object(daystats.time, "monotonic", side_effect=lambda: mono[0]):
            for step in (0, 10, 589):
                mono[0] += step
                daystats.tick(self.hist)
                self.assertTrue(daystats._IDLE.wait(5))
            self.assertEqual(update.call_count, 1)
            mono[0] += 1
            daystats.tick(self.hist)
            self.assertTrue(daystats._IDLE.wait(5))
            self.assertEqual(update.call_count, 2)

    def test_does_not_wait_for_the_calculation(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch.object(daystats, "update", side_effect=lambda hist: release.wait(10)) as update:
            daystats.tick(self.hist)
            self.assertFalse(daystats.wait_idle(0))
            daystats.reset()
            daystats.tick(self.hist)   # fällig, aber die erste Rechnung läuft noch
            release.set()
            self.assertTrue(daystats.wait_idle(5))
            self.assertEqual(update.call_count, 1)

    def test_errors_never_reach_the_measurement(self):
        with mock.patch.object(daystats, "update", side_effect=RuntimeError("kaputt")), \
                mock.patch("builtins.print") as printed:
            daystats.tick(self.hist)
            self.assertTrue(daystats.wait_idle(5))
        self.assertIn("Tageswerte nicht berechnet", printed.call_args[0][0])
        daystats.reset()
        with mock.patch.object(daystats.threading, "Thread", side_effect=RuntimeError("kein Thread")):
            daystats.tick(self.hist)
        self.assertTrue(daystats.wait_idle(0))

    def test_tick_fills_the_table(self):
        yesterday = datetime.date.today() - datetime.timedelta(days=2)
        start = at(yesterday.year, yesterday.month, yesterday.day)
        self.fill(start, start + 3600, step=300)
        daystats.tick(self.hist)
        self.assertTrue(daystats.wait_idle(10))
        self.assertEqual(list(self.rows()), [yesterday.isoformat()])

    def test_collector_calls_tick_after_loading_the_history(self):
        import server
        order = []

        class Stop(BaseException):
            """Beendet die Endlosschleife der Messung."""

        def tick(hist):
            order.append(hist)
            raise Stop
        fake = mock.Mock(**{"load.side_effect": lambda: order.append("load")})
        with mock.patch.object(server, "HISTORY", fake), mock.patch.object(server, "collect_sample", return_value={"t": 1}), \
                mock.patch.object(server.timeline, "warm_report"), mock.patch.object(server.sourcereport, "warm"), \
                mock.patch.object(daystats, "tick", side_effect=tick):
            self.assertRaises(Stop, server.collector)
        self.assertEqual(order, ["load", fake])

    def test_restore_while_computing(self):
        self.fill(at(2026, 11, 10), at(2026, 11, 11), step=300)
        original = daystats.compute

        def compute(*args):
            daystats.reset()
            return original(*args)
        with mock.patch.object(daystats, "compute", side_effect=compute):
            self.assertEqual(daystats.update(self.hist, at(2026, 11, 11, 9)), 0)
        self.assertEqual(self.rows(), {})
        self.assertEqual(daystats.update(self.hist, at(2026, 11, 11, 9)), 1)


class PayloadTest(Base):
    def test_empty(self):
        self.assertEqual(daystats.payload(self.hist, at(2026, 11, 11, 9)),
                         {"days": [], "first_day": None, "today": "2026-11-11", "report_from": None})

    def test_rows_oldest_first_without_names(self):
        self.fill(at(2026, 11, 9), at(2026, 11, 11), step=300)
        now = at(2026, 11, 11, 9)
        daystats.update(self.hist, now)
        out = daystats.payload(self.hist, now)
        self.assertEqual(set(out), {"days", "first_day", "today", "report_from"})
        self.assertEqual([d["day"] for d in out["days"]], ["2026-11-09", "2026-11-10"])
        self.assertEqual((out["first_day"], out["today"]), ("2026-11-09", "2026-11-11"))
        self.assertEqual(out["report_from"], "2026-11-09")
        for entry in out["days"]:
            self.assertEqual(tuple(entry), daystats.COLUMNS)
        self.assertNotIn("192.168.1.5", json.dumps(out, allow_nan=False))

    def test_report_from_follows_the_history(self):
        """Tageswerte überleben den Verlauf: report_from nennt den ältesten Tag, den es dort noch gibt."""
        self.put(["2026-01-01", "2026-11-08"])
        now = at(2026, 11, 11, 9)
        self.assertIsNone(daystats.payload(self.hist, now)["report_from"])
        self.fill(at(2026, 11, 9), at(2026, 11, 11), step=300)
        out = daystats.payload(self.hist, now)
        self.assertEqual((out["first_day"], out["report_from"]), ("2026-01-01", "2026-11-09"))

    def test_without_sqlite(self):
        hist = history.History(None, None)
        self.assertEqual(hist.backend, "memory")
        hist.add({"t": int(at(2026, 11, 10)), **GOOD})
        self.assertEqual(daystats.update(hist, at(2026, 11, 11, 9)), 0)
        self.assertEqual(daystats.payload(hist, at(2026, 11, 11, 9)),
                         {"days": [], "first_day": None, "today": "2026-11-11", "report_from": None})

    def test_database_error_gives_an_empty_answer(self):
        with mock.patch.object(store, "query", side_effect=store.sqlite3.OperationalError("locked")), \
                mock.patch("builtins.print"):
            self.assertEqual(daystats.payload(self.hist, at(2026, 11, 11, 9))["days"], [])


class CleanRowTest(unittest.TestCase):
    def test_valid(self):
        for row in (("2026-11-10", 99.5, 0.0, 100.0, 0.001), ("2024-02-29", None, None, 0, None)):
            self.assertEqual(daystats.clean_row(row), row)

    def test_rejects(self):
        good = ("2026-11-10", 99.5, 0.0, 100.0, 0.001)
        for index, values in enumerate(((None, 20261110, "20261110", "2026-W46-2", "2026-02-30", "2026-11-10 ",
                                         "ferienhaus"),
                                        ("99", -1, 100.1, float("nan"), True, b"x"), ("0", 101, float("inf")),
                                        (None, "100", -0.1, 101), ("x", -0.001, float("inf"), float("nan")))):
            for value in values:
                with self.subTest(column=daystats.COLUMNS[index], value=value):
                    self.assertIsNone(daystats.clean_row(good[:index] + (value,) + good[index + 1:]))
        self.assertIsNone(daystats.clean_row(good[:4]))


if __name__ == "__main__":
    unittest.main()
