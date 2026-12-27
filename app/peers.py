"""Verbund eigener Instanzen (1.14): andere EIGENE ntp-gui-Instanzen eintragen und ihren Kurzzustand zeigen.

Wer mehrere Zeitserver betreibt (zu Hause, im Ferienhaus, im Verein), kann sie sich gegenseitig zeigen lassen.
Das Prinzip ist bewusst einfach und bleibt in deiner Hand:

* Pull, selbst gehostet, opt-in: Auf der Gegenstelle legst du einen API-Schlüssel mit Recht „summary“ an und
  trägst ihn hier mit Name und Dashboard-Adresse ein (Meine Server). Es gibt keinen zentralen Dienst,
  keine automatische Entdeckung und keinen Server des Projekts – nur Verbindungen zwischen deinen Instanzen.
* Ohne Eintrag passiert nichts: kein Thread, keine DNS-Abfrage, keine Verbindung (tests/test_peers.py mit
  Socket-Attrappe). Der Abfrage-Thread startet mit dem ersten Eintrag und endet mit dem letzten.
* Je Gegenstelle alle INTERVAL Sekunden, gestaffelt: ``GET <Adresse>/api/v1/summary`` (egress-Zweck
  „federation“, leere Feldliste – hinaus geht nur der Schlüssel der Gegenstelle im Authorization-Kopf).
* Zielschutz wie bei den Benachrichtigungen: Prüfung der Adresse NACH der Namensauflösung (netguard,
  OUTBOUND_TARGETS – Standard lan, Loopback nur mit „loopback“, Link-local und Metadaten-Dienste nie), keine
  Weiterleitungen, keine Proxys aus der Umgebung, Gesamtfrist TIMEOUT, Antwort höchstens MAX_RESPONSE Byte.
  Über http:// geht der Schlüssel nur an Adressen im eigenen Netz (privat, VPN wie WireGuard/Tailscale);
  sonst ist https:// Pflicht.
* Die Antwort muss genau das Schema von summary.py haben (schema_version 1, feste Werte für Urteil und Zustand,
  Zahlen in festen Bereichen); jeder Text läuft durch textsafe. Sonst: „Gegenstelle liefert ungültige Daten“.
* Der Schlüssel ist ein Geheimnis wie ein Kanal-Token: nie in einer Antwort der API (nur „gesetzt“), nie in
  der Sicherung (eigene Tabelle federation_peers, nicht auf der Allowlist von backup.py), im Diagnosepaket nur
  „gesetzt“, nie im Ereignisprotokoll. Ändert sich das Ziel (Schema, Host, Port), muss er neu eingegeben werden.
* Gegenmessung: Hat die Gegenstelle gerade gültig geantwortet, folgt im selben Takt EINE NTP-Abfrage an Port 123
  ihres Hosts (clientinfo.ntp_query) – dieselbe netguard-Prüfung nach der Namensauflösung, aktiv gemessen wird
  aber nur eine Adresse im eigenen Netz (privat, VPN; mit OUTBOUND_TARGETS=loopback auch der Rechner selbst),
  nie eine öffentliche. chrony.conf bleibt unberührt. Ergebnis: „Abweichung zu mir“ mit Verlauf über 24 h (nur
  im Arbeitsspeicher) und Toleranzband je Gegenstelle (Standard 1 ms).
  Das Paket geht über egress.federation_ntp_target (Zweck „federation“, keine Nutzdaten) an genau die
  aufgelöste Adresse. Ist beim Eintrag eine eigene NTP-Adresse gesetzt (Reverse Proxy), geht es dorthin.
  Versätze bis MAX_OFFSET gelten als Messwert (auch eine Uhr Tage daneben); eine Antwort ohne gültige Zeit
  (Stratum 0, nicht synchron) zählt wie ein Wert über der Toleranz.
* Ereignisse der Art „peer“: nach CONFIRM Fehlschlägen in Folge „nicht erreichbar“, „lehnt den Schlüssel ab“
  oder „antwortet nicht wie erwartet“ (jeder Fehler, wie ntpgui_federation_peer_up=0), „Abweichung über
  Toleranz“ bzw. „Gegenmessung ohne gültige Zeit“ nach CONFIRM Messungen in Folge (eine Runde ohne Messung
  unterbricht die Folge), jeweils mit genau einem „wieder …“. Fester Betreff je Eintrag und Art; in
  Titel, Benachrichtigung und Metrik-Label steht nur das Pseudonym p1 … p16 – nie Name, Adresse oder IP.
* NTS-Gegenprüfung (nts_check, je Eintrag, Standard aus): höchstens alle NTS_INTERVAL Sekunden prüft ntscheck NTS und
  Zertifikat an derselben Adresse wie die Gegenmessung, auch erst nach einer gültigen Antwort des Dashboards und nur mit
  gestellter eigener Uhr. Ereignis mit Betreff „<id>:nts“: eines je Vorfall, ein weiteres nur, wenn sich der Grund ändert,
  danach ein „behoben“. Ein Verbindungsfehler zählt erst nach CONFIRM Prüfungen.
* Einstellungen vergleichen (peercompare.py) holt nur auf Klick eine zweite Antwort, nie dieser Poller.
* Gesamtbild (group_state): Wie viele Server sind bereit, und wer bleibt, wenn einer ausfällt? Nur aus dem
  Arbeitsspeicher und nur in GET /api/peers – nie in Metriken, MQTT, Bericht, Diagnose oder Sicherung.
"""

from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

import clientinfo
import egress
import netguard
import notify
import ntscheck
import numfmt
import settings
import sharedtime
import store
import summary
import textsafe

MAX_PEERS = 16
INTERVAL = 60.0               # s je Gegenstelle
TIMEOUT = 5.0                 # s für alles: Namensauflösung, Verbindung, TLS, Antwort
MAX_RESPONSE = 64 * 1024      # Byte – mehr ist keine Kurzantwort
TICK = 1.0
QUICK_GAP = 10.0              # s: Sofortabfragen nach dem Speichern höchstens so oft (je Instanz, kein Scanner)
BACKOFF_AFTER = 3             # so viele Fehler hintereinander, dann seltener abfragen …
BACKOFF_MAX = 300.0           # … bis höchstens alle 5 min
MAX_KEYS_IN_ANSWER = 32
# Gegenmessung (NTP an Port 123 der Gegenstelle, im selben Takt wie der Kurzzustand)
DEFAULT_TOLERANCE_MS = 1.0
TOLERANCE_MIN = 0.01          # ms
TOLERANCE_MAX = 10000.0       # ms
_TOLERANCE_TEXT = (f"Toleranz: Zahl in Millisekunden von {numfmt.number(TOLERANCE_MIN, 2, group=False)} bis "
                   f"{numfmt.number(TOLERANCE_MAX, 0, group=False)} "
                   f"(leer = {numfmt.number(DEFAULT_TOLERANCE_MS, 2, group=False)} ms)")
CONFIRM = 2                   # so oft hintereinander, bevor ein Wechsel als Ereignis zählt (wie statewatch)
HISTORY_SECONDS = 24 * 3600   # Verlauf der Abweichung: nur im Arbeitsspeicher, 24 h (Alter nach der monotonen Uhr)
MAX_OFFSET = float(2 ** 31)   # s: größere Versätze sind keine Uhr, sondern ein kaputtes Paket (eine NTP-Ära ≈ 136 J.)
HISTORY_MAX = 4000            # Punkte je Gegenstelle höchstens (Sofortabfragen nach dem Speichern eingerechnet)
HISTORY_POINTS = 240          # höchstens so viele Punkte je Gegenstelle in der Antwort (Sparkline)
NTS_INTERVAL = 3600.0         # s: NTS-Gegenprüfung je Eintrag höchstens so oft
NTP_PORT = 123
NTP_PORT_ENV = "NTPGUI_PEER_NTP_PORT"  # nur für Tests und Rundgänge (Fake-NTP-Server); im Betrieb immer 123
NTS_PORT_ENV = "NTPGUI_PEER_NTS_PORT"  # ebenso, sonst immer 4460
INVALID_TEXT = "Gegenstelle liefert ungültige Daten"
# Vor dem ersten erfolgreichen Kontakt ein Text für 404, andere HTTP-Status, Weiterleitung und ungültige Daten:
# So verrät ein frisch eingetragenes Ziel nicht genauer, welcher Dienst dort läuft.
FOREIGN_TEXT = ("Gegenstelle antwortet nicht wie ntp-gui ab Version 1.14. Prüfe Adresse und Port des "
                "Dashboards")
_KEY_PREFIX = "Gegenstelle lehnt den Schlüssel ab"
_DATA_PREFIXES = (INVALID_TEXT, "Gegenstelle kennt", "Gegenstelle antwortet mit HTTP", "Weiterleitung abgelehnt")

_ID_RE = re.compile(r"^[a-f0-9]{10}$")
_NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")
_KEY_RE = re.compile(r"^ntpg_[A-Za-z0-9_-]{32}$")
_VERSION_RE = re.compile(r"^[0-9A-Za-z.+_-]{1,32}$")
_HOST_RE = re.compile(r"^(?=.{1,253}$)[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")

_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS federation_peers (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        url TEXT NOT NULL,
        key TEXT NOT NULL,
        created REAL NOT NULL,
        updated REAL NOT NULL
    );
    """,
    # 1.14 Gegenmessung: Toleranz je Gegenstelle (ms) und fester Platz 1–16 für das Pseudonym p1 … p16
    # (Metriken, Ereignisse, Benachrichtigungen – nie Name oder Adresse).
    """
    ALTER TABLE federation_peers ADD COLUMN tolerance_ms REAL;
    ALTER TABLE federation_peers ADD COLUMN slot INTEGER;
    """,
    # NTP-Adresse, falls sie nicht die des Dashboards ist (Reverse Proxy, eigene Adresse für den Zeitserver).
    """
    ALTER TABLE federation_peers ADD COLUMN ntp_address TEXT NOT NULL DEFAULT '';
    """,
    # NTS-Gegenprüfung: Schalter (Standard aus) und Name im Zertifikat, falls er nicht der des Dashboards ist.
    """
    ALTER TABLE federation_peers ADD COLUMN nts_check INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE federation_peers ADD COLUMN nts_name TEXT NOT NULL DEFAULT '';
    """,
]
_READY: dict[str, Any] = {"db": None}
_DB_LOCK = threading.Lock()


class PeerError(ValueError):
    """Eingabe ungültig (→ HTTP 422) – kurzer deutscher Text ohne Schlüssel. code: Fehlercode der Antwort
    (PEER_INVALID, bei einem gesperrten Ziel NETGUARD_BLOCKED)."""

    def __init__(self, message: str = "", code: str = "PEER_INVALID"):
        super().__init__(message)
        self.code = code


class FetchError(Exception):
    """Abfrage gescheitert – kurzer deutscher Text ohne Adresse und Schlüssel. kind: Art, wenn die Stelle sie kennt
    (sonst error_kind(Text)); „scope“ = dem Schlüssel fehlt das Recht."""

    def __init__(self, message: str = "", kind: str | None = None):
        super().__init__(message)
        self.kind = kind


def _ensure() -> None:
    db = store.path()
    if _READY["db"] != db:
        store.migrate("peers", _SCHEMA)
        _fill_slots()
        _READY["db"] = db


def _fill_slots() -> None:
    """Einträgen ohne Platz (vor der Gegenmessung angelegt) den kleinsten freien Platz geben."""
    rows = store.query("SELECT id, slot FROM federation_peers ORDER BY created, id")
    used = {int(slot) for _pid, slot in rows if isinstance(slot, int)}
    for peer_id, slot in rows:
        if isinstance(slot, int):
            continue
        free = _free_slot(used)
        used.add(free)
        store.execute("UPDATE federation_peers SET slot=? WHERE id=?", (free, peer_id))


def _free_slot(used: set) -> int:
    return next(n for n in range(1, MAX_PEERS + len(used) + 2) if n not in used)


def alias(peer: dict) -> str:
    """Pseudonym einer Gegenstelle: p1 … p16 – fest je Eintrag, sagt nichts über Name oder Adresse."""
    slot = peer.get("slot")
    return f"p{slot}" if isinstance(slot, int) and not isinstance(slot, bool) and slot > 0 else "p?"


# ---------------------------------------------------------------------------
# Eingaben prüfen
# ---------------------------------------------------------------------------

def _blocked(host: str, env: dict | None = None) -> str | None:
    """Gesperrtes Ziel schon in der Adresse (IP in jeder Schreibweise oder localhost)? Klartext-Grund."""
    target = netguard.literal(host)
    if target is None and (host == "localhost" or host.endswith(".localhost")):
        target = ipaddress.ip_address("127.0.0.1")
    if target is None:
        return None
    why = netguard.reason(target, "notify", env)
    if why is None:
        return None
    hint = (" Läuft der andere Server auf demselben Rechner, setze OUTBOUND_TARGETS=loopback in der Compose-Datei."
            if netguard.unwrap(target).is_loopback else "")
    return f"Dieses Ziel ist gesperrt ({why}).{hint}"


def validate_url(text: Any, env: dict | None = None) -> str:
    """Dashboard-Adresse der Gegenstelle: http(s)://Host[:Port][/Präfix] – ohne Abfrage, Fragment, Zugangsdaten."""
    url = str(text if text is not None else "").strip()
    if not settings.http_url_ok(url, max_len=300):
        raise PeerError("Adresse: http:// oder https:// mit Name oder IP, ohne Leerzeichen und ohne "
                        "Benutzer/Passwort, z. B. http://192.168.1.20:8080 oder https://zeit.example.org")
    parts = urllib.parse.urlsplit(url)
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise PeerError("Adresse: nur die Adresse des Dashboards, ohne ?… und #…")
    scheme, host, _port = notify._origin(url)
    blocked = _blocked(host, env)
    if blocked:
        raise PeerError(f"Adresse: {blocked}", code="NETGUARD_BLOCKED")
    # IP-Adressen lassen sich schon hier prüfen. Namen (zeit.fritz.box, MagicDNS *.ts.net …) prüft die Abfrage
    # nach der Namensauflösung: Zeigt der Name nicht ins eigene Netz, geht der Schlüssel nicht hinaus.
    if scheme == "http" and netguard.literal(host) is not None and not notify.local_host(host):
        raise PeerError("Über http:// geht der Schlüssel nur an Adressen im eigenen Netz (privat oder VPN wie "
                        "WireGuard/Tailscale). Für eine öffentliche Adresse nimm https://.")
    path = parts.path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, parts.netloc, path, "", ""))


def validate(data: Any, existing: dict | None = None, env: dict | None = None) -> dict:
    """Eingabe aus dem Dashboard → gespeicherte Felder. key fehlt/None → bisherigen behalten (nur bei gleichem
    Ziel: Schema, Host, Port); sonst neu. Ein leerer Schlüssel ist nicht erlaubt – ohne geht keine Abfrage."""
    if not isinstance(data, dict):
        raise PeerError("JSON-Objekt erwartet")
    base = dict(existing or {})
    name = " ".join(str(data.get("name", base.get("name", "")) or "").split())
    if not _NAME_RE.match(name):
        raise PeerError("Name: 1 bis 64 Zeichen, ohne Steuerzeichen")
    raw_url = data.get("url")
    url = validate_url(raw_url if raw_url not in (None, "") else base.get("url", ""), env)
    key = data.get("key")
    if key is None or (isinstance(key, str) and not key.strip() and base.get("key")):
        key = str(base.get("key") or "")
        if not key:
            raise PeerError("Schlüssel: Trage den API-Schlüssel des anderen Servers ein (Recht „nur Status für meine Server“)")
        if notify._origin(url) != notify._origin(str(base.get("url") or "")):
            # Sonst ließe sich das Ziel auf einen fremden Server umbiegen, der den gespeicherten Schlüssel bekäme.
            raise PeerError("Die Adresse hat sich geändert. Bitte den Schlüssel neu eingeben: "
                            "Der gespeicherte geht nicht an ein neues Ziel.")
    key = str(key).strip()
    if not _KEY_RE.match(key):
        raise PeerError("Schlüssel: Form ntpg_…. Lege ihn auf dem anderen Server an, mit Recht „nur Status für meine Server“ ("
                        "Einstellungen → Dashboard & Zugang → API-Schlüssel)")
    tolerance = validate_tolerance(data.get("tolerance_ms", base.get("tolerance_ms")))
    return {"name": name, "url": url, "key": key, "tolerance_ms": tolerance}


def validate_tolerance(value: Any) -> float:
    """Toleranzband der Gegenmessung in ms: leer → Standard (1 ms), sonst TOLERANCE_MIN … TOLERANCE_MAX."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return DEFAULT_TOLERANCE_MS
    if isinstance(value, bool):
        raise PeerError(_TOLERANCE_TEXT)
    try:
        number = float(str(value).strip().replace(",", ".")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        raise PeerError(_TOLERANCE_TEXT) from None
    if not math.isfinite(number) or not TOLERANCE_MIN <= number <= TOLERANCE_MAX:
        raise PeerError(_TOLERANCE_TEXT)
    return round(number, 3)


def validate_ntp_address(value: Any, env: dict | None = None) -> str:
    """NTP-Adresse der Gegenstelle: leer oder eine feste IP-Adresse im eigenen Netz oder VPN."""
    text = str(value if value is not None else "").strip()
    if not text:
        return ""
    ip, clean = netguard.parse(text), sharedtime.address(text)
    if ip is None or clean is None:
        raise PeerError("NTP-Adresse: eine feste IP-Adresse, z. B. 192.168.1.20 (leer = wie das Dashboard)")
    why = netguard.reason(ip, "notify", env)
    if why is not None:
        raise PeerError(f"NTP-Adresse: Dieses Ziel ist gesperrt ({why}).", code="NETGUARD_BLOCKED")
    if not netguard.local_address(ip) or _wrapped(ip):
        raise PeerError("NTP-Adresse: nur im eigenen Netz oder VPN")
    return clean


def _url_host(peer: dict) -> str:
    return (urllib.parse.urlsplit(str(peer.get("url") or "")).hostname or "").rstrip(".")


def nts_name_of(peer: dict) -> str:
    """Name, der im NTS-Zertifikat stehen muss: der eingetragene, sonst der aus der Dashboard-Adresse."""
    return peer.get("nts_name") or _url_host(peer)


def validate_nts(data: dict, existing: dict | None, url: str) -> tuple[bool, str]:
    """(Prüfung an?, Name im Zertifikat). Fehlende Felder behalten den bisherigen Wert."""
    base = existing or {}
    on = data.get("nts_check", bool(base.get("nts_check")))
    if not isinstance(on, bool):
        raise PeerError("NTS-Prüfung: true oder false erwartet")
    name = str(data.get("nts_name", base.get("nts_name")) or "").strip().rstrip(".").lower()
    ip = netguard.parse(name)
    if ip is not None:
        name = str(ip)
    elif name and not _HOST_RE.match(name):
        raise PeerError("Name im Zertifikat: ein Hostname wie zeit.example.org, ohne http:// und Port")
    if on and not name and netguard.literal(_url_host({"url": url})) is not None:
        raise PeerError("Name im Zertifikat: Trag ihn ein. Das Dashboard steht hier nur mit IP-Adresse")
    return on, name


def tolerance_of(peer: dict) -> float:
    value = peer.get("tolerance_ms")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) \
            and TOLERANCE_MIN <= value <= TOLERANCE_MAX:
        return float(value)
    return DEFAULT_TOLERANCE_MS


# ---------------------------------------------------------------------------
# Speicher
# ---------------------------------------------------------------------------

_COLUMNS = ("id", "name", "url", "key", "created", "updated", "tolerance_ms", "slot", "ntp_address", "nts_check",
            "nts_name")


def list_raw() -> list[dict]:
    """Alle Einträge MIT Schlüssel – nur für den Abfrage-Thread, nie für eine Antwort."""
    _ensure()
    rows = store.query("SELECT " + ", ".join(_COLUMNS) + " FROM federation_peers ORDER BY created, id")
    return [dict(zip(_COLUMNS, row)) for row in rows]


def list_addresses() -> list[dict]:
    """Nur Name, Adresse und Name im Zertifikat je Eintrag (ohne Schlüssel) – für die Filter von Diagnose und
    Benachrichtigungen."""
    return [{"name": p["name"], "url": p["url"], "nts_name": p.get("nts_name") or ""} for p in list_raw()]


def entry(peer_id: Any) -> dict | None:
    """Ein Eintrag MIT Schlüssel – nur für die Abfrage in peercompare."""
    peer_id = str(peer_id or "")
    return _get(peer_id) if _ID_RE.match(peer_id) else None


def client_entries() -> list[dict]:
    """Einträge für den Client-Konfigurator (ohne Schlüssel): Name, Adresse, NTP-Adresse und das Ergebnis der letzten
    NTP-Messung: „ok“, „off“ (Uhr mehr als sharedtime.MAX_OFFSET_SECONDS daneben) oder „none“ (keine gültige)."""
    out = []
    for peer in list_raw():
        age = poller().reply_of(peer["id"]).get("age_s")
        ntp = poller().status_of(peer["id"]).get("ntp") or {}
        offset = ntp.get("offset_s")
        if age is None or age > sharedtime.PARTNER_FRESH_SECONDS or ntp.get("error") or offset is None:
            state = "none"
        else:
            state = "ok" if abs(offset) <= sharedtime.MAX_OFFSET_SECONDS else "off"
        out.append({"name": peer["name"], "url": peer["url"], "ntp_address": peer.get("ntp_address") or "", "ntp": state})
    return out


def count() -> int:
    try:
        return len(list_raw())
    except Exception:  # noqa: BLE001
        return 0


def _get(peer_id: str) -> dict | None:
    return next((p for p in list_raw() if p["id"] == peer_id), None)


def _ntp_address_for(data: dict, existing: dict | None) -> str:
    """Neue oder bisherige NTP-Adresse; jede Adresse gehört zu genau einem Eintrag."""
    if "ntp_address" not in data:
        return str((existing or {}).get("ntp_address") or "")
    addr = validate_ntp_address(data.get("ntp_address"))
    if addr and any(p.get("ntp_address") == addr and p["id"] != (existing or {}).get("id") for p in list_raw()):
        raise PeerError("NTP-Adresse: Sie steht schon bei einem anderen Eintrag")
    return addr


def save_peer(data: Any) -> dict:
    """Anlegen (ohne id) oder ändern (mit id). Gibt den öffentlichen Eintrag zurück (ohne Schlüssel)."""
    if not isinstance(data, dict):
        raise PeerError("JSON-Objekt erwartet")
    with _DB_LOCK:
        peer_id = str(data.get("id") or "").strip()
        now = time.time()
        if peer_id:
            existing = _get(peer_id) if _ID_RE.match(peer_id) else None
            if existing is None:
                raise PeerError("Diesen Eintrag gibt es nicht (mehr)")
            clean = validate(data, existing)
            ntp_address = _ntp_address_for(data, existing)
            nts_check, nts_name = validate_nts(data, existing, clean["url"])
            with store.transaction() as conn:
                conn.execute("UPDATE federation_peers SET name=?, url=?, key=?, tolerance_ms=?, ntp_address=?, "
                             "nts_check=?, nts_name=?, updated=? WHERE id=?",
                             (clean["name"], clean["url"], clean["key"], clean["tolerance_ms"], ntp_address,
                              int(nts_check), nts_name, now, peer_id))
            retarget = (notify._origin(clean["url"]) != notify._origin(existing["url"])
                        or ntp_address != str(existing.get("ntp_address") or ""))
            title = "Meine Server: Eintrag geändert"
        else:
            if len(list_raw()) >= MAX_PEERS:
                raise PeerError(f"Höchstens {MAX_PEERS} Server")
            clean = validate(data)
            ntp_address = _ntp_address_for(data, None)
            nts_check, nts_name = validate_nts(data, None, clean["url"])
            peer_id = secrets.token_hex(5)
            slot = _free_slot({p["slot"] for p in list_raw() if isinstance(p.get("slot"), int)})
            with store.transaction() as conn:
                conn.execute("INSERT INTO federation_peers(id, name, url, key, created, updated, tolerance_ms, slot, "
                             "ntp_address, nts_check, nts_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (peer_id, clean["name"], clean["url"], clean["key"], now, now, clean["tolerance_ms"], slot,
                              ntp_address, int(nts_check), nts_name))
            retarget = True
            title = "Meine Server: Eintrag angelegt"
    _emit("settings", "info", f"{title}: {peer_id}", {"peer": peer_id})  # nur die Kennung, nie Adresse/Schlüssel
    notify._KNOWN["t"] = float("-inf")  # der Filter kennt Namen und Host sofort, nicht erst nach 10 min
    if retarget:
        poller().reset(peer_id)  # neues Ziel: Zustand, Verlauf und offene Meldungen gehören zum alten
    else:
        poller().retune(peer_id)  # nur Name/Toleranz/Schlüssel: Verlauf bleibt, Toleranz gilt ab der nächsten Messung
        renamed = nts_name != str((existing or {}).get("nts_name") or "")
        if renamed or not nts_check:
            poller().drop_nts(peer_id, forget=renamed)
    ensure_running()
    return public(_get(peer_id) or {"id": peer_id, **clean})


def delete_peer(peer_id: Any) -> bool:
    peer_id = str(peer_id or "")
    if not _ID_RE.match(peer_id):
        return False
    with _DB_LOCK:
        _ensure()
        removed = store.execute("DELETE FROM federation_peers WHERE id=?", (peer_id,))
    if removed:
        poller().forget(peer_id)
        _emit("settings", "info", f"Meine Server: Eintrag entfernt: {peer_id}", {"peer": peer_id})
    return bool(removed)


def public(peer: dict, status: dict | None = None) -> dict:
    """Eintrag für UI/API: Schlüssel nur als „gesetzt“."""
    return {"id": peer["id"], "name": peer["name"], "url": peer["url"], "key_set": bool(peer.get("key")),
            "alias": alias(peer), "tolerance_ms": tolerance_of(peer), "ntp_address": peer.get("ntp_address") or "",
            "nts_check": bool(peer.get("nts_check")), "nts_name": peer.get("nts_name") or "",
            "nts": poller().nts_of(peer["id"]) if peer.get("nts_check") else None,
            "time_address": _time_address(peer, poller().reply_of(peer["id"])),
            "status": status if status is not None else poller().status_of(peer["id"]),
            "history": poller().history_of(peer["id"])}


# ---------------------------------------------------------------------------
# Antwort der Gegenstelle prüfen
# ---------------------------------------------------------------------------

def _no_duplicates(pairs: list) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("doppelter Schlüssel")
        out[key] = value
    return out


def _reject_constant(_name: str):
    raise ValueError("NaN/Infinity")


def _int_or_none(value: Any, low: int, high: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError("Zahl außerhalb des Bereichs")
    return value


def _seconds_or_none(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Zahl erwartet")
    value = float(value)
    if not math.isfinite(value) or abs(value) >= 1e6:
        raise ValueError("Zahl außerhalb des Bereichs")
    return value


def _bool_or_none(value: Any) -> bool | None:
    if value is None or isinstance(value, bool):
        return value
    raise ValueError("Wahrheitswert erwartet")


def _choice_or_none(value: Any, allowed: tuple, required: bool = False) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or value not in allowed:
        raise ValueError("unbekannter Wert")
    return value


def parse_summary(raw: bytes) -> dict:
    """Antwort von GET /api/v1/summary → geprüfter Kurzzustand. Wirft FetchError(INVALID_TEXT …).

    Streng: JSON-Objekt ohne doppelte Schlüssel, schema_version genau summary.SCHEMA_VERSION, verdict und
    state aus den festen Listen, Zahlen in festen Bereichen, Texte begrenzt und durch textsafe. Unbekannte
    Felder fallen weg (höchstens MAX_KEYS_IN_ANSWER)."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_RESPONSE:
        raise FetchError(f"{INVALID_TEXT} (Antwort größer als {MAX_RESPONSE // 1024} KB)")
    try:
        data = json.loads(bytes(raw).decode("utf-8"), object_pairs_hook=_no_duplicates,
                          parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise FetchError(f"{INVALID_TEXT} (kein gültiges JSON)") from None
    if not isinstance(data, dict) or len(data) > MAX_KEYS_IN_ANSWER:
        raise FetchError(f"{INVALID_TEXT} (falsches Schema)")
    version = data.get("schema_version")
    if isinstance(version, bool) or version != summary.SCHEMA_VERSION:
        raise FetchError(f"{INVALID_TEXT} (falsches Schema)")
    try:
        verdict = _choice_or_none(data.get("verdict"), summary.VERDICTS, required=True)
        state = _choice_or_none(data.get("state"), summary.STATES, required=True)
        out: dict[str, Any] = {
            "schema_version": summary.SCHEMA_VERSION,
            "verdict": verdict,
            "state": state,
            "hints": _int_or_none(data.get("hints"), 0, 100000),
            "stratum": _int_or_none(data.get("stratum"), 1, 15),
            "offset_s": _seconds_or_none(data.get("offset_s")),
            "error_bound_s": _seconds_or_none(data.get("error_bound_s")),
            "reference": _choice_or_none(data.get("reference"), summary.REFERENCES),
            "gps_fix": _bool_or_none(data.get("gps_fix")),
            "holdover": _bool_or_none(data.get("holdover")),
            "generated": _int_or_none(data.get("generated"), 0, 2 ** 40),
            # Ältere Versionen nennen diese vier nicht: None = unbekannt.
            "ready": _bool_or_none(data.get("ready")),
            "own_source": _bool_or_none(data.get("own_source")),
            "place": _int_or_none(data.get("place"), 1, sharedtime.MAX_PLACE),
            "nts_own_ca": _bool_or_none(data.get("nts_own_ca")),
        }
        version_text = data.get("version")
        if version_text is not None and not isinstance(version_text, str):
            raise ValueError("Text erwartet")
        title = data.get("title")
        if title is not None and not isinstance(title, str):
            raise ValueError("Text erwartet")
    except ValueError:
        raise FetchError(f"{INVALID_TEXT} (falsches Schema)") from None
    version_text = textsafe.clean(version_text, 32) if version_text else ""
    out["version"] = version_text if _VERSION_RE.match(version_text) else None
    title = textsafe.clean(title, summary.TITLE_MAX) if title else ""
    out["title"] = title or None
    return out


# ---------------------------------------------------------------------------
# Abfrage
# ---------------------------------------------------------------------------

def _describe(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        code = exc.code
        if 300 <= code < 400:
            return f"Weiterleitung abgelehnt (HTTP {code}). Trage die Adresse des Dashboards direkt ein"
        if code in (401, 403):
            return (f"Gegenstelle lehnt den Schlüssel ab (HTTP {code}). Lege dort einen mit Recht "
                    "„nur Status für meine Server“ an und trage ihn hier ein")
        if code == 404:
            return "Gegenstelle kennt die Abfrage nicht (HTTP 404). Läuft dort ntp-gui ab Version 1.14?"
        return f"Gegenstelle antwortet mit HTTP {code}"
    text = notify._describe(exc)
    if text.startswith("Zeitüberschreitung"):
        return _timeout_text()
    return text


def _timeout_text(timeout: float | None = None) -> str:
    return f"Zeitüberschreitung ({int(TIMEOUT if timeout is None else timeout)} s)"


def _scope_missing(exc: urllib.error.HTTPError) -> bool:
    """403, weil dem Schlüssel das Recht fehlt (Code FORBIDDEN_SCOPE)? Liest höchstens 4 KB der Fehlerantwort."""
    if exc.code != 403:
        return False
    try:
        return json.loads(exc.read(4096)).get("code") == "FORBIDDEN_SCOPE"
    except Exception:  # noqa: BLE001 – keine Antwort von ntp-gui
        return False


def fetch(base_url: str, key: str, timeout: float = TIMEOUT, peer: dict | None = None) -> dict:
    """Kurzzustand einer Gegenstelle holen und prüfen. Wirft FetchError (kurz, deutsch, ohne Adresse/Schlüssel).
    peer: wird nach einer gültigen Antwort um „address“ ergänzt – die Adresse, mit der die Abfrage tatsächlich
    verbunden war (nach Auflösung und Zielprüfung). Die Gegenmessung misst genau dort (measure(address=…))."""
    try:
        url, headers = egress.federation_request(base_url, key)
    except egress.FederationRejected as exc:
        raise FetchError(str(exc)) from None
    body, connected = download(url, headers, timeout, MAX_RESPONSE)
    summary = parse_summary(body)
    if peer is not None:
        peer["address"] = connected
    return summary


def download(url: str, headers: dict, timeout: float, limit: int) -> tuple[bytes, str | None]:
    """Eine Anfrage an eine Gegenstelle (URL und Köpfe aus egress.federation_request) mit Zielprüfung und Gesamtfrist:
    (höchstens limit + 1 Byte der Antwort, verbundene Adresse). Wirft FetchError."""
    if not settings.http_url_ok(url, max_len=340):
        raise FetchError("Adresse ungültig")
    _scheme, host, _port = notify._origin(url)
    blocked = _blocked(host)
    if blocked:
        raise FetchError(blocked)
    # Der Schlüssel steht im Klartext im Kopf: über http:// nur an Adressen im eigenen Netz (nach der Auflösung).
    plain = urllib.parse.urlsplit(url).scheme == "http"
    deadline = notify._Deadline(timeout, local_only=plain)
    request = urllib.request.Request(url, headers=headers, method="GET")
    opener = notify._opener(deadline)
    opener.addheaders = []  # kein „Python-urllib/3.x“
    body = bytearray()
    try:
        with opener.open(request, timeout=timeout) as response:
            while len(body) <= limit and not deadline.fired:
                chunk = response.read(min(8192, limit + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
        if deadline.fired:
            raise FetchError(_timeout_text(timeout))
    except FetchError:
        raise
    except (notify.DeliveryError, urllib.error.URLError) as exc:
        reason = exc if isinstance(exc, notify.DeliveryError) else getattr(exc, "reason", None)
        if isinstance(exc, urllib.error.HTTPError):
            raise FetchError(_describe(exc), kind="scope" if _scope_missing(exc) else None) from None
        if not isinstance(reason, notify.DeliveryError):
            raise FetchError(_timeout_text(timeout) if deadline.fired else _describe(exc)) from None
        text = str(reason)
        if text.startswith("Token über http://"):
            text = ("Über http:// geht der Schlüssel nur ins eigene Netz. Dieser Name zeigt woandershin. "
                    "Nimm https://.")
        elif text.startswith("Weiterleitung abgelehnt"):
            text = text.replace("Zieladresse", "Adresse des Dashboards")
        raise FetchError(text) from None
    except Exception as exc:  # noqa: BLE001 – alles wird zu einer kurzen Meldung
        raise FetchError(_timeout_text(timeout) if deadline.fired else _describe(exc)) from None
    finally:
        deadline.close()
    return bytes(body), deadline.connected


# ---------------------------------------------------------------------------
# Gegenmessung: eine NTP-Abfrage an die Gegenstelle
# ---------------------------------------------------------------------------

class MeasureError(Exception):
    """Gegenmessung ohne Ergebnis – kurzer deutscher Text ohne Adresse."""


class UnsyncedError(MeasureError):
    """Die Gegenstelle antwortet per NTP, hat aber selbst keine gültige Zeit (Stratum 0, Kiss-o'-Death oder
    Schaltsekunden-Kennung 3 = nicht synchron). Zählt für das Abweichungsereignis wie eine Messung über der
    Toleranz – das ist der schwerste Fall, nicht „keine Messung“."""

UNSYNCED_TEXT = "Gegenstelle antwortet, hat aber selbst keine gültige Zeit"


def ntp_port(env: dict | None = None) -> int:
    env = os.environ if env is None else env
    raw = str(env.get(NTP_PORT_ENV) or "").strip()
    if raw.isdigit() and 1 <= int(raw) <= 65535:
        return int(raw)
    return NTP_PORT


def _resolve(host: str, timeout: float) -> list:
    """Adressen zu einem Namen (UDP) – getaddrinfo in einem Hilfs-Thread mit Frist."""
    target = netguard.literal(host)
    if target is not None:
        return [target]
    result: dict[str, Any] = {}

    def run() -> None:
        try:
            result["infos"] = socket.getaddrinfo(host, None, 0, socket.SOCK_DGRAM)
        except Exception as exc:  # noqa: BLE001
            result["error"] = exc

    worker = threading.Thread(target=run, daemon=True, name="federation-dns")
    worker.start()
    worker.join(max(0.0, timeout))
    if worker.is_alive():
        raise MeasureError("Namensauflösung dauert zu lange")
    if "error" in result:
        raise MeasureError("Name lässt sich nicht auflösen")
    out = []
    for _family, _kind, _proto, _name, sockaddr in result.get("infos") or []:
        ip = netguard.parse(str(sockaddr[0]).split("%", 1)[0])
        if ip is not None and ip not in out:
            out.append(ip)
    return out


def _wrapped(ip) -> bool:
    """6to4 oder NAT64: die Prüfung sieht die eingebettete IPv4 (netguard.unwrap), das Paket ginge aber an die
    IPv6-Adresse und damit über ein Übergangs-Gateway – womöglich an ein anderes Gerät als die Abfrage des
    Kurzzustands. Solche Hüllen misst die Gegenmessung nicht."""
    return ip.version == 6 and ip.ipv4_mapped is None and netguard.unwrap(ip) != ip


def measure(base_url: str, query: Callable[..., dict | None] | None = None,
            resolver: Callable[[str, float], list] = _resolve, timeout: float = TIMEOUT,
            address: str | None = None) -> dict:
    """NTP-Abfrage an Port 123 der Gegenstelle (Host aus der Dashboard-Adresse): Abweichung zu mir in Sekunden
    (Uhr der Gegenstelle minus eigene Uhr) und Umlaufzeit. Wirft MeasureError.

    Dieselbe Zielprüfung wie die Abfrage des Kurzzustands (netguard nach der Namensauflösung, OUTBOUND_TARGETS),
    dazu: aktiv gemessen wird nur eine Adresse im eigenen Netz (privat, VPN, mit „loopback“ auch der Rechner
    selbst) – nie eine öffentliche. Keine Änderung an chrony.conf: die Gegenstelle wird keine Zeitquelle.

    address: die Adresse, mit der die Abfrage des Kurzzustands verbunden war (fetch(peer=…)). Dann wird der Name
    nicht noch einmal aufgelöst – das NTP-Paket geht genau an das Gerät, das eben als ntp-gui geantwortet hat,
    auch bei kurzer TTL oder mehreren Einträgen. Der Poller misst nur mit dieser Adresse."""
    host = urllib.parse.urlsplit(str(base_url or "")).hostname or ""
    if not host:
        raise MeasureError("Adresse ungültig")
    if address is not None:
        known = netguard.parse(str(address).split("%", 1)[0])
        if known is None:
            raise MeasureError("Adresse der Abfrage unbekannt, darum keine Messung")
        addresses = [known]
    else:
        addresses = resolver(host, timeout)
    public_seen = wrapped_seen = False
    target = None
    for ip in addresses:
        if netguard.reason(ip, "notify") is not None:
            continue
        if not netguard.local_address(ip):
            public_seen = True
            continue
        if _wrapped(ip):
            wrapped_seen = True
            continue
        # IPv4-mapped ist dasselbe Ziel und wird als IPv4 gefragt; sonst genau die aufgelöste Adresse.
        target = ip.ipv4_mapped if ip.version == 6 and ip.ipv4_mapped is not None else ip
        break
    if target is None:
        if wrapped_seen:
            raise MeasureError("Keine Messung über 6to4-/NAT64-Adressen. Trage die IPv4- oder direkte IPv6-Adresse ein")
        if public_seen:
            raise MeasureError("Gemessen wird nur im eigenen Netz, diese Adresse ist öffentlich")
        raise MeasureError("Ziel gesperrt (OUTBOUND_TARGETS)" if addresses else "Name lässt sich nicht auflösen")
    try:
        address, port = egress.federation_ntp_target(target, ntp_port())
    except egress.FederationRejected as exc:
        raise MeasureError(str(exc)) from None
    reply = (query or clientinfo.ntp_query)(address, port)
    if reply is None:
        raise MeasureError(f"keine NTP-Antwort (UDP-Port {port})")
    if reply.get("kod") is not None or reply.get("stratum") == 0 or reply.get("leap") == 3:
        raise UnsyncedError(UNSYNCED_TEXT)
    offset = reply.get("offset")
    rtt = reply.get("rtt")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(offset) \
            or abs(offset) >= MAX_OFFSET:
        raise MeasureError("NTP-Antwort ohne gültige Zeit")
    stratum = reply.get("stratum")
    return {"offset_s": float(offset),
            "rtt_s": float(rtt) if isinstance(rtt, (int, float)) and math.isfinite(rtt) else None,
            "stratum": stratum if isinstance(stratum, int) and 1 <= stratum <= 15 else None}


# ---------------------------------------------------------------------------
# Zeitplan und Zustand
# ---------------------------------------------------------------------------

# Titel der Meldung „<id>:down“ je Fehlerart (error_kind) – ohne Anführungszeichen, damit der Filter der
# Benachrichtigungen sie unverändert lässt.
_DOWN_TITLES = {"net": "nicht erreichbar", "key": "lehnt den Schlüssel ab", "data": "antwortet nicht wie erwartet"}
_DOWN_RESOLVED = {"net": "wieder erreichbar", "key": "nimmt den Schlüssel wieder an",
                  "data": "antwortet wieder wie erwartet"}
_DOWN_BUT = {"key": "lehnt aber den Schlüssel ab", "data": "antwortet aber nicht wie erwartet"}
_DOWN_ENDED = {"key": "Meldung Schlüssel abgelehnt beendet", "data": "Meldung unerwartete Antwort beendet"}
_DOWN_NOW = {"net": "nicht erreichbar", "key": "Schlüssel abgelehnt", "data": "unerwartete Antwort"}


# Titel der Meldung „<id>:nts“ je Problem (ntscheck.PROBLEMS).
_NTS_TITLES = {
    "net": "NTS antwortet nicht", "tls": "NTS lehnt die Verbindung ab", "nts": "NTS antwortet nicht wie erwartet",
    "selfsigned": "NTS-Zertifikat ist selbst ausgestellt", "chain": "Kette des NTS-Zertifikats ist nicht prüfbar",
    "expired": "NTS-Zertifikat ist abgelaufen", "early": "NTS-Zertifikat gilt noch nicht",
    "name": "NTS-Zertifikat gilt nicht für den erwarteten Namen", "cert": "NTS-Zertifikat ist ungültig",
    "expiring": "NTS-Zertifikat läuft bald ab"}


def _clock_ok() -> bool:
    """Steht die eigene Uhr nachweislich? Sonst sähe ein gültiges Zertifikat abgelaufen aus."""
    try:
        import events
        return events.clock_state() is True
    except Exception:  # noqa: BLE001
        return False


def nts_port(env: dict | None = None) -> int:
    raw = str((os.environ if env is None else env).get(NTS_PORT_ENV) or "").strip()
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 65535 else ntscheck.PORT


def check_nts(address: str, name: str, now: float) -> dict:
    """NTS-Gegenprüfung an der zuletzt geprüften Adresse. Wirft MeasureError, wenn sie nicht im eigenen Netz liegt."""
    ip = netguard.parse(str(address).split("%", 1)[0])
    if ip is None or netguard.reason(ip, "notify") is not None:
        raise MeasureError("Ziel gesperrt (OUTBOUND_TARGETS)")
    ip = ip.ipv4_mapped if ip.version == 6 and ip.ipv4_mapped is not None else ip
    try:
        target, port = egress.federation_nts_target(ip, nts_port())
    except egress.FederationRejected as exc:
        raise MeasureError(str(exc)) from None
    return ntscheck.check(target, name, now, port)


def _offset_text(offset: float) -> str:
    """Abweichung für den Titel: unter 1 s in ms („+5 ms“), darüber in s, ab einem Tag in Tagen."""
    if abs(offset) < 1.0:
        return numfmt.ms(offset, 2, signed=True)
    if abs(offset) < 86400.0:
        return f"{numfmt.number(offset, 1, signed=True)} s"
    return f"{numfmt.number(offset / 86400.0, 1, signed=True)} Tage"


def error_kind(text: str) -> str:
    """Art eines Abfragefehlers für die Kachel: key (Schlüssel abgelehnt), data (antwortet, aber nicht wie
    erwartet) oder net (nicht erreichbar, TLS, Zeitüberschreitung, gesperrt)."""
    text = str(text or "")
    if text.startswith(_KEY_PREFIX):
        return "key"
    if text.startswith(_DATA_PREFIXES) or text == FOREIGN_TEXT:
        return "data"
    return "net"


class Poller:
    """Fragt jede Gegenstelle alle INTERVAL s ab, gestaffelt über das Intervall, nacheinander in einem Thread.
    Nach BACKOFF_AFTER Fehlern hintereinander seltener (bis BACKOFF_MAX), damit hängende Gegenstellen die Runde
    nicht dauerhaft verlängern. tick() ist billig."""

    def __init__(self, load: Callable[[], list[dict]] = list_raw, fetcher: Callable[..., dict] = fetch,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time,
                 measurer: Callable[[str], dict] | None = measure,
                 emit: Callable[..., None] | None = None, nts_checker: Callable[[str, str, float], dict] = check_nts,
                 clock_ok: Callable[[], bool] = _clock_ok) -> None:
        self.load = load
        self.fetcher = fetcher
        self.measurer = measurer
        self.emit = emit if emit is not None else _emit
        self.nts_checker = nts_checker
        self.clock_ok = clock_ok
        self.clock = clock
        self.wall = wall
        self.nts: dict[str, dict] = {}       # letzte NTS-Prüfung je Eintrag, nur im Speicher
        self.nts_after: dict[str, tuple] = {}  # (Eingabe, frühester nächster Zeitpunkt) – bleibt beim Aus- und Einschalten,
        # damit häufiges Umschalten die Stunde nicht umgeht
        self.nts_changes: dict[str, int] = {}  # zählt drop_nts: eine laufende Prüfung verwirft dann ihr Ergebnis
        self.lock = threading.Lock()
        self.history: dict[str, list] = {}   # Abweichung zu mir: [(monotone Zeit, Sekunden oder None)], nur im Speicher
        self.alarms: dict[str, dict] = {}    # Entprellung „nicht erreichbar“ / „Abweichung über Toleranz“
        self.due: dict[str, float] = {}
        self.results: dict[str, dict] = {}
        self.replies: dict[str, dict] = {}   # letzte gültige Antwort: monotone Zeit, NTP-Adresse, ready, own_source, place
        self.quick_after = float("-inf")  # frühester Zeitpunkt der nächsten Sofortabfrage
        self.generation: dict[str, int] = {}  # steigt mit jedem reset(): Ergebnis zu einem alten Ziel verwerfen

    @staticmethod
    def _blank() -> dict:
        return {"state": "pending", "last_attempt": None, "last_ok": None, "error": None, "error_kind": None,
                "failures": 0, "summary": None, "ntp": None}

    @staticmethod
    def _blank_alarm() -> dict:
        return {"down": False, "down_kind": None, "fail_kind": None, "fail_streak": 0,
                "off": False, "over_streak": 0, "under_streak": 0, "nts": None, "nts_streak": 0, "alias": "p?"}

    def reset(self, peer_id: str) -> None:
        """Neuer oder geänderter Eintrag: Zustand verwerfen und bald abfragen – gedrosselt. Sofortabfragen gibt es
        höchstens alle QUICK_GAP s (für alle Einträge zusammen); sonst wartet der Eintrag, aber nie länger als
        bis zum normalen Takt. Häufiges Speichern erzeugt so keine schnelle Folge von Abfragen."""
        self._close_alarms(peer_id, "Eintrag geändert")
        with self.lock:
            now = self.clock()
            self.results.pop(peer_id, None)
            self.replies.pop(peer_id, None)
            self.history.pop(peer_id, None)
            self.nts.pop(peer_id, None)
            self.nts_after.pop(peer_id, None)
            self.generation[peer_id] = self.generation.get(peer_id, 0) + 1
            when = max(now, self.quick_after)
            if when <= now + INTERVAL:
                self.quick_after = when + QUICK_GAP
            self.due[peer_id] = min(when, now + INTERVAL)

    def retune(self, peer_id: str) -> None:
        """Gleiches Ziel, nur Name/Toleranz/Schlüssel geändert: Verlauf bleibt; bald neu abfragen (gedrosselt).
        Eine offene „Abweichung“-Meldung prüft die nächste Messung gegen die neue Toleranz."""
        with self.lock:
            now = self.clock()
            self.generation[peer_id] = self.generation.get(peer_id, 0) + 1
            when = max(now, self.quick_after)
            if when <= now + INTERVAL:
                self.quick_after = when + QUICK_GAP
            self.due[peer_id] = min(when, now + INTERVAL)
            alarm = self.alarms.get(peer_id)
            if alarm is not None:
                alarm.update(over_streak=0, under_streak=0)

    def poke(self, peer_id: str) -> None:
        """Gleich abfragen – nur für Tests und den Start; Speichern geht über reset()."""
        with self.lock:
            self.due[peer_id] = self.clock()

    def forget(self, peer_id: str) -> None:
        self._close_alarms(peer_id, "Eintrag entfernt")
        with self.lock:
            self.due.pop(peer_id, None)
            self.results.pop(peer_id, None)
            self.replies.pop(peer_id, None)
            self.generation.pop(peer_id, None)
            self.history.pop(peer_id, None)
            self.alarms.pop(peer_id, None)
            self.nts.pop(peer_id, None)
            self.nts_after.pop(peer_id, None)
            self.nts_changes.pop(peer_id, None)

    def drop_nts(self, peer_id: str, forget: bool) -> None:
        """NTS-Prüfung ausgeschaltet oder anderer Name: offene Meldung still schließen. forget: das Ergebnis gilt nicht mehr."""
        with self.lock:
            self.nts_changes[peer_id] = self.nts_changes.get(peer_id, 0) + 1
        self._close_alarms(peer_id, "Prüfung geändert", only="nts")
        if forget:
            with self.lock:
                self.nts.pop(peer_id, None)

    def nts_of(self, peer_id: str) -> dict | None:
        """Letzte NTS-Prüfung: {"t", "problem", "not_after"}; problem None = in Ordnung. None: noch nicht geprüft."""
        with self.lock:
            found = self.nts.get(peer_id)
            return dict(found) if found else None

    def history_of(self, peer_id: str, points: int = HISTORY_POINTS) -> list:
        """Verlauf der Abweichung (24 h) für die Sparkline: [[Unix-Zeit, Sekunden oder None]], höchstens points
        Punkte – bei mehr je Abschnitt der Wert mit der größten Abweichung (Ausreißer bleiben sichtbar).

        Gespeichert ist die monotone Zeit; die Unix-Zeit entsteht erst hier aus der aktuellen Uhrzeit minus dem
        Alter. Springt die eigene Uhr (erster Sync nach falscher RTC), bleibt der Verlauf so lückenlos und
        aufsteigend – ohne Punkte „aus der Zukunft“ und ohne dass ein Vorsprung ihn löscht."""
        with self.lock:
            mono, wall = self.clock(), self.wall()
            data = [(wall - (mono - m), v) for m, v in self.history.get(peer_id) or ()]
        if len(data) <= points:
            return [[round(t), v] for t, v in data]
        step = len(data) / points
        out = []
        for n in range(points):
            chunk = data[int(n * step):int((n + 1) * step)] or data[-1:]
            values = [p for p in chunk if p[1] is not None]
            pick = max(values, key=lambda p: abs(p[1])) if values else chunk[-1]
            out.append([round(chunk[-1][0]), pick[1]])
        return out

    def alarm_state(self, peer_id: str) -> dict:
        with self.lock:
            alarm = dict(self.alarms.get(peer_id) or self._blank_alarm())
        return {"down": alarm["down"], "off": alarm["off"]}

    def status_of(self, peer_id: str) -> dict:
        with self.lock:
            res = dict(self.results.get(peer_id) or self._blank())
        if res.get("summary") is not None:
            res["summary"] = dict(res["summary"])
        return res

    def partner_info(self) -> dict[str, dict]:
        """Letzte gültige Auskunft je Adresse, mit der die Abfrage verbunden war: {"age_s", "ready", "own_source"}.
        Bleibt nach einem Fehler stehen und altert (monotone Uhr); teilen sich Einträge eine Adresse, gilt die
        jüngste Antwort."""
        with self.lock:
            now = self.clock()
            replies = sorted(self.replies.values(), key=lambda r: r["mono"])
        out = {}
        for reply in replies:
            addr = sharedtime.address(reply["address"])
            if addr:
                out[addr] = {"age_s": now - reply["mono"], "ready": reply["ready"], "own_source": reply["own_source"]}
        return out

    def reply_of(self, peer_id: str) -> dict:
        """Letzte gültige Antwort eines Eintrags: {"age_s", "address", "place", "offset_s"}; ohne Antwort leer."""
        with self.lock:
            reply = dict(self.replies.get(peer_id) or {})
            if reply:
                reply["age_s"] = self.clock() - reply.pop("mono")
        return reply

    def _schedule(self, peers: list[dict]) -> list[dict]:
        """Fällige Einträge. Neue bekommen einen Startpunkt, gestaffelt über das Intervall."""
        now = self.clock()
        ids = [p["id"] for p in peers]
        with self.lock:
            for stale in set(self.due) - set(ids):
                self.due.pop(stale, None)
                self.results.pop(stale, None)
                self.replies.pop(stale, None)
                self.generation.pop(stale, None)
                self.history.pop(stale, None)
                self.alarms.pop(stale, None)
                self.nts.pop(stale, None)
                self.nts_after.pop(stale, None)
                self.nts_changes.pop(stale, None)
            step = INTERVAL / max(1, len(ids))
            fresh = [pid for pid in ids if pid not in self.due]
            for n, pid in enumerate(fresh):
                self.due[pid] = now + n * step
            return [p for p in peers if self.due.get(p["id"], now) <= now]

    def tick(self) -> int:
        """Fällige Gegenstellen abfragen. Gibt die Zahl der Abfragen zurück."""
        try:
            peers = self.load()
        except Exception:  # noqa: BLE001 – Datenbank kurz nicht lesbar: später nochmal
            return 0
        done = 0
        for peer in self._schedule(peers):
            start = self.clock()
            with self.lock:
                self.due[peer["id"]] = start + INTERVAL
            self._poll(peer, start)
            done += 1
        return done

    def _interval(self, peer_id: str) -> float:
        """Abstand bis zur nächsten Abfrage: INTERVAL; nach BACKOFF_AFTER Fehlern hintereinander doppelt so lang
        je weiterem Fehler, höchstens BACKOFF_MAX – unerreichbare Gegenstellen halten die anderen nicht auf."""
        failures = int((self.results.get(peer_id) or {}).get("failures") or 0)
        if failures < BACKOFF_AFTER:
            return INTERVAL
        return min(BACKOFF_MAX, INTERVAL * 2 ** (failures - BACKOFF_AFTER + 1))

    def _poll(self, peer: dict, start: float | None = None) -> None:
        now = self.wall()
        with self.lock:
            generation = self.generation.get(peer["id"], 0)
        error, result = None, None
        connected: dict = {}
        try:
            result = self.fetcher(peer["url"], peer["key"], peer=connected)
        except FetchError as exc:
            error = textsafe.clean(exc, 200)
        except Exception:  # noqa: BLE001 – nie den Thread verlieren
            error = "Abfrage fehlgeschlagen"
        # Gegenmessung nur, wenn die Gegenstelle gerade als ntp-gui mit gültigem Schlüssel geantwortet hat –
        # so geht die NTP-Abfrage nie an ein Ziel, das nur eingetragen, aber nicht die eigene Instanz ist. Gemessen
        # wird an der Adresse, mit der diese Abfrage verbunden war – ohne sie keine Gegenmessung.
        ntp = None
        # Eine eigens eingetragene NTP-Adresse geht vor – auch sie erst nach einer gültigen Antwort des Dashboards.
        target = peer.get("ntp_address") or connected.get("address")
        if error is None and self.measurer is not None:
            try:
                if not target:
                    raise MeasureError("Adresse der Abfrage unbekannt, darum keine Messung")
                ntp = {"t": now, "error": None, **self.measurer(peer["url"], address=target)}
            except MeasureError as exc:
                ntp = {"t": now, "error": textsafe.clean(exc, 200), "offset_s": None, "rtt_s": None, "stratum": None}
                if isinstance(exc, UnsyncedError):
                    ntp.update(unsynced=True, stratum=0)
            except Exception:  # noqa: BLE001
                ntp = {"t": now, "error": "Messung fehlgeschlagen", "offset_s": None, "rtt_s": None,
                       "stratum": None}
        events: list[tuple] = []
        with self.lock:
            if peer["id"] not in self.due or self.generation.get(peer["id"], 0) != generation:
                return  # inzwischen entfernt oder geändert – das Ergebnis gehört zum alten Ziel
            res = self.results.setdefault(peer["id"], self._blank())
            res["last_attempt"] = now
            if error is None:
                self.replies[peer["id"]] = {"mono": self.clock(), "address": target, "ready": result.get("ready"),
                                            "own_source": result.get("own_source"), "place": result.get("place"),
                                            "nts_own_ca": result.get("nts_own_ca"),
                                            "offset_s": (ntp or {}).get("offset_s")}
                res.update(state="ok", last_ok=now, error=None, error_kind=None, failures=0, summary=result, ntp=ntp)
            else:
                kind = error_kind(error)
                if kind == "data" and res["last_ok"] is None:
                    error = FOREIGN_TEXT
                # Keine alten Werte neben einem Fehler – die Kachel zeigt dann nur den letzten Kontakt.
                res.update(state="error", error=error, error_kind=kind, failures=res["failures"] + 1, summary=None,
                           ntp=None)
            if start is not None and self.due.get(peer["id"]) == start + INTERVAL:  # nicht inzwischen neu gesetzt
                self.due[peer["id"]] = start + self._interval(peer["id"])
            self._remember(peer["id"], self.clock(), (ntp or {}).get("offset_s"))
            events = self._judge(peer, res, ntp)
        for event in events:
            self.emit(*event)
        if error is None and target and peer.get("nts_check"):
            self._check_nts(peer, target, generation)

    def _check_nts(self, peer: dict, target: str, generation: int) -> None:
        """NTS und Zertifikat prüfen, wenn die Stunde um ist (monotone Uhr). Eine geänderte Eingabe wartet nicht,
        eine wechselnde DNS-Antwort schon."""
        name = nts_name_of(peer)
        wanted = (peer.get("ntp_address") or "", name)
        with self.lock:
            last, after = self.nts_after.get(peer["id"], (None, float("-inf")))
            if last == wanted and self.clock() < after:
                return
            changes = self.nts_changes.get(peer["id"], 0)
        if not self.clock_ok():
            return   # nächster Takt; ohne richtige Uhr sagt die Gültigkeitszeit nichts
        # Der Eintrag wurde vor der Abfrage gelesen: Gilt er noch? Spätere Änderungen meldet nts_changes.
        if not any(p["id"] == peer["id"] and p.get("nts_check") and (p.get("ntp_address") or "", nts_name_of(p)) == wanted
                   for p in self.load()):
            return
        with self.lock:
            self.nts_after[peer["id"]] = (wanted, self.clock() + NTS_INTERVAL)
        now = self.wall()
        try:
            result = self.nts_checker(target, name, now)
        except Exception:  # noqa: BLE001 – Ziel nicht im eigenen Netz: keine Aussage, kein Ereignis
            result = {"problem": "target", "not_after": None}
        with self.lock:
            if peer["id"] not in self.due or self.generation.get(peer["id"], 0) != generation \
                    or self.nts_changes.get(peer["id"], 0) != changes:
                return
            # Der andere Server sagt selbst, dass er eine eigene Stelle nutzt: von hier nicht prüfbar, kein Fehler.
            if result["problem"] in ("selfsigned", "chain") \
                    and (self.replies.get(peer["id"]) or {}).get("nts_own_ca") is True:
                result = {**result, "problem": "own_ca"}
            self.nts[peer["id"]] = {"t": now, **result}
            events = self._judge_nts(peer, result["problem"]) if result["problem"] != "target" else []
        for event in events:
            self.emit(*event)

    def _judge_nts(self, peer: dict, problem: str | None) -> list[tuple]:
        """„<id>:nts“ (unter self.lock): ein Ereignis je Vorfall. Ändert sich der Grund, folgt ein weiteres mit „remind“,
        damit es trotz offener Meldung ankommt. Keine Verbindung zählt erst nach CONFIRM Prüfungen."""
        alarm = self.alarms.setdefault(peer["id"], self._blank_alarm())
        name = alarm["alias"] = alias(peer)
        if problem in (None, "own_ca"):
            was_open = alarm["nts"]
            alarm.update(nts=None, nts_streak=0)
            text = "NTS wieder in Ordnung" if problem is None else "NTS nutzt eine eigene Zertifizierungsstelle – Meldung beendet"
            return [self._event(peer, "nts", "info", f"Mein Server {name}: {text}", True)] if was_open else []
        alarm["nts_streak"] = alarm["nts_streak"] + 1 if problem == "net" else 0
        if problem == alarm["nts"] or (problem == "net" and alarm["nts_streak"] < CONFIRM):
            return []
        event = self._event(peer, "nts", "warn", f"Mein Server {name}: {_NTS_TITLES.get(problem, _NTS_TITLES['cert'])}", False)
        if alarm["nts"]:
            event[3]["remind"] = True
        alarm["nts"] = problem
        return [event]

    def _remember(self, peer_id: str, now: float, offset: float | None) -> None:
        """Verlauf (unter self.lock): ein Punkt je Abfrage, ohne Messwert als Lücke; älter als 24 h fällt weg.
        now ist die monotone Zeit (self.clock) – Sprünge der Uhrzeit ändern weder Alter noch Reihenfolge."""
        points = self.history.setdefault(peer_id, [])
        points.append((now, offset))
        cut = now - HISTORY_SECONDS
        while points and points[0][0] < cut:
            points.pop(0)
        if len(points) > HISTORY_MAX:
            del points[:len(points) - HISTORY_MAX]

    def _judge(self, peer: dict, res: dict, ntp: dict | None) -> list[tuple]:
        """Ereignisse (unter self.lock), entprellt wie der Zeitwächter: ein fester Betreff je Gegenstelle und
        Art („<id>:down“, „<id>:offset“), ein Alarm erst nach CONFIRM Fehlschlägen bzw. Messungen in Folge,
        danach genau ein „behoben“. Im Titel steht nur das Pseudonym (p1 …) – nie Name oder Adresse."""
        alarm = self.alarms.setdefault(peer["id"], self._blank_alarm())
        name = alias(peer)
        alarm["alias"] = name
        return self._judge_down(peer, name, alarm, res) + self._judge_offset(peer, name, alarm, res, ntp)

    def _judge_down(self, peer: dict, name: str, alarm: dict, res: dict) -> list[tuple]:
        """„<id>:down“ – jeder Fehler der Abfrage zählt (wie ntpgui_federation_peer_up=0), der Titel nennt die
        Art: nicht erreichbar, Schlüssel abgelehnt oder unerwartete Antwort. Wechselt die Art bei offener
        Meldung, endet die alte mit einem „behoben“, das den neuen Zustand nennt (antwortet die Gegenstelle
        wieder, heißt das „wieder erreichbar“); die neue Art meldet sich nach CONFIRM Fehlschlägen."""
        out: list[tuple] = []
        if res["state"] == "ok":
            alarm.update(fail_kind=None, fail_streak=0)
            if alarm["down"]:
                kind = alarm["down_kind"] or "net"
                alarm.update(down=False, down_kind=None)
                out.append(self._event(peer, "down", "info", f"Mein Server {name} {_DOWN_RESOLVED[kind]}", True))
            return out
        if res["state"] != "error":
            return out
        kind = res["error_kind"] if res["error_kind"] in _DOWN_TITLES else "net"
        streak = alarm["fail_streak"] + 1 if alarm["fail_kind"] == kind else 1
        alarm.update(fail_kind=kind, fail_streak=streak)
        if alarm["down"] and alarm["down_kind"] != kind:
            old = alarm["down_kind"] or "net"
            alarm.update(down=False, down_kind=None)
            title = (f"Mein Server {name} wieder erreichbar, {_DOWN_BUT[kind]}" if old == "net"
                     else f"Mein Server {name}: {_DOWN_ENDED[old]} – jetzt {_DOWN_NOW[kind]}")
            out.append(self._event(peer, "down", "info", title, True))
        if not alarm["down"] and streak >= CONFIRM:
            alarm.update(down=True, down_kind=kind)
            out.append(self._event(peer, "down", "warn", f"Mein Server {name} {_DOWN_TITLES[kind]}", False))
        return out

    def _judge_offset(self, peer: dict, name: str, alarm: dict, res: dict, ntp: dict | None) -> list[tuple]:
        """„<id>:offset“ – zählt nur Runden mit Ergebnis: ein Messwert über der Toleranz oder eine Antwort ohne
        gültige Zeit (Gegenstelle nicht synchron) sind schlecht, ein Messwert innerhalb ist gut. Eine Runde ohne
        Ergebnis (keine NTP-Antwort, Abfrage fehlgeschlagen) unterbricht beide Folgen – „zwei Messungen
        hintereinander“ heißt wirklich hintereinander. Eine offene Meldung bleibt dann bis zur nächsten
        gültigen Messung offen."""
        out: list[tuple] = []
        ntp = ntp or {}
        offset = ntp.get("offset_s")
        unsynced = bool(ntp.get("unsynced"))
        measured = isinstance(offset, (int, float)) and not isinstance(offset, bool)
        if not measured and not unsynced:
            alarm.update(over_streak=0, under_streak=0)
            return out
        tolerance = tolerance_of(peer)
        over = unsynced or abs(offset) * 1000.0 > tolerance
        if over:
            alarm.update(over_streak=alarm["over_streak"] + 1, under_streak=0)
        else:
            alarm.update(under_streak=alarm["under_streak"] + 1, over_streak=0)
        limit = numfmt.number(tolerance, 3, group=False)
        if over and not alarm["off"] and alarm["over_streak"] >= CONFIRM:
            alarm["off"] = True
            title = (f"Mein Server {name} hat keine gültige Zeit"
                     if unsynced else f"Mein Server {name}: Abweichung über Toleranz "
                                      f"({_offset_text(offset)}, Toleranz {limit} ms)")
            out.append(self._event(peer, "offset", "warn", title, False))
        elif not over and alarm["off"] and alarm["under_streak"] >= CONFIRM:
            alarm["off"] = False
            out.append(self._event(peer, "offset", "info",
                                   f"Mein Server {name}: Abweichung wieder innerhalb der Toleranz "
                                   f"({limit} ms)", True))
        return out

    @staticmethod
    def _event(peer: dict, what: str, level: str, title: str, resolves: bool, quiet: bool = False) -> tuple:
        data = {"subject": f"{peer['id']}:{what}", "peer": peer["id"], "resolves": resolves}
        if quiet:
            data["notify"] = False
        return ("peer", level, title, data, "federation")

    def _close_alarms(self, peer_id: str, why: str, only: str | None = None) -> None:
        """Offene Meldungen eines entfernten oder umgezogenen Eintrags still schließen (nur Protokoll). only: nur diese
        Art, die übrigen bleiben offen."""
        with self.lock:
            alarm = self.alarms.get(peer_id)
            if not alarm:
                return
            alarm = dict(alarm)
            if only is None:
                self.alarms.pop(peer_id, None)
            else:
                self.alarms[peer_id].update(nts=None, nts_streak=0)
        peer = {"id": peer_id}
        for what, flag in (("down", "down"), ("offset", "off"), ("nts", "nts")):
            if alarm.get(flag) and only in (None, what):
                self.emit(*self._event(peer, what, "info", f"Meldung zu meinem Server {alarm['alias']} beendet – {why}",
                                       True, quiet=True))


# ---------------------------------------------------------------------------
# Thread: läuft nur, solange es mindestens einen Eintrag gibt
# ---------------------------------------------------------------------------

POLLER: Poller | None = None
_THREAD: threading.Thread | None = None
_START_LOCK = threading.Lock()
_STOP = threading.Event()


def _emit(*args) -> None:
    try:
        import events
        events.emit(*args)
    except Exception:  # noqa: BLE001
        pass


def poller() -> Poller:
    global POLLER
    with _START_LOCK:
        if POLLER is None:
            POLLER = Poller()
        return POLLER


def running() -> bool:
    thread = _THREAD
    return thread is not None and thread.is_alive()


_UNREADABLE_LOG_EVERY = 600.0   # höchstens eine Logzeile je 10 min, solange die Einträge nicht lesbar sind


def _stored_count() -> int | None:
    """Zahl der Einträge; None, wenn sie sich gerade nicht lesen lassen (I/O-Fehler, „database is locked“ …).
    Anders als count(): „nicht lesbar“ ist nicht „keine Einträge“ – der Abfrage-Thread darf daran nicht enden."""
    try:
        return len(list_raw())
    except Exception:  # noqa: BLE001
        return None


def _run(poll: Poller, stop: threading.Event) -> None:
    global _THREAD
    logged = float("-inf")
    while not stop.is_set():
        with _START_LOCK:
            # Unter der Sperre prüfen: ensure_running() wartet, bis hier entschieden ist.
            stored = _stored_count()
            if stored == 0:
                if _THREAD is threading.current_thread():
                    _THREAD = None
                return
        if stored is None:
            # Ein Lesefehler beendet die Überwachung nicht still: weiterlaufen und beim nächsten Takt neu lesen.
            if time.monotonic() - logged >= _UNREADABLE_LOG_EVERY:
                logged = time.monotonic()
                print("[web] Meine Server: Einträge gerade nicht lesbar – neuer Versuch im nächsten Takt",
                      flush=True)
            stop.wait(TICK)
            continue
        try:
            poll.tick()
        except Exception as exc:  # noqa: BLE001 – nie den Thread verlieren
            print(f"[web] Meine Server: {type(exc).__name__}", flush=True)
        stop.wait(TICK)


def ensure_running() -> bool:
    """Startet den Abfrage-Thread, wenn es Einträge gibt und er noch nicht läuft. True = läuft."""
    global _THREAD
    poll = poller()
    with _START_LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return True
        if count() == 0:
            return False
        _THREAD = threading.Thread(target=_run, args=(poll, _STOP), daemon=True, name="federation")
        _THREAD.start()
        return True


def start() -> bool:
    """Beim Start des Servers: nur mit Einträgen ein Thread – ohne Eintrag keine Verbindung."""
    return ensure_running()


# ---------------------------------------------------------------------------
# API und Diagnose
# ---------------------------------------------------------------------------

def _group_member(peer: dict) -> dict:
    """Ein Server für group_state. Keine frische, glaubwürdige Auskunft: ready ist None (unbekannt)."""
    status = poller().status_of(peer["id"])
    age = poller().reply_of(peer["id"]).get("age_s")
    out = {"id": peer["id"], "ready": None, "own_source": None, "place": None, "reference": None}
    told = status.get("summary")
    if status.get("state") != "ok" or not told or age is None or age > sharedtime.PARTNER_FRESH_SECONDS:
        return out
    out.update({key: told.get(key) for key in ("ready", "own_source", "place", "reference")})
    # Wer sich bereit nennt, aber zugleich Freilauf meldet oder per NTP keine gültige Zeit gibt, dem glauben wir nicht.
    if out["ready"] and (told.get("state") in ("island", "syncing", "down") or told.get("holdover")
                         or (status.get("ntp") or {}).get("unsynced")):
        out.update(ready=None, own_source=None)
    return out


def _outage(rest: list[dict]) -> tuple[str, list[str]]:
    """Was bleibt, wenn nur noch rest läuft: (Ergebnis, Kennungen der Server, auf die es sich stützt)."""
    able = [s["id"] for s in rest if s["ready"] and s["own_source"]]
    if able:
        return "yes", able
    if any(s["ready"] is None or (s["ready"] and s["own_source"] is None) for s in rest):
        return "unknown", []
    placed = [s for s in rest if s["place"]]
    if placed:
        return "island", [min(placed, key=lambda s: s["place"])["id"]]
    return "no", []


def group_state(servers: list[dict]) -> dict:
    """Gesamtbild aller Server, rein. servers: {"id", "ready", "own_source", "place", "reference"}, der eigene hat die
    Kennung „self“. outage: je Server, was nach seinem Ausfall bleibt – yes (by übernimmt mit eigener Quelle), unknown,
    island (nur Freilaufzeit, by führt) oder no."""
    outage = []
    for server in servers:
        result, by = _outage([s for s in servers if s["id"] != server["id"]])
        outage.append({"id": server["id"], "result": result, "by": by})
    return {"total": len(servers), "ready": sum(1 for s in servers if s["ready"]),
            "unknown": sum(1 for s in servers if s["ready"] is None), "outage": outage, "servers": servers}


def other_ready() -> bool | None:
    """Meldet sich mindestens ein anderer eigener Server als bereit? None ohne Eintrag. Unbekannt zählt nicht als bereit.
    Nur für die Warnung vor einem Neustart und die Wartezeit in restartctl. Wirft nie."""
    try:
        peers = list_raw()
        return any(_group_member(p)["ready"] is True for p in peers) if peers else None
    except Exception:  # noqa: BLE001 – ohne Auskunft wie ohne Eintrag: nichts warnt, nichts wartet
        return None


def _group(peers: list[dict], own: Callable[[], dict] | None) -> dict | None:
    if not peers or own is None:
        return None
    blank = {"ready": None, "own_source": None, "place": None, "reference": None}
    try:
        me = {**blank, **own()}
    except Exception:  # noqa: BLE001 – ohne Aussage über den eigenen Zustand: unbekannt
        me = blank
    return group_state([{"id": "self", **me}, *(_group_member(p) for p in peers)])


def api_payload(own: Callable[[], dict] | None = None) -> dict:
    """GET /api/peers: Einträge mit Zustand – Schlüssel nur als „gesetzt“. own liefert den eigenen Zustand für group;
    aufgerufen wird es nur mit Einträgen."""
    try:
        peers = list_raw()
    except Exception:  # noqa: BLE001
        peers = []
    return {"peers": [public(p) for p in peers], "group": _group(peers, own), "limits": {"peers": MAX_PEERS},
            "interval_s": int(INTERVAL), "timeout_s": int(TIMEOUT), "running": running(),
            "outbound_targets": netguard.mode(), "tolerance_default_ms": DEFAULT_TOLERANCE_MS,
            "tolerance_limits_ms": [TOLERANCE_MIN, TOLERANCE_MAX], "confirm": CONFIRM,
            "history_hours": HISTORY_SECONDS // 3600, "nts_interval_s": int(NTS_INTERVAL)}


def partner_info() -> dict[str, dict]:
    """Auskunft der eigenen anderen Server je Adresse (sharedtime.reference_state) – nur aus dem Arbeitsspeicher."""
    return poller().partner_info()


def _time_address(peer: dict, reply: dict) -> str | None:
    """Unter dieser IP-Adresse gilt der Eintrag als Zeitserver: eingetragene NTP-Adresse, sonst die zuletzt verbundene,
    sonst die IP-Adresse aus der URL; None, solange ein Name noch nie aufgelöst wurde."""
    literal = netguard.literal(urllib.parse.urlsplit(peer["url"]).hostname or "")
    return sharedtime.address(peer.get("ntp_address") or reply.get("address") or literal)


def partner_entries() -> list[dict]:
    """Alle Einträge für „Gemeinsame Zeit“ (sharedtime.check, sharedtime.conflicts): Pseudonym, NTP-Adresse
    (_time_address), Alter der letzten Antwort, Platz, Abweichung."""
    out = []
    for peer in list_raw():
        reply = poller().reply_of(peer["id"])
        out.append({"alias": alias(peer), "address": _time_address(peer, reply), "age_s": reply.get("age_s"), "place": reply.get("place"),
                    "offset_s": reply.get("offset_s")})
    return out


def metrics_info() -> list[dict]:
    """Für /metrics: je Eintrag Pseudonym, Zustand und Abweichung – keine Namen, Adressen, Schlüssel. Ohne
    Eintrag eine leere Liste."""
    try:
        peers = list_raw()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for peer in peers:
        status = poller().status_of(peer["id"])
        ntp = status.get("ntp") or {}
        out.append({"alias": alias(peer), "state": status.get("state"), "offset_s": ntp.get("offset_s")})
    return out


def diagnostics_info() -> dict:
    """Für das Diagnosepaket: nur Anzahl und ob die Schlüssel gesetzt sind – keine Namen, Adressen, Schlüssel."""
    try:
        peers = list_raw()
    except Exception:  # noqa: BLE001
        return {"anzahl": 0}
    states = [poller().status_of(p["id"]).get("state") for p in peers]
    return {"anzahl": len(peers),
            "schluessel": ["gesetzt" if p.get("key") else "" for p in peers],
            "zustand": states}
