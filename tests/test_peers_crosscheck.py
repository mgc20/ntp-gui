"""Gegenmessung und Ereignisse im Verbund eigener Instanzen (peers.py, 1.14).

Geprüft: NTP-Abfrage an die Gegenstelle nur nach gültigem Kurzzustand, nur an Adressen im eigenen Netz und mit
derselben netguard-Prüfung; Abweichung zu mir mit Verlauf (24 h, nur im Speicher) und Toleranz je Eintrag;
Ereignisart „peer“ mit Entprellung (CONFIRM) und genau einem „wieder …“ – auch durch den echten Router der
Benachrichtigungen; Pseudonyme p1 … p16 statt Name/Adresse in Titeln und Metriken; keine NTP-Abfrage ohne Eintrag.
"""

import ipaddress
import json
import os
import socket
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
from fake_ntp import FakeNtp  # noqa: E402
from test_peers import GOOD, KEY, LOOPBACK, FakePeer, NoNetwork  # noqa: E402

import egress  # noqa: E402
import events  # noqa: E402
import notify  # noqa: E402
import opsmetrics  # noqa: E402
import peers  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

IP = ipaddress.ip_address


def fetch_ok(address="192.168.1.20"):
    """Ersatz für peers.fetch: gültiger Kurzzustand, verbunden mit address (wie fetch(peer=…))."""
    def fetcher(url, key, peer=None):
        if peer is not None:
            peer["address"] = address
        return dict(GOOD)
    return fetcher


def peer(i=1, url="http://192.168.1.20:8080", tolerance=1.0, slot=None):
    return {"id": f"{i:010x}", "name": f"Ferienhaus {i}", "url": url, "key": KEY, "tolerance_ms": tolerance,
            "slot": i if slot is None else slot}


class MeasureTest(unittest.TestCase):
    def setUp(self):
        self.queries = []

    def query(self, offset=0.005):
        def fn(ip, port):
            self.queries.append((ip, port))
            return {"stratum": 2, "offset": offset, "rtt": 0.0008}
        return fn

    def test_given_address_replaces_resolution(self):
        resolver = mock.Mock(return_value=[IP("192.168.1.99")])
        peers.measure("https://zeit.lan:8080", query=self.query(), resolver=resolver, address="::ffff:192.168.1.20")
        self.assertEqual(self.queries, [("192.168.1.20", 123)])
        resolver.assert_not_called()
        for bad, text in (("8.8.8.8", "öffentlich"), ("fe80::1%eth0", "gesperrt"), ("kein-ip", "unbekannt")):
            with self.assertRaises(peers.MeasureError, msg=bad) as ctx:
                peers.measure("https://zeit.lan:8080", query=self.query(), resolver=resolver, address=bad)
            self.assertIn(text, str(ctx.exception))
        self.assertEqual(len(self.queries), 1)

    def test_private_address_is_measured_on_port_123(self):
        result = peers.measure("http://192.168.1.20:8080/ntp", query=self.query())
        self.assertEqual(self.queries, [("192.168.1.20", 123)])
        self.assertAlmostEqual(result["offset_s"], 0.005)
        self.assertEqual(result["stratum"], 2)

    def test_vpn_address_by_name_after_resolution(self):
        resolver = mock.Mock(return_value=[IP("100.101.102.103")])
        peers.measure("https://zeit.example.ts.net", query=self.query(), resolver=resolver)
        self.assertEqual(self.queries, [("100.101.102.103", 123)])

    def test_public_address_is_never_measured(self):
        for url, resolved in (("https://94.130.1.2", None), ("https://zeit.example.org", [IP("94.130.1.3")])):
            resolver = mock.Mock(return_value=resolved)
            with self.assertRaises(peers.MeasureError) as ctx:
                peers.measure(url, query=self.query(), resolver=resolver if resolved else peers._resolve)
            self.assertIn("nur im eigenen Netz", str(ctx.exception))
        self.assertEqual(self.queries, [])

    def test_blocked_targets_like_the_summary_request(self):
        cases = ["http://169.254.169.254", "http://127.0.0.1:8080", "http://[fe80::1]:8080", "http://0.0.0.0:8080"]
        for url in cases:
            with self.assertRaises(peers.MeasureError, msg=url):
                peers.measure(url, query=self.query())
        # Name, der auf den Metadaten-Dienst zeigt
        with self.assertRaises(peers.MeasureError):
            peers.measure("http://zeit.fritz.box", query=self.query(),
                          resolver=mock.Mock(return_value=[IP("169.254.169.254")]))
        self.assertEqual(self.queries, [])
        # Loopback nur mit OUTBOUND_TARGETS=loopback; im Modus public gar kein eigenes Netz
        with mock.patch.dict(os.environ, LOOPBACK):
            peers.measure("http://127.0.0.1:8080", query=self.query())
        self.assertEqual(self.queries, [("127.0.0.1", 123)])
        with mock.patch.dict(os.environ, {"OUTBOUND_TARGETS": "public"}), self.assertRaises(peers.MeasureError):
            peers.measure("http://192.168.1.20", query=self.query())

    def test_no_answer_and_no_valid_time(self):
        with self.assertRaises(peers.MeasureError) as ctx:
            peers.measure("http://192.168.1.20", query=lambda ip, port: None)
        self.assertIn("keine NTP-Antwort", str(ctx.exception))
        with self.assertRaises(peers.MeasureError) as ctx:
            peers.measure("http://192.168.1.20", query=lambda ip, port: {"kod": "RATE", "stratum": 0})
        self.assertIsInstance(ctx.exception, peers.UnsyncedError)
        self.assertIn("selbst keine gültige Zeit", str(ctx.exception))
        with self.assertRaises(peers.UnsyncedError):    # leap=3: antwortet, ist aber selbst nicht synchron
            peers.measure("http://192.168.1.20", query=lambda ip, port: {"stratum": 3, "leap": 3, "offset": 0.0})
        for bad in (float("nan"), float("inf"), 2.0 ** 31, True, "1"):
            with self.assertRaises(peers.MeasureError) as ctx:
                peers.measure("http://192.168.1.20", query=lambda ip, port: {"stratum": 2, "offset": bad})
            self.assertNotIsInstance(ctx.exception, peers.UnsyncedError)

    def test_clock_days_off_is_a_measurement(self):
        for offset in (30 * 86400.0, -30 * 86400.0, -1.7e9):   # RTC-Reset, GPS-Wochenüberlauf, Uhr auf 1970
            result = peers.measure("http://192.168.1.20", query=self.query(offset))
            self.assertEqual(result["offset_s"], offset)

    def test_target_is_the_resolved_address_and_wrappers_are_not_measured(self):
        resolver = mock.Mock(return_value=[IP("2002:c0a8:0101::1")])          # 6to4 um 192.168.1.1
        with self.assertRaises(peers.MeasureError) as ctx:
            peers.measure("https://a.example:8080", query=self.query(), resolver=resolver)
        self.assertIn("6to4", str(ctx.exception))
        resolver = mock.Mock(return_value=[IP("64:ff9b::c0a8:0101")])         # NAT64 um 192.168.1.1
        with self.assertRaises(peers.MeasureError):
            peers.measure("https://a.example:8080", query=self.query(), resolver=resolver)
        self.assertEqual(self.queries, [])
        resolver = mock.Mock(return_value=[IP("64:ff9b::c0a8:0101"), IP("fd00::20")])
        peers.measure("https://a.example:8080", query=self.query(), resolver=resolver)
        self.assertEqual(self.queries, [("fd00::20", 123)])                    # genau die aufgelöste Adresse
        resolver = mock.Mock(return_value=[IP("::ffff:192.168.1.30")])         # mapped = dasselbe Ziel
        peers.measure("https://a.example:8080", query=self.query(), resolver=resolver)
        self.assertEqual(self.queries[-1], ("192.168.1.30", 123))

    def test_ntp_packet_goes_through_egress(self):
        with mock.patch.object(egress, "federation_ntp_target", wraps=egress.federation_ntp_target) as spy:
            peers.measure("http://192.168.1.20:8080", query=self.query())
        spy.assert_called_once_with(IP("192.168.1.20"), 123)

    def test_egress_federation_ntp_target(self):
        self.assertEqual(egress.federation_ntp_target(IP("192.168.1.20")), ("192.168.1.20", 123))
        self.assertEqual(egress.federation_ntp_target(IP("100.101.102.103"), 123), ("100.101.102.103", 123))
        for ip, port in ((IP("192.168.1.20"), 0), (IP("192.168.1.20"), 70000), (IP("192.168.1.20"), True),
                         ("192.168.1.20", 123), (IP("8.8.8.8"), 123), (IP("169.254.169.254"), 123),
                         (IP("fe80::1"), 123), (IP("2002:c0a8:0101::1"), 123), (IP("64:ff9b::c0a8:0101"), 123)):
            with self.assertRaises(egress.FederationRejected, msg=(ip, port)):
                egress.federation_ntp_target(ip, port)

    def test_port_only_from_test_variable(self):
        self.assertEqual(peers.ntp_port({}), 123)
        self.assertEqual(peers.ntp_port({peers.NTP_PORT_ENV: "12345"}), 12345)
        for bad in ("0", "70000", "abc", "-1"):
            self.assertEqual(peers.ntp_port({peers.NTP_PORT_ENV: bad}), 123)

    def test_real_query_against_fake_server_with_five_ms(self):
        with FakeNtp(offset=0.005) as ntp, mock.patch.dict(os.environ, {**LOOPBACK, peers.NTP_PORT_ENV: str(ntp.port)}):
            # Bei Last kommt die Antwort spät. Der Fehler einer NTP-Messung ist höchstens die halbe Umlaufzeit,
            # darum zählt für die 2 ms eine Messung, deren Umlaufzeit das hergibt.
            count, end = 0, time.monotonic() + 30
            while True:
                result = peers.measure("http://127.0.0.1:8080")
                count += 1
                self.assertEqual(ntp.hits, count)
                self.assertAlmostEqual(result["offset_s"], 0.005, delta=result["rtt_s"] / 2 + 0.0005)
                if result["rtt_s"] < 0.003 or time.monotonic() > end:
                    break
        self.assertAlmostEqual(result["offset_s"], 0.005, delta=0.002)


class ToleranceAndAliasTest(unittest.TestCase):
    def test_tolerance_validation(self):
        self.assertEqual(peers.validate_tolerance(None), 1.0)
        self.assertEqual(peers.validate_tolerance(""), 1.0)
        self.assertEqual(peers.validate_tolerance("0,5"), 0.5)
        self.assertEqual(peers.validate_tolerance(250), 250.0)
        for bad in (0, -1, "x", True, float("inf"), 10001, "1e9", "0,005"):
            with self.assertRaises(peers.PeerError, msg=bad) as ctx:
                peers.validate_tolerance(bad)
            self.assertIn("von 0,01 bis 10000", str(ctx.exception))   # Dezimalkomma wie die Eingabe
            self.assertNotIn("0.01", str(ctx.exception))
        self.assertEqual(peers.tolerance_of({"tolerance_ms": None}), 1.0)
        self.assertEqual(peers.tolerance_of({"tolerance_ms": 3.0}), 3.0)

    def test_alias(self):
        self.assertEqual(peers.alias({"slot": 3}), "p3")
        self.assertEqual(peers.alias({"slot": None}), "p?")
        self.assertEqual(peers.alias({"slot": True}), "p?")


class PollerEventsTest(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.events = []
        self.offset = [0.0]
        self.failing = [False]
        self.measured = []
        self.addresses = []
        self.list = [peer(1)]

        def fetcher(url, key, peer=None):
            if self.failing[0]:
                raise peers.FetchError("Ziel nicht erreichbar oder nicht erlaubt – Adresse und Port prüfen")
            if peer is not None:
                peer["address"] = "192.168.1.2"
            return dict(GOOD)

        def measurer(url, address=None):
            self.measured.append(url)
            self.addresses.append(address)
            return {"offset_s": self.offset[0], "rtt_s": 0.001, "stratum": 2}

        self.poller = peers.Poller(load=lambda: list(self.list), fetcher=fetcher, clock=lambda: self.now[0],
                                   wall=lambda: 1.79e9 + self.now[0], measurer=measurer,
                                   emit=lambda *a: self.events.append(a))

    def step(self, n=1):
        """n Abfragen – die Uhr läuft weiter, bis die nächste fällig ist (auch über die Rückstellung hinweg)."""
        for _ in range(n):
            for _ in range(200):
                if self.poller.tick():
                    break
                self.now[0] += 5.0
            else:
                self.fail("keine Abfrage fällig")
            self.now[0] += 5.0

    def test_measurement_only_after_a_valid_summary(self):
        self.failing[0] = True
        self.step()
        self.assertEqual(self.measured, [])
        self.assertIsNone(self.poller.status_of(self.list[0]["id"])["ntp"])
        self.failing[0] = False
        self.step()
        self.assertEqual(len(self.measured), 1)
        ntp = self.poller.status_of(self.list[0]["id"])["ntp"]
        self.assertEqual(ntp["offset_s"], 0.0)
        self.assertIsNone(ntp["error"])

    def test_measures_the_address_the_summary_came_from(self):
        """Die Gegenmessung löst den Namen nicht neu auf: Zeigt er inzwischen auf ein anderes Gerät im eigenen
        Netz, geht das NTP-Paket trotzdem an die Adresse, die eben als ntp-gui geantwortet hat."""
        queries = []
        resolver = mock.Mock(return_value=[IP("192.168.1.99")])   # zweite Auflösung: anderes Gerät

        def query(ip, port):
            queries.append((ip, port))
            return {"stratum": 2, "offset": 0.0, "rtt": 0.0008}
        self.list[0]["url"] = "http://zeit.lan:8080"
        self.poller.fetcher = fetch_ok("192.168.1.20")
        self.poller.measurer = lambda url, address=None: peers.measure(url, query=query, resolver=resolver,
                                                                         address=address)
        self.step()
        self.assertEqual(queries, [("192.168.1.20", 123)])
        resolver.assert_not_called()
        self.assertIsNone(self.poller.status_of(self.list[0]["id"])["ntp"]["error"])

    def test_no_measurement_without_connected_address(self):
        self.poller.fetcher = lambda url, key, peer=None: dict(GOOD)    # Adresse nicht bekannt
        self.step()
        self.assertEqual(self.measured, [])
        st = self.poller.status_of(self.list[0]["id"])
        self.assertEqual(st["state"], "ok")
        self.assertIn("keine Messung", st["ntp"]["error"])

    def test_measure_error_is_shown_not_fatal(self):
        self.poller.measurer = mock.Mock(side_effect=peers.MeasureError("keine NTP-Antwort (UDP-Port 123)"))
        self.step()
        st = self.poller.status_of(self.list[0]["id"])
        self.assertEqual(st["state"], "ok")
        self.assertEqual(st["ntp"]["error"], "keine NTP-Antwort (UDP-Port 123)")
        self.poller.measurer = mock.Mock(side_effect=RuntimeError("kaputt"))
        self.step()
        self.assertEqual(self.poller.status_of(self.list[0]["id"])["ntp"]["error"], "Messung fehlgeschlagen")
        self.assertEqual(self.events, [])

    def test_unreachable_after_confirm_once_and_resolved_once(self):
        pid = self.list[0]["id"]
        self.step()
        self.failing[0] = True
        self.step()
        self.assertEqual(self.events, [])               # ein Fehlschlag ist noch kein Ereignis
        self.step(5)
        self.assertEqual(len(self.events), 1)
        kind, level, title, data, source = self.events[0]
        self.assertEqual((kind, level, source), ("peer", "warn", "federation"))
        self.assertEqual(title, "Mein Server p1 nicht erreichbar")
        self.assertEqual(data, {"subject": f"{pid}:down", "peer": pid, "resolves": False})
        self.assertTrue(self.poller.alarm_state(pid)["down"])
        self.failing[0] = False
        self.step(3)
        self.assertEqual(len(self.events), 2)
        self.assertEqual(self.events[1][1:3], ("info", "Mein Server p1 wieder erreichbar"))
        self.assertTrue(self.events[1][3]["resolves"])
        for event in self.events:
            self.assertNotIn("Ferienhaus", json.dumps(event, ensure_ascii=False))
            self.assertNotIn("192.168", json.dumps(event))

    def titles(self):
        return [e[2].replace("Mein Server ", "") for e in self.events]

    def test_key_or_data_errors_have_their_own_title(self):
        pid = self.list[0]["id"]
        self.poller.fetcher = mock.Mock(side_effect=peers.FetchError("Gegenstelle lehnt den Schlüssel ab (HTTP 401)"))
        self.step()
        self.assertEqual(self.events, [])
        self.step(3)
        self.assertEqual(self.titles(), ["p1 lehnt den Schlüssel ab"])
        self.assertEqual(self.events[0][3]["subject"], f"{pid}:down")
        self.poller.fetcher = fetch_ok()
        self.step()
        self.assertEqual(self.titles()[-1], "p1 nimmt den Schlüssel wieder an")
        self.assertFalse(self.poller.alarm_state(pid)["down"])

    def test_back_but_key_rejected_closes_unreachable(self):
        pid = self.list[0]["id"]
        self.step()
        self.failing[0] = True
        self.step(2)
        self.failing[0] = False
        self.poller.fetcher = mock.Mock(side_effect=peers.FetchError("Gegenstelle lehnt den Schlüssel ab (HTTP 403)"))
        self.step()
        self.assertEqual(self.titles(), ["p1 nicht erreichbar", "p1 wieder erreichbar, lehnt aber den Schlüssel ab"])
        self.assertTrue(self.events[1][3]["resolves"])
        self.assertFalse(self.poller.alarm_state(pid)["down"])
        self.step(2)
        self.assertEqual(self.titles()[2:], ["p1 lehnt den Schlüssel ab"])
        self.poller.fetcher = mock.Mock(side_effect=peers.FetchError("Gegenstelle antwortet mit HTTP 502"))
        self.step(2)
        self.assertEqual(self.titles()[3:], ["p1: Meldung Schlüssel abgelehnt beendet – jetzt unerwartete Antwort",
                                             "p1 antwortet nicht wie erwartet"])
        self.poller.fetcher = fetch_ok()
        self.step()
        self.assertEqual(self.titles()[5:], ["p1 antwortet wieder wie erwartet"])
        opened = sum(1 for e in self.events if not e[3]["resolves"])
        closed = sum(1 for e in self.events if e[3]["resolves"])
        self.assertEqual(opened, closed)                 # jede Meldung genau einmal behoben
        self.assertEqual({e[3]["subject"] for e in self.events}, {f"{pid}:down"})

    def test_mixed_failures_count_per_kind(self):
        errors = iter(["Ziel nicht erreichbar oder nicht erlaubt – Adresse und Port prüfen",
                       "Gegenstelle lehnt den Schlüssel ab (HTTP 401)"] * 3)

        def fetcher(url, key, peer=None):
            raise peers.FetchError(next(errors))
        self.poller.fetcher = fetcher
        self.step(6)
        self.assertEqual(self.events, [])                # abwechselnd: nie zweimal dieselbe Art in Folge

    def test_rounds_without_measurement_break_the_streak(self):
        self.offset[0] = 0.005
        self.step()
        self.poller.measurer = mock.Mock(side_effect=peers.MeasureError("keine NTP-Antwort (UDP-Port 123)"))
        self.step(5)
        self.poller.measurer = lambda url, address=None: {"offset_s": 0.005, "rtt_s": 0.001, "stratum": 2}
        self.step()
        self.assertEqual(self.events, [])
        self.failing[0] = True                           # auch ein Ausfall der Abfrage unterbricht die Folge
        self.step()
        self.failing[0] = False
        self.step()
        self.assertEqual([e for e in self.events if e[3]["subject"].endswith(":offset")], [])
        self.step()
        self.assertEqual(self.titles()[-1], "p1: Abweichung über Toleranz (+5 ms, Toleranz 1 ms)")

    def test_clock_thirty_days_ahead_alarms(self):
        self.offset[0] = 30 * 86400.0
        self.step(2)
        self.assertEqual(self.titles(), ["p1: Abweichung über Toleranz (+30 Tage, Toleranz 1 ms)"])
        self.offset[0] = -2.5
        self.step(2)
        self.assertEqual(len(self.events), 1)            # bleibt offen, kein zweiter Alarm

    def test_unsynced_peer_alarms_and_keeps_open_alarm(self):
        pid = self.list[0]["id"]
        self.offset[0] = 0.005
        self.step(2)
        self.assertEqual(len(self.events), 1)
        self.poller.measurer = mock.Mock(side_effect=peers.UnsyncedError(peers.UNSYNCED_TEXT))
        self.step(5)
        self.assertEqual(len(self.events), 1)            # weiterhin schlecht: offen, kein neues Ereignis
        self.assertTrue(self.poller.alarm_state(pid)["off"])
        st = self.poller.status_of(pid)["ntp"]
        self.assertTrue(st["unsynced"])
        self.assertEqual(st["stratum"], 0)
        self.poller.measurer = lambda url, address=None: {"offset_s": 0.0001, "rtt_s": 0.001, "stratum": 2}
        self.step(2)
        self.assertEqual(self.titles()[-1], "p1: Abweichung wieder innerhalb der Toleranz (1 ms)")

    def test_unsynced_from_the_start_alarms(self):
        self.poller.measurer = mock.Mock(side_effect=peers.UnsyncedError(peers.UNSYNCED_TEXT))
        self.step()
        self.assertEqual(self.events, [])
        self.step()
        self.assertEqual(self.titles(), ["p1 hat keine gültige Zeit"])
        self.assertEqual(self.events[0][3]["subject"], f"{self.list[0]['id']}:offset")

    def test_offset_over_tolerance_and_back(self):
        pid = self.list[0]["id"]
        self.offset[0] = 0.005
        self.step()
        self.assertEqual(self.events, [])
        self.step(4)
        self.assertEqual(len(self.events), 1)
        kind, level, title, data, _source = self.events[0]
        self.assertEqual((kind, level), ("peer", "warn"))
        self.assertEqual(title, "Mein Server p1: Abweichung über Toleranz (+5 ms, Toleranz 1 ms)")
        self.assertEqual(data["subject"], f"{pid}:offset")
        self.offset[0] = -0.0002
        self.step()
        self.assertEqual(len(self.events), 1)
        self.step(3)
        self.assertEqual(len(self.events), 2)
        self.assertEqual(self.events[1][1:3], ("info", "Mein Server p1: Abweichung wieder innerhalb der Toleranz (1 ms)"))

    def test_flapping_single_values_do_not_alarm(self):
        for value in (0.005, 0.0, 0.005, 0.0, 0.005, 0.0):
            self.offset[0] = value
            self.step()
        self.assertEqual(self.events, [])

    def test_tolerance_per_peer(self):
        self.list = [peer(1, tolerance=10.0)]
        self.offset[0] = 0.005
        self.step(4)
        self.assertEqual(self.events, [])

    def test_unreachable_does_not_close_offset_alarm(self):
        self.offset[0] = 0.005
        self.step(2)
        self.failing[0] = True
        self.step(2)
        self.assertEqual([e[2].replace("Mein Server ", "") for e in self.events],
                         ["p1: Abweichung über Toleranz (+5 ms, Toleranz 1 ms)", "p1 nicht erreichbar"])
        self.assertTrue(self.poller.alarm_state(self.list[0]["id"])["off"])

    def test_forget_and_reset_close_alarms_quietly(self):
        pid = self.list[0]["id"]
        self.failing[0] = True
        self.step(2)
        self.assertEqual(len(self.events), 1)
        self.poller.reset(pid)
        self.assertEqual(len(self.events), 2)
        self.assertEqual(self.events[1][3], {"subject": f"{pid}:down", "peer": pid, "resolves": True, "notify": False})
        self.assertIn("beendet – Eintrag geändert", self.events[1][2])
        self.poller.forget(pid)
        self.assertEqual(len(self.events), 2)            # nichts mehr offen
        self.assertEqual(self.poller.history_of(pid), [])

    def test_retune_keeps_history_and_rechecks(self):
        pid = self.list[0]["id"]
        self.offset[0] = 0.005
        self.step(2)
        self.assertEqual(len(self.events), 1)
        self.list = [peer(1, tolerance=10.0)]
        self.poller.retune(pid)
        self.assertEqual(len(self.poller.history_of(pid)), 2)
        self.now[0] += peers.QUICK_GAP
        self.step(2)
        self.assertEqual(self.events[-1][1], "info")
        self.assertIn("innerhalb der Toleranz (10 ms)", self.events[-1][2])

    def test_history_24h_in_memory_and_downsampled(self):
        pid = self.list[0]["id"]
        for n in range(1600):
            self.offset[0] = 0.0001 if n != 700 else 0.003
            self.failing[0] = n == 900
            self.poller.tick()
            self.now[0] += peers.INTERVAL
        with self.poller.lock:
            raw = list(self.poller.history[pid])
        self.assertLessEqual(raw[-1][0] - raw[0][0], peers.HISTORY_SECONDS)
        self.assertGreater(len(raw), 1400)
        self.assertIn(None, [v for _t, v in raw])        # Fehlschlag als Lücke
        thin = self.poller.history_of(pid)
        self.assertEqual(len(thin), peers.HISTORY_POINTS)
        self.assertIn(0.003, [v for _t, v in thin])      # Ausreißer bleibt sichtbar
        self.assertTrue(all(isinstance(t, int) for t, _v in thin))

    def test_history_survives_wall_clock_jumps(self):
        pid = self.list[0]["id"]
        wall = [2_000_000_000.0]
        self.poller.wall = lambda: wall[0] + self.now[0]
        self.step(2)
        wall[0] = 1_700_000_000.0                        # Rücksprung (erster Sync nach falscher RTC)
        self.step(2)
        times = [t for t, _v in self.poller.history_of(pid)]
        self.assertEqual(len(times), 4)
        self.assertEqual(times, sorted(times))
        self.assertLessEqual(times[-1], round(self.poller.wall()))
        self.assertGreater(times[0], self.poller.wall() - 3600)
        wall[0] = 2_100_000_000.0                        # Vorsprung: Verlauf bleibt
        self.step()
        times = [t for t, _v in self.poller.history_of(pid)]
        self.assertEqual(len(times), 5)
        self.assertEqual(times, sorted(times))
        self.assertGreater(times[0], self.poller.wall() - 3600)


class NotificationTest(unittest.TestCase):
    """Acceptance: Gegenstelle B fällt aus → nach CONFIRM genau ein Ereignis und genau eine Benachrichtigung;
    B wieder da → „behoben“. Echte HTTP-Abfrage, echte NTP-Abfrage, echtes Ereignisprotokoll, echter Router."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(settings, "DATA_DIR", self.tmp.name),
                        mock.patch.dict(os.environ, LOOPBACK)]
        for p in self.patches:
            p.start()
        events._STATE["ready_for"] = None

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        store.close_all()
        events._STATE["ready_for"] = None
        self.tmp.cleanup()

    def test_peer_down_one_event_one_notification_then_resolved(self):
        router = notify.ChannelRouter({"kinds": [], "min_level": "warn", "debounce_min": 15, "resolved": True})
        messages = []

        def emit(*args):
            before = events.max_id()
            events.emit(*args)
            for event in events.after_id(before):
                messages.extend(router.offer(event))

        now = [1000.0]
        with FakeNtp(offset=0.005) as ntp, mock.patch.dict(os.environ, {peers.NTP_PORT_ENV: str(ntp.port)}):
            fake = FakePeer().__enter__()
            port = fake.port
            entry = peer(2, url=f"http://127.0.0.1:{port}", slot=1)
            poller = peers.Poller(load=lambda: [entry], clock=lambda: now[0], measurer=peers.measure, emit=emit)

            def step(n=1):
                for _ in range(n):
                    poller.tick()
                    now[0] += peers.INTERVAL * 8      # über die Rückstellung nach Fehlern hinweg

            step()
            st = poller.status_of(entry["id"])
            self.assertEqual(st["state"], "ok")
            self.assertAlmostEqual(st["ntp"]["offset_s"], 0.005, delta=0.002)
            step()   # zweite Messung mit +5 ms bei 1 ms Toleranz → Abweichungsereignis
            offset_events = [e for e in events.query() if e["data"].get("subject") == f"{entry['id']}:offset"]
            self.assertEqual(len(offset_events), 1)
            self.assertEqual(offset_events[0]["level"], "warn")
            fake.__exit__()                            # B stoppen
            step(6)
            down = [e for e in events.query() if e["data"].get("subject") == f"{entry['id']}:down"]
            self.assertEqual(len(down), 1)
            self.assertEqual(down[0]["title"], "Mein Server p1 nicht erreichbar")
            self.assertEqual([m["title"] for m in messages if m["title"].endswith("nicht erreichbar")],
                             ["Mein Server p1 nicht erreichbar"])
            with FakePeer(port=port):                  # B wieder starten (gleicher Port)
                step()
        down = [e for e in events.query() if e["data"].get("subject") == f"{entry['id']}:down"]
        self.assertEqual([e["level"] for e in sorted(down, key=lambda e: e["id"])], ["warn", "info"])
        resolved = [m for m in messages if m.get("resolved")]
        self.assertEqual(len(resolved), 1)
        self.assertTrue(resolved[0]["title"].startswith("Mein Server p1 wieder erreichbar – Dauer"))
        # Was hinausginge: nur Pseudonym, kein Name, keine Adresse
        for message in messages:
            out = egress.notify_message(message)
            text = json.dumps(out, ensure_ascii=False)
            self.assertNotIn("127.0.0.1", text)
            self.assertNotIn("Ferienhaus", text)
            self.assertIn("p1", out["title"])

    def test_kinds_registered(self):
        self.assertIn("peer", events.KINDS)
        self.assertIn("peer", notify.RESOLVING_KINDS)
        self.assertEqual(notify.KIND_LABELS["peer"], "Meine Server")
        self.assertEqual(notify.KIND_PAGES["peer"], "system/instanzen")


class StoreSlotsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(settings, "DATA_DIR", self.tmp.name),
                        mock.patch.object(settings, "SETTINGS_FILE", os.path.join(self.tmp.name, "settings.json")),
                        mock.patch.object(peers, "POLLER", None),
                        mock.patch.object(peers, "_THREAD", None),
                        mock.patch.object(peers, "ensure_running", return_value=False),
                        mock.patch.object(peers, "_STOP", threading.Event())]
        for p in self.patches:
            p.start()
        peers._READY["db"] = None

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        store.close_all()
        peers._READY["db"] = None
        self.tmp.cleanup()

    def test_stable_slots_and_tolerance(self):
        a = peers.save_peer({"name": "A", "url": "http://192.168.1.20:8080", "key": KEY})
        b = peers.save_peer({"name": "B", "url": "http://192.168.1.21:8080", "key": KEY, "tolerance_ms": "2,5"})
        self.assertEqual((a["alias"], b["alias"]), ("p1", "p2"))
        self.assertEqual((a["tolerance_ms"], b["tolerance_ms"]), (1.0, 2.5))
        peers.save_peer({"id": b["id"], "tolerance_ms": 4})
        self.assertEqual(peers.list_raw()[1]["tolerance_ms"], 4.0)
        with self.assertRaises(peers.PeerError):
            peers.save_peer({"id": b["id"], "tolerance_ms": -3})
        peers.delete_peer(a["id"])
        c = peers.save_peer({"name": "C", "url": "http://192.168.1.22:8080", "key": KEY})
        self.assertEqual(c["alias"], "p1")             # kleinster freier Platz
        self.assertEqual(peers.public(peers.list_raw()[0])["alias"], "p2")   # B behält sein Pseudonym

    def test_rows_without_slot_get_one(self):
        peers.save_peer({"name": "A", "url": "http://192.168.1.20:8080", "key": KEY})
        peers.save_peer({"name": "B", "url": "http://192.168.1.21:8080", "key": KEY})
        store.execute("UPDATE federation_peers SET slot=NULL")
        peers._READY["db"] = None
        self.assertEqual(sorted(peers.alias(p) for p in peers.list_raw()), ["p1", "p2"])

    def test_metrics_only_pseudonyms(self):
        entry = peers.save_peer({"name": "Ferienhaus Keller", "url": "http://192.168.1.20:8080", "key": KEY})
        poller = peers.poller()
        poller.fetcher = fetch_ok()
        poller.measurer = lambda url, address=None: {"offset_s": 0.0021, "rtt_s": 0.001, "stratum": 2}
        poller.emit = lambda *a: None
        poller.poke(entry["id"])
        poller.tick()
        rows = opsmetrics.federation_rows(peers.metrics_info())
        self.assertEqual([(r[0], r[1], r[4]) for r in rows],
                         [("ntpgui_federation_peer_up", 1, '{peer="p1"}'),
                          ("ntpgui_federation_peer_offset_seconds", 0.0021, '{peer="p1"}')])
        text = json.dumps(rows, ensure_ascii=False)
        for secret in ("Ferienhaus", "Keller", "192.168", "8080", entry["id"], KEY):
            self.assertNotIn(secret, text)
        # fremde Labels fallen weg, Fehler zählt als 0
        self.assertEqual(opsmetrics.federation_rows([{"alias": "Keller", "state": "ok"}]), [])
        self.assertEqual(opsmetrics.federation_rows([{"alias": "p3", "state": "error", "offset_s": 1.0}]),
                         [("ntpgui_federation_peer_up", 0, opsmetrics.federation_rows(
                             [{"alias": "p3", "state": "error"}])[0][2], "gauge", '{peer="p3"}')])
        self.assertEqual(opsmetrics.federation_rows([{"alias": "p4", "state": "pending"}]), [])

    def test_no_ntp_query_without_entry(self):
        with NoNetwork() as net:
            self.assertEqual(peers.poller().tick(), 0)
            self.assertEqual(peers.metrics_info(), [])
            self.assertEqual(opsmetrics.federation_rows(peers.metrics_info()), [])
        self.assertEqual(net.calls, [])

    def test_api_payload_carries_crosscheck_fields(self):
        payload = peers.api_payload()
        self.assertEqual(payload["tolerance_default_ms"], 1.0)
        self.assertEqual(payload["confirm"], 2)
        self.assertEqual(payload["history_hours"], 24)
        peers.save_peer({"name": "A", "url": "http://192.168.1.20:8080", "key": KEY})
        entry = peers.api_payload()["peers"][0]
        self.assertEqual(entry["history"], [])
        self.assertIsNone(entry["status"]["ntp"])


class NotifyFilterTest(unittest.TestCase):
    def test_titles_pass_the_notification_filter_unchanged(self):
        for title in ("Mein Server p1 nicht erreichbar",
                      "Mein Server p1 lehnt den Schlüssel ab",
                      "Mein Server p1 antwortet nicht wie erwartet",
                      "Mein Server p1 wieder erreichbar, lehnt aber den Schlüssel ab",
                      "Mein Server p1: Meldung Schlüssel abgelehnt beendet – jetzt nicht erreichbar",
                      "Mein Server p1 hat keine gültige Zeit",
                      "Mein Server p1: Abweichung über Toleranz (+30 Tage, Toleranz 1 ms)",
                      "Mein Server p12: Abweichung über Toleranz (+5,02 ms, Toleranz 1 ms)",
                      "Mein Server p3: Abweichung wieder innerhalb der Toleranz (0,25 ms)"):
            out = egress.notify_message({"title": title, "kind": "peer", "level": "warn"})
            self.assertEqual(out["title"], title)
            self.assertEqual(out["kind"], "peer")


class SocketGuardTest(unittest.TestCase):
    def test_resolver_has_deadline(self):
        gate = threading.Event()

        def slow(*args, **kwargs):
            gate.wait(2)
            return []
        with mock.patch.object(socket, "getaddrinfo", side_effect=slow):
            start = time.monotonic()
            with self.assertRaises(peers.MeasureError):
                peers._resolve("zeit.fritz.box", 0.2)
            self.assertLess(time.monotonic() - start, 1.5)
        gate.set()


if __name__ == "__main__":
    unittest.main()
