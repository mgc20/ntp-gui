"""PTP-Spur (1.15): Portzustand, Grandmaster-Wechsel, Offset-Alarm, Anlaufzeit, Flattern, Marker, Metrik."""

import json
import os
import re
import sys
import tempfile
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
import opsmetrics  # noqa: E402
import providers  # noqa: E402
import ptp  # noqa: E402
import restartctl  # noqa: E402
import settings  # noqa: E402
import statewatch  # noqa: E402
import timeline  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OWN = "02a0c9.fffe.1b2c3d"       # erfundene Clock-IDs (lokal verwaltete MAC-Präfixe)
FOREIGN = "06d4e5.fffe.7a8b9c"
OTHER = "0a1122.fffe.334455"
HEX16 = re.compile(r"[0-9A-Fa-f]{16}")
CLOCK_ID = re.compile(r"[0-9A-Fa-f]{6}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{6}|(?:[0-9A-Fa-f]{2}[:-]){7}[0-9A-Fa-f]{2}")


def status(port="SLAVE", gm=FOREIGN, own=OWN, offset=20, running=True, clock_class=6, priority1=128):
    """Ausschnitt aus ptp.status() – nur die Felder, die die Spur liest."""
    return {"enabled": True, "running": running, "portState": port, "clockIdentity": own,
            "grandmasterIdentity": gm, "gm.ClockClass": clock_class, "grandmasterPriority1": priority1,
            "offset_ns": None if port in ("MASTER", "GRAND_MASTER") else offset,
            "is_grandmaster": port in ("MASTER", "GRAND_MASTER") and gm == own,
            "synchronised": port in ("SLAVE", "MASTER", "GRAND_MASTER")}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def router():
    return notify.ChannelRouter({"min_level": "warn", "kinds": [], "debounce_min": 15, "resolved": True},
                                clock=lambda: 0.0, wall=lambda: 1000.0)


class Harness:
    def __init__(self):
        self.clock = Clock()
        self.events = []
        self.watch = statewatch.StateWatcher(lambda *a, **k: self.events.append(a), clock=self.clock)

    def feed(self, st, seconds=10.0, n=1, **kw):
        for _ in range(n):
            self.watch.ptp(st, **kw)
            self.clock.now += seconds

    def kinds(self):
        return [(e[0], e[1]) for e in self.events]

    def messages(self):
        r = router()
        out = []
        for i, (kind, level, title, data) in enumerate(self.events):
            out += r.offer({"id": i, "kind": kind, "level": level, "title": title, "data": data or {}, "t": 1000.0 + i})
        return out


def pmc_text(dataset, values):
    lines = [f"sending: GET {dataset}", f"\t{OWN}-1 seq 0 RESPONSE MANAGEMENT {dataset} "]
    lines += [f"\t\t{key} {value}" for key, value in values.items()]
    return "\n".join(lines) + "\n"


def pmc_entries(t, port, gm=FOREIGN, offset=25):
    """Antworten von ptp4l zu einem Zeitpunkt, wie providers.start_recording sie schreibt."""
    sets = {
        "DEFAULT_DATA_SET": {"clockIdentity": OWN, "domainNumber": 0, "clockClass": 248},
        "CURRENT_DATA_SET": {"stepsRemoved": 1, "offsetFromMaster": float(offset), "meanPathDelay": 900.0},
        "PARENT_DATA_SET": {"parentPortIdentity": f"{gm}-1", "grandmasterIdentity": gm, "gm.ClockClass": 6,
                            "grandmasterPriority1": 128},
        "PORT_DATA_SET": {"portIdentity": f"{OWN}-1", "portState": port},
        "TIME_STATUS_NP": {"master_offset": offset, "gmPresent": "true", "gmIdentity": gm},
        "TIME_PROPERTIES_DATA_SET": {"currentUtcOffset": 37, "timeTraceable": 1},
    }
    return [{"t": t, "kind": "pmc", "args": ["-u", "-b", "0", f"GET {name}"], "rc": 0, "out": pmc_text(name, vals)}
            for name, vals in sets.items()]


class ReplayTest(unittest.TestCase):
    """Abnahme: Wiedergabe (providers.py) SLAVE → LISTENING → SLAVE."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = Path(self.tmp.name) / "ptp-port.jsonl"
        rows = []
        for t in range(0, 600, 10):
            port = "LISTENING" if 200 <= t < 320 else "SLAVE"
            rows += pmc_entries(1_700_000_000 + t, port)
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        env = mock.patch.dict(os.environ, {"NTPGUI_REPLAY": str(path), "NTPGUI_REPLAY_SPEED": "1"})
        env.start()
        self.addCleanup(env.stop)
        providers.reset_replay()
        self.addCleanup(providers.reset_replay)
        self.cfg = dict(settings.values(), ptp_enable=True, ptp_interface="eth0", ptp_mode="slave")
        for patch in (mock.patch.object(ptp, "_cfg", return_value=self.cfg),
                      mock.patch.object(ptp, "_CACHE_TTL", 0.0),
                      mock.patch.object(ptp, "log_tail", return_value=[])):
            patch.start()
            self.addCleanup(patch.stop)

    def test_slave_listening_slave(self):
        rep = providers._replay()
        clock = Clock()
        rep.clock = clock
        rep.started = clock()
        h = Harness()
        h.clock = clock
        h.watch._clock = clock
        h.watch._ptp_reset()
        ports = []
        for _ in range(58):
            st = ptp.status()
            ports.append(st["portState"])
            h.watch.ptp(st)
            clock.now += 10
            h.clock.now = clock.now
        self.assertIn("LISTENING", ports)
        self.assertEqual(ports[-1], "SLAVE")
        self.assertEqual(h.kinds(), [("ptp", "warn"), ("ptp", "info")])
        self.assertEqual(h.events[0][2], "PTP nicht mehr synchron (Port LISTENING)")
        self.assertEqual(h.events[1][2], "PTP wieder synchron (Port SLAVE)")
        msgs = h.messages()
        self.assertEqual(len(msgs), 2)
        self.assertFalse(msgs[0].get("resolved"))
        self.assertTrue(msgs[1].get("resolved"))
        self.assertTrue(msgs[1]["title"].startswith("PTP wieder synchron (Port SLAVE) – Dauer"))
        for kind, level, title, data in h.events:
            text = title + json.dumps(data)
            self.assertIsNone(CLOCK_ID.search(text))


class PortTest(unittest.TestCase):
    def test_short_dropout_is_quiet(self):
        h = Harness()
        h.feed(status(), n=3)
        h.feed(status("LISTENING"), n=2)      # 20 s – unter der Haltezeit
        h.feed(status(), n=5)
        self.assertEqual(h.events, [])

    def test_start_unsynchronised_warns_once(self):
        h = Harness()
        h.feed(status("LISTENING"), n=6)
        self.assertEqual(h.kinds(), [("ptp", "warn")])
        self.assertEqual(h.events[0][2], "PTP nicht synchron (Port LISTENING)")
        h.feed(status(), n=5)
        self.assertEqual(h.kinds(), [("ptp", "warn"), ("ptp", "info")])

    def test_master_counts_as_synchronised(self):
        h = Harness()
        h.feed(status("MASTER", gm=OWN), n=3)
        self.assertEqual(h.events, [])

    def test_strange_port_state_not_copied(self):
        h = Harness()
        h.feed(status(), n=3)
        h.feed(status("<b>x</b>"), n=6)
        self.assertEqual(h.events[0][2], "PTP nicht mehr synchron (Port unbekannt)")

    def test_ptp4l_not_answering_is_no_change(self):
        h = Harness()
        h.feed(status(), n=3)
        h.feed(status("LISTENING", running=False), n=20)
        h.feed(status(), n=3)
        self.assertEqual(h.events, [])


class FlapTest(unittest.TestCase):
    def test_ten_flaps_in_five_minutes_one_message(self):
        h = Harness()
        h.feed(status(), n=3)
        for i in range(10):                    # 10 Wechsel in 5 min: jeder Zustand 30 s
            h.feed(status("LISTENING" if i % 2 == 0 else "SLAVE"), n=3)
        problems = [m for m in h.messages() if not m.get("resolved")]
        self.assertLessEqual(len(problems), 1)
        self.assertEqual([e for e in h.events if e[1] == "warn"][0][2].split(":")[0], "PTP-Port flattert")
        self.assertEqual(len(h.events), 1)
        h.feed(status(), n=70)                 # über 10 min ruhig und synchron
        self.assertEqual(h.kinds(), [("ptp", "warn"), ("ptp", "info")])
        self.assertIn("wieder stetig", h.events[1][2])
        msgs = h.messages()
        self.assertEqual(len([m for m in msgs if not m.get("resolved")]), 1)
        self.assertEqual(len([m for m in msgs if m.get("resolved")]), 1)

    def test_calm_but_unsynchronised_stays_open(self):
        h = Harness()
        h.feed(status(), n=3)
        for i in range(6):
            h.feed(status("LISTENING" if i % 2 == 0 else "SLAVE"), n=3)
        h.feed(status("LISTENING"), n=70)
        self.assertEqual(h.kinds(), [("ptp", "warn"), ("ptp", "warn")])
        h.feed(status(), n=5)
        self.assertEqual(h.kinds()[-1], ("ptp", "info"))
        self.assertEqual(h.events[-1][2], "PTP wieder synchron (Port SLAVE)")


class GrandmasterTest(unittest.TestCase):
    def test_change_is_one_info_without_clock_id(self):
        h = Harness()
        h.feed(status(gm=FOREIGN), n=3)
        h.feed(status(gm=OTHER), n=5)
        self.assertEqual(h.kinds(), [("ptp", "info")])
        kind, level, title, data = h.events[0]
        text = title + " " + json.dumps(data)
        self.assertIsNone(HEX16.search(re.sub(r"[.:-]", "", text)))
        self.assertIsNone(CLOCK_ID.search(text))
        for ident in (FOREIGN, OTHER):
            self.assertNotIn(ident.replace(".", ""), text.replace(".", ""))
            self.assertNotIn(ident[:6], text)
        self.assertRegex(title, r"^PTP-Grandmaster gewechselt: GM-[0-9a-f]{6} → GM-[0-9a-f]{6}$")
        self.assertIs(data.get("resolves"), False)
        self.assertEqual(data.get("clockClass"), 6)
        self.assertEqual(h.watch.ptp_metrics()["gm_changes"], 1)

    def test_label_stable_and_keyed(self):
        self.assertEqual(statewatch.gm_label(FOREIGN), statewatch.gm_label(FOREIGN.upper()))
        self.assertNotEqual(statewatch.gm_label(FOREIGN), statewatch.gm_label(OTHER))
        self.assertNotEqual(statewatch.gm_label(FOREIGN, b"a" * 32), statewatch.gm_label(FOREIGN, b"b" * 32))

    def test_foreign_gm_while_we_should_be_gm(self):
        h = Harness()
        h.feed(status("MASTER", gm=OWN), n=3, expect_gm=True)
        h.feed(status("SLAVE", gm=FOREIGN, clock_class=6, priority1=100), n=5, expect_gm=True)
        self.assertEqual(h.kinds(), [("ptp", "warn")])
        title, data = h.events[0][2], h.events[0][3]
        self.assertIn("clockClass 6", title)
        self.assertIn("priority1 100", title)
        self.assertEqual((data["clockClass"], data["priority1"], data["subject"]), (6, 100, "gm"))
        h.feed(status("MASTER", gm=OWN), n=5, expect_gm=True)
        self.assertEqual(h.kinds(), [("ptp", "warn"), ("ptp", "info")])
        msgs = h.messages()
        self.assertEqual(len(msgs), 2)
        self.assertTrue(msgs[1]["resolved"])

    def test_foreign_gm_at_start(self):
        h = Harness()
        h.feed(status("SLAVE", gm=FOREIGN), n=3, expect_gm=True)
        self.assertEqual(h.kinds(), [("ptp", "warn")])

    def test_role_change_closes_alarm_quietly(self):
        h = Harness()
        h.feed(status("MASTER", gm=OWN), n=3, expect_gm=True)
        h.feed(status("SLAVE", gm=FOREIGN), n=5, expect_gm=True)
        h.feed(status("SLAVE", gm=FOREIGN), n=3, expect_gm=False)
        self.assertEqual(h.kinds(), [("ptp", "warn"), ("ptp", "info")])
        data = h.events[1][3]
        self.assertEqual((data["subject"], data["resolves"], data["notify"]), ("gm", True, False))
        self.assertIn("Rolle", h.events[1][2])
        self.assertFalse(h.watch._ptp_gm_alarm)
        # Später wieder Grandmaster-Rolle: der fremde Grandmaster gewinnt weiter – neue Meldung, die auch
        # zugestellt wird; gewinnt danach ein anderer fremder, bleibt es dieselbe offene Warnung.
        h.feed(status("SLAVE", gm=FOREIGN), n=2, expect_gm=True, starting=True)
        h.feed(status("SLAVE", gm=FOREIGN), n=3, expect_gm=True)
        self.assertEqual([e[1] for e in h.events], ["warn", "info", "warn"])
        h.feed(status("SLAVE", gm=OTHER), n=10, expect_gm=True)
        self.assertEqual([e[1] for e in h.events], ["warn", "info", "warn", "warn"])
        now = [0.0]
        r = notify.ChannelRouter({"min_level": "warn", "kinds": [], "debounce_min": 15, "resolved": True},
                                 clock=lambda: now[0], wall=lambda: 1000.0)
        msgs = []
        for i, (kind, level, title, data) in enumerate(h.events):
            now[0] += 3600.0
            msgs += r.offer({"id": i, "kind": kind, "level": level, "title": title, "data": data, "t": 1000.0 + i})
        self.assertEqual([m["level"] for m in msgs], ["warn", "warn"])

    def test_role_change_during_startup_closes_alarm(self):
        h = Harness()
        h.feed(status("SLAVE", gm=FOREIGN), n=3, expect_gm=True)
        h.feed(status("LISTENING", gm=FOREIGN), n=3, expect_gm=False, starting=True)
        self.assertEqual([e[1] for e in h.events], ["warn", "info"])
        self.assertIs(h.events[1][3]["notify"], False)

    def test_switch_to_master_while_foreign_gm_wins(self):
        h = Harness()
        h.feed(status("SLAVE", gm=FOREIGN, clock_class=6, priority1=100), n=5, expect_gm=False)
        self.assertEqual(h.events, [])
        h.feed(status("LISTENING", gm=OWN), n=3, expect_gm=True, starting=True)
        h.feed(status("SLAVE", gm=FOREIGN, clock_class=6, priority1=100), n=5, expect_gm=True)
        self.assertEqual(h.kinds(), [("ptp", "warn")])
        self.assertIn("clockClass 6", h.events[0][2])
        self.assertIn("priority1 100", h.events[0][2])
        h.feed(status("SLAVE", gm=FOREIGN), n=10, expect_gm=True)
        self.assertEqual(len(h.events), 1)

    def test_slave_mode_change_does_not_resolve(self):
        event = {"kind": "ptp", "level": "info", "data": {"subject": "gm", "resolves": False}}
        self.assertFalse(notify.resolves(event))


class OffsetTest(unittest.TestCase):
    def test_default_off(self):
        self.assertEqual(settings.values()["ptp_alarm_ns"], 0)
        h = Harness()
        h.feed(status(offset=5_000_000), n=30, alarm_ns=settings.values()["ptp_alarm_ns"])
        self.assertEqual(h.events, [])

    def test_alarm_after_sixty_seconds_and_back(self):
        h = Harness()
        h.feed(status(offset=20), n=3, alarm_ns=1000)
        h.feed(status(offset=-2500), n=6, alarm_ns=1000)    # 0 … 50 s
        self.assertEqual(h.events, [])
        h.feed(status(offset=-2500), n=2, alarm_ns=1000)
        self.assertEqual(h.kinds(), [("ptp", "warn")])
        self.assertIn("-2500 ns", h.events[0][2])
        h.feed(status(offset=300), n=1, alarm_ns=1000)
        self.assertEqual(len(h.events), 1)
        h.feed(status(offset=300), n=1, alarm_ns=1000)
        self.assertEqual(h.kinds(), [("ptp", "warn"), ("ptp", "info")])
        self.assertEqual(h.events[1][3]["subject"], "offset")

    def test_short_spike_quiet(self):
        h = Harness()
        h.feed(status(offset=20), n=3, alarm_ns=1000)
        h.feed(status(offset=9000), n=4, alarm_ns=1000)
        h.feed(status(offset=20), n=1, alarm_ns=1000)
        h.feed(status(offset=9000), n=4, alarm_ns=1000)
        self.assertEqual(h.events, [])

    def test_threshold_off_closes_quietly(self):
        h = Harness()
        h.feed(status(offset=9000), n=10, alarm_ns=1000)
        h.feed(status(offset=9000), n=1, alarm_ns=0)
        self.assertEqual(h.kinds(), [("ptp", "warn"), ("ptp", "info")])
        self.assertIs(h.events[1][3]["notify"], False)
        self.assertIs(h.events[1][3]["resolves"], True)

    def test_format(self):
        self.assertEqual(statewatch.fmt_ns(850), "850 ns")
        self.assertEqual(statewatch.fmt_ns(-12500), "-12,5 µs")
        self.assertEqual(statewatch.fmt_ns(3_200_000_0), "32,0 ms")

    def test_setting_validated(self):
        field = settings.FIELDS["ptp_alarm_ns"]
        self.assertEqual(field["restart"], settings.RESTART_NONE)
        self.assertEqual(field["convert"]("1500"), 1500)
        for bad in ("-1", "abc", "2000000000"):
            with self.assertRaises(Exception):
                field["convert"](bad)


class DisabledTest(unittest.TestCase):
    def test_no_track_without_ptp(self):
        h = Harness()
        for st in (None, {"enabled": False, "running": False}):
            h.feed(st, n=10, alarm_ns=1)
        self.assertEqual(h.events, [])
        self.assertFalse(h.watch.ptp_metrics()["active"])
        rows = opsmetrics.ptp_rows(h.watch.ptp_metrics())
        self.assertEqual(rows[0][0], "ntpgui_ptp_gm_changes_total")

    def test_switching_off_closes_open_alarm_quietly(self):
        h = Harness()
        h.feed(status(), n=3)
        h.feed(status("FAULTY"), n=5)
        h.feed(None, n=3)
        self.assertEqual(h.kinds(), [("ptp", "warn"), ("ptp", "info")])
        self.assertIs(h.events[1][3]["notify"], False)
        h.feed(status("FAULTY"), n=1)
        self.assertEqual(len(h.events), 2)

    def test_metric_only_with_ptp(self):
        watch = statewatch.StateWatcher(lambda *a, **k: None)
        with mock.patch.object(opsmetrics, "_part", side_effect=lambda rows, fn: rows.extend(fn())
                               if "ptp_rows" in fn.__code__.co_names else None):
            off = opsmetrics.collect({"ptp_enable": False}, watch)
            on = opsmetrics.collect({"ptp_enable": True}, watch)
        self.assertEqual(off, [])
        self.assertEqual([r[0] for r in on], ["ntpgui_ptp_gm_changes_total"])
        self.assertEqual((on[0][1], on[0][3], on[0][4]), (0, "counter", ""))


class StartupTest(unittest.TestCase):
    def setUp(self):
        restartctl._reset_startup_for_tests()
        self.addCleanup(restartctl._reset_startup_for_tests)

    def test_restart_during_startup_is_quiet(self):
        h = Harness()
        h.feed(status(), n=3)
        h.feed(status("LISTENING"), n=6, starting=True)
        h.feed(status("UNCALIBRATED", offset=900000), n=4, starting=True, alarm_ns=1000)
        h.feed(status(), n=10, alarm_ns=1000)
        self.assertEqual(h.events, [])

    def test_grace_window(self):
        restartctl.note_restart("all", mono=5000.0)
        self.assertTrue(restartctl.starting("ptp4l", mono=5001.0))
        self.assertFalse(restartctl.starting("ptp4l", mono=5000.0 + restartctl.STARTUP_GRACE["ptp4l"] + 1))
        self.assertFalse(restartctl.starting("chronyd", mono=5001.0))
        restartctl.note_restart("chronyd", mono=9000.0)
        self.assertFalse(restartctl.starting("ptp4l", mono=9001.0))

    def _services(self, entry):
        run = Path(os.environ["NTPGUI_RUN_DIR"])
        run.mkdir(parents=True, exist_ok=True)
        path = run / "services.json"
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        path.write_text(json.dumps({"services": {"ptp4l": entry}}) if isinstance(entry, dict) else entry,
                        encoding="utf-8")

    def test_services_json_since(self):
        self._services({"state": "running", "since": 7000, "pid": None})
        self.assertTrue(restartctl.starting("ptp4l", now=7060.0, mono=100.0))
        self.assertTrue(restartctl.starting("ptp4l", now=7060.0, mono=180.0))
        self.assertFalse(restartctl.starting("ptp4l", now=7400.0, mono=200.0))
        self._services({"state": "restarting", "since": 1})
        self.assertTrue(restartctl.starting("ptp4l", now=7400.0, mono=200.0))
        self._services("kaputt")
        self.assertFalse(restartctl.starting("ptp4l", now=7400.0, mono=200.0))

    def test_old_start_at_first_look_is_no_startup(self):
        self._services({"state": "running", "since": 1000, "pid": None})
        self.assertFalse(restartctl.starting("ptp4l", now=90000.0, mono=50.0))

    def test_clock_jump_does_not_end_startup(self):
        # Gerät ohne Echtzeituhr: Start mit falscher Wanduhr, chrony stellt sie kurz danach weit vor.
        self._services({"state": "running", "since": 1000, "pid": None})
        self.assertTrue(restartctl.starting("ptp4l", now=1005.0, mono=10.0))
        self.assertTrue(restartctl.starting("ptp4l", now=1_800_000_000.0, mono=40.0))
        self.assertTrue(restartctl.starting("ptp4l", now=1_800_000_100.0, mono=150.0))
        self.assertFalse(restartctl.starting("ptp4l", now=1_800_000_200.0, mono=160.0))
        # Neustart durch den Supervisor nach dem Sprung: neues „since“ gilt ab dem ersten Blick.
        self._services({"state": "running", "since": 1_800_000_300, "pid": None})
        self.assertTrue(restartctl.starting("ptp4l", now=1.0, mono=300.0))
        self.assertFalse(restartctl.starting("ptp4l", now=1.0, mono=451.0))

    def test_restart_request_ignores_wall_clock(self):
        restartctl.note_restart("all", mono=10.0)
        self.assertTrue(restartctl.starting("ptp4l", now=1_800_000_000.0, mono=20.0))

    def test_process_age_from_proc(self):
        age = restartctl._process_age(os.getpid())
        self.assertIsNotNone(age)
        self.assertGreaterEqual(age, 0.0)
        for pid in (None, True, 1, -5, 99_999_999, "12"):
            self.assertIsNone(restartctl._process_age(pid))

    def test_saving_ptp_setting_with_restart_makes_no_event(self):
        import server
        run = Path(server.RUN_DIR)
        run.mkdir(parents=True, exist_ok=True)
        pid = run / "supervisor.pid"
        pid.write_text("1\n", encoding="utf-8")
        self.addCleanup(lambda: pid.unlink(missing_ok=True))
        self.addCleanup(lambda: (run / server.RELOAD_REQUEST).unlink(missing_ok=True))
        h = Harness()
        cfg = dict(settings.values(), ptp_enable=True, ptp_interface="eth0", ptp_alarm_ns=1000)
        seq = iter([status()] * 3 + [status("LISTENING")] * 8 + [status("UNCALIBRATED", offset=50000)] * 6
                   + [status()] * 6)
        with mock.patch.object(server, "STATE_WATCH", h.watch), \
                mock.patch.object(server.settings, "values", return_value=cfg), \
                mock.patch.object(server.ptp, "status", side_effect=lambda: next(seq)):
            for _ in range(3):
                server.ptp_track()
                h.clock.now += 10
            # Speichern einer PTP-Einstellung: Neustart der Zeitdienste (wie _after_change)
            result = server.Handler._after_change(None, {"restart": True, "changed": ["ptp_domain"]})
            self.assertTrue(result["reload_triggered"])
            for _ in range(20):
                server.ptp_track()
                h.clock.now += 10
        self.assertEqual(h.events, [])
        self.assertTrue(restartctl.starting("ptp4l"))


class MarkerTest(unittest.TestCase):
    def test_marker_group(self):
        self.assertEqual(timeline.marker_group("ptp", "info", "PTP-Grandmaster gewechselt: GM-a → GM-b"), "ptp")
        self.assertEqual(timeline.marker_group("ptp", "warn", "PTP nicht mehr synchron (Port LISTENING)"), "ptp")
        self.assertIn("ptp", timeline.MARKER_GROUPS)

    def test_marker_query_includes_ptp_infos(self):
        now = time.time()
        events.emit("ptp", "info", "PTP-Grandmaster gewechselt: GM-111111 → GM-222222",
                    {"subject": "gm", "resolves": False})
        marks = timeline.markers(now - 60, now + 60)
        self.assertIn("ptp", [m["group"] for m in marks])

    def test_frontend_groups_match(self):
        charts = (ROOT / "app/static/js/charts.js").read_text(encoding="utf-8")
        ids = re.findall(r'\{ id: "(\w+)", glyph:', charts)
        self.assertEqual(tuple(ids), timeline.MARKER_GROUPS)
        for lang in ("de", "en"):
            data = json.loads((ROOT / f"app/static/i18n/{lang}.json").read_text(encoding="utf-8"))
            self.assertIn("ptp", data["pages"]["timeline"]["group"])


class KindTest(unittest.TestCase):
    def test_kind_registered(self):
        self.assertIn("ptp", events.KINDS)
        self.assertIn("ptp", notify.RESOLVING_KINDS)
        self.assertEqual(notify.KIND_LABELS["ptp"], "PTP")
        self.assertEqual(notify.KIND_PAGES["ptp"], "uhr/ptp")
        diagnose = (ROOT / "app/static/js/pages/diagnose.js").read_text(encoding="utf-8")
        self.assertIn('ptp: "PTP"', diagnose)


class EgressTest(unittest.TestCase):
    """Keine Clock-ID in Benachrichtigung und Diagnosepaket – der Filter muss nichts ersetzen."""

    def collect(self):
        h = Harness()
        h.feed(status("MASTER", gm=OWN), n=3, expect_gm=True)
        h.feed(status("SLAVE", gm=FOREIGN), n=5, expect_gm=True)
        h.feed(status("LISTENING", gm=FOREIGN), n=6, expect_gm=True)
        h.feed(status("SLAVE", gm=OTHER), n=6, expect_gm=True, alarm_ns=10)
        h.feed(status("MASTER", gm=OWN), n=6, expect_gm=True)
        self.assertGreaterEqual(len(h.events), 4)
        return h

    def test_notification_texts(self):
        h = self.collect()
        for message in h.messages():
            sanitizer = egress.Sanitizer("notify")
            self.assertEqual(sanitizer.text(message["title"]), message["title"])
            self.assertNotIn("uhr_id", sanitizer.removed)
            self.assertNotIn("kennung", sanitizer.removed)
            self.assertEqual([f for f in egress.check_no_leaks(message["title"])
                              if f["kind"] in ("uhr_id", "kennung", "hex12", "mac")], [])
            out = notify.outgoing(message)
            self.assertIsNone(CLOCK_ID.search(json.dumps(out)))

    def test_diagnostics_events(self):
        import diagnostics
        h = self.collect()
        start = time.time() - 1
        for kind, level, title, data in h.events:
            events.emit(kind, level, title, data)
        rows = [r for r in diagnostics._collect_events({}, {}) if r.get("kind") == "ptp" and r["t"] >= start]
        self.assertEqual(len(rows), len(h.events))
        sanitizer = egress.Sanitizer("diagnostics")
        clean = sanitizer.obj(rows)
        self.assertEqual([r["title"] for r in clean], [r["title"] for r in rows])
        self.assertEqual([r["data"].get("gm") for r in clean], [r["data"].get("gm") for r in rows])
        self.assertNotIn("uhr_id", sanitizer.removed)
        self.assertNotIn("kennung", sanitizer.removed)
        text = json.dumps(rows, ensure_ascii=False)
        self.assertIsNone(CLOCK_ID.search(text))
        self.assertIsNone(HEX16.search(text))
        self.assertEqual([f for f in egress.check_no_leaks(rows) if f["kind"] in ("uhr_id", "kennung", "hex12")], [])


if __name__ == "__main__":
    unittest.main()
