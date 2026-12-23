"""Lebenszeichen empfangen: Einbau in Server, API, Filter, Diagnose, Sicherung und Oberfläche.

* /ping/<token> gilt ohne Anmeldung, für jeden Host-Namen und bei WEB_READONLY. Jede andere Anfrage bekommt dieselbe 404.
* Der Body bleibt ungelesen und wird nie zur nächsten Anfrage.
* Token und Name stehen in keinem Log, Ereignis, Diagnosepaket, keiner Meldung, Metrik und Sicherung.
* Echter Prozess: ohne Eintrag kein Thread, SIGTERM sichert das letzte Signal, der eigene Sender passt.
"""

import contextlib
import http.client
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "app"))

import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import test_frontend_states as front  # noqa: E402

import apikeys  # noqa: E402
import authguard  # noqa: E402
import backup  # noqa: E402
import diagnostics  # noqa: E402
import egress  # noqa: E402
import events  # noqa: E402
import heartbeat  # noqa: E402
import notify  # noqa: E402
import pingwatch  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
from _support import JoiningHTTPServer, fake_hostnames, stop_http_server  # noqa: E402

BASIC = {"Authorization": "Basic YWRtaW46Z2VoZWltLTEyMzQ1"}   # admin:geheim-12345
DASHBOARD = {**BASIC, "X-NTP-GUI": "1", "Content-Type": "application/json"}
UNKNOWN = "/ping/" + "0" * 32
NAME = "Ferienhaus-Sicherung"


class Base(unittest.TestCase):
    """Eigener Ordner, eigener Wächter mit gestellter Uhr und ein echter HTTP-Server."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ntpgui-lebenszeichen-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.now = 1000.0
        self.watch = pingwatch.Watcher(clock=lambda: self.now, boot_id=lambda: "boot-a")
        for patch in (mock.patch.object(settings, "DATA_DIR", self.tmp),
                      mock.patch.object(settings, "SETTINGS_FILE", os.path.join(self.tmp, "settings.json")),
                      mock.patch.object(server, "RUN_DIR", self.tmp),
                      mock.patch.object(pingwatch, "WATCHER", self.watch),
                      mock.patch.object(pingwatch, "ensure_running", return_value=True),   # Takt gibt der Test
                      mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": "geheim-12345"})):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("WEB_READONLY", "WEB_REQUIRE_AUTH", "WEB_ACCESS_LOG"):
            os.environ.pop(name, None)
        self.reset()
        self.addCleanup(self.reset)
        self.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(stop_http_server, self.httpd)

    @staticmethod
    def reset():
        store.close_all()
        events._PENDING.clear()
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        authguard.GUARD.clear()

    def raw(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request(method, path, body=body, headers=dict(headers or {}))
            resp = conn.getresponse()
            heads = sorted((k, v) for k, v in resp.getheaders() if k != "Date")
            return resp.status, heads, resp.read()
        finally:
            conn.close()

    def api(self, path, data=None, headers=None):
        method = "GET" if data is None else "POST"
        body = None if data is None else json.dumps(data).encode()
        status, heads, raw = self.raw(method, path, headers or DASHBOARD, body)
        return status, json.loads(raw), dict(heads)

    def add(self, **data):
        return self.watch.save({"name": NAME, "interval_s": 3600, "grace_s": 600, **data})

    def state(self):
        return self.watch.overview()[0]["state"]


class RequestTest(Base):
    def test_ohne_eintrag(self):
        for path in (UNKNOWN, "/ping", "/ping/", "/ping?x=1"):
            self.assertEqual(self.raw("GET", path)[::2], (404, b"not found\n"), path)

    def test_gut_und_fehler_mit_allen_methoden(self):
        path = self.add()["path"]
        for method, body in (("GET", b"ok\n"), ("HEAD", b""), ("POST", b"ok\n")):
            with self.subTest(method=method):
                self.now += 10
                status, heads, raw = self.raw(method, path + "/fail")
                self.assertEqual((status, raw, self.state()), (200, body, "failed"))
                self.now += 10
                status, heads, raw = self.raw(method, path)
                self.assertEqual((status, raw, self.state()), (200, body, "ok"))
                self.assertIn(("Content-Type", "text/plain; charset=utf-8"), heads)
                self.assertIn(("Cache-Control", "no-store"), heads)
                self.assertNotIn("WWW-Authenticate", dict(heads))

    def test_dieselbe_404_in_allen_fehlerfaellen(self):
        path = self.add()["path"]
        for method, body in (("GET", None), ("HEAD", None), ("POST", b"x" * 20)):
            expected = self.raw(method, UNKNOWN, body=body)
            self.assertEqual(expected[0], 404)
            for wrong in ("/ping", "/ping/", "/ping/kurz", path.upper().replace("/PING", "/ping"), path + "/",
                          path + "/fail/", path + "/andere", path[:-1], path + "0", UNKNOWN + "/fail", "/ping?" + path[6:]):
                with self.subTest(method=method, path=wrong):
                    self.assertEqual(self.raw(method, wrong, body=body), expected)
            with self.subTest(method=method, fall="gesperrter Zugang"), \
                    mock.patch.object(server, "auth_info", return_value={"enabled": True, "locked": True, "source": None}):
                self.assertEqual(self.raw(method, path, body=body), expected)
        self.assertEqual(self.state(), "waiting")

    def test_gesperrt_ohne_zugang(self):
        path = self.add()["path"]
        with mock.patch.dict(os.environ, {"WEB_REQUIRE_AUTH": "true"}):
            for name in ("WEB_USER", "WEB_PASSWORD"):
                os.environ.pop(name)
            self.assertEqual(self.raw("GET", "/api/status")[0], 503)
            self.assertEqual(self.raw("GET", path)[0], 404)
        self.assertEqual(self.raw("GET", path)[0], 200)

    def test_body_wird_nie_zur_naechsten_anfrage(self):
        path = self.add()["path"]
        inner = f"GET {path}/fail HTTP/1.1\r\nHost: x\r\n\r\n".encode()
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(inner)}\r\n\r\n".encode() + inner)
            answer = b""
            while chunk := sock.recv(4096):
                answer += chunk
        self.assertEqual(answer.count(b"HTTP/1.1 "), 1)
        self.assertIn(b"200 OK", answer)
        self.assertIn(b"\r\nConnection: close\r\n", answer)
        self.assertEqual(self.state(), "ok")

    def test_angekuendigter_body_kommt_nie(self):
        path = self.add()["path"]
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: 999999999\r\n\r\n".encode())
            self.assertIn(b"200 OK", sock.recv(4096))

    def test_ohne_body_bleibt_die_verbindung_offen(self):
        path = self.add()["path"]
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        for method in ("GET", "POST", "HEAD", "GET"):
            conn.request(method, path)
            resp = conn.getresponse()
            resp.read()
            self.assertEqual((resp.status, resp.will_close), (200, False), method)

    def test_fremder_name_proxy_und_nur_lesen(self):
        path = self.add()["path"]
        settings.save({"trusted_proxies": ["127.0.0.1/32"]})
        proxied = {"X-Forwarded-For": "203.0.113.7", "X-Forwarded-Proto": "https", "Host": "zeit.example.org"}
        self.assertEqual(self.raw("GET", path, proxied)[0], 200)
        with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}):
            self.now += 10
            self.assertEqual(self.raw("POST", path + "/fail", {"Host": "zeit.example.org"}, b"log")[0], 200)
        self.assertEqual(self.state(), "failed")
        for name in ("WEB_USER", "WEB_PASSWORD"):   # offenes Dashboard: sonst schützt die Host-Prüfung
            os.environ.pop(name)
        self.assertEqual(self.raw("GET", "/api/status", {"Host": "zeit.example.org"})[0], 403)
        self.assertEqual(self.raw("GET", path, {"Host": "zeit.example.org"})[0], 200)

    def test_keine_fehlanmeldung_und_keine_bremse(self):
        path = self.add()["path"]
        with mock.patch.object(authguard.GUARD, "failure") as failure, \
                mock.patch.object(authguard.GUARD, "reserve") as reserve, \
                mock.patch.object(server.webtransport.WATCH, "note") as note:
            for _ in range(60):
                self.assertEqual(self.raw("GET", UNKNOWN, {"Authorization": "Basic eDp5"})[0], 404)
            self.assertEqual(self.raw("GET", path, {"Authorization": "Basic eDp5"})[0], 200)
        for call in (failure, reserve, note):
            call.assert_not_called()

    def test_gleichzeitig(self):
        path = self.add()["path"]
        results = []
        threads = [threading.Thread(target=lambda: results.extend(self.raw("GET", path)[0] for _ in range(10)))
                   for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(results, [200] * 40)


class ApiTest(Base):
    def test_anlegen_aendern_erneuern_loeschen(self):
        for base in ("/api/pings", "/api/v1/pings"):
            with self.subTest(base=base):
                status, data, heads = self.api(base, {"name": "NAS"})
                self.assertEqual((status, heads["Cache-Control"]), (200, "no-store"))
                made = data["ping"]
                self.assertEqual((made["interval_s"], made["grace_s"], made["state"]), (86400, 1800, "waiting"))
                self.assertEqual(self.raw("GET", made["path"])[0], 200)
                _, listed, _ = self.api(base)
                self.assertEqual([p["name"] for p in listed["pings"]], ["NAS"])
                self.assertEqual(listed["limits"]["pings"], 16)
                self.assertNotIn(made["token"], json.dumps(listed))
                self.assertNotIn(pingwatch._hash(made["token"]), json.dumps(listed))

                status, data, _ = self.api(base, {"id": made["id"], "name": "NAS 2", "interval_s": 60, "grace_s": 60})
                self.assertEqual((status, data["ping"]["name"]), (200, "NAS 2"))
                self.assertNotIn("token", data["ping"])

                status, data, heads = self.api(base + "/token", {"id": made["id"]})
                self.assertEqual((status, heads["Cache-Control"]), (200, "no-store"))
                self.assertEqual(self.raw("GET", made["path"])[0], 404)
                self.assertEqual(self.raw("GET", data["ping"]["path"])[0], 200)

                self.assertEqual(self.api(base + "/delete", {"id": made["id"]})[:2], (200, {"ok": True}))
                self.assertEqual(self.raw("GET", data["ping"]["path"])[0], 404)

    def test_fehlercodes(self):
        for data in ({}, {"name": ""}, {"name": "x", "interval_s": 59}, {"name": "x", "grace_s": None},
                     {"name": "x", "interval_s": "3600"}, {"name": "\ud800"}):
            with self.subTest(data=data):
                status, answer, _ = self.api("/api/pings", data)
                self.assertEqual((status, answer["code"]), (422, "PING_INVALID"))
        for path, data in (("/api/pings", {"id": "0123456789", "name": "x"}), ("/api/pings/token", {"id": "0123456789"}),
                           ("/api/pings/token", {}), ("/api/pings/delete", {"id": ["x"]})):
            with self.subTest(path=path):
                status, answer, _ = self.api(path, data)
                self.assertEqual((status, answer["code"]), (404, "NOT_FOUND"))
        for _ in range(16):
            self.assertEqual(self.api("/api/pings", {"name": "x"})[0], 200)
        self.assertEqual(self.api("/api/pings", {"name": "x"})[1]["code"], "PING_INVALID")

    def test_rechte(self):
        self.add()
        entry = self.watch.overview()[0]["id"]
        posts = (("/pings", {"name": "x"}), ("/pings/token", {"id": entry}), ("/pings/delete", {"id": entry}))
        for scope in ("read", "clock", "summary", "check", "backup", "admin"):
            headers = {"Authorization": f"Bearer {apikeys.create('Test', scope)[1]}", "Content-Type": "application/json"}
            for prefix in ("/api", "/api/v1"):
                with self.subTest(scope=scope, prefix=prefix):
                    allowed = scope in ("read", "admin")
                    self.assertEqual(self.api(prefix + "/pings", headers=headers)[0], 200 if allowed else 403)
                    if scope == "admin":
                        continue
                    for path, data in posts:
                        self.assertEqual(self.api(prefix + path, data, headers)[1]["code"], "FORBIDDEN_SCOPE")
        self.assertEqual(self.api("/api/v1/pings", {"name": "x"}, headers)[0], 200)   # admin
        self.assertEqual(self.raw("GET", "/api/pings")[0], 401)
        with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}):
            self.assertEqual(self.api("/api/pings", {"name": "x"})[1]["code"], "READONLY")

    def test_datenbankfehler_nennt_keine_einzelheiten(self):
        out = io.StringIO()
        with mock.patch.object(pingwatch, "save_check", side_effect=OSError(f"GET {UNKNOWN}")), \
                contextlib.redirect_stdout(out):
            status, answer, _ = self.api("/api/pings", {"name": "x"})
        self.assertEqual((status, answer["code"]), (500, "INTERNAL"))
        self.assertNotIn("0" * 32, out.getvalue())
        self.assertIn("/ping/…", out.getvalue())


class SecretTest(Base):
    """Token und Name dürfen nirgends auftauchen, wo sie jemand mitliest oder verschickt."""

    TOKENS = ("abcdefabcdefabcdefabcdefabcdefab", "0123456789abcdef0123456789abcdef", "12345678901234567890123456789012")

    @staticmethod
    def forms(token):
        """Richtige und vertippte Adressen: Auch daraus ließe sich das Token lesen."""
        return (f"/ping/{token}", f"/ping/{token}/fail", f"/ping?{token}", f"/ping?t={token}", f"/ping#{token}",
                f"/ping%2F{token}", f"/ping%252f{token}", f"/ping%25252F{token}", f"/ping%3F{token}", f"/Ping/{token}",
                f"/PING%2f{token}/FAIL", f"/%70ing/{token}", f"/%2550ing/{token}", f"/ping//{token}", f"/ping{token}",
                f"/ping-{token}", f"/api/ping/{token}", f"/ping/x/{token}", f"/ping/{token}?a=1&b=2",
                f"/ping/<{token}>", f"/ping/'{token}'")

    def test_redaktion_und_schlusspruefung(self):
        for token in self.TOKENS:
            for form in (*self.forms(token), f"/ping/ {token}"):
                for text in (f"GET {form} HTTP/1.1", f"Fehler bei GET http://192.168.1.10:8080{form}: OSError",
                             json.dumps({"url": form}), json.dumps({"url": form}).replace("/", "\\/")):
                    with self.subTest(text=text):
                        self.assertNotIn(token, pingwatch.redact(text))
                        clean, report = egress.sanitize_text(text, "diagnostics")
                        self.assertNotIn(token, clean)
                        self.assertEqual(report["removed"].get("zugangsdaten"), 1)
                        self.assertEqual(egress.check_no_leaks(clean), [])
                        self.assertEqual(egress.backstop({"x": clean.encode()}), [])
                        kinds = {f["kind"] for f in egress.backstop({"x": text.encode()})}
                        self.assertIn("zugangsdaten", kinds)
                        self.assertTrue(egress.check_no_leaks(text))

    def test_zugriffsprotokoll_bei_kaputter_anfrage(self):
        """http.server nennt bei einer zerbrochenen Anfragezeile auch das Token allein, ohne /ping davor."""
        token = self.add()["token"]
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"WEB_ACCESS_LOG": "true"}), contextlib.redirect_stderr(out):
            for line in (f"GET /ping/ {token}", f"GET /ping/ {token} HTTP/1.1", f"GET /ping/<{token}> HTTP/1.1",
                         f"GET /ping/\"{token}\" HTTP/1.1", f"GET /ping/\xa0{token} HTTP/1.1", f"GET /png/{token} HTTP/1.1"):
                with socket.create_connection(("127.0.0.1", self.port), timeout=30) as sock:
                    sock.sendall(f"{line}\r\nHost: x\r\nConnection: close\r\n\r\n".encode("latin-1"))
                    while sock.recv(65536):
                        pass
        self.assertGreaterEqual(len(out.getvalue().splitlines()), 6)
        self.assertNotIn(token, out.getvalue())

    def test_redaktion_laesst_normales_stehen(self):
        for text in ("/api/pings", "/api/pings/token", "/api/v1/pings/delete?x=1", "/ping", "/ping: aus", "/ping/ fehlt",
                     "ping 192.0.2.1", "/pingwatch.py"):
            with self.subTest(text=text):
                self.assertEqual(pingwatch.redact(text), text)
                self.assertNotIn("zugangsdaten", {f["kind"] for f in egress.backstop({"x": text.encode()})})

    def test_lange_eingabe_bremst_nicht(self):
        start = time.monotonic()
        for text in ("/ping" * 20000, "/ping/" * 20000, "%25" * 30000, "/ping" + "a" * 100000, "\\" * 60000 + "/ping"):
            pingwatch.redact(text)
            egress._BS_PING.search(text)
        self.assertLess(time.monotonic() - start, 5)

    def test_fehlerzeile_im_log(self):
        for token in self.TOKENS:
            for form in self.forms(token):
                with self.subTest(form=form):
                    self.assertNotIn(token, server.log_path_text(form))
        self.assertEqual(server.log_path_text("/api/pings/token"), "/api/pings/token")

    def test_zugriffsprotokoll(self):
        token = self.add()["token"]
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"WEB_ACCESS_LOG": "true"}), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(err):
            for form in self.forms(token):
                self.raw("GET", form)
            self.raw("POST", f"/ping/{token}", body=b"x")
            self.raw("PUT", f"/ping/{token}")   # Antwort und Logzeile kommen von http.server
            self.raw("GET", "/api/pings?x=1", DASHBOARD)
        self.assertNotIn(token, err.getvalue())
        self.assertIn('"GET /ping/… HTTP/1.1" 200', err.getvalue())
        self.assertIn('"GET /api/pings?x=1 HTTP/1.1" 200', err.getvalue())

    def test_ereignis_diagnose_meldung_mqtt_metrik_sicherung(self):
        fake_hostnames(self)
        notify._known()   # Liste schon gemerkt: Ein neuer Eintrag gilt trotzdem sofort
        made = self.add()
        token, digest = made["token"], pingwatch._hash(made["token"])
        self.raw("GET", made["path"])
        self.now += 4200
        self.watch.tick()
        self.assertEqual(self.state(), "late")
        rows = events.query(limit=50)
        self.assertIn("Lebenszeichen h1 fehlt", [r["title"] for r in rows])
        texts = {"Ereignisse": json.dumps(rows, ensure_ascii=False), "Metriken": server.build_metrics()}

        # Selbst wenn eine fremde Zeile beides nennt: Diagnose, Meldung und MQTT filtern.
        events.emit("startup", "warn", f"Aufruf von {NAME}: /Ping/{token}", {"subject": "h1"})
        cfg = settings.values()
        content = diagnostics.build(cfg, ["events", "settings"], {"version": "1.0.0", "history": []})
        texts["Diagnose"] = json.dumps(content, ensure_ascii=False)
        self.assertEqual(content["settings"]["lebenszeichen"], {"count": 1, "states": {"late": 1}})
        self.assertNotIn("<zertifikatsname>", texts["Diagnose"])
        known, values = notify._known()
        event = {"title": f"Aufruf von {NAME}: /ping?{token}", "level": "warn", "kind": "heartbeat", "t": 1.0}
        texts["Meldung"] = json.dumps(egress.notify_message(event, known, values), ensure_ascii=False)
        texts["MQTT"] = egress.mqtt_event(event, known, values).decode()

        path = os.path.join(self.tmp, "sicherung.tar.gz")
        events._PENDING.clear()
        store.execute("DELETE FROM events WHERE kind='startup'")
        backup.create(path, "1.0.0")
        with tarfile.open(path, "r:gz") as archive:
            blob = b"".join(archive.extractfile(m).read() for m in archive.getmembers() if m.isfile())
        texts["Sicherung"] = blob.decode("latin-1")
        self.assertNotIn("ping_checks", texts["Sicherung"])
        for where, text in texts.items():
            for secret in (token, digest, NAME):
                with self.subTest(where=where, secret=secret[:8]):
                    self.assertNotIn(secret, text)

    def test_kuerzel_ist_kein_zertifikat(self):
        for slot in range(1, 17):
            self.assertTrue(egress.internal_subject(f"h{slot}"))
        for other in ("h0", "h17", "h01", "h1.example.org", "hallo"):
            self.assertFalse(egress.internal_subject(other), other)


class BackupTest(Base):
    def archive(self):
        path = os.path.join(self.tmp, "test.tar.gz")
        backup.create(path, "1.0.0")
        with open(path, "rb") as handle:
            return handle.read()

    def test_hinweis_nur_ohne_eintrag(self):
        settings.save({"web_title": "Zeit"})
        data = self.archive()
        staged = backup.stage_upload(io.BytesIO(data), len(data))
        self.assertEqual(staged["preview"]["pings"], {"note": backup.PINGS_REENTER})
        self.assertIn(backup.PINGS_REENTER, backup.apply(staged["token"])["reenter"])
        made = self.add()
        staged = backup.stage_upload(io.BytesIO(data), len(data))
        self.assertEqual(staged["preview"]["pings"], {"note": ""})
        self.assertNotIn(backup.PINGS_REENTER, backup.apply(staged["token"])["reenter"])
        # Der Eintrag auf diesem Gerät bleibt, seine Adresse gilt weiter – auch nach einem Neustart.
        self.assertEqual(self.raw("GET", made["path"])[0], 200)
        again = pingwatch.Watcher(clock=lambda: self.now, boot_id=lambda: "boot-a")
        self.assertEqual(again.overview()[0]["name"], NAME)
        with mock.patch.object(pingwatch, "count", side_effect=OSError):
            self.assertEqual(backup._pings_note(), backup.PINGS_REENTER)

    def test_ordner_vor_dem_update_ist_nicht_abrufbar(self):
        self.add()
        name = "vor-update-1.16.1-20260101-000000"
        folder = os.path.join(backup.backup_dir(), name)
        os.makedirs(folder)
        shutil.copy(store.path(), os.path.join(folder, store.DB_NAME))
        headers = {"Authorization": f"Bearer {apikeys.create('Abholer', 'backup')[1]}"}
        with mock.patch.object(server, "BACKUP_PICKUP", backup.PickupGate(0)):
            for wanted in (name, f"{name}/{store.DB_NAME}", f"{name}%2F{store.DB_NAME}", f"../sicherungen/{name}"):
                with self.subTest(name=wanted):
                    status, _, raw = self.raw("GET", f"/api/backup?name={wanted}", headers)
                    self.assertGreaterEqual(status, 400)
                    self.assertNotIn(b"SQLite format", raw)


class ProcessTest(unittest.TestCase):
    """server.py als Prozess, wie im Container."""

    def setUp(self):
        self.data = tempfile.mkdtemp(prefix="ntpgui-lebenszeichen-")
        self.addCleanup(shutil.rmtree, self.data, True)
        self.proc = None
        self.addCleanup(self.stop)

    def start(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        env = dict(os.environ, NTPGUI_DATA_DIR=self.data, NTPGUI_RUN_DIR=os.path.join(self.data, "run"),
                   WEB_PORT=str(self.port), WEB_BIND="127.0.0.1", WEB_ACCESS_LOG="true", PYTHONUNBUFFERED="1")
        self.log = open(os.path.join(self.data, "server.log"), "a+", encoding="utf-8")
        self.addCleanup(self.log.close)
        self.proc = subprocess.Popen([sys.executable, str(ROOT / "app" / "server.py")], cwd=str(ROOT / "app"), env=env,
                                     stdout=self.log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            with contextlib.suppress(OSError):
                self.request("GET", "/healthz")
                return
            time.sleep(0.1)
        self.fail("Server startet nicht")

    def stop(self):
        if self.proc is None:
            return
        self.proc.send_signal(signal.SIGTERM)
        try:
            self.proc.wait(30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            self.fail("Server endet nicht auf SIGTERM")
        finally:
            self.proc = None

    def request(self, method, path, data=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request(method, path, body=None if data is None else json.dumps(data),
                         headers={"X-NTP-GUI": "1", "Content-Type": "application/json"} if data is not None else {})
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def pings(self):
        return json.loads(self.request("GET", "/api/pings")[1])

    def test_ganzer_weg(self):
        self.start()
        empty = self.pings()
        self.assertEqual((empty["pings"], empty["running"]), ([], False))   # ohne Eintrag kein Thread
        self.assertEqual(self.request("GET", UNKNOWN)[0], 404)

        made = json.loads(self.request("POST", "/api/pings", {"name": NAME, "interval_s": 60, "grace_s": 60})[1])["ping"]
        self.assertTrue(self.pings()["running"])
        config = {"url": f"http://127.0.0.1:{self.port}{made['path']}", "mode": "auto"}
        with mock.patch.dict(os.environ, {"OUTBOUND_TARGETS": "loopback"}):
            for state, expected in (("up", "ok"), ("down", "failed"), ("up", "ok")):
                heartbeat.send(config["url"], state, config["mode"])   # der vorhandene Sender, unverändert
                deadline = time.monotonic() + 10
                while self.pings()["pings"][0]["state"] != expected and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertEqual(self.pings()["pings"][0]["state"], expected)
        for _ in range(3):   # innerhalb der Schreibpause: nur das Beenden sichert diesen Stand
            self.request("GET", made["path"])
        seen = self.pings()["pings"][0]["last_seen"]
        self.stop()

        self.start()
        entry = self.pings()
        self.assertTrue(entry["running"])
        self.assertEqual(entry["pings"][0]["state"], "ok")
        self.assertAlmostEqual(entry["pings"][0]["last_seen"], seen, places=3)
        self.assertEqual(self.request("HEAD", made["path"]), (200, b""))
        titles = [e["title"] for e in json.loads(self.request("GET", "/api/events?kinds=heartbeat")[1])["events"]]
        self.assertEqual(titles, ["Lebenszeichen h1 wieder da", "Lebenszeichen h1 meldet Fehler"])
        self.stop()
        self.log.seek(0)
        log = self.log.read()
        self.assertIn("/ping/…", log)
        self.assertNotIn(made["token"], log)
        self.assertNotIn("Traceback", log)


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class UiTest(unittest.TestCase):
    run_js = front.NodeTest.run_js

    def js(self, body):
        catalog = (front.STATIC / "i18n" / "de.json").read_text(encoding="utf-8")
        return self.run_js(f"""
const i18n = await import({front.mod("i18n.js")});
const p = await import({front.mod("pages/pings.js")});
i18n._setCatalogs({{ de: {catalog}, en: {{}} }}, "de");
window.location.origin = "http://192.168.1.10:8080";
const entry = (extra = {{}}) => ({{ id: "0123456789", alias: "h1", name: "<b>NAS</b>", interval_s: 86400, grace_s: 1800, state: "ok",
  since: 1783000000, last_seen: 1783000000, due_in_s: 3600, ...extra }});
const data = (pings) => ({{ pings, defaults: {{ interval_s: 86400, grace_s: 1800 }}, limits: {{ pings: 16 }} }});
const show = (pings, uiState = {{}}, disabled = false) => p.pingCards(ctx({{ data: () => data(pings), uiState }}), disabled);
""" + body)

    def test_einheiten(self):
        out = self.js("""
const values = [60, 90, 1800, 3600, 5400, 86400, 3024000];
console.log(JSON.stringify({ split: values.map(p.splitSeconds), back: values.map((v) => p.toSeconds(p.splitSeconds(v))),
  bad: ["", " ", "x"].map((value) => p.toSeconds({ value, unit: "h" })), states: Object.keys(p.STATE_TONE) }));""")
        self.assertEqual(out["back"], [60, 90, 1800, 3600, 5400, 86400, 3024000])
        self.assertEqual([(s["value"], s["unit"]) for s in out["split"]],
                         [("1", "min"), ("1.5", "min"), ("30", "min"), ("1", "h"), ("90", "min"), ("1", "d"), ("35", "d")])
        self.assertEqual(out["bad"], [None] * 3)
        self.assertEqual(tuple(out["states"]), pingwatch.STATES)

    def test_karte(self):
        out = self.js("""
const states = Object.keys(p.STATE_TONE).map((state) => text(show([entry({ state, last_seen: null, due_in_s: null })])));
const address = { id: "0123456789", name: "NAS", path: "/ping/" + "a".repeat(32) };
const buttons = (nodes) => withAttr(nodes, "type", "button").filter((n) => n.tagName === "BUTTON" && "disabled" in n.attrs).length;
console.log(JSON.stringify({ empty: text(show([])), one: text(show([entry()])), states, fresh: text(show([entry()], { pingAddress: address })),
  off: buttons(show([entry()], {}, true)), on: buttons(show([entry()])), full: buttons(show(Array(16).fill(entry()))),
  editor: text(show([], { pingDraft: { id: null, name: "", interval: p.splitSeconds(86400), grace: p.splitSeconds(1800) } })),
  error: text(p.pingCards(ctx({ dataError: () => ({ code: "INTERNAL", status: 500 }) }), false)) }));""")
        self.assertIn("Lebenszeichen empfangen", out["empty"])
        self.assertIn("<b>NAS</b>", out["one"])   # Name bleibt Text
        self.assertNotIn("/ping/", out["one"])
        for state, text in zip(("wartet", "gut", "fehlt", "meldet Fehler", "unklar"), out["states"]):
            self.assertIn(state, text)
        self.assertIn("http://192.168.1.10:8080/ping/" + "a" * 32, out["fresh"])
        self.assertEqual((out["on"], out["full"], out["off"]), (0, 1, 4))   # voll: nur „+“ gesperrt, nur lesen: alles
        self.assertIn("Nachfrist", out["editor"])
        self.assertNotIn("wird geladen", out["error"])

    def test_texte(self):
        for lang in ("de", "en"):
            data = json.loads((ROOT / "app" / "static" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual(tuple(data["pages"]["pings"]["state"]), pingwatch.STATES)
        self.assertIn("preview.pings", (front.JS / "pages" / "settings.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
