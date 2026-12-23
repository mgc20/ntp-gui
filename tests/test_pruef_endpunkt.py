"""Prüf-Endpunkt fürs Monitoring: Recht „check“ und GET /api/v1/check.

* monitorcheck.py: Status 0–3 aus dem Gesamturteil (gleich wie summary), Kurztext ohne Namen/Adressen,
  Leistungsdaten im Nagios-Format, Schwellen aus der Grenze für /readyz, feste Allowlist.
* apikeys/apiv1: neues enges Recht „check“, Endpunkt mit eigener Rechtestufe, Beschreibung in GET /api/v1.
* Am echten HTTP-Handler: check-Schlüssel liest nur /api/v1/check (sonst 403, auch /api/v1/summary), ein
  summary-Schlüssel nicht /api/v1/check; Lese-/Verwaltungsschlüssel und Anmeldung dürfen; ohne Zugang 401.
  Antwort läuft sauber durch den egress-Filter.
"""

import base64
import http.client
import json
import math
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402

import apikeys  # noqa: E402
import apiv1  # noqa: E402
import egress  # noqa: E402
import monitorcheck  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "app" / "static" / "js"

TRACKING = {"synchronised": True, "stratum": 1, "ref_name": "PPS", "system_time_offset": -2.3e-07,
            "root_delay": 1e-06, "root_dispersion": 3.2e-06, "leap_status": "Normal", "local_reference": False,
            "ref_id": "50505300", "ref_address": "192.168.1.5", "frequency": -12.3}
INSIGHTS = [{"level": "info", "title": "Synchron mit ntp.example.org", "text": "192.168.1.20 fragt"}]
CFG = {"web_title": "Zeitserver Keller", "federation_title": True, "gps_enable": False,
       "history_interval": 10.0, "ready_max_error_ms": 100.0}
# Ausgabezeile: LABEL – Text | Leistungsdaten (Nagios-Plugin-Richtlinien: label=wert[einheit];warn;crit;min;max)
LINE_RE = re.compile(r"^(OK|WARNING|CRITICAL|UNKNOWN) – [^|\n]+ \| (\S+=\S+)( \S+=\S+)*\n$")
PERF_RE = re.compile(r"^[a-z_]+=(U|-?\d+(\.\d+)?(s)?)(;[-0-9.:~@]*){0,4}$")


def summary_of(verdict="good", state="good", hints=0, **extra):
    base = {"schema_version": 1, "verdict": verdict, "state": state, "hints": hints, "stratum": 1,
            "offset_s": -2.3e-07, "error_bound_s": 4.5e-06, "reference": "PPS", "gps_fix": None,
            "holdover": False, "version": "1.16.1", "generated": 1790000000}
    base.update(extra)
    return base


class StatusMappingTest(unittest.TestCase):
    def test_mapping_like_summary_verdict(self):
        cases = [("good", "good", 0, "OK"), ("warn", "warn", 1, "WARNING"), ("warn", "syncing", 1, "WARNING"),
                 ("warn", "island", 1, "WARNING"), ("crit", "crit", 2, "CRITICAL"), ("crit", "down", 2, "CRITICAL"),
                 ("warn", "unknown", 3, "UNKNOWN")]
        for verdict, state, status, label in cases:
            with self.subTest(state=state):
                out = monitorcheck.build(summary_of(verdict, state), 100)
                self.assertEqual((out["status"], out["label"]), (status, label))
                self.assertEqual(out["verdict"], verdict)
                self.assertEqual(out["state"], state)

    def test_same_verdict_as_summary_overall(self):
        """Gesamturteil aus summary.overall → Status: jede Kombination wie im Kurzzustand."""
        trackings = [{}, dict(TRACKING), dict(TRACKING, synchronised=False),
                     dict(TRACKING, synchronised=False, local_reference=True)]
        hint_sets = [None, [], [{"level": "warn"}], [{"level": "crit"}], [{"level": "info"}]]
        for tracking in trackings:
            for hints in hint_sets:
                verdict, state, count = summary.overall(tracking, hints)
                status = monitorcheck.status_of(verdict, state)
                with self.subTest(tracking=bool(tracking), hints=hints):
                    if state == "unknown":
                        self.assertEqual(status, 3)
                    else:
                        self.assertEqual(status, {"good": 0, "warn": 1, "crit": 2}[verdict])

    def test_unknown_for_garbage_and_failure(self):
        for verdict in (None, "", "ok", 0, True, "GOOD"):
            with self.subTest(verdict=verdict):
                self.assertEqual(monitorcheck.status_of(verdict, "good"), 3)
        out = monitorcheck.build(None, 100)
        self.assertEqual((out["status"], out["label"]), (3, "UNKNOWN"))
        self.assertEqual(set(out), set(monitorcheck.FIELDS))
        self.assertTrue(monitorcheck.text_line(out).startswith("UNKNOWN – Zustand nicht ermittelbar | "))


class TextAndPerfdataTest(unittest.TestCase):
    def test_text_line_format(self):
        for verdict, state, hints in (("good", "good", 0), ("warn", "warn", 2), ("crit", "crit", 1),
                                      ("crit", "down", None), ("warn", "unknown", None), ("warn", "island", 0)):
            with self.subTest(state=state):
                line = monitorcheck.text_line(monitorcheck.build(summary_of(verdict, state, hints), 100))
                self.assertRegex(line, LINE_RE)
                self.assertEqual(line.count("\n"), 1)
                self.assertEqual(line.count("|"), 1)
                for item in line.split(" | ", 1)[1].split():
                    self.assertRegex(item, PERF_RE)

    def test_example_line(self):
        line = monitorcheck.text_line(monitorcheck.build(summary_of(), 100))
        self.assertEqual(line, "OK – synchron, Stratum 1, Referenz PPS | offset=-0.00000023s;-0.1:0.1;-1:1 "
                               "error_bound=0.0000045s;0.1;1 stratum=1;;;0;16 hints=0;;;0\n")

    def test_short_texts(self):
        texts = {state: monitorcheck.build(summary_of(v, state, h), 100)["text"] for v, state, h in (
            ("warn", "warn", 2), ("crit", "crit", 3), ("crit", "down", None), ("warn", "syncing", 0),
            ("warn", "island", 0), ("warn", "unknown", None))}
        self.assertEqual(texts["warn"], "2 Hinweise in der Übersicht, Stratum 1, Referenz PPS")
        self.assertEqual(texts["crit"], "Störung in der Übersicht (3 Hinweise)")
        self.assertEqual(texts["down"], "chronyd antwortet nicht")
        self.assertEqual(texts["syncing"], "noch nicht synchron")
        self.assertIn("Inselbetrieb", texts["island"])
        self.assertTrue(texts["unknown"].startswith("Hinweise nicht ermittelbar"))
        one = monitorcheck.build(summary_of("warn", "warn", 1), 100)["text"]
        self.assertTrue(one.startswith("1 Hinweis in der Übersicht"))

    def test_missing_values_are_u(self):
        line = monitorcheck.text_line(monitorcheck.build(summary_of(
            "crit", "down", None, stratum=None, offset_s=None, error_bound_s=None, reference=None), 100))
        self.assertIn("offset=U;", line)
        self.assertIn("error_bound=U;", line)
        self.assertIn("stratum=U;", line)
        self.assertIn("hints=U;", line)
        self.assertNotIn("Us", line)

    def test_no_exponent_and_no_pipe_injection(self):
        out = monitorcheck.build(summary_of(offset_s=1e-9, error_bound_s=123.456789), 100)
        line = monitorcheck.text_line(out)
        self.assertNotRegex(line, r"\de-?\d")
        self.assertIn("error_bound=123.456789s", line)
        forged = dict(out, text="a | b=1\nOK – x", label="OK")
        line = monitorcheck.text_line(forged)
        self.assertEqual(line.count("|"), 1)
        self.assertEqual(line.count("\n"), 1)
        self.assertEqual(monitorcheck.text_line(dict(out, label="HACK")).split(" ", 1)[0], "UNKNOWN")

    def test_thresholds_from_ready_limit(self):
        self.assertEqual(monitorcheck.thresholds(100), {"warn_s": 0.1, "crit_s": 1.0})
        self.assertEqual(monitorcheck.thresholds(1), {"warn_s": 0.001, "crit_s": 0.01})
        for bad in (None, "x", 0, -5, float("nan"), float("inf"), 1e9, True):
            with self.subTest(limit=bad):
                self.assertEqual(monitorcheck.thresholds(bad), {"warn_s": 0.1, "crit_s": 1.0})
        line = monitorcheck.text_line(monitorcheck.build(summary_of(), 0.5))
        self.assertIn("offset=-0.00000023s;-0.0005:0.0005;-0.005:0.005", line)

    def test_allowlist_and_values_sanitised(self):
        evil = summary_of(stratum=True, hints=-1, offset_s=float("nan"), error_bound_s="1", reference="ntp.example.org",
                          generated=1.5, title="Keller 52.52, 13.40", gps_fix=True)
        out = monitorcheck.build(evil, 100)
        self.assertEqual(list(out), list(monitorcheck.FIELDS))
        self.assertIsNone(out["stratum"])
        self.assertIsNone(out["hints"])
        self.assertIsNone(out["offset_s"])
        self.assertIsNone(out["error_bound_s"])
        self.assertIsNone(out["reference"])
        self.assertIsNone(out["generated"])
        self.assertNotIn("ntp.example.org", monitorcheck.text_line(out))
        json.dumps(out, allow_nan=False)


class ServerPayloadTest(unittest.TestCase):
    def patches(self, insights=INSIGHTS, cfg=CFG, tracking=TRACKING):
        return [mock.patch.object(server, "_clock_tracking", return_value=tracking),
                mock.patch.object(server, "current_insights", insights if callable(insights) else
                                  mock.Mock(return_value=insights)),
                mock.patch.object(server.settings, "values", return_value=cfg),
                mock.patch.object(server, "clock_extra", return_value={"holdover": False})]

    def run_payload(self, **kw):
        patches = self.patches(**kw)
        for p in patches:
            p.start()
        try:
            return server.check_payload(now=1790000000.0)
        finally:
            for p in reversed(patches):
                p.stop()

    def test_payload_ok_without_title_names_or_addresses(self):
        out = self.run_payload()
        self.assertEqual((out["status"], out["label"]), (0, "OK"))
        self.assertEqual(out["reference"], "PPS")
        self.assertEqual(out["thresholds"], {"warn_s": 0.1, "crit_s": 1.0})
        text = json.dumps(out, ensure_ascii=False) + monitorcheck.text_line(out)
        for secret in ("Keller", "192.168.", "ntp.example.org", "50505300"):
            self.assertNotIn(secret, text)
        self.assertEqual(egress.check_no_leaks(out), [])
        self.assertEqual(egress.check_no_leaks({"text": monitorcheck.text_line(out)}), [])

    def test_payload_same_verdict_as_summary(self):
        for insights in ([], [{"level": "warn", "title": "x"}], [{"level": "crit", "title": "y"}]):
            with self.subTest(insights=insights):
                patches = self.patches(insights=insights)
                for p in patches:
                    p.start()
                try:
                    verdict = server.summary_payload(now=1)["verdict"]
                    status = server.check_payload(now=1)["status"]
                finally:
                    for p in reversed(patches):
                        p.stop()
                self.assertEqual(status, {"good": 0, "warn": 1, "crit": 2}[verdict])

    def test_payload_unknown_when_insights_fail(self):
        def boom():
            raise RuntimeError("nicht ermittelbar")
        out = self.run_payload(insights=boom)
        self.assertEqual((out["status"], out["state"], out["verdict"]), (3, "unknown", "warn"))

    def test_payload_unknown_when_summary_fails(self):
        with mock.patch.object(server, "summary_payload", side_effect=RuntimeError("kaputt")), \
                mock.patch.object(server.settings, "values", return_value=CFG):
            out = server.check_payload()
        self.assertEqual((out["status"], out["label"]), (3, "UNKNOWN"))

    def test_payload_down_without_chrony(self):
        out = self.run_payload(tracking={})
        self.assertEqual((out["status"], out["state"]), (2, "down"))
        self.assertIsNone(out["offset_s"])

    def test_large_offset_keeps_verdict_and_values(self):
        """Abweichung oder Fehlerschranke ab 1 s: das Urteil bleibt CRITICAL/WARNING mit Werten, nicht UNKNOWN."""
        # Werte zur Laufzeit gebildet: Zahlenpaare mit vielen Nachkommastellen (wie eine verstellte Uhr sie liefert)
        cases = (("crit", "crit", 15585014 / 1e7, 15591645 / 1e7, 2), ("warn", "syncing", 123 / 1e7, 123456789 / 1e7, 1),
                 ("warn", "syncing", 12345 / 1e7, 123456789 / 1e7, 1), ("crit", "crit", -123456789 / 1e7, 123462 / 1e4, 2))
        for verdict, state, offset, bound, status in cases:
            with self.subTest(offset=offset, bound=bound):
                state_dict = summary_of(verdict=verdict, state=state, hints=1, stratum=2, reference="NTP",
                                        offset_s=offset, error_bound_s=bound)
                with mock.patch.object(server, "summary_payload", return_value=state_dict), \
                        mock.patch.object(server.settings, "values", return_value=CFG):
                    out = server.check_payload()
                self.assertEqual(out["status"], status)
                self.assertEqual((out["offset_s"], out["error_bound_s"]), (offset, bound))
                line = monitorcheck.text_line(out)
                self.assertTrue(line.startswith(monitorcheck.LABELS[status] + " – "), line)
                self.assertNotIn("=U", line.split("|")[1].split("stratum")[0])

    def test_text_fields_still_checked(self):
        with mock.patch.object(server, "summary_payload", return_value=summary_of()), \
                mock.patch.object(server.settings, "values", return_value=CFG), \
                mock.patch.object(server.monitorcheck, "short_text", return_value="Standort 48.137154, 11.576124"):
            out = server.check_payload()
        self.assertEqual((out["status"], out["text"]), (3, "Zustand nicht ermittelbar"))
        self.assertEqual(set(monitorcheck.TEXT_FIELDS) | {"status", "hints", "stratum", "offset_s", "error_bound_s",
                                                         "thresholds", "generated"}, set(monitorcheck.FIELDS))

    def test_thresholds_follow_setting(self):
        out = self.run_payload(cfg=dict(CFG, ready_max_error_ms=5.0))
        self.assertEqual(out["thresholds"], {"warn_s": 0.005, "crit_s": 0.05})


class CheckScopeTest(unittest.TestCase):
    def test_scope_registered(self):
        self.assertIn("check", apikeys.SCOPES)
        self.assertNotIn("check", apikeys.READ_SCOPES)
        self.assertEqual(apikeys.SCOPE_LABELS["check"], "nur Statusabfrage (Monitoring)")
        self.assertFalse(apikeys.allows("check", "GET"))
        self.assertFalse(apikeys.allows("check", "POST"))
        self.assertEqual(apiv1.required_scope("GET", "/api/v1/check"), "check")
        self.assertEqual(apiv1.required_scope("HEAD", "/api/v1/check"), "check")
        self.assertEqual(apiv1.required_scope("POST", "/api/v1/check"), "admin")
        self.assertEqual(server.NARROW_SCOPES["check"], ("check", "read", "admin"))

    def test_described_in_index(self):
        entry = next(e for e in apiv1.describe()["endpoints"] if e["path"] == "/api/v1/check")
        self.assertEqual(entry["scope"], "check")
        self.assertEqual(entry["response_keys"], list(monitorcheck.FIELDS))
        self.assertIn("format", entry["query"])
        for label in monitorcheck.LABELS:
            self.assertIn(label, entry["description"])
        self.assertIn("„check“", apiv1.describe()["auth"]["bearer"])

    def test_scope_ok_matrix(self):
        handler = server.Handler.__new__(server.Handler)
        paths = ["/api/v1/check", "/api/v1/summary", "/api/v1/status", "/metrics", "/api/v1/events",
                 "/api/v1", "/api/v1/unbekannt"]
        for path in paths:
            for scope in apikeys.SCOPES:
                with self.subTest(path=path, scope=scope):
                    ok = handler._scope_ok({"kind": "key", "scope": scope}, "GET", path)
                    if path == "/api/v1/check":
                        self.assertEqual(ok, scope in ("check", "read", "admin"))
                    elif path == "/api/v1/summary":
                        self.assertEqual(ok, scope in ("summary", "read", "admin"))
                    else:
                        self.assertEqual(ok, scope in ("read", "admin"))
        self.assertFalse(handler._scope_ok({"kind": "key", "scope": "check"}, "POST", "/api/v1/check"))

    def test_ui_and_help(self):
        page = (JS / "pages" / "settings.js").read_text(encoding="utf-8")
        self.assertIn('const SCOPES_WITH_NOTE = ["summary", "check", "backup"];', page)
        for lang in ("de", "en"):
            catalog = json.loads((ROOT / f"app/static/i18n/{lang}.json").read_text(encoding="utf-8"))
            self.assertIn("/api/v1/check", catalog["settings"]["apikey"]["scope_check_note"])
            self.assertTrue(catalog["settings"]["apikey"]["scope_check"])
        helptext = (JS / "help-api.js").read_text(encoding="utf-8")
        self.assertIn("monitoring_check: {", helptext)
        self.assertIn('"monitoring_check"', helptext)
        handbook = (ROOT / "docs" / "handbuch" / "api.md").read_text(encoding="utf-8")
        self.assertIn("/api/v1/check", handbook)
        self.assertIn("docs/integrationen/monitoring.md", handbook)


class CheckHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.password = "pruef" + "-" + "zugang" + "1"
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": cls.password}),
            mock.patch.object(server, "_clock_tracking", return_value=TRACKING),
            mock.patch.object(server, "current_insights", return_value=INSIGHTS),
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
        cls.keys = {scope: apikeys.create(f"Test {scope}", scope)[1] for scope in apikeys.SCOPES}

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

    def request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        data = json.dumps(body).encode() if body is not None else None
        hdrs = dict(headers or {})
        if data is not None:
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        ctype = resp.getheader("Content-Type") or ""
        cache = resp.getheader("Cache-Control") or ""
        conn.close()
        return resp.status, raw, ctype, cache

    def bearer(self, scope):
        return {"Authorization": f"Bearer {self.keys[scope]}"}

    def test_check_key_text(self):
        status, raw, ctype, cache = self.request("GET", "/api/v1/check", self.bearer("check"))
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "text/plain; charset=utf-8")
        self.assertEqual(cache, "no-store")
        line = raw.decode("utf-8")
        self.assertRegex(line, LINE_RE)
        self.assertTrue(line.startswith("OK – synchron, Stratum 1, Referenz PPS | offset="))
        for secret in ("Keller", "192.168.", "ntp.example.org"):
            self.assertNotIn(secret, line)

    def test_check_key_json(self):
        status, raw, ctype, _ = self.request("GET", "/api/v1/check?format=json", self.bearer("check"))
        self.assertEqual(status, 200)
        self.assertTrue(ctype.startswith("application/json"))
        payload = json.loads(raw)
        self.assertEqual(list(payload), list(monitorcheck.FIELDS))
        self.assertEqual(payload["status"], 0)
        self.assertEqual(egress.check_no_leaks(payload), [])

    def test_head_and_bad_format(self):
        status, raw, _, _ = self.request("HEAD", "/api/v1/check", self.bearer("check"))
        self.assertEqual((status, raw), (200, b""))
        status, raw, _, _ = self.request("GET", "/api/v1/check?format=xml", self.bearer("check"))
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"], "VALIDATION")

    def test_check_key_nothing_else(self):
        for path in ("/api/v1/summary", "/api/v1/status", "/api/status", "/api/v1/clients", "/api/settings",
                     "/metrics", "/api/v1", "/api/v1/instance", "/api/v1/events", "/api/history?format=csv",
                     "/api/report", "/", "/api/v1/unbekannt", "/api/v1/time", "/api/apikeys"):
            with self.subTest(path=path):
                status, raw, _, _ = self.request("GET", path, self.bearer("check"))
                self.assertEqual(status, 403)
                if path != "/api/apikeys":
                    self.assertIn("check", json.loads(raw).get("error", ""))
        for path in ("/api/v1/reload", "/api/v1/settings", "/api/v1/clock/signal", "/api/v1/check",
                     "/api/apikeys"):
            with self.subTest(post=path):
                self.assertEqual(self.request("POST", path, self.bearer("check"), {})[0], 403)

    def test_summary_key_not_check(self):
        status, raw, _, _ = self.request("GET", "/api/v1/check", self.bearer("summary"))
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["code"], "FORBIDDEN_SCOPE")
        self.assertEqual(self.request("GET", "/api/v1/check", self.bearer("clock"))[0], 403)

    def test_read_admin_and_login(self):
        for scope in ("read", "admin"):
            with self.subTest(scope=scope):
                self.assertEqual(self.request("GET", "/api/v1/check", self.bearer(scope))[0], 200)
        token = base64.b64encode(f"admin:{self.password}".encode()).decode()
        self.assertEqual(self.request("GET", "/api/v1/check", {"Authorization": "Basic " + token})[0], 200)

    def test_without_access_401(self):
        self.assertEqual(self.request("GET", "/api/v1/check")[0], 401)
        self.assertEqual(self.request("GET", "/api/v1/check", {"Authorization": "Bearer ntpg_" + "B" * 32})[0], 401)

    def test_values_finite(self):
        payload = json.loads(self.request("GET", "/api/v1/check?format=json", self.bearer("read"))[1])
        for key in ("offset_s", "error_bound_s"):
            self.assertTrue(math.isfinite(payload[key]))


if __name__ == "__main__":
    unittest.main()
