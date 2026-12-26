"""Eigene Geräte regelmäßig prüfen (1.16): Eingaben, Zielschutz, NTP- und chronyc-Abfrage, Ereignisse, Thread,
Metriken, Diagnosepaket und API. NTP gegen tests/fake_ntp.py, chrony mit einem erfundenen chronyc."""

import base64
import http.client
import json
import os
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402
from fake_ntp import FakeNtp  # noqa: E402

import apikeys  # noqa: E402
import backup  # noqa: E402
import clientinfo  # noqa: E402
import diagnostics  # noqa: E402
import egress  # noqa: E402
import events  # noqa: E402
import notify  # noqa: E402
import opsmetrics  # noqa: E402
import owndevices  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

LOOPBACK = {"OUTBOUND_TARGETS": "loopback"}
OWN_IP = "192.168.1.10"


class NoNetwork:
    """Socket-Attrappe: jeder Versuch einer Verbindung, eines Pakets oder einer DNS-Abfrage wird gezählt."""

    def __init__(self):
        self.calls = []

    def _deny(self, name):
        def fn(*args, **kwargs):
            self.calls.append(name)
            raise OSError("Netz in diesem Test verboten")
        return fn

    def __enter__(self):
        self.patches = [mock.patch.object(socket, "socket", side_effect=self._deny("socket")),
                        mock.patch.object(socket, "create_connection", side_effect=self._deny("create_connection")),
                        mock.patch.object(socket, "getaddrinfo", side_effect=self._deny("getaddrinfo")),
                        mock.patch.object(owndevices.subprocess, "run", side_effect=self._deny("chronyc"))]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


class DataDirMixin:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(settings, "DATA_DIR", self.tmp.name),
                        mock.patch.object(settings, "SETTINGS_FILE", os.path.join(self.tmp.name, "settings.json")),
                        mock.patch.object(owndevices, "POLLER", None),
                        mock.patch.object(owndevices, "_THREAD", None),
                        mock.patch.object(owndevices, "_STOP", threading.Event())]
        for p in self.patches:
            p.start()
        owndevices._READY["db"] = None
        owndevices._OWN.update(t=None, set=frozenset())

    def tearDown(self):
        owndevices._STOP.set()
        thread = owndevices._THREAD
        if thread is not None:
            thread.join(5)
        for p in reversed(self.patches):
            p.stop()
        store.close_all()
        owndevices._READY["db"] = None
        owndevices._OWN.update(t=None, set=frozenset())
        self.tmp.cleanup()


def fake_chronyc(directory: str, ref: str = OWN_IP, offset: str = "0.000250", fail: bool = False) -> str:
    """Erfundenes chronyc als ausführbare Datei: schreibt seine Argumente mit und antwortet wie ein Gerät, das ref
    folgt. fail=True: „506 Cannot talk to daemon“."""
    log = os.path.join(directory, "chronyc-args.txt")
    hexref = "".join(f"{int(p):02X}" for p in ref.split("."))
    script = os.path.join(directory, "chronyc")
    body = f'''#!{sys.executable}
import sys
with open({log!r}, "a", encoding="utf-8") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\\n")
if {fail!r}:
    print("506 Cannot talk to daemon", file=sys.stderr)
    sys.exit(1)
cmd = sys.argv[-1]
if cmd == "tracking":
    print("{hexref},{ref},3,1796000000.0,{offset},0.0002,0.0003,-3.1,0.0,0.05,0.0005,0.0002,128.0,Normal")
elif cmd == "sources":
    print("^,*,{ref},2,7,377,40,0.000180,0.000170,0.0004")
    print("^,-,192.168.1.11,2,7,377,40,0.000900,0.000800,0.0004")
else:
    sys.exit(2)
'''
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(body)
    os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
    return script


class ValidateTest(unittest.TestCase):
    def test_private_addresses_and_names(self):
        self.assertEqual(owndevices.clean_address("192.168.1.20", {}), "192.168.1.20")
        self.assertEqual(owndevices.clean_address(" fd00::1 ", {}), "fd00::1")
        self.assertEqual(owndevices.clean_address("100.100.1.2", {}), "100.100.1.2")   # VPN (CGNAT)
        self.assertEqual(owndevices.clean_address("NAS.fritz.box.", {}), "nas.fritz.box")

    def test_public_metadata_and_loopback_rejected(self):
        for bad in ("93.184.216.34", "2a00:1450::1", "169.254.169.254", "fe80::1",
                    "0.0.0.0", "224.0.0.1", "127.0.0.1", "127.1", "localhost", "::1", "100.100.100.200"):
            with self.subTest(bad=bad), self.assertRaises(owndevices.DeviceError):
                owndevices.clean_address(bad, {})
        with self.assertRaises(owndevices.DeviceError) as ctx:
            owndevices.clean_address("169.254.169.254", {})
        self.assertEqual(ctx.exception.code, "NETGUARD_BLOCKED")
        with self.assertRaises(owndevices.DeviceError) as ctx:
            owndevices.clean_address("93.184.216.34", {})
        self.assertEqual(str(ctx.exception), "ntp-gui prüft nur Geräte im eigenen Netz (privat oder VPN).")

    def test_loopback_only_with_permission(self):
        self.assertEqual(owndevices.clean_address("127.0.0.1", LOOPBACK), "127.0.0.1")
        with self.assertRaises(owndevices.DeviceError):
            owndevices.clean_address("169.254.169.254", LOOPBACK)

    def test_public_only_mode_allows_nothing(self):
        with self.assertRaises(owndevices.DeviceError):
            owndevices.clean_address("192.168.1.20", {"OUTBOUND_TARGETS": "public"})

    def test_malformed(self):
        for bad in ("", " ", "a" * 300, "nas fritz", "nas:123", "http://nas", "x‮", "fe80::1%eth0", None,
                    "-nas", "a..b"):
            with self.subTest(bad=bad), self.assertRaises(owndevices.DeviceError):
                owndevices.clean_address(bad, {})

    def test_fields(self):
        clean = owndevices.validate({"name": "  Router  Keller ", "address": "192.168.1.1"}, env={})
        self.assertEqual(clean, {"name": "Router Keller", "address": "192.168.1.1", "kind": "ntp", "interval_s": 64,
                                 "tolerance_ms": 10.0, "expect_follow": True})
        clean = owndevices.validate({"name": "Pi", "address": "192.168.1.2", "kind": "chrony", "tolerance_ms": "2,5"},
                                    env={})
        self.assertEqual((clean["interval_s"], clean["tolerance_ms"]), (300, 2.5))
        for bad in ({"name": "", "address": "192.168.1.2"}, {"name": "x" * 65, "address": "192.168.1.2"},
                    {"name": "a\x00b", "address": "192.168.1.2"}, {"name": "a", "address": "192.168.1.2", "kind": "ssh"},
                    {"name": "a", "address": "192.168.1.2", "interval_s": 10},
                    {"name": "a", "address": "192.168.1.2", "kind": "chrony", "interval_s": 120},
                    {"name": "a", "address": "192.168.1.2", "tolerance_ms": "nan"},
                    {"name": "a", "address": "192.168.1.2", "tolerance_ms": True},
                    {"name": "a", "address": "192.168.1.2", "expect_follow": "false"},
                    {"name": "a", "address": "192.168.1.2", "expect_follow": "nein"},
                    {"name": "a", "address": "192.168.1.2", "expect_follow": None},
                    {"name": "a", "address": "192.168.1.2", "expect_follow": 0}, []):
            with self.subTest(bad=bad), self.assertRaises(owndevices.DeviceError):
                owndevices.validate(bad, env={})

    def test_expect_follow_strict(self):
        self.assertFalse(owndevices.validate({"name": "a", "address": "192.168.1.2", "expect_follow": False},
                                             env={})["expect_follow"])
        kept = owndevices.validate({"name": "b"}, existing={"name": "a", "address": "192.168.1.2",
                                                            "expect_follow": False}, env={})
        self.assertFalse(kept["expect_follow"])

    def test_trailing_dot_does_not_bypass_target_check(self):
        for bad in ("169.254.169.254.", "8.8.8.8.", "127.0.0.1.", "localhost.", "0x7f.1.", "."):
            with self.subTest(bad=bad), self.assertRaises(owndevices.DeviceError):
                owndevices.clean_address(bad, {})
        self.assertEqual(owndevices.clean_address("192.168.1.20.", {}), "192.168.1.20")
        with self.assertRaises(owndevices.DeviceError):
            owndevices.clean_address("nas.fritz.box..", {})

    def test_server_ip(self):
        self.assertEqual(owndevices.clean_server_ip("", {}), "")
        self.assertEqual(owndevices.clean_server_ip(" 192.168.1.10 ", {}), "192.168.1.10")
        self.assertEqual(owndevices.clean_server_ip("100.100.1.2", {}), "100.100.1.2")   # VPN
        self.assertEqual(owndevices.clean_server_ip("fd00::10", {}), "fd00::10")
        for bad in ("zeit.fritz.box", "192.168.1.300", "1.2.3.4/24", "169.254.169.254", "fe80::1", "8.8.8.8",
                    "2a00:1450::1", "224.0.0.1", "0.0.0.0", "::", "255.255.255.255", "127.0.0.1"):
            with self.subTest(bad=bad), self.assertRaises(owndevices.DeviceError):
                owndevices.clean_server_ip(bad, {})
        self.assertEqual(owndevices.clean_server_ip("127.0.0.1", LOOPBACK), "127.0.0.1")
        self.assertEqual(owndevices.clean_server_ip("8.8.8.8", {"OUTBOUND_TARGETS": "public"}), "8.8.8.8")
        with self.assertRaises(owndevices.DeviceError):
            owndevices.clean_server_ip("169.254.169.254", {"OUTBOUND_TARGETS": "public"})


class TargetTest(unittest.TestCase):
    """Namen werden aufgelöst und die Adresse NACH der Auflösung geprüft – gesperrt heißt: kein Paket."""

    def test_name_resolving_to_metadata_or_public_is_blocked(self):
        for answer, text in (([owndevices.netguard.parse("169.254.169.254")], "gesperrt"),
                             ([owndevices.netguard.parse("93.184.216.34")], "öffentliche"),
                             ([], "nicht auflösen")):
            with self.subTest(answer=answer), NoNetwork() as net, self.assertRaises(owndevices.CheckError) as ctx:
                owndevices.pick_target("nas.fritz.box", lambda _host, a=answer: a)
            self.assertIn(text, str(ctx.exception))
            self.assertEqual(net.calls, [])

    def test_first_allowed_address(self):
        answer = [owndevices.netguard.parse("93.184.216.34"), owndevices.netguard.parse("192.168.1.5")]
        self.assertEqual(str(owndevices.pick_target("nas", lambda _h: answer)), "192.168.1.5")

    def test_poller_sends_nothing_to_blocked_targets(self):
        sent = []
        poll = owndevices.Poller(load=lambda: [], resolver=lambda _h: [owndevices.netguard.parse("169.254.169.254")],
                                 ntp=lambda ip: sent.append(ip), chronyc=lambda ip: sent.append(ip), own=frozenset,
                                 emit=lambda *a: None, save=lambda *a: None)
        res = poll.check({"id": "aaaaaaaaaa", "slot": 1, "name": "x", "address": "meta.example", "kind": "ntp",
                          "interval_s": 64, "tolerance_ms": 10.0, "expect_follow": True})
        self.assertEqual(res["state"], "error")
        self.assertEqual(sent, [])

    def test_egress_fixed_form(self):
        ip = owndevices.netguard.parse("192.168.1.5")
        self.assertIn("devices", egress.PURPOSES)
        self.assertEqual(egress.device_check_target(ip, "ntp"), ("192.168.1.5", 123))
        self.assertEqual(egress.device_check_target(ip, "chronyc", command="sources"), ("192.168.1.5", 323))
        for args, kwargs in (((ip, "chronyc"), {"command": "settime"}), ((ip, "ssh"), {}), (("192.168.1.5", "ntp"), {}),
                             ((owndevices.netguard.parse("8.8.8.8"), "ntp"), {}),
                             ((owndevices.netguard.parse("127.0.0.1"), "ntp"), {}),
                             ((owndevices.netguard.parse("2002:c0a8:105::1"), "ntp"), {})):
            with self.subTest(args=args), self.assertRaises(egress.DeviceRejected):
                egress.device_check_target(*args, **kwargs)


class RefidTest(unittest.TestCase):
    def test_views_and_follow(self):
        own = frozenset({OWN_IP, "fd00::10"})
        self.assertEqual(owndevices.refid_view("47505300", 1)["refid"], "GPS")
        self.assertEqual(owndevices.refid_view("C0A8010A", 2), {"refid": OWN_IP, "refid_ip": OWN_IP})
        self.assertTrue(owndevices.follows_ntp("C0A8010A", 3, own))
        self.assertFalse(owndevices.follows_ntp("C0A80163", 3, own))
        self.assertFalse(owndevices.follows_ntp("47505300", 1, own))
        self.assertIsNone(owndevices.follows_ntp("C0A8010A", 3, frozenset()))
        self.assertIsNone(owndevices.follows_ntp("zz", 3, own))
        v6 = owndevices._ipv6_refids({"fd00::10"}).pop()
        self.assertTrue(owndevices.follows_ntp(v6, 2, own))

    def test_parse_server_reply_carries_refid(self):
        nonce = b"12345678"
        with FakeNtp(refid=socket.inet_aton(OWN_IP)) as ntp:
            reply = clientinfo.ntp_query("127.0.0.1", ntp.port, timeout=5.0)
        self.assertEqual(reply["refid"], "C0A8010A")
        packet = bytes([0x24, 2, 6, 0xEC]) + bytes(8) + b"\x0a\x00\x00\x01" + bytes(8) + nonce + bytes(16)
        self.assertEqual(clientinfo.parse_server_reply(packet, nonce)["refid"], "0A000001")


def device(address="127.0.0.1", kind="ntp", **extra):
    return {"id": "abcdefabcd", "slot": 3, "name": "Router Keller", "address": address, "kind": kind,
            "interval_s": 64, "tolerance_ms": 10.0, "expect_follow": True, **extra}


class NtpCheckTest(unittest.TestCase):
    """Echte Abfrage (Modus 3) gegen den Fake-NTP-Server: Werte erscheinen; Gerät weg → genau ein Ereignis."""

    def setUp(self):
        self.events = []
        self.samples = []
        self.env = mock.patch.dict(os.environ, LOOPBACK)
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def poller(self, own=frozenset({OWN_IP}), pinned=True):
        return owndevices.Poller(load=lambda: [], own=lambda: own, emit=lambda *a: self.events.append(a),
                                 save=lambda *a: self.samples.append(a), pinned=lambda: pinned)

    def test_values_appear(self):
        with FakeNtp(offset=0.005, refid=socket.inet_aton(OWN_IP)) as ntp, \
                mock.patch.dict(os.environ, {owndevices.NTP_PORT_ENV: str(ntp.port)}):
            res = self.poller().check(device())
        self.assertEqual(res["state"], "ok", res)
        self.assertAlmostEqual(res["offset_s"], 0.005, delta=0.003)
        self.assertEqual(res["stratum"], 2)
        self.assertEqual(res["refid"], OWN_IP)
        self.assertTrue(res["follows"])
        self.assertEqual(len(self.samples), 1)
        self.assertEqual(self.events, [])

    def test_device_gone_one_event_then_resolved(self):
        poll = self.poller()
        dev = device()
        with FakeNtp(refid=socket.inet_aton(OWN_IP)) as ntp, \
                mock.patch.dict(os.environ, {owndevices.NTP_PORT_ENV: str(ntp.port)}):
            port = ntp.port
            self.assertEqual(poll.check(dev)["state"], "ok")
        with mock.patch.dict(os.environ, {owndevices.NTP_PORT_ENV: str(port)}), \
                mock.patch.object(owndevices, "NTP_TIMEOUT", 0.3):
            for _ in range(owndevices.CONFIRM + 3):
                self.assertEqual(poll.check(dev)["state"], "error")
        down = [e for e in self.events if e[3]["subject"] == "abcdefabcd:down"]
        self.assertEqual(len(down), 1, self.events)
        self.assertEqual(down[0][:3], ("device", "warn", "Eigenes Gerät d3 nicht erreichbar"))
        self.assertTrue(poll.status_of(dev["id"])["alarms"]["down"])
        with FakeNtp(refid=socket.inet_aton(OWN_IP), port=port) as ntp, \
                mock.patch.dict(os.environ, {owndevices.NTP_PORT_ENV: str(ntp.port)}):
            poll.check(dev)
            poll.check(dev)
        down = [e for e in self.events if e[3]["subject"] == "abcdefabcd:down"]
        self.assertEqual([e[1] for e in down], ["warn", "info"])
        self.assertIn("behoben", down[1][2])
        self.assertTrue(down[1][3]["resolves"])
        for event in self.events:
            self.assertNotIn("Router", event[2])
            self.assertNotIn("127.0.0.1", json.dumps(event))
        self.assertIn("device", events.KINDS)
        self.assertIn("device", notify.RESOLVING_KINDS)

    def test_offset_and_follow_events(self):
        poll = self.poller()
        dev = device(tolerance_ms=1.0)
        with FakeNtp(offset=0.05, refid=socket.inet_aton("192.168.1.99")) as ntp, \
                mock.patch.dict(os.environ, {owndevices.NTP_PORT_ENV: str(ntp.port)}):
            for _ in range(3):
                poll.check(dev)
            ntp.offset, ntp.refid = 0.0, socket.inet_aton(OWN_IP)
            for _ in range(3):
                poll.check(dev)
        titles = [(e[1], e[2]) for e in self.events]
        self.assertEqual(len([t for t in titles if "Abweichung über Toleranz" in t[1]]), 1, titles)
        self.assertEqual(len([t for t in titles if t[1].endswith("folgt nicht ntp-gui")]), 1, titles)
        self.assertEqual(len([t for t in titles if "wieder innerhalb" in t[1]]), 1, titles)
        self.assertEqual(len([t for t in titles if "folgt wieder ntp-gui" in t[1]]), 1, titles)

    def test_without_server_ip_no_foreign_alarm(self):
        """Nur Interface-Adressen bekannt (Bridge-Netz): „folgt nicht“ ist unbekannt, keine Warnung; „folgt“ bleibt."""
        poll = self.poller(own=frozenset({"172.18.0.5"}), pinned=False)
        with FakeNtp(refid=socket.inet_aton(OWN_IP)) as ntp, \
                mock.patch.dict(os.environ, {owndevices.NTP_PORT_ENV: str(ntp.port)}):
            for _ in range(3):
                res = poll.check(device())
            self.assertIsNone(res["follows"])
            ntp.refid = socket.inet_aton("172.18.0.5")
            self.assertTrue(poll.check(device())["follows"])
        self.assertEqual(self.events, [])

    def test_no_follow_alarm_when_not_expected(self):
        poll = self.poller()
        with FakeNtp(refid=socket.inet_aton("192.168.1.99")) as ntp, \
                mock.patch.dict(os.environ, {owndevices.NTP_PORT_ENV: str(ntp.port)}):
            for _ in range(3):
                res = poll.check(device(expect_follow=False))
        self.assertFalse(res["follows"])
        self.assertEqual(self.events, [])

    def test_unsynced_answer(self):
        poll = self.poller()
        with FakeNtp(stratum=0) as ntp, mock.patch.dict(os.environ, {owndevices.NTP_PORT_ENV: str(ntp.port)}):
            for _ in range(2):
                res = poll.check(device())
        self.assertEqual(res["state"], "unsynced")
        self.assertEqual([e[2] for e in self.events], ["Eigenes Gerät d3 hat keine gültige Zeit"])


class ChronyCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, LOOPBACK)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_values_from_fake_chronyc(self):
        script = fake_chronyc(self.tmp.name)
        events_seen = []
        poll = owndevices.Poller(load=lambda: [], own=lambda: frozenset({OWN_IP}),
                                 emit=lambda *a: events_seen.append(a), save=lambda *a: None)
        with mock.patch.dict(os.environ, {"NTPGUI_CHRONYC": script}):
            res = poll.check(device(kind="chrony", interval_s=300))
        self.assertEqual(res["state"], "ok", res)
        self.assertAlmostEqual(res["offset_s"], 0.00025)
        self.assertEqual(res["stratum"], 3)
        self.assertEqual(res["refid"], OWN_IP)
        self.assertTrue(res["follows"])
        self.assertEqual([s["state"] for s in res["sources"]], ["*", "-"])
        with open(os.path.join(self.tmp.name, "chronyc-args.txt"), encoding="utf-8") as fh:
            calls = fh.read().split("\n")[:-1]
        # nur lesende Befehle, immer an die geprüfte IP, ohne Namensauflösung
        self.assertEqual(calls, ["-h 127.0.0.1 -c -n tracking", "-h 127.0.0.1 -c -n sources"])

    def test_foreign_source_and_failure(self):
        script = fake_chronyc(self.tmp.name, ref="192.168.1.99")
        poll = owndevices.Poller(load=lambda: [], own=lambda: frozenset({OWN_IP}), emit=lambda *a: None,
                                 save=lambda *a: None)
        with mock.patch.dict(os.environ, {"NTPGUI_CHRONYC": script}):
            self.assertFalse(poll.check(device(kind="chrony"))["follows"])
        script = fake_chronyc(self.tmp.name, fail=True)
        with mock.patch.dict(os.environ, {"NTPGUI_CHRONYC": script}):
            res = poll.check(device(kind="chrony"))
        self.assertEqual(res["state"], "error")
        self.assertIn("UDP-Port 323", res["error"])

    def test_strict_answers(self):
        ip = owndevices.netguard.parse("127.0.0.1")
        for tracking in ("", "kaputt", "XYZ,1.2.3.4,3,0,0.1", "C0A8010A,x,99,0,0.1,0,0,0,0,0,0,0,0,Normal",
                         "C0A8010A,x,3,0,nan,0,0,0,0,0,0,0,0,Normal"):
            with self.subTest(tracking=tracking), self.assertRaises(owndevices.CheckError):
                owndevices.check_chrony(ip, lambda _a, cmd, t=tracking: t if cmd == "tracking" else "")
        many = "\n".join(f"^,-,10.0.0.{i},2,6,377,1,0.0,0.0,0.0" for i in range(owndevices.MAX_SOURCES + 1))
        good = "C0A8010A,192.168.1.10,3,0,0.0001,0,0,0,0,0,0,0,0,Normal"
        with self.assertRaises(owndevices.CheckError):
            owndevices.check_chrony(ip, lambda _a, cmd: good if cmd == "tracking" else many)
        unsynced = "00000000,,0,0,0.0,0,0,0,0,0,0,0,0,Not synchronised"
        with self.assertRaises(owndevices.UnsyncedError):
            owndevices.check_chrony(ip, lambda _a, cmd: unsynced if cmd == "tracking" else "")

    def test_snippet(self):
        text = owndevices.snippet("192.168.1.20", OWN_IP)
        self.assertIn("bindcmdaddress 192.168.1.20", text)
        self.assertIn(f"cmdallow {OWN_IP}", text)
        # Der Block kommt so in chrony.conf: jede Zeile ist Kommentar, leer oder eine chrony-Direktive
        for snip in (text, owndevices.snippet("pi.fritz.box", ""), owndevices.snippet("fd00::20", "fd00::10")):
            for line in snip.splitlines():
                if line.strip() and not line.lstrip().startswith("#"):
                    self.assertIn(line.split()[0], ("bindcmdaddress", "cmdallow"), line)
            self.assertNotIn("sudo", snip)
            self.assertNotIn("systemctl", snip)
        shell = owndevices.snippet_shell("192.168.1.20", OWN_IP)
        self.assertIn("systemctl restart chrony", shell)
        self.assertIn("chronyc -h 192.168.1.20 tracking", shell)
        self.assertIn("cmdallow <IP-dieser-Instanz>", owndevices.snippet("pi.fritz.box", ""))
        self.assertIn("bindcmdaddress <IP-des-Geräts>", owndevices.snippet("pi.fritz.box", ""))


class SchedulingTest(unittest.TestCase):
    def test_one_check_per_tick_and_min_interval(self):
        clock = [1000.0]
        checked = []
        devs = [device(address=f"192.168.1.{i}") | {"id": f"{i:010d}", "slot": i} for i in range(1, 4)]
        poll = owndevices.Poller(load=lambda: devs, clock=lambda: clock[0], wall=lambda: 1_800_000_000.0,
                                 own=frozenset, emit=lambda *a: None, save=lambda *a: None)
        poll.check = lambda dev: checked.append((clock[0], dev["id"]))
        with mock.patch.object(owndevices, "prune", return_value=0):
            for _ in range(400):
                poll.tick()
                clock[0] += 1.0
        per_device = {}
        for t, dev_id in checked:
            per_device.setdefault(dev_id, []).append(t)
        for times in per_device.values():
            gaps = [b - a for a, b in zip(times, times[1:])]
            self.assertTrue(gaps and min(gaps) >= owndevices.NTP_MIN_INTERVAL, gaps)
        self.assertEqual(len({t for t, _ in checked}), len(checked))   # nie zwei in einem Takt


class StoreAndThreadTest(DataDirMixin, unittest.TestCase):
    def test_without_entries_no_thread_and_no_packets(self):
        with NoNetwork() as net:
            self.assertFalse(owndevices.start())
            owndevices.save_config({"enabled": True})
            self.assertFalse(owndevices.ensure_running())
            self.assertEqual(owndevices.poller().tick(), 0)
            payload = owndevices.api_payload()
            time.sleep(0.2)
        self.assertEqual(net.calls, [])
        self.assertFalse(payload["running"])
        self.assertEqual(payload["devices"], [])
        self.assertNotIn("owndevices", [t.name for t in threading.enumerate()])

    def test_default_off_no_thread_even_with_entry(self):
        with NoNetwork() as net, mock.patch.dict(os.environ, LOOPBACK):
            owndevices.save_device({"name": "Router", "address": "127.0.0.1"})
            self.assertFalse(owndevices.enabled())
            self.assertFalse(owndevices.running())
            time.sleep(0.2)
        self.assertEqual(net.calls, [])

    def test_thread_runs_only_when_on_and_with_entry(self):
        with FakeNtp(offset=0.002) as ntp, \
                mock.patch.dict(os.environ, {**LOOPBACK, owndevices.NTP_PORT_ENV: str(ntp.port)}), \
                mock.patch.object(owndevices, "TICK", 0.05):
            entry = owndevices.save_device({"name": "Router", "address": "127.0.0.1"})
            self.assertEqual(entry["alias"], "d1")
            self.assertFalse(owndevices.running())
            owndevices.save_config({"enabled": True})
            self.assertTrue(owndevices.running())
            for _ in range(100):
                if owndevices.poller().status_of(entry["id"])["state"] == "ok":
                    break
                time.sleep(0.05)
            st = owndevices.poller().status_of(entry["id"])
            self.assertEqual(st["state"], "ok", st)
            payload = owndevices.api_payload()
            self.assertEqual(len(payload["devices"][0]["history"]), 1)
            thread = owndevices._THREAD
            owndevices.save_config({"enabled": False})
            thread.join(3)
            self.assertFalse(thread.is_alive())
        self.assertNotIn("owndevices", [t.name for t in threading.enumerate()])

    def test_limit_slots_and_delete(self):
        with mock.patch.object(owndevices, "ensure_running", return_value=False):
            for i in range(owndevices.MAX_DEVICES):
                entry = owndevices.save_device({"name": f"Gerät {i}", "address": f"10.0.{i // 200}.{i % 200 + 1}"})
            self.assertEqual(entry["alias"], "d64")
            with self.assertRaises(owndevices.DeviceError):
                owndevices.save_device({"name": "zu viel", "address": "10.9.9.9"})
            first = owndevices.list_raw()[0]
            self.assertTrue(owndevices.delete_device(first["id"]))
            again = owndevices.save_device({"name": "neu", "address": "10.9.9.9"})
            self.assertEqual(again["alias"], "d1")
            self.assertFalse(owndevices.delete_device("../../x"))
            with self.assertRaises(owndevices.DeviceError):
                owndevices.save_device({"id": "0123456789", "name": "x"})

    def test_history_retention(self):
        with mock.patch.object(owndevices, "ensure_running", return_value=False):
            entry = owndevices.save_device({"name": "NAS", "address": "192.168.1.20"})
        now = 1_800_000_000.0
        for age in (8 * 86400, 2 * 86400, 3600, 60):
            owndevices._store_sample(entry["id"], now - age, 0.001, True)
        owndevices._store_sample(entry["id"], now - 30, None, False)
        self.assertEqual(len(owndevices.history_of(entry["id"], 86400, now=now)), 3)
        self.assertEqual(owndevices.history_of(entry["id"], 86400, now=now)[-1][1], None)
        self.assertEqual(len(owndevices.history_of(entry["id"], 7 * 86400, now=now)), 4)
        owndevices.prune(now)
        self.assertEqual(len(owndevices.history_of(entry["id"], 30 * 86400, now=now)), 4)
        owndevices.delete_device(entry["id"])
        self.assertEqual(store.query("SELECT count(*) FROM own_device_samples")[0][0], 0)

    def test_history_ignores_future_and_condenses_in_sql(self):
        with mock.patch.object(owndevices, "ensure_running", return_value=False):
            entry = owndevices.save_device({"name": "NAS", "address": "192.168.1.20"})
        now = 1_800_000_000.0
        owndevices._store_sample(entry["id"], now - 60, 0.001, True)
        owndevices._store_sample(entry["id"], now + 86400 * 365, 0.001, True)   # Uhrsprung beim Start
        hist = owndevices.history_of(entry["id"], 86400, now=now)
        self.assertEqual(hist, [[round(now - 60), 0.001]])
        owndevices.prune(now)
        self.assertEqual(store.query("SELECT count(*) FROM own_device_samples")[0][0], 1)
        # Viele Proben: höchstens HISTORY_POINTS Punkte, Ausreißer (mit Vorzeichen) bleibt sichtbar, Lücke = None
        rows = []
        for n in range(3000):
            t = now - 86400 + 1 + n * 28.0
            ok = not 1000 <= n < 1100
            rows.append((entry["id"], t, 0.0005 if ok else None, 1 if ok else 0))
        rows[2000] = (entry["id"], rows[2000][1], -0.25, 1)
        with store.transaction() as conn:
            conn.executemany("INSERT INTO own_device_samples(id, t, offset, ok) VALUES (?, ?, ?, ?)", rows)
        hist = owndevices.history_of(entry["id"], 86400, now=now)
        self.assertLessEqual(len(hist), owndevices.HISTORY_POINTS)
        self.assertGreater(len(hist), owndevices.HISTORY_POINTS // 2)
        self.assertIn(-0.25, [p[1] for p in hist])
        self.assertIn(None, [p[1] for p in hist])
        self.assertEqual([p[0] for p in hist], sorted(p[0] for p in hist))
        self.assertTrue(all(p[0] <= now + owndevices.FUTURE_SLACK for p in hist))

    def test_condensed_history_cached_until_delete(self):
        with mock.patch.object(owndevices, "ensure_running", return_value=False):
            entry = owndevices.save_device({"name": "NAS", "address": "192.168.1.20"})
        now = time.time()
        rows = [(entry["id"], now - 3000 * 20 + n * 20, 0.001, 1) for n in range(3000)]
        with store.transaction() as conn:
            conn.executemany("INSERT INTO own_device_samples(id, t, offset, ok) VALUES (?, ?, ?, ?)", rows)
        first = owndevices.history_of(entry["id"], 86400)
        self.assertLessEqual(len(first), owndevices.HISTORY_POINTS)
        with mock.patch.object(owndevices.store, "query", side_effect=AssertionError("nicht erneut lesen")):
            self.assertEqual(owndevices.history_of(entry["id"], 86400), first)
        owndevices.delete_device(entry["id"])
        self.assertEqual(owndevices.history_of(entry["id"], 86400), [])

    def test_range_parameter(self):
        for raw in ("inf", "-inf", "1e400", "nan", "604800.0", None, "abc", True, 3.5):
            with self.subTest(raw=raw):
                self.assertEqual(owndevices.api_payload(raw)["range"], 86400)
        self.assertEqual(owndevices.api_payload("604800")["range"], 604800)
        self.assertEqual(owndevices.api_payload(604800)["range"], 604800)

    def test_switched_off_shows_nothing_old(self):
        """Ausschalten verwirft die Ergebnisse: keine Metrik-Zeilen, Kachel „aus“ ohne Messwerte."""
        with FakeNtp(offset=0.003, refid=socket.inet_aton(OWN_IP)) as ntp, \
                mock.patch.dict(os.environ, {**LOOPBACK, owndevices.NTP_PORT_ENV: str(ntp.port)}), \
                mock.patch.object(owndevices, "ensure_running", return_value=False):
            owndevices.save_config({"server_ip": OWN_IP, "enabled": True})
            entry = owndevices.save_device({"name": "NAS", "address": "127.0.0.1"})
            owndevices.poller().check(owndevices._get(entry["id"]))
        self.assertEqual(owndevices.api_payload()["devices"][0]["status"]["state"], "ok")
        self.assertTrue(opsmetrics.own_device_rows(owndevices.metrics_info()))
        with mock.patch.object(owndevices, "ensure_running", return_value=False):
            owndevices.save_config({"enabled": False})
        self.assertEqual(owndevices.metrics_info(), [])
        st = owndevices.api_payload()["devices"][0]["status"]
        self.assertEqual(st["state"], "off")
        self.assertIsNone(st["offset_s"])
        self.assertIsNone(st["follows"])
        # wieder an: erst „pending“, nicht das alte Ergebnis
        with mock.patch.object(owndevices, "ensure_running", return_value=False):
            owndevices.save_config({"enabled": True})
        self.assertEqual(owndevices.api_payload()["devices"][0]["status"]["state"], "pending")
        self.assertEqual(opsmetrics.own_device_rows(owndevices.metrics_info()), [])

    def test_stale_results_and_new_server_ip(self):
        wall = [1_800_000_000.0]
        dev = device(address="192.168.1.20")
        poll = owndevices.Poller(load=lambda: [dev], wall=lambda: wall[0], resolver=lambda _h: [
            owndevices.netguard.parse("192.168.1.20")], ntp=lambda _ip: {
                "offset_s": 0.001, "stratum": 2, "refid_raw": "C0A8010A", "rtt_s": 0.001, "leap": 0},
            own=lambda: frozenset({OWN_IP}), emit=lambda *a: None, save=lambda *a: None, pinned=lambda: True)
        poll.check(dev)
        self.assertEqual(poll.status_of(dev["id"], 64)["state"], "ok")
        self.assertTrue(poll.status_of(dev["id"], 64)["follows"])
        poll.refollow()
        self.assertIsNone(poll.status_of(dev["id"], 64)["follows"])
        wall[0] += owndevices.STALE_MIN + 1
        st = poll.status_of(dev["id"], 64)
        self.assertEqual(st["state"], "stale")
        self.assertIsNone(st["offset_s"])
        self.assertEqual(opsmetrics.own_device_rows([{"alias": "d1", **st}]), [])
        self.assertEqual(poll.status_of(dev["id"], 86400)["state"], "ok")   # langes Intervall: noch aktuell

    def test_metrics_and_diagnostics_without_names_or_addresses(self):
        with FakeNtp(offset=0.003, refid=socket.inet_aton(OWN_IP)) as ntp, \
                mock.patch.dict(os.environ, {**LOOPBACK, owndevices.NTP_PORT_ENV: str(ntp.port)}), \
                mock.patch.object(owndevices, "ensure_running", return_value=False):
            owndevices.save_config({"server_ip": OWN_IP, "enabled": True})
            entry = owndevices.save_device({"name": "Keller-NAS Sonnenweg", "address": "127.0.0.1"})
            owndevices.save_device({"name": "Wohnzimmer-Pi", "address": "pi-wohnzimmer.heimnetz.lan",
                                    "kind": "chrony"})
            dev = owndevices._get(entry["id"])
            owndevices.poller().check(dev)
        rows = opsmetrics.own_device_rows(owndevices.metrics_info())
        names = {r[0] for r in rows}
        self.assertIn("ntpgui_own_device_up", names)
        self.assertIn("ntpgui_own_device_offset_seconds", names)
        self.assertIn("ntpgui_own_device_follows", names)
        text = json.dumps(rows, ensure_ascii=False)
        for secret in ("Keller", "Sonnenweg", "Wohnzimmer", "heimnetz", "127.0.0.1", OWN_IP):
            self.assertNotIn(secret, text)
        self.assertIn('device="d1"', text.replace('\\"', '"'))
        self.assertEqual(opsmetrics.own_device_rows([{"alias": "192.168.1.20", "state": "ok", "offset_s": 0.1}]), [])
        # Diagnosepaket: Einstellungsteil nur mit Pseudonym, Art und Zustand; Namen stehen im Ersetzungs-Wörterbuch
        diag = diagnostics._collect_settings({}, {})
        self.assertEqual(diag["eigene_geraete"]["anzahl"], 2)
        dump = json.dumps(diag, ensure_ascii=False)
        for secret in ("Keller", "Wohnzimmer", "heimnetz", "127.0.0.1"):
            self.assertNotIn(secret, dump)
        self.assertIn("pi-wohnzimmer.heimnetz.lan", diagnostics._client_names())
        self.assertIn("Keller-NAS Sonnenweg", diagnostics._client_names())

    def test_full_diagnostics_bundle_has_no_device_names_or_addresses(self):
        with mock.patch.object(owndevices, "ensure_running", return_value=False):
            entry = owndevices.save_device({"name": "Keller-NAS Sonnenweg", "address": "nas-keller.heimnetz.lan"})
        dev = owndevices._get(entry["id"])
        poll = owndevices.Poller(load=lambda: [], resolver=lambda _h: [], emit=events.emit, own=frozenset,
                                 save=lambda *a: None)
        for _ in range(owndevices.CONFIRM):
            poll.check(dev)
        with mock.patch("builtins.print"):
            report = diagnostics.build({}, ["settings", "events", "logs"])
        blob = json.dumps(report, ensure_ascii=False, default=str)
        self.assertIn("d1", blob)
        for secret in ("Keller-NAS", "Sonnenweg", "nas-keller", "heimnetz"):
            self.assertNotIn(secret, blob)

    def test_not_in_backup(self):
        with mock.patch.object(owndevices, "ensure_running", return_value=False):
            owndevices.save_device({"name": "Keller-NAS", "address": "192.168.1.20"})
        self.assertNotIn("own_devices", backup.ALLOWLIST)
        dump = os.path.join(self.tmp.name, "dump.sqlite")
        backup.write_dump(dump)
        with open(dump, "rb") as fh:
            self.assertNotIn(b"Keller-NAS", fh.read())


class RouteTest(unittest.TestCase):
    """GET lesend, Schreiben nur mit Verwaltungsrecht und aus dem Dashboard (CSRF)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.password = "pw-" + "x" * 9
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": cls.password}),
            mock.patch.object(owndevices, "POLLER", None),
            mock.patch.object(owndevices, "_THREAD", None),
            mock.patch.object(owndevices, "_STOP", threading.Event()),
            mock.patch.object(owndevices, "ensure_running", return_value=False),
        ]
        for patch in cls.patches:
            patch.start()
        os.environ.pop("WEB_READONLY", None)
        owndevices._READY["db"] = None
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.read_id, cls.read_key = apikeys.create("Lesen", "read")
        cls.admin_id, cls.admin_key = apikeys.create("Verwalten", "admin")

    @classmethod
    def tearDownClass(cls):
        stop_http_server(cls.httpd)
        for patch in reversed(cls.patches):
            patch.stop()
        store.close_all()
        owndevices._READY["db"] = None
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.tmp.cleanup()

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
        out = {"Authorization": "Basic " + base64.b64encode(f"admin:{self.password}".encode()).decode()}
        if csrf:
            out["X-NTP-GUI"] = "1"
        return out

    @staticmethod
    def bearer(token):
        return {"Authorization": f"Bearer {token}"}

    def test_geraeteliste_rechte_und_fehlerform(self):
        path, body = "/api/v1/clients/devices", {"action": "update", "items": [], "name": "Router", "check": {"address": "192.0.2.1"}}
        self.assertEqual(self.request("GET", path)[0], 401)
        status, answer = self.request("GET", path, headers=self.bearer(self.read_key))
        self.assertEqual((status, set(answer)), (200, {"now", "running", "reason", "learning", "checks", "groups", "devices"}))
        self.assertEqual(self.request("POST", path, body, self.bearer(self.read_key))[0], 403)
        self.assertEqual(self.request("POST", "/api/clients/devices", body, self.basic(csrf=False))[0], 403)
        self.assertEqual(owndevices.list_raw(), [])
        status, answer = self.request("POST", path, {**body, "check": {"address": "169.254.169.254"}}, self.bearer(self.admin_key))
        self.assertEqual((status, answer["code"], answer["field"]), (422, "NETGUARD_BLOCKED", "address"))
        status, answer = self.request("POST", path, {"action": "mute", "mute": True, "items": [{"id": "ip:192.0.2.9", "rev": 5}]},
                                      self.bearer(self.admin_key))
        self.assertEqual((status, answer["code"]), (409, "DEVICE_CHANGED"))
        status, answer = self.request("POST", path, {**body, "check": {"address": "192.168.1.1"}}, self.bearer(self.admin_key))
        self.assertEqual((status, answer["device"]["name"]), (200, "Router"))
        ident = answer["device"]["id"]
        status, detail = self.request("GET", f"/api/clients/detail?id={ident}", headers=self.basic())
        self.assertEqual((status, detail["address"], detail["device"]["id"], detail["samples"]), (200, None, ident, []))
        self.assertEqual(self.request("GET", "/api/clients/detail?id=d:0000000000", headers=self.basic())[0], 404)
        self.assertEqual(self.request("GET", "/api/clients/detail", headers=self.basic())[0], 400)
        self.assertEqual(self.request("POST", "/api/clients/devices", {"action": "remove", "items": [{"id": ident}]}, self.basic()),
                         (200, {"removed": 1}))

    def test_write_needs_admin_and_csrf(self):
        body = {"name": "Router", "address": "192.168.1.1"}
        self.assertEqual(self.request("POST", "/api/owndevices", body)[0], 401)
        self.assertEqual(self.request("GET", "/api/owndevices")[0], 401)
        self.assertEqual(self.request("POST", "/api/v1/owndevices", body, self.bearer(self.read_key))[0], 403)
        self.assertEqual(self.request("POST", "/api/owndevices", body, self.basic(csrf=False))[0], 403)
        self.assertEqual(self.request("POST", "/api/owndevices/config", {"enabled": True},
                                      self.basic(csrf=False))[0], 403)
        self.assertFalse(owndevices.enabled())
        status, payload = self.request("POST", "/api/owndevices", {**body, "address": "169.254.169.254"}, self.basic())
        self.assertEqual(status, 422)
        self.assertEqual(payload["code"], "NETGUARD_BLOCKED")
        status, payload = self.request("POST", "/api/owndevices", {**body, "address": "93.184.216.34"}, self.basic())
        self.assertEqual(status, 422)
        status, payload = self.request("POST", "/api/owndevices", {**body, "address": "127.0.0.1"}, self.basic())
        self.assertEqual(status, 422)
        status, payload = self.request("POST", "/api/owndevices", body, self.basic())
        self.assertEqual(status, 200, payload)
        dev_id = payload["device"]["id"]
        status, payload = self.request("POST", "/api/v1/owndevices/config", {"enabled": True, "server_ip": OWN_IP},
                                       self.bearer(self.admin_key))
        self.assertEqual((status, payload), (200, {"enabled": True, "server_ip": OWN_IP}))
        status, payload = self.request("GET", "/api/v1/owndevices?range=604800", headers=self.bearer(self.read_key))
        self.assertEqual(status, 200)
        self.assertEqual(payload["range"], 604800)
        self.assertEqual([d["name"] for d in payload["devices"]], ["Router"])
        self.assertEqual(payload["devices"][0]["alias"], "d1")
        self.assertTrue(payload["enabled"])
        self.assertEqual(self.request("POST", "/api/owndevices/delete", {"id": dev_id},
                                      self.bearer(self.read_key))[0], 403)
        self.assertEqual(self.request("POST", "/api/owndevices/delete", {"id": dev_id}, self.basic())[0], 200)
        self.assertEqual(self.request("POST", "/api/owndevices/delete", {"id": dev_id}, self.basic())[0], 404)
        owndevices.save_config({"enabled": False})


if __name__ == "__main__":
    unittest.main()
