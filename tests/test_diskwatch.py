"""Speicherwächter: Schwellen, Entwarnung mit Abstand, kleine Datenträger, Schreibschutz, Fehler von statvfs."""

import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import diskwatch  # noqa: E402
import egress  # noqa: E402
import events  # noqa: E402
import hardware  # noqa: E402
import insights  # noqa: E402
import notify  # noqa: E402
import opsmetrics  # noqa: E402
import store  # noqa: E402

MB, GB = 1_000_000, 1_000_000_000


class Disk:
    def __init__(self, free, total=32 * GB, readonly=False):
        self.free, self.total, self.readonly, self.error = free, total, readonly, None

    def __call__(self, _path):
        if self.error:
            raise self.error
        return SimpleNamespace(f_frsize=1000, f_bsize=4096, f_blocks=self.total // 1000, f_bavail=self.free // 1000,
                               f_bfree=self.total // 1000, f_flag=diskwatch.ST_RDONLY if self.readonly else 0)


class DiskWatchTest(unittest.TestCase):
    def setUp(self):
        self.disk = Disk(20 * GB)
        self.now = 0.0
        self.events = []
        self.watch = self.make()

    def make(self, recent=lambda _since: [], emit=None):
        return diskwatch.DiskWatch(emit or (lambda *a, **k: self.events.append(a)), recent, self.disk,
                                   lambda: self.now, path="/daten")

    def measure(self, free=None):
        if free is not None:
            self.disk.free = free
        self.now += diskwatch.INTERVAL
        self.watch.tick()
        return self.watch.snapshot()

    def levels(self):
        return [e[1] for e in self.events]

    def test_warn_crit_and_recovery_with_distance(self):
        self.assertEqual(self.measure()["level"], "ok")
        self.assertEqual(self.measure(500 * MB)["level"], "ok")
        self.assertEqual(self.measure(320 * MB)["level"], "warn")
        self.assertEqual(self.events[-1][:3], ("other", "warn", "Speicher fast voll: noch 320 MB frei"))
        self.assertEqual(self.measure(99 * MB)["level"], "crit")
        self.assertEqual(self.measure(119 * MB)["level"], "crit")
        self.assertEqual(self.measure(120 * MB)["level"], "warn")
        self.assertEqual(self.measure(599 * MB)["level"], "warn")
        self.assertEqual(self.levels(), ["warn", "crit"])
        self.assertEqual(self.measure(600 * MB)["level"], "ok")
        self.measure()
        self.assertEqual(self.levels(), ["warn", "crit", "info"])
        self.assertTrue(notify.resolves({"kind": "other", "data": self.events[-1][3]}))
        self.assertEqual(len({notify.subject_key({"kind": e[0], "data": e[3]}) for e in self.events}), 1)

    def test_straight_to_ok(self):
        self.measure(50 * MB)
        self.assertEqual(self.measure(10 * GB)["level"], "ok")
        self.assertEqual(self.levels(), ["crit", "info"])

    def test_small_volume(self):
        self.disk.total = GB                       # 5 % = 50 MB, 2 % = 20 MB
        self.assertEqual(self.measure(90 * MB)["level"], "ok")
        self.assertEqual(self.measure(49 * MB)["level"], "warn")
        self.assertEqual(self.measure(21 * MB)["level"], "warn")
        self.assertEqual(self.measure(19 * MB)["level"], "crit")
        self.disk.total = 100 * MB
        self.assertEqual(self.measure(90 * MB)["level"], "ok")

    def test_only_every_15_minutes(self):
        calls = []
        watch = diskwatch.DiskWatch(lambda *a: None, lambda _s: [], lambda p: calls.append(p) or self.disk(p),
                                    lambda: self.now, path="/daten")
        for _ in range(181):                      # 30 min im 10-s-Takt
            watch.tick()
            self.now += 10
        self.assertEqual(len(calls), 3)

    def test_readonly(self):
        self.disk.readonly = True
        self.assertIs(self.measure()["readonly"], True)
        self.measure()
        self.assertEqual([e[:3] for e in self.events], [("other", "crit", "Speicher nur lesbar")])
        hints = insights.storage_insights(self.watch.snapshot())
        self.assertEqual([(h["key"], h["level"], h["title"]) for h in hints],
                         [("storage_readonly", "crit", "Speicher nur lesbar")])
        self.assertEqual(hints[0]["text"], "Die SD-Karte ist vielleicht defekt. Lade jetzt eine Sicherung herunter.")
        self.disk.readonly = False
        self.measure()
        self.assertEqual(self.levels(), ["crit", "info"])
        self.assertIs(self.events[-1][3]["resolves"], True)

    def test_statvfs_error_is_no_statement(self):
        self.measure(320 * MB)
        self.disk.error = OSError(5, "Input/output error")
        state = self.measure()
        self.assertEqual((state["free_bytes"], state["readonly"]), (None, None))
        self.assertEqual(insights.storage_insights(state), [])
        self.assertEqual(opsmetrics.storage_rows(state), [])
        self.assertEqual(self.levels(), ["warn"])
        self.disk.error = None
        self.measure(10 * GB)
        self.assertEqual(self.levels(), ["warn", "info"])

    def test_filesystem_without_size(self):
        self.disk.free = self.disk.total = 0
        state = self.measure()
        self.assertEqual((state["free_bytes"], state["readonly"], state["level"]), (None, False, "ok"))
        self.assertEqual(self.events, [])

    def test_insight_text(self):
        self.measure(320 * MB)
        hint, = insights.storage_insights(self.watch.snapshot())
        self.assertEqual((hint["key"], hint["level"], hint["title"], hint["text"]), (
            "storage_low", "warn", "Speicher fast voll",
            "Noch 320 MB frei. Ist er voll, gehen Verlauf und Einstellungen verloren."))
        self.assertEqual(diskwatch.fmt_free(0), "weniger als 1 MB")
        self.measure(0)
        self.assertEqual(self.events[-1][2], "Speicher fast voll: weniger als 1 MB frei")
        self.assertTrue(insights.storage_insights(self.watch.snapshot())[0]["text"].startswith("Weniger als 1 MB frei. "))
        self.assertEqual(diskwatch.fmt_free(1500 * MB), "1,5 GB")

    def test_restart_does_not_repeat_but_resolves(self):
        def stored(_since):
            return [{"t": 3, "level": "warn", "data": {"subject": "storage"}},
                    {"t": 2, "level": "info", "data": {"subject": "storage"}},
                    {"t": 1, "level": "crit", "data": None}]
        self.watch = self.make(stored)
        self.measure(320 * MB)
        self.assertEqual(self.events, [])
        self.measure(10 * GB)
        self.assertEqual(self.levels(), ["info"])

    def test_broken_event_store_does_not_stop_it(self):
        def broken(*_a, **_k):
            raise OSError(30, "Read-only file system")
        self.watch = self.make(broken, broken)
        self.disk.readonly = True
        self.assertEqual(self.measure(50 * MB)["level"], "crit")
        # Auch der echte Weg über events.emit wirft nicht, wenn die Datenbank nicht mehr schreibbar ist.
        with mock.patch.object(store, "transaction", side_effect=OSError(30, "Read-only file system")), \
                mock.patch.object(store, "query", side_effect=OSError(30, "Read-only file system")):
            pending = list(events._PENDING)
            self.addCleanup(lambda: (events._PENDING.clear(), events._PENDING.extend(pending)))
            watch = diskwatch.DiskWatch(statvfs=self.disk, clock=lambda: self.now, path="/daten")
            watch.tick()
            self.assertEqual(watch.snapshot()["level"], "crit")

    def test_no_path_or_device_anywhere(self):
        self.disk.readonly = True
        state = self.measure(50 * MB)
        rows = opsmetrics.storage_rows(state)
        self.assertEqual([(r[0], r[1], r[4]) for r in rows],
                         [("ntpgui_data_free_bytes", 50 * MB, ""), ("ntpgui_data_readonly", 1, "")])
        text = json.dumps([self.events, insights.storage_insights(state), rows, self.watch.report()])
        for word in ("/daten", "/dev", "mmcblk"):
            self.assertNotIn(word, text)

    def test_hardware_report_measures_fresh(self):
        with mock.patch.object(diskwatch, "WATCH", self.watch):
            self.assertEqual(hardware._storage(), {"free_mb": 20_000, "total_mb": 32_000, "readonly": False, "level": "ok"})
            self.disk.error = OSError("weg")
            self.assertEqual(hardware._storage(), {"free_mb": None, "total_mb": None, "readonly": None, "level": "ok"})

    def test_large_disk_passes_the_final_check(self):
        """Bytezahlen ab 100 GB haben zwölf Ziffern; die Schlussprüfung hielte sie für eine MAC-Adresse."""
        self.disk.free, self.disk.total = 123_456_789_000, 251_987_654_000
        with mock.patch.object(diskwatch, "WATCH", self.watch):
            report = json.dumps(hardware._storage(), indent=1)
        self.assertEqual(egress.backstop({"hardware.json": report.encode()}), [])
        self.assertTrue(egress.backstop({"hardware.json": b'"total_bytes": 251987654000'}), "Prüfung selbst unverändert streng")


if __name__ == "__main__":
    unittest.main()
