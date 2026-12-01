"""Versionswechsel (1.13): Sicherung vor der Migration, Ereignis mit Zeitleistenmarker, Hinweis „Was ist neu“.

- Start mit last_version=1.12.1 und VERSION=1.13.0: genau eine Sicherung vor-update-1.12.1-…, ein Ereignis
  update/info mit Marker, der Hinweis erscheint einmal und ist nach dem Quittieren weg.
- Zweiter Start ohne Wechsel: keine neue Sicherung, kein Ereignis.
- Nach vier Wechseln genau 3 Sicherungen vor einem Update; andere Sicherungen bleiben unberührt.
- Downgrade: Warnhinweis mit Verweis auf die passende Sicherung.
- Sicherungsordner nicht beschreibbar: Start läuft durch, Hinweis mit Ursache erscheint.
- Keine ausgehende Verbindung; die Benachrichtigung geht an keinen Kanal und ist kein „Update verfügbar“.
- server.py sichert vor der Migration von settings.json und Datenbank (echter Start als Prozess).
"""

import base64
import errno
import http.client
import json
import os
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402

import apiv1  # noqa: E402
import backup  # noqa: E402
import events  # noqa: E402
import history  # noqa: E402
import notify  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import timeline  # noqa: E402
import versionwatch  # noqa: E402

T0 = 1_796_000_000.0


class DataDirCase(unittest.TestCase):
    """Eigenes Datenverzeichnis mit settings.json und Datenbank wie nach einem Lauf von 1.12.1."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ntpgui-versionswechsel-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for patch in (mock.patch.object(settings, "DATA_DIR", self.tmp),
                      mock.patch.object(settings, "SETTINGS_FILE", os.path.join(self.tmp, "settings.json")),
                      mock.patch.dict(os.environ, {}, clear=False)):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop(versionwatch.ENV_SWITCH, None)
        store.close_all()
        events._STATE["ready_for"] = None
        versionwatch._MEMORY.clear()
        self.addCleanup(versionwatch._MEMORY.clear)
        self.addCleanup(store.close_all)
        self.addCleanup(events._STATE.update, {"ready_for": None})

    def install(self, last_version="1.12.1", schema=3):
        with open(settings.SETTINGS_FILE, "w", encoding="utf-8") as handle:
            json.dump({"schema": schema, "values": {"web_title": "Zeitserver"}}, handle)
        store.migrate("events", events._SCHEMA)
        store.execute("INSERT INTO events(t, kind, level, title, data) VALUES(?, 'startup', 'info', "
                      "'ntp-gui gestartet', ?)", (T0 - 2 * 86400, json.dumps({"version": last_version})))
        store.close_all()
        events._STATE["ready_for"] = None
        if last_version:
            self.write_state(last_version, T0 - 86400)

    def write_state(self, version, t):
        with open(os.path.join(self.tmp, versionwatch.STATE_NAME), "w", encoding="utf-8") as handle:
            json.dump({"v": 1, "last_version": version, "t": t, "change": None}, handle)

    def update_backups(self):
        names = [item["name"] for item in backup.stored() if item["kind"] == "update"]
        return sorted(names, key=lambda n: (backup.update_order(n), backup._UPDATE_RE.match(n).group("stamp")))

    def add_startup(self, version, t):
        """Start-Ereignis wie vom Supervisor (nach prepare() eingelesen)."""
        store.migrate("events", events._SCHEMA)
        store.execute("INSERT INTO events(t, kind, level, title, data) VALUES(?, 'startup', 'info', "
                      "'ntp-gui gestartet', ?)", (t, json.dumps({"version": version})))
        store.close_all()
        events._STATE["ready_for"] = None

    def version_events(self):
        store.migrate("events", events._SCHEMA)
        return [e for e in events.query(kinds=["update"], limit=50) if e["data"].get("subject") == "version_change"]

    def start(self, version, now, env=None):
        """Wie server.py: prepare() vor allem anderen, dann (main) das Ereignis."""
        change = versionwatch.prepare(version, now=now, env=env)
        store.migrate("events", events._SCHEMA)
        versionwatch.emit_pending(events.emit)
        return change


class AkzeptanzTest(DataDirCase):
    def test_update_sichert_einmal_meldet_und_zeigt_hinweis_einmal(self):
        self.install("1.12.1")
        with open(settings.SETTINGS_FILE, "rb") as handle:
            before = handle.read()
        change = self.start("1.13.0", T0)
        self.assertEqual(change["direction"], "up")
        names = self.update_backups()
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].startswith("vor-update-1.12.1-"), names)
        folder = os.path.join(backup.backup_dir(), names[0])
        self.assertEqual(sorted(os.listdir(folder)), ["ntp-gui.db", "reihenfolge.txt", "settings.json"])
        self.assertEqual(backup.update_order(names[0]), 1)
        with open(os.path.join(folder, "settings.json"), "rb") as handle:
            self.assertEqual(handle.read(), before)   # unverändert, vor jeder Migration
        conn = sqlite3.connect(os.path.join(folder, "ntp-gui.db"))
        try:
            self.assertEqual(conn.execute("SELECT count(*) FROM events WHERE kind = 'startup'").fetchone()[0], 1)
        finally:
            conn.close()
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(os.path.join(folder, "ntp-gui.db")).st_mode & 0o777, 0o600)
        # Ereignis mit Marker
        found = self.version_events()
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["level"], found[0]["title"]), ("info", "Update von 1.12.1 auf 1.13.0"))
        self.assertIs(found[0]["data"]["notify"], False)
        marks = timeline.markers(T0 - 3600, time.time() + 3600)
        self.assertIn(("restart", "Update von 1.12.1 auf 1.13.0"), [(m["group"], m["title"]) for m in marks])
        # Hinweis einmal, nach dem Quittieren weg
        note = versionwatch.brief(False)
        self.assertEqual((note["from"], note["to"], note["direction"]), ("1.12.1", "1.13.0", "up"))
        self.assertEqual(note["backup"], names[0])
        self.assertIsNone(versionwatch.brief(True))   # WEB_READONLY: kein Hinweis (✕ ginge nicht)
        self.assertTrue(versionwatch.close(now=T0 + 60))
        self.assertIsNone(versionwatch.brief(False))
        self.assertFalse(versionwatch.close())
        # Zweiter Start ohne Wechsel: nichts Neues
        self.assertIsNone(self.start("1.13.0", T0 + 3600))
        self.assertEqual(self.update_backups(), names)
        self.assertEqual(len(self.version_events()), 1)
        self.assertIsNone(versionwatch.brief(False))

    def test_vier_wechsel_ergeben_drei_sicherungen(self):
        self.install("1.12.1")
        os.makedirs(backup.backup_dir(), exist_ok=True)
        others = ["nacht-20261101.tar.gz", "vor-wiederherstellung-20261101-120000.tar.gz"]
        for name in others:
            with open(os.path.join(backup.backup_dir(), name), "wb") as handle:
                handle.write(b"x")
        versions = ["1.13.0", "1.13.1", "1.14.0", "1.15.0"]
        for i, version in enumerate(versions):
            self.start(version, T0 + i * 86400)
        names = self.update_backups()
        self.assertEqual(len(names), backup.KEEP_UPDATE)
        self.assertEqual([n.split("-")[2] for n in names], ["1.13.0", "1.13.1", "1.14.0"])
        for name in others:
            self.assertTrue(os.path.exists(os.path.join(backup.backup_dir(), name)), name)
        self.assertEqual(len(self.version_events()), 4)

    def test_rotation_nach_zeit_nicht_nach_versionsnamen(self):
        self.install("1.9.0")
        self.start("1.10.0", T0)                  # vor-update-1.9.0-…  (älteste)
        self.start("1.11.0", T0 + 86400)          # vor-update-1.10.0-…
        self.start("1.12.0", T0 + 2 * 86400)      # vor-update-1.11.0-…
        self.start("1.13.0", T0 + 3 * 86400)      # vor-update-1.12.0-…
        self.assertEqual([n.split("-")[2] for n in self.update_backups()], ["1.10.0", "1.11.0", "1.12.0"])


class FalscheUhrTest(DataDirCase):
    """Beim Start eines Zeitservers kann die Systemuhr falsch gehen (Pi ohne RTC, falsche RTC)."""

    def test_uhr_hinter_vorhandenen_sicherungen_neue_bleibt(self):
        self.install("1.12.1")
        for i, version in enumerate(["1.13.0", "1.13.1", "1.13.2"]):
            self.start(version, T0 + i * 86400)
            self.add_startup(version, T0 + i * 86400 + 10)
        change = self.start("1.14.0", 10 * 365 * 86400.0)   # Uhr steht 1979
        names = self.update_backups()
        self.assertEqual(len(names), backup.KEEP_UPDATE)
        self.assertIn(change["backup"], names)                 # die gerade angelegte gibt es wirklich
        self.assertEqual(names[-1], change["backup"])
        self.assertEqual([n.split("-")[2] for n in names], ["1.13.0", "1.13.1", "1.13.2"])
        self.assertEqual(versionwatch.brief(False)["backup"], change["backup"])

    def test_startereignis_in_der_zukunft_ist_kein_dauernder_zwischenlauf(self):
        self.install("1.12.1")
        os.unlink(os.path.join(self.tmp, versionwatch.STATE_NAME))
        self.add_startup("1.12.1", T0 + 365 * 86400)          # einmal mit Uhr in der Zukunft gestartet
        self.add_startup("1.12.1", T0 - 3600)
        first = self.start("1.13.0", T0)
        self.assertEqual((first["from"], first["direction"]), ("1.12.1", "up"))
        self.add_startup("1.13.0", T0 + 10)
        for i in range(1, 5):
            self.assertIsNone(self.start("1.13.0", T0 + i * 3600), i)
            self.add_startup("1.13.0", T0 + i * 3600 + 10)
        self.assertEqual(self.update_backups(), [first["backup"]])
        self.assertEqual(len(self.version_events()), 1)

    def test_zwischenlauf_wird_nach_nummer_erkannt_auch_mit_uhr_zurueck(self):
        self.install("1.12.1")
        self.start("1.13.0", T0)
        self.add_startup("1.13.0", T0 + 10)
        self.add_startup("1.12.1", T0 - 30 * 86400)           # ältere Version, Uhr stand zurück
        change = self.start("1.13.0", T0 + 7200)
        self.assertEqual((change["from"], change["direction"]), ("1.12.1", "up"))

    def test_zustandsdatei_merkt_ereignisnummer(self):
        self.install("1.12.1")
        self.start("1.13.0", T0)
        top = store.query("SELECT max(id) FROM events")[0][0]
        with open(os.path.join(self.tmp, versionwatch.STATE_NAME), encoding="utf-8") as handle:
            saved = json.load(handle)["event_id"]
        self.assertIsInstance(saved, int)
        self.assertLess(saved, top)   # Ereignis „Update von …“ kam erst nach prepare()
        self.add_startup("1.13.0", T0 + 10)
        self.assertIsNone(self.start("1.13.0", T0 + 60))
        with open(os.path.join(self.tmp, versionwatch.STATE_NAME), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["event_id"], store.query("SELECT max(id) FROM events")[0][0])

    def test_datenbank_ersetzt_faellt_auf_zeitfenster_zurueck(self):
        self.install("1.12.1")
        with open(os.path.join(self.tmp, versionwatch.STATE_NAME), "w", encoding="utf-8") as handle:
            json.dump({"v": 1, "last_version": "1.13.0", "t": T0 - 86400, "event_id": 999999, "change": None},
                      handle)
        self.add_startup("1.12.1", T0 - 3600)
        change = self.start("1.13.0", T0)
        self.assertEqual((change["from"], change["direction"]), ("1.12.1", "up"))

    def test_sicherung_mit_zukunftsdatum_verdraengt_keine_echte(self):
        self.install("1.12.1")
        self.start("1.13.0", T0 + 365 * 86400)                # Uhr ein Jahr vor
        self.add_startup("1.13.0", T0 + 365 * 86400 + 10)
        for i, version in enumerate(["1.13.1", "1.14.0", "1.15.0"], start=1):
            change = self.start(version, T0 + i * 86400)
            self.add_startup(version, T0 + i * 86400 + 10)
            self.assertIn(change["backup"], self.update_backups())
        self.assertEqual([n.split("-")[2] for n in self.update_backups()], ["1.13.0", "1.13.1", "1.14.0"])

    def test_ohne_nummer_aelteste_zuerst(self):
        os.makedirs(backup.backup_dir(), exist_ok=True)
        for name in ("vor-update-1.11.0-20300101-000000", "vor-update-1.12.0-20200101-000000"):
            os.makedirs(os.path.join(backup.backup_dir(), name))
        with open(settings.SETTINGS_FILE, "w", encoding="utf-8") as handle:
            json.dump({"schema": 3, "values": {}}, handle)
        name = backup.save_update("1.12.1", T0, keep=2)
        self.assertEqual(backup.update_order(name), 1)
        self.assertEqual(self.update_backups(), ["vor-update-1.11.0-20300101-000000", name])

    def test_unsinnige_nummer_zaehlt_als_null(self):
        os.makedirs(os.path.join(backup.backup_dir(), "vor-update-1.12.0-20200101-000000"))
        for text in ("x", "-3", "99999999999", ""):
            with open(os.path.join(backup.backup_dir(), "vor-update-1.12.0-20200101-000000",
                                   backup.UPDATE_ORDER), "w", encoding="ascii") as handle:
                handle.write(text)
            self.assertEqual(backup.update_order("vor-update-1.12.0-20200101-000000"), 0, text)


class DowngradeTest(DataDirCase):
    def test_downgrade_warnt_und_nennt_sicherung(self):
        self.install("1.12.1")
        self.start("1.13.0", T0)
        older = self.update_backups()[0]
        versionwatch.close(now=T0 + 10)
        change = self.start("1.12.1", T0 + 86400)
        self.assertEqual(change["direction"], "down")
        note = versionwatch.brief(False)
        self.assertEqual(note["direction"], "down")
        self.assertEqual(note["previous_backup"], older)
        self.assertTrue(note["backup"].startswith("vor-update-1.13.0-"))
        event = self.version_events()[0]
        self.assertEqual(event["level"], "warn")
        self.assertEqual(event["title"], "Ältere Version gestartet: 1.13.0 → 1.12.1")
        marks = timeline.markers(T0, time.time() + 3600)
        self.assertIn("restart", [m["group"] for m in marks if m["title"].startswith("Ältere Version")])

    def test_downgrade_ohne_passende_sicherung(self):
        self.install("1.14.0")
        self.start("1.13.0", T0)
        note = versionwatch.brief(False)
        self.assertEqual(note["direction"], "down")
        self.assertIsNone(note["previous_backup"])

    def test_richtung(self):
        cases = [("1.12.1", "1.13.0", "up"), ("1.13.0", "1.12.1", "down"), ("1.9.0", "1.10.0", "up"),
                 ("1.13", "1.13.0", "same"), ("1.13.0-rc1", "1.13.0", "up"), ("1.13.0", "1.13.0-rc1", "down"),
                 ("1.13.0+a", "1.13.0+b", "unknown"), (None, "1.13.0", "unknown"), ("x", "1.13.0", "unknown")]
        for old, new, want in cases:
            if want == "same":
                self.assertEqual(versionwatch._parts(old)[0], versionwatch._parts(new)[0])
                continue
            self.assertEqual(versionwatch.direction(old, new), want, (old, new))


class FehlerTest(DataDirCase):
    def test_sicherungsordner_nicht_beschreibbar_start_laeuft_durch(self):
        self.install("1.12.1")
        with open(backup.backup_dir(), "w", encoding="utf-8") as handle:   # Ordner ist keiner: auch als root
            handle.write("kein Ordner")
        change = self.start("1.13.0", T0)
        self.assertIsNone(change["backup"])
        self.assertEqual(change["backup_error"], "Ordner für Sicherungen ist keiner")
        note = versionwatch.brief(False)
        self.assertEqual(note["backup_error"], change["backup_error"])
        self.assertEqual(self.version_events()[0]["data"]["backup_error"], change["backup_error"])

    def test_schreibgeschuetzt_nennt_ursache(self):
        self.install("1.12.1")
        with mock.patch.object(backup.tempfile, "mkdtemp", side_effect=OSError(errno.EROFS, "Read-only file system")):
            change = self.start("1.13.0", T0)
        self.assertEqual(change["backup_error"], "Datenträger schreibgeschützt")
        self.assertEqual(self.update_backups(), [])
        self.assertEqual([n for n in os.listdir(backup.backup_dir()) if n.startswith(".vor-update-")], [])

    def test_datentraeger_fast_voll(self):
        self.install("1.12.1")
        usage = shutil._ntuple_diskusage(10 ** 9, 10 ** 9 - 1024, 1024)
        with mock.patch.object(backup.shutil, "disk_usage", return_value=usage):
            change = self.start("1.13.0", T0)
        self.assertEqual(change["backup_error"], "Datenträger voll")
        self.assertEqual(self.update_backups(), [])

    def test_zustand_nicht_schreibbar(self):
        self.install("1.12.1")
        with mock.patch.object(versionwatch.tempfile, "mkstemp", side_effect=OSError(errno.EROFS, "ro")):
            change = self.start("1.13.0", T0)
            self.assertEqual(change["direction"], "up")
            self.assertIsNotNone(versionwatch.brief(False))   # im Speicher für diesen Lauf
            self.assertEqual(len(self.version_events()), 1)
            versionwatch.emit_pending(events.emit)
            self.assertEqual(len(self.version_events()), 1)

    def test_prepare_wirft_nie(self):
        self.install("1.12.1")
        with mock.patch.object(versionwatch, "_prepare", side_effect=RuntimeError("kaputt")):
            self.assertIsNone(versionwatch.prepare("1.13.0"))
        with mock.patch.object(versionwatch, "_read", side_effect=RuntimeError("kaputt")):
            self.assertFalse(versionwatch.emit_pending(events.emit))
            self.assertIsNone(versionwatch.brief(False))

    def test_abschaltbar(self):
        self.install("1.12.1")
        change = self.start("1.13.0", T0, env={versionwatch.ENV_SWITCH: "false"})
        self.assertTrue(change["backup_disabled"])
        self.assertEqual(self.update_backups(), [])
        self.assertTrue(versionwatch.brief(False)["backup_disabled"])
        self.assertTrue(versionwatch.enabled({}))
        self.assertTrue(versionwatch.enabled({versionwatch.ENV_SWITCH: "true"}))
        self.assertFalse(versionwatch.enabled({versionwatch.ENV_SWITCH: "aus"}))

    def test_kaputte_zustandsdatei(self):
        self.install("1.12.1")
        with open(os.path.join(self.tmp, versionwatch.STATE_NAME), "w", encoding="utf-8") as handle:
            handle.write("{kaputt")
        change = self.start("1.13.0", T0)   # Version aus dem Start-Ereignis
        self.assertEqual(change["from"], "1.12.1")


class ErkennungTest(DataDirCase):
    def test_frische_installation(self):
        self.assertIsNone(self.start("1.13.0", T0))
        self.assertEqual(self.update_backups(), [])
        self.assertEqual(self.version_events(), [])
        with open(os.path.join(self.tmp, versionwatch.STATE_NAME), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["last_version"], "1.13.0")
        self.assertIsNone(versionwatch.brief(False))

    def test_update_von_version_ohne_zustandsdatei(self):
        self.install("1.12.1", schema=3)
        os.unlink(os.path.join(self.tmp, versionwatch.STATE_NAME))
        change = self.start("1.13.0", T0)
        self.assertEqual((change["from"], change["direction"]), ("1.12.1", "up"))
        self.assertTrue(self.update_backups()[0].startswith("vor-update-1.12.1-"))

    def test_bestehende_installation_ohne_jede_version(self):
        with open(settings.SETTINGS_FILE, "w", encoding="utf-8") as handle:
            json.dump({"schema": 3, "values": {}}, handle)
        change = self.start("1.13.0", T0)
        self.assertEqual((change["from"], change["direction"]), (None, "unknown"))
        self.assertTrue(self.update_backups()[0].startswith("vor-update-unbekannt-"))
        self.assertEqual(self.version_events()[0]["title"], "Update auf 1.13.0 (vorherige Version unbekannt)")

    def test_zwischendurch_lief_eine_aeltere_version(self):
        self.install("1.12.1")
        self.start("1.13.0", T0)
        # 1.12.1 läuft wieder (kennt die Datei nicht) und schreibt nur ihr Start-Ereignis.
        store.execute("INSERT INTO events(t, kind, level, title, data) VALUES(?, 'startup', 'info', "
                      "'ntp-gui gestartet', '{\"version\": \"1.12.1\"}')", (T0 + 3600,))
        store.close_all()
        events._STATE["ready_for"] = None
        change = self.start("1.13.0", T0 + 7200)
        self.assertEqual((change["from"], change["direction"]), ("1.12.1", "up"))

    def test_ungueltige_version_aendert_nichts(self):
        self.install("1.12.1")
        self.assertIsNone(self.start("selbst-gebaut", T0))
        self.assertEqual(self.update_backups(), [])


class SchutzTest(DataDirCase):
    def test_keine_ausgehende_verbindung(self):
        self.install("1.12.1")
        attempts = []

        def deny(*args, **kwargs):
            attempts.append(args)
            raise AssertionError("ausgehende Verbindung")

        with mock.patch.object(socket.socket, "connect", deny), \
                mock.patch.object(socket.socket, "connect_ex", deny), \
                mock.patch.object(socket, "create_connection", deny), \
                mock.patch.object(socket, "getaddrinfo", deny):
            self.start("1.13.0", T0)
            versionwatch.brief(False)
            versionwatch.close()
            self.start("1.12.1", T0 + 86400)
            versionwatch.brief(False)
        self.assertEqual(attempts, [])

    def test_geht_an_keinen_kanal_und_ist_kein_update_hinweis(self):
        self.install("1.12.1")
        self.start("1.13.0", T0)
        self.start("1.12.1", T0 + 86400)
        router = notify.ChannelRouter({"min_level": "info", "kinds": [], "debounce_min": 0, "resolved": True},
                                      clock=lambda: 0.0, wall=lambda: T0)
        for event in self.version_events():
            self.assertEqual(router.offer(event), [], event["title"])
            self.assertNotIn("verfügbar", event["title"])
            self.assertEqual(notify.subject_key(event), "update:version_change")

    def test_sicherung_nicht_herunterladbar(self):
        self.install("1.12.1")
        self.start("1.13.0", T0)
        name = self.update_backups()[0]
        self.assertIsNone(backup.stored_path(name))
        item = next(i for i in backup.stored() if i["name"] == name)
        self.assertFalse(item["download"])
        self.assertGreater(item["size"], 0)
        for bad in ("vor-update-../x-20261130-120000", "vor-update-1.12.1-20261130-120000/settings.json",
                    "vor-update-1.12.1-2026113-120000", "vor-update-1.12.1/../../x"):
            self.assertIsNone(backup._STORED_RE.match(bad), bad)
        self.assertEqual(backup.update_label("../../etc"), "unbekannt")

    def test_link_statt_ordner_wird_ignoriert(self):
        os.makedirs(backup.backup_dir())
        target = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, target, True)
        os.symlink(target, os.path.join(backup.backup_dir(), "vor-update-1.12.1-20261130-120000"))
        self.assertEqual(self.update_backups(), [])

    def test_datenbank_als_link_wird_nicht_kopiert(self):
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other, True)
        real = os.path.join(other, "fremd.db")
        sqlite3.connect(real).close()
        store.close_all()
        if os.path.lexists(store.path()):
            os.unlink(store.path())
        os.symlink(real, store.path())
        with self.assertRaises(OSError):
            backup._copy_db(store.path(), os.path.join(self.tmp, "kopie.db"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "kopie.db")))
        self.assertIsNone(versionwatch._open_ro())
        self.assertFalse(backup.regular_file(os.path.join(self.tmp, "gibt-es-nicht")))

    def test_beschreibbarer_ausweichpfad_nur_bei_wal_ohne_shm(self):
        self.install("1.12.1")
        db = store.path()
        real_connect = sqlite3.connect

        def ro_fails(target, *args, **kwargs):
            if "mode=ro" in str(target):
                raise sqlite3.OperationalError("unable to open database file")
            return real_connect(target, *args, **kwargs)

        dest = os.path.join(self.tmp, "kopie.db")
        with mock.patch.object(backup.sqlite3, "connect", side_effect=ro_fails):
            with self.assertRaises(sqlite3.Error):
                backup._copy_db(db, dest)
            self.assertFalse(os.path.exists(db + "-shm"))
            with open(db + "-wal", "wb"):
                pass
            self.assertTrue(backup._copy_db(db, dest))
        self.assertEqual(stat.S_IMODE(os.stat(dest).st_mode), 0o600)

    def test_hilfe_zu_schluesseln_nennt_alte_werte_in_den_ordnern(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "app" / "static" / "js" / "help-api.js").read_text(encoding="utf-8")
        self.assertIn("`vor-update-…`", text)
        self.assertIn("Sicherung vor einem Update", text)
        script = (root / "tests" / "container-test.sh").read_text(encoding="utf-8")
        self.assertIn("NTPGUI_VERSION=\"$version\"", script)
        self.assertIn("BACKUP_BEFORE_UPDATE=false", script)

    def test_scope_der_quittung(self):
        self.assertEqual(apiv1.required_scope("POST", "/api/version/notice"), "admin")
        self.assertEqual(apiv1.required_scope("POST", "/api/v1/version/notice"), "admin")


class ServerApiTest(unittest.TestCase):
    """POST /api/version/notice: nur angemeldet, mit CSRF-Kopf, strenge Eingabe; ui.version_change im Status."""

    @classmethod
    def setUpClass(cls):
        import server
        cls.server = server
        cls.tmp = tempfile.mkdtemp(prefix="ntpgui-versionswechsel-api-")
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": "geheim123"}),
        ]
        for patch in cls.patches:
            patch.start()
        os.environ.pop("WEB_READONLY", None)
        store.close_all()
        versionwatch._MEMORY.clear()
        server.AUTH_CACHE.clear()
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        stop_http_server(cls.httpd)
        for patch in reversed(cls.patches):
            patch.stop()
        store.close_all()
        versionwatch._MEMORY.clear()
        cls.server.AUTH_CACHE.clear()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        data = json.dumps(body).encode() if body is not None else None
        hdrs = dict(headers or {})
        if data is not None:
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            return resp.status, json.loads(raw)
        except ValueError:
            return resp.status, raw

    def basic(self, csrf=True):
        out = {"Authorization": "Basic " + base64.b64encode(b"admin:geheim123").decode()}
        if csrf:
            out["X-NTP-GUI"] = "1"
        return out

    def test_quittieren(self):
        with open(os.path.join(self.tmp, versionwatch.STATE_NAME), "w", encoding="utf-8") as handle:
            json.dump({"v": 1, "last_version": "1.13.0", "t": T0, "change": {
                "from": "1.12.1", "to": "1.13.0", "direction": "up", "t": T0, "backup": None, "event": True}}, handle)
        self.assertEqual(self.request("POST", "/api/version/notice", {"action": "close"})[0], 401)
        self.assertEqual(self.request("POST", "/api/version/notice", {"action": "close"}, self.basic(False))[0], 403)
        self.assertEqual(self.request("POST", "/api/version/notice", {"action": "weg"}, self.basic())[0], 400)
        self.assertEqual(self.server.build_status()["ui"]["version_change"]["to"], "1.13.0")
        status, payload = self.request("POST", "/api/version/notice", {"action": "close"}, self.basic())
        self.assertEqual((status, payload), (200, {"closed": True}))
        self.assertIsNone(self.server.build_status()["ui"]["version_change"])
        status, payload = self.request("POST", "/api/v1/version/notice", {"action": "close"}, self.basic())
        self.assertEqual((status, payload), (200, {"closed": False}))

    def test_liste_zeigt_sicherung_vor_update(self):
        folder = os.path.join(self.tmp, backup.BACKUP_DIR, "vor-update-1.12.1-20261130-120000")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")
        status, payload = self.request("GET", "/api/backup/list", headers=self.basic())
        self.assertEqual(status, 200)
        self.assertEqual(payload["keep_update"], 3)
        item = next(i for i in payload["backups"] if i["name"] == "vor-update-1.12.1-20261130-120000")
        self.assertEqual((item["kind"], item["download"]), ("update", False))
        status, _ = self.request("GET", "/api/backup?name=vor-update-1.12.1-20261130-120000", headers=self.basic())
        self.assertEqual(status, 404)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_month_db(path, days=30, interval=10, now=None):
    """Datenbank mit `days` Tagen Verlauf im Takt `interval` (wie HISTORY_INTERVAL=10) und einigen Ereignissen."""
    now = now or time.time()
    store.migrate("history", history._SCHEMA, path)
    store.migrate("events", events._SCHEMA, path)
    sample = {"offset": 1e-5, "rms": 2e-6, "freq": -3.25, "stratum": 1, "served": 1000,
              "sources": {"ptbtime1.ptb.de": {"o": 1e-4, "s": "*", "k": "^", "j": 2e-5},
                          "ptbtime2.ptb.de": {"o": 2e-4, "s": "+", "k": "^", "j": 3e-5}},
              "gps": {"used": 8, "seen": 12, "hdop": 0.9, "snr": 33.5, "mode": 3, "cn4": 41.0}}
    start = int(now) - days * 86400
    total = days * 86400 // interval
    batch = []
    with store.transaction(path) as conn:
        for i in range(total):
            t = start + i * interval
            batch.append((t, json.dumps(dict(sample, t=t), separators=(",", ":"))))
            if len(batch) >= 20000:
                conn.executemany("INSERT INTO samples(t, json) VALUES(?, ?)", batch)
                batch.clear()
        if batch:
            conn.executemany("INSERT INTO samples(t, json) VALUES(?, ?)", batch)
        conn.executemany("INSERT INTO events(t, kind, level, title, data) VALUES(?, ?, ?, ?, ?)",
                         [(start + i * 600, "source", "info", "Quelle gewechselt", "{}") for i in range(4000)])
        conn.execute("INSERT INTO events(t, kind, level, title, data) VALUES(?, 'startup', 'info', "
                     "'ntp-gui gestartet', '{\"version\": \"1.12.1\"}')", (now - 60,))
    store.close_all()
    return total


def start_server(data_dir, version, port, extra_env=None):
    """server.py als Prozess starten; gibt (Prozess, Sekunden bis „Dashboard auf“, Ausgabe)."""
    env = dict(os.environ, NTPGUI_DATA_DIR=data_dir, NTPGUI_RUN_DIR=os.path.join(data_dir, "run"),
               NTPGUI_VERSION=version, WEB_PORT=str(port), WEB_BIND="127.0.0.1", PYTHONUNBUFFERED="1")
    env.update(extra_env or {})
    begin = time.monotonic()
    proc = subprocess.Popen([sys.executable, str(APP / "server.py")], cwd=str(APP), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = []
    took = None
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            break
        lines.append(line)
        if "[web] Dashboard auf" in line:
            took = time.monotonic() - begin
            break
    return proc, took, "".join(lines)


def stop_server(proc):
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    if proc.stdout:
        proc.stdout.close()


class EchterStartTest(unittest.TestCase):
    """server.py als Prozess: Die Sicherung enthält den Stand vor der Migration von settings.json."""

    def test_sicherung_vor_der_migration(self):
        data = tempfile.mkdtemp(prefix="ntpgui-versionswechsel-start-")
        self.addCleanup(shutil.rmtree, data, True)
        with open(os.path.join(data, "settings.json"), "w", encoding="utf-8") as handle:
            json.dump({"schema": 3, "values": {"web_title": "Zeitserver"}}, handle)
        make_month_db(os.path.join(data, store.DB_NAME), days=1, interval=60)
        with open(os.path.join(data, versionwatch.STATE_NAME), "w", encoding="utf-8") as handle:
            json.dump({"v": 1, "last_version": "1.12.1", "t": time.time() - 3600, "change": None}, handle)
        proc, took, output = start_server(data, "1.13.0", free_port())
        try:
            self.assertIsNotNone(took, output)
            self.assertIn("Versionswechsel 1.12.1 → 1.13.0", output)
        finally:
            stop_server(proc)
        folders = [n for n in os.listdir(os.path.join(data, "sicherungen")) if n.startswith("vor-update-")]
        self.assertEqual(len(folders), 1)
        with open(os.path.join(data, "sicherungen", folders[0], "settings.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["schema"], 3)        # gesichert vor der Migration
        with open(os.path.join(data, "settings.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["schema"], settings.SCHEMA_VERSION)   # danach migriert
        conn = sqlite3.connect(os.path.join(data, store.DB_NAME))
        try:
            rows = conn.execute("SELECT level, title FROM events WHERE kind = 'update'").fetchall()
        finally:
            conn.close()
        self.assertEqual(rows, [("info", "Update von 1.12.1 auf 1.13.0")])


@unittest.skipUnless(os.environ.get("NTPGUI_STARTZEIT_MESSEN") == "1",
                     "Messung der Startverzögerung mit 30 Tagen Verlauf: NTPGUI_STARTZEIT_MESSEN=1")
class StartzeitMessung(unittest.TestCase):
    """Startverzögerung durch die Sicherung vor dem Update mit 30 Tagen Verlauf (Ergebnis in docs/)."""

    def test_messen(self):
        data = tempfile.mkdtemp(prefix="ntpgui-startzeit-")
        self.addCleanup(shutil.rmtree, data, True)
        with open(os.path.join(data, "settings.json"), "w", encoding="utf-8") as handle:
            json.dump({"schema": settings.SCHEMA_VERSION, "values": {"web_title": "Zeitserver"}}, handle)
        samples = make_month_db(os.path.join(data, store.DB_NAME))
        size = os.path.getsize(os.path.join(data, store.DB_NAME))
        base = os.environ.get("NTPGUI_STARTZEIT_PORT")
        port = int(base) if base else free_port()
        results = {}
        with open(os.path.join(data, versionwatch.STATE_NAME), "w", encoding="utf-8") as handle:
            json.dump({"v": 1, "last_version": "1.12.1", "t": time.time(), "change": None}, handle)
        # Erster Lauf wärmt Seitencache und Vorverdichtung an; gemessen wird ab dem zweiten.
        for label, version, env in (("Aufwärmen", "1.12.1", {}), ("ohne Wechsel", "1.12.1", {}),
                                    ("mit Wechsel", "1.13.0", {}), ("ohne Wechsel (danach)", "1.13.0", {})):
            proc, took, output = start_server(data, version, port, env)
            stop_server(proc)
            self.assertIsNotNone(took, output)
            results[label] = took
            backup_line = [line for line in output.splitlines() if "gesichert in" in line]
            if backup_line:
                results["Sicherung (Log)"] = backup_line[0]
        print(f"\n30 Tage Verlauf: {samples} Messpunkte, Datenbank {size / 2 ** 20:.0f} MiB", file=sys.stderr)
        for key, value in results.items():
            print(f"  {key}: {value if isinstance(value, str) else f'{value:.2f} s'}", file=sys.stderr)
        self.assertLess(results["mit Wechsel"] - results["ohne Wechsel"], 2.0)


if __name__ == "__main__":
    unittest.main()
