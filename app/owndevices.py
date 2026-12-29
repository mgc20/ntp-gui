"""Eigene Geräte regelmäßig prüfen (1.16, „Im eigenen Netz“) – ohne Agent auf den Geräten.

Der Admin trägt Geräte aus dem eigenen Netz ein (höchstens MAX_DEVICES; Name, Adresse, Art). ntp-gui fragt sie
in festen Abständen mit Bordmitteln der Geräte ab und zeigt das Ergebnis auf der Clients-Seite:

* Art „ntp“ (NTP-Server: Router, NAS, zweiter Zeitserver …): eine echte NTP-Abfrage im Client-Modus
  (clientinfo.ntp_query – dieselbe wie „Aktiv nachmessen“), Zeitlimit 2 s, je Gerät höchstens alle
  NTP_MIN_INTERVAL s. Ergebnis: Abweichung zu dieser Instanz, Stratum, Referenz-ID, Erreichbarkeit.
* Art „chrony“ (Linux mit chrony): die lesenden Befehle ``chronyc -h <IP> -c -n tracking`` und ``sources`` –
  ausgewertet mit chrony.parse_tracking/parse_sources, je Gerät höchstens alle CHRONY_MIN_INTERVAL s. Auf dem
  Gerät braucht es dafür ``bindcmdaddress`` und ``cmdallow <IP dieser Instanz>`` (snippet()); chronyd erlaubt
  aus dem Netz ohnehin nur Abfragen, keine Änderungen. Der eigene chronyd von ntp-gui behält cmdport 0.

Grenzen (wie „Aktiv nachmessen“ und die Gegenmessung im Verbund):

* Standard aus. Der Prüf-Thread läuft nur, wenn die Funktion eingeschaltet UND mindestens ein Gerät eingetragen
  ist – sonst kein Thread, keine Namensauflösung, kein Paket.
* Nur Adressen im eigenen Netz (privat, VPN; Loopback nur mit OUTBOUND_TARGETS=loopback; nie öffentlich, nie
  link-local oder Metadaten-Dienst). Namen werden mit Frist aufgelöst und die Adresse NACH der Auflösung geprüft;
  chronyc bekommt immer die geprüfte IP, nie den Namen. Jede Abfrage geht über egress.device_check_target.
* Gedrosselt: höchstens eine Prüfung je Takt (TICK), Sofortprüfungen nach dem Speichern höchstens alle QUICK_GAP s.
* Antworten streng geprüft: NTP nur Server-Modus mit unserer Zufalls-Sendezeit, Zahlen in festen Bereichen;
  chronyc-Ausgabe höchstens MAX_OUTPUT Byte, feste Felder, Texte durch textsafe.
* Ergebnisse nur zur Anzeige – nie eine Zeitquelle für chrony, keine Änderung an chrony.conf.

Verlauf in SQLite (Tabelle own_device_samples, 7 Tage wie clientmon). Ereignisse der Art „device“ (Betreff
„<id>:down|offset|follow“, CONFIRM in Folge, danach genau ein „behoben“): nicht erreichbar, Abweichung über der
Toleranz des Geräts (Standard 10 ms), folgt nicht ntp-gui. In Titeln, Benachrichtigungen und Metriken steht nur das
Pseudonym d1 … d64 – nie Name oder Adresse. Die Geräteliste steht nicht in der Sicherung; das Diagnosepaket nennt
nur Anzahl und Zustände.
"""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import math
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from typing import Any, Callable, Iterator

import chrony
import clientinfo
import egress
import netguard
import numfmt
import providers
import store
import textsafe

MAX_DEVICES = 64
KINDS = ("ntp", "chrony")
NTP_MIN_INTERVAL = 64
CHRONY_MIN_INTERVAL = 300
MAX_INTERVAL = 86400
NTP_TIMEOUT = 2.0
CHRONYC_TIMEOUT = 4.0
RESOLVE_TIMEOUT = 2.0
MAX_OUTPUT = 64 * 1024
MAX_SOURCES = 64
TICK = 1.0
QUICK_GAP = 10.0
DEFAULT_TOLERANCE_MS = 10.0
TOLERANCE_MIN = 0.01
TOLERANCE_MAX = 10000.0
CONFIRM = 2
MAX_OFFSET = float(2 ** 31)
HISTORY_RETENTION = 7 * 86400
HISTORY_POINTS = 240
RANGES = (86400, 7 * 86400)
PRUNE_EVERY = 3600.0
FUTURE_SLACK = 300.0      # Messpunkte höchstens so weit „in der Zukunft“ (Uhrsprung) – später: verworfen
STALE_ROUNDS = 3          # Ergebnis älter als so viele Intervalle (mindestens STALE_MIN s): veraltet, kein „ok“
STALE_MIN = 900.0
HISTORY_CACHE_TTL = 120.0  # verdichteter Verlauf (viele Proben) so lange wiederverwenden – die Seite fragt alle 15 s
OWN_TTL = 60.0
NTP_PORT_ENV = "NTPGUI_DEVICE_NTP_PORT"   # nur Tests und Rundgänge (Fake-NTP-Server); im Betrieb 123
LABEL = {"ntp": "NTP-Server", "chrony": "Linux mit chrony"}

_ID_RE = re.compile(r"^[a-f0-9]{10}$")
_HOSTNAME = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}))*\.?$")
_HEX8 = re.compile(r"^[0-9A-Fa-f]{8}$")

_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS own_devices (
        id TEXT PRIMARY KEY,
        slot INTEGER NOT NULL,
        name TEXT NOT NULL,
        address TEXT NOT NULL,
        kind TEXT NOT NULL,
        interval_s INTEGER NOT NULL,
        tolerance_ms REAL NOT NULL,
        expect_follow INTEGER NOT NULL DEFAULT 1,
        created REAL NOT NULL,
        updated REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS own_device_samples (
        id TEXT NOT NULL,
        t REAL NOT NULL,
        offset REAL,
        ok INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS own_device_samples_id_t ON own_device_samples(id, t);
    CREATE TABLE IF NOT EXISTS own_devices_meta (key TEXT PRIMARY KEY, value TEXT);
    """,
    # device: Gerät aus client_devices, das hier geprüft wird. NULL = noch nie zugeordnet, '' = bewusst getrennt.
    # mute gilt nur ohne verknüpftes Gerät.
    """
    ALTER TABLE own_devices ADD COLUMN device TEXT;
    ALTER TABLE own_devices ADD COLUMN mute INTEGER NOT NULL DEFAULT 0;
    """,
]
_READY: dict[str, Any] = {"db": None}
_DB_LOCK = threading.Lock()


class DeviceError(ValueError):
    """Eingabe ungültig (→ HTTP 422). code: Fehlercode (VALIDATION, bei gesperrtem Ziel NETGUARD_BLOCKED), field: Eingabefeld."""

    def __init__(self, message: str = "", code: str = "VALIDATION", field: str | None = None):
        super().__init__(message)
        self.code, self.field = code, field


@contextlib.contextmanager
def _field(name: str) -> Iterator[None]:
    """Fehler aus dem Block gehören zu diesem Eingabefeld."""
    try:
        yield
    except DeviceError as exc:
        exc.field = exc.field or name
        raise


class CheckError(Exception):
    """Prüfung gescheitert – kurzer deutscher Text ohne Adresse."""


class UnsyncedError(CheckError):
    """Das Gerät antwortet, hat aber selbst keine gültige Zeit."""


def _ensure() -> None:
    db = store.path()
    if _READY["db"] != db:
        store.migrate("owndevices", _SCHEMA)
        _READY["db"] = db


# ---------------------------------------------------------------------------
# Einstellungen der Funktion (eigene Tabelle, nicht settings.json)
# ---------------------------------------------------------------------------

def _meta_get(key: str) -> str | None:
    _ensure()
    rows = store.query("SELECT value FROM own_devices_meta WHERE key=?", (key,))
    return rows[0][0] if rows else None


def _meta_set(key: str, value: str) -> None:
    _ensure()
    store.execute("INSERT INTO own_devices_meta(key, value) VALUES(?, ?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def enabled() -> bool:
    try:
        return _meta_get("enabled") == "1"
    except Exception:  # noqa: BLE001
        return False


def server_ip() -> str:
    """Adresse dieser Instanz, wie die Geräte sie sehen (für „folgt ntp-gui“ und cmdallow) – leer = unbekannt."""
    try:
        return _meta_get("server_ip") or ""
    except Exception:  # noqa: BLE001
        return ""


def clean_server_ip(value: Any, env: dict | None = None) -> str:
    """Adresse dieser Instanz im eigenen Netz: privat oder VPN (Loopback nur mit OUTBOUND_TARGETS=loopback,
    öffentlich nur mit OUTBOUND_TARGETS=public) – nie link-local, Metadaten-Dienst, Multicast oder reserviert."""
    text = str(value if value is not None else "").strip()
    if not text:
        return ""
    ip = netguard.parse(text)
    if ip is None or len(text) > 45:
        raise DeviceError("Adresse dieses Servers: eine IPv4- oder IPv6-Adresse, kein Name, z. B. 192.168.1.10")
    why = netguard.reason(ip, "notify", env)
    if why is not None:
        raise DeviceError(f"Adresse dieses Servers: nicht verwendbar ({why})", code="NETGUARD_BLOCKED")
    if not netguard.local_address(ip) and netguard.mode(env) != "public":
        raise DeviceError("Adresse dieses Servers: Das ist eine öffentliche Adresse. Nötig ist die Adresse im eigenen "
                          "Netz (privat oder VPN), z. B. 192.168.1.10", code="NETGUARD_BLOCKED")
    return str(ip)


def config_in(conn, data: dict) -> Callable[[], None]:
    """Schalter (enabled) und Adresse dieser Instanz (server_ip) in der Transaktion des Aufrufers speichern; fehlende Felder
    bleiben. Rückgabe: was nach dem Commit folgt."""
    changes = {}
    if "server_ip" in data:
        with _field("server_ip"):
            changes["server_ip"] = clean_server_ip(data.get("server_ip"))
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            raise DeviceError("enabled: true oder false", field="enabled")
        changes["enabled"] = "1" if data["enabled"] else "0"
    before = dict(conn.execute("SELECT key, value FROM own_devices_meta").fetchall())
    conn.executemany("INSERT INTO own_devices_meta(key, value) VALUES(?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", list(changes.items()))

    def after() -> None:
        _OWN.update(t=None)
        if "enabled" in changes and changes["enabled"] != before.get("enabled"):
            _emit("settings", "info", "Eigene Geräte prüfen " + ("eingeschaltet" if changes["enabled"] == "1"
                                                                  else "ausgeschaltet"), {})
        if changes.get("enabled") == "0":
            poller().close_all("Prüfung ausgeschaltet")
        if "server_ip" in changes and changes["server_ip"] != (before.get("server_ip") or ""):
            poller().refollow()
        ensure_running()
    return after


def save_config(data: Any) -> dict:
    if not isinstance(data, dict):
        raise DeviceError("JSON-Objekt erwartet")
    _ensure()
    with _DB_LOCK, store.transaction() as conn:
        after = config_in(conn, data)
    after()
    return {"enabled": enabled(), "server_ip": server_ip()}


# ---------------------------------------------------------------------------
# Eingaben prüfen
# ---------------------------------------------------------------------------

def target_reason(ip, env: dict | None = None) -> str | None:
    """Warum diese Adresse kein Prüfziel sein darf – None, wenn sie erlaubt ist."""
    why = netguard.reason(ip, "notify", env)
    if why is not None:
        hint = (" Läuft das Gerät auf demselben Rechner, setze OUTBOUND_TARGETS=loopback in der Compose-Datei."
                if netguard.unwrap(ip).is_loopback else "")
        return f"Dieses Ziel ist gesperrt ({why}).{hint}"
    if ip.version == 6 and ip.ipv4_mapped is None and netguard.unwrap(ip) != ip:
        return "6to4- und NAT64-Adressen prüft ntp-gui nicht. Trage die IPv4- oder direkte IPv6-Adresse ein."
    if not netguard.local_address(ip):
        return "ntp-gui prüft nur Geräte im eigenen Netz (privat oder VPN)."
    return None


def clean_address(value: Any, env: dict | None = None) -> str:
    """IP-Adresse oder Hostname eines Geräts im eigenen Netz. Namen prüft die Abfrage nach der Auflösung."""
    text = str(value if value is not None else "").strip()
    if not text or len(text) > 253:
        raise DeviceError("Adresse: IP-Adresse oder Name im eigenen Netz, z. B. 192.168.1.20 oder "
                          "nas.fritz.box")
    if text.endswith(".") and not text.endswith(".."):
        text = text[:-1]   # Schlusspunkt (voll qualifizierter Name) VOR der Prüfung entfernen
    if not text:
        raise DeviceError("Adresse: IP-Adresse oder Name im eigenen Netz, z. B. 192.168.1.20 oder "
                          "nas.fritz.box")
    ip = netguard.literal(text)
    if ip is None and (text.lower() == "localhost" or text.lower().endswith(".localhost")):
        ip = ipaddress.ip_address("127.0.0.1")
    if ip is not None:
        why = target_reason(ip, env)
        if why:
            raise DeviceError(why, code="NETGUARD_BLOCKED")
        if netguard.parse(text) is None:
            return str(ip)   # Kurzform wie 10.1 → ausgeschrieben speichern
        return str(netguard.parse(text))
    if "%" in text or text.endswith(".") or not _HOSTNAME.match(text):
        raise DeviceError("Adresse: IP-Adresse oder Name (Buchstaben, Ziffern, Bindestrich, Punkte), ohne Port")
    return text.lower()


def _number(value: Any, low: float, high: float, default: float, text: str) -> float:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, bool):
        raise DeviceError(text)
    try:
        number = float(str(value).strip().replace(",", ".")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        raise DeviceError(text) from None
    if not math.isfinite(number) or not low <= number <= high:
        raise DeviceError(text)
    return number


def min_interval(kind: str) -> int:
    return CHRONY_MIN_INTERVAL if kind == "chrony" else NTP_MIN_INTERVAL


def validate(data: Any, existing: dict | None = None, env: dict | None = None) -> dict:
    if not isinstance(data, dict):
        raise DeviceError("JSON-Objekt erwartet")
    base = dict(existing or {})
    name = " ".join(str(data.get("name", base.get("name", "")) or "").split())
    if not name or len(name) > 64 or clientinfo._has_control(name):
        raise DeviceError("Name: 1 bis 64 Zeichen, ohne Steuerzeichen", field="name")
    raw = data.get("address")
    with _field("address"):
        address = clean_address(raw if raw not in (None, "") else base.get("address", ""), env)
    kind = str(data.get("kind", base.get("kind", "ntp")) or "ntp")
    if kind not in KINDS:
        raise DeviceError("Art: „ntp“ (NTP-Server) oder „chrony“ (Linux mit chrony)", field="kind")
    low = min_interval(kind)
    interval_raw = data.get("interval_s", base.get("interval_s") if base.get("kind") == kind else None)
    with _field("interval_s"):
        interval = int(round(_number(interval_raw, low, MAX_INTERVAL, low,
                                     f"Intervall: {low} bis {MAX_INTERVAL} Sekunden (leer = {low})")))
    with _field("tolerance_ms"):
        tolerance = round(_number(data.get("tolerance_ms", base.get("tolerance_ms")), TOLERANCE_MIN, TOLERANCE_MAX,
                                  DEFAULT_TOLERANCE_MS,
                                  f"Toleranz: {numfmt.number(TOLERANCE_MIN, 2, group=False)} bis "
                                  f"{numfmt.number(TOLERANCE_MAX, 0, group=False)} ms (leer = "
                                  f"{numfmt.number(DEFAULT_TOLERANCE_MS, 0, group=False)} ms)"), 3)
    follow = data["expect_follow"] if "expect_follow" in data else bool(base.get("expect_follow", True))
    if not isinstance(follow, bool):
        raise DeviceError("Soll ntp-gui folgen (expect_follow): true oder false", field="expect_follow")
    return {"name": name, "address": address, "kind": kind, "interval_s": interval, "tolerance_ms": tolerance,
            "expect_follow": follow}


# ---------------------------------------------------------------------------
# Speicher
# ---------------------------------------------------------------------------

_COLUMNS = ("id", "slot", "name", "address", "kind", "interval_s", "tolerance_ms", "expect_follow", "created",
            "updated", "device", "mute")


def rows(conn) -> list[dict]:
    """Alle Einträge über diese Verbindung (auch mitten in einer Transaktion)."""
    out = []
    for row in conn.execute("SELECT " + ", ".join(_COLUMNS) + " FROM own_devices ORDER BY slot, id").fetchall():
        item = dict(zip(_COLUMNS, row))
        item.update(expect_follow=bool(item["expect_follow"]), mute=bool(item["mute"]))
        out.append(item)
    return out


def list_raw() -> list[dict]:
    """Alle Einträge. muted: stumm, bei einem verknüpften Gerät gilt dessen Schalter."""
    _ensure()
    with store.lock():
        out = rows(store.connect())
    known: dict[str, bool] = {}
    if any(d["device"] for d in out):
        import clientdev
        known = {key: dev["mute"] for key, dev in clientdev.state().devices.items()}
    for item in out:
        item["muted"] = known.get(item["device"], item["mute"])
    return out


def count() -> int:
    try:
        return len(list_raw())
    except Exception:  # noqa: BLE001
        return 0


def _get(device_id: str) -> dict | None:
    return next((d for d in list_raw() if d["id"] == device_id), None)


def alias(device: dict) -> str:
    """Pseudonym d1 … d64 – fest je Eintrag, sagt nichts über Name oder Adresse."""
    slot = device.get("slot")
    return f"d{slot}" if isinstance(slot, int) and not isinstance(slot, bool) and slot > 0 else "d?"


_CHECK_KEYS = ("address", "kind", "interval_s", "tolerance_ms", "expect_follow")


def save_in(conn, data: dict) -> dict:
    """Eintrag anlegen (ohne id) oder ändern, in der Transaktion des Aufrufers (unter _DB_LOCK). Rückgabe: {id, after};
    after läuft nach dem Commit. Nur geänderte Prüfwerte lösen eine neue Prüfung aus, ein neuer Name nicht."""
    now = time.time()
    devices = rows(conn)
    device_id = data.get("id")
    if device_id:
        old = next((d for d in devices if d["id"] == device_id), None)
        if old is None:
            raise DeviceError("Dieses Gerät gibt es nicht (mehr)")
        clean = validate(data, old)
        slot, title = old["slot"], "Eigenes Gerät geändert"
        retarget = clean["address"] != old["address"] or clean["kind"] != old["kind"]
        retune = any(clean[key] != old[key] for key in _CHECK_KEYS)
        if retarget:
            conn.execute("DELETE FROM own_device_samples WHERE id=?", (device_id,))
    else:
        if len(devices) >= MAX_DEVICES:
            raise DeviceError(f"Höchstens {MAX_DEVICES} eigene Geräte", field="check")
        old = {"device": None, "mute": False, "created": now}
        clean = validate(data)
        device_id = secrets.token_hex(5)
        used = {d["slot"] for d in devices}
        slot = next(n for n in range(1, MAX_DEVICES + 1) if n not in used)
        retarget, title = True, "Eigenes Gerät eingetragen"
        retune = True
    row = {"id": device_id, "slot": slot, **clean, "created": old["created"], "updated": now,
           "device": data.get("device", old["device"]), "mute": int(data.get("mute", old["mute"])),
           "expect_follow": int(clean["expect_follow"])}
    conn.execute(f"INSERT OR REPLACE INTO own_devices({', '.join(_COLUMNS)}) VALUES ({', '.join('?' * len(_COLUMNS))})",
                 [row[key] for key in _COLUMNS])

    def after() -> None:
        _emit("settings", "info", f"{title}: d{slot}", {"device": device_id})   # nur das Pseudonym, nie Name/Adresse
        if retarget:
            _forget_history(device_id)
            poller().reset(device_id)
        elif retune:
            poller().retune(device_id)
        ensure_running()
    return {"id": device_id, "after": after}


def save_device(data: Any) -> dict:
    import clientdev
    if not isinstance(data, dict):
        raise DeviceError("JSON-Objekt erwartet")
    fields = {key: data[key] for key in ("name", *_CHECK_KEYS) if key in data}
    device_id = str(data.get("id") or "").strip()
    clientdev.ensure()
    with _DB_LOCK, store.transaction() as conn:
        saved = save_in(conn, {**fields, "id": device_id})
        # Der Name eines verknüpften Geräts steht beim Gerät. Hat es keinen, bleibt der Name nur bei der Prüfung.
        row = next(d for d in rows(conn) if d["id"] == saved["id"])
        if row["device"] and "name" in fields:
            conn.execute("UPDATE client_devices SET name=?, updated=? WHERE id=? AND name NOT IN ('', ?)",
                         (row["name"], time.time(), row["device"], row["name"]))
    clientdev._changed()
    saved["after"]()
    return public(_get(saved["id"]))


def delete_in(conn, device: dict) -> Callable[[], None]:
    """Eintrag samt Verlauf löschen, in der Transaktion des Aufrufers. Rückgabe: was nach dem Commit folgt."""
    device_id = device["id"]
    conn.execute("DELETE FROM own_devices WHERE id=?", (device_id,))
    conn.execute("DELETE FROM own_device_samples WHERE id=?", (device_id,))

    def after() -> None:
        _forget_history(device_id)
        poller().forget(device_id)
        _emit("settings", "info", f"Eigenes Gerät entfernt: {alias(device)}", {"device": device_id})
    return after


def delete_device(device_id: Any) -> bool:
    import clientdev
    device_id = str(device_id or "")
    if not _ID_RE.match(device_id):
        return False
    clientdev.ensure()
    with _DB_LOCK, store.transaction() as conn:
        existing = next((d for d in rows(conn) if d["id"] == device_id), None)
        if existing is None:
            return False
        after = delete_in(conn, existing)
        if existing["device"]:
            clientdev.drop_if_empty(conn, existing["device"])
    clientdev._changed()
    after()
    return True


def _store_sample(device_id: str, t: float, offset: float | None, ok: bool) -> None:
    try:
        _ensure()
        store.execute("INSERT INTO own_device_samples(id, t, offset, ok) VALUES (?, ?, ?, ?)",
                      (device_id, t, offset, 1 if ok else 0))
    except Exception:  # noqa: BLE001 – ein voller Datenträger darf die Prüfung nicht beenden
        pass


def prune(now: float | None = None) -> int:
    now = time.time() if now is None else now
    try:
        _ensure()
        removed = store.execute("DELETE FROM own_device_samples WHERE t < ? OR t > ?",
                                (now - HISTORY_RETENTION, now + FUTURE_SLACK))
        removed += store.execute("DELETE FROM own_device_samples WHERE id NOT IN (SELECT id FROM own_devices)")
        return removed
    except Exception:  # noqa: BLE001
        return 0


_HISTORY_CACHE: dict[tuple, tuple[float, list]] = {}
_HISTORY_LOCK = threading.Lock()


def history_of(device_id: str, seconds: float = 86400, now: float | None = None,
               points: int = HISTORY_POINTS) -> list:
    """Verlauf der Abweichung: [[Unix-Zeit, Sekunden oder None]], höchstens points Punkte – bei mehr je
    Zeitabschnitt der Wert mit der größten Abweichung (Ausreißer bleiben sichtbar). None = keine gültige Antwort.
    Verdichtet wird in SQLite (je Abschnitt eine Zeile) – auch bei 7 Tagen und vielen Geräten liest Python nur
    höchstens points Zeilen je Gerät. Punkte mit Zeitstempel in der Zukunft (Uhrsprung) bleiben draußen."""
    cached = now is None
    now = time.time() if now is None else now
    start, end = now - seconds, now + FUTURE_SLACK
    key = (store.path(), device_id, seconds, points)
    if cached:
        with _HISTORY_LOCK:
            hit = _HISTORY_CACHE.get(key)
        if hit is not None and 0 <= time.monotonic() - hit[0] < HISTORY_CACHE_TTL:
            return [list(p) for p in hit[1]]
    try:
        _ensure()
        count = store.query("SELECT count(*) FROM own_device_samples WHERE id=? AND t >= ? AND t <= ?",
                            (device_id, start, end))[0][0]
        if count <= points:
            rows = store.query("SELECT t, offset, ok FROM own_device_samples WHERE id=? AND t >= ? AND t <= ? "
                               "ORDER BY t", (device_id, start, end))
            return [[round(t), off if ok and isinstance(off, (int, float)) else None] for t, off, ok in rows]
        step = max(1.0, (end - start) / points)
        rows = store.query(
            "SELECT MAX(t), MIN(CASE WHEN ok THEN offset END), MAX(CASE WHEN ok THEN offset END) "
            "FROM own_device_samples WHERE id=? AND t >= ? AND t <= ? "
            "GROUP BY CAST((t - ?) / ? AS INTEGER) ORDER BY 1",
            (device_id, start, end, start, step))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for t, low, high in rows:
        values = [v for v in (low, high) if isinstance(v, (int, float))]
        out.append([round(t), max(values, key=abs) if values else None])
    if cached:   # nur der teure, verdichtete Fall – wenige Proben liest jede Abfrage frisch
        with _HISTORY_LOCK:
            if len(_HISTORY_CACHE) >= 4 * MAX_DEVICES:
                _HISTORY_CACHE.clear()
            _HISTORY_CACHE[key] = (time.monotonic(), out)
    return [list(p) for p in out]


def _forget_history(device_id: str) -> None:
    with _HISTORY_LOCK:
        for key in [k for k in _HISTORY_CACHE if k[1] == device_id]:
            _HISTORY_CACHE.pop(key, None)


# ---------------------------------------------------------------------------
# Eigene Adressen: Folgt das Gerät dieser Instanz?
# ---------------------------------------------------------------------------

_OWN: dict[str, Any] = {"t": None, "set": frozenset()}


def own_addresses(now: float | None = None) -> frozenset:
    """Adressen dieser Instanz und der eigenen Instanzen im Verbund: Interfaces, eingetragene Adresse dieser
    Instanz, IP-Adressen aus den Verbund-Einträgen. Kurz zwischengespeichert, keine Namensauflösung."""
    mono = time.monotonic() if now is None else now
    if _OWN["t"] is not None and mono - _OWN["t"] < OWN_TTL:
        return _OWN["set"]
    out: set[str] = set()
    try:
        import loopguard
        out.update(loopguard.interface_addresses())
    except Exception:  # noqa: BLE001
        pass
    own = server_ip()
    if own:
        out.add(own)
    try:
        import peers
        import urllib.parse
        for peer in peers.list_raw():
            host = urllib.parse.urlsplit(str(peer.get("url") or "")).hostname or ""
            ip = netguard.literal(host)
            if ip is not None:
                out.add(str(ip))
            if peer.get("ntp_address"):
                out.add(str(peer["ntp_address"]))
    except Exception:  # noqa: BLE001
        pass
    clean = set()
    for text in out:
        ip = netguard.parse(text)
        if ip is not None and not ip.is_unspecified and not ip.is_loopback:
            clean.add(str(netguard.unwrap(ip)))
    _OWN.update(t=mono, set=frozenset(clean))
    return _OWN["set"]


def _ipv6_refids(addresses) -> set[str]:
    """NTP-Referenz-ID für einen IPv6-Server: die ersten 4 Byte des MD5 der Adresse (RFC 5905)."""
    out = set()
    for text in addresses:
        ip = netguard.parse(text)
        if ip is not None and ip.version == 6:
            out.add(hashlib.md5(ip.packed, usedforsecurity=False).hexdigest()[:8].upper())
    return out


def refid_view(refid: Any, stratum: Any) -> dict:
    """Referenz-ID lesbar: Stratum 1 ein Kürzel („GPS“), sonst eine IPv4-Adresse (nur lokal angezeigt) oder ein
    Hash (IPv6-Quelle)."""
    if not isinstance(refid, str) or not _HEX8.match(refid):
        return {"refid": None, "refid_ip": None}
    raw = bytes.fromhex(refid)
    if stratum == 1:
        text = "".join(chr(b) for b in raw if 0x20 < b < 0x7F)
        return {"refid": text or refid.upper(), "refid_ip": None}
    if isinstance(stratum, int) and 2 <= stratum <= 15:
        return {"refid": str(ipaddress.IPv4Address(raw)), "refid_ip": str(ipaddress.IPv4Address(raw))}
    return {"refid": refid.upper(), "refid_ip": None}


def follows_ntp(refid: Any, stratum: Any, own: frozenset) -> bool | None:
    """Zeigt die Referenz-ID einer NTP-Antwort auf diese Instanz (oder eine im Verbund)? None = unbekannt."""
    if not own or not isinstance(refid, str) or not _HEX8.match(refid):
        return None
    if stratum == 1:
        return False   # eigene Referenzuhr am Gerät
    if not isinstance(stratum, int) or not 2 <= stratum <= 15:
        return None
    raw = bytes.fromhex(refid)
    if str(ipaddress.IPv4Address(raw)) in own:
        return True
    return refid.upper() in _ipv6_refids(own)


def follows_chrony(tracking: dict, sources: list[dict], own: frozenset) -> bool | None:
    if not own:
        return None
    ref_id = str(tracking.get("ref_id") or "")
    if ref_id == "7F7F0101":
        return False   # lokale Uhr (Inselbetrieb)
    if not tracking.get("stratum"):
        return None    # nicht synchron – keine Aussage
    selected = [s for s in sources if s.get("state") == "*"]
    names = {str(tracking.get("ref_name") or "")} | {str(s.get("name") or "") for s in selected}
    for name in names:
        ip = netguard.parse(name)
        if ip is not None and str(netguard.unwrap(ip)) in own:
            return True
    if _HEX8.match(ref_id) and str(ipaddress.IPv4Address(bytes.fromhex(ref_id))) in own:
        return True
    return False


# ---------------------------------------------------------------------------
# Abfragen
# ---------------------------------------------------------------------------

def ntp_port(env: dict | None = None) -> int:
    env = os.environ if env is None else env
    raw = str(env.get(NTP_PORT_ENV) or "").strip()
    if raw.isdigit() and 1 <= int(raw) <= 65535:
        return int(raw)
    return 123


def _resolve(host: str, timeout: float = RESOLVE_TIMEOUT) -> list:
    target = netguard.literal(host)
    if target is not None:
        return [target]
    if host == "localhost" or host.endswith(".localhost"):
        return [ipaddress.ip_address("127.0.0.1")]
    result: dict[str, Any] = {}

    def run() -> None:
        try:
            result["infos"] = socket.getaddrinfo(host, None, 0, socket.SOCK_DGRAM)
        except Exception as exc:  # noqa: BLE001
            result["error"] = exc

    worker = threading.Thread(target=run, daemon=True, name="owndevices-dns")
    worker.start()
    worker.join(max(0.0, timeout))
    if worker.is_alive():
        raise CheckError("Namensauflösung dauert zu lange")
    if "error" in result:
        raise CheckError("Name lässt sich nicht auflösen")
    out = []
    for _family, _kind, _proto, _name, sockaddr in result.get("infos") or []:
        ip = netguard.parse(str(sockaddr[0]).split("%", 1)[0])
        if ip is not None and ip not in out:
            out.append(ip)
    return out


def pick_target(address: str, resolver: Callable[[str], list] = _resolve) -> Any:
    """Erste erlaubte Adresse NACH der Namensauflösung – sonst CheckError (ohne die Adresse zu nennen)."""
    addresses = resolver(address)
    blocked = public = False
    for ip in addresses:
        why = target_reason(ip)
        if why is None:
            return ip
        if netguard.reason(ip, "notify") is None and not netguard.local_address(ip):
            public = True
        else:
            blocked = True
    if public and not blocked:
        raise CheckError("Name zeigt auf eine öffentliche Adresse. ntp-gui prüft nur Geräte im eigenen Netz")
    if addresses:
        raise CheckError("Ziel gesperrt (OUTBOUND_TARGETS, link-local oder Metadaten-Dienst)")
    raise CheckError("Name lässt sich nicht auflösen")


def check_ntp(ip, query: Callable[..., dict | None] | None = None) -> dict:
    address, port = egress.device_check_target(ip, "ntp", ntp_port())
    reply = (query or clientinfo.ntp_query)(address, port, timeout=NTP_TIMEOUT)
    if reply is None:
        raise CheckError(f"keine NTP-Antwort (UDP-Port {port})")
    if not isinstance(reply, dict):
        raise CheckError("NTP-Antwort ungültig")
    if reply.get("kod") is not None or reply.get("stratum") == 0 or reply.get("leap") == 3:
        raise UnsyncedError("antwortet, hat aber selbst keine gültige Zeit")
    offset, rtt, stratum = reply.get("offset"), reply.get("rtt"), reply.get("stratum")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(offset) \
            or abs(offset) >= MAX_OFFSET:
        raise CheckError("NTP-Antwort ohne gültige Zeit")
    if not isinstance(stratum, int) or isinstance(stratum, bool) or not 1 <= stratum <= 15:
        raise CheckError("NTP-Antwort mit ungültigem Stratum")
    refid = reply.get("refid") if isinstance(reply.get("refid"), str) and _HEX8.match(reply["refid"]) else None
    return {"offset_s": float(offset), "stratum": stratum, "refid_raw": refid,
            "rtt_s": float(rtt) if isinstance(rtt, (int, float)) and math.isfinite(rtt) else None,
            "ref_time": reply.get("ref_time"),
            "leap": reply.get("leap") if reply.get("leap") in (0, 1, 2) else None}


def run_chronyc(address: str, command: str, timeout: float = CHRONYC_TIMEOUT) -> str:
    """Ein lesender chronyc-Befehl an das Gerät (nie über eine Shell, keine Namensauflösung: -n, IP statt Name)."""
    binary = providers.binary("chronyc")
    try:
        proc = subprocess.run([binary, "-h", address, "-c", "-n", command], capture_output=True, timeout=timeout,
                              check=False, env={**os.environ, "LC_ALL": "C"})
    except subprocess.TimeoutExpired:
        raise CheckError("chronyc: keine Antwort (Zeitlimit)") from None
    except OSError:
        raise CheckError("chronyc nicht verfügbar") from None
    if len(proc.stdout) > MAX_OUTPUT:
        raise CheckError("chronyc: Antwort zu groß")
    out = proc.stdout.decode("utf-8", "replace")
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace")[:500].lower()
        if "not authorised" in err or "not authorized" in err:
            raise CheckError("chronyc: Das Gerät lässt diesen Server nicht fragen (cmdallow fehlt)")
        raise CheckError("chronyc: keine Antwort. Prüfe am Gerät UDP-Port 323 und bindcmdaddress/cmdallow")
    return out


def _finite(value: Any, limit: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or abs(value) >= limit:
        return None
    return float(value)


def check_chrony(ip, runner: Callable[[str, str], str] = run_chronyc) -> dict:
    address, _port = egress.device_check_target(ip, "chronyc", command="tracking")
    tracking = chrony.parse_tracking(runner(address, "tracking"))
    if not tracking or not _HEX8.match(str(tracking.get("ref_id") or "")):
        raise CheckError("chronyc: Antwort ungültig")
    stratum = tracking.get("stratum")
    if not isinstance(stratum, int) or not 0 <= stratum <= 16:
        raise CheckError("chronyc: Antwort ungültig")
    address, _port = egress.device_check_target(ip, "chronyc", command="sources")
    lines = runner(address, "sources").splitlines()
    if len([line for line in lines if line.strip()]) > MAX_SOURCES:
        raise CheckError("chronyc: zu viele Quellen")
    sources = []
    for src in chrony.parse_sources("\n".join(lines)):
        name = textsafe.clean(src.get("name") or "", 64)
        sources.append({"state": src.get("state") if src.get("state") in ("*", "+", "-", "?", "x", "~") else "?",
                        "name": name, "stratum": src.get("stratum") if isinstance(src.get("stratum"), int) else None,
                        "reach_percent": src.get("reach_percent")})
    offset = _finite(tracking.get("system_time_offset"), MAX_OFFSET)
    if not tracking.get("synchronised") and tracking.get("ref_id") != "7F7F0101":
        raise UnsyncedError("chrony auf dem Gerät ist nicht synchron")
    if offset is None:
        raise CheckError("chronyc: Antwort ohne gültige Abweichung")
    return {"offset_s": offset, "stratum": stratum, "refid_raw": str(tracking["ref_id"]).upper(),
            "ref_name": textsafe.clean(tracking.get("ref_name") or "", 64), "sources": sources,
            "leap": textsafe.clean(tracking.get("leap_status") or "", 32), "tracking": tracking,
            "rtt_s": None}


# ---------------------------------------------------------------------------
# Zeitplan, Zustand, Ereignisse
# ---------------------------------------------------------------------------

class Poller:
    """Prüft die Geräte in ihrem Intervall, gestaffelt, höchstens eines je tick(). Reine Logik: Uhr, Abfragen
    und emit lassen sich einspeisen."""

    def __init__(self, load: Callable[[], list[dict]] = list_raw, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time, resolver: Callable[[str], list] = _resolve,
                 ntp: Callable[..., dict] = check_ntp, chronyc: Callable[..., dict] = check_chrony,
                 own: Callable[[], frozenset] = own_addresses, emit: Callable[..., None] | None = None,
                 save: Callable[..., None] = _store_sample,
                 pinned: Callable[[], bool] = lambda: bool(server_ip())) -> None:
        self.load, self.clock, self.wall = load, clock, wall
        self.pinned = pinned
        self.resolver, self.ntp, self.chronyc, self.own = resolver, ntp, chronyc, own
        self.emit = emit if emit is not None else _emit
        self.save = save
        self.lock = threading.Lock()
        self.due: dict[str, float] = {}
        self.results: dict[str, dict] = {}
        self.alarms: dict[str, dict] = {}
        self.generation: dict[str, int] = {}
        self.quick_after = float("-inf")
        self.pruned = float("-inf")

    @staticmethod
    def _blank() -> dict:
        return {"state": "pending", "last_attempt": None, "last_ok": None, "error": None, "failures": 0,
                "offset_s": None, "rtt_s": None, "stratum": None, "refid": None, "refid_ip": None,
                "follows": None, "sources": None, "unsynced": False, "leap": None}

    @staticmethod
    def _blank_alarm() -> dict:
        return {"down": False, "fail_streak": 0, "off": False, "over_streak": 0, "under_streak": 0,
                "foreign": False, "foreign_streak": 0, "follow_streak": 0, "alias": "d?"}

    def _soon(self, device_id: str) -> None:
        now = self.clock()
        self.generation[device_id] = self.generation.get(device_id, 0) + 1
        when = max(now, self.quick_after)
        self.quick_after = when + QUICK_GAP
        self.due[device_id] = when

    def reset(self, device_id: str) -> None:
        self._close_alarms(device_id, "Eintrag geändert")
        with self.lock:
            self.results.pop(device_id, None)
            self._soon(device_id)

    def retune(self, device_id: str) -> None:
        with self.lock:
            self._soon(device_id)
            alarm = self.alarms.get(device_id)
            if alarm is not None:
                alarm.update(over_streak=0, under_streak=0, foreign_streak=0, follow_streak=0)

    def forget(self, device_id: str) -> None:
        self._close_alarms(device_id, "Eintrag entfernt")
        with self.lock:
            for table in (self.due, self.results, self.generation, self.alarms):
                table.pop(device_id, None)

    def close_all(self, why: str) -> None:
        """Ausgeschaltet: Meldungen schließen und alle Ergebnisse verwerfen – nichts Altes bleibt als aktuell
        stehen (Kacheln, /metrics). Eine gerade laufende Prüfung verwirft ihr Ergebnis (Generation)."""
        with self.lock:
            ids = list(self.alarms)
        for device_id in ids:
            self._close_alarms(device_id, why)
        with self.lock:
            for device_id in set(self.results) | set(self.due) | set(self.generation):
                self.generation[device_id] = self.generation.get(device_id, 0) + 1
            self.due.clear()
            self.results.clear()

    def refollow(self) -> None:
        """Adresse dieser Instanz geändert: „folgt ntp-gui“ bis zur nächsten Prüfung unbekannt."""
        with self.lock:
            for res in self.results.values():
                res["follows"] = None
            for alarm in self.alarms.values():
                alarm.update(foreign_streak=0, follow_streak=0)

    def status_of(self, device_id: str, interval: float | None = None) -> dict:
        """Zustand eines Geräts. Mit interval: ein Ergebnis, das länger als STALE_ROUNDS Intervalle (mindestens
        STALE_MIN s) zurückliegt, gilt als veraltet (state „stale“, ohne Messwerte)."""
        with self.lock:
            res = dict(self.results.get(device_id) or self._blank())
            alarm = dict(self.alarms.get(device_id) or self._blank_alarm())
        last = res.get("last_attempt")
        if interval is not None and isinstance(last, (int, float)) and res["state"] != "pending" \
                and self.wall() - last > max(STALE_MIN, STALE_ROUNDS * float(interval)):
            res.update(state="stale", offset_s=None, rtt_s=None, follows=None, sources=None, stratum=None,
                       refid=None, refid_ip=None, leap=None, unsynced=False, error=None)
        res["alarms"] = {"down": alarm["down"], "off": alarm["off"], "foreign": alarm["foreign"]}
        return res

    def _schedule(self, devices: list[dict]) -> list[dict]:
        now = self.clock()
        ids = [d["id"] for d in devices]
        with self.lock:
            for stale in set(self.due) - set(ids):
                for table in (self.due, self.results, self.generation, self.alarms):
                    table.pop(stale, None)
            fresh = [d for d in devices if d["id"] not in self.due]
            step = NTP_MIN_INTERVAL / max(1, len(fresh))
            for n, dev in enumerate(fresh):
                self.due[dev["id"]] = now + n * step
            due = [d for d in devices if self.due.get(d["id"], now) <= now]
        return sorted(due, key=lambda d: self.due.get(d["id"], now))

    def tick(self) -> int:
        """Höchstens EIN fälliges Gerät prüfen (Drosselung). Gibt die Zahl der Prüfungen zurück."""
        try:
            devices = self.load()
        except Exception:  # noqa: BLE001
            return 0
        due = self._schedule(devices)
        mono = self.clock()
        if mono - self.pruned >= PRUNE_EVERY:
            self.pruned = mono
            prune(self.wall())
        if not due:
            return 0
        device = due[0]
        start = self.clock()
        interval = max(min_interval(device["kind"]), int(device.get("interval_s") or 0))
        with self.lock:
            self.due[device["id"]] = start + interval
        self.check(device)
        return 1

    def check(self, device: dict) -> dict:
        now = self.wall()
        with self.lock:
            generation = self.generation.get(device["id"], 0)
        error, unsynced, result = None, False, None
        try:
            ip = pick_target(device["address"], self.resolver)
            result = self.chronyc(ip) if device["kind"] == "chrony" else self.ntp(ip)
        except UnsyncedError as exc:
            error, unsynced = textsafe.clean(exc, 200), True
        except CheckError as exc:
            error = textsafe.clean(exc, 200)
        except egress.DeviceRejected:
            error = "Ziel gesperrt"
        except Exception:  # noqa: BLE001 – nie den Thread verlieren
            error = "Prüfung fehlgeschlagen"
        follows = None
        if result is not None:
            own = self.own()
            if device["kind"] == "chrony":
                follows = follows_chrony(result.get("tracking") or {}, result.get("sources") or [], own)
            else:
                follows = follows_ntp(result.get("refid_raw"), result.get("stratum"), own)
            if follows is False and not self.pinned():
                # Ohne eingetragene Adresse dieser Instanz kennt ntp-gui nur die eigenen Interfaces – im
                # Docker-Bridge-Netz die Container-Adresse, die kein Gerät als Quelle sieht. „folgt“ lässt sich
                # dann bestätigen, „folgt nicht“ nicht (sonst Fehlalarm für jedes richtig eingestellte Gerät).
                follows = None
        events: list[tuple] = []
        with self.lock:
            if self.generation.get(device["id"], 0) != generation:
                return self._blank()
            res = self.results.setdefault(device["id"], self._blank())
            res["last_attempt"] = now
            if result is not None:
                view = refid_view(result.get("refid_raw"), result.get("stratum"))
                if device["kind"] == "chrony":
                    name = result.get("ref_name") or ""
                    view = {"refid": name or view["refid"], "refid_ip": name if netguard.parse(name) else None}
                res.update(state="ok", last_ok=now, error=None, failures=0, offset_s=result["offset_s"],
                           rtt_s=result.get("rtt_s"), stratum=result.get("stratum"), follows=follows,
                           sources=result.get("sources"), unsynced=False, leap=result.get("leap"), **view)
            else:
                res.update(state="unsynced" if unsynced else "error", error=error, failures=res["failures"] + 1,
                           offset_s=None, rtt_s=None, follows=None, sources=None, unsynced=unsynced,
                           refid=None, refid_ip=None, stratum=0 if unsynced else None, leap=None)
            events = self._judge(device, res)
            out = dict(res)
        self.save(device["id"], now, out.get("offset_s"), out["state"] == "ok")
        for event in events:
            self.emit(*event)
        return out

    def _judge(self, device: dict, res: dict) -> list[tuple]:
        alarm = self.alarms.setdefault(device["id"], self._blank_alarm())
        name = alias(device)
        alarm["alias"] = name
        out: list[tuple] = []
        reached = res["state"] in ("ok", "unsynced")
        # Erreichbarkeit
        if reached:
            alarm["fail_streak"] = 0
            if alarm["down"]:
                alarm["down"] = False
                out.append(self._event(device, "down", "info", f"Eigenes Gerät {name} wieder erreichbar – behoben",
                                       True))
        else:
            alarm["fail_streak"] += 1
            if not alarm["down"] and alarm["fail_streak"] >= CONFIRM:
                alarm["down"] = True
                out.append(self._event(device, "down", "warn", f"Eigenes Gerät {name} nicht erreichbar", False))
        # Abweichung (eine Runde ohne Ergebnis unterbricht die Folge)
        offset = res.get("offset_s")
        if res["state"] == "ok" or res["state"] == "unsynced":
            tolerance = float(device.get("tolerance_ms") or DEFAULT_TOLERANCE_MS)
            over = res["state"] == "unsynced" or abs(offset) * 1000.0 > tolerance
            if over:
                alarm.update(over_streak=alarm["over_streak"] + 1, under_streak=0)
            else:
                alarm.update(under_streak=alarm["under_streak"] + 1, over_streak=0)
            limit = numfmt.number(tolerance, 3, group=False)
            if over and not alarm["off"] and alarm["over_streak"] >= CONFIRM:
                alarm["off"] = True
                title = (f"Eigenes Gerät {name} hat keine gültige Zeit" if res["state"] == "unsynced"
                         else f"Eigenes Gerät {name}: Abweichung über Toleranz ({_offset_text(offset)}, "
                              f"Toleranz {limit} ms)")
                out.append(self._event(device, "offset", "warn", title, False))
            elif not over and alarm["off"] and alarm["under_streak"] >= CONFIRM:
                alarm["off"] = False
                out.append(self._event(device, "offset", "info",
                                       f"Eigenes Gerät {name}: Abweichung wieder innerhalb der Toleranz ({limit} ms) "
                                       "– behoben", True))
        else:
            alarm.update(over_streak=0, under_streak=0)
        # Folgt ntp-gui?
        follows = res.get("follows")
        if not device.get("expect_follow") or follows is None:
            alarm.update(foreign_streak=0, follow_streak=0)
            if alarm["foreign"] and not device.get("expect_follow"):
                alarm["foreign"] = False
                out.append(self._event(device, "follow", "info",
                                       f"Meldung zu eigenem Gerät {name} beendet – es soll ntp-gui nicht mehr folgen",
                                       True, quiet=True))
        elif follows is False:
            alarm.update(foreign_streak=alarm["foreign_streak"] + 1, follow_streak=0)
            if not alarm["foreign"] and alarm["foreign_streak"] >= CONFIRM:
                alarm["foreign"] = True
                out.append(self._event(device, "follow", "warn", f"Eigenes Gerät {name} folgt nicht ntp-gui", False))
        else:
            alarm.update(follow_streak=alarm["follow_streak"] + 1, foreign_streak=0)
            if alarm["foreign"] and alarm["follow_streak"] >= CONFIRM:
                alarm["foreign"] = False
                out.append(self._event(device, "follow", "info", f"Eigenes Gerät {name} folgt wieder ntp-gui – behoben",
                                       True))
        return out

    @staticmethod
    def _event(device: dict, what: str, level: str, title: str, resolves: bool, quiet: bool = False) -> tuple:
        data = {"subject": f"{device['id']}:{what}", "device": device["id"], "resolves": resolves}
        if quiet or device.get("muted"):
            data["notify"] = False
        return ("device", level, title, data, "owndevices")

    def _close_alarms(self, device_id: str, why: str) -> None:
        """Offene Meldungen eines entfernten oder geänderten Eintrags still schließen (nur Protokoll)."""
        with self.lock:
            alarm = self.alarms.pop(device_id, None)
        if not alarm:
            return
        device = {"id": device_id}
        for what, flag in (("down", "down"), ("offset", "off"), ("follow", "foreign")):
            if alarm.get(flag):
                self.emit(*self._event(device, what, "info",
                                       f"Meldung zu eigenem Gerät {alarm['alias']} beendet – {why}", True, quiet=True))


def _offset_text(offset: float) -> str:
    if abs(offset) < 1.0:
        return numfmt.ms(offset, 2, signed=True)
    if abs(offset) < 86400.0:
        return f"{numfmt.number(offset, 1, signed=True)} s"
    return f"{numfmt.number(offset / 86400.0, 1, signed=True)} Tage"


# ---------------------------------------------------------------------------
# Thread: nur eingeschaltet und mit mindestens einem Gerät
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


def _wanted() -> bool | None:
    """Soll der Thread laufen? None = gerade nicht lesbar (dann weiterlaufen)."""
    try:
        return enabled() and len(list_raw()) > 0
    except Exception:  # noqa: BLE001
        return None


def _run(poll: Poller, stop: threading.Event) -> None:
    global _THREAD
    while not stop.is_set():
        with _START_LOCK:
            wanted = _wanted()
            if wanted is False:
                if _THREAD is threading.current_thread():
                    _THREAD = None
                return
        if wanted:
            try:
                poll.tick()
            except Exception as exc:  # noqa: BLE001
                print(f"[web] Eigene Geräte: {type(exc).__name__}", flush=True)
        stop.wait(TICK)


def ensure_running() -> bool:
    global _THREAD
    poll = poller()
    with _START_LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return True
        if not _wanted():
            return False
        _THREAD = threading.Thread(target=_run, args=(poll, _STOP), daemon=True, name="owndevices")
        _THREAD.start()
        return True


def start() -> bool:
    """Beim Start des Servers: nur eingeschaltet und mit Eintrag ein Thread – sonst kein Paket."""
    return ensure_running()


# ---------------------------------------------------------------------------
# Snippet für chrony-Geräte, API, Metriken, Diagnose
# ---------------------------------------------------------------------------

DEVICE_PLACEHOLDER = "<IP-des-Geräts>"
SERVER_PLACEHOLDER = "<IP-dieser-Instanz>"


def _snippet_parts(device_address: str, own_ip: str) -> tuple[str, str]:
    dev = netguard.parse(device_address)
    return (str(dev) if dev is not None else DEVICE_PLACEHOLDER), (own_ip or SERVER_PLACEHOLDER)


def snippet(device_address: str, own_ip: str) -> str:
    """Zeilen für chrony.conf auf dem Gerät – NUR Kommentare und chrony-Direktiven (der Block wird so in die Datei
    kopiert; eine Shell-Zeile darin wäre für chronyd eine ungültige Direktive). Abfragen nur von dieser Instanz,
    nur lesend (chronyd erlaubt aus dem Netz ohnehin keine Änderungen). bindcmdaddress ersetzt die IPv4-Bindung
    an 127.0.0.1 (je Adressfamilie gilt eine Direktive)."""
    bind, own = _snippet_parts(device_address, own_ip)
    dev = netguard.parse(device_address)
    family = ("IPv6", "::1") if dev is not None and dev.version == 6 else ("IPv4", "127.0.0.1")
    return ("# /etc/chrony/chrony.conf (oder /etc/chrony.conf) auf dem Gerät\n"
            f"# Abfragen (UDP 323) über {family[0]} an der LAN-Adresse des Geräts erlauben, statt {family[1]} …\n"
            f"bindcmdaddress {bind}\n"
            "# … aber nur von diesem ntp-gui aus und nur lesend\n"
            f"cmdallow {own}\n")


def snippet_shell(device_address: str, own_ip: str) -> str:
    """Befehle zum Snippet – getrennt von chrony.conf: Neustart auf dem Gerät, Test von dieser Instanz aus."""
    bind, _own = _snippet_parts(device_address, own_ip)
    return ("# auf dem Gerät: chronyd neu starten\n"
            "sudo systemctl restart chrony   # bzw. chronyd\n"
            "# Test von diesem Server aus\n"
            f"chronyc -h {bind} tracking\n")


def public(device: dict, status: dict | None = None, seconds: float = 86400) -> dict:
    st = status if status is not None else _status(device)
    return {"id": device["id"], "alias": alias(device), "name": device["name"], "address": device["address"],
            "kind": device["kind"], "kind_label": LABEL.get(device["kind"], device["kind"]),
            "interval_s": device["interval_s"], "tolerance_ms": device["tolerance_ms"],
            "expect_follow": bool(device.get("expect_follow", True)), "status": st,
            "history": history_of(device["id"], seconds),
            "snippet": snippet(device["address"], server_ip()) if device["kind"] == "chrony" else None,
            "snippet_shell": snippet_shell(device["address"], server_ip()) if device["kind"] == "chrony" else None}


def _status(device: dict, on: bool | None = None) -> dict:
    """Zustand für Kachel und /metrics: ausgeschaltet nie ein Messwert, alte Ergebnisse als veraltet."""
    if not (enabled() if on is None else on):
        st = Poller._blank()
        st["alarms"] = {"down": False, "off": False, "foreign": False}
        st["state"] = "off"
        return st
    return poller().status_of(device["id"], max(min_interval(device["kind"]), int(device.get("interval_s") or 0)))


def api_payload(seconds: Any = 86400) -> dict:
    text = str(seconds).strip() if isinstance(seconds, (int, str)) and not isinstance(seconds, bool) else ""
    seconds = int(text) if text in {str(r) for r in RANGES} else 86400
    try:
        devices = list_raw()
    except Exception:  # noqa: BLE001
        devices = []
    return {"enabled": enabled(), "server_ip": server_ip(), "devices": [public(d, seconds=seconds) for d in devices],
            "limits": {"devices": MAX_DEVICES}, "running": running(), "outbound_targets": netguard.mode(),
            "min_interval_s": {"ntp": NTP_MIN_INTERVAL, "chrony": CHRONY_MIN_INTERVAL},
            "tolerance_default_ms": DEFAULT_TOLERANCE_MS, "confirm": CONFIRM, "range": seconds,
            "ranges": list(RANGES), "kinds": [{"key": k, "label": LABEL[k]} for k in KINDS]}


def metrics_info() -> list[dict]:
    """Für /metrics: je Gerät Pseudonym, Zustand, Abweichung, folgt ja/nein – keine Namen, keine Adressen."""
    if not enabled():
        return []   # ausgeschaltet: keine Zeilen – nichts Altes sieht in Prometheus gesund aus
    try:
        devices = list_raw()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for dev in devices:
        st = _status(dev, True)
        out.append({"alias": alias(dev), "state": st.get("state"), "offset_s": st.get("offset_s"),
                    "follows": st.get("follows")})
    return out


def diagnostics_info() -> dict:
    """Für das Diagnosepaket: Schalter, Anzahl, Arten und Zustände – nie Namen oder Adressen."""
    try:
        devices = list_raw()
    except Exception:  # noqa: BLE001
        return {"an": False, "anzahl": 0}
    return {"an": enabled(), "anzahl": len(devices), "laeuft": running(),
            "geraete": [{"pseudonym": alias(d), "art": d["kind"], "zustand": _status(d).get("state")}
                        for d in devices]}


def export_names() -> list[str]:
    """Namen und Hostnamen der Geräte – das Diagnosepaket ersetzt sie, falls sie irgendwo auftauchen."""
    try:
        devices = list_raw()
    except Exception:  # noqa: BLE001
        return []
    out = set()
    for dev in devices:
        out.add(dev["name"])
        if netguard.parse(dev["address"]) is None:
            out.add(dev["address"])
    return sorted(n for n in out if n)
