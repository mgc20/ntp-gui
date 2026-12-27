"""Ablauf- und Fehlerwächter (1.13): NTS-Zertifikat, nächtliche Sicherung, Zertifikatskette.

- NtsCertWatch: Stufen 30/14/7/1 Tag und abgelaufen je genau ein Ereignis, Erinnerung höchstens
  wöchentlich, nach einem Neustart keine zweite Meldung (Blick ins Ereignisprotokoll), neues
  Zertifikat ergibt „behoben“, ohne plausible Uhr keine Meldung. Planmäßige ACME-Erneuerung bei
  bekannter Laufzeit (notBefore) ohne Warnung.
- Nächtliche Sicherung: Fehlschlag (Datenträger voll) ergibt backup/warn ohne Pfad, Übersichtshinweis
  und Benachrichtigung; die nächste gelungene Sicherung „behoben“. Hinweis bei Sicherung älter als 48 h.
- Zertifikatskette: Datei nur mit dem Blatt einer öffentlichen CA ergibt „Zwischenzertifikat fehlt“, mit
  Kette oder bei einer eigenen CA, die direkt signiert, nicht.
- Kette Ereignis → notify.ChannelRouter: jede Stufe und Erinnerung geht hinaus (data.remind), „behoben“ einmal.
"""

import errno
import os
import sqlite3
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import backup  # noqa: E402
import certwatch  # noqa: E402
import chrony  # noqa: E402
import events  # noqa: E402
import insights  # noqa: E402
import notify  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

DAY = 86400.0
NOT_AFTER = 1_900_000_000.0


class FakeLog:
    """Ereignisprotokoll im Speicher: emit wie events.emit, recent wie events.query (neueste zuerst)."""

    def __init__(self, clock):
        self.clock = clock
        self.rows = []

    def emit(self, kind, level, title, data=None):
        self.rows.append({"t": self.clock(), "kind": kind, "level": level, "title": title, "data": data or {}})

    def recent(self, since):
        return [r for r in reversed(self.rows) if r["t"] >= since]


class CertWatchTest(unittest.TestCase):
    def setUp(self):
        self.now = NOT_AFTER - 60 * DAY
        self.log = FakeLog(lambda: self.now)
        self.plausible = True
        self.watch = self.new_watch()

    def new_watch(self):
        return certwatch.NtsCertWatch(self.log.emit, self.log.recent, plausible=lambda: self.plausible)

    def nts(self, not_after=NOT_AFTER, not_before=None):
        return {"enabled": True, "not_after": not_after, "not_before": not_before}

    def at(self, days_left, watch=None, **kw):
        self.now = kw.get("not_after", NOT_AFTER) - days_left * DAY
        return (watch or self.watch).check(self.nts(**kw), now=self.now)

    def test_each_stage_exactly_once(self):
        self.assertIsNone(self.at(31))
        expected = [(29.5, "30", "warn"), (13.5, "14", "warn"), (6.5, "7", "warn"), (0.5, "1", "warn"),
                    (-0.5, "expired", "crit")]
        for days, stage, level in expected:
            self.assertEqual(self.at(days), stage)
            # dieselbe Stufe kurz danach: kein zweites Ereignis
            self.assertIsNone(self.at(days - 0.1))
        self.assertEqual([(r["data"]["stage"], r["level"]) for r in self.log.rows],
                         [(s, lvl) for _d, s, lvl in expected])
        self.assertTrue(all(r["kind"] == "cert" and r["data"]["subject"] == "nts" for r in self.log.rows))
        self.assertEqual(self.log.rows[0]["title"], "NTS-Zertifikat läuft in 30 Tagen ab")
        self.assertEqual(self.log.rows[3]["title"], "NTS-Zertifikat läuft in weniger als einem Tag ab")
        self.assertEqual(self.log.rows[4]["title"], "NTS-Zertifikat abgelaufen")

    def test_own_certificate_error_once_then_weekly(self):
        """Eigene Stelle: ein Dauerfehler meldet sich einmal, wöchentlich wieder und einmal beim Ende."""
        def own(state, reason=None, hours=1.0):
            self.now += hours * 3600
            self.watch.check({"enabled": True, "not_after": None, "source": "own", "own_state": state, "own_reason": reason},
                             now=self.now)
        own("ok")
        own("waiting_clock", "no_source")
        self.assertEqual(self.log.rows, [])
        for _ in range(100):
            own("error", "stale")
        self.assertEqual([(r["kind"], r["level"], r["data"]["reason"]) for r in self.log.rows], [("cert", "warn", "stale")])
        self.watch = self.new_watch()          # Neustart des Dashboards wiederholt nichts
        own("error", "stale")
        self.assertEqual(len(self.log.rows), 1)
        own("error", "stale", hours=7 * 24)
        self.assertEqual(len(self.log.rows), 2)
        own("ok")
        own("ok")
        self.assertEqual(len(self.log.rows), 3)
        self.assertEqual((self.log.rows[2]["level"], self.log.rows[2]["data"]["resolves"]), ("info", True))

    def test_own_error_without_plausible_clock_waits(self):
        self.plausible = False
        self.watch.check({"enabled": True, "not_after": None, "source": "own", "own_state": "error", "own_reason": "stale"},
                         now=self.now)
        self.assertEqual(self.log.rows, [])

    def test_stage_boundaries(self):
        self.assertEqual(certwatch.stage(30.0), "30")
        self.assertIsNone(certwatch.stage(30.01))
        self.assertEqual(certwatch.stage(14.0), "14")
        self.assertEqual(certwatch.stage(1.0), "1")
        self.assertEqual(certwatch.stage(0.0), "1")
        self.assertEqual(certwatch.stage(-0.01), "expired")
        self.assertIsNone(certwatch.stage(None))

    def test_reminder_at_most_weekly(self):
        self.assertEqual(self.at(29.5), "30")
        self.assertIsNone(self.at(23.0))          # 6,5 Tage später: noch keine Erinnerung
        self.assertEqual(self.at(22.0), "30")     # 7,5 Tage später: Erinnerung
        self.assertEqual(len(self.log.rows), 2)
        self.assertEqual(self.at(-1.0), "expired")
        self.assertIsNone(self.at(-7.5))
        self.assertEqual(self.at(-8.5), "expired")

    def test_restart_does_not_repeat(self):
        self.assertEqual(self.at(6.5), "7")
        restarted = self.new_watch()
        self.assertIsNone(self.at(6.4, watch=restarted))
        self.assertEqual(len(self.log.rows), 1)
        # die nächste Stufe kommt nach dem Neustart wie gewohnt
        self.assertEqual(self.at(0.9, watch=restarted), "1")

    def test_restart_with_real_event_log(self):
        tmp = tempfile.mkdtemp()
        saved = settings.DATA_DIR
        settings.DATA_DIR = tmp
        try:
            def recent(since):
                return events.query(since=since, kinds=["cert"], limit=200)
            with mock.patch.object(events.time, "time", side_effect=lambda: self.now):
                first = certwatch.NtsCertWatch(events.emit, recent, plausible=lambda: True)
                self.assertEqual(self.at(13.0, watch=first), "14")
                second = certwatch.NtsCertWatch(events.emit, recent, plausible=lambda: True)
                self.assertIsNone(self.at(12.9, watch=second))
                rows = events.query(kinds=["cert"])
                self.assertEqual(len(rows), 1)
                # neues Zertifikat während der Container aus war: der dritte Start meldet „behoben“
                third = certwatch.NtsCertWatch(events.emit, recent, plausible=lambda: True)
                self.assertEqual(self.at(80.0, watch=third, not_after=NOT_AFTER + 90 * DAY), "resolved")
                rows = events.query(kinds=["cert"])
                self.assertEqual([r["level"] for r in rows], ["info", "warn"])
                self.assertTrue(notify.resolves(rows[0]))
        finally:
            store.close_all()
            settings.DATA_DIR = saved
            shutil.rmtree(tmp, ignore_errors=True)

    def test_new_certificate_resolves(self):
        self.assertEqual(self.at(6.5), "7")
        renewed = NOT_AFTER + 90 * DAY
        self.assertEqual(self.at(80.0, not_after=renewed), "resolved")
        last = self.log.rows[-1]
        self.assertEqual((last["kind"], last["level"]), ("cert", "info"))
        self.assertIn("behoben", last["title"])
        self.assertIs(last["data"]["resolves"], True)
        self.assertTrue(notify.resolves(last))
        self.assertIn("cert", notify.RESOLVING_KINDS)
        # danach still – und ohne offene Warnung kein zweites „behoben“
        self.assertIsNone(self.at(79.0, not_after=renewed))
        self.assertIsNone(self.at(50.0, not_after=renewed + DAY))
        self.assertEqual(len(self.log.rows), 2)

    def test_new_certificate_without_open_warning_is_silent(self):
        self.assertIsNone(self.at(60))
        self.assertIsNone(self.at(80, not_after=NOT_AFTER + 30 * DAY))
        self.assertEqual(self.log.rows, [])

    def test_clock_not_plausible(self):
        self.plausible = False
        for days in (29.5, 6.5, -3.0):
            self.assertIsNone(self.at(days))
        self.assertEqual(self.log.rows, [])
        self.plausible = True
        self.assertEqual(self.at(-3.0), "expired")

    def test_default_needs_clock_state_true(self):
        """Ohne eingespeiste Prüfung zählt nur ein ausdrückliches „plausibel“ von chrony; unbekannt = abwarten."""
        watch = certwatch.NtsCertWatch(self.log.emit, self.log.recent)
        for state in (False, None):
            with mock.patch.object(events, "clock_state", return_value=state) as clock:
                self.assertIsNone(self.at(5.0, watch=watch))
            clock.assert_called()
        self.assertEqual(self.log.rows, [])
        with mock.patch.object(events, "clock_state", return_value=True):
            self.assertEqual(self.at(5.0, watch=watch), "7")

    def test_wrong_clock_expired_is_closed_after_correction(self):
        """Uhr 400 Tage vorgestellt: „abgelaufen“ – nach der Korrektur ohne neues Zertifikat „behoben“."""
        self.assertEqual(self.at(-400.0), "expired")
        wrong = self.now
        self.assertEqual(self.at(60.0), "resolved")
        self.assertEqual([(r["level"], r["data"].get("resolves")) for r in self.log.rows],
                         [("crit", None), ("info", True)])
        self.assertIn("Systemuhr korrigiert", self.log.rows[-1]["title"])
        # gemerkte Meldezeit aus der Zukunft gilt nicht: ein echtes Ablaufen wird wieder gemeldet
        self.assertGreater(wrong, self.now)
        self.assertEqual(self.at(-0.5), "expired")

    def test_wrong_clock_lower_stage_resolves_then_reports(self):
        self.assertEqual(self.at(-2.0), "expired")
        self.assertEqual(self.at(6.0), "7")
        self.assertEqual([r["level"] for r in self.log.rows], ["crit", "info", "warn"])
        self.assertEqual(self.watch.check(self.nts(), now=self.now + 3600), None)

    def test_disabled_or_unknown(self):
        self.assertIsNone(self.watch.check({"enabled": False, "not_after": NOT_AFTER}, now=NOT_AFTER))
        self.assertIsNone(self.watch.check({"enabled": True, "not_after": None}, now=NOT_AFTER))
        self.assertIsNone(self.watch.check(None, now=NOT_AFTER))
        self.assertEqual(self.log.rows, [])

    def test_broken_log_never_raises(self):
        watch = certwatch.NtsCertWatch(self.log.emit, lambda since: 1 / 0, plausible=lambda: True)
        self.assertEqual(self.at(6.5, watch=watch), "7")

    def test_acme_renewal_window_is_quiet(self):
        """90-Tage-Zertifikat: ACME erneuert bei 30 Tagen – erst einen Tag danach gilt die 30-Tage-Stufe."""
        start = NOT_AFTER - 90 * DAY
        self.assertIsNone(self.at(29.5, not_before=start))
        self.assertEqual(self.at(28.5, not_before=start), "30")
        self.assertEqual(certwatch.warn_days(start, NOT_AFTER), 21)

    def test_no_phantom_stage_above_renewal(self):
        """Stufen oberhalb des Erneuerungszeitpunkts entfallen: 47 Tage beginnen bei 14, 6 Tage bei 1."""
        def stages(life):
            start, seen = NOT_AFTER - life * DAY, []
            for hour in range(int(life * 24), -3, -1):
                value = certwatch.stage(hour / 24, start, NOT_AFTER)
                if value and value not in seen:
                    seen.append(value)
            return seen
        self.assertEqual(stages(90), ["30", "14", "7", "1", "expired"])
        self.assertEqual(stages(90 + 1 / 24), ["30", "14", "7", "1", "expired"])   # LE: 1 h zurückdatiert
        self.assertEqual(stages(47), ["14", "7", "1", "expired"])
        self.assertEqual(stages(45), ["14", "7", "1", "expired"])
        self.assertEqual(stages(6), ["1", "expired"])
        self.assertIsNone(certwatch.stage(14.7, NOT_AFTER - 47 * DAY, NOT_AFTER))
        self.assertEqual(certwatch.stage(29.0, NOT_AFTER - 90 * DAY, NOT_AFTER), "30")
        self.assertEqual(certwatch.stage(29.0), "30")   # ohne Laufzeit wie angegeben

    def test_every_stage_reaches_the_channel(self):
        """Kette Ereignis → ChannelRouter: jede Stufe und jede Erinnerung geht hinaus, „behoben“ einmal."""
        clock = {"t": 0.0}
        router = notify.ChannelRouter({"min_level": "warn", "kinds": [], "debounce_min": 15, "resolved": True},
                                      clock=lambda: clock["t"], wall=lambda: self.now)
        sent = []

        def emit(kind, level, title, data=None):
            self.log.emit(kind, level, title, data)
            event = dict(self.log.rows[-1], id=len(self.log.rows))
            sent.extend(m["title"] for m in router.offer(event))
        watch = certwatch.NtsCertWatch(emit, self.log.recent, plausible=lambda: True)
        for days in (30.0, 23.0, 14.0, 7.0, 1.0, -0.5, -7.5):
            clock["t"] += 7 * DAY
            self.at(days, watch=watch)
        self.assertEqual(sent, ["NTS-Zertifikat läuft in 30 Tagen ab", "NTS-Zertifikat läuft in 23 Tagen ab",
                                "NTS-Zertifikat läuft in 14 Tagen ab", "NTS-Zertifikat läuft in 7 Tagen ab",
                                "NTS-Zertifikat läuft in weniger als einem Tag ab", "NTS-Zertifikat abgelaufen",
                                "NTS-Zertifikat abgelaufen"])
        clock["t"] += DAY
        self.now += DAY
        watch.check(self.nts(not_after=self.now + 90 * DAY), now=self.now)
        self.assertEqual(len(sent), 8)
        self.assertTrue(sent[-1].startswith("NTS-Zertifikat erneuert – Ablaufwarnung behoben – Dauer"))
        # wieder ruhig: nichts mehr offen
        clock["t"] += DAY
        watch.check(self.nts(not_after=self.now + 90 * DAY), now=self.now + 3600)
        self.assertEqual(len(sent), 8)

    def test_short_lived_certificates(self):
        start = NOT_AFTER - 6 * DAY   # kurzlebig: ACME erneuert bei etwa 2 Tagen
        self.assertIsNone(self.at(5.0, not_before=start))
        self.assertIsNone(self.at(1.5, not_before=start))
        self.assertEqual(self.at(0.9, not_before=start), "1")
        self.assertEqual(certwatch.warn_days(start, NOT_AFTER), 1.0)
        self.assertEqual(certwatch.warn_days(NOT_AFTER - 45 * DAY, NOT_AFTER), 14.0)
        self.assertEqual(certwatch.warn_days(None, NOT_AFTER), 21)
        self.assertEqual(certwatch.warn_days(NOT_AFTER, NOT_AFTER), 21)


class CertInsightTest(unittest.TestCase):
    def keys(self, **extra):
        nts = {"enabled": True, "cert": "/certs/c.pem", "key": "/certs/k.pem", "cert_exists": True,
               "key_exists": True, "cert_readable": True, "key_readable": True, "days_left": 80.0,
               "name": "time.example.com", "name_matches_cert": True}
        nts.update(extra)
        return {i["key"]: i for i in insights.nts_server_insights(nts)}

    def test_warn_days_21(self):
        self.assertEqual(insights.NTS_CERT_WARN_DAYS, 21)
        self.assertIn("nts_cert_expiring", self.keys(days_left=20.0))
        self.assertNotIn("nts_cert_expiring", self.keys(days_left=22.0))
        self.assertIn("certbot", self.keys(days_left=20.0)["nts_cert_expiring"]["text"])
        # kurzlebiges Zertifikat: Schwelle aus dem Status
        self.assertNotIn("nts_cert_expiring", self.keys(days_left=5.0, warn_days=1.0))

    def test_chain_hint(self):
        hint = self.keys(cert_chain_missing=True).get("nts_cert_chain")
        self.assertIsNotNone(hint)
        self.assertEqual(hint["title"], "Zwischenzertifikat fehlt")
        self.assertIn("fullchain.pem", hint["text"])
        self.assertNotIn("nts_cert_chain", self.keys(cert_chain_missing=False))
        self.assertNotIn("nts_cert_chain", self.keys())


LEAF = """notAfter=Nov 11 13:40:28 2026 GMT
notBefore=Aug 13 13:40:29 2026 GMT
subject=CN = time.example.com
issuer=C = US, O = Let's Encrypt, CN = R11
"""
SELF = """notAfter=Nov 11 13:40:28 2027 GMT
subject=CN = ntp.lan
issuer=CN = ntp.lan
"""
PEM = "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"


class ChainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cert, self.key = self.tmp / "c.pem", self.tmp / "k.pem"
        self.key.write_text("k")
        chrony._CERT_CACHE.clear()
        self.addCleanup(chrony._CERT_CACHE.clear)

    def status(self, blocks, stdout):
        self.cert.write_text(PEM * blocks)
        chrony._CERT_CACHE.clear()
        cfg = {"nts_server_enable": True, "nts_server_cert": str(self.cert), "nts_server_key": str(self.key)}
        done = subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")
        with mock.patch.object(chrony, "OPENSSL", "/usr/bin/openssl"), \
                mock.patch.object(chrony.subprocess, "run", return_value=done) as run:
            result = chrony.nts_server_status(cfg, stats={})
        self.assertIn("-startdate", run.call_args[0][0])
        return result

    def test_leaf_only(self):
        result = self.status(1, LEAF)
        self.assertEqual(result["cert_pem_blocks"], 1)
        self.assertIs(result["cert_self_signed"], False)
        self.assertIs(result["cert_chain_missing"], True)
        self.assertEqual(result["not_before"], result["not_after"] - 90 * 86400 + 1)
        self.assertEqual(result["warn_days"], 21)
        hints = {i["key"] for i in insights.nts_server_insights(result)}
        self.assertIn("nts_cert_chain", hints)

    def test_with_chain(self):
        result = self.status(2, LEAF)
        self.assertEqual(result["cert_pem_blocks"], 2)
        self.assertIs(result["cert_chain_missing"], False)
        self.assertNotIn("nts_cert_chain", {i["key"] for i in insights.nts_server_insights(result)})

    def test_self_signed_needs_no_chain(self):
        result = self.status(1, SELF)
        self.assertIs(result["cert_self_signed"], True)
        self.assertIs(result["cert_chain_missing"], False)

    def test_self_signed_by_full_name_without_cn(self):
        info = chrony.parse_openssl_cert("subject=O = Heim\nissuer=O = Heim\n")
        self.assertIs(chrony.self_signed(info), True)
        info = chrony.parse_openssl_cert("subject=O = Heim\nissuer=O = Heim CA\n")
        self.assertIs(chrony.self_signed(info), False)
        self.assertIsNone(chrony.self_signed({}))

    def test_pem_blocks(self):
        self.assertIsNone(chrony.pem_blocks(str(self.tmp / "fehlt.pem")))
        self.cert.write_text("kein PEM")
        self.assertEqual(chrony.pem_blocks(str(self.cert)), 0)
        self.assertFalse(chrony.chain_missing({"pem_blocks": 0, "subject_dn": "a", "issuer_dn": "b"}))
        self.assertFalse(chrony.chain_missing({"pem_blocks": None}))

    @unittest.skipUnless(shutil.which("openssl"), "openssl fehlt")
    def test_real_openssl(self):
        """Echte Zertifikate: Blatt einer eigenen CA allein bzw. mit der CA dahinter."""
        def run(*args):
            subprocess.run(["openssl", *args], cwd=self.tmp, check=True, capture_output=True, timeout=60)
        run("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", "ca.key", "-out", "ca.pem", "-days", "30", "-subj", "/O=Let's Encrypt/CN=R99")
        run("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", "leaf.key", "-out", "leaf.csr", "-subj", "/CN=ntp.example")
        run("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-out", "leaf.pem", "-days", "10")
        leaf, ca = (self.tmp / "leaf.pem").read_text(), (self.tmp / "ca.pem").read_text()
        for content, missing in ((leaf, True), (leaf + ca, False), (ca, False)):
            self.cert.write_text(content)
            chrony._CERT_CACHE.clear()
            info = chrony._cert_info(str(self.cert))
            self.assertIsNotNone(info.get("not_before"))
            self.assertIs(chrony.chain_missing(info), missing)

    @unittest.skipUnless(shutil.which("openssl"), "openssl fehlt")
    def test_own_ca_signing_directly_is_complete(self):
        """Eigene Wurzel-CA (wie mkcert) signiert das Blatt direkt: ein Zertifikat ist die ganze Kette."""
        def run(*args):
            subprocess.run(["openssl", *args], cwd=self.tmp, check=True, capture_output=True, timeout=60)
        run("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", "ca.key", "-out", "ca.pem", "-days", "30", "-subj", "/O=Heimnetz CA/CN=Heimnetz Wurzel")
        run("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", "leaf.key", "-out", "leaf.csr", "-subj", "/O=Heimnetz/CN=ntp.lan")
        run("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-out", "leaf.pem", "-days", "10")
        self.cert.write_text((self.tmp / "leaf.pem").read_text())
        chrony._CERT_CACHE.clear()
        info = chrony._cert_info(str(self.cert))
        self.assertEqual(info["pem_blocks"], 1)
        self.assertIs(chrony.self_signed(info), False)
        self.assertIs(chrony.public_ca(info), False)
        self.assertIs(chrony.chain_missing(info), False)

    def test_public_ca_names(self):
        for issuer in ("C = US, O = Let's Encrypt, CN = R11", "C = AT, O = ZeroSSL, CN = ZeroSSL ECC Domain",
                       "C = US, O = Google Trust Services, CN = WR1", "C = NO, O = Buypass AS-983163327"):
            self.assertTrue(chrony.public_ca({"issuer_dn": issuer}), issuer)
        for issuer in ("O = mkcert development CA, CN = mkcert root", "CN = Heim CA", ""):
            self.assertFalse(chrony.public_ca({"issuer_dn": issuer}), issuer)
        self.assertFalse(chrony.chain_missing({"pem_blocks": 1, "subject_dn": "CN = a",
                                               "issuer_dn": "O = mkcert development CA, CN = mkcert root"}))


class NightlyBackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = settings.DATA_DIR
        settings.DATA_DIR = self.tmp
        self.reset()

    def tearDown(self):
        self.reset()
        store.close_all()
        settings.DATA_DIR = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def reset():
        backup.NIGHTLY_RESULT.update(t=None, ok=None)
        backup.NIGHTLY_FAILED_STATE.update(loaded=False, failed=False, error=None, t=None)
        backup._ENABLED_SINCE["mono"] = None

    def full_disk(self):
        path = os.path.join(backup.backup_dir(), "nacht-20261130.tar.gz.tmp")
        return OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), path)

    def test_full_disk_warns_notifies_and_resolves(self):
        router = notify.ChannelRouter({"min_level": "warn", "kinds": [], "debounce_min": 0, "resolved": True},
                                      clock=lambda: 1.0, wall=lambda: 1.0)
        with mock.patch.object(backup, "save_local", side_effect=self.full_disk()):
            self.assertFalse(backup.nightly_attempt())
            self.assertFalse(backup.nightly_attempt())   # zweiter Versuch derselben Nacht: kein zweites Ereignis
        rows = events.query(kinds=["backup"])
        self.assertEqual(len(rows), 1)
        warn = rows[0]
        self.assertEqual((warn["kind"], warn["level"]), ("backup", "warn"))
        self.assertEqual(warn["title"], "Nächtliche Sicherung fehlgeschlagen: Datenträger voll")
        blob = repr(warn)
        for needle in (self.tmp, "sicherungen", "nacht-", "/"):
            self.assertNotIn(needle, blob)
        # Übersichtshinweis nur mit eingeschaltetem Schalter
        hints = backup.insights(True)
        self.assertEqual([h["key"] for h in hints], ["backup_nightly_failed"])
        self.assertEqual(hints[0]["title"], "Nächtliche Sicherung fehlgeschlagen")
        self.assertIn("Datenträger voll", hints[0]["text"])
        self.assertNotIn(self.tmp, repr(hints))
        self.assertEqual(backup.insights(False), [])
        # Benachrichtigung über den Test-Kanal (Router + Filter für ausgehende Meldungen)
        sent = router.offer(warn)
        self.assertEqual(len(sent), 1)
        out = notify.outgoing(sent[0])
        self.assertIn("Datenträger voll", out["title"])
        self.assertNotIn(self.tmp, repr(out))
        # danach erfolgreich: „behoben“
        with mock.patch.object(backup, "save_local", return_value="x"):
            self.assertTrue(backup.nightly_attempt())
            self.assertTrue(backup.nightly_attempt())   # kein zweites „behoben“
        rows = events.query(kinds=["backup"])
        self.assertEqual([r["level"] for r in rows], ["info", "warn"])
        self.assertIn("behoben", rows[0]["title"])
        self.assertTrue(notify.resolves(rows[0]))
        done = router.offer(rows[0])
        self.assertTrue(done and done[0]["resolved"])
        self.assertEqual(backup.insights(True, now=time.time()), [])

    def test_failure_survives_restart(self):
        with mock.patch.object(backup, "save_local", side_effect=self.full_disk()):
            backup.nightly_attempt()
        self.reset()   # Neustart: Zustand aus dem Ereignisprotokoll
        self.assertEqual([h["key"] for h in backup.insights(True)], ["backup_nightly_failed"])
        with mock.patch.object(backup, "save_local", return_value="x"):
            backup.nightly_attempt()
        self.assertEqual([r["level"] for r in events.query(kinds=["backup"])], ["info", "warn"])

    def test_new_error_text_reported_again(self):
        with mock.patch.object(backup, "save_local", side_effect=self.full_disk()):
            backup.nightly_attempt()
        with mock.patch.object(backup, "save_local", side_effect=OSError(errno.EROFS, "Read-only file system")):
            backup.nightly_attempt()
        self.assertEqual(len(events.query(kinds=["backup"])), 2)

    def test_repeated_failure_reaches_the_channel(self):
        """Neue Ursache und erneuter Fehlschlag in einer späteren Nacht gehen trotz offenem Problem hinaus."""
        clock = {"t": 0.0}
        router = notify.ChannelRouter({"min_level": "warn", "kinds": [], "debounce_min": 15, "resolved": True},
                                      clock=lambda: clock["t"], wall=time.time)
        with mock.patch.object(backup, "save_local", side_effect=self.full_disk()):
            backup.nightly_attempt()
        with mock.patch.object(backup, "save_local", side_effect=OSError(errno.EROFS, "Read-only file system")):
            backup.nightly_attempt()
            backup.NIGHTLY_FAILED_STATE["t"] -= backup.NIGHTLY_WARN_AGAIN   # eine Nacht später
            backup.nightly_attempt()
        rows = list(reversed(events.query(kinds=["backup"])))
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["data"].get("remind") is True for r in rows))
        sent = []
        for row in rows:
            clock["t"] += 86400
            sent += router.offer(row)
        self.assertEqual([m["title"] for m in sent], [r["title"] for r in rows])

    def test_disk_full_in_database_dump(self):
        """Voller Datenträger zeigt sich zuerst im SQLite-Abzug: deutsche Ursache, nicht der englische Text."""
        full = sqlite3.OperationalError("database or disk is full")
        self.assertEqual(backup.failure_text(full), "Datenträger voll")
        if hasattr(sqlite3, "SQLITE_FULL"):
            coded = sqlite3.OperationalError("irgendwas")
            coded.sqlite_errorcode = sqlite3.SQLITE_FULL
            self.assertEqual(backup.failure_text(coded), "Datenträger voll")
        self.assertEqual(backup.failure_text(sqlite3.OperationalError("attempt to write a readonly database")),
                         "Datenträger schreibgeschützt")
        self.assertEqual(backup.failure_text(sqlite3.OperationalError("disk I/O error")),
                         "Ein-/Ausgabefehler des Datenträgers")
        with mock.patch.object(backup, "save_local", side_effect=full):
            self.assertFalse(backup.nightly_attempt())
        self.assertEqual(events.query(kinds=["backup"])[0]["title"],
                         "Nächtliche Sicherung fehlgeschlagen: Datenträger voll")
        self.assertIn("Datenträger voll", backup.insights(True)[0]["text"])

    def test_failure_text_without_paths(self):
        data = settings.DATA_DIR
        cases = [
            (OSError(errno.ENOSPC, "No space left on device", f"{data}/sicherungen/x"), "Datenträger voll"),
            (OSError(errno.EACCES, "Permission denied", f"{data}/sicherungen"), "keine Schreibrechte"),
            (OSError(errno.ENAMETOOLONG, "File name too long", "/var/lib/x"), "File name too long"),
            (RuntimeError(f"kaputt in {data}/sicherungen/nacht-1.tar.gz"), "RuntimeError: kaputt in …"),
            (ValueError("Pfad /var/lib/chrony/ntp-gui/ntp-gui.db: I/O"), "ValueError: Pfad …: I/O"),
        ]
        for exc, expected in cases:
            text = backup.failure_text(exc)
            self.assertEqual(text, expected)
            self.assertNotIn(data, text)

    def test_stale_hint(self):
        os.makedirs(backup.backup_dir())
        path = os.path.join(backup.backup_dir(), backup.NIGHTLY_PREFIX + "20261120.tar.gz")
        Path(path).write_bytes(b"x")
        now = time.time()
        os.utime(path, (now - 50 * 3600, now - 50 * 3600))
        backup.note_enabled(True, mono=0.0)
        mono = 49 * 3600.0
        hints = backup.insights(True, now=now, mono=mono)
        self.assertEqual([h["key"] for h in hints], ["backup_nightly_stale"])
        self.assertEqual(hints[0]["title"], "Letzte nächtliche Sicherung älter als 48 h")
        self.assertIn("50 Stunden", hints[0]["text"])
        os.utime(path, (now - 10 * 3600, now - 10 * 3600))
        self.assertEqual(backup.insights(True, now=now, mono=mono), [])
        # Wiedereinschalten nach einer Pause: alte Dateien, aber erst nach 48 h ein Hinweis
        os.utime(path, (now - 500 * 3600, now - 500 * 3600))
        self.assertEqual(backup.insights(False, now=now, mono=mono), [])
        self.assertEqual(backup.insights(True, now=now, mono=mono + 60), [])
        self.assertEqual(backup.insights(True, now=now, mono=mono + 47 * 3600), [])
        self.assertEqual([h["key"] for h in backup.insights(True, now=now, mono=mono + 49 * 3600)],
                         ["backup_nightly_stale"])

    def test_none_yet(self):
        """Schonfrist ab dem Einschalten (monotone Zeit), nicht ab dem Start des Prozesses."""
        # Prozess läuft schon 100 h mit ausgeschaltetem Schalter, dann eingeschaltet: kein Hinweis
        self.assertEqual(backup.insights(False, mono=0.0), [])
        self.assertEqual(backup.insights(False, mono=100 * 3600.0), [])
        self.assertEqual(backup.insights(True, mono=100 * 3600.0), [])
        self.assertEqual(backup.insights(True, mono=147 * 3600.0), [])
        hints = backup.insights(True, mono=149 * 3600.0)
        self.assertEqual([h["key"] for h in hints], ["backup_nightly_stale"])
        self.assertIn("noch keine", hints[0]["text"])
        # Wanduhr springt: ohne Einfluss auf die Frist
        backup._ENABLED_SINCE["mono"] = None
        self.assertEqual(backup.insights(True, now=time.time() + 10 * 86400, mono=5.0), [])

    def test_runner_notes_switch(self):
        stop = mock.Mock()
        stop.wait.side_effect = [False, True]
        with mock.patch.object(backup, "cleanup_staging"), mock.patch.object(backup, "cleanup_downloads"), \
                mock.patch.object(backup, "nightly_due", return_value=False):
            backup.nightly_runner(lambda: {"backup_nightly": True}, stop=stop)
        self.assertIsNotNone(backup._ENABLED_SINCE["mono"])

    def test_kind_known(self):
        self.assertIn("backup", events.KINDS)
        self.assertIn("backup", notify.RESOLVING_KINDS)
        self.assertEqual(notify.KIND_LABELS["backup"], "Sicherung")
        self.assertEqual(notify.KIND_PAGES["backup"], "system/einstellungen")
        diagnose = (ROOT / "app/static/js/pages/diagnose.js").read_text(encoding="utf-8")
        self.assertIn('backup: "Sicherung"', diagnose)


class RemindRouterTest(unittest.TestCase):
    """notify.ChannelRouter: data.remind lässt eine Erinnerung zum offenen Problem hinaus."""

    def setUp(self):
        self.clock = 0.0
        self.router = notify.ChannelRouter({"min_level": "warn", "kinds": [], "debounce_min": 15,
                                            "resolved": True}, clock=lambda: self.clock, wall=lambda: 1000.0)

    def offer(self, level, title, **data):
        return [m["title"] for m in self.router.offer({"kind": "cert", "level": level, "title": title, "t": 1000.0,
                                                        "data": dict(subject="nts", **data)})]

    def test_without_remind_suppressed(self):
        self.assertEqual(self.offer("warn", "a"), ["a"])
        self.clock += 86400
        self.assertEqual(self.offer("warn", "b"), [])

    def test_remind_goes_out_but_respects_debounce(self):
        self.assertEqual(self.offer("warn", "a", remind=True), ["a"])
        self.clock += 60
        self.assertEqual(self.offer("warn", "b", remind=True), [])       # in der Sperrzeit
        self.clock += 86400
        self.assertEqual(self.offer("warn", "c", remind=True), ["c"])
        self.clock += 86400
        out = self.offer("info", "behoben", resolves=True)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("behoben – Dauer"))
        self.assertEqual(self.offer("info", "behoben", resolves=True), [])   # nichts mehr offen


class MetricTest(unittest.TestCase):
    def test_warn_days_metric_and_alert(self):
        from test_integrations import full_metrics
        text = full_metrics()
        self.assertIn("ntpgui_nts_server_cert_warn_days 21", text)
        self.assertIn("# HELP ntpgui_nts_server_cert_warn_days ", text)
        alerts = (ROOT / "docs/prometheus/alerts.yml").read_text(encoding="utf-8")
        self.assertIn("ntpgui_nts_server_cert_days_left < ntpgui_nts_server_cert_warn_days", alerts)


class ServerWiringTest(unittest.TestCase):
    def test_cert_check_never_raises(self):
        import server
        with mock.patch.object(server.chrony, "nts_server_status", side_effect=RuntimeError("x")):
            server.cert_check()
        with mock.patch.object(server.chrony, "nts_server_status", return_value={"enabled": False}), \
                mock.patch.object(server.CERT_WATCH, "check") as check:
            server.cert_check()
        check.assert_called_once_with({"enabled": False})


if __name__ == "__main__":
    unittest.main()
