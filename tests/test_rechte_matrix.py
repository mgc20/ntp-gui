"""Enge Schlüsselrechte (clock, summary, check, backup) über alle Routen.

Statt handverlesener Pfade: jeder Eintrag in apiv1.ENDPOINTS (v1- und bisheriger Pfad) und jeder in server.py
geroutete Pfad, jeweils mit allen Methoden. Für jedes enge Recht gilt: _scope_ok ist genau dann wahr, wenn der
Pfad genau dieses Recht verlangt (apiv1.required_scope). Dazu ist festgeschrieben, welche Endpunkte ein enges
Recht verlangen – ein neuer Endpunkt mit einem engen Recht (oder ein Eintrag, der es verliert) fällt so auf.
"""

import base64
import http.client
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402

import apikeys  # noqa: E402
import apiv1  # noqa: E402
import confgen  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

NARROW = ("clock", "summary", "check", "backup")
METHODS = ("GET", "HEAD", "POST", "PUT", "DELETE")
# Endpunkte, die ein enges Recht verlangen (Methode, v1-Pfad). Änderungen hier nur mit Bedacht.
EXPECTED_NARROW = {
    ("POST", "/clock/signal"): "clock",
    ("GET", "/summary"): "summary",
    ("GET", "/check"): "check",
    ("GET", "/backup"): "backup",
    ("GET", "/backup/list"): "backup",
}
SERVER_SOURCE = (Path(__file__).resolve().parents[1] / "app" / "server.py").read_text(encoding="utf-8")


def server_paths() -> set[str]:
    """Pfade, die server.py per path == "…", path in (…) oder path.startswith("…") routet."""
    paths = set(re.findall(r'path == "(/[^"\s]{0,200})"', SERVER_SOURCE))
    for group in re.findall(r"path in \(([^)]{0,2000})\)", SERVER_SOURCE):
        paths.update(re.findall(r'"(/[^"\s]{0,200})"', group))
    for prefix in re.findall(r'path\.startswith\("(/[^"\s]{0,200})"\)', SERVER_SOURCE):
        paths.add(prefix.rstrip("/") + "/x")
    return paths


def all_paths() -> set[str]:
    paths = server_paths()
    for entry in apiv1.ENDPOINTS:
        paths.add(apiv1.PREFIX + entry["path"])
        if entry["legacy"]:
            paths.add(entry["legacy"])
    paths.add(apiv1.PREFIX)
    paths.add(apiv1.PREFIX + "/unbekannt")
    return paths


class NarrowScopeMatrixTest(unittest.TestCase):
    def setUp(self):
        self.handler = server.Handler.__new__(server.Handler)

    def test_route_collection_is_complete_enough(self):
        # Schutz vor einem stillen Leerlauf der Sammlung (anderer Codestil in server.py).
        self.assertGreaterEqual(len(server_paths()), 80)
        self.assertGreaterEqual(len(apiv1.ENDPOINTS), 90)
        for path in ("/api/backup", "/api/backup/list", "/metrics", "/api/settings", "/api/restore/apply"):
            self.assertIn(path, all_paths())

    def test_narrow_scopes_known(self):
        self.assertEqual(set(server.NARROW_SCOPES), set(NARROW))
        for scope in NARROW:
            self.assertIn(scope, apikeys.SCOPES)

    def test_endpoints_with_narrow_scope_are_pinned(self):
        found = {(entry["method"], entry["path"]): entry["scope"] for entry in apiv1.ENDPOINTS
                 if entry["scope"] in NARROW}
        self.assertEqual(found, EXPECTED_NARROW)
        for (method, path), scope in EXPECTED_NARROW.items():
            # Nur lesende Methoden für check, summary und backup; nie ein POST außer dem On-Air-Signal.
            self.assertEqual(method, "POST" if scope == "clock" else "GET", path)

    def test_narrow_key_allowed_exactly_where_required(self):
        mismatches = []
        for path in sorted(all_paths()):
            for method in METHODS:
                needed = apiv1.required_scope(method, path)
                for scope in NARROW:
                    ok = self.handler._scope_ok({"kind": "key", "scope": scope}, method, path)
                    if ok != (needed == scope):
                        mismatches.append((scope, method, path, needed, ok))
        self.assertEqual(mismatches, [])

    def test_narrow_endpoints_only_for_their_scope_and_wider_ones(self):
        # Umgekehrt: Ein enger Endpunkt öffnet sich keinem anderen engen Recht; read/admin wie in NARROW_SCOPES.
        for (method, path), scope in EXPECTED_NARROW.items():
            entry = next(e for e in apiv1.ENDPOINTS if e["method"] == method and e["path"] == path)
            for variant in filter(None, (apiv1.PREFIX + path, entry["legacy"])):
                for other in apikeys.SCOPES:
                    with self.subTest(path=variant, scope=other):
                        ok = self.handler._scope_ok({"kind": "key", "scope": other}, method, variant)
                        self.assertEqual(ok, other in server.NARROW_SCOPES[scope])

    def test_session_paths_never_with_a_key(self):
        for path in sorted(all_paths()):
            for method in METHODS:
                if apiv1.required_scope(method, path) != "session":
                    continue
                for scope in apikeys.SCOPES:
                    with self.subTest(path=path, method=method, scope=scope):
                        self.assertFalse(self.handler._scope_ok({"kind": "key", "scope": scope}, method, path))


class NtsCertificateTest(unittest.TestCase):
    """/api/nts/*: Rechte, Gründe und Speichern – jeder Weg mit und ohne /v1."""
    PEM = "-----BEGIN CERTIFICATE-----\nTUlJQg==\n-----END CERTIFICATE-----\n"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.env = {"WEB_USER": "admin", "WEB_PASSWORD": "geheim123", "NTPGUI_RUN_DIR": self.dir,
                    "NTPGUI_REQUEST_DIR": self.dir, "NTPGUI_NTS_CA_DIR": self.dir + "/nts-ca"}
        for patch in (mock.patch.object(settings, "DATA_DIR", self.dir),
                      mock.patch.object(settings, "SETTINGS_FILE", os.path.join(self.dir, "settings.json")),
                      mock.patch.object(settings, "NTS_CONFIG_FILES", (self.dir + "/c.crt", self.dir + "/c.key")),
                      mock.patch.object(confgen, "CUSTOM_CHRONY", self.dir + "/custom.conf"),
                      mock.patch.object(server, "RUN_DIR", self.dir), mock.patch.dict(os.environ, self.env)):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("WEB_READONLY", "NTS_SERVER_CERT", "NTS_SERVER_KEY"):
            os.environ.pop(name, None)
        self.reset()
        self.addCleanup(self.reset)
        self.addCleanup(store.close_all)
        self.addCleanup(server._NTS_REQUESTED.clear)
        self.keys = {scope: apikeys.create(scope, scope)[1] for scope in apikeys.SCOPES}
        self.basic = {"Authorization": "Basic " + base64.b64encode(b"admin:geheim123").decode(), "X-NTP-GUI": "1"}
        httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(stop_http_server, httpd)

    @staticmethod
    def reset():
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()

    def request(self, method, path, body=None, auth="basic"):
        headers = {"X-NTP-GUI": "1"} if auth is None else self.basic if auth == "basic" else \
            {"Authorization": f"Bearer {self.keys[auth]}"}
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        if body is not None:
            headers = {**headers, "Content-Type": "application/json"}
        conn.request(method, path, None if body is None else json.dumps(body), headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            return resp.status, json.loads(raw)
        except ValueError:
            return resp.status, raw

    def put(self, name, data):
        Path(self.dir, name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def found(self, **over):
        item = {"id": 0, "cert": "/certs/live/zeit/fullchain.pem", "key": "/certs/live/zeit/privkey.pem", "names": ["zeit.example.com"],
                "issuer": "Test", "not_after": 1, "reason": "ok", "usable": True, "fremd": "x", **over}
        self.put("nts-found.json", {"scanned": 5, "truncated": False, "traefik": False, "items": [item], "fremd": 1})

    def own(self):
        settings.save({"nts_own_ca": True, "nts_server_enable": True, "nts_server_name": "zeit.example.com"})

    def pending(self):
        path = Path(self.dir, "nts-ca.request")
        text = path.read_text(encoding="utf-8") if path.exists() else None
        path.unlink(missing_ok=True)
        return text

    def both(self, path):
        return "/api/nts/" + path, "/api/v1/nts/" + path

    def test_rights(self):
        self.put("supervisor.pid", "1")
        self.put("ntp-gui-ca.crt", self.PEM)
        self.own()
        for path in self.both("found"):
            for auth in ("basic", *apikeys.SCOPES):
                self.assertEqual(self.request("GET", path, auth=auth)[0], 200 if auth in ("basic", "admin") else 403, (path, auth))
        for name in ("certificate", "ca.crt"):
            for path in self.both(name):
                for auth in ("basic", *apikeys.SCOPES):
                    self.assertEqual(self.request("GET", path, auth=auth)[0],
                                     200 if auth in ("basic", "admin", "read") else 403, (path, auth))
        for path in self.both("certificate"):
            for auth in ("basic", *apikeys.SCOPES):
                server._NTS_REQUESTED.clear()
                self.assertEqual(self.request("POST", path, {"action": "scan"}, auth)[0],
                                 202 if auth in ("basic", "admin") else 403, (path, auth))
                self.assertEqual(self.pending(), "scan" if auth in ("basic", "admin") else None)
        for path in self.both("replace"):
            for auth in apikeys.SCOPES:
                self.assertEqual(self.request("POST", path, {"confirm": True}, auth)[0], 403, (path, auth))
                self.assertIsNone(self.pending())
            server._NTS_REQUESTED.clear()
            self.assertEqual(self.request("POST", path, {"confirm": True}), (202, {"requested": True}))
            self.assertEqual(self.pending(), "replace")

    def test_open_dashboard_cannot_replace(self):
        self.put("supervisor.pid", "1")
        self.own()
        with mock.patch.dict(os.environ):
            os.environ.pop("WEB_USER")
            os.environ.pop("WEB_PASSWORD")
            self.reset()
            for path in self.both("replace"):
                status, payload = self.request("POST", path, {"confirm": True}, None)
                self.assertEqual((status, payload["code"], payload["reason"]), (403, "FORBIDDEN", "password_required"))
            self.assertIsNone(self.pending())
            self.assertFalse(self.request("GET", "/api/nts/certificate", auth=None)[1]["can_replace"])
            self.assertEqual(self.request("GET", "/api/nts/found", auth=None)[0], 200)

    def test_readonly_blocks_every_post(self):
        self.put("supervisor.pid", "1")
        self.own()
        before = settings.values()
        with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}):
            for name, bodies in (("certificate", [{"action": a, "name": "x.example.com"} for a in ("create", "select", "off", "scan")]),
                                 ("replace", [{"confirm": True}])):
                for path in self.both(name):
                    for body in bodies:
                        self.assertEqual(self.request("POST", path, body)[0], 403, (path, body))
            self.assertTrue(self.request("GET", "/api/nts/certificate")[1]["readonly"])
        self.assertIsNone(self.pending())
        self.assertEqual(settings.values(), before)

    def test_reasons(self):
        post = "/api/nts/certificate"
        self.found()

        def answer(path, body):
            status, payload = self.request("POST", path, body)
            return status, payload.get("code"), payload.get("reason")
        self.assertEqual(answer(post, {"action": "create", "name": " "}), (422, "VALIDATION", "name_missing"))
        self.assertEqual(answer(post, {"action": "create", "name": 5}), (422, "VALIDATION", "name_missing"))
        self.assertEqual(answer(post, {"action": "create", "name": "a,b"})[0], 422)
        self.assertEqual(answer(post, {"action": "select", "id": 0, "scanned": 4}), (409, "CONFLICT", "stale_scan"))
        self.assertEqual(answer(post, {"action": "select", "id": True, "scanned": 5})[0], 422)
        self.assertEqual(answer(post, {"action": "weg"})[0], 422)
        self.assertEqual(answer("/api/nts/replace", {"confirm": True}), (409, "CONFLICT", "source_fixed"))
        with mock.patch.dict(os.environ, {"NTS_SERVER_CERT": "/certs/a.pem"}):
            self.assertEqual(answer(post, {"action": "create", "name": "zeit.example.com"}), (409, "CONFLICT", "source_fixed"))
        self.put("c.crt", "kaputt")
        self.assertEqual(answer(post, {"action": "create", "name": "zeit.example.com"}), (409, "CONFLICT", "source_fixed"))
        os.unlink(self.dir + "/c.crt")
        self.assertFalse(os.path.exists(settings.SETTINGS_FILE), "nichts gespeichert")
        self.own()
        self.assertEqual(answer("/api/nts/replace", {})[0], 422)
        self.assertEqual(answer("/api/nts/replace", {"confirm": True})[0], 503, "kein Supervisor")
        self.put("supervisor.pid", "1")
        for path, body in ((post, {"action": "scan"}), ("/api/nts/replace", {"confirm": True})):
            self.assertEqual(self.request("POST", path, body)[0], 202)
            self.pending()
            status, payload = self.request("POST", path, body)
            self.assertEqual((status, payload["code"]), (429, "RATE_LIMITED"))
            self.assertGreater(payload["retry_after"], 0)
        settings.save({"nts_server_name": ""})
        self.assertEqual(answer("/api/nts/replace", {"confirm": True}), (422, "VALIDATION", "name_missing"))

    def test_locked_config_folder_and_custom_chrony(self):
        self.put("supervisor.pid", "1")
        self.own()
        with mock.patch.object(settings, "_present", return_value=None):
            self.assertEqual(self.request("GET", "/api/nts/certificate")[1]["fixed"], "locked")
            for path, body in (("certificate", {"action": "create", "name": "zeit.example.com"}), ("replace", {"confirm": True})):
                status, payload = self.request("POST", "/api/nts/" + path, body)
                self.assertEqual((status, payload["reason"]), (409, "config_locked"))
        self.assertIs(server._own_peer_fields(settings.values(), {})["nts_own_ca"], True)
        self.put("custom.conf", "")
        self.assertIs(server._own_peer_fields(settings.values(), {})["nts_own_ca"], False)

    def test_waiting_request_is_not_overwritten(self):
        self.put("supervisor.pid", "1")
        self.own()
        self.assertEqual(self.request("POST", "/api/nts/replace", {"confirm": True})[0], 202)
        self.assertEqual(self.request("POST", "/api/nts/certificate", {"action": "scan"})[0], 429)
        self.assertEqual(self.pending(), "replace")

    def test_create_select_off(self):
        self.found()
        select = {"action": "select", "id": 0, "scanned": 5, "cert": "/etc/shadow"}
        status, payload = self.request("POST", "/api/nts/certificate", select)
        self.assertEqual(status, 200, payload)
        for key in ("changed", "restart", "reload_triggered"):
            self.assertIn(key, payload)
        cfg = settings.values()
        self.assertEqual((cfg["nts_server_cert"], cfg["nts_server_key"], cfg["nts_server_enable"]),
                         ("/certs/live/zeit/fullchain.pem", "/certs/live/zeit/privkey.pem", True))
        status, payload = self.request("POST", "/api/nts/certificate", {"action": "create", "name": "zeit.example.com"})
        self.assertEqual(status, 200, payload)
        cfg = settings.values()
        self.assertEqual((cfg["nts_own_ca"], cfg["nts_server_enable"], cfg["nts_server_name"], cfg["nts_server_cert"]),
                         (True, True, "zeit.example.com", settings.FIELDS["nts_server_cert"]["default"]))
        self.assertEqual(self.request("GET", "/api/nts/certificate")[1]["source"], "own")
        # „off“: ohne Dateien auch der NTS-Server aus, mit Dateien bleibt er an.
        self.assertEqual(self.request("POST", "/api/nts/certificate", {"action": "off"})[0], 200)
        cfg = settings.values()
        self.assertEqual((cfg["nts_own_ca"], cfg["nts_server_enable"]), (False, False))
        self.own()
        self.put("c.crt", "x")
        self.assertEqual(self.request("POST", "/api/nts/certificate", {"action": "off"})[0], 200)
        cfg = settings.values()
        self.assertEqual((cfg["nts_own_ca"], cfg["nts_server_enable"]), (False, True))

    def test_forged_result_file_cannot_leave_the_allowed_folders(self):
        self.found(cert="/etc/shadow")
        self.assertEqual(self.request("POST", "/api/nts/certificate", {"action": "select", "id": 0, "scanned": 5})[0], 422)
        self.assertFalse(os.path.exists(settings.SETTINGS_FILE))

    def test_answers(self):
        self.assertEqual(self.request("GET", "/api/nts/ca.crt")[0], 404)
        self.assertEqual(self.request("GET", "/api/nts/found")[1],
                         {"scanned": None, "truncated": False, "traefik": False, "items": []})
        self.put("ntp-gui-ca.crt", self.PEM)
        self.assertEqual(self.request("GET", "/api/nts/ca.crt")[1], self.PEM.encode())
        self.found()
        payload = self.request("GET", "/api/nts/found")[1]
        self.assertNotIn("fremd", json.dumps(payload))
        entry = {(e["method"], e["path"]): e for e in apiv1.ENDPOINTS}
        self.assertEqual(set(self.request("GET", "/api/nts/certificate")[1]), set(entry[("GET", "/nts/certificate")]["response_keys"]))
        self.assertEqual(set(payload), set(entry[("GET", "/nts/found")]["response_keys"]))
        self.put("custom.conf", "")
        self.assertEqual(self.request("GET", "/api/nts/certificate")[1]["source"], "custom")


if __name__ == "__main__":
    unittest.main()
