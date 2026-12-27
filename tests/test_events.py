"""Tests für das Ereignisprotokoll (events.py)."""

import contextlib
import json
import os
import shutil
import signal
import socket
import sqlite3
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

import events  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
from test_parsers import TRACKING_LOCAL  # noqa: E402

SYNCED = {"leap_status": "Normal", "synchronised": True, "system_time_offset": 0.002}
UNSYNCED = {"leap_status": "Not synchronised", "synchronised": False, "system_time_offset": 0.0}


class EventsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = settings.DATA_DIR
        settings.DATA_DIR = os.path.join(self.tmp, "data")
        events._PENDING.clear()
        events._CLOCK.update(plausible=None, at=None, noted=False, held=False)

    def tearDown(self):
        store.close_all()
        settings.DATA_DIR = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_emit_and_query(self):
        events.emit("source", "info", "Quelle gewechselt: GPS", {"from": "pool", "to": "GPS"})
        events.emit("gps", "warn", "GPS-Fix verloren")
        events.emit("service", "crit", "chronyd ausgefallen", source="supervisor")
        rows = events.query()
        self.assertEqual([r["kind"] for r in rows], ["service", "gps", "source"])
        self.assertEqual(rows[2]["data"], {"from": "pool", "to": "GPS"})
        self.assertEqual(set(rows[0]), {"id", "t", "kind", "level", "title", "data", "source"})
        self.assertEqual([r["kind"] for r in events.query(level="warn")], ["service", "gps"])
        self.assertEqual([r["kind"] for r in events.query(kinds=["gps", "source"])], ["gps", "source"])
        self.assertEqual([r["kind"] for r in events.query(kinds="gps")], ["gps"])
        self.assertEqual(len(events.query(limit=1)), 1)

    def test_ascending_exclude_and_level_counts(self):
        events.emit("source", "info", "Quelle gewechselt: GPS")
        events.emit("gps", "warn", "GPS-Fix verloren")
        events.emit("notify", "warn", "Kanal gedrosselt")
        events.emit("service", "crit", "chronyd ausgefallen")
        self.assertEqual([r["kind"] for r in events.query(ascending=True, exclude_kinds=["notify"])],
                         ["source", "gps", "service"])
        self.assertEqual([r["kind"] for r in events.query(ascending=True, limit=1)], ["source"])
        self.assertEqual(events.level_counts(exclude_kinds=["notify"]), {"info": 1, "warn": 1, "crit": 1})
        self.assertEqual(events.level_counts(level="warn"), {"warn": 2, "crit": 1})
        self.assertEqual(events.level_counts(kinds="gps"), {"warn": 1})
        self.assertEqual(events.level_counts(since=4e9), {})

    def test_exclude_local(self):
        events.emit("clients", "warn", "stumm", {"notify": False})
        events.emit("clients", "warn", "Stundengrenze", {"notify": False, "over_limit": True})
        events.emit("clients", "warn", "laut", {"notify": True})
        events.emit("gps", "info", "ohne Daten")
        events.emit("gps", "info", "andere Daten", {"mode": 3})
        with store.transaction() as conn:
            conn.execute("INSERT INTO events(t, kind, level, title, data, source) VALUES(?, ?, ?, ?, ?, ?)",
                         (time.time() + 1, "gps", "info", "unlesbar", "{kaputt", "web"))
        titles = [r["title"] for r in events.query(ascending=True, exclude_local=True)]
        self.assertEqual(titles, ["Stundengrenze", "laut", "ohne Daten", "andere Daten", "unlesbar"])
        self.assertEqual(events.level_counts(exclude_local=True), {"info": 3, "warn": 2})
        self.assertEqual(len(events.query()), 6)

    def test_time_filter(self):
        with mock.patch("time.time", return_value=1000.0):
            events.emit("startup", "info", "alt")
        events.emit("startup", "info", "neu")
        self.assertEqual([r["title"] for r in events.query(since=2000)], ["neu"])
        self.assertEqual([r["title"] for r in events.query(until=2000)], ["alt"])

    def test_emit_never_raises(self):
        events.emit("x", "bogus", "\n".join(["zeile"] * 3), {"obj": object()})
        row = events.query()[0]
        self.assertEqual(row["level"], "info")
        self.assertEqual(row["title"], "zeile zeile zeile")
        with mock.patch.object(store, "transaction", side_effect=OSError("voll")):
            events.emit("gps", "warn", "gepuffert")  # kein Fehler
        self.assertEqual(len(events._PENDING), 1)
        events.emit("gps", "info", "danach")
        self.assertEqual([r["title"] for r in events.query(limit=2)], ["danach", "gepuffert"])

    def test_data_size_limited(self):
        events.emit("other", "info", "groß", {"x": "a" * 20000})
        self.assertEqual(events.query()[0]["data"], {"truncated": True})

    def test_prune(self):
        with mock.patch.object(events, "MAX_ROWS", 5):
            for i in range(8):
                events.emit("other", "info", f"e{i}")
            events.prune()
            self.assertEqual(events.count(), 5)
        with mock.patch("time.time", return_value=time.time() - 91 * 86400):
            events.emit("other", "info", "uralt")
        events.note_tracking(SYNCED)
        events.prune()
        self.assertNotIn("uralt", [r["title"] for r in events.query()])

    def test_prune_quota(self):
        """Eine Sorte mit eigenem Kontingent (set_quota) behält nur ihre neuesten Zeilen und verdrängt die übrigen
        Ereignisse nicht; die Zeilengrenze zählt Zeilen, nicht Nummern (nach dem Kürzen hat die Folge Lücken)."""
        with mock.patch.dict(events._QUOTAS, {}, clear=True), mock.patch.object(events, "MAX_ROWS", 12):
            events.set_quota("settings", "Signal:", 3)
            for i in range(6):
                events.emit("other", "info", f"wichtig{i}")
            for i in range(40):
                events.emit("settings", "info", f"Signal: {i}")
                if i % 10 == 9:
                    events.prune()
            events.emit("settings", "info", "Signalweg geändert")   # anderer Titelanfang: zählt nicht zum Kontingent
            events.emit("other", "info", "Signal: fremd")           # andere Art: auch nicht
            events.prune()
            titles = [r["title"] for r in events.query(limit=100)]
            self.assertEqual([t for t in titles if t.startswith("Signal: ") and t != "Signal: fremd"],
                             ["Signal: 39", "Signal: 38", "Signal: 37"])
            self.assertEqual(sorted(t for t in titles if t.startswith("wichtig")), [f"wichtig{i}" for i in range(6)])
            self.assertIn("Signalweg geändert", titles)
            self.assertIn("Signal: fremd", titles)
            self.assertEqual(events.count(), 11)
            for i in range(5):
                events.emit("other", "info", f"mehr{i}")
            events.prune()
            self.assertEqual(events.count(), 12, "die Zeilengrenze gilt weiter")

    def test_prune_skips_age_when_clock_implausible(self):
        """B4: Uhr ein Jahr vorgestellt und chrony nicht synchron → nichts nach Alter löschen,
        einmal Hinweis; die Zeilengrenze greift trotzdem."""
        for i in range(5):
            events.emit("other", "info", f"e{i}")
        events.note_tracking(UNSYNCED)
        future = time.time() + 365 * 86400
        with mock.patch("time.time", return_value=future):
            events.prune()
            events.prune()
        titles = [r["title"] for r in events.query()]
        self.assertEqual(sorted(t for t in titles if t.startswith("e")), [f"e{i}" for i in range(5)])
        self.assertEqual(titles.count(events.PRUNE_PAUSED_TITLE), 1)
        with mock.patch.object(events, "MAX_ROWS", 3):
            events.prune()
        self.assertEqual(events.count(), 3)

    def test_island_mode_counts_as_plausible(self):
        """Inselbetrieb (local reference 7F7F0101, Leap status Normal) ist eine gültige Betriebsart:
        nach Alter wird aufgeräumt, kein Hinweis „Aufräumen ausgesetzt“."""
        import chrony
        events.note_tracking(chrony.parse_tracking(TRACKING_LOCAL))
        self.assertIs(events.clock_state(), True)
        events.emit("other", "info", "neu")
        with mock.patch("time.time", return_value=time.time() - 91 * 86400):
            events.emit("other", "info", "uralt")
        events.prune()
        titles = [r["title"] for r in events.query()]
        self.assertNotIn("uralt", titles)
        self.assertNotIn(events.PRUNE_PAUSED_TITLE, titles)

    def test_future_record_does_not_block_prune(self):
        """Ein einzelner Datensatz in der Zukunft (Uhr war kurz vorgestellt) blockiert das Aufräumen
        bei plausibler Uhr nicht."""
        events.note_tracking(SYNCED)
        with mock.patch("time.time", return_value=time.time() - 91 * 86400):
            events.emit("other", "info", "uralt")
        with mock.patch("time.time", return_value=time.time() + 365 * 86400):
            events.emit("other", "info", "zukunft")
        events.emit("other", "info", "jetzt")
        events.prune()
        titles = [r["title"] for r in events.query()]
        self.assertNotIn("uralt", titles)
        self.assertIn("jetzt", titles)
        self.assertNotIn(events.PRUNE_PAUSED_TITLE, titles)

    def test_prune_without_value_does_not_call_chronyc(self):
        """prune() läuft unter _LOCK aus emit() heraus – dort kein chronyc. Ohne Wert gilt
        „unbekannt“: aufräumen, solange nicht alle Zeilen weg wären."""
        import chrony
        import providers
        boom = mock.Mock(side_effect=AssertionError("chronyc unter _LOCK"))
        with mock.patch.object(chrony, "tracking", boom), mock.patch.object(chrony, "run", boom), \
                mock.patch.object(providers, "run", boom):
            with mock.patch("time.time", return_value=time.time() - 3600):
                events.emit("other", "info", "neu")
            with mock.patch("time.time", return_value=time.time() - 91 * 86400):
                events.emit("other", "info", "uralt")
            events.prune()
            for i in range(events.PRUNE_EVERY):
                events.emit("other", "info", f"x{i}")
        boom.assert_not_called()
        self.assertIsNone(events.clock_state())
        self.assertNotIn("uralt", [r["title"] for r in events.query()])

    def test_unknown_clock_holds_when_everything_would_go(self):
        """Ohne Wert von chrony: würde das Aufräumen alle Zeilen löschen, aussetzen (einmal Hinweis)
        – und ausgesetzt bleiben, bis chrony wieder einen Wert liefert."""
        for i in range(3):
            events.emit("other", "info", f"e{i}")
        future = time.time() + 365 * 86400
        with mock.patch("time.time", return_value=future):
            events.prune()
        with mock.patch("time.time", return_value=future + 3600):
            events.emit("other", "info", "danach")
            events.prune()
        titles = [r["title"] for r in events.query()]
        self.assertEqual(sorted(t for t in titles if t.startswith("e")), ["e0", "e1", "e2"])
        self.assertEqual(titles.count(events.PRUNE_PAUSED_TITLE), 1)
        events.note_tracking(SYNCED)
        with mock.patch("time.time", return_value=future + 3600):
            events.prune()
        self.assertFalse([r for r in events.query() if r["title"].startswith("e")])

    def test_clock_state_from_tracking(self):
        self.assertIs(events.clock_from_tracking(SYNCED), True)
        self.assertIs(events.clock_from_tracking(UNSYNCED), False)
        self.assertIs(events.clock_from_tracking({**SYNCED, "system_time_offset": 40.0}), False)
        self.assertIs(events.clock_from_tracking({**SYNCED, "system_time_offset": -1.5}), False)
        self.assertIsNone(events.clock_from_tracking({}))
        self.assertIsNone(events.clock_from_tracking(None))
        events.note_tracking(SYNCED)
        self.assertIs(events.clock_state(), True)
        with mock.patch("time.monotonic", return_value=time.monotonic() + events.CLOCK_STATE_TTL + 1):
            self.assertIsNone(events.clock_state())  # veralteter Wert = unbekannt

    def test_threads(self):
        def work():
            for i in range(30):
                events.emit("other", "info", f"t{i}")

        threads = [threading.Thread(target=work) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(events.count(), 150)

    def test_ingest_supervisor(self):
        path = os.path.join(self.tmp, "events.jsonl")
        now = int(time.time())
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"t": now - 5, "kind": "service", "level": "warn",
                                     "title": "gpsd neu gestartet", "data": {"service": "gpsd"}}) + "\n")
            handle.write("kein json\n")
            handle.write('{"t": %d, "kind": "reload", "level": "info", "title": "teil' % (now - 4))  # unvollständig
        self.assertEqual(events.ingest_supervisor(path), 1)
        self.assertEqual(events.ingest_supervisor(path), 0)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write('weise"}\n')
        self.assertEqual(events.ingest_supervisor(path), 1)
        rows = events.query()
        self.assertEqual([r["source"] for r in rows], ["supervisor", "supervisor"])
        self.assertEqual(rows[1]["data"], {"service": "gpsd"})
        self.assertEqual(rows[1]["t"], now - 5)
        # Datei neu angelegt (z. B. Container-Neustart, RUN_DIR ist tmpfs): von vorn lesen.
        os.unlink(path)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"t": now, "kind": "startup", "level": "info", "title": "Start"}) + "\n")
        self.assertEqual(events.ingest_supervisor(path), 1)
        self.assertEqual(events.ingest_supervisor(os.path.join(self.tmp, "fehlt")), 0)


    @staticmethod
    def _line(t, title):
        return json.dumps({"t": t, "kind": "service", "level": "info", "title": title}) + "\n"

    def test_ingest_reads_rest_after_rotation(self):
        """Review 1/5: Zeilen, die vor der Rotation noch in die alte Datei kamen, gehen nicht verloren."""
        path = os.path.join(self.tmp, "events.jsonl")
        now = int(time.time())
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self._line(now - 9, "eins"))
        self.assertEqual(events.ingest_supervisor(path), 1)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(self._line(now - 8, "zwei"))
            handle.write(self._line(now - 7, "drei"))
        os.replace(path, path + ".1")     # wie emit_event im Supervisor ab 1 MB
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self._line(now - 6, "vier"))
        self.assertEqual(events.ingest_supervisor(path), 3)
        self.assertEqual(events.ingest_supervisor(path), 0)
        self.assertEqual(sorted(r["title"] for r in events.query()), ["drei", "eins", "vier", "zwei"])

    def test_ingest_rotation_without_new_file_yet(self):
        path = os.path.join(self.tmp, "events.jsonl")
        now = int(time.time())
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self._line(now - 9, "eins"))
        events.ingest_supervisor(path)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(self._line(now - 8, "zwei"))
        os.replace(path, path + ".1")
        self.assertEqual(events.ingest_supervisor(path), 0)   # neue Datei fehlt noch
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self._line(now - 5, "drei"))
        self.assertEqual(events.ingest_supervisor(path), 2)
        self.assertEqual(sorted(r["title"] for r in events.query()), ["drei", "eins", "zwei"])

    def test_ingest_detects_inode_reuse(self):
        """Gleicher Inode, gleiche Größe, anderer Inhalt (tmpfs nach Container-Neustart): neu lesen."""
        path = os.path.join(self.tmp, "events.jsonl")
        now = int(time.time())
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self._line(now - 100, "Start A"))
        self.assertEqual(events.ingest_supervisor(path), 1)
        # Inhalt gleicher Länge an gleicher Stelle (Inode bleibt): simuliert die Wiederverwendung.
        with open(path, "r+", encoding="utf-8") as handle:
            handle.write(self._line(now - 1, "Start B"))
        self.assertEqual(events.ingest_supervisor(path), 1)
        self.assertEqual(sorted(r["title"] for r in events.query()), ["Start A", "Start B"])
        self.assertEqual(events.ingest_supervisor(path), 0)

    def test_ingest_fingerprint_survives_growth(self):
        path = os.path.join(self.tmp, "events.jsonl")
        now = int(time.time())
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self._line(now - 50, "a"))
        events.ingest_supervisor(path)
        for i in range(10):   # wächst über 256 Bytes hinaus
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(self._line(now - 40 + i, f"n{i}"))
            self.assertEqual(events.ingest_supervisor(path), 1)
        self.assertEqual(events.count(), 11)

    def test_ingest_legacy_state_without_fingerprint(self):
        path = os.path.join(self.tmp, "events.jsonl")
        now = int(time.time())
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self._line(now - 50, "alt"))
        events._ensure()
        with store.transaction() as conn:
            conn.execute("INSERT INTO events_meta(key, value) VALUES(?, ?)",
                         ("ingest:" + os.path.abspath(path),
                          json.dumps({"inode": os.stat(path).st_ino, "offset": os.stat(path).st_size})))
        self.assertEqual(events.ingest_supervisor(path), 0)   # schon gelesen – nicht doppelt


class ShutdownTest(unittest.TestCase):
    """server.py als Prozess: Der Supervisor schreibt „Container wird beendet“ und beendet gleich danach das Dashboard. RUN_DIR
    ist nach dem Neuerstellen des Containers weg – was bis dahin nicht im Protokoll steht, fehlt für immer."""

    def test_event_written_just_before_sigterm_is_kept(self):
        tmp = tempfile.mkdtemp(prefix="ntpgui-ende-")
        self.addCleanup(shutil.rmtree, tmp, True)
        data, run, req = (os.path.join(tmp, name) for name in ("data", "run", "web"))
        for folder in (data, run, req):
            os.mkdir(folder)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = dict(os.environ, NTPGUI_DATA_DIR=data, NTPGUI_RUN_DIR=run, NTPGUI_REQUEST_DIR=req, WEB_PORT=str(port),
                   WEB_BIND="127.0.0.1", PYTHONUNBUFFERED="1")
        app = Path(__file__).resolve().parents[1] / "app"

        def write(folder, title):
            with open(os.path.join(folder, "events.jsonl"), "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"t": int(time.time()), "kind": "service", "level": "info", "title": title,
                                         "data": {"exit": 0}}) + "\n")

        def titles():
            try:
                with contextlib.closing(sqlite3.connect(os.path.join(data, store.DB_NAME), timeout=10)) as conn:
                    return [row[0] for row in conn.execute("SELECT title FROM events WHERE source = 'supervisor' ORDER BY id")]
            except sqlite3.Error:
                return []

        write(run, "ntp-gui gestartet")
        with open(os.path.join(tmp, "server.log"), "w", encoding="utf-8") as log:
            proc = subprocess.Popen([sys.executable, str(app / "server.py")], cwd=str(app), env=env, stdout=log, stderr=log)
            try:
                def ready():
                    with contextlib.suppress(OSError):
                        socket.create_connection(("127.0.0.1", port), 1).close()
                        return bool(titles())
                    return False
                deadline = time.monotonic() + 60
                while not ready():
                    self.assertLess(time.monotonic(), deadline, "Server startet nicht")
                    time.sleep(0.05)
                # Gerade wurde eingelesen, der nächste Durchgang käme erst nach EVENTS_INTERVAL.
                write(req, "DNS-Weiterleiter beendet")
                write(run, "Container wird beendet")
                proc.send_signal(signal.SIGTERM)
                self.assertEqual(proc.wait(30), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        shutil.rmtree(run)
        self.assertEqual(titles(), ["ntp-gui gestartet", "Container wird beendet", "DNS-Weiterleiter beendet"])
        # Benachrichtigt wird erst nach dem Neustart: Die Position steht noch vor dem Ereignis.
        with contextlib.closing(sqlite3.connect(os.path.join(data, store.DB_NAME), timeout=10)) as conn:
            position = conn.execute("SELECT value FROM notify_meta WHERE key = 'last_id'").fetchone()
            ident = conn.execute("SELECT id FROM events WHERE title = 'Container wird beendet'").fetchone()[0]
        self.assertIsNotNone(position)
        self.assertLess(int(position[0]), ident)


if __name__ == "__main__":
    unittest.main()
