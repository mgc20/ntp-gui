"""Einstellungen mit einem eigenen Server vergleichen (peercompare.py), Rückfrage vor einem Neustart.

* Feste Liste: nichts Geheimes, keine Geräte, Adressen, Namen; jeder Wert durch die normale Prüfung.
* Unbrauchbare, zu große oder feindliche Antworten; Werte des anderen Servers stehen nie in einer Meldung.
* Rechte am echten Handler und zwei echte Serverprozesse: Schlüssel ohne „read“, Vergleich, Übernehmen, Rückgängig.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import test_frontend_states as front  # noqa: E402
import test_ntscheck as nts  # noqa: E402
import test_peers as base  # noqa: E402
from test_peers import FakePeer, KEY, LOOPBACK, NoNetwork  # noqa: E402

import apikeys  # noqa: E402
import egress  # noqa: E402
import peercompare  # noqa: E402
import peers  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DE = (front.STATIC / "i18n" / "de.json").read_text(encoding="utf-8")


def fields(**values):
    return {"fields": [{"key": key, "value": value} for key, value in values.items()]}


class AllowlistTest(unittest.TestCase):
    # Bestandteile von Schlüsseln, die nie verglichen werden: Geheimnis, Adresse, Gerät, Netz, Name, Ort, Zugang, Meldung.
    FORBIDDEN = ("password", "user", "token", "key", "secret", "address", "server", "source_options", "ntp_sources", "network",
                 "interface", "device", "serial", "baud", "name", "title", "note", "lat", "lon", "position", "timezone",
                 "place", "notify", "mqtt", "heartbeat", "auth", "proxy", "proxies", "host", "url", "cert", "public",
                 "shared_time", "local_", "offset", "delay", "domain", "dns", "port", "bind", "update")

    def test_only_harmless_types_and_names(self):
        by_key = {field["key"]: field for field in settings.SCHEMA}
        self.assertEqual(len(set(peercompare.KEYS)), len(peercompare.KEYS))
        for key in peercompare.KEYS:
            with self.subTest(key=key):
                self.assertIn(by_key[key]["type"], ("int", "float", "bool", "select"))
                self.assertFalse([word for word in self.FORBIDDEN if word in key])
                self.assertNotIn(key, settings.MASKED_FOR_READ)

    def test_list_is_pinned(self):
        """Neue Einstellungen kommen nur bewusst dazu."""
        self.assertEqual(set(peercompare.KEYS), {
            "ntp_pool_maxsources", "ntp_minsources", "clients_alarm_ms", "gps_select", "gps_bound_mode", "gps_autocal",
            "gps_autocal_max_step_ms", "gps_autocal_min_hours", "gnss_guard", "ptp_alarm_ns", "web_refresh_seconds",
            "history_interval", "ready_max_error_ms"})


class ParseTest(unittest.TestCase):
    def test_only_listed_keys_are_read(self):
        out = peercompare.parse(json.dumps(fields(ntp_minsources=3, web_password="geheim", gps_device="/dev/x",
                                                  shared_time_place=2)).encode())
        self.assertEqual(out, {"ntp_minsources": 3})

    def test_bad_answers(self):
        good = json.dumps(fields(ntp_minsources=3))
        for raw in ("", "[]", "{}", '{"fields": {}}', '{"fields": []}', '{"fields": [1]}', '{"fields": [{"value": 1}]}',
                    '{"fields": [{"key": "ntp_minsources"}]}',
                    '{"fields": [{"key": "ntp_minsources", "value": NaN}]}', good[:-1], good.replace("{", "{\"fields\": [], ", 1),
                    json.dumps({"fields": fields(ntp_minsources=3)["fields"] * 2}), "[" * 100000,
                    json.dumps({"fields": [{"key": "x", "value": 1}] * 1001})):
            with self.subTest(raw=raw[:60]), self.assertRaises(peers.FetchError) as caught:
                peercompare.parse(raw.encode())
            self.assertEqual(caught.exception.kind, "data")
        with self.assertRaises(peers.FetchError):
            peercompare.parse(b"\xff\xfe")


class CompareTest(unittest.TestCase):
    def rows(self, **other):
        own = {key: next(f for f in settings.SCHEMA if f["key"] == key)["default"] for key in peercompare.KEYS}
        return {row["key"]: row for row in peercompare.compare(own, other)}

    def test_states(self):
        rows = self.rows(ntp_minsources=3, ntp_pool_maxsources=4, web_refresh_seconds=5, gps_select="prefer")
        self.assertEqual([row for row in rows], list(peercompare.KEYS))
        self.assertEqual((rows["ntp_minsources"]["state"], rows["ntp_minsources"]["own"], rows["ntp_minsources"]["other"]),
                         ("differs", 1, 3))
        self.assertEqual(rows["ntp_pool_maxsources"]["state"], "same")
        self.assertEqual(rows["web_refresh_seconds"]["state"], "same")       # 5 und 5.0
        self.assertEqual(rows["gps_select"]["other"], "prefer")
        self.assertEqual((rows["gnss_guard"]["state"], rows["gnss_guard"]["other"]), ("missing", None))

    def test_invalid_values_are_never_shown(self):
        for value in (-1, 10**30, 1e308, True, None, [], {"a": 1}, "<b>x</b>", "server boese.example.org"):
            for key in ("ntp_minsources", "gps_select", "web_refresh_seconds"):
                with self.subTest(key=key, value=value):
                    row = self.rows(**{key: value})[key]
                    self.assertEqual((row["state"], row["other"]), ("invalid", None))


class FetchTest(unittest.TestCase):
    def fetch(self, peer, key=KEY):
        with mock.patch.dict(os.environ, LOOPBACK):
            return peercompare.fetch(peer.url(), key)

    def test_fixed_request(self):
        with FakePeer(body=fields(ntp_minsources=2)) as peer:
            self.assertEqual(self.fetch(peer), {"ntp_minsources": 2})
        self.assertEqual([hit["path"] for hit in peer.hits], ["/api/v1/settings"])
        self.assertEqual(peer.hits[0]["headers"]["Authorization"], f"Bearer {KEY}")
        for path in ("/api/v1/clients", "/api/v1/settings/export", ""):
            with self.assertRaises(egress.FederationRejected):
                egress.federation_request("http://192.168.1.20", KEY, path=path)

    def test_missing_right_and_wrong_key(self):
        for status, body, kind in ((403, {"error": "x", "code": "FORBIDDEN_SCOPE"}, "scope"), (403, {"error": "x"}, "key"),
                                   (401, {"error": "x", "code": "AUTH_REQUIRED"}, "key"), (404, {}, "data"), (500, {}, "data")):
            with self.subTest(status=status, body=body), FakePeer(body=body, status=status) as peer:
                with self.assertRaises(peers.FetchError) as caught:
                    self.fetch(peer)
                self.assertEqual(caught.exception.kind or peers.error_kind(str(caught.exception)), kind)

    def test_limits_and_targets(self):
        with FakePeer(raw=b'{"fields": [' + b" " * peercompare.MAX_RESPONSE + b"]}") as peer:
            with self.assertRaises(peers.FetchError):
                self.fetch(peer)
        with FakePeer(status=302, location="http://127.0.0.1:1/") as peer:
            with self.assertRaises(peers.FetchError):
                self.fetch(peer)
            self.assertEqual(len(peer.hits), 1)
        with FakePeer(body=fields(ntp_minsources=2)) as peer:            # ohne Erlaubnis für den eigenen Rechner
            with mock.patch.dict(os.environ, {"OUTBOUND_TARGETS": "lan"}), self.assertRaises(peers.FetchError):
                peercompare.fetch(peer.url(), KEY)
            self.assertEqual(peer.hits, [])


class RunTest(base.DataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.now = 1000.0
        for patch in (mock.patch.object(peers, "ensure_running", return_value=False),
                      mock.patch.dict(peercompare._LAST, {"mono": float("-inf")})):
            patch.start()
            self.addCleanup(patch.stop)
        self.peer = peers.save_peer({"name": "Keller", "url": "http://192.168.1.20:8080", "key": KEY})["id"]

    def run_with(self, fetcher, peer_id=None):
        return peercompare.run(peer_id or self.peer, fetcher=fetcher, clock=lambda: self.now)

    def test_unknown_entry_asks_nobody(self):
        with NoNetwork() as net:
            for bad in ("b" * 10, "", None, "x' OR 1=1", {"a": 1}):
                self.assertIsNone(peercompare.run(bad))
        self.assertEqual(net.calls, [])

    def test_throttled(self):
        fetcher = mock.Mock(return_value={"ntp_minsources": 2})
        self.assertTrue(self.run_with(fetcher)["ok"])
        with self.assertRaises(peercompare.TooSoon) as caught:
            self.run_with(fetcher)
        self.assertEqual(caught.exception.retry_after, 5)
        self.now += peercompare.GAP
        self.run_with(fetcher)
        self.assertEqual(fetcher.call_count, 2)
        fetcher.assert_called_with("http://192.168.1.20:8080", KEY)

    def test_only_one_at_a_time(self):
        def nested(url, key):
            with self.assertRaises(peercompare.TooSoon):
                self.run_with(mock.Mock())
            return {}
        self.assertTrue(self.run_with(nested)["ok"])

    def test_errors_have_fixed_texts(self):
        for kind in ("scope", "key"):
            out = self.run_with(mock.Mock(side_effect=peers.FetchError("Text", kind=kind)))
            self.now += 10
            self.assertEqual((out["ok"], out["error"], out["message"], out["rows"]), (False, kind, peercompare._MESSAGES[kind], []))
        self.assertIn("nur lesen", peercompare._MESSAGES["scope"].replace("„", "").replace("\n", " "))

    def test_foreign_service_is_not_described(self):
        """Hat das Ziel noch nie wie ntp-gui geantwortet, verrät der Vergleich so wenig darüber wie die Abfrage."""
        texts = ("Gegenstelle antwortet mit HTTP 500", "Gegenstelle kennt die Abfrage nicht (HTTP 404)", peers.INVALID_TEXT)
        for known, expected in ((None, [peers.FOREIGN_TEXT] * 3), (1.79e9, list(texts))):
            with mock.patch.object(peers.Poller, "status_of", return_value={"last_ok": known}):
                got = []
                for text in texts:
                    got.append(self.run_with(mock.Mock(side_effect=peers.FetchError(text)))["message"])
                    self.now += 10
            self.assertEqual(got, expected)

    def test_nothing_is_stored(self):
        before = settings.values()
        self.run_with(mock.Mock(return_value={"ntp_minsources": 2}))
        self.assertEqual(settings.values(), before)


class OtherReadyTest(base.DataDirMixin, unittest.TestCase):
    def test_states(self):
        with mock.patch.object(peers, "ensure_running", return_value=False):
            self.assertIsNone(peers.other_ready())                       # ohne Eintrag: keine Warnung, kein Warten
            peers.save_peer({"name": "Keller", "url": "http://192.168.1.20:8080", "key": KEY})
            self.assertIs(peers.other_ready(), False)                    # noch keine Antwort zählt nicht als bereit
            for ready, expected in ((True, True), (False, False), (None, False)):
                with mock.patch.object(peers, "_group_member", return_value={"ready": ready}):
                    self.assertIs(peers.other_ready(), expected)
            with mock.patch.object(peers, "list_raw", side_effect=OSError):
                self.assertIsNone(peers.other_ready())


class RightsTest(base.RouteTest):
    """Vergleichen nur mit Verwaltungsrecht und aus dem Dashboard; WEB_READONLY sperrt es."""

    test_write_needs_admin_and_csrf = None
    test_two_real_instances = None

    def test_only_admin(self):
        body = {"id": "a" * 10}
        narrow = [apikeys.create(scope, scope)[1] for scope in apikeys.SCOPES if scope not in ("read", "admin", "summary")]
        with mock.patch.object(peercompare, "run", return_value=None) as run:
            for path in ("/api/peers/compare", "/api/v1/peers/compare"):
                self.assertEqual(self.request("POST", path, body)[0], 401)
                for key in (self.read_key, self.summary_key, *narrow):
                    self.assertEqual(self.request("POST", path, body, self.bearer(key))[0], 403)
                self.assertEqual(self.request("POST", path, body, self.basic(csrf=False))[0], 403)
                self.assertIn(self.request("GET", path, headers=self.basic())[0], (404, 405))
            with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}):
                self.assertEqual(self.request("POST", "/api/peers/compare", body, self.basic())[0], 403)
            run.assert_not_called()
            self.assertEqual(self.request("POST", "/api/v1/peers/compare", body, self.bearer(self.admin_key))[0], 404)
            self.assertEqual(self.request("POST", "/api/peers/compare", body, self.basic())[0], 404)
            run.side_effect = peercompare.TooSoon(3)
            status, payload = self.request("POST", "/api/peers/compare", body, self.basic())
        self.assertEqual((status, payload["code"], payload["retry_after"]), (429, "RATE_LIMITED", 3))

    def test_partner_values_never_reach_the_log(self):
        with mock.patch.object(peers, "ensure_running", return_value=False), \
                FakePeer(body=fields(ntp_minsources="GEHEIMWERT", gps_select="prefer")) as peer, \
                mock.patch.dict(peercompare._LAST, {"mono": float("-inf")}), \
                mock.patch("sys.stdout") as stdout, mock.patch("sys.stderr") as stderr:
            _, saved = self.request("POST", "/api/peers", {"name": "Keller", "url": peer.url(), "key": KEY}, self.basic())
            status, payload = self.request("POST", "/api/peers/compare", {"id": saved["peer"]["id"]}, self.basic())
            self.request("POST", "/api/peers/delete", {"id": saved["peer"]["id"]}, self.basic())
        self.assertEqual((status, payload["ok"]), (200, True), payload)
        self.assertNotIn("GEHEIMWERT", json.dumps(payload))
        self.assertNotIn(KEY, json.dumps(payload))
        self.assertNotIn("GEHEIMWERT", str(stdout.mock_calls) + str(stderr.mock_calls))

    def test_status_names_the_flag(self):
        with mock.patch.object(peers, "other_ready", side_effect=[None, True, False]):
            self.assertEqual([server.build_status()["restart_alone"] for _ in range(3)], [False, False, True])


@unittest.skipUnless(shutil.which("openssl"), "openssl fehlt")
class TwoServersTest(unittest.TestCase):
    """Zwei echte Serverprozesse mit eigenem Datenverzeichnis; dazu ein NTS-Server mit eigener Zertifizierungsstelle."""

    @classmethod
    def setUpClass(cls):
        nts.CheckTest.setUpClass.__func__(cls)      # ca.crt, gut.crt … in cls.tmp
        cls.nts = nts.NtsServer(os.path.join(cls.tmp, "gut.crt"), os.path.join(cls.tmp, "gut.key")).__enter__()
        cls.addClassCleanup(cls.nts.__exit__)
        cls.ntp = base.FakeNtp(offset=0.0).__enter__()
        cls.addClassCleanup(cls.ntp.__exit__)
        cls.urls = {name: cls.start(name) for name in ("a", "b")}

    ssl = classmethod(nts.CheckTest.ssl.__func__)
    cert = classmethod(nts.CheckTest.cert.__func__)

    @classmethod
    def start(cls, name):
        with socket.create_server(("127.0.0.1", 0)) as sock:
            port = sock.getsockname()[1]
        home = Path(cls.tmp, name)
        for sub in ("data", "run", "etc"):
            (home / sub).mkdir(parents=True)
        env = {"PATH": os.environ["PATH"], "NTPGUI_DATA_DIR": str(home / "data"), "NTPGUI_RUN_DIR": str(home / "run"),
               "CHRONY_CONF": str(home / "etc" / "chrony.conf"), "PTP4L_CONF": str(home / "etc" / "ptp4l.conf"),
               "NTPGUI_NTS_CERT_DIR": str(home / "nts"), "NTPGUI_CHRONYC": str(ROOT / "tests" / "ui" / "fake_chronyc.py"),
               "WEB_BIND": "127.0.0.1", "WEB_PORT": str(port), "SSL_CERT_FILE": os.path.join(cls.tmp, "ca.crt"),
               peers.NTP_PORT_ENV: str(cls.ntp.port), peers.NTS_PORT_ENV: str(cls.nts.port), **LOOPBACK}
        cls.log = home / "server.log"
        with open(cls.log, "wb") as log:
            proc = subprocess.Popen([sys.executable, str(ROOT / "app" / "server.py")], env=env, stdout=log, stderr=log)
        cls.addClassCleanup(proc.wait, 20)
        cls.addClassCleanup(proc.terminate)
        url = f"http://127.0.0.1:{port}"
        for _ in range(150):
            try:
                urllib.request.urlopen(f"{url}/api/setup", timeout=2).close()
                return url
            except OSError:
                time.sleep(0.1)
        raise AssertionError(cls.log.read_text())

    def api(self, name, path, body=None, status=200):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.urls[name] + path, data=data,
                                         headers={"Content-Type": "application/json", "X-NTP-GUI": "1"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                code, raw = response.status, response.read()
        except urllib.error.HTTPError as exc:
            code, raw = exc.code, exc.read()
        self.assertEqual(code, status, raw[:500])
        return json.loads(raw)

    def value(self, name, key):
        return next(f for f in self.api(name, "/api/settings")["fields"] if f["key"] == key)

    def compare(self, peer_id):
        for _ in range(12):
            try:
                return self.api("a", "/api/peers/compare", {"id": peer_id})
            except AssertionError as exc:
                if "RATE_LIMITED" not in str(exc):
                    raise
                time.sleep(1)
        self.fail("dauerhaft gebremst")

    def test_compare_apply_and_nts(self):
        self.assertIs(self.api("a", "/api/status")["restart_alone"], False)          # ohne Eintrag nie eine Rückfrage
        self.api("b", "/api/settings", {"changes": {"web_refresh_seconds": 9, "clients_alarm_ms": 700}})
        summary_key = self.api("b", "/api/apikeys", {"name": "A", "scope": "summary"})["token"]
        read_key = self.api("b", "/api/apikeys", {"name": "A lesen", "scope": "read"})["token"]
        entry = {"name": "Server B", "url": self.urls["b"], "key": summary_key}
        peer = self.api("a", "/api/peers", {**entry, "nts_check": True, "nts_name": nts.NAME})["peer"]

        # Schlüssel ohne „read“: genau das steht in der Antwort.
        out = self.compare(peer["id"])
        self.assertEqual((out["ok"], out["error"], out["rows"]), (False, "scope", []))
        self.assertIn("nur lesen", out["message"])
        self.api("a", "/api/peers", {"id": peer["id"], **entry, "key": KEY})
        self.assertEqual(self.compare(peer["id"])["error"], "key")

        self.api("a", "/api/peers", {"id": peer["id"], **entry, "key": read_key})
        out = self.compare(peer["id"])
        self.assertTrue(out["ok"], out)
        differs = {row["key"]: (row["own"], row["other"]) for row in out["rows"] if row["state"] != "same"}
        self.assertEqual(differs, {"web_refresh_seconds": (5.0, 9.0), "clients_alarm_ms": (0, 700)})

        # Übernehmen und Rückgängig über den normalen Weg; auf B ändert sich nichts.
        self.api("a", "/api/settings/preview", {"changes": {"clients_alarm_ms": 700}})
        self.api("a", "/api/settings", {"changes": {"clients_alarm_ms": 700}})
        self.assertEqual({row["key"] for row in self.compare(peer["id"])["rows"] if row["state"] != "same"}, {"web_refresh_seconds"})
        self.api("a", "/api/settings", {"changes": {}, "defaults": ["clients_alarm_ms"]})
        now = self.value("a", "clients_alarm_ms")
        self.assertEqual((now["value"], now["source"]), (0, "default"))
        self.assertEqual(self.value("b", "clients_alarm_ms")["value"], 700)
        self.assertEqual(self.value("b", "web_refresh_seconds")["value"], 9.0)

        # NTS-Prüfung nach der Antwort des Dashboards; danach ruht sie (höchstens stündlich).
        for _ in range(600):
            entry = self.api("a", "/api/peers")["peers"][0]
            if entry["nts"]:
                break
            time.sleep(0.2)
        self.assertIsNone(entry["nts"]["problem"], entry)
        self.assertEqual(self.nts.hits, 1)
        self.assertIs(self.api("a", "/api/status")["restart_alone"],
                      not any(m["ready"] is True for m in self.api("a", "/api/peers")["group"]["servers"] if m["id"] != "self"))
        text = json.dumps(self.api("a", "/api/events"), ensure_ascii=False)
        self.assertNotIn(nts.NAME, text)
        self.assertNotIn("Server B", text)
        log = "".join(Path(self.tmp, name, "server.log").read_text() for name in ("a", "b"))
        for secret in (summary_key, read_key, KEY, "Traceback"):
            self.assertNotIn(secret, log)


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class FrontendTest(unittest.TestCase):
    def run_js(self, body):
        head = f"""
const i18n = await import({front.mod("i18n.js")});
document.querySelectorAll = () => [];
globalThis.fetch = async () => ({{ ok: true, json: async () => ({DE}) }});
await i18n.initI18n();
"""
        return front.NodeTest.run_js(self, head + body)

    def test_rows_values_and_texts(self):
        out = self.run_js(f"""
const cs = await import({front.mod("pages/comparesettings.js")});
const schema = {{ fields: [{{ key: "gps_select", label: "Rolle", value: "auto", options: [{{ value: "auto", label: "automatisch" }}, {{ value: "prefer", label: "bevorzugen" }}] }},
  {{ key: "clients_alarm_ms", label: "Alarm", value: 700, unit: "ms", options: [] }}, {{ key: "ntp_minsources", label: "Quellen", value: 1 }},
  {{ key: "gnss_guard", label: "Störung", value: "off" }}] }};
const rows = [{{ key: "gps_select", own: "auto", other: "prefer", state: "differs" }}, {{ key: "clients_alarm_ms", own: 0, other: 700, state: "differs" }},
  {{ key: "ntp_minsources", own: 1, other: null, state: "invalid" }}, {{ key: "gnss_guard", own: "off", other: null, state: "missing" }},
  {{ key: "unbekannt", own: 1, other: 2, state: "differs" }}];
const current = cs.currentRows(schema, rows);
const make = (peerCompare, extra = {{}}) => ctx({{ data: () => schema, uiState: {{ peerCompare }}, ...extra }});
const done = (result) => ({{ id: "a", name: "Keller", loading: false, result, error: null, undo: {{}} }});
const evil = cs.compareCard(make({{ ...done({{ ok: false, error: "net", message: "<b>x</b>" }}) }}));
console.log(JSON.stringify({{ states: current.map((r) => [r.key, r.state]), none: cs.compareCard(make(undefined)),
  text: text(cs.compareCard(make(done({{ ok: true, rows }})))), need: text(cs.compareCard(make(done({{ ok: false, error: "scope", rows: [] }})))),
  evil: text(evil), values: [cs.valueText(schema.fields[0], "prefer"), cs.valueText(schema.fields[1], 700), cs.valueText({{}}, true), cs.valueText({{}}, null)],
  readonly: cs.compareButton(ctx({{ readonly: true }}), {{ id: "a" }}) }}));
""")
        self.assertEqual(out["states"], [["gps_select", "differs"], ["clients_alarm_ms", "same"], ["ntp_minsources", "invalid"],
                                         ["gnss_guard", "missing"]])
        self.assertIsNone(out["none"])
        self.assertIn("bevorzugen", out["text"])
        self.assertIn("1 von 4 verglichenen Werten sind gleich", out["text"])
        self.assertIn("nur lesen", out["need"])
        self.assertIn("<b>x</b>", out["evil"])
        self.assertEqual(out["values"], ["bevorzugen", "700 ms", "an", "–"])
        self.assertIsNone(out["readonly"])

    def test_undo_only_while_the_applied_value_stands(self):
        """Hat inzwischen jemand anderes geändert, macht „Rückgängig“ das nicht zunichte."""
        out = self.run_js(f"""
const cs = await import({front.mod("pages/comparesettings.js")});
const st = {{ undo: {{ k: {{ applied: 3, body: {{ changes: {{ k: 1 }} }} }} }} }};
const schema = {{ fields: [{{ key: "ntp_minsources", label: "Quellen", value: 5 }}] }};
const card = (value, undo) => text(cs.compareCard(ctx({{ data: () => (value === null ? undefined : {{ fields: [{{ ...schema.fields[0], value }}] }}),
  dataError: () => (value === null ? {{ status: 503, code: "X", message: "Speicher voll" }} : null),
  uiState: {{ peerCompare: {{ id: "a", name: "Keller", loading: false, error: null, undo,
    result: {{ ok: true, rows: [{{ key: "ntp_minsources", own: 1, other: 3, state: "differs" }}] }} }} }} }})));
const undo = {{ ntp_minsources: {{ applied: 3, body: {{ changes: {{ ntp_minsources: 1 }} }} }} }};
console.log(JSON.stringify([Boolean(cs.undoOf(st, {{ key: "k", own: 3 }})), cs.undoOf(st, {{ key: "k", own: 5 }}), cs.undoOf(st, {{ key: "x", own: 3 }}),
  card(3, undo), card(5, undo), card(null, {{}})]));
""")
        self.assertEqual(out[:3], [True, None, None])
        self.assertIn("Rückgängig", out[3])
        self.assertNotIn("Rückgängig", out[4])
        self.assertNotIn("Wird gelesen", out[5])       # Einstellungen nicht lesbar: sagen statt endlos warten

    def test_restart_question(self):
        out = self.run_js(f"""
const rw = await import({front.mod("restartwarn.js")});
const asked = [];
window.confirm = (q) => {{ asked.push(q); return false; }};
const run = (status) => rw.confirmRestart({{ status }});
const quiet = [run({{}}), run(undefined), run({{ restart_alone: false }}), run({{ restart_alone: null }})];
const before = asked.length;
const results = [run({{ restart_alone: true }}), run({{ holdover_active: true }}), run({{ holdover_active: true, restart_alone: true }})];
console.log(JSON.stringify({{ quiet, before, results, asked }}));
""")
        self.assertEqual((out["quiet"], out["before"]), ([True] * 4, 0))
        self.assertEqual(out["results"], [False] * 3)
        self.assertIn("kein anderer Server meldet sich als bereit", out["asked"][0])
        self.assertNotIn("kein anderer Server", out["asked"][1])
        self.assertIn("kein anderer Server", out["asked"][2])
        self.assertIn("Freilauf-Test", out["asked"][2])

    def test_nts_row(self):
        out = self.run_js(f"""
const inst = await import({front.mod("pages/instances.js")});
const s = (nts) => {{ const x = inst.ntsState(nts); return [x.tone, x.text]; }};
console.log(JSON.stringify([s(null), s({{ problem: null, not_after: 1800000000 }}), s({{ problem: "expired" }}), s({{ problem: "target" }})]));
""")
        self.assertEqual([row[0] for row in out], ["muted", "good", "warn", "muted"])
        self.assertIn("gültig bis", out[1][1])
        self.assertIn("abgelaufen", out[2][1])

    def test_every_restart_by_hand_asks(self):
        for page in ("settings", "setup", "sharedtime", "comparesettings"):
            self.assertIn("confirmRestart(ctx", (front.JS / "pages" / f"{page}.js").read_text(encoding="utf-8"), page)
        for page in ("gps", "gpsquality"):
            self.assertIn("aloneNote(ctx)", (front.JS / "pages" / f"{page}.js").read_text(encoding="utf-8"), page)

    def test_page_only_sets_text(self):
        js = (front.JS / "pages" / "comparesettings.js").read_text(encoding="utf-8")
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "rich("):
            self.assertNotIn(forbidden, js)


if __name__ == "__main__":
    unittest.main()
