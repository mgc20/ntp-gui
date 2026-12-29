"""Umzug der NTS-Zertifizierungsstelle (app/ntsumzug.py): echtes openssl, echter Socket, Wegwerfordner."""

import base64
import contextlib
import io
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import confgen  # noqa: E402
import ntsca  # noqa: E402
import ntsumzug  # noqa: E402
import rootsafe  # noqa: E402
import settings  # noqa: E402
import umzug  # noqa: E402
import umzugbox  # noqa: E402

DAY = 86400
NAME = "zeit.example.com"
DEFAULTS = {key: field["default"] for key, field in settings.FIELDS.items()}
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("openssl"), "openssl fehlt")
class Base(unittest.TestCase):
    """Altes und neues Gerät als zwei Ordner; use() wechselt zwischen ihnen."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nu", dir="/tmp")   # kurz: Ein Socket-Pfad hat höchstens 107 Zeichen
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.log = io.StringIO()
        self.volume, self.clock = True, True
        self.cfg = dict(DEFAULTS, nts_own_ca=True, nts_server_enable=True, nts_server_name=NAME)
        for patch in (
                mock.patch.dict(os.environ),
                mock.patch.object(settings, "values", lambda env=None: self.cfg),
                mock.patch.object(settings, "volume_mounted", lambda path: self.volume),
                mock.patch.object(settings, "NTS_CONFIG_FILES", (self.tmp + "/nts.crt", self.tmp + "/nts.key")),
                mock.patch.object(settings, "DATA_DIR", self.tmp),
                mock.patch.object(confgen, "CUSTOM_CHRONY", self.tmp + "/fehlt.conf"),
                mock.patch.object(ntsca, "OWNER", os.getuid()),
                mock.patch.object(rootsafe, "ROOT_UID", os.getuid()),
                mock.patch.object(ntsumzug, "WAIT_SECONDS", 5.0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.use("alt")
        self.ensure()

    def use(self, device):
        base = os.path.join(self.tmp, device)
        self.lib, self.run_dir = base + "/lib", base + "/run"
        self.ca = self.lib + "/nts-ca"
        for folder in (self.lib, self.run_dir):
            os.makedirs(folder, exist_ok=True)
        os.environ.update(NTPGUI_NTS_CA_DIR=self.ca, NTPGUI_RUN_DIR=self.run_dir, NTPGUI_NTS_CERT_DIR=self.lib + "/nts-certs")

    def ensure(self, now=None):
        with contextlib.redirect_stderr(self.log):
            return ntsca.ensure(now=now, clock=lambda _now: self.clock)

    def file(self, name="ca.pem"):
        return Path(self.ca, name).read_bytes()

    def events(self):
        path = Path(self.run_dir, "events.jsonl")
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def pack(self):
        """(Exit-Code, Ausgabe, Code oder None, Inhalt von nts-umzug.json)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(self.log):
            rc = ntsumzug.main(["aus"])
        found = re.search(r"Umzugscode ([0-9A-F]{4}): ((?:[A-Z2-9]{5}-){3}[A-Z2-9]{5})$", out.getvalue().strip())
        path = Path(self.run_dir, ntsumzug.FILE)
        return rc, out.getvalue(), found and found.group(2), json.loads(path.read_text()) if path.exists() else None

    def offer(self):
        rc, _out, code, row = self.pack()
        self.assertEqual(rc, 0, self.log.getvalue())
        return code, base64.b64decode(row["box"])

    def seal(self, cert, key, name=NAME):
        code = umzugbox.new_secret()
        data = json.dumps({"v": 1, "name": name, "ca": (key + cert).decode()}).encode()
        return code, umzugbox.seal_small(code, umzugbox.NTS_MAGIC, data)

    def receive(self):
        """root-Teil in einem Thread; das Ergebnis steht danach in self.rc."""
        def run():
            with contextlib.redirect_stderr(self.log):
                self.rc = ntsumzug.main(["ein"])
        thread = threading.Thread(target=run)
        thread.start()
        self.addCleanup(thread.join)
        return thread

    def hand_over(self, code, box):
        """Über den echten Weg des Dashboards. (Antwort, Exit-Code von root)."""
        threads = []
        ok = umzug.nts_hand_over(code, box, lambda word: threads.append(self.receive()) or word == "umzug-ein", timeout=8)
        threads[0].join()
        self.assertEqual(ok, self.rc == 0)
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, ntsumzug.SOCKET)))
        return ok


class OldDeviceTest(Base):
    def test_box_and_code(self):
        rc, out, code, row = self.pack()
        self.assertEqual((rc, out.count("\n"), row["name"]), (0, 1, NAME))
        self.assertIn(f"[nts] Umzugscode {row['number']}: ", out)
        path = Path(self.run_dir, ntsumzug.FILE)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
        inner = json.loads(umzugbox.open_small(code, umzugbox.NTS_MAGIC, base64.b64decode(row["box"])))
        self.assertEqual((inner["name"], inner["ca"].encode()), (NAME, self.file()))
        everything = path.read_text() + self.log.getvalue() + json.dumps(self.events())
        for secret in (code, code.replace("-", ""), "PRIVATE KEY", self.file().decode().splitlines()[1]):
            self.assertNotIn(secret, everything)
        self.assertEqual(self.events()[-1]["title"], "NTS-Zertifizierungsstelle für den Umzug eingepackt")
        # Das Dashboard liest genau dieses Format.
        found = umzug._nts_offer()
        self.assertEqual((found["number"], found["name"], found["not_after"]), (row["number"], NAME, row["not_after"]))

    def test_number_always_changes(self):
        first, second = self.pack(), self.pack()
        self.assertNotEqual(first[2], second[2])
        old = second[3]["number"]
        with mock.patch.object(ntsumzug.os, "urandom", side_effect=[bytes.fromhex(old), b"\x1d\xb1" if old != "1DB1" else b"\0\0"]):
            self.assertNotEqual(ntsumzug._new_number(), old)

    def test_dashboard_waits_for_the_new_box(self):
        self.pack()
        codes = []
        found = umzug.nts_request_box(lambda word: word == "umzug-aus" and bool(codes.append(self.pack()[2]) or True), timeout=8)
        self.assertEqual(umzug.nts_check_code(codes[0], found["box"]), codes[0].replace("-", ""))

    def test_no_code_no_box(self):
        with mock.patch.object(sys, "stdout", mock.Mock(write=mock.Mock(side_effect=BrokenPipeError))), \
                contextlib.redirect_stderr(self.log):
            self.assertEqual(ntsumzug.main(["aus"]), 4)
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, ntsumzug.FILE)))

    def test_name_changed_later(self):
        """Die Stelle gilt weiter für den alten Namen, bis sie neu ausgestellt wird."""
        self.cfg["nts_server_name"] = "neu.example.com"
        self.assertEqual(self.ensure(), "name_changed")
        self.assertEqual(self.pack()[3]["name"], NAME)

    def test_refused(self):
        def link():
            os.rename(self.ca, self.lib + "/weg")
            os.symlink(self.lib + "/weg", self.ca)

        def file_link():
            os.rename(self.ca + "/ca.pem", self.ca + "/x")
            os.symlink("x", self.ca + "/ca.pem")
        cases = {"Ordner ist ein Link": link, "Datei ist ein Link": file_link,
                 "Rechte des Ordners": lambda: os.chmod(self.ca, 0o755),
                 "Rechte der Datei": lambda: os.chmod(self.ca + "/ca.pem", 0o640),
                 "Hardlink": lambda: os.link(self.ca + "/ca.pem", self.lib + "/zweiter"),
                 "leer": lambda: Path(self.ca, "ca.pem").write_bytes(b""),
                 "keine Stelle": lambda: shutil.rmtree(self.ca),
                 "aus": lambda: self.cfg.update(nts_own_ca=False)}
        for number, (label, change) in enumerate(cases.items()):
            with self.subTest(label):
                self.cfg["nts_own_ca"] = True
                self.use(f"alt{number}")
                self.ensure()
                change()
                rc, out, _code, row = self.pack()
                self.assertEqual((rc, out, row), (4, "", None))
        self.assertNotIn("Traceback", self.log.getvalue())

    def test_active_only_when_it_can_be_packed(self):
        self.assertTrue(umzug.nts_active(self.cfg))
        os.unlink(self.ca + "/ca.pem")
        self.ensure()
        self.assertFalse(umzug.nts_active(self.cfg), "sonst hinge der ganze Umzug an einer kaputten Stelle")


class NewDeviceTest(Base):
    def test_round_trip(self):
        for name in (NAME, "192.0.2.10", "2001:db8::10"):
            with self.subTest(name):
                self.cfg["nts_server_name"] = name
                self.use("alt-" + name.replace(":", "_"))
                self.ensure()
                ca, code_box = self.file(), self.offer()
                public = Path(self.run_dir, "ntp-gui-ca.crt").read_bytes()
                self.use("neu-" + name.replace(":", "_"))
                self.assertTrue(self.hand_over(*code_box), self.log.getvalue())
                self.assertEqual((self.file(), sorted(os.listdir(self.ca))), (ca, ["ca.pem", "drop-ntskeys"]))
                self.assertEqual((stat.S_IMODE(os.stat(self.ca).st_mode), stat.S_IMODE(os.stat(self.ca + "/ca.pem").st_mode)),
                                 (0o700, 0o600))
                self.assertEqual(Path(self.run_dir, "ntp-gui-ca.crt").read_bytes(), public)
                self.assertEqual([(e["level"], e["title"]) for e in self.events()],
                                 [("warn", "NTS-Zertifizierungsstelle übernommen")])
                self.clock = False
                self.assertEqual(self.ensure(), "waiting_clock")
                self.clock = True
                self.assertEqual(self.ensure(), "ok")
                self.assertTrue(ntsca.verify(public, ntsca.split_pem(self.file("server.pem"))[0], name))
        self.assertNotIn("PRIVATE KEY", self.log.getvalue())

    def test_twice_and_over_an_existing_one(self):
        ca, code_box = self.file(), self.offer()
        self.use("neu")
        self.ensure()
        self.assertNotEqual(self.file(), ca)
        for _ in range(4):   # auch danach bremst „zu oft ausgestellt“ nicht
            self.assertTrue(self.hand_over(*code_box))
            self.assertEqual((self.file(), self.ensure()), (ca, "ok"))
        self.assertEqual(os.listdir(self.lib), ["nts-ca"])

    def refused(self, code, box, reason):
        before = {n: self.file(n) for n in os.listdir(self.ca)}
        self.assertFalse(self.hand_over(code, box))
        self.assertEqual({n: self.file(n) for n in os.listdir(self.ca)}, before)
        self.assertEqual((os.listdir(self.lib), self.ensure()), (["nts-ca"], "ok"))
        self.assertIn(reason, self.log.getvalue().splitlines()[-1])
        self.assertNotIn(code, self.log.getvalue())

    def test_wrong_code_or_box(self):
        code, box = self.offer()
        self.use("neu")
        self.ensure()
        self.refused(umzugbox.new_secret(), box, "Code und Kasten")
        self.refused(code, box[:-1] + bytes([box[-1] ^ 1]), "Code und Kasten")
        self.refused(code, b"x", "Code und Kasten")
        self.refused(code, umzugbox.seal_small(code, umzugbox.NTS_MAGIC, b"[]"), "nicht lesbar")
        self.refused("kurz", box, "Code und Kasten")
        other = self.seal(ntsca.split_pem(self.file())[0], ntsca.new_key())
        self.refused(*other, "passen nicht zusammen")

    def make(self, constraints=None, days=3650, config=None, name=NAME):
        key, now = ntsca.new_key(), time.time()
        with mock.patch.object(ntsca, "_constraints", (lambda _n: constraints) if constraints else ntsca._constraints), \
                mock.patch.object(ntsca, "_CONFIG", config or ntsca._CONFIG):
            return ntsca._issue("fremd", key, name, now - 5000 * DAY, now + days * DAY), key

    def test_foreign_authorities(self):
        own, config = ntsca._constraints(NAME), ntsca._CONFIG
        cases = {
            "ohne Namensregeln": self.make(config=config.replace("nameConstraints=critical,{names}\n", "")),
            "Unternamen erlaubt": self.make(f"permitted;DNS:{NAME}"),
            "zweiter Name": self.make(own + ",permitted;DNS:bank.example"),
            "anderer Name": self.make(ntsca._constraints("bank.example")),
            "nicht kritisch": self.make(config=config.replace("nameConstraints=critical,", "nameConstraints=")),
            "ohne pathlen": self.make(config=config.replace(",pathlen:0", "")),
            "keine Stelle": self.make(config=config.replace("CA:TRUE,pathlen:0", "CA:FALSE")),
            "mehr Zwecke": self.make(config=config.replace("extendedKeyUsage=serverAuth\n",
                                                           "extendedKeyUsage=serverAuth,emailProtection\n", 1)),
            "weitere Erweiterung": self.make(config=config.replace("[ca_ext]\n", "[ca_ext]\nnsComment=x\n")),
        }
        self.use("neu")
        self.ensure()
        for label, pair in cases.items():
            with self.subTest(label):
                self.refused(*self.seal(*pair), "nicht auf genau einen Namen begrenzt")
        self.refused(*self.seal(*self.make(days=-1)), "abgelaufen")
        good = self.make()
        for name in ("bank.example", "x\nnameConstraints=permitted;DNS:bank.example", "", None, 7, "192.0.2.10"):
            with self.subTest(name=name):
                self.refused(*self.seal(*good, name=name), "nicht auf genau einen Namen begrenzt")
        self.assertTrue(self.hand_over(*self.seal(*good)), "Gegenprobe")

    def test_broken_certificates_never_crash(self):
        cert = ntsca.split_pem(self.file())[0]
        der = ntsca.der(cert)
        for cut in (b"", b"\x30", b"\x30\x84\x01", b"\x30\x80", der[:-1], der[:200], b"\x30\x03\x02\x01\x01"):
            pem = b"-----BEGIN CERTIFICATE-----\n" + base64.encodebytes(cut) + b"-----END CERTIFICATE-----\n"
            with self.subTest(len(cut)), self.assertRaises(ntsca.Failed):
                ntsumzug._extensions(pem)

    def test_trouble_after_the_swap_is_no_failure(self):
        ca, code_box = self.file(), self.offer()
        self.use("neu")
        with mock.patch.object(ntsca.Run, "save", side_effect=OSError("voll")):
            self.assertTrue(self.hand_over(*code_box))
        self.assertEqual((self.file(), self.ensure()), (ca, "ok"))

    def test_only_with_an_own_authority_and_a_volume(self):
        code_box = self.offer()
        self.use("neu")
        self.volume = False
        self.assertFalse(self.hand_over(*code_box))
        self.assertIn("Volume", self.log.getvalue())
        self.volume, self.cfg["nts_own_ca"] = True, False
        self.assertFalse(self.hand_over(*code_box))
        self.assertIn("keine eigene Stelle", self.log.getvalue())
        self.assertEqual((os.listdir(self.lib), self.events()), ([], []))

    def test_link_in_place_is_left_alone(self):
        ca, code_box = self.file(), self.offer()
        self.use("neu")
        target = self.lib + "/fremd"
        os.mkdir(target)
        os.symlink(target, self.ca)
        self.assertTrue(self.hand_over(*code_box))
        self.assertEqual((self.file(), os.path.islink(self.ca), os.listdir(target)), (ca, False, []))


class SocketTest(Base):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.run_dir, ntsumzug.SOCKET)

    def connect(self):
        until = time.monotonic() + 5
        while True:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(sock.close)
            sock.settimeout(8)
            try:
                sock.connect(self.path)
                return sock
            except OSError:
                sock.close()
                if time.monotonic() > until:
                    raise
                time.sleep(0.02)

    def test_nobody_comes(self):
        with mock.patch.object(ntsumzug, "WAIT_SECONDS", 0.2):
            self.receive().join()
        self.assertEqual((self.rc, os.path.exists(self.path)), (4, False))

    def test_connection_has_less_time_than_the_handover(self):
        """Der Supervisor ruht so lange: Verbindet sich niemand, endet es viel früher als WAIT_SECONDS."""
        self.assertLessEqual(ntsumzug.CONNECT_SECONDS, 3)
        with mock.patch.object(ntsumzug, "CONNECT_SECONDS", 0.2):
            began = time.monotonic()
            self.receive().join()
        self.assertEqual(self.rc, 4)
        self.assertLess(time.monotonic() - began, 2)

    def test_refused_at_once_without_an_own_authority(self):
        self.cfg["nts_own_ca"] = False
        with mock.patch.object(ntsumzug, "_listen", side_effect=AssertionError("wartet")):
            self.receive().join()
        self.assertEqual(self.rc, 4)

    def test_silent_slow_and_oversized_peers(self):
        before = self.file()
        for sent in (b"", b"{", b"x" * (ntsumzug.LINE_MAX + 10), b"kein json\n", b"{}\n", b'{"code": 1, "box": "%"}\n'):
            with self.subTest(sent[:12]), mock.patch.object(ntsumzug, "WAIT_SECONDS", 1.0):
                thread = self.receive()
                sock = self.connect()
                start = time.monotonic()
                with contextlib.suppress(OSError):
                    sock.sendall(sent)
                thread.join()
                self.assertLess(time.monotonic() - start, 4)
                self.assertEqual((self.rc, self.file()), (4, before))
        self.assertNotIn("Traceback", self.log.getvalue())

    def test_leftover_socket_is_replaced(self):
        Path(self.path).write_text("Rest")
        code_box = self.offer()
        self.assertTrue(self.hand_over(*code_box))

    def test_other_user_is_turned_away(self):
        """Der Fremde verbraucht den Versuch nicht: Danach kommt das Dashboard noch durch."""
        code, box = self.offer()
        line = json.dumps({"code": code, "box": base64.b64encode(box).decode()}).encode() + b"\n"
        with mock.patch.object(ntsumzug, "_allowed_uids", side_effect=[{12345}, {os.getuid()}]):
            thread = self.receive()
            self.assertEqual(self.connect().recv(10), b"")
            sock = self.connect()
            sock.sendall(line)
            self.assertEqual(sock.recv(100), b'{"ok": true}\n')
            thread.join()
        self.assertIn("anderen Benutzer abgewiesen", self.log.getvalue())

    @unittest.skipUnless(os.getuid() == 0, "wechselt den Benutzer: braucht root")
    def test_socket_rights(self):
        for folder in (self.tmp, os.path.dirname(self.run_dir), self.run_dir):
            os.chmod(folder, 0o755)
        app = mock.Mock(pw_uid=990, pw_gid=990)
        with mock.patch.object(ntsumzug.pwd, "getpwnam", return_value=app), mock.patch.object(ntsumzug, "WAIT_SECONDS", 3.0):
            thread = self.receive()
            until = time.monotonic() + 3
            while not (os.path.exists(self.path) and os.stat(self.path).st_gid == 990 and stat.S_IMODE(os.stat(self.path).st_mode) == 0o660):
                self.assertLess(time.monotonic(), until)
                time.sleep(0.02)

            def call(uid):
                code = (f"import os,socket;os.setgroups([]);os.setgid({uid});os.setuid({uid});"
                        f"s=socket.socket(socket.AF_UNIX);s.connect({self.path!r});s.sendall(b'{{}}\\n');print(s.recv(99).decode())")
                return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
            self.assertIn("PermissionError", call(65534).stderr)
            self.assertIn('"ok": false', call(990).stdout)
            thread.join()

    def test_no_secret_in_process_list(self):
        """Code und Schlüssel tauchen in keinem Argument und keiner Umgebung eines gestarteten Programms auf."""
        real, seen = subprocess.Popen, []

        def popen(args, *more, **kw):
            seen.append(repr(args) + repr(kw.get("env")))
            return real(args, *more, **kw)
        with mock.patch.object(subprocess, "Popen", popen):
            code, box = self.offer()
            self.assertTrue(self.hand_over(code, box))
        self.assertGreater(len(seen), 5)
        for secret in (code, code.replace("-", ""), self.file().decode().splitlines()[1]):
            self.assertNotIn(secret, "".join(seen))


@unittest.skipUnless(shutil.which("bash"), "bash fehlt")
class SupervisorTest(Base):
    """Die echte Anforderung im Supervisor, mit echtem Mitschnitt (logtee.py)."""

    def script(self, *names):
        text = (ROOT / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
        return "\n".join(re.search(rf"^{name}\(\) \{{.*?^\}}$", text, re.S | re.M).group(0) for name in names)

    def test_code_only_in_the_container_log(self):
        requests = os.path.join(self.tmp, "req")
        os.mkdir(requests)
        Path(requests, "nts-ca.request").write_text("umzug-aus")
        # Der root-Teil mit denselben Ersatzwerten wie hier im Test.
        app = os.path.join(self.tmp, "app")
        os.mkdir(app)
        for name in ("rootsafe.py", "logtee.py"):
            shutil.copy(ROOT / "app" / name, app)
        Path(app, "ntsumzug.py").write_text(f"""import sys
sys.path[:0] = [{str(ROOT / 'app')!r}, {str(ROOT / 'tests')!r}]
del sys.modules["__main__"]
import _isolation, importlib.util, os
import confgen, ntsca, settings
os.environ.update(NTPGUI_NTS_CA_DIR={self.ca!r}, NTPGUI_RUN_DIR={self.run_dir!r})
settings.values = lambda env=None: {self.cfg!r}
settings.NTS_CONFIG_FILES = ("/fehlt/a", "/fehlt/b")
confgen.CUSTOM_CHRONY = "/fehlt/c"
ntsca.OWNER = os.getuid()
spec = importlib.util.spec_from_file_location("echt", {str(ROOT / 'app' / 'ntsumzug.py')!r})
echt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(echt)
sys.exit(echt.main(sys.argv[1:]))
""")
        body = f"""set -euo pipefail
RUN_DIR={self.run_dir}; REQUEST_DIR={requests}; APP_DIR={app}; LOGTEE_PID=""; LOG_OUT_FD=""; LOG_ERR_FD=""
log() {{ printf '[%s] %s\\n' "$1" "${{*:2}}"; }}
{self.script("start_logtee", "stop_logtee", "process_nts_request")}
start_logtee; log main davor; process_nts_request; log main danach; stop_logtee
"""
        proc = subprocess.run(["bash", "-c", body], capture_output=True, text=True, timeout=60, check=False,
                              env={**os.environ, "NTPGUI_LOGTEE": "1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        row = json.loads(Path(self.run_dir, ntsumzug.FILE).read_text())
        found = re.search(rf"^\[nts\] Umzugscode {row['number']}: ([A-Z2-9-]{{23}})$", proc.stdout, re.M)
        self.assertTrue(found, proc.stdout + proc.stderr)
        umzugbox.check_small(found.group(1), umzugbox.NTS_MAGIC, base64.b64decode(row["box"]))
        kept = Path(self.run_dir, "ntp-gui.log").read_text()
        self.assertIn("danach", kept)
        self.assertNotIn("Umzugscode", kept)
        for folder, _dirs, files in os.walk(self.tmp):
            for name in files:
                self.assertNotIn(found.group(1).encode(), Path(folder, name).read_bytes(), name)

    def test_repeated_requests_do_not_hold_the_watchdog(self):
        """Nach einer langsamen Übergabe zählt eine Weile keine neue, nach einer schnellen sofort wieder."""
        requests = os.path.join(self.tmp, "req")
        os.mkdir(requests)
        body = f"""set -euo pipefail
RUN_DIR={self.run_dir}; REQUEST_DIR={requests}; APP_DIR={ROOT / 'app'}; NTS_MOVE_AFTER=0; CLOCK=100; TOOK=0
log() {{ :; }}
mono() {{ printf '%s' "$CLOCK"; }}
timeout() {{ echo Übergabe; CLOCK=$((CLOCK + TOOK)); return 4; }}
{self.script("process_nts_request")}
ask() {{ printf umzug-ein > "$REQUEST_DIR/nts-ca.request"; process_nts_request; [[ ! -e "$REQUEST_DIR/nts-ca.request" ]]; echo "$CLOCK"; }}
ask; ask; TOOK=3; ask; ask; CLOCK=132; ask; CLOCK=133; ask
"""
        proc = subprocess.run(["bash", "-c", body], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        done = "Übergabe"
        self.assertEqual(proc.stdout.split(), [done, "100", done, "100", done, "103", "103", "132", done, "136"])

    def test_stopped_while_waiting(self):
        """Ein Abbruch durch „timeout“ lässt die Stelle, wie sie ist."""
        before = self.file()
        pid = os.fork()
        if not pid:
            os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
            os._exit(ntsumzug.main(["ein"]))
        path = os.path.join(self.run_dir, ntsumzug.SOCKET)
        until = time.monotonic() + 5
        while not os.path.exists(path) and time.monotonic() < until:
            time.sleep(0.02)
        os.kill(pid, signal.SIGTERM)
        os.waitpid(pid, 0)
        self.assertEqual((self.file(), self.ensure()), (before, "ok"))
        self.assertTrue(self.hand_over(*self.offer()), "Der liegengebliebene Socket stört nicht")


if __name__ == "__main__":
    unittest.main()
