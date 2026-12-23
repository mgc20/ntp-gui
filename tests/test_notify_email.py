"""Tests für den E-Mail-Kanal (notify.py, 1.16) mit einem lokalen Test-SMTP-Server (tests/_smtp_server.py)."""

import contextlib
import email
import email.policy
import io
import json
import os
import shutil
import smtplib
import socket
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
from _smtp_server import TestSMTP, make_test_ca  # noqa: E402

import backup  # noqa: E402
import diagnostics  # noqa: E402
import events  # noqa: E402
import notify  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

# Testwerte zur Laufzeit zusammengesetzt (keine Literale, die wie echte Zugangsdaten aussehen).
PASSWORD = "Pw-" + "mail" + "-" + "x" * 12
USER = "zeitserver"
SENDER = "zeitserver@example.org"
RCPT = "admin@example.org"
LOOPBACK = {"OUTBOUND_TARGETS": "loopback"}


def parse(raw: bytes) -> email.message.EmailMessage:
    return email.message_from_bytes(raw, policy=email.policy.default)


class EmailBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ntpgui-mail-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.patches = [mock.patch.object(settings, "DATA_DIR", str(self.tmp)),
                        mock.patch.object(settings, "SETTINGS_FILE", str(self.tmp / "settings.json")),
                        mock.patch.dict(os.environ, LOOPBACK),
                        mock.patch.object(notify, "_known", return_value=(["nas.home.lan"], {}))]
        for p in self.patches:
            p.start()
        notify._reset_for_tests()
        events._STATE["ready_for"] = None
        events._LISTENERS.clear()

    def tearDown(self):
        notify._reset_for_tests()
        events._LISTENERS.clear()
        store.close_all()
        for p in reversed(self.patches):
            p.stop()

    def email_data(self, server: TestSMTP | None = None, **over) -> dict:
        mail = {"host": "127.0.0.1", "port": server.port if server else "", "security": "plain",
                "from": SENDER, "to": [RCPT]}
        mail.update(over.pop("email", {}))
        data = {"name": "Mail", "type": "email", "email": mail, "min_level": "warn", "debounce_min": 0}
        data.update(over)
        return data

    def save(self, server: TestSMTP | None = None, **over) -> dict:
        return notify.save_channel(self.email_data(server, **over))

    def stored(self, cid: str) -> dict:
        return notify.get_channel(cid)


# --------------------------------------------------------------------------- Prüfung
class ValidateTest(EmailBase):
    def test_saved_form(self):
        ch = self.save(email={"host": "mail.lan", "port": "", "security": "starttls", "to": "a@example.org, b@example.org"})
        self.assertEqual(ch["type_label"], "E-Mail")
        self.assertEqual(ch["topic"], "")
        self.assertEqual(ch["email"]["port"], 587)
        self.assertEqual(ch["email"]["to"], ["a@example.org", "b@example.org"])
        self.assertEqual(self.stored(ch["id"])["url"], "smtp://mail.lan:587")
        tls = self.save(email={"host": "mail.example.org", "security": "tls", "port": None})
        self.assertEqual(self.stored(tls["id"])["url"], "smtps://mail.example.org:465")
        v6 = notify.validate(self.email_data(email={"host": "fd00::25", "security": "plain", "port": 25}))
        self.assertEqual(v6["url"], "smtp+plain://[fd00::25]:25")

    def test_addresses_strict(self):
        bad = ["", "kein-at", "a@", "@b.de", "Max <max@example.org>", "max@example.org\r\nBcc: x@example.org",
               "a b@example.org", "\"x\"@example.org", "a..b@example.org", ".a@example.org", "ä@example.org",
               "a@-b.de", "a@b_c.de", "a@" + "b" * 64 + ".de", "a" * 65 + "@example.org", "a@b.de,c@d.de"]
        for value in bad:
            with self.assertRaises(notify.NotifyError, msg=value):
                notify.email_address(value)
        for value in ("a@b", "max.muster+zeit@mail.example.org", "root@nas.lan", "x_y-z%1@example.org"):
            self.assertEqual(notify.email_address(value), value)
        with self.assertRaises(notify.NotifyError):
            notify.validate(self.email_data(email={"from": "x\n@example.org"}))

    def test_address_check_is_fast(self):
        start = time.perf_counter()
        for text in ("a" * 5000 + "@", "a." * 3000 + "@x", "a@" + "a-" * 3000, "a@" + "a." * 3000 + "!"):
            with self.assertRaises(notify.NotifyError):
                notify.email_address(text)
            with self.assertRaises(notify.NotifyError):
                notify._host_ok(text.split("@")[-1] + "!")
        self.assertLess(time.perf_counter() - start, 1.0)

    def test_recipient_limit(self):
        many = [f"r{i}@example.org" for i in range(notify.EMAIL_MAX_TO + 1)]
        with self.assertRaisesRegex(notify.NotifyError, "höchstens 5"):
            notify.validate(self.email_data(email={"to": many}))
        with self.assertRaisesRegex(notify.NotifyError, "mindestens"):
            notify.validate(self.email_data(email={"to": []}))
        ok = notify.validate(self.email_data(email={"to": many[:5] + ["R0@example.org"]}))
        self.assertEqual(len(notify.email_options(ok)["to"]), 5)

    def test_plain_only_to_local_addresses(self):
        for host in ("8.8.8.8", "mail.example.org", "2a00:1450::25"):
            with self.assertRaisesRegex(notify.NotifyError, "eigenen Netz", msg=host):
                notify.validate(self.email_data(email={"host": host, "security": "plain"}))
        for host in ("192.168.1.10", "mail.lan", "mailrelay", "10.0.0.5"):
            notify.validate(self.email_data(email={"host": host, "security": "plain"}))
        notify.validate(self.email_data(email={"host": "mail.example.org", "security": "starttls"}))

    def test_blocked_targets(self):
        with mock.patch.dict(os.environ, {"OUTBOUND_TARGETS": "lan"}):
            for host in ("127.0.0.1", "169.254.169.254", "localhost"):
                with self.assertRaises(notify.NotifyError, msg=host):
                    notify.validate(self.email_data(email={"host": host, "security": "plain"}))
        for host in ("127.1", "2130706433", "mail.lan:25", "mail lan", "-x.lan", "x" * 300):
            with self.assertRaises(notify.NotifyError, msg=host):
                notify.validate(self.email_data(email={"host": host, "security": "tls"}))

    def test_user_and_password_belong_together(self):
        with self.assertRaisesRegex(notify.NotifyError, "Benutzer ohne Passwort"):
            notify.validate(self.email_data(email={"user": USER}))
        with self.assertRaisesRegex(notify.NotifyError, "Passwort ohne Benutzer"):
            notify.validate(self.email_data(secret=PASSWORD))
        with self.assertRaises(notify.NotifyError):
            notify.validate(self.email_data(email={"user": USER}, secret="mit\nzeilenumbruch"))
        ok = notify.validate(self.email_data(email={"user": USER}, secret=PASSWORD + " mit Leerzeichen"))
        self.assertEqual(ok["secret"], PASSWORD + " mit Leerzeichen")

    def test_password_keeps_spaces_at_the_edges(self):
        spaced = "  " + PASSWORD + " "
        ok = notify.validate(self.email_data(email={"user": USER}, secret=spaced))
        self.assertEqual(ok["secret"], spaced)
        with self.assertRaisesRegex(notify.NotifyError, "Passwort ohne Benutzer|Benutzer ohne Passwort"):
            notify.validate(self.email_data(email={"user": USER}, secret="   "))  # nur Leerzeichen = leer

    def test_partial_api_update_keeps_stored_fields(self):
        ch = self.save(email={"user": USER, "security": "starttls", "host": "mail.lan"}, secret=PASSWORD)
        saved = notify.save_channel({"id": ch["id"], "email": {"digest": True}})
        self.assertTrue(saved["email"]["digest"])
        stored = self.stored(ch["id"])
        opts = notify.email_options(stored)
        self.assertEqual((opts["from"], opts["to"], opts["user"], opts["digest"]), (SENDER, [RCPT], USER, True))
        self.assertEqual(notify.email_target(stored["url"]), ("starttls", "mail.lan", 587))
        self.assertEqual(stored["secret"], PASSWORD)
        notify.save_channel({"id": ch["id"], "email": {"to": "zweiter@example.org"}})
        self.assertEqual(notify.email_options(self.stored(ch["id"]))["to"], ["zweiter@example.org"])

    def test_password_kept_only_for_same_target(self):
        ch = self.save(email={"user": USER, "security": "starttls", "host": "mail.lan"}, secret=PASSWORD)
        update = {"id": ch["id"], "email": dict(ch["email"])}
        notify.save_channel(dict(update, name="Neu"))
        self.assertEqual(self.stored(ch["id"])["secret"], PASSWORD)
        for change in ({"host": "anderer.lan"}, {"port": 2525}, {"security": "tls"}):
            with self.assertRaisesRegex(notify.NotifyError, "neu eingeben", msg=change):
                notify.save_channel(dict(update, email=dict(ch["email"], **change)))
        self.assertEqual(self.stored(ch["id"])["secret"], PASSWORD)

    def test_ca_file_name(self):
        notify.validate(self.email_data(email={"security": "tls", "ca_file": "mail-ca.pem"}))
        for bad in ("../ca.pem", "/etc/ssl/ca.pem", "a/b.pem"):
            with self.assertRaises(notify.NotifyError, msg=bad):
                notify.validate(self.email_data(email={"security": "tls", "ca_file": bad}))
        with self.assertRaisesRegex(notify.NotifyError, "CA-Datei"):
            notify.validate(self.email_data(email={"security": "plain", "ca_file": "ca.pem"}))

    def test_digest_default_off(self):
        ch = self.save()
        self.assertFalse(ch["email"]["digest"])
        on = self.save(email={"digest": True})
        self.assertTrue(on["email"]["digest"])

    def test_restore_form_url_and_topic(self):
        """Aus einer Sicherung kommen Adresse und topic wie gespeichert – ohne Objekt „email“."""
        ch = self.save()
        row = self.stored(ch["id"])
        clean = notify.validate({"name": "x", "type": "email", "url": row["url"], "topic": row["topic"]})
        self.assertEqual((clean["url"], clean["topic"]), (row["url"], row["topic"]))
        with self.assertRaises(notify.NotifyError):
            notify.validate({"name": "x", "type": "email", "url": "https://mail.lan", "topic": row["topic"]})


# --------------------------------------------------------------------------- Mail bauen
class BuildTest(EmailBase):
    def channel(self, **over):
        ch = self.save(**over)
        return self.stored(ch["id"])

    def test_header_injection_neutralised(self):
        ch = self.channel()
        evil = "GPS weg\r\nBcc: opfer@example.org\nX-Boese: 1 Y: 2"
        msg = notify.build_email(ch, {"title": evil, "text": "Text\r\nZweite", "level": "crit", "kind": "gps"})
        self.assertNotIn("\n", msg["Subject"])
        self.assertNotIn("\r", msg["Subject"])
        self.assertIsNone(msg["Bcc"])
        self.assertIsNone(msg["X-Boese"])
        raw = msg.as_bytes()
        self.assertNotIn(b"\nBcc:", raw)
        self.assertNotIn(b"\nX-Boese", raw)
        self.assertEqual(msg["To"], RCPT)
        self.assertTrue(msg["Subject"].startswith("[ntp-gui] Kritisch: GPS weg Bcc:"))

    def test_plain_text_utf8_without_own_hostname(self):
        ch = self.channel()
        msg = notify.build_email(ch, {"title": "Zertifikat läuft ab", "text": "Grüße", "level": "warn"})
        self.assertEqual(msg.get_content_type(), "text/plain")
        self.assertEqual(msg.get_content_charset(), "utf-8")
        self.assertIn("Grüße", msg.get_content())
        self.assertIn("@ntp-gui.invalid>", msg["Message-ID"])
        self.assertTrue(msg["Date"].endswith("GMT") or msg["Date"].endswith("+0000"))
        self.assertNotIn(socket.gethostname(), msg.as_string())
        self.assertEqual(msg["Auto-Submitted"], "auto-generated")
        resolved = notify.build_email(ch, {"title": "GPS wieder da", "resolved": True, "level": "info"})
        self.assertTrue(resolved["Subject"].startswith("[ntp-gui] Behoben:"))


# --------------------------------------------------------------------------- Versand
class DeliveryTest(EmailBase):
    def test_mail_arrives(self):
        with TestSMTP() as server:
            ch = self.save(server)
            result = notify.send_test(ch["id"])
            self.assertTrue(result["ok"], result)
            self.assertTrue(server.wait(1))
        mail = server.messages[0]
        self.assertEqual((mail["from"], mail["to"]), (SENDER, [RCPT]))
        msg = parse(mail["data"])
        self.assertEqual(msg["Subject"], "[ntp-gui] Test: Testnachricht von ntp-gui")
        self.assertIn("kommt dieser Kanal an", msg.get_content())
        self.assertEqual(server.helo, [notify.EMAIL_HELO])
        self.assertEqual(notify.metrics_summary()["email"]["ok"], 1)

    def test_endless_reply_is_cut_off(self):
        # Unverschlüsselt und vor STARTTLS; viele kurze Zeilen und wenige lange (Grenze in Bytes).
        for security in ("plain", "starttls"):
            for line in (b"250-x\r\n" * 1000, b"250-" + b"x" * 8000 + b"\r\n"):
                with self.subTest(security=security, length=len(line)), TestSMTP(endless_ehlo=line) as server:
                    ch = self.stored(self.save(server, email={"security": security})["id"])
                    with self.assertRaisesRegex(notify.DeliveryError, "Verbindung getrennt"):
                        notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})
                    self.assertLess(server.sent_endless, 20_000_000)
                    self.assertEqual(server.messages, [])

    def test_reply_limit_counts_each_reply(self):
        client = notify._SMTPClient(mock.Mock())
        for line, count in ((b"250-x\r\n", notify.EMAIL_MAX_REPLY_LINES - 1), (b"250-" + b"x" * 8000 + b"\r\n", 7)):
            reply = line * count + b"250 ok\r\n"
            client.file, client.sock = None, mock.Mock(**{"makefile.return_value": io.BytesIO(reply * 3)})
            for _ in range(3):
                self.assertEqual(client.getreply()[0], 250)
            client.file, client.sock = None, mock.Mock(**{"makefile.return_value": io.BytesIO(line * 2 + reply)})
            with self.assertRaises(smtplib.SMTPServerDisconnected):
                client.getreply()
            self.assertIsNone(client.sock)

    def test_problem_and_resolved_pair(self):
        with TestSMTP() as server:
            self.save(server, min_level="warn")
            notify.NOTIFIER._sync_channels()
            notify.NOTIFIER._load_position()
            events.emit("gps", "crit", "GPS-Fix verloren")
            events.emit("gps", "info", "GPS-Fix wieder da")
            notify.NOTIFIER.process()
            self.assertTrue(server.wait(2))
        subjects = [parse(m["data"])["Subject"] for m in server.messages]
        self.assertEqual(subjects[0], "[ntp-gui] Kritisch: GPS-Fix verloren")
        self.assertTrue(subjects[1].startswith("[ntp-gui] Behoben: GPS-Fix wieder da – Dauer"), subjects[1])

    def test_rate_limit(self):
        with TestSMTP() as server:
            ch = self.save(server, rate_per_hour=2)
            notify.NOTIFIER._sync_channels()
            notify.NOTIFIER._load_position()
            for i in range(4):
                events.emit("service", "warn", f"Dienst {i} gestoppt", {"service": f"d{i}"})
            notify.NOTIFIER.process()
            self.assertTrue(server.wait(2))
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and (self.stored(ch["id"])["dropped"] < 2 or not any(
                    "gedrosselt" in e["title"] for e in events.query(kinds=["notify"]))):
                time.sleep(0.02)
        self.assertEqual(len(server.messages), 2)
        self.assertEqual(self.stored(ch["id"])["dropped"], 2)

    def test_login_and_password_never_leaks(self):
        with TestSMTP(auth=(USER, PASSWORD)) as server:
            ch = self.save(server, email={"user": USER}, secret=PASSWORD)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertTrue(notify.send_test(ch["id"])["ok"])
                notify.save_channel({"id": ch["id"], "secret": "falsch-" + "y" * 8,
                                     "email": dict(ch["email"], user=USER)})
                with mock.patch.object(notify, "_test_allowed"):
                    result = notify.send_test(ch["id"])
            self.assertEqual(server.auth_ok, [USER])
        self.assertFalse(result["ok"])
        self.assertIn("Anmeldung abgelehnt", result["error"])
        texts = [out.getvalue(), err.getvalue(), json.dumps(result), json.dumps(notify.api_config()),
                 json.dumps(notify.api_status()), json.dumps(notify.list_channels()),
                 json.dumps(events.query(limit=500)), json.dumps(self.stored(ch["id"])["last_error"])]
        for text in texts:
            self.assertNotIn(PASSWORD, text)
        self.assertTrue(notify.api_config()["channels"][0]["secret_set"])

    def test_password_not_in_settings_api_or_diagnostics(self):
        ch = self.save(email={"user": USER, "host": "mail.lan", "security": "starttls"}, secret=PASSWORD)
        for masked in (False, True):
            self.assertNotIn(PASSWORD, json.dumps(settings.public_schema(masked=masked)))
            self.assertNotIn(PASSWORD, json.dumps(settings.export_values(masked=masked)))
        collected = diagnostics._collect_settings({}, {})
        self.assertNotIn(PASSWORD, json.dumps(collected))
        self.assertEqual(diagnostics._channel_ids(), [ch["id"]])

    def test_password_not_in_backup(self):
        ch = self.save(email={"user": USER, "host": "mail.lan", "security": "starttls"}, secret=PASSWORD)
        path = self.tmp / "sicherung.tar.gz"
        backup.create(str(path), "1.16.1-test")
        blob = b""
        with tarfile.open(path, mode="r:gz") as tar:
            for member in tar:
                blob += tar.extractfile(member).read()
        self.assertFalse(PASSWORD.encode() in blob)
        self.assertTrue(b"smtp://mail.lan:587" in blob)
        # Wiederherstellen: Kanal kommt ausgeschaltet, das Passwort ist neu einzugeben.
        row = (ch["id"], "Mail", "email", 1, "smtp://mail.lan:587", 0, self.stored(ch["id"])["topic"], 0, 1,
               "warn", "[]", 0, 30, 1, time.time(), time.time())
        rows, items = backup._channels_plan([row], {})
        self.assertEqual(items[0]["reenter"], "Passwort")
        self.assertEqual(rows[0][6], "")
        self.assertEqual(rows[0][3], 0)

    def test_plain_refused_when_name_resolves_public(self):
        ch = self.stored(self.save(email={"host": "mail.lan", "security": "plain"})["id"])
        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.4.4", 25))]
        with mock.patch.object(notify.socket, "getaddrinfo", return_value=fake), \
                mock.patch.object(notify.socket, "socket") as sock:
            with self.assertRaisesRegex(notify.DeliveryError, "eigenen Netz"):
                notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})
        sock.assert_not_called()

    def test_netguard_after_resolution(self):
        ch = self.stored(self.save(email={"host": "mail.lan", "security": "starttls"})["id"])
        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 587))]
        with mock.patch.object(notify.socket, "getaddrinfo", return_value=fake), \
                mock.patch.object(notify.socket, "socket") as sock:
            with self.assertRaisesRegex(notify.DeliveryError, "nicht erreichbar"):
                notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})
        sock.assert_not_called()

    def test_timeout_does_not_hang(self):
        with TestSMTP(stall=True) as server, mock.patch.object(notify, "TIMEOUT", 1.0):
            ch = self.stored(self.save(server)["id"])
            start = time.monotonic()
            with self.assertRaisesRegex(notify.DeliveryError, "Zeitüberschreitung"):
                notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})
            self.assertLess(time.monotonic() - start, 5.0)

    def test_timeout_is_named_even_if_the_timer_is_late(self):
        """Unter Last läuft das Zeitlimit des Sockets vor dem Timer ab – gemeldet wird trotzdem die Frist."""
        class LateTimer(threading.Timer):
            def run(self):
                self.finished.wait(30)

        with TestSMTP(stall=True) as server, mock.patch.object(notify, "TIMEOUT", 0.3), \
                mock.patch.object(notify.threading, "Timer", LateTimer):
            ch = self.stored(self.save(server)["id"])
            with self.assertRaisesRegex(notify.DeliveryError, "Zeitüberschreitung"):
                notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})

    def test_recipient_refused(self):
        with TestSMTP(reject_rcpt=(RCPT,)) as server:
            ch = self.stored(self.save(server)["id"])
            with self.assertRaisesRegex(notify.DeliveryError, "Empfänger abgelehnt"):
                notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})

    def test_some_recipients_refused_is_reported_without_addresses(self):
        other = "zweiter@example.org"
        with TestSMTP(reject_rcpt=(RCPT,)) as server:
            ch = self.stored(self.save(server, email={"to": [RCPT, other]})["id"])
            with self.assertRaises(notify.PartialDelivery) as ctx:
                notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})
            self.assertEqual(len(server.messages), 1)
            self.assertEqual(server.messages[0]["to"], [other])
        text = str(ctx.exception)
        self.assertIn("1 von 2 Empfängern abgelehnt", text)
        self.assertNotIn("@", text)
        self.assertNotIn("unbekannt", text)       # kein Antworttext des Servers

    def test_partial_delivery_is_not_retried(self):
        calls = []

        class FakeNotifier:
            def deliver(self, channel, clean):
                calls.append(clean)
                raise notify.PartialDelivery("1 von 2 Empfängern abgelehnt – Adressen prüfen")

        ch = self.stored(self.save()["id"])
        with mock.patch.object(notify, "RETRY_DELAYS", (0.01, 0.01, 0.01)):
            sender = notify._Sender(FakeNotifier(), dict(ch))
            sender.put({"title": "x", "text": "y", "level": "warn", "kind": "gps", "time": time.time()})
            end = time.monotonic() + 5
            while time.monotonic() < end and not self.stored(ch["id"]).get("last_error"):
                time.sleep(0.02)
            time.sleep(0.2)
            sender.stop()
            sender.thread.join(2)
        self.assertEqual(len(calls), 1)
        stored = self.stored(ch["id"])
        self.assertIn("Empfängern abgelehnt", stored["last_error"])
        self.assertEqual(stored["dropped"], 0)

    def test_hanging_quit_after_accepted_mail_counts_as_delivered(self):
        with TestSMTP(hang_quit=True) as server, mock.patch.object(notify, "TIMEOUT", 1.0):
            ch = self.stored(self.save(server)["id"])
            start = time.monotonic()
            notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})  # kein DeliveryError
            self.assertLess(time.monotonic() - start, 5.0)
            self.assertEqual(len(server.messages), 1)

    def test_login_over_plain_works_only_in_own_network_and_is_documented(self):
        ok = notify.validate(self.email_data(email={"user": USER, "host": "mail.lan"}, secret=PASSWORD))
        self.assertTrue(ok["url"].startswith("smtp+plain://"))
        root = Path(__file__).resolve().parents[1]
        for lang, word in (("de", "Klartext"), ("en", "plain text")):
            hints = json.loads((root / "app/static/i18n" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertIn(word, hints["pages"]["notify_email"]["plain_hint"])
        self.assertIn("Klartext", (root / "docs/integrationen/e-mail.md").read_text(encoding="utf-8"))

    def test_date_header_utc_and_doc_names_local_times_in_text(self):
        # Date-Kopf in UTC; Doku, Hilfe und Handbuch sagen auch, dass die Uhrzeiten im Text Ortszeit sind –
        # keine Zusicherung, die Zeitzone bliebe verborgen.
        msg = notify.build_email(self.stored(self.save()["id"]),
                                 {"title": "x", "text": "y", "level": "warn", "time": 1783000000})
        self.assertRegex(str(msg["Date"]), r"(GMT|[+-]0000)$")
        root = Path(__file__).resolve().parents[1]
        for rel in ("docs/integrationen/e-mail.md", "docs/handbuch/benachrichtigungen.md", "app/static/js/help-notify.js"):
            text = (root / rel).read_text(encoding="utf-8").replace("\n", " ").replace('"\n      + "', "")
            with self.subTest(rel=rel):
                self.assertNotIn("das Datum steht in UTC", text)
                self.assertIn("Ortszeit des Servers", text)

    def test_starttls_required_when_chosen(self):
        with TestSMTP(starttls=False) as server:
            ch = self.stored(self.save(server, email={"security": "starttls"})["id"])
            with self.assertRaisesRegex(notify.DeliveryError, "kein STARTTLS"):
                notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})
        self.assertEqual(server.messages, [])


class TlsTest(EmailBase):
    @classmethod
    def setUpClass(cls):
        cls.certs = Path(tempfile.mkdtemp(prefix="ntpgui-mailca-"))
        cls.server_ctx = make_test_ca(cls.certs)
        if cls.server_ctx is None:
            shutil.rmtree(cls.certs, ignore_errors=True)
            raise unittest.SkipTest("openssl fehlt – TLS-Tests übersprungen")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.certs, ignore_errors=True)

    def test_starttls_needs_own_ca(self):
        with TestSMTP(tls=self.server_ctx) as server:
            ch = self.stored(self.save(server, email={"security": "starttls"})["id"])
            with self.assertRaisesRegex(notify.DeliveryError, "TLS-Fehler"):
                notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})
            self.assertEqual(server.messages, [])
            self.assertNotIn("MAIL", " ".join(server.commands))
            shutil.copy(self.certs / "ca.pem", self.tmp / "mail-ca.pem")
            ch = self.stored(self.save(server, email={"security": "starttls", "ca_file": "mail-ca.pem"})["id"])
            notify.deliver(ch, {"title": "über STARTTLS", "text": "y", "level": "warn"})
            self.assertTrue(server.wait(1))
        self.assertTrue(server.messages[0]["tls"])
        self.assertEqual(parse(server.messages[0]["data"])["Subject"], "[ntp-gui] Warnung: über STARTTLS")

    def test_smtps_with_own_ca_and_login(self):
        shutil.copy(self.certs / "ca.pem", self.tmp / "mail-ca.pem")
        with TestSMTP(tls=self.server_ctx, implicit_tls=True, auth=(USER, PASSWORD)) as server:
            ch = self.stored(self.save(server, email={"security": "tls", "ca_file": "mail-ca.pem", "user": USER},
                                       secret=PASSWORD)["id"])
            notify.deliver(ch, {"title": "über SMTPS", "text": "y", "level": "crit"})
            self.assertTrue(server.wait(1))
        self.assertEqual(server.auth_ok, [USER])
        self.assertTrue(server.messages[0]["tls"])

    def test_missing_ca_file(self):
        with TestSMTP(tls=self.server_ctx, implicit_tls=True) as server:
            ch = self.stored(self.save(server, email={"security": "tls", "ca_file": "fehlt.pem"})["id"])
            with self.assertRaisesRegex(notify.DeliveryError, "CA-Datei"):
                notify.deliver(ch, {"title": "x", "text": "y", "level": "warn"})
        self.assertEqual(server.connections, 0)


# --------------------------------------------------------------------------- Tageszusammenfassung
class DigestTest(EmailBase):
    def test_window(self):
        noon = time.mktime((2026, 3, 29, 12, 0, 0, 0, 0, -1))
        day, start, end = notify.digest_window(noon)
        self.assertEqual(day, "2026-03-28")
        self.assertEqual(time.localtime(start)[:4], (2026, 3, 28, 0))
        self.assertEqual(time.localtime(end)[:4], (2026, 3, 29, 0))
        early = time.mktime((2026, 3, 29, notify.DIGEST_HOUR - 1, 30, 0, 0, 0, -1))
        self.assertIsNone(notify.digest_window(early))

    def test_digest_once_per_day_with_yesterdays_events(self):
        with TestSMTP() as server:
            ch = self.save(server, email={"digest": True}, min_level="info")
            notify.NOTIFIER._sync_channels()
            now = time.time()
            window = notify.digest_window(now) or notify.digest_window(now + 12 * 3600)
            later = now if notify.digest_window(now) else now + 12 * 3600
            _day, start, _end = window
            notify.NOTIFIER.digests(later, force=True)               # erstes Mal: nur merken, nichts senden
            self.assertEqual(notify.meta_get(notify.DIGEST_PREFIX + ch["id"]), window[0])
            notify.meta_set(notify.DIGEST_PREFIX + ch["id"], "2000-01-01")
            with store.transaction() as conn:
                events._ensure()
                for i, (level, title) in enumerate((("crit", "GPS-Fix verloren"), ("info", "GPS-Fix wieder da"),
                                                    ("warn", "Quelle bei 51.50, 7.47 weg"))):
                    conn.execute("INSERT INTO events(t, kind, level, title, data, source) VALUES(?, ?, ?, ?, ?, ?)",
                                 (start + 3600 * (i + 1), "gps", level, title, None, "web"))
                conn.execute("INSERT INTO events(t, kind, level, title, data, source) VALUES(?, ?, ?, ?, ?, ?)",
                             (start - 60, "gps", "crit", "Vorvortag", None, "web"))
            self.assertEqual(notify.NOTIFIER.digests(later, force=True), 1)
            self.assertEqual(notify.NOTIFIER.digests(later, force=True), 0)  # einmal je Tag
            self.assertTrue(server.wait(1))
        msg = parse(server.messages[0]["data"])
        self.assertTrue(msg["Subject"].startswith("[ntp-gui] Tageszusammenfassung für "))
        body = msg.get_content()
        self.assertIn("3 Ereignisse · 1 kritisch · 1 Warnungen · 1 Info", body)
        self.assertIn("GPS-Fix verloren", body)
        self.assertNotIn("Vorvortag", body)
        self.assertNotIn("51.50, 7.47", body)

    def test_digest_counts_whole_day_and_lists_first_lines(self):
        ch = self.save(email={"digest": True}, min_level="info")
        channel = self.stored(ch["id"])
        noon = time.mktime((2026, 3, 29, 12, 0, 0, 0, 0, -1))
        day, start, end = notify.digest_window(noon)
        with store.transaction() as conn:
            events._ensure()
            for i in range(700):
                conn.execute("INSERT INTO events(t, kind, level, title, data, source) VALUES(?, ?, ?, ?, ?, ?)",
                             (start + 60 + i * 100, "gps", "warn" if i % 7 == 0 else "info", f"E{i}", None, "web"))
            for i in range(600):  # eigene Meldungen zählen nicht und verdrängen nichts
                conn.execute("INSERT INTO events(t, kind, level, title, data, source) VALUES(?, ?, ?, ?, ?, ?)",
                             (start + 30 + i * 100, "notify", "warn", f"N{i}", None, "web"))
        digest = notify.build_digest(channel, day, start, end)["digest"]
        self.assertEqual(digest["total"], 700)
        self.assertEqual(digest["counts"], {"info": 600, "warn": 100, "crit": 0})
        titles = [item["title"] for item in digest["items"]]
        self.assertEqual(titles, [f"E{i}" for i in range(notify.DIGEST_MAX_ITEMS)])
        self.assertEqual(digest["more"], 700 - notify.DIGEST_MAX_ITEMS)
        self.assertIn("700 Ereignisse · 0 kritisch · 100 Warnungen · 600 Info", notify._digest_text(digest))

    def test_digest_leaves_out_local_events(self):
        ch = self.save(email={"digest": True}, min_level="info")
        day, start, end = notify.digest_window(time.mktime((2026, 3, 29, 12, 0, 0, 0, 0, -1)))
        rows = [("stummes Gerät", "warn", {"notify": False}), ("GNSS-Hinweis", "info", {"notify": False}),
                ("über der Stundengrenze", "warn", {"notify": False, "over_limit": True}),
                ("Quelle gewechselt", "info", None)]
        with store.transaction() as conn:
            events._ensure()
            for i, (title, level, data) in enumerate(rows):
                conn.execute("INSERT INTO events(t, kind, level, title, data, source) VALUES(?, ?, ?, ?, ?, ?)",
                             (start + 60 + i, "clients", level, title, json.dumps(data) if data else None, "web"))
        digest = notify.build_digest(self.stored(ch["id"]), day, start, end)["digest"]
        self.assertEqual([item["title"] for item in digest["items"]], ["über der Stundengrenze", "Quelle gewechselt"])
        self.assertEqual((digest["total"], digest["more"]), (2, 0))
        self.assertEqual(digest["counts"], {"info": 1, "warn": 1, "crit": 0})

    def test_digest_recovers_after_clock_was_ahead(self):
        with TestSMTP() as server:
            ch = self.save(server, email={"digest": True}, min_level="info")
            notify.NOTIFIER._sync_channels()
            key = notify.DIGEST_PREFIX + ch["id"]
            future = time.mktime((2045, 6, 1, 12, 0, 0, 0, 0, -1))
            self.assertEqual(notify.NOTIFIER.digests(future, force=True), 0)
            self.assertEqual(notify.meta_get(key), "2045-05-31")
            day0 = time.mktime((2026, 12, 7, 12, 0, 0, 0, 0, -1))
            self.assertEqual(notify.NOTIFIER.digests(day0, force=True), 0)  # Zukunftstag verworfen, nur merken
            self.assertEqual(notify.meta_get(key), notify.digest_window(day0)[0])
            sent = [notify.NOTIFIER.digests(day0 + d * 86400, force=True) for d in (1, 2)]
            self.assertEqual(sent, [1, 1])
            self.assertTrue(server.wait(2))

    def test_no_digest_when_off_or_other_type(self):
        with TestSMTP() as server:
            ch = self.save(server)
            notify.NOTIFIER._sync_channels()
            noon = time.mktime((2026, 3, 29, 12, 0, 0, 0, 0, -1))
            notify.meta_set(notify.DIGEST_PREFIX + ch["id"], "2000-01-01")
            self.assertEqual(notify.NOTIFIER.digests(noon, force=True), 0)

    def test_delete_forgets_digest_state(self):
        ch = self.save(email={"digest": True})
        notify.meta_set(notify.DIGEST_PREFIX + ch["id"], "2026-01-01")
        notify.delete_channel(ch["id"])
        self.assertIsNone(notify.meta_get(notify.DIGEST_PREFIX + ch["id"]))


class ApiTest(EmailBase):
    def test_config_lists_email(self):
        cfg = notify.api_config()
        self.assertIn({"value": "email", "label": "E-Mail"}, cfg["types"])
        self.assertEqual([s["port"] for s in cfg["email"]["security"]], [465, 587, 25])
        self.assertEqual(cfg["email"]["max_recipients"], 5)

    def test_status_without_addresses(self):
        self.save(email={"host": "mail.lan", "security": "starttls"})
        text = json.dumps(notify.api_status())
        self.assertNotIn(RCPT, text)
        self.assertNotIn("mail.lan", text)


if __name__ == "__main__":
    unittest.main()
