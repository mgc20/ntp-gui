"""Fehlercodes (1.14): Jede JSON-Fehlerantwort der API hat neben „error“ ein Feld „code“.

* apiv1: ERROR_CODES, Standard je HTTP-Status (error_code), Beschreibung unter GET /api/v1 → errors.
* Am echten HTTP-Handler über alle registrierten Routen mit provozierten Fehlern: falscher Schlüssel (AUTH),
  summary-Schlüssel (FORBIDDEN_SCOPE), POST ohne Dashboard-Kopf (CSRF), kaputter Rumpf (VALIDATION),
  WEB_READONLY (READONLY), unbekannte Pfade (NOT_FOUND) – und gezielte Fälle (PEER_INVALID, NETGUARD_BLOCKED,
  falsches bisheriges Passwort, ungültige Einstellungen).
* Statisch: Jede _send_json-Antwort mit Fehlerstatus in server.py trägt „error“ (dann setzt _send_json den Code).
* chrony: Fehlerklasse → CHRONY_TIMEOUT/UNREACHABLE/UNSUPPORTED/FAILED, status.chrony_error.
* Log: Fehlerantworten als Zeile mit Code (gedrosselt, ohne Abfrage und Adressen); logtee-Stempel und
  GET /api/logs?minute=… (Link „Log dieser Minute“).
"""

import ast
import base64
import contextlib
import http.client
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402

import apikeys  # noqa: E402
import apiv1  # noqa: E402
import chrony  # noqa: E402
import diagnostics  # noqa: E402
import notify  # noqa: E402
import peers  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

BASIC = "Basic " + base64.b64encode(b"admin:geheim123").decode()


class CodesTest(unittest.TestCase):
    def test_standard_je_status(self):
        self.assertEqual(apiv1.error_code(400), "VALIDATION")
        self.assertEqual(apiv1.error_code(422), "VALIDATION")
        self.assertEqual(apiv1.error_code(401), "AUTH")
        self.assertEqual(apiv1.error_code(403), "FORBIDDEN")
        self.assertEqual(apiv1.error_code(404), "NOT_FOUND")
        self.assertEqual(apiv1.error_code(429), "RATE_LIMITED")
        self.assertEqual(apiv1.error_code(500), "INTERNAL")
        self.assertEqual(apiv1.error_code(502), "INTERNAL")
        self.assertEqual(apiv1.error_code(418), "VALIDATION")
        self.assertEqual(apiv1.error_code(403, "CSRF"), "CSRF")
        self.assertEqual(apiv1.error_code(403, "GIBT_ES_NICHT"), "FORBIDDEN")   # unbekannte Codes nie durchreichen
        self.assertEqual(apiv1.error_code("x"), "INTERNAL")

    def test_codes_stabil_und_beschrieben(self):
        for code in ("CHRONY_TIMEOUT", "CHRONY_UNREACHABLE", "CHRONY_UNSUPPORTED", "CSRF", "AUTH", "FORBIDDEN_SCOPE",
                     "NETGUARD_BLOCKED", "PEER_INVALID", "VALIDATION"):
            self.assertIn(code, apiv1.ERROR_CODES)
        for code, text in apiv1.ERROR_CODES.items():
            self.assertRegex(code, r"^[A-Z][A-Z0-9_]+$")
            self.assertTrue(text.strip())
        self.assertTrue(set(apiv1.STATUS_CODES.values()) <= set(apiv1.ERROR_CODES))
        doc = apiv1.describe()["errors"]
        self.assertEqual(doc["codes"], apiv1.ERROR_CODES)
        self.assertIn("code", doc["format"])

    def test_chrony_fehlerklassen(self):
        self.assertEqual(chrony.error_code("timeout"), "CHRONY_TIMEOUT")
        self.assertEqual(chrony.error_code("unreachable"), "CHRONY_UNREACHABLE")
        self.assertEqual(chrony.error_code("unsupported"), "CHRONY_UNSUPPORTED")
        self.assertEqual(chrony.error_code("failed"), "CHRONY_FAILED")
        self.assertEqual(chrony.error_code("neu"), "CHRONY_FAILED")
        self.assertIsNone(chrony.error_code(None))
        for code in chrony.ERROR_CODES.values():
            self.assertIn(code, apiv1.ERROR_CODES)

    def test_tracking_merkt_die_fehlerklasse(self):
        with mock.patch.object(chrony, "run", side_effect=chrony.ChronyError("Timeout", kind="timeout")):
            self.assertEqual(chrony.tracking(), {})
            self.assertEqual(chrony.last_tracking_error(), "timeout")
            self.assertEqual(chrony.tracking_query(), ({}, "timeout"))
        with mock.patch.object(chrony, "run", side_effect=chrony.ChronyError("506 Cannot talk to daemon",
                                                                             kind="unreachable")):
            chrony.tracking()
            self.assertEqual(chrony.last_tracking_error(), "unreachable")
        line = "C0000201,192.0.2.1,2,1700000000.0,0.000001,0.000001,0.00002,1.4,-0.001,0.02,0.02,0.0006,64.0,Normal"
        with mock.patch.object(chrony, "run", return_value=line):
            self.assertTrue(chrony.tracking())
            self.assertIsNone(chrony.last_tracking_error())

    def test_status_nennt_den_code(self):
        """build_status: chrony_error nur, wenn chronyd nicht antwortet – mit dem Code der Fehlerklasse."""
        source = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        # Fehlerklasse der eigenen Abfrage: je Thread gemerkt (siehe test_fehlerklasse_je_thread).
        self.assertIn("tracking_kind = chrony.last_tracking_error()", source)
        self.assertIn('"chrony_error": None if tracking else {"code": chrony.error_code(tracking_kind)', source)

    def test_fehlerklasse_je_thread(self):
        """Ein Hintergrund-Thread, der zwischendurch tracking() abfragt, überschreibt die Klasse dieses Threads nicht."""
        with mock.patch.object(chrony, "run", side_effect=chrony.ChronyError("Timeout", kind="timeout")):
            chrony.tracking()

        def other():
            with mock.patch.object(chrony, "run", side_effect=chrony.ChronyError("506", kind="unreachable")):
                chrony.tracking()
            seen.append(chrony.last_tracking_error())
        seen = []
        worker = threading.Thread(target=other)
        worker.start()
        worker.join()
        self.assertEqual(seen, ["unreachable"])
        self.assertEqual(chrony.last_tracking_error(), "timeout")
        status_entry = next(e for e in apiv1.ENDPOINTS if e["path"] == "/status")
        self.assertIn("chrony_error", status_entry["response_keys"])

    def test_eingabefehler_tragen_ihren_code(self):
        with self.assertRaises(peers.PeerError) as caught:
            peers.validate_url("http://169.254.169.254/")
        self.assertEqual(caught.exception.code, "NETGUARD_BLOCKED")
        with self.assertRaises(peers.PeerError) as caught:
            peers.validate_url("ftp://zeit")
        self.assertEqual(caught.exception.code, "PEER_INVALID")
        self.assertIsNone(notify.NotifyError("x").code)


class StaticTest(unittest.TestCase):
    def test_fehlerantworten_in_server_py_tragen_error(self):
        """Jeder _send_json-Aufruf mit einem Fehlerstatus und einem Dict-Literal hat „error“ – dann ergänzt
        _send_json den Code. (Antworten über _error haben ihn ohnehin.)"""
        tree = ast.parse((ROOT / "app" / "server.py").read_text(encoding="utf-8"))
        checked = 0
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "_send_json" and len(node.args) >= 2):
                continue
            status = node.args[1]
            # Auch bedingte Status (HTTPStatus.OK if … else HTTPStatus.SERVICE_UNAVAILABLE): zählt ein Zweig ab 400.
            branches = [status.body, status.orelse] if isinstance(status, ast.IfExp) else [status]
            values = [int(getattr(http.HTTPStatus, b.attr)) for b in branches
                      if isinstance(b, ast.Attribute) and isinstance(b.value, ast.Name) and b.value.id == "HTTPStatus"]
            if not values:
                continue
            if max(values) < 400 or not isinstance(node.args[0], ast.Dict):
                continue
            keys = {k.value for k in node.args[0].keys if isinstance(k, ast.Constant)}
            with self.subTest(line=node.lineno):
                self.assertIn("error", keys)
            checked += 1
        self.assertGreater(checked, 3)


class RoutesTest(unittest.TestCase):
    """Alle registrierten Routen (apiv1.ENDPOINTS, v1- und bisheriger Pfad) mit provozierten Fehlern."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": "geheim123"}),
        ]
        for patch in cls.patches:
            patch.start()
        os.environ.pop("WEB_READONLY", None)
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        _id, cls.summary_key = apikeys.create("Verbund", "summary")

    @classmethod
    def tearDownClass(cls):
        stop_http_server(cls.httpd)
        for patch in reversed(cls.patches):
            patch.stop()
        store.close_all()
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        hdrs = dict(headers or {})
        if body is not None:
            hdrs.setdefault("Content-Type", "application/json")
        with contextlib.redirect_stdout(io.StringIO()):
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
        conn.close()
        payload = None
        if "json" in (resp.getheader("Content-Type") or ""):
            payload = json.loads(raw)
        return resp.status, payload

    def routes(self, method=None):
        out = []
        for entry in apiv1.ENDPOINTS:
            if method and entry["method"] != method:
                continue
            paths = [apiv1.PREFIX + entry["path"]] + ([entry["legacy"]] if entry["legacy"] else [])
            out.extend((entry["method"], path, entry["scope"]) for path in paths)
        self.assertGreater(len(out), 40)
        return out

    def assert_code(self, status, payload, where, expected=None):
        self.assertGreaterEqual(status, 400, where)
        self.assertIsInstance(payload, dict, f"{where}: keine JSON-Fehlerantwort")
        self.assertIn("error", payload, where)
        self.assertIn(payload.get("code"), apiv1.ERROR_CODES, f"{where}: {payload}")
        if expected:
            self.assertEqual(payload["code"], expected, f"{where}: {payload}")

    def test_falscher_schluessel_auth(self):
        for method, path, scope in self.routes():
            if scope == "public":
                continue
            with self.subTest(method=method, path=path):
                body = b"{}" if method == "POST" else None
                status, payload = self.request(method, path, body,
                                               {"Authorization": "Bearer ntpg_" + "x" * 32})
                if path in server.CLOCK_PUBLIC_PATHS and status < 400:
                    continue
                self.assert_code(status, payload, f"{method} {path}", "AUTH")

    def test_summary_schluessel_forbidden_scope(self):
        for method, path, scope in self.routes():
            if scope in ("summary", "public"):
                continue
            with self.subTest(method=method, path=path):
                body = b"{}" if method == "POST" else None
                status, payload = self.request(method, path, body, {"Authorization": f"Bearer {self.summary_key}"})
                self.assert_code(status, payload, f"{method} {path}", "FORBIDDEN_SCOPE")
                self.assertIn("scope_required", payload)

    def test_post_ohne_dashboard_kopf_csrf(self):
        for method, path, _scope in self.routes("POST"):
            with self.subTest(path=path):
                status, payload = self.request("POST", path, b"{}", {"Authorization": BASIC})
                self.assert_code(status, payload, f"POST {path}", "CSRF")

    def test_post_kaputter_rumpf_validation(self):
        for method, path, _scope in self.routes("POST"):
            if path.endswith(("/restore/preview", "/move/upload")):
                continue   # Hochladen einer Datei, kein JSON
            with self.subTest(path=path):
                status, payload = self.request("POST", path, b"[1, 2]", {"Authorization": BASIC, "X-NTP-GUI": "1"})
                self.assert_code(status, payload, f"POST {path}", "VALIDATION")

    def test_readonly(self):
        with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}):
            for method, path, scope in self.routes("POST"):
                if scope == "session" or path.endswith("/restore/preview"):
                    continue
                if (apiv1.resolve(path) or path) in server.READ_ONLY_POSTS:
                    continue   # ändert nichts (Ausgabe prüfen) – eigener Test in test_outputcheck
                with self.subTest(path=path):
                    status, payload = self.request("POST", path, b"{}", {"Authorization": BASIC, "X-NTP-GUI": "1"})
                    self.assert_code(status, payload, f"POST {path}", "READONLY")

    def test_health_bei_chronyd_ausfall(self):
        """/healthz und /readyz (auch unter /api/v1) antworten bei chronyd-Ausfall mit 503 – mit error und code."""
        paths = [apiv1.PREFIX + e["path"] for e in apiv1.ENDPOINTS if e["path"] in ("/healthz", "/readyz")]
        paths += ["/healthz", "/readyz"]
        self.assertEqual(len(paths), 4)
        with mock.patch.object(chrony, "tracking", return_value={}):
            for path in paths:
                server._HEALTHZ_CACHE.update(t=None, tracking=None)
                with self.subTest(path=path):
                    status, payload = self.request("GET", path, None, {"Authorization": BASIC})
                    self.assertEqual(status, 503)
                    self.assert_code(status, payload, path, "CHRONY_UNREACHABLE")
                    self.assertFalse(payload["chrony"])
        server._HEALTHZ_CACHE.update(t=None, tracking=None)

    def test_aktion_an_chronyd_gescheitert_traegt_chrony_code(self):
        headers = {"Authorization": BASIC, "X-NTP-GUI": "1"}
        body = json.dumps({"action": "start", "hours": 1}).encode()
        for kind, code in (("unreachable", "CHRONY_UNREACHABLE"), ("timeout", "CHRONY_TIMEOUT")):
            error = server.holdover.HoldoverError("chronyd antwortet nicht.", conflict=True, kind=kind)
            with self.subTest(kind=kind), mock.patch.object(server.holdover, "action", side_effect=error):
                status, payload = self.request("POST", "/api/holdover", body, headers)
                self.assert_code(status, payload, "holdover", code)
        error = server.gnssguard.GuardError("chronyc selectopts ging nicht", conflict=True, kind="timeout")
        with mock.patch.object(server.gnssguard.GUARD, "action", side_effect=error):
            status, payload = self.request("POST", "/api/gnss", json.dumps({"action": "lock"}).encode(), headers)
        self.assert_code(status, payload, "gnss", "CHRONY_TIMEOUT")
        error = server.holdover.HoldoverError("Es läuft schon ein Holdover-Test.", conflict=True)
        with mock.patch.object(server.holdover, "action", side_effect=error):
            status, payload = self.request("POST", "/api/holdover", body, headers)
        self.assert_code(status, payload, "holdover belegt", "CONFLICT")

    def test_log_nur_fuer_erkannte_anfragen(self):
        """Abweisungen vor der Erkennung (falscher Schlüssel, fremder Host-Name) schreiben keine Logzeile;
        Fehler angemeldeter Anfragen schon (4xx neutral als „Antwort“)."""
        server._API_ERROR_LOG.clear()
        lines = []
        with mock.patch.object(server, "note_api_error", side_effect=lambda *a, **k: lines.append((a, k))):
            for _ in range(3):
                self.request("GET", "/api/v1/status", None, {"Authorization": "Bearer ntpg_" + "x" * 32})
            self.assertEqual(lines, [])
            status, _payload = self.request("POST", "/api/settings", b"{}", {"Authorization": BASIC})
            self.assertEqual(status, 403)
            status, _payload = self.request("GET", "/api/v1/clients", None,
                                            {"Authorization": f"Bearer {self.summary_key}"})
            self.assertEqual(status, 403)
        self.assertEqual([(a[3], k.get("budget", a[4] if len(a) > 4 else None)) for a, k in lines],
                         [("CSRF", "dashboard"), ("FORBIDDEN_SCOPE", "key")])

    def test_unbekannte_pfade(self):
        for method, path in (("GET", "/api/v1/gibt-es-nicht"), ("GET", "/api/gibt-es-nicht"),
                             ("POST", "/api/gibt-es-nicht"), ("POST", "/api/v1")):
            with self.subTest(method=method, path=path):
                headers = {"Authorization": BASIC, "X-NTP-GUI": "1"}
                status, payload = self.request(method, path, b"{}" if method == "POST" else None, headers)
                self.assert_code(status, payload, f"{method} {path}")
                self.assertIn(payload["code"], ("NOT_FOUND", "METHOD_NOT_ALLOWED"))

    def test_gezielte_faelle(self):
        headers = {"Authorization": BASIC, "X-NTP-GUI": "1"}
        status, payload = self.request("POST", "/api/peers", json.dumps(
            {"name": "B", "url": "http://169.254.169.254", "key": "ntpg_" + "a" * 32}).encode(), headers)
        self.assert_code(status, payload, "peers gesperrt", "NETGUARD_BLOCKED")
        status, payload = self.request("POST", "/api/peers", json.dumps({"name": "", "url": "x"}).encode(), headers)
        self.assert_code(status, payload, "peers ungültig", "PEER_INVALID")
        status, payload = self.request("POST", "/api/settings", json.dumps({"changes": {"web_refresh": "abc"}}).encode(),
                                       headers)
        self.assert_code(status, payload, "settings ungültig", "VALIDATION")
        status, payload = self.request("POST", "/api/settings", json.dumps({}).encode(), headers)
        self.assert_code(status, payload, "settings leer", "VALIDATION")
        status, payload = self.request("GET", "/api/v1/sources/report?days=5", None, {"Authorization": BASIC})
        self.assert_code(status, payload, "report days", "VALIDATION")
        status, payload = self.request("POST", "/api/notify/channels", json.dumps(
            {"name": "x", "type": "webhook", "url": "http://169.254.169.254/x"}).encode(), headers)
        self.assert_code(status, payload, "notify gesperrt", "NETGUARD_BLOCKED")


class LogTest(unittest.TestCase):
    def setUp(self):
        server._API_ERROR_LOG.clear()

    def test_pfad_ohne_abfrage_und_adressen(self):
        self.assertEqual(server.log_path_text("/api/clients/192.168.1.5/meta?x=1"), "/api/clients/…/meta")
        self.assertEqual(server.log_path_text("/api/clients/fd00::1"), "/api/clients/…")
        self.assertEqual(server.log_path_text("/api/peers"), "/api/peers")
        self.assertEqual(server.log_path_text(""), "/")

    def test_fehlerzeile_gedrosselt(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for _ in range(server.API_ERROR_LOG_RATE + 5):
                server.note_api_error("POST", "/api/clients/10.0.0.7?q=nas.example", 403, "CSRF")
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), server.API_ERROR_LOG_RATE)
        self.assertEqual(lines[0], "[web] Antwort CSRF (HTTP 403) bei POST /api/clients/…")
        self.assertIn("in dieser Minute nicht im Log", lines[-1])
        self.assertNotIn("10.0.0.7", out.getvalue())
        self.assertNotIn("nas", out.getvalue())
        for line in lines:   # 4xx: Bedienung/Eingabe – neutral, nicht rot und nicht unter „nur Warnungen/Fehler“
            self.assertEqual(diagnostics.line_level(line), "info", line)

    def test_nur_5xx_als_fehler(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            server.note_api_error("GET", "/api/status", 500, "INTERNAL")
            server.note_api_error("POST", "/api/settings", 422, "VALIDATION")
            server.note_api_error("GET", "/api/clients/10.0.0.7", 404, "NOT_FOUND")
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "[web] Fehler INTERNAL (HTTP 500) bei GET /api/status")
        self.assertEqual([diagnostics.line_level(line) for line in lines], ["crit", "info", "info"])

    def test_getrennte_budgets(self):
        """Abrufe mit API-Schlüssel verdrängen die Zeilen des Dashboards nicht."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for _ in range(server.API_ERROR_LOG_RATE + 10):
                server.note_api_error("GET", "/api/v1/clients", 403, "FORBIDDEN_SCOPE", "key")
            server.note_api_error("POST", "/api/settings", 403, "CSRF", "dashboard")
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), server.API_ERROR_LOG_RATE + 1)
        self.assertEqual(lines[-1], "[web] Antwort CSRF (HTTP 403) bei POST /api/settings")

    def test_stempel_jeder_laenge(self):
        """Uhr nahe 1970 (ohne Echtzeituhr vor der ersten Synchronisation): Stempel trotzdem abnehmen."""
        import logtee
        for now in (0, 12, 99999999, 1796204497):
            with self.subTest(now=now):
                line = logtee.stamp(b"[chronyd] x\n", now).decode()
                self.assertEqual(diagnostics.split_stamp(line), (now, "[chronyd] x\n"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ntp-gui.log"
            path.write_text("@12 [chrony] frueh\n", encoding="utf-8")
            with mock.patch.object(diagnostics, "log_path", return_value=str(path)):
                every = diagnostics.logs(10)
                minute = diagnostics.logs(10, minute=diagnostics.parse_minute("1796204460"))
        self.assertEqual(every["lines"][0]["text"], "[chrony] frueh")
        self.assertEqual(every["lines"][0]["source"], "chrony")
        self.assertEqual(minute["lines"], [])

    def test_log_minute(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ntp-gui.log"
            base = 1796204460
            path.write_text("[main] alte Zeile ohne Stempel\n"
                            f"@{base - 300} [web] viel früher\n"
                            f"@{base - 30} [web] kurz davor\n"
                            f"@{base + 15} [web] Fehler CSRF (HTTP 403) bei POST /api/settings\n"
                            f"@{base + 100} [web] kurz danach\n"
                            f"@{base + 400} [web] viel später\n", encoding="utf-8")
            with mock.patch.object(diagnostics, "log_path", return_value=str(path)):
                every = diagnostics.logs(100)
                minute = diagnostics.logs(100, minute=diagnostics.parse_minute(str(base + 15)))
                plain = diagnostics._log_lines(10)
        self.assertEqual([line["t"] for line in every["lines"]], [None, base - 300, base - 30, base + 15, base + 100,
                                                                  base + 400])
        self.assertEqual(every["lines"][3]["text"], "[web] Fehler CSRF (HTTP 403) bei POST /api/settings")
        self.assertEqual(every["lines"][3]["source"], "web")
        self.assertEqual([line["text"] for line in minute["lines"]],
                         ["[web] kurz davor", "[web] Fehler CSRF (HTTP 403) bei POST /api/settings", "[web] kurz danach"])
        self.assertFalse(any(text.startswith("@") for text in plain))   # Diagnosepaket ohne Stempel
        self.assertIsNone(diagnostics.parse_minute("abc"))
        self.assertIsNone(diagnostics.parse_minute("12"))
        self.assertEqual(diagnostics.parse_minute(str(base + 59)), base)


if __name__ == "__main__":
    unittest.main()
