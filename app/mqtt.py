"""MQTT an den eigenen Broker (opt-in, Standard aus, nur senden) – 1.15.

Wer Home Assistant, Node-RED oder ein eigenes Monitoring mit einem MQTT-Broker (Mosquitto …) betreibt, kann
ntp-gui dorthin berichten lassen. Ein kleiner MQTT-3.1.1-Client aus der Standardbibliothek:

* CONNECT mit „clean session“, Keepalive, optional Benutzer und Passwort, zufällige Client-ID „ntp-gui-…“;
  Last Will „offline“ (retained) auf <präfix>/availability, nach dem Verbinden „online“ (retained).
* PUBLISH mit QoS 0 oder 1 (QoS 1 wartet auf PUBACK, mit Zeitlimit), PINGREQ für das Keepalive.
* KEIN SUBSCRIBE und kein Befehlsthema: Gelesen wird nur CONNACK, PUBACK und PINGRESP – streng geprüft, höchstens
  MAX_INCOMING Byte Inhalt. Alles andere (auch ein unaufgefordertes Paket) beendet die Verbindung mit einem
  Fehlercode, nie mit einem Absturz.

Was hinausgeht (egress, Zweck „mqtt“, feste Feldlisten, jede Nachricht durch check_no_leaks und backstop):

  <präfix>/state         retained, die Felder des Kurzzustands (summary.FIELDS) und Messwerte (egress.MQTT_METRICS:
                         Gerätezahl, Anfragen/min, CPU-Temperatur, Quellen, Frequenz), alle mqtt_interval s
  <präfix>/event         nicht retained, nur mit „Ereignisse senden“: Art, Stufe, gefilterter Text, Zeit
  <präfix>/availability  retained, online/offline (Last Will)
  homeassistant/…/config retained, nur mit „Home-Assistant-Discovery“: feste Sensoren ohne Adressen,
                         Messwerte erst, sobald es sie gibt

Ziel: mqtts:// prüft das Zertifikat immer (ssl.create_default_context, optional eine eigene CA-Datei aus dem
Datenverzeichnis – abschalten lässt sich die Prüfung nicht). mqtt:// (unverschlüsselt) nur zu Adressen im eigenen
Netz. Geprüft wird die Adresse NACH der Namensauflösung (netguard, OUTBOUND_TARGETS wie bei Benachrichtigungen):
Link-local, Metadaten-Dienste und reservierte Bereiche nie, Loopback nur mit OUTBOUND_TARGETS=loopback.

Ein Hintergrundthread läuft nur, solange MQTT eingeschaltet ist (ensure_running nach jeder Änderung der
Einstellungen); ausgeschaltet gibt es weder Thread noch Verbindung noch DNS-Abfrage. Fällt der Broker weg, wird mit
wachsendem Abstand neu verbunden (BACKOFF, höchstens 5 min).
"""

from __future__ import annotations

import os
import re
import secrets
import socket
import ssl
import stat
import threading
import time
import urllib.parse
from typing import Any, Callable

import egress
import netguard
import settings

DEFAULT_PORTS = {"mqtt": 1883, "mqtts": 8883}
DEFAULT_PREFIX = "ntp-gui"
DISCOVERY_PREFIX = "homeassistant"
DEFAULT_INTERVAL = 60
MIN_INTERVAL = 10
MAX_INTERVAL = 3600
KEEPALIVE = 60                # s – im CONNECT angekündigt
PING_AFTER = 30.0             # s ohne gesendetes Paket → PINGREQ
TIMEOUT = 10.0                # s je Schritt: Verbinden, TLS, CONNACK, PUBACK, PINGRESP (je ganzes Paket)
MAX_INCOMING = 4              # Byte Inhalt eines eingehenden Pakets (CONNACK/PUBACK: 2, PINGRESP: 0)
BACKOFF = (5, 10, 20, 40, 80, 160, 300)   # s bis zum nächsten Versuch, danach immer 300 s
TICK = 2.0
TEST_GAP = 10.0               # „Verbindung testen“ höchstens alle 10 s
EVENTS_PER_TICK = 20
EVENTS_BACKLOG = 200          # mehr liegengebliebene Ereignisse → überspringen (nach langem Ausfall)
CA_MAX = 256 * 1024
URL_MAX = 300
CLIENT_ID_PREFIX = "ntp-gui-"
AVAILABILITY_ONLINE, AVAILABILITY_OFFLINE = egress.MQTT_AVAILABILITY

_PREFIX_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}(?:/[A-Za-z0-9_-]{1,32}){0,3}$")
_CA_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_HOST_RE = re.compile(r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
                      r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.?$")

# Fehlercodes (Dashboard, Metrik-freie Anzeige, Tests). Die Texte nennen nie Adresse, Benutzer oder Passwort.
ERRORS = {
    "config": "Einstellung unvollständig oder ungültig",
    "dns": "Name des Brokers lässt sich nicht auflösen",
    "blocked": "Ziel nicht erlaubt (OUTBOUND_TARGETS, mqtt:// nur im eigenen Netz)",
    "connect": "Broker nicht erreichbar",
    "timeout": "Zeitüberschreitung",
    "tls": "TLS-Verbindung gescheitert",
    "tls_cert": "Zertifikat des Brokers nicht vertrauenswürdig",
    "ca": "CA-Datei fehlt oder ist ungültig",
    "auth": "Broker lehnt Benutzer oder Passwort ab",
    "refused": "Broker lehnt die Verbindung ab",
    "protocol": "Broker antwortet nicht nach MQTT 3.1.1",
    "too_large": "Broker schickt ein zu großes Paket",
    "closed": "Broker hat die Verbindung beendet",
    "leak": "Datenschutzfilter hat eine Nachricht zurückgehalten",
}


class MqttError(Exception):
    """Fehler mit festem Code (ERRORS) – der Text nennt weder Adresse noch Zugangsdaten."""

    def __init__(self, code: str) -> None:
        self.code = code if code in ERRORS else "protocol"
        super().__init__(ERRORS[self.code])


class TestRateLimited(Exception):
    """„Verbindung testen“ zu schnell hintereinander."""


# ---------------------------------------------------------------------------
# Eingaben prüfen (Einstellungen)
# ---------------------------------------------------------------------------

def parse_url(text: Any) -> tuple[str, str, int]:
    """(Schema, Host, Port) einer Broker-Adresse. Wirft ValueError mit kurzer Begründung."""
    url = str(text if text is not None else "").strip()
    if not url or len(url) > URL_MAX or any(c.isspace() or not c.isprintable() for c in url):
        raise ValueError("mqtt://host[:port] oder mqtts://host[:port], ohne Leerzeichen")
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError("Adresse oder Port ungültig") from None
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS:
        raise ValueError("Nur mqtt:// (eigenes Netz) oder mqtts:// (TLS) – z. B. mqtts://broker.lan:8883")
    if "@" in parts.netloc:
        raise ValueError("Benutzer und Passwort gehören in ihre eigenen Felder, nicht in die Adresse")
    if parts.path not in ("", "/") or parts.query or parts.fragment or url.endswith("?") or "#" in url:
        raise ValueError("Nur Schema, Host und Port – ohne Pfad und Abfrage")
    host = (parts.hostname or "").rstrip(".")
    if not host:
        raise ValueError("Host fehlt")
    if netguard.literal(host) is None and (not _HOST_RE.match(host) or "%" in parts.netloc):
        raise ValueError("Host ungültig")
    if port == 0:
        raise ValueError("Port ungültig")
    return scheme, host.lower(), port or DEFAULT_PORTS[scheme]


def validate_url(text: Any) -> str:
    """Leer (aus) oder eine erlaubte Broker-Adresse. Eine IP-Adresse wird schon hier geprüft (gesperrte Bereiche,
    mqtt:// nur im eigenen Netz); bei einem Namen geschieht das nach der Namensauflösung beim Verbinden."""
    url = str(text if text is not None else "").strip()
    if not url:
        return ""
    scheme, host, _port = parse_url(url)
    ip = netguard.literal(host)
    if ip is not None:
        why = netguard.reason(ip, "notify")
        if why:
            raise ValueError(f"Ziel nicht erlaubt: {why}")
        if scheme == "mqtt" and not netguard.local_address(ip):
            raise ValueError("mqtt:// (unverschlüsselt) geht nur im eigenen Netz. Sonst mqtts:// verwenden.")
    return url


def origin(url: Any) -> tuple | None:
    """(Schema, Host, Port) oder None – ändert es sich, gilt ein gespeichertes Passwort nicht mehr."""
    try:
        return parse_url(url) if url else None
    except ValueError:
        return None


def validate_prefix(text: Any) -> str:
    """Themenpräfix: 1–4 Teile aus A–Z, a–z, 0–9, _ und -, getrennt durch /. Keine Platzhalter (+ #), kein $."""
    value = str(text if text is not None else "").strip()
    if not value:
        return DEFAULT_PREFIX
    if "+" in value or "#" in value:
        raise ValueError("Platzhalter + und # sind im Präfix nicht erlaubt")
    if not _PREFIX_RE.match(value):
        raise ValueError("Nur A–Z, a–z, 0–9, _ und -, Teile mit / getrennt (höchstens 4), z. B. ntp-gui oder haus/zeit")
    return value


def validate_user(text: Any) -> str:
    value = str(text if text is not None else "")
    if len(value) > 128 or any(not c.isprintable() for c in value):
        raise ValueError("Höchstens 128 druckbare Zeichen")
    return value.strip()


def validate_password(text: Any) -> str:
    value = str(text if text is not None else "")
    if len(value) > 256 or any(not c.isprintable() for c in value):
        raise ValueError("Höchstens 256 druckbare Zeichen")
    return value


def validate_ca_name(text: Any) -> str:
    """Leer (System-CAs) oder der Name einer Datei direkt im Datenverzeichnis – kein Pfad."""
    value = str(text if text is not None else "").strip()
    if not value:
        return ""
    if not _CA_RE.match(value) or ".." in value:
        raise ValueError("Nur ein Dateiname im Datenverzeichnis (A–Z, a–z, 0–9, . _ -), z. B. mqtt-ca.pem")
    return value


def ca_path(name: str) -> str:
    """Pfad der CA-Datei – nur eine gewöhnliche Datei direkt im Datenverzeichnis, höchstens CA_MAX Byte."""
    name = validate_ca_name(name)
    path = os.path.join(settings.DATA_DIR, name)
    try:
        info = os.lstat(path)
    except OSError:
        raise MqttError("ca") from None
    if not stat.S_ISREG(info.st_mode) or info.st_size > CA_MAX or info.st_size == 0:
        raise MqttError("ca")
    return path


# ---------------------------------------------------------------------------
# Pakete (MQTT 3.1.1)
# ---------------------------------------------------------------------------

PINGREQ = b"\xc0\x00"
DISCONNECT = b"\xe0\x00"
TYPE_CONNACK, TYPE_PUBACK, TYPE_PINGRESP = 0x20, 0x40, 0xD0


def remaining_length(n: int) -> bytes:
    if not 0 <= n <= 268_435_455:
        raise ValueError("Paket zu groß")
    out = bytearray()
    while True:
        byte, n = n % 128, n // 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _string(value: str | bytes) -> bytes:
    data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
    if len(data) > 65535:
        raise ValueError("Zeichenkette zu lang")
    return len(data).to_bytes(2, "big") + data


def connect_packet(client_id: str, keepalive: int = KEEPALIVE, user: str = "", password: str = "",
                   will_topic: str = "", will_payload: bytes = b"", will_retain: bool = True,
                   will_qos: int = 1) -> bytes:
    flags = 0x02                                   # clean session
    payload = _string(client_id)
    if will_topic:
        flags |= 0x04 | (will_qos << 3) | (0x20 if will_retain else 0)
        payload += _string(will_topic) + _string(will_payload)
    if user:
        flags |= 0x80
        payload += _string(user)
        if password:                              # 3.1.1: Passwort nur zusammen mit Benutzer
            flags |= 0x40
            payload += _string(password)
    body = _string("MQTT") + bytes([4, flags]) + int(keepalive).to_bytes(2, "big") + payload
    return bytes([0x10]) + remaining_length(len(body)) + body


def publish_packet(topic: str, payload: bytes, qos: int = 0, retain: bool = False, packet_id: int = 0) -> bytes:
    if qos not in (0, 1):
        raise ValueError("QoS 0 oder 1")
    if "+" in topic or "#" in topic or not topic:
        raise ValueError("Thema ungültig")
    header = 0x30 | (qos << 1) | (1 if retain else 0)
    body = _string(topic) + (int(packet_id).to_bytes(2, "big") if qos else b"") + bytes(payload)
    return bytes([header]) + remaining_length(len(body)) + body


def read_packet(recv_exact: Callable[[int], bytes]) -> tuple[int, bytes]:
    """(erstes Byte, Inhalt). Nur CONNACK, PUBACK und PINGRESP (mit genau diesem ersten Byte), Länge mit höchstens
    4 Byte, Inhalt höchstens MAX_INCOMING Byte – alles andere ist ein Fehler, bevor mehr gelesen wird."""
    first = recv_exact(1)[0]
    if first not in (TYPE_CONNACK, TYPE_PUBACK, TYPE_PINGRESP):
        raise MqttError("protocol")
    length, factor = 0, 1
    for _ in range(4):
        byte = recv_exact(1)[0]
        length += (byte & 0x7F) * factor
        factor *= 128
        if not byte & 0x80:
            break
    else:
        raise MqttError("protocol")
    if length > MAX_INCOMING:
        raise MqttError("too_large")
    return first, (recv_exact(length) if length else b"")


def check_connack(first: int, body: bytes) -> None:
    if first != TYPE_CONNACK or len(body) != 2 or body[0] != 0:
        raise MqttError("protocol")
    code = body[1]
    if code == 0:
        return
    if code in (4, 5):
        raise MqttError("auth")
    if code in (1, 2, 3):
        raise MqttError("refused")
    raise MqttError("protocol")


# ---------------------------------------------------------------------------
# Verbindung
# ---------------------------------------------------------------------------

def tls_context(ca_name: str = "") -> ssl.SSLContext:
    """Prüfung immer an: Zertifikatskette und Hostname. Eigene CA nur als Datei aus dem Datenverzeichnis."""
    try:
        context = ssl.create_default_context(cafile=ca_path(ca_name) if ca_name else None)
    except (ssl.SSLError, ValueError):
        raise MqttError("ca") from None
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def resolve(scheme: str, host: str, port: int, env: dict | None = None,
            getaddrinfo: Callable | None = None) -> list[tuple]:
    """Erlaubte Ziele (Familie, Socket-Adresse) nach der Namensauflösung – geprüft wird jede Adresse."""
    getaddrinfo = getaddrinfo or socket.getaddrinfo
    ip = netguard.literal(host)
    try:
        infos = getaddrinfo(str(ip) if ip is not None else host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise MqttError("dns") from None
    allowed, seen = [], set()
    for family, _type, _proto, _name, sockaddr in infos:
        addr = netguard.parse(sockaddr[0]) if sockaddr else None
        if addr is None or netguard.reason(addr, "notify", env):
            continue
        if scheme == "mqtt" and not netguard.local_address(addr):
            continue                                  # unverschlüsselt nur ins eigene Netz
        if sockaddr[0] not in seen:
            seen.add(sockaddr[0])
            allowed.append((family, sockaddr))
    if not allowed:
        raise MqttError("blocked")
    return allowed


class Connection:
    """Eine Verbindung zum Broker. Liest nur, was sie erwartet (CONNACK, PUBACK, PINGRESP)."""

    def __init__(self, sock: socket.socket, timeout: float = TIMEOUT, clock: Callable[[], float] = time.monotonic):
        self.sock = sock
        self.timeout = timeout
        self.clock = clock
        self.packet_id = 0
        self.last_out = clock()

    @classmethod
    def open(cls, cfg: dict, client_id: str, will: bool = True, timeout: float = TIMEOUT,
             env: dict | None = None, getaddrinfo: Callable | None = None) -> "Connection":
        try:
            scheme, host, port = parse_url(cfg.get("url"))
        except ValueError:
            raise MqttError("config") from None
        context = tls_context(cfg.get("ca_file") or "") if scheme == "mqtts" else None
        targets = resolve(scheme, host, port, env, getaddrinfo)
        deadline = time.monotonic() + timeout
        sock, error = None, MqttError("connect")
        for family, sockaddr in targets[:4]:
            left = deadline - time.monotonic()
            if left <= 0:
                error = MqttError("timeout")
                break
            candidate = socket.socket(family, socket.SOCK_STREAM)
            candidate.settimeout(left)
            try:
                candidate.connect(sockaddr)
            except socket.timeout:
                candidate.close()
                error = MqttError("timeout")
                continue
            except OSError:
                candidate.close()
                continue
            sock = candidate
            break
        if sock is None:
            raise error
        try:
            if context is not None:
                sock.settimeout(max(0.1, deadline - time.monotonic()))
                try:
                    sock = context.wrap_socket(sock, server_hostname=host)
                except ssl.SSLCertVerificationError:
                    raise MqttError("tls_cert") from None
                except socket.timeout:
                    raise MqttError("timeout") from None
                except (ssl.SSLError, OSError):
                    raise MqttError("tls") from None
            conn = cls(sock, timeout)
            prefix = cfg.get("prefix") or DEFAULT_PREFIX
            conn.send(connect_packet(
                client_id, KEEPALIVE, cfg.get("user") or "", cfg.get("password") or "",
                will_topic=f"{prefix}/availability" if will else "",
                will_payload=AVAILABILITY_OFFLINE.encode() if will else b""))
            check_connack(*conn.read())
            return conn
        except BaseException:
            _close(sock)
            raise

    # --- Ein- und Ausgabe ----------------------------------------------------------------------------
    def send(self, data: bytes) -> None:
        self.sock.settimeout(self.timeout)
        try:
            self.sock.sendall(data)
        except socket.timeout:
            raise MqttError("timeout") from None
        except OSError:
            raise MqttError("closed") from None
        self.last_out = self.clock()

    def _recv_exact(self, n: int, deadline: float | None = None) -> bytes:
        buf = b""
        if deadline is None:
            deadline = time.monotonic() + self.timeout
        while len(buf) < n:
            left = deadline - time.monotonic()
            if left <= 0:
                raise MqttError("timeout")
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(n - len(buf))
            except socket.timeout:
                raise MqttError("timeout") from None
            except OSError:
                raise MqttError("closed") from None
            if not chunk:
                raise MqttError("closed")
            buf += chunk
        return buf

    def read(self) -> tuple[int, bytes]:
        # Eine Frist für das ganze Paket (erstes Byte, Länge, Inhalt) – nicht je Lesevorgang.
        deadline = time.monotonic() + self.timeout
        return read_packet(lambda n: self._recv_exact(n, deadline))

    def check_incoming(self) -> None:
        """Ohne Abonnement schickt ein Broker nichts von sich aus. Liegt doch etwas an, ist das ein Fehler
        (unaufgefordertes Paket) oder das Ende der Verbindung – beides beendet sie. Nur TLS-Verwaltungsdaten
        (etwa Sitzungstickets) ohne Inhalt sind kein Paket."""
        self.sock.settimeout(0.0)
        try:
            first = self.sock.recv(1)
        except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError, InterruptedError):
            return
        except OSError:
            raise MqttError("closed") from None
        if not first:
            raise MqttError("closed")
        held = [first]
        deadline = time.monotonic() + self.timeout

        def recv(n: int) -> bytes:
            if held:
                return held.pop()
            return self._recv_exact(n, deadline)
        read_packet(recv)                  # wirft „too_large“/„closed“ – oder es ist ein Paket, …
        raise MqttError("protocol")        # … das niemand angefordert hat

    def publish(self, topic: str, payload: bytes, qos: int = 1, retain: bool = False) -> None:
        if qos:
            self.packet_id = self.packet_id % 65535 + 1
        self.send(publish_packet(topic, payload, qos, retain, self.packet_id if qos else 0))
        if qos:
            first, body = self.read()
            if first != TYPE_PUBACK or len(body) != 2 or int.from_bytes(body, "big") != self.packet_id:
                raise MqttError("protocol")

    def keepalive(self) -> bool:
        """PINGREQ, wenn PING_AFTER s nichts gesendet wurde. True, wenn gepingt wurde."""
        if self.clock() - self.last_out < PING_AFTER:
            return False
        self.send(PINGREQ)
        first, body = self.read()
        if first != TYPE_PINGRESP or body:
            raise MqttError("protocol")
        return True

    def disconnect(self) -> None:
        try:
            self.send(DISCONNECT)
        except MqttError:
            pass
        self.close()

    def close(self) -> None:
        _close(self.sock)


def _close(sock: Any) -> None:
    try:
        sock.close()
    except Exception:  # noqa: BLE001
        pass


def client_id() -> str:
    """Zufällig je Verbindung – keine Kennung des Geräts."""
    return CLIENT_ID_PREFIX + secrets.token_hex(6)


# ---------------------------------------------------------------------------
# Home-Assistant-Discovery
# ---------------------------------------------------------------------------

# (Komponente, Feld, Name, Einheit, Geräteklasse, Zustandsklasse)
# Felder aus egress.MQTT_METRICS und egress.MQTT_FLAGS legt der Publisher erst an, wenn es einen Wert gab (kein Sensor ohne Messung).
DISCOVERY_SENSORS = (
    ("sensor", "verdict", "Gesamturteil", None, None, None),
    ("sensor", "state", "Zustand", None, None, None),
    ("sensor", "offset_s", "Abweichung", "s", None, "measurement"),
    ("sensor", "error_bound_s", "Max. Fehler", "s", None, "measurement"),
    ("sensor", "stratum", "Stratum", None, None, "measurement"),
    ("sensor", "reference", "Referenz", None, None, None),
    ("sensor", "hints", "Hinweise", None, None, "measurement"),
    ("binary_sensor", "gps_fix", "GPS-Fix", None, None, None),
    ("binary_sensor", "holdover", "Freilauf", None, "problem", None),
    ("sensor", "clients", "Geräte", None, None, "measurement"),
    ("sensor", "requests_per_min", "Anfragen pro Minute", "/min", None, "measurement"),
    ("sensor", "cpu_temp_c", "CPU-Temperatur", "°C", "temperature", "measurement"),
    ("sensor", "sources_reachable", "Erreichbare Quellen", None, None, "measurement"),
    ("sensor", "sources_used", "Genutzte Quellen", None, None, "measurement"),
    ("sensor", "frequency_ppm", "Frequenz", "ppm", None, "measurement"),
    ("binary_sensor", "ready", "Zeit bereit", None, None, None),
    ("binary_sensor", "problem", "Problem", None, "problem", None),
    ("binary_sensor", "update_available", "Update verfügbar", None, "update", None),
)


def _node(prefix: str) -> str:
    return "ntp_gui_" + re.sub(r"[^A-Za-z0-9_]", "_", prefix).strip("_")[:48] if prefix != DEFAULT_PREFIX \
        else "ntp_gui"


def discovery_messages(prefix: str, version: str, fields: Any = None) -> list[tuple[str, dict]]:
    """(Thema, Inhalt) je Sensor – nur feste Namen, das Präfix und die Version, keine Adressen. fields: nur diese
    Felder (None = alle).

    Den Vorschlag für die entity_id liest Home Assistant bis 2025.9 aus object_id, ab 2025.10 aus default_entity_id;
    ab 2026.4 wirkt object_id nicht mehr. Beide Felder ergeben dieselbe entity_id, das jeweils unbekannte wird
    übergangen. Angelegte Entitäten hängen an unique_id und Thema: beides nie ändern."""
    node = _node(prefix)
    device = {"identifiers": [node], "name": "ntp-gui" if prefix == DEFAULT_PREFIX else f"ntp-gui {prefix}",
              "manufacturer": "ntp-gui", "model": "Zeitserver", "sw_version": str(version or "")[:32]}
    out = []
    for component, field, name, unit, device_class, state_class in DISCOVERY_SENSORS:
        if fields is not None and field not in fields:
            continue
        if field in egress.MQTT_FLAGS:
            # „None“ zeigt Home Assistant als „unbekannt“ – null darf nicht wie „aus“ aussehen.
            template = (f"{{{{ 'ON' if value_json['{field}'] == true else "
                        f"'OFF' if value_json['{field}'] == false else 'None' }}}}")
        elif component == "binary_sensor":
            template = f"{{{{ 'ON' if value_json['{field}'] == true else 'OFF' }}}}"
        else:
            template = f"{{{{ value_json['{field}'] }}}}"
        config: dict[str, Any] = {
            "name": name, "unique_id": f"{node}_{field}", "object_id": f"{node}_{field}",
            "default_entity_id": f"{component}.{node}_{field}",
            "state_topic": f"{prefix}/state", "value_template": template,
            "availability_topic": f"{prefix}/availability",
            "payload_available": AVAILABILITY_ONLINE, "payload_not_available": AVAILABILITY_OFFLINE,
            "device": device,
        }
        if component == "binary_sensor":
            config.update(payload_on="ON", payload_off="OFF")
        if unit:
            config["unit_of_measurement"] = unit
        if device_class:
            config["device_class"] = device_class
        if state_class:
            config["state_class"] = state_class
        out.append((f"{DISCOVERY_PREFIX}/{component}/{node}/{field}/config", config))
    return out


# ---------------------------------------------------------------------------
# Messwerte (egress.MQTT_METRICS)
# ---------------------------------------------------------------------------

RATE_MIN_AGE = 5.0            # s – kürzere Abstände ergäben eine zufällige Rate
RATE_MAX_AGE = 2.0 * MAX_INTERVAL   # s – ältere Zählerstände (langer Ausfall des Brokers) gelten nicht mehr


def cpu_temperature() -> float | None:
    """Temperatur der CPU in °C. Nur bekannte CPU-Sensoren: Ein angeschlossener Fühler (DS18B20) hängt vielleicht
    draußen, sein Verlauf verriete das Wetter am Ort. Ist die Temperatur in den Einstellungen aus, None."""
    import thermal
    if str(settings.values().get("temp_sensor") or "auto").strip() == "off":
        return None
    known = {"thermal": thermal.PREFERRED_THERMAL, "hwmon": thermal.PREFERRED_HWMON}
    for sensor in thermal.MONITOR.sensors():
        if sensor.get("name") in known.get(str(sensor.get("kind")), ()):
            value = thermal.read(sensor)
            if value is not None:
                return value
    return None


class Metrics:
    """Messwerte für den Zustand – je Feld eine Zahl oder None (nicht messbar), nie eine erfundene 0. Aus den Listen
    von chronyd wird nur gezählt: Adressen und Namen bleiben hier."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.last: tuple[float, int] | None = None     # (Zeit, Zähler) der letzten Rate
        self.rate: float | None = None

    @staticmethod
    def _query(parse: Callable[[str], Any], *args: str) -> Any:
        """Wie die Abfragen in chrony.py, aber None statt einer leeren Liste, wenn chronyd nicht antwortet."""
        import chrony
        try:
            return parse(chrony.run(*args))
        except chrony.ChronyError:
            return None

    def requests(self, total: Any) -> float | None:
        """Anfragen je Minute seit der letzten Nachricht, aus dem Zähler von chronyd."""
        if isinstance(total, bool) or not isinstance(total, int):
            self.last = self.rate = None
            return None
        now = self.clock()
        if self.last is not None:
            age, delta = now - self.last[0], total - self.last[1]
            if delta >= 0 and age < RATE_MIN_AGE:
                return self.rate
            # Zähler kleiner als zuvor: chronyd wurde neu gestartet
            self.rate = delta * 60.0 / age if delta >= 0 and age <= RATE_MAX_AGE else None
        self.last = (now, total)
        return self.rate

    def __call__(self) -> dict:
        import chrony
        out: dict[str, Any] = dict.fromkeys(egress.MQTT_METRICS)
        try:
            out["cpu_temp_c"] = cpu_temperature()
        except Exception:  # noqa: BLE001 – Sensor weg: Lücke, der Rest geht trotzdem hinaus
            pass
        tracking = self._query(chrony.parse_tracking, "-c", "tracking")
        if not tracking:
            self.requests(None)
            return out
        out["frequency_ppm"] = tracking.get("frequency_ppm")
        clients = self._query(chrony.parse_clients, "-c", "clients")
        if clients is not None:
            out["clients"] = len(clients)
        sources = self._query(chrony.parse_sources, "-c", "sources")
        if sources is not None:
            out["sources_reachable"] = sum(1 for s in sources if (s.get("reach_percent") or 0) > 0)
            out["sources_used"] = sum(1 for s in sources if s.get("state") in ("*", "+"))
        out["requests_per_min"] = self.requests(
            (self._query(chrony.parse_serverstats, "serverstats") or {}).get("ntp_packets_received"))
        return out


# ---------------------------------------------------------------------------
# Senden im Takt
# ---------------------------------------------------------------------------

def config_from_settings() -> dict:
    values = settings.values()
    return {"enable": bool(values.get("mqtt_enable")), "url": str(values.get("mqtt_url") or ""),
            "user": str(values.get("mqtt_user") or ""), "password": str(values.get("mqtt_password") or ""),
            "prefix": str(values.get("mqtt_prefix") or DEFAULT_PREFIX),
            "interval": values.get("mqtt_interval", DEFAULT_INTERVAL),
            "events": bool(values.get("mqtt_events")), "discovery": bool(values.get("mqtt_discovery")),
            "ca_file": str(values.get("mqtt_ca_file") or "")}


def _known_names() -> tuple[list, dict]:
    import notify  # spät: notify zieht diagnostics nach
    return notify._known()


def _events_after(last_id: int, limit: int) -> list[dict]:
    import events
    return events.after_id(last_id, limit)


def _events_max() -> int:
    import events
    return events.max_id()


class Publisher:
    """Verbindung, Takt und Zustand. tick() ist billig: ausgeschaltet passiert nichts (keine Verbindung)."""

    def __init__(self, config: Callable[[], dict] = config_from_settings,
                 summary: Callable[[], dict] | None = None, version: str = "", *,
                 opener: Callable[..., Connection] = Connection.open, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time, events_after: Callable = _events_after,
                 events_max: Callable = _events_max, known: Callable = _known_names,
                 metrics: Callable[[], dict] | None = None,
                 flags: Callable[[dict], dict] | None = None) -> None:
        self.config = config
        self.summary = summary
        self.version = version
        self.opener = opener
        self.clock = clock
        self.wall = wall
        self.events_after = events_after
        self.events_max = events_max
        self.known = known
        self.metrics = metrics if metrics is not None else Metrics()
        self.flags = flags                 # Kurzzustand → Angaben aus egress.MQTT_FLAGS
        self.seen: set[str] = set()        # Messwerte und Angaben, die es schon gab – nur sie bekommen einen Sensor
        self.dropped: set[str] = set()     # Angaben, deren Sensor in dieser Verbindung schon gelöscht ist
        self.io = threading.RLock()        # Verbindung: tick, shutdown und test nacheinander
        self.lock = threading.Lock()       # Zustand für status()
        self.conn: Connection | None = None
        self.target: tuple | None = None
        self.next_try = 0.0
        self.last_state_mono: float | None = None
        self.last_event_id: int | None = None
        self.discovery_prefix: str | None = None
        self.last_test: float | None = None
        self.result = self._blank()

    @staticmethod
    def _blank() -> dict:
        return {"connected": False, "error": None, "last_publish": None, "last_connect": None,
                "last_attempt": None, "failures": 0, "next_retry": None, "events_sent": 0, "events_skipped": 0,
                "withheld": 0}

    def _config(self) -> dict | None:
        try:
            cfg = dict(self.config())
        except Exception:  # noqa: BLE001
            return None
        if not cfg.get("enable") or not str(cfg.get("url") or "").strip():
            return None
        try:
            interval = int(cfg.get("interval") or DEFAULT_INTERVAL)
        except (TypeError, ValueError):
            interval = DEFAULT_INTERVAL
        cfg["interval"] = min(MAX_INTERVAL, max(MIN_INTERVAL, interval))
        try:
            cfg["prefix"] = validate_prefix(cfg.get("prefix"))
        except ValueError:
            cfg["prefix"] = DEFAULT_PREFIX
        return cfg

    @staticmethod
    def _identity(cfg: dict) -> tuple:
        # Nur im Speicher: ändert sich Ziel, Zugang, Präfix oder CA, wird neu verbunden.
        return (cfg.get("url"), cfg.get("user"), cfg.get("password"), cfg.get("prefix"), cfg.get("ca_file"))

    def _set(self, **changes: Any) -> None:
        with self.lock:
            self.result.update(changes)

    def _fail(self, exc: MqttError) -> None:
        if self.conn is not None:
            self.conn.close()
        self.conn = None
        with self.lock:
            failures = self.result["failures"] + 1
            delay = BACKOFF[min(failures, len(BACKOFF)) - 1]
            self.result.update(connected=False, error=exc.code, failures=failures,
                               next_retry=self.wall() + delay)
        self.next_try = self.clock() + delay
        self.discovery_prefix = None

    def _withheld(self) -> None:
        with self.lock:
            self.result["withheld"] += 1
            self.result["error"] = "leak"

    # --- Ablauf ------------------------------------------------------------------------------------------
    def tick(self) -> bool:
        """Verbindet, sendet Fälliges, hält die Verbindung. True, wenn verbunden."""
        with self.io:
            cfg = self._config()
            if cfg is None:
                self._shutdown_locked()
                return False
            identity = self._identity(cfg)
            if self.target != identity:
                self._retire_discovery(cfg)
                self._shutdown_locked()
                self.target = identity
            if self.conn is None:
                if self.clock() < self.next_try:
                    return False
                if not self._connect(cfg):
                    return False
            try:
                self.conn.check_incoming()
                self._discovery(cfg)
                self._state(cfg)
                self._events(cfg)
                self.conn.keepalive()
            except MqttError as exc:
                self._fail(exc)
                return False
            return True

    def _connect(self, cfg: dict) -> bool:
        self._set(last_attempt=self.wall())
        try:
            conn = self.opener(cfg, client_id(), True)
            try:
                conn.publish(f"{cfg['prefix']}/availability", AVAILABILITY_ONLINE.encode(), qos=1, retain=True)
            except BaseException:
                conn.close()
                raise
        except MqttError as exc:
            self._fail(exc)
            return False
        except Exception:  # noqa: BLE001 – nie den Thread verlieren
            self._fail(MqttError("protocol"))
            return False
        self.conn = conn
        self.last_state_mono = None
        self.discovery_prefix = None
        self._set(connected=True, error=None, failures=0, next_retry=None, last_connect=self.wall())
        return True

    def _publish(self, topic: str, data: bytes, retain: bool) -> None:
        self.conn.publish(topic, data, qos=1, retain=retain)
        self._set(last_publish=self.wall())

    def _state(self, cfg: dict) -> None:
        now = self.clock()
        if self.last_state_mono is not None and now - self.last_state_mono < cfg["interval"]:
            return
        first, self.last_state_mono = self.last_state_mono is None, now
        if self.summary is None:
            return
        try:
            state = {**self.summary(), **self._metrics()}
            state.update(self._flags(state))
            data = egress.mqtt_state(state)
        except egress.MqttRejected:
            self._withheld()
            return
        except Exception:  # noqa: BLE001 – Zustand nicht ermittelbar: diesmal nichts senden
            return
        new = {key for key in (*egress.MQTT_METRICS, *egress.MQTT_FLAGS)
               if state.get(key) is not None} - self.seen
        self.seen |= new
        if new and self.discovery_prefix is not None:
            self._announce(self.discovery_prefix, new)
        self._drop_missing(state)
        if not first:   # direkt nach dem Verbinden steht „online“ schon da
            # Teilen sich zwei Geräte ein Thema (Umzug), bliebe sonst das „offline“ des alten dauerhaft stehen.
            self._publish(f"{cfg['prefix']}/availability", AVAILABILITY_ONLINE.encode(), retain=True)
        self._publish(f"{cfg['prefix']}/state", data, retain=True)
        with self.lock:
            if self.result["error"] == "leak":
                self.result["error"] = None

    def _metrics(self) -> dict:
        """Messwerte – scheitern sie, geht der Zustand mit Lücken (null) hinaus. Was nicht auf der festen Liste
        steht, lehnt egress.mqtt_state ab."""
        try:
            return dict(self.metrics())
        except Exception:  # noqa: BLE001
            return dict.fromkeys(egress.MQTT_METRICS)

    def _flags(self, state: dict) -> dict:
        """Ja/Nein-Angaben – scheitern sie, sind alle unbekannt (null). Eine Angabe, die ganz fehlt (ausgeschalteter
        Update-Hinweis), bekommt keinen Sensor."""
        if self.flags is None:
            return {}
        try:
            return dict(self.flags(state))
        except Exception:  # noqa: BLE001
            return dict.fromkeys(egress.MQTT_FLAGS)

    def _drop_missing(self, state: dict) -> None:
        """Den Sensor einer Angabe löschen, die es nicht (mehr) gibt – auch einen aus einem früheren Lauf, von dem
        dieser Prozess nichts weiß. Einmal je Verbindung."""
        if self.flags is None or self.discovery_prefix is None:
            return
        gone = {key for key in egress.MQTT_FLAGS if key not in state} - self.dropped
        for topic, _config in discovery_messages(self.discovery_prefix, self.version, gone):
            self._publish(topic, b"", retain=True)
        self.seen -= gone
        self.dropped = (self.dropped | gone) - set(state)

    def _announce(self, prefix: str, fields: set) -> None:
        for topic, config in discovery_messages(prefix, self.version, fields):
            try:
                data = egress.mqtt_discovery(config)
            except egress.MqttRejected:
                self._withheld()
                continue
            self._publish(topic, data, retain=True)

    def _events(self, cfg: dict) -> None:
        if not cfg.get("events"):
            self.last_event_id = None
            return
        if self.last_event_id is None:
            self.last_event_id = int(self.events_max() or 0)     # ab jetzt – keine alten Ereignisse nachliefern
            return
        rows = self.events_after(self.last_event_id, EVENTS_BACKLOG)
        if len(rows) >= EVENTS_BACKLOG:
            newest = int(self.events_max() or 0)
            with self.lock:
                self.result["events_skipped"] += max(0, newest - self.last_event_id)
            self.last_event_id = newest
            return
        try:
            names, known = self.known()
        except Exception:  # noqa: BLE001 – ohne Schutz für eigene Namen lieber nichts senden
            names, known = None, None
        for row in rows[:EVENTS_PER_TICK]:
            self.last_event_id = max(self.last_event_id, int(row.get("id") or 0))
            if names is None:
                self._withheld()
                continue
            try:
                data = egress.mqtt_event(row, names, known)
            except egress.MqttRejected:
                self._withheld()
                continue
            self._publish(f"{cfg['prefix']}/event", data, retain=False)
            with self.lock:
                self.result["events_sent"] += 1

    def _discovery(self, cfg: dict) -> None:
        prefix = cfg["prefix"]
        if cfg.get("discovery"):
            if self.discovery_prefix == prefix:
                return
            self.dropped = set()
            self._announce(prefix, {*egress.MQTT_STATE_FIELDS, *self.seen})
            self.discovery_prefix = prefix
        elif self.discovery_prefix is not None:
            # Ausgeschaltet: die Einträge beim Broker löschen (leere Nachricht, retained).
            for topic, _config in discovery_messages(self.discovery_prefix, self.version):
                self._publish(topic, b"", retain=True)
            self.discovery_prefix = None

    def _retire_discovery(self, cfg: dict) -> None:
        """Neues Ziel oder Präfix bei bestehender Verbindung: Die Discovery-Einträge des alten Präfixes beim
        bisherigen Broker löschen (leer, retained), sonst bliebe in Home Assistant ein zweites Gerät dauerhaft
        „nicht verfügbar“. Bleiben Broker und Präfix gleich (etwa neuer Benutzer), bleiben die Einträge."""
        old = self.discovery_prefix
        if self.conn is None or old is None:
            return
        same_broker = origin((self.target or (None,))[0]) == origin(cfg.get("url"))
        if cfg.get("discovery") and same_broker and cfg.get("prefix") == old:
            return
        try:
            for topic, _config in discovery_messages(old, self.version):
                self._publish(topic, b"", retain=True)
        except MqttError:
            pass                           # Verbindung weg: _shutdown_locked() räumt auf
        self.discovery_prefix = None

    def _shutdown_locked(self) -> None:
        if self.conn is not None:
            prefix = (self.target or (None,) * 4)[3] or DEFAULT_PREFIX
            try:
                self.conn.publish(f"{prefix}/availability", AVAILABILITY_OFFLINE.encode(), qos=1, retain=True)
            except MqttError:
                pass
            self.conn.disconnect()
        self.conn = None
        self.target = None
        self.next_try = 0.0
        self.last_state_mono = None
        self.last_event_id = None
        self.discovery_prefix = None
        with self.lock:
            last_test = self.last_test
            self.result = self._blank()
            self.last_test = last_test

    def shutdown(self) -> None:
        """Sauber trennen: „offline“ senden, DISCONNECT, Socket zu."""
        with self.io:
            self._shutdown_locked()

    def wake(self) -> None:
        """Neue Einstellungen: beim nächsten Takt sofort versuchen (kein Warten auf das Backoff)."""
        self.next_try = 0.0

    # --- „Verbindung testen“ ---------------------------------------------------------------------------
    def test(self) -> dict:
        """Eigene Verbindung ohne Last Will: CONNECT, CONNACK, DISCONNECT – sendet nichts. Gebremst."""
        now = self.clock()
        with self.lock:
            if self.last_test is not None and now - self.last_test < TEST_GAP:
                raise TestRateLimited(f"Bitte {int(TEST_GAP)} s warten, bevor du erneut testest.")
            self.last_test = now
        try:
            cfg = dict(self.config())
        except Exception:  # noqa: BLE001
            cfg = {}
        if not str(cfg.get("url") or "").strip():
            return {"ok": False, "error": "config", "message": "Keine Broker-Adresse eingetragen"}
        try:
            cfg["prefix"] = validate_prefix(cfg.get("prefix"))
        except ValueError:
            cfg["prefix"] = DEFAULT_PREFIX
        try:
            conn = self.opener(cfg, client_id(), False)
        except MqttError as exc:
            return {"ok": False, "error": exc.code, "message": ERRORS[exc.code]}
        except Exception:  # noqa: BLE001
            return {"ok": False, "error": "protocol", "message": ERRORS["protocol"]}
        conn.disconnect()
        return {"ok": True, "error": None, "message": "Verbindung und Anmeldung erfolgreich"}

    def status(self, full: bool = False) -> dict:
        """Zustand für Dashboard, API und Metriken – ohne Adresse, Benutzer oder Passwort (Ziel nur mit full)."""
        cfg = self._config()
        with self.lock:
            res = dict(self.result) if cfg is not None else self._blank()
        out: dict[str, Any] = {
            "enabled": cfg is not None, "connected": bool(res["connected"]), "error": res["error"],
            "error_text": ERRORS.get(res["error"]) if res["error"] else None,
            "last_publish": res["last_publish"], "last_connect": res["last_connect"],
            "last_attempt": res["last_attempt"], "failures": res["failures"], "next_retry": res["next_retry"],
            "interval": cfg["interval"] if cfg else None, "prefix": cfg["prefix"] if cfg else None,
            "events": bool(cfg and cfg.get("events")), "discovery": bool(cfg and cfg.get("discovery")),
            "events_sent": res["events_sent"], "events_skipped": res["events_skipped"], "withheld": res["withheld"],
        }
        if full:
            try:
                raw = dict(self.config())
            except Exception:  # noqa: BLE001
                raw = {}
            parsed = origin(raw.get("url"))
            out["broker"] = f"{parsed[0]}://{parsed[1]}:{parsed[2]}" if parsed else ""
            out["user_set"] = bool(raw.get("user"))
            out["password_set"] = bool(raw.get("password"))
        return out


# ---------------------------------------------------------------------------
# Thread: läuft nur, solange MQTT eingeschaltet ist
# ---------------------------------------------------------------------------

PUBLISHER: Publisher | None = None
_THREAD: threading.Thread | None = None
_START_LOCK = threading.Lock()
_WAKE = threading.Event()
_STOP = threading.Event()


def configure(summary: Callable[[], dict] | None = None, version: str = "",
              flags: Callable[[dict], dict] | None = None) -> Publisher:
    pub = publisher()
    if flags is not None:
        pub.flags = flags
    if summary is not None:
        pub.summary = summary
    if version:
        pub.version = version
    return pub


def publisher() -> Publisher:
    global PUBLISHER
    with _START_LOCK:
        if PUBLISHER is None:
            PUBLISHER = Publisher()
        return PUBLISHER


def enabled(config: Callable[[], dict] = config_from_settings) -> bool:
    try:
        cfg = config()
    except Exception:  # noqa: BLE001
        return False
    return bool(cfg.get("enable")) and bool(str(cfg.get("url") or "").strip())


def running() -> bool:
    thread = _THREAD
    return thread is not None and thread.is_alive()


def _run(pub: Publisher, stop: threading.Event) -> None:
    global _THREAD
    while True:
        with _START_LOCK:
            # Unter der Sperre entscheiden: ensure_running() wartet, bis hier feststeht, ob der Thread endet.
            if stop.is_set() or not enabled(pub.config):
                if _THREAD is threading.current_thread():
                    _THREAD = None
                finished = True
            else:
                finished = False
        if finished:
            try:
                pub.shutdown()
            except Exception:  # noqa: BLE001
                pass
            return
        try:
            pub.tick()
        except Exception as exc:  # noqa: BLE001 – nie den Thread verlieren
            print(f"[web] MQTT: {type(exc).__name__}", flush=True)
        _WAKE.wait(TICK)
        _WAKE.clear()


def ensure_running() -> bool:
    """Startet den Thread, wenn MQTT eingeschaltet ist und er noch nicht läuft; weckt ihn sonst (neue
    Einstellungen gelten sofort). True = läuft."""
    global _THREAD
    pub = publisher()
    with _START_LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            pub.wake()
            _WAKE.set()
            return True
        if _STOP.is_set() or not enabled(pub.config):
            return False
        pub.wake()
        _THREAD = threading.Thread(target=_run, args=(pub, _STOP), daemon=True, name="mqtt")
        _THREAD.start()
        return True


def start(summary: Callable[[], dict] | None = None, version: str = "",
          flags: Callable[[dict], dict] | None = None) -> bool:
    """Beim Start des Servers: nur eingeschaltet ein Thread – sonst keine Verbindung, keine DNS-Abfrage."""
    configure(summary, version, flags)
    return ensure_running()


def stop(timeout: float = 3.0) -> None:
    """Beim Herunterfahren: Thread beenden lassen („offline“ und DISCONNECT)."""
    _STOP.set()
    _WAKE.set()
    thread = _THREAD
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout)


def status(full: bool = False) -> dict:
    return publisher().status(full)


def test() -> dict:
    return publisher().test()

