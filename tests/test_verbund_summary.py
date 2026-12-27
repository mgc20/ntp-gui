"""Verbund eigener Instanzen, Grundlage: Recht „summary“ und GET /api/v1/summary.

* apikeys/apiv1: neues Recht „summary“, Endpunkt mit eigener Rechtestufe, Beschreibung in GET /api/v1.
* summary.py: feste Allowlist, Gesamturteil wie die Übersicht, Art der Referenz ohne Namen, Titel nur mit Schalter.
* Am echten HTTP-Handler: summary-Schlüssel liest nur /api/v1/summary (sonst 403), Lese-/Verwaltungsschlüssel
  und Anmeldung lesen ihn auch, ohne Schlüssel/Anmeldung 401. Antwort läuft sauber durch den egress-Filter.
"""

import base64
import http.client
import json
import os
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
import backup  # noqa: E402
import egress  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIELDS = set(summary.FIELDS)
PEER_FIELDS = FIELDS | {"ready", "own_source", "place", "nts_own_ca"}   # nur GET /api/v1/summary

TRACKING = {"synchronised": True, "stratum": 1, "ref_name": "PPS", "system_time_offset": -2.345678e-07,
            "root_delay": 1e-06, "root_dispersion": 3.2e-06, "leap_status": "Normal", "local_reference": False,
            # Werte, die nie in der Antwort stehen dürfen:
            "ref_id": "50505300", "ref_address": "192.168.1.5", "frequency": -12.3, "update_interval": 16.0}
GPS = {"enabled": True, "mode": 3, "lat": 48.1173, "lon": 11.5167, "alt": 34.5, "used": 9, "seen": 14,
       "satellites": [{"PRN": 5, "az": 120, "el": 45, "ss": 40}], "device": "/dev/ttyACM0"}
INSIGHTS = [{"level": "warn", "title": "Zeitserver für alle Adressen offen", "text": "192.168.1.20 fragt",
             "key": "exposure"},
            {"level": "info", "title": "nur Info", "text": "x"}, {"level": "ok", "title": "gut", "text": "y"}]
CFG = {"web_title": "Zeitserver Keller", "federation_title": False, "gps_enable": True,
       "gps_refid": "GPS", "history_interval": 10.0, "allow_networks": ["192.168.0.0/16"]}


def kind_of(ref):
    return server.source_kind(ref, CFG)


def build(tracking=TRACKING, insights=INSIGHTS, cfg=CFG, gps_state=GPS, extra=None, now=1790000000.4):
    return summary.build(tracking, insights, cfg, gps_state, extra or {"holdover": False}, "1.14.0", now, kind_of)


class SummaryBuildTest(unittest.TestCase):
    def test_only_allowlist_fields(self):
        out = build()
        self.assertLessEqual(set(out), FIELDS)
        self.assertEqual(set(out), FIELDS - {"title"})
        self.assertEqual(out["schema_version"], summary.SCHEMA_VERSION)
        self.assertEqual(out["generated"], 1790000000)
        self.assertEqual(out["version"], "1.14.0")

    def test_values(self):
        out = build()
        self.assertEqual((out["verdict"], out["state"], out["hints"]), ("warn", "warn", 1))
        self.assertEqual(out["stratum"], 1)
        self.assertEqual(out["reference"], "PPS")
        self.assertIs(out["gps_fix"], True)
        self.assertIs(out["holdover"], False)
        self.assertEqual(out["offset_s"], -2e-07)  # auf 100 ns gerundet
        self.assertAlmostEqual(out["error_bound_s"], 0.5e-06 + 3.2e-06 + 2.345678e-07, places=7)

    def test_no_names_addresses_position_or_settings(self):
        text = json.dumps(build(cfg=dict(CFG, federation_title=False)), ensure_ascii=False)
        for forbidden in ("192.168", "48.11", "11.51", "ttyACM", "PRN", "Keller", "50505300", "allow",
                          "exposure", "Zeitserver", "lat", "lon"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, text)

    def test_title_only_with_switch(self):
        self.assertNotIn("title", build())
        self.assertNotIn("title", build(cfg={k: v for k, v in CFG.items() if k != "federation_title"}))
        self.assertEqual(build(cfg=dict(CFG, federation_title=True))["title"], "Zeitserver Keller")
        long = build(cfg=dict(CFG, federation_title=True, web_title="A\x00B " + "x" * 200))["title"]
        self.assertTrue(long.startswith("AB "))
        self.assertEqual(len(long), summary.TITLE_MAX)
        self.assertNotIn("title", build(cfg=dict(CFG, federation_title=True, web_title="  ")))

    def test_title_with_location_stays_home(self):
        """Mit eingeschaltetem Schalter: Titel mit Adresse, Koordinaten, Hostname, URL oder Straße geht nicht mit."""
        unsafe = ("Pi 192.168.1.10 bei 52.5200, 13.4050", "Pi bei 52.5200, 13.4050", "Raum 52.52 13.40",
                  "Dach 48.1173", "52°31′N 13°24′E", "Uhr fe80::1", "zeit.example.org", "https://ntfy.sh/meinkanal",
                  "Uhr admin@example.org", "Zeitserver Lindenweg 7", "Hauptstr. 5", "Server 10115 Berlin",
                  "221B Baker Street")
        for title in unsafe:
            with self.subTest(title=title):
                self.assertFalse(summary.title_is_safe(title))
                out = build(cfg=dict(CFG, federation_title=True, web_title=title))
                self.assertNotIn("title", out)
                self.assertEqual(egress.check_no_leaks(out), [])
        for title in ("Studio", "Zeitserver Keller", "NTP / PTP Time Server", "Pi 4 Wohnzimmer", "Rack 2 Uhr 3"):
            with self.subTest(title=title):
                self.assertTrue(summary.title_is_safe(title))
                self.assertEqual(build(cfg=dict(CFG, federation_title=True, web_title=title))["title"], title)

    def test_unknown_hints_never_good(self):
        """Lassen sich die Hinweise nicht ermitteln, ist das Urteil nie good und hints null."""
        self.assertEqual(summary.overall(TRACKING, None), ("warn", "unknown", None))
        self.assertEqual(summary.overall({}, None), ("crit", "down", None))
        self.assertEqual(summary.overall(dict(TRACKING, synchronised=False), None), ("warn", "syncing", None))
        for broken in (None, "kaputt", {"level": "crit"}):
            with self.subTest(insights=broken):
                out = build(insights=broken)
                self.assertEqual((out["verdict"], out["state"]), ("warn", "unknown"))
                self.assertIsNone(out["hints"])
        self.assertIn("unknown", summary.STATES)

    def test_verdict_like_overview(self):
        crit = [{"level": "crit", "title": "x"}, {"level": "warn", "title": "y"}]
        self.assertEqual(summary.overall({}, crit), ("crit", "down", 2))
        self.assertEqual(summary.overall(TRACKING, crit), ("crit", "crit", 2))
        self.assertEqual(summary.overall(dict(TRACKING, synchronised=False), []), ("warn", "syncing", 0))
        self.assertEqual(summary.overall(dict(TRACKING, synchronised=False, local_reference=True), []),
                         ("warn", "island", 0))
        self.assertEqual(summary.overall(TRACKING, [{"level": "info"}, "kaputt", None]), ("good", "good", 0))

    def test_reference_categories(self):
        cases = {"PPS": "PPS", "GPS": "GPS", "NMEA": "GPS", "PHC0": "PTP", "DCF": "DCF77", "XYZ1": "REFCLOCK"}
        for ref, expected in cases.items():
            with self.subTest(ref=ref):
                self.assertEqual(summary.reference(dict(TRACKING, ref_name=ref), kind_of), expected)
        self.assertEqual(summary.reference(dict(TRACKING, stratum=2, ref_name="ntp.example.org"), kind_of), "NTP")
        self.assertEqual(summary.reference(dict(TRACKING, local_reference=True), kind_of), "LOCAL")
        self.assertIsNone(summary.reference(dict(TRACKING, synchronised=False), kind_of))
        self.assertIsNone(summary.reference({}, kind_of))
        for ref in ("PPS", "PHC0", "XYZ1", "pool.ntp.org"):
            self.assertIn(summary.reference(dict(TRACKING, ref_name=ref), kind_of), summary.REFERENCES)

    def test_gps_fix_and_holdover(self):
        self.assertIsNone(build(cfg=dict(CFG, gps_enable=False))["gps_fix"])
        self.assertIsNone(build(gps_state=None)["gps_fix"])
        self.assertIs(build(gps_state=dict(GPS, mode=1))["gps_fix"], False)
        self.assertIs(build(extra={"holdover": True})["holdover"], True)
        self.assertIsNone(build(extra={"holdover": "ja"})["holdover"])
        self.assertIsNone(build(tracking={}, extra={"holdover": True})["holdover"])

    def test_down_without_tracking(self):
        out = build(tracking={}, insights=[])
        self.assertEqual((out["verdict"], out["state"]), ("crit", "down"))
        for key in ("stratum", "offset_s", "error_bound_s", "reference"):
            self.assertIsNone(out[key])

    def test_odd_numbers(self):
        out = build(tracking=dict(TRACKING, system_time_offset=float("nan"), root_delay=True, stratum=16))
        self.assertIsNone(out["offset_s"])
        self.assertIsNone(out["error_bound_s"])
        self.assertIsNone(out["stratum"])
        json.dumps(out, allow_nan=False)

    def test_egress_filter_finds_nothing(self):
        for cfg in (CFG, dict(CFG, federation_title=True, web_title="Studio")):
            out = build(cfg=cfg)
            with self.subTest(title=cfg.get("federation_title")):
                self.assertEqual(egress.check_no_leaks(out), [])
                raw = json.dumps(out, ensure_ascii=False).encode()
                self.assertEqual(egress.check_no_leaks(raw), [])
                self.assertEqual(egress.backstop({"summary.json": raw}), [])
                clean, _report = egress.sanitize(out, "diagnostics")
                self.assertEqual(clean, out, "der Filter ändert nichts an der Antwort")

    def test_payload_in_server_uses_sources(self):
        with mock.patch.object(server, "_clock_tracking", return_value=TRACKING), \
                mock.patch.object(server, "current_insights", return_value=INSIGHTS), \
                mock.patch.object(server.gps, "status", return_value=GPS), \
                mock.patch.object(server.settings, "values", return_value=dict(CFG, federation_title=True)), \
                mock.patch.object(server, "clock_extra", return_value={"holdover": False, "ptp_state": "off"}):
            out = server.summary_payload(now=1790000000.0)
        self.assertEqual(set(out), FIELDS)
        self.assertEqual(out["reference"], "PPS")
        self.assertEqual(out["version"], server.VERSION)

    def test_payload_in_server_insights_fail(self):
        def boom():
            raise RuntimeError("Status nicht ermittelbar")
        tracking = dict(TRACKING, stratum=2, ref_name="ntp.example.org")
        with mock.patch.object(server, "_clock_tracking", return_value=tracking), \
                mock.patch.object(server, "current_insights", boom), \
                mock.patch.object(server.settings, "values", return_value=dict(CFG, gps_enable=False)), \
                mock.patch.object(server, "clock_extra", return_value={"holdover": False}):
            out = server.summary_payload(now=1)
        self.assertNotEqual(out["verdict"], "good")
        self.assertEqual((out["verdict"], out["state"]), ("warn", "unknown"))
        self.assertIsNone(out["hints"])
        json.dumps(out, allow_nan=False)

    def test_payload_in_server_drops_unsafe_title(self):
        cfg = dict(CFG, federation_title=True, web_title="Pi 192.168.1.10 bei 52.5200, 13.4050")
        with mock.patch.object(server, "_clock_tracking", return_value=TRACKING), \
                mock.patch.object(server, "current_insights", return_value=[]), \
                mock.patch.object(server.gps, "status", return_value=GPS), \
                mock.patch.object(server.settings, "values", return_value=cfg), \
                mock.patch.object(server, "clock_extra", return_value={"holdover": False}):
            out = server.summary_payload(now=1)
            self.assertNotIn("title", out)
            self.assertEqual(egress.check_no_leaks(out), [])
            # Schlussprüfung im Server greift auch, falls summary.title_is_safe etwas übersähe.
            with mock.patch.object(summary, "title_is_safe", return_value=True):
                self.assertNotIn("title", server.summary_payload(now=1))


class SummaryScopeTest(unittest.TestCase):
    def test_scope_registered(self):
        self.assertIn("summary", apikeys.SCOPES)
        self.assertNotIn("summary", apikeys.READ_SCOPES)
        self.assertIn("summary", apikeys.SCOPE_LABELS)
        self.assertFalse(apikeys.allows("summary", "GET"))
        self.assertFalse(apikeys.allows("summary", "POST"))
        self.assertEqual(apiv1.required_scope("GET", "/api/v1/summary"), "summary")
        self.assertEqual(apiv1.required_scope("HEAD", "/api/v1/summary"), "summary")
        self.assertEqual(apiv1.required_scope("POST", "/api/v1/summary"), "admin")

    def test_described_in_index(self):
        entry = next(e for e in apiv1.describe()["endpoints"] if e["path"] == "/api/v1/summary")
        self.assertEqual(entry["scope"], "summary")
        self.assertEqual(set(entry["response_keys"]), PEER_FIELDS)
        text = json.dumps(entry, ensure_ascii=False)
        for state in summary.STATES:
            with self.subTest(state=state):
                self.assertIn(state, text)
        self.assertIn("summary", apiv1.describe()["auth"]["bearer"])

    def test_setting_default_off_and_in_backup_review(self):
        field = settings.FIELDS["federation_title"]
        self.assertIs(field["default"], False)
        self.assertEqual(field["type"], "bool")
        self.assertIn("federation_title", backup.SECURITY_SETTINGS)

    def test_docs(self):
        handbook = (ROOT / "docs" / "handbuch" / "api.md").read_text(encoding="utf-8")
        self.assertIn("/api/v1/summary", handbook)
        self.assertIn("FEDERATION_TITLE", handbook)
        helptext = (ROOT / "app/static/js/help-api.js").read_text(encoding="utf-8")
        self.assertIn("federation_summary", helptext)
        self.assertIn("/api/v1/summary", helptext)
        self.assertIn("`unknown`", handbook)
        self.assertIn("unknown", helptext)
        labels = {}
        for lang in ("de", "en"):
            catalog = json.loads((ROOT / f"app/static/i18n/{lang}.json").read_text(encoding="utf-8"))
            self.assertTrue(catalog["settings"]["apikey"]["scope_summary_note"])
            labels[lang] = [catalog["settings"]["apikey"][f"scope_{scope}"] for scope in apikeys.SCOPES]
            self.assertTrue(all(labels[lang]))
        # Deutsch gleich wie die Bezeichnung vom Server; Englisch vollständig übersetzt (keine Mischsprache).
        self.assertEqual(labels["de"], [apikeys.SCOPE_LABELS[scope] for scope in apikeys.SCOPES])
        self.assertFalse(set(labels["de"]) & set(labels["en"]))
        de = json.loads((ROOT / "app/static/i18n/de.json").read_text(encoding="utf-8"))
        self.assertIn("meine Server", de["settings"]["apikey"]["scope_summary"])
        self.assertTrue(de["settings"]["apikey"]["scope_summary_note"].startswith("Damit fragt ein anderer deiner Server"))
        page = (ROOT / "app/static/js/pages/settings.js").read_text(encoding="utf-8")
        self.assertIn('const API_KEY_SCOPES = ["read", "admin", "clock", "summary", "check", "backup"];', page)
        self.assertEqual(list(apikeys.SCOPES), ["read", "admin", "clock", "summary", "check", "backup"])
        self.assertIn("badge(scopeLabel(key.scope, key.scope_label)", page)
        for german in ('text: "nur lesen"', 'text: "lesen und verwalten"', 'text: "nur On-Air-Signal der Uhr"'):
            self.assertNotIn(german, page)


class SummaryHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": "geheim123"}),
            mock.patch.object(server, "_clock_tracking", return_value=TRACKING),
            mock.patch.object(server, "current_insights", return_value=INSIGHTS),
            mock.patch.object(server.gps, "status", return_value=GPS),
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
        cls.summary_id, cls.summary_key = apikeys.create("Andere Instanz", "summary")
        cls.read_id, cls.read_key = apikeys.create("Lesen", "read")
        cls.admin_id, cls.admin_key = apikeys.create("Verwalten", "admin")
        cls.clock_id, cls.clock_key = apikeys.create("Uhr", "clock")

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
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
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

    def test_summary_key_reads_summary(self):
        status, payload = self.request("GET", "/api/v1/summary", headers=self.bearer(self.summary_key))
        self.assertEqual(status, 200)
        self.assertEqual(set(payload), PEER_FIELDS - {"title"}, "Titel fehlt bei ausgeschaltetem Schalter")
        self.assertEqual(payload["reference"], "PPS")
        self.assertEqual(egress.check_no_leaks(payload), [])

    def test_summary_key_nothing_else(self):
        for path in ("/api/v1/status", "/api/v1/clients", "/api/settings", "/api/v1/settings", "/metrics",
                     "/api/v1", "/api/v1/instance", "/api/status", "/", "/api/v1/unbekannt", "/api/v1/time"):
            with self.subTest(path=path):
                status, payload = self.request("GET", path, headers=self.bearer(self.summary_key))
                # /api/v1/time: Ohne clock_public gilt die Uhr wie das Dashboard – auch hier kein Zugriff.
                self.assertEqual(status, 403)
                self.assertIn("summary", payload.get("error", ""))
        for path in ("/api/v1/reload", "/api/v1/settings", "/api/v1/clock/signal", "/api/v1/summary"):
            with self.subTest(post=path):
                self.assertEqual(self.request("POST", path, {}, self.bearer(self.summary_key))[0], 403)

    def test_other_scopes_and_login(self):
        for token in (self.read_key, self.admin_key):
            self.assertEqual(self.request("GET", "/api/v1/summary", headers=self.bearer(token))[0], 200)
        basic = {"Authorization": "Basic " + base64.b64encode(b"admin:geheim123").decode()}
        self.assertEqual(self.request("GET", "/api/v1/summary", headers=basic)[0], 200)
        status, payload = self.request("GET", "/api/v1/summary", headers=self.bearer(self.clock_key))
        self.assertEqual(status, 403)

    def test_without_key_or_login_401(self):
        self.assertEqual(self.request("GET", "/api/v1/summary")[0], 401)
        self.assertEqual(self.request("GET", "/api/v1/summary", headers=self.bearer("ntpg_" + "A" * 32))[0], 401)

    def test_create_summary_key_via_login(self):
        basic = {"Authorization": "Basic " + base64.b64encode(b"admin:geheim123").decode(), "X-NTP-GUI": "1"}
        status, payload = self.request("POST", "/api/apikeys", {"name": "Zweitinstanz", "scope": "summary"}, basic)
        self.assertEqual(status, 200)
        self.assertEqual(payload["scope"], "summary")
        self.assertIn("meine Server", payload["scope_label"])
        self.assertTrue(apikeys.revoke(payload["id"]))


if __name__ == "__main__":
    unittest.main()
