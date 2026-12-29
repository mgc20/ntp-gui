"""Sicherung und Wiederherstellung (1.6, Thema T5) – alles außer Position und Geheimnissen.

GET /api/backup liefert eine .tar.gz mit genau diesen Teilen:

  manifest.json       Format, ntp-gui-Version, Schema-Versionen, Teile mit Größe und SHA-256
  einstellungen.json  die im Dashboard gespeicherten Werte – ohne Passwort-Hash und ohne
                      Werte, die Geheimnisse enthalten können (SECRET_SETTINGS)
  kalibrierung.json   Zustand und Protokoll der GPS-Kalibrierung (autocal.json), Schlüssel
                      mit Position/Winkel/Geheimnis entfernt
  daten.sqlite        ein Abzug der Datenbank als NEUE, leere Datei, in die nur die Tabellen
                      und Spalten aus ALLOWLIST per INSERT … SELECT kopiert werden

Warum ein neuer Abzug statt einer Kopie von ntp-gui.db: In den freien Seiten einer SQLite-Datei
stehen gelöschte Werte weiter (alte GPS-Zustände, API-Schlüssel-Hashes, Satellitenwinkel aus
Antennentests). Die neue Datei enthält nur, was ausdrücklich auf der Allowlist steht – auch
Spalten, die eine spätere Version hinzufügt, erst nach ausdrücklicher Freigabe hier.

Abholen lassen (1.16): Ein Schlüssel mit Recht „backup“ darf GET /api/backup und /api/backup/list – sonst
nichts. PickupGate drosselt je Schlüssel, pickup_event() schreibt jede Abholung ins Ereignisprotokoll.

Nie in der Sicherung (Entscheidung F4): gelernte GPS-Position, Satellitenwinkel (Tabellen
gnss_state, gps_bound, antenna_tests, holdover_*), API-Schlüssel (api_keys), Passwort-Hash,
Kanal-Tokens und das Passwort eines E-Mail-Kanals (notify_channels.secret), ntfy-Themen (auf öffentlichen Servern das einzige
Zugangsmerkmal), Adressen mit Pfad (dort stecken oft Webhook-IDs – gespeichert wird dann nur
Schema://Host:Port), DNS-over-HTTPS-Adressen (Konto-Kennung im Pfad), NTS-Schlüssel und
-Zertifikate samt eigener Zertifizierungsstelle (liegen nicht in DATA_DIR und werden nie gelesen), eigene Instanzen im Verbund mit ihren
Schlüsseln (Tabelle federation_peers, 1.14 – nach dem Einspielen neu eintragen; Einträge auf dem Gerät
bleiben beim Wiederherstellen stehen), empfangene Lebenszeichen (Tabelle ping_checks, für sie gilt dasselbe: Ihre
Adressen sind geheim). Die Vorschau beim Wiederherstellen nennt, was neu einzugeben ist –
bei den eigenen Instanzen nur ein fester Hinweis, wenn hier noch keine eingetragen ist (ohne Namen und
Adressen, die Sicherung kennt sie nicht).

Wiederherstellen in zwei Schritten (stage_upload → preview → apply):
  * Upload höchstens MAX_UPLOAD Bytes (eigenes Limit statt MAX_BODY) in einen privaten
    Ordner unter DATA_DIR; dort bleibt er höchstens PENDING_TTL Sekunden.
  * Prüfung ohne tar.extract(): nur bekannte Dateinamen, nur reguläre Dateien (keine Links,
    Gerätedateien, Ordner), kein absoluter Pfad, kein „..“, dazu tarfile.data_filter als zweite
    Meinung; Größe je Teil (daten.sqlite: upload_db_limit(), aus 30 Tagen Verlauf plus Client-Daten
    gemessen, höchstens UPLOAD_DB_CAP) und entpackt insgesamt begrenzt, Verhältnis entpackt/Upload höchstens MAX_RATIO
    (Gzip-Bombe), freier Platz mit DISK_RESERVE – alles aus den Tar-Köpfen, BEVOR ein Teil
    geschrieben wird; manifest.json zuerst (Format, Versionen, angekündigte Größen);
    PAX-/Langname-Köpfe höchstens 64 KiB; Prüfsummen aus dem Manifest; Format- und
    Schema-Version höchstens die eigene (ältere werden migriert, neuere abgelehnt); die
    Datenbank muss genau das Schema der Allowlist haben (keine Views, Trigger, Indizes, fremden
    Tabellen).
  * apply: erst eine Sicherung des jetzigen Stands nach DATA_DIR/sicherungen, dann alles oder nichts:
    Einstellungen und Kalibrierung als geprüfte temporäre Dateien, dann die Datenbank in EINER
    Transaktion auf der gemeinsamen Verbindung (store.lock): je Tabelle DELETE + INSERT … SELECT aus
    der angehängten Sicherung – mit denselben Filtern wie beim Erstellen (Messpunkt-Allowlist,
    Position/Winkel/Geheimnisse, gültige IP-Adressen, feste Muster), denn das Manifest ist nicht
    signiert. Direkt vor dem COMMIT, noch in der Transaktion, werden die Dateien per os.replace
    eingesetzt; scheitert das oder das COMMIT, kommen die alten Dateien zurück und die Transaktion wird
    verworfen. Scheitert erst danach etwas, wird die eben geschriebene automatische Sicherung
    zurückgespielt – die Kanäle dabei aus ihren vor dem Austausch festgehaltenen Zeilen (mit Tokens).
  * Messpunkte nur bis zum Zeitpunkt der Sicherung (manifest.created, höchstens MAX_CREATED_AHEAD in der
    Zukunft) und bis jetzt + FUTURE_TOL; Texte und Quellnamen in Messpunkten ohne Koordinaten.
  * Jahreskalender (history_days): Hat die Sicherung keine Tageswerte (Schema 1), bleibt der vorhandene stehen.
    Sonst ersetzt sie nur die Tage vor dem Ortsdatum von manifest.created.
  * Kanäle gehen durch notify.validate. Vorhandene (gleiche ID, Art, Schema://Host:Port) behalten
    ihre Tokens von hier, alle anderen kommen ausgeschaltet.

Warum die laufende Datenbank nicht durch eine Datei ersetzt wird: Alle Threads teilen sich eine
offene Verbindung (store.py) im WAL-Modus. Eine Datei darunter auszutauschen ließe -wal/-shm
zur alten Datei passen (Beschädigung), offene Verbindungen sähen die alte Datei weiter, und
Tabellen außerhalb der Sicherung (API-Schlüssel, GNSS-Zustand) gingen verloren. Über die
Verbindung selbst ist der Austausch atomar (Transaktion), wartet sauber auf laufende Schreiber
(dieselbe Sperre wie alle anderen) und lässt alles außerhalb der Allowlist unberührt.

Nur Standardbibliothek. Nichts geht hinaus: Die Sicherung ist ein Download.
"""

from __future__ import annotations

import contextlib
import errno
import functools
import gzip
import hashlib
import io
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import stat
import tarfile
import tempfile
import threading
import time
import urllib.parse
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable

import clockprofiles
import daystats
import egress
import events
import history
import settings
import store
import textsafe

FORMAT = "ntp-gui-sicherung"
FORMAT_VERSION = 1
DUMP_SCHEMA = 3              # Version der Allowlist (Tabellen und Spalten in daten.sqlite)

MANIFEST = "manifest.json"
SETTINGS_PART = "einstellungen.json"
AUTOCAL_PART = "kalibrierung.json"
DB_PART = "daten.sqlite"
PARTS = (MANIFEST, SETTINGS_PART, AUTOCAL_PART, DB_PART)

MAX_UPLOAD = 200 * 1024 * 1024          # Upload (komprimiert)
MIB = 1024 * 1024
# Grenze für daten.sqlite, gemessen mit backup.create() (1.6.0): 30 Tage Verlauf bei 10 s mit sechs Quellen,
# GPS und vollen Nachkommastellen ergeben 175 MiB (≈ 5,8 MiB je Tag); dazu Client-Daten an ihren
# Obergrenzen (2 Mio. Messpunkte, 2000 Clients mit 30 Tagen Stundenwerten, 50 000 Ereignisse) ≈ 177 MiB,
# zusammen 352 MiB. Reserve: 8 MiB je Verlaufstag (PTP, mehr Quellen) und 256 MiB für den Rest – bei 30 Tagen
# 496 MiB. Ein größerer HISTORY_DAYS hebt die Grenze mit an, aber für hochgeladene Sicherungen höchstens
# bis UPLOAD_DB_CAP: Mehr passt bei echten Messwerten (Packverhältnis 2,5 bis 4,5) ohnehin nicht durch
# MAX_UPLOAD, und so bleibt eine 1-GB-Datei (T5) auch bei großem HISTORY_DAYS über die Größe abgelehnt.
# Nur das Zurückspielen der eigenen automatischen Sicherung (_rollback, Datei vom Gerät selbst) nutzt die
# ungedeckelte Grenze db_limit(), damit es auch bei langem Verlauf gelingt.
DB_LIMIT_PER_DAY = 8 * MIB
DB_LIMIT_BASE = 256 * MIB
UPLOAD_DB_CAP = MAX_UPLOAD * 9 // 2      # 900 MiB, unter 10^9 Byte


def db_limit(days: float | None = None) -> int:
    """Größte daten.sqlite, die dieser Aufbau selbst erzeugen kann (HISTORY_DAYS, mindestens 30 Tage)."""
    days = history.retention_days() if days is None else days
    return int(DB_LIMIT_BASE + DB_LIMIT_PER_DAY * max(history.DEFAULT_DAYS, days))


def upload_db_limit(days: float | None = None) -> int:
    """Größte erlaubte daten.sqlite in einer hochgeladenen Sicherung: db_limit(), gedeckelt bei UPLOAD_DB_CAP."""
    return min(db_limit(days), UPLOAD_DB_CAP)


PART_LIMITS = {MANIFEST: 1 * MIB, SETTINGS_PART: 4 * MIB, AUTOCAL_PART: 8 * MIB, DB_PART: upload_db_limit()}
MAX_UNPACKED = sum(PART_LIMITS.values()) + 1 * MIB   # entpackt insgesamt, mit Tar-Köpfen
# Entpackt höchstens so viel mal größer als der Upload. Gemessen: echte Messwerte 2,5 bis 4,5; 30 Tage fast
# gleicher Messpunkte (ohne chrony, alle Felder leer) knapp 17, periodische Testdaten gut 19. Nullen packt
# gzip etwa 1000 : 1. Erst ab RATIO_FLOOR, denn kleine, fast leere Datenbanken packen sich noch besser.
MAX_RATIO = 100
RATIO_FLOOR = 32 * MIB
# Freier Platz, der nach dem Entpacken im Datenverzeichnis bleiben muss: Verlauf, Ereignisse und SQLite
# (WAL) schreiben weiter, und das Übernehmen braucht noch Platz für die automatische Sicherung.
DISK_RESERVE = 128 * MIB
MAX_META_HEADER = 64 * 1024              # PAX-Kopf / GNU-Langname
PENDING_TTL = 15 * 60.0                  # so lange bleibt ein geprüfter Upload liegen
CHUNK = 64 * 1024
COMPRESS_LEVEL = 3                       # gzip: auf dem Pi deutlich schneller als 9, kaum größer

BACKUP_DIR = "sicherungen"               # unter DATA_DIR
STAGING_DIR = ".wiederherstellen"        # unter DATA_DIR, privat (0700)
AUTO_PREFIX = "vor-wiederherstellung-"
NIGHTLY_PREFIX = "nacht-"
UPDATE_PREFIX = "vor-update-"            # 1.13: Ordner mit Kopie von settings.json und ntp-gui.db vor einem Update
KEEP_AUTO = 5
KEEP_NIGHTLY = 7
KEEP_UPDATE = 3
NIGHTLY_HOUR = 3                         # Ortszeit des Servers
_UPDATE_VERSION = r"(?:[0-9]{1,4}(?:\.[0-9]{1,4}){1,3}(?:[-+][0-9A-Za-z.]{1,20})?|unbekannt)"
_UPDATE_RE = re.compile(r"^vor-update-(?P<version>" + _UPDATE_VERSION + r")-(?P<stamp>\d{8}-\d{6})\Z")
# Archive vor einer Wiederherstellung und nachts: <Präfix><Datum>[-<Uhrzeit>][-n<laufende Nummer>].tar.gz.
# Die Nummer (seit 1.13) macht den Namen eindeutig und gibt die Reihenfolge fürs Rotieren vor; Namen ohne
# Nummer (ältere Versionen, auch nach einem Downgrade) ordnet die Rotation nach ihrer Änderungszeit zwischen die
# nummerierten ein; sie bleiben lesbar. Nummern über _ORDER_MAX gelten wie Namen ohne Nummer.
_LOCAL_RE = re.compile(r"^(?P<prefix>vor-wiederherstellung-|nacht-)(?P<stamp>\d{8}(?:-\d{6})?)"
                       r"(?:-n(?P<order>[1-9]\d{0,9}))?\.tar\.gz\Z")
_STORED_RE = re.compile(r"^(?:(?:vor-wiederherstellung|nacht)-\d{8}(?:-\d{6})?(?:-n[1-9]\d{0,9})?\.tar\.gz"
                        r"|vor-update-" + _UPDATE_VERSION + r"-\d{8}-\d{6})\Z")

# Einstellungen, die Geheimnisse enthalten können – nie sichern: DoH-Pfad, DoT-Name und feste Adressen
# tragen bei NextDNS die persönliche Konto-Kennung (<id>.dns.nextdns.io). Beim Wiederherstellen bleibt
# der jetzige Wert stehen; fehlt er, nennt die Vorschau ihn unter „neu eingeben“.
SECRET_SETTINGS = ((frozenset(settings.MASKED_FOR_READ) - frozenset(settings.MASKED_NOT_SECRET))
                   | {"dns_dot", "dns_pin"} | frozenset(settings.SECRET_FIELDS))

# Einstellungen, deren Änderung Zugang, Erreichbarkeit, ausgehende Verbindungen oder die ausgelieferte
# Zeit betrifft – die Vorschau nennt sie zuerst und einzeln mit altem und neuem Wert (ein präpariertes
# Archiv soll nichts still ändern). Alle übrigen Änderungen stehen darunter („changes“).
SECURITY_SETTINGS = ("bind_address", "allow_networks", "deny_networks", "trusted_proxies", "web_allowed_hosts",
                     "clock_public", "federation_title", "notify_lan_addresses", "notify_dashboard_url", "update_check",
                     "mqtt_enable", "mqtt_url", "mqtt_events", "mqtt_discovery", "mqtt_ca_file", "clients_rdns", "nts_server_enable", "ntp_sources", "netgps_devices", "dns_mode", "dns_servers",
                     "ntp_port", "nts_server_port", "nts_server_cert", "nts_server_key", "nts_own_ca", "serve_unsynced",
                     "local_stratum", "local_orphan", "shared_time_place", "shared_time_servers", "ntp_ratelimit", "makestep", "ntp_minsources",
                     "ntp_source_options", "gps_refclock_options", "gps_pps_options")
# Versionsangabe im Manifest (nicht signiert): nur in dieser Form anzeigen, sonst „unbekannt“.
_VERSION_RE = re.compile(r"[0-9]{1,4}(\.[0-9]{1,4}){1,3}([-+][0-9A-Za-z.]{1,20})?")
MAX_META_HEADERS = 32                    # PAX-/Langname-Köpfe je Archiv (sonst Rekursion in tarfile)
# Zeitpunkt der Sicherung (manifest.created, nicht signiert): höchstens so weit in der Zukunft, sonst
# abgelehnt. Messpunkte übernimmt das Einspielen nur bis created und bis jetzt + FUTURE_TOL – Messpunkte
# aus der Zukunft blieben sonst stehen, auch nach dem Zurückspielen der automatischen Sicherung.
MAX_CREATED_AHEAD = 86400.0
FUTURE_TOL = 600.0


class RestoreError(ValueError):
    """Sicherung abgelehnt (Text für die Oberfläche). Es wurde nichts geschrieben – außer nach apply(): Dort sagt state,
    was gilt („unchanged“, „restored“ = zurückgespielt, „partial“), und before nennt die Sicherung von davor."""
    state, before = "unchanged", ""

    def after(self, state: str, before: str) -> "RestoreError":
        self.state, self.before = state, before
        return self


class BackupError(RuntimeError):
    """Sicherung ließ sich nicht erstellen."""


# ---------------------------------------------------------------------------
# Filter für JSON-Inhalte (zweite Linie hinter der Spalten-Allowlist)
# ---------------------------------------------------------------------------

# Jedes Feld, das der Verlauf schreibt (history._NUMERIC_TOP, _GROUPS, „sources“, „z“), muss hier stehen –
# sonst verliert die Sicherung es still (test_backup.HistoryFieldsTest prüft das). 1.6: „pi_state“ (Zahl)
# und „z“ (Zähler je Zustand in samples_5m, Schlüssel wie timeline.CODES).
_SAMPLE_TOP = frozenset({"t", "offset", "rms", "freq", "skew", "root_delay", "root_dispersion", "stratum",
                         "served", "clients", "temp", "pi_state", "hold", "sources", "gps", "ptp", "z",
                         "r"})
# GPS: nur Fix und C/N0 der vier stärksten Satelliten. Zahl der Satelliten, HDOP und mittlere Signalstärke springen
# mit jedem Auf- und Untergang – über Tage grenzt diese Spur die Region ein (wie in egress._satellite_summary).
_SAMPLE_GPS = frozenset({"mode", "cn4"})
# Genau die Form, die der Verlauf schreibt: ohne den langsamen Weg über json.loads kürzen (260 000 Punkte).
_GPS_FULL_RE = re.compile(r'"gps":\{"used":[^,{}"]*,"seen":[^,{}"]*,"hdop":[^,{}"]*,"snr":[^,{}"]*,'
                          r'("mode":[^,{}"]*,"cn4":[^,{}"]*)\}')
_SAMPLE_PTP = frozenset({"offset_ns", "delay_ns", "freq_ppb", "rms_ns"})
# 1.13: „n“ = ohne Messung. 1.14: Zähler je Quelle in samples_5m für das Quellen-Zeugnis (history.SOURCE_COUNTS).
_SAMPLE_SOURCE = frozenset({"o", "s", "k", "j", "n", "c", "m", "a", "p", "f", "u"})
_SAMPLE_Z = frozenset({"g", "w", "c", "h"})
# 1.15: Kennzahlen für den Wochen-/Monatsbericht in samples_5m (history.REPORT_KEYS) – nur Zahlen.
_SAMPLE_R = frozenset({"n", "x", "g", "f", "c"} | {f"b{i}" for i in range(20)})
_SAMPLE_GROUPS = {"gps": _SAMPLE_GPS, "ptp": _SAMPLE_PTP, "z": _SAMPLE_Z, "r": _SAMPLE_R}


def _finite(value: Any) -> bool:
    """Endlich? Auch 1e999 (Python liest es als unendlich) und Ganzzahlen, die in keine Gleitkommazahl passen,
    sind es nicht."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _scalar(value: Any) -> bool:
    return value is None or isinstance(value, (bool, str)) or (isinstance(value, (int, float)) and _finite(value))


_TEXT_MAX = 64          # Textwerte in Messpunkten: kurze Kennungen („*“, „+“, „#“)
_NAME_MAX = 255        # Quellnamen: Hostname, IP-Adresse, Referenzuhr


def _text_ok(value: Any, limit: int = _TEXT_MAX) -> bool:
    """Text in einem Messpunkt: kurz und ohne Koordinaten (sonst kämen Positionen über Textfelder durch)."""
    return not isinstance(value, str) or (len(value) <= limit and scrub_text(value) == value)


def _clean_text(value: Any, limit: int = _TEXT_MAX) -> Any:
    return scrub_text(value)[:limit] if isinstance(value, str) else value


def _sample_ok(data: Any) -> bool:
    """Hat der Messpunkt nur Felder der Allowlist und nur Texte ohne Koordinaten (dann bleibt der Text,
    wie er ist)?"""
    if not isinstance(data, dict) or not set(data) <= _SAMPLE_TOP:
        return False
    for key, value in data.items():
        if key == "sources":
            if not isinstance(value, dict) or not all(
                    _text_ok(name, _NAME_MAX) and isinstance(v, dict) and set(v) <= _SAMPLE_SOURCE
                    and all(_scalar(x) and _text_ok(x) for x in v.values())
                    for name, v in value.items()):
                return False
        elif key in _SAMPLE_GROUPS:
            if not isinstance(value, dict) or not set(value) <= _SAMPLE_GROUPS[key] or not all(
                    _scalar(x) and _text_ok(x) for x in value.values()):
                return False
        elif not _scalar(value) or not _text_ok(value):
            return False
    return True


def sample_json(text: Any) -> str | None:
    """Messpunkt (samples/samples_5m) auf die Felder der Allowlist kürzen, Koordinaten aus Texten und
    Quellnamen entfernen. None = ungültig."""
    if not isinstance(text, str):
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if _sample_ok(data):
        return text
    if not isinstance(data, dict):
        return None
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key not in _SAMPLE_TOP:
            continue
        if key == "sources" and isinstance(value, dict):
            out[key] = {_clean_text(str(name), _NAME_MAX): {k: _clean_text(v) for k, v in entry.items()
                                                            if k in _SAMPLE_SOURCE and _scalar(v)}
                        for name, entry in value.items() if isinstance(entry, dict)}
        elif key in _SAMPLE_GROUPS and isinstance(value, dict):
            allowed = _SAMPLE_GROUPS[key]
            out[key] = {k: _clean_text(v) for k, v in value.items() if k in allowed and _scalar(v)}
        elif key != "sources" and key not in _SAMPLE_GROUPS and _scalar(value):
            out[key] = _clean_text(value)
    return json.dumps(out, separators=(",", ":"))


_DROP_TOKENS = (egress.POSITION_TOKENS | egress.ANGLE_TOKENS | egress.SKY_TOKENS
                | egress.SECRET_TOKENS | {"token", "apikey", "hash", "cookie", "authorization"})
_DROP_KEYS = egress.POSITION_KEYS | egress.ANGLE_KEYS | egress.SECRET_KEYS


def _drop_key(key: Any) -> bool:
    text = str(key)
    return (re.sub(r"[\s_\-.]", "", text).lower() in _DROP_KEYS) or bool(egress.key_tokens(text) & _DROP_TOKENS)


def _fine(value: Any) -> bool:
    """Zahl mit mehr als drei Nachkommastellen (Koordinaten aus dem GPS haben fünf bis sieben; Messwerte,
    die hier in Listen stehen – etwa die Abfrageabstände der Clients –, sind auf drei gerundet)."""
    return abs(value * 1000.0 - round(value * 1000.0)) > 1e-6 * max(1.0, abs(value))


def _coord_list(value: Any) -> bool:
    """Liste wie [48.137154, 11.576124] oder [Breite, Länge, Höhe]: zwei bis drei Zahlen, die ersten beiden
    im Bereich von Breite (1–90) und Länge (1–180), nicht ganzzahlig, mindestens eine fein aufgelöst.
    Kleine Werte (Abweichungen, Frequenzen in Sekunden) und Zeitstempel fallen nie darunter."""
    if not isinstance(value, (list, tuple)) or not 2 <= len(value) <= 3:
        return False
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and _finite(v) for v in value):
        return False
    lat, lon = value[0], value[1]
    return (1.0 <= abs(lat) <= 90.0 and 1.0 <= abs(lon) <= 180.0 and lat != int(lat) and lon != int(lon)
            and (_fine(lat) or _fine(lon)))


def scrub(value: Any) -> Any:
    """Schlüssel mit Position, Winkeln, Satellitenlisten und Geheimnissen entfernen; Koordinatenpaare
    in Texten ersetzen, Koordinatenlisten ([Breite, Länge(, Höhe)]) unter jedem Schlüssel verwerfen.
    Unendliche Zahlen werden None (JSON kennt sie nicht)."""
    if _coord_list(value):
        return None
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if not _drop_key(k) and not _coord_list(v)}
    if isinstance(value, (list, tuple)):
        return [scrub(v) for v in value if not _coord_list(v)]
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, (int, float)) and not _finite(value):
        return None
    return value


# Koordinaten in anderer Schreibweise als dem Dezimalpaar: Grad/Minuten/Sekunden (auch mit der Halbkugel
# davor), NMEA, „48.137154° N“. Die Muster stammen aus egress; das letzte erfasst jede Angabe mit Grad und
# Minuten (48°08', 11° 34' 34.0") – in Ereignistexten ist das immer ein Ort.
_TEXT_COORD_RES = (egress._COORD_NMEA_RE, egress._COORD_HEMI_RE, egress._COORD_DMS_RE, egress._COORD_DEG_RE,
                   re.compile(r"\d{1,3}\s*°\s*\d{1,2}(?:[.,]\d+)?\s*['′](?:\s*\d{1,2}(?:[.,]\d+)?\s*(?:\"|″|''))?"),
                   # Zwei lange Kommazahlen, nur durch Zeichen wie _ - @ & : oder „und“ getrennt
                   re.compile(r"(?<![\d.])[-+]?\d{1,3}\.\d{4,}(?:\s*[_@&:~+-]{1,3}\s*|\s+(?:und|and|x)\s+)[-+]?\d{1,3}\.\d{4,}"),
                   re.compile(r"(?<![\d.])\d{1,3}\.\d{5,}\.\d{1,3}\.\d{5,}(?![\d.])"),
                   # lat=48.1…, /lon/11.5…, breite: 48,1…
                   re.compile(r"(?i)(?<![a-zäöü])(?:lat|lon|lng|long|latitude|longitude|breite|länge|laenge|(?:breiten|längen|laengen)grad)"
                              r"[\"']?\s*[=:/ ]\s*[\"']?[-+]?\d{1,3}[.,]\d{3,}"),
                   # N48-08-13.75 E11-34-34.0, auch mit _ : oder Leerzeichen und mit der Halbkugel dahinter
                   re.compile(r"(?i)(?<![a-z])[NS][ _]?\d{1,2}(?:[-_: ]\d{1,2}){2}(?:\.\d+)?[^\w]{0,4}_?[EWO][ _]?\d{1,3}(?:[-_: ]\d{1,2}){2}(?:\.\d+)?"),
                   re.compile(r"(?i)\d{1,2}(?:[-_: ]\d{1,2}){2}(?:\.\d+)?[ _]?[NS][^\w]{0,4}_?\d{1,3}(?:[-_: ]\d{1,2}){2}(?:\.\d+)?[ _]?[EWO](?![a-z])"))


def scrub_text(text: Any) -> Any:
    if not isinstance(text, str):
        return text
    spans = egress.coord_pair_spans(text)
    for start, end in reversed(spans):
        text = text[:start] + "[Position entfernt]" + text[end:]
    if any(c.isdigit() for c in text):
        for pattern in _TEXT_COORD_RES:
            text = pattern.sub("[Position entfernt]", text)
    return text


# --- Funktionswerte (Adresse, Thema, Benutzername): strenger als Freitext, denn dort lässt sich nichts ersetzen ---
_IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\.?\d)")
_DECIMAL_RE = re.compile(r"(?<!\d)\d{1,3}(?:\.\d{3,}|,\d{4,})")
_PLACE_PARAM_RE = re.compile(r"(?i)(?<![a-z0-9])(?:lat|lon|lng|latitude|longitude|(?:breiten|längen|laengen)grad)[\"']?\s*[=:/]\s*"
                             r"[\"']?[-+]?\d")


def _drop_ipv4(match: re.Match) -> str:
    return " " if all(int(part) < 256 for part in match.group(0).split(".")) else match.group(0)


def looks_like_place(value: Any) -> bool:
    """Steckt in einem Funktionswert eine Koordinate? Zwei Kommazahlen im Bereich ±90/±180 genügen, egal was dazwischen
    steht, ebenso ein Parameter oder Pfadteil „lat“/„lon“ mit Zahl – auch mit %-Zeichen verschlüsselt."""
    if isinstance(value, str):
        for _ in range(3):
            if scrub_text(value) != value or _PLACE_PARAM_RE.search(value):
                return True
            numbers = [float(n.replace(",", ".")) for n in _DECIMAL_RE.findall(_IPV4_RE.sub(_drop_ipv4, value))]
            numbers = [n for n in numbers if n <= 180]
            if len(numbers) > 1 and min(numbers) <= 90 and max(numbers) >= 1:
                return True
            plain = urllib.parse.unquote(value)
            if plain == value:
                break
            value = plain
        return False
    if isinstance(value, dict):
        return any(str(key).lower() in egress.POSITION_KEYS or looks_like_place(item) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        words = [item for item in value if isinstance(item, str)]
        return _coord_list(list(value)) or any(map(looks_like_place, value)) or looks_like_place(" ".join(words))
    return False


def _scrub_label(text: Any, limit: int) -> Any:
    """Selbst eingegebener Text (Name, Notiz, Titel) ohne Koordinaten. Der Ersatz kann länger sein als das
    Original; gekürzt auf limit bleibt der Text beim Wiederherstellen gültig."""
    clean = scrub_text(text)
    return text if clean == text else clean[:limit]


def scrub_json(text: Any) -> Any:
    """JSON-Text durch scrub(); kein JSON → None (Spalte wird leer)."""
    if text is None:
        return None
    if not isinstance(text, str):
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    clean = scrub(data)
    return text if clean == data else json.dumps(clean, separators=(",", ":"), ensure_ascii=False)


def _url_cut(url: Any) -> int:
    try:
        import notify
        return int(bool(notify.url_hidden(str(url or ""))))
    except Exception:
        return 1


def _url_origin(url: Any) -> str:
    """Adresse ohne Pfad/Abfrage, wenn dort Zugangsdaten stehen können (wie notify.display_url)."""
    text = str(url or "")
    if not _url_cut(text):
        return text
    try:
        parts = urllib.parse.urlsplit(text)
        host = parts.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        port = f":{parts.port}" if parts.port else ""
        origin = f"{parts.scheme}://{host}{port}" if parts.scheme and host else ""
        return "" if looks_like_place(origin) else origin
    except ValueError:
        return ""


# ---------------------------------------------------------------------------
# Allowlist: Tabellen und Spalten von daten.sqlite
# ---------------------------------------------------------------------------
#
# Je Spalte: (Name im Abzug, Typ, Ausdruck über der Quelltabelle). Der Ausdruck darf die
# Funktionen ntpg_sample/ntpg_scrub/ntpg_text/ntpg_url/ntpg_url_cut benutzen. Neue Spalten
# kommen erst hinein, wenn sie hier stehen (DUMP_SCHEMA erhöhen, Migration ergänzen).

# Schnellweg (30 Tage Verlauf ≈ 260 000 Messpunkte, auf dem Pi in wenigen Sekunden): Die Form eines
# Messpunkts – der Text ohne Zahlen und true/false/null – wiederholt sich fast immer. Das Urteil von
# _sample_ok() gilt für alle Texte derselben Form und wird gemerkt. Ohne Backslash im Text sind JSON-Strings
# genau "[^"]*"; der Ausdruck nimmt jeden String als Ganzes (Gruppe 1, bleibt stehen) und entfernt nur
# Zahlen und Literale außerhalb davon. Schlüssel, Quellnamen und Textwerte stehen also unverändert in der
# Form – gleiche Form heißt gleiche Schlüssel, gleiche Texte und nur skalare Werte an denselben Stellen,
# darum gleiches Urteil (Zahlen und Literale prüft _sample_ok() nur auf „skalar“). Ausnahme sind Zahlen, die
# unendlich groß sein können: Texte mit so langen Zahlen oder Exponenten gehen immer den genauen Weg.
_VALUE_RE = re.compile(r'("[^"]*")|-?\d[\d.eE+-]*|true|false|null')
_HUGE_EXP_RE, _HUGE_INT_RE = re.compile(r"[eE][+-]?\d{3}"), re.compile(r"\d{200}")  # einzeln schneller als mit |
_SHAPES: dict[str, bool] = {}
_SHAPES_MAX = 2048


def sample_fast(text: Any) -> str | None:
    """Wie sample_json(); erwartet gültiges JSON (SQL prüft vorher json_valid)."""
    if not isinstance(text, str) or "\\" in text:
        return sample_json(text)
    text = _GPS_FULL_RE.sub(r'"gps":{\1}', text)
    if _HUGE_EXP_RE.search(text) or _HUGE_INT_RE.search(text):
        return sample_json(text)
    shape = _VALUE_RE.sub(r"\1", text)
    verdict = _SHAPES.get(shape)
    if verdict is None:
        try:
            verdict = _sample_ok(json.loads(text))
        except ValueError:
            verdict = False
        if len(_SHAPES) >= _SHAPES_MAX:
            _SHAPES.clear()
        _SHAPES[shape] = verdict
    return text if verdict else sample_json(text)


# Höchstlängen der selbst eingegebenen Texte (wie clientinfo, clients3 und notify sie prüfen).
NAME_MAX, NOTE_MAX, GROUP_MAX, CHANNEL_MAX = 64, 500, 40, 64
# Einstellungen mit freiem Text und ihre Höchstlänge. Adressen, Pfade und Optionen bleiben unverändert.
FREE_TEXT_SETTINGS = {"web_title": 120}

SAMPLE_SQL = "CASE WHEN json_valid(r.json) THEN ntpg_sample(r.json) END"

ALLOWLIST: dict[str, dict[str, Any]] = {
    "samples": {"part": "history", "columns": [
        ("t", "INTEGER", "t"), ("json", "TEXT", SAMPLE_SQL)]},
    "samples_5m": {"part": "history", "columns": [
        ("b", "INTEGER", "b"), ("t", "INTEGER", "t"), ("json", "TEXT", SAMPLE_SQL)]},
    # Tageswerte für den Jahreskalender: nur Datum und Zahlen (Reihenfolge wie daystats.COLUMNS).
    # Der Anteil Freilauf heißt im Abzug freerun_pct: „holdover“ kommt dort nie vor (Tabellen holdover_*, F4).
    "history_days": {"part": "history", "order": "day", "columns": [
        ("day", "TEXT", "day"), ("synced_pct", "REAL", "synced_pct"), ("freerun_pct", "REAL", "holdover_pct"),
        ("coverage_pct", "REAL", "coverage_pct"), ("max_offset_s", "REAL", "max_offset_s")]},
    "events": {"part": "events", "order": "id", "columns": [
        ("t", "REAL", "t"), ("kind", "TEXT", "kind"), ("level", "TEXT", "level"),
        ("title", "TEXT", "ntpg_text(title)"), ("data", "TEXT", "ntpg_scrub(data)"),
        ("source", "TEXT", "source")]},
    "clientmon_clients": {"part": "clients", "columns": [
        ("ip", "TEXT", "ip"), ("data", "TEXT", "ntpg_scrub(data)"), ("updated", "REAL", "updated")]},
    "clientmon_samples": {"part": "clients", "order": "rowid", "columns": [
        ("ip", "TEXT", "ip"), ("t", "REAL", "t"), ("offset", "REAL", "offset"), ("poll", "INTEGER", "poll"),
        ("version", "INTEGER", "version"), ("interval", "REAL", "interval")]},
    "clientmon_meta": {"part": "names", "columns": [
        ("ip", "TEXT", "ip"), ("name", "TEXT", f"ntpg_text(name, {NAME_MAX})"),
        ("note", "TEXT", f"ntpg_text(note, {NOTE_MAX})"), ("updated", "REAL", "updated")]},
    "client_groups": {"part": "groups", "columns": [
        ("id", "INTEGER", "id"), ("name", "TEXT", f"ntpg_text(name, {GROUP_MAX})"), ("network", "TEXT", "network"),
        ("updated", "REAL", "updated")]},
    "client_rules": {"part": "rules", "columns": [
        ("ip", "TEXT", "ip"), ("silent_h", "REAL", "silent_h"), ("offset_ms", "REAL", "offset_ms"),
        ("offset_min", "INTEGER", "offset_min"), ("mute", "INTEGER", "mute"), ("expect", "TEXT", "expect"),
        ("state", "TEXT", "ntpg_scrub(state)"), ("updated", "REAL", "updated")]},
    # Geräte (1.20). Namen und Adressen der nur geprüften Geräte (own_devices) kommen nicht in die Sicherung.
    "client_devices": {"part": "names", "order": "rowid", "columns": [
        ("id", "TEXT", "id"), ("name", "TEXT", f"ntpg_text(name, {NAME_MAX})"), ("note", "TEXT", f"ntpg_text(note, {NOTE_MAX})"),
        ("silent_h", "REAL", "silent_h"), ("offset_ms", "REAL", "offset_ms"), ("offset_min", "INTEGER", "offset_min"),
        ("mute", "INTEGER", "mute"), ("expect", "TEXT", "expect"), ("state", "TEXT", "ntpg_scrub(state)"),
        ("auto", "INTEGER", "auto"), ("created", "REAL", "created"), ("updated", "REAL", "updated")]},
    "client_addresses": {"part": "names", "order": "rowid", "columns": [
        ("ip", "TEXT", "ip"), ("device", "TEXT", "device"), ("mac", "TEXT", "mac"), ("how", "TEXT", "how"),
        ("since", "REAL", "since"), ("seen", "REAL", "seen"), ("until", "REAL", "until")]},
    "client_hourly": {"part": "clients", "columns": [
        ("ip", "TEXT", "ip"), ("hour", "INTEGER", "hour"), ("n", "INTEGER", "n"), ("med", "REAL", "med"),
        ("p95", "REAL", "p95"), ("lo", "REAL", "lo"), ("hi", "REAL", "hi")]},
    "client_inventory": {"part": "clients", "columns": [
        ("key", "TEXT", "key"), ("first_seen", "REAL", "first_seen")]},
    "notify_channels": {"part": "channels", "columns": [
        ("id", "TEXT", "id"), ("name", "TEXT", f"ntpg_text(name, {CHANNEL_MAX})"), ("type", "TEXT", "type"),
        ("enabled", "INTEGER", "enabled"),
        ("url", "TEXT", "ntpg_url(url)"), ("url_cut", "INTEGER", "ntpg_url_cut(url)"),
        # ntfy: Wer das Thema kennt, liest und sendet mit (öffentliche Server) – es zählt als Geheimnis.
        # Apprise: Der Schlüssel öffnet die gespeicherte Konfiguration samt Zugangsdaten (/get/<key>).
        ("topic", "TEXT", "CASE WHEN type IN ('ntfy', 'apprise') THEN '' ELSE topic END"),
        ("topic_cut", "INTEGER", "CASE WHEN type IN ('ntfy', 'apprise') AND coalesce(topic, '') <> '' "
                                 "THEN 1 ELSE 0 END"),
        ("secret_set", "INTEGER", "CASE WHEN coalesce(secret, '') <> '' THEN 1 ELSE 0 END"),
        ("min_level", "TEXT", "min_level"), ("kinds", "TEXT", "kinds"), ("debounce_min", "INTEGER", "debounce_min"),
        ("rate_per_hour", "INTEGER", "rate_per_hour"), ("resolved", "INTEGER", "resolved"),
        ("created", "REAL", "created"), ("updated", "REAL", "updated")]},
}

# Migrationen eines älteren Abzugs auf DUMP_SCHEMA: {Zielversion: fn(conn)} – wie store.migrate nur
# anhängen, nie ändern. Version 1 ist die erste, Version 2 brachte die Tageswerte (history_days),
# Version 3 die Geräte. Namen und Regeln je IP aus älteren Abzügen übernimmt clientdev.adopt beim Einspielen.
DUMP_MIGRATIONS: dict[int, Callable[[sqlite3.Connection], None]] = {
    2: lambda conn: conn.execute('CREATE TABLE "history_days" ("day" TEXT, "synced_pct" REAL, "freerun_pct" REAL, '
                                 '"coverage_pct" REAL, "max_offset_s" REAL)'),
    3: lambda conn: (
        conn.execute('CREATE TABLE "client_devices" ("id" TEXT, "name" TEXT, "note" TEXT, "silent_h" REAL, "offset_ms" REAL, '
                     '"offset_min" INTEGER, "mute" INTEGER, "expect" TEXT, "state" TEXT, "auto" INTEGER, "created" REAL, '
                     '"updated" REAL)'),
        conn.execute('CREATE TABLE "client_addresses" ("ip" TEXT, "device" TEXT, "mac" TEXT, "how" TEXT, "since" REAL, '
                     '"seen" REAL, "until" REAL)')),
}


def allowlist_schema() -> dict[str, list[tuple[str, str]]]:
    """{Tabelle: [(Spalte, Typ), …]} – so muss daten.sqlite aussehen (Test und Prüfung)."""
    return {table: [(name, kind) for name, kind, _expr in spec["columns"]] for table, spec in ALLOWLIST.items()}


def create_sql(table: str) -> str:
    """Genau dieser Text steht für jede Tabelle in sqlite_master von daten.sqlite (Prüfung beim Einspielen:
    kein WITHOUT ROWID, keine COLLATE-, DEFAULT-, CHECK- oder GENERATED-Zusätze)."""
    cols = ", ".join(f'"{name}" {kind}' for name, kind, _expr in ALLOWLIST[table]["columns"])
    return f'CREATE TABLE "{table}" ({cols})'


def _register(conn: sqlite3.Connection) -> None:
    conn.create_function("ntpg_sample", 1, sample_fast, deterministic=True)
    conn.create_function("ntpg_scrub", 1, scrub_json, deterministic=True)
    conn.create_function("ntpg_text", 1, scrub_text, deterministic=True)
    conn.create_function("ntpg_text", 2, _scrub_label, deterministic=True)
    conn.create_function("ntpg_url", 1, _url_origin, deterministic=True)
    conn.create_function("ntpg_url_cut", 1, _url_cut, deterministic=True)
    conn.create_function("ntpg_ip", 1, _clean_ip, deterministic=True)
    conn.create_function("ntpg_word", 1, _word, deterministic=True)
    conn.create_function("ntpg_invkey", 1, _inventory_key, deterministic=True)


_WORD_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_MAC_KEY_RE = re.compile(r"^mac:[0-9a-f]{2}(?::[0-9a-f]{2}){5}$")


def _word(value: Any) -> int:
    """Art/Herkunft eines Ereignisses: festes Muster (kleine Buchstaben, Ziffern, _ und -)."""
    return int(isinstance(value, str) and bool(_WORD_RE.match(value)))


def _clean_ip(value: Any) -> str | None:
    import clientinfo
    return clientinfo.clean_ip(value) if isinstance(value, str) else None


def _inventory_key(value: Any) -> str | None:
    """Schlüssel des Geräte-Inventars: „mac:aa:bb:…“ oder „ip:<IPv4>“ (clients3.inventory_key)."""
    if not isinstance(value, str):
        return None
    if _MAC_KEY_RE.match(value):
        return value
    if value.startswith("ip:"):
        addr = _clean_ip(value[3:])
        if addr is not None and ":" not in addr:
            return "ip:" + addr
    return None


def _uri(path: str, mode: str) -> str:
    return "file:" + urllib.parse.quote(os.path.abspath(path)) + f"?mode={mode}"


def _ensure_live_tables() -> None:
    """Tabellen der Allowlist in der laufenden Datenbank anlegen (Migrationen der Module)."""
    import clientdev
    import events
    import history
    import notify
    store.migrate("history", history._SCHEMA)
    daystats._ensure()
    events._ensure()
    clientdev.ensure(again=True)
    notify._ensure()


# ---------------------------------------------------------------------------
# Sicherung erstellen
# ---------------------------------------------------------------------------

_FLUSHERS: list[Callable[[], Any]] = []
_CREATE_LOCK = threading.Lock()


def add_flusher(callback: Callable[[], Any]) -> None:
    """Vor jeder Sicherung aufrufen (z. B. Verlauf aus dem Speicher schreiben). Fehler werden ignoriert."""
    if callback not in _FLUSHERS:
        _FLUSHERS.append(callback)


def _flush() -> None:
    for callback in list(_FLUSHERS):
        try:
            callback()
        except Exception:
            pass


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _attach_source(conn: sqlite3.Connection, source: str) -> None:
    """Quelldatenbank nur lesend als „src“ anhängen. Auf einem nur lesbaren Datenträger kann SQLite die Hilfsdateien
    einer WAL-Datenbank nicht anlegen; dort ändert auch niemand die Datei, also liest sie „immutable“ ohne sie."""
    try:
        conn.execute("ATTACH DATABASE ? AS src", (_uri(source, "ro"),))   # liest den Kopf, scheitert also schon hier
    except sqlite3.OperationalError:
        if os.access(source, os.W_OK):
            raise
        conn.execute("ATTACH DATABASE ? AS src", (_uri(source, "ro") + "&immutable=1",))


def write_dump(dest: str, source: str | None = None) -> dict[str, int]:
    """Neue Datei dest mit den Tabellen der Allowlist aus der Datenbank source. Gibt Zeilen je Tabelle."""
    source = source or store.path()
    if os.path.exists(dest):
        os.unlink(dest)
    conn = sqlite3.connect(_uri(dest, "rwc"), uri=True, isolation_level=None)
    counts: dict[str, int] = {}
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA secure_delete=ON")
        _register(conn)
        for table in ALLOWLIST:
            conn.execute(create_sql(table))
        if os.path.exists(source):
            _attach_source(conn, source)
            present = {row[0] for row in conn.execute("SELECT name FROM src.sqlite_master WHERE type='table'")}
            present_cols = {t: {row[1] for row in conn.execute(f'PRAGMA src.table_info("{t}")')}
                            for t in ALLOWLIST if t in present}
            conn.execute("BEGIN")  # ein Lesestand für alle Tabellen
            try:
                for table, spec in ALLOWLIST.items():
                    if table not in present:
                        counts[table] = 0
                        continue
                    names = ", ".join(f'"{name}"' for name, _kind, _expr in spec["columns"])
                    exprs = ", ".join(expr if _source_cols(expr) <= present_cols[table] else "NULL"
                                      for _name, _kind, expr in spec["columns"])
                    order = spec.get("order", "rowid")
                    cur = conn.execute(f'INSERT INTO main."{table}" ({names}) SELECT {exprs} '
                                       f'FROM src."{table}" AS r ORDER BY r.{order}')
                    counts[table] = cur.rowcount
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("DETACH DATABASE src")
        else:
            counts = {table: 0 for table in ALLOWLIST}
        # Eine neue Datei mit nur INSERTs hat keine freien Seiten; falls doch (SQLite-Interna), dicht packen.
        if conn.execute("PRAGMA freelist_count").fetchone()[0]:
            conn.execute("VACUUM")
    finally:
        conn.close()
    with contextlib.suppress(OSError):
        os.chmod(dest, 0o600)
    return counts


_IDENT_RE = re.compile(r"\b([a-z_][a-z0-9_]*)\b")
_SQL_WORDS = {"ntpg_sample", "ntpg_scrub", "ntpg_text", "ntpg_url", "ntpg_url_cut", "case", "when", "then",
              "else", "end", "coalesce", "null", "json_valid", "r", "in"}  # „type“ ist eine echte Spalte


def _source_cols(expr: str) -> set[str]:
    """Spalten der Quelltabelle, die ein Ausdruck liest (ältere Datenbanken kennen manche nicht)."""
    text = re.sub(r"'[^']*'", "", expr)
    return {m for m in _IDENT_RE.findall(text) if m not in _SQL_WORDS}


def _scrub_profiles(value: Any) -> Any:
    """Uhr-Profile ohne Koordinaten in Titel, Beschriftung und Kurznamen. Die Klammern des Ersatztexts sind
    in label/labellist nicht erlaubt – solche Parameter fallen weg, sonst verwirft die Prüfung alle Profile.
    Unbrauchbares bleibt stehen (das weist die Prüfung ab)."""
    if isinstance(value, str):  # die Einstellung nimmt auch JSON-Text an
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return value
    if not isinstance(value, dict):
        return value
    out = {}
    for name, profile in value.items():
        if isinstance(profile, dict):
            profile = dict(profile)
            if "title" in profile:
                profile["title"] = _scrub_label(profile["title"], clockprofiles.TITLE_MAX)
            if isinstance(profile.get("params"), dict):
                profile["params"] = {
                    key: raw for key, raw in profile["params"].items()
                    if clockprofiles.PARAMS.get(key, ("",))[0] not in ("label", "labellist")
                    or scrub_text(raw) == raw}
        out[name] = profile
    return out


def _scrub_settings(values: dict) -> dict:
    out = {key: _scrub_label(value, FREE_TEXT_SETTINGS[key]) if key in FREE_TEXT_SETTINGS else value
           for key, value in values.items()}
    if "clock_profiles" in out:
        out["clock_profiles"] = _scrub_profiles(out["clock_profiles"])
    return out


def settings_part(moving: bool = False) -> dict:
    """moving: für eine Umzugsdatei. Funktionswerte mit einem Ort fehlen dann ganz (umzug.py nennt sie)."""
    exported = settings.export_values(secrets=True)
    values = dict(exported.get("values") or {})
    omitted = sorted(k for k in values if k in SECRET_SETTINGS)
    for key in omitted:
        values.pop(key, None)
    values = _scrub_settings(values)
    if moving:
        values = {key: value for key, value in values.items() if not looks_like_place(value)}
    return {"schema": exported.get("schema", settings.SCHEMA_VERSION), "values": values, "omitted": omitted}


def autocal_part() -> dict:
    import autocal
    with autocal._LOCK:
        state = autocal.load()
    return scrub(state)


# Ausdünnen des Rohverlaufs in der Sicherung, wenn sie sonst größer würde als das, was die Wiederherstellung
# annimmt (kleines Messintervall, langer Verlauf): je Fenster dieser Breite bleibt der erste Messpunkt. Die
# 5-Minuten-Verdichtung (samples_5m) bleibt vollständig, der älteste Punkt auch – die Diagramme über Tage und
# Wochen sehen danach gleich aus, nur die feinste Auflösung wird gröber.
THIN_STEPS = (10, 30, 60, 300)


def _thin_samples(path: str, step: int) -> int:
    """Rohverlauf in der Sicherungsdatenbank auf einen Punkt je step Sekunden kürzen. Gibt die Restzeilen."""
    conn = sqlite3.connect(_uri(path, "rw"), uri=True, isolation_level=None)
    try:
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute("DELETE FROM samples WHERE t NOT IN (SELECT min(t) FROM samples GROUP BY t / ?)",
                     (int(step),))
        conn.execute("VACUUM")
        return int(conn.execute("SELECT count(*) FROM samples").fetchone()[0])
    finally:
        conn.close()


def _write_archive(tmp: str, manifest: dict, files: dict[str, str], created: float) -> None:
    with open(tmp, "wb") as raw:
        os.chmod(tmp, 0o600)
        with tarfile.open(fileobj=raw, mode="w:gz", format=tarfile.PAX_FORMAT,
                          compresslevel=COMPRESS_LEVEL) as tar:
            data = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            _add(tar, MANIFEST, io.BytesIO(data), len(data), created)
            for name, path in files.items():
                with open(path, "rb") as handle:
                    _add(tar, name, handle, os.path.getsize(path), created)


def create(dest: str, version: str = "", moving: bool = False) -> dict:
    """Schreibt eine Sicherung nach dest (.tar.gz). Gibt das Manifest zurück. moving: siehe settings_part.

    Die Sicherung muss sich mit diesem Aufbau wiederherstellen lassen: daten.sqlite höchstens
    PART_LIMITS[DB_PART], die Datei höchstens MAX_UPLOAD. Wird sie größer (kleines Messintervall), wird der
    Rohverlauf in der Sicherung stufenweise ausgedünnt (THIN_STEPS); das Manifest nennt die Stufe
    („history_thinned_s“)."""
    with _CREATE_LOCK:
        _flush()
        with contextlib.suppress(Exception):
            # Die gemeinsame Verbindung hält -wal/-shm offen: Nur dann lässt sich eine WAL-Datenbank
            # nebenher schreibgeschützt (mode=ro) lesen.
            if os.path.exists(store.path()):
                store.connect()
        folder = os.path.dirname(os.path.abspath(dest))
        os.makedirs(folder, mode=0o700, exist_ok=True)
        work = tempfile.mkdtemp(prefix=".sicherung-", dir=folder)
        try:
            os.chmod(work, 0o700)
            created = time.time()
            files = {DB_PART: os.path.join(work, DB_PART), SETTINGS_PART: os.path.join(work, SETTINGS_PART),
                     AUTOCAL_PART: os.path.join(work, AUTOCAL_PART)}
            counts = write_dump(files[DB_PART])
            for name, content in ((SETTINGS_PART, settings_part(moving)), (AUTOCAL_PART, autocal_part())):
                with open(files[name], "w", encoding="utf-8") as handle:
                    json.dump(content, handle, indent=2, ensure_ascii=False, sort_keys=True)
                    handle.write("\n")
            steps = list(THIN_STEPS)
            thinned = None
            while os.path.getsize(files[DB_PART]) > PART_LIMITS[DB_PART] and steps and counts.get("samples"):
                thinned = steps.pop(0)
                counts["samples"] = _thin_samples(files[DB_PART], thinned)
            tmp = dest + ".tmp"
            while True:
                manifest = {
                    "format": FORMAT, "format_version": FORMAT_VERSION, "ntp_gui_version": str(version or ""),
                    "created": round(created, 3),
                    "schema": {"dump": DUMP_SCHEMA, "settings": settings.SCHEMA_VERSION},
                    "parts": [{"name": name, "size": os.path.getsize(path), "sha256": _sha256(path)}
                              for name, path in files.items()],
                    "rows": counts,
                    "excluded": ["GPS-Position", "Satellitenwinkel", "API-Schlüssel", "Passwort",
                                 "Kanal-Tokens", "NTS-Schlüssel, -Zertifikate und eigene Zertifizierungsstelle"],
                }
                if thinned:
                    manifest["history_thinned_s"] = thinned
                _write_archive(tmp, manifest, files, created)
                if os.path.getsize(tmp) <= MAX_UPLOAD or not steps or not counts.get("samples"):
                    break
                thinned = steps.pop(0)
                counts["samples"] = _thin_samples(files[DB_PART], thinned)
            if thinned:
                print(f"[web] Sicherung: Rohverlauf auf einen Messpunkt je {thinned} s ausgedünnt, damit sie sich "
                      "wiederherstellen lässt (5-Minuten-Verlauf vollständig).", flush=True)
            os.replace(tmp, dest)
            return manifest
        finally:
            shutil.rmtree(work, ignore_errors=True)
            with contextlib.suppress(OSError):
                os.unlink(dest + ".tmp")


def _add(tar: tarfile.TarFile, name: str, handle, size: int, mtime: float) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mtime, info.mode = size, int(mtime), 0o600
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    tar.addfile(info, handle)


def file_name(created: float | None = None) -> str:
    """Dateiname für den Download – ohne Hostnamen der Instanz."""
    return time.strftime("ntp-gui-sicherung-%Y%m%d-%H%M.tar.gz", time.localtime(created or time.time()))


# ---------------------------------------------------------------------------
# Gespeicherte Sicherungen im Datenverzeichnis (vor Wiederherstellung, nachts)
# ---------------------------------------------------------------------------

def backup_dir() -> str:
    return os.path.join(settings.DATA_DIR, BACKUP_DIR)


_SAVE_LOCK = threading.Lock()


def _local_order(name: str) -> tuple[int, str, str]:
    """Rotationsreihenfolge eines Archivs: laufende Nummer (0 ohne oder über _ORDER_MAX), dann Zeit im Namen."""
    match = _LOCAL_RE.match(name)
    order = int(match.group("order") or 0) if match else 0
    return (order if order <= _ORDER_MAX else 0), match.group("stamp") if match else "", name


def _mtime(name: str) -> float:
    try:
        return os.lstat(os.path.join(backup_dir(), name)).st_mtime
    except OSError:
        return 0.0


def _local_names(prefix: str) -> list[str]:
    """Archive mit diesem Präfix, älteste zuerst – nach laufender Nummer, nicht nach der Uhrzeit im Namen.
    Ein Name ohne Nummer steht hinter allen nummerierten, die vor ihm geändert wurden (Downgrade und zurück).
    Liegt seine Änderungszeit in der Zukunft (Uhr stand vor), taugt sie nicht zur Einordnung: Er gilt dann
    als ältestes Archiv, statt jede neue Sicherung zu überholen und nie rotiert zu werden."""
    try:
        names = [n for n in os.listdir(backup_dir()) if (m := _LOCAL_RE.match(n)) and m.group("prefix") == prefix]
    except OSError:
        return []
    keys = {n: _local_order(n) for n in names}
    now = time.time()
    numbered = [(_mtime(n), keys[n][0]) for n in names if keys[n][0]]
    for name in names:
        order, stamp, _ = keys[name]
        if not order:
            mtime = _mtime(name)
            order = 0 if mtime > now else max((o for t, o in numbered if t <= mtime), default=0)
            keys[name] = (order, 1, stamp, name)
        else:
            keys[name] = (order, 0, stamp, name)
    return sorted(names, key=keys.__getitem__)


def _next_serial(prefix: str) -> int:
    return min(max((_local_order(n)[0] for n in _local_names(prefix)), default=0) + 1, _ORDER_MAX)


def _rotate(prefix: str, keep: int, current: str | None = None) -> None:
    """Ältere über keep hinaus weg; current (gerade angelegt) bleibt immer, auch nach einem Rücksprung der Uhr."""
    names = [n for n in _local_names(prefix) if n != current]
    keep_others = max(keep - (1 if current else 0), 0)
    for name in names[:-keep_others] if keep_others > 0 else names:
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(backup_dir(), name))


def _publish(tmp: str, folder: str, base: str, serial: int) -> str:
    """tmp unter <base>-n<Nummer>.tar.gz ablegen, ohne eine vorhandene Datei zu überschreiben: harter Link
    (schlägt bei einem vorhandenen Namen fehl); wo das Dateisystem keine Links kennt, den Namen mit O_EXCL
    belegen und dann ersetzen. Ist die Nummer vergeben, die nächste."""
    for _ in range(1000):
        name = f"{base}-n{serial}.tar.gz"
        dest = os.path.join(folder, name)
        try:
            os.link(tmp, dest)
            return name
        except FileExistsError:
            pass
        except OSError:
            try:
                os.close(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            except FileExistsError:
                pass
            else:
                try:
                    os.replace(tmp, dest)
                except OSError:
                    with contextlib.suppress(OSError):
                        os.unlink(dest)
                    raise
                return name
        if serial >= _ORDER_MAX:
            break
        serial += 1
    raise OSError(errno.EEXIST, "Name schon vergeben")


def save_local(prefix: str, keep: int, version: str = "", now: float | None = None) -> str:
    """Sicherung nach DATA_DIR/sicherungen/<prefix><Zeit>-n<Nummer>.tar.gz; ältere (nach laufender Nummer)
    über keep hinaus weg, die gerade angelegte bleibt. Nachts nur das Datum als Zeit (nightly_due)."""
    now = time.time() if now is None else now
    stamp = time.strftime("%Y%m%d" if prefix == NIGHTLY_PREFIX else "%Y%m%d-%H%M%S", time.localtime(now))
    folder = backup_dir()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    with _SAVE_LOCK:
        fd, tmp = tempfile.mkstemp(prefix=".sicherung-neu-", suffix=".tar.gz", dir=folder)
        os.close(fd)
        try:
            create(tmp, version)
            name = _publish(tmp, folder, f"{prefix}{stamp}", _next_serial(prefix))
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        _rotate(prefix, keep, current=name)
    return name


def stored() -> list[dict]:
    """Gespeicherte Sicherungen, neueste zuerst. „update“ (1.13) ist ein Ordner vor-update-<alt>-<Zeit> mit den
    rohen Dateien – nur im Datenverzeichnis, nicht zum Herunterladen (enthält Geheimnisse und Position)."""
    out = []
    try:
        names = os.listdir(backup_dir())
    except OSError:
        return []
    for name in names:
        if not _STORED_RE.match(name):
            continue
        path = os.path.join(backup_dir(), name)
        try:
            info = os.lstat(path)
        except OSError:
            continue
        match = _UPDATE_RE.match(name)
        if match:
            if not os.path.isdir(path) or os.path.islink(path):
                continue
            out.append({"name": name, "size": _folder_size(path), "t": info.st_mtime, "kind": "update",
                        "from_version": match.group("version"), "download": False})
            continue
        if not info.st_size:
            continue   # Platzhalter beim Ablegen ohne harte Links, noch nicht gefüllt
        out.append({"name": name, "size": info.st_size, "t": info.st_mtime,
                    "kind": "nightly" if name.startswith(NIGHTLY_PREFIX) else "auto", "download": True})
    return sorted(out, key=lambda item: item["t"], reverse=True)


def stored_path(name: str) -> str | None:
    """Pfad einer gespeicherten Sicherung – nur Namen nach festem Muster, nie ein Pfad aus der Anfrage.
    Ordner vor einem Update gibt es hier nie: Sie enthalten die rohen Dateien samt Geheimnissen."""
    if not isinstance(name, str) or not _STORED_RE.match(name) or _UPDATE_RE.match(name):
        return None
    path = os.path.join(backup_dir(), name)
    return path if os.path.isfile(path) and not os.path.islink(path) and os.path.getsize(path) else None


def _folder_size(path: str) -> int:
    total = 0
    with contextlib.suppress(OSError):
        for entry in os.scandir(path):
            with contextlib.suppress(OSError):
                if entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
    return total


# ---------------------------------------------------------------------------
# Sicherung vor einem Update (1.13): rohe Kopie, günstig, vor jeder Migration
# ---------------------------------------------------------------------------
# Beim Start mit einer anderen Version als beim letzten Lauf (versionwatch.py) – noch bevor Einstellungen
# und Datenbank migriert werden. Kein gefilterter Abzug wie create(), sondern eine Kopie: settings.json
# unverändert und ntp-gui.db über die Backup-API von SQLite (konsistent, samt WAL). Das ist schnell und
# genau der Stand, den die alte Version zurück braucht. Weil die Kopie Geheimnisse (Passwort-Hash,
# API-Schlüssel-Hashes, Kanal-Tokens) und die gespeicherte GPS-Position enthalten kann, bleibt sie im
# Datenverzeichnis (0700/0600) und lässt sich nicht herunterladen; zurückspielen beschreibt die README.
#
# Reihenfolge: Jeder Ordner bekommt eine laufende Nummer (Datei UPDATE_ORDER, höchste vorhandene + 1).
# Danach – nicht nach der Uhrzeit im Namen – rotiert _rotate_update: Beim Start eines Zeitservers kann die
# Systemuhr falsch gehen (Pi ohne RTC, falsche RTC), und eine Sicherung mit falschem Datum soll weder die
# gerade angelegte noch eine echte ältere verdrängen. Die gerade angelegte wird nie gelöscht.

UPDATE_SETTINGS = "settings.json"
UPDATE_ORDER = "reihenfolge.txt"
UPDATE_TMP_PREFIX = ".vor-update-"
_ORDER_MAX = 10 ** 9


def update_label(version: Any) -> str:
    text = str(version or "")
    return text if _VERSION_RE.fullmatch(text) else "unbekannt"


def _copy_regular(source: str, dest: str) -> bool:
    """Reguläre Datei kopieren, ohne einem Link zu folgen. False, wenn es sie nicht gibt."""
    try:
        fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return False
    with os.fdopen(fd, "rb") as src:
        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
            raise OSError(errno.EINVAL, "keine reguläre Datei")
        out = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(out, "wb") as dst:
            shutil.copyfileobj(src, dst, CHUNK)
    return True


def regular_file(path: str) -> bool:
    """True für eine reguläre Datei, False, wenn es nichts gibt; wirft bei einem Link oder etwas anderem
    (wie O_NOFOLLOW in _copy_regular: einem Link wird nicht gefolgt)."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(mode):
        raise OSError(errno.ELOOP, "Link statt Datei")
    if not stat.S_ISREG(mode):
        raise OSError(errno.EINVAL, "keine reguläre Datei")
    return True


def _copy_db(source: str, dest: str) -> bool:
    """Datenbank über die Backup-API kopieren (liest nur). False, wenn es keine gibt; wirft bei einem Link."""
    if not regular_file(source):
        return False
    try:
        src = sqlite3.connect(f"file:{urllib.parse.quote(source)}?mode=ro", uri=True, timeout=10.0)
        src.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlite3.Error:
        # Einziger bekannter Fall: WAL-Datenbank mit -wal, aber ohne -shm (nach einem harten Abbruch). Die lässt
        # sich nicht nur lesend öffnen; sqlite muss -shm anlegen. Das Datenverzeichnis gehört dem Webdienst
        # (ohne root), und die Migration direkt danach öffnet die Datei ohnehin beschreibbar. Sonst: Fehler.
        if not (regular_file(source + "-wal") and not os.path.lexists(source + "-shm")):
            raise
        src = sqlite3.connect(f"file:{urllib.parse.quote(source)}", uri=True, timeout=10.0)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    os.chmod(dest, 0o600)
    return True


def update_order(name: str) -> int:
    """Laufende Nummer eines Ordners vor einem Update; 0 ohne (gilt dann als älter als jede nummerierte)."""
    path = os.path.join(backup_dir(), name, UPDATE_ORDER)
    try:
        if os.path.islink(path):
            return 0
        with open(path, encoding="ascii") as handle:
            text = handle.read(16).strip()
    except (OSError, ValueError):
        return 0
    return int(text) if text.isdigit() and 0 < int(text) <= _ORDER_MAX else 0


def _update_names() -> list[str]:
    """Ordner vor einem Update, älteste zuerst (laufende Nummer, dann Zeit im Namen)."""
    try:
        names = [n for n in os.listdir(backup_dir()) if _UPDATE_RE.match(n)]
    except OSError:
        return []
    names.sort(key=lambda n: (update_order(n), _UPDATE_RE.match(n).group("stamp"), n))
    return names


def _rotate_update(keep: int, current: str | None = None) -> None:
    names = [n for n in _update_names() if n != current]
    keep_others = max(keep - (1 if current else 0), 0)
    for name in names[:-keep_others] if keep_others > 0 else names:
        path = os.path.join(backup_dir(), name)
        with contextlib.suppress(OSError):
            if os.path.islink(path) or not os.path.isdir(path):
                os.unlink(path)
            else:
                shutil.rmtree(path)


def _cleanup_update_tmp() -> None:
    with contextlib.suppress(OSError):
        for name in os.listdir(backup_dir()):
            if name.startswith(UPDATE_TMP_PREFIX):
                shutil.rmtree(os.path.join(backup_dir(), name), ignore_errors=True)


def save_update(old_version: Any, now: float | None = None, keep: int = KEEP_UPDATE) -> str:
    """Ordner sicherungen/vor-update-<alt>-<Zeit>/ mit settings.json, ntp-gui.db und der laufenden Nummer;
    ältere (nach laufender Nummer, nicht nach Uhrzeit) über keep hinaus weg. Gibt den Namen zurück, wirft bei Fehlern (der Aufrufer protokolliert und zeigt einen Hinweis)."""
    now = time.time() if now is None else now
    folder = backup_dir()
    if os.path.lexists(folder) and not os.path.isdir(folder):
        raise NotADirectoryError(errno.ENOTDIR, "kein Ordner")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    _cleanup_update_tmp()
    db = store.path()
    need = 0
    for path in (settings.SETTINGS_FILE, db, db + "-wal"):
        with contextlib.suppress(OSError):
            need += os.path.getsize(path)
    if shutil.disk_usage(folder).free < need + DISK_RESERVE:
        raise OSError(errno.ENOSPC, "zu wenig Platz")
    label = update_label(old_version)
    for step in range(60):
        name = f"{UPDATE_PREFIX}{label}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(now + step))}"
        if not os.path.lexists(os.path.join(folder, name)):
            break
    else:
        raise OSError(errno.EEXIST, "Name schon vergeben")
    order = min(max((update_order(n) for n in _update_names()), default=0) + 1, _ORDER_MAX)
    work = tempfile.mkdtemp(prefix=UPDATE_TMP_PREFIX, dir=folder)
    try:
        os.chmod(work, 0o700)
        _copy_regular(settings.SETTINGS_FILE, os.path.join(work, UPDATE_SETTINGS))
        _copy_db(db, os.path.join(work, store.DB_NAME))
        with open(os.path.join(work, UPDATE_ORDER), "w", encoding="ascii") as handle:
            handle.write(f"{order}\n")
        os.chmod(os.path.join(work, UPDATE_ORDER), 0o600)
        os.rename(work, os.path.join(folder, name))
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    _rotate_update(keep, current=name)   # die gerade angelegte bleibt immer
    return name


def nightly_due(enabled: bool, now: float | None = None) -> bool:
    if not enabled:
        return False
    now = time.time() if now is None else now
    local = time.localtime(now)
    if local.tm_hour != NIGHTLY_HOUR:
        return False
    day = time.strftime("%Y%m%d", local)
    return not any(_LOCAL_RE.match(n).group("stamp")[:8] == day and stored_path(n)
                   for n in _local_names(NIGHTLY_PREFIX))


# Ausgang des letzten nächtlichen Versuchs seit dem Start (für /metrics): Wanduhr und ob er gelang.
NIGHTLY_RESULT: dict[str, Any] = {"t": None, "ok": None}
# 1.13: Ereignis backup/warn bei Fehlschlag, backup/info „behoben“ beim nächsten Erfolg. Fehlertext ohne Pfad.
NIGHTLY_FAILED_STATE: dict[str, Any] = {"loaded": False, "failed": False, "error": None, "t": None}
NIGHTLY_STALE_SECONDS = 48 * 3600       # Hinweis, wenn die jüngste nächtliche Sicherung älter ist
NIGHTLY_WARN_AGAIN = 20 * 3600          # mehrere Versuche in derselben Nacht ergeben ein Ereignis
# Seit wann (time.monotonic) der Schalter in diesem Prozess eingeschaltet gesehen wird – Schonfrist für den
# Hinweis „älter als 48 h“: Nach dem Einschalten (oder Wiedereinschalten) kommt die erste Sicherung erst
# in der nächsten Nacht. Monoton, damit ein Stellen der Wanduhr die Frist nicht verkürzt.
_ENABLED_SINCE: dict[str, float | None] = {"mono": None}


def note_enabled(enabled: bool, mono: float | None = None) -> None:
    """Schalterstand merken (aus nightly_runner und insights); beim Einschalten beginnt die Schonfrist."""
    if not enabled:
        _ENABLED_SINCE["mono"] = None
    elif _ENABLED_SINCE["mono"] is None:
        _ENABLED_SINCE["mono"] = time.monotonic() if mono is None else mono

_ERRNO_TEXT = {
    errno.ENOSPC: "Datenträger voll", errno.EDQUOT: "Speicherkontingent erschöpft",
    errno.EROFS: "Datenträger schreibgeschützt", errno.EACCES: "keine Schreibrechte",
    errno.EPERM: "keine Schreibrechte", errno.EIO: "Ein-/Ausgabefehler des Datenträgers",
    errno.ENOENT: "Ordner fehlt", errno.ENOTDIR: "Ordner für Sicherungen ist keiner",
}


def failure_text(exc: BaseException) -> str:
    """Fehlertext für Ereignis, Hinweis und Benachrichtigung: Ursache ohne Dateinamen und ohne Pfade."""
    if isinstance(exc, OSError) and exc.errno in _ERRNO_TEXT:
        return _ERRNO_TEXT[exc.errno]
    if isinstance(exc, sqlite3.Error):
        # Der Datenbank-Abzug scheitert zuerst, wenn der Datenträger voll ist (SQLITE_FULL, „disk is full“).
        code = getattr(exc, "sqlite_errorcode", None)
        message = str(exc).lower()
        if code == getattr(sqlite3, "SQLITE_FULL", 13) or "disk is full" in message:
            return _ERRNO_TEXT[errno.ENOSPC]
        if "readonly" in message or "read-only" in message:
            return _ERRNO_TEXT[errno.EROFS]
        if "disk i/o error" in message:
            return _ERRNO_TEXT[errno.EIO]
    if isinstance(exc, OSError):
        raw = exc.strerror or type(exc).__name__
    else:
        raw = f"{type(exc).__name__}: {exc}"
    for base in sorted({settings.DATA_DIR, backup_dir(), os.path.realpath(settings.DATA_DIR)}, key=len,
                       reverse=True):
        if base:   # auch Pfade mit Leerzeichen im Datenverzeichnis
            raw = re.sub(re.escape(base) + r"[^\s'\":,;]*", "…", raw)
    raw = re.sub(r"(?<![\w.])/[^\s'\":,;]+", "…", raw)   # übrige absolute Pfade
    return textsafe.clean(raw, 160) or type(exc).__name__


def _nightly_state(now: float) -> dict[str, Any]:
    """Zustand „letzter nächtlicher Versuch fehlgeschlagen“ – nach einem Neustart aus dem Ereignisprotokoll."""
    state = NIGHTLY_FAILED_STATE
    if not state["loaded"]:
        state["loaded"] = True
        try:
            rows = events.query(since=now - 30 * 86400, kinds=["backup"], limit=20)
        except Exception:
            rows = []
        for event in rows:
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if data.get("subject") != "nightly":
                continue
            if event.get("level") in ("warn", "crit"):
                state.update(failed=True, error=data.get("error"), t=event.get("t"))
            break
    return state


def nightly_attempt(version: str = "", now: float | None = None) -> bool:
    """Eine nächtliche Sicherung anlegen und den Ausgang merken. True bei Erfolg; wirft nie."""
    wall = time.time()
    state = _nightly_state(wall)
    try:
        save_local(NIGHTLY_PREFIX, KEEP_NIGHTLY, version, now=now)
    except Exception as exc:  # nie sterben
        NIGHTLY_RESULT.update(t=wall, ok=False)
        text = failure_text(exc)
        print(f"[backup] Nächtliche Sicherung fehlgeschlagen: {text}", flush=True)
        again = not state["failed"] or state["error"] != text or wall - (state["t"] or 0) >= NIGHTLY_WARN_AGAIN
        state.update(failed=True, error=text)
        if again:
            state["t"] = wall
            # remind: neue Ursache oder erneuter Fehlschlag geht trotz offenem Problem an die Kanäle.
            events.emit("backup", "warn", f"Nächtliche Sicherung fehlgeschlagen: {text}",
                        {"subject": "nightly", "error": text, "remind": True})
        return False
    NIGHTLY_RESULT.update(t=wall, ok=True)
    if state["failed"]:
        state.update(failed=False, error=None, t=wall)
        events.emit("backup", "info", "Nächtliche Sicherung wieder erfolgreich – behoben",
                    {"subject": "nightly"})
    return True


# --- Sicherung abholen lassen (1.16, Schlüsselrecht „backup“) ---------------------------------------------
# Ein NAS, restic oder ein systemd-Timer holt die Sicherung per API-Schlüssel ab. Je Schlüssel höchstens eine
# Abholung je PICKUP_INTERVAL Sekunden: Jede neue Sicherung kostet Rechenzeit und Schreibzugriffe auf die
# SD-Karte, und ein entwendeter Schlüssel soll das Gerät nicht in einer Schleife beschäftigen können.
PICKUP_INTERVAL = 60
PICKUP_MAX_KEYS = 256   # Merker je Schlüssel-Kennung (es gibt höchstens apikeys.MAX_KEYS Schlüssel)


class PickupGate:
    """Drossel je Schlüssel-Kennung. take() reserviert eine Abholung (0.0) oder nennt die Wartezeit in Sekunden;
    refund() gibt die Reservierung zurück, wenn die Abholung gar nicht zustande kam (404, belegt, Fehler).
    Die Uhr ist einstellbar (Tests); der erste Aufruf je Kennung ist immer frei – unabhängig vom Stand der Uhr."""

    def __init__(self, interval: float = PICKUP_INTERVAL, clock: Callable[[], float] = time.monotonic) -> None:
        self.interval = float(interval)
        self.clock = clock
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def take(self, key_id: str) -> float:
        key = str(key_id or "")[:64]
        with self._lock:
            now = self.clock()
            last = self._last.get(key)
            if last is not None and now - last < self.interval:
                return max(0.001, self.interval - (now - last))
            if len(self._last) >= PICKUP_MAX_KEYS and key not in self._last:
                oldest = min(self._last, key=self._last.get)
                del self._last[oldest]
            self._last[key] = now
            return 0.0

    def refund(self, key_id: str) -> None:
        with self._lock:
            self._last.pop(str(key_id or "")[:64], None)


def pickup_event(key_id: str, stored: bool) -> None:
    """Ereignis „Sicherung per API-Schlüssel abgeholt (Kennung …)“ (Stufe info). Nur die öffentliche Kennung des
    Schlüssels – ohne Präfix „ntpg_“ wie in apikeys._event, sonst hält der Datenschutzfilter (egress) sie für einen
    Schlüssel und entfernt sie im Diagnosepaket –, nie das Geheimnis und nicht der frei gewählte Name – der kann einen Ort nennen und hat im
    Ereignisprotokoll (und damit im Diagnosepaket) nichts verloren. Geht nicht an die Benachrichtigungskanäle und
    beendet kein offenes Problem der nächtlichen Sicherung. Wirft nie."""
    ident = str(key_id or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8}", ident):
        ident = "?"
    what = "Gespeicherte Sicherung" if stored else "Sicherung"
    try:
        events.emit("backup", "info", f"{what} per API-Schlüssel abgeholt (Kennung {ident})",
                    {"subject": "pickup", "key": ident, "stored": bool(stored), "notify": False, "resolves": False},
                    source="api")
    except Exception:
        pass


def insights(enabled: bool, now: float | None = None, mono: float | None = None) -> list[dict]:
    """Hinweise für die Übersicht (nur mit eingeschaltetem Schalter): letzter Versuch fehlgeschlagen oder
    die jüngste nächtliche Sicherung älter als 48 h. Ohne Pfad und ohne Dateinamen."""
    mono = time.monotonic() if mono is None else mono
    note_enabled(enabled, mono)
    if not enabled:
        return []
    now = time.time() if now is None else now
    state = _nightly_state(now)
    if state["failed"]:
        return [{"level": "warn", "key": "backup_nightly_failed", "action": "settings",
                 "title": "Nächtliche Sicherung fehlgeschlagen",
                 "text": f"Der letzte Versuch ist gescheitert ({state['error'] or 'Ursache unbekannt'}). Prüf "
                         "freien Platz und Schreibrechte im Datenverzeichnis. ntp-gui versucht es "
                         "nächste Nacht erneut. Von Hand sicherst du unter "
                         "Einstellungen → Sichern."}]
    nightly = [item for item in stored() if item.get("kind") == "nightly"]
    newest = nightly[0]["t"] if nightly else None
    since = _ENABLED_SINCE["mono"]
    if newest is None or now - newest > NIGHTLY_STALE_SECONDS:
        # Gerade (wieder) eingeschaltet oder neu gestartet: Die nächste Sicherung kommt in der nächsten Nacht –
        # erst warnen, wenn der Schalter seit 48 h eingeschaltet ist.
        if since is None or mono - since < NIGHTLY_STALE_SECONDS:
            return []
    if newest is None:
        age_text = "Es gibt noch keine nächtliche Sicherung"
    elif now - newest > NIGHTLY_STALE_SECONDS:
        age_text = f"Die letzte nächtliche Sicherung ist {int((now - newest) // 3600)} Stunden alt"
    else:
        return []
    return [{"level": "warn", "key": "backup_nightly_stale", "action": "settings",
             "title": "Letzte nächtliche Sicherung älter als 48 h",
             "text": f"{age_text}. Sie läuft gegen 3 Uhr (Ortszeit des Servers). War der Server da aus, "
                     "fällt sie aus. Sonst nennt das Container-Log bei „[backup]“ "
                     "den Grund."}]


def nightly_metrics(enabled: bool, now: float | None = None) -> dict:
    """Für /metrics: Schalter, Zahl der gespeicherten nächtlichen Sicherungen, Alter der jüngsten (s, None ohne
    Sicherung) und ob der letzte Versuch seit dem Start fehlschlug. Kein Dateiname, kein Pfad."""
    now = time.time() if now is None else now
    nightly = [item for item in stored() if item.get("kind") == "nightly"]
    age = max(0.0, now - nightly[0]["t"]) if nightly else None
    return {"enabled": bool(enabled), "stored": len(nightly), "age": age,
            "failed": NIGHTLY_RESULT.get("ok") is False}


def _cleanup_move() -> None:
    """Abgelaufenen Umzug verwerfen, auch wenn niemand mehr die Seite aufruft: Er hält Geheimnisse im Speicher."""
    try:
        import umzug
        umzug.cleanup()
    except Exception as exc:  # noqa: BLE001 – die nächtliche Sicherung hängt nicht daran
        print(f"[backup] Umzug nicht aufgeräumt: {type(exc).__name__}", flush=True)


def nightly_runner(cfg: Callable[[], dict], version: str = "", stop: threading.Event | None = None,
                   interval: float = 600.0) -> None:
    """Thread: einmal je Nacht (gegen NIGHTLY_HOUR) sichern, wenn backup_nightly an ist."""
    stop = stop or threading.Event()
    while not stop.wait(interval):
        try:
            cleanup_staging()
            cleanup_downloads()
            _cleanup_move()
            enabled = bool(cfg().get("backup_nightly"))
            note_enabled(enabled)
            if nightly_due(enabled):
                nightly_attempt(version)
        except Exception as exc:  # nie sterben
            print(f"[backup] Nächtliche Sicherung fehlgeschlagen: {type(exc).__name__}: {exc}", flush=True)


# ---------------------------------------------------------------------------
# Wiederherstellen: hochladen und prüfen
# ---------------------------------------------------------------------------

_PENDING: dict[str, dict] = {}
_ACTIVE: set[str] = set()   # Ordner, die gerade geprüft oder übernommen werden – nie aufräumen
_PENDING_LOCK = threading.RLock()
_APPLY_LOCK = threading.Lock()
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def staging_root() -> str:
    return os.path.join(settings.DATA_DIR, STAGING_DIR)


def cleanup_staging(now: float | None = None, keep: str | None = None) -> None:
    """Abgelaufene oder verwaiste Uploads löschen (auch nach einem Neustart)."""
    now = time.monotonic() if now is None else now
    with _PENDING_LOCK:
        for token, entry in list(_PENDING.items()):
            if token != keep and entry["expires"] <= now:
                _PENDING.pop(token, None)
                shutil.rmtree(entry["dir"], ignore_errors=True)
        known = {os.path.basename(e["dir"]) for e in _PENDING.values()} | _ACTIVE
        try:
            names = os.listdir(staging_root())
        except OSError:
            return
        for name in names:
            if name not in known:
                shutil.rmtree(os.path.join(staging_root(), name), ignore_errors=True)


DOWNLOAD_TMP_PREFIX = "ntp-gui-herunterladen-"
DOWNLOAD_DIR = ".herunterladen"         # unter DATA_DIR: Sicherung für GET /api/backup, danach gelöscht


def download_path() -> str:
    """Pfad für eine Sicherung, die gleich heruntergeladen wird (eigener Ordner, eindeutiger Name)."""
    folder = os.path.join(settings.DATA_DIR, DOWNLOAD_DIR)
    name = f"sicherung-{secrets.token_hex(8)}.tar.gz"
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        with open(os.path.join(folder, name), "xb"):
            pass
    except OSError as exc:
        if exc.errno != errno.EROFS:
            raise
        # Datenträger nur lesbar: Gerade dann wird die Sicherung gebraucht. Eigener Ordner (0700) im Temp-Verzeichnis.
        folder = tempfile.mkdtemp(prefix=DOWNLOAD_TMP_PREFIX)
    return os.path.join(folder, name)


def drop_download(path: str) -> None:
    """Datei von download_path() löschen, samt ihrem Ordner im Temp-Verzeichnis."""
    with contextlib.suppress(OSError):
        os.unlink(path)
    folder = os.path.dirname(path)
    if os.path.basename(folder).startswith(DOWNLOAD_TMP_PREFIX):
        shutil.rmtree(folder, ignore_errors=True)


def cleanup_downloads(max_age: float = 3600.0) -> None:
    """Reste abgebrochener Downloads (Wanduhr-Alter; nur Dateien dieses Ordners)."""
    folder = os.path.join(settings.DATA_DIR, DOWNLOAD_DIR)
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    now = time.time()
    for entry in entries:
        with contextlib.suppress(OSError):
            if now - entry.stat(follow_symlinks=False).st_mtime > max_age:
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path, ignore_errors=True)
                else:
                    os.unlink(entry.path)


def discard(token: str | None = None) -> None:
    with _PENDING_LOCK:
        tokens = [token] if token else list(_PENDING)
        for item in tokens:
            entry = _PENDING.pop(item, None)
            if entry:
                shutil.rmtree(entry["dir"], ignore_errors=True)


class _Limited(io.RawIOBase):
    """Liest höchstens limit Bytes aus dem entpackten Strom – danach Fehler (Gzip-Bombe)."""

    def __init__(self, inner, limit: int) -> None:
        self.inner, self.left = inner, limit

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        want = len(buffer)
        data = self.inner.read(min(want, self.left + 1))
        if len(data) > self.left:
            raise RestoreError("Die Datei ist entpackt zu groß („Gzip-Bombe“) "
                               "und keine Sicherung von ntp-gui.")
        self.left -= len(data)
        buffer[:len(data)] = data
        return len(data)


_META_TYPES = {tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK,
               tarfile.SOLARIS_XHDTYPE}


class _SafeTarInfo(tarfile.TarInfo):
    """Lehnt übergroße PAX-/Langname-Köpfe ab, bevor tarfile sie in den Speicher liest."""

    def _proc_member(self, tar):  # noqa: D401 – überschreibt tarfile-Interna (seit Python 2 stabil)
        if self.type in _META_TYPES:
            if self.size > MAX_META_HEADER:
                raise RestoreError("Die Sicherung enthält einen übergroßen Kopfeintrag – abgelehnt.")
            # tarfile liest verkettete Köpfe rekursiv – viele kleine liefen in einen RecursionError.
            count = getattr(tar, "_ntpg_meta", 0) + 1
            tar._ntpg_meta = count
            if count > MAX_META_HEADERS:
                raise RestoreError("Die Sicherung enthält zu viele Kopfeinträge – abgelehnt.")
        return super()._proc_member(tar)


def _show(name: str) -> str:
    text = "".join(c if c.isprintable() else "?" for c in str(name))
    return text if len(text) <= 60 else text[:57] + "…"


def _check_member(member: tarfile.TarInfo, workdir: str, seen: dict, limits: dict | None = None) -> None:
    name = member.name
    path = PurePosixPath(name)
    if name.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", name) or "\\" in name or ".." in path.parts \
            or "\x00" in name:
        raise RestoreError(f"Abgelehnt: Die Sicherung enthält einen unzulässigen Pfad („{_show(name)}“). "
                           "Erlaubt sind nur die vier bekannten Dateien ohne Ordner.")
    if member.issym() or member.islnk():
        raise RestoreError(f"Die Sicherung enthält einen Link („{_show(name)}“) – abgelehnt.")
    if member.ischr() or member.isblk() or member.isfifo():
        raise RestoreError(f"Die Sicherung enthält eine Gerätedatei („{_show(name)}“) – abgelehnt.")
    if not member.isreg():
        raise RestoreError(f"Die Sicherung enthält etwas anderes als eine Datei („{_show(name)}“) – abgelehnt.")
    if name not in PARTS:
        raise RestoreError(f"Unbekannte Datei „{_show(name)}“ in der Sicherung – abgelehnt. Erwartet: "
                           + ", ".join(PARTS) + ".")
    if name in seen:
        raise RestoreError(f"„{name}“ steht doppelt in der Sicherung – abgelehnt.")
    limits = PART_LIMITS if limits is None else limits
    if member.size > limits[name]:
        raise RestoreError(f"„{name}“ ist zu groß ({member.size // (1024 * 1024)} MiB, erlaubt "
                           f"{limits[name] // (1024 * 1024)} MiB) – abgelehnt.")
    try:
        tarfile.data_filter(member, workdir)  # zweite Meinung: Pfade, Links, Gerätedateien, Rechte
    except tarfile.FilterError as exc:
        raise RestoreError(f"Die Sicherung enthält einen unzulässigen Eintrag („{_show(name)}“: "
                           f"{type(exc).__name__}) – abgelehnt.") from None


def _manifest_sizes(data: bytes) -> tuple[dict[str, int], str | None]:
    """Vorab aus manifest.json: {Teil: angekündigte Größe} und ggf. der Grund zur Ablehnung. Prüft nur,
    was ohne die übrigen Teile geht (Format, Versionen, Pflichtteile); Prüfsummen später in check_manifest."""
    try:
        manifest = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeError, RecursionError):
        return {}, "manifest.json in der Sicherung ist kein gültiges JSON – abgelehnt."
    try:
        check_manifest_head(manifest)
    except RestoreError as exc:
        return {}, str(exc)
    sizes = {}
    for item in manifest["parts"]:
        size = item.get("size")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            return {}, f"manifest.json nennt keine gültige Größe für „{item['name']}“ – abgelehnt."
        sizes[item["name"]] = size
    return sizes, None


def _size_text(size: int, up: bool = True) -> str:
    """Größe für Meldungen: unter 1 MiB in KiB, sonst in MiB; Bedarf aufgerundet, freier Platz abgerundet."""
    unit, name = (1024, "KiB") if size < MIB else (MIB, "MiB")
    return f"{-(-size // unit) if up else size // unit} {name}"


def _check_space(member: tarfile.TarInfo, workdir: str, declared: int, compressed: int,
                 max_unpacked: int | None = None, reserve: int = DISK_RESERVE) -> None:
    """Vor dem Schreiben: Summe der Tar-Köpfe gegen Gesamtgrenze, Packverhältnis und freien Platz (mit
    reserve, die danach frei bleiben muss)."""
    max_unpacked = MAX_UNPACKED if max_unpacked is None else max_unpacked
    if declared > max_unpacked:
        raise RestoreError("Abgelehnt: Die Sicherung ist entpackt zu groß („Gzip-Bombe“). Erlaubt sind "
                           f"höchstens {max_unpacked // MIB} MiB.")
    if declared > RATIO_FLOOR and declared > MAX_RATIO * compressed:
        raise RestoreError(f"Abgelehnt: „{member.name}“ wäre entpackt über {MAX_RATIO}-mal so groß wie der Upload "
                           "(„Gzip-Bombe“). Das ist keine Sicherung von ntp-gui.")
    try:
        free = shutil.disk_usage(workdir).free
    except OSError:
        return
    if free < member.size:
        raise RestoreError(f"Zu wenig freier Speicher im Datenverzeichnis: „{member.name}“ braucht "
                           f"{_size_text(member.size)}, frei sind nur {_size_text(free, up=False)}. Schaff erst "
                           "Platz.")
    if free - member.size < reserve:
        raise RestoreError(f"Zu wenig freier Speicher im Datenverzeichnis: „{member.name}“ braucht "
                           f"{_size_text(member.size)}, frei sind {_size_text(free, up=False)}. "
                           f"{reserve // MIB} MiB müssen für den Betrieb frei bleiben. "
                           "Schaff erst Platz.")


def unpack(archive: str, workdir: str, own: bool = False) -> dict[str, str]:
    """Prüft das Archiv und schreibt die Teile nach workdir (feste Namen). Gibt {Teil: SHA-256}.

    Größen werden aus den Tar-Köpfen geprüft, BEVOR ein Byte des Teils geschrieben wird: je Teil
    (PART_LIMITS), insgesamt (MAX_UNPACKED), im Verhältnis zum Upload (MAX_RATIO) und gegen den freien
    Platz (DISK_RESERVE). manifest.json muss vorn stehen; die übrigen Teile müssen genau die dort genannte
    Größe haben. Danach begrenzt _Limited noch den tatsächlich entpackten Strom.

    own=True nur für die eigene automatische Sicherung beim Zurückspielen nach einem Fehler (_rollback):
    daten.sqlite darf dann bis db_limit() groß sein (ohne UPLOAD_DB_CAP), und DISK_RESERVE gilt nicht – der
    Teil muss nur in den freien Platz passen. Sonst bliebe der Nutzer bei knappem Platz im Mischstand."""
    hashes: dict[str, str] = {}
    limits, max_unpacked, reserve = PART_LIMITS, MAX_UNPACKED, DISK_RESERVE
    if own:
        extra = max(0, db_limit() - PART_LIMITS[DB_PART])
        limits = {**PART_LIMITS, DB_PART: PART_LIMITS[DB_PART] + extra}
        max_unpacked, reserve = MAX_UNPACKED + extra, 0
    try:
        compressed = os.path.getsize(archive)
        declared = 0
        sizes: dict[str, int] = {}
        manifest_error: str | None = None
        with open(archive, "rb") as raw:
            gz = gzip.GzipFile(fileobj=raw, mode="rb")
            limited = io.BufferedReader(_Limited(gz, max_unpacked), CHUNK)
            with tarfile.open(fileobj=limited, mode="r|", tarinfo=_SafeTarInfo) as tar:
                for member in tar:
                    _check_member(member, workdir, hashes, limits)
                    declared += member.size
                    _check_space(member, workdir, declared, compressed, max_unpacked, reserve)
                    if member.name != MANIFEST:
                        if MANIFEST not in hashes:
                            raise RestoreError("manifest.json muss als erste Datei in der Sicherung stehen – "
                                               "abgelehnt.")
                        if manifest_error:
                            raise RestoreError(manifest_error)
                        if member.size != sizes.get(member.name):
                            raise RestoreError(f"Größe von „{member.name}“ stimmt nicht mit manifest.json "
                                               "überein – abgelehnt.")
                    source = tar.extractfile(member)
                    if source is None:
                        raise RestoreError(f"„{member.name}“ lässt sich nicht lesen – abgelehnt.")
                    digest, written = hashlib.sha256(), 0
                    head = bytearray() if member.name == MANIFEST else None
                    target = os.path.join(workdir, member.name)
                    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                    with os.fdopen(fd, "wb") as out:
                        for chunk in iter(lambda: source.read(CHUNK), b""):
                            written += len(chunk)
                            if written > limits[member.name]:
                                raise RestoreError(f"„{member.name}“ ist zu groß – abgelehnt.")
                            digest.update(chunk)
                            out.write(chunk)
                            if head is not None:
                                head += chunk
                    if written != member.size:
                        raise RestoreError(f"„{member.name}“ ist unvollständig – die Datei ist beschädigt.")
                    hashes[member.name] = digest.hexdigest()
                    if head is not None:
                        sizes, manifest_error = _manifest_sizes(bytes(head))
    except RestoreError:
        raise
    except (tarfile.TarError, EOFError, OSError, zlib.error, gzip.BadGzipFile, RecursionError, MemoryError,
            ValueError, UnicodeError) as exc:
        raise RestoreError("Das ist keine lesbare Sicherung von ntp-gui (kein gültiges .tar.gz oder "
                           f"beschädigt: {type(exc).__name__}).") from None
    missing = [name for name in PARTS if name not in hashes]
    if missing:
        raise RestoreError("In der Sicherung fehlt " + ", ".join(missing) + " – abgelehnt.")
    return hashes


def _read_json(path: str, what: str) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        raise RestoreError(f"{what} in der Sicherung ist kein gültiges JSON – abgelehnt.") from None


def check_manifest_head(manifest: Any) -> tuple[int, int, int, dict[str, dict]]:
    """Format, Versionen und Liste der Teile – ohne Prüfsummen (geht schon vor dem Entpacken der Teile)."""
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise RestoreError("Die Datei ist keine Sicherung von ntp-gui (manifest.json passt nicht).")
    try:
        fmt = int(manifest.get("format_version"))
        schema = manifest.get("schema") or {}
        dump_schema, settings_schema = int(schema.get("dump")), int(schema.get("settings"))
    except (TypeError, ValueError, AttributeError):
        raise RestoreError("manifest.json ist unvollständig (Versionen fehlen) – abgelehnt.") from None
    if fmt > FORMAT_VERSION or dump_schema > DUMP_SCHEMA or settings_schema > settings.SCHEMA_VERSION:
        origin = manifest_version(manifest.get("ntp_gui_version"))
        raise RestoreError("Die Sicherung stammt aus einer neueren Version von ntp-gui"
                           + (f" ({origin})" if origin and origin != "unbekannt" else "")
                           + " – bitte zuerst ntp-gui aktualisieren, dann wiederherstellen.")
    if fmt < 1 or dump_schema < 1 or settings_schema < 1:
        raise RestoreError("manifest.json nennt ungültige Versionen – abgelehnt.")
    parts = manifest.get("parts")
    if not isinstance(parts, list):
        raise RestoreError("manifest.json nennt die Teile nicht – abgelehnt.")
    listed = {}
    for item in parts:
        if not isinstance(item, dict) or item.get("name") not in PARTS or item.get("name") == MANIFEST:
            raise RestoreError("manifest.json nennt einen unbekannten Teil – abgelehnt.")
        listed[item["name"]] = item
    if set(listed) != set(PARTS) - {MANIFEST}:
        raise RestoreError("manifest.json passt nicht zu den Dateien der Sicherung – abgelehnt.")
    return fmt, dump_schema, settings_schema, listed


def check_manifest(manifest: Any, hashes: dict[str, str], workdir: str) -> dict:
    fmt, dump_schema, settings_schema, listed = check_manifest_head(manifest)
    for name, item in listed.items():
        expected = str(item.get("sha256") or "").lower()
        if not secrets.compare_digest(expected, hashes[name]):
            raise RestoreError(f"Abgelehnt: Die Prüfsumme von „{name}“ stimmt nicht. Die Datei ist beschädigt oder "
                               "verändert.")
        if item.get("size") != os.path.getsize(os.path.join(workdir, name)):
            raise RestoreError(f"Größe von „{name}“ stimmt nicht mit manifest.json überein – abgelehnt.")
    try:
        created = float(manifest.get("created"))
    except (TypeError, ValueError, OverflowError):
        created = float("nan")
    if not math.isfinite(created):
        raise RestoreError("manifest.json nennt keinen gültigen Zeitpunkt – abgelehnt.")
    if created > time.time() + MAX_CREATED_AHEAD:
        raise RestoreError("Abgelehnt: Die Sicherung trägt einen Zeitpunkt in der Zukunft. Stimmt die Uhrzeit "
                           "dieses Geräts?")
    return {"format_version": fmt, "dump": dump_schema, "settings": settings_schema, "created": created,
            "version": manifest_version(manifest.get("ntp_gui_version"))}


def manifest_version(value: Any) -> str:
    """ntp_gui_version aus dem Manifest: leer, eine Versionsnummer wie 1.8.2 – oder „unbekannt“."""
    if value is None or value == "":
        return ""
    text = str(value)
    return text if _VERSION_RE.fullmatch(text) else "unbekannt"


def _open_dump(path: str, readonly: bool = True) -> sqlite3.Connection:
    with open(path, "rb") as handle:
        if handle.read(16) != b"SQLite format 3\x00":
            raise RestoreError("daten.sqlite ist keine SQLite-Datenbank – abgelehnt.")
    try:
        conn = sqlite3.connect(_uri(path, "ro" if readonly else "rw"), uri=True, isolation_level=None)
    except sqlite3.Error:
        raise RestoreError("daten.sqlite lässt sich nicht öffnen – abgelehnt.") from None
    with contextlib.suppress(Exception):
        conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)  # Python ≥ 3.12
    with contextlib.suppress(Exception):
        conn.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    try:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA cell_size_check=ON")
    except sqlite3.Error:
        conn.close()
        raise RestoreError("daten.sqlite lässt sich nicht öffnen – abgelehnt.") from None
    return conn


def check_dump(path: str, dump_schema: int) -> None:
    """Migriert einen älteren Abzug und prüft: Schema genau wie die Allowlist, Datei unbeschädigt.

    Verglichen wird der CREATE-Text in sqlite_master wörtlich mit create_sql() – so fallen WITHOUT ROWID,
    COLLATE, DEFAULT, CHECK und generierte Spalten auf, die PRAGMA table_info nicht oder nur halb zeigt.
    Eine Migration in DUMP_MIGRATIONS muss die Tabellen darum genau so neu anlegen."""
    if dump_schema < DUMP_SCHEMA:
        conn = _open_dump(path, readonly=False)
        try:
            for target in range(dump_schema + 1, DUMP_SCHEMA + 1):
                step = DUMP_MIGRATIONS.get(target)
                if step is not None:
                    step(conn)
        except sqlite3.Error:
            raise RestoreError("Die ältere Sicherung ließ sich nicht umwandeln – abgelehnt.") from None
        finally:
            conn.close()
    conn = _open_dump(path)
    try:
        _check_dump_schema(conn)
    except sqlite3.Error as exc:
        print(f"[backup] daten.sqlite abgelehnt: {type(exc).__name__}: {exc}", flush=True)
        raise RestoreError("daten.sqlite hat ein unerwartetes Schema oder ist beschädigt – abgelehnt.") from None
    finally:
        conn.close()


def _check_dump_schema(conn: sqlite3.Connection) -> None:
    objects = conn.execute("SELECT type, name, sql FROM sqlite_master").fetchall()
    expected = allowlist_schema()
    for kind, name, _sql in objects:
        if kind != "table" or name not in expected:
            raise RestoreError(f"daten.sqlite enthält mehr als erlaubt ({_show(kind)} „{_show(name)}“) – "
                               "abgelehnt.")
    if {name for _kind, name, _sql in objects} != set(expected):
        raise RestoreError("daten.sqlite hat nicht die erwarteten Tabellen – abgelehnt.")
    for table, columns in expected.items():
        # table_xinfo zeigt auch versteckte und generierte Spalten (hidden ≠ 0).
        found = [(row[1], str(row[2]).upper(), row[3], row[4], row[5], row[6])
                 for row in conn.execute(f'PRAGMA table_xinfo("{table}")')]
        if len(found) != len(columns) or found != [(name, kind, 0, None, 0, 0) for name, kind in columns]:
            raise RestoreError(f"Tabelle „{table}“ in daten.sqlite hat andere Spalten als erwartet – "
                               "abgelehnt.")
    for _kind, name, sql in objects:
        if sql != create_sql(name):
            raise RestoreError(f"Tabelle „{name}“ in daten.sqlite ist anders angelegt als erwartet – abgelehnt.")
    try:
        result = conn.execute("PRAGMA quick_check").fetchall()
    except sqlite3.Error:
        result = [("Fehler",)]
    if result != [("ok",)]:
        raise RestoreError("daten.sqlite ist beschädigt (Integritätsprüfung) – abgelehnt.")


def _count(conn: sqlite3.Connection, sql: str, params: Iterable | dict = ()) -> Any:
    try:
        return conn.execute(sql, params if isinstance(params, dict) else tuple(params)).fetchone()[0]
    except sqlite3.Error:
        return None


def _label(key: str) -> str:
    return str(settings.FIELDS.get(key, {}).get("label") or key)


def _nts_ca_note(clean: dict) -> list[str]:
    """Die eigene Zertifizierungsstelle steckt nie in der Sicherung – vorher und nachher sagen, was das heißt."""
    import confgen
    ca = os.path.join(os.environ.get("NTPGUI_RUN_DIR", "/run/ntp-gui"), "ntp-gui-ca.crt")
    if not clean.get("nts_own_ca") or os.path.exists(ca) or os.path.isfile(confgen.CUSTOM_CHRONY):
        return []
    after = {key: entry["value"] for key, entry in settings.effective(saved=clean).items()}
    if not after["nts_server_enable"] or not after["nts_server_name"] or settings.nts_cert_source(after)["source"] != "own":
        return []                    # es entsteht keine: NTS-Server aus, Name fehlt oder andere Dateien gehen vor
    return ["Die Zertifizierungsstelle für NTS steckt nie in der Sicherung und fehlt hier. ntp-gui erzeugt eine neue. "
            "Deine Geräte brauchen dann die neue Datei."]


# Die Stufe des Autopiloten gehört zu diesem Gerät: Eine Sicherung ohne sie (vor 1.21) lässt sie, wie sie ist.
KEPT_SETTINGS = frozenset({"autopilot_mode"})
AUTOPILOT_NOTE = "Der Autopilot steht auf „Vorschlagen“. „Selbst erledigen“ schaltest du bei Bedarf selbst wieder ein."


def cap_autopilot(values: dict) -> list[str]:
    """Import und Wiederherstellung schalten nie „Selbst erledigen“ ein: aus „auto“ wird „suggest“, wenn nicht schon vorher
    „auto“ galt. Ändert values, gibt Hinweise zurück."""
    if str(values.get("autopilot_mode")).strip() != "auto" or settings.values().get("autopilot_mode") == "auto":
        return []
    values["autopilot_mode"] = "suggest"
    return [AUTOPILOT_NOTE]


def _settings_plan(data: Any, own: bool = False) -> dict:
    """Welche Einstellungen übernommen würden, welche übersprungen werden – und ob danach Neustart.
    own: der eigene, eben gesicherte Stand (Rücknahme), dann gilt er unverändert."""
    if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
        raise RestoreError("einstellungen.json enthält keine Einstellungen – abgelehnt.")
    try:
        values, notes = settings.migrate_import({"schema": data.get("schema", 1), "values": data["values"]})
    except settings.ValidationError as exc:
        raise RestoreError(str(exc)) from None
    clean, skipped = {}, []
    for key, raw in _scrub_settings(values).items():
        if key in SECRET_SETTINGS or key not in settings.FIELDS:
            skipped.append({"key": str(key)[:64], "label": _label(str(key)), "why": "unbekannt"})
            continue
        try:
            clean[key] = settings.validate({key: raw})[key]
        except settings.ValidationError as exc:
            skipped.append({"key": key, "label": _label(key), "why": str(exc)[:200]})
    if not own:
        notes = [*notes, *cap_autopilot(clean)]
    omitted = [k for k in (data.get("omitted") or []) if isinstance(k, str) and k in settings.FIELDS]
    current = settings.export_values(secrets=True).get("values") or {}
    for key in KEPT_SETTINGS - set(clean):
        current.pop(key, None)       # bleibt, wie es ist – keine Änderung
    reenter = [{"key": k, "label": _label(k)} for k in sorted(set(omitted) | (SECRET_SETTINGS & set(values)))
               if k not in current]
    kept = [{"key": k, "label": _label(k)} for k in sorted(set(omitted)) if k in current]
    restart = any(settings.FIELDS[k]["restart"] == settings.RESTART_SERVICES and clean.get(k) != current.get(k)
                  for k in set(clean) | {k for k in current if k not in SECRET_SETTINGS})
    return {"values": clean, "skipped": skipped, "reenter": reenter, "kept": kept, "restart": restart,
            "notes": [str(n)[:500] for n in [*notes, *_nts_ca_note(clean)]], "security": _security_changes(clean, current),
            "changes": _setting_changes(clean, current)}


def _fmt_setting(value: Any) -> str:
    if isinstance(value, bool):
        return "an" if value else "aus"
    if value is None or value == "" or value == []:
        return "leer"
    if isinstance(value, list):
        text = ", ".join(json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
                         for v in value)
    elif isinstance(value, dict):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        text = str(value)
    text = "".join(c if c.isprintable() else "?" for c in text)
    return text if len(text) <= 120 else text[:117] + "…"


_SOURCE_FLAGS = (("nts", "NTS"), ("prefer", "bevorzugt"), ("noselect", "nur beobachten"))


def _fmt_value(key: str, value: Any) -> str:
    """Wie _fmt_setting, dazu lesbar: Zeitquellen mit Namen und Zusatz, Auswahlfelder mit ihrer Beschriftung."""
    if key == "ntp_sources" and isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        out = []
        for item in value:
            more = [{"pool": "Pool", "peer": "Partner"}.get(str(item.get("type")), "")]
            more += [word for flag, word in _SOURCE_FLAGS if item.get(flag)] + [str(item.get("options") or "")]
            more = [word for word in more if word]
            out.append(_show(str(item.get("host"))) + (f" ({', '.join(more)})" if more else ""))
        text = "".join(c if c.isprintable() else "?" for c in ", ".join(out))
        return text if len(text) <= 1000 else text[:999] + "…"
    if key == "netgps_devices" and isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        return ", ".join(_show(str(item.get("address"))) for item in value)
    if key == "shared_time_place" and value == 0:
        return "aus"
    for choice, label in settings.FIELDS[key]["options"] or ():
        if choice == value:
            return str(label)
    return _fmt_setting(value)


def _security_changes(clean: dict, current: dict) -> list[dict]:
    """Sicherheitsrelevante Einstellungen, die sich beim Übernehmen ändern (alt → neu)."""
    return _changes(SECURITY_SETTINGS, clean, current)


def _setting_changes(clean: dict, current: dict) -> list[dict]:
    """Alle übrigen Einstellungen, die sich ändern (alt → neu) – ohne die sicherheitsrelevanten (stehen
    schon oben) und ohne Geheimnisse (die werden nie übernommen)."""
    keys = [k for k in settings.FIELDS if k not in SECURITY_SETTINGS and k not in SECRET_SETTINGS]
    return _changes(keys, clean, current)


def _changes(keys, clean: dict, current: dict) -> list[dict]:
    try:
        effective = settings.values()
    except Exception:
        effective = {}
    out = []
    for key in keys:
        if key not in settings.FIELDS or (key not in clean and key not in current):
            continue
        before = current.get(key, effective.get(key))
        if key in clean and clean[key] == before:
            continue
        after = _fmt_value(key, clean[key]) if key in clean else "Standard bzw. Wert aus der Compose-Datei"
        out.append({"key": key, "label": _label(key), "before": _fmt_value(key, before), "after": after})
    return out


_CHANGE_KIND_RE = re.compile(r"^[a-z_]{1,16}$")


def _int_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 10 ** 9


def _clean_change(change: Any) -> dict | None:
    """Ein Protokolleintrag der Kalibrierung – nur bekannte Felder mit passendem Typ, sonst None."""
    if not isinstance(change, dict) or not _int_id(change.get("id")):
        return None
    kind = change.get("kind")
    if not isinstance(kind, str) or not _CHANGE_KIND_RE.match(kind):
        return None
    out: dict[str, Any] = {"id": change["id"], "kind": kind}
    for key in ("t", "old_offset", "new_offset"):
        if not _real(change.get(key)):
            return None
        out[key] = change[key]
    for key in ("old_delay", "new_delay", "bias_ms", "step_ms", "rolled_back"):
        if key in change:
            if change[key] is not None and not _real(change[key]):
                return None
            out[key] = change[key]
    for key in ("bound_adopted", "bound_reset", "reload_triggered"):
        if key in change:
            if not isinstance(change[key], bool):
                return None
            out[key] = change[key]
    if "reason" in change:
        if not isinstance(change["reason"], str) or len(change["reason"]) > 2000:
            return None
        out["reason"] = change["reason"]
    if "undoes" in change:
        undoes = change["undoes"]
        if not isinstance(undoes, list) or len(undoes) > autocal_max_log() or not all(map(_int_id, undoes)):
            return None
        out["undoes"] = list(undoes)
    return out


def autocal_max_log() -> int:
    import autocal
    return autocal.MAX_LOG


def _clean_observed(value: Any) -> tuple[Any, bool]:
    if value is None:
        return None, True
    if not isinstance(value, dict) or not _real(value.get("offset")) or not _real(value.get("since")):
        return None, False
    out = {"offset": value["offset"], "since": value["since"]}
    fp = value.get("fp")
    if fp is not None and (not isinstance(fp, str) or len(fp) > 2000):
        return None, False
    out["fp"] = fp
    if "first" in value:
        if not isinstance(value["first"], bool):
            return None, False
        out["first"] = value["first"]
    if "why" in value:
        if value["why"] not in ("device", "relearn"):
            return None, False
        out["why"] = value["why"]
    return out, True


def _clean_pair(value: Any, keys: tuple[str, str], first_int: bool = False) -> tuple[Any, bool]:
    """pending {change_id, t} bzw. last_suggestion {offset, t}."""
    if value is None:
        return None, True
    if not isinstance(value, dict):
        return None, False
    first, second = keys
    ok_first = _int_id(value.get(first)) if first_int else _real(value.get(first))
    if not ok_first or not _real(value.get(second)):
        return None, False
    return {first: value[first], second: value[second]}, True


def _autocal_plan(data: Any) -> dict:
    """kalibrierung.json typgerecht prüfen: Ungültiges fällt weg und steht in der Vorschau (dropped).
    Sonst brächte ein präpariertes Archiv die Kalibrierung dauerhaft zum Absturz (z. B. Text statt Zahl)."""
    import autocal
    if not isinstance(data, dict):
        raise RestoreError("kalibrierung.json ist kein JSON-Objekt – abgelehnt.")
    data = scrub(data)
    state = autocal._empty()
    dropped: list[str] = []
    raw_changes = data.get("changes")
    if raw_changes is not None and not isinstance(raw_changes, list):
        dropped.append("Protokoll der Änderungen (keine Liste)")
        raw_changes = []
    changes = []
    seen: set[int] = set()
    for number, change in enumerate(raw_changes or [], start=1):
        clean = _clean_change(change)
        if clean is None or clean["id"] in seen:
            dropped.append(f"Protokolleintrag {number} (ungültige Werte)")
            continue
        seen.add(clean["id"])
        changes.append(clean)
    state["changes"] = changes[-autocal.MAX_LOG:]
    observed, ok = _clean_observed(data.get("observed"))
    state["observed"] = observed
    if not ok:
        dropped.append("Messstand der automatischen Kalibrierung")
    for key, keys, first_int, what in (("pending", ("change_id", "t"), True, "Offene Prüfung nach einer Änderung"),
                                        ("last_suggestion", ("offset", "t"), False, "Letzter Vorschlag")):
        state[key], ok = _clean_pair(data.get(key), keys, first_int)
        if not ok:
            dropped.append(what)
    for key, what in (("last_tick", "Zeitpunkt der letzten Prüfung"),
                      ("no_fast", "Sperre für die Korrektur in einem Schritt")):
        value = data.get(key)
        if value is not None and not _real(value):
            dropped.append(what)
            value = None
        state[key] = value
    # Die letzte Entscheidung ist nur ein Zwischenstand – sie wird nach dem Übernehmen neu berechnet.
    state["last_decision"] = None
    times = [c["t"] for c in state["changes"]]
    return {"state": state, "last_change": max(times) if times else None, "changes": len(state["changes"]),
            "dropped": dropped}


_CHANNEL_SOURCE = ("id, name, type, enabled, url, url_cut, topic, topic_cut, secret_set, min_level, kinds, "
                   "debounce_min, rate_per_hour, resolved, created, updated")
_CHANNEL_TARGET = ("id, name, type, enabled, url, topic, secret, min_level, kinds, debounce_min, rate_per_hour, "
                   "resolved, created, updated")
_PLACEHOLDER = "platzhalter-wiederherstellen"   # nur für notify.validate, wird nie gespeichert


def _host_of(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        return _show(host + (f":{parts.port}" if parts.port else ""))
    except ValueError:
        return "?"


def _join_and(items: list[str]) -> str:
    return ", ".join(items[:-1]) + (" und " if len(items) > 1 else "") + items[-1] if items else ""


def _same_channel(current: dict | None, kind, url) -> bool:
    """Gilt der Kanal von hier als derselbe wie der aus der Sicherung (gleiche Art, gleiches Ziel)?"""
    import notify
    return bool(current and isinstance(url, str) and current.get("type") == kind
                and notify._origin(str(current.get("url") or "")) == notify._origin(url))


def _channels_plan(rows: list[tuple], existing: dict[str, dict]) -> tuple[list[tuple], list[dict]]:
    """Kanäle aus der Sicherung → (Zeilen für notify_channels, Beschreibung für die Vorschau).

    Jeder Kanal geht durch notify.validate. Gibt es ihn schon (gleiche ID, gleiche Art, gleiches Ziel
    Schema://Host:Port), behält er Token, Thema/Schlüssel und die vollständige Adresse von hier und seinen
    Zustand aus der Sicherung. Alle anderen kommen ausgeschaltet – ein präpariertes Archiv kann so keinen
    aktiven Kanal zu einem fremden Server anlegen."""
    import notify
    out_rows: list[tuple] = []
    items: list[dict] = []
    for row in rows:
        if len(out_rows) >= notify.MAX_CHANNELS:
            break
        (cid, name, kind, enabled, url, url_cut, topic, topic_cut, secret_set, min_level, kinds, debounce_min,
         rate_per_hour, resolved, created, updated) = row
        name = _scrub_label(name, CHANNEL_MAX)
        item = {"name": _show(name), "type": notify.TYPE_LABELS.get(kind, _show(kind)),
                "host": _host_of(url) if isinstance(url, str) else "?", "known": False, "enabled": False,
                "switched_off": False, "reenter": "", "dropped": None}
        items.append(item)
        try:
            parsed = json.loads(kinds) if isinstance(kinds, str) else None
        except ValueError:
            parsed = None
        if not isinstance(cid, str) or not notify._ID_RE.match(cid) or not _real(created) or not _real(updated) \
                or not isinstance(parsed, list) or not isinstance(url, str) or not isinstance(topic, str) \
                or any(r[0] == cid for r in out_rows):
            item["dropped"] = "ungültige Angaben"
            continue
        current = existing.get(cid)
        match = _same_channel(current, kind, url)
        data = {"name": name, "type": kind, "min_level": min_level, "kinds": parsed,
                "debounce_min": debounce_min, "rate_per_hour": rate_per_hour, "resolved": bool(resolved)}
        missing = []
        if match:
            data.update(url=current["url"], topic=current.get("topic") or "", secret=current.get("secret") or "")
        else:
            data.update(url=url, topic=_PLACEHOLDER if topic_cut else topic,
                        secret=_PLACEHOLDER if secret_set else "")
            if secret_set:
                missing.append({"apprise": "Apprise-URLs", "email": "Passwort"}.get(kind, "Token"))
            if url_cut:
                missing.append("vollständige Adresse")
            if topic_cut:
                missing.append("Thema" if kind == "ntfy" else "Schlüssel")
        try:
            clean = notify.validate(data)
        except notify.NotifyError as exc:
            item["dropped"] = _show(str(exc))[:200]
            continue
        on = bool(match and isinstance(enabled, int) and enabled)
        item.update(known=match, enabled=on, switched_off=not on, reenter=_join_and(missing))
        topic_out = "" if clean["topic"] == _PLACEHOLDER else clean["topic"]
        secret_out = "" if clean["secret"] == _PLACEHOLDER else clean["secret"]
        out_rows.append((cid, clean["name"], clean["type"], int(on), clean["url"], topic_out, secret_out,
                         clean["min_level"], json.dumps(clean["kinds"]), clean["debounce_min"],
                         clean["rate_per_hour"], int(clean["resolved"]), created, updated))
    return out_rows, items


def _live_channels(conn: sqlite3.Connection | None = None) -> dict[str, dict]:
    sql = "SELECT id, type, url, topic, secret, name FROM notify_channels ORDER BY rowid"
    try:
        rows = conn.execute(sql).fetchall() if conn is not None else store.query(sql)
    except sqlite3.Error:
        return {}
    return {r[0]: {"type": r[1], "url": r[2], "topic": r[3], "secret": r[4], "name": r[5]} for r in rows}


def _removed_channels(kept: list[tuple], existing: dict[str, dict]) -> list[dict]:
    """Kanäle von hier, die beim Übernehmen wegfallen (ihre Kennung steht nicht unter den übernommenen) –
    samt Token, Thema und vollständiger Adresse; auch die automatische Sicherung davor enthält diese nicht."""
    import notify
    ids = {row[0] for row in kept}
    return [{"name": _show(ch.get("name")), "type": notify.TYPE_LABELS.get(ch.get("type"), _show(ch.get("type"))),
             "host": _host_of(ch.get("url")) if isinstance(ch.get("url"), str) else "?",
             "secret": bool(ch.get("secret") or ch.get("topic") or notify.url_hidden(str(ch.get("url") or "")))}
            for cid, ch in existing.items() if cid not in ids]


def _replaced_channels(kept: list[tuple], existing: dict[str, dict]) -> list[dict]:
    """Kanäle von hier, deren Kennung zwar in der Sicherung steht, die dort aber eine andere Art oder einen
    anderen Server haben: Die Fassung aus der Sicherung ersetzt sie, ihr jetziges Ziel und ihr Token gehen
    verloren – auch die automatische Sicherung davor enthält den Token nicht."""
    import notify
    out = []
    for row in kept:
        current = existing.get(row[0])
        if current is None or _same_channel(current, row[2], row[4]):
            continue
        out.append({"name": _show(current.get("name")),
                    "type": notify.TYPE_LABELS.get(current.get("type"), _show(current.get("type"))),
                    "host": _host_of(current.get("url")) if isinstance(current.get("url"), str) else "?",
                    "new_type": notify.TYPE_LABELS.get(row[2], _show(row[2])),
                    "new_host": _host_of(row[4]) if isinstance(row[4], str) else "?",
                    "secret": bool(current.get("secret") or current.get("topic")
                                   or notify.url_hidden(str(current.get("url") or "")))})
    return out


def _history_limits(created: float, now: float | None = None) -> dict[str, float]:
    return {"created": float(created), "latest": (time.time() if now is None else now) + FUTURE_TOL}


_HISTORY_OK = "typeof(t) = 'integer' AND t <= :created AND t <= :latest"


def _calendar_rows(conn: sqlite3.Connection, schema: str, created: float) -> tuple[str, list[tuple]]:
    """(Grenze, geprüfte Tageswerte aus dem Abzug). Nur Tage vor dem Ortsdatum der Sicherung (höchstens heute): Der
    Tag der Sicherung selbst war noch nicht zu Ende, und Tage aus der Zukunft verdrängten sonst echte."""
    cutoff = time.strftime("%Y-%m-%d", time.localtime(max(0.0, min(float(created), time.time()))))
    clean: dict[str, tuple] = {}
    names = ", ".join(name for name, _kind, _expr in ALLOWLIST["history_days"]["columns"])
    for row in conn.execute(f'SELECT {names} FROM {schema}."history_days" WHERE typeof(day) = '
                            "'text' AND length(day) = 10 AND day < ? ORDER BY day DESC", (cutoff,)):
        if daystats.clean_row(row) is not None:
            clean.setdefault(row[0], row)
            if len(clean) >= daystats.MAX_DAYS:
                break
    return cutoff, list(clean.values())


def _restore_calendar(conn: sqlite3.Connection, created: float, exact: bool = False) -> int:
    """Jahreskalender aus bak übernehmen. Ohne Tageswerte in der Sicherung bleibt der vorhandene stehen, ebenso alle
    Tage ab der Grenze. exact: genau den gesicherten Stand herstellen, auch einen leeren (Zurückspielen)."""
    cutoff, rows = _calendar_rows(conn, "bak", created)
    if rows or exact:
        conn.execute("DELETE FROM main.history_days WHERE day < ?", (cutoff,))
        conn.executemany(f'INSERT OR IGNORE INTO main.history_days({", ".join(daystats.COLUMNS)}) '
                         "VALUES(?, ?, ?, ?, ?)", rows)
        daystats._prune(conn)
    return len(rows)


def _summary(workdir: str, info: dict, settings_plan: dict, autocal_plan: dict) -> dict:
    conn = _open_dump(os.path.join(workdir, DB_PART))
    limits = _history_limits(info["created"])
    try:
        first = _count(conn, f"SELECT min(t) FROM (SELECT min(t) AS t FROM samples WHERE {_HISTORY_OK} UNION ALL "
                             f"SELECT min(t) FROM samples_5m WHERE {_HISTORY_OK})", limits)
        last = _count(conn, f"SELECT max(t) FROM (SELECT max(t) AS t FROM samples WHERE {_HISTORY_OK} UNION ALL "
                            f"SELECT max(t) FROM samples_5m WHERE {_HISTORY_OK})", limits)
        usable = {table: _count(conn, f'SELECT count(*) FROM "{table}" WHERE {_HISTORY_OK}', limits) or 0
                  for table in ("samples", "samples_5m")}
        channels = conn.execute(f"SELECT {_CHANNEL_SOURCE} FROM notify_channels ORDER BY rowid").fetchall()
        rows = {table: _count(conn, f'SELECT count(*) FROM "{table}"') or 0 for table in ALLOWLIST}
        named = sum(_count(conn, f"SELECT count(*) FROM {t} WHERE name <> ''") or 0 for t in ("clientmon_meta", "client_devices"))
        ruled = _count(conn, "SELECT count(*) FROM client_devices WHERE silent_h IS NOT NULL OR offset_ms IS NOT NULL "
                             "OR mute OR expect <> ''") or 0
        calendar_days = len(_calendar_rows(conn, "main", info["created"])[1])
        # Alle Geräte, die mitkommen: benannte und gemessene, jedes einmal (für die Vorschau des Umzugs).
        known = rows["client_devices"] + (_count(
            conn, "SELECT count(*) FROM clientmon_clients WHERE ip NOT IN (SELECT ip FROM client_addresses WHERE ip IS NOT NULL)") or 0)
    finally:
        conn.close()
    numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (first, last))
    days = round(max(0.0, (last - first) / 86400.0), 1) if numeric else 0.0
    live = _live_channels()
    kept, items = _channels_plan(channels, live)  # Vorschau: liest nur, legt nichts an
    reenter_channels = [{"name": i["name"], "type": i["type"], "what": i["reenter"]}
                        for i in items if i["reenter"] and not i["dropped"]]
    devices = rows["clientmon_clients"]
    # Messpunkte nach dem Zeitpunkt der Sicherung oder in der Zukunft übernimmt apply nicht – die Vorschau
    # zählt nur, was übernommen wird, und nennt den Rest (präpariertes Manifest, falsch gehende Uhr).
    skipped = sum(rows[t] - usable[t] for t in usable)
    return {
        "created": info["created"], "version": info["version"],
        "schema": {"dump": info["dump"], "settings": info["settings"], "migrated":
                   info["dump"] < DUMP_SCHEMA or info["settings"] < settings.SCHEMA_VERSION},
        "history": {"days": days, "first": first if numeric else None, "last": last if numeric else None,
                    "samples": usable["samples"], "rollup": usable["samples_5m"], "skipped": skipped,
                    "calendar_days": calendar_days,
                    "warning": (f"{skipped} Messpunkte sind neuer als die Sicherung oder liegen in der "
                                "Zukunft. Sie werden nicht übernommen." if skipped else "")},
        "devices": devices, "known": known, "names": named, "groups": rows["client_groups"], "rules": rows["client_rules"] + ruled,
        "client_samples": rows["clientmon_samples"], "events": rows["events"],
        "calibration": {"last_change": autocal_plan["last_change"], "changes": autocal_plan["changes"],
                        "dropped": autocal_plan["dropped"],
                        "gps_offset": settings_plan["values"].get("gps_offset"),
                        "gps_delay": settings_plan["values"].get("gps_delay")},
        "channels": {"count": len([i for i in items if not i["dropped"]]), "items": items,
                     "reenter": reenter_channels, "removed": _removed_channels(kept, live),
                     "replaced": _replaced_channels(kept, live)},
        "settings": {"count": len(settings_plan["values"]), "skipped": settings_plan["skipped"],
                     "reenter": settings_plan["reenter"], "kept": settings_plan["kept"],
                     "restart": settings_plan["restart"], "notes": settings_plan["notes"],
                     "security": settings_plan["security"], "changes": settings_plan["changes"]},
        "peers": {"note": _peers_note()},
        "pings": {"note": _pings_note()},
        "devices_own": {"note": _own_devices_note()},
    }


PEERS_REENTER = ("Meine Server stehen nie in der Sicherung. Trag sie bei Bedarf "
                 "neu ein")


def _peers_note() -> str:
    """Fester Hinweis für die Vorschau, solange hier keine eigene Instanz eingetragen ist – sonst leer."""
    try:
        import peers
        return "" if peers.count() else PEERS_REENTER
    except Exception:  # noqa: BLE001 – ein Hinweis darf die Vorschau nicht verhindern
        return PEERS_REENTER


PINGS_REENTER = ("Empfangene Lebenszeichen stehen nie in der Sicherung. "
                 "Leg sie bei Bedarf neu an")


def _pings_note() -> str:
    """Fester Hinweis für die Vorschau, solange hier kein Lebenszeichen angelegt ist – sonst leer."""
    try:
        import pingwatch
        return "" if pingwatch.count() else PINGS_REENTER
    except Exception:  # noqa: BLE001 – ein Hinweis darf die Vorschau nicht verhindern
        return PINGS_REENTER


OWN_DEVICES_REENTER = ("Eigene Geräte stehen nie in der Sicherung. "
                       "Trag sie bei Bedarf neu ein")


def _own_devices_note() -> str:
    """Fester Hinweis für die Vorschau, solange hier kein eigenes Gerät eingetragen ist – sonst leer."""
    try:
        import owndevices
        return "" if owndevices.count() else OWN_DEVICES_REENTER
    except Exception:  # noqa: BLE001 – ein Hinweis darf die Vorschau nicht verhindern
        return OWN_DEVICES_REENTER


class RestoreBusy(RestoreError):
    """Es läuft schon ein Upload – nur einer gleichzeitig."""


_UPLOAD_SLOT = threading.BoundedSemaphore(1)


def _check_upload_space(root: str, length: int, reserve: int = DISK_RESERVE) -> None:
    """Vor dem Schreiben: Passt der Upload, und bleibt danach reserve frei? (Verlauf, settings.json und
    SQLite liegen im selben Dateisystem.)"""
    try:
        free = shutil.disk_usage(root).free
    except OSError:
        return
    if free < length + reserve:
        raise RestoreError(f"Zu wenig freier Speicher im Datenverzeichnis: Der Upload braucht "
                           f"{_size_text(length)}, frei sind {_size_text(free, up=False)}. "
                           f"{reserve // MIB} MiB müssen für den Betrieb frei bleiben. Schaff erst "
                           "Platz.")


def stage_upload(stream, length: int) -> dict:
    """Upload lesen (genau length Bytes), prüfen, Vorschau liefern. Bei Fehler: nichts bleibt liegen.
    Nur ein Upload gleichzeitig (RestoreBusy); vor dem Schreiben wird der freie Platz geprüft."""
    if length <= 0:
        raise RestoreError("Keine Datei hochgeladen.")
    if length > MAX_UPLOAD:
        raise RestoreError(f"Die Datei ist zu groß (höchstens {MAX_UPLOAD // (1024 * 1024)} MiB).")
    if not _UPLOAD_SLOT.acquire(blocking=False):
        raise RestoreBusy("Es wird schon eine Sicherung hochgeladen oder geprüft. Warte, "
                          "bis sie fertig ist.")
    try:
        return _stage_upload(stream, length)
    finally:
        _UPLOAD_SLOT.release()


def _stage_upload(stream, length: int) -> dict:
    cleanup_staging()
    discard()  # immer nur ein offener Upload – älterer verfällt
    root = staging_root()
    os.makedirs(root, mode=0o700, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(root, 0o700)
    _check_upload_space(root, length)
    with _PENDING_LOCK:
        workdir = tempfile.mkdtemp(prefix="upload-", dir=root)
        _ACTIVE.add(os.path.basename(workdir))
    try:
        archive = os.path.join(workdir, "upload.tar.gz")
        left = length
        with open(archive, "wb") as out:
            while left > 0:
                chunk = stream.read(min(CHUNK, left))
                if not chunk:
                    raise RestoreError("Upload unvollständig – bitte noch einmal versuchen.")
                out.write(chunk)
                left -= len(chunk)
        parts = os.path.join(workdir, "teile")
        os.mkdir(parts, 0o700)
        hashes = unpack(archive, parts)
        os.unlink(archive)
        info = check_manifest(_read_json(os.path.join(parts, MANIFEST), "manifest.json"), hashes, parts)
        check_dump(os.path.join(parts, DB_PART), info["dump"])
        settings_plan = _settings_plan(_read_json(os.path.join(parts, SETTINGS_PART), "einstellungen.json"))
        autocal_plan = _autocal_plan(_read_json(os.path.join(parts, AUTOCAL_PART), "kalibrierung.json"))
        preview = _summary(parts, info, settings_plan, autocal_plan)
    except BaseException:
        with _PENDING_LOCK:
            _ACTIVE.discard(os.path.basename(workdir))
            shutil.rmtree(workdir, ignore_errors=True)
        raise
    token = secrets.token_urlsafe(24)
    with _PENDING_LOCK:
        _PENDING[token] = {"dir": workdir, "parts": parts, "expires": time.monotonic() + PENDING_TTL,
                           "info": info, "settings": settings_plan, "autocal": autocal_plan, "preview": preview}
        _ACTIVE.discard(os.path.basename(workdir))
    return {"token": token, "expires_in": int(PENDING_TTL), "preview": preview}


# ---------------------------------------------------------------------------
# Wiederherstellen: übernehmen
# ---------------------------------------------------------------------------

def _valid_meta(row: tuple) -> tuple | None:
    import clientinfo
    ip, name, note, updated = row
    addr = clientinfo.clean_ip(ip)
    if addr is None or not _real(updated):
        return None
    try:
        name = clientinfo.clean_name(_scrub_label(name, NAME_MAX))
        note = clientinfo.clean_note(_scrub_label(note, NOTE_MAX))
    except clientinfo.MetaError:
        return None
    return (addr, name, note, updated) if (name or note) else None


def _valid_group(row: tuple) -> tuple | None:
    import clients3
    group_id, name, network, updated = row
    if not isinstance(group_id, int) or isinstance(group_id, bool) or group_id < 1 or not _real(updated):
        return None
    try:
        return (group_id, clients3.clean_group_name(_scrub_label(name, GROUP_MAX)),
                clients3.clean_network(network), updated)
    except clients3.Clients3Error:
        return None


def _valid_rule(row: tuple) -> tuple | None:
    import clientinfo
    ip, silent_h, offset_ms, offset_min, mute, expect, state, updated = row
    addr = clientinfo.clean_ip(ip)
    if addr is None or not _real(updated):
        return None
    if any(v is not None and not _real(v) for v in (silent_h, offset_ms)):
        return None
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (offset_min, mute)):
        return None
    if not isinstance(expect, str) or len(expect) > 64 or not re.match(r"^[a-z0-9_-]*$", expect):
        return None
    try:
        parsed = json.loads(state) if isinstance(state, str) else None
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):   # Adresse eines offenen Alarms (wird Betreff der Entwarnung): nur eine Adresse
        parsed = {k: v for k, v in parsed.items() if not str(k).endswith("_at") or _clean_ip(v) == v}
    # Derselbe Filter wie beim Erstellen (ntpg_scrub) und dieselbe Grenze wie bei events.data – das Manifest
    # ist nicht signiert. Ein ungültiger oder übergroßer Alarmzustand fängt leer an; die Regel selbst bleibt.
    state = json.dumps(scrub(parsed) if isinstance(parsed, dict) else {}, separators=(",", ":"), ensure_ascii=False)
    if len(state) > 8000:
        state = "{}"
    return (addr, silent_h, offset_ms, offset_min, mute, expect, state, updated)


def _valid_device(row: tuple) -> tuple | None:
    import clientdev
    ident, name, note, *rule, auto, created, updated = row
    ruled = _valid_rule(("192.0.2.1", *rule, updated))    # dieselben Grenzen; die Adresse prüft _valid_address
    if ruled is None or not isinstance(ident, str) or not clientdev.ID_RE.match(ident) or auto not in (0, 1) or not _real(created):
        return None
    named = _valid_meta(("192.0.2.1", name, note, updated)) or (None, "", "")
    if (name or note) and not (named[1] or named[2]):
        return None
    return (ident, named[1], named[2], *ruled[1:-1], auto, created, updated)


def _valid_address(row: tuple) -> tuple | None:
    import clientdev
    import clientinfo
    ip, device, mac, how, since, seen, until = row
    addr = clientinfo.clean_ip(ip)
    if addr is None or not isinstance(device, str) or not clientdev.ID_RE.match(device) or how not in clientdev.HOW:
        return None
    if not isinstance(mac, str) or mac and not clientdev.MAC_RE.match(mac) or not _real(since) or since < 0:
        return None
    if not all(v is None or _real(v) for v in (seen, until)) or until is not None and until < since:
        return None
    return (addr, device, mac, how, since, seen, until)


def _real(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and _finite(value)


_NUM = "typeof({0}) IN ('real', 'integer') AND abs({0}) < 1e13"
_NUM_OR_NULL = "({0} IS NULL OR (typeof({0}) IN ('real', 'integer') AND abs({0}) < 1e13))"
_INT_OR_NULL = "typeof({0}) IN ('null', 'integer')"
# Große Tabellen: in SQL kopieren (schnell). Dieselben Filter wie beim Erstellen (ntpg_*: Messpunkt-
# Allowlist, Position/Winkel/Geheimnisse aus JSON und Texten, normalisierte IP-Adressen), dazu Prüfung je
# Zeile in der WHERE-Klausel. Das Manifest ist nicht signiert – wer daten.sqlite verändert und die Prüfsumme
# anpasst, kommt durch die Prüfsummen; die Filter hier gelten trotzdem.
# (Zielspalten, Ausdrücke über bak.<Tabelle>, Bedingung, Spalten, die nicht NULL sein dürfen)
_SQL_COPY = {
    "samples": ("t, json", "t, ntpg_sample(json)", _HISTORY_OK + " AND json_valid(json)", ("json",)),
    "samples_5m": ("b, t, json", "b, t, ntpg_sample(json)",
                   "typeof(b) = 'integer' AND " + _HISTORY_OK + " AND json_valid(json)", ("json",)),
    "events": ("t, kind, level, title, data, source",
               "t, kind, level, ntpg_text(substr(title, 1, 300)), ntpg_scrub(data), source",
               _NUM.format("t") + " AND ntpg_word(kind) AND level IN ('info', 'warn', 'crit') "
               "AND typeof(title) = 'text' AND ntpg_word(source) "
               "AND (data IS NULL OR (json_valid(data) AND length(data) <= 8000))", ("title",)),
    "clientmon_clients": ("ip, data, updated", "ntpg_ip(ip), ntpg_scrub(data), updated",
                          "typeof(ip) = 'text' AND json_valid(data) AND json_type(data) = 'object' AND "
                          + _NUM.format("updated"), ("ip", "data")),
    "clientmon_samples": ("ip, t, offset, poll, version, interval", "ntpg_ip(ip), t, offset, poll, version, interval",
                          "typeof(ip) = 'text' AND " + _NUM.format("t") + " AND " + _NUM_OR_NULL.format("offset")
                          + " AND " + _INT_OR_NULL.format("poll") + " AND " + _INT_OR_NULL.format("version")
                          + " AND " + _NUM_OR_NULL.format("interval"), ("ip",)),
    "client_hourly": ("ip, hour, n, med, p95, lo, hi", "ntpg_ip(ip), hour, n, med, p95, lo, hi",
                      "typeof(ip) = 'text' AND typeof(hour) = 'integer' AND typeof(n) = 'integer' AND "
                      + " AND ".join(_NUM_OR_NULL.format(c) for c in ("med", "p95", "lo", "hi")), ("ip",)),
    "client_inventory": ("key, first_seen", "ntpg_invkey(key), first_seen",
                         "typeof(key) = 'text' AND " + _NUM.format("first_seen"), ("key",)),
}
# Kleine Tabellen: in Python mit den Prüfungen der Module (Namen, Netze, Kanäle).
_PY_COPY = {
    "clientmon_meta": ("ip, name, note, updated", _valid_meta),
    "client_groups": ("id, name, network, updated", _valid_group),
    "client_rules": ("ip, silent_h, offset_ms, offset_min, mute, expect, state, updated", _valid_rule),
    "client_devices": ("id, name, note, silent_h, offset_ms, offset_min, mute, expect, state, auto, created, updated", _valid_device),
    "client_addresses": ("ip, device, mac, how, since, seen, until", _valid_address),
}
_PY_SOURCE = {
    "clientmon_meta": "ip, name, note, updated",
    "client_groups": "id, name, network, updated",
    "client_rules": "ip, silent_h, offset_ms, offset_min, mute, expect, state, updated",
    "client_devices": "id, name, note, silent_h, offset_ms, offset_min, mute, expect, state, auto, created, updated",
    "client_addresses": "ip, device, mac, how, since, seen, until",
}
# Verlauf: Messpunkte nach dem Erstellen der Sicherung (t > created) bleiben stehen – die Sicherung
# kennt sie nicht, und so entsteht keine Lücke (auch nicht für die seit dem Hochladen gespeicherten).
_KEEP_NEWER = ("samples", "samples_5m")
# Reihenfolge: Clients vor ihren Messpunkten (Aufräumen löscht verwaiste Messpunkte).
RESTORE_ORDER = ("samples", "samples_5m", "history_days", "events", "clientmon_clients", "clientmon_samples", "clientmon_meta",
                 "client_groups", "client_rules", "client_devices", "client_addresses", "client_hourly", "client_inventory", "notify_channels")
assert set(RESTORE_ORDER) == set(ALLOWLIST) == set(_SQL_COPY) | set(_PY_COPY) | {"history_days", "notify_channels"}


def _channel_rows(conn: sqlite3.Connection) -> list[dict]:
    """Alle Zeilen von notify_channels mit allen Spalten (auch secret, topic, vollständige url, enabled)."""
    cur = conn.execute("SELECT * FROM main.notify_channels ORDER BY rowid")
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _put_channel_rows(conn: sqlite3.Connection, rows: list[dict]) -> int:
    """notify_channels genau aus festgehaltenen Zeilen füllen (Zurückspielen: Tokens bleiben erhalten)."""
    live = {row[1] for row in conn.execute("PRAGMA main.table_info(notify_channels)")}
    for row in rows:
        cols = [c for c in row if c in live]
        names = ", ".join('"' + c + '"' for c in cols)
        marks = ", ".join("?" * len(cols))
        conn.execute(f'INSERT OR REPLACE INTO main."notify_channels" ({names}) VALUES ({marks})',
                     [row[c] for c in cols])
    return len(rows)


def _detach_leftover(conn: sqlite3.Connection) -> None:
    """Ein von einem früheren Lauf hängen gebliebenes „bak“ abhängen (sonst scheitert jedes ATTACH)."""
    if any(row[1] == "bak" for row in conn.execute("PRAGMA database_list")):
        conn.execute("DETACH DATABASE bak")


def restore_database(dump: str, created: float, after_commit: Callable[[int], None] | None = None,
                     before_commit: Callable[[], Callable[[], None]] | None = None,
                     keep: dict | None = None, channels: list[dict] | None = None,
                     exact: bool = False,
                     tables: Callable[[sqlite3.Connection], None] | None = None) -> dict[str, int]:
    """Ersetzt die Tabellen der Allowlist in der laufenden Datenbank durch die aus dump. Atomar.

    keep: bekommt unter „channels“ die vollständigen Kanalzeilen von vor dem Austausch (in derselben
    Transaktion gelesen) – damit lässt sich der Stand nach einem Fehler samt Tokens zurückspielen.
    channels: statt der Kanäle aus dump genau diese Zeilen einsetzen (Zurückspielen).
    exact: den Jahreskalender auch dann ersetzen, wenn dump keine Tageswerte hat (Zurückspielen).
    tables(conn): tauscht in derselben Transaktion weitere Tabellen (Umzug) – vor dem Aufräumen der Geräte,
    denn eigene Geräte halten ihr verknüpftes Gerät am Leben.
    before_commit() läuft in der Transaktion direkt vor dem COMMIT (Dateien einsetzen) und gibt eine
    Rücknahme zurück; scheitert danach noch etwas vor dem COMMIT, wird sie aufgerufen.
    after_commit(max_event_id) läuft direkt nach dem COMMIT noch unter store.lock – bevor irgendein anderer
    Thread den neuen Stand sieht (Benachrichtigungen, laufende Client-Messung). Danach wird die WAL-Datei
    zurückgesetzt: Sie wüchse sonst dauerhaft auf die Größe der Datenbank.

    Jede Ausnahme, nachdem sich etwas geändert hat (nach dem COMMIT oder bei gescheiterter Rücknahme),
    kommt als _AfterCommit – der Aufrufer spielt dann die automatische Sicherung zurück."""
    import clientdev
    _ensure_live_tables()
    conn = store.connect()
    counts: dict[str, int] = {}
    params = _history_limits(created)
    with store.lock():
        _register(conn)
        _detach_leftover(conn)
        conn.execute("ATTACH DATABASE ? AS bak", (os.path.abspath(dump),))
        committed = False
        try:
            conn.execute("BEGIN IMMEDIATE")
            undo: Callable[[], None] | None = None
            try:
                existing = _live_channels(conn)
                if keep is not None:
                    keep["channels"] = _channel_rows(conn)
                for table in RESTORE_ORDER:
                    if table == "history_days":
                        counts[table] = _restore_calendar(conn, created, exact)
                        continue
                    if table in _KEEP_NEWER:
                        conn.execute(f'DELETE FROM main."{table}" WHERE t <= :created', params)
                    else:
                        conn.execute(f'DELETE FROM main."{table}"')
                    if table in _SQL_COPY:
                        target, select, where, not_null = _SQL_COPY[table]
                        names = [c.strip() for c in target.split(",")]
                        inner = ", ".join(f'{expr} AS "{name}"' for expr, name in zip(_split_exprs(select), names))
                        keep_rows = " AND ".join(f'"{c}" IS NOT NULL' for c in not_null) or "1"
                        cur = conn.execute(
                            f'INSERT OR IGNORE INTO main."{table}" ({target}) SELECT {target} FROM '
                            f'(SELECT {inner} FROM bak."{table}" WHERE {where} ORDER BY rowid) WHERE {keep_rows}',
                            params if ":created" in where else ())
                        counts[table] = max(0, cur.rowcount)
                    elif table == "notify_channels":
                        if channels is not None:
                            counts[table] = _put_channel_rows(conn, channels)
                            continue
                        rows = conn.execute(f'SELECT {_CHANNEL_SOURCE} FROM bak."notify_channels" '
                                            'ORDER BY rowid').fetchall()
                        clean, _items = _channels_plan(rows, existing)
                        marks = ", ".join("?" * len(_CHANNEL_TARGET.split(",")))
                        conn.executemany(f'INSERT OR IGNORE INTO main."notify_channels" ({_CHANNEL_TARGET}) '
                                         f'VALUES ({marks})', clean)
                        counts[table] = len(clean)
                    else:
                        target, check = _PY_COPY[table]
                        rows = conn.execute(f'SELECT {_PY_SOURCE[table]} FROM bak."{table}" ORDER BY rowid').fetchall()
                        clean = [r for r in (check(row) for row in rows) if r is not None]
                        marks = ", ".join("?" * len(target.split(",")))
                        conn.executemany(f'INSERT OR IGNORE INTO main."{table}" ({target}) VALUES ({marks})', clean)
                        counts[table] = len(clean)
                if tables is not None:
                    tables(conn)
                clientdev.tidy_restored(conn)
                max_event = int(conn.execute("SELECT coalesce(max(id), 0) FROM main.events").fetchone()[0])
                if before_commit is not None:
                    undo = before_commit()
                conn.execute("COMMIT")
                committed = True
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                if undo is not None:
                    try:
                        undo()
                    except Exception as exc:
                        raise _AfterCommit() from exc
                raise
            if after_commit is not None:
                after_commit(max_event)
        except _AfterCommit:
            raise
        except Exception as exc:
            if committed:
                raise _AfterCommit() from exc
            raise
        finally:
            try:
                conn.execute("DETACH DATABASE bak")
            except sqlite3.Error as exc:
                # Kein Fehler des Austauschs (der Stand ist vollständig); das nächste ATTACH hängt es ab.
                _log("Sicherung nach dem Wiederherstellen nicht abgehängt", exc)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
    return counts


def _split_exprs(select: str) -> list[str]:
    """„a, f(b, 1), c“ → [a, f(b, 1), c] (Kommas nur außerhalb von Klammern)."""
    out, depth, current = [], 0, ""
    for char in select:
        if char == "," and depth == 0:
            out.append(current.strip())
            current = ""
            continue
        depth += char == "("
        depth -= char == ")"
        current += char
    out.append(current.strip())
    return out


def _on_commit(max_event: int) -> None:
    """Direkt nach dem COMMIT, noch unter store.lock: Alte Ereignisse lösen keine Meldungen aus, und die
    laufende Client-Messung übernimmt die Geräte aus der Datenbank (sonst überschriebe ihr nächstes
    Speichern die wiederhergestellten Zeilen mit dem Stand im Speicher)."""
    try:
        daystats.reset()  # hier und nicht später: Eine laufende Rechnung trüge sonst alte Werte ein
    except Exception as exc:  # noqa: BLE001
        _log("Tageswerte nicht zurückgesetzt", exc)
    try:
        import notify
        notify.NOTIFIER.skip_to(max_event)
    except Exception as exc:  # noqa: BLE001 – nie den Austausch abbrechen
        _log("Benachrichtigungen nicht weitergestellt", exc)
    try:
        import clientmon
        clientmon.reload_from_store()
    except Exception as exc:  # noqa: BLE001
        _log("Client-Messung nicht neu geladen", exc)


def _log(what: str, exc: BaseException) -> None:
    print(f"[backup] {what}: {type(exc).__name__}: {exc}", flush=True)


def _after_restore() -> None:
    """Zwischenspeicher der Module verwerfen, Kanäle neu laden."""
    with contextlib.suppress(Exception):
        import clientdev
        clientdev.reset()
    with contextlib.suppress(Exception):
        import clients3
        clients3._drop_group_cache()
        clients3._BACKFILL.clear()
        clients3._QUALITY_CACHE.update(t=None, data=None)
        clients3._forget_names()
        clients3.INVENTORY.reset()
    with contextlib.suppress(Exception):
        import notify
        notify.NOTIFIER.reload()
    with contextlib.suppress(Exception):
        import timeline
        timeline.invalidate_report()  # sonst bliebe der Tagesbericht von vor dem Einspielen bis Mitternacht


class _AfterCommit(Exception):
    """Es hat sich schon etwas geändert (Datenbank ausgetauscht oder Dateien eingesetzt), danach ging etwas
    schief – der vorherige Stand muss aus der automatischen Sicherung zurückgespielt werden."""


def _autocal_tmp() -> str:
    return os.path.join(settings.DATA_DIR, ".autocal-wiederherstellen.json")


OLD_PREFIX = ".alt-wiederherstellen-"          # Kopien des alten Stands, nur während des Austauschs
SWAP_FILE = ".austausch.json"                  # Merker während des Austauschs: siehe recover()
_LEFTOVERS = (OLD_PREFIX, ".umzug-", ".settings-", ".autocal-wiederherstellen")


def _sync_dir(path: str) -> None:
    """Umbenennungen im Ordner auf den Datenträger bringen (für einen Stromausfall gleich danach)."""
    with contextlib.suppress(OSError):
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _keep_old(dest: str) -> str | None:
    """Kopie der jetzigen Datei neben ihr (für die Rücknahme); None, wenn es sie nicht gibt."""
    if not os.path.exists(dest):
        return None
    fd, copy = tempfile.mkstemp(dir=os.path.dirname(dest) or ".", prefix=OLD_PREFIX)
    os.close(fd)
    try:
        shutil.copy2(dest, copy)
        with open(copy, "rb") as handle:
            os.fsync(handle.fileno())
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(copy)
        raise
    return copy


class _FileSwap:
    """Kalibrierung, Einstellungen und weitere Dateien einsetzen – noch in der Datenbank-Transaktion, vor dem COMMIT.
    Scheitert das (oder danach das COMMIT), setzt undo() die alten Dateien zurück: Kein Fehler beim Einsetzen der
    Dateien führt so mehr zu einem Stand nach dem COMMIT, der zurückgespielt werden müsste.

    Endet der Prozess dazwischen (Stromausfall), räumt recover() beim nächsten Start auf: SWAP_FILE nennt die Kopien und
    eine Kennung, die dieselbe Transaktion in der Datenbank ablegt (PRAGMA user_version). Fehlt sie dort, kam das
    COMMIT nicht an, und die Kopien gelten."""

    def __init__(self, cal_tmp: str, staged: dict, exact: bool = False, settings_file: str | None = None,
                 files: Iterable[tuple[str, Callable[[], None]]] = ()) -> None:
        """settings_file: settings.json genau durch diese Datei ersetzen statt durch staged (Zurückspielen).
        files: weitere Dateien im Datenverzeichnis als (Ziel, Funktion, die sie in einem Zug einsetzt)."""
        self.cal_tmp, self.staged, self.exact, self.settings_file = cal_tmp, staged, exact, settings_file
        self.files = list(files)
        self.ident = 1 + secrets.randbelow(2 ** 31 - 1)
        self.done: list[tuple[str, str | None]] = []   # (Ziel, Kopie des alten Stands)
        self.copies: list[str] = []
        self.result: dict = {}

    def __call__(self) -> Callable[[], None]:
        import autocal
        # settings.json zuletzt, samt ihrer Kopie .bak: Zurück geht es in umgekehrter Reihenfolge, also mit Zugang und
        # Geheimnissen zuerst.
        steps = [*((dest, install, settings._LOCK) for dest, install in self.files),
                 (autocal.path(), self._autocal, autocal._LOCK),
                 (settings.good_copy_file(), lambda: None, settings._LOCK),
                 (settings.SETTINGS_FILE, self._settings, settings._LOCK)]
        try:
            store.connect().execute(f"PRAGMA user_version = {self.ident}")
            with settings._LOCK:
                for dest, install, lock in steps:
                    # Kopie und Austausch in einem Sperrbereich: Eine Änderung dazwischen fehlte sonst nach undo().
                    with lock:
                        old = _keep_old(dest)
                        if old:
                            self.copies.append(old)
                        self.done.append((dest, old))   # vor dem Einsetzen: Es kann auch danach noch scheitern
                        self._note()
                        install()
            _sync_dir(settings.DATA_DIR)
        except BaseException:
            try:
                self.undo()
            except Exception as exc:
                raise _AfterCommit() from exc
            raise
        return self.undo

    def _note(self) -> None:
        rows = [[os.path.basename(dest), os.path.basename(old) if old else None] for dest, old in self.done]
        settings._write_private(_swap_path(), json.dumps({"id": self.ident, "files": rows}).encode("utf-8"), OLD_PREFIX)
        _sync_dir(settings.DATA_DIR)

    def _autocal(self) -> None:
        import autocal
        with autocal._LOCK:
            os.replace(self.cal_tmp, autocal.path())

    def _settings(self) -> None:
        # Seit der Vorschau kann jemand die Stufe des Autopiloten geändert haben (hier unter settings._LOCK).
        if self.settings_file is not None:
            settings.put_back(self.settings_file)
            return
        notes = [] if self.exact else cap_autopilot(self.staged["values"])
        self.result = {**settings.commit_replace(self.staged), "notes": notes}

    def undo(self) -> None:
        """Alte Dateien zurück, nur durch Umbenennen und Löschen (braucht keinen Platz). Scheitert eine, kommen die
        übrigen trotzdem zurück; der erste Fehler folgt am Ende."""
        import autocal
        failed: Exception | None = None
        while self.done:
            dest, old = self.done.pop()
            try:
                with autocal._LOCK if dest == autocal.path() else settings._LOCK:
                    if dest == settings.SETTINGS_FILE:
                        settings.put_back(old) if old else settings.forget_file()
                    elif old is None:
                        with contextlib.suppress(FileNotFoundError):
                            os.unlink(dest)
                    else:
                        os.replace(old, dest)
            except Exception as exc:  # noqa: BLE001
                failed = failed or exc
        _sync_dir(settings.DATA_DIR)
        if failed is not None:
            raise failed

    def cleanup(self) -> None:
        for path in (_swap_path(), *self.copies):
            with contextlib.suppress(OSError):
                os.unlink(path)
        _sync_dir(settings.DATA_DIR)


def _swap_path() -> str:
    return os.path.join(settings.DATA_DIR, SWAP_FILE)


def recover() -> bool:
    """Beim Start, bevor jemand Einstellungen liest: einen abgebrochenen Austausch zu Ende bringen und Reste löschen.
    True, wenn alte Dateien zurückkamen (dann müssen die Dienste neu laden)."""
    back = False
    try:
        try:
            with open(_swap_path(), encoding="utf-8") as handle:
                note = json.loads(handle.read(MIB))
        except FileNotFoundError:
            note = None
        try:
            arrived = not note or store.query("PRAGMA user_version")[0][0] == note["id"]
        except sqlite3.Error as exc:
            # Jetzt entscheiden, nicht beim nächsten Start: Bis dahin Gespeichertes ginge sonst verloren.
            print(f"[backup] Ein Wiederherstellen brach mitten im Austausch ab, die Datenbank ist nicht lesbar "
                  f"({type(exc).__name__}). Die jetzigen Dateien bleiben.", flush=True)
            arrived = True
        if not arrived:
            for name, copy in reversed(note["files"]):
                path = os.path.join(settings.DATA_DIR, os.path.basename(name))
                if copy is None:
                    with contextlib.suppress(FileNotFoundError):
                        os.unlink(path)
                else:
                    with contextlib.suppress(FileNotFoundError):   # schon zurück
                        os.replace(os.path.join(settings.DATA_DIR, os.path.basename(copy)), path)
            settings._CACHE.update(mtime=None, data=None, error=None)
            back = True
            print("[backup] Ein Wiederherstellen brach mitten im Austausch ab. Es gilt wieder der Stand davor.", flush=True)
        _sync_dir(settings.DATA_DIR)
        for name in os.listdir(settings.DATA_DIR) if os.path.isdir(settings.DATA_DIR) else ():
            path = os.path.join(settings.DATA_DIR, name)
            if (name == SWAP_FILE or name.startswith(_LEFTOVERS)) and stat.S_ISREG(os.lstat(path).st_mode):
                os.unlink(path)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        print(f"[backup] Aufräumen nach einem abgebrochenen Austausch: {type(exc).__name__}", flush=True)
    return back


class Extra:
    """Was ein Umzug zusätzlich mitbringt (umzug.py). Ohne extra bleibt jede Wiederherstellung, wie sie war.

    values: alle zu speichernden Einstellungen samt Geheimnissen – die hier gespeicherten gelten dann nicht weiter.
    auth: Zugang (user, hash) oder None. channels: vollständige Zeilen für notify_channels.
    tables(conn): ersetzt weitere Tabellen in der Transaktion und gibt zurück, was genau die alten Zeilen
    wieder einsetzt. files(): weitere Dateien im Datenverzeichnis als (Ziel, Funktion, die sie einsetzt)."""

    values: dict[str, Any] = {}
    auth: dict | None = None
    channels: list[dict] = []

    def tables(self, conn: sqlite3.Connection) -> Callable[[sqlite3.Connection], None]:
        raise NotImplementedError

    def files(self) -> list[tuple[str, Callable[[], None]]]:
        raise NotImplementedError


def _read_or_none(path: str) -> bytes | None:
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def _put_file(path: str, data: bytes | None) -> None:
    """Festgehaltenen Inhalt wieder einsetzen; None = es gab die Datei nicht."""
    if data is None:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
    else:
        settings._write_private(path, data, ".umzug-")


def _install_extra(parts: str, created: float, autocal_state: dict, keep: dict, extra: Extra) -> tuple[dict, dict]:
    """Wie _install, mit allem aus extra in derselben Transaktion. keep bekommt den alten Stand für _rollback_extra."""
    import autocal
    staged = settings.stage_replace(extra.values, auth=extra.auth)
    cal_tmp = _autocal_tmp()
    files = extra.files()
    swap = _FileSwap(cal_tmp, staged, files=files)

    def tables(conn: sqlite3.Connection) -> None:
        keep["tables"] = extra.tables(conn)

    def before_commit() -> Callable[[], None]:
        with settings._LOCK:   # samt Geheimnissen und Zugang, in einem Sperrbereich mit dem Austausch
            keep["settings"] = _read_or_none(settings.SETTINGS_FILE)
            keep["files"] = [(dest, _read_or_none(dest)) for dest, _install in files]
            return swap()

    try:
        autocal.save(autocal_state, cal_tmp)
        with autocal._LOCK:   # Reihenfolge der Sperren: siehe _install
            counts = restore_database(os.path.join(parts, DB_PART), created, _on_commit, before_commit=before_commit,
                                      keep=keep, channels=extra.channels, tables=tables)
    finally:
        settings.discard_staged(staged)
        with contextlib.suppress(OSError):
            os.unlink(cal_tmp)
        swap.cleanup()
    return counts, swap.result


def _old_settings_file(keep: dict) -> str | None:
    """Die festgehaltene settings.json als Datei neben der echten – für den Austausch in einem Zug."""
    if keep.get("settings") is None:
        return None
    fd, path = tempfile.mkstemp(dir=os.path.dirname(settings.SETTINGS_FILE) or ".", prefix=".alt-wiederherstellen-")
    with os.fdopen(fd, "wb") as handle:
        handle.write(keep["settings"])
    return path


def _install(parts: str, created: float, settings_plan: dict, autocal_state: dict, keep: dict | None = None,
             channels: list[dict] | None = None, exact: bool = False, extra: Extra | None = None,
             old: dict | None = None) -> tuple[dict, dict]:
    """Alles oder nichts: Einstellungen und Kalibrierung zuerst als geprüfte temporäre Dateien schreiben,
    dann in EINER Datenbank-Transaktion die Tabellen tauschen und direkt vor dem COMMIT die Dateien per
    os.replace einsetzen (bei einem Fehler davor oder beim COMMIT kommen die alten Dateien zurück).
    Jeder Fehler vor dem COMMIT lässt alles, wie es war; ein Fehler danach wirft _AfterCommit.
    extra: Umzug (siehe Extra). old: beim Zurückspielen nach einem Umzug der dort festgehaltene Stand (keep)."""
    import autocal
    if extra is not None:
        return _install_extra(parts, created, autocal_state, keep if keep is not None else {}, extra)
    old = old or {}
    staged = settings.stage_replace(settings_plan["values"], keep=SECRET_SETTINGS if exact else SECRET_SETTINGS | KEPT_SETTINGS)
    cal_tmp = _autocal_tmp()
    old_file = None
    try:
        old_file = _old_settings_file(old)
        swap = _FileSwap(cal_tmp, staged, exact, old_file,
                         [(dest, functools.partial(_put_file, dest, data)) for dest, data in old.get("files", ())])
    except BaseException:
        settings.discard_staged(staged)
        raise
    try:
        autocal.save(autocal_state, cal_tmp)
        # Sperren in derselben Reihenfolge wie autocal.tick (autocal._LOCK, darin store.lock über events.emit):
        # _FileSwap setzt autocal.json unter store.lock ein – ohne die äußere Sperre hier drohte ein Deadlock.
        with autocal._LOCK:
            counts = restore_database(os.path.join(parts, DB_PART), created, _on_commit, before_commit=swap,
                                      keep=keep, channels=channels, exact=exact, tables=old.get("tables"))
    finally:
        settings.discard_staged(staged)
        for path in (cal_tmp, old_file):
            if path:
                with contextlib.suppress(OSError):
                    os.unlink(path)
        swap.cleanup()
    return counts, swap.result


def _channels_now() -> list[dict] | None:
    try:
        with store.lock():
            return _channel_rows(store.connect())
    except sqlite3.Error:
        return None


def _rollback(before: str, channels: list[dict] | None, old: dict | None = None) -> bool:
    """Den eben automatisch gesicherten Stand zurückspielen (nach einem Fehler nach dem COMMIT). Die Kanäle
    kommen aus den vor dem Austausch festgehaltenen Zeilen (mit Tokens, Themen, Adressen, Ein/Aus) – die
    automatische Sicherung enthält keine Geheimnisse. Gibt zurück, ob die Kanäle danach genau wie vorher sind.
    old: nach einem Umzug dazu die alte settings.json (Geheimnisse, Zugang), Zusatztabellen und Dateien."""
    path = stored_path(before)
    if path is None:
        raise RestoreError("automatische Sicherung fehlt")
    os.makedirs(staging_root(), mode=0o700, exist_ok=True)
    with _PENDING_LOCK:
        workdir = tempfile.mkdtemp(prefix="zurueck-", dir=staging_root())
        _ACTIVE.add(os.path.basename(workdir))
    try:
        hashes = unpack(path, workdir, own=True)
        info = check_manifest(_read_json(os.path.join(workdir, MANIFEST), "manifest.json"), hashes, workdir)
        check_dump(os.path.join(workdir, DB_PART), info["dump"])
        plan = _settings_plan(_read_json(os.path.join(workdir, SETTINGS_PART), "einstellungen.json"), own=True)
        cal = _autocal_plan(_read_json(os.path.join(workdir, AUTOCAL_PART), "kalibrierung.json"))
        _install(workdir, info["created"], plan, cal["state"], channels=channels, exact=True, old=old)
        if old and "settings" in old and old["settings"] is None:   # vorher gab es keine settings.json
            settings.forget_file()
    finally:
        with _PENDING_LOCK:
            _ACTIVE.discard(os.path.basename(workdir))
            shutil.rmtree(workdir, ignore_errors=True)
        _after_restore()
    return channels is not None and _channels_now() == channels


def pending_plan(token: str) -> dict | None:
    """Geprüfte Einstellungen eines wartenden Uploads (umzug.py ergänzt sie) – None, wenn er abgelaufen ist."""
    cleanup_staging()
    with _PENDING_LOCK:
        entry = _PENDING.get(token)
        return entry["settings"] if entry else None


def apply(token: Any, version: str = "", emit: Callable | None = None, extra: Extra | None = None) -> dict:
    """Übernimmt eine geprüfte Sicherung. Vorher: Sicherung des jetzigen Stands ins Datenverzeichnis.
    extra: was ein Umzug zusätzlich mitbringt (dann ohne die Hinweise „neu eingeben“).
    Fehlertexte für die Oberfläche sind fest formuliert; Einzelheiten stehen nur im Log."""
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        raise RestoreError("Keine gültige Vorschau. Wähl die Sicherung noch einmal aus.")
    with _APPLY_LOCK:
        cleanup_staging()
        with _PENDING_LOCK:
            entry = _PENDING.pop(token, None)
            if entry is not None:
                _ACTIVE.add(os.path.basename(entry["dir"]))
        if entry is None:
            raise RestoreError("Die Vorschau ist abgelaufen oder schon übernommen. Wähl die Sicherung "
                               "noch einmal aus.")
        plan = entry["settings"]
        created = entry["info"]["created"]
        try:
            try:
                before = save_local(AUTO_PREFIX, KEEP_AUTO, version)
            except Exception as exc:
                _log("Sicherung vor dem Wiederherstellen fehlgeschlagen", exc)
                raise RestoreError("Nichts wurde überschrieben: Der jetzige Stand ließ sich nicht sichern. "
                                   "Details im Log.") from None
            keep: dict = {}
            try:
                counts, result = _install(entry["parts"], created, plan, entry["autocal"]["state"], keep=keep,
                                          extra=extra)
            except _AfterCommit as exc:
                _log("Fehler nach dem Austausch der Datenbank", exc.__cause__ or exc)
                try:
                    same = _rollback(before, keep.get("channels"), keep if extra is not None else None)
                except Exception as again:  # noqa: BLE001
                    _log("Zurückspielen der automatischen Sicherung fehlgeschlagen", again)
                    raise RestoreError(
                        "Die Sicherung ließ sich nur teilweise übernehmen, der vorherige Stand nicht automatisch "
                        f"wiederherstellen. Er liegt als „{before}“ im Ordner „sicherungen“. Lade ihn "
                        "unter „Gespeicherte Sicherungen“ herunter und spiele ihn wieder ein. Details im Log.").after("partial", before) from None
                if not same:
                    raise RestoreError(
                        "Die Sicherung ließ sich nicht vollständig übernehmen (Details im Log). Es gilt wieder der "
                        "vorherige Stand, nur die Benachrichtigungskanäle sind "
                        "nicht vollständig. Prüfe dort Tokens, Themen und Adressen.").after("channels", before) from None
                raise RestoreError("Die Sicherung ließ sich nicht vollständig übernehmen (Details im Log). "
                                   "Der vorherige Stand ist wiederhergestellt, es gilt "
                                   "alles wie vorher.").after("restored", before) from None
            except RestoreError:
                raise
            except Exception as exc:
                _log("Wiederherstellen fehlgeschlagen, nichts geändert", exc)
                raise RestoreError("Die Sicherung ließ sich nicht übernehmen (Details im Log). Nichts wurde "
                                   f"geändert. Dein Stand ist zusätzlich gesichert als {before}.") \
                    from None
        finally:
            with _PENDING_LOCK:
                _ACTIVE.discard(os.path.basename(entry["dir"]))
                shutil.rmtree(entry["dir"], ignore_errors=True)
            _after_restore()
        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(created))
        if emit is not None:
            emit("settings", "info", f"Wiederhergestellt aus Sicherung vom {when}",
                 {"created": created, "rows": counts, "before": before,
                  "settings_changed": len(result.get("changed") or []), "restart": bool(result.get("restart"))})
        if extra is not None:
            return {"ok": True, "created": created, "rows": counts, "before": before,
                    "changed": result.get("changed") or [], "restart": bool(result.get("restart")),
                    "notes": result.get("notes", [])}
        preview = entry["preview"]
        reenter = [f"Einstellung „{item['label']}“" for item in plan["reenter"]]
        reenter += [f"Kanal „{item['name']}“: {item['what']}" for item in preview["channels"]["reenter"]]
        if _peers_note():
            reenter.append(PEERS_REENTER)
        if _pings_note():
            reenter.append(PINGS_REENTER)
        if _own_devices_note():
            reenter.append(OWN_DEVICES_REENTER)
        return {"ok": True, "created": created, "rows": counts, "before": before,
                "changed": result.get("changed") or [], "restart": bool(result.get("restart")),
                "reenter": reenter, "notes": [*plan["notes"], *result.get("notes", [])]}
