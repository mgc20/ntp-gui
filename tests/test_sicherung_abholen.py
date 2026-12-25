"""Sicherung abholen lassen (1.16): enges Schlüsselrecht „backup“.

* apikeys/apiv1: Recht „backup“ gilt genau für GET /api/v1/backup und /api/v1/backup/list (auch die bisherigen
  Pfade /api/backup…); Zurückspielen und alles andere bleibt „admin“ bzw. „read“.
* backup.PickupGate: höchstens eine Abholung je Minute und Schlüssel, mit Testuhr; erste Abholung immer frei.
* backup.pickup_event: Stufe info, nur die Kennung, ohne Benachrichtigung und ohne „behoben“.
* Am echten HTTP-Handler: backup-Schlüssel 200 auf Download und Liste, 403 auf Zurückspielen, Einstellungen und
  alle anderen Seiten; ein Ereignis je Abholung; 429 mit Retry-After bei der zweiten Abholung in 60 s; das
  Archiv besteht die Prüfung aus der Anleitung.
* Dialog, Hilfe, README und Anleitung.
"""

import base64
import gzip
import http.client
import io
import json
import os
import re
import shutil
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
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402
from test_backup import _DataDir, populate  # noqa: E402

import apikeys  # noqa: E402
import apiv1  # noqa: E402
import backup  # noqa: E402
import egress  # noqa: E402
import events  # noqa: E402
import notify  # noqa: E402
import server  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "app" / "static" / "js"
DOC = ROOT / "docs" / "integrationen" / "sicherung-abholen.md"


class FakeClock:
    def __init__(self, now=5.0):   # bewusst klein: wie time.monotonic() kurz nach dem Start eines Rechners
        self.now = now

    def __call__(self):
        return self.now


def doc_checker() -> str:
    """Das Prüfprogramm aus der Anleitung (erster ```python-Block)."""
    text = DOC.read_text(encoding="utf-8")
    match = re.search(r"```python\n(.*?)```", text, re.S)
    assert match, "Prüfprogramm fehlt in der Anleitung"
    return match.group(1)


class ScopeTest(unittest.TestCase):
    def test_scope_registered(self):
        self.assertIn("backup", apikeys.SCOPES)
        self.assertNotIn("backup", apikeys.READ_SCOPES)
        self.assertEqual(apikeys.SCOPE_LABELS["backup"], "nur Sicherung abholen")
        self.assertFalse(apikeys.allows("backup", "GET"))
        self.assertFalse(apikeys.allows("backup", "POST"))
        self.assertEqual(server.NARROW_SCOPES["backup"], ("backup", "admin"))

    def test_required_scope(self):
        for path in ("/api/v1/backup", "/api/backup", "/api/v1/backup/list", "/api/backup/list"):
            with self.subTest(path=path):
                self.assertEqual(apiv1.required_scope("GET", path), "backup")
                self.assertEqual(apiv1.required_scope("HEAD", path), "backup")
                self.assertEqual(apiv1.required_scope("POST", path), "admin")
        for path in ("/api/v1/restore/preview", "/api/v1/restore/apply", "/api/v1/restore/cancel"):
            with self.subTest(path=path):
                self.assertEqual(apiv1.required_scope("POST", path), "admin")

    def test_scope_ok_matrix(self):
        handler = server.Handler.__new__(server.Handler)
        gets = ["/api/v1/backup", "/api/backup", "/api/v1/backup/list", "/api/backup/list", "/api/v1/status",
                "/api/settings", "/metrics", "/api/v1/events", "/api/v1", "/api/v1/check", "/api/v1/summary",
                "/api/diagnostics/bundle", "/api/v1/unbekannt"]
        for path in gets:
            for scope in apikeys.SCOPES:
                with self.subTest(path=path, scope=scope):
                    ok = handler._scope_ok({"kind": "key", "scope": scope}, "GET", path)
                    if "backup" in path:
                        self.assertEqual(ok, scope in ("backup", "admin"))
                    elif path == "/api/v1/check":
                        self.assertEqual(ok, scope in ("check", "read", "admin"))
                    elif path == "/api/v1/summary":
                        self.assertEqual(ok, scope in ("summary", "read", "admin"))
                    else:
                        self.assertEqual(ok, scope in ("read", "admin"))
        for path in ("/api/v1/restore/preview", "/api/v1/restore/apply", "/api/v1/restore/cancel",
                     "/api/v1/backup", "/api/v1/settings", "/api/v1/reload"):
            with self.subTest(post=path):
                self.assertFalse(handler._scope_ok({"kind": "key", "scope": "backup"}, "POST", path))
        self.assertTrue(handler._scope_ok({"kind": "basic"}, "GET", "/api/v1/backup"))

    def test_described_in_index(self):
        info = apiv1.describe()
        self.assertIn("„backup“", info["auth"]["bearer"])
        for path in ("/api/v1/backup", "/api/v1/backup/list"):
            entry = next(e for e in info["endpoints"] if e["path"] == path and e["method"] == "GET")
            self.assertEqual(entry["scope"], "backup")
        entry = next(e for e in info["endpoints"] if e["path"] == "/api/v1/backup")
        self.assertIn("Ereignisprotokoll", entry["description"])
        self.assertIn("429", entry["description"])


class PickupGateTest(unittest.TestCase):
    def test_once_per_interval_per_key(self):
        clock = FakeClock()
        gate = backup.PickupGate(60, clock=clock)
        self.assertEqual(gate.take("abcd1234"), 0.0)   # erste Abholung frei, auch bei kleiner Uhr
        self.assertAlmostEqual(gate.take("abcd1234"), 60.0)
        self.assertEqual(gate.take("efgh5678"), 0.0)   # je Schlüssel getrennt
        clock.now += 59.5
        self.assertAlmostEqual(gate.take("abcd1234"), 0.5)
        clock.now += 0.5
        self.assertEqual(gate.take("abcd1234"), 0.0)

    def test_refund(self):
        gate = backup.PickupGate(60, clock=FakeClock())
        self.assertEqual(gate.take("abcd1234"), 0.0)
        gate.refund("abcd1234")
        self.assertEqual(gate.take("abcd1234"), 0.0)
        gate.refund("gibt-es-nicht")   # wirft nicht

    def test_bounded(self):
        clock = FakeClock()
        gate = backup.PickupGate(60, clock=clock)
        for i in range(backup.PICKUP_MAX_KEYS + 10):
            clock.now += 0.001
            gate.take(f"k{i:07d}")
        self.assertLessEqual(len(gate._last), backup.PICKUP_MAX_KEYS)

    def test_default_interval(self):
        self.assertEqual(backup.PICKUP_INTERVAL, 60)
        self.assertEqual(server.BACKUP_PICKUP_INTERVAL, 60)


class PickupEventTest(unittest.TestCase):
    def test_event_fields(self):
        with mock.patch.object(events, "emit") as emit:
            backup.pickup_event("abcd1234", stored=False)
            backup.pickup_event("ab/../x", stored=True)
        kind, level, title, data = emit.call_args_list[0].args
        self.assertEqual((kind, level), ("backup", "info"))
        self.assertEqual(title, "Sicherung per API-Schlüssel abgeholt (Kennung abcd1234)")
        self.assertEqual(data, {"subject": "pickup", "key": "abcd1234", "stored": False, "notify": False,
                                "resolves": False})
        self.assertEqual(emit.call_args_list[0].kwargs, {"source": "api"})
        kind, level, title, data = emit.call_args_list[1].args
        self.assertEqual(title, "Gespeicherte Sicherung per API-Schlüssel abgeholt (Kennung ?)")
        self.assertEqual(data["key"], "?")

    def test_title_survives_privacy_filter(self):
        # Die Kennung muss im Diagnosepaket lesbar bleiben und zählt nicht als entfernte Zugangsdaten.
        for ident in ("abcd1234", "aB3_-x9Z", "ntpgntpg"):
            with mock.patch.object(events, "emit") as emit:
                backup.pickup_event(ident, stored=False)
            title = emit.call_args.args[2]
            for purpose in ("diagnostics", "notify"):
                text, report = egress.sanitize_text(title, purpose)
                self.assertEqual(report["removed"], {}, (ident, purpose))
                self.assertEqual(text, title)
                self.assertIn(ident, text)

    def test_event_never_raises(self):
        with mock.patch.object(events, "emit", side_effect=RuntimeError("kaputt")):
            backup.pickup_event("abcd1234", stored=False)

    def test_not_sent_and_resolves_nothing(self):
        event = {"kind": "backup", "level": "info", "title": "Sicherung per API-Schlüssel abgeholt (Kennung abcd1234)",
                 "data": {"subject": "pickup", "key": "abcd1234", "notify": False, "resolves": False}, "t": 1.0}
        self.assertFalse(notify.resolves(event))
        self.assertNotEqual(notify.subject_key(event), "backup:nightly")


class PickupHttpTest(_DataDir, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = "abhol" + "-" + "zugang" + "7"
        cls.env = mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": cls.password})
        cls.env.start()
        os.environ.pop("WEB_READONLY", None)
        server.AUTH_CACHE.clear()
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        stop_http_server(cls.httpd)
        cls.env.stop()
        server.AUTH_CACHE.clear()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ntpgui-abholen-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self.stop_dirs)
        self.use_dir(os.path.join(self.tmp, "daten"))
        self.addCleanup(server.AUTH_CACHE.clear)
        populate(time.time())
        self.clock = FakeClock()
        gate = mock.patch.object(server, "BACKUP_PICKUP", backup.PickupGate(60, clock=self.clock))
        gate.start()
        self.addCleanup(gate.stop)
        self.keys = {}
        for scope in apikeys.SCOPES:
            ident, token = apikeys.create(f"Test {scope}", scope)
            self.keys[scope] = (ident, token)

    def request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request(method, path, body=body, headers=dict(headers or {}))
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, raw, resp

    def bearer(self, scope):
        return {"Authorization": f"Bearer {self.keys[scope][1]}"}

    def pickups(self):
        rows = events.query(kinds=["backup"], limit=50)
        return [r for r in rows if (r.get("data") or {}).get("subject") == "pickup"]

    def check_archive(self, raw):
        path = os.path.join(self.tmp, "abgeholt.tar.gz")
        with open(path, "wb") as handle:
            handle.write(raw)
        script = os.path.join(self.tmp, "pruefen.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(doc_checker())
        result = subprocess.run([sys.executable, "-I", script, path], capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "ok"), result.stderr)
        return path

    def test_download_list_and_event(self):
        status, raw, resp = self.request("GET", "/api/v1/backup", self.bearer("backup"))
        self.assertEqual(status, 200)
        self.assertEqual(resp.getheader("Content-Type"), "application/gzip")
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")
        self.assertRegex(resp.getheader("Content-Disposition"), r'filename="ntp-gui-sicherung-\d{8}-\d{4}\.tar\.gz"')
        path = self.check_archive(raw)
        # Das Archiv enthält weder diesen Schlüssel noch seinen Hash.
        with tarfile.open(path, "r:gz") as archive:
            blob = b"".join(archive.extractfile(m).read() for m in archive.getmembers() if m.isfile())
        self.assertNotIn(self.keys["backup"][1].encode(), blob)
        self.assertNotIn(apikeys.hash_token(self.keys["backup"][1]).encode(), blob)
        rows = self.pickups()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["level"], "info")
        self.assertEqual(rows[0]["source"], "api")
        ident = self.keys["backup"][0]
        self.assertIn(f"(Kennung {ident})", rows[0]["title"])
        self.assertNotIn("ntpg_", rows[0]["title"])
        self.assertNotIn("Test backup", json.dumps(rows[0], ensure_ascii=False))   # kein frei gewählter Name
        self.assertNotIn(self.keys["backup"][1], json.dumps(rows[0]))

        status, raw, _ = self.request("GET", "/api/v1/backup/list", self.bearer("backup"))
        self.assertEqual(status, 200)
        self.assertIn("backups", json.loads(raw))
        self.assertEqual(self.request("GET", "/api/backup/list", self.bearer("backup"))[0], 200)
        self.assertEqual(self.request("HEAD", "/api/v1/backup/list", self.bearer("backup"))[0], 200)
        self.assertEqual(len(self.pickups()), 1)   # die Liste ist keine Abholung

    def test_rate_limit_per_key(self):
        self.assertEqual(self.request("GET", "/api/v1/backup", self.bearer("backup"))[0], 200)
        status, raw, resp = self.request("GET", "/api/v1/backup", self.bearer("backup"))
        self.assertEqual(status, 429)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "RATE_LIMITED")
        self.assertEqual(resp.getheader("Retry-After"), "60")
        self.assertEqual(payload["retry_after"], 60)
        self.assertEqual(len(self.pickups()), 1)   # abgelehnt = keine Abholung
        # ein anderer Schlüssel ist davon unabhängig, die Anmeldung im Dashboard auch
        self.assertEqual(self.request("GET", "/api/v1/backup", self.bearer("admin"))[0], 200)
        token = base64.b64encode(f"admin:{self.password}".encode()).decode()
        for _ in range(2):
            self.assertEqual(self.request("GET", "/api/backup", {"Authorization": "Basic " + token})[0], 200)
        self.assertEqual(len(self.pickups()), 2)   # nur Abholungen per Schlüssel
        self.clock.now += 60
        self.assertEqual(self.request("GET", "/api/v1/backup", self.bearer("backup"))[0], 200)
        self.assertEqual(len(self.pickups()), 3)

    def test_next_download_waits_for_cleanup(self):
        """Der Empfänger hat das letzte Byte, bevor der Server aufgeräumt hat: Die nächste Abholung wartet kurz."""
        real = backup.drop_download

        def slow(dest):
            time.sleep(0.2)
            real(dest)

        token = base64.b64encode(f"admin:{self.password}".encode()).decode()
        with mock.patch.object(backup, "drop_download", slow):
            for _ in range(3):
                self.assertEqual(self.request("GET", "/api/backup", {"Authorization": "Basic " + token})[0], 200)

    def test_stored_backup_and_refund(self):
        status, raw, _ = self.request("GET", "/api/v1/backup?name=nacht-20260101.tar.gz", self.bearer("backup"))
        self.assertEqual(status, 404)
        self.assertEqual(self.pickups(), [])
        backup.save_local(backup.NIGHTLY_PREFIX, backup.KEEP_NIGHTLY, "1.16.1")
        listed = json.loads(self.request("GET", "/api/v1/backup/list", self.bearer("backup"))[1])["backups"]
        stored = next(b["name"] for b in listed if b.get("kind") == "nightly")
        status, raw, _ = self.request("GET", f"/api/v1/backup?name={stored}", self.bearer("backup"))
        self.assertEqual(status, 200)
        self.check_archive(raw)
        rows = self.pickups()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["title"].startswith("Gespeicherte Sicherung"))
        self.assertTrue(rows[0]["data"]["stored"])

    def test_busy_slot_refunds(self):
        self.assertTrue(server.BACKUP_DOWNLOAD_SLOT.acquire(blocking=False))
        try:
            status, raw, _ = self.request("GET", "/api/v1/backup", self.bearer("backup"))
        finally:
            server.BACKUP_DOWNLOAD_SLOT.release()
        self.assertEqual(status, 429)
        self.assertIn("schon eine Sicherung", json.loads(raw)["error"])
        self.assertEqual(self.request("GET", "/api/v1/backup", self.bearer("backup"))[0], 200)

    def test_admin_key_also_throttled_for_stored(self):
        # Die Drossel gilt je Schlüssel, auch mit Recht „admin“ und für gespeicherte Sicherungen.
        backup.save_local(backup.NIGHTLY_PREFIX, backup.KEEP_NIGHTLY, "1.16.1")
        listed = json.loads(self.request("GET", "/api/v1/backup/list", self.bearer("admin"))[1])["backups"]
        name = next(b["name"] for b in listed if b.get("kind") == "nightly")
        self.assertEqual(self.request("GET", "/api/v1/backup", self.bearer("admin"))[0], 200)
        status, _raw, resp = self.request("GET", f"/api/v1/backup?name={name}", self.bearer("admin"))
        self.assertEqual(status, 429)
        self.assertEqual(resp.getheader("Retry-After"), "60")
        # Ein anderer Schlüssel hat seine eigene Drossel.
        self.assertEqual(self.request("GET", "/api/v1/backup", self.bearer("backup"))[0], 200)

    def test_busy_slot_sends_retry_after(self):
        # Auch wenn gerade eine andere Sicherung entsteht, bekommt ein Skript einen Wert für Retry-After.
        self.assertTrue(server.BACKUP_DOWNLOAD_SLOT.acquire(blocking=False))
        try:
            status, raw, resp = self.request("GET", "/api/v1/backup", self.bearer("backup"))
        finally:
            server.BACKUP_DOWNLOAD_SLOT.release()
        self.assertEqual(status, 429)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "RATE_LIMITED")
        self.assertEqual(resp.getheader("Retry-After"), str(server.BACKUP_BUSY_RETRY))
        self.assertEqual(payload["retry_after"], server.BACKUP_BUSY_RETRY)
        self.assertTrue(1 <= server.BACKUP_BUSY_RETRY <= server.BACKUP_PICKUP_INTERVAL)

    def test_backup_key_nothing_else(self):
        for path in ("/api/v1/status", "/api/status", "/api/settings", "/api/v1/settings", "/metrics", "/api/v1",
                     "/api/v1/events", "/api/v1/check", "/api/v1/summary", "/api/diagnostics/bundle",
                     "/api/v1/clients", "/api/v1/instance", "/", "/api/v1/unbekannt", "/api/apikeys",
                     "/api/settings/export", "/api/history?format=csv"):
            with self.subTest(path=path):
                status, raw, _ = self.request("GET", path, self.bearer("backup"))
                self.assertEqual(status, 403)
                if path != "/api/apikeys":
                    self.assertIn("backup", json.loads(raw).get("error", ""))
        archive = io.BytesIO()
        with gzip.GzipFile(fileobj=archive, mode="wb") as handle:
            handle.write(b"kein archiv")
        for path, body, ctype in (("/api/v1/restore/preview", archive.getvalue(), "application/gzip"),
                                  ("/api/v1/restore/apply", b'{"token": "x"}', "application/json"),
                                  ("/api/v1/restore/cancel", b'{"token": "x"}', "application/json"),
                                  ("/api/v1/settings", b'{"values": {}}', "application/json"),
                                  ("/api/v1/reload", b"{}", "application/json"),
                                  ("/api/v1/backup", b"{}", "application/json"),
                                  ("/api/apikeys", b"{}", "application/json")):
            with self.subTest(post=path):
                status, raw, _ = self.request("POST", path, {**self.bearer("backup"), "Content-Type": ctype}, body)
                self.assertEqual(status, 403)
        self.assertEqual(self.pickups(), [])

    def test_other_narrow_and_read_keys_cannot_fetch(self):
        for scope in ("read", "clock", "summary", "check"):
            with self.subTest(scope=scope):
                self.assertEqual(self.request("GET", "/api/v1/backup", self.bearer(scope))[0], 403)
                self.assertEqual(self.request("GET", "/api/v1/backup/list", self.bearer(scope))[0], 403)
        self.assertEqual(self.request("GET", "/api/v1/backup")[0], 401)
        self.assertEqual(self.pickups(), [])

    def test_head_on_download_not_allowed(self):
        status, _raw, resp = self.request("HEAD", "/api/v1/backup", self.bearer("backup"))
        self.assertEqual(status, 405)
        self.assertEqual(self.pickups(), [])


class UiAndDocsTest(unittest.TestCase):
    def test_dialog_and_i18n(self):
        page = (JS / "pages" / "settings.js").read_text(encoding="utf-8")
        self.assertIn('const API_KEY_SCOPES = ["read", "admin", "clock", "summary", "check", "backup"];', page)
        self.assertIn('const SCOPES_WITH_NOTE = ["summary", "check", "backup"];', page)
        self.assertIn('const SCOPES_WARN = ["admin", "backup"];', page)
        wants = {"de": ("HTTPS", "eigenen Netz", "/api/v1/backup/list", "keine Passwörter", "Adressen", "Notizen"),
                 "en": ("HTTPS", "own network", "/api/v1/backup/list", "no passwords", "addresses", "notes")}
        for lang, words in wants.items():
            catalog = json.loads((ROOT / f"app/static/i18n/{lang}.json").read_text(encoding="utf-8"))
            self.assertTrue(catalog["settings"]["apikey"]["scope_backup"])
            for word in words:
                self.assertIn(word, catalog["settings"]["apikey"]["scope_backup_note"])

    def test_help_and_readme(self):
        helptext = (JS / "help-api.js").read_text(encoding="utf-8")
        self.assertIn("backup_pickup: {", helptext)
        self.assertIn('"backup_pickup"', helptext)
        self.assertIn("„backup“", (JS / "help-fehler.js").read_text(encoding="utf-8"))
        handbook = (ROOT / "docs" / "handbuch" / "sichern.md").read_text(encoding="utf-8")
        api = (ROOT / "docs" / "handbuch" / "api.md").read_text(encoding="utf-8")
        self.assertIn("### Sicherung abholen lassen", handbook)
        self.assertIn("docs/integrationen/sicherung-abholen.md", handbook)
        self.assertIn("| **nur Sicherung abholen** (`backup`) |", api)

    def test_doc_recipes(self):
        text = DOC.read_text(encoding="utf-8")
        for want in ("-H @/etc/ntp-gui/backup.header", "OnCalendar=", "restic backup", "--stdin-from-command",
                     "rclone copyto", "Hyper Backup", "Aufgabenplaner", "sha256sum", "Rotation", "SECRET_SETTINGS",
                     "vertraulich", "HTTPS", "429", "Retry-After", "Ereignisprotokoll"):
            with self.subTest(want=want):
                self.assertIn(want, text)
        # Keine Schlüssel in der Kommandozeile: jedes curl mit Bearer liest die Kopfzeile aus einer Datei.
        for line in text.splitlines():
            if "curl" in line:
                self.assertNotIn("Bearer", line)
                self.assertNotRegex(line, r"\s-u\s")
        self.assertNotRegex(text, r"ntpg_[A-Za-z0-9_-]{32}")
        # Auch beim Anlegen der Kopfzeile steht der Schlüssel in keiner Befehlszeile (Shell-Verlauf, Prozessliste):
        # er wird ohne Echo eingelesen.
        header_lines = [line for line in text.splitlines() if line.startswith("sudo sh -c") and "Bearer" in line]
        self.assertTrue(header_lines)
        for line in header_lines:
            self.assertIn("IFS= read -r k", line)
            self.assertIn("stty -echo", line)
            self.assertNotIn("DEIN_SCHLUESSEL", line)
        self.assertIn("sudoedit /etc/ntp-gui/backup.header", text)

    def test_doc_recipes_hold(self):
        text = DOC.read_text(encoding="utf-8")
        # Das Abholkonto braucht den Ordner der Kopfzeile, nicht nur die Datei.
        self.assertIn("install -d -m 700 -o sicherung -g sicherung /etc/ntp-gui /srv/sicherung/ntp-gui", text)
        self.assertNotIn("sudo install -d -m 700 /etc/ntp-gui\n", text)
        # Vertraulich: auch Client-Adressen und Notizen werden genannt.
        self.assertIn("IP-Adressen", text)
        self.assertIn("Notizen", text)
        # Prüfsummen bleiben nach der Rotation prüfbar.
        self.assertIn("sha256sum -c --ignore-missing SHA256SUMS", text)
        self.assertIn("SHA256SUMS.neu", text)
        # rclone löscht nie bedingungslos nach Alter.
        self.assertNotIn("rclone delete --min-age", text)
        self.assertIn("head -n 7", text.split("## rclone")[1].split("## Synology")[0])
        self.assertIn("set -eu", text.split("## rclone")[1].split("## Synology")[0])
        # Letzte nächtliche Sicherung: fehlt sie, bricht das Rezept verständlich ab.
        self.assertIn('), ""))', text)
        self.assertIn('[ -n "$name" ] ||', text)
        # Ereignistitel ohne Präfix, 429 bei belegter Sicherung mit festem Retry-After.
        self.assertIn("(Kennung abcd1234)", text)
        self.assertNotIn("ntpg_abcd1234", text)
        self.assertIn(f"Retry-After: {server.BACKUP_BUSY_RETRY}", text)

    def test_messblatt(self):
        text = (ROOT / "docs" / "messblatt-pi.md").read_text(encoding="utf-8")
        self.assertIn("„nur Sicherung abholen“", text.replace("\n", " ").replace("Sicherung\nabholen", "Sicherung abholen"))
        self.assertIn("Retry-After", text)
        self.assertIn("höchstens eine Abholung pro Minute", " ".join(text.split()))

    def test_doc_checker_rejects_damage(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "pruefen.py")
            with open(script, "w", encoding="utf-8") as handle:
                handle.write(doc_checker())
            manifest = {"format": "ntp-gui-sicherung",
                        "parts": [{"name": "einstellungen.json", "size": 2, "sha256": "0" * 64}]}
            path = os.path.join(tmp, "kaputt.tar.gz")
            with tarfile.open(path, "w:gz") as archive:
                for name, data in (("manifest.json", json.dumps(manifest).encode()), ("einstellungen.json", b"{}")):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
            result = subprocess.run([sys.executable, "-I", script, path], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Prüfsumme passt nicht", result.stdout)


if __name__ == "__main__":
    unittest.main()
