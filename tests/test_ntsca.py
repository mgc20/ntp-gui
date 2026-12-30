"""Eigene Zertifizierungsstelle für NTS (app/ntsca.py): echtes openssl, Wegwerfordner, gefälschte Uhr."""

import base64
import contextlib
import io
import json
import os
import re
import shutil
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

import autopilot  # noqa: E402
import certwatch  # noqa: E402
import chrony  # noqa: E402
import confgen  # noqa: E402
import events  # noqa: E402
import hardware  # noqa: E402
import insights  # noqa: E402
import ntsca  # noqa: E402
import rootsafe  # noqa: E402
import settings  # noqa: E402

DAY = 86400
NAME = "zeit.example.com"
DEFAULTS = {key: field["default"] for key, field in settings.FIELDS.items()}
CONFIG = ntsca._CONFIG


@unittest.skipUnless(shutil.which("openssl"), "openssl fehlt")
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ntsca-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.lib, self.run_dir = os.path.join(self.tmp, "lib"), os.path.join(self.tmp, "run")
        os.mkdir(self.lib, 0o755)
        os.mkdir(self.run_dir, 0o755)
        self.ca, self.certs = os.path.join(self.lib, "nts-ca"), os.path.join(self.lib, "nts-certs")
        self.now, self.boot, self.clock, self.volume = time.time(), 1_000_000.0, True, True
        self.cfg = dict(DEFAULTS, nts_own_ca=True, nts_server_enable=True, nts_server_name=NAME)
        chrony._OWN_MISSING["since"] = None
        for patch in (
                mock.patch.dict(os.environ, {"NTPGUI_NTS_CA_DIR": self.ca, "NTPGUI_RUN_DIR": self.run_dir,
                                             "NTPGUI_NTS_CERT_DIR": self.certs}),
                mock.patch.object(settings, "values", lambda env=None: self.cfg),
                mock.patch.object(settings, "volume_mounted", lambda path: self.volume),
                mock.patch.object(settings, "NTS_CONFIG_FILES", (self.tmp + "/nts.crt", self.tmp + "/nts.key")),
                mock.patch.object(confgen, "CUSTOM_CHRONY", self.tmp + "/fehlt.conf"),
                mock.patch.object(ntsca, "OWNER", os.getuid()),
                mock.patch.object(rootsafe, "ROOT_UID", os.getuid())):
            patch.start()
            self.addCleanup(patch.stop)
        self.log = io.StringIO()

    def _call(self, func):
        with contextlib.redirect_stderr(self.log):
            return func(now=self.now, boot=self.boot, clock=lambda now: self.clock)

    def ensure(self):
        return self._call(ntsca.ensure)

    def replace(self):
        return self._call(ntsca.replace)

    def later(self, days):
        self.now += days * DAY
        self.boot += days * DAY

    def state(self):
        return json.loads(Path(self.run_dir, "nts-own.json").read_text(encoding="utf-8"))

    def outcome(self):
        state = self.state()
        return state["state"], state["reason"]

    def file(self, name):
        return Path(self.ca, name).read_bytes()

    def titles(self):
        path = Path(self.run_dir, "events.jsonl")
        return [json.loads(line)["title"] for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class CertificateTest(Base):
    def make_ca(self, name):
        key = ntsca.new_key()
        return ntsca._issue("ntp-gui Zertifikatsstelle test", key, name, self.now - 2 * DAY, self.now + 3650 * DAY), key

    def check(self, ca, san, target, purpose="sslserver", eku="serverAuth"):
        """Zertifikat dieser Stelle mit beliebigem SAN und Zweck ausstellen und openssl fragen."""
        config = CONFIG.replace("extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauth",
                                f"extendedKeyUsage={eku}\nsubjectKeyIdentifier=hash\nauth")
        with mock.patch.object(ntsca, "_san", lambda name: san), mock.patch.object(ntsca, "_CONFIG", config):
            leaf = ntsca._issue("ntp-gui NTS", ntsca.new_key(), NAME, self.now - 2 * DAY, self.now + 180 * DAY, ca)
        ca_path, path = os.path.join(self.tmp, "ca"), os.path.join(self.tmp, "leaf")
        Path(ca_path).write_bytes(ca[0])
        Path(path).write_bytes(leaf)
        flag = [] if target is None else ["-verify_ip" if ntsca._ip(target) else "-verify_hostname", target]
        return subprocess.run(["openssl", "verify", "-x509_strict", "-purpose", purpose, "-CAfile", ca_path, *flag, path],
                              capture_output=True, check=False).returncode == 0

    def test_matrix(self):
        for name in (NAME, "zeit", "de"):
            ca = self.make_ca(name)
            with self.subTest(name=name):
                self.assertTrue(self.check(ca, f"DNS:{name}", name))
                self.assertFalse(self.check(ca, f"DNS:www.bank.{name}", f"www.bank.{name}"), "Untername")
                self.assertFalse(self.check(ca, "DNS:www.bank.example", "www.bank.example"), "fremder Name")
                self.assertFalse(self.check(ca, "IP:192.0.2.9", "192.0.2.9"), "fremde Adresse")
        for name, other in (("192.0.2.10", "192.0.2.11"), ("2001:db8::10", "2001:db8::11")):
            ca = self.make_ca(name)
            with self.subTest(name=name):
                self.assertTrue(self.check(ca, f"IP:{name},DNS:ntp-gui.invalid", name))
                self.assertFalse(self.check(ca, f"IP:{other},DNS:ntp-gui.invalid", other))
                self.assertFalse(self.check(ca, "DNS:www.bank.example", "www.bank.example"))

    def test_not_for_mail_or_login(self):
        ca = self.make_ca(NAME)
        self.assertFalse(self.check(ca, "email:a@b.example", None, "smimesign", "emailProtection"))
        self.assertFalse(self.check(ca, "email:a@b.example", None, "sslclient", "clientAuth"))

    def test_fields(self):
        for name in (NAME, "192.0.2.10", "2001:db8::10"):
            with self.subTest(name=name):
                shutil.rmtree(self.ca, ignore_errors=True)
                shutil.rmtree(self.run_dir)
                os.mkdir(self.run_dir)
                self.cfg["nts_server_name"] = name
                self.assertEqual(self.ensure(), "ok")
                self.assertEqual(self.state()["name"], name)
                texts = [ntsca.openssl(["x509", "-noout", "-text"], self.file(f)).decode() for f in ("ca.pem", "server.pem")]
                for text in texts:
                    self.assertIn("prime256v1", text)
                    self.assertIn("ecdsa-with-SHA256", text)
                    self.assertRegex(text, r"Extended Key Usage: *\n *TLS Web Server Authentication\n")
                self.assertIn("CA:TRUE, pathlen:0", texts[0])
                self.assertIn("X509v3 Name Constraints: critical", texts[0])
                self.assertRegex(texts[0], r"CN ?= ?ntp-gui Zertifikatsstelle [0-9a-f]{8}")
                self.assertIn("CA:FALSE", texts[1])
                ca, leaf = (ntsca.cert_info(self.file(f)) for f in ("ca.pem", "server.pem"))
                self.assertAlmostEqual(ca["not_after"], self.now + 3650 * DAY, delta=2)
                self.assertAlmostEqual(leaf["not_after"], self.now + 180 * DAY, delta=2)
                for info in (ca, leaf):
                    self.assertAlmostEqual(info["not_before"], self.now - 2 * DAY, delta=2)
                self.assertTrue(60 * DAY <= leaf["not_after"] - self.state()["renew_at"] <= 65 * DAY + 1)

    def test_names_that_could_break_the_config_are_refused(self):
        for name in ("a,DNS:b", "a\nCA:TRUE", "a\n", "fe80::1%x,DNS:b", "fe80::1%a\nb", "$x", "*.example.com", "a b", ""):
            with self.subTest(name=name), self.assertRaises(ntsca.Failed):
                ntsca._issue("x", b"", name, self.now, self.now + DAY)


class SecretsTest(Base):
    def test_key_nowhere(self):
        """Alle Aufrufe mitgeschnitten: kein Schlüssel in Argument, Umgebung, Zwischendatei, Log oder Zustand."""
        keys, calls, files = [], [], []
        real_run, real_key = subprocess.run, ntsca.new_key

        def run(args, **kw):
            calls.append((list(args), kw.get("env")))
            for folder, _dirs, names in os.walk(self.run_dir):
                files.extend(Path(folder, n).read_bytes() for n in names)
            return real_run(args, **kw)

        def new_key():
            keys.append(real_key())
            return keys[-1]
        with mock.patch.object(subprocess, "run", run), mock.patch.object(ntsca, "new_key", new_key), \
                mock.patch.dict(os.environ, {"OPENSSL_CONF": os.path.join(self.tmp, "kaputt")}):
            self.assertEqual(self.ensure(), "ok")
            self.later(125)
            self.assertEqual(self.ensure(), "ok")
            self.assertTrue(self.replace())
            confgen.prepare_nts_files(self.cfg, self.certs, warn=lambda *a: self.log.write(str(a)), ids=None) \
                if os.getuid() == 0 else None
            with mock.patch.object(ntsca, "verify", return_value=False):
                self.later(125)
                self.ensure()
        self.assertGreaterEqual(len(keys), 5)
        for folder, _dirs, names in os.walk(self.run_dir):
            files.extend(Path(folder, n).read_bytes() for n in names)
        texts = [json.dumps(calls).encode(), self.log.getvalue().encode(), *files,
                 json.dumps(chrony.nts_server_status(self.cfg, {})).encode(), json.dumps(chrony.nts_own_status(self.cfg)).encode()]
        for key in keys:
            body = b"".join(key.splitlines()[1:-1])
            raw = base64.b64decode(body)[-100:]
            for text in texts:
                self.assertNotIn(body[:40], text.replace(b"\n", b""))
                self.assertNotIn(raw[:24], text)
        self.assertNotIn(b"PRIVATE KEY", b"".join(texts))
        self.assertTrue(all(env and env["OPENSSL_CONF"] == "/dev/null" and "/nonexistent" == env["HOME"]
                            for args, env in calls))

    def test_exception_text_of_others_stays_out_of_the_log(self):
        with mock.patch.object(ntsca, "_install", side_effect=ValueError("GEHEIM")):
            self.ensure()
        self.assertEqual(self.outcome(), ("error", "failed"))
        self.assertNotIn("GEHEIM", self.log.getvalue())

    def test_modes(self):
        self.ensure()
        self.assertEqual(stat.S_IMODE(os.stat(self.ca).st_mode), 0o700)
        for name in ("ca.pem", "server.pem"):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.ca, name)).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.run_dir, "nts-own.json")).st_mode), 0o644)
        public = Path(self.run_dir, "ntp-gui-ca.crt")
        self.assertEqual(stat.S_IMODE(public.stat().st_mode), 0o644)
        self.assertNotIn(b"PRIVATE KEY", public.read_bytes())
        self.assertEqual(sorted(os.listdir(self.run_dir)), ["events.jsonl", "ntp-gui-ca.crt", "nts-own.json"])


class LifecycleTest(Base):
    def test_renews_at_the_limit_and_keeps_the_authority(self):
        self.ensure()
        ca, server, renew_at = self.file("ca.pem"), self.file("server.pem"), self.state()["renew_at"]
        start, boot = self.now, self.boot
        self.now, self.boot = renew_at - DAY, boot + (renew_at - DAY - start)
        self.assertEqual(self.ensure(), "ok")
        self.assertEqual(self.file("server.pem"), server)
        self.now, self.boot = renew_at, self.boot + DAY
        self.assertEqual(self.ensure(), "ok")
        self.assertNotEqual(self.file("server.pem"), server)
        self.assertNotEqual(ntsca.split_pem(self.file("server.pem"))[1], ntsca.split_pem(server)[1], "neuer Schlüssel")
        self.assertEqual(self.file("ca.pem"), ca)
        self.assertEqual(self.titles(), ["NTS-Zertifikat erzeugt"])

    def test_unsynced_clock_writes_nothing(self):
        self.clock = False
        self.assertEqual(self.ensure(), "waiting_clock")
        self.assertEqual(os.listdir(self.lib), [])
        self.assertIsNone(self.state()["reason"])
        self.boot += 3601
        self.ensure()
        self.assertEqual(self.outcome(), ("waiting_clock", "no_source"))
        self.clock = True
        self.assertEqual(self.ensure(), "ok")
        server = self.file("server.pem")
        self.clock = False
        self.assertEqual(self.ensure(), "ok", "ein gültiges Zertifikat braucht keine Uhr")
        self.later(150)
        self.assertEqual(self.ensure(), "waiting_clock")
        self.assertEqual(self.file("server.pem"), server)

    def test_clock_rule(self):
        good = {"synchronised": True, "local_reference": False, "system_time_offset": 0.01}
        cases = [(good, True), ({**good, "synchronised": False}, False), ({**good, "system_time_offset": -1.5}, False),
                 ({**good, "system_time_offset": None}, False), ({}, False)]
        for tracking, expected in cases:
            with self.subTest(tracking=tracking), mock.patch.object(chrony, "run", return_value=""), \
                    mock.patch.object(chrony, "parse_tracking", return_value=tracking):
                self.assertIs(ntsca.clock_ok(time.time() + 60), expected)
        with mock.patch.object(chrony, "run", return_value=""), mock.patch.object(chrony, "parse_tracking", return_value=good):
            self.assertFalse(ntsca.clock_ok(1_000_000.0), "vor dem Stand des Programms")
        local = "7F7F0101,,10,1790000000.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,1.0,Normal\n"
        with mock.patch.object(chrony, "run", return_value=local):
            self.assertFalse(ntsca.clock_ok(time.time() + 60), "nur die eigene Uhr")
        with mock.patch.object(chrony, "run", side_effect=chrony.ChronyError("x")):
            self.assertFalse(ntsca.clock_ok(time.time() + 60))

    def test_abort_before_replace_keeps_the_old_state(self):
        self.ensure()
        server = self.file("server.pem")
        self.later(125)
        real = os.replace

        def broken(src, dst, **kw):
            if dst == "server.pem":
                raise OSError("Strom weg")
            return real(src, dst, **kw)
        with mock.patch.object(os, "replace", broken):
            self.ensure()
        self.assertEqual(self.outcome(), ("error", "failed"))
        self.assertEqual(self.file("server.pem"), server)
        self.assertEqual(sorted(os.listdir(self.ca)), ["ca.pem", "server.pem"])
        ca = self.file("ca.pem")
        with mock.patch.object(ntsca, "_new_server", side_effect=ntsca.Failed("x")):
            self.assertFalse(self.replace())
        self.assertEqual((self.file("ca.pem"), self.file("server.pem")), (ca, server))
        self.assertEqual(os.listdir(self.lib), ["nts-ca"])

    def test_not_before_in_the_future_is_reissued(self):
        real = self.now
        self.now += 30 * DAY
        self.ensure()
        self.now = real
        self.assertEqual(self.ensure(), "waiting_clock", "auch die Stelle gilt noch nicht")
        self.now += 28 * DAY + 60
        parts = ntsca.split_pem(self.file("ca.pem"))
        late = ntsca._new_server(parts, NAME, self.now + 10 * DAY)
        with open(os.path.join(self.ca, "server.pem"), "wb") as handle:
            handle.write(late)
        self.assertEqual(self.ensure(), "ok")
        self.assertNotEqual(self.file("server.pem"), late)

    def test_at_most_two_a_day(self):
        with mock.patch.object(ntsca, "renew_days", return_value=400):   # ewig fällig
            self.assertEqual(self.ensure(), "ok")
            self.assertEqual(self.ensure(), "ok")
            server = self.file("server.pem")
            self.assertEqual(self.ensure(), "error")
            self.assertEqual(self.outcome(), ("error", "too_often"))
            self.boot += DAY - 1
            self.ensure()
            self.assertEqual(self.file("server.pem"), server)
            self.boot += 2
            self.assertEqual(self.ensure(), "ok")
            self.assertNotEqual(self.file("server.pem"), server)
            self.boot = 100.0   # Gerät neu gestartet: Werte in der Zukunft zählen nicht
            self.assertEqual(self.ensure(), "ok")

    def test_no_volume(self):
        self.volume = False
        self.assertEqual(self.ensure(), "error")
        self.assertEqual(self.outcome(), ("error", "no_volume"))
        self.assertEqual(os.listdir(self.lib), [])
        self.volume = True
        self.ensure()
        self.volume = False
        self.later(125)
        server = self.file("server.pem")
        self.assertEqual(self.ensure(), "ok", "eine vorhandene Stelle wird weiter benutzt")
        self.assertNotEqual(self.file("server.pem"), server)

    def test_authority_vanishes(self):
        self.ensure()
        shutil.rmtree(self.ca)
        self.assertEqual(self.ensure(), "error")
        self.assertEqual(self.outcome(), ("error", "ca_missing"))
        self.assertEqual(os.listdir(self.lib), [])
        self.assertTrue(self.replace())
        self.assertEqual(self.outcome(), ("ok", None))

    def test_broken_authority(self):
        self.ensure()
        with open(os.path.join(self.ca, "ca.pem"), "wb") as handle:
            handle.write(b"kaputt")
        self.ensure()
        self.assertEqual(self.outcome(), ("error", "ca_broken"))
        self.assertEqual(self.file("ca.pem"), b"kaputt")

    def test_name_change_needs_replace(self):
        self.ensure()
        before = self.file("ca.pem"), self.file("server.pem")
        for name in ("andere.example.com", "sub." + NAME, "192.0.2.10", "2001:db8::10"):
            self.cfg["nts_server_name"] = name
            with self.subTest(name=name):
                self.assertEqual(self.ensure(), "name_changed")
                self.assertEqual((self.file("ca.pem"), self.file("server.pem")), before)
                self.assertEqual(self.state()["name"], NAME)
        self.assertTrue(self.replace())
        self.assertEqual((self.state()["state"], self.state()["name"]), ("ok", "2001:db8::10"))
        self.cfg["nts_server_name"] = "2001:DB8:0::10".lower()
        self.assertEqual(self.ensure(), "ok", "andere Schreibweise derselben Adresse")

    def test_openssl_not_running_says_nothing_about_the_files(self):
        """Zeitüberschreitung oder Abbruch durch ein Signal: weder beschädigt noch neuer Name, und nichts Neues ausstellen."""
        self.ensure()
        before = self.file("ca.pem"), self.file("server.pem")
        real = subprocess.run
        for command in ("verify", "x509", "pkey"):
            for how in ("timeout", "signal"):
                def run(args, _command=command, _how=how, **kw):
                    if args[1] != _command:
                        return real(args, **kw)
                    if _how == "timeout":
                        raise subprocess.TimeoutExpired(args, 1)
                    return subprocess.CompletedProcess(args, -9, b"", b"")
                with self.subTest(command=command, how=how):
                    with mock.patch.object(subprocess, "run", run):
                        self.ensure()
                    self.assertEqual(self.outcome(), ("error", "failed"))
                    self.assertEqual((self.file("ca.pem"), self.file("server.pem")), before)
        self.assertEqual(self.ensure(), "ok")
        self.assertEqual((self.file("ca.pem"), self.file("server.pem")), before)

    def test_replace(self):
        self.ensure()
        ca = self.file("ca.pem")
        self.clock = False
        self.assertFalse(self.replace())
        self.assertEqual(self.outcome(), ("error", "clock_unsynced"))
        self.assertEqual(self.file("ca.pem"), ca)
        self.assertEqual(self.ensure(), "ok", "ensure setzt den wahren Zustand wieder")
        self.clock = True
        self.assertTrue(self.replace())
        fresh = self.file("ca.pem")
        self.assertNotEqual(fresh, ca)
        self.assertTrue(os.path.exists(os.path.join(self.ca, "drop-ntskeys")))
        self.assertEqual(os.listdir(self.lib), ["nts-ca"])
        self.assertEqual(self.titles()[-1], "Neue Zertifizierungsstelle – Geräte brauchen die neue Datei")
        self.assertFalse(self.replace(), "höchstens einmal je Minute")
        self.assertEqual(self.file("ca.pem"), fresh)
        for _ in range(3):   # zählt nicht gegen die Obergrenze
            self.boot += 61
            self.assertTrue(self.replace())
        self.assertFalse(ntsca.verify(ca, self.file("server.pem"), NAME))

    def test_idle_states(self):
        self.cfg["nts_server_name"] = ""
        self.assertEqual(self.ensure(), "name_missing")
        self.cfg["nts_server_enable"] = False
        self.assertEqual(self.ensure(), "off")
        self.assertFalse(self.replace())
        self.assertEqual(os.listdir(self.lib), [])
        self.cfg["nts_own_ca"] = False
        os.unlink(os.path.join(self.run_dir, "nts-own.json"))
        self.assertIsNone(self.ensure())
        self.assertEqual(os.listdir(self.run_dir), [])

    def test_setgid_on_the_parent_folder(self):
        """setgid vererbt sich auf neue Ordner: trotzdem genau 0700, nicht „ca_untrusted“."""
        os.chmod(self.lib, 0o2755)
        self.assertEqual(self.ensure(), "ok")
        self.assertEqual(stat.S_IMODE(os.stat(self.ca).st_mode), 0o700)
        self.assertTrue(self.replace())

    def test_leftovers_are_removed(self):
        self.ensure()
        for name in ("nts-ca.neu-0123abcd", "nts-ca.alt-0123abcd"):
            os.mkdir(os.path.join(self.lib, name), 0o700)
            Path(self.lib, name, "ca.pem").write_text("alt")
        os.symlink(self.run_dir, os.path.join(self.lib, "nts-ca.alt-89abcdef"))
        os.mkdir(os.path.join(self.lib, "nts-ca.neu-fremd"))
        self.assertEqual(self.ensure(), "ok")
        self.assertEqual(sorted(os.listdir(self.lib)), ["nts-ca", "nts-ca.alt-89abcdef", "nts-ca.neu-fremd"])
        shutil.rmtree(self.ca)
        os.unlink(os.path.join(self.run_dir, "ntp-gui-ca.crt"))
        os.mkdir(os.path.join(self.lib, "nts-ca.alt-0123abcd"), 0o700)
        self.ensure()
        self.assertEqual(self.outcome(), ("error", "ca_missing"))


class TrustTest(Base):
    """/var/lib/chrony gehört _chrony: Was dort untergeschoben ist, wird nie gelesen und nie übernommen."""

    def setUp(self):
        super().setUp()
        self.ensure()
        self.assertTrue(ntsca.server_pem() is not None)

    def refused(self):
        self.assertTrue(ntsca.server_pem() is None)
        self.assertEqual(self.ensure(), "error")
        self.assertEqual(self.outcome(), ("error", "ca_untrusted"))

    def recovers(self):
        self.assertTrue(self.replace())
        self.assertEqual(self.outcome(), ("ok", None))
        self.assertFalse(os.path.islink(self.ca))
        self.assertTrue(ntsca.server_pem() is not None)

    def test_folder_as_link(self):
        other = os.path.join(self.tmp, "ziel")
        os.rename(self.ca, other)
        os.symlink(other, self.ca)
        before = sorted(os.listdir(other)), Path(other, "ca.pem").read_bytes()
        self.refused()
        self.recovers()
        self.assertEqual((sorted(os.listdir(other)), Path(other, "ca.pem").read_bytes()), before)

    def test_wrong_folder_mode(self):
        os.chmod(self.ca, 0o750)
        self.refused()
        self.assertEqual(stat.S_IMODE(os.stat(self.ca).st_mode), 0o750, "nicht „repariert“")
        self.recovers()

    def test_wrong_file(self):
        for what in ("mode", "hardlink", "link", "fifo"):
            for name in ("ca.pem", "server.pem"):
                path, copy = os.path.join(self.ca, name), os.path.join(self.tmp, "kopie")
                with self.subTest(what=what, name=name):
                    if what == "mode":
                        os.chmod(path, 0o640)
                    elif what == "hardlink":
                        os.link(path, copy)
                    else:
                        os.rename(path, copy)
                        os.symlink(copy, path) if what == "link" else os.mkfifo(path, 0o600)
                    self.assertEqual(self.ensure(), "error")
                    self.assertEqual(self.outcome(), ("error", "ca_untrusted"))
                    self.boot += 61
                    self.recovers()
                    if os.path.lexists(copy):
                        os.unlink(copy)

    @unittest.skipUnless(os.getuid() == 0, "braucht root")
    def test_foreign_owner(self):
        os.chown(self.ca, 65534, 65534)
        self.refused()
        self.recovers()
        left = [n for n in os.listdir(self.lib) if n.startswith("nts-ca.alt-")]
        self.assertEqual(len(left), 1, "der fremde Ordner bleibt liegen")
        self.assertIn(left[0], self.log.getvalue())
        for name in ("server.pem", "ca.pem"):
            os.chown(os.path.join(self.ca, name), 65534, 65534)
            self.assertEqual(self.ensure(), "error")
            self.assertEqual(self.outcome(), ("error", "ca_untrusted"))
            self.assertEqual(ntsca.server_pem() is None, name == "server.pem")
            os.chown(os.path.join(self.ca, name), 0, 0)

    def test_new_folder_swapped_while_installing(self):
        real, ca = ntsca._new_server, self.file("ca.pem")

        def swap(*args):
            fresh = next(n for n in os.listdir(self.lib) if ".neu-" in n)
            os.rename(os.path.join(self.lib, fresh), os.path.join(self.lib, "weg"))
            os.mkdir(os.path.join(self.lib, fresh), 0o755)
            return real(*args)
        with mock.patch.object(ntsca, "_new_server", swap):
            self.assertFalse(self.replace())
        self.assertEqual(self.outcome(), ("error", "ca_untrusted"))
        self.assertTrue(ntsca.server_pem() is None)
        self.assertEqual(Path(self.lib, "weg", "ca.pem").exists(), True)
        self.assertNotEqual(ca, b"")


class SourceTest(Base):
    def source(self, env=None, **cfg):
        result = settings.nts_cert_source({**DEFAULTS, **cfg}, env or {})
        return result["source"], result["fixed"]

    def test_order(self):
        path = {"NTS_SERVER_CERT": "/certs/a.pem"}
        own = {"nts_own_ca": True}
        self.assertEqual(self.source(), ("none", None))
        self.assertEqual(self.source(**own), ("own", None))
        self.assertEqual(self.source(path, nts_server_cert="/certs/a.pem", **own), ("files", "env"))
        self.assertEqual(self.source({"NTS_SERVER_KEY": "/certs/a.key"}, nts_server_key="/certs/a.key", **own), ("files", "env"))
        self.assertEqual(self.source(path, nts_server_cert="/certs/b.pem", **own), ("files", None), "im Dashboard gewählt")
        self.assertEqual(self.source(nts_server_cert="/certs/b.pem", **own), ("files", None))
        self.assertEqual(self.source({"NTS_SERVER_CERT": ""}, **own), ("own", None), "leer sperrt nichts")
        self.assertEqual(self.source({"NTS_SERVER_CERT": "/etc/shadow"}, **own), ("own", None), "unzulässig gilt nicht")

    def test_config_files_even_one_broken_or_dangling(self):
        cert, key = settings.NTS_CONFIG_FILES
        for path in (cert, key):
            Path(path).write_text("kaputt")
            os.chmod(path, 0)
            self.assertEqual(self.source(nts_own_ca=True), ("files", "config"))
            os.unlink(path)
        os.symlink("/fehlt/ganz", cert)
        self.assertEqual(self.source(nts_own_ca=True), ("files", "config"))

    def test_locked_config_folder(self):
        """Ordner für das Dashboard gesperrt: Es gilt, was der Supervisor gesehen hat."""
        folder = os.path.join(self.tmp, "config")
        os.mkdir(folder)
        files = (folder + "/nts.crt", folder + "/nts.key")
        real = os.lstat

        def lstat(path, **kw):
            if str(path) in files:
                raise PermissionError(13, "gesperrt")
            return real(path, **kw)

        def dashboard():
            with mock.patch.object(settings.os, "lstat", lstat), mock.patch.object(settings.os, "geteuid", return_value=65534):
                return self.source(nts_own_ca=True)

        def supervisor():
            with mock.patch.object(confgen.os, "geteuid", return_value=0):
                confgen._note_nts_config({"NTPGUI_RUN_DIR": self.run_dir})
        with mock.patch.object(settings, "NTS_CONFIG_FILES", files):
            self.assertEqual(dashboard(), ("files", "locked"), "keine Angabe: kein stiller Wechsel")
            supervisor()
            self.assertEqual(dashboard(), ("own", None), "leerer Ordner sperrt nichts")
            os.symlink("/fehlt/ganz", files[1])
            supervisor()
            self.assertEqual(dashboard(), ("files", "config"))
            Path(confgen.CUSTOM_CHRONY).write_text("")
            supervisor()
            self.assertEqual(dashboard(), ("files", "locked"), "eigene chrony.conf sähe das Dashboard dort auch nicht")

    @unittest.skipUnless(os.getuid() == 0, "wie im Supervisor: root")
    def test_apply_notes_the_config_folder(self):
        with mock.patch.object(settings, "load_error", side_effect=RuntimeError("danach")), self.assertRaises(RuntimeError):
            confgen.apply({"NTPGUI_RUN_DIR": self.run_dir})
        self.assertEqual(Path(self.run_dir, settings.NTS_CONFIG_MARK).read_text(), "0")

    def test_paths_always_filled(self):
        result = settings.nts_cert_source(DEFAULTS, {})
        self.assertEqual((result["cert"], result["key"]), ("/config/nts.crt", "/config/nts.key"))
        result = settings.nts_cert_source({**DEFAULTS, "nts_own_ca": True}, {})
        self.assertEqual((result["cert"], result["key"]), (self.ca + "/server.pem",) * 2)

    def test_volume(self):
        text = ("1 1 0:1 / / rw - overlay o rw\n2 1 0:2 / /var/lib/chrony rw - ext4 /dev/x rw\n"
                "3 1 0:3 / /run rw - tmpfs tmpfs rw\n")
        real = _VOLUME_MOUNTED
        with mock.patch("builtins.open", lambda *a, **k: io.StringIO(text)), \
                mock.patch.object(os.path, "realpath", lambda p: p):
            self.assertTrue(real("/var/lib/chrony/nts-ca"))
            self.assertFalse(real("/run/chrony"))
            self.assertFalse(real("/opt"))


_VOLUME_MOUNTED = settings.volume_mounted


@unittest.skipUnless(os.getuid() == 0, "wie im Supervisor: root")
class CopiesTest(Base):
    def prepare(self, **kw):
        self.warnings = []
        return confgen.prepare_nts_files(self.cfg, self.certs, warn=lambda area, text: self.warnings.append(text), ids=None, **kw)

    def test_copies_and_never_the_original(self):
        self.assertIsNone(self.prepare())
        self.assertEqual(confgen.nts_watch_paths(self.cfg), [self.ca + "/server.pem", *settings.NTS_CONFIG_FILES],
                         "auch solange sie fehlen: Eigene Dateien gehen vor, sobald es sie gibt")
        self.ensure()
        expected = (self.certs + "/server.crt", self.certs + "/server.key")
        self.assertEqual(self.prepare(dry_run=True), expected)
        self.assertFalse(os.path.exists(self.certs))
        self.assertEqual(self.prepare(), expected)
        self.assertNotIn(b"PRIVATE KEY", Path(expected[0]).read_bytes())
        with mock.patch.object(confgen, "_install_copies", side_effect=OSError("voll")):
            self.assertEqual(self.prepare(), expected, "vorhandene Kopien bleiben in Gebrauch")
        os.chmod(self.ca, 0o755)
        self.assertEqual(self.prepare(), expected)
        shutil.rmtree(self.certs)
        self.assertIsNone(self.prepare())

    def test_broken_files_never_fall_back_to_own(self):
        self.ensure()
        for path in settings.NTS_CONFIG_FILES:
            Path(path).write_text("kaputt")
        with mock.patch.dict(settings.FIELDS["nts_server_cert"], default=settings.NTS_CONFIG_FILES[0]), \
                mock.patch.dict(settings.FIELDS["nts_server_key"], default=settings.NTS_CONFIG_FILES[1]):
            self.cfg.update(nts_server_cert=settings.NTS_CONFIG_FILES[0], nts_server_key=settings.NTS_CONFIG_FILES[1])
            self.assertIsNone(self.prepare())
        self.assertFalse(os.path.exists(self.certs))

    def test_certs_folder_as_link_or_authority(self):
        self.ensure()
        target = os.path.join(self.tmp, "ziel")
        os.mkdir(target, 0o755)
        Path(target, "server.key").write_text("fremd")
        os.symlink(target, self.certs)
        self.assertIsNone(self.prepare())
        self.assertEqual((os.listdir(target), stat.S_IMODE(os.stat(target).st_mode)), (["server.key"], 0o755))
        self.assertEqual(Path(target, "server.key").read_text(), "fremd")
        os.unlink(self.certs)
        shutil.copytree(self.ca, self.certs)
        os.chmod(self.certs, 0o700)
        self.assertIsNone(self.prepare())
        self.assertEqual(sorted(os.listdir(self.certs)), ["ca.pem", "server.pem"])
        self.assertEqual(stat.S_IMODE(os.stat(self.certs).st_mode), 0o700)


    def test_unchanged_copy_never_touches_a_link_target(self):
        """Gleicher Inhalt hinter einem Link: Besitzer und Rechte des Ziels bleiben, sonst ließe sich über einen
        schnell getauschten Link der Schlüssel der Stelle übergeben."""
        self.ensure()
        cert, key = ntsca.split_pem(self.file("server.pem"))
        os.mkdir(self.certs)
        victim = os.path.join(self.tmp, "fremd")
        for how in (os.symlink, os.link):
            with self.subTest(how=how.__name__):
                Path(victim).write_bytes(key)
                os.chmod(victim, 0o600)
                before = os.stat(victim)
                how(victim, self.certs + "/server.key")
                ids = (65534, 65534) if os.getuid() == 0 else None
                self.assertTrue(confgen._install_copies(self.certs, cert, key, ids))
                after = os.stat(victim)
                self.assertEqual((after.st_uid, after.st_mode), (before.st_uid, before.st_mode))
                self.assertNotEqual(os.lstat(self.certs + "/server.key").st_ino, before.st_ino)
                self.assertEqual(Path(self.certs, "server.key").read_bytes(), key)
                os.unlink(self.certs + "/server.key")


class StatusTest(Base):
    def own(self, clock=True):
        with mock.patch.object(events, "clock_state", return_value=clock):
            state = chrony.nts_own_status(self.cfg, now=self.now)
            return state["state"], state["reason"]

    def test_state_follows_settings_and_age(self):
        self.assertEqual(self.own(), ("creating", None))
        self.ensure()
        self.assertEqual(self.own(), ("ok", None))
        self.now += 3 * 3600 + 5
        self.assertEqual(self.own(), ("error", "stale"))
        self.assertEqual(self.own(clock=None), ("ok", None), "ohne gestellte Uhr keine Aussage")
        self.now -= 5 * 3600
        self.assertEqual(self.own(), ("error", "stale"), "Prüfung in der Zukunft")
        self.now = self.state()["renew_at"] + 2 * DAY + 60
        data = self.state()
        data["checked"] = int(self.now)
        Path(self.run_dir, "nts-own.json").write_text(json.dumps(data))
        self.assertEqual(self.own(), ("error", "renew_overdue"))
        self.cfg["nts_server_name"] = ""
        self.assertEqual(self.own(), ("name_missing", None))
        self.cfg["nts_server_enable"] = False
        self.assertEqual(self.own(), ("off", None))

    def test_switching_on_again_is_not_stale(self):
        """Lange aus und wieder an: Die alte Prüfzeit darf nicht als „Erneuerung läuft nicht“ erscheinen."""
        self.ensure()
        self.cfg["nts_own_ca"] = False
        self.assertIsNone(self.ensure())
        self.assertEqual(self.outcome(), ("off", None))
        self.now += 5 * 3600
        self.cfg["nts_own_ca"] = True
        self.assertEqual(self.own(), ("creating", None))
        chrony._OWN_MISSING["since"] -= 3 * 3600 + 1
        self.assertEqual(self.own(), ("error", "stale"))
        self.assertEqual(self.ensure(), "ok")
        self.assertEqual(self.own(), ("ok", None))

    def test_never_checked_becomes_stale(self):
        self.assertEqual(self.own(), ("creating", None))
        chrony._OWN_MISSING["since"] -= 3 * 3600 + 1
        self.assertEqual(self.own(), ("error", "stale"))

    def test_custom_chrony_conf_is_no_alarm(self):
        """Mit eigener chrony.conf ruht die eigene Stelle: weder Hinweis noch Ereignis, auch nach Stunden nicht."""
        Path(confgen.CUSTOM_CHRONY).write_text("")
        sent = []
        watch = certwatch.NtsCertWatch(lambda *a: sent.append(a), lambda since: [], lambda: True)
        os.mkdir(self.certs)
        Path(self.certs, "server.crt").write_text("alte Kopie")
        for own_ca in (True, False):
            self.cfg["nts_own_ca"] = own_ca
            self.assertIsNone(self.ensure())
            for hours in (0, 4):
                with self.subTest(own_ca=own_ca, hours=hours), mock.patch.object(events, "clock_state", return_value=True), \
                        mock.patch.object(time, "monotonic", lambda t=time.monotonic(), h=hours: t + h * 3600):
                    status = chrony.nts_server_status(self.cfg, {})
                    self.assertEqual((status["source"], status["own_state"], status["cert_exists"]), ("custom", None, False))
                    self.assertEqual(insights.nts_server_insights(status), [])
                    watch.check(status, now=self.now + hours * 3600)
                    with mock.patch.object(events, "query", return_value=[]):
                        self.assertEqual(autopilot._cert(self.cfg, self.now)["state"], "on")
                    self.assertTrue(hardware._nts_files_readable(self.cfg))
        self.assertEqual(sent, [])

    def test_status_object_has_no_lasting_identifier(self):
        self.ensure()
        pair = ntsca.split_pem(self.file("server.pem"))
        os.mkdir(self.certs)
        Path(self.certs, "server.crt").write_bytes(pair[0])
        Path(self.certs, "server.key").write_bytes(pair[1])
        with mock.patch.object(chrony, "_CERT_CACHE", {}):
            status = chrony.nts_server_status(self.cfg, {})
        text = json.dumps(status)
        self.assertEqual((status["source"], status["own_state"], status["own_reason"], status["cert_pending"]),
                         ("own", "ok", None, False))
        self.assertEqual((status["cert_issuer"], status["names"], status["name_matches_cert"]), ("eigene Stelle", [NAME], True))
        self.assertTrue(status["cert_readable"] and status["key_readable"])
        self.assertNotIn("Zertifikatsstelle", text)
        self.assertNotIn(self.state()["ca_fingerprint"], text)
        self.assertNotIn("BEGIN", text)
        self.assertEqual(insights.nts_server_insights(status), [])
        Path(self.run_dir, "nts-cert-pending").touch()
        status = chrony.nts_server_status(self.cfg, {})
        self.assertIn("Neues Zertifikat noch nicht aktiv. Starte den Container neu.",
                      [i["text"] for i in insights.nts_server_insights(status)])


class ScanTest(Base):
    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, "certs")
        os.mkdir(self.root)
        patch = mock.patch.object(settings, "NTS_CERT_ROOTS", (self.root + "/",))
        patch.start()
        self.addCleanup(patch.stop)
        ntsca_key = ntsca.new_key()
        self.pair = self.cert(NAME, ntsca_key), ntsca_key

    def cert(self, name, key, days=90, start=-1):
        return ntsca._issue("test", key, name, self.now + start * DAY, self.now + days * DAY,
                            (self.issuer(), self.issuer_key))

    def issuer(self):
        if not hasattr(self, "issuer_key"):
            self.issuer_key = ntsca.new_key()
            self.issuer_cert = ntsca._issue("test CA", self.issuer_key, "example.com", self.now - 9 * DAY, self.now + 900 * DAY)
        return self.issuer_cert

    def put(self, path, data):
        path = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_bytes(data)
        return path

    def scan(self):
        with contextlib.redirect_stderr(self.log):
            result = ntsca.scan(now=self.now)
        self.assertEqual(json.loads(Path(self.run_dir, "nts-found.json").read_text(encoding="utf-8")), result)
        self.assertNotIn("PRIVATE", json.dumps(result))
        return result

    def reasons(self):
        return {os.path.relpath(i["cert"], self.root): i["reason"] for i in self.scan()["items"]}

    def test_live_and_archive(self):
        for name, data in (("fullchain3.pem", self.pair[0] + self.issuer()), ("cert3.pem", self.pair[0]),
                           ("chain3.pem", self.issuer()), ("privkey3.pem", self.pair[1])):
            self.put(f"archive/zeit/{name}", data)
        os.makedirs(self.root + "/live/zeit")
        for name in ("fullchain", "cert", "chain", "privkey"):
            os.symlink(f"../../archive/zeit/{name}3.pem", f"{self.root}/live/zeit/{name}.pem")
        result = self.scan()
        self.assertEqual(len(result["items"]), 1)
        item = result["items"][0]
        self.assertEqual((item["cert"], item["key"]), (self.root + "/live/zeit/fullchain.pem", self.root + "/live/zeit/privkey.pem"))
        self.assertEqual((item["reason"], item["usable"], item["names"], item["id"]), ("ok", True, [NAME], 0))
        self.assertEqual(set(item), {"id", "cert", "key", "names", "issuer", "not_after", "reason", "usable"})
        self.assertEqual((result["truncated"], result["traefik"]), (False, False))
        self.assertEqual(stat.S_IMODE(os.stat(self.run_dir + "/nts-found.json").st_mode), 0o640)

    def test_loops_and_links_outside(self):
        os.symlink(self.root, self.root + "/schleife")
        outside = os.path.join(self.tmp, "geheim.pem")
        Path(outside).write_bytes(self.pair[0])
        os.symlink(outside, self.root + "/aussen.pem")
        os.symlink("fehlt.pem", self.root + "/leer.pem")
        real, opened = os.open, []
        with mock.patch.object(os, "open", lambda p, f, *a, **k: opened.append((str(p), f)) or real(p, f, *a, **k)):
            self.assertEqual(self.reasons(), {"aussen.pem": "outside", "leer.pem": "dangling"})
        # Nur mit O_PATH angefasst, nie zum Lesen geöffnet.
        self.assertTrue(all(f & os.O_PATH for p, f in opened if p.endswith("aussen.pem")))

    def test_reasons(self):
        key = self.pair[1]
        encrypted = subprocess.run(["openssl", "pkey", "-aes256", "-passout", "pass:x"], input=key, capture_output=True, check=True).stdout
        self.put("a/x.pem", self.pair[0])
        self.put("b/x.pem", self.cert(NAME, key, days=85) + self.issuer())
        self.put("b/x.key", ntsca.new_key())
        self.put("c/x.crt", self.cert(NAME, key, days=80))
        self.put("c/x.key", encrypted)
        self.put("d/x.pem", self.cert(NAME, key, days=-1, start=-30) + key)
        self.put("e/x.pem", self.cert("andere.example.com", key) + key)
        self.put("f/x.pem", b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
        self.put("g/mit leer.pem", self.cert(NAME, key, days=70) + key)
        self.put("h/x.pem", self.cert(NAME, key, days=60))
        os.symlink("/fehlt/x.key", self.root + "/h/x.key")
        reasons = self.reasons()
        self.assertEqual(reasons, {"a/x.pem": "no_key", "b/x.pem": "key_mismatch", "c/x.crt": "key_encrypted", "d/x.pem": "expired", "e/x.pem": "name_mismatch",
                                   "f/x.pem": "unreadable", "g/mit leer.pem": "outside", "h/x.pem": "dangling"})
        usable = [i["cert"] for i in self.scan()["items"] if i["usable"]]
        self.assertEqual(usable, [self.root + "/e/x.pem"])

    def test_chain_missing(self):
        self.put("x.pem", self.pair[0] + self.pair[1])
        with mock.patch.object(chrony, "public_ca", return_value=True):
            self.assertEqual(self.reasons(), {"x.pem": "chain_missing"})

    def test_fifo_and_big_file_do_not_block(self):
        os.mkfifo(self.root + "/pipe.pem")
        self.put("gross.pem", self.pair[0] + b"x" * (1024 * 1024))
        started = time.monotonic()
        self.assertEqual(self.reasons(), {"pipe.pem": "unreadable", "gross.pem": "unreadable"})
        self.assertLess(time.monotonic() - started, 5)

    def test_limits_are_told(self):
        for i in range(300):
            self.put(f"n/{i:03}.pem", b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
        started = time.monotonic()
        result = self.scan()
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["items"]), 200)
        self.assertLess(time.monotonic() - started, 12)
        with mock.patch.object(ntsca, "SCAN_ENTRIES", 10):
            self.assertTrue(self.scan()["truncated"])
        with mock.patch.object(ntsca, "SCAN_SECONDS", 0.0):
            self.assertEqual((self.scan()["truncated"], self.scan()["items"]), (True, []))

    def test_acme_json_is_never_opened(self):
        path = self.put("traefik/acme.json", b'{"key": "GEHEIM"}')
        real, opened = os.open, []

        def note(name, *args, **kw):
            opened.append(str(name))
            return real(name, *args, **kw)
        os.utime(path, (1, 1))
        with mock.patch.object(os, "open", note):
            result = self.scan()
        self.assertTrue(opened)
        self.assertTrue(result["traefik"])
        self.assertEqual(result["items"], [])
        self.assertFalse([p for p in opened if "acme" in p])
        self.assertEqual(os.stat(path).st_atime, 1, "Zugriffszeit unverändert")

    def test_link_swapped_between_check_and_read(self):
        """Der Link zeigt beim Prüfen auf eine erlaubte Datei und danach auf eine fremde: Gelesen wird die geprüfte."""
        good = self.put("gut.pem", self.pair[0] + self.pair[1])
        secret = os.path.join(self.tmp, "fremd.pem")
        Path(secret).write_bytes(b"FREMD")
        link = self.root + "/link.pem"
        os.symlink(good, link)
        real = settings.cert_path_allowed

        def swap(path):
            os.unlink(link)
            os.symlink(secret, link)
            return real(path)
        with mock.patch.object(settings, "cert_path_allowed", swap):
            self.assertEqual(ntsca.read_candidate(link), self.pair[0] + self.pair[1])
        with self.assertRaises(ntsca._Unusable) as caught:
            ntsca.read_candidate(link)
        self.assertEqual(caught.exception.args[0], "outside")


@unittest.skipUnless(os.getuid() == 0, "wechselt den Benutzer: braucht root")
class OtherUsersTest(Base):
    """Als _chrony (dem der übergeordnete Ordner gehört) und als ntpgui: nichts lesbar, auch nach Umbenennen."""
    USER = 65534

    def setUp(self):
        super().setUp()
        os.chmod(self.tmp, 0o755)
        os.chown(self.lib, self.USER, self.USER)
        os.mkdir(self.lib + "/ntp-gui")
        Path(self.lib, "drift").write_text("1")
        self.ensure()

    def as_user(self, code, uid=None):
        uid = uid or self.USER
        # Erst in den Ordner, dann den Benutzer wechseln: So zählt der Ordner selbst, nicht der Weg dorthin.
        script = f"import os;os.chdir({self.lib!r});os.setgroups([]);os.setgid({uid});os.setuid({uid});{code}"
        return subprocess.run([sys.executable, "-c", script], capture_output=True, check=False).returncode == 0

    def closed(self, folder):
        self.assertTrue(self.as_user("open('drift').read()"), "Gegenprobe: Der Ordner ist erreichbar")
        for uid in (self.USER, 990):
            for name in ("ca.pem", "server.pem"):
                self.assertFalse(self.as_user(f"open({folder + '/' + name!r}).read()", uid), (uid, name))
        st = os.stat(os.path.join(self.lib, folder, "ca.pem"))
        self.assertEqual((st.st_uid, stat.S_IMODE(st.st_mode)), (0, 0o600))
        self.assertEqual(os.stat(os.path.join(self.lib, folder)).st_uid, 0)

    def handover(self, exclude=("ntp-gui", "nts-ca")):
        rootsafe.chown_tree(self.lib, self.USER, self.USER, exclude=exclude)

    def test_normal_start(self):
        self.closed("nts-ca")
        self.handover()
        self.closed("nts-ca")
        self.handover(exclude=())   # auch ohne die Ausnahme nach Name
        self.closed("nts-ca")
        self.assertEqual(os.stat(self.lib + "/drift").st_uid, self.USER)

    def test_renamed_away(self):
        self.assertTrue(self.as_user("os.rename('nts-ca','x')"))
        self.handover()
        self.closed("x")

    def test_as_data_dir(self):
        self.assertTrue(self.as_user("os.rename('ntp-gui','weg');os.rename('nts-ca','ntp-gui')"))
        data = self.lib + "/ntp-gui"
        self.assertEqual(rootsafe.own_dir(data, 990, 990, 0o700), 3)
        rootsafe.chown_tree(data, 990, 990)
        self.closed("ntp-gui")

    def test_as_copy_folder(self):
        self.assertTrue(self.as_user("os.rename('nts-ca','nts-certs')"))
        self.assertIsNone(confgen.prepare_nts_files(self.cfg, self.certs, warn=lambda *a: None, ids=(self.USER, self.USER)))
        self.closed("nts-certs")
        self.assertEqual(sorted(os.listdir(self.certs)), ["ca.pem", "server.pem"])

    def test_own_dir_on_a_plain_folder_and_a_link(self):
        data = self.lib + "/ntp-gui"
        self.assertEqual(rootsafe.own_dir(data, 990, 990, 0o700), 0)
        self.assertEqual((os.stat(data).st_uid, stat.S_IMODE(os.stat(data).st_mode)), (990, 0o700))
        os.symlink(self.ca, self.lib + "/link")
        self.assertEqual(rootsafe.own_dir(self.lib + "/link", 990, 990, 0o755), 1)
        self.closed("nts-ca")

    def test_plain_ca_file_of_that_name_does_not_lock_the_data_dir(self):
        """Die CA-Datei für MQTT oder E-Mail liegt im Datenordner und darf ca.pem heißen."""
        data = self.lib + "/ntp-gui"
        shutil.copy(os.path.join(self.run_dir, "ntp-gui-ca.crt"), data + "/ca.pem")
        Path(data, "settings.json").write_text("{}")
        self.assertEqual(rootsafe.own_dir(data, 990, 990, 0o700), 0)
        rootsafe.chown_tree(data, 990, 990)
        self.assertEqual({os.stat(os.path.join(data, n)).st_uid for n in ("ca.pem", "settings.json")}, {990})

    def test_swap_race(self):
        """Der Ordner wird während der Übergabe ständig hin und her benannt: Die Stelle bleibt bei root."""
        stop = threading.Event()

        def flip():
            a, b = self.lib + "/nts-ca", self.lib + "/tausch"
            while not stop.is_set():
                with contextlib.suppress(OSError):
                    os.rename(a, b)
                    os.rename(b, a)
        thread = threading.Thread(target=flip)
        thread.start()
        try:
            for _ in range(200):
                self.handover()
        finally:
            stop.set()
            thread.join()
        self.closed("nts-ca")


if __name__ == "__main__":
    unittest.main()
