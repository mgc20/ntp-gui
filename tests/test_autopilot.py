"""Autopilot (1.21): Stufen, die drei Regeln, Ankündigung, Sperren, Rückgängig, Abbruch, Uhr und Datenschutz.

Mit eigener Uhr (Wanduhr und monoton), echten Einstellungen in einem Wegwerfordner, echter Bewertung aus einem
nachgestellten Verlauf und echtem Neustart-Koordinator. Netz und chronyd kommen nicht vor.
"""

import http.client
import json
import os
import re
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
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402

import autopilot  # noqa: E402
import backup  # noqa: E402
import chrony  # noqa: E402
import confgen  # noqa: E402
import diagnostics  # noqa: E402
import events  # noqa: E402
import gnssguard  # noqa: E402
import history  # noqa: E402
import holdover  # noqa: E402
import insights  # noqa: E402
import peers  # noqa: E402
import restartctl  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import sourcereport  # noqa: E402
import store  # noqa: E402

H, DAY = 3600.0, 86400.0
T0 = 1_800_000_000.0
BAD, GOOD = "schief.example.net", ("gut1.example.net", "gut2.example.net", "gut3.example.net", "gut4.example.net")
ADDRESS = {BAD: "192.0.2.10", GOOD[0]: "198.51.100.1", GOOD[1]: "198.51.100.2", GOOD[2]: "203.0.113.3", GOOD[3]: "203.0.113.4"}
SUBJECT = f"server|{BAD}"
GB = 1 << 30


def source(host, kind="server", **extra):
    return {"type": kind, "host": host, "nts": False, "prefer": False, "noselect": False, "options": "", **extra}


class FakeHistory:
    """Verlauf aus einer Regel: rows(t) → {Adresse: Zustand}."""

    def __init__(self, rows):
        self.rows, self.memo = rows, {}

    def source_buckets(self, lower, upper):
        out = []
        for b in range(int(lower) // 300, int(upper) // 300):
            if b not in self.memo:
                sample = {"t": b * 300 + 5, "offset": 1e-6, "sources": {
                    a: {"o": 0.2 if s == "x" else 0.0001 * (i % 3 - 1), "s": s, "k": "^", "j": 1e-5}
                    for i, (a, s) in enumerate(self.rows(b * 300).items()) if s}}
                self.memo[b] = history._rollup_point([sample]).get("sources") or {}
            out.append((b, self.memo[b]))
        return out


class Harness(unittest.TestCase):
    sources = [source(BAD), *(source(h) for h in GOOD)]

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ntpgui-autopilot-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(store.close_all)
        store.close_all()
        data = os.path.join(self.tmp, "data")
        os.makedirs(data)
        self.conf = os.path.join(self.tmp, "chrony.conf")
        for patch in (mock.patch.object(settings, "DATA_DIR", data),
                      mock.patch.object(settings, "SETTINGS_FILE", os.path.join(data, "settings.json")),
                      mock.patch.object(confgen, "CHRONY_CONF", self.conf),
                      mock.patch.object(settings, "_is_mounted", lambda *_: True),
                      mock.patch.object(chrony, "cached_source_name", lambda a: self.names.get(a)),
                      mock.patch.object(peers, "list_raw", lambda: self.peers),
                      mock.patch.object(chrony, "run", self.no_chronyc)):
            patch.start()
            self.addCleanup(patch.stop)
        for key in ("AUTOPILOT_MODE", "NTP_SERVERS", "NTS_SERVERS", "NTP_POOL", "WEB_READONLY"):
            env = mock.patch.dict(os.environ)
            env.start()
            self.addCleanup(env.stop)
            os.environ.pop(key, None)
        events._STATE["ready_for"] = None
        self.addCleanup(events._STATE.update, ready_for=None)
        self.names = {a: h for h, a in ADDRESS.items()}
        self.peers = []
        self.chronyc = []
        self.now, self.mono = [T0], [100_000.0]
        self.trust = [True]
        self.space = {"free_bytes": 50 * GB, "total_bytes": 100 * GB, "readonly": False, "level": "ok"}
        self.events, self.fired = [], []
        self.reach = {a: 255 for a in ADDRESS.values()}
        self.wrong = lambda t: True
        self.history = FakeHistory(lambda t: {ADDRESS[BAD]: "x" if self.wrong(t) else "+", ADDRESS[GOOD[0]]: "*",
                                              **{ADDRESS[h]: "+" for h in GOOD[1:]}})
        settings.save({"ntp_sources": self.sources, "ntp_source_options": "iburst"})
        self.supervisor()
        self.coord = restartctl.Coordinator(
            path=lambda: os.path.join(self.tmp, "neustarts.json"), wall=lambda: self.now[0], emit=lambda *a: None,
            gate=lambda trigger: trigger(), started=lambda: None, busy=lambda: False, other_ready=lambda: None,
            mono=lambda: self.mono[0], wanted=lambda who: None,
            verify=lambda who: autopilot.noselect_running(settings.values()) if who == "autopilot" else None)
        self.coord.configure(chronyd=self.fire, full=self.fire)
        self.pilot = self.make()
        self.pilot.started -= 2 * H     # läuft schon länger

    def no_chronyc(self, *args):
        self.chronyc.append(args)
        raise AssertionError("chronyc aufgerufen")

    def make(self):
        """Wie ein Neustart von ntp-gui: derselbe Bestand, neuer Prozess."""
        pilot = autopilot.Autopilot(
            wall=lambda: self.now[0], mono=lambda: self.mono[0], clock=lambda: self.trust[0],
            emit=lambda *a: self.events.append(a), live=self.live, readonly=autopilot._readonly,
            request=lambda: self.coord.request("autopilot", "chronyd"), cancel=lambda: self.coord.cancel("autopilot"),
            disk=lambda: dict(self.space))
        pilot.configure(self.history, self.fire, server.Handler._check_shared_time, server.Handler._chrony_accepts)
        return pilot

    def fire(self):
        self.fired.append(self.now[0])
        self.supervisor()
        return True

    def supervisor(self):
        Path(self.conf).write_text(confgen.render_chrony(settings.values(), {}, warn=lambda *a: None), encoding="utf-8")

    def live(self):
        return [{"name": a, "hostname": self.names.get(a), "mode": "^", "state": "x" if a == ADDRESS[BAD] else "+", "reach": r}
                for a, r in self.reach.items()]

    def go(self, seconds):
        self.now[0] += seconds
        self.mono[0] += seconds

    def check(self):
        sourcereport.reset()
        self.pilot.check()

    def hours(self, count, tick=False):
        for _ in range(int(count)):
            self.go(H)
            self.check()
            for _ in range(3 if tick else 0):
                self.go(130)
                self.coord.tick()

    def save_by_hand(self, changes):
        settings.save(changes)
        self.pilot.note_manual()

    def steps(self, rule=None):
        return [s for s in self.pilot._steps() if rule in (None, s["rule"])]

    def states(self, rule):
        return [s["state"] for s in self.steps(rule)]

    def step(self, rule):
        return self.steps(rule)[-1]

    def noselect(self, host=BAD):
        return next(s["noselect"] for s in settings.values()["ntp_sources"] if s["host"] == host)

    def raw(self):
        return Path(settings.SETTINGS_FILE).read_text(encoding="utf-8")


class ModeTest(Harness):
    def test_standard_ist_vorschlagen_auch_mit_bestand_aus_1_20(self):
        self.assertNotIn("autopilot_mode", self.raw())
        self.assertEqual(settings.values()["autopilot_mode"], "suggest")
        with mock.patch.dict(os.environ, {"AUTOPILOT_MODE": "alles"}):
            self.assertEqual(settings.values()["autopilot_mode"], "suggest")
        with mock.patch.dict(os.environ, {"AUTOPILOT_MODE": "auto"}):
            self.assertEqual(settings.effective()["autopilot_mode"]["source"], "env")

    def test_ein_monat_vorschlagen_aendert_nichts(self):
        before = self.raw()
        for _ in range(120):            # 30 Tage, alle sechs Stunden
            self.go(6 * H)
            self.check()
        self.assertEqual(self.raw(), before)
        self.assertEqual((self.fired, self.states("backup_nightly"), self.states("source_observe")), ([], ["open"], ["open"]))

    def test_ein_monat_aus_aendert_nichts_und_schlaegt_nichts_vor(self):
        self.save_by_hand({"autopilot_mode": "off"})
        before = self.raw()
        for _ in range(120):
            self.go(6 * H)
            self.check()
        self.assertEqual((self.raw(), self.steps(), self.fired, self.events), (before, [], [], []))

    def test_stufenwechsel(self):
        self.save_by_hand({"autopilot_mode": "auto"})
        self.check()
        self.assertEqual(self.step("backup_nightly")["state"], "scheduled")
        self.save_by_hand({"autopilot_mode": "suggest"})
        self.assertEqual(self.states("backup_nightly"), ["open"])
        self.hours(48)
        self.assertFalse(settings.values()["backup_nightly"])
        self.save_by_hand({"autopilot_mode": "auto"})
        self.check()
        self.assertEqual(self.step("backup_nightly")["due"], self.now[0] + DAY)   # von vorn angekündigt
        self.save_by_hand({"autopilot_mode": "off"})
        self.assertEqual(self.states("backup_nightly"), ["expired"])


class AutoTest(Harness):
    def setUp(self):
        super().setUp()
        settings.save({"autopilot_mode": "auto"})

    def test_hoechstens_ein_schritt_am_tag_und_jeder_angekuendigt(self):
        self.check()
        for _ in range(24 * 6):
            self.hours(1, tick=True)
            self.assertLessEqual(len(self.pilot._active("scheduled")), 1)
        self.assertTrue(settings.values()["backup_nightly"] and self.noselect())
        planned = {e[2]["rule"]: e[2]["due"] for e in self.events if e[2]["state"] == "scheduled"}
        done = [s for s in self.steps() if s["state"] == "done"]
        self.assertEqual([s["rule"] for s in done], ["backup_nightly", "source_observe"])
        for step in done:
            self.assertGreaterEqual(step["changed"], planned[step["rule"]])
        self.assertGreaterEqual(done[1]["changed"] - done[0]["changed"], DAY)
        self.assertEqual(len(self.fired), 1)                    # nur die Quelle braucht einen, über den Koordinator
        self.assertGreater(self.fired[0], done[1]["changed"])
        for _level, _title, data in self.events:                # Ankündigung und Erledigung gehen hinaus, ein Vorschlag nicht
            self.assertIs(data.get("notify") is False, data["state"] == "open")

    def test_offener_hinweis_oder_quelle_haelt_die_sicherung_nicht_auf(self):
        settings.save({"nts_server_enable": True, "nts_server_cert": "/certs/fehlt.crt", "nts_server_key": "/certs/fehlt.key",
                       "ntp_sources": self.sources})
        self.check()
        self.hours(25)
        self.assertTrue(settings.values()["backup_nightly"])
        self.assertEqual(self.states("nts_cert"), ["open"])

    def test_nts_hinweis_handelt_nie(self):
        settings.save({"nts_server_enable": True, "nts_server_cert": "/certs/fehlt.crt", "nts_server_key": "/certs/fehlt.key",
                       "backup_nightly": True, "ntp_sources": [source(h) for h in GOOD]})
        self.check()
        before = self.raw()
        self.hours(72)
        step = self.step("nts_cert")
        self.assertEqual((step["state"], self.raw()), ("open", before))
        with self.assertRaises(autopilot.Conflict) as caught:
            self.pilot.action("apply", step["id"])
        self.assertEqual(caught.exception.reason, "rule")
        # Ablehnen gilt, bis der NTS-Server einmal aus- und wieder eingeschaltet war.
        self.pilot.action("dismiss", step["id"])
        self.hours(3)
        self.assertEqual(self.states("nts_cert"), ["dismissed"])
        settings.save({"nts_server_enable": False})
        self.hours(1)
        settings.save({"nts_server_enable": True})
        self.hours(1)
        self.assertEqual(self.states("nts_cert"), ["dismissed", "open"])

    def test_vorhandenes_aber_unlesbares_zertifikat_ist_kein_hinweis(self):
        for status, expected in (({"enabled": True, "cert_exists": True, "key_exists": True, "cert_readable": False}, False),
                                 ({"enabled": True, "cert_exists": False, "key_exists": True}, True),
                                 ({"enabled": True, "cert_exists": False, "key_exists": True, "source": "own"}, False),
                                 ({"enabled": True, "cert_exists": False, "key_exists": False, "source": "custom"}, False),
                                 ({"enabled": False}, False)):
            with self.subTest(status=status), mock.patch.object(chrony, "nts_server_status", return_value=status):
                self.assertIs(self.pilot._judge_nts({})["propose"], expected)

    def test_schreibt_nur_zwei_werte(self):
        """Kein Weg schreibt außerhalb der Schreibliste: jeder Aufruf, der Einstellungen ändert, wird mitgeschnitten."""
        written = []
        save, reset = settings.save, settings.reset
        with mock.patch.object(settings, "save", side_effect=lambda c, *a: (written.append(dict(c)), save(c, *a))[1]), \
                mock.patch.object(settings, "reset", side_effect=lambda k: (written.append(dict.fromkeys(k)), reset(k))[1]):
            self.check()
            self.hours(72, tick=True)
            for step in self.steps():
                if step["state"] == "done":
                    self.pilot.action("undo", step["id"])
        self.assertEqual({k for c in written for k in c}, set(autopilot.WRITABLE))
        for change in written:
            for new, old in zip(change.get("ntp_sources") or [], self.sources):
                self.assertEqual({k: v for k, v in new.items() if k != "noselect"}, {k: v for k, v in old.items() if k != "noselect"})
        with self.assertRaises(autopilot.Conflict):
            self.pilot._write({"rule": "nts_cert", "subject": ""}, True)
        code = Path(autopilot.__file__).read_text(encoding="utf-8")
        self.assertEqual(sorted(re.findall(r"settings\.(save|reset|set_\w+|stage_\w+|_write\w*)\(", code)),
                         ["reset", "save", "set_noselect"])

    def test_schreibschutz_keine_eigenhandlung(self):
        with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}):
            before = self.raw()
            self.check()
            self.hours(48)
            self.assertEqual((self.raw(), self.steps()), (before, []))
            with self.assertRaises(autopilot.Conflict):
                self.pilot.action("apply", 1)

    def test_erste_stunde_nach_dem_start_kein_eigener_schritt(self):
        self.pilot = self.make()
        self.check()
        self.assertEqual(self.states("backup_nightly"), ["open"])
        self.hours(2)
        self.assertEqual(self.states("backup_nightly"), ["scheduled"])

    def test_gegenanzeigen_fuer_alles(self):
        with mock.patch.object(settings, "load_error", lambda: "kaputt"):
            self.check()
        self.trust[0] = None
        self.check()
        self.trust[0] = True
        self.space["level"] = "crit"
        self.check()
        self.assertEqual(self.steps(), [])

    def test_dritte_quelle_bleibt_vorschlag(self):
        others = ["alt1.example.net", "alt2.example.net"]
        settings.save({"backup_nightly": True, "ntp_sources": [*self.sources, *(source(h, noselect=True) for h in others)]})
        self.pilot.note_manual()
        for host in others:
            store.execute("INSERT INTO autopilot_steps(rule, subject, state, created, changed, before, after) "
                          "VALUES('source_observe', ?, 'done', ?, ?, 'false', 'true')", (f"server|{host}", T0, T0))
        self.check()
        self.hours(72)
        step = self.step("source_observe")
        self.assertEqual((step["state"], self.noselect()), ("open", False))
        self.assertEqual(self.pilot.action("apply", step["id"])["state"], "done")   # von Hand geht es


    def test_dritte_quelle_auch_nach_der_ankuendigung(self):
        others = ["alt1.example.net", "alt2.example.net"]
        settings.save({"backup_nightly": True, "ntp_sources": [*self.sources, *(source(h, noselect=True) for h in others)]})
        self.check()
        self.assertEqual(self.states("source_observe"), ["scheduled"])
        for host in others:
            store.execute("INSERT INTO autopilot_steps(rule, subject, state, created, changed, before, after) "
                          "VALUES('source_observe', ?, 'done', ?, ?, 'false', 'true')", (f"server|{host}", T0, T0))
        self.hours(48)
        self.assertFalse(self.noselect())


class BackupRuleTest(Harness):
    def judge(self):
        return self.pilot._judge_backup(settings.values())["propose"]

    def test_bedingungen(self):
        self.assertTrue(self.judge())
        self.space["free_bytes"] = GB - 1
        self.assertFalse(self.judge())
        self.space["free_bytes"] = GB + 7 * 1000
        with mock.patch.object(backup, "stored", return_value=[{"kind": "update", "size": 9 * GB}, {"kind": "nightly", "size": 1000}]):
            self.assertTrue(self.judge())
            self.space["free_bytes"] -= 1
            self.assertFalse(self.judge())
        self.space.update(free_bytes=50 * GB, level="warn")
        self.assertFalse(self.judge())
        self.space["level"] = "ok"
        with mock.patch.object(settings, "_is_mounted", lambda *_: False):
            self.assertFalse(self.judge())

    def test_von_hand_ausgeschaltet_heisst_nie_wieder(self):
        for how in ("gespeichert", "ereignis", "spaeter"):
            with self.subTest(how=how):
                store.close_all()
                self.setUp()
                if how == "gespeichert":
                    settings.save({"backup_nightly": True})
                    settings.save({"backup_nightly": False})
                    self.assertIs(settings.saved_values()["backup_nightly"], False)
                elif how == "ereignis":
                    events.emit("settings", "info", "Einstellungen geändert", {"keys": ["backup_nightly"]})
                    self.now[0] = time.time()
                else:
                    self.save_by_hand({"backup_nightly": True})
                    settings.reset(["backup_nightly"])
                    self.pilot.note_manual()
                self.check()
                self.hours(3)
                self.assertEqual(self.states("backup_nightly"), [])

    def test_nein_im_letzten_moment(self):
        """Ein ausdrücklich gespeichertes „aus“ gilt auch, wenn es erst nach der Prüfung kommt."""
        self.check()
        settings.save({"backup_nightly": True})
        settings.save({"backup_nightly": False})
        self.assertEqual(self.pilot._write(self.step("backup_nightly"), True), "gone")
        self.assertFalse(settings.values()["backup_nightly"])

    def test_rueckgaengig_setzt_den_schluessel_zurueck(self):
        self.check()
        step = self.step("backup_nightly")
        self.assertEqual(self.pilot.action("apply", step["id"]), {"ok": True, "id": step["id"], "state": "done", "restart": False})
        self.assertTrue(settings.values()["backup_nightly"])
        self.pilot.action("apply", step["id"])       # Doppelklick
        self.pilot.action("undo", step["id"])
        self.assertNotIn("backup_nightly", settings.saved_values())
        self.assertEqual(self.fired, [])
        self.hours(30)
        self.assertEqual(self.states("backup_nightly"), ["undone"])
        settings.save({"autopilot_mode": "auto"})
        for _ in range(30):
            self.go(DAY * 7)
            self.check()
        self.assertEqual(self.states("backup_nightly")[-1], "open")      # nach 180 Tagen wieder, aber nur als Vorschlag
        self.hours(48)
        self.assertFalse(settings.values()["backup_nightly"])

    def test_nein_gilt_90_tage(self):
        self.check()
        self.pilot.action("dismiss", self.step("backup_nightly")["id"])
        for days, expected in ((89, 1), (2, 2)):
            self.go(days * DAY)
            self.check()
            self.check()
            self.assertEqual(len(self.steps("backup_nightly")), expected)

    def test_vorschlag_verfaellt_mit_seiner_bedingung(self):
        self.check()
        self.space["free_bytes"] = GB - 1
        self.hours(1)
        self.assertEqual(self.states("backup_nightly"), ["expired"])


class SourceRuleTest(Harness):
    """Jede Bedingung einmal knapp verfehlt."""

    def judge(self, cfg=None, own=frozenset(), subject=SUBJECT):
        cfg = {**settings.values(), **(cfg or {})}
        cfg["ntp_sources"] = [settings.validate({"ntp_sources": [s]})["ntp_sources"][0] for s in cfg["ntp_sources"]]
        week = sourcereport.compute(self.history.source_buckets(self.now[0] - 7 * DAY, self.now[0]), 7, self.now[0],
                                    self.names.get, set())
        week = sourcereport.decorate(week, self.names.get, {s["host"] for s in cfg["ntp_sources"] if s["type"] == "pool"})
        day = sourcereport.last_day(self.history, self.now[0], self.names.get, set())
        return autopilot.judge_sources(cfg, week, day, self.live(), set(own) if own is not None else None)[subject]["propose"]

    def with_wrong(self, share_week, share_day=None):
        share_day = share_week if share_day is None else share_day
        self.wrong = lambda t: t // 300 % 100 < (share_day if t >= self.now[0] - DAY else share_week)
        self.history.memo.clear()

    def test_grundfall(self):
        self.assertTrue(self.judge())

    def test_haelfte_der_woche(self):
        self.with_wrong(51, 60)
        self.assertTrue(self.judge())
        self.with_wrong(48, 60)
        self.assertFalse(self.judge())

    def test_haelfte_des_letzten_tages(self):
        self.with_wrong(100, 48)
        self.assertFalse(self.judge())

    def test_abdeckung(self):
        for days, expected in ((5.8, True), (5.4, False)):      # 80 % von sieben Tagen sind 5,6
            rows = self.history.rows
            start = self.now[0] - days * DAY
            with mock.patch.object(self.history, "source_buckets",
                                   lambda lo, hi, start=start, real=FakeHistory(rows): real.source_buckets(max(lo, start), hi)):
                self.assertIs(self.judge(), expected)

    def test_abdeckung_mit_luecken(self):
        """Der Verlauf reicht sieben Tage zurück, hat aber Löcher (ntp-gui stand)."""
        rows = self.history.rows
        for off, expected in ((2, True), (3, False)):            # von zehn Stunden fehlen zwei bzw. drei
            real = FakeHistory(rows)
            with mock.patch.object(self.history, "source_buckets", lambda lo, hi, off=off, real=real: [
                    r for r in real.source_buckets(lo, hi) if r[0] * 300 > self.now[0] - DAY or r[0] // 12 % 10 >= off]):
                self.assertIs(self.judge(), expected)

    def test_quelle_erst_seit_gestern(self):
        rows = self.history.rows
        self.history = FakeHistory(lambda t: {a: s for a, s in rows(t).items()
                                              if a != ADDRESS[BAD] or t > self.now[0] - 2 * DAY})
        self.assertFalse(self.judge())

    def test_drei_andere(self):
        settings.save({"ntp_sources": self.sources[:4]})
        self.assertTrue(self.judge())
        settings.save({"ntp_sources": self.sources[:3]})
        self.assertFalse(self.judge())
        settings.save({"ntp_sources": self.sources[:4]})
        self.reach[ADDRESS[GOOD[0]]] = 0                         # eine antwortet jetzt nicht
        self.assertFalse(self.judge())

    def test_note_der_anderen(self):
        settings.save({"ntp_sources": self.sources[:4]})
        rows = self.history.rows
        self.history = FakeHistory(lambda t: {**rows(t), ADDRESS[GOOD[0]]: "x" if t // 300 % 10 < 3 else "+"})
        self.assertFalse(self.judge())

    def test_zwei_eintraege_oder_ein_pool(self):
        pool = "pool.example.net"
        for host in GOOD[:3]:
            self.names[ADDRESS[host]] = pool
        only = [source(BAD), source(pool, "pool")]
        self.assertTrue(self.judge({"ntp_sources": only}))
        # Ein Server-Eintrag mit drei Adressen ist ein einziger Zeuge.
        self.assertFalse(self.judge({"ntp_sources": [source(BAD), source(pool)]}))

    def test_restzahl(self):
        settings.save({"ntp_sources": self.sources, "ntp_minsources": 3})
        self.assertTrue(self.judge())                            # vier bleiben
        settings.save({"ntp_minsources": 4})
        self.assertFalse(self.judge())

    def test_eintrag_mit_bedeutung(self):
        for extra in ({"prefer": True}, {"noselect": True}, {"options": "trust"}, {"options": "require"}, {"options": "prefer"},
                      {"options": "noselect"}):
            with self.subTest(extra=extra):
                self.assertFalse(self.judge({"ntp_sources": [source(BAD, **extra), *self.sources[1:]]}))
        for options in ("iburst prefer", "iburst trust", "noselect"):
            with self.subTest(gemeinsam=options):
                self.assertFalse(self.judge({"ntp_source_options": options}))

    def test_pool_und_peer_nie(self):
        for kind in ("pool", "peer"):
            changed = [source(BAD, kind), *self.sources[1:]]
            self.assertFalse(self.judge({"ntp_sources": changed}, subject=f"{kind}|{BAD}"))

    def test_letzte_nts_quelle(self):
        nts = [source(BAD, nts=True), *self.sources[1:]]
        self.assertFalse(self.judge({"ntp_sources": nts}))
        nts[1] = source(GOOD[0], nts=True)
        self.assertTrue(self.judge({"ntp_sources": nts}))

    def test_unklare_zuordnung(self):
        # Name und Adresse derselben Quelle stehen beide in der Liste.
        self.assertFalse(self.judge({"ntp_sources": [*self.sources, source(ADDRESS[BAD])]}))

    def test_eigene_server_sind_keine_zeugen(self):
        three = {"ntp_sources": self.sources[:4]}
        self.assertTrue(self.judge(three))
        for own in ({GOOD[0]}, {ADDRESS[GOOD[0]]}, set(GOOD[:3])):
            with self.subTest(own=own):
                self.assertFalse(self.judge(three, own))
        self.assertFalse(self.judge(three, None))                # unbekannt
        with_peer = [source(BAD), source(GOOD[0], "peer"), *self.sources[2:4]]
        self.assertFalse(self.judge({"ntp_sources": with_peer}))

    def test_eigene_server_kommen_aus_beiden_listen(self):
        self.peers = [{"id": 1, "url": f"https://{GOOD[0].upper()}:8080/x", "ntp_address": ADDRESS[GOOD[1]]}]
        with mock.patch.object(peers, "partner_entries", return_value=[{"address": None}]):
            own = autopilot.own_servers({"shared_time_servers": [f"::ffff:{ADDRESS[GOOD[2]]}"]})
        self.assertEqual(own, {GOOD[0], ADDRESS[GOOD[1]], ADDRESS[GOOD[2]]})
        with mock.patch.object(peers, "list_raw", side_effect=OSError):
            self.assertIsNone(autopilot.own_servers({}))

    def test_drei_eigene_server_als_einzige_zeugen(self):
        self.save_by_hand({"ntp_sources": self.sources[:4]})
        self.peers = [{"id": i, "url": f"https://{h}/", "ntp_address": ""} for i, h in enumerate(GOOD[:3])]
        with mock.patch.object(peers, "partner_entries", return_value=[]):
            self.check()
        self.assertEqual(self.states("source_observe"), [])

    def test_gps_falsch_macht_alle_netzquellen_zu_falschen(self):
        self.history = FakeHistory(lambda t: {**dict.fromkeys(ADDRESS.values(), "x"), "GPS": "*"})
        self.pilot = self.make()
        self.check()
        self.assertEqual(self.states("source_observe"), [])

    def test_adresswechsel_trifft_die_richtige_quelle(self):
        """Die Adresse der falschen Quelle gehört seit heute einer guten: abgewählt wird trotzdem nur die falsche."""
        new = "192.0.2.77"
        self.names[new] = BAD
        switch = self.now[0] - 3 * DAY
        self.history = FakeHistory(lambda t: {(new if t >= switch else ADDRESS[BAD]): "x", ADDRESS[GOOD[0]]: "*",
                                              **{ADDRESS[h]: "+" for h in GOOD[1:]}})
        self.reach = {new: 255, **{ADDRESS[h]: 255 for h in GOOD}}
        self.pilot = self.make()
        self.check()
        step = self.step("source_observe")
        self.assertEqual(step["subject"], SUBJECT)
        self.pilot.action("apply", step["id"])
        self.assertEqual([s["host"] for s in settings.values()["ntp_sources"] if s["noselect"]], [BAD])

    def test_lage_des_servers(self):
        """Was nur gegen das Abwählen spricht: Vorschlag entsteht nicht."""
        with open(os.path.join(self.tmp, "eigene.conf"), "w", encoding="utf-8") as handle:
            handle.write("# eigene\n")
        guard = autopilot._source_guard
        now = self.now[0]
        cfg = settings.values()
        with mock.patch.object(holdover.TEST, "running", lambda: False), mock.patch.object(holdover.TEST, "last_result", lambda: None):
            self.assertIsNone(guard(cfg, now))
            with mock.patch.object(confgen, "CUSTOM_CHRONY", os.path.join(self.tmp, "eigene.conf")):
                self.assertEqual(guard(cfg, now), "custom")
            self.assertEqual(guard({**cfg, "local_orphan": True}, now), "orphan")
            with mock.patch("sharedtime.place", return_value=1):
                self.assertEqual(guard(cfg, now), "shared")
            for status, expected in (({"stage": "ok", "lock": {"locked": False}}, None),
                                     ({"stage": "hinweis", "lock": {"locked": False}}, "gnss"),
                                     ({"stage": "ok", "lock": {"locked": True}}, "gnss")):
                with mock.patch.object(gnssguard.GUARD, "status", return_value=status):
                    self.assertEqual(guard({**cfg, "gps_enable": True}, now), expected)
        with mock.patch.object(holdover.TEST, "running", lambda: True):
            self.assertEqual(guard(cfg, now), "holdover")
        for ago, expected in ((23 * H, "holdover"), (25 * H, None)):
            with mock.patch.object(holdover.TEST, "running", lambda: False), \
                    mock.patch.object(holdover.TEST, "last_result", lambda ago=ago: {"ended": now - ago}):
                self.assertEqual(guard(cfg, now), expected)
        self.pilot.guard = lambda *a: "holdover"
        self.check()
        self.assertEqual(self.states("source_observe"), [])

    def test_um_die_haelfte_pendelt_nichts(self):
        self.check()
        self.assertEqual(self.states("source_observe"), ["open"])
        for day in range(40):
            self.with_wrong(51 if day % 2 else 49, 51 if day % 2 else 49)
            self.go(DAY)
            self.check()
        self.assertEqual(self.states("source_observe"), ["open"])
        # Unter 40 % verfällt er, danach sieben Tage Ruhe.
        self.with_wrong(39)
        self.hours(1)
        self.assertEqual(self.states("source_observe"), ["expired"])
        self.with_wrong(100)
        self.go(6.9 * DAY)
        self.check()
        self.assertEqual(self.states("source_observe"), ["expired"])
        self.go(0.2 * DAY)
        self.check()
        self.check()
        self.assertEqual(self.states("source_observe"), ["expired", "open"])

    def test_klick_nur_wenn_gerade_alles_gilt(self):
        self.check()
        step = self.step("source_observe")
        self.with_wrong(49)
        sourcereport.reset()
        with self.assertRaises(autopilot.Conflict) as caught:
            self.pilot.action("apply", step["id"])
        self.assertEqual((caught.exception.reason, self.noselect()), ("guard", False))


class UndoTest(Harness):
    def setUp(self):
        super().setUp()
        self.check()
        self.ident = self.step("source_observe")["id"]

    def test_klick_startet_sofort_und_rueckgaengig_auch(self):
        out = self.pilot.action("apply", self.ident)
        self.assertEqual((out["state"], out["restart"], out["reload_triggered"], len(self.fired)), ("done", True, True, 1))
        self.assertIn("noselect", next(line for line in Path(self.conf).read_text().splitlines() if BAD in line))
        self.pilot.action("undo", self.ident)
        self.assertEqual((self.noselect(), len(self.fired)), (False, 2))
        self.assertIsNone(self.coord._load().get("pending"))
        self.hours(3)
        self.assertEqual(self.states("source_observe"), ["undone"])

    def test_rueckgaengig_erhaelt_eine_neue_quelle(self):
        self.pilot.action("apply", self.ident)
        added = source("neu.example.net")
        self.save_by_hand({"ntp_sources": [*settings.values()["ntp_sources"], added]})
        self.assertEqual(self.states("source_observe"), ["done"])
        self.pilot.action("undo", self.ident)
        self.assertEqual([s["host"] for s in settings.values()["ntp_sources"]], [BAD, *GOOD, added["host"]])
        self.assertFalse(self.noselect())

    def race(self, times):
        """Zwischen Lesen und Schreiben speichert jemand anderes eine weitere Quelle."""
        left = [times]

        def between(changes):
            if left[0]:
                left[0] -= 1
                settings.save({"ntp_sources": [*settings.values()["ntp_sources"], source(f"neu{left[0]}.example.net")]})
        self.pilot.check_chrony = between

    def test_aenderung_genau_zwischen_lesen_und_schreiben(self):
        self.pilot.action("apply", self.ident)
        self.race(1)
        self.pilot.action("undo", self.ident)
        self.assertEqual(settings.values()["ntp_sources"][-1]["host"], "neu0.example.net")
        self.assertFalse(self.noselect())

    def after_check(self, *changes):
        """Direkt nach der Prüfung der Bedingungen speichert jemand, je Prüfung eine Änderung."""
        valid, left = self.pilot._valid, list(changes)

        def then_save(*args):
            out = valid(*args)
            if left:
                settings.save(left.pop(0))
            return out
        patch = mock.patch.object(self.pilot, "_valid", then_save)
        patch.start()
        self.addCleanup(patch.stop)

    def test_speichern_nach_der_pruefung_gilt(self):
        for actor in ("user", "auto"):
            for change in ({"ntp_sources": self.sources[:3]}, {"local_orphan": True}):
                with self.subTest(actor=actor, change=list(change)):
                    store.close_all()
                    self.setUp()
                    if actor == "auto":
                        settings.save({"autopilot_mode": "auto", "backup_nightly": True})
                        self.check()
                        self.go(DAY + 1)
                        self.after_check(change)
                        self.check()
                    else:
                        self.after_check(change)
                        with self.assertRaises(autopilot.Conflict):
                            self.pilot.action("apply", self.ident)
                    self.assertEqual((self.noselect(), self.fired), (False, []))
                    self.assertEqual({k: settings.values()[k] for k in change}, change)
                    self.assertNotIn("done", self.states("source_observe"))

    def test_unbeteiligte_aenderung_nach_der_pruefung(self):
        self.after_check({"web_title": "Neu"})
        self.assertEqual(self.pilot.action("apply", self.ident)["state"], "done")
        self.assertEqual((self.noselect(), settings.values()["web_title"]), (True, "Neu"))

    def test_zweimal_ueberholt(self):
        self.race(2)
        with self.assertRaises(autopilot.Conflict):
            self.pilot.action("apply", self.ident)
        self.assertEqual((self.step("source_observe")["state"], self.noselect(), self.fired), ("expired", False, []))
        self.assertEqual(len(settings.values()["ntp_sources"]), len(self.sources) + 2)

    def test_set_noselect(self):
        now = settings.values()["ntp_sources"]
        self.assertEqual(settings.set_noselect("server", "weg.example.net", True, now), "gone")
        self.assertEqual(settings.set_noselect("server", BAD, True, now[1:]), "changed")
        self.assertEqual(settings.set_noselect("server", BAD.upper(), True, now), "ok")
        self.assertEqual(settings.set_noselect("server", BAD, True, settings.values()["ntp_sources"]), "gone")

    def test_abgelehnte_konfiguration(self):
        def refuse(changes):
            raise settings.ValidationError("nein")
        self.pilot.check_chrony = refuse
        with self.assertRaises(settings.ValidationError):
            self.pilot.action("apply", self.ident)
        self.assertEqual((self.step("source_observe")["state"], self.noselect()), ("failed", False))
        self.assertEqual(self.events[-1][0], "warn")
        self.hours(20)
        self.assertEqual(self.states("source_observe"), ["failed"])
        self.hours(6)
        self.assertEqual(self.states("source_observe"), ["failed", "open"])

    def by_itself(self):
        """Den Schritt von selbst ausführen lassen; der Neustart wartet danach im Koordinator."""
        settings.save({"autopilot_mode": "auto", "backup_nightly": True})
        self.check()
        self.go(DAY + 1)
        self.check()
        self.assertEqual((self.step("source_observe")["state"], self.noselect(), self.fired), ("done", True, []))
        self.assertEqual(self.coord._load()["pending"]["who"].keys(), {"autopilot"})

    def later(self, seconds):
        for _ in range(int(seconds // 10)):
            self.go(10)
            self.coord.tick()

    def test_handaenderung_bringt_keinen_zusaetzlichen_neustart(self):
        for wait in (20, 60):
            with self.subTest(wait=wait):
                store.close_all()
                self.setUp()
                self.by_itself()
                self.later(wait)
                self.save_by_hand({"ntp_sources": self.sources})
                self.fire()                                  # das Speichern selbst
                self.assertEqual(self.states("source_observe"), ["superseded"])
                self.later(900)
                self.assertEqual(len(self.fired), 1)
                self.hours(48)
                self.assertFalse(self.noselect())

    def test_rueckgaengig_vor_dem_neustart(self):
        for wait in (20, 60):
            with self.subTest(wait=wait):
                store.close_all()
                self.setUp()
                self.by_itself()
                self.later(wait)
                self.pilot.action("undo", self.step("source_observe")["id"])
                self.later(900)
                self.assertEqual(len(self.fired), 1)

    def test_wartet_steht_nur_in_der_anzeige(self):
        self.by_itself()
        row = next(r for r in self.pilot.payload()["log"] if r["rule"] == "source_observe")
        self.assertTrue(row["waiting"] and row["can_undo"])
        self.later(900)
        row = next(r for r in self.pilot.payload()["log"] if r["rule"] == "source_observe")
        self.assertFalse(row["waiting"])

    def test_geloeschte_quelle(self):
        self.pilot.action("apply", self.ident)
        self.save_by_hand({"ntp_sources": self.sources[1:]})
        self.assertEqual(self.states("source_observe"), ["superseded"])
        with self.assertRaises(autopilot.Conflict) as caught:
            self.pilot.action("undo", self.ident)
        self.assertEqual(caught.exception.reason, "changed")


class CrashTest(Harness):
    """Abbruch nach jedem Schreibschritt: Der nächste Prozess klärt den Rest, nie gilt es als Handänderung."""

    class Crash(BaseException):
        pass

    def run_until(self, writes):
        """Der Prozess endet nach so vielen Schreibvorgängen (Datenbank oder Einstellungen)."""
        left = [writes]

        def wrap(fn):
            def call(*args, **kwargs):
                if left[0] <= 0:
                    raise self.Crash
                left[0] -= 1
                return fn(*args, **kwargs)
            return call
        execute, save = store.execute, settings.save
        # settings.set_noselect und _write rufen settings.save über das Modul auf
        with mock.patch.object(store, "execute", wrap(execute)), mock.patch.object(settings, "save", wrap(save)):
            try:
                self.pilot.check()
            except self.Crash:
                return False
        return True

    def scenario(self, rule):
        settings.save({"autopilot_mode": "auto", **({"backup_nightly": True} if rule == "source_observe" else {})})
        self.check()
        self.assertEqual(self.step(rule)["state"], "scheduled")
        self.go(DAY + 1)
        sourcereport.reset()

    def test_abbruch_an_jeder_stelle(self):
        for rule in autopilot.SELF_RULES:
            seen = set()
            for writes in range(0, 30):
                with self.subTest(rule=rule, writes=writes):
                    store.close_all()
                    self.setUp()
                    self.scenario(rule)
                    finished = self.run_until(writes)
                    self.go(60)
                    self.pilot = self.make()
                    self.pilot.note_manual()
                    step = self.steps(rule)[0]
                    seen.add(step["state"])
                    value = self.pilot._value(step)
                    if step["state"] == "done":
                        self.assertTrue(value)
                        if rule == "source_observe":           # der Neustart ist angefordert
                            self.assertIn("autopilot", self.coord._load()["pending"]["who"])
                    else:
                        self.assertIn(step["state"], ("scheduled", "failed", "open"))
                        self.assertFalse(value)
                    self.assertNotIn("superseded", self.states(rule))
                    self.assertIsNone(self.pilot._get("manual:backup_nightly"))
                    self.assertFalse(self.pilot._suggest_only(step))
                    self.assertEqual(self.pilot._active("applying"), [])
                if finished:
                    break
            self.assertTrue(finished)
            self.assertLessEqual({"scheduled", "failed", "done"}, seen)

    def test_abbruch_beim_ankuendigen_plant_nie_still(self):
        settings.reset(["backup_nightly"])
        settings.save({"autopilot_mode": "auto"})
        execute = store.execute

        def crash(sql, params=()):
            out = execute(sql, params)
            if "scheduled" in params:
                raise self.Crash
            return out
        with mock.patch.object(store, "execute", crash), self.assertRaises(self.Crash):
            self.check()
        self.assertEqual(self.states("backup_nightly"), ["scheduled"])
        self.assertIn("scheduled", [e[2]["state"] for e in self.events])

    def test_klaeren_bei_schreibschutz_ohne_neustart(self):
        self.scenario("source_observe")
        settings.save({"ntp_sources": [{**s, "noselect": s["host"] == BAD} for s in self.sources]})
        self.pilot._set(self.step("source_observe"), state="applying", before=False, after=True)
        with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}):
            self.pilot = self.make()
            self.pilot.note_manual()
        self.assertEqual(self.states("source_observe"), ["done"])
        self.assertIsNone(self.coord._load().get("pending"))


class ClockTest(Harness):
    def setUp(self):
        super().setUp()
        settings.save({"autopilot_mode": "auto"})
        self.check()
        self.assertEqual(self.states("backup_nightly"), ["scheduled"])

    def untouched(self):
        self.assertFalse(settings.values()["backup_nightly"])

    def test_sprung_nach_vorn_verkuerzt_nichts(self):
        self.now[0] += 30 * DAY
        for _ in range(22):
            self.hours(1)
            self.untouched()
        self.hours(3)
        self.assertTrue(settings.values()["backup_nightly"])     # 24 h sind wirklich vergangen

    def test_sprung_und_dann_neustart_verkuerzt_nichts(self):
        for trust in (True, None):      # auch, wenn die Uhr beim Sprung gerade als ungestellt gilt
            with self.subTest(trust=trust):
                settings.reset(["backup_nightly"])
                store.execute("DELETE FROM autopilot_steps")
                store.execute("DELETE FROM autopilot_state")
                self.pilot._mono_due.clear()
                self.check()
                self.assertEqual(self.states("backup_nightly"), ["scheduled"])
                self.go(H)
                self.now[0] += 20 * H
                self.trust[0] = trust
                self.check()
                self.trust[0] = True
                self.pilot = self.make()
                self.hours(22)
                self.assertFalse(settings.values()["backup_nightly"])
                self.hours(3)
                self.assertTrue(settings.values()["backup_nightly"])

    def test_uhr_1970(self):
        real = self.now[0]
        self.now[0], self.trust[0] = 5000.0, None
        self.hours(30)
        self.untouched()
        self.assertEqual(self.states("backup_nightly"), ["scheduled"])
        self.now[0], self.trust[0] = real + 30 * H, True
        self.hours(1)

    def test_sprung_zurueck_kuendigt_neu_an(self):
        self.now[0] -= 10 * DAY
        self.hours(2)
        step = self.step("backup_nightly")
        self.assertAlmostEqual(step["due"] - self.now[0], DAY, delta=1)
        self.hours(20)
        self.untouched()

    def test_langer_stillstand_kuendigt_neu_an(self):
        self.now[0] += 5 * DAY
        self.mono[0] = 50.0
        self.pilot = self.make()
        self.go(H + 60)
        self.check()
        self.untouched()
        self.assertAlmostEqual(self.step("backup_nightly")["due"] - self.now[0], DAY, delta=1)
        self.assertEqual([e[2]["state"] for e in self.events].count("scheduled"), 2)

    def test_kurzer_neustart_behaelt_die_frist(self):
        due = self.step("backup_nightly")["due"]
        self.go(12 * H)
        self.pilot = self.make()
        self.hours(11)
        self.untouched()
        self.hours(2)
        self.assertTrue(settings.values()["backup_nightly"])
        self.assertGreaterEqual(self.step("backup_nightly")["changed"], due)

    def test_ablehnen_bei_ungestellter_uhr_zaehlt_ab_der_gestellten(self):
        real = self.now[0]
        self.now[0], self.trust[0] = 5000.0, None
        self.pilot.action("dismiss", self.step("backup_nightly")["id"])
        self.now[0], self.trust[0] = real, True
        self.hours(2)
        self.go(89 * DAY)
        self.hours(1)
        self.assertEqual([s for s in self.pilot._active() if s["rule"] == "backup_nightly"], [])
        self.go(DAY)
        self.hours(2)
        self.assertEqual(len([s for s in self.pilot._active() if s["rule"] == "backup_nightly"]), 1)

    def test_sperre_aus_der_zukunft_beginnt_jetzt(self):
        self.pilot._put("lock:backup_nightly:", {"set": self.now[0] + 900 * DAY, "days": 90})
        self.assertTrue(self.pilot._locked("backup_nightly", "", self.now[0]))
        self.assertTrue(self.pilot._locked("backup_nightly", "", self.now[0] + 89 * DAY))
        self.assertFalse(self.pilot._locked("backup_nightly", "", self.now[0] + 91 * DAY))


class EnvironmentTest(Harness):
    def test_quelle_aus_der_umgebung(self):
        settings.reset(["ntp_sources"])
        settings.save({"autopilot_mode": "auto", "backup_nightly": True})
        with mock.patch.dict(os.environ, {"NTP_SERVERS": ",".join([BAD, *GOOD])}):
            self.assertEqual(settings.effective()["ntp_sources"]["source"], "env")
            self.check()
            self.hours(48)
            shown = self.pilot.payload()["proposals"]
            self.assertEqual([(p["rule"], p["state"], p["can_apply"], p["blocked"]) for p in shown],
                             [("source_observe", "open", False, "env")])
            with self.assertRaises(autopilot.Conflict) as caught:
                self.pilot.action("apply", shown[0]["id"])
            self.assertEqual(caught.exception.reason, "env")
        self.assertNotIn("ntp_sources", settings.saved_values())


class DisplayTest(Harness):
    def test_kein_name_in_ereignis_und_diagnose(self):
        settings.save({"autopilot_mode": "auto"})
        self.check()
        self.hours(80, tick=True)
        self.pilot.action("undo", self.step("source_observe")["id"])
        text = json.dumps([self.events, self.pilot.diagnostics()], ensure_ascii=False)
        self.assertIn("source_observe", text)
        for word in (BAD, ADDRESS[BAD], *GOOD, "example"):
            self.assertNotIn(word, text)
        self.assertEqual(set(self.pilot.diagnostics()["steps"][0]), {"rule", "state", "t"})
        with mock.patch.object(autopilot, "PILOT", self.pilot):
            meta = json.dumps(diagnostics._collect_meta({}, {})["autopilot"])
        self.assertNotIn(BAD, meta)
        self.assertIn("source_observe", meta)

    def test_seite_fragt_weder_chronyd_noch_netz(self):
        settings.save({"gps_enable": True, "nts_server_enable": True})
        self.check()
        with mock.patch("socket.socket.connect", side_effect=AssertionError("Netz")), \
                mock.patch("socket.getaddrinfo", side_effect=AssertionError("DNS")), \
                mock.patch("subprocess.run", side_effect=AssertionError("Programm")), \
                mock.patch("subprocess.Popen", side_effect=AssertionError("Programm")), \
                mock.patch.object(self.pilot, "live", side_effect=AssertionError("chronyc")):
            out = self.pilot.payload()
        self.assertEqual(self.chronyc, [])
        self.assertEqual([r["id"] for r in out["automations"]], [ident for ident, _ in autopilot.AUTOMATIONS])

    def test_ausfall_einer_quelle_trifft_nur_ihre_zeile(self):
        with mock.patch.object(autopilot, "_disk", lambda: dict(self.space)):
            cfg = {**settings.values(), "gps_enable": True}
            good = {r["id"]: r for r in autopilot.inventory(cfg, T0)}
            self.assertEqual([i for i, r in good.items() if r["state"] == "unknown"], [])
            for index, (ident, _read) in enumerate(autopilot.AUTOMATIONS):
                broken = list(autopilot.AUTOMATIONS)
                broken[index] = (ident, mock.Mock(side_effect=OSError("weg")))
                with self.subTest(ident=ident), mock.patch.object(autopilot, "AUTOMATIONS", tuple(broken)):
                    rows = {r["id"]: r for r in autopilot.inventory(cfg, T0)}
                    self.assertEqual({i for i, r in rows.items() if r["state"] == "unknown"}, {ident})
                    self.assertEqual({i: r for i, r in rows.items() if i != ident}, {i: r for i, r in good.items() if i != ident})
            self.assertNotIn("autocal", [r["id"] for r in autopilot.inventory({**cfg, "gps_enable": False}, T0)])

    def test_bestand_wird_kurz_gemerkt(self):
        with mock.patch.object(autopilot, "inventory", return_value=[]) as read:
            for seconds in (0, 9, 2):
                self.go(seconds)
                self.pilot.payload()
        self.assertEqual(read.call_count, 2)

    def test_bestand_gilt_nach_dem_speichern_sofort(self):
        settings.save({"nts_server_enable": True})
        self.assertNotEqual({r["id"]: r["state"] for r in self.pilot.payload()["automations"]}["cert"], "off")
        settings.save({"nts_server_enable": False})
        self.pilot.note_manual()
        self.assertEqual({r["id"]: r["state"] for r in self.pilot.payload()["automations"]}["cert"], "off")

    def test_doppelter_rat_entfaellt(self):
        self.check()
        cached = sourcereport.cached(7)
        self.assertIn(f"report_falseticker:{ADDRESS[BAD]}", {h["key"] for h in insights.source_report_insights(cached)})
        quiet = self.pilot.quiet_sources(cached, settings.values())
        self.assertEqual(quiet, {ADDRESS[BAD]})
        self.assertFalse(any("falseticker" in h["key"] for h in insights.source_report_insights(cached, None, quiet)))
        self.pilot.action("dismiss", self.step("source_observe")["id"])
        self.assertEqual(self.pilot.quiet_sources(cached, settings.values()), set())
        observed = {**settings.values(), "ntp_sources": [source(BAD, options="noselect")]}
        self.assertEqual(self.pilot.quiet_sources(cached, observed), {ADDRESS[BAD]})

    def test_protokoll_nimmt_nur_automatisches_auf(self):
        self.now[0] = time.time()
        for kind, title, data, shown in (
                ("calibration", "GPS-Offset automatisch angepasst", {}, True), ("gps", "GPS: Fix verloren", {}, False),
                ("gps", "GPS: max. Fehler angepasst", {"new_delay": 0.1}, True), ("reload", "Neu geladen", {}, False),
                ("reload", "Neustart", {"decision": "restart"}, True), ("backup", "Sicherung geladen", {}, False),
                ("backup", "Nächtliche Sicherung", {"subject": "nightly"}, True), ("settings", "Einstellungen", {}, False)):
            events.emit(kind, "info", title, data)
            with self.subTest(title=title):
                self.assertIs(title in [r["title"] for r in self.pilot.payload()["log"]], shown)
        self.assertFalse(any(r["can_undo"] for r in self.pilot.payload()["log"]))

    def test_ruecknehmbares_bleibt_im_protokoll(self):
        self.check()
        ident = self.step("backup_nightly")["id"]
        self.pilot.action("apply", ident)
        for i in range(80):
            events.emit("calibration", "info", "GPS-Offset automatisch angepasst", {"n": i})
        self.now[0] = time.time() + 60
        store.execute("UPDATE autopilot_steps SET changed = ? WHERE id = ?", (self.now[0] - DAY, ident))
        log = self.pilot.payload()["log"]
        self.assertEqual(len(log), autopilot.LOG_ROWS)
        self.assertEqual([r["id"] for r in log if r["can_undo"]], [ident])
        self.assertEqual(log, sorted(log, key=lambda r: -r["t"]))

    def test_aufraeumen_behaelt_zuruecknehmbares(self):
        self.pilot._db()
        for i in range(260):
            store.execute("INSERT INTO autopilot_steps(rule, subject, state, created, changed) VALUES('nts_cert', '', ?, ?, ?)",
                          ("done" if i == 0 else "dismissed", T0, T0))
        self.pilot._prune(T0)
        self.assertEqual(len(self.steps()), 201)
        self.pilot._prune(T0 + 400 * DAY)
        self.assertEqual(self.states("nts_cert"), ["done"])


    def test_zertifikat_erneuert_nur_wenn_es_gilt(self):
        status = {"enabled": True, "cert_exists": True, "key_exists": True, "days_left": 80, "warn_days": 14}

        def row(**extra):
            with mock.patch.object(chrony, "nts_server_status", return_value={**status, **extra}):
                return autopilot._cert({}, time.time())
        events.emit("cert", "warn", "Zertifikat erneuert, aber Konfiguration fehlerhaft – chronyd behält das alte", {})
        shown = row(cert_pending=True)
        self.assertEqual((shown["state"], shown["last"], shown["done"]), ("problem", None, None))
        events.emit("cert", "info", "NTS-Zertifikat erneuert – chronyd neu gestartet", {})
        shown = row(cert_pending=False)
        self.assertEqual((shown["state"], shown["done"]), ("on", {"key": "renewed"}))
        self.assertIsNotNone(shown["last"])


class RestoreTest(Harness):
    def test_import_hebt_nie_auf_auto(self):
        for before, value, expected, hint in (("suggest", "auto", "suggest", True), ("off", "auto", "suggest", True),
                                              ("auto", "auto", "auto", False), ("auto", "off", "off", False)):
            with self.subTest(before=before, value=value):
                settings.save({"autopilot_mode": before})
                values = {"autopilot_mode": value}
                self.assertIs(bool(backup.cap_autopilot(values)), hint)
                self.assertEqual(values["autopilot_mode"], expected)

    def apply_backup(self, change):
        """Sicherung schreiben, einstellungen.json darin ändern, wiederherstellen."""
        import hashlib
        import io
        import tarfile
        path = os.path.join(self.tmp, "s.tar.gz")
        backup.create(path, "1.20.0")
        with tarfile.open(path) as tar:
            parts = {m.name: tar.extractfile(m).read() for m in tar}
        data = json.loads(parts[backup.SETTINGS_PART])
        change(data["values"])
        parts[backup.SETTINGS_PART] = json.dumps(data).encode()
        manifest = json.loads(parts[backup.MANIFEST])
        for item in manifest["parts"]:
            item.update(sha256=hashlib.sha256(parts[item["name"]]).hexdigest(), size=len(parts[item["name"]]))
        parts[backup.MANIFEST] = json.dumps(manifest).encode()
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as tar:
            for name in backup.PARTS:
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(parts[name]), 0o600
                tar.addfile(info, io.BytesIO(parts[name]))
        return backup.stage_upload(io.BytesIO(raw.getvalue()), len(raw.getvalue()))

    def test_wiederherstellung(self):
        for before, saved, expected in (("off", None, "off"), ("auto", None, "auto"), ("suggest", "auto", "suggest"),
                                        ("off", "auto", "suggest"), ("auto", "auto", "auto"), ("auto", "off", "off")):
            with self.subTest(before=before, saved=saved):
                settings.save({"autopilot_mode": before})
                staged = self.apply_backup(lambda v, saved=saved: v.update(autopilot_mode=saved) if saved
                                           else v.pop("autopilot_mode", None))
                backup.apply(staged["token"])
                self.assertEqual(settings.values()["autopilot_mode"], expected)
                if saved == "auto" and before != "auto":
                    self.assertIn("Vorschlagen", json.dumps(staged["preview"], ensure_ascii=False))

    def test_stufe_zwischen_vorschau_und_uebernehmen_geaendert(self):
        for preview, now, expected, hint in (("auto", "off", "suggest", 1), ("auto", "suggest", "suggest", 1),
                                             ("off", "suggest", "suggest", 1), ("auto", "auto", "auto", 0)):
            with self.subTest(preview=preview, now=now):
                settings.save({"autopilot_mode": preview})
                staged = self.apply_backup(lambda v: v.update(autopilot_mode="auto"))
                settings.save({"autopilot_mode": now})
                notes = backup.apply(staged["token"])["notes"]
                self.assertEqual((settings.values()["autopilot_mode"], notes.count(backup.AUTOPILOT_NOTE)), (expected, hint))

    def test_ruecknahme_behaelt_selbst_erledigen(self):
        settings.save({"autopilot_mode": "auto"})
        before = backup.save_local(backup.AUTO_PREFIX, backup.KEEP_AUTO, "1.21.0")
        settings.save({"autopilot_mode": "suggest"})
        backup._rollback(before, None)
        self.assertEqual(settings.values()["autopilot_mode"], "auto")

    def test_schritte_stehen_nicht_in_der_sicherung(self):
        self.check()
        self.assertFalse([t for t in backup.ALLOWLIST if "autopilot" in t])
        before = self.steps()
        backup.apply(self.apply_backup(lambda v: None)["token"])
        self.assertEqual(self.steps(), before)


class HttpTest(Harness):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(autopilot, "PILOT", self.pilot), mock.patch.object(server, "auth_info", lambda *a, **k: {
                "enabled": False, "source": None, "locked": False, "user": None}), mock.patch.object(server, "trigger_reload", lambda: True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(stop_http_server, self.httpd)
        self.check()

    def call(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
        headers = {"Content-Type": "application/json", "X-NTP-GUI": "1"} if method == "POST" else {}
        conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = conn.getresponse()
        data = json.loads(response.read())
        conn.close()
        return response.status, data

    def test_lesen(self):
        for path in ("/api/autopilot", "/api/v1/autopilot"):
            status, data = self.call("GET", path)
            self.assertEqual((status, set(data)), (200, {"mode", "mode_source", "readonly", "automations", "proposals", "log"}))
        self.assertEqual([(p["rule"], p["can_apply"], p["blocked"]) for p in data["proposals"]],
                         [("backup_nightly", True, None), ("source_observe", True, None)])
        self.assertEqual(self.pilot.summary(), {"mode": "suggest", "open": 2, "scheduled": 0})

    def test_import_waehrend_jemand_die_stufe_aendert(self):
        settings.save({"autopilot_mode": "auto"})
        with mock.patch.object(server.Handler, "_chrony_accepts", staticmethod(lambda values: settings.save({"autopilot_mode": "off"}))):
            status, data = self.call("POST", "/api/settings/import",
                                     {"schema": settings.SCHEMA_VERSION, "values": {"autopilot_mode": "auto"}})
        self.assertEqual((status, settings.values()["autopilot_mode"], data["notes"]), (200, "suggest", [backup.AUTOPILOT_NOTE]))

    def test_schreiben(self):
        ident = self.step("source_observe")["id"]
        for body in ({}, {"action": "auto", "id": ident}, {"action": "apply", "id": "1"}, {"action": "apply", "id": True}):
            self.assertEqual(self.call("POST", "/api/autopilot", body)[0], 400)
        self.assertEqual(self.call("POST", "/api/autopilot", {"action": "apply", "id": 999})[0], 409)
        with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}):
            status, data = self.call("POST", "/api/autopilot", {"action": "apply", "id": ident})
            self.assertEqual((status, data["code"], self.noselect()), (403, "READONLY", False))
            shown = self.call("GET", "/api/autopilot")[1]
            self.assertTrue(shown["readonly"] and all(p["blocked"] == "readonly" and not p["can_apply"] for p in shown["proposals"]))
        self.assertEqual(self.call("POST", "/api/autopilot", {"action": "apply", "id": ident})[1]["state"], "done")
        # Speichern von Hand über die normale Einstellungsseite: erkannt, der Schritt gilt als überholt.
        self.assertEqual(self.call("POST", "/api/settings", {"changes": {"ntp_sources": self.sources}})[0], 200)
        self.assertEqual(self.states("source_observe"), ["superseded"])
        status, data = self.call("POST", "/api/autopilot", {"action": "undo", "id": ident})
        self.assertEqual((status, data["reason"]), (409, "changed"))

    def test_unmoegliche_nummer(self):
        for ident in (10 ** 30, 0, -1):
            self.assertEqual(self.call("POST", "/api/autopilot", {"action": "apply", "id": ident})[0], 409)

    def test_umschalten_waehrend_der_pruefung(self):
        """Wer die Stufe ändert, während die Prüfung rechnet, bekommt danach keinen eigenen Schritt mehr."""
        for rule in autopilot.SELF_RULES:
            for mode in ("off", "suggest"):
                with self.subTest(rule=rule, mode=mode):
                    settings.save({"autopilot_mode": "auto", "backup_nightly": rule == "source_observe"})
                    if rule == "backup_nightly":
                        settings.reset(["backup_nightly"])
                    store.execute("DELETE FROM autopilot_steps")
                    store.execute("DELETE FROM autopilot_state")
                    self.pilot._mono_due.clear()
                    self.check()
                    step = self.step(rule)
                    self.assertEqual(step["state"], "scheduled")
                    self.go(DAY + 60)
                    valid, answers, threads = self.pilot._valid, [], []

                    def slow(which, cfg):
                        out = valid(which, cfg)
                        threads.append(threading.Thread(target=lambda: answers.append(
                            self.call("POST", "/api/settings", {"changes": {"autopilot_mode": mode}})[0])))
                        threads[-1].start()
                        limit = time.monotonic() + 15
                        while settings.values()["autopilot_mode"] != mode and time.monotonic() < limit:
                            time.sleep(0.01)
                        return out
                    before = settings.values()
                    with mock.patch.object(self.pilot, "_valid", slow):
                        self.check()
                    for thread in threads:
                        thread.join()
                    self.assertEqual((answers, settings.values()), ([200], {**before, "autopilot_mode": mode}))
                    self.assertEqual(self.steps(rule)[-1]["state"], "expired" if mode == "off" else "open")

    def test_import_mit_leerzeichen_hebt_nicht_auf_auto(self):
        for value in (" auto", "auto\n"):
            status, data = self.call("POST", "/api/settings/import", {"schema": settings.SCHEMA_VERSION, "values": {"autopilot_mode": value}})
            self.assertEqual((status, settings.values()["autopilot_mode"], data["notes"]), (200, "suggest", [backup.AUTOPILOT_NOTE]))

    def test_umgebung_409_und_import(self):
        ident = self.step("source_observe")["id"]
        settings.reset(["ntp_sources"])
        with mock.patch.dict(os.environ, {"NTP_SERVERS": ",".join([BAD, *GOOD])}):
            status, data = self.call("POST", "/api/autopilot", {"action": "apply", "id": ident})
        self.assertEqual((status, data["reason"]), (409, "env"))
        status, data = self.call("POST", "/api/settings/import", {"schema": settings.SCHEMA_VERSION, "values": {"autopilot_mode": "auto"}})
        self.assertEqual((status, settings.values()["autopilot_mode"]), (200, "suggest"))
        self.assertIn(backup.AUTOPILOT_NOTE, data["notes"])


class ThreadTest(Harness):
    def test_thread_endet_nie_an_einem_fehler(self):
        stop, calls = threading.Event(), []

        def broken():
            calls.append(1)
            if len(calls) == 2:
                stop.set()
            self.pilot.wake.set()
            raise RuntimeError
        self.pilot.check = broken
        self.pilot.wake.set()
        with mock.patch.object(autopilot.time, "sleep"), mock.patch("builtins.print"):
            self.pilot.run(stop)
        self.assertEqual(len(calls), 2)

    def test_pause_bis_zur_ankuendigung(self):
        self.assertEqual(self.pilot.pause(), H + 1)
        self.pilot._mono_due[1] = self.mono[0] + 60
        self.assertEqual(self.pilot.pause(), 61)


if __name__ == "__main__":
    unittest.main()
