"""Benachrichtigungen: Ereignisse → Webhook, ntfy, Gotify, Apprise-API, E-Mail über das eigene Mail-Relay.

Ablauf
------
Ein eigener Thread („notify-router“) liest neue Ereignisse aus der Datenbank
(events.after_id) – sofort, wenn events.emit() ihn weckt, sonst alle 2 s (die
Supervisor-Ereignisse kommen per events.ingest_supervisor). Je Kanal prüft ein
ChannelRouter Filter, Entprellen und Problem/behoben-Paare und legt fertige
Meldungen in die Warteschlange des Kanals. Jeder Kanal hat einen eigenen
Sende-Thread mit begrenzter Warteschlange: Ein hängendes Ziel (Timeout 10 s,
drei Wiederholungen) hält weder die anderen Kanäle noch Messung oder
HTTP-Server auf.

Regeln je Kanal
---------------
* Filter: Mindeststufe (info/warn/crit) und Arten (leer = alle). Arten sind
  frei erweiterbar (Muster [a-z][a-z0-9_]*) – neue Ereignisquellen wie „Client-Uhr
  weicht ab“ brauchen hier keine Änderung.
* Schlüssel zum Entprellen: Art + Betreff (data.subject/service/device/client,
  sonst leer). Gleicher Schlüssel höchstens einmal je N Minuten.
* Problem (warn/crit) und „behoben“ (ein info-Ereignis mit demselben Schlüssel,
  solange das Problem offen ist) gehören zusammen: „GPS-Fix wieder da – Dauer 40 min“.
  „Behoben“ sind nur Ereignisse der Arten in RESOLVING_KINDS (echte Paare wie
  „Fix verloren/wieder da“) oder mit data.resolves = true – ein beliebiges
  info-Ereignis (z. B. ein neuer Kalibriervorschlag) schließt kein Problem.
  Ein Problem, das wegen Entprellens zurückgehalten wurde, wird nachgeholt, wenn
  es am Ende der Sperrzeit noch besteht – der letzte Stand kommt also immer an.
  Steigt die Stufe (warn → crit) über das zuletzt Gemeldete, geht das sofort
  hinaus; ein „crit“ nach einem gemeldeten „behoben“ ebenfalls (sonst stünde beim
  Empfänger „alles gut“, während ein Pflichtdienst gerade ausfällt).
* Wiederholung nach 30 s, 2 min, 10 min; danach verworfen und lokal als
  Ereignis (Art „notify“) vermerkt. Ereignisse der Art „notify“ werden nie
  verschickt (keine Schleife zwischen zwei kaputten Kanälen).
* Ratenlimit je Kanal (Standard 30 je Stunde, gleitend).
* Ereignisse mit data.notify = false bleiben lokal (1.5: GNSS-Hinweis/-Warnung unterhalb
  der Einstellung gnss_notify, Holdover-Test). data.notify = true heißt umgekehrt: hinaus, auch
  unterhalb der Mindeststufe des Kanals (die Art-Auswahl gilt weiter). Die Tageszusammenfassung lässt
  lokale Ereignisse ebenfalls weg; nur die wegen der Stundengrenze stillen Client-Alarme
  (data.over_limit) stehen darin.
* data.standalone = true: Die Meldung steht für sich (kein offenes Problem, kein „behoben“),
  z. B. „Neues Gerät fragt nach der Zeit“ (1.5, Clients 3).

Datenschutz
-----------
Jede Meldung läuft durch egress.notify_message (Zweck „notify“): nur die Felder
der Positivliste, Texte gefiltert (Koordinaten, öffentliche IPs, eigene
Hostnamen …), danach check_no_leaks und backstop. Ereignisdaten (data) gehen nie
hinaus. Meldungen über ein Gerät (Art „clients“, 1.5) nennen den eigenen Gerätenamen statt der
Adresse; LAN-Adressen nur mit dem Schalter notify_lan_addresses (Standard aus). Ziele: nur http/https, keine Weiterleitungen, keine Proxys, Antwort
höchstens 64 KiB. Tokens stehen in SQLite (Datei 600), werden in UI/API nur als
„gesetzt“ gezeigt und landen nie in Ereignissen oder im Diagnosepaket.

E-Mail (1.16)
-------------
Reine Text-Mails über das eigene Mail-Relay (smtplib): SMTPS (Port 465) oder STARTTLS (587), Zertifikat
und Hostname werden immer geprüft (optional mit eigener CA-Datei aus dem Datenverzeichnis, wie bei MQTT);
unverschlüsselt (25) nur an Adressen im eigenen Netz – geprüft beim Speichern und nach der Namensauflösung.
Server, Port und Verschlüsselung stehen in der Adresse (smtps://, smtp://, smtp+plain://), Absender,
Empfänger (höchstens 5), Benutzer, eigene CA-Datei und die Tageszusammenfassung als JSON im Feld „topic“;
das Passwort ist das Geheimnis des Kanals (secret) und wird wie ein Token behandelt. Betreff und
Kopfzeilen enthalten keine Steuerzeichen (kein CR/LF), der Text kommt aus dem egress-Filter. Die EHLO-
Kennung und die Message-ID nennen nie den eigenen Hostnamen; der Date-Kopf steht in UTC, die Uhrzeiten im Text
in Ortszeit des Servers wie bei den anderen Kanälen.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import math
import re
import secrets
import smtplib
import socket
import sqlite3
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from email import policy as email_policy
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Any, Callable

import egress
import events
import netguard
import numfmt
import settings
import store
import textsafe

CHANNEL_TYPES = ("webhook", "ntfy", "gotify", "apprise", "email")
TYPE_LABELS = {"webhook": "Webhook (JSON)", "ntfy": "ntfy", "gotify": "Gotify", "apprise": "Apprise-API",
               "email": "E-Mail"}
LEVELS = events.LEVELS
LEVEL_LABELS = {"info": "Info", "warn": "Warnung", "crit": "Kritisch"}
KIND_LABELS = {
    "service": "Dienste", "reload": "Neuladen", "settings": "Einstellungen", "source": "Zeitquellen",
    "gps": "GPS", "pps": "PPS", "calibration": "Kalibrierung", "cert": "Zertifikat",
    "leap": "Schaltsekunde", "startup": "Start", "clients": "Clients", "api": "API", "dns": "DNS für ntp-gui",
    "update": "Update-Hinweis", "pi": "Pi-Zustand", "access": "Zugang", "heartbeat": "Lebenszeichen",
    "backup": "Sicherung", "peer": "Meine Server", "ptp": "PTP", "device": "Eigene Geräte",
    "autopilot": "Autopilot", "other": "Sonstiges",
}
# Seite im Dashboard, auf die der Link einer Meldung zeigt – Pfade wie die Routen in
# app/static/js/routes.js (seit 1.6; alte Pfade leitet das Dashboard weiter).
KIND_PAGES = {"gps": "gps", "pps": "gps", "calibration": "gps", "source": "quellen", "clients": "clients",
              "service": "system/diagnose", "reload": "system/diagnose", "cert": "system/einstellungen",
              "settings": "system/einstellungen", "leap": "quellen", "dns": "system/einstellungen",
              "update": "system/einstellungen", "pi": "uhr/hardware",
              "access": "system/einstellungen", "heartbeat": "system/benachrichtigungen",
              "backup": "system/einstellungen", "peer": "system/instanzen", "ptp": "uhr/ptp",
              "device": "clients", "autopilot": "system/autopilot"}

MAX_CHANNELS = 10
QUEUE_MAX = 50                     # Meldungen je Kanal; bei Überlauf fällt die älteste weg
RETRY_DELAYS = (30.0, 120.0, 600.0)
TIMEOUT = 10.0
MAX_RESPONSE = 64 * 1024
POLL_SECONDS = 2.0
BATCH = 200
UNSAVED_MAX = 1000   # mehr als events.py zurückhält
ROUTER_STATE_PREFIX = "router:"       # notify_meta: Zustand je Kanal (offene Probleme, Entprellen)
ROUTER_STATE_KEYS = 500               # höchstens so viele Betreffe je Kanal sichern
ROUTER_STATE_EVERY = 10.0             # s – Zustand höchstens so oft schreiben (außer beim Beenden)
BACKLOG_SECONDS = 300.0            # nach einem Neustart: ältere, noch nicht verschickte Ereignisse verwerfen
DEFAULT_DEBOUNCE_MIN = 15
DEFAULT_RATE_PER_HOUR = 30
CRIT_RATE_PER_HOUR = 30  # crit-Meldungen je Kanal und Stunde – zusätzlich zu rate_per_hour, nicht darin
KNOWN_NAMES_TTL = 600.0

SERVER_EXAMPLES = {"ntfy": "https://ntfy.sh", "gotify": "http://gotify.lan", "apprise": "http://apprise:8000"}

_NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")
_TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_ID_RE = re.compile(r"^[a-z0-9]{8,16}$")
_SECRET_RE = re.compile(r"^[\x21-\x7e]{1,512}$")           # Token: druckbar, ohne Leerzeichen
_APPRISE_URLS_RE = re.compile(r"^[\x20-\x7e]{1,2000}$")   # Apprise-URLs: mehrere, durch Leerzeichen/Komma

_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS notify_channels (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        type TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        url TEXT NOT NULL,
        topic TEXT NOT NULL DEFAULT '',
        secret TEXT NOT NULL DEFAULT '',
        min_level TEXT NOT NULL DEFAULT 'warn',
        kinds TEXT NOT NULL DEFAULT '[]',
        debounce_min INTEGER NOT NULL DEFAULT 15,
        rate_per_hour INTEGER NOT NULL DEFAULT 30,
        resolved INTEGER NOT NULL DEFAULT 1,
        created REAL NOT NULL,
        updated REAL NOT NULL,
        last_attempt REAL,
        last_ok REAL,
        last_error TEXT,
        last_error_t REAL,
        sent INTEGER NOT NULL DEFAULT 0,
        failed INTEGER NOT NULL DEFAULT 0,
        dropped INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS notify_meta (key TEXT PRIMARY KEY, value TEXT);
    """,
]

_READY: dict[str, Any] = {"db": None}
_DB_LOCK = threading.Lock()


def _ensure() -> None:
    db = store.path()
    if _READY["db"] != db:
        store.migrate("notify", _SCHEMA)
        _READY["db"] = db


_META_TABLE = "CREATE TABLE IF NOT EXISTS notify_meta (key TEXT PRIMARY KEY, value TEXT)"


def _meta_retry(action: Callable[[], Any]) -> Any:
    """Zugriff auf notify_meta; fehlt die Tabelle (beschädigte oder von Hand bearbeitete Datenbank),
    wird sie einmal neu angelegt und der Zugriff wiederholt."""
    _ensure()
    try:
        return action()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        store.execute(_META_TABLE)
        return action()


def meta_get(key: str) -> str | None:
    """Kleiner Schlüssel-Wert-Speicher in notify_meta (Zustand, der einen Neustart überleben soll)."""
    try:
        rows = _meta_retry(lambda: store.query("SELECT value FROM notify_meta WHERE key=?", (str(key),)))
        return str(rows[0][0]) if rows and rows[0][0] is not None else None
    except Exception:  # noqa: BLE001 – ohne gespeicherten Zustand geht es auch
        return None


def meta_keys(prefix: str) -> list[str]:
    """Schlüssel in notify_meta, die mit prefix beginnen (leer, wenn die Tabelle nicht lesbar ist)."""
    try:
        rows = _meta_retry(lambda: store.query("SELECT key FROM notify_meta"))
        return [str(row[0]) for row in rows if str(row[0]).startswith(prefix)]
    except Exception:  # noqa: BLE001
        return []


def meta_set(key: str, value: str | None) -> bool:
    """Wert setzen (None: löschen). False, wenn die Datenbank nicht schreibbar ist."""
    try:
        if value is None:
            _meta_retry(lambda: store.execute("DELETE FROM notify_meta WHERE key=?", (str(key),)))
        else:
            _meta_retry(lambda: store.execute("INSERT INTO notify_meta(key, value) VALUES(?, ?) ON CONFLICT(key) "
                                              "DO UPDATE SET value=excluded.value", (str(key), str(value))))
        return True
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# Zustand über einen Neustart: mit Zeitstempel, damit sehr alter Zustand verfällt
# ---------------------------------------------------------------------------

STATE_MAX_AGE = 24 * 3600.0   # s – älterer gespeicherter Zustand gilt nicht mehr (Container lange aus)
STATE_REFRESH = 3600.0        # s – unveränderten Zustand so oft neu stempeln (sonst „altert“ er im Betrieb)
STATE_FORMAT = 2              # 1.9–1.11 speicherten den Zustand ohne Hülle und ohne Zeitstempel
# Der Zustand der Kanäle verfällt etwas früher als der Zustand der Quellen (Zeitwächter-Ping, Client-Alarme):
# Jeder Eintrag wird für sich neu gestempelt (höchstens alle STATE_REFRESH s, der Ping erst nach dem
# nächsten Versuch, also bis zu STATE_REFRESH + eine Stunde später). Ohne diesen Abstand könnte nach einem
# Stromausfall die Quelle ihr „gemeldet“ vergessen, während der Kanal den Betreff noch offen hält – dann
# käme nie „behoben“, und jeder spätere Ausfall gälte als „schon gemeldet“.
ROUTER_STATE_MAX_AGE = STATE_MAX_AGE - 3 * STATE_REFRESH
# Nach einem Neustart übernommene offene Betreffe warten so lange auf eine erneute Problem-Meldung ihrer
# Quelle. Kommt keine, ist offen, ob das Problem vorbei ist: Viele Quellen übernehmen ihren Ausgangszustand
# ohne Ereignis, ob gesund oder gestört. Der Betreff bleibt dann offen, damit ein späteres „behoben“
# zugestellt wird, gilt aber nicht mehr als „schon gemeldet“: Ein späterer Ausfall geht wieder hinaus.
ROUTER_RESTORE_GRACE = 3600.0
TARGET_KEY = "target_key"     # notify_meta: lokaler Zufallsschlüssel für die Ziel-Kennungen (target_id)


def _target_key() -> bytes | None:
    """Lokaler Schlüssel der Ziel-Kennungen: beim ersten Bedarf zufällig erzeugt, bleibt in notify_meta (nicht
    in Sicherungen oder Diagnosepaketen). None, wenn die Datenbank nicht les- oder schreibbar ist."""
    key = meta_get(TARGET_KEY)
    if not key:
        try:
            _meta_retry(lambda: store.execute("INSERT INTO notify_meta(key, value) VALUES(?, ?) "
                                              "ON CONFLICT(key) DO NOTHING", (TARGET_KEY, secrets.token_hex(32))))
        except Exception:  # noqa: BLE001
            return None
        key = meta_get(TARGET_KEY)
    if not key or not re.fullmatch(r"[0-9a-f]{64}", key):
        return None
    return bytes.fromhex(key)


def target_id(*parts: str) -> str | None:
    """Kennung eines Ziels (Art, Adresse …) für gespeicherten Zustand: „gleiches Ziel wie vorher?“. Ein HMAC
    mit dem lokalen Schlüssel – nie die Adresse selbst, und ohne den Schlüssel nicht aus einer vermuteten
    Adresse nachzurechnen. None, wenn kein Schlüssel verfügbar ist (dann gilt das Ziel als „anders“)."""
    key = _target_key()
    if key is None:
        return None
    text = "\n".join(str(p) for p in parts).encode("utf-8", "replace")
    return hmac.new(key, text, hashlib.sha256).hexdigest()[:32]


def _channel_target(channel: dict) -> tuple[str, str, str]:
    """Wohin ein Kanal meldet (Art, Adresse, Thema) – ein anderes Ziel übernimmt keinen alten Zustand."""
    return (str(channel.get("type") or ""), str(channel.get("url") or ""), str(channel.get("topic") or ""))


def _wrap_router_state(channel: dict, state: dict) -> dict:
    return {"target": target_id("kanal", *_channel_target(channel)), "subjects": state}


def _unwrap_router_state(channel: dict, payload: Any) -> tuple[Any, bool]:
    """Gespeicherten Kanalzustand prüfen → (Betreffe oder None, Ziel passt). Ohne Hülle (älteres Format)
    wird er übernommen – das Ziel ist dann unbekannt."""
    if isinstance(payload, dict) and set(payload) == {"target", "subjects"}:
        stored = payload.get("target")
        now = target_id("kanal", *_channel_target(channel))
        if not isinstance(stored, str) or now is None or not hmac.compare_digest(stored, now):
            return None, False
        return payload.get("subjects"), True
    return payload, True


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def stamp(payload: Any, now: float | None = None) -> str:
    """Zustand mit Speicherzeit (Uhrzeit) als JSON-Text für notify_meta."""
    saved = time.time() if now is None else now
    return _canonical({"v": STATE_FORMAT, "saved": round(saved, 3), "state": payload})


def unstamp(raw: str | None, now: float | None = None, max_age: float = STATE_MAX_AGE) -> tuple[Any, str]:
    """Gespeicherten Zustand lesen → (Zustand oder None, Grund).

    Grund: „ok“, „alt“ (älteres Format ohne Zeitstempel, wird übernommen), „leer“, „kaputt“ oder
    „abgelaufen“ (älter als max_age – oder die Uhr steht nach dem Neustart weit vor). Liegt die
    Speicherzeit in der Zukunft, ist die Uhr nach dem Neustart noch nicht gestellt (Pi ohne RTC):
    Das Alter ist dann unbekannt, der Zustand gilt – ein kurzer Neustart ist der häufige Fall.
    Beim älteren Format schätzt die jüngste enthaltene Uhrzeit (last_sent, open_since, Zeit einer
    zurückgehaltenen Meldung) das Alter; ohne solche Zeiten (Liste der Client-Alarme) wird er übernommen."""
    if not raw:
        return None, "leer"
    try:
        data = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return None, "kaputt"
    if isinstance(data, dict) and data.get("v") == STATE_FORMAT and "state" in data:
        saved = _num(data.get("saved"))
        if saved is None:
            return None, "kaputt"
        now = time.time() if now is None else now
        if now - saved > max_age:
            return None, "abgelaufen"
        return data["state"], "ok"
    if isinstance(data, dict) and "v" in data:
        return None, "kaputt"   # unbekanntes (neueres) Format: lieber ohne Zustand starten
    newest = _legacy_newest(data)
    if newest is not None and (time.time() if now is None else now) - newest > max_age:
        return None, "abgelaufen"
    return data, "alt"


def _legacy_newest(data: Any) -> float | None:
    """Jüngste Uhrzeit im Zustand eines Kanals im älteren Format (None, wenn keine enthalten ist)."""
    if not isinstance(data, dict):
        return None
    newest = None
    for item in list(data.values())[:ROUTER_STATE_KEYS]:
        if not isinstance(item, dict):
            continue
        pending = item.get("pending")
        times = [item.get("last_sent"), item.get("open_since"),
                 pending.get("t") if isinstance(pending, dict) else None]
        for value in times:
            value = _num(value)
            if value is not None and (newest is None or value > newest):
                newest = value
    return newest


class SavedState:
    """Ein Eintrag in notify_meta mit Zeitstempel. save() schreibt nur bei Änderung, beim Neu-Stempeln
    (alle STATE_REFRESH s) oder mit restamp (Herunterfahren) – das hält die Schreiblast klein."""

    def __init__(self, key: str, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time, max_age: float = STATE_MAX_AGE) -> None:
        self.key = key
        self.max_age = max_age
        self.clock = clock
        self.wall = wall
        self.text: str | None = None
        self.saved_at = float("-inf")
        self.reason = "leer"

    def load(self) -> Any:
        """Zustand nach dem Start (None, wenn keiner, kaputt oder abgelaufen; Unbrauchbares wird gelöscht)."""
        raw = meta_get(self.key)
        payload, self.reason = unstamp(raw, self.wall(), self.max_age)
        if payload is None and raw:
            meta_set(self.key, None)
        if payload is not None:
            self.text = _canonical(payload)
            self.saved_at = float("-inf")  # gleich neu stempeln: das Alter zählt ab jetzt neu
        return payload

    def save(self, payload: Any, restamp: bool = False) -> bool:
        try:
            text = _canonical(payload)
        except (TypeError, ValueError, RecursionError):
            return False
        if not restamp and text == self.text and self.clock() - self.saved_at < STATE_REFRESH:
            return False
        if meta_set(self.key, stamp(payload, self.wall())):
            self.text, self.saved_at = text, self.clock()
            return True
        return False

    def clear(self) -> None:
        if meta_set(self.key, None):
            self.text, self.saved_at = None, float("-inf")


class NotifyError(ValueError):
    """Eingabe für einen Kanal ist ungültig (→ HTTP 422 mit deutscher Meldung). code: Fehlercode der Antwort
    (apiv1.ERROR_CODES), None = VALIDATION."""

    def __init__(self, message: str = "", code: str | None = None):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Kanäle: prüfen, speichern, maskiert ausgeben
# ---------------------------------------------------------------------------

_COLUMNS = ("id", "name", "type", "enabled", "url", "topic", "secret", "min_level", "kinds", "debounce_min",
            "rate_per_hour", "resolved", "created", "updated", "last_attempt", "last_ok", "last_error",
            "last_error_t", "sent", "failed", "dropped")


def _row(values: tuple) -> dict:
    item = dict(zip(_COLUMNS, values))
    try:
        kinds = json.loads(item["kinds"] or "[]")
    except ValueError:
        kinds = []
    item["kinds"] = [k for k in kinds if isinstance(k, str) and _KIND_RE.match(k)]
    item["enabled"] = bool(item["enabled"])
    item["resolved"] = bool(item["resolved"])
    return item


def _load_all() -> list[dict]:
    _ensure()
    rows = store.query("SELECT " + ", ".join(_COLUMNS) + " FROM notify_channels ORDER BY created, id")
    return [_row(r) for r in rows]


def _int_in(value: Any, low: int, high: int, what: str) -> int:
    if isinstance(value, bool):
        raise NotifyError(f"{what}: Zahl erwartet")
    try:
        number = int(str(value).strip()) if not isinstance(value, int) else value
    except (TypeError, ValueError):
        raise NotifyError(f"{what}: Zahl erwartet") from None
    if not low <= number <= high:
        raise NotifyError(f"{what}: {low} bis {high}")
    return number


# Namen, die nur im eigenen Netz auflösen – dorthin darf ein Token auch über http:// gehen
# (typisch: Apprise- oder ntfy-Container daneben). Gleiche Liste wie beim Host-Schutz des Dashboards.
LOCAL_SUFFIXES = (".localhost", ".local", ".lan", ".home.arpa", ".internal", ".home", ".corp", ".localdomain",
                  ".intranet", ".private")


def _origin(url: str) -> tuple[str, str, int | None]:
    """(Schema, Host, Port) – wohin eine Anfrage tatsächlich geht."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        return parts.scheme.lower(), (parts.hostname or "").lower().rstrip("."), port
    except ValueError:
        return "", "", None


def local_host(host: str) -> bool:
    """IP im eigenen Netz (privat, Loopback, link-local) oder ein Name, der nur lokal auflöst."""
    host = (host or "").strip("[]").lower().rstrip(".")
    ip = netguard.literal(host)
    if ip is None:
        return bool(host) and ("." not in host or host.endswith(LOCAL_SUFFIXES) or host == "localhost")
    return netguard.local_address(ip) or ip.is_link_local


def url_hidden(url: str) -> bool:
    """Hat die Adresse einen Pfad oder eine Abfrage? Dort stecken bei vielen Zielen Zugangsdaten
    (Home-Assistant-Webhook-ID, Discord-/Slack-Token, ?auth=…) – in UI/API wird sie dann gekürzt."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return True
    return parts.path not in ("", "/") or bool(parts.query) or bool(parts.fragment)


def display_url(url: str) -> str:
    """Adresse für UI/API: Schema, Host und Port – Pfad und Abfrage nur als „/…“."""
    if not url_hidden(url):
        return url
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}/…"


LOOPBACK_HINT = ("Läuft der Dienst auf demselben Rechner (z. B. Apprise bei network_mode: host), setz "
                 "OUTBOUND_TARGETS=loopback in der Compose-Datei.")


def _blocked_literal(url: str, env: dict | None = None) -> str | None:
    """Steht schon in der Adresse ein gesperrtes Ziel (IP-Adresse in jeder Schreibweise oder localhost)?
    Dann beim Speichern, beim Start und bei der Zustellung sagen, warum. Namen prüft erst die Zustellung –
    nach der Auflösung (netguard). Die Meldung nennt nur, was ohnehin in der Adresse steht."""
    _scheme, host, _port = _origin(url)
    target = netguard.literal(host)
    if target is None and (host == "localhost" or host.endswith(".localhost")):
        target = ipaddress.ip_address("127.0.0.1")
    if target is None:
        return None
    why = netguard.reason(target, "notify", env)
    if why is None:
        return None
    hint = f" {LOOPBACK_HINT}" if netguard.unwrap(target).is_loopback else ""
    return f"Dieses Ziel ist gesperrt ({why}).{hint}"


def blocked_channels(env: dict | None = None) -> list[tuple[dict, str]]:
    """Eingeschaltete gespeicherte Kanäle, deren Adresse ein gesperrtes Ziel nennt – z. B. Apprise unter
    http://127.0.0.1:8000 aus einer Einrichtung vor 1.9, in der Loopback noch erlaubt war."""
    try:
        rows = _load_all()
    except Exception:
        return []
    out = []
    for channel in rows:
        why = _blocked_literal(channel["url"], env) if channel["enabled"] else None
        if why:
            out.append((channel, why))
    return out


def warn_blocked_channels(env: dict | None = None) -> int:
    """Beim Start: je betroffenem Kanal eine Warnung ins Container-Log und ins Ereignisprotokoll (nur
    Kennung und Art, nie die Adresse). Sonst fiele ein solcher Kanal nach dem Update ohne Hinweis aus."""
    found = blocked_channels(env)
    for channel, why in found:
        text = f"Benachrichtigungskanal {_label(channel)}: {why}"
        print(f"[notify] WARNUNG: {text}", file=sys.stderr, flush=True)
        events.emit("notify", "warn", text, {"channel": channel["id"], "reason": "blocked"})
    return len(found)


def _http_target(kind: str, data: dict, base: dict) -> tuple[str, str]:
    """Adresse und Thema/Schlüssel der HTTP-Kanäle (Webhook, ntfy, Gotify, Apprise) prüfen."""
    url = str(data.get("url") or "").strip() or str(base.get("url", "")).strip()
    if not settings.http_url_ok(url):
        raise NotifyError("Adresse: http:// oder https:// mit Hostname oder IP, ohne Leerzeichen. Zugangsdaten "
                          "gehören ins Token-Feld, nicht in die Adresse.")
    blocked = _blocked_literal(url)
    if blocked:
        raise NotifyError(f"Adresse: {blocked}", code="NETGUARD_BLOCKED")
    topic = str(data.get("topic", base.get("topic", "")) or "").strip()
    if kind in ("ntfy", "gotify", "apprise"):
        parts = urllib.parse.urlsplit(url)
        if parts.query or parts.fragment or "#" in url:
            raise NotifyError(f"Adresse ({TYPE_LABELS[kind]}): nur die Server-Adresse ohne ?… und #…, "
                              f"z. B. {SERVER_EXAMPLES[kind]}")
        if kind == "ntfy":
            # Gewohnte Form „https://ntfy.sh/<thema>“: Thema herausnehmen – JSON geht an die Wurzel.
            segments = parts.path.rstrip("/").split("/")
            last = segments[-1] if len(segments) > 1 else ""
            if last and (last == topic or (not topic and _TOPIC_RE.match(last))):
                topic = last
                url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, "/".join(segments[:-1]) or "", "", ""))
    if kind == "ntfy" and not _TOPIC_RE.match(topic):
        raise NotifyError("Thema (ntfy): 1 bis 64 Zeichen aus Buchstaben, Ziffern, _ und -")
    if kind == "apprise" and topic and not _TOPIC_RE.match(topic):
        raise NotifyError("Schlüssel (Apprise): 1 bis 64 Zeichen aus Buchstaben, Ziffern, _ und -")
    return url, (topic if kind in ("ntfy", "apprise") else "")


def validate(data: dict, existing: dict | None = None) -> dict:
    """Eingabe aus dem Dashboard → gespeicherte Felder. Positivliste je Feld, wirft NotifyError.

    secret: fehlt oder None → bisheriges behalten (nur, solange Art und Ziel – Schema, Host, Port –
    gleich bleiben); "" → löschen; sonst ersetzen. url: fehlt oder "" bei einem bestehenden Kanal →
    bisherige behalten (UI/API zeigen Pfade nur gekürzt, siehe display_url)."""
    if not isinstance(data, dict):
        raise NotifyError("JSON-Objekt erwartet")
    base = dict(existing or {})
    out: dict[str, Any] = {}
    name = " ".join(str(data.get("name", base.get("name", ""))).split())
    if not _NAME_RE.match(name):
        raise NotifyError("Name: 1 bis 64 Zeichen, ohne Steuerzeichen")
    out["name"] = name
    kind = str(data.get("type", base.get("type", ""))).strip()
    if kind not in CHANNEL_TYPES:
        raise NotifyError("Art des Kanals: " + ", ".join(CHANNEL_TYPES))
    out["type"] = kind
    if kind == "email":
        url, topic = email_validate(data, base)
    else:
        url, topic = _http_target(kind, data, base)
    out["url"] = url
    out["topic"] = topic
    if "secret" in data and data["secret"] is not None:
        secret = str(data["secret"])
        if kind != "email" or not secret.strip():
            # Mailpasswörter bleiben, wie eingegeben (Leerzeichen am Rand sind dort erlaubt);
            # nur eine leere bzw. reine Leerzeichen-Eingabe zählt als leer.
            secret = secret.strip()
    else:
        secret = str(base.get("secret") or "")
        if secret and (kind != base.get("type") or _origin(url) != _origin(str(base.get("url") or ""))):
            # Sonst könnte jemand mit Schreibrecht das Ziel auf den eigenen Server umbiegen und bekäme
            # das „maskierte“ Token (oder die Apprise-URLs mit Mail-Passwort) zugeschickt.
            raise NotifyError("Das Ziel hat sich geändert. Bitte Token oder Passwort neu eingeben oder „entfernen“ wählen. "
                              "Das gespeicherte geht nicht an ein neues Ziel.")
    if kind == "email":
        _email_secret_check(secret, topic)
    elif secret:
        pattern = _APPRISE_URLS_RE if kind == "apprise" else _SECRET_RE
        if not pattern.match(secret):
            raise NotifyError("Token: druckbare Zeichen ohne Leerzeichen, höchstens 512"
                              if kind != "apprise" else "Apprise-URLs: höchstens 2000 druckbare Zeichen")
        scheme, host, _port = _origin(url)
        if scheme != "https" and not local_host(host):
            raise NotifyError("Ein Token geht nur über https:// oder an eine Adresse im eigenen Netz, z. B. "
                              "http://ntfy.lan oder http://192.168.1.5. Sonst wäre es "
                              "unterwegs mitlesbar.")
    if kind == "gotify" and not secret:
        raise NotifyError("Gotify braucht das App-Token")
    if kind == "apprise" and not topic and not secret:
        raise NotifyError("Apprise braucht einen Schlüssel (gespeicherte Konfiguration) oder Apprise-URLs")
    out["secret"] = secret
    level = str(data.get("min_level", base.get("min_level", "warn"))).strip()
    if level not in LEVELS:
        raise NotifyError("Mindeststufe: info, warn oder crit")
    out["min_level"] = level
    kinds = data.get("kinds", base.get("kinds", []))
    if isinstance(kinds, str):
        kinds = [k for k in re.split(r"[\s,]+", kinds) if k]
    if not isinstance(kinds, list) or len(kinds) > 40:
        raise NotifyError("Arten: Liste erwartet")
    clean = []
    for item in kinds:
        text = str(item).strip()
        if not _KIND_RE.match(text):
            raise NotifyError(f"Unbekannte Art „{text[:32]}“")
        if text not in clean:
            clean.append(text)
    out["kinds"] = clean
    out["debounce_min"] = _int_in(data.get("debounce_min", base.get("debounce_min", DEFAULT_DEBOUNCE_MIN)),
                                  0, 1440, "Pause für dieselbe Meldung")
    out["rate_per_hour"] = _int_in(data.get("rate_per_hour", base.get("rate_per_hour", DEFAULT_RATE_PER_HOUR)),
                                   1, 600, "Höchstens je Stunde")
    for key, default in (("enabled", True), ("resolved", True)):
        value = data.get(key, base.get(key, default))
        try:
            out[key] = settings._as_bool(value)
        except settings.ValidationError as exc:
            raise NotifyError(f"{key}: {exc}") from None
    return out


def public(channel: dict, queued: int = 0) -> dict:
    """Kanal für UI/API: Geheimnis nur als „gesetzt“, Adresse ohne Pfad/Abfrage (url_hidden)."""
    return {
        "id": channel["id"], "name": channel["name"], "type": channel["type"],
        "type_label": TYPE_LABELS.get(channel["type"], channel["type"]),
        "enabled": channel["enabled"], "url": display_url(channel["url"]),
        "url_hidden": url_hidden(channel["url"]), "topic": "" if channel["type"] == "email" else channel["topic"],
        "secret_set": bool(channel.get("secret")), "min_level": channel["min_level"],
        "kinds": list(channel["kinds"]), "debounce_min": channel["debounce_min"],
        "rate_per_hour": channel["rate_per_hour"], "resolved": channel["resolved"],
        "created": channel["created"], "updated": channel["updated"],
        "status": status_of(channel, queued),
        **({"email": email_public(channel)} if channel["type"] == "email" else {}),
    }


def status_of(channel: dict, queued: int = 0) -> dict:
    """Letzter Zustellstand – ohne Adresse und Token (auch für Lese-Schlüssel)."""
    last_ok, last_err_t = channel.get("last_ok"), channel.get("last_error_t")
    state = "never"
    if last_ok and (not last_err_t or last_ok >= last_err_t):
        state = "ok"
    elif last_err_t:
        state = "error"
    if not channel.get("enabled"):
        state = "off"
    return {"state": state, "last_attempt": channel.get("last_attempt"), "last_ok": last_ok,
            "last_error": channel.get("last_error"),
            "last_error_t": last_err_t, "sent": channel.get("sent", 0), "failed": channel.get("failed", 0),
            "dropped": channel.get("dropped", 0), "queued": queued}


def list_channels() -> list[dict]:
    try:
        rows = _load_all()
    except Exception:
        return []
    return [public(c, NOTIFIER.queued(c["id"])) for c in rows]


def get_channel(channel_id: str) -> dict | None:
    for channel in _load_all():
        if channel["id"] == channel_id:
            return channel
    return None


def save_channel(data: dict) -> dict:
    """Anlegen (ohne id) oder ändern (mit id). Gibt den öffentlichen Kanal zurück."""
    with _DB_LOCK:
        channel_id = str(data.get("id") or "").strip()
        now = time.time()
        if channel_id:
            if not _ID_RE.match(channel_id):
                raise NotifyError("Diesen Kanal gibt es nicht (mehr)")
            existing = get_channel(channel_id)
            if existing is None:
                raise NotifyError("Diesen Kanal gibt es nicht (mehr)")
            clean = validate(data, existing)
            with store.transaction() as conn:
                conn.execute("UPDATE notify_channels SET name=?, type=?, enabled=?, url=?, topic=?, secret=?, "
                             "min_level=?, kinds=?, debounce_min=?, rate_per_hour=?, resolved=?, updated=? "
                             "WHERE id=?",
                             (clean["name"], clean["type"], int(clean["enabled"]), clean["url"], clean["topic"],
                              clean["secret"], clean["min_level"], json.dumps(clean["kinds"]),
                              clean["debounce_min"], clean["rate_per_hour"], int(clean["resolved"]), now,
                              channel_id))
            title = "Benachrichtigungskanal geändert"
        else:
            if len(_load_all()) >= MAX_CHANNELS:
                raise NotifyError(f"Höchstens {MAX_CHANNELS} Kanäle")
            clean = validate(data)
            channel_id = secrets.token_hex(5)
            with store.transaction() as conn:
                conn.execute("INSERT INTO notify_channels(id, name, type, enabled, url, topic, secret, min_level, "
                             "kinds, debounce_min, rate_per_hour, resolved, created, updated) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (channel_id, clean["name"], clean["type"], int(clean["enabled"]), clean["url"],
                              clean["topic"], clean["secret"], clean["min_level"], json.dumps(clean["kinds"]),
                              clean["debounce_min"], clean["rate_per_hour"], int(clean["resolved"]), now, now))
            title = "Benachrichtigungskanal angelegt"
    # Nur Kennung und Art ins Protokoll – nie Adresse oder Token.
    events.emit("settings", "info", f"{title}: {channel_id}", {"channel": channel_id, "type": clean["type"]})
    NOTIFIER.reload()
    channel = get_channel(channel_id)
    return public(channel, NOTIFIER.queued(channel_id))


def delete_channel(channel_id: str) -> bool:
    channel_id = str(channel_id or "")
    if not _ID_RE.match(channel_id):
        return False
    with _DB_LOCK:
        _ensure()
        removed = store.execute("DELETE FROM notify_channels WHERE id=?", (channel_id,))
    if removed:
        meta_set(ROUTER_STATE_PREFIX + channel_id, None)
        meta_set(DIGEST_PREFIX + channel_id, None)
        events.emit("settings", "info", f"Benachrichtigungskanal gelöscht: {channel_id}", {"channel": channel_id})
        NOTIFIER.reload()
    return bool(removed)


# Zustellungen je Kanal-Art seit dem Start (ntpgui_notify_*_total). Nur die Art als Label – nie Kennung,
# Name oder Adresse eines Kanals. Im Speicher, damit gelöschte Kanäle die Summe nicht schrumpfen lassen.
_TALLY: dict[str, dict[str, int]] = {}
_TALLY_LOCK = threading.Lock()


def _tally(kind: str | None, ok: bool, dropped: int, attempt: bool) -> None:
    if kind not in CHANNEL_TYPES:
        return
    with _TALLY_LOCK:
        row = _TALLY.setdefault(kind, {"ok": 0, "failed": 0, "dropped": 0})
        if attempt:
            row["ok" if ok else "failed"] += 1
        if dropped:
            row["dropped"] += int(dropped)


def _record(channel_id: str, ok: bool, error: str | None = None, dropped: int = 0, attempt: bool = True,
            kind: str | None = None) -> None:
    _tally(kind, ok, dropped, attempt)
    now = time.time()
    try:
        _ensure()
        if attempt and ok:
            store.execute("UPDATE notify_channels SET last_attempt=?, last_ok=?, sent=sent+1 WHERE id=?",
                          (now, now, channel_id))
        elif attempt:
            store.execute("UPDATE notify_channels SET last_attempt=?, last_error=?, last_error_t=?, "
                          "failed=failed+1 WHERE id=?", (now, textsafe.clean(error or "Fehler", 200) or "Fehler", now, channel_id))
        if dropped:
            store.execute("UPDATE notify_channels SET dropped=dropped+? WHERE id=?", (int(dropped), channel_id))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Regeln: Filter, Entprellen, Problem/behoben
# ---------------------------------------------------------------------------

# Arten, deren info-Ereignisse wirklich ein vorheriges Problem beenden („wieder da“, „läuft wieder“,
# „erneuert“, „wieder im Rahmen“ …). Andere Arten (Kalibrierung, Einstellungen, Sonstiges) haben keine
# solchen Paare. Neue Quellen können data.resolves = true/false setzen, ohne hier etwas zu ändern.
RESOLVING_KINDS = ("gps", "pps", "service", "source", "reload", "cert", "clients", "dns", "pi", "heartbeat",
                   "backup", "peer", "ptp", "device")
# Arten, deren Ereignisse für sich stehen: auch „warn“ ist kein offenes Problem. „Neue Version 1.5.0 –
# Achtung beim Update“ darf weder die nächste Achtung-Version unterdrücken noch von einem späteren
# Info-Ereignis als „behoben … – Dauer 30 Tage“ geschlossen werden.
STANDALONE_KINDS = ("update",)


def resolves(event: dict) -> bool:
    """Beendet dieses (info-)Ereignis ein offenes Problem mit demselben Schlüssel?"""
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    flag = data.get("resolves")
    if isinstance(flag, bool):
        return flag
    return (event.get("kind") or "other") in RESOLVING_KINDS


def subject_key(event: dict) -> str:
    """Art + Betreff. Betreff aus den Ereignisdaten (Dienst, Gerät, Client …), sonst leer."""
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    subject = ""
    for key in ("subject", "service", "device", "client", "address"):
        value = data.get(key)
        if isinstance(value, (str, int)) and str(value):
            subject = str(value)[:80]
            break
    return f"{event.get('kind') or 'other'}:{subject}"


def fmt_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds < 60:
        return f"{seconds} s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    days, hours = divmod(hours, 24)
    return f"{days} Tage {hours} h" if hours else f"{days} Tage"


def _level_rank(level: str) -> int:
    return LEVELS.index(level) if level in LEVELS else 0


def _num(value: Any) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) \
        else None


def _lvl(value: Any) -> str | None:
    return value if value in LEVELS else None


def _clean_pending(value: Any) -> dict | None:
    """Zurückgehaltenes Ereignis aus gespeichertem Zustand – nur bekannte Felder mit passendem Typ."""
    if not isinstance(value, dict):
        return None
    title = value.get("title")
    if not isinstance(title, str) or not title:
        return None
    eid = value.get("id")
    kind = value.get("kind")
    data = value.get("data")
    return {"id": eid if isinstance(eid, int) and not isinstance(eid, bool) else None,
            "t": _num(value.get("t")),
            "kind": kind if isinstance(kind, str) and _KIND_RE.match(kind) else "other",
            "level": _lvl(value.get("level")) or "warn",
            "title": title[:500],
            "data": data if isinstance(data, dict) else {}}


class ChannelRouter:
    """Regeln eines Kanals. Reine Logik mit eingespeister Uhr – offer() und tick() geben Meldungen zurück.

    clock (monotonic) misst Sperrzeiten, wall (Uhrzeit) die gemeldeten Dauern, die wie die
    Ereigniszeit „t“ bewusst auf der Uhrzeit beruhen. Ein Sprung der Systemuhr (Pi ohne RTC,
    chrony stellt die Uhr) verlängert so keine Sperrzeit."""

    def __init__(self, channel: dict, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time) -> None:
        self.channel = channel
        self.clock = clock
        self.wall = wall
        self.state: dict[str, dict] = {}

    def configure(self, channel: dict) -> None:
        self.channel = channel

    def export_state(self) -> dict:
        """Zustand für notify_meta: Sperrzeiten (monotonic) als Uhrzeit, damit sie einen Neustart überstehen."""
        clock, wall = self.clock(), self.wall()
        out = {}
        for key, st in list(self.state.items())[-ROUTER_STATE_KEYS:]:
            item = {k: st[k] for k in ("open_since", "notified", "suppressed", "sent_level", "resolved_sent")}
            item["last_sent"] = None if st["last_sent"] is None else wall - max(0.0, clock - st["last_sent"])
            pending = st["pending"]
            item["pending"] = {k: pending.get(k) for k in ("id", "t", "kind", "level", "title", "data")} \
                if isinstance(pending, dict) else None
            out[key] = item
        return out

    def import_state(self, saved: Any) -> int:
        """Gesicherten Zustand übernehmen (nach einem Neustart). Unbrauchbare Einträge werden übersprungen.
        Eine Sperrzeit läuft in Uhrzeit weiter; liegt ihr Beginn in der Zukunft (Uhr gestellt), gilt sie ab
        jetzt. Meldet die Quelle eines offenen Betreffs das Problem nicht binnen ROUTER_RESTORE_GRACE erneut,
        bleibt er für ein späteres „behoben“ offen, ein neues Problem gilt dann aber nicht als gemeldet."""
        if not isinstance(saved, dict):
            return 0
        clock, wall = self.clock(), self.wall()
        count = 0
        for key, item in list(saved.items())[:ROUTER_STATE_KEYS]:
            if not isinstance(key, str) or not isinstance(item, dict):
                continue
            last = _num(item.get("last_sent"))
            pending = _clean_pending(item.get("pending"))
            self.state[key] = {
                "open_since": _num(item.get("open_since")),
                "notified": _lvl(item.get("notified")),
                "last_sent": None if last is None else clock - max(0.0, wall - last),
                "pending": pending,
                "suppressed": max(0, min(10 ** 6, int(_num(item.get("suppressed")) or 0))),
                "sent_level": _lvl(item.get("sent_level")),
                "resolved_sent": item.get("resolved_sent") is True,
            }
            if self.state[key]["open_since"] is not None:
                self.state[key]["restored_until"] = clock + ROUTER_RESTORE_GRACE
            count += 1
        return count

    def _matches(self, event: dict, ignore_level: bool = False) -> bool:
        kinds = self.channel.get("kinds") or []
        if kinds and event.get("kind") not in kinds:
            return False
        return ignore_level or _level_rank(event.get("level")) >= _level_rank(self.channel.get("min_level", "warn"))

    def _window(self) -> float:
        return max(0, int(self.channel.get("debounce_min", DEFAULT_DEBOUNCE_MIN))) * 60.0

    @staticmethod
    def _message(event: dict, title: str, **extra) -> dict:
        msg = {"title": title, "level": event.get("level") or "info", "kind": event.get("kind") or "other",
               "time": event.get("t") or time.time(), "event_id": event.get("id"), "resolved": False}
        device = _event_device(event)
        if device:
            msg["device"] = device  # nur intern: steht nicht in egress.NOTIFY_FIELDS, geht nie hinaus
            msg["device_id"] = event["data"].get("device")   # ebenso: Um welches Gerät es ging, auch wenn die Adresse wechselt
        msg.update(extra)
        return msg

    def offer(self, event: dict) -> list[dict]:
        if event.get("kind") == "notify":
            return []
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        level = event.get("level") or "info"
        if data.get("notify") is False:
            # Bleibt im Protokoll, geht nicht hinaus (z. B. GNSS-„Hinweis“, Holdover-Test, stummes Gerät).
            # Beendet es aber ein offenes Problem (stummgeschaltet, Regel geändert), wird dieses still
            # geschlossen – sonst bliebe der Betreff für immer offen und jeder spätere Alarm galt als
            # „schon gemeldet“.
            key = subject_key(event)
            st = self.state.get(key)
            if st is not None and st["open_since"] is not None and level not in ("warn", "crit") \
                    and resolves(event):
                st.update(open_since=None, notified=None, pending=None, suppressed=0)
                st.pop("restored_stale", None)
            return []
        now = self.clock()
        key = subject_key(event)
        st = self.state.setdefault(key, {"open_since": None, "notified": None, "last_sent": None,
                                         "pending": None, "suppressed": 0, "sent_level": None,
                                         "resolved_sent": False})
        # data.standalone (1.5): eine Meldung, die für sich steht – z. B. „Neues Gerät fragt nach der Zeit“.
        # data.notify = true (1.5): Die Quelle hat ausdrücklich entschieden, dass das hinausgeht –
        # z. B. „GNSS-Hinweis“ bei gnss_notify = hinweis. Dann gilt die Mindeststufe des Kanals nicht,
        # und die Meldung zählt als offenes Problem (damit „wieder unauffällig“ dazu passt).
        forced = data.get("notify") is True
        problem = (level in ("warn", "crit") or forced) and event.get("kind") not in STANDALONE_KINDS \
            and data.get("standalone") is not True
        if not problem and st["open_since"] is not None and resolves(event):
            # „behoben“: gehört zum offenen Problem – auch unterhalb der Mindeststufe.
            out = []
            if st["notified"] and self.channel.get("resolved", True):
                duration = max(0.0, (event.get("t") or self.wall()) - st["open_since"])
                title = f"{event.get('title') or 'Behoben'} – Dauer {fmt_duration(duration)}"
                out.append(self._message(event, title, resolved=True, level="info", duration_s=int(duration),
                                         suppressed=st["suppressed"]))
                st["resolved_sent"] = True
            st.update(open_since=None, notified=None, pending=None, suppressed=0)
            st.pop("restored_stale", None)
            return out
        if problem:
            st.pop("restored_until", None)  # Quelle meldet das Problem weiter: übernommener Betreff bleibt offen
            if st.pop("restored_stale", None):
                # Übernommener Betreff, den die Quelle in der Frist nicht bestätigt hat: als neues Problem melden.
                st.update(open_since=None, notified=None, pending=None, suppressed=0)
        if not self._matches(event, ignore_level=forced):
            return []
        window = self._window()
        recent = st["last_sent"] is not None and now - st["last_sent"] < window
        if problem:
            if st["open_since"] is None:
                st["open_since"] = event.get("t") or self.wall()
            elif st["notified"]:
                if _level_rank(level) > _level_rank(st["notified"]):
                    st.update(notified=level, last_sent=now, sent_level=level, resolved_sent=False)  # sofort
                    return [self._message(event, event.get("title") or "", suppressed=st["suppressed"])]
                if data.get("remind") is True and not recent:
                    # data.remind (1.13): neue Stufe bzw. Erinnerung zu einem offenen Problem (z. B. „NTS-Zertifikat
                    # läuft in 7 Tagen ab“, „Sicherung erneut fehlgeschlagen“). Geht hinaus, obwohl der Betreff schon
                    # gemeldet ist; das Problem bleibt offen, ein späteres „behoben“ schließt es einmal.
                    suppressed = st["suppressed"]
                    st.update(last_sent=now, pending=None, resolved_sent=False, suppressed=0)
                    return [self._message(event, event.get("title") or "", suppressed=suppressed)]
                st["suppressed"] += 1
                return []
            if recent and not self._urgent(st, level):
                st["pending"] = event
                st["suppressed"] += 1
                return []
            suppressed = st["suppressed"] if recent else 0
            st.update(notified=level, last_sent=now, pending=None, sent_level=level, resolved_sent=False,
                      suppressed=0)
            return [self._message(event, event.get("title") or "", suppressed=suppressed)]
        if recent:
            st["suppressed"] += 1
            return []
        st["last_sent"] = now
        return [self._message(event, event.get("title") or "")]

    @staticmethod
    def _urgent(st: dict, level: str) -> bool:
        """Darf ein Problem trotz Sperrzeit sofort hinaus?

        Ja, wenn seine Stufe über dem zuletzt Gemeldeten und dem Zurückgehaltenen liegt (warn → crit),
        oder wenn es „crit“ ist und zuletzt „behoben“ gemeldet wurde. Ein crit wartet also nie hinter
        einer Warnung – sonst ginge „Pflichtdienst ausgefallen“ unter, weil der Container danach endet."""
        pending = st["pending"].get("level") if st["pending"] else None
        ref = max(_level_rank(st["sent_level"]), _level_rank(pending))
        if _level_rank(level) > ref:
            return True
        return level == "crit" and st["resolved_sent"]

    def tick(self) -> list[dict]:
        """Zurückgehaltene Probleme nachholen, deren Sperrzeit abgelaufen ist und die noch bestehen."""
        now = self.clock()
        out = []
        window = self._window()
        for st in self.state.values():
            restored = st.get("restored_until")
            if restored is not None and now >= restored:
                # Nach einem Neustart übernommen, ohne dass die Quelle das Problem erneut gemeldet hat. Ob es noch
                # besteht, ist offen: Der Betreff bleibt für ein späteres „behoben“ offen, ein erneutes Problem
                # gilt aber nicht mehr als „schon gemeldet“ (offer()). Nichts nachholen.
                del st["restored_until"]
                if st["open_since"] is not None:
                    st["restored_stale"] = True
                    st.update(pending=None, suppressed=0)
                continue
            pending = st["pending"]
            if pending is None or st["open_since"] is None:
                continue
            if st["last_sent"] is not None and now - st["last_sent"] < window:
                continue
            since = fmt_duration(max(0.0, self.wall() - st["open_since"]))
            out.append(self._message(pending, f"{pending.get('title') or ''} (besteht seit {since})",
                                     suppressed=st["suppressed"]))
            level = pending.get("level") or "warn"
            st.update(pending=None, notified=level, last_sent=now, suppressed=0, sent_level=level,
                      resolved_sent=False)
        # Aufräumen: geschlossene Schlüssel ohne Sperrzeit vergessen (Speicher bleibt klein).
        for key in [k for k, s in self.state.items() if s["open_since"] is None and s["pending"] is None
                    and (s["last_sent"] is None or now - s["last_sent"] >= window)]:
            del self.state[key]
        return out


# ---------------------------------------------------------------------------
# Text der Meldung
# ---------------------------------------------------------------------------

def _link(kind: str, base: str | None = None) -> str | None:
    if base is None:
        try:
            base = settings.values().get("notify_dashboard_url") or ""
        except Exception:
            base = ""
    if not base or not settings.http_url_ok(base):
        return None
    root = base.split("#", 1)[0]
    if not root.endswith("/"):
        root += "/"
    return f"{root}#/{KIND_PAGES.get(kind, '')}"


def _body(msg: dict) -> str:
    stamp = time.strftime("%d.%m. %H:%M", time.localtime(float(msg.get("time") or time.time())))
    if msg.get("test"):
        return "Wenn du das liest, kommt dieser Kanal an. Echte Meldungen sehen genauso aus."
    if isinstance(msg.get("digest"), dict):
        return _digest_text(msg["digest"])
    kind = KIND_LABELS.get(msg.get("kind"), msg.get("kind") or "")
    if msg.get("resolved"):
        text = f"Behoben · {kind} · {stamp} Uhr"
    else:
        text = f"{LEVEL_LABELS.get(msg.get('level'), 'Info')} · {kind} · {stamp} Uhr"
    if msg.get("suppressed"):
        text += f" · {msg['suppressed']} gleiche Meldungen zusammengefasst"
    return text


_KNOWN: dict[str, Any] = {"t": 0.0, "names": [], "values": {}, "ok": False}


def _known() -> tuple[list, dict]:
    """Eigene Namen/Titel für den Filter (wie beim Diagnosepaket), 10 min zwischengespeichert.

    Schlägt das Ermitteln fehl, gilt die letzte gelungene Liste weiter (und es wird beim nächsten
    Mal neu versucht). Gab es noch nie eine, wirft es egress.NotifyLeak: lieber nicht senden als
    ohne den Schutz für eigene Namen (einteilige Hostnamen fängt sonst keine andere Regel)."""
    now = time.monotonic()
    if not _KNOWN["ok"] or now - _KNOWN["t"] > KNOWN_NAMES_TTL:
        try:
            import diagnostics  # spät: schwer, und nur hier gebraucht
            cfg = settings.values()
            names = diagnostics._known_names(cfg)
            title = str(cfg.get("web_title") or "").strip()
            values = {"titel": [title] if title and title not in egress.DEFAULT_TITLES else [],
                      "name": diagnostics._client_names()}
        except Exception:
            if not _KNOWN["ok"]:
                raise egress.NotifyLeak([{"kind": "eigene_namen_unbekannt"}]) from None
        else:
            _KNOWN.update(names=names, values=values, t=now, ok=True)
    return _KNOWN["names"], _KNOWN["values"]


DEVICE_KINDS = ("clients",)


def _event_device(event: dict) -> str | None:
    """Adresse des Geräts, um das es in einem Client-Ereignis geht (data.address) – sonst None."""
    if event.get("kind") not in DEVICE_KINDS:
        return None
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    addr = data.get("address")
    if not isinstance(addr, str) or not addr or len(addr) > 45:
        return None
    try:
        return str(ipaddress.ip_address(addr))
    except ValueError:
        return None


def _address_re(addr: str) -> re.Pattern:
    # Nur die ganze Adresse: 192.168.1.2 nicht in 192.168.1.20, fd00::1 nicht in fd00::1a.
    return re.compile(r"(?<![0-9A-Za-z.:])" + re.escape(addr) + r"(?![0-9A-Za-z:]|\.[0-9A-Za-z])", re.IGNORECASE)


def _device_label(addr: str, t: Any = None, device: Any = None) -> tuple[str, str | None]:
    """(eigener Name, Adresse für die Meldung oder None) – Entscheidung F5 (1.5): Standard ist nur der
    eigene Gerätename; die LAN-Adresse nur mit dem Schalter „LAN-Adressen in Nachrichten“. t, device: Zeit und Geräte-ID des
    Ereignisses – sonst trüge eine alte Meldung den Namen des Geräts, das die Adresse inzwischen hat."""
    import clientinfo  # spät: clientinfo zieht clientmon nach
    name = clientinfo.event_name(addr, t, device)
    try:
        show = bool(settings.values().get("notify_lan_addresses"))
    except Exception:
        show = False
    return name, (addr if show else None)


def outgoing(msg: dict, link_base: str | None = None) -> dict:
    """Meldung → gefilterte Felder für den Versand (egress, Zweck „notify“) + Link. Wirft egress.NotifyLeak.

    Meldungen über ein Gerät (msg["device"], 1.5) nennen statt der Adresse den eigenen Namen des Geräts
    (egress.notify_device_message); die Adresse nur mit dem Schalter notify_lan_addresses."""
    names, values = _known()
    draft = dict(msg)
    draft["text"] = _body(msg)
    device = msg.get("device")
    if isinstance(device, str) and device:
        pattern = _address_re(device)
        draft["title"] = pattern.sub(egress.DEVICE_PLACEHOLDER, str(draft.get("title") or ""))
        name, lan_ip = _device_label(device, msg.get("time"), msg.get("device_id"))
        clean = egress.notify_device_message(draft, names, values, name, lan_ip)
    else:
        clean = egress.notify_message(draft, names, values)
    if isinstance(msg.get("digest"), dict):
        # Tageszusammenfassung (nur E-Mail): jede Zeile einzeln gefiltert; nichts aus den Ereignisdaten.
        clean["digest"] = True
        clean["lines"], clean["withheld"] = _digest_lines(msg["digest"])
        link = _link("", link_base)
    else:
        link = _link(clean.get("kind", ""), link_base)
    if link:
        clean["link"] = link  # selbst eingetragen und geprüft (http_url_ok) – wird nicht gefiltert
    return clean


# ---------------------------------------------------------------------------
# Versand
# ---------------------------------------------------------------------------

class DeliveryError(Exception):
    """Zustellung gescheitert – Text ist kurz, deutsch und enthält weder Adresse noch Token."""


class PartialDelivery(DeliveryError):
    """Teilweise zugestellt (z. B. einzelne Empfänger abgelehnt) – als Fehler sichtbar, aber ohne Wiederholung."""


class TargetBlocked(OSError):
    """Die aufgelöste Adresse ist als Ziel gesperrt (netguard) – nach außen wie „nicht erreichbar“."""


# Eine Meldung für gesperrt, abgelehnt, nicht erreichbar und „kein HTTP“: Sonst ließe sich über den
# Test-Knopf herausfinden, welche Adressen und Ports im Netz des Servers offen sind.
UNREACHABLE_TEXT = "Ziel nicht erreichbar oder nicht erlaubt – Adresse und Port prüfen"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Weiterleitungen nie folgen: urllib würde sonst still an ein anderes Ziel senden."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise DeliveryError(f"Weiterleitung abgelehnt (HTTP {code}) – trag die Zieladresse direkt ein")


class _Deadline:
    """Gesamtfrist einer Zustellung: Namensauflösung, Verbindung, TLS, Senden und Antwort zusammen
    höchstens `seconds`. Der Socket-Timeout allein gilt nur je Lese-/Schreibvorgang – ein Ziel, das
    jede Sekunde ein Byte schickt, hielte den Sender sonst stundenlang fest. Läuft die Frist ab,
    schaltet ein Timer die Verbindung ab (shutdown über ein Duplikat des Sockets – wirkt auch auf
    die TLS-Hülle) und der blockierte Aufruf kehrt sofort zurück."""

    def __init__(self, seconds: float, local_only: bool = False, plain_text: str | None = None) -> None:
        # local_only: Token über http:// bzw. Mail ohne Verschlüsselung – nur an eine Adresse im eigenen Netz
        # (nach der Auflösung). plain_text: Meldung, wenn der Name nicht ins eigene Netz zeigt.
        self.local_only = local_only
        self.plain_text = plain_text
        self.end = time.monotonic() + seconds
        self._fired = False
        self._lock = threading.Lock()
        self._socks: list[socket.socket] = []
        # Adresse, mit der zuletzt tatsächlich verbunden wurde (nach Auflösung und netguard-Prüfung) – der Verbund
        # misst genau dort nach, statt den Namen noch einmal aufzulösen.
        self.connected: str | None = None
        self._timer = threading.Timer(seconds, self.fire)
        self._timer.daemon = True
        self._timer.start()

    def remaining(self) -> float:
        return self.end - time.monotonic()

    @property
    def fired(self) -> bool:
        """Frist abgelaufen? Die Uhr zählt, nicht nur der Timer: Auf einem ausgelasteten Rechner meldet sich das
        Zeitlimit des Sockets vor ihm, und der Fehler hieße sonst „Verbindung getrennt“ statt „Zeitüberschreitung“."""
        return self._fired or self.remaining() <= 0

    def fire(self) -> None:
        with self._lock:
            self._fired = True
            socks = list(self._socks)
        for sock in socks:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self) -> None:
        self._timer.cancel()
        with self._lock:
            socks, self._socks = self._socks, []
        for sock in socks:
            try:
                sock.close()
            except OSError:
                pass

    def _resolve(self, host: str, port: int) -> list:
        """getaddrinfo hat kein eigenes Zeitlimit – darum in einem Hilfs-Thread mit Frist."""
        result: dict[str, Any] = {}

        def run() -> None:
            try:
                result["infos"] = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
            except Exception as exc:  # noqa: BLE001
                result["error"] = exc

        worker = threading.Thread(target=run, daemon=True, name="notify-dns")
        worker.start()
        worker.join(max(0.0, self.remaining()))
        if worker.is_alive() or self.fired:
            raise TimeoutError("Namensauflösung")
        if "error" in result:
            raise result["error"]
        return result.get("infos") or []

    def connect(self, address, timeout=None, source_address=None, *args, **kwargs) -> socket.socket:
        """Ersatz für socket.create_connection (http.client._create_connection)."""
        host, port = address[0], address[1]
        error: BaseException | None = None
        refused_plain = False
        for family, kind, proto, _name, sockaddr in self._resolve(host, port):
            # Erst die tatsächlich aufgelöste Adresse prüfen (netguard): so zählt jede Schreibweise
            # (Name, Dezimalzahl, IPv6-Hülle) und auch ein Name, der später woandershin zeigt.
            try:
                target = ipaddress.ip_address(str(sockaddr[0]).split("%", 1)[0])
            except ValueError:
                error = TargetBlocked()
                continue
            if netguard.reason(target, "notify") is not None:
                error = error or TargetBlocked()
                continue
            if self.local_only and not netguard.local_address(target):
                refused_plain = True
                continue
            left = self.remaining()
            if left <= 0 or self.fired:
                raise TimeoutError("Frist")
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(max(0.05, min(TIMEOUT, left)))
                with self._lock:
                    self._socks.append(sock.dup())
                sock.connect(sockaddr)
                self.connected = str(sockaddr[0])
                return sock
            except OSError as exc:
                sock.close()
                error = exc
        if refused_plain and (error is None or isinstance(error, TargetBlocked)):
            if self.plain_text:
                raise DeliveryError(self.plain_text)
            raise DeliveryError("Token über http:// geht nur an Adressen im eigenen Netz. Dieser Name zeigt "
                                "ins Internet. Bitte https:// verwenden.")
        raise error or OSError("keine Adresse")


def _deadline_factory(cls, deadline: _Deadline | None):
    def make(host, **kwargs):
        conn = cls(host, **kwargs)
        if deadline is not None:
            conn._create_connection = deadline.connect  # Auflösung + Verbindung mit Gesamtfrist
        return conn
    return make


class _HTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, deadline: _Deadline | None = None) -> None:
        super().__init__()
        self.deadline = deadline

    def http_open(self, req):
        return self.do_open(_deadline_factory(http.client.HTTPConnection, self.deadline), req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, deadline: _Deadline | None = None) -> None:
        super().__init__(context=ssl.create_default_context())
        self.deadline = deadline

    def https_open(self, req):
        return self.do_open(_deadline_factory(http.client.HTTPSConnection, self.deadline), req,
                            context=self._context)


def _opener(deadline: _Deadline | None = None) -> urllib.request.OpenerDirector:
    opener = urllib.request.OpenerDirector()
    for handler in (_HTTPHandler(deadline), _HTTPSHandler(deadline),
                    _NoRedirect(), urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor()):
        opener.add_handler(handler)
    return opener  # ohne ProxyHandler, FileHandler, FTPHandler, DataHandler


PRIORITY_NTFY = {"info": 3, "warn": 4, "crit": 5}
PRIORITY_GOTIFY = {"info": 2, "warn": 5, "crit": 8}
APPRISE_TYPES = {"info": "info", "warn": "warning", "crit": "failure"}
NTFY_TAGS = {"info": ["information_source"], "warn": ["warning"], "crit": ["rotating_light"]}


def signature(secret: str, body: bytes) -> str:
    """Webhook-Signatur: "sha256=" + HMAC-SHA256(secret, body) als Hex."""
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _join(url: str, suffix: str) -> str:
    """Pfad an eine Server-Adresse hängen – Abfrage (?…) bleibt hinten, Fragment (#…) fällt weg."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") + suffix, parts.query, ""))


def build_request(channel: dict, clean: dict, version: str = "") -> tuple[str, bytes, dict]:
    """(URL, Body, Header) für einen Kanal – nur aus den gefilterten Feldern."""
    level = "info" if clean.get("resolved") else clean.get("level", "info")
    title = clean.get("title", "")
    if clean.get("test"):
        title = "Testnachricht von ntp-gui"
    headers = {"Content-Type": "application/json; charset=utf-8", "User-Agent": "ntp-gui"}  # ohne Version: öffentliche Dienste (ntfy.sh) müssen sie nicht kennen
    url = channel["url"]
    secret = channel.get("secret") or ""
    kind = channel["type"]
    if kind == "webhook":
        payload = {"source": "ntp-gui", "version": 1, **{k: clean[k] for k in sorted(clean)}}
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers["X-NTPGUI-Event"] = "test" if clean.get("test") else clean.get("kind", "other")
        if secret:
            headers["X-NTPGUI-Signature"] = signature(secret, body)
        return url, body, headers
    if kind == "ntfy":
        tags = ["white_check_mark"] if clean.get("resolved") else NTFY_TAGS.get(level, [])
        payload = {"topic": channel["topic"], "title": title, "message": clean.get("text", ""),
                   "priority": PRIORITY_NTFY.get(level, 3), "tags": tags}
        if clean.get("link"):
            payload["click"] = clean["link"]
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        return _join(url, "/"), json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers
    if kind == "gotify":
        payload = {"title": title, "message": clean.get("text", ""), "priority": PRIORITY_GOTIFY.get(level, 2)}
        if clean.get("link"):
            payload["extras"] = {"client::notification": {"click": {"url": clean["link"]}}}
        headers["X-Gotify-Key"] = secret
        return _join(url, "/message"), json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers
    if kind == "apprise":
        text = clean.get("text", "")
        if clean.get("link"):
            text += "\n" + clean["link"]
        payload = {"title": title, "body": text,
                   "type": "success" if clean.get("resolved") else APPRISE_TYPES.get(level, "info")}
        target = _join(url, "/notify/" + (channel.get("topic") or ""))
        if not channel.get("topic") and secret:
            payload["urls"] = secret
        return target, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers
    raise DeliveryError("Unbekannte Kanalart")


def _describe(exc: BaseException) -> str:
    if isinstance(exc, DeliveryError):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        if 300 <= exc.code < 400:
            return f"Weiterleitung abgelehnt (HTTP {exc.code}) – trag die Zieladresse direkt ein"
        if exc.code in (401, 403):
            return f"Ziel lehnt ab (HTTP {exc.code}) – Token prüfen"
        return f"Ziel antwortet mit HTTP {exc.code}"
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, (socket.timeout, TimeoutError)) or isinstance(exc, (socket.timeout, TimeoutError)):
        return _timeout_text()
    if isinstance(reason, ssl.SSLError) or isinstance(exc, ssl.SSLError):
        return "TLS-Fehler (Zertifikat ungültig oder nicht vertrauenswürdig)"
    if isinstance(reason, socket.gaierror):
        return "Name nicht auflösbar – Adresse prüfen"
    if isinstance(reason, OSError) or isinstance(exc, (OSError, http.client.HTTPException)):
        return UNREACHABLE_TEXT  # abgelehnt, gesperrt, Netzwerkfehler, keine gültige HTTP-Antwort
    return "Zustellung fehlgeschlagen"


def _timeout_text() -> str:
    return f"Zeitüberschreitung ({numfmt.number(TIMEOUT, 3, group=False)} s)"


def deliver(channel: dict, clean: dict, version: str = "") -> None:
    """Eine Meldung zustellen – alles zusammen höchstens TIMEOUT s. Wirft DeliveryError (kurz, deutsch)."""
    if channel.get("type") == "email":
        deliver_email(channel, clean)
        return
    url, body, headers = build_request(channel, clean, version)
    if not settings.http_url_ok(url, max_len=400):
        raise DeliveryError("Adresse ungültig")
    blocked = _blocked_literal(url)
    if blocked:
        # Steht das gesperrte Ziel schon in der Adresse, den Grund nennen (mit Hinweis auf
        # OUTBOUND_TARGETS) – das verrät nichts, was nicht ohnehin in der Kanal-Einstellung steht.
        raise DeliveryError(blocked)
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    # Ein Token (nicht nur seine Signatur) geht im Klartext mit: dann nur an Adressen im eigenen Netz.
    carries_token = (any(h in headers for h in ("Authorization", "X-Gotify-Key"))
                     or (channel.get("type") == "apprise" and not channel.get("topic") and bool(channel.get("secret"))))
    plain_token = carries_token and urllib.parse.urlsplit(url).scheme.lower() == "http"
    deadline = _Deadline(TIMEOUT, local_only=plain_token)
    try:
        with _opener(deadline).open(request, timeout=TIMEOUT) as response:
            code = getattr(response, "status", 200)
            got = 0
            while got < MAX_RESPONSE and not deadline.fired:  # begrenzt lesen, Inhalt wird nicht gebraucht
                chunk = response.read(min(4096, MAX_RESPONSE - got))
                if not chunk:
                    break
                got += len(chunk)
        if deadline.fired:
            raise DeliveryError(_timeout_text())
    except DeliveryError:
        raise
    except Exception as exc:  # noqa: BLE001 – alles wird zu einer kurzen Meldung
        raise DeliveryError(_timeout_text() if deadline.fired else _describe(exc)) from None
    finally:
        deadline.close()
    if not 200 <= code < 300:
        raise DeliveryError(f"Ziel antwortet mit HTTP {code}")


# ---------------------------------------------------------------------------
# E-Mail über das eigene Mail-Relay (1.16)
# ---------------------------------------------------------------------------

EMAIL_SECURITY = ("tls", "starttls", "plain")
EMAIL_SCHEMES = {"tls": "smtps", "starttls": "smtp", "plain": "smtp+plain"}
EMAIL_PORTS = {"tls": 465, "starttls": 587, "plain": 25}
EMAIL_SECURITY_LABELS = {"tls": "SMTPS (TLS ab Verbindungsbeginn)", "starttls": "STARTTLS",
                         "plain": "unverschlüsselt (nur im eigenen Netz)"}
EMAIL_MAX_TO = 5
EMAIL_MAX_ADDRESS = 254
EMAIL_MAX_SUBJECT = 160
EMAIL_MAX_REPLY_LINES = 100                 # Zeilen je Antwort des Mailservers (Bytes: MAX_RESPONSE)
EMAIL_HELO = "localhost.localdomain"        # EHLO: nie der eigene Hostname
EMAIL_MSGID_DOMAIN = "ntp-gui.invalid"      # Message-ID: ebenso
EMAIL_FOOTER = "– ntp-gui · Benachrichtigung aus dem eigenen Netz (Meldungen)"
DIGEST_PREFIX = "digest:"                  # notify_meta: Tag der zuletzt verschickten Tageszusammenfassung
DIGEST_HOUR = 6                            # Zusammenfassung des Vortags ab 6 Uhr (Ortszeit des Servers)
DIGEST_MAX_ITEMS = 40
DIGEST_CHECK_SECONDS = 60.0

_EMAIL_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
# Bewusst eng: ASCII, ohne Anführungszeichen, Kommentare oder Leerzeichen; Domain aus höchstens 10 Teilen.
_EMAIL_ADDR_RE = re.compile(r"^[A-Za-z0-9_%+-]{1,64}(?:\.[A-Za-z0-9_%+-]{1,64}){0,8}@" + _EMAIL_LABEL
                            + r"(?:\." + _EMAIL_LABEL + r"){0,9}$")
_SMTP_HOST_RE = re.compile(r"^" + _EMAIL_LABEL + r"(?:\." + _EMAIL_LABEL + r"){0,20}$")
_SMTP_USER_RE = re.compile(r"^[\x21-\x7e]{1,128}$")
_SMTP_PASSWORD_RE = re.compile(r"^[\x20-\x7e]{1,256}$")
_HEADER_UNSAFE_RE = re.compile(r"[\x00-\x1f\x7f\x85  ]+")


def email_address(text: Any) -> str:
    """Eine E-Mail-Adresse streng prüfen (ASCII, keine Steuerzeichen, kein Name davor). Wirft NotifyError."""
    value = str(text if text is not None else "").strip()
    if not value or len(value) > EMAIL_MAX_ADDRESS or not _EMAIL_ADDR_RE.match(value) \
            or len(value.split("@", 1)[0]) > 64:
        raise NotifyError(f"E-Mail-Adresse ungültig: „{textsafe.clean(value, 60) or '?'}“. Erwartet wird "
                          "z. B. zeitserver@example.org, ohne Namen und Leerzeichen.")
    return value


def header_text(text: Any, limit: int = EMAIL_MAX_SUBJECT) -> str:
    """Text für eine Kopfzeile: Steuerzeichen (CR, LF, Tab …) und Zeilentrenner werden zu Leerzeichen."""
    return " ".join(_HEADER_UNSAFE_RE.sub(" ", str(text or "")).split())[:limit]


def email_target(url: str) -> tuple[str, str, int]:
    """(Verschlüsselung, Host, Port) aus der gespeicherten Adresse smtps://, smtp:// bzw. smtp+plain://."""
    try:
        parts = urllib.parse.urlsplit(str(url or ""))
        port = parts.port
    except ValueError:
        raise NotifyError("Mailserver: Adresse ungültig") from None
    security = {v: k for k, v in EMAIL_SCHEMES.items()}.get(parts.scheme.lower())
    host = (parts.hostname or "").lower().rstrip(".")
    if security is None or not host or parts.username is not None or parts.path not in ("", "/") \
            or parts.query or parts.fragment or not port:
        raise NotifyError("Mailserver: Adresse ungültig")
    return security, host, port


def _email_url(security: str, host: str, port: int) -> str:
    shown = f"[{host}]" if ":" in host else host
    return f"{EMAIL_SCHEMES[security]}://{shown}:{port}"


def email_options(channel: dict) -> dict:
    """Gespeicherte Angaben eines E-Mail-Kanals (Feld topic, JSON) – fehlerhafte Felder fallen weg."""
    try:
        raw = json.loads(str(channel.get("topic") or "{}"))
    except ValueError:
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    to = raw.get("to") if isinstance(raw.get("to"), list) else []
    return {"from": str(raw.get("from") or ""), "to": [str(x) for x in to if isinstance(x, str)][:EMAIL_MAX_TO],
            "user": str(raw.get("user") or ""), "ca_file": str(raw.get("ca_file") or ""),
            "digest": raw.get("digest") is True}


def _host_ok(host: str) -> str:
    host = str(host or "").strip().strip("[]").lower().rstrip(".")
    if netguard.parse(host) is not None:
        return str(netguard.parse(host))
    if len(host) > 253 or not _SMTP_HOST_RE.match(host) or netguard.literal(host) is not None:
        raise NotifyError("Mailserver: Hostname oder IP-Adresse, z. B. mail.lan oder 192.168.1.10")
    return host


def email_validate(data: dict, base: dict) -> tuple[str, str]:
    """E-Mail-Kanal: (Adresse, JSON mit Absender/Empfängern/Benutzer/CA/Zusammenfassung). Wirft NotifyError.

    Aus dem Dashboard kommt ein Objekt „email“ (host, port, security, from, to, user, ca_file, digest); aus
    einer Sicherung bzw. per API ohne „email“ gelten Adresse (url) und topic wie gespeichert."""
    previous = email_options(base) if base.get("type") == "email" else {}
    raw = data.get("email")
    if raw is not None and not isinstance(raw, dict):
        raise NotifyError("E-Mail: Objekt erwartet")
    url = str(data.get("url") or "").strip() or (str(base.get("url") or "") if base.get("type") == "email" else "")
    if raw is None:
        try:
            parsed = json.loads(str(data.get("topic") or "")) if data.get("topic") else previous
        except ValueError:
            raise NotifyError("E-Mail: Angaben ungültig") from None
        raw = dict(parsed) if isinstance(parsed, dict) else {}
        if not url:
            raise NotifyError("Mailserver fehlt")
        raw["security"], raw["host"], raw["port"] = email_target(url)
    elif not raw.get("host") and url:
        # Teil-Update per API (z. B. nur {"digest": true}): Mailserver aus der gespeicherten Adresse, übrige
        # Angaben aus den gespeicherten, überschrieben nur von dem, was mitkommt.
        security, host, port = email_target(url)
        raw = {**previous, "security": security, "host": host, "port": port,
               **{k: v for k, v in raw.items() if v not in (None, "")}}
    security = str(raw.get("security") or "starttls").strip()
    if security not in EMAIL_SECURITY:
        raise NotifyError("Verschlüsselung: tls (SMTPS, 465), starttls (587) oder plain (25, nur im eigenen Netz)")
    host = _host_ok(raw.get("host"))
    port_raw = raw.get("port")
    port = EMAIL_PORTS[security] if port_raw in (None, "") else _int_in(port_raw, 1, 65535, "Port")
    out_url = _email_url(security, host, port)
    blocked = _blocked_literal(out_url)
    if blocked:
        raise NotifyError(f"Mailserver: {blocked}", code="NETGUARD_BLOCKED")
    if security == "plain" and not local_host(host):
        raise NotifyError("Unverschlüsselt (Port 25) geht nur an einen Mailserver im eigenen Netz, z. B. mail.lan. "
                          "Für Server im Internet wähl SMTPS oder STARTTLS.")
    sender = email_address(raw.get("from"))
    recipients = raw.get("to")
    if isinstance(recipients, str):
        recipients = [r for r in re.split(r"[\s,;]+", recipients[:2000]) if r]
    if not isinstance(recipients, list) or not recipients:
        raise NotifyError("Empfänger: mindestens eine E-Mail-Adresse")
    clean_to: list[str] = []
    for item in recipients[:EMAIL_MAX_TO * 4]:
        address = email_address(item)
        if address.lower() not in (a.lower() for a in clean_to):
            clean_to.append(address)
    if len(clean_to) > EMAIL_MAX_TO or len(recipients) > EMAIL_MAX_TO * 4:
        raise NotifyError(f"Empfänger: höchstens {EMAIL_MAX_TO} Adressen")
    user = str(raw.get("user") or "").strip()
    if user and not _SMTP_USER_RE.match(user):
        raise NotifyError("Benutzer: höchstens 128 druckbare Zeichen ohne Leerzeichen")
    ca_file = str(raw.get("ca_file") or "").strip()
    if ca_file:
        if security == "plain":
            raise NotifyError("Eigene CA-Datei gibt es nur mit SMTPS oder STARTTLS")
        import mqtt  # spät: gleiche Regel für den Dateinamen wie bei MQTT
        try:
            ca_file = mqtt.validate_ca_name(ca_file)
        except ValueError as exc:
            raise NotifyError(f"CA-Datei: {exc}") from None
    try:
        digest = settings._as_bool(raw.get("digest", False))
    except settings.ValidationError as exc:
        raise NotifyError(f"Tageszusammenfassung: {exc}") from None
    topic = json.dumps({"from": sender, "to": clean_to, "user": user, "ca_file": ca_file, "digest": digest},
                       ensure_ascii=True, separators=(",", ":"))
    return out_url, topic


def _email_secret_check(secret: str, topic: str) -> None:
    """Passwort und Benutzer gehören zusammen; das Passwort ist ASCII ohne Steuerzeichen."""
    user = email_options({"topic": topic})["user"]
    if secret and not _SMTP_PASSWORD_RE.match(secret):
        raise NotifyError("Passwort: höchstens 256 druckbare ASCII-Zeichen")
    if secret and not user:
        raise NotifyError("Passwort ohne Benutzer. Trag auch den Benutzer für den Mailserver ein.")
    if user and not secret:
        raise NotifyError("Benutzer ohne Passwort. Trag das Passwort ein oder leere den Benutzer.")


def email_public(channel: dict) -> dict:
    """E-Mail-Angaben für UI/API (nur mit Verwaltungsrecht) – ohne Passwort."""
    try:
        security, host, port = email_target(channel.get("url") or "")
    except NotifyError:
        security, host, port = "starttls", "", EMAIL_PORTS["starttls"]
    opts = email_options(channel)
    return {"security": security, "host": host, "port": port, "from": opts["from"], "to": opts["to"],
            "user": opts["user"], "ca_file": opts["ca_file"], "digest": opts["digest"]}


def _email_level(clean: dict) -> str:
    if clean.get("test"):
        return "Test"
    if clean.get("digest"):
        return "Tageszusammenfassung"
    if clean.get("resolved"):
        return "Behoben"
    return LEVEL_LABELS.get(clean.get("level"), "Info")


def build_email(channel: dict, clean: dict) -> EmailMessage:
    """Reine Text-Mail (UTF-8) nur aus den gefilterten Feldern. Kopfzeilen ohne Steuerzeichen."""
    opts = email_options(channel)
    title = "Testnachricht von ntp-gui" if clean.get("test") else clean.get("title", "")
    if clean.get("digest"):
        subject = header_text(f"[ntp-gui] {title}")
    else:
        subject = header_text(f"[ntp-gui] {_email_level(clean)}: {title}")
    lines = [header_text(title, 400), "", str(clean.get("text") or "")]
    if clean.get("lines"):
        lines += [""] + [header_text(line, 400) for line in clean["lines"]]
    if clean.get("withheld"):
        lines.append(f"({clean['withheld']} Ereignisse vom Filter zurückgehalten)")
    if clean.get("link"):
        lines += ["", clean["link"]]
    lines += ["", EMAIL_FOOTER]
    body = "\n".join(_HEADER_UNSAFE_RE.sub(" ", line) for line in lines) + "\n"
    msg = EmailMessage(policy=email_policy.SMTP)
    msg["Subject"] = subject
    msg["From"] = email_address(opts["from"])
    msg["To"] = ", ".join(email_address(a) for a in opts["to"])
    # Date-Kopf in UTC. Die Uhrzeiten im Text stehen wie bei den anderen Kanälen in Ortszeit des Servers – aus
    # beidem zusammen lässt sich die UTC-Abweichung ablesen (grob die Zeitzone, keine Position).
    msg["Date"] = formatdate(usegmt=True)
    msg["Message-ID"] = make_msgid(domain=EMAIL_MSGID_DOMAIN)
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(body, charset="utf-8", cte="quoted-printable")
    return msg


class _ReplyReader:
    """Liest Antwortzeilen des Mailservers und bricht ab, wenn eine Antwort zu viele Zeilen oder Bytes hat."""

    def __init__(self, raw) -> None:
        self._raw = raw
        self.start()

    def start(self) -> None:
        """Beginn einer neuen Antwort."""
        self._lines = self._bytes = 0

    def readline(self, size: int = -1) -> bytes:
        line = self._raw.readline(size)
        self._lines += 1
        self._bytes += len(line)
        if self._lines > EMAIL_MAX_REPLY_LINES or self._bytes > MAX_RESPONSE:
            raise smtplib.SMTPServerDisconnected("Antwort zu lang")
        return line

    def close(self) -> None:
        self._raw.close()


class _SMTPClient(smtplib.SMTP):
    """smtplib.SMTP, dessen Verbindung über _Deadline läuft (Auflösung, netguard, Gesamtfrist).
    Jede Antwort des Servers ist begrenzt (_ReplyReader)."""

    def __init__(self, deadline: "_Deadline", context: ssl.SSLContext | None = None, implicit_tls: bool = False):
        self._deadline = deadline
        self._context = context
        self._implicit_tls = implicit_tls
        super().__init__(local_hostname=EMAIL_HELO, timeout=TIMEOUT)

    def _get_socket(self, host, port, timeout):
        # starttls() prüft gegen self._host; Python vor 3.13 setzt ihn nur im Konstruktor (hier leer).
        self._host = host
        sock = self._deadline.connect((host, port))
        if self._implicit_tls:
            sock = self._context.wrap_socket(sock, server_hostname=host)
        return sock

    def getreply(self):
        if self.file is None:  # neue Verbindung oder gerade auf TLS umgestellt
            self.file = _ReplyReader(self.sock.makefile("rb"))
        self.file.start()
        return super().getreply()  # schließt bei zu langer Antwort und wirft SMTPServerDisconnected


def _email_context(ca_name: str) -> ssl.SSLContext:
    import mqtt  # spät: gleiche CA-Regeln (Datei im Datenverzeichnis, Prüfung immer an)
    try:
        return mqtt.tls_context(ca_name)
    except mqtt.MqttError:
        raise DeliveryError("Eigene CA-Datei fehlt oder ist ungültig (Datei im Datenverzeichnis prüfen)") from None


def _describe_smtp(exc: BaseException) -> str:
    """Fehler beim Mailversand → kurzer deutscher Text, ohne Antworttext des Servers (kann Adressen nennen)."""
    if isinstance(exc, ssl.SSLError):
        return "TLS-Fehler (Zertifikat ungültig oder nicht vertrauenswürdig)"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "Anmeldung abgelehnt – Benutzer und Passwort prüfen"
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return "Mailserver bietet die Anmeldung nicht an – Verschlüsselung und Port prüfen"
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return f"Absender abgelehnt (SMTP {exc.smtp_code})"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "Empfänger abgelehnt"
    if isinstance(exc, smtplib.SMTPResponseException):
        return f"Mailserver antwortet mit SMTP {exc.smtp_code}"
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return "Mailserver hat die Verbindung getrennt"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return _timeout_text()
    if isinstance(exc, socket.gaierror):
        return "Name nicht auflösbar – Adresse prüfen"
    if isinstance(exc, OSError):
        return UNREACHABLE_TEXT
    return "Zustellung fehlgeschlagen"


def deliver_email(channel: dict, clean: dict) -> None:
    """Eine Mail zustellen – alles zusammen höchstens TIMEOUT s. Wirft DeliveryError (kurz, deutsch)."""
    try:
        security, host, port = email_target(channel.get("url") or "")
    except NotifyError as exc:
        raise DeliveryError(str(exc)) from None
    blocked = _blocked_literal(channel["url"])
    if blocked:
        raise DeliveryError(blocked)
    opts = email_options(channel)
    try:
        message = build_email(channel, clean)
    except (NotifyError, ValueError) as exc:
        raise DeliveryError(f"Mail nicht gebaut: {textsafe.clean(exc, 120)}") from None
    context = _email_context(opts["ca_file"]) if security != "plain" else None
    deadline = _Deadline(TIMEOUT, local_only=security == "plain",
                         plain_text="Unverschlüsselt geht nur an Mailserver im eigenen Netz. Dieser Name zeigt "
                                    "ins Internet. Bitte SMTPS oder STARTTLS verwenden.")
    client = None
    delivered = False
    refused: dict = {}
    try:
        client = _SMTPClient(deadline, context, implicit_tls=security == "tls")
        client.connect(host, port)
        client.ehlo()
        if security == "starttls":
            if not client.has_extn("starttls"):
                raise DeliveryError("Mailserver bietet kein STARTTLS an – Port und Verschlüsselung prüfen")
            client.starttls(context=context)
            client.ehlo()
        if opts["user"]:
            client.login(opts["user"], str(channel.get("secret") or ""))
        refused = client.send_message(message, from_addr=opts["from"], to_addrs=list(opts["to"]))
        # Ab hier hat der Mailserver die Mail angenommen: Ein hängendes QUIT oder eine abgelaufene Frist
        # beim Abmelden ist kein Fehler mehr (sonst ginge dieselbe Mail bei der Wiederholung noch einmal hinaus).
        delivered = True
        try:
            client.quit()
        except (smtplib.SMTPException, OSError):
            pass
    except DeliveryError:
        raise
    except Exception as exc:  # noqa: BLE001 – alles wird zu einer kurzen Meldung
        if not delivered:
            raise DeliveryError(_timeout_text() if deadline.fired else _describe_smtp(exc)) from None
    finally:
        deadline.close()
        if client is not None:
            try:
                client.close()
            except OSError:
                pass
    if refused:
        # Teilweise abgelehnt: Die übrigen haben die Mail – keine Wiederholung, aber sichtbar im Zustellstand.
        # Ohne Adressen und ohne Antworttext des Servers.
        raise PartialDelivery(f"{len(refused)} von {len(opts['to'])} Empfängern abgelehnt – Adressen prüfen")


def digest_window(now: float) -> tuple[str, float, float] | None:
    """(Tag, Beginn, Ende) des Vortags in Ortszeit – None vor DIGEST_HOUR Uhr."""
    lt = time.localtime(now)
    if lt.tm_hour < DIGEST_HOUR:
        return None
    today = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    y = time.localtime(today - 12 * 3600)  # sicher im Vortag, auch bei Zeitumstellung
    start = time.mktime((y.tm_year, y.tm_mon, y.tm_mday, 0, 0, 0, 0, 0, -1))
    return time.strftime("%Y-%m-%d", y), start, today


def build_digest(channel: dict, day: str, start: float, end: float) -> dict:
    """Tageszusammenfassung eines Kanals: Ereignisse des Vortags nach Filter (Stufe, Arten) des Kanals,
    ohne die, die lokal bleiben (data.notify = false)."""
    window = {"since": start, "until": end - 0.001, "kinds": channel.get("kinds") or None,
              "level": channel.get("min_level") or "warn", "exclude_kinds": ["notify"],
              "exclude_local": True}
    # Zahlen über den ganzen Tag (ohne Obergrenze), Zeilen getrennt: die ersten des Tages, aufsteigend.
    found = events.level_counts(**window)
    counts = {lv: int(found.get(lv, 0)) for lv in LEVELS}
    total = sum(counts.values())
    rows = events.query(**window, limit=DIGEST_MAX_ITEMS, ascending=True)
    items = []
    for row in rows[:DIGEST_MAX_ITEMS]:
        item = {"title": row.get("title") or "", "level": row.get("level") or "info", "kind": row.get("kind") or "other",
                "time": row.get("t") or start}
        device = _event_device(row)
        if device:
            item.update(device=device, device_id=row["data"].get("device"))
        items.append(item)
    label = time.strftime("%d.%m.%Y", time.localtime(start + 12 * 3600))
    return {"title": f"Tageszusammenfassung für {label}", "level": "info", "kind": "notify", "time": end,
            "digest": {"day": day, "total": total, "counts": counts, "items": items,
                       "more": max(0, total - len(items))}}


def _digest_text(digest: dict) -> str:
    total = int(digest.get("total") or 0)
    if not total:
        return "Keine Ereignisse."
    counts = digest.get("counts") or {}
    text = (f"{total} Ereignisse · {counts.get('crit', 0)} kritisch · {counts.get('warn', 0)} Warnungen · "
            f"{counts.get('info', 0)} Info")
    if digest.get("more"):
        text += f" · die ersten {len(digest.get('items') or [])} stehen unten"
    return text


def _digest_lines(digest: dict, link_base: str | None = None) -> tuple[list[str], int]:
    """Je Ereignis eine gefilterte Zeile (jeder Titel einzeln durch den egress-Filter)."""
    lines, withheld = [], 0
    for item in digest.get("items") or []:
        try:
            clean = outgoing({k: item.get(k) for k in ("title", "level", "kind", "time", "device", "device_id") if item.get(k)},
                             link_base="")
        except egress.NotifyLeak:
            withheld += 1
            continue
        stamp = time.strftime("%H:%M", time.localtime(float(item.get("time") or 0)))
        kind = KIND_LABELS.get(clean.get("kind"), clean.get("kind") or "")
        lines.append(f"{stamp} · {LEVEL_LABELS.get(clean.get('level'), 'Info')} · {kind}: {clean.get('title', '')}")
    return lines, withheld


# ---------------------------------------------------------------------------
# Threads: Router + ein Sender je Kanal
# ---------------------------------------------------------------------------

def _label(channel: dict) -> str:
    """Kanal im Ereignisprotokoll: Kennung + Art – nie der frei gewählte Name, nie Adresse oder Token
    (das Protokoll landet gefiltert im Diagnosepaket; ein Name wie „Handy von Max“ hat dort nichts verloren)."""
    return f"{channel['id']} ({TYPE_LABELS.get(channel['type'], channel['type'])})"


class _Sender:
    """Warteschlange und Thread eines Kanals."""

    def __init__(self, notifier: "Notifier", channel: dict) -> None:
        self.notifier = notifier
        self.channel = channel
        self.queue: deque = deque()
        self.cond = threading.Condition()
        self.sent_times: deque = deque()
        self.crit_times: deque = deque()  # eigener Rahmen für crit (CRIT_RATE_PER_HOUR)
        self.stopped = False
        self.limit_noted: float | None = None  # nicht 0.0: monotonic() zählt ab Systemstart
        self.thread = threading.Thread(target=self._run, daemon=True, name=f"notify-{channel['id']}")
        self.thread.start()

    def put(self, msg: dict) -> None:
        with self.cond:
            if len(self.queue) >= QUEUE_MAX:
                self.queue.popleft()
                _record(self.channel["id"], True, dropped=1, attempt=False, kind=self.channel.get("type"))
            msg.setdefault("attempt", 0)
            msg.setdefault("due", 0.0)
            self.queue.append(msg)
            self.cond.notify()

    def stop(self) -> None:
        with self.cond:
            self.stopped = True
            self.cond.notify()

    def _next(self) -> dict | None:
        with self.cond:
            while not self.stopped:
                now = time.monotonic()
                due = [m for m in self.queue if m["due"] <= now]
                if due:
                    msg = due[0]
                    self.queue.remove(msg)
                    return msg
                wait = min((m["due"] for m in self.queue), default=now + 60) - now
                self.cond.wait(timeout=max(0.05, min(wait, 60)))
            return None

    def _times(self, msg: dict) -> tuple[deque, int]:
        """Zeitstempel und Stundengrenze für diese Meldung: crit hat einen eigenen Rahmen – viele
        warn/info-Meldungen (manche lassen sich von außen auslösen) verdrängen so nie einen Ausfall."""
        if msg.get("level") == "crit" and not msg.get("resolved"):
            return self.crit_times, CRIT_RATE_PER_HOUR
        return self.sent_times, int(self.channel.get("rate_per_hour") or DEFAULT_RATE_PER_HOUR)

    def _rate_ok(self, msg: dict | None = None) -> bool:
        times, limit = self._times(msg or {})
        now = time.monotonic()
        while times and now - times[0] > 3600:
            times.popleft()
        return len(times) < limit

    def _run(self) -> None:
        while True:
            msg = self._next()
            if msg is None:
                return
            channel = self.channel
            if not msg.get("attempt") and not self._rate_ok(msg):
                _record(channel["id"], True, dropped=1, attempt=False, kind=channel.get("type"))
                if self.limit_noted is None or time.monotonic() - self.limit_noted > 3600:
                    self.limit_noted = time.monotonic()
                    events.emit("notify", "warn", f"Benachrichtigungen über Kanal {_label(channel)} gedrosselt: "
                                f"mehr als {channel['rate_per_hour']} je Stunde",
                                {"channel": channel["id"], "reason": "rate"})
                continue
            try:
                clean = outgoing(msg)
            except egress.NotifyLeak as exc:
                _record(channel["id"], False, str(exc), kind=channel.get("type"))
                events.emit("notify", "warn", f"Benachrichtigung über Kanal {_label(channel)} zurückgehalten: {exc}",
                            {"channel": channel["id"], "reason": "filter"})
                continue
            if not msg.get("attempt"):
                self._times(msg)[0].append(time.monotonic())
            try:
                self.notifier.deliver(channel, clean)
            except PartialDelivery as exc:
                _record(channel["id"], False, str(exc), kind=channel.get("type"))
                continue
            except DeliveryError as exc:
                _record(channel["id"], False, str(exc), kind=channel.get("type"))
                attempt = int(msg.get("attempt", 0))
                if attempt < len(RETRY_DELAYS) and not self.stopped:
                    msg["attempt"] = attempt + 1
                    msg["due"] = time.monotonic() + RETRY_DELAYS[attempt]
                    with self.cond:
                        self.queue.append(msg)
                else:
                    _record(channel["id"], True, dropped=1, attempt=False, kind=channel.get("type"))
                    events.emit("notify", "warn", f"Benachrichtigung über Kanal {_label(channel)} verworfen "
                                f"nach {len(RETRY_DELAYS) + 1} Versuchen: {exc}",
                                {"channel": channel["id"], "reason": "retries"})
                continue
            _record(channel["id"], True, kind=channel.get("type"))

    def queued(self) -> int:
        with self.cond:
            return len(self.queue)


class Notifier:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        # Schützt nur last_id/saved_id. skip_to() läuft unter store.lock, _sync_channels() greift mit self.lock
        # auf die Datenbank zu: skip_to() darf self.lock darum nie nehmen, und unter id_lock gibt es keinen
        # Datenbankzugriff – sonst warten beide ewig aufeinander.
        self.id_lock = threading.RLock()   # RLock: flush() läuft auch im Signal-Handler
        self.wake_event = threading.Event()
        self.routers: dict[str, ChannelRouter] = {}
        self.senders: dict[str, _Sender] = {}
        self.thread: threading.Thread | None = None
        self.last_id = 0
        self.saved_id = 0
        self.saved_at = float("-inf")  # monotonic() zählt ab Systemstart
        self.version = ""
        self.deliver_fn = deliver
        self._dirty = True
        self.unsaved: dict[tuple, None] = {}  # schon verteilte Ereignisse, die noch nicht in der Datenbank stehen
        self.batch_full = False
        self.stopped = False
        self.held = False   # beim Beenden: gespeicherte Ereignisse erst nach dem Neustart verteilen (hold)
        self.saved_states: dict[str, SavedState] = {}
        self.states_saved_at = float("-inf")
        self.digest_checked = float("-inf")  # monotonic – Tageszusammenfassungen höchstens jede Minute prüfen

    # --- Steuerung -------------------------------------------------------------
    def start(self, version: str = "") -> None:
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.version = version
            # Position hier festlegen, nicht erst im Thread: sonst gälten Ereignisse zwischen start()
            # und dem ersten Lauf des Threads als „schon gesehen“ und würden nie gemeldet.
            self._load_position()
            events.add_listener(self.wake)
            self.thread = threading.Thread(target=self._run, daemon=True, name="notify-router")
            self.thread.start()

    def wake(self) -> None:
        self.wake_event.set()

    def stop(self) -> None:
        """Router und Sender beenden (Tests, Herunterfahren). Merkt sich vorher die Position."""
        self.stopped = True
        self.wake_event.set()
        self.flush()
        with self.lock:
            for sender in self.senders.values():
                sender.stop()

    def hold(self) -> None:
        """Beim Herunterfahren, vor dem letzten Einlesen: Ab jetzt gespeicherte Ereignisse verteilt erst der nächste Start.
        Sonst gälten sie als zugestellt, obwohl der Prozess endet, bevor die Meldung hinausgeht."""
        self.held = True

    def flush(self) -> None:
        """Position und Zustand der Kanäle sofort speichern (SIGTERM): sonst schickt ein Neustart schon
        Zugestelltes noch einmal, und für ein offenes Problem fehlte später „behoben“."""
        self._save_position(force=True)
        self._save_states(force=True, restamp=True)

    def _saved(self, cid: str) -> SavedState:
        if cid not in self.saved_states:
            self.saved_states[cid] = SavedState(ROUTER_STATE_PREFIX + cid, max_age=ROUTER_STATE_MAX_AGE)
        return self.saved_states[cid]

    def _load_state(self, cid: str, router: ChannelRouter) -> None:
        """Gespeicherten Zustand übernehmen. Älter als ROUTER_STATE_MAX_AGE (Container lange aus, Kanal lange
        ausgeschaltet) gilt er nicht mehr: Ein inzwischen still behobenes Problem bliebe sonst offen, und
        jeder spätere Alarm desselben Betreffs gälte als „schon gemeldet“."""
        saved = self._saved(cid)
        payload = saved.load()
        if payload is not None:
            payload, same = _unwrap_router_state(router.channel, payload)
            if not same:                           # anderes Ziel (geändert, Sicherung zurückgespielt)
                saved.clear()
                print("[notify] Gespeicherter Zustand eines Kanals verworfen (anderes Ziel)", flush=True)
                return
            try:
                router.import_state(payload)
            except (ValueError, TypeError, RecursionError):
                router.state.clear()
        if saved.reason in ("abgelaufen", "kaputt"):
            print(f"[notify] Gespeicherter Zustand eines Kanals verworfen ({saved.reason})", flush=True)

    def _save_states(self, force: bool = False, restamp: bool = False) -> None:
        """Zustand je Kanal in notify_meta – nur, wenn er sich geändert hat (oder zum Neu-Stempeln),
        höchstens alle ROUTER_STATE_EVERY s. restamp (Herunterfahren): alle mit der jetzigen Zeit."""
        if not force and time.monotonic() - self.states_saved_at < ROUTER_STATE_EVERY:
            return
        with self.lock:
            routers = list(self.routers.items())
        for cid, router in routers:
            try:
                state = _wrap_router_state(router.channel, router.export_state())
            except (TypeError, ValueError):
                continue
            self._saved(cid).save(state, restamp=restamp)
        self.states_saved_at = time.monotonic()

    def _forget_states(self, known: set[str]) -> None:
        """Gespeicherten Zustand von Kanälen löschen, die es nicht mehr gibt (z. B. nach einer
        Wiederherstellung ohne diesen Kanal). Ausgeschaltete Kanäle behalten ihn (er verfällt mit der Zeit)."""
        for key in meta_keys(ROUTER_STATE_PREFIX):
            cid = key[len(ROUTER_STATE_PREFIX):]
            if cid not in known:
                meta_set(key, None)
                self.saved_states.pop(cid, None)

    def skip_to(self, event_id: int) -> None:
        """Nach einer Wiederherstellung (backup.py): Ereignisse bis event_id gelten als verteilt – die
        übernommenen alten Ereignisse lösen keine Meldungen aus. Läuft unter store.lock (siehe id_lock)."""
        with self.id_lock:
            self.last_id = max(self.last_id, int(event_id))
        self._save_position(force=True)

    def reload(self) -> None:
        self._dirty = True
        self.wake_event.set()

    def deliver(self, channel: dict, clean: dict) -> None:
        self.deliver_fn(channel, clean, self.version)

    def queued(self, channel_id: str) -> int:
        sender = self.senders.get(channel_id)
        return sender.queued() if sender else 0

    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    # --- Kanäle --------------------------------------------------------------
    def _sync_channels(self) -> None:
        try:
            every = _load_all()
        except Exception:
            return
        channels = [c for c in every if c["enabled"]]
        known = {c["id"] for c in every}
        self._forget_states(known)
        with self.lock:
            wanted = {c["id"]: c for c in channels}
            for cid in list(self.senders):
                if cid not in wanted:
                    self.senders.pop(cid).stop()
                    router = self.routers.pop(cid, None)
                    if router is not None and cid in known:  # ausgeschaltet (nicht gelöscht): Zustand sichern
                        self._saved(cid).save(_wrap_router_state(router.channel, router.export_state()),
                                              restamp=True)
            for cid, channel in wanted.items():
                if cid in self.senders:
                    self.senders[cid].channel = channel
                    router = self.routers[cid]
                    if _channel_target(router.channel) != _channel_target(channel):
                        # Anderes Ziel: offene Betreffe und Sperrzeiten gehören zum alten – neu anfangen.
                        router.state.clear()
                        self._saved(cid).clear()
                    router.configure(channel)
                else:
                    self.routers[cid] = ChannelRouter(channel)
                    self._load_state(cid, self.routers[cid])
                    self.senders[cid] = _Sender(self, channel)
            self._dirty = False

    # --- Ereignisse ------------------------------------------------------------
    def _load_position(self) -> None:
        before = self.last_id
        try:
            _ensure()
            rows = store.query("SELECT value FROM notify_meta WHERE key='last_id'")
            saved = int(rows[0][0]) if rows else None
        except Exception:
            saved = None
        current = events.max_id()
        with self.id_lock:
            if self.last_id != before:  # skip_to() kam dazwischen: dessen Position gilt
                return
            self.last_id = self.saved_id = current if saved is None or saved > current else saved
            if saved is None:
                self.saved_id = -1   # steht noch nirgends: flush() muss sie auch ohne neues Ereignis schreiben

    def _save_position(self, force: bool = False) -> None:
        with self.id_lock:
            last_id, saved_id = self.last_id, self.saved_id
        if last_id == saved_id or (not force and time.monotonic() - self.saved_at < 10):
            return
        try:
            _ensure()
            store.execute("INSERT INTO notify_meta(key, value) VALUES('last_id', ?) ON CONFLICT(key) "
                          "DO UPDATE SET value=excluded.value", (str(last_id),))
            with self.id_lock:
                self.saved_id, self.saved_at = last_id, time.monotonic()
        except Exception:
            pass

    def process(self, now: float | None = None) -> int:
        """Ein Durchgang: neue Ereignisse verteilen, Zurückgehaltenes nachholen. Gibt die Zahl Meldungen zurück
        (self.batch_full sagt, ob noch mehr Ereignisse warten)."""
        if self._dirty:
            self._sync_channels()
        now = time.time() if now is None else now
        count = 0
        batch = events.after_id(self.last_id, BATCH)
        if self.held:   # nach dem Lesen prüfen: Was erst nach hold() gespeichert wurde, bleibt so sicher liegen
            batch = []
        self.batch_full = len(batch) >= BATCH
        batch += events.pending()
        with self.lock:
            routers = list(self.routers.items())
        for event in batch:
            key = (event.get("t"), event.get("kind"), event.get("title"))
            if event["id"] is None:
                if key in self.unsaved:
                    continue
                self.unsaved[key] = None
                while len(self.unsaved) > UNSAVED_MAX:
                    del self.unsaved[next(iter(self.unsaved))]
            else:
                with self.id_lock:
                    self.last_id = max(self.last_id, int(event["id"]))
                if key in self.unsaved:   # ging schon hinaus, als es sich noch nicht speichern ließ
                    del self.unsaved[key]
                    continue
            if now - float(event.get("t") or now) > BACKLOG_SECONDS:
                continue  # zu alt (z. B. nach einem Neustart) – nicht nachträglich alarmieren
            for cid, router in routers:
                for msg in router.offer(event):
                    self.senders[cid].put(msg)
                    count += 1
        for cid, router in routers:
            for msg in router.tick():
                self.senders[cid].put(msg)
                count += 1
        count += self.digests(now)
        # Hat der Durchgang Meldungen erzeugt, Position sofort sichern (eine UPSERT-Zeile) – sonst
        # verschickt ein Neustart innerhalb der nächsten Sekunden dieselben Meldungen noch einmal.
        self._save_position(force=count > 0)
        self._save_states(force=count > 0)
        return count

    def digests(self, now: float | None = None, force: bool = False) -> int:
        """Tageszusammenfassung (nur E-Mail, je Kanal abschaltbar, Standard aus): einmal am Tag ab DIGEST_HOUR
        die Ereignisse des Vortags. Wird sie für einen Kanal zum ersten Mal fällig, gilt der Vortag als erledigt –
        die erste Zusammenfassung kommt am nächsten Morgen (kein Nachholen alter Tage)."""
        if not force and time.monotonic() - self.digest_checked < DIGEST_CHECK_SECONDS:
            return 0
        self.digest_checked = time.monotonic()
        window = digest_window(time.time() if now is None else now)
        if window is None:
            return 0
        day, start, end = window
        with self.lock:
            routers = list(self.routers.items())
        count = 0
        for cid, router in routers:
            channel = router.channel
            if channel.get("type") != "email" or not email_options(channel)["digest"] or cid not in self.senders:
                continue
            key = DIGEST_PREFIX + cid
            last = meta_get(key)
            if last is not None and last > day:
                # Gemerkter Tag liegt in der Zukunft (Uhr ging zeitweise vor, z. B. GPS-Wochenüberlauf oder
                # falsche RTC): ungültig – wie beim ersten Mal nur den aktuellen Tag merken, sonst bliebe die
                # Zusammenfassung bis zu diesem Datum aus.
                meta_set(key, day)
                continue
            if last == day:
                continue
            if not meta_set(key, day) or last is None:
                continue
            self.senders[cid].put(build_digest(channel, day, start, end))
            count += 1
        return count

    def _run(self) -> None:
        while not self.stopped:
            self.wake_event.wait(POLL_SECONDS)
            self.wake_event.clear()
            if self.stopped:
                return
            try:
                self.process()
                while self.batch_full:
                    self.process()
            except Exception as exc:  # nie sterben: Benachrichtigungen sind nie kritisch
                print(f"[notify] Fehler im Verteiler: {type(exc).__name__}", flush=True)


NOTIFIER = Notifier()


def start(version: str = "") -> None:
    NOTIFIER.start(version)
    warn_blocked_channels()


def hold() -> None:
    """Beim Herunterfahren (SIGTERM), vor dem letzten Einlesen: nichts Neues mehr verteilen."""
    NOTIFIER.hold()


def flush() -> None:
    """Beim Herunterfahren (SIGTERM): Position der verteilten Ereignisse sichern."""
    NOTIFIER.flush()


class TestRateLimited(NotifyError):
    """Zu viele Testnachrichten in kurzer Zeit (Text nennt die Wartezeit)."""


TEST_PER_MINUTE = 5          # Testnachrichten insgesamt je Minute
TEST_CHANNEL_GAP = 5.0       # Sekunden zwischen zwei Tests desselben Kanals
_TEST_LOCK = threading.Lock()
_TEST_TIMES: deque = deque()
_TEST_LAST: dict[str, float] = {}


def _test_allowed(channel_id: str, now: float | None = None) -> None:
    """Bremse für den Test-Knopf: höchstens TEST_PER_MINUTE je Minute, je Kanal alle TEST_CHANNEL_GAP s."""
    now = time.monotonic() if now is None else now
    with _TEST_LOCK:
        while _TEST_TIMES and now - _TEST_TIMES[0] >= 60.0:
            _TEST_TIMES.popleft()
        last = _TEST_LAST.get(channel_id)
        if last is not None and now - last < TEST_CHANNEL_GAP:
            raise TestRateLimited(f"Warte {numfmt.number(TEST_CHANNEL_GAP, 0)} s, bevor du diesen Kanal "
                                  "erneut testest.")
        if len(_TEST_TIMES) >= TEST_PER_MINUTE:
            raise TestRateLimited(f"Höchstens {TEST_PER_MINUTE} Testnachrichten je Minute – bitte kurz warten.")
        _TEST_TIMES.append(now)
        _TEST_LAST[channel_id] = now
        for key in [k for k, t in _TEST_LAST.items() if now - t >= 60.0]:
            del _TEST_LAST[key]


def send_test(channel_id: str) -> dict:
    """Testnachricht sofort und ohne Wiederholung senden (Knopf im Dashboard)."""
    channel = get_channel(str(channel_id or ""))
    if channel is None:
        raise NotifyError("Diesen Kanal gibt es nicht (mehr)")
    _test_allowed(channel["id"])
    msg = {"title": "Testnachricht von ntp-gui", "level": "info", "kind": "notify", "time": time.time(),
           "test": True}
    try:
        clean = outgoing(msg)
        NOTIFIER.deliver(channel, clean)
    except (DeliveryError, egress.NotifyLeak) as exc:
        _record(channel["id"], False, str(exc), kind=channel.get("type"))
        return {"ok": False, "error": textsafe.clean(exc, 200), "status": status_of(get_channel(channel["id"]) or channel)}
    _record(channel["id"], True, kind=channel.get("type"))
    return {"ok": True, "status": status_of(get_channel(channel["id"]) or channel)}


def api_config() -> dict:
    """GET /api/notify (nur Verwaltungsrecht): Kanäle maskiert + Auswahllisten."""
    try:
        link = settings.values().get("notify_dashboard_url") or ""
    except Exception:
        link = ""
    return {
        "channels": list_channels(),
        "types": [{"value": t, "label": TYPE_LABELS[t]} for t in CHANNEL_TYPES],
        "levels": [{"value": lv, "label": LEVEL_LABELS[lv]} for lv in LEVELS],
        "kinds": [{"value": k, "label": KIND_LABELS.get(k, k)} for k in events.KINDS if k != "notify"],
        "defaults": {"min_level": "warn", "debounce_min": DEFAULT_DEBOUNCE_MIN,
                     "rate_per_hour": DEFAULT_RATE_PER_HOUR, "resolved": True},
        "limits": {"channels": MAX_CHANNELS, "retry_seconds": list(RETRY_DELAYS), "timeout": TIMEOUT},
        "email": {"security": [{"value": k, "label": EMAIL_SECURITY_LABELS[k], "port": EMAIL_PORTS[k]}
                               for k in EMAIL_SECURITY],
                  "max_recipients": EMAIL_MAX_TO, "digest_hour": DIGEST_HOUR},
        "dashboard_url": link,
        "running": NOTIFIER.running(),
    }


def api_status() -> dict:
    """GET /api/notify/status (Leserecht): nur Kennung, Art und Zustellstand – keine Adressen, keine Tokens
    und auch nicht der frei gewählte Name (kann „Handy von Max“ heißen; Lese-Schlüssel stecken in Widgets)."""
    out = []
    try:
        rows = _load_all()
    except Exception:
        rows = []
    for channel in rows:
        out.append({"id": channel["id"], "type": channel["type"],
                    "enabled": channel["enabled"], "status": status_of(channel, NOTIFIER.queued(channel["id"]))})
    return {"channels": out, "running": NOTIFIER.running()}


def metrics_summary() -> dict[str, dict[str, int]]:
    """Für /metrics: Summen je Kanal-Art (webhook, ntfy, gotify, apprise) – konfigurierte und eingeschaltete
    Kanäle, eingeschaltete mit letztem Zustellversuch fehlgeschlagen, Warteschlange und die Zähler seit dem
    Start. Keine Kennung, kein Name, keine Adresse."""
    out = {kind: {"channels": 0, "enabled": 0, "failing": 0, "queued": 0, "ok": 0, "failed": 0, "dropped": 0}
           for kind in CHANNEL_TYPES}
    try:
        rows = _load_all()
    except Exception:
        rows = []
    for channel in rows:
        row = out.get(channel.get("type"))
        if row is None:
            continue
        state = status_of(channel)["state"]
        row["channels"] += 1
        if channel.get("enabled"):
            row["enabled"] += 1
            row["queued"] += NOTIFIER.queued(channel["id"])
            if state == "error":
                row["failing"] += 1
    with _TALLY_LOCK:
        for kind, counts in _TALLY.items():
            if kind in out:
                out[kind].update(counts)
    return out


# Für Tests: Zustand zurücksetzen.
def _reset_for_tests() -> None:
    global NOTIFIER
    NOTIFIER.stop()
    events._LISTENERS[:] = [cb for cb in events._LISTENERS if cb != NOTIFIER.wake]
    NOTIFIER = Notifier()
    with _TEST_LOCK:
        _TEST_TIMES.clear()
        _TEST_LAST.clear()
    _READY["db"] = None
    _KNOWN.update(t=0.0, ok=False, names=[], values={})
    with _TALLY_LOCK:
        _TALLY.clear()
