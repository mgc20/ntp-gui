"""NTS-Gegenprüfung eigener Server (ntscheck.py, peers.Poller): Zertifikat, Schlüsselaustausch, Takt und Ereignisse.

* Echter TLS-Server auf 127.0.0.1 mit Zertifikaten aus openssl: gut, abgelaufen, falscher Name, selbst ausgestellt,
  fremde Stelle, läuft bald ab; dazu unbrauchbare Antworten.
* Höchstens stündlich je Eintrag, nur nach gültiger Antwort des Dashboards und nur mit richtiger Uhr.
* Ein Ereignis je Vorfall und ein „behoben“, nur mit Pseudonym.
* Ziel nur im eigenen Netz; die neuen Spalten stehen weder in Sicherung noch Diagnose oder Metriken.
"""

import datetime
import ipaddress
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import closed_tcp_port  # noqa: E402
from test_peers import DataDirMixin, GOOD, KEY, LOOPBACK, NoNetwork  # noqa: E402

import backup  # noqa: E402
import diagnostics  # noqa: E402
import egress  # noqa: E402
import events  # noqa: E402
import ntscheck  # noqa: E402
import peers  # noqa: E402

NAME = "zeit.example.org"
DAY = 86400


def record(kind, body=b""):
    return struct.pack("!HH", kind, len(body)) + body


REPLY = record(0x8001, b"\x00\x00") + record(4, b"\x00\x0f") + record(5, b"c" * 100) * 8 + record(0x8000)


class ParseTest(unittest.TestCase):
    def test_request_is_fixed(self):
        self.assertEqual(ntscheck.request(), bytes.fromhex("80010002000000040002000f80000000"))

    def test_good_and_partial(self):
        self.assertIs(ntscheck.parse(REPLY), True)
        for cut in (0, 3, 10, len(REPLY) - 1):
            self.assertIsNone(ntscheck.parse(REPLY[:cut]), cut)

    def test_bad(self):
        end = record(0x8000)
        for reply in (end, REPLY.replace(b"\x00\x02\x00\x0f", b"\x00\x02\x00\x10"),       # anderes AEAD
                      record(0x8001, b"\x00\x00") + record(4, b"\x00\x0f") + end,       # keine Cookies
                      record(0x8001) + record(4, b"\x00\x0f") + record(5, b"c") + end,  # kein NTPv4
                      record(0x8002, b"\x00\x01") + end, record(0x8003, b"\x00\x00") + end, record(0x8000 | 99) + REPLY):
            self.assertIs(ntscheck.parse(reply), False, reply[:20])

    def test_piecewise(self):
        """Byteweise dasselbe Ergebnis, und jeder Datensatz wird nur einmal gelesen."""
        for data, wanted in ((REPLY, True), (record(0x8000), False), (record(0x7000) * 500 + REPLY, True)):
            reply = ntscheck._Reply()
            with mock.patch.object(ntscheck.struct, "unpack_from", wraps=struct.unpack_from) as reads:
                results = [reply.feed(data[i:i + 1]) for i in range(len(data))]
            self.assertEqual(results, [None] * (len(data) - 1) + [wanted])
            self.assertLessEqual(reads.call_count, len(data))
        reply = ntscheck._Reply()
        with mock.patch.object(ntscheck.struct, "unpack_from", wraps=struct.unpack_from) as reads:
            for _ in range(4000):
                self.assertIsNone(reply.feed(record(0x7000)))
        self.assertEqual(reads.call_count, 4000)


class NtsServer:
    """NTS-KE auf 127.0.0.1: TLS 1.3 mit ALPN, liest die Anfrage und schickt reply."""

    def __init__(self, cert, key, reply=REPLY, alpn=("ntske/1",), tls12=False, bytewise=False):
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(cert, key)
        if tls12:
            self.ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        if alpn:
            self.ctx.set_alpn_protocols(list(alpn))
        self.reply = reply
        self.bytewise = bytewise      # je Byte ein TLS-Datensatz, danach offen lassen
        self.requests = []
        self.hits = 0
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        while True:
            try:
                raw, _ = self.sock.accept()
            except OSError:
                return
            self.hits += 1
            raw.settimeout(3)
            try:
                with self.ctx.wrap_socket(raw, server_side=True) as conn:
                    self.requests.append(conn.recv(1024))
                    if not self.bytewise:
                        conn.sendall(self.reply)
                        continue
                    for i in range(len(self.reply)):
                        conn.sendall(self.reply[i:i + 1])
                    conn.recv(1)
            except OSError:
                raw.close()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.sock.shutdown(socket.SHUT_RDWR)
        self.sock.close()
        self.thread.join(5)


@unittest.skipUnless(shutil.which("openssl"), "openssl fehlt")
class CheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        for ca in ("ca", "fremd"):
            cls.ssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "3650",
                    "-subj", f"/CN=Test {ca}", "-keyout", f"{ca}.key", "-out", f"{ca}.crt")
            Path(cls.tmp, f"{ca}-index.txt").write_text("")
        cls.cert("gut", 0, 90)
        cls.cert("bald", -80, 5)
        cls.cert("alt", -90, -1)
        cls.cert("kommt", 5, 90)
        cls.cert("name", 0, 90, san="DNS:anders.example.org")
        cls.cert("ip", 0, 90, san="IP:127.0.0.1")
        cls.cert("fremde", 0, 90, ca="fremd")
        cls.ssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "90",
                "-subj", f"/CN={NAME}", "-addext", f"subjectAltName=DNS:{NAME}", "-keyout", "selbst.key", "-out", "selbst.crt")

    @classmethod
    def ssl(cls, *args):
        subprocess.run(["openssl", *args], cwd=cls.tmp, check=True, capture_output=True)

    @classmethod
    def cert(cls, name, start, end, san=f"DNS:{NAME}", ca="ca"):
        """openssl ca statt x509: nur so lassen sich Anfang und Ende auch in älteren Versionen frei setzen."""
        now = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=5)
        when = lambda days: (now + datetime.timedelta(days=days)).strftime("%Y%m%d%H%M%SZ")  # noqa: E731
        Path(cls.tmp, f"{name}.cnf").write_text(
            f"[ca]\ndefault_ca=d\n[d]\ndatabase={ca}-index.txt\nnew_certs_dir=.\nrand_serial=yes\ndefault_md=sha256\n"
            f"policy=p\nx509_extensions=e\nunique_subject=no\n[p]\ncommonName=supplied\n[e]\nsubjectAltName={san}\n")
        cls.ssl("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-subj", f"/CN={name}",
                "-keyout", f"{name}.key", "-out", f"{name}.csr")
        cls.ssl("ca", "-batch", "-notext", "-config", f"{name}.cnf", "-cert", f"{ca}.crt", "-keyfile", f"{ca}.key",
                "-startdate", when(start), "-enddate", when(end), "-in", f"{name}.csr", "-out", f"{name}.crt")

    def setUp(self):
        patch = mock.patch.dict(os.environ, {"SSL_CERT_FILE": os.path.join(self.tmp, "ca.crt"), **LOOPBACK})
        patch.start()
        self.addCleanup(patch.stop)

    def server(self, name="gut", **kw):
        srv = NtsServer(os.path.join(self.tmp, f"{name}.crt"), os.path.join(self.tmp, f"{name}.key"), **kw).__enter__()
        self.addCleanup(srv.__exit__)
        return srv

    def check(self, srv, name=NAME, **kw):
        return ntscheck.check("127.0.0.1", name, time.time(), srv.port, **kw)

    def test_good(self):
        srv = self.server()
        out = self.check(srv)
        self.assertIsNone(out["problem"])
        self.assertAlmostEqual(out["not_after"], time.time() + 90 * DAY, delta=DAY)
        self.assertEqual(srv.requests, [ntscheck.request()])

    def test_certificate_problems(self):
        for cert, problem in (("alt", "expired"), ("kommt", "early"), ("name", "name"), ("selbst", "selfsigned"),
                              ("fremde", "chain"), ("bald", "expiring")):
            with self.subTest(cert=cert):
                srv = self.server(cert)
                self.assertEqual(self.check(srv)["problem"], problem)
                if problem != "expiring":
                    self.assertNotIn(ntscheck.request(), srv.requests)   # ohne Vertrauen keine Anfrage

    def test_ip_address_as_name(self):
        self.assertIsNone(self.check(self.server("ip"), "127.0.0.1")["problem"])
        self.assertEqual(self.check(self.server(), "127.0.0.1")["problem"], "name")

    def test_service_problems(self):
        self.assertEqual(self.check(self.server(reply=record(0x8002, b"\x00\x01") + record(0x8000)))["problem"], "nts")
        self.assertEqual(self.check(self.server(reply=b""))["problem"], "nts")
        self.assertEqual(self.check(self.server(reply=record(6, b"x" * 60000)))["problem"], "nts")   # zu lang
        self.assertEqual(self.check(self.server(alpn=()))["problem"], "nts")
        self.assertEqual(self.check(self.server(tls12=True))["problem"], "tls")

    def test_unreachable_and_deadline(self):
        port = closed_tcp_port(self)
        self.assertEqual(ntscheck.check("127.0.0.1", NAME, time.time(), port)["problem"], "net")
        silent = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(silent.close)
        started = time.monotonic()
        out = ntscheck.check("127.0.0.1", NAME, time.time(), silent.getsockname()[1], timeout=0.5)
        self.assertEqual(out["problem"], "net")
        self.assertLess(time.monotonic() - started, 4)

    def test_deadline_holds_for_received_data(self):
        """Was schon angekommen ist, bleibt nach dem Abschalten lesbar: Trotzdem ist nach der Frist Schluss."""
        srv = self.server(reply=record(0x7000) * 1000, bytewise=True)
        feed, feeds = ntscheck._Reply.feed, []

        def slow(reply, chunk):
            feeds.append(chunk)
            time.sleep(0.02)
            return feed(reply, chunk)
        started = time.monotonic()
        with mock.patch.object(ntscheck._Reply, "feed", slow):
            self.assertEqual(self.check(srv, timeout=1.0)["problem"], "net")
        self.assertLess(time.monotonic() - started, 10)     # ohne Prüfung der Frist mindestens 80 s
        self.assertLess(len(feeds), 100)

    def test_loopback_only_with_permission(self):
        srv = self.server()
        with mock.patch.dict(os.environ, {"OUTBOUND_TARGETS": "lan"}):
            self.assertEqual(self.check(srv)["problem"], "net")
        self.assertEqual(srv.hits, 0)


class TargetTest(unittest.TestCase):
    def test_public_and_metadata_addresses_get_no_packet(self):
        with NoNetwork() as net:
            for address in ("8.8.8.8", "2002:808:808::1", "169.254.169.254", "fe80::1", "127.0.0.1", "zeit.example.org", ""):
                with self.subTest(address=address), self.assertRaises(peers.MeasureError):
                    peers.check_nts(address, NAME, 0)
            self.assertEqual(ntscheck.check("8.8.8.8", NAME, 0)["problem"], "net")
        self.assertEqual([call for call in net.calls if call != "getaddrinfo"], [])   # kein Socket

    def test_fixed_port(self):
        self.assertEqual(egress.federation_nts_target(ipaddress.ip_address("192.168.1.20")), ("192.168.1.20", 4460))
        with mock.patch.object(ntscheck, "check", return_value={}) as check:
            peers.check_nts("192.168.1.20", NAME, 5)
        check.assert_called_once_with("192.168.1.20", NAME, 5, 4460)
        self.assertEqual(peers.nts_port({peers.NTS_PORT_ENV: "x"}), 4460)


def entry(**kw):
    return {"id": "a" * 10, "name": "Geheimer Keller", "url": "https://dash.example.org", "key": KEY, "tolerance_ms": 1.0,
            "slot": 1, "ntp_address": "192.168.1.20", "nts_check": 1, "nts_name": "", **kw}


class PollerTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.rows = [entry()]
        self.problem = None
        self.up = True
        self.clock_ok = True
        self.calls, self.events = [], []

        def fetch(url, key, peer=None):
            if not self.up:
                raise peers.FetchError("x")
            peer["address"] = "192.168.1.9"
            return dict(GOOD)

        def nts(address, name, now):
            self.calls.append((self.now, address, name))
            if self.problem == "blocked":
                raise peers.MeasureError("x")
            return {"problem": self.problem, "not_after": 1.8e9}
        self.poller = peers.Poller(load=lambda: list(self.rows), fetcher=fetch, clock=lambda: self.now,
                                   wall=lambda: 1.79e9 + self.now,
                                   measurer=lambda url, address=None: {"offset_s": 0.0, "rtt_s": 0.001, "stratum": 1},
                                   emit=lambda *a: self.events.append(a), nts_checker=nts, clock_ok=lambda: self.clock_ok)

    def run_for(self, seconds):
        end = self.now + seconds
        while self.now < end:
            self.now += 10
            self.poller.tick()

    def titles(self):
        return [e[2] for e in self.events]

    def test_off_by_default(self):
        self.rows = [entry(nts_check=0)]
        self.run_for(7200)
        self.assertEqual(self.calls, [])

    def test_at_most_hourly(self):
        self.run_for(3 * 3600 + 120)
        self.assertEqual(len(self.calls), 4)
        self.assertTrue(all(b[0] - a[0] >= peers.NTS_INTERVAL for a, b in zip(self.calls, self.calls[1:])))
        self.assertEqual(self.calls[0][1:], ("192.168.1.20", "dash.example.org"))
        self.assertEqual(self.poller.nts_of("a" * 10)["problem"], None)
        self.assertEqual(self.events, [])

    def test_changing_address_or_switch_does_not_shorten_the_hour(self):
        self.rows = [entry(ntp_address="")]
        self.run_for(120)
        self.poller.drop_nts("a" * 10, forget=False)    # aus und wieder an
        self.run_for(1800)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1], "192.168.1.9")
        self.rows = [entry(ntp_address="", nts_name=NAME)]
        self.run_for(120)
        self.assertEqual([c[2] for c in self.calls], ["dash.example.org", NAME])

    def test_waits_for_dashboard_and_clock(self):
        self.up = False
        self.run_for(1200)
        self.assertEqual(self.calls, [])
        self.up, self.clock_ok = True, False
        self.run_for(1200)
        self.assertEqual(self.calls, [])
        self.clock_ok = True
        self.run_for(120)
        self.assertEqual(len(self.calls), 1)

    def test_one_event_per_incident(self):
        self.problem = "expired"
        self.run_for(3 * 3600)
        self.assertEqual(self.titles(), ["Mein Server p1: NTS-Zertifikat ist abgelaufen"])
        kind, level, _title, data, source = self.events[0]
        self.assertEqual((kind, level, source, data["resolves"]), ("peer", "warn", "federation", False))
        self.assertEqual(data["subject"], "a" * 10 + ":nts")
        self.assertNotIn("remind", data)
        self.problem = "name"
        self.run_for(3600)
        self.assertIs(self.events[1][3]["remind"], True)
        self.problem = None
        self.run_for(7200)
        self.assertEqual(self.titles()[1:], ["Mein Server p1: NTS-Zertifikat gilt nicht für den erwarteten Namen",
                                             "Mein Server p1: NTS wieder in Ordnung"])
        self.assertIs(self.events[2][3]["resolves"], True)
        text = json.dumps(self.events, ensure_ascii=False)
        for secret in ("Keller", "example.org", "192.168.1", KEY):
            self.assertNotIn(secret, text)

    def test_unreachable_needs_two_checks(self):
        self.problem = "net"
        self.run_for(1800)
        self.assertEqual(self.events, [])
        self.run_for(3600)
        self.assertEqual(self.titles(), ["Mein Server p1: NTS antwortet nicht"])

    def test_target_outside_own_network(self):
        self.problem = "blocked"
        self.run_for(7300)
        self.assertEqual(self.poller.nts_of("a" * 10)["problem"], "target")
        self.assertEqual(self.events, [])

    def test_switching_off_closes_the_message_quietly(self):
        self.problem = "expired"
        self.run_for(120)
        self.poller.drop_nts("a" * 10, forget=True)
        self.assertIsNone(self.poller.nts_of("a" * 10))
        self.assertEqual(len(self.events), 2)
        self.assertIs(self.events[1][3]["resolves"], True)

    def test_change_during_a_check_discards_its_result(self):
        """Ausgeschaltet oder anderer Name, während die Prüfung läuft: kein Ereignis, das niemand mehr schließt."""
        for change, forget in (({"nts_check": 0}, False), ({"nts_name": "neu.example.org"}, True)):
            with self.subTest(change=change):
                self.setUp()
                check = self.poller.nts_checker

                def during(address, name, now, check=check, change=change, forget=forget):
                    check(address, name, now)
                    self.rows = [entry(**change)]
                    self.poller.nts_checker = check
                    self.poller.drop_nts("a" * 10, forget=forget)
                    return {"problem": "expired", "not_after": None}
                self.poller.nts_checker = during
                self.run_for(30)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.events, [])
                self.assertIsNone(self.poller.nts_of("a" * 10))

    def test_switched_off_while_the_round_runs(self):
        """Die Einträge einer Runde sind schon gelesen, wenn der Schalter fällt: trotzdem keine Prüfung mehr."""
        fetch = self.poller.fetcher

        def fetching(url, key, peer=None):
            self.rows = [entry(nts_check=0)]
            self.poller.drop_nts("a" * 10, forget=False)
            return fetch(url, key, peer=peer)
        self.poller.fetcher = fetching
        self.run_for(30)
        self.assertEqual(self.calls, [])

    def test_every_problem_has_a_title(self):
        self.assertEqual(set(peers._NTS_TITLES), set(ntscheck.PROBLEMS))
        catalog = Path(__file__).resolve().parents[1] / "app" / "static" / "i18n"
        for lang in ("de", "en"):
            texts = json.loads((catalog / f"{lang}.json").read_text(encoding="utf-8"))["pages"]["instances"]["nts"]
            self.assertLessEqual({*ntscheck.PROBLEMS, "target"}, set(texts))

    def test_own_authority_is_no_problem(self):
        """Meldet der andere Server seine eigene Stelle, ist „selbst signiert“ erwartet: kein Ereignis."""
        answer = dict(GOOD, nts_own_ca=True)
        self.poller.fetcher = lambda url, key, peer=None: dict(answer)
        for problem in ("selfsigned", "chain"):
            self.problem = problem
            self.run_for(7300)
            self.assertEqual(self.poller.nts_of("a" * 10)["problem"], "own_ca")
        self.assertEqual(self.events, [])
        self.problem = "expired"            # alles andere bleibt ein Problem
        self.run_for(3700)
        self.assertEqual(self.titles(), ["Mein Server p1: NTS-Zertifikat ist abgelaufen"])
        self.problem = "chain"              # offenes Ereignis wird geschlossen
        self.run_for(3700)
        self.assertIs(self.events[-1][3]["resolves"], True)
        self.assertEqual(len(self.events), 2)

    def test_without_the_field_the_warning_stays(self):
        for value in (None, False, "fehlt"):
            for problem in ("selfsigned", "chain"):
                with self.subTest(value=value, problem=problem):
                    self.setUp()
                    answer = dict(GOOD) if value == "fehlt" else dict(GOOD, nts_own_ca=value)
                    self.poller.fetcher = lambda url, key, peer=None, a=answer: dict(a)
                    self.problem = problem
                    self.run_for(120)
                    self.assertEqual(self.poller.nts_of("a" * 10)["problem"], problem)
                    self.assertEqual(len(self.events), 1)

    def test_clock_state(self):
        for state, ok in ((True, True), (False, False), (None, False)):
            with mock.patch.object(events, "clock_state", return_value=state):
                self.assertIs(peers._clock_ok(), ok)


class StoreTest(DataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(peers, "ensure_running", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)

    def save(self, **kw):
        return peers.save_peer({"name": "Keller", "url": "https://dash.example.org", "key": KEY, **kw})

    def test_defaults_and_change(self):
        new = self.save()
        self.assertEqual((new["nts_check"], new["nts_name"], new["nts"]), (False, "", None))
        changed = peers.save_peer({"id": new["id"], "name": "Keller", "url": "https://dash.example.org", "nts_check": True,
                                   "nts_name": "Zeit.Example.org."})
        self.assertEqual((changed["nts_check"], changed["nts_name"]), (True, NAME))
        kept = peers.save_peer({"id": new["id"], "name": "Keller 2", "url": "https://dash.example.org"})
        self.assertEqual((kept["nts_check"], kept["nts_name"]), (True, NAME))

    def test_validation(self):
        for bad in ({"nts_check": "ja"}, {"nts_check": 1}, {"nts_name": "http://x"}, {"nts_name": "a b"}, {"nts_name": "x:4460"},
                    {"nts_name": "ä" * 5}, {"nts_name": "a" * 300}):
            with self.subTest(bad=bad), self.assertRaises(peers.PeerError):
                self.save(**bad)
        with self.assertRaises(peers.PeerError):
            self.save(url="http://192.168.1.20:8080", nts_check=True)
        self.assertEqual(self.save(url="http://192.168.1.20:8080", nts_check=True, nts_name="192.168.1.20")["nts_name"],
                         "192.168.1.20")

    def test_columns_stay_on_this_device(self):
        name = "geheimer-name.example.net"
        self.save(nts_check=True, nts_name=name)
        dest = os.path.join(self.tmp.name, "out", "sicherung.tar.gz")
        backup.create(dest)
        with tarfile.open(dest) as arc:
            parts = [arc.extractfile(m).read() for m in arc.getmembers() if m.isfile()]
        self.assertGreater(len(parts), 2)
        for blob in parts:
            self.assertNotIn(name.encode(), blob)
            self.assertNotIn(b"nts_check", blob)
            self.assertNotIn(b"federation_peers", blob)
        self.assertIn(name, diagnostics._known_names({}))
        self.assertNotIn(name, json.dumps(diagnostics._collect_settings({}, {}), ensure_ascii=False))
        self.assertNotIn("nts", json.dumps(peers.diagnostics_info()))
        self.assertNotIn("nts", json.dumps(peers.metrics_info()))


if __name__ == "__main__":
    unittest.main()
