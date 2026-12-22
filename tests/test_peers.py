"""Verbund eigener Instanzen (peers.py) und Zweck „federation“ im Filter (egress.py).

Geprüft: feste Form der Anfrage (leere Feldliste, nur der Schlüssel im Kopf), Eingaben (Adresse, Schlüssel,
höchstens 16 Einträge), Zielschutz wie bei den Benachrichtigungen (netguard nach der Auflösung, keine
Weiterleitungen, Frist, Antwortgrenze), strenges Schema der Antwort samt textsafe, Takt und Staffelung,
„ohne Eintrag kein Thread und keine Verbindung“, der Schlüssel als Geheimnis (API, Sicherung, Diagnosepaket,
Einstellungen) und die Routen am echten HTTP-Handler – auch zwei echte Instanzen, die sich gegenseitig abfragen.
"""

import base64
import http.client
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402
from fake_ntp import FakeNtp  # noqa: E402

import apikeys  # noqa: E402
import backup  # noqa: E402
import diagnostics  # noqa: E402
import egress  # noqa: E402
import peers  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import summary  # noqa: E402

LOOPBACK = {"OUTBOUND_TARGETS": "loopback"}
KEY = "ntpg_" + "A" * 8 + "b" * 24
KEY2 = "ntpg_" + "C" * 8 + "d" * 24
GOOD = {"schema_version": 1, "verdict": "good", "state": "good", "hints": 0, "stratum": 1, "offset_s": 1.2e-6,
        "error_bound_s": 3.4e-5, "reference": "PPS", "gps_fix": True, "holdover": False, "version": "1.14.0",
        "generated": 1790000000}


class FakePeer:
    """Kleiner HTTP-Server als Gegenstelle: liefert eine feste Antwort und merkt sich jede Anfrage."""

    def __init__(self, body=None, status=200, location=None, raw=None, port=0):
        self.hits = []
        peer = self
        payload = raw if raw is not None else json.dumps(GOOD if body is None else body).encode()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                peer.hits.append({"path": self.path, "headers": dict(self.headers)})
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def url(self, path=""):
        return f"http://127.0.0.1:{self.port}{path}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


class NoNetwork:
    """Socket-Attrappe: jeder Versuch einer Verbindung oder DNS-Abfrage wird gezählt und abgelehnt."""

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
                        mock.patch.object(socket, "getaddrinfo", side_effect=self._deny("getaddrinfo"))]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


class DataDirMixin:
    """Eigenes Datenverzeichnis je Test, frischer Poller, kein laufender Thread danach."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(settings, "DATA_DIR", self.tmp.name),
                        mock.patch.object(settings, "SETTINGS_FILE", os.path.join(self.tmp.name, "settings.json")),
                        mock.patch.object(peers, "POLLER", None),
                        mock.patch.object(peers, "_THREAD", None),
                        mock.patch.object(peers, "_STOP", threading.Event())]
        for p in self.patches:
            p.start()
        peers._READY["db"] = None

    def tearDown(self):
        peers._STOP.set()
        thread = peers._THREAD
        if thread is not None:
            thread.join(5)
        for p in reversed(self.patches):
            p.stop()
        store.close_all()
        peers._READY["db"] = None
        self.tmp.cleanup()


class EgressTest(unittest.TestCase):
    def test_purpose_with_empty_field_list(self):
        self.assertIn("federation", egress.PURPOSES)
        self.assertEqual(egress.FEDERATION_FIELDS, ())

    def test_fixed_form(self):
        url, headers = egress.federation_request("http://192.168.1.20:8080/", KEY)
        self.assertEqual(url, "http://192.168.1.20:8080/api/v1/summary")
        self.assertEqual(headers, {"User-Agent": "ntp-gui", "Accept": "application/json",
                                   "Authorization": f"Bearer {KEY}"})
        url, _ = egress.federation_request("https://zeit.example.org/ntp", KEY)
        self.assertEqual(url, "https://zeit.example.org/ntp/api/v1/summary")

    def test_rejects_anything_beyond_the_fixed_form(self):
        bad = [
            dict(base_url="http://192.168.1.20", key=KEY, fields={"title": "x"}),
            dict(base_url="http://192.168.1.20", key=KEY, headers={"User-Agent": "ntp-gui/1.14", "Accept": "application/json"}),
            dict(base_url="http://192.168.1.20", key=KEY, headers={**egress.FEDERATION_HEADERS, "X-Instance": "a"}),
            dict(base_url="http://192.168.1.20", key="kein-schluessel"),
            dict(base_url="http://192.168.1.20?x=1", key=KEY),
            dict(base_url="http://192.168.1.20#a", key=KEY),
            dict(base_url="ftp://192.168.1.20", key=KEY),
            dict(base_url="http://user:pw@192.168.1.20", key=KEY),
        ]
        for kwargs in bad:
            with self.subTest(kwargs=kwargs), self.assertRaises(egress.FederationRejected):
                egress.federation_request(**kwargs)


class ValidateTest(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(peers.validate_url("http://192.168.1.20:8080/"), "http://192.168.1.20:8080")
        self.assertEqual(peers.validate_url("https://zeit.example.org/ntp/"), "https://zeit.example.org/ntp")
        self.assertEqual(peers.validate_url("http://zeit.lan:8080"), "http://zeit.lan:8080")
        self.assertEqual(peers.validate_url("http://100.101.102.103:8080"), "http://100.101.102.103:8080")

    def test_loopback_only_with_permission(self):
        with self.assertRaises(peers.PeerError) as ctx:
            peers.validate_url("http://127.0.0.1:8080", env={})
        self.assertIn("Loopback", str(ctx.exception))
        self.assertIn("OUTBOUND_TARGETS=loopback", str(ctx.exception))
        with self.assertRaises(peers.PeerError):
            peers.validate_url("http://localhost:8080", env={})
        with self.assertRaises(peers.PeerError):
            peers.validate_url("http://2130706433:8080", env={})
        self.assertEqual(peers.validate_url("http://127.0.0.1:8080", env=LOOPBACK), "http://127.0.0.1:8080")

    def test_metadata_and_link_local_always_rejected(self):
        for url in ("http://169.254.169.254/", "http://[fe80::1]:8080", "http://0.0.0.0:8080",
                    "http://[::ffff:169.254.169.254]/"):
            for env in ({}, LOOPBACK):
                with self.subTest(url=url, env=env), self.assertRaises(peers.PeerError) as ctx:
                    peers.validate_url(url, env=env)
                self.assertIn("gesperrt", str(ctx.exception))

    def test_http_only_into_own_network(self):
        with self.assertRaises(peers.PeerError) as ctx:
            peers.validate_url("http://8.8.8.8")
        self.assertIn("https://", str(ctx.exception))
        with self.assertRaises(peers.PeerError):
            peers.validate_url("http://[2001:4860:4860::8888]:8080")
        self.assertEqual(peers.validate_url("https://8.8.8.8"), "https://8.8.8.8")

    def test_names_over_http_are_checked_when_fetching(self):
        # Heimnetz- und VPN-Namen ohne lokale Endung: erst die Abfrage prüft nach der Namensauflösung.
        for url in ("http://zeit.fritz.box:8080", "http://pi.tail1234.ts.net:8080", "http://zeit.example.org"):
            self.assertEqual(peers.validate_url(url), url)

    def test_public_only_mode(self):
        with self.assertRaises(peers.PeerError):
            peers.validate_url("http://192.168.1.20", env={"OUTBOUND_TARGETS": "public"})

    def test_other_malformed(self):
        for url in ("", "zeit.lan", "http://zeit.lan/?a=1", "http://zeit.lan/#x", "http://a b", "javascript:alert(1)",
                    "http://user:pw@zeit.lan"):
            with self.subTest(url=url), self.assertRaises(peers.PeerError):
                peers.validate_url(url)

    def test_key_and_name(self):
        clean = peers.validate({"name": "  Ferien   haus ", "url": "http://192.168.1.20", "key": KEY})
        self.assertEqual(clean, {"name": "Ferien haus", "url": "http://192.168.1.20", "key": KEY, "tolerance_ms": 1.0})
        for data in ({"name": "", "url": "http://192.168.1.20", "key": KEY},
                     {"name": "a\x1bb", "url": "http://192.168.1.20", "key": KEY},
                     {"name": "x" * 65, "url": "http://192.168.1.20", "key": KEY},
                     {"name": "a", "url": "http://192.168.1.20", "key": ""},
                     {"name": "a", "url": "http://192.168.1.20", "key": "ntpg_kurz"},
                     {"name": "a", "url": "http://192.168.1.20", "key": KEY[:20] + " " + KEY[20:]},
                     {"name": "a", "url": "http://192.168.1.20"}):
            with self.subTest(data=data), self.assertRaises(peers.PeerError):
                peers.validate(data)

    def test_stored_key_stays_only_with_same_target(self):
        existing = {"name": "a", "url": "http://192.168.1.20:8080", "key": KEY}
        self.assertEqual(peers.validate({"name": "b"}, existing)["key"], KEY)
        self.assertEqual(peers.validate({"name": "b", "url": "http://192.168.1.20:8080/x", "key": ""}, existing)["key"], KEY)
        with self.assertRaises(peers.PeerError) as ctx:
            peers.validate({"url": "http://192.168.1.21:8080"}, existing)
        self.assertIn("neu eingeben", str(ctx.exception))
        self.assertEqual(peers.validate({"url": "http://192.168.1.21:8080", "key": KEY2}, existing)["key"], KEY2)


class ParseTest(unittest.TestCase):
    def raw(self, data):
        return json.dumps(data).encode()

    def test_good(self):
        out = peers.parse_summary(self.raw(GOOD))
        self.assertEqual(out["verdict"], "good")
        self.assertEqual(out["stratum"], 1)
        self.assertEqual(out["version"], "1.14.0")
        self.assertIsNone(out["title"])

    def test_own_summary_passes(self):
        """Was summary.build liefert, nimmt der Client an – beide Seiten teilen das Schema."""
        built = summary.build({"synchronised": True, "stratum": 2, "system_time_offset": 1e-4,
                               "root_delay": 0.01, "root_dispersion": 0.001}, [], {}, None, {}, "1.14.0", 1.79e9,
                              lambda _r: "NTP")
        self.assertEqual(peers.parse_summary(self.raw(built))["state"], "good")

    def test_too_large(self):
        big = json.dumps({**GOOD, "title": "x" * (1024 * 1024)}).encode()
        with self.assertRaises(peers.FetchError) as ctx:
            peers.parse_summary(big)
        self.assertIn(peers.INVALID_TEXT, str(ctx.exception))

    def test_wrong_schema(self):
        cases = [[], "x", {**GOOD, "schema_version": 2}, {**GOOD, "schema_version": True},
                 {k: v for k, v in GOOD.items() if k != "verdict"}, {**GOOD, "verdict": "great"},
                 {**GOOD, "state": "<b>"}, {**GOOD, "stratum": 0}, {**GOOD, "stratum": "1"},
                 {**GOOD, "hints": -1}, {**GOOD, "offset_s": "0"}, {**GOOD, "offset_s": 1e9},
                 {**GOOD, "gps_fix": "ja"}, {**GOOD, "reference": "Nachbars WLAN"}, {**GOOD, "title": ["a"]},
                 {**GOOD, "version": 114}, {**GOOD, **{f"x{i}": i for i in range(40)}}]
        for data in cases:
            with self.subTest(data=str(data)[:80]), self.assertRaises(peers.FetchError) as ctx:
                peers.parse_summary(self.raw(data))
            self.assertIn(peers.INVALID_TEXT, str(ctx.exception))
        for raw in (b"\xff\xfe", b"{", b'{"schema_version": 1, "schema_version": 1}',
                    b'{"schema_version": 1, "verdict": "good", "state": "good", "offset_s": NaN}'):
            with self.subTest(raw=raw), self.assertRaises(peers.FetchError):
                peers.parse_summary(raw)

    def test_texts_are_cleaned_and_bounded(self):
        out = peers.parse_summary(self.raw({**GOOD, "title": "<img src=x onerror=alert(1)>\x1b[31m‮" + "y" * 200,
                                            "version": "<script>", "unbekannt": "weg"}))
        self.assertTrue(out["title"].startswith("<img src=x onerror=alert(1)>"))  # bleibt Text, wird nie HTML
        self.assertNotIn("\x1b", out["title"])
        self.assertNotIn("‮", out["title"])
        self.assertLessEqual(len(out["title"]), summary.TITLE_MAX)
        self.assertIsNone(out["version"])
        self.assertNotIn("unbekannt", out)


class FetchTest(unittest.TestCase):
    def test_get_with_key_only(self):
        connected = {}
        with FakePeer() as fake, mock.patch.dict(os.environ, LOOPBACK):
            out = peers.fetch(fake.url("/prafix"), KEY, peer=connected)
        self.assertEqual(out["verdict"], "good")
        self.assertEqual(connected, {"address": "127.0.0.1"})   # die tatsächlich verbundene Adresse
        self.assertEqual(len(fake.hits), 1)
        hit = fake.hits[0]
        self.assertEqual(hit["path"], "/prafix/api/v1/summary")
        names = {k.lower() for k in hit["headers"]}
        self.assertLessEqual(names, {"host", "user-agent", "accept", "authorization", "accept-encoding", "connection"})
        self.assertEqual(hit["headers"]["User-Agent"], "ntp-gui")
        self.assertEqual(hit["headers"]["Authorization"], f"Bearer {KEY}")
        self.assertNotIn("Cookie", hit["headers"])

    def test_loopback_blocked_by_default(self):
        with FakePeer() as fake, mock.patch.dict(os.environ, {"OUTBOUND_TARGETS": "lan"}):
            with self.assertRaises(peers.FetchError) as ctx:
                peers.fetch(fake.url(), KEY)
        self.assertIn("gesperrt", str(ctx.exception))
        self.assertEqual(fake.hits, [])

    def test_name_resolving_to_metadata_is_blocked(self):
        infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80))]
        with mock.patch.object(socket, "getaddrinfo", return_value=infos), \
                mock.patch.object(socket.socket, "connect", side_effect=AssertionError("keine Verbindung")):
            with self.assertRaises(peers.FetchError) as ctx:
                peers.fetch("http://zeit.lan", KEY)
        self.assertIn("nicht erlaubt", str(ctx.exception))

    def test_key_over_http_only_into_own_network(self):
        infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))]
        with mock.patch.object(socket, "getaddrinfo", return_value=infos), \
                mock.patch.object(socket.socket, "connect", side_effect=AssertionError("keine Verbindung")):
            with self.assertRaises(peers.FetchError) as ctx:
                peers.fetch("http://zeit.lan", KEY)
        self.assertIn("https://", str(ctx.exception))

    def test_vpn_name_over_http_passes_the_check_after_resolution(self):
        infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("100.100.1.2", 8080))]
        with mock.patch.object(socket, "getaddrinfo", return_value=infos), \
                mock.patch.object(socket.socket, "connect", side_effect=ConnectionRefusedError()) as connect:
            with self.assertRaises(peers.FetchError) as ctx:
                peers.fetch("http://pi.tail1234.ts.net:8080", KEY)
        self.assertTrue(connect.called)                  # Ziel im VPN: die Verbindung wurde versucht
        self.assertNotIn("https://", str(ctx.exception))

    def test_home_name_pointing_outside_gets_no_key(self):
        infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 8080))]
        with mock.patch.object(socket, "getaddrinfo", return_value=infos), \
                mock.patch.object(socket.socket, "connect", side_effect=AssertionError("keine Verbindung")):
            with self.assertRaises(peers.FetchError) as ctx:
                peers.fetch("http://zeit.fritz.box:8080", KEY)
        self.assertIn("https://", str(ctx.exception))

    def test_no_redirect(self):
        with FakePeer(status=302, location="http://169.254.169.254/") as fake, mock.patch.dict(os.environ, LOOPBACK):
            with self.assertRaises(peers.FetchError) as ctx:
                peers.fetch(fake.url(), KEY)
        self.assertIn("Weiterleitung abgelehnt", str(ctx.exception))
        self.assertEqual(len(fake.hits), 1)

    def test_http_errors(self):
        for status, words in ((401, "nur Status für meine Server"), (403, "nur Status für meine Server"), (404, "1.14"), (500, "HTTP 500")):
            with FakePeer(status=status) as fake, mock.patch.dict(os.environ, LOOPBACK):
                with self.subTest(status=status), self.assertRaises(peers.FetchError) as ctx:
                    peers.fetch(fake.url(), KEY)
                self.assertIn(words, str(ctx.exception))

    def test_one_megabyte_is_invalid(self):
        with FakePeer(raw=b"{" + b" " * (1024 * 1024) + b"}") as fake, mock.patch.dict(os.environ, LOOPBACK):
            with self.assertRaises(peers.FetchError) as ctx:
                peers.fetch(fake.url(), KEY)
        self.assertIn(peers.INVALID_TEXT, str(ctx.exception))

    def test_html_title_and_wrong_schema(self):
        with FakePeer({**GOOD, "title": "<h1>Hallo</h1>"}) as fake, mock.patch.dict(os.environ, LOOPBACK):
            self.assertEqual(peers.fetch(fake.url(), KEY)["title"], "<h1>Hallo</h1>")
        with FakePeer({"status": "ok"}) as fake, mock.patch.dict(os.environ, LOOPBACK):
            with self.assertRaises(peers.FetchError) as ctx:
                peers.fetch(fake.url(), KEY)
        self.assertIn(peers.INVALID_TEXT, str(ctx.exception))

    def test_slow_peer_hits_deadline(self):
        with mock.patch.object(peers, "TIMEOUT", 0.5):
            listener = socket.socket()
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            try:
                with mock.patch.dict(os.environ, LOOPBACK):
                    started = time.monotonic()
                    with self.assertRaises(peers.FetchError) as ctx:
                        peers.fetch(f"http://127.0.0.1:{port}", KEY, timeout=0.5)
                    self.assertLess(time.monotonic() - started, 3)
            finally:
                listener.close()
        self.assertIn("Zeitüberschreitung", str(ctx.exception))


class PollerTest(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.calls = []
        self.list = [{"id": f"{i:010x}", "name": f"p{i}", "url": f"http://192.168.1.{i + 1}", "key": KEY}
                     for i in range(4)]

        def fetcher(url, key, peer=None):
            self.calls.append(url)
            if url.endswith(".2"):
                raise peers.FetchError("Gegenstelle liefert ungültige Daten (falsches Schema)")
            return dict(GOOD)

        self.poller = peers.Poller(load=lambda: list(self.list), fetcher=fetcher, clock=lambda: self.now[0],
                                   wall=lambda: 1.79e9 + self.now[0], measurer=None, emit=lambda *a: None)

    def test_staggered_every_interval(self):
        self.assertEqual(self.poller.tick(), 1)          # der erste sofort, die anderen gestaffelt
        self.now[0] += 14.0
        self.assertEqual(self.poller.tick(), 0)
        self.now[0] += 1.0
        self.assertEqual(self.poller.tick(), 1)          # 60 s / 4 = 15 s Abstand
        self.now[0] += 30.0
        self.assertEqual(self.poller.tick(), 2)
        self.assertEqual(len(self.calls), 4)
        self.now[0] += 15.0                               # 60 s nach dem ersten: der erste wieder
        self.assertEqual(self.poller.tick(), 1)
        self.assertEqual(self.calls[-1], "http://192.168.1.1")

    def test_results_and_errors(self):
        for _ in range(4):
            self.poller.tick()
            self.now[0] += 15.0
        ok = self.poller.status_of(self.list[0]["id"])
        self.assertEqual(ok["state"], "ok")
        self.assertEqual(ok["summary"]["verdict"], "good")
        bad = self.poller.status_of(self.list[1]["id"])
        self.assertEqual(bad["state"], "error")
        # noch nie erreicht: grober Text, damit ein neues Ziel nicht verrät, welcher Dienst dort läuft
        self.assertEqual(bad["error"], peers.FOREIGN_TEXT)
        self.assertEqual(bad["error_kind"], "data")
        self.assertIsNone(bad["summary"])
        self.assertEqual(bad["failures"], 1)
        self.assertEqual(self.poller.status_of("ffffffffff")["state"], "pending")

    def test_poke_forget_and_removed_entries(self):
        self.poller.tick()
        self.poller.poke(self.list[3]["id"])
        self.assertEqual(self.poller.tick(), 1)
        self.assertEqual(self.calls[-1], "http://192.168.1.4")
        del self.list[0]
        self.now[0] += 100
        self.poller.tick()
        self.assertEqual(self.poller.status_of("0000000000")["state"], "pending")
        self.assertNotIn("0000000000", self.poller.due)

    def test_fetcher_crash_does_not_kill(self):
        poller = peers.Poller(load=lambda: self.list[:1], fetcher=mock.Mock(side_effect=RuntimeError("x")),
                              clock=lambda: self.now[0], measurer=None, emit=lambda *a: None)
        poller.tick()
        self.assertEqual(poller.status_of(self.list[0]["id"])["error"], "Abfrage fehlgeschlagen")


    def test_quick_polls_after_saving_are_throttled(self):
        # Viele schnelle Speichervorgänge (z. B. Adresse und Port durchprobieren) → höchstens eine
        # Sofortabfrage je QUICK_GAP s, nie später als der normale Takt.
        pid = self.list[0]["id"]
        self.poller.tick()
        self.calls.clear()
        start = self.now[0]
        for _ in range(100):
            self.poller.reset(pid)
            self.poller.tick()
            self.now[0] += 0.3
        elapsed = self.now[0] - start
        self.assertLessEqual(len(self.calls), int(elapsed // peers.QUICK_GAP) + 1)
        self.assertGreaterEqual(len(self.calls), 1)
        self.assertLessEqual(self.poller.due[pid], self.now[0] + peers.INTERVAL)

    def test_result_for_old_target_is_dropped(self):
        pid = self.list[0]["id"]

        def changed_meanwhile(url, key, peer=None):
            self.poller.reset(pid)                       # während der Abfrage gespeichert
            return dict(GOOD)
        self.poller.fetcher = changed_meanwhile
        self.poller.tick()
        self.assertEqual(self.poller.status_of(pid)["state"], "pending")

    def test_backoff_after_repeated_failures(self):
        failing = peers.Poller(load=lambda: self.list[:1], fetcher=mock.Mock(side_effect=peers.FetchError("x")),
                               clock=lambda: self.now[0], wall=lambda: self.now[0], measurer=None,
                               emit=lambda *a: None)
        gaps, last = [], None
        for _ in range(900):
            if failing.tick():
                if last is not None:
                    gaps.append(self.now[0] - last)
                last = self.now[0]
            self.now[0] += 5.0
        self.assertEqual(gaps[:2], [peers.INTERVAL, peers.INTERVAL])
        self.assertGreater(gaps[2], peers.INTERVAL)
        self.assertEqual(max(gaps), peers.BACKOFF_MAX)
        # wieder erreichbar → normaler Takt
        failing.fetcher = mock.Mock(return_value=dict(GOOD))
        while not failing.tick():
            self.now[0] += 5.0
        self.assertEqual(failing.due[self.list[0]["id"]] - self.now[0], peers.INTERVAL)

    def test_error_after_success_hides_old_values(self):
        answers = [dict(GOOD), peers.FetchError("Gegenstelle lehnt den Schlüssel ab (HTTP 401) – x"),
                   peers.FetchError("Gegenstelle liefert ungültige Daten (kein gültiges JSON)"),
                   peers.FetchError("Ziel nicht erreichbar oder nicht erlaubt – Adresse und Port prüfen")]
        poller = peers.Poller(load=lambda: self.list[:1], fetcher=mock.Mock(side_effect=answers),
                              clock=lambda: self.now[0], wall=lambda: self.now[0], measurer=None,
                              emit=lambda *a: None)
        pid = self.list[0]["id"]
        poller.tick()
        first_ok = poller.status_of(pid)["last_ok"]
        self.assertEqual(poller.status_of(pid)["summary"]["verdict"], "good")
        for kind in ("key", "data", "net"):
            self.now[0] += peers.INTERVAL
            poller.tick()
            st = poller.status_of(pid)
            self.assertEqual((st["state"], st["error_kind"]), ("error", kind))
            self.assertIsNone(st["summary"])
            self.assertEqual(st["last_ok"], first_ok)
        # nach einem Erfolg bleibt der genaue Text stehen
        self.assertEqual(peers.error_kind("Gegenstelle kennt den Kurzzustand nicht (HTTP 404) – x"), "data")
        self.assertEqual(peers.error_kind(peers._timeout_text()), "net")


class ThreadReadErrorTest(unittest.TestCase):
    def test_read_error_does_not_end_the_thread(self):
        """Ein einzelner Lesefehler (z. B. „database is locked“) ist nicht „keine Einträge“: Der Abfrage-Thread
        läuft weiter, fragt beim nächsten Takt wieder ab und endet erst, wenn wirklich nichts mehr eingetragen ist."""
        entry = {"id": "0000000001"}
        reads = [RuntimeError("database is locked"), [entry], [entry], []]

        def list_raw():
            item = reads.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        poll = mock.Mock()
        stop = threading.Event()
        with mock.patch.object(peers, "list_raw", side_effect=list_raw), mock.patch.object(peers, "TICK", 0.01), \
                mock.patch.object(peers, "_THREAD", None), mock.patch("builtins.print") as log:
            worker = threading.Thread(target=peers._run, args=(poll, stop), daemon=True)
            worker.start()
            worker.join(5)
            alive = worker.is_alive()
            stop.set()
        self.assertFalse(alive)
        self.assertEqual(reads, [])
        self.assertEqual(poll.tick.call_count, 2)
        self.assertEqual(log.call_count, 1)
        self.assertIn("nicht lesbar", log.call_args[0][0])


class StoreAndThreadTest(DataDirMixin, unittest.TestCase):
    def test_without_entries_no_thread_and_no_network(self):
        with NoNetwork() as net:
            self.assertFalse(peers.start())
            self.assertFalse(peers.ensure_running())
            self.assertEqual(peers.poller().tick(), 0)
            payload = peers.api_payload()
            time.sleep(0.2)
        self.assertEqual(net.calls, [])
        self.assertFalse(payload["running"])
        self.assertEqual(payload["peers"], [])
        self.assertNotIn("federation", [t.name for t in threading.enumerate()])

    def test_thread_runs_only_with_entries(self):
        with FakePeer() as fake, FakeNtp() as ntp, mock.patch.dict(os.environ, {**LOOPBACK, peers.NTP_PORT_ENV: str(ntp.port)}), \
                mock.patch.object(peers, "TICK", 0.05):
            entry = peers.save_peer({"name": "Ferienhaus", "url": fake.url(), "key": KEY})
            self.assertTrue(peers.running())
            for _ in range(100):
                if peers.poller().status_of(entry["id"])["state"] == "ok":
                    break
                time.sleep(0.05)
            status = peers.poller().status_of(entry["id"])
            self.assertEqual(status["state"], "ok", status)
            self.assertEqual(status["summary"]["verdict"], "good")
            thread = peers._THREAD
            self.assertTrue(peers.delete_peer(entry["id"]))
            thread.join(3)
            self.assertFalse(thread.is_alive())
            self.assertFalse(peers.running())
        self.assertNotIn("federation", [t.name for t in threading.enumerate()])

    def test_limit_and_public_without_key(self):
        with mock.patch.object(peers, "ensure_running", return_value=False):
            for i in range(peers.MAX_PEERS):
                entry = peers.save_peer({"name": f"Instanz {i}", "url": f"http://192.168.1.{i + 1}:8080", "key": KEY})
            with self.assertRaises(peers.PeerError) as ctx:
                peers.save_peer({"name": "zu viel", "url": "http://192.168.1.99", "key": KEY})
        self.assertIn("16", str(ctx.exception))
        self.assertTrue(entry["key_set"])
        payload = json.dumps(peers.api_payload())
        self.assertNotIn(KEY, payload)
        self.assertNotIn("bbbbbbbb", payload)

    def test_change_keeps_key_and_unknown_id(self):
        with mock.patch.object(peers, "ensure_running", return_value=False):
            entry = peers.save_peer({"name": "a", "url": "http://192.168.1.20:8080", "key": KEY})
            peers.save_peer({"id": entry["id"], "name": "b"})
            self.assertEqual(peers.list_raw()[0]["key"], KEY)
            self.assertEqual(peers.list_raw()[0]["name"], "b")
            with self.assertRaises(peers.PeerError):
                peers.save_peer({"id": entry["id"], "url": "http://192.168.1.21:8080"})
            with self.assertRaises(peers.PeerError):
                peers.save_peer({"id": "0123456789", "name": "x"})
            self.assertFalse(peers.delete_peer("../../x"))
            self.assertFalse(peers.delete_peer("0123456789"))

    def test_key_never_in_backup_diagnostics_or_settings(self):
        with mock.patch.object(peers, "ensure_running", return_value=False):
            peers.save_peer({"name": "Ferienhaus", "url": "http://192.168.1.20:8080", "key": KEY})
        dump = os.path.join(self.tmp.name, "dump.sqlite")
        backup.write_dump(dump)
        with open(dump, "rb") as fh:
            raw = fh.read()
        self.assertNotIn(KEY.encode(), raw)
        self.assertNotIn(b"federation_peers", raw)
        self.assertNotIn("federation_peers", backup.ALLOWLIST)
        diag = diagnostics._collect_settings({}, {})
        self.assertEqual(diag["eigene_instanzen"]["anzahl"], 1)
        self.assertEqual(diag["eigene_instanzen"]["schluessel"], ["gesetzt"])
        text = json.dumps(diag, ensure_ascii=False)
        self.assertNotIn(KEY, text)
        self.assertNotIn("Ferienhaus", text)
        self.assertNotIn(KEY, json.dumps(settings.export_values()))
        self.assertNotIn(KEY, json.dumps(settings.public_schema()))
        self.assertNotIn(KEY, json.dumps(backup.settings_part()))
        # Der Schlüssel liegt nur in der eigenen Tabelle der lokalen Datenbank.
        conn = sqlite3.connect(store.path())
        try:
            self.assertEqual(conn.execute("SELECT key FROM federation_peers").fetchone()[0], KEY)
        finally:
            conn.close()


class RouteTest(unittest.TestCase):
    """GET /api/peers lesend ohne Schlüssel, Schreiben nur mit Verwaltungsrecht und aus dem Dashboard."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ntp = FakeNtp(offset=0.0004).__enter__()
        cls.patches = [
            mock.patch.dict(os.environ, {peers.NTP_PORT_ENV: str(cls.ntp.port)}),
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": "geheim123", **LOOPBACK}),
            mock.patch.object(peers, "POLLER", None),
            mock.patch.object(peers, "_THREAD", None),
            mock.patch.object(peers, "_STOP", threading.Event()),
            mock.patch.object(peers, "TICK", 0.05),
        ]
        for patch in cls.patches:
            patch.start()
        os.environ.pop("WEB_READONLY", None)
        peers._READY["db"] = None
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.read_id, cls.read_key = apikeys.create("Lesen", "read")
        cls.admin_id, cls.admin_key = apikeys.create("Verwalten", "admin")
        cls.summary_id, cls.summary_key = apikeys.create("Andere Instanz", "summary")

    @classmethod
    def tearDownClass(cls):
        peers._STOP.set()
        if peers._THREAD is not None:
            peers._THREAD.join(5)
        stop_http_server(cls.httpd)
        cls.ntp.__exit__()
        for patch in reversed(cls.patches):
            patch.stop()
        store.close_all()
        peers._READY["db"] = None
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

    @staticmethod
    def bearer(token):
        return {"Authorization": f"Bearer {token}"}

    def basic(self, csrf=True):
        out = {"Authorization": "Basic " + base64.b64encode(b"admin:geheim123").decode()}
        if csrf:
            out["X-NTP-GUI"] = "1"
        return out

    def test_write_needs_admin_and_csrf(self):
        body = {"name": "Keller", "url": "http://192.168.1.20:8080", "key": KEY}
        status, _ = self.request("POST", "/api/peers", body)
        self.assertEqual(status, 401)
        status, _ = self.request("POST", "/api/v1/peers", body, self.bearer(self.read_key))
        self.assertEqual(status, 403)
        status, _ = self.request("POST", "/api/v1/peers", body, self.bearer(self.summary_key))
        self.assertEqual(status, 403)
        status, _ = self.request("POST", "/api/peers", body, self.basic(csrf=False))
        self.assertEqual(status, 403)
        self.assertEqual(peers.count(), 0)
        status, payload = self.request("POST", "/api/peers", {**body, "url": "http://169.254.169.254"}, self.basic())
        self.assertEqual(status, 422)
        self.assertIn("gesperrt", payload["error"])
        with mock.patch.object(peers, "ensure_running", return_value=False):
            status, payload = self.request("POST", "/api/peers", body, self.basic())
        self.assertEqual(status, 200, payload)
        self.assertNotIn(KEY, json.dumps(payload))
        peer_id = payload["peer"]["id"]
        status, payload = self.request("GET", "/api/v1/peers", headers=self.bearer(self.read_key))
        self.assertEqual(status, 200)
        self.assertEqual([p["name"] for p in payload["peers"]], ["Keller"])
        self.assertTrue(payload["peers"][0]["key_set"])
        self.assertNotIn(KEY, json.dumps(payload))
        status, _ = self.request("GET", "/api/v1/peers", headers=self.bearer(self.summary_key))
        self.assertEqual(status, 403)
        status, payload = self.request("GET", "/api/settings", headers=self.basic())
        self.assertEqual(status, 200)
        self.assertNotIn(KEY, json.dumps(payload))
        status, _ = self.request("POST", "/api/peers/delete", {"id": peer_id}, self.bearer(self.read_key))
        self.assertEqual(status, 403)
        status, _ = self.request("POST", "/api/v1/peers/delete", {"id": peer_id}, self.bearer(self.admin_key))
        self.assertEqual(status, 200)
        status, _ = self.request("POST", "/api/peers/delete", {"id": peer_id}, self.basic())
        self.assertEqual(status, 404)

    def test_two_real_instances(self):
        """Diese Instanz trägt sich selbst als Gegenstelle ein (Loopback erlaubt): echter Handler auf beiden Seiten,
        echter summary-Schlüssel – binnen weniger Sekunden steht das Urteil in /api/peers."""
        status, payload = self.request("POST", "/api/peers",
                                       {"name": "Gegenüber", "url": f"http://127.0.0.1:{self.port}",
                                        "key": self.summary_key}, self.basic())
        self.assertEqual(status, 200, payload)
        peer_id = payload["peer"]["id"]
        self.addCleanup(peers.delete_peer, peer_id)
        entry = None
        for _ in range(200):
            status, payload = self.request("GET", "/api/peers", headers=self.basic())
            entry = next(p for p in payload["peers"] if p["id"] == peer_id)
            if entry["status"]["state"] != "pending":
                break
            time.sleep(0.05)
        self.assertEqual(entry["status"]["state"], "ok", entry)
        self.assertIn(entry["status"]["summary"]["verdict"], summary.VERDICTS)
        self.assertTrue(payload["running"])
        # Gegenmessung per NTP (hier ein Test-NTP-Server mit +0,4 ms): Abweichung zu mir und Verlauf
        ntp = entry["status"]["ntp"]
        self.assertIsNone(ntp["error"], ntp)
        self.assertAlmostEqual(ntp["offset_s"], 0.0004, delta=0.002)
        self.assertEqual(entry["alias"], "p1")
        self.assertEqual(entry["tolerance_ms"], 1.0)
        self.assertEqual(len(entry["history"]), 1)
        self.assertGreaterEqual(self.ntp.hits, 1)
        # /metrics: nur das Pseudonym – kein Name, keine Adresse, kein Port der Gegenstelle
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        conn.request("GET", "/metrics", headers=self.basic(csrf=False))
        resp = conn.getresponse()
        text = resp.read().decode()
        conn.close()
        self.assertEqual(resp.status, 200)
        self.assertIn('ntpgui_federation_peer_up{peer="p1"} 1', text)
        fed = [line for line in text.splitlines() if "federation" in line]
        self.assertTrue(fed)
        for line in fed:
            self.assertNotIn("Gegenüber", line)
            self.assertNotIn("127.0.0.1", line)
            self.assertNotIn(str(self.port), line.split("}")[0])
            self.assertNotIn(peer_id, line)


class FrontendTest(unittest.TestCase):
    """Seite System → Instanzen: Daten der Gegenstelle nur als Text, Route und Leerzustand vorhanden."""

    ROOT = Path(__file__).resolve().parents[1] / "app" / "static"

    def test_page_only_sets_text(self):
        js = (self.ROOT / "js" / "pages" / "instances.js").read_text(encoding="utf-8")
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "rich(", "eval("):
            self.assertNotIn(forbidden, js)
        self.assertIn('protocol === "http:" || parsed.protocol === "https:"', js)  # nur http(s) wird zum Link
        self.assertIn('rel: "noopener noreferrer"', js)
        self.assertIn("#/system/einstellungen?s=api", js)

    def test_route_and_module(self):
        routes = (self.ROOT / "js" / "routes.js").read_text(encoding="utf-8")
        self.assertIn('{ id: "instances", path: "system/instanzen", nav: "system", tab: true', routes)
        app = (self.ROOT / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn('import * as instances from "./pages/instances.js";', app)
        for lang in ("de", "en"):
            catalog = json.loads((self.ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertIn("instances", catalog["nav"])
            self.assertIn("empty_link", catalog["pages"]["instances"])


if __name__ == "__main__":
    unittest.main()
