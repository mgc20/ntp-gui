"""Lebenszeichen empfangen (app/pingwatch.py), ohne HTTP-Server.

* Fristen: Ablauf, Neustart von ntp-gui, Rechnerneustart, Sprung der Uhrzeit.
* Je Vorfall ein Alarm, „wieder da“ löst auf, /fail meldet sofort und verlängert nichts.
* Bremsen: höchstens ein Wechsel je Sekunde und ein Schreibvorgang je Minute, ohne den letzten Stand zu verlieren.
* Token: nur in der Antwort auf das Anlegen, sonst nirgends; jede ungültige Anfrage bekommt dieselbe Antwort.
* Ohne Eintrag kein Thread; mehrere Threads gleichzeitig; Datenbankfehler halten die Überwachung nicht auf.
"""

import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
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

import egress  # noqa: E402
import events  # noqa: E402
import notify  # noqa: E402
import pingwatch  # noqa: E402
import store  # noqa: E402

HOUR = 3600
NOT_FOUND = (404, b"not found\n")
OK = (200, b"ok\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        patch = mock.patch.object(store, "DATA_DIR", self.tmp)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(store.close_all)
        self.now, self.wall, self.boot = 1000.0, 1_800_000_000.0, "boot-a"
        self.events = []
        self.watch = self.restart(flush=False)

    def restart(self, flush=True, load=True):
        """ntp-gui neu starten: neuer Speicher, dieselbe Datenbank."""
        if flush:
            self.watch.flush()
        self.watch = pingwatch.Watcher(clock=lambda: self.now, wall=lambda: self.wall, boot_id=lambda: self.boot,
                                       emit=lambda *args: self.events.append(args))
        if load:
            self.watch.load()
            self.watch.tick()
        return self.watch

    def reboot(self, uptime=30.0):
        """Rechner neu starten: neue Kennung, die Uhr seit dem Start beginnt von vorn."""
        self.watch.flush()
        self.boot = f"boot-{int(self.boot.partition('-')[2] or 0, 36) + 1}"
        self.now = uptime
        return self.restart(flush=False)

    def later(self, seconds):
        self.now += seconds
        self.wall += seconds
        self.watch.tick()

    def add(self, **data):
        made = self.watch.save({"name": "Datensicherung", "interval_s": HOUR, "grace_s": 600, **data})
        self.events.clear()
        return made

    def state(self, index=0):
        return self.watch.overview()[index]["state"]

    def titles(self):
        """Neue Meldungen der Art heartbeat seit dem letzten Aufruf."""
        out = [(e[1], e[2]) for e in self.events if e[0] == "heartbeat"]
        self.events.clear()
        return out

    def stored(self, column):
        return store.query(f"SELECT {column} FROM ping_checks")[0][0]


MISSING = ("warn", "Lebenszeichen h1 fehlt")
FAILED = ("warn", "Lebenszeichen h1 meldet Fehler")
BACK = ("info", "Lebenszeichen h1 wieder da")


class FristTest(Base):
    def test_ablauf_genau_nach_intervall_und_nachfrist(self):
        path = self.add()["path"]
        self.assertEqual(self.state(), "waiting")
        self.assertEqual(self.watch.handle(path), OK)
        self.watch.tick()
        self.assertEqual((self.state(), self.titles()), ("ok", []))
        self.later(HOUR + 599)
        self.assertEqual((self.state(), self.titles()), ("ok", []))
        self.later(1)
        self.assertEqual((self.state(), self.titles()), ("late", [MISSING]))
        self.later(10 * HOUR)
        self.assertEqual(self.titles(), [], "je Vorfall ein Alarm")
        self.watch.handle(path)
        self.watch.tick()
        self.assertEqual((self.state(), self.titles()), ("ok", [BACK]))

    def test_nie_ein_signal_wird_nach_der_vollen_frist_gemeldet(self):
        self.add()
        self.later(HOUR + 599)
        self.assertEqual(self.state(), "waiting")
        self.later(1)
        self.assertEqual((self.state(), self.titles()), ("late", [MISSING]))

    def test_ereignisdaten(self):
        path = self.add()["path"]
        self.later(HOUR + 600)
        self.later(1)
        self.watch.handle(path)
        self.watch.tick()
        self.assertEqual([e[3] for e in self.events], [{"subject": "h1", "resolves": False},
                                                       {"subject": "h1", "resolves": True}])
        problem, solved = ({"kind": e[0], "level": e[1], "title": e[2], "data": e[3]} for e in self.events)
        self.assertEqual(notify.subject_key(problem), notify.subject_key(solved))
        self.assertTrue(notify.resolves(solved))

    def test_uhrzeit_springt(self):
        path = self.add()["path"]
        self.watch.handle(path)
        for jump in (400 * 86400, -900 * 86400):
            self.wall += jump
            self.watch.tick()
            self.restart()
            self.assertEqual((self.state(), self.titles()), ("ok", []))
        self.now += HOUR + 600
        self.wall -= 5 * HOUR
        self.watch.tick()
        self.assertEqual(self.titles(), [MISSING])

    def test_fail_meldet_sofort_und_verlaengert_nicht(self):
        path = self.add()["path"]
        self.watch.handle(path)
        self.later(HOUR)
        seen = self.watch.overview()[0]["last_seen"]
        self.assertEqual(self.watch.handle(path + "/fail"), OK)
        self.watch.tick()
        self.assertEqual((self.state(), self.titles()), ("failed", [FAILED]))
        self.assertEqual(self.stored("last_boottime"), 1000.0)
        self.assertEqual(self.watch.overview()[0]["last_seen"], seen)
        self.later(10)
        self.watch.handle(path + "/fail")
        self.later(10 * HOUR)
        self.assertEqual((self.state(), self.titles()), ("failed", []), "derselbe Vorfall")
        self.watch.handle(path)
        self.watch.tick()
        self.assertEqual((self.state(), self.titles()), ("ok", [BACK]))

    def test_fehler_nach_fehlt_ist_derselbe_vorfall(self):
        path = self.add()["path"]
        self.later(HOUR + 600)
        self.later(5)
        self.watch.handle(path + "/fail")
        self.watch.tick()
        self.assertEqual((self.state(), self.titles()), ("failed", [MISSING]))
        self.later(5)
        self.watch.handle(path)
        self.watch.tick()
        self.assertEqual(self.titles(), [BACK])


class NeustartTest(Base):
    def test_laufende_frist_gilt_weiter(self):
        self.watch.handle(self.add()["path"])
        self.later(HOUR)
        self.restart()
        self.assertEqual((self.state(), self.titles()), ("ok", []))
        self.later(599)
        self.assertEqual(self.titles(), [])
        self.later(1)
        self.assertEqual(self.titles(), [MISSING])

    def test_abgelaufen_waehrend_ntp_gui_aus_war(self):
        path = self.add()["path"]
        self.watch.handle(path)
        self.watch.flush()
        self.now += 5 * HOUR
        self.restart(flush=False)
        self.assertEqual((self.state(), self.titles()), ("unclear", []))
        self.later(HOUR)
        self.restart()   # Frist läuft noch: kein neuer Beginn
        self.assertEqual(self.state(), "unclear")
        self.later(600)
        self.assertEqual((self.state(), self.titles()), ("late", [MISSING]))

    def test_unklar_wird_mit_signal_ohne_meldung_gut(self):
        path = self.add()["path"]
        self.watch.flush()
        self.now += 5 * HOUR
        self.restart(flush=False)
        self.watch.handle(path)
        self.watch.tick()
        self.assertEqual((self.state(), self.titles()), ("ok", []))

    def test_volle_frist_nur_einmal(self):
        self.add()
        self.watch.flush()
        self.now += 5 * HOUR
        self.restart(flush=False)
        self.watch.flush()
        self.now += 5 * HOUR
        self.restart(flush=False)
        self.assertEqual((self.state(), self.titles()), ("late", [MISSING]))

    def test_offener_vorfall_ueber_neustarts(self):
        for suffix, title, state in (("", MISSING, "late"), ("/fail", FAILED, "failed")):
            with self.subTest(state=state):
                made = self.add()
                if suffix:
                    self.watch.handle(made["path"] + suffix)
                self.later(HOUR + 600)
                self.assertEqual(self.titles(), [title])
                self.restart()
                for _ in range(4):
                    self.reboot()
                self.later(9 * HOUR)
                self.assertEqual((self.state(), self.titles()), (state, []), "schon gemeldet")
                self.watch.handle(made["path"])
                self.watch.tick()
                self.assertEqual(self.titles(), [BACK])
                self.watch.delete(made["id"])

    def test_rechnerneustart_volle_frist(self):
        self.watch.handle(self.add()["path"])
        self.later(HOUR + 500)
        self.reboot()
        self.assertEqual((self.state(), self.titles()), ("waiting", []))
        self.later(HOUR + 599)
        self.assertEqual(self.titles(), [])
        self.later(1)
        self.assertEqual(self.titles(), [MISSING])

    def test_dritter_rechnerneustart_ohne_signal(self):
        self.watch.handle(self.add()["path"])
        for number in (1, 2):
            self.reboot()
            self.assertEqual((self.state(), self.titles()), ("waiting", []), number)
            self.restart()   # Neustart nur von ntp-gui zählt nicht
            self.assertEqual(self.stored("reboots"), number)
        self.reboot()
        self.assertEqual((self.state(), self.titles()), ("late", [MISSING]))
        self.reboot()
        self.assertEqual(self.titles(), [], "nur einmal melden")

    def test_signal_setzt_die_zaehlung_zurueck(self):
        path = self.add()["path"]
        for _ in range(4):
            self.reboot()
            self.watch.handle(path)
        self.reboot()
        self.reboot()
        self.assertEqual((self.state(), self.titles()), ("waiting", []))

    def test_ohne_kennung_zaehlt_die_rueckwaerts_gelaufene_uhr(self):
        self.boot = ""
        self.restart()
        self.watch.handle(self.add()["path"])
        self.restart()
        self.assertEqual(self.state(), "ok")
        self.watch.flush()
        self.now = 20.0
        self.restart(flush=False)
        self.assertEqual((self.state(), self.stored("reboots")), ("waiting", 1))

    def test_echte_uhr_und_kennung(self):
        first = pingwatch.boottime()
        self.assertGreaterEqual(pingwatch.boottime(), first)
        self.assertEqual(pingwatch.read_boot_id("/gibt/es/nicht"), "")
        self.assertEqual(pingwatch.read_boot_id(), pingwatch.read_boot_id())
        with mock.patch.object(time, "clock_gettime", side_effect=OSError):
            self.assertGreater(pingwatch.boottime(), 0)


class BremseTest(Base):
    def writes(self):
        return mock.patch.object(store, "transaction", wraps=store.transaction)

    def test_hoechstens_ein_wechsel_je_sekunde(self):
        path = self.add()["path"]
        for _ in range(50):
            self.assertEqual(self.watch.handle(path), OK)
            self.assertEqual(self.watch.handle(path + "/fail"), OK)
            self.watch.tick()
        self.assertEqual((self.state(), self.titles()), ("ok", []))
        self.later(1)
        self.assertEqual((self.state(), self.titles()), ("failed", [FAILED]), "der letzte Stand geht nicht verloren")

    def test_aufgeschobener_wechsel_wird_ueberholt(self):
        path = self.add()["path"]
        self.watch.handle(path)
        self.watch.handle(path + "/fail")
        self.watch.handle(path)
        self.later(5)
        self.assertEqual((self.state(), self.titles()), ("ok", []))

    def test_beenden_holt_den_aufgeschobenen_wechsel_nach(self):
        path = self.add()["path"]
        self.watch.handle(path)
        self.watch.handle(path + "/fail")
        self.watch.flush()
        self.assertEqual((self.stored("state"), self.titles()), ("failed", [FAILED]))

    def test_ein_schreibvorgang_je_minute(self):
        path = self.add()["path"]
        self.watch.handle(path)
        self.watch.tick()
        with self.writes() as writes:
            for _ in range(59):
                self.watch.handle(path)
                self.later(1)
            self.assertEqual(writes.call_count, 0)
            self.watch.handle(path)
            self.later(1)
            self.assertEqual(writes.call_count, 1)
            self.later(120)
            self.assertEqual(writes.call_count, 1, "ohne Signal nichts zu schreiben")
            self.watch.handle(path + "/fail")
            self.watch.tick()
            self.assertEqual(writes.call_count, 2, "Zustandswechsel sofort")

    def test_beenden_schreibt_den_letzten_stand(self):
        path = self.add()["path"]
        self.watch.handle(path)
        self.watch.tick()
        self.later(20)
        self.watch.handle(path)
        self.watch.tick()
        self.assertEqual(self.stored("last_boottime"), 1000.0)
        self.watch.flush()
        self.assertEqual(self.stored("last_boottime"), 1020.0)

    def test_beenden_wartet_nicht_ewig(self):
        held, release = threading.Event(), threading.Event()

        def hold():
            with self.watch.work:
                held.set()
                release.wait(10)

        thread = threading.Thread(target=hold)
        thread.start()
        held.wait(10)
        try:
            with mock.patch.object(pingwatch, "FLUSH_WAIT", 0.05):
                self.watch.flush()
        finally:
            release.set()
            thread.join()

    def test_anfrage_ohne_datenbank(self):
        path = self.add()["path"]
        with mock.patch.object(store, "connect", side_effect=AssertionError("Datenbank benutzt")):
            self.assertEqual(self.watch.handle(path), OK)
            self.assertEqual(self.watch.handle(path + "/fail"), OK)
            self.assertEqual(self.watch.handle("/ping/" + "0" * 32), NOT_FOUND)

    def test_anfrage_wartet_nicht_auf_den_takt(self):
        path = self.add()["path"]
        with self.watch.work:   # langsamer Schreibvorgang im eigenen Thread
            result = []
            thread = threading.Thread(target=lambda: result.append(self.watch.handle(path)))
            thread.start()
            thread.join(5)
        self.assertEqual(result, [OK])

    def test_lesen_waehrend_der_takt_auf_die_datenbank_wartet(self):
        """Wer store.lock hält und dabei die Einträge liest (Sicherung, Filter), hängt nicht mit dem Takt fest."""
        self.watch.handle(self.add()["path"])
        with store.lock():
            tick = threading.Thread(target=self.watch.tick, daemon=True)
            tick.start()
            until = time.monotonic() + 5
            while self.watch.entries[next(iter(self.watch.entries))]["dirty"] and time.monotonic() < until:
                time.sleep(0.01)   # jetzt hält der Takt work und wartet auf die Datenbank
            seen = []
            reader = threading.Thread(target=lambda: seen.append(self.watch.overview()[0]["state"]), daemon=True)
            reader.start()
            reader.join(5)
            self.assertEqual(seen, ["ok"])
        tick.join(5)
        self.assertFalse(tick.is_alive())

    def test_schreibfehler_haelt_nichts_auf(self):
        path = self.add()["path"]
        out = io.StringIO()
        with mock.patch.object(store, "transaction", side_effect=sqlite3.OperationalError("locked")) as writes, \
                contextlib.redirect_stdout(out):
            self.watch.handle(path)
            for _ in range(30):
                self.later(1)
            self.assertEqual(writes.call_count, 1, "nicht bei jedem Takt neu versuchen")
            self.watch.handle(path + "/fail")
            self.watch.tick()
        self.assertEqual(self.titles(), [FAILED])
        self.assertNotIn(path[6:], out.getvalue())
        self.later(60)
        self.assertEqual(self.stored("state"), "failed")

    def test_zwei_threads_gleichzeitig(self):
        path = self.add()["path"]
        self.watch.clock = pingwatch.boottime
        self.watch.handle(path)
        stop, errors = threading.Event(), []

        def send(suffix):
            try:
                while not stop.is_set():
                    if self.watch.handle(path + suffix) != OK:
                        errors.append("abgelehnt")
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))

        threads = [threading.Thread(target=send, args=(s,)) for s in ("", "/fail")]
        with mock.patch.object(pingwatch, "CHANGE_GAP", 0.01):
            for thread in threads:
                thread.start()
            for _ in range(100):
                self.watch.tick()
                self.watch.overview()
                time.sleep(0.002)
            stop.set()
            for thread in threads:
                thread.join()
            self.watch.flush()
        self.assertEqual(errors, [])
        titles = self.titles()
        self.assertGreater(len(titles), 1)
        for number, title in enumerate(titles):   # Problem und Entwarnung immer im Wechsel
            self.assertEqual(title, BACK if number % 2 else FAILED)
        self.assertEqual(self.state() == "failed", titles[-1] == FAILED)


class AnfrageTest(Base):
    def test_gleiche_antwort_in_allen_fehlerfaellen(self):
        made = self.add()
        path, token = made["path"], made["token"]
        for bad in ("/ping", "/ping/", path + "/", path + "/fail/", path + "/start", path + "/fail/x", path[:-1],
                    path + "0", "/ping/" + token.upper() if token.upper() != token else "/ping/x", "/PING/" + token,
                    "/ping//" + token, "/ping/" + "ä" * 32, "/ping/" + "f" * 32, "/ping/../ping/" + token,
                    "/ping/%" + token, path + "\n", "", None, 5, b"/ping/" + token.encode()):
            with self.subTest(bad=bad):
                self.assertEqual(self.watch.handle(bad), NOT_FOUND)
        self.assertEqual(self.watch.handle(path, locked=True), NOT_FOUND)
        self.assertEqual(self.state(), "waiting", "nichts davon zählt als Signal")

    def test_ohne_eintrag_und_vor_dem_laden(self):
        self.assertEqual(self.watch.handle("/ping/" + "0" * 32), NOT_FOUND)
        path = self.add()["path"]
        self.restart(load=False)
        self.assertEqual(self.watch.handle(path), NOT_FOUND)
        self.watch.load()
        self.assertEqual(self.watch.handle(path), OK)

    def test_adressformen(self):
        path = self.add()["path"]
        for good in (path, path + "?rid=1", "http://192.168.1.20:8080" + path, path + "?x=/ping/y#z"):
            with self.subTest(good=good):
                self.assertEqual(self.watch.handle(good), OK)

    def test_vorhandener_sender_passt(self):
        base = "https://zeit.example.org" + self.add()["path"]
        for state, expected in (("up", "ok"), ("down", "failed")):
            url, _headers = egress.heartbeat_request(base, state)
            self.assertEqual(self.watch.handle(url), OK)
            self.later(2)
            self.assertEqual(self.state(), expected)

    def test_pfade(self):
        for path in ("/ping", "/ping/", "/ping/x", "/ping?x", "/ping/x/fail", "http://192.168.1.20/ping/x"):
            self.assertTrue(pingwatch.is_ping_path(path), path)
        for path in ("/", "/pingx", "/api/pings", "/api/ping/x", "/?/ping/x", "", None):
            self.assertFalse(pingwatch.is_ping_path(path), path)


class TokenTest(Base):
    def test_token_nur_in_der_antwort_auf_das_anlegen(self):
        made = self.watch.save({"name": "NAS"})
        token = made["token"]
        self.assertRegex(token, r"^[0-9a-f]{32}\Z")
        self.assertEqual(made["path"], "/ping/" + token)
        self.watch.handle(made["path"] + "/fail")
        self.later(60)
        self.watch.save({"id": made["id"], "name": "Router"})
        self.watch.flush()
        digest = pingwatch._hash(token)
        shown = json.dumps([self.watch.overview(), self.events], ensure_ascii=False)
        self.assertNotIn(token, shown)
        self.assertNotIn(digest, shown)
        self.assertIn(digest, self.stored("token_hash"))
        store.close_all()
        for name in os.listdir(self.tmp):
            data = Path(self.tmp, name).read_bytes()
            self.assertNotIn(token.encode(), data, name)
            self.assertNotIn(bytes.fromhex(token), data, name)

    def test_ereignisse_ohne_namen(self):
        made = self.watch.save({"name": "Ferienhaus"})
        self.watch.handle(made["path"] + "/fail")
        self.watch.tick()
        self.watch.new_token(made["id"])
        self.watch.delete(made["id"])
        self.assertGreaterEqual(len(self.events), 5)
        self.assertNotIn("Ferienhaus", repr(self.events))
        self.assertNotIn(made["id"], repr(self.events))

    def test_neue_adresse(self):
        made = self.add()
        self.watch.handle(made["path"])
        fresh = self.watch.new_token(made["id"])
        self.assertNotEqual(fresh["token"], made["token"])
        self.assertEqual(fresh["state"], "ok")
        self.assertEqual(self.watch.handle(made["path"]), NOT_FOUND)
        self.assertEqual(self.watch.handle(fresh["path"]), OK)
        self.restart()
        self.assertEqual(self.watch.handle(made["path"]), NOT_FOUND)
        self.assertEqual(self.watch.handle(fresh["path"]), OK)
        with self.assertRaises(pingwatch.CheckError) as caught:
            self.watch.new_token("0123456789")
        self.assertEqual(caught.exception.code, "NOT_FOUND")

    def test_redact(self):
        for token in ("a" * 32, "0" * 32, "0123456789abcdef" * 2):
            for text in (f"GET /ping/{token} HTTP/1.1", f"/ping/{token}/fail?x=1", f"%2Fping%2F{token}",
                         f"/%70ing/{token}", f"/PING//{token}",
                         json.dumps({"url": f"https://zeit.example.org/ping/{token}"}),
                         '{"p":"\\/ping\\/' + token + '\\/fail"}', f"Fehler bei GET /ping/{token}: OSError"):
                with self.subTest(text=text):
                    clean = pingwatch.redact(text)
                    self.assertNotIn(token, clean)
                    self.assertIn("…", clean)
                    self.assertEqual(pingwatch.redact(clean), clean)
        for text in ("/api/pings", "/ping", "ping 192.168.1.1", "", "/pingx/abc"):
            self.assertEqual(pingwatch.redact(text), text)
        self.assertEqual(json.loads(pingwatch.redact('{"a":"/ping/x","b":1}')), {"a": "/ping/…", "b": 1})


class VerwaltungTest(Base):
    def test_standard_und_grenzen(self):
        made = self.watch.save({"name": "  Mein   NAS "})
        self.assertEqual((made["name"], made["interval_s"], made["grace_s"], made["alias"], made["due_in_s"]),
                         ("Mein NAS", 86400, 1800, "h1", 88200))
        for good in ({"interval_s": 60, "grace_s": 60}, {"interval_s": 35 * 86400, "grace_s": 86400}):
            self.assertLessEqual(good.items(), self.watch.save({"id": made["id"], **good}).items())
        for bad in ({"interval_s": 59}, {"interval_s": 35 * 86400 + 1}, {"grace_s": 59}, {"grace_s": 86401},
                    {"interval_s": True}, {"interval_s": "3600"}, {"interval_s": 60.5}, {"interval_s": None},
                    {"grace_s": float("nan")}, {"grace_s": float("inf")}, {"name": ""}, {"name": None},
                    {"name": "x" * 65}, {"name": "a\x00b"}, {"name": 5}, {"name": "a\ud800"}):
            with self.subTest(bad=bad), self.assertRaises(pingwatch.CheckError) as caught:
                self.watch.save({"name": "NAS", **bad})
            self.assertEqual(caught.exception.code, "PING_INVALID")
        for bad in (None, [], "x"):
            with self.assertRaises(pingwatch.CheckError):
                self.watch.save(bad)
        self.assertEqual(len(self.watch.overview()), 1)

    def test_hoechstens_16_und_freier_platz(self):
        made = [self.watch.save({"name": f"Aufgabe {n}"}) for n in range(16)]
        self.assertEqual([m["alias"] for m in made], [f"h{n}" for n in range(1, 17)])
        with self.assertRaises(pingwatch.CheckError):
            self.watch.save({"name": "zu viel"})
        self.assertTrue(self.watch.delete(made[4]["id"]))
        self.assertFalse(self.watch.delete(made[4]["id"]))
        self.assertEqual(self.watch.handle(made[4]["path"]), NOT_FOUND)
        self.assertEqual(self.watch.save({"name": "neu"})["alias"], "h5")
        self.restart()
        self.assertEqual(len(self.watch.overview()), 16)

    def test_unbekannter_eintrag(self):
        for bad in ("0123456789", "x", 5, {}, "0123456789\n"):
            with self.subTest(bad=bad):
                self.assertFalse(self.watch.delete(bad))
                with self.assertRaises(pingwatch.CheckError) as caught:
                    self.watch.save({"id": bad, "name": "NAS"})
                self.assertEqual(caught.exception.code, "NOT_FOUND")

    def test_loeschen_schliesst_offene_meldung_still(self):
        made = self.add()
        self.watch.handle(made["path"] + "/fail")   # noch nicht gemeldet: kommt trotzdem vor der Entwarnung
        self.watch.delete(made["id"])
        self.assertEqual([(e[2], e[3]) for e in self.events if e[0] == "heartbeat"], [
            ("Lebenszeichen h1 meldet Fehler", {"subject": "h1", "resolves": False}),
            ("Meldung zum Lebenszeichen h1 beendet – Eintrag entfernt",
             {"subject": "h1", "resolves": True, "notify": False})])
        self.events.clear()
        self.watch.delete(self.add()["id"])
        self.assertEqual(self.titles(), [], "ohne offenen Vorfall nichts zu beenden")

    def test_aendern_behaelt_frist_und_zustand(self):
        made = self.add()
        self.watch.handle(made["path"])
        self.later(HOUR)
        changed = self.watch.save({"id": made["id"], "interval_s": 2 * HOUR})
        self.assertEqual((changed["name"], changed["state"], changed["due_in_s"]), ("Datensicherung", "ok", HOUR + 600))
        self.assertNotIn("token", changed)
        self.assertEqual(self.watch.handle(made["path"]), OK)

    def test_kuerzere_frist_alarmiert_nicht_sofort(self):
        made = self.add()
        self.watch.handle(made["path"])
        self.later(HOUR)
        self.watch.save({"id": made["id"], "interval_s": 60, "grace_s": 60})
        self.watch.tick()
        self.assertEqual((self.state(), self.titles()), ("ok", []))
        self.later(120)
        self.assertEqual(self.titles(), [MISSING])

    def test_kaputte_zeile(self):
        self.add()
        store.execute("UPDATE ping_checks SET state='x', last_boottime='abc'")
        self.restart(flush=False)
        self.assertEqual((self.state(), self.titles()), ("waiting", []))


class ModulTest(Base):
    def setUp(self):
        super().setUp()
        for name, value in (("WATCHER", None), ("_THREAD", None), ("_STOP", threading.Event())):
            patch = mock.patch.object(pingwatch, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.stop)
        events._PENDING.clear()

    def stop(self):
        pingwatch._STOP.set()
        thread = pingwatch._THREAD
        if thread is not None:
            pingwatch.watcher().wake.set()
            thread.join(10)

    def wait(self, check):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if check():
                return True
            time.sleep(0.01)
        return False

    def test_ohne_eintrag_kein_thread(self):
        self.assertFalse(pingwatch.start())
        self.assertFalse(pingwatch.running())
        self.assertEqual(pingwatch.handle("/ping/" + "0" * 32), NOT_FOUND)
        self.assertEqual(pingwatch.api_payload()["pings"], [])
        self.assertEqual(pingwatch.diagnose(), {"count": 0, "states": {}})
        pingwatch.flush()

    def test_ablauf_mit_echtem_thread_und_protokoll(self):
        pingwatch.start()
        notify._KNOWN["t"] = 5.0
        made = pingwatch.save_check({"name": "Ferienhaus"})
        self.assertEqual(notify._KNOWN["t"], float("-inf"))
        self.assertTrue(pingwatch.running())
        self.assertEqual(pingwatch.handle(made["path"] + "/fail"), OK)
        found = "SELECT title, data, source FROM events WHERE kind='heartbeat'"
        self.assertTrue(self.wait(lambda: store.query(found)))
        title, data, source = store.query(found)[0]
        self.assertEqual((title, json.loads(data), source),
                         ("Lebenszeichen h1 meldet Fehler", {"subject": "h1", "resolves": False}, "pingwatch"))
        self.assertTrue(self.wait(lambda: self.stored("state") == "failed"))
        self.assertEqual(pingwatch.names(), ["Ferienhaus"])
        self.assertEqual(pingwatch.count(), 1)
        self.assertEqual(pingwatch.diagnose(), {"count": 1, "states": {"failed": 1}})
        payload = json.dumps(pingwatch.api_payload())
        self.assertNotIn(made["token"], payload)
        self.assertNotIn("hash", payload)
        self.assertEqual(pingwatch.handle(pingwatch.new_token(made["id"])["path"]), OK)
        self.assertTrue(pingwatch.delete_check(made["id"]))
        self.assertTrue(self.wait(lambda: not pingwatch.running()), "Thread endet mit dem letzten Eintrag")
        pingwatch.save_check({"name": "NAS"})
        self.assertTrue(pingwatch.running())

    def test_nicht_lesbar_beim_start_wird_nachgeholt(self):
        path = self.add()["path"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(pingwatch, "TICK", 0.02):
            with mock.patch.object(store, "query", side_effect=sqlite3.OperationalError("locked")):
                self.assertTrue(pingwatch.start(), "ohne Auskunft weiter versuchen")
                self.assertEqual(pingwatch.handle(path), NOT_FOUND)
                time.sleep(0.2)
            self.assertTrue(self.wait(lambda: pingwatch.handle(path) == OK))
            self.stop()
        self.assertLessEqual(out.getvalue().count("\n"), 2)

    def test_kontingent_trifft_nur_eigene_ereignisse(self):
        kind, prefix, rows = pingwatch.EVENT_QUOTA
        self.assertIn(kind, events.KINDS)
        self.assertGreater(rows, 0)
        for title in (MISSING[1], FAILED[1], BACK[1]):
            self.assertTrue(title.startswith(prefix))
        source = (Path(pingwatch.__file__).parent / "heartbeat.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r'"' + prefix, source), "Meldungen des eigenen Senders fallen nicht darunter")


if __name__ == "__main__":
    unittest.main()
