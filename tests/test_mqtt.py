"""MQTT an den eigenen Broker (mqtt.py) und Zweck „mqtt“ im Filter (egress.py).

Geprüft mit einem Test-Broker im Testprozess (tests/_mqtt_broker.py): Form von CONNECT (clean session, Last
Will „offline“ retained, zufällige Client-ID, Benutzer/Passwort), Zustand retained und schema-gleich zum
Kurzzustand, Ereignisse und Discovery nur mit Schalter, Zielschutz (mqtt:// nur im eigenen Netz, gesperrte
Adressen auch nach der Namensauflösung), saubere Fehlercodes bei Unsinn, zu großen Paketen, Ablehnung und
fehlendem Broker, Backoff ohne Hängen, „aus“ ohne Thread und ohne Verbindung, das Passwort als Geheimnis und
die Route „Verbindung testen“ am echten HTTP-Handler.
"""

import base64
import contextlib
import http.client
import io
import json
import os
import random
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
from _mqtt_broker import TestBroker  # noqa: E402
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402

import apikeys  # noqa: E402
import backup  # noqa: E402
import chrony  # noqa: E402
import diagnostics  # noqa: E402
import egress  # noqa: E402
import mqtt  # noqa: E402
import opsmetrics  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import summary  # noqa: E402
import thermal  # noqa: E402

LOOPBACK = {"OUTBOUND_TARGETS": "loopback"}
PASSWORD = "Pw-mqtt-7Hq2xZ"

SUMMARY = summary.build({"synchronised": True, "stratum": 1, "system_time_offset": 2.5e-06,
                         "root_delay": 1e-05, "root_dispersion": 3e-05, "ref_name": "GPS"},
                        [], {"gps_enable": True}, {"enabled": True, "mode": 3}, {"holdover": False},
                        "1.15.0", 1_790_000_000, lambda ref: "GPS")

METRICS = {"clients": 14, "requests_per_min": 22.4, "cpu_temp_c": 47.3, "sources_reachable": 5, "sources_used": 3,
           "frequency_ppm": -11.482}
STATE = {**SUMMARY, **METRICS}


class NoNetwork:
    """Socket-Attrappe: jeder Versuch einer Verbindung oder DNS-Abfrage wird gezählt und abgelehnt."""

    def __init__(self):
        self.calls = []

    def _deny(self, name):
        def fn(*args, **kwargs):
            self.calls.append(name)
            raise OSError("Netz in diesem Test verboten")
        return fn

    def __enter__(self):
        self.patches = [mock.patch.object(socket, "socket", side_effect=self._deny("socket")),
                        mock.patch.object(socket, "create_connection", side_effect=self._deny("create_connection")),
                        mock.patch.object(socket, "getaddrinfo", side_effect=self._deny("getaddrinfo"))]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def make_publisher(cfg, *, timeout=2.0, events=None, clock=None, version="1.15.0", metrics=None, flags=None):
    """Publisher mit festem Zustand und ohne Datenbank; Ereignisse aus der Liste events."""
    rows = events if events is not None else []

    def after(last_id, limit):
        return [r for r in rows if r["id"] > last_id][:limit]

    def opener(config, client_id, will=True):
        return mqtt.Connection.open(config, client_id, will, timeout=timeout)
    kwargs = {"clock": clock} if clock else {}
    return mqtt.Publisher(lambda: dict(cfg), lambda: dict(SUMMARY), version, opener=opener,
                          events_after=after, events_max=lambda: max([r["id"] for r in rows] or [0]),
                          known=lambda: ([], {}), metrics=metrics or (lambda: dict(METRICS)), flags=flags,
                          **kwargs)


def base_cfg(broker, **extra):
    cfg = {"enable": True, "url": broker.url(), "user": "", "password": "", "prefix": "ntp-gui", "interval": 60,
           "events": False, "discovery": False, "ca_file": ""}
    cfg.update(extra)
    return cfg


class PacketTest(unittest.TestCase):
    def test_remaining_length(self):
        for n, raw in ((0, b"\x00"), (127, b"\x7f"), (128, b"\x80\x01"), (16383, b"\xff\x7f"),
                       (16384, b"\x80\x80\x01")):
            self.assertEqual(mqtt.remaining_length(n), raw)

    def test_connect_flags(self):
        packet = mqtt.connect_packet("ntp-gui-abc", 60, "u", "p", "ntp-gui/availability", b"offline")
        self.assertEqual(packet[0], 0x10)
        flags = packet[2 + 2 + 4 + 1]   # Kopf, Länge, "MQTT", Level
        self.assertEqual(flags, 0x02 | 0x04 | 0x08 | 0x20 | 0x80 | 0x40)
        # Passwort ohne Benutzer gibt es in 3.1.1 nicht
        lone = mqtt.connect_packet("x", 60, "", "p")
        self.assertEqual(lone[2 + 2 + 4 + 1], 0x02)
        self.assertNotIn(b"p\x00", lone[-3:])

    def test_publish_refuses_wildcards(self):
        for topic in ("a/+", "a/#", ""):
            with self.assertRaises(ValueError):
                mqtt.publish_packet(topic, b"x")

    def test_read_packet_limits(self):
        def reader(data):
            buf = io.BytesIO(data)
            return lambda n: buf.read(n)
        with self.assertRaises(mqtt.MqttError) as ctx:
            mqtt.read_packet(reader(b"\x20\xff\xff\xff\xff\x01"))
        self.assertEqual(ctx.exception.code, "protocol")
        with self.assertRaises(mqtt.MqttError) as ctx:
            mqtt.read_packet(reader(b"\x20\x80\x01" + b"x" * 128))
        self.assertEqual(ctx.exception.code, "too_large")
        self.assertEqual(mqtt.read_packet(reader(b"\x20\x02\x00\x00")), (0x20, b"\x00\x00"))

    def test_timeout_for_whole_packet(self):
        """Ein Broker, der Byte für Byte knapp unter der Frist schickt, hält einen Lesevorgang nicht länger offen
        als die Frist für das ganze Paket."""
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        stop = threading.Event()

        def trickle():
            for byte in (0x20, 0x82, 0x80, 0x80, 0x00):
                if stop.wait(0.3):
                    return
                try:
                    b.sendall(bytes([byte]))
                except OSError:
                    return
        thread = threading.Thread(target=trickle, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(stop.set)
        conn = mqtt.Connection(a, timeout=0.5)
        started = time.monotonic()
        with self.assertRaises(mqtt.MqttError) as ctx:
            conn.read()
        self.assertEqual(ctx.exception.code, "timeout")
        self.assertLess(time.monotonic() - started, 0.9)

    def test_connack_codes(self):
        mqtt.check_connack(0x20, b"\x00\x00")
        for body, code in ((b"\x00\x05", "auth"), (b"\x00\x04", "auth"), (b"\x00\x02", "refused"),
                           (b"\x00\x09", "protocol"), (b"\x01\x00", "protocol")):
            with self.assertRaises(mqtt.MqttError) as ctx:
                mqtt.check_connack(0x20, body)
            self.assertEqual(ctx.exception.code, code)
        with self.assertRaises(mqtt.MqttError):
            mqtt.check_connack(0x30, b"\x00\x00")

    def test_error_texts_name_no_target(self):
        for code, text in mqtt.ERRORS.items():
            self.assertNotRegex(text, r"\d+\.\d+\.\d+\.\d+")
            self.assertEqual(str(mqtt.MqttError(code)), text)


class ValidateTest(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(mqtt.validate_url(""), "")
        self.assertEqual(mqtt.validate_url(" mqtts://broker.lan:8883 "), "mqtts://broker.lan:8883")
        self.assertEqual(mqtt.validate_url("mqtt://192.168.1.10"), "mqtt://192.168.1.10")
        self.assertEqual(mqtt.validate_url("mqtts://203.0.113.10"), "mqtts://203.0.113.10")
        for bad in ("mqtt://8.8.8.8", "mqtt://8.8.4.4:1883", "mqtts://169.254.169.254",
                    "mqtt://169.254.169.254", "mqtts://[fe80::1]", "mqtts://0.0.0.0", "mqtts://127.0.0.1",
                    "mqtts://user:pw@broker.lan", "mqtts://broker.lan/pfad", "mqtts://broker.lan?x=1",
                    "http://broker.lan", "ws://broker.lan", "mqtts://", "mqtts://bro ker.lan",
                    "mqtts://broker.lan:99999", "mqtts://broker.lan:0", "mqtts://exa_mple.lan"):
            with self.subTest(url=bad), self.assertRaises(ValueError):
                mqtt.validate_url(bad)

    def test_loopback_only_with_setting(self):
        with mock.patch.dict(os.environ, LOOPBACK):
            self.assertEqual(mqtt.validate_url("mqtt://127.0.0.1:1883"), "mqtt://127.0.0.1:1883")

    def test_prefix(self):
        self.assertEqual(mqtt.validate_prefix(""), "ntp-gui")
        self.assertEqual(mqtt.validate_prefix("haus/zeit_server-1"), "haus/zeit_server-1")
        for bad in ("a/+", "+", "#", "a/#", "a/+/b", "/a", "a/", "a//b", "$SYS", "a b", "ä", "a.b",
                    "a/b/c/d/e", "x" * 33):
            with self.subTest(prefix=bad), self.assertRaises(ValueError):
                mqtt.validate_prefix(bad)

    def test_ca_name(self):
        self.assertEqual(mqtt.validate_ca_name("mqtt-ca.pem"), "mqtt-ca.pem")
        for bad in ("../ca.pem", "/etc/ssl/ca.pem", "a/b.pem", ".hidden", "a..pem"):
            with self.subTest(name=bad), self.assertRaises(ValueError):
                mqtt.validate_ca_name(bad)

    def test_settings_reject(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(settings, "DATA_DIR", tmp.name), \
                mock.patch.object(settings, "SETTINGS_FILE", os.path.join(tmp.name, "settings.json")):
            for changes in ({"mqtt_prefix": "a/+"}, {"mqtt_prefix": "a/#"}, {"mqtt_url": "mqtt://8.8.8.8"},
                            {"mqtt_url": "mqtts://169.254.169.254"}, {"mqtt_interval": 5},
                            {"mqtt_password": "a\nb"}):
                with self.subTest(changes=changes), self.assertRaises(settings.ValidationError):
                    settings.save(changes)
            self.assertEqual(settings.values()["mqtt_enable"], False)   # Standard aus
            self.assertEqual(settings.values()["mqtt_interval"], 60)
            self.assertEqual(settings.values()["mqtt_prefix"], "ntp-gui")
            self.assertFalse(settings.values()["mqtt_events"])
            self.assertFalse(settings.values()["mqtt_discovery"])


class ResolveTest(unittest.TestCase):
    """Zielprüfung NACH der Namensauflösung."""

    @staticmethod
    def infos(*addrs):
        return lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addrs]

    def test_plain_only_to_own_network(self):
        with self.assertRaises(mqtt.MqttError) as ctx:
            mqtt.resolve("mqtt", "broker.example", 1883, {}, self.infos("8.8.8.8"))
        self.assertEqual(ctx.exception.code, "blocked")
        self.assertEqual(mqtt.resolve("mqtt", "broker.lan", 1883, {}, self.infos("192.168.1.5")),
                         [(socket.AF_INET, ("192.168.1.5", 1883))])
        # Gemischt: die öffentliche Adresse fällt weg
        self.assertEqual(len(mqtt.resolve("mqtt", "b.lan", 1883, {}, self.infos("8.8.8.8", "10.0.0.2"))), 1)

    def test_metadata_never(self):
        for scheme in ("mqtt", "mqtts"):
            with self.assertRaises(mqtt.MqttError) as ctx:
                mqtt.resolve(scheme, "meta.example", 8883, {}, self.infos("169.254.169.254"))
            self.assertEqual(ctx.exception.code, "blocked")

    def test_loopback_only_with_env(self):
        with self.assertRaises(mqtt.MqttError):
            mqtt.resolve("mqtt", "localhost", 1883, {}, self.infos("127.0.0.1"))
        self.assertTrue(mqtt.resolve("mqtt", "localhost", 1883, LOOPBACK, self.infos("127.0.0.1")))

    def test_tls_to_public_allowed(self):
        self.assertTrue(mqtt.resolve("mqtts", "broker.example", 8883, {}, self.infos("8.8.8.8")))

    def test_dns_error_code(self):
        def fail(*a, **k):
            raise socket.gaierror("nope")
        with self.assertRaises(mqtt.MqttError) as ctx:
            mqtt.resolve("mqtts", "nicht-da.example", 8883, {}, fail)
        self.assertEqual(ctx.exception.code, "dns")

    def test_blocked_name_makes_no_connection(self):
        pub = mqtt.Publisher(lambda: {"enable": True, "url": "mqtts://meta.example", "prefix": "ntp-gui"},
                             lambda: dict(SUMMARY))
        with mock.patch.object(socket, "getaddrinfo", self.infos("169.254.169.254")), \
                mock.patch.object(socket, "socket", side_effect=AssertionError("keine Verbindung erwartet")):
            self.assertFalse(pub.tick())
        self.assertEqual(pub.status()["error"], "blocked")


class EgressTest(unittest.TestCase):
    def test_purpose_and_fields(self):
        self.assertIn("mqtt", egress.PURPOSES)
        self.assertEqual(egress.MQTT_STATE_FIELDS, summary.FIELDS)
        self.assertEqual(egress.MQTT_EVENT_FIELDS, ("kind", "level", "text", "time"))

    def test_state_only_allowlist(self):
        self.assertEqual(json.loads(egress.mqtt_state(SUMMARY)), SUMMARY)
        with self.assertRaises(egress.MqttRejected):
            egress.mqtt_state(dict(SUMMARY, lat=52.5))
        with self.assertRaises(egress.MqttRejected):
            egress.mqtt_state(dict(SUMMARY, title={"a": 1}))

    def test_large_offsets_are_coarse(self):
        data = json.loads(egress.mqtt_state(dict(SUMMARY, offset_s=12.3456789, error_bound_s=45.1234567)))
        self.assertEqual((data["offset_s"], data["error_bound_s"]), (12.35, 45.12))

    def test_metrics_fixed_list(self):
        """Neue Messwerte brauchen eine bewusste Entscheidung – nie Satelliten, Position, Adressen oder Namen."""
        self.assertEqual(tuple(egress.MQTT_METRICS), ("clients", "requests_per_min", "cpu_temp_c",
                                                      "sources_reachable", "sources_used", "frequency_ppm"))
        self.assertFalse(set(egress.MQTT_METRICS) & {*summary.FIELDS, *summary.PEER_FIELDS})
        self.assertEqual(json.loads(egress.mqtt_state(STATE)), STATE)
        gaps = {**SUMMARY, **dict.fromkeys(METRICS)}
        self.assertEqual(json.loads(egress.mqtt_state(gaps)), gaps)
        for bad in ({"satellites": 9}, {"satellites_used": 9}, {"temp_c": 20.0}, {"hdop": 1.0}, {"sources": 3},
                    {"clients": "192.168.1.20"}, {"clients": ["192.168.1.20"]}, {"clients": 3.5}, {"clients": -1},
                    {"clients": True}, {"sources_used": "ptbtime1.ptb.de"}, {"cpu_temp_c": "28-0123456789ab"},
                    {"cpu_temp_c": 900.0}, {"frequency_ppm": float("nan")}, {"requests_per_min": float("inf")}):
            with self.subTest(bad=bad), self.assertRaises(egress.MqttRejected):
                egress.mqtt_state({**STATE, **bad})

    def test_flags_only_yes_no_or_unknown(self):
        self.assertEqual(egress.MQTT_FLAGS, ("ready", "problem", "update_available"))
        self.assertFalse(set(egress.MQTT_FLAGS) & {*summary.FIELDS, *egress.MQTT_METRICS})
        good = {**STATE, "ready": True, "problem": False, "update_available": None}
        self.assertEqual(json.loads(egress.mqtt_state(good)), good)
        for bad in ("true", "", "192.0.2.7", 0, 1, 1.0, [], {}):
            for key in egress.MQTT_FLAGS:
                with self.subTest(key=key, bad=bad), self.assertRaises(egress.MqttRejected):
                    egress.mqtt_state({**STATE, key: bad})

    def test_docs_name_every_metric_and_no_satellites(self):
        docs = Path(__file__).resolve().parents[1] / "docs" / "integrationen"
        text = (docs / "mqtt.md").read_text(encoding="utf-8")
        for key in (*egress.MQTT_METRICS, *egress.MQTT_FLAGS):
            self.assertIn(f"| `{key}` |", text)
        rest = (docs / "home-assistant.md").read_text(encoding="utf-8")
        for secret in ("satellites", "ref_name", "value_json.gps.lat", "address"):
            self.assertNotIn(secret, rest)

    def test_metrics_never_look_like_coordinates(self):
        """Kein erlaubter Wert darf den Filter auslösen – sonst fiele der Zustand gerade bei Last oder Drift aus."""
        rng = random.Random(118)
        for _ in range(400):
            state = {**SUMMARY, "offset_s": round(rng.uniform(-90, 90) * 10 ** -rng.randint(0, 8), 7),
                     "error_bound_s": round(rng.uniform(0, 180) * 10 ** -rng.randint(0, 8), 7),
                     "clients": rng.randint(0, 300), "requests_per_min": rng.uniform(0, 200),
                     "cpu_temp_c": rng.uniform(-40, 120), "sources_reachable": rng.randint(0, 20),
                     "sources_used": rng.randint(0, 20), "frequency_ppm": rng.uniform(-180, 180)}
            with self.subTest(state=state):
                egress.mqtt_state(state)

    def test_state_with_leak_rejected(self):
        with self.assertRaises(egress.MqttRejected) as ctx:
            egress.mqtt_state(dict(SUMMARY, title="52.52001, 13.40495"))
        self.assertTrue(ctx.exception.privacy)

    def test_event_filtered(self):
        data = json.loads(egress.mqtt_event({"id": 1, "t": 1790000000.7, "kind": "source", "level": "warn",
                                             "title": "Quelle 8.8.8.8 und zeit.meinhaus.example weg",
                                             "data": {"address": "192.168.1.20", "lat": 52.5}}))
        self.assertEqual(set(data), {"kind", "level", "text", "time"})
        self.assertEqual(data["time"], 1790000000)
        self.assertNotIn("8.8.8.8", data["text"])
        self.assertNotIn("meinhaus", data["text"])
        self.assertNotIn("192.168", json.dumps(data))
        own = json.loads(egress.mqtt_event({"t": 1, "kind": "clients", "level": "warn",
                                            "title": "Gerät wohnzimmer-tv antwortet nicht"},
                                           ["wohnzimmer-tv"], {"name": ["wohnzimmer-tv"]}))
        self.assertNotIn("wohnzimmer", own["text"])

    def test_discovery_allowlist(self):
        for _topic, config in mqtt.discovery_messages("ntp-gui", "1.15.0"):
            egress.mqtt_discovery(config)
        _topic, config = mqtt.discovery_messages("ntp-gui", "1.15.0")[0]
        with self.assertRaises(egress.MqttRejected):
            egress.mqtt_discovery(dict(config, json_attributes_topic="x"))
        with self.assertRaises(egress.MqttRejected):
            egress.mqtt_discovery(dict(config, device=dict(config["device"], connections=[["mac", "x"]])))
        for bad in ("ntp_gui_verdict", "light.ntp_gui_verdict", "sensor.meinhaus.example.org",
                    "sensor.sensor.ntp_gui_verdict", "sensor.ntp_gui_verdict\n", "sensor.", "sensor.ntp_gui_state", 1, None):
            with self.subTest(bad=bad), self.assertRaises(egress.MqttRejected):
                egress.mqtt_discovery(dict(config, default_entity_id=bad))
        with self.assertRaises(egress.MqttRejected):       # ohne object_id fehlt die geprüfte Vorlage
            egress.mqtt_discovery({k: v for k, v in config.items() if k != "object_id"})
        with self.assertRaises(egress.MqttRejected):       # der Rest der Nachricht wird weiter geprüft
            egress.mqtt_discovery(dict(config, name="Uhr zeit.meinhaus.example"))

    def test_discovery_entity_ids(self):
        """Alte (object_id) und neue (default_entity_id) Home-Assistant-Versionen bilden dieselbe entity_id. Thema und
        unique_id sind fest: Eine Änderung legte bei bestehenden Nutzern alles doppelt an."""
        for prefix, node in (("ntp-gui", "ntp_gui"), ("haus/zeit-server", "ntp_gui_haus_zeit_server")):
            messages = mqtt.discovery_messages(prefix, "1.15.0")
            self.assertEqual(len(messages), len(mqtt.DISCOVERY_SENSORS))
            for (component, field, *_rest), (topic, config) in zip(mqtt.DISCOVERY_SENSORS, messages):
                with self.subTest(prefix=prefix, field=field):
                    data = json.loads(egress.mqtt_discovery(config))
                    self.assertEqual(topic, f"homeassistant/{component}/{node}/{field}/config")
                    self.assertEqual(data["unique_id"], f"{node}_{field}")
                    self.assertEqual(data["object_id"], f"{node}_{field}")
                    self.assertEqual(data["default_entity_id"], f"{component}.{node}_{field}")

    def test_known_sensors_stay_byte_identical(self):
        path = Path(__file__).resolve().parent / "fixtures" / "mqtt-discovery-1.18.json"
        want = [tuple(row) for row in json.loads(path.read_text(encoding="utf-8"))]
        got = []
        for prefix in ("ntp-gui", "haus/zeit-server"):
            got += [(topic, egress.mqtt_discovery(config).decode("utf-8"))
                    for topic, config in mqtt.discovery_messages(prefix, "1.18.0")
                    if topic.split("/")[3] not in egress.MQTT_FLAGS]
        self.assertEqual(got, want)

    def test_flag_sensors(self):
        got = {t.split("/")[3]: c for t, c in mqtt.discovery_messages("ntp-gui", "1.19.0", set(egress.MQTT_FLAGS))}
        self.assertEqual({k: (c["name"], c.get("device_class")) for k, c in got.items()},
                         {"ready": ("Zeit bereit", None), "problem": ("Problem", "problem"),
                          "update_available": ("Update verfügbar", "update")})
        try:
            from jinja2.sandbox import SandboxedEnvironment
        except ImportError:
            SandboxedEnvironment = None
        for key, config in got.items():
            self.assertEqual(config["value_template"], f"{{{{ 'ON' if value_json['{key}'] == true else 'OFF' if "
                                                       f"value_json['{key}'] == false else 'None' }}}}")
            if SandboxedEnvironment:
                template = SandboxedEnvironment().from_string(config["value_template"])
                for value, want in ((True, "ON"), (False, "OFF"), (None, "None")):   # „None“ = unbekannt
                    self.assertEqual(template.render(value_json={key: value}), want)
                self.assertEqual(template.render(value_json={}), "None")

    def test_discovery_classes_and_units(self):
        """Regeln von Home Assistant: temperature nur mit Temperatureinheit, Text ohne Einheit und Zustandsklasse."""
        for component, field, _name, unit, device_class, state_class in mqtt.DISCOVERY_SENSORS:
            with self.subTest(field=field):
                if component == "binary_sensor":
                    self.assertIn(device_class, (None, "problem", "update"))
                    self.assertEqual((unit, state_class), (None, None))
                elif field in ("verdict", "state", "reference"):
                    self.assertEqual((unit, device_class, state_class), (None, None, None))
                else:
                    self.assertEqual(state_class, "measurement")
                    self.assertEqual(device_class == "temperature", unit == "°C")
                    self.assertIn(device_class, (None, "temperature"))


class MetricsTest(unittest.TestCase):
    """Woher die Messwerte kommen: nur Anzahlen aus chronyd, Lücken statt einer erfundenen 0."""

    CLIENTS = "192.168.1.20,120,0,6,127,4,0,0,127,4294967295\nfd00::7,40,0,6,127,9,0,0,127,4294967295\n"
    SOURCES = ("#,*,PPS,0,4,377,8,0.000000100,0.000000100,0.000000200\n"
               "^,+,192.0.2.10,1,6,377,20,0.0001,0.0001,0.002\n"
               "^,-,192.0.2.11,1,6,17,20,0.0002,0.0002,0.003\n"
               "^,?,192.0.2.12,0,6,0,4294967295,0,0,0\n")
    TRACKING = "50505300,PPS,1,1790000000.0,0.0000001,0.0000001,0.0000002,-11.4823,0.001,0.01,0.00001,0.00001,16.0,Normal\n"

    def setUp(self):
        self.answers = {"tracking": self.TRACKING, "clients": self.CLIENTS, "sources": self.SOURCES,
                        "serverstats": "NTP packets received       : 1000\n"}
        self.sensors = [{"id": "w1:28-0123456789ab", "kind": "w1", "name": "DS18B20", "path": "", "celsius": 3.0},
                        {"id": "thermal:cpu-thermal", "kind": "thermal", "name": "cpu-thermal", "path": "",
                         "celsius": 47.0}]
        self.sensor_setting = "auto"
        self.clock = FakeClock()

        def run(*args, **_kw):
            text = self.answers.get(args[-1])
            if text is None:
                raise chrony.ChronyError("weg", kind="unreachable")
            return text
        for patch in (mock.patch.object(chrony, "run", side_effect=run),
                      mock.patch.object(thermal.MONITOR, "sensors", side_effect=lambda: self.sensors),
                      mock.patch.object(thermal, "read", side_effect=lambda s: s["celsius"]),
                      mock.patch.object(settings, "values", side_effect=lambda: {"temp_sensor": self.sensor_setting})):
            patch.start()
            self.addCleanup(patch.stop)
        self.metrics = mqtt.Metrics(clock=self.clock)

    def test_counts_only(self):
        self.metrics()
        self.clock.now += 120
        self.answers["serverstats"] = "NTP packets received       : 1045\n"
        out = self.metrics()
        self.assertEqual(out, {"clients": 2, "requests_per_min": 22.5, "cpu_temp_c": 47.0, "sources_reachable": 3,
                               "sources_used": 2, "frequency_ppm": -11.4823})
        text = egress.mqtt_state({**SUMMARY, **out}).decode()
        for secret in ("192.", "fd00", "28-0123456789ab", "cpu-thermal"):
            self.assertNotIn(secret, text)

    def test_gaps_instead_of_zero(self):
        self.assertIsNone(self.metrics()["requests_per_min"])          # erst ab der zweiten Messung
        for gone, fields in (("clients", ["clients"]), ("serverstats", ["requests_per_min"]),
                             ("sources", ["sources_reachable", "sources_used"])):
            with self.subTest(gone=gone):
                kept, self.answers[gone] = self.answers[gone], None
                out = self.metrics()
                self.assertEqual([out[f] for f in fields], [None] * len(fields))
                self.assertEqual(out["frequency_ppm"], -11.4823)
                self.answers[gone] = kept
        self.answers["tracking"] = None
        self.sensors = []
        self.assertEqual(self.metrics(), dict.fromkeys(egress.MQTT_METRICS))

    def test_rate(self):
        self.assertIsNone(self.metrics.requests(100))
        self.clock.now += 60
        self.assertEqual(self.metrics.requests(130), 30.0)
        self.clock.now += 1                                            # zu kurz: letzter Wert gilt weiter
        self.assertEqual(self.metrics.requests(131), 30.0)
        self.clock.now += 59
        self.assertEqual(self.metrics.requests(160), 30.0)
        self.clock.now += 60
        self.assertIsNone(self.metrics.requests(5))                    # chronyd neu gestartet
        self.clock.now += 60
        self.assertEqual(self.metrics.requests(5), 0.0)                # wirklich keine Anfrage
        self.clock.now += mqtt.RATE_MAX_AGE + 1
        self.assertIsNone(self.metrics.requests(500))

    def test_temperature_only_from_cpu(self):
        self.sensor_setting = "w1:28-0123456789ab"                     # Fühler gewählt: trotzdem nur die CPU
        self.assertEqual(self.metrics()["cpu_temp_c"], 47.0)
        self.sensor_setting = "off"
        self.assertIsNone(self.metrics()["cpu_temp_c"])
        self.sensor_setting = "auto"
        self.sensors = self.sensors[:1]
        self.assertIsNone(self.metrics()["cpu_temp_c"])


class BrokerTest(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, LOOPBACK)
        patch.start()
        self.addCleanup(patch.stop)

    def test_connect_state_and_will(self):
        with TestBroker() as broker:
            pub = make_publisher(base_cfg(broker, user="zeit", password=PASSWORD))
            self.assertTrue(pub.tick())
            self.assertTrue(broker.wait_for(lambda b: len(b.publishes) >= 2))
            connect = broker.connects[0]
            self.assertEqual((connect["protocol"], connect["level"]), ("MQTT", 4))
            self.assertTrue(connect["clean"])
            self.assertTrue(connect["client_id"].startswith("ntp-gui-"))
            self.assertGreater(len(connect["client_id"]), len("ntp-gui-") + 6)
            self.assertEqual(connect["will_topic"], "ntp-gui/availability")
            self.assertEqual(connect["will_payload"], b"offline")
            self.assertTrue(connect["will_retain"])
            self.assertEqual((connect["user"], connect["password"]), ("zeit", PASSWORD))
            online, state = broker.publishes[0], broker.publishes[1]
            self.assertEqual((online["topic"], online["payload"], online["retain"]),
                             ("ntp-gui/availability", b"online", True))
            self.assertEqual(state["topic"], "ntp-gui/state")
            self.assertTrue(state["retain"])
            self.assertEqual(state["qos"], 1)
            payload = json.loads(state["payload"])
            self.assertEqual(payload, STATE)
            self.assertEqual(set(payload), set(STATE))
            self.assertLessEqual(set(payload), {*summary.FIELDS, *egress.MQTT_METRICS})
            # Zweite Instanz mit neuer Client-ID
            pub2 = make_publisher(base_cfg(broker))
            pub2.tick()
            self.assertTrue(broker.wait_for(lambda b: len(b.connects) == 2))
            self.assertNotEqual(broker.connects[0]["client_id"], broker.connects[1]["client_id"])
            pub.shutdown()
            pub2.shutdown()
            self.assertTrue(broker.wait_for(lambda b: b.disconnects == 2))
            offline = [p for p in broker.publishes if p["payload"] == b"offline"]
            self.assertEqual(len(offline), 2)
            self.assertTrue(all(p["retain"] for p in offline))
            # Nur gesendet: nie ein SUBSCRIBE
            self.assertNotIn(b"ntp-gui/#", bytes(broker.raw_bytes))

    def test_online_again_when_the_old_device_ends_later(self):
        # Umzug: Beide Geräte senden an dasselbe Thema. Geht das alte nach dem neuen aus, darf „offline“ nicht bleiben.
        clock = FakeClock()
        with TestBroker() as broker:
            def last() -> bytes:
                return [p for p in broker.publishes if p["topic"] == "ntp-gui/availability" and p["retain"]][-1]["payload"]
            old, new = make_publisher(base_cfg(broker, interval=10)), make_publisher(base_cfg(broker, interval=10), clock=clock)
            old.tick()
            new.tick()
            self.assertTrue(broker.wait_for(lambda b: b.topics().count("ntp-gui/state") == 2))
            self.assertEqual(broker.topics().count("ntp-gui/availability"), 2)   # beim Verbinden je einmal
            old.shutdown()
            self.assertTrue(broker.wait_for(lambda _b: last() == b"offline"))
            clock.now += 11
            new.tick()
            self.assertTrue(broker.wait_for(lambda b: b.topics().count("ntp-gui/state") == 3))
            self.assertEqual(last(), b"online")
            new.shutdown()
            self.assertTrue(broker.wait_for(lambda _b: last() == b"offline"))

    def test_interval_and_ping(self):
        clock = FakeClock()
        with TestBroker() as broker:
            pub = make_publisher(base_cfg(broker, interval=10), clock=clock)
            pub.tick()
            self.assertTrue(broker.wait_for(lambda b: b.topics().count("ntp-gui/state") == 1))
            clock.now += 5
            pub.tick()
            time.sleep(0.1)
            self.assertEqual(broker.topics().count("ntp-gui/state"), 1)
            clock.now += 6
            pub.tick()
            self.assertTrue(broker.wait_for(lambda b: b.topics().count("ntp-gui/state") == 2))
            # Keepalive: ohne Senden nach PING_AFTER ein PINGREQ
            # last_out zählt auf der Uhr der Verbindung (monotonic), nicht auf der Testuhr des Publishers
            pub.conn.last_out = pub.conn.clock() - mqtt.PING_AFTER - 1
            pub.last_state_mono = clock.now
            pub.tick()
            self.assertTrue(broker.wait_for(lambda b: b.pings == 1))
            self.assertTrue(pub.status()["connected"])
            pub.shutdown()

    def test_events_only_with_switch(self):
        rows = [{"id": 1, "t": 1.0, "kind": "gps", "level": "warn", "title": "alt"}]
        with TestBroker() as broker:
            cfg = base_cfg(broker)
            pub = make_publisher(cfg, events=rows)
            pub.tick()
            rows.append({"id": 2, "t": 2.0, "kind": "ptp", "level": "warn", "title": "PTP nicht mehr synchron"})
            pub.tick()
            pub.tick()
            time.sleep(0.1)
            self.assertNotIn("ntp-gui/event", broker.topics())
            pub.config = lambda: dict(cfg, events=True)
            pub.tick()                      # Startpunkt: ab jetzt, nichts Altes nachliefern
            rows.append({"id": 3, "t": 1790000003.2, "kind": "ptp", "level": "info",
                         "title": "PTP wieder synchron über 10.1.2.3"})
            pub.tick()
            self.assertTrue(broker.wait_for(lambda b: "ntp-gui/event" in b.topics()))
            events = [p for p in broker.publishes if p["topic"] == "ntp-gui/event"]
            self.assertEqual(len(events), 1)
            self.assertFalse(events[0]["retain"])
            data = json.loads(events[0]["payload"])
            self.assertEqual(list(data), ["kind", "level", "text", "time"])
            self.assertEqual((data["kind"], data["level"], data["time"]), ("ptp", "info", 1790000003))
            self.assertNotIn("10.1.2.3", data["text"])
            pub.shutdown()

    def test_discovery_only_with_switch(self):
        with TestBroker() as broker:
            cfg = base_cfg(broker, prefix="haus/zeit")
            pub = make_publisher(cfg, flags=lambda _s: dict.fromkeys(egress.MQTT_FLAGS, False))
            pub.tick()
            time.sleep(0.1)
            self.assertFalse([t for t in broker.topics() if t.startswith("homeassistant/")])
            pub.config = lambda: dict(cfg, discovery=True)
            pub.tick()
            configs = [p for p in broker.publishes if p["topic"].startswith("homeassistant/")]
            self.assertEqual(len(configs), len(mqtt.DISCOVERY_SENSORS))
            for item in configs:
                self.assertTrue(item["retain"])
                self.assertTrue(item["topic"].endswith("/config"))
                text = item["payload"].decode()
                self.assertNotIn("127.0.0.1", text)
                self.assertNotRegex(text, r"\d+\.\d+\.\d+\.\d+")
                data = json.loads(text)
                self.assertEqual(data["state_topic"], "haus/zeit/state")
                self.assertEqual(data["availability_topic"], "haus/zeit/availability")
                self.assertLessEqual(set(data), egress.MQTT_DISCOVERY_KEYS)
            pub.tick()   # nicht noch einmal
            self.assertEqual(len([t for t in broker.topics() if t.startswith("homeassistant/")]), len(configs))
            pub.config = lambda: dict(cfg, discovery=False)
            pub.tick()
            removed = [p for p in broker.publishes if p["topic"].startswith("homeassistant/") and p["payload"] == b""]
            self.assertEqual(len(removed), len(configs))
            self.assertTrue(all(p["retain"] for p in removed))
            pub.shutdown()

    def test_metric_sensors_only_when_measured(self):
        clock, values = FakeClock(), dict.fromkeys(METRICS)
        values["clients"] = 0                                          # 0 ist ein Messwert
        with TestBroker() as broker:
            pub = make_publisher(base_cfg(broker, discovery=True, interval=10), clock=clock,
                                 metrics=lambda: dict(values))

            def announced():
                return {t.split("/")[3] for t in broker.topics() if t.startswith("homeassistant/")}
            self.assertTrue(pub.tick())
            self.assertEqual(announced() & set(METRICS), {"clients"})
            self.assertIn("verdict", announced())
            values["cpu_temp_c"] = 47.3
            clock.now += 11
            self.assertTrue(pub.tick())
            self.assertEqual(announced() & set(METRICS), {"clients", "cpu_temp_c"})
            configs = [json.loads(p["payload"]) for p in broker.publishes if p["topic"].endswith("/cpu_temp_c/config")]
            self.assertEqual(len(configs), 1)
            self.assertEqual((configs[0]["device_class"], configs[0]["unit_of_measurement"]), ("temperature", "°C"))
            values["cpu_temp_c"] = None                                # Lücke: Sensor bleibt, Wert null
            clock.now += 11
            self.assertTrue(pub.tick())
            state = [json.loads(p["payload"]) for p in broker.publishes if p["topic"] == "ntp-gui/state"][-1]
            self.assertIsNone(state["cpu_temp_c"])
            self.assertFalse([p for p in broker.publishes if p["topic"].startswith("homeassistant/")
                              and p["payload"] == b""])
            pub.shutdown()

    def test_flag_sensors_appear_and_go(self):
        clock, flags = FakeClock(), {"ready": None, "problem": False}
        with TestBroker() as broker:
            pub = make_publisher(base_cfg(broker, discovery=True, interval=10), clock=clock, flags=lambda _s: dict(flags))

            def configs(field):
                return [p["payload"] for p in broker.publishes if p["topic"].endswith(f"/{field}/config")]

            def state():
                return [json.loads(p["payload"]) for p in broker.publishes if p["topic"] == "ntp-gui/state"][-1]

            def step():
                clock.now += 11
                self.assertTrue(pub.tick())
            step()
            self.assertEqual(configs("ready"), [])              # noch nie ein Wert: kein Sensor
            self.assertEqual(len(configs("problem")), 1)
            self.assertIsNone(state()["ready"])
            self.assertNotIn("update_available", state())
            # Ein Sensor aus einem früheren Lauf könnte beim Broker liegen: einmal löschen, nicht dauernd.
            self.assertEqual(configs("update_available"), [b""])
            flags.update(ready=True, update_available=None)
            step()
            self.assertEqual((len(configs("ready")), configs("update_available")), (1, [b""]))
            flags["update_available"] = False
            step()
            self.assertEqual(len(configs("update_available")), 2)
            self.assertIn(b"Update", configs("update_available")[1])
            flags["ready"] = None                               # Lücke: Sensor bleibt, Wert unbekannt
            step()
            self.assertEqual(len(configs("ready")), 1)
            del flags["update_available"]                       # Hinweis ausgeschaltet
            step()
            step()
            self.assertEqual(configs("update_available")[2:], [b""])
            flags["problem"] = "ja"                             # Text geht nie hinaus
            before = len(broker.publishes)
            step()
            self.assertEqual(len(broker.publishes), before)
            self.assertEqual(pub.status()["withheld"], 1)
            pub.shutdown()

    def test_broken_flags_are_unknown(self):
        def broken(_state):
            raise RuntimeError("kaputt")
        with TestBroker() as broker:
            pub = make_publisher(base_cfg(broker), flags=broken)
            self.assertTrue(pub.tick())
            state = [json.loads(p["payload"]) for p in broker.publishes if p["topic"] == "ntp-gui/state"][-1]
            self.assertEqual({k: state[k] for k in egress.MQTT_FLAGS}, dict.fromkeys(egress.MQTT_FLAGS))
            pub.shutdown()

    def test_state_without_metrics(self):
        def broken():
            raise RuntimeError("kaputt")
        with TestBroker() as broker:
            pub = make_publisher(base_cfg(broker), metrics=broken)
            self.assertTrue(pub.tick())
            state = [json.loads(p["payload"]) for p in broker.publishes if p["topic"] == "ntp-gui/state"]
            self.assertEqual(state, [{**SUMMARY, **dict.fromkeys(METRICS)}])
            pub.shutdown()

    def test_new_prefix_removes_old_discovery(self):
        with TestBroker() as broker:
            cfg = base_cfg(broker, discovery=True)
            pub = make_publisher(cfg, flags=lambda _s: dict.fromkeys(egress.MQTT_FLAGS, False))
            self.assertTrue(pub.tick())
            old_topics = {t for t, _c in mqtt.discovery_messages("ntp-gui", "1.15.0")}
            self.assertTrue(old_topics <= set(broker.topics()))
            # Neuer Benutzer, gleiches Präfix: Einträge bleiben, nichts wird gelöscht
            pub.config = lambda: dict(cfg, user="zeit")
            self.assertTrue(pub.tick())
            self.assertFalse([p for p in broker.publishes if p["topic"] in old_topics and p["payload"] == b""])
            # Neues Präfix: alte Einträge gelöscht (leer, retained), neue gesendet
            pub.config = lambda: dict(cfg, user="zeit", prefix="haus/zeit")
            self.assertTrue(pub.tick())
            removed = {p["topic"] for p in broker.publishes
                       if p["topic"] in old_topics and p["payload"] == b"" and p["retain"]}
            self.assertEqual(removed, old_topics)
            new_topics = {t for t, _c in mqtt.discovery_messages("haus/zeit", "1.15.0")}
            self.assertTrue(new_topics <= {p["topic"] for p in broker.publishes if p["payload"]})
            # Discovery aus und gleichzeitig neues Präfix: auch die Einträge des bisherigen löschen
            pub.config = lambda: dict(cfg, prefix="ntp-gui", discovery=False)
            count = len(broker.publishes)
            self.assertTrue(pub.tick())
            removed = {p["topic"] for p in broker.publishes[count:] if p["payload"] == b""}
            self.assertEqual(removed, new_topics)
            # MQTT aus: Einträge bleiben (Home Assistant zeigt „nicht verfügbar“)
            pub.config = lambda: dict(cfg)
            self.assertTrue(pub.tick())
            count = len(broker.publishes)
            pub.config = lambda: dict(cfg, enable=False)
            pub.tick()
            self.assertFalse([p for p in broker.publishes[count:] if p["topic"].startswith("homeassistant/")])

    def test_bad_brokers_give_codes(self):
        for mode, code in (("garbage", "protocol"), ("big", "too_large"), ("auth", "auth"), ("silent", "timeout"),
                           ("close", "closed")):
            with self.subTest(mode=mode), TestBroker(mode) as broker:
                pub = make_publisher(base_cfg(broker), timeout=0.5)
                started = time.monotonic()
                self.assertFalse(pub.tick())
                self.assertLess(time.monotonic() - started, 3.0)
                status = pub.status()
                self.assertEqual(status["error"], code)
                self.assertFalse(status["connected"])
                self.assertIsNone(pub.conn)

    def test_unsolicited_packet_ends_connection(self):
        with TestBroker("unsolicited") as broker:
            pub = make_publisher(base_cfg(broker), timeout=0.5)
            pub.tick()                     # verbunden – das fremde Paket liegt an
            time.sleep(0.1)
            self.assertFalse(pub.tick())
            self.assertEqual(pub.status()["error"], "protocol")
            self.assertFalse(pub.status()["connected"])

    def test_broker_gone_backoff_without_hanging(self):
        clock = FakeClock()
        with TestBroker() as broker:
            port = broker.port
        cfg = {"enable": True, "url": f"mqtt://127.0.0.1:{port}", "prefix": "ntp-gui"}
        pub = make_publisher(cfg, clock=clock, timeout=0.5)
        delays = []
        for _ in range(9):
            started = time.monotonic()
            self.assertFalse(pub.tick())
            self.assertLess(time.monotonic() - started, 2.0)
            self.assertEqual(pub.status()["error"], "connect")
            delays.append(pub.next_try - clock.now)
            with mock.patch.object(mqtt.Connection, "open", side_effect=AssertionError("zu früh")):
                clock.now += delays[-1] - 0.5
                self.assertFalse(pub.tick())      # vor Ablauf kein neuer Versuch
            clock.now += 0.5
        self.assertEqual(delays, [5, 10, 20, 40, 80, 160, 300, 300, 300])
        self.assertEqual(pub.status()["failures"], 9)
        pub.wake()     # neue Einstellungen: sofort wieder versuchen
        self.assertEqual(pub.next_try, 0.0)

    def test_reconnects_after_broker_returns(self):
        clock = FakeClock()
        with TestBroker("close") as broker:
            pub = make_publisher(base_cfg(broker), clock=clock, timeout=0.5)
            self.assertFalse(pub.tick())
            broker.mode = "ok"
            clock.now += 6
            self.assertTrue(pub.tick())
            self.assertTrue(pub.status()["connected"])
            self.assertEqual(pub.status()["failures"], 0)
            pub.shutdown()

    def test_password_not_in_logs_or_status(self):
        with TestBroker("auth") as broker, contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            pub = make_publisher(base_cfg(broker, user="zeit", password=PASSWORD), timeout=0.5)
            pub.tick()
            status = pub.status(full=True)
        text = out.getvalue() + err.getvalue() + json.dumps(status)
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn("zeit", json.dumps(status))
        self.assertTrue(status["password_set"])
        self.assertEqual(status["error"], "auth")

    def test_test_button(self):
        with TestBroker() as broker:
            pub = make_publisher(base_cfg(broker))
            result = pub.test()
            self.assertTrue(result["ok"])
            self.assertTrue(broker.wait_for(lambda b: b.disconnects == 1))
            self.assertIsNone(broker.connects[0]["will_topic"])   # Test ohne Last Will
            self.assertEqual(broker.publishes, [])                # und sendet nichts
            with self.assertRaises(mqtt.TestRateLimited):
                pub.test()
        empty = mqtt.Publisher(lambda: {"url": ""})
        self.assertEqual(empty.test()["error"], "config")


class OffTest(unittest.TestCase):
    """Ohne Aktivierung: kein Thread, keine Verbindung, keine DNS-Abfrage."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(settings, "DATA_DIR", self.tmp.name),
                        mock.patch.object(settings, "SETTINGS_FILE", os.path.join(self.tmp.name, "settings.json")),
                        mock.patch.object(mqtt, "PUBLISHER", None), mock.patch.object(mqtt, "_THREAD", None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_off_no_thread_no_connection(self):
        settings.save({"mqtt_url": "mqtts://broker.lan:8883"})   # Adresse da, Schalter aus
        with NoNetwork() as net:
            self.assertFalse(mqtt.start(lambda: dict(SUMMARY), "1.15.0"))
            self.assertFalse(mqtt.ensure_running())
            self.assertFalse(mqtt.publisher().tick())
            self.assertFalse(mqtt.status()["enabled"])
            self.assertIsNone(mqtt.publisher().conn)
        self.assertEqual(net.calls, [])
        self.assertNotIn("mqtt", [t.name for t in threading.enumerate()])
        self.assertFalse(mqtt.running())

    def test_metrics_without_labels(self):
        rows = opsmetrics.mqtt_rows(mqtt.status())
        self.assertEqual([(r[0], r[1], r[4]) for r in rows],
                         [("ntpgui_mqtt_enabled", 0, ""), ("ntpgui_mqtt_connected", 0, "")])
        rows = opsmetrics.mqtt_rows({"enabled": True, "connected": True, "last_publish": 1790000000.5})
        self.assertEqual({r[0]: r[1] for r in rows}, {"ntpgui_mqtt_enabled": 1, "ntpgui_mqtt_connected": 1,
                                                      "ntpgui_mqtt_last_publish_timestamp_seconds": 1790000000})
        self.assertTrue(all(r[4] == "" for r in rows))


class ThreadTest(unittest.TestCase):
    """Thread nur, solange MQTT an ist; ausschalten trennt sauber."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(settings, "DATA_DIR", self.tmp.name),
                        mock.patch.object(settings, "SETTINGS_FILE", os.path.join(self.tmp.name, "settings.json")),
                        mock.patch.object(mqtt, "PUBLISHER", None), mock.patch.object(mqtt, "_THREAD", None),
                        mock.patch.object(mqtt, "TICK", 0.05), mock.patch.dict(os.environ, LOOPBACK)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        mqtt.stop(2.0)
        mqtt._STOP.clear()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_follows_switch(self):
        with TestBroker() as broker:
            settings.save({"mqtt_url": broker.url(), "mqtt_interval": 10})
            mqtt.configure(lambda: dict(SUMMARY), "1.15.0")
            self.assertFalse(mqtt.ensure_running())
            settings.save({"mqtt_enable": True})
            self.assertTrue(mqtt.ensure_running())
            self.assertTrue(mqtt.running())
            self.assertTrue(broker.wait_for(lambda b: "ntp-gui/state" in b.topics()))
            self.assertTrue(mqtt.status()["connected"])
            settings.save({"mqtt_enable": False})
            mqtt.ensure_running()
            for _ in range(100):
                if not mqtt.running():
                    break
                time.sleep(0.05)
            self.assertFalse(mqtt.running())
            self.assertTrue(broker.wait_for(lambda b: b.disconnects == 1))
            self.assertEqual(broker.publishes[-1]["payload"], b"offline")


class SecretTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(settings, "DATA_DIR", self.tmp.name),
                        mock.patch.object(settings, "SETTINGS_FILE", os.path.join(self.tmp.name, "settings.json"))]
        for p in self.patches:
            p.start()
        settings.save({"mqtt_url": "mqtts://broker.lan:8883", "mqtt_user": "zeit", "mqtt_password": PASSWORD})

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_settings_api_masks(self):
        self.assertIn("mqtt_password", settings.SECRET_FIELDS)
        for masked in (False, True):
            schema = settings.public_schema(masked=masked)
            self.assertNotIn(PASSWORD, json.dumps(schema))
            field = next(f for f in schema["fields"] if f["key"] == "mqtt_password")
            self.assertEqual((field["type"], field["value"], field["secret_set"]), ("secret", "", True))
            self.assertNotIn(PASSWORD, json.dumps(settings.export_values(masked=masked)))
        self.assertEqual(settings.values()["mqtt_password"], PASSWORD)    # intern weiter da

    def test_read_access_masks_broker_and_user(self):
        """Mit Leserecht nur das Schema des Brokers und beim Benutzer nur „gesetzt“ – mit Verwaltungsrecht alles."""
        settings.save({"mqtt_url": "mqtts://broker.example.org:8883", "mqtt_user": "Max Mustermann"})
        schema = settings.public_schema(masked=True)
        fields = {f["key"]: f for f in schema["fields"]}
        self.assertEqual(fields["mqtt_url"]["value"], "mqtts://…")
        self.assertEqual(fields["mqtt_user"]["value"], "gesetzt")
        text = json.dumps(schema)
        self.assertNotIn("broker.example.org", text)
        self.assertNotIn("Mustermann", text)
        exported = settings.export_values(masked=True)
        self.assertEqual(exported["values"]["mqtt_url"], "mqtts://…")
        self.assertEqual(exported["values"]["mqtt_user"], "gesetzt")
        self.assertIn("mqtt_url", exported["masked"])
        self.assertIn("mqtt_user", exported["masked"])
        self.assertNotIn("broker.example.org", json.dumps(exported))
        full = {f["key"]: f for f in settings.public_schema()["fields"]}
        self.assertEqual(full["mqtt_url"]["value"], "mqtts://broker.example.org:8883")
        self.assertEqual(full["mqtt_user"]["value"], "Max Mustermann")
        self.assertEqual(settings.export_values()["values"]["mqtt_user"], "Max Mustermann")

    def test_mask_values(self):
        self.assertEqual(settings.mask_value("mqtt_url", "mqtt://192.168.1.10"), "mqtt://…")
        self.assertEqual(settings.mask_value("mqtt_url", ""), "")
        self.assertEqual(settings.mask_value("mqtt_url", "kaputt"), "…")
        self.assertEqual(settings.mask_value("mqtt_user", ""), "")
        self.assertEqual(settings.mask_value("mqtt_user", "zeit"), "gesetzt")

    def test_backup_keeps_broker_and_user(self):
        """Broker und Benutzer sind kein Geheimnis: Die Sicherung behält sie, nur das Passwort fehlt."""
        for key in ("mqtt_url", "mqtt_user"):
            self.assertNotIn(key, backup.SECRET_SETTINGS)
        part = backup.settings_part()
        self.assertEqual(part["values"]["mqtt_url"], "mqtts://broker.lan:8883")

    def test_backup_leaves_it_out(self):
        self.assertIn("mqtt_password", backup.SECRET_SETTINGS)
        part = backup.settings_part()
        self.assertNotIn("mqtt_password", part["values"])
        self.assertIn("mqtt_password", part["omitted"])
        self.assertEqual(part["values"]["mqtt_user"], "zeit")
        self.assertNotIn(PASSWORD, json.dumps(part))

    def test_diagnostics_only_says_set(self):
        out = diagnostics._collect_settings({}, {})
        self.assertEqual(out["values"]["mqtt_password"], "gesetzt")
        self.assertEqual(out["values"]["mqtt_user"], "gesetzt")
        self.assertNotIn(PASSWORD, json.dumps(out))
        settings.save({"mqtt_user": "annaschmidt"})
        text = json.dumps(diagnostics._collect_settings({}, {}))
        self.assertNotIn("annaschmidt", text)
        settings.reset(["mqtt_user"])
        self.assertEqual(diagnostics._collect_settings({}, {})["values"]["mqtt_user"], "")
        clean, _ = egress.sanitize(out, "diagnostics")
        self.assertNotIn(PASSWORD, json.dumps(clean))

    def test_new_target_drops_password(self):
        result = settings.save({"mqtt_url": "mqtts://broker.lan:8883", "mqtt_interval": 30})
        self.assertEqual(settings.values()["mqtt_password"], PASSWORD)     # gleiches Ziel: bleibt
        result = settings.save({"mqtt_url": "mqtts://anderer.lan:8883"})
        self.assertEqual(settings.values()["mqtt_password"], "")
        self.assertIn("mqtt_password", result["changed"])
        self.assertTrue(any("Passwort" in w for w in result["warnings"]))
        settings.save({"mqtt_url": "mqtts://dritter.lan", "mqtt_password": "neu-12345"})
        self.assertEqual(settings.values()["mqtt_password"], "neu-12345")   # mitgeschickt: gilt

    def test_reset_address_drops_password(self):
        result = settings.reset(["mqtt_url"])
        self.assertEqual(settings.values()["mqtt_password"], "")
        self.assertIn("mqtt_password", result["changed"])
        self.assertTrue(any("Passwort" in w for w in result["warnings"]))
        settings.save({"mqtt_url": "mqtts://anderer.example.org:8883"})
        self.assertEqual(mqtt.config_from_settings()["password"], "")
        # Zurücksetzen anderer Felder lässt das Passwort stehen
        settings.save({"mqtt_url": "mqtts://broker.lan:8883", "mqtt_password": PASSWORD})
        result = settings.reset(["mqtt_interval"])
        self.assertEqual(settings.values()["mqtt_password"], PASSWORD)
        self.assertNotIn("warnings", result)

    def test_password_without_address_not_for_new_address(self):
        settings.reset(["mqtt_url", "mqtt_password"])
        settings.save({"mqtt_password": PASSWORD})
        self.assertEqual(settings.values()["mqtt_password"], PASSWORD)
        result = settings.save({"mqtt_url": "mqtts://anderer.example.org:8883"})
        self.assertEqual(settings.values()["mqtt_password"], "")
        self.assertIn("mqtt_password", result["changed"])
        # Adresse und Passwort im selben Speichervorgang: gilt
        settings.save({"mqtt_url": "mqtts://broker.lan:8883", "mqtt_password": PASSWORD})
        self.assertEqual(settings.values()["mqtt_password"], PASSWORD)

    def test_restore_with_address_drops_password_saved_without_one(self):
        settings.reset(["mqtt_url"])
        settings.save({"mqtt_password": PASSWORD})
        staged = settings.stage_replace({"mqtt_url": "mqtts://anderer.example.org:8883"},
                                        keep=backup.SECRET_SETTINGS)
        settings.commit_replace(staged)
        self.assertEqual(settings.values()["mqtt_url"], "mqtts://anderer.example.org:8883")
        self.assertEqual(settings.values()["mqtt_password"], "")
        # gleicher Broker in der Sicherung: das Passwort bleibt
        settings.save({"mqtt_url": "mqtts://broker.lan:8883", "mqtt_password": PASSWORD})
        settings.commit_replace(settings.stage_replace({"mqtt_url": "mqtts://broker.lan:8883"},
                                                       keep=backup.SECRET_SETTINGS))
        self.assertEqual(settings.values()["mqtt_password"], PASSWORD)

    def test_settings_event_has_no_value(self):
        with mock.patch.object(server.events, "emit") as emit:
            server.Handler._settings_event("Einstellungen geändert", {"changed": ["mqtt_password"]}, {"kind": "web"})
        self.assertNotIn(PASSWORD, json.dumps(emit.call_args[0], default=str))


def _make_ca(directory: Path):
    """Test-CA und Server-Zertifikat für 127.0.0.1 per openssl – oder None."""
    openssl = shutil.which("openssl")
    if not openssl:
        return None
    run = lambda *args: subprocess.run([openssl, *args], cwd=directory, capture_output=True, check=True, timeout=60)  # noqa: E731
    (directory / "ext.cnf").write_text("subjectAltName=IP:127.0.0.1\nbasicConstraints=CA:FALSE\n"
                                       "keyUsage=digitalSignature\nextendedKeyUsage=serverAuth\n")
    try:
        run("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", "ca.key", "-out", "ca.pem", "-days", "2", "-subj", "/CN=Test-CA",
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        run("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", "srv.key", "-out", "srv.csr", "-subj", "/CN=broker")
        run("x509", "-req", "-in", "srv.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-out", "srv.pem", "-days", "2", "-extfile", "ext.cnf")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    import ssl
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(directory / "srv.pem", directory / "srv.key")
    return server_ctx


class TlsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.server_ctx = _make_ca(cls.tmp)
        if cls.server_ctx is None:
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise unittest.SkipTest("openssl fehlt – TLS-Tests übersprungen")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.patches = [mock.patch.object(settings, "DATA_DIR", str(self.tmp)), mock.patch.dict(os.environ, LOOPBACK)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def test_unknown_ca_refused(self):
        with TestBroker(tls=self.server_ctx) as broker:
            pub = make_publisher(base_cfg(broker, url=broker.url("mqtts")), timeout=2.0)
            self.assertFalse(pub.tick())
            self.assertEqual(pub.status()["error"], "tls_cert")
            self.assertEqual(broker.connects, [])

    def test_own_ca_from_data_dir(self):
        with TestBroker(tls=self.server_ctx) as broker:
            pub = make_publisher(base_cfg(broker, url=broker.url("mqtts"), ca_file="ca.pem"), timeout=2.0)
            self.assertTrue(pub.tick())
            self.assertTrue(broker.wait_for(lambda b: "ntp-gui/state" in b.topics()))
            self.assertTrue(pub.status()["connected"])
            pub.shutdown()

    def test_missing_ca(self):
        with TestBroker(tls=self.server_ctx) as broker:
            pub = make_publisher(base_cfg(broker, url=broker.url("mqtts"), ca_file="fehlt.pem"), timeout=2.0)
            self.assertFalse(pub.tick())
            self.assertEqual(pub.status()["error"], "ca")

    def test_verification_cannot_be_disabled(self):
        ctx = mqtt.tls_context("")
        import ssl
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)


class SettingsFieldTest(unittest.TestCase):
    """Die MQTT-Felder liegen unter „Erweitert“; der Broker erscheint, sobald MQTT an ist. Die Hilfe nennt den
    Titel, der mit „Titel im Status mitsenden“ auch an den Broker geht."""

    def test_fields_are_advanced(self):
        for key in ("mqtt_enable", "mqtt_url", "mqtt_user", "mqtt_password", "mqtt_prefix", "mqtt_interval",
                    "mqtt_events", "mqtt_discovery", "mqtt_ca_file"):
            self.assertTrue(settings.FIELDS[key]["advanced"], key)

    def test_broker_revealed_with_switch(self):
        js = (Path(__file__).resolve().parents[1] / "app" / "static" / "js" / "pages" / "settings.js").read_text(
            encoding="utf-8")
        self.assertIn('const REVEAL_WITH = { mqtt_url: "mqtt_enable" };', js)
        self.assertIn("REVEAL_WITH[f.key] && current(REVEAL_WITH[f.key]) === true", js)

    def test_help_names_title(self):
        self.assertIn("title", egress.MQTT_STATE_FIELDS)
        self.assertIn("Titel im Status mitsenden", settings.FIELDS["mqtt_enable"]["help"])
        self.assertIn("<Präfix>/state", settings.FIELDS["federation_title"]["help"])
        self.assertIn("MQTT", settings.FIELDS["federation_title"]["help"])


class RouteTest(unittest.TestCase):
    """POST /api/mqtt/test nur mit Verwaltungsrecht, gebremst; Passwort nie in den Antworten."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": "geheim123", **LOOPBACK}),
            mock.patch.object(mqtt, "PUBLISHER", None), mock.patch.object(mqtt, "_THREAD", None),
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
        cls.read_id, cls.read_key = apikeys.create("Lesen", "read")

    @classmethod
    def tearDownClass(cls):
        stop_http_server(cls.httpd)
        mqtt.stop(2.0)
        mqtt._STOP.clear()
        for patch in reversed(cls.patches):
            patch.stop()
        store.close_all()
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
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
    def basic(csrf=True):
        headers = {"Authorization": "Basic " + base64.b64encode(b"admin:geheim123").decode()}
        if csrf:
            headers["X-NTP-GUI"] = "1"
        return headers

    def test_routes(self):
        with TestBroker() as broker:
            status, _ = self.request("POST", "/api/settings", {"changes": {
                "mqtt_url": broker.url(), "mqtt_user": "zeit", "mqtt_password": PASSWORD}}, self.basic())
            self.assertEqual(status, 200)
            self.assertFalse(mqtt.running())      # noch aus
            status, _ = self.request("POST", "/api/v1/mqtt/test", {}, {"Authorization": f"Bearer {self.read_key}"})
            self.assertEqual(status, 403)
            self.assertEqual(broker.connects, [])
            status, payload = self.request("POST", "/api/mqtt/test", {}, self.basic())
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload["ok"])
            self.assertEqual(broker.connects[0]["password"], PASSWORD)
            status, _ = self.request("POST", "/api/mqtt/test", {}, self.basic())
            self.assertEqual(status, 429)
            for path in ("/api/settings", "/api/notify", "/api/status", "/api/settings/export"):
                status, payload = self.request("GET", path, None, self.basic())
                self.assertEqual(status, 200, path)
                self.assertNotIn(PASSWORD, json.dumps(payload, default=str), path)
            status, payload = self.request("GET", "/api/notify", None, self.basic())
            self.assertTrue(payload["mqtt"]["password_set"])
            self.assertEqual(payload["mqtt"]["enabled"], False)
            status, payload = self.request("GET", "/api/status", None, {"Authorization": f"Bearer {self.read_key}"})
            self.assertNotIn("broker", payload["mqtt"])
            # Leseschlüssel: Einstellungen und Export ohne Broker-Adresse und ohne Benutzername
            reader = {"Authorization": f"Bearer {self.read_key}"}
            for path in ("/api/settings", "/api/settings/export", "/api/v1/settings"):
                status, payload = self.request("GET", path, None, reader)
                self.assertEqual(status, 200, path)
                text = json.dumps(payload, default=str)
                self.assertNotIn(f"127.0.0.1:{broker.port}", text, path)
                self.assertNotIn('"zeit"', text, path)
                self.assertNotIn(PASSWORD, text, path)
            status, payload = self.request("GET", "/api/settings", None, reader)
            fields = {f["key"]: f["value"] for f in payload["fields"]}
            self.assertEqual((fields["mqtt_url"], fields["mqtt_user"]), ("mqtt://…", "gesetzt"))
            status, payload = self.request("GET", "/api/settings", None, self.basic())
            fields = {f["key"]: f["value"] for f in payload["fields"]}
            self.assertEqual((fields["mqtt_url"], fields["mqtt_user"]), (broker.url(), "zeit"))
            # Einschalten startet den Thread ohne Neustart
            status, _ = self.request("POST", "/api/settings", {"changes": {"mqtt_enable": True}}, self.basic())
            self.assertEqual(status, 200)
            self.assertTrue(mqtt.running())
            self.assertTrue(broker.wait_for(lambda b: "ntp-gui/state" in b.topics(), 10))
            status, _ = self.request("POST", "/api/settings", {"changes": {"mqtt_enable": False}}, self.basic())
            self.assertTrue(broker.wait_for(lambda b: b.disconnects >= 2, 10))


if __name__ == "__main__":
    unittest.main()
