"""Ausgabe vom Gerät prüfen (1.16): Erkennung und Befund je Befehl (Fixtures mit erfundenen Adressen aus den
Dokumentationsbereichen), saubere Fehlercodes für Unsinn, Binärdaten und Riesentext, ReDoS-Festigkeit, der
Endpunkt (POST mit Leserecht und CSRF-Prüfung, „summary“ 403, nichts gespeichert) und die Karte im Browser."""

import base64
import calendar
import http.client
import json
import os
import shutil
import socket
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
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402

import outputcheck as oc  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "ausgaben"
NOW = float(calendar.timegm((2026, 12, 6, 10, 15, 0, 0, 0, 0)))
OWN = oc.own_targets(["192.0.2.10", "2001:db8::10"], ["ntp-gui.home.arpa"])


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def analyze(name: str, own=OWN, now=NOW) -> dict:
    return oc.analyze(fixture(name), own, now)


class FixtureTest(unittest.TestCase):
    """Je Befehl eine realistische Ausgabe → Typ, Stufe und Kernaussage des Befunds."""

    CASES = [
        ("w32tm_status_en.txt", "w32tm_status", "warn", "fragt time.windows.com statt ntp-gui", False),
        ("w32tm_status_verbose_en.txt", "w32tm_status", "ok", "folgt ntp-gui, Abweichung +0,3 ms", True),
        ("w32tm_status_de.txt", "w32tm_status", "crit", "Quelle: Local CMOS Clock – Windows synchronisiert nicht",
         False),
        ("w32tm_status_verbose_de.txt", "w32tm_status", "warn", "letzte Synchronisierung vor 9 Tagen", True),
        ("w32tm_peers_en.txt", "w32tm_peers", "warn", "fragt time.windows.com statt ntp-gui", False),
        ("w32tm_peers_de.txt", "w32tm_peers", "crit", "ntp-gui eingetragen, aber keine gültige Antwort", False),
        ("w32tm_error_de.txt", "w32tm_error", "crit", "Windows-Zeitdienst läuft nicht", None),
        ("timesync_status_ours.txt", "timesync_status", "ok", "folgt ntp-gui, Abweichung −0,3 ms", True),
        ("timesync_status_foreign.txt", "timesync_status", "warn", "fragt ntp.ubuntu.com statt ntp-gui", False),
        ("timedatectl_status_off.txt", "timedatectl_status", "crit", "NTP aus", None),
        ("timedatectl_status_ok.txt", "timedatectl_status", "info", "NTP an und synchronisiert", None),
        ("chronyc_tracking_ours.txt", "chrony_tracking", "ok", "folgt ntp-gui, Abweichung +0,3 ms", True),
        ("chronyc_tracking_unsync.txt", "chrony_tracking", "crit", "chrony hat keine Quelle gewählt", False),
        ("chronyc_sources_ours.txt", "chrony_sources", "ok", "folgt ntp-gui, Abweichung +0,3 ms", True),
        ("chronyc_sources_unreachable.txt", "chrony_sources", "crit", "ntp-gui eingetragen, aber nicht erreichbar",
         False),
        ("ntpq_pn_ours.txt", "ntpq_peers", "ok", "folgt ntp-gui, Abweichung +0,3 ms", True),
        ("ntpq_pn_foreign.txt", "ntpq_peers", "warn", "fragt 203.0.113.5 statt ntp-gui", False),
    ]

    def test_alle_fixtures(self):
        seen = set()
        for name, kind, level, title, follows in self.CASES:
            with self.subTest(name=name):
                result = analyze(name)
                self.assertEqual(result["type"], kind)
                self.assertEqual(result["level"], level, result)
                self.assertEqual(result["title"], title)
                self.assertEqual(result["follows"], follows)
                self.assertTrue(result["next"])
                self.assertTrue(result["type_label"])
                seen.add(name)
        self.assertEqual(seen, {p.name for p in FIX.glob("*.txt")}, "jede Fixture hat einen Fall")

    def test_naechster_schritt_und_generator(self):
        result = analyze("w32tm_status_en.txt")
        self.assertEqual(result["generator"], "windows")
        self.assertIn("w32tm /config /manualpeerlist", result["next"])
        self.assertIn("Gerät einrichten", result["next"])
        self.assertIn("öffentlichen Server time.windows.com", result["text"])
        self.assertEqual(analyze("timesync_status_foreign.txt")["generator"], "timesyncd")
        self.assertEqual(analyze("chronyc_sources_ours.txt")["generator"], "chrony")
        self.assertIsNone(analyze("ntpq_pn_ours.txt")["generator"])
        self.assertIn("timedatectl set-ntp true", analyze("timedatectl_status_off.txt")["next"])

    def test_windows_mit_crlf_und_eingabeaufforderung(self):
        text = "PS C:\\Windows\\system32> w32tm /query /status /verbose\r\n" + \
            fixture("w32tm_status_verbose_en.txt").replace("\n", "\r\n")
        result = oc.analyze(text, OWN, NOW)
        self.assertEqual(result["title"], "folgt ntp-gui, Abweichung +0,3 ms")
        self.assertEqual(result["type"], "w32tm_status")

    def test_fakten_ohne_zeitzone(self):
        # timedatectl status nennt die Zeitzone – sie gehört nicht in den Befund.
        result = analyze("timedatectl_status_off.txt")
        dumped = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("Etc/UTC", dumped)
        self.assertNotIn("Universal", dumped)

    def test_fremde_private_adresse_mit_hinweis(self):
        result = oc.analyze(fixture("chronyc_tracking_ours.txt"), oc.own_targets(["192.0.2.99"]), NOW)
        self.assertEqual(result["title"], "fragt 192.0.2.10 statt ntp-gui")
        self.assertIn("Eigene Geräte", result["next"])
        self.assertTrue(result["own_known"])
        unknown = oc.analyze(fixture("chronyc_tracking_ours.txt"), oc.own_targets(), NOW)
        self.assertFalse(unknown["own_known"])

    def test_name_statt_adresse_und_kurzname(self):
        own = oc.own_targets([], ["ntp-gui.home.arpa"])
        text = fixture("w32tm_status_verbose_en.txt").replace("Source: 192.0.2.10,0x8", "Source: NTP-GUI,0x8")
        self.assertTrue(oc.analyze(text, own, NOW)["follows"])
        text = fixture("w32tm_status_verbose_en.txt").replace("Source: 192.0.2.10,0x8",
                                                             "Source: ntp-gui.home.arpa.,0x8")
        self.assertTrue(oc.analyze(text, own, NOW)["follows"])
        self.assertEqual(oc.classify("::ffff:192.0.2.10", OWN), "ours")
        self.assertEqual(oc.classify("[2001:db8::10]", OWN), "ours")
        self.assertEqual(oc.classify("3.de.pool.ntp.org", OWN), "public")
        self.assertEqual(oc.classify("8.8.8.8", OWN), "public")
        self.assertEqual(oc.classify("zeit.example", OWN), "name")
        self.assertEqual(oc.classify("192.0.2.77", OWN), "ip")

    def test_windows_varianten(self):
        base = fixture("w32tm_status_verbose_en.txt")
        never = base.replace("Last Successful Sync Time: 12/6/2026 10:02:11 AM",
                             "Last Successful Sync Time: unspecified").replace(
            "Time since Last Good Sync Time: 312.4561234s\n", "")
        self.assertEqual(oc.analyze(never, OWN, NOW)["title"], "ntp-gui eingetragen, aber noch nie synchronisiert")
        big = base.replace("Phase Offset: 0.0003412s", "Phase Offset: -2.5000000s")
        self.assertEqual(oc.analyze(big, OWN, NOW)["level"], "warn")
        self.assertIn("−2,5 s", oc.analyze(big, OWN, NOW)["title"])
        hyperv = base.replace("Source: 192.0.2.10,0x8", "Source: VM IC Time Synchronization Provider")
        self.assertIn("Hyper-V", oc.analyze(hyperv, OWN, NOW)["title"])
        plain = fixture("w32tm_status_en.txt").replace("time.windows.com", "192.0.2.10")
        result = oc.analyze(plain, OWN, NOW)
        self.assertEqual(result["level"], "warn")   # 12/1 bzw. 1/12: mindestens 5 Tage her
        self.assertIn("vor 5 Tagen", result["title"])
        fresh = plain.replace("12/1/2026 8:15:32 AM", "12/6/2026 9:15:32 AM")
        self.assertEqual(oc.analyze(fresh, OWN, NOW)["level"], "ok")
        denied = "The following error occurred: Access is denied. (0x80070005)"
        self.assertEqual(oc.analyze(denied, OWN, NOW)["title"], "Keine Berechtigung")
        none = "#Peers: 0\n"
        self.assertEqual(oc.analyze(none, OWN, NOW)["title"], "kein Zeitserver eingetragen")

    def test_chrony_varianten(self):
        local = fixture("chronyc_tracking_ours.txt").replace("C000020A (192.0.2.10)", "7F7F0101 ()")
        self.assertEqual(oc.analyze(local, OWN, NOW)["title"], "Inselbetrieb (eigene Uhr)")
        old = fixture("chronyc_tracking_ours.txt").replace("Sun Dec 06 10:12:01 2026", "Thu Nov 26 10:12:01 2026")
        self.assertEqual(oc.analyze(old, OWN, NOW)["title"], "letzte Aktualisierung vor 10 Tagen")
        slow = fixture("chronyc_tracking_ours.txt").replace("0.000312345 seconds fast", "0.000312345 seconds slow")
        self.assertIn("−0,3 ms", oc.analyze(slow, OWN, NOW)["title"])
        candidate = fixture("chronyc_sources_ours.txt").replace("^* 192.0.2.10", "^- 192.0.2.10").replace(
            "^- 198.51.100.7", "^* 198.51.100.7")
        result = oc.analyze(candidate, OWN, NOW)
        self.assertEqual(result["title"], "ntp-gui eingetragen, aber nicht gewählt")
        self.assertIn("nicht kombiniert", result["text"])
        nothing = fixture("chronyc_sources_ours.txt").replace("^* 192.0.2.10", "^? 192.0.2.99")
        nothing = nothing.replace("^- 198.51.100.7", "^? 198.51.100.7")
        self.assertEqual(oc.analyze(nothing, OWN, NOW)["title"], "keine Quelle gewählt, ntp-gui nicht eingetragen")

    def test_chrony_fragezeichen_mit_antwort(self):
        head = "MS Name/IP address         Stratum Poll Reach LastRx Last sample\n"
        for reach, level in (("0", "crit"), ("3", "warn"), ("377", "warn")):
            with self.subTest(reach=reach):
                result = oc.analyze(head + f"^? 192.0.2.10   2   6   {reach}   23   +312us[ +312us] +/-   10ms\n",
                                    OWN, NOW)
                self.assertEqual(result["level"], level)
                self.assertEqual("noselect" in result["next"], level == "warn")
                self.assertEqual("Reach 0" in result["text"], level == "crit")

    def test_timedatectl_varianten(self):
        na = fixture("timedatectl_status_off.txt").replace("NTP service: inactive", "NTP service: n/a")
        self.assertEqual(oc.analyze(na, OWN, NOW)["title"], "kein NTP-Dienst installiert")
        waiting = fixture("timedatectl_status_ok.txt").replace("synchronized: yes", "synchronized: no")
        self.assertEqual(oc.analyze(waiting, OWN, NOW)["level"], "warn")
        rtc = fixture("timedatectl_status_ok.txt").replace("RTC in local TZ: no", "RTC in local TZ: yes")
        self.assertIn("set-local-rtc 0", oc.analyze(rtc, OWN, NOW)["text"])
        old = "      Local time: Sun 2026-12-06 10:15:32 UTC\n     NTP enabled: yes\nNTP synchronized: yes\n"
        self.assertEqual(oc.analyze(old, OWN, NOW)["type"], "timedatectl_status")
        nores = fixture("timesync_status_ours.txt").replace("Server: 192.0.2.10 (ntp-gui.home.arpa)",
                                                           "Server: (null) (ntp-gui.home.arpa)")
        self.assertEqual(oc.analyze(nores, OWN, NOW)["title"], "ntp-gui eingetragen, aber keine Antwort")

    def test_keine_namensaufloesung(self):
        with mock.patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS")), \
                mock.patch.object(socket, "gethostbyname", side_effect=AssertionError("DNS")), \
                mock.patch.object(socket, "gethostbyaddr", side_effect=AssertionError("DNS")), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("ausgeführt")):
            for path in FIX.glob("*.txt"):
                oc.analyze(path.read_text(encoding="utf-8"), OWN, NOW)


class HelferTest(unittest.TestCase):
    def test_zeitspannen(self):
        self.assertAlmostEqual(oc.timespan("-312us"), -312e-6)
        self.assertAlmostEqual(oc.timespan("+1.234ms"), 1.234e-3)
        self.assertAlmostEqual(oc.timespan("34min 8s"), 2048.0)
        self.assertAlmostEqual(oc.timespan("-1min 2s"), -62.0)
        for bad in ("", "abc", "1x", "1 2 3 4 5 6 7", "1e9s", "nan", "inf"):
            self.assertIsNone(oc.timespan(bad), bad)

    def test_datum(self):
        de = oc.date_candidates("27.11.2026 09:41:07")
        self.assertEqual(de, [calendar.timegm((2026, 11, 27, 9, 41, 7, 0, 0, 0))])
        us = oc.date_candidates("12/1/2026 8:15:32 PM")
        self.assertIn(calendar.timegm((2026, 12, 1, 20, 15, 32, 0, 0, 0)), us)
        self.assertIn(calendar.timegm((2026, 1, 12, 20, 15, 32, 0, 0, 0)), us)
        self.assertEqual(oc.date_candidates("2026-12-06 10:00:00"), [calendar.timegm((2026, 12, 6, 10, 0, 0, 0, 0, 0))])
        self.assertEqual(oc.date_candidates("31.02.2026 10:00:00"), [])
        self.assertEqual(oc.date_candidates("13/13/2026"), [])
        self.assertEqual(oc.date_candidates("unspecified"), [])
        # In der Zukunft (über den Zeitzonen-Spielraum hinaus) zählt nicht.
        self.assertIsNone(oc.age_from_date("12/20/2026 10:00:00 AM", NOW))
        self.assertIsNone(oc.chrony_time("Thu Jan 01 00:00:00 1970"))
        self.assertEqual(oc.chrony_time("Sun Dec 06 10:12:01 2026"), calendar.timegm((2026, 12, 6, 10, 12, 1, 0, 0, 0)))

    def test_werte_gekuerzt_und_druckbar(self):
        text = fixture("w32tm_status_en.txt").replace("time.windows.com", "x" * 300 + "\u202e\u0007")
        result = oc.analyze(text, OWN, NOW)
        for fact in result["facts"]:
            self.assertLessEqual(len(fact["value"]), oc.MAX_VALUE)
            self.assertTrue(fact["value"].isprintable())
        self.assertLessEqual(len(result["title"]), 200)


class AbgleichTest(unittest.TestCase):
    """Wann eine Quelle als diese Instanz gilt – und wann ausdrücklich nicht."""

    def test_kurzname_der_instanz_macht_fremde_server_nicht_zu_ntp_gui(self):
        own = oc.own_targets(["192.168.1.10"], ["time", "ntp"])
        for host in ("time.windows.com", "ntp.ubuntu.com", "time.cloudflare.com", "time.google.com"):
            self.assertEqual(oc.classify(host, own), "public", host)
        for host in ("ntp.example.net", "time.example.org"):
            self.assertEqual(oc.classify(host, own), "name", host)
        self.assertEqual(oc.classify("TIME", own), "ours")
        text = fixture("w32tm_status_en.txt")
        for name in ("time", "ntp"):
            result = oc.analyze(text, oc.own_targets([], [name]), NOW)
            self.assertEqual(result["title"], "fragt time.windows.com statt ntp-gui")
            self.assertFalse(result["follows"])
        verbose = fixture("w32tm_status_verbose_en.txt").replace("Source: 192.0.2.10,0x8",
                                                                "Source: time.windows.com,0x9")
        verbose = verbose.replace("(source IP:  192.0.2.10)", "(source IP:  203.0.113.80)")
        result = oc.analyze(verbose, oc.own_targets([], ["time"]), NOW)
        self.assertEqual((result["level"], result["follows"]), ("warn", False))

    def test_kurzname_mit_passender_domaene(self):
        own = oc.own_targets([], ["zeit", "nas.home.arpa"])
        self.assertEqual(oc.classify("zeit.home.arpa", own), "ours")
        self.assertEqual(oc.classify("zeit.example.net", own), "name")
        self.assertEqual(oc.classify("zeit", oc.own_targets([], ["zeit.home.arpa"])), "ours")

    def test_router_ist_nicht_oeffentlich(self):
        self.assertEqual(oc.classify("fritz.box", OWN), "router")
        self.assertFalse(oc.public_name("fritz.box"))
        text = fixture("w32tm_status_en.txt").replace("time.windows.com", "fritz.box")
        result = oc.analyze(text, OWN, NOW)
        self.assertEqual(result["title"], "fragt fritz.box statt ntp-gui")
        self.assertIn("den Router fritz.box", result["text"])
        self.assertNotIn("öffentlich", result["text"])

    def test_windows_name_aus_eigenem_dns_mit_quell_ip(self):
        own = oc.own_targets(["192.0.2.10"], ["a1b2c3d4e5f6"])
        text = fixture("w32tm_status_verbose_en.txt").replace("Source: 192.0.2.10,0x8", "Source: zeit.home.arpa,0x8")
        result = oc.analyze(text, own, NOW)
        self.assertEqual(result["title"], "folgt ntp-gui, Abweichung +0,3 ms")
        self.assertTrue(result["follows"])
        german = fixture("w32tm_status_verbose_de.txt")  # Referenz-ID … (Quell-IP: 192.0.2.10)
        self.assertTrue(oc.analyze(german, oc.own_targets(["192.0.2.10"]), NOW)["follows"])
        other = text.replace("(source IP:  192.0.2.10)", "(source IP:  192.0.2.11)")
        result = oc.analyze(other, own, NOW)
        self.assertEqual(result["title"], "fragt zeit.home.arpa statt ntp-gui")
        self.assertIn("Dashboard über diesen Namen", result["next"])
        self.assertIn("nur IP-Adressen", result["next"])
        self.assertEqual(oc._w32_ref_ip("0xC000020A (source IP:  192.0.2.10)"), "192.0.2.10")
        self.assertEqual(oc._w32_ref_ip("0x4C4F434C (Quell-IP: kaputt)"), "")
        self.assertEqual(oc._w32_ref_ip(""), "")

    def test_hinweis_fuer_fremde_adresse(self):
        result = oc.analyze(fixture("ntpq_pn_foreign.txt"), OWN, NOW)
        self.assertIn("„Eigene Geräte“ als „Adresse dieses Servers“", result["next"])

    def test_timesyncd_ohne_antwort_folgt_nicht(self):
        nores = fixture("timesync_status_ours.txt").replace("Server: 192.0.2.10 (ntp-gui.home.arpa)",
                                                           "Server: (null) (ntp-gui.home.arpa)")
        result = oc.analyze(nores, OWN, NOW)
        self.assertEqual((result["level"], result["follows"]), ("crit", False))
        invalid = fixture("timesync_status_ours.txt").replace("Packet count: 112", "Packet count: 0")
        result = oc.analyze(invalid, OWN, NOW)
        self.assertEqual(result["title"], "ntp-gui eingetragen, aber keine gültige Antwort")
        self.assertFalse(result["follows"])

    def test_referenzuhr_chrony_tracking(self):
        base = fixture("chronyc_tracking_ours.txt")
        for refid, name in (("50505300", "PPS"), ("47505300", "GPS"), ("4E4D4541", "NMEA"), ("50484330", "PHC0")):
            result = oc.analyze(base.replace("C000020A (192.0.2.10)", f"{refid} ({name})"), OWN, NOW)
            self.assertEqual((result["level"], result["title"]), ("info", "eigene Referenzuhr, keine Netzquelle"))
            self.assertFalse(result["follows"])
            self.assertNotIn("Eigene Geräte", result["next"])
        # Name passt nicht zur Refid: kein Referenzuhr-Befund.
        result = oc.analyze(base.replace("C000020A (192.0.2.10)", "50505300 (zeitgeber)"), OWN, NOW)
        self.assertEqual(result["level"], "warn")

    def test_chrony_tracking_name_mit_eigener_refid(self):
        text = fixture("chronyc_tracking_ours.txt").replace("C000020A (192.0.2.10)", "C000020A (zeit.home.arpa)")
        self.assertTrue(oc.analyze(text, OWN, NOW)["follows"])
        foreign = text.replace("C000020A", "C000020B")
        self.assertEqual(oc.analyze(foreign, OWN, NOW)["title"], "fragt zeit.home.arpa statt ntp-gui")

    def test_referenzuhr_chrony_sources_und_ntpq(self):
        sources = fixture("chronyc_sources_ours.txt").replace("^* 192.0.2.10", "^? 192.0.2.99")
        sources += "#* PPS0                          0   4   377    12   +120ns[ +150ns] +/-  200ns\n"
        result = oc.analyze(sources, OWN, NOW)
        self.assertEqual((result["level"], result["title"]), ("info", "eigene Referenzuhr, keine Netzquelle"))
        self.assertIn("PPS0", result["text"])
        ntpq = fixture("ntpq_pn_foreign.txt")
        lines = [line for line in ntpq.splitlines() if not line.startswith("*")]
        clock = "o127.127.22.0    .PPS.            0 l    3   16  377    0.000    0.002   0.001"
        result = oc.analyze("\n".join(lines + [clock]) + "\n", OWN, NOW)
        self.assertEqual(result["title"], "eigene Referenzuhr, keine Netzquelle")
        sec = "*SHM(0)          .GPS.            0 l    3   16  377    0.000    0.002   0.001"
        result = oc.analyze("\n".join(lines + [sec]) + "\n", OWN, NOW)
        self.assertEqual(result["title"], "eigene Referenzuhr, keine Netzquelle")

    def test_windows_geraetezeit_in_der_zukunft(self):
        text = ("Leap Indicator: 0(no warning)\nSource: 192.0.2.10,0x9\nTime since Last Good Sync Time: -5s\n"
                "Last Successful Sync Time: 12/31/2199 1:00:00 AM\n")
        result = oc.analyze(text, OWN, NOW)
        self.assertEqual((result["level"], result["title"]), ("warn", "Gerätezeit liegt in der Zukunft"))
        self.assertFalse(result["follows"])
        self.assertIn("/verbose", result["next"])
        # Innerhalb eines Tages (Zeitzone) bleibt es beim normalen Befund.
        soon = text.replace("12/31/2199 1:00:00 AM", "12/6/2026 8:00:00 PM")
        self.assertEqual(oc.analyze(soon, OWN, NOW)["title"], "folgt ntp-gui")
        self.assertIsNone(oc.future_from_date("12/31/2199 1:00:00 AM", 0.0))
        # Mehrdeutig: 12. November (vorbei) oder 11. Dezember (voraus) – kein Befund.
        self.assertIsNone(oc.future_from_date("11/12/2026", NOW))
        self.assertGreater(oc.future_from_date("1/2/2027", NOW), 86400)  # 2. Januar oder 1. Februar: beides voraus


class FehlerTest(unittest.TestCase):
    def assert_code(self, text, code, status=400):
        with self.assertRaises(oc.OutputError) as caught:
            oc.analyze(text, OWN, NOW)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(caught.exception.status, status)
        return caught.exception

    def test_unsinn(self):
        for text in ("Hallo Welt", "a: b\nc: d", "<script>alert(1)</script>", "{}" * 100, "Server: 1",
                     "=====\n^* \n", "remote refid\n"):
            with self.subTest(text=text[:20]):
                error = self.assert_code(text, "OUTPUT_UNKNOWN")
                self.assertIn("w32tm /query /status", str(error))

    def test_leer_und_kein_text(self):
        for text in ("", "   \n\t\r\n", "\ufeff"):
            self.assert_code(text, "OUTPUT_EMPTY")
        for value in (None, 12, ["a"], {"a": 1}):
            self.assert_code(value, "VALIDATION")

    def test_binaerdaten(self):
        raw = bytes(range(256)) * 8
        self.assert_code(raw.decode("latin-1"), "OUTPUT_BINARY")
        self.assert_code("Source: time.windows.com\x00\nLeap Indicator: 0", "OUTPUT_BINARY")
        self.assert_code("Leap Indicator: 0\ud800", "OUTPUT_BINARY")   # einzelnes Surrogat aus JSON
        self.assert_code(os.urandom(4096).decode("utf-8", "replace"), "OUTPUT_BINARY")

    def test_riesentext(self):
        text = fixture("w32tm_status_en.txt") + "x" * oc.MAX_TEXT
        error = self.assert_code(text, "TOO_LARGE", 413)
        self.assertIn("32 KB", str(error))
        # Knapp über der Grenze wird aufgerundet – nie „zu groß (32 KB) – höchstens 32 KB“.
        error = self.assert_code("a" * (oc.MAX_TEXT + 1), "TOO_LARGE", 413)
        self.assertIn("(33 KB, höchstens 32 KB)", str(error))
        # Genau an der Grenze geht es noch (Umlaute zählen als zwei Bytes).
        ok = fixture("w32tm_status_de.txt")
        pad = oc.MAX_TEXT - len(ok.encode("utf-8"))
        self.assertEqual(oc.analyze(ok + " " * pad, OWN, NOW)["type"], "w32tm_status")
        self.assert_code(ok + " " * pad + "ä", "TOO_LARGE", 413)


class ReDoSTest(unittest.TestCase):
    """Lange, pathologische Zeilen: jede Auswertung bleibt deutlich unter einer Sekunde."""

    def timed(self, text):
        start = time.perf_counter()
        try:
            oc.analyze(text, OWN, NOW)
        except oc.OutputError:
            pass
        return time.perf_counter() - start

    def test_pathologische_zeilen(self):
        line = oc.MAX_LINE - 40
        samples = {
            "ziffern_datum": "Leap Indicator: 0\nSource: x\nLast Successful Sync Time: " + "1/" * (line // 2) + "\n",
            "ziffern_punkt": "Leap Indicator: 0\nSource: x\nLast Successful Sync Time: " + "1." * (line // 2) + "\n",
            "leerzeichen": "Leap Indicator: 0\nSource: x\nLast Successful Sync Time: 1/1/2026" + " " * line + "x\n",
            "zahl": "Leap Indicator: 0\nSource: x\nPhase Offset: " + "9" * line + "\n",
            "chrony": "MS Name/IP address Reach\n=====\n^* " + " " * line + "1" * 30 + "\n",
            "chrony_sample": "=====\n^* a 1 6 377 1 " + "+1" * (line // 2) + "\n",
            "timespan": "Server: a (b)\nPoll interval: 1\nOffset: " + "1s " * (line // 3) + "\n",
            "ntpq": "remote refid reach\n=====\n*" + "a " * (line // 2) + "\n",
        }
        many = "\n".join(["Leap Indicator: 0", "Source: x"] +
                         ["Last Successful Sync Time: " + "1/" * 200] * (oc.MAX_TEXT // 450))
        samples["viele_zeilen"] = many[:oc.MAX_TEXT]
        overlong = "Leap Indicator: 0\nSource: " + ("a," * 15000)[:oc.MAX_TEXT - 40]
        samples["ueberlang"] = overlong
        for name, text in samples.items():
            with self.subTest(name=name):
                self.assertLess(len(text.encode("utf-8")), oc.MAX_TEXT + 1)
                self.assertLess(self.timed(text), 1.0)

    def test_regex_direkt(self):
        start = time.perf_counter()
        for text in ("1" * 5000, "1/" * 2500, "1." * 2500 + "x", "1/1/1 " + "1:" * 2000):
            oc.date_candidates(text)
            oc.number(text)
            oc.timespan(text)
        self.assertLess(time.perf_counter() - start, 1.0)


class EndpunktTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import apikeys
        import server
        cls.server = server
        cls.tmp = tempfile.TemporaryDirectory()
        cls.password = "pw-" + "o" * 9
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": cls.password}),
        ]
        for patch in cls.patches:
            patch.start()
        os.environ.pop("WEB_READONLY", None)
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.keys = {scope: apikeys.create(scope, scope)[1] for scope in ("read", "admin", "summary", "clock")}

    @classmethod
    def tearDownClass(cls):
        import apikeys
        stop_http_server(cls.httpd)
        for patch in reversed(cls.patches):
            patch.stop()
        store.close_all()
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        cls.server.AUTH_CACHE.clear()
        cls.tmp.cleanup()

    def post(self, body, headers=None, path="/api/v1/clients/outputcheck", raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        data = raw if raw is not None else json.dumps(body).encode()
        conn.request("POST", path, body=data, headers={"Content-Type": "application/json", **(headers or {})})
        resp = conn.getresponse()
        payload = resp.read()
        conn.close()
        try:
            return resp.status, json.loads(payload)
        except ValueError:
            return resp.status, payload

    def bearer(self, scope="read"):
        return {"Authorization": f"Bearer {self.keys[scope]}"}

    def basic(self, **extra):
        token = base64.b64encode(f"admin:{self.password}".encode()).decode()
        return {"Authorization": f"Basic {token}", "X-NTP-GUI": "1", **extra}

    def own(self, addresses=("192.0.2.10",)):
        return mock.patch.object(self.server.owndevices, "own_addresses", return_value=frozenset(addresses))

    def test_rechte(self):
        body = {"text": fixture("chronyc_sources_ours.txt")}
        with self.own():
            self.assertEqual(self.post(body)[0], 401)
            status, data = self.post(body, self.bearer("read"))
            self.assertEqual(status, 200, data)
            self.assertEqual(data["title"], "folgt ntp-gui, Abweichung +0,3 ms")
            self.assertEqual(self.post(body, self.bearer("admin"))[0], 200)
            for scope in ("summary", "clock"):
                status, data = self.post(body, self.bearer(scope))
                self.assertEqual(status, 403, scope)
                self.assertEqual(data["code"], "FORBIDDEN_SCOPE")
            self.assertEqual(self.post(body, self.basic(), path="/api/clients/outputcheck")[0], 200)

    def test_csrf(self):
        body = {"text": fixture("chronyc_sources_ours.txt")}
        no_header = self.basic()
        no_header.pop("X-NTP-GUI")
        status, data = self.post(body, no_header)
        self.assertEqual((status, data["code"]), (403, "CSRF"))
        status, data = self.post(body, self.basic(Origin="http://fremd.example"))
        self.assertEqual((status, data["code"]), (403, "CSRF"))
        status, _ = self.post(None, self.basic(**{"Content-Type": "text/plain"}), raw=b'{"text": "x"}')
        self.assertEqual(status, 403)

    def test_web_readonly_erlaubt_pruefen(self):
        with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}), self.own():
            status, data = self.post({"text": fixture("ntpq_pn_ours.txt")}, self.basic())
            self.assertEqual(status, 200, data)
            # Alles andere bleibt gesperrt.
            status, data = self.post({"enabled": True}, self.basic(), path="/api/owndevices/config")
            self.assertEqual((status, data["code"]), (403, "READONLY"))

    def test_fehlercodes(self):
        cases = [({"text": ""}, 400, "OUTPUT_EMPTY"), ({"text": "Hallo"}, 400, "OUTPUT_UNKNOWN"),
                 ({"text": "\x00\x01\x02" * 50}, 400, "OUTPUT_BINARY"), ({}, 400, "VALIDATION"),
                 ({"text": 5}, 400, "VALIDATION"), ({"text": "x" * (oc.MAX_TEXT + 1)}, 413, "TOO_LARGE")]
        for body, status, code in cases:
            with self.subTest(code=code):
                got, data = self.post(body, self.bearer())
                self.assertEqual((got, data["code"]), (status, code), data)
                self.assertNotIn("Traceback", data["error"])
        huge = json.dumps({"text": "a" * (self.server.MAX_BODY + 10)}).encode()
        got, data = self.post(None, self.bearer(), raw=huge)
        self.assertEqual((got, data["code"]), (413, "TOO_LARGE"))
        got, data = self.post(None, self.bearer(), raw=b"\xff\xfe nicht json")
        self.assertEqual(got, 400)

    def test_host_und_verbund_als_eigene_namen(self):
        text = fixture("w32tm_status_verbose_en.txt").replace("Source: 192.0.2.10,0x8", "Source: zeit.home.arpa,0x9")
        with self.own(()):
            _, data = self.post({"text": text}, self.bearer())
            self.assertEqual(data["title"], "fragt zeit.home.arpa statt ntp-gui")
            _, data = self.post({"text": text}, dict(self.bearer(), Host="zeit.home.arpa:8080"))
            self.assertTrue(data["follows"], data)
            peers = [{"name": "Keller", "url": "https://zeit.home.arpa/"}]
            with mock.patch.object(self.server.peers, "list_addresses", return_value=peers):
                _, data = self.post({"text": text}, self.bearer())
            self.assertTrue(data["follows"], data)

    def test_nichts_gespeichert(self):
        marker = "zeitmarke" + "q" * 12 + ".home.arpa"
        text = fixture("w32tm_status_en.txt").replace("time.windows.com", marker)
        import events
        with self.own(), mock.patch.object(events, "emit", side_effect=AssertionError("Ereignis")):
            status, data = self.post({"text": text}, self.bearer())
        self.assertEqual(status, 200, data)
        store.close_all()
        for root, _, files in os.walk(self.tmp.name):
            for name in files:
                with open(os.path.join(root, name), "rb") as handle:
                    self.assertNotIn(marker.encode(), handle.read(), name)

    def test_get_gibt_es_nicht(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", "/api/v1/clients/outputcheck", headers=self.bearer())
        status = conn.getresponse().status
        conn.close()
        self.assertIn(status, (404, 405))


JS = Path(__file__).resolve().parents[1] / "app" / "static" / "js"


def _mod(path):
    return json.dumps((JS / path).resolve().as_uri())


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class KarteTest(unittest.TestCase):
    """Die Karte im JS-Interpreter: Vorprüfung, Anzeige nur als Text, Verweis auf Konfigurator und Fehlersuche."""

    def run_js(self, body):
        from test_frontend_states import DOM
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dom.mjs").write_text(DOM, encoding="utf-8")
            script = Path(tmp) / "run.mjs"
            script.write_text('import { text, withAttr, ctx } from "./dom.mjs";\n' + body, encoding="utf-8")
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_karte(self):
        result = oc.analyze(fixture("w32tm_status_en.txt").replace("time.windows.com", "<img src=x onerror=1>"),
                            OWN, NOW)
        de = json.loads((JS.parent / "i18n" / "de.json").read_text(encoding="utf-8"))
        out = self.run_js(f"""
const m = await import({_mod("pages/outputcheck.js")});
const i18n = await import({_mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(de)}, en: {{}} }}, "de");
const R = {json.dumps(result)};
const posted = [];
globalThis.fetch = async (path, init) => {{
  posted.push({{ path, body: JSON.parse(init.body), headers: init.headers }});
  return {{ ok: true, status: 200, headers: {{ get: () => "application/json" }},
    text: async () => JSON.stringify(R), json: async () => R }};
}};
const c = ctx({{}});
const empty = m.outputCheckCard(c, "192.0.2.10");
const pre = [m.precheck(""), m.precheck("  "), m.precheck("x".repeat(32 * 1024 + 1)), m.precheck("ä".repeat(16 * 1024)),
  m.precheck("x")];
await m.check(c, "");
const emptyErr = m._state().error;
await m.check(c, "Leap Indicator: 0");
const shown = m.outputCheckCard(c, "192.0.2.10");
const links = withAttr(shown, "href", "#").map((n) => n.attrs.href);
let imgs = 0;
const walk = (n) => {{ if (!n) return; if (String(n.tagName || "").toUpperCase() === "IMG") imgs += 1;
  for (const k of n.childNodes || []) walk(k); }};
walk(shown);
m._state().text = "anders";
const hidden = m.outputCheckCard(c, "192.0.2.10");
console.log(JSON.stringify({{ empty: text(empty), pre, emptyErr, shown: text(shown), links, imgs, posted,
  hidden: text(hidden) }}));
""")
        self.assertIn("w32tm /query /status /verbose", out["empty"])
        self.assertIn("ntpq -pn", out["empty"])
        self.assertEqual(out["pre"][0], out["pre"][1])
        self.assertIsNotNone(out["pre"][2])
        self.assertIsNone(out["pre"][3])
        self.assertIsNone(out["pre"][4])
        self.assertTrue(out["emptyErr"])
        self.assertEqual(len(out["posted"]), 1)
        self.assertEqual(out["posted"][0]["path"], "/api/clients/outputcheck")
        self.assertEqual(out["posted"][0]["body"], {"text": "Leap Indicator: 0"})
        self.assertIn("<img src=x onerror=1>", out["shown"])
        self.assertEqual(out["imgs"], 0)
        self.assertIn("#/clients/einrichten/windows", out["links"])
        self.assertIn("#/clients/probleme?s=fehlersuche", out["links"])
        self.assertIn("Einstellungen für Windows erzeugen", out["shown"])
        self.assertNotIn("onerror", out["hidden"])

    def test_verweis_aus_der_fehlersuche(self):
        de = json.loads((JS.parent / "i18n" / "de.json").read_text(encoding="utf-8"))
        out = self.run_js(f"""
const ts = await import({_mod("pages/troubleshoot.js")});
const i18n = await import({_mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(de)}, en: {{}} }}, "de");
const node = ts.troubleshootCard(ctx({{}}), []);
console.log(JSON.stringify({{ links: withAttr(node, "href", "#").map((n) => n.attrs.href), text: text(node) }}));
""")
        self.assertIn("#/clients/probleme?s=ausgabe", out["links"])
        self.assertIn("Ausgabe vom Gerät prüfen", out["text"])


if __name__ == "__main__":
    unittest.main()
