"""Zweiter Grandmaster in der Rolle „Grandmaster“ (serverOnly 1): ptp4l folgt ihm nie, darum verraten ihn nur die Zeile
„new foreign master“ (nur gleiche Domain, nur einmal) und der Zähler rx_Announce (alle Domains) zusammen."""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import notify  # noqa: E402
import ptp  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import statewatch  # noqa: E402

OWN = "02fc00.fffe.000001"        # erfundene Clock-IDs
FOREIGN = "020000.fffe.000001"
CLOCK_ID = re.compile(r"[0-9A-Fa-f]{6}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{6}")
START = [
    "ptp4l[482.776]: port 1 (eth0): INITIALIZING to LISTENING on INIT_COMPLETE",
    "ptp4l[482.776]: port 0 (/var/run/ptp4l): INITIALIZING to LISTENING on INIT_COMPLETE",
    "ptp4l[488.790]: port 1 (eth0): LISTENING to MASTER on ANNOUNCE_RECEIPT_TIMEOUT_EXPIRES",
    f"ptp4l[488.790]: selected local clock {OWN} as best master",
    "ptp4l[488.790]: port 1 (eth0): assuming the grand master role",
]
HEARD = f"ptp4l[498.017]: port 1 (eth0): new foreign master {FOREIGN}-1"


class Ptp4l:
    """ptp4l in der Rolle Grandmaster: antwortet auf pmc wie linuxptp 4.0 und schreibt sein Log."""

    def __init__(self, log: Path):
        self.log = log
        self.rx = 0
        self.stats = True
        self.identity = "svc:100:1"
        self.asked: list[str] = []
        log.write_text("", encoding="utf-8")
        self.write(*START)

    def write(self, *lines):
        with self.log.open("a", encoding="utf-8") as handle:
            handle.writelines(line + "\n" for line in lines)

    def query(self, dataset, timeout=3.0):
        self.asked.append(dataset)
        out = {
            "DEFAULT_DATA_SET": f"clockIdentity {OWN}\n\t\tdomainNumber 0",
            "PARENT_DATA_SET": f"grandmasterIdentity {OWN}\n\t\tgm.ClockClass 248",
            "PORT_DATA_SET": "portState MASTER\n\t\tlogAnnounceInterval 1",
            "TIME_STATUS_NP": f"gmPresent false\n\t\tgmIdentity {OWN}",
            "PORT_STATS_NP": f"portIdentity {OWN}-1\n\t\trx_Sync 0\n\t\trx_Announce {self.rx}\n\t\ttx_Announce 40",
        }.get(dataset, "")
        if not out or (dataset == "PORT_STATS_NP" and not self.stats):
            return {}
        return ptp.parse_pmc_output(f"sending: GET {dataset}\n\t{OWN}-1 seq 0 RESPONSE MANAGEMENT {dataset} \n\t\t{out}\n")

    def restart(self):
        self.rx = 0
        self.identity = "svc:200:2"
        self.write(*START)


class ForeignGrandmasterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1000.0
        self.cfg = dict(settings.values(), ptp_enable=True, ptp_interface="eth0", ptp_mode="master")
        self.daemon = Ptp4l(Path(tmp.name) / "ptp4l.log")
        for patch in (mock.patch.object(ptp, "_cfg", side_effect=lambda: self.cfg),
                      mock.patch.object(ptp, "_CACHE_TTL", 0.0),
                      mock.patch.object(ptp, "PTP4L_LOG", str(self.daemon.log)),
                      mock.patch.object(ptp, "_query", side_effect=self.daemon.query),
                      mock.patch.object(ptp, "_ptp4l_identity", side_effect=lambda: self.daemon.identity),
                      mock.patch.object(ptp.time, "monotonic", side_effect=lambda: self.now)):
            patch.start()
            self.addCleanup(patch.stop)
        for clean in (ptp._foreign_reset, ptp._CACHE.clear):
            clean()
            self.addCleanup(clean)
        self.events = []
        self.watch = statewatch.StateWatcher(lambda *a, **k: self.events.append(a), clock=lambda: self.now)

    def run_for(self, seconds, announces=0, starting=False):
        """Alle 10 s ein Messpunkt wie in server.ptp_track; announces: empfangene Nachrichten je Messpunkt."""
        for _ in range(int(seconds / 10)):
            self.now += 10
            self.daemon.rx += announces
            status = ptp.status()
            self.watch.ptp({**status, **ptp.foreign_state()}, 0, self.cfg["ptp_mode"] == "master", starting)

    def levels(self):
        return [e[1] for e in self.events]

    def test_one_warning_and_one_resolved(self):
        self.run_for(60)
        self.assertEqual(self.watch.ptp_foreign(), {"gm": None})
        self.daemon.write(HEARD)
        self.run_for(600, announces=5)
        self.assertEqual(self.levels(), ["warn"])
        kind, _level, title, data = self.events[0]
        self.assertEqual(kind, "ptp")
        self.assertRegex(title, r"^Im Netz sendet noch ein PTP-Grandmaster \(GM-[0-9a-f]{6}\)\. Geräte können ihm folgen\.$")
        self.assertEqual(self.watch.ptp_foreign(), {"gm": data["gm"]})
        self.run_for(280)
        self.assertEqual(self.levels(), ["warn"])
        self.run_for(1200)
        self.assertEqual(self.levels(), ["warn", "info"])
        self.assertEqual(self.watch.ptp_foreign(), {"gm": None})
        for event in self.events:
            text = event[2] + json.dumps(event[3])
            self.assertIsNone(CLOCK_ID.search(text))
            self.assertNotIn(FOREIGN.replace(".", ""), re.sub(r"[.:-]", "", text))
        router = notify.ChannelRouter({"min_level": "warn", "kinds": [], "debounce_min": 15, "resolved": True},
                                      clock=lambda: 0.0, wall=lambda: 1000.0)
        sent = [m for i, (k, lv, t, d) in enumerate(self.events)
                for m in router.offer({"id": i, "kind": k, "level": lv, "title": t, "data": d, "t": 1000.0 + i})]
        self.assertEqual([bool(m.get("resolved")) for m in sent], [False, True])

    def test_warns_only_after_three_rises(self):
        self.daemon.write(HEARD)
        self.run_for(30, announces=5)     # erster Wert ist der Ausgangspunkt, danach zwei Anstiege
        self.assertEqual(self.events, [])
        self.run_for(10, announces=5)
        self.assertEqual(self.levels(), ["warn"])

    def test_single_announce_is_quiet(self):
        self.daemon.write(HEARD)
        self.run_for(20)
        self.run_for(10, announces=1)
        self.run_for(600)
        self.assertEqual(self.events, [])

    def test_other_domain_only(self):
        self.run_for(1800, announces=5)   # Zähler steigt, aber keine Logzeile
        self.assertEqual(self.events, [])
        self.assertEqual(self.watch.ptp_foreign(), {"gm": None})

    def test_ident_survives_log_rotation(self):
        self.daemon.write(HEARD)
        self.run_for(10)
        self.daemon.log.write_text("ptp4l[900.0]: rms 5 max 9 freq -1 +/- 1\n", encoding="utf-8")
        self.run_for(60, announces=5)
        self.assertEqual(self.levels(), ["warn"])

    def test_own_ident_is_not_foreign(self):
        self.daemon.write(HEARD.replace(FOREIGN, OWN))
        self.run_for(600, announces=5)
        self.assertEqual(self.events, [])

    def test_restart_forgets_ident(self):
        self.daemon.write(HEARD)
        self.run_for(20)
        self.daemon.restart()
        self.run_for(1200, announces=5)   # nach dem Neustart nur noch eine andere Domain
        self.assertEqual(self.events, [])

    def test_restart_while_open_keeps_one_warning(self):
        self.daemon.write(HEARD)
        self.run_for(100, announces=5)
        self.daemon.restart()
        self.run_for(50, announces=0, starting=True)
        self.daemon.write(HEARD)
        self.run_for(600, announces=5)
        self.assertEqual(self.levels(), ["warn"])
        self.run_for(600)
        self.assertEqual(self.levels(), ["warn", "info"])

    def test_restart_while_open_and_other_domain_goes_on(self):
        self.daemon.write(HEARD)
        self.run_for(100, announces=5)
        self.daemon.restart()
        self.run_for(900, announces=5)
        self.assertEqual(self.levels(), ["warn", "info"])

    def test_starting_is_not_counted(self):
        self.daemon.write(HEARD)
        self.run_for(300, announces=5, starting=True)
        self.assertEqual(self.events, [])

    def test_role_change_and_ptp_off_close_quietly(self):
        for change in ({"ptp_mode": "slave"}, {"ptp_enable": False}):
            with self.subTest(change=change):
                self.events.clear()
                self.cfg = dict(self.cfg, ptp_enable=True, ptp_mode="master")
                self.daemon.write(HEARD)
                self.run_for(100, announces=5)
                self.assertEqual(self.levels(), ["warn"])
                self.cfg = dict(self.cfg, **change)
                self.daemon.asked.clear()
                self.run_for(600, announces=5)
                self.assertEqual(self.levels(), ["warn", "info"])
                self.assertIs(self.events[1][3]["notify"], False)
                self.assertNotIn("PORT_STATS_NP", self.daemon.asked)   # nur in der Rolle Grandmaster
                self.assertEqual(ptp.foreign_state(), {})

    def test_without_counter_nothing_changes(self):
        self.daemon.stats = False
        self.daemon.write(HEARD)
        self.run_for(1200, announces=5)
        self.assertEqual(self.events, [])
        self.assertIsNone(self.watch.ptp_foreign())
        self.assertTrue(ptp.status()["running"])

    def test_cached_status_is_no_second_query(self):
        self.daemon.write(HEARD)
        self.run_for(20, announces=5)
        state = {**ptp.status(), **ptp.foreign_state()}
        for _ in range(100):
            self.now += 10
            self.watch.ptp(state, 0, True)
        self.assertEqual(self.events, [])

    def test_ident_not_in_status(self):
        self.daemon.write(HEARD)
        self.run_for(100, announces=5)
        status = ptp.status()
        self.assertNotIn(FOREIGN, json.dumps({k: v for k, v in status.items() if k != "log"}))
        with mock.patch.object(server, "STATE_WATCH", self.watch):
            public = server.ptp_public(self.cfg)
            self.assertRegex(public["foreign_gm"]["gm"], r"^GM-[0-9a-f]{6}$")
            self.cfg = dict(self.cfg, ptp_mode="slave")
            self.assertNotIn("foreign_gm", server.ptp_public(self.cfg))


if __name__ == "__main__":
    unittest.main()
