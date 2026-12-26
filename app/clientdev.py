"""Geräteverwaltung (1.20): Name, Notiz, Regel und Stumm hängen am Gerät, nicht mehr an der IP-Adresse.

Zwei Tabellen: client_devices (Name, Notiz, Regel) und client_addresses (welche Adresse von wann bis wann). Eine Zeile gibt es
nur für Geräte, zu denen du etwas angelegt hast – alle anderen sind einfach ihre Adresse. Sonst füllten gefälschte Absender
die Tabelle.

Wem eine Adresse gerade gehört, entscheidet owner() bei jedem Lesen: Fragt dort eine fremde MAC, gelten Name und Regel sofort
nicht mehr. learn() läuft im Takt des Servers und hält das fest: Es trennt Adressen ab, an denen dauerhaft ein anderes Gerät
fragt, und lässt ein Gerät auf eine neue Adresse umziehen – aber nur, wenn alles dafür spricht. Im Zweifel bleibt es bei
einem Vorschlag: Ein Name am falschen Gerät ist schlimmer als ein fehlender.

Lernen heißt mitlesen, was ohnehin ankommt. Nichts hier sendet ein Paket. MAC-Adressen und Namen bleiben lokal: Ereignisse
tragen nur die Adresse und eine zufällige Geräte-ID, in Antworten der API steht nie eine MAC aus diesem Modul.

Sperren immer in dieser Reihenfolge: owndevices._DB_LOCK, store.lock, ClientTable.lock.
"""

from __future__ import annotations

import ipaddress
import json
import re
import secrets
import sys
import threading
import time
from typing import Any, Callable, Iterable

import clientmon
import store

SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS client_devices (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
        silent_h REAL, offset_ms REAL, offset_min INTEGER NOT NULL DEFAULT 0,
        mute INTEGER NOT NULL DEFAULT 0, expect TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT '{}',
        auto INTEGER NOT NULL DEFAULT 1,
        created REAL NOT NULL, updated REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS client_addresses (
        ip TEXT NOT NULL, device TEXT NOT NULL,
        mac TEXT NOT NULL DEFAULT '',
        how TEXT NOT NULL,
        since REAL NOT NULL, seen REAL, until REAL);
    CREATE UNIQUE INDEX IF NOT EXISTS client_addresses_now ON client_addresses(ip) WHERE until IS NULL;
    CREATE INDEX IF NOT EXISTS client_addresses_device ON client_addresses(device);
    CREATE TABLE IF NOT EXISTS client_removed (ip TEXT PRIMARY KEY, t REAL NOT NULL);
    """,
]
HOW = ("alt", "name", "mac", "hand")   # übernommen, benannt, selbst gelernt, von Hand verbunden

MAX_DEVICES = 4 * clientmon.MAX_CLIENTS
MAX_ADDRESSES = 32
MAX_REMOVED = 8000
MAX_ITEMS = 200
CACHE_TTL = 30.0
DAY = 86400.0
LEARN_EVERY = 10.0
SPLIT_AFTER = 60.0          # fremde MAC erst nach so vielen Sekunden (und zwei Anfragen) endgültig abtrennen
QUIET_MIN, QUIET_MAX = 3600.0, DAY
KNOWN_FOR = DAY             # so lange muss ntp-gui eine MAC kennen, bevor ihr der Name folgt
V6_QUIET = 7 * DAY
KEEP_ENDED = 30 * DAY
NEW_FOR = 7 * DAY
SEEN_EVERY = 300.0
CLEAN_EVERY = 3600.0
SLACK = 2.0                 # chronyd nennt „zuletzt gefragt“ in ganzen Sekunden
UNSURE = 7200.0             # so lange nach dem Update bleibt offen, ob hinter einer MAC mehrere Geräte stehen
FOREVER = float("inf")

ID_RE = re.compile(r"^[a-f0-9]{10}$")
MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")


# ---------------------------------------------------------------------------
# Tabellen anlegen, Stand aus 1.19 übernehmen
# ---------------------------------------------------------------------------

_READY: dict[str, Any] = {"db": None}
_READY_LOCK = threading.Lock()


def ensure(again: bool = False) -> None:
    """Tabellen anlegen und Namen/Regeln je IP (bis 1.19) auf Geräte umstellen. Je Datenbank einmal nach dem Start, mit again
    in jedem Fall (Sicherung)."""
    path = store.path()
    if _READY["db"] == path and not again:
        return
    import clients3
    import owndevices
    with store.lock(), _READY_LOCK:
        if _READY["db"] == path and not again:
            return
        clients3._migrate(store)
        store.migrate("clientdev", SCHEMA)
        store.migrate("owndevices", owndevices._SCHEMA)
        if store.query("SELECT 1 FROM clientmon_meta UNION ALL SELECT 1 FROM client_rules LIMIT 1"):
            if store.connect().in_transaction:
                adopt(store.connect())
            else:
                with store.transaction() as conn:
                    adopt(conn)
        _READY["db"] = path
    drop_cache()


def adopt(conn) -> int:
    """Zeilen aus clientmon_meta und client_rules (bis 1.19 und ältere Sicherungen) in Geräte umwandeln und dort löschen.

    Läuft in der Transaktion des Aufrufers; ein zweiter Lauf findet nichts mehr. Gehört die Adresse schon einem Gerät (auf
    1.19 zurückgegangen, dort umbenannt, wieder aktualisiert), gilt der jüngere Stand. Fragt dort inzwischen eine fremde MAC,
    meint er das neue Gerät: Das alte behält seine Angaben und verliert die Adresse."""
    import clientinfo
    old: dict[str, dict] = {}
    for ip, *values in conn.execute("SELECT ip, name, note, updated FROM main.clientmon_meta").fetchall():
        old.setdefault(ip, {})["meta"] = values
    for ip, *values in conn.execute("SELECT ip, silent_h, offset_ms, offset_min, mute, expect, state, updated "
                                    "FROM main.client_rules").fetchall():
        old.setdefault(ip, {})["rule"] = values
    count = 0
    for ip, parts in old.items():
        addr = clientinfo.clean_ip(ip)
        if addr is None:
            continue
        name, note, meta_t = parts.get("meta") or ("", "", None)
        rule = parts.get("rule")
        rule_t = rule[-1] if rule else None
        found = conn.execute("SELECT d.id, d.updated, a.rowid, a.mac FROM main.client_addresses a JOIN main.client_devices d ON d.id = a.device "
                             "WHERE a.ip = ? AND a.until IS NULL", (addr,)).fetchone()
        mac, since, before = _stored_mac(conn, addr), 0.0, -FOREVER
        changed = max(meta_t or 0, rule_t or 0)
        if found is not None:
            device, before, rowid, own_mac = found
            if changed > before and own_mac and mac and mac != gateway_mac() and conn.execute(
                    "SELECT 1 FROM main.client_addresses WHERE device = ? AND mac = ?", (device, mac)).fetchone() is None:
                conn.execute("UPDATE main.client_addresses SET until = max(since, coalesce(seen, since)) WHERE rowid = ?", (rowid,))
                found, since = None, changed
        if found is None:
            conn.execute("DELETE FROM main.client_addresses WHERE ip = ? AND until IS NULL", (addr,))
            device = secrets.token_hex(5)
            conn.execute("INSERT INTO main.client_devices(id, created, updated) VALUES(?, ?, ?)",
                         (device, changed, changed))
            conn.execute("INSERT INTO main.client_addresses(ip, device, mac, how, since) VALUES(?, ?, ?, 'alt', ?)",
                         (addr, device, mac, since))
        if meta_t is not None and meta_t > before:
            conn.execute("UPDATE main.client_devices SET name=?, note=?, updated=max(updated, ?) WHERE id=?",
                         (name or "", note or "", meta_t, device))
        if rule is not None and rule_t > before:
            silent_h, offset_ms, offset_min, mute, expect, state, _t = rule
            conn.execute("UPDATE main.client_devices SET silent_h=?, offset_ms=?, offset_min=?, mute=?, expect=?, state=?, "
                         "updated=max(updated, ?) WHERE id=?",
                         (silent_h, offset_ms, offset_min or 0, mute or 0, expect or "",
                          json.dumps(_alarm_places(_json(state), addr)), rule_t, device))
        count += 1
    if old:
        conn.execute("DELETE FROM main.clientmon_meta")
        conn.execute("DELETE FROM main.client_rules")
    return count


def _stored_mac(conn, ip: str) -> str:
    row = conn.execute("SELECT data FROM main.clientmon_clients WHERE ip = ?", (ip,)).fetchone()
    mac = _json(row[0]).get("mac") if row else None
    return mac if isinstance(mac, str) and MAC_RE.match(mac) else ""


def _json(text: Any) -> dict:
    try:
        value = json.loads(text or "{}")
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def _alarm_places(state: dict, ip: str) -> dict:
    """Offener Alarm: unter welcher Adresse er gemeldet wurde – die Entwarnung braucht später denselben Betreff."""
    out = dict(state)
    for kind in ("silent", "offset"):
        if out.get(kind):
            out.setdefault(f"{kind}_at", ip)
    return out


def tidy_restored(conn) -> None:
    """Nach dem Einspielen einer Sicherung, in derselben Transaktion: übernehmen und Verwaistes entfernen."""
    conn.execute("DELETE FROM main.client_addresses WHERE device NOT IN (SELECT id FROM main.client_devices)")
    adopt(conn)
    conn.execute("DELETE FROM main.client_devices WHERE rowid IN (SELECT rowid FROM main.client_devices ORDER BY rowid "
                 "LIMIT -1 OFFSET ?)", (MAX_DEVICES,))
    conn.execute("DELETE FROM main.client_addresses WHERE device NOT IN (SELECT id FROM main.client_devices) OR rowid IN "
                 "(SELECT rowid FROM (SELECT rowid, row_number() OVER (PARTITION BY device ORDER BY until IS NULL DESC, until DESC) "
                 "AS n FROM main.client_addresses) WHERE n > ?)", (MAX_ADDRESSES,))
    conn.execute("DELETE FROM main.client_removed")
    conn.execute("UPDATE main.own_devices SET device = NULL WHERE device <> '' "
                 "AND device NOT IN (SELECT id FROM main.client_devices)")
    conn.execute("DELETE FROM main.client_devices WHERE id NOT IN (SELECT device FROM main.client_addresses) "
                 "AND id NOT IN (SELECT device FROM main.own_devices WHERE device IS NOT NULL)")


# ---------------------------------------------------------------------------
# Stand der Tabellen (30 s im Speicher, nach jeder Änderung neu)
# ---------------------------------------------------------------------------

_DEVICE_COLS = ("id", "name", "note", "silent_h", "offset_ms", "offset_min", "mute", "expect", "state", "auto", "created", "updated")
_SPAN_COLS = ("rowid", "ip", "device", "mac", "how", "since", "seen", "until")


class State:
    """Lesestand aller Geräte. now: {ip: laufender Abschnitt}, ended: {ip: jüngster beendeter}, past: alle beendeten, by_mac: {mac: {Geräte}}."""

    def __init__(self, conn) -> None:
        self.devices: dict[str, dict] = {}
        for row in conn.execute(f"SELECT {', '.join(_DEVICE_COLS)} FROM client_devices"):
            dev = dict(zip(_DEVICE_COLS, row))
            dev.update(mute=bool(dev["mute"]), auto=bool(dev["auto"]), state=_json(dev["state"]))
            self.devices[dev["id"]] = dev
        self.now: dict[str, dict] = {}
        self.ended: dict[str, dict] = {}
        self.past: dict[str, list] = {}
        self.spans: dict[str, list] = {}
        self.macs: dict[str, set] = {}
        self.by_mac: dict[str, set] = {}
        for row in conn.execute(f"SELECT {', '.join(_SPAN_COLS)} FROM client_addresses ORDER BY since, rowid"):
            span = dict(zip(_SPAN_COLS, row))
            if span["device"] not in self.devices:
                continue
            self.spans.setdefault(span["device"], []).append(span)
            if span["until"] is None:
                self.now[span["ip"]] = span
            else:
                self.past.setdefault(span["ip"], []).append(span)
                if span["ip"] not in self.ended or span["until"] >= self.ended[span["ip"]]["until"]:
                    self.ended[span["ip"]] = span
            if span["mac"]:
                self.macs.setdefault(span["device"], set()).add(span["mac"])
                self.by_mac.setdefault(span["mac"], set()).add(span["device"])
        self.removed: dict[str, float] = dict(conn.execute("SELECT ip, t FROM client_removed").fetchall())
        try:
            self.checks = {device: own for own, device in
                           conn.execute("SELECT id, device FROM own_devices WHERE device <> '' ORDER BY slot DESC")}
        except Exception:  # noqa: BLE001 – ohne die Prüfungen bleiben die Geräte trotzdem lesbar
            self.checks = {}

    def current(self, device: str) -> list[dict]:
        return [s for s in self.spans.get(device, ()) if s["until"] is None]


_CACHE: dict[str, Any] = {"db": None, "t": 0.0, "data": None}


def state(fresh: bool = False) -> State:
    ensure()
    path = store.path()
    now = time.monotonic()
    data = _CACHE["data"]
    if not fresh and data is not None and _CACHE["db"] == path and now - _CACHE["t"] < CACHE_TTL:
        return data
    conn = store.connect()
    with store.lock():
        data = State(conn)
        if not conn.in_transaction:   # ein Zwischenstand gehört nicht in den Speicher
            _CACHE.update(db=path, t=now, data=data)
        return data


def drop_cache() -> None:
    _CACHE.update(db=None, data=None)


def reset() -> None:
    """Alles Gemerkte verwerfen (nach dem Einspielen einer Sicherung, Tests)."""
    drop_cache()
    _READY["db"] = None
    clientmon._STORED_MACS["key"] = None
    _NEUTRAL.update(db=None, macs=frozenset(), shared=frozenset(), gateway=None)
    _SEEN_SHARED.clear()
    _RESTARTED.clear()
    _HEARD.clear()
    _TIMES.update(learn=None, seen=None, clean=None)


def _changed() -> None:
    """Nach dem Commit: Zwischenspeicher leeren. Der Filter der Nachrichten merkt sich bekannte Namen 10 min – ein neuer
    Name muss sofort gelten, sonst ginge er in der nächsten Meldung im Klartext hinaus."""
    drop_cache()
    clients3_mod = sys.modules.get("clients3")
    if clients3_mod is not None:
        clients3_mod._QUALITY_CACHE.update(t=None, data=None)
    notify_mod = sys.modules.get("notify")
    if notify_mod is not None and isinstance(getattr(notify_mod, "_KNOWN", None), dict):
        notify_mod._KNOWN["t"] = float("-inf")


# ---------------------------------------------------------------------------
# Welche MAC sagt nichts über das Gerät? (Router, Repeater, Proxy-ARP)
# ---------------------------------------------------------------------------

_NEUTRAL: dict[str, Any] = {"db": None, "macs": frozenset(), "shared": frozenset(), "gateway": None}
_SEEN_SHARED: set[str] = set()     # einmal als geteilt erkannt – gilt bis zum Neustart (dauerhaft: auto = 0 am Gerät)
_GATEWAY: dict[str, Any] = {"t": None, "mac": None}


def _version(ip: str) -> int:
    return 6 if ":" in ip else 4


def _eui64(ip: str) -> str | None:
    """MAC, die in einer IPv6-Adresse nach EUI-64 steckt – sonst None."""
    try:
        raw = ipaddress.IPv6Address(ip).packed[8:]
    except ValueError:
        return None
    if raw[3:5] != b"\xff\xfe":
        return None
    return ":".join(f"{b:02x}" for b in (raw[0] ^ 2, raw[1], raw[2], raw[5], raw[6], raw[7]))


def gateway_mac() -> str | None:
    """MAC des Standard-Gateways aus der ARP-Tabelle des Kernels – nur gelesen, kein Paket."""
    now = time.monotonic()
    if _GATEWAY["t"] is not None and now - _GATEWAY["t"] < 60.0:
        return _GATEWAY["mac"]
    mac = None
    gateway = clientmon.default_gateway()
    if gateway:
        try:
            with open("/proc/net/arp", encoding="ascii") as handle:
                for line in handle:
                    parts = line.split()
                    if len(parts) >= 4 and parts[0] == gateway and MAC_RE.match(parts[3].lower()):
                        mac = parts[3].lower()
        except (OSError, ValueError):
            pass
    _GATEWAY.update(t=now, mac=mac if mac != "00:00:00:00:00:00" else None)
    return _GATEWAY["mac"]


def _shared_macs(entries: dict[str, dict], st: State) -> set[str]:
    """MAC-Adressen, hinter denen mehrere Geräte (oder mehrere Adressen zugleich) stehen."""
    groups: dict[str, list] = {}
    for ip, entry in entries.items():
        mac = entry.get("mac")
        if mac:
            groups.setdefault(mac, []).append((ip, entry))
    out = set()
    for mac, members in groups.items():
        spans, local = [], 0
        for ip, entry in members:
            if _version(ip) == 6:
                named = _eui64(ip)
                if named is not None and named != mac:
                    out.add(mac)      # reicht Pakete eines anderen Geräts weiter
                local += ip.startswith("fe80:")
                continue
            start, end = entry.get("mac_watch"), entry.get("last_seen")
            if isinstance(start, (int, float)) and isinstance(end, (int, float)) and end >= start:
                spans.append((start, end, ip))
        if local > 1:
            out.add(mac)
        if mac in out or len(spans) < 2:
            continue
        spans.sort()
        if any(_overlap(a, b) and not _same_moving_device(st, a[2], b[2], mac)
               for i, a in enumerate(spans) for b in spans[i + 1:]):
            out.add(mac)
    return out


def _overlap(a: tuple, b: tuple) -> bool:
    """Fragten beide Adressen abwechselnd? a, b: (Beginn, Ende, …) mit a[0] <= b[0]. Liegt b ganz in a, war das Gerät nur
    kurz an der anderen Adresse und kam zurück."""
    return b[0] <= a[1] and not (a[0] < b[0] and b[1] < a[1])


def _same_moving_device(st: State, ip1: str, ip2: str, mac: str) -> bool:
    """Beide Adressen gehörten nacheinander demselben Gerät – das ist ein Umzug, kein zweites Gerät."""
    one, two = (st.now.get(ip) or st.ended.get(ip) for ip in (ip1, ip2))
    return bool(one and two and one["device"] == two["device"] and one["mac"] == two["mac"] == mac
                and (one["until"] is not None or two["until"] is not None) and st.devices[one["device"]]["auto"])


def _update_neutral(entries: dict[str, dict], st: State) -> None:
    _SEEN_SHARED.update(_shared_macs(entries, st))
    macs = set(_SEEN_SHARED)
    gateway = gateway_mac()
    if gateway:
        macs.add(gateway)
    _NEUTRAL.update(db=store.path(), macs=frozenset(macs), shared=frozenset(_SEEN_SHARED), gateway=gateway)


def neutral(st: State | None = None) -> frozenset:
    if _NEUTRAL["db"] != store.path():
        _SEEN_SHARED.clear()
        _update_neutral(clientmon.private_snapshot(), st or state())
    return _NEUTRAL["macs"]


# ---------------------------------------------------------------------------
# Wem gehört eine Adresse?
# ---------------------------------------------------------------------------

def _says_nothing(st: State, device: str, mac: str) -> bool:
    """Lässt diese neutrale MAC offen, wer fragt? Die des Gateways immer. Eine geteilte nicht mehr, wenn sie zu einem anderen
    Gerät gehört – dann lieber kein Name als ein falscher."""
    return mac in neutral(st) and (mac == _NEUTRAL["gateway"] or not st.by_mac.get(mac, set()) - {device})


def _foreign(st: State, span: dict, mac: Any) -> bool:
    """Fragt an diesem laufenden Abschnitt gerade eine MAC, die nicht zum Gerät gehört?"""
    if not mac or not span["mac"] or mac in st.macs.get(span["device"], ()):
        return False
    return not _says_nothing(st, span["device"], mac)


def owner(ip: str, st: State | None = None, macs: dict | None = None) -> dict | None:
    """{device, span, doubt} zur laufenden Zuordnung dieser Adresse, None ohne Gerät. doubt: Dort fragt gerade ein anderes
    Gerät – Name und Regel gelten dann nicht."""
    st = st or state()
    span = st.now.get(ip)
    if span is None:
        return None
    seen = (clientmon.macs() if macs is None else macs).get(ip) or {}
    return {"device": st.devices[span["device"]], "span": span, "doubt": _foreign(st, span, seen.get("mac"))}


def owners(st: State | None = None) -> dict[str, dict]:
    """{ip: Gerät} für alle laufenden, nicht angezweifelten Adressen."""
    st = st or state()
    if not st.now:
        return {}
    macs = clientmon.macs()
    return {ip: st.devices[span["device"]] for ip, span in st.now.items()
            if not _foreign(st, span, (macs.get(ip) or {}).get("mac"))}


def all_meta() -> dict[str, dict]:
    return {ip: {"name": d["name"], "note": d["note"], "updated": d["updated"]} for ip, d in owners().items()
            if d["name"] or d["note"]}


RULE_KEYS = ("silent_h", "offset_ms", "offset_min", "mute", "expect", "state")


def has_rule(dev: dict) -> bool:
    return bool(dev["silent_h"] is not None or dev["offset_ms"] is not None or dev["mute"] or dev["expect"])


def rule_of(dev: dict | None) -> dict | None:
    return {key: dev[key] for key in RULE_KEYS} if dev else None


def rules() -> dict[str, dict]:
    return {ip: rule_of(d) for ip, d in owners().items() if has_rule(d)}


_LAST_NAMES: dict[str, Any] = {"db": None, "names": []}


def export_names() -> list[str]:
    """Alle Namen, auch von Geräten ohne aktuelle Adresse – der Datenschutzfilter ersetzt sie. Klappt das Lesen nicht, gilt
    die letzte bekannte Liste weiter; ohne eine solche wirft es (dann geht lieber nichts hinaus)."""
    try:
        names = sorted({d["name"] for d in state().devices.values() if d["name"]})
        _LAST_NAMES.update(db=store.path(), names=names)
    except Exception:
        if _LAST_NAMES["db"] != store.path():
            raise
    return list(_LAST_NAMES["names"])


def muted_devices() -> set[str]:
    return {key for key, d in state().devices.items() if d["mute"]}


_RESTARTED: set[str] = set()       # Adressen, an denen seit dem letzten Prüfen der Alarme ein anderes Gerät begann


def _restart(conn, ip: str) -> None:
    """Messwerte des Vorgängers an dieser Adresse verwerfen – auch gespeicherte, die nach einem Rücksprung der Uhr zeitlich
    nach dem Wechsel liegen."""
    since, now = (clientmon.macs().get(ip) or {}).get("mac_since"), time.time()
    if since is not None:
        conn.execute("DELETE FROM clientmon_samples WHERE ip=? AND t>=? AND rowid <= "
                     "(SELECT max(rowid) FROM clientmon_samples WHERE ip=? AND t>?)", (ip, since, ip, now))
        conn.execute("DELETE FROM client_hourly WHERE ip=? AND hour>?", (ip, int(now // 3600)))
    clientmon.restart(ip)
    _RESTARTED.add(ip)


def alarm_clients(clients: dict[str, dict]) -> dict[str, dict]:
    """Einträge für den Alarm der allgemeinen Schwelle. Begann an einer Adresse ein anderes Gerät, fehlt sie einmal: So
    schließt ein offener Alarm still, statt „wieder im Rahmen“ über das neue Gerät zu melden."""
    fresh = {_RESTARTED.pop() for _ in range(len(_RESTARTED))}
    return {ip: entry for ip, entry in visible(clients).items() if ip not in fresh}


def event_data(ip: str) -> dict:
    """Zusätzliche Daten eines Ereignisses zu dieser Adresse: zufällige Geräte-ID und bei stummen Geräten notify = False
    (auch, solange dort angezweifelt ein anderes Gerät fragt). Kein Name, keine MAC."""
    st = state()
    own = owner(ip, st)
    if own is None:
        ended = st.ended.get(ip)
        seen = (clientmon.macs().get(ip) or {}).get("last_seen")
        return {"device": ended["device"]} if ended and _silent_since(seen, ended["until"]) else {}
    out = {} if own["doubt"] else {"device": own["device"]["id"]}
    if own["device"]["mute"]:
        out["notify"] = False
    return out


def name_for(ip: Any, t: Any = None, device: Any = None) -> str:
    """Name zu einem Ereignis: mit Geräte-ID der Name dieses Geräts (gelöscht: leer), sonst der Besitzer der Adresse zu
    dieser Zeit. So bekommt ein altes Ereignis nie den Namen des Nachfolgers."""
    st = state()
    if isinstance(device, str) and device:
        return (st.devices.get(device) or {}).get("name") or ""
    if not isinstance(ip, str):
        return ""
    if not isinstance(t, (int, float)) or isinstance(t, bool):
        t = time.time()
    own = owner(ip, st)
    if own is not None and own["span"]["since"] <= t:
        changed = (clientmon.macs().get(ip) or {}).get("mac_since") if own["doubt"] else None
        return "" if changed is not None and t >= changed else own["device"]["name"]
    for span in st.past.get(ip, ()):
        if span["since"] <= t <= span["until"]:
            return st.devices[span["device"]]["name"]
    return ""


# ---------------------------------------------------------------------------
# Verlauf eines Geräts, versteckte Adressen
# ---------------------------------------------------------------------------

def start_of(ip: str, st: State | None = None, view: dict | None = None) -> float:
    """Ab wann gehören Messwerte dieser Adresse zu dem, was dort jetzt fragt? 0 = schon immer."""
    st = st or state()
    view = clientmon.macs().get(ip) if view is None else view
    view = view or {}
    span = st.now.get(ip)
    if span is not None and not _foreign(st, span, view.get("mac")):
        return span["since"]
    since, first = view.get("mac_since"), view.get("first_seen")
    ended = st.ended.get(ip)
    other = span is not None or ended is not None or first is None
    changed = since if view.get("mac") and since is not None and (other or since > first) else 0.0
    return max(changed, ended["until"] if ended else 0.0, st.removed.get(ip, 0.0))


def starts(ips: Iterable[str]) -> dict[str, float]:
    st, macs = state(), clientmon.macs()
    out = {ip: start_of(ip, st, macs.get(ip) or {}) for ip in ips}
    return {ip: t for ip, t in out.items() if t > 0}


def own_part(entry: dict | None, start: float) -> dict | None:
    """Messeintrag ohne die Werte des Vorgängers an dieser Adresse."""
    first = (entry or {}).get("first_seen")
    if not entry or not start or not isinstance(first, (int, float)) or first >= start:
        return entry
    if entry.get("mac") and entry.get("mac_since") is not None and entry["mac_since"] >= start:
        return clientmon.private_entry(clientmon._restarted(entry))
    return {**entry, "first_seen": start, "recent": [p for p in entry.get("recent") or [] if p[0] >= start - clientmon.ROUNDING]}


def spans(device: str) -> list[tuple]:
    """[(Adresse, von, bis|None)] eines Geräts. Fragt an einer Adresse gerade ein anderes, endet der Abschnitt dort."""
    st, macs = state(), clientmon.macs()
    out = []
    for span in st.spans.get(device, ()):
        until = span["until"]
        view = macs.get(span["ip"]) or {}
        if until is None and _foreign(st, span, view.get("mac")):
            until = view.get("mac_since")
        if until is not None and until != span["seen"]:
            until -= clientmon.ROUNDING     # endet mit der ersten Anfrage des Nachfolgers – die gehört nicht mehr dazu
        out.append((span["ip"], span["since"], until))
    return out


def spans_at(ip: str) -> list[tuple]:
    """Abschnitte für die Detailseite einer Adresse: die des Geräts dahinter, sonst nur diese Adresse."""
    own = owner(ip)
    if own is not None and not own["doubt"]:
        return spans(own["device"]["id"])
    return [(ip, start_of(ip), None)]


def _silent_since(last_seen: Any, t: float) -> bool:
    return not isinstance(last_seen, (int, float)) or last_seen <= t + SLACK


def hidden(ip: str, last_seen: Any, st: State | None = None) -> bool:
    """Alte Adresse eines Geräts oder entfernt, und seitdem keine neue Anfrage: nicht mehr zeigen."""
    st = st or state()
    if ip in st.now:
        return False
    ended = st.ended.get(ip)
    if ended is not None and _silent_since(last_seen, ended["until"]):
        return True
    t = st.removed.get(ip)
    return t is not None and _silent_since(last_seen, t)


def visible(clients: dict[str, dict]) -> dict[str, dict]:
    """{ip: Eintrag} ohne versteckte Adressen."""
    st = state()
    if not st.ended and not st.removed:
        return clients
    return {ip: e for ip, e in clients.items() if not hidden(ip, (e or {}).get("last_seen"), st)}


def visible_rows(rows: list[dict], now: float | None = None) -> list[dict]:
    """Zeilen aus „chronyc clients“ ohne versteckte Adressen."""
    import clientinfo
    st = state()
    if not st.ended and not st.removed:
        return rows
    now = time.time() if now is None else now
    clients = clientmon.status()["clients"]
    out = []
    for row in rows:
        ip = clientinfo.clean_ip(row.get("address"))
        if ip is None or not hidden(ip, _last_seen(clients.get(ip), row, now), st):
            out.append(row)
    return out


def _last_seen(entry: dict | None, row: dict | None, now: float) -> float | None:
    """Letzte Anfrage: aus der Messung; aus chronyd nur, wenn der deutlich Neueres weiß (Messung aus oder neu)."""
    seen = (entry or {}).get("last_seen")
    ago = (row or {}).get("ntp_last_rx")
    if isinstance(ago, (int, float)) and not isinstance(ago, bool) and 0 <= ago < 10 * 365 * DAY \
            and (row or {}).get("ntp_packets") != 0:
        if not isinstance(seen, (int, float)) or now - ago > seen + 5:
            return now - ago
    return seen


# ---------------------------------------------------------------------------
# Regeln je Gerät (clients3.RuleWatch)
# ---------------------------------------------------------------------------

def watch_inputs(clients: dict[str, dict]) -> tuple[dict[str, dict], dict[str, dict]]:
    """({Geräte-ID: Eintrag der zuletzt aktiven Adresse}, {Geräte-ID: Regel}). Ohne Messeintrag ein Ersatz mit dem letzten
    bekannten Zeitpunkt (stand_in) – die Stille-Regel gilt auch, wenn die Adresse längst jemand anderem gehört. Fragt die
    MAC des Geräts unter einer Adresse, die ihm noch nicht gehört, zählt auch das als Anfrage."""
    st, macs, now = state(), clientmon.macs(), time.time()
    entries, rule_map = {}, {}
    heard: dict[str, float] = {}
    for view in macs.values():
        heard[view["mac"]] = max(heard.get(view["mac"], 0.0), view.get("last_seen") or 0.0)
    for key, dev in st.devices.items():
        if not has_rule(dev):
            continue
        rule_map[key] = rule_of(dev)
        best, last = None, None
        for span in st.spans.get(key, ()):
            if span["seen"] is not None and (last is None or span["seen"] > last["last_seen"]):
                last = {"address": span["ip"], "last_seen": span["seen"], "stand_in": True}
            if span["until"] is not None or _foreign(st, span, (macs.get(span["ip"]) or {}).get("mac")):
                continue
            entry = clients.get(span["ip"])
            seen = (entry or {}).get("last_seen")
            if isinstance(seen, (int, float)) and (best is None or seen > best["last_seen"]):
                best = {**entry, "address": span["ip"]}
        found = best or last
        if found and dev["auto"]:
            seen = max((heard.get(mac, 0.0) for mac in st.macs.get(key, ()) if st.by_mac[mac] == {key} and mac not in neutral(st)),
                       default=0.0)
            if seen > found["last_seen"] or seen and found["last_seen"] > now:   # in der Zukunft: Die Uhr sprang zurück
                found.update(last_seen=seen, stand_in=True)
        if found:
            entries[key] = found
    return entries, rule_map


def save_state(key: str, value: dict) -> None:
    """Alarmzustand eines Geräts (Schlüssel: Geräte-ID oder eine seiner Adressen). „updated“ bleibt: Es zählt, wann du
    etwas geändert hast."""
    st = state()
    device = key if key in st.devices else (st.now.get(key) or {}).get("device")
    if device is None:
        return
    store.execute("UPDATE client_devices SET state=? WHERE id=?", (json.dumps(value), device))
    st.devices[device]["state"] = value


# ---------------------------------------------------------------------------
# Lernen
# ---------------------------------------------------------------------------

_HEARD: dict[str, tuple] = {}      # laufende Adressen: (letzte Anfrage, seit wann unverändert – monoton)
_TIMES: dict[str, Any] = {"learn": None, "seen": None, "clean": None}
_LEARN_LOCK = threading.Lock()


def quiet_window(entry: dict) -> float:
    """Wie lange muss die alte Adresse schweigen, bevor der Name von selbst mitgeht?"""
    import clientinfo
    expected = clientinfo.expected_interval(entry)
    return QUIET_MAX if expected is None else min(QUIET_MAX, max(QUIET_MIN, 3 * expected))


def tick() -> None:
    """Aus dem Takt des Servers, höchstens alle LEARN_EVERY Sekunden. Wirft nie."""
    mono = time.monotonic()
    if _TIMES["learn"] is not None and mono - _TIMES["learn"] < LEARN_EVERY:
        return
    _TIMES["learn"] = mono
    learn(clientmon.private_snapshot(), time.time(), running=bool(clientmon.status().get("running")))


def learn(snapshot: dict[str, dict], now: float, mono: float | None = None, listening: Any = "live",
          running: bool = True) -> int:
    """Aus der Messung lernen: abtrennen, umziehen, IPv6 anhängen, Prüfungen verknüpfen, aufräumen. Rückgabe: Zahl der
    Änderungen. Wirft nie. mono, listening: monotone Uhr und wie lange die Messung mithört (Tests)."""
    if not running:
        return 0
    try:
        with _LEARN_LOCK:
            ensure()
            mono = time.monotonic() if mono is None else mono
            listening = clientmon.listening_seconds() if listening == "live" else listening
            entries = {ip: e for ip, e in snapshot.items() if isinstance(e, dict)}
            return _learn(entries, now, mono, listening)
    except Exception as exc:  # noqa: BLE001 – die Zuordnung darf die Messung nie aufhalten
        print(f"[web] Geräte nicht zugeordnet: {type(exc).__name__}: {exc}", flush=True)
        return 0


def _learn(entries: dict[str, dict], now: float, mono: float, listening: float | None) -> int:
    import clients3
    st = state()
    _update_neutral(entries, st)
    heard = {ip: (_HEARD.get(ip) or (None,))[0] for ip in st.now}   # vor diesem Lauf: letzte Anfrage des bisherigen Geräts
    for ip in [ip for ip in _HEARD if ip not in st.now]:
        del _HEARD[ip]
    for ip in st.now:
        last = (entries.get(ip) or {}).get("last_seen")
        if ip not in _HEARD or _HEARD[ip][0] != last:
            _HEARD[ip] = (last, mono)
    if now < clients3.PLAUSIBLE_WALL:
        return 0   # Uhr noch nicht gestellt
    flush = _TIMES["seen"] is None or mono - _TIMES["seen"] >= SEEN_EVERY
    done = 0
    if _plan(st, entries, heard, now, mono, listening, flush):
        with store.transaction() as conn:
            ops = _plan(State(conn), entries, heard, now, mono, listening, flush)   # Stand in der Transaktion gilt
            for op, *args in ops:
                _OPS[op](conn, *args)
            for op, *args in ops:
                if op == "restart":
                    _restart(conn, args[0])
        restarted = [op[1] for op in ops if op[0] == "restart"]
        for ip in restarted:
            clients3._BACKFILL.pop(ip, None)
        done = sum(op[0] not in ("seen", "restart") for op in ops)
        if done:
            _changed()
        else:
            drop_cache()
    if flush:
        _TIMES["seen"] = mono
    done += _link_checks(entries, now)
    if _TIMES["clean"] is None or mono - _TIMES["clean"] >= CLEAN_EVERY:
        _TIMES["clean"] = mono
        _clean(entries, now)
    return done


def _op_add(conn, ip, device, mac, how, since, seen) -> None:
    conn.execute("INSERT INTO client_addresses(ip, device, mac, how, since, seen) VALUES(?, ?, ?, ?, ?, ?)",
                 (ip, device, mac, how, since, seen))


_OPS: dict[str, Callable] = {
    "end": lambda conn, rowid, until, seen: conn.execute(
        "UPDATE client_addresses SET until=max(since, ?), seen=coalesce(max(seen, ?), seen, ?) WHERE rowid=?",
        (until, seen, seen, rowid)),
    "add": _op_add,
    "reopen": lambda conn, rowid, seen: conn.execute(
        "UPDATE client_addresses SET until=NULL, seen=? WHERE rowid=?", (seen, rowid)),
    "mac": lambda conn, rowid, mac: conn.execute("UPDATE client_addresses SET mac=? WHERE rowid=?", (mac, rowid)),
    "seen": lambda conn, rowid, seen: conn.execute("UPDATE client_addresses SET seen=? WHERE rowid=?", (seen, rowid)),
    "manual": lambda conn, device: conn.execute("UPDATE client_devices SET auto=0 WHERE id=?", (device,)),
    "drop": lambda conn, rowid: conn.execute("DELETE FROM client_addresses WHERE rowid=?", (rowid,)),
    "restart": lambda conn, ip: None,
}


def _plan(st: State, entries: dict[str, dict], heard: dict, now: float, mono: float, listening: float | None,
          flush: bool) -> list[tuple]:
    """Was folgt aus der Messung? Rein rechnend: Liste der Änderungen (siehe _OPS), je Gerät höchstens ein Umzug je Lauf."""
    ops: list[tuple] = []
    touched: set[str] = set()
    neutral_macs, shared = _NEUTRAL["macs"], _NEUTRAL["shared"]
    # Geteilte MAC: Diesen Geräten nie mehr von selbst folgen (gilt auch nach einem Neubeginn der Messung).
    for mac in shared:
        for device in st.by_mac.get(mac, ()):
            if st.devices[device]["auto"] and device not in touched:
                ops.append(("manual", device))
                touched.add(device)
    # Laufende Adressen: letzte Anfrage merken, MAC nachtragen, fremdes Gerät abtrennen
    for ip, span in st.now.items():
        entry = entries.get(ip)
        if entry is None:
            continue
        mac, last = entry.get("mac"), entry.get("last_seen")
        since = entry.get("mac_since")
        if _foreign(st, span, mac):
            if (entry.get("mac_n") or 0) >= 2 and since is not None and now - since >= SPLIT_AFTER:
                ops += [("end", span["rowid"], since, heard.get(ip) if (heard.get(ip) or FOREVER) < since else span["seen"]),
                        ("restart", ip)]
                touched.add(span["device"])
            continue
        if flush and isinstance(last, (int, float)) and (span["seen"] is None or last > span["seen"]):
            ops.append(("seen", span["rowid"], last))
        watch = entry.get("mac_watch")
        if (not span["mac"] and mac and mac not in neutral_macs and not st.by_mac.get(mac, set()) - {span["device"]}
                and isinstance(watch, (int, float)) and now - watch >= KNOWN_FOR and now - (last or 0) < quiet_window(entry)):
            ops.append(("mac", span["rowid"], mac))
    # An einer verlassenen Adresse fragt ein anderes Gerät: Seine Statistik beginnt mit ihm.
    for ip, span in st.ended.items():
        entry = entries.get(ip) or {}
        if ip not in st.now and entry.get("mac") and (entry.get("mac_since") or 0) > (entry.get("first_seen") or 0) \
                and entry["mac_since"] >= span["until"] - SLACK:
            ops.append(("restart", ip))
    # Adressen ohne Gerät, an denen eine bekannte MAC fragt
    for ip, entry in sorted(entries.items(), key=lambda item: -(item[1].get("last_seen") or 0)):
        mac = entry.get("mac")
        known = st.by_mac.get(mac) if mac else None
        if ip in st.now or not known or len(known) != 1 or mac in neutral_macs:
            continue
        device = next(iter(known))
        if device in touched or not st.devices[device]["auto"] or hidden(ip, entry.get("last_seen"), st):
            continue
        step = (_plan_v4 if _version(ip) == 4 else _plan_v6)(st, device, ip, entry, entries, now, mono, listening)
        if step:
            ops += step
            if _older_values(entry) and any(op[0] == "add" for op in step):
                ops.append(("restart", ip))
            touched.add(device)
    # Alte IPv6-Adressen: beenden, wenn das Gerät danach noch 7 Tage unter einer anderen fragte
    for device, spans_ in st.spans.items():
        current = [s for s in spans_ if s["until"] is None]
        if device in touched or len(current) < 2:
            continue
        last = {s["ip"]: (entries.get(s["ip"]) or {}).get("last_seen") or s["seen"] or s["since"] for s in current}
        newest = max(last.values())
        for s in current:
            if _version(s["ip"]) == 6 and now - last[s["ip"]] >= V6_QUIET and newest - last[s["ip"]] >= V6_QUIET \
                    and not _foreign(st, s, (entries.get(s["ip"]) or {}).get("mac")):
                ops.append(("end", s["rowid"], last[s["ip"]], last[s["ip"]]))
    return ops


def _room(st: State, device: str) -> list[tuple] | None:
    """Platz für einen weiteren Abschnitt: [] oder das Löschen des ältesten beendeten – None, wenn keiner frei wird."""
    rows = st.spans.get(device, [])
    if len(rows) < MAX_ADDRESSES:
        return []
    ended = [s for s in rows if s["until"] is not None]
    return [("drop", min(ended, key=lambda s: s["until"])["rowid"])] if ended else None


def _own_v4(st: State, device: str, mac: str, entries: dict[str, dict]) -> list[dict]:
    """Laufende IPv4-Adressen des Geräts, an denen diese MAC fragt (bzw. zuletzt fragte)."""
    out = []
    for span in st.current(device):
        seen = (entries.get(span["ip"]) or {}).get("mac")
        effective = seen if seen and seen in st.macs.get(device, ()) else span["mac"]
        if _version(span["ip"]) == 4 and effective == mac and not _foreign(st, span, seen):
            out.append(span)
    return out


def _plan_v4(st, device, ip, entry, entries, now, mono, listening) -> list[tuple]:
    mac, last = entry["mac"], entry["last_seen"]
    current = _own_v4(st, device, mac, entries)
    ended = st.ended.get(ip)

    def seen_at(span):
        return (entries.get(span["ip"]) or {}).get("last_seen") or span["seen"] or span["since"]

    if ended is not None and ended["device"] == device and ended["mac"] == mac:
        if ended["how"] != "mac" and all(s["how"] == "mac" for s in current):
            # Zurück an der ersten Adresse: Name sofort zurück, die Zwischenadresse endet.
            ops = [("end", s["rowid"], seen_at(s), seen_at(s)) for s in current]
            if (entry.get("mac_since") or 0) <= ended["until"]:
                return [*ops, ("reopen", ended["rowid"], last)]
            room = _room(st, device)
            return [] if room is None else [*ops, *room, ("add", ip, device, mac, ended["how"], entry["mac_since"], last)]
        if ended["how"] == "mac" and last - ended["until"] <= quiet_window(entry) \
                and any(seen_at(s) > ended["until"] for s in current):
            return [("manual", device)]   # beide Adressen fragen abwechselnd: zwei Geräte hinter einer MAC
    old = _movable(st, device, entry, current, entries, now, mono, listening)
    room = _room(st, device)
    if old is None or room is None:
        return []
    return [("end", old["rowid"], seen_at(old), seen_at(old)), *room,
            ("add", ip, device, mac, "mac", entry.get("mac_since") or 0.0, last)]


def _movable(st, device, entry, current, entries, now, mono, listening) -> dict | None:
    """Der alte Abschnitt, wenn alles für einen Umzug spricht (Bauplan §3.4) – sonst None."""
    mac = entry["mac"]
    if (entry.get("mac_n") or 0) < 2 or len(current) != 1:
        return None
    if not any(s["mac"] == mac and s["how"] != "hand" for s in st.spans[device]):
        return None
    old = current[0]
    before = entries.get(old["ip"])
    if before is None or before.get("mac") != mac:
        return None
    if any(before.get(key) != entry.get(key) for key in ("version", "precision", "bare")):
        return None
    # Stille zählt nur, solange ntp-gui mithörte – und monoton: Ein Sprung der Systemuhr ist keine Stille.
    heard = _HEARD.get(old["ip"])
    quiet = min(now - (before.get("last_seen") or now), mono - heard[1] if heard else 0.0,
                FOREVER if listening is None else listening)
    if quiet < quiet_window(before):
        return None
    rows = store.query("SELECT first_seen FROM client_inventory WHERE key=?", ("mac:" + mac,))
    return old if rows and now - rows[0][0] >= KNOWN_FOR else None


def _plan_v6(st, device, ip, entry, entries, now, mono, listening) -> list[tuple]:
    mac = entry["mac"]
    rows = st.spans[device]
    learned = [s for s in rows if s["mac"] == mac and s["how"] != "hand"]
    ended = st.ended.get(ip)
    named = _eui64(ip)
    back = ended is not None and ended["device"] == device and ended["mac"] == mac
    trusted = (any(s["mac"] == mac and s["how"] == "hand" and _version(s["ip"]) == 6 for s in rows)
               and any(_version(s["ip"]) == 4 for s in learned))
    if not (back or (learned and named == mac) or (named is None and trusted)):
        return []
    room = _room(st, device)
    if room is None:
        return []
    return [*room, ("add", ip, device, mac, ended["how"] if back else "mac", entry.get("mac_since") or 0.0, entry["last_seen"])]


def _link_checks(entries: dict[str, dict], now: float) -> int:
    """Geprüftes Gerät mit dem fragenden verknüpfen – nur, wenn die Prüfung antwortet und dieselbe Adresse gleichzeitig fragt."""
    import owndevices
    try:
        checks = owndevices.list_raw()
    except Exception:  # noqa: BLE001
        return 0
    found = [c for c in checks if c["device"] is None and _linkable(c, checks, entries, now, state())]
    count = 0
    for check in found:
        with owndevices._DB_LOCK, store.transaction() as conn:
            st = State(conn)
            fresh = next((c for c in owndevices.rows(conn) if c["id"] == check["id"]), None)
            if fresh is None or fresh["device"] is not None or not _linkable(fresh, owndevices.rows(conn), entries, now, st):
                continue
            span = st.now.get(fresh["address"])
            try:
                device = span["device"] if span else _create(conn, st, fresh["address"], now)
            except DeviceApiError:
                continue
            conn.execute("UPDATE own_devices SET device=? WHERE id=?", (device, fresh["id"]))
            count += 1
    if count:
        _changed()
    return count


def _linkable(check: dict, checks: list[dict], entries: dict[str, dict], now: float, st: State) -> bool:
    import owndevices
    ip, entry = check["address"], entries.get(check["address"])
    if entry is None or check["mute"] or sum(c["address"] == ip for c in checks) != 1:
        return False
    if now - (entry.get("last_seen") or 0) > 2 * check["interval_s"] or owndevices._status(check)["state"] not in ("ok", "unsynced"):
        return False
    span = st.now.get(ip)
    if span is None:
        return True
    dev = st.devices[span["device"]]
    return not (_foreign(st, span, entry.get("mac")) or dev["mute"] or dev["id"] in st.checks) and dev["name"] in ("", check["name"])


def _clean(entries: dict[str, dict], now: float) -> None:
    """Stündlich: alte Abschnitte und die Entfernt-Liste. Behalten wird je Gerät der jüngste Abschnitt je MAC (sonst fände es
    sich nicht wieder) und die jüngste bestätigte IPv6."""
    st = state()
    drop, gone = [], []
    for device, rows in st.spans.items():
        keep = {}
        for span in sorted(rows, key=lambda s: FOREVER if s["until"] is None else s["until"]):
            keep["mac", span["mac"]] = span["rowid"]
            if span["how"] == "hand" and _version(span["ip"]) == 6:
                keep["v6"] = span["rowid"]
        kept = set(keep.values())
        for span in rows:
            if span["until"] is None or now - span["until"] <= KEEP_ENDED:
                continue
            ip = span["ip"]
            entry = entries.get(ip)
            if ip not in st.now and st.ended.get(ip) is span and _silent_since((entry or {}).get("last_seen"), span["until"]) \
                    and (entry is None or not entry.get("mac") or entry["mac"] in st.macs.get(device, ())):
                gone.append(ip)       # sonst tauchte die alte Adresse als namenloses Gerät wieder auf
            if span["rowid"] not in kept:
                drop.append((span["rowid"],))
    gone = [ip for ip in gone if ip in entries or ip not in st.removed]
    stale = [ip for ip, t in st.removed.items() if now - t > KEEP_ENDED and ip not in gone]
    if stale:
        # Nennt chronyd die Adresse noch, bleibt sie vermerkt.
        import chrony
        import clientinfo
        still = {clientinfo.clean_ip(row.get("address")) for row in chrony.clients()}
        stale = [ip for ip in stale if ip not in still]
    if not drop and not gone and not stale:
        return
    with store.transaction() as conn:
        conn.executemany("DELETE FROM client_addresses WHERE rowid=? AND until IS NOT NULL", drop)
        conn.executemany("DELETE FROM client_removed WHERE ip=?", [(ip,) for ip in stale])
        _forget(conn, gone, now)
    drop_cache()


def _forget(conn, ips: list[str], now: float) -> None:
    """Messstand dieser Adressen löschen und sie bis zur nächsten Anfrage verstecken. Als letzte Anweisung der Transaktion."""
    if not ips:
        return
    conn.executemany("DELETE FROM clientmon_clients WHERE ip=?", [(ip,) for ip in ips])
    conn.executemany("INSERT INTO client_removed(ip, t) VALUES(?, ?) ON CONFLICT(ip) DO UPDATE SET t=excluded.t",
                     [(ip, now) for ip in ips])
    conn.execute("DELETE FROM client_removed WHERE ip IN (SELECT ip FROM client_removed ORDER BY t DESC LIMIT -1 OFFSET ?)",
                 (MAX_REMOVED,))
    clientmon.forget(ips)


# ---------------------------------------------------------------------------
# Ändern
# ---------------------------------------------------------------------------

class DeviceApiError(ValueError):
    """Abgelehnt – Text für die Oberfläche, dazu HTTP-Status, Code und das betroffene Feld."""

    def __init__(self, message: str, field: str | None = None, code: str = "VALIDATION", status: int = 422, **extra) -> None:
        super().__init__(message)
        self.code, self.status = code, status
        self.extra = {**({"field": field} if field else {}), **extra}


def _create(conn, st: State, ip: str, now: float, how: str = "name") -> str:
    """Neue Gerätezeile für eine Adresse ohne Gerät. Der Abschnitt beginnt mit der jetzigen MAC, sonst mit dem Ende des
    letzten Abschnitts – ältere Ereignisse und Messwerte gehören dem Vorgänger."""
    if len(st.devices) >= MAX_DEVICES:
        raise DeviceApiError(f"Höchstens {MAX_DEVICES} Geräte mit Namen oder eigenen Regeln.", "items")
    device = secrets.token_hex(5)
    conn.execute("INSERT INTO client_devices(id, created, updated) VALUES(?, ?, ?)", (device, now, now))
    _attach(conn, st, device, ip, how)
    return device


def _attach(conn, st: State, device: str, ip: str, how: str) -> None:
    view = clientmon.macs().get(ip) or {}
    mac = view.get("mac") if view.get("mac") and MAC_RE.match(view["mac"]) and view["mac"] not in neutral(st) else ""
    ended = st.ended.get(ip)
    since = view["mac_since"] if mac and view.get("mac_since") is not None else ended["until"] if ended else 0.0
    if _older_values(view):
        _restart(conn, ip)
    _op_add(conn, ip, device, mac, how, since, view.get("last_seen"))


def _older_values(view: dict) -> bool:
    """Enthält der Messeintrag noch Werte eines anderen Geräts, das vorher unter dieser Adresse fragte?"""
    return bool(view.get("mac")) and (view.get("mac_since") or 0) > (view.get("first_seen") or FOREVER)


def _split_foreign(conn, st: State, ip: str) -> None:
    """Angezweifelte Adresse sofort abtrennen: Wer jetzt etwas einträgt, meint das neue Gerät."""
    span = st.now[ip]
    view = clientmon.macs().get(ip) or {}
    until = view.get("mac_since") if view.get("mac_since") is not None else time.time()
    heard = (_HEARD.get(ip) or (None,))[0]
    _OPS["end"](conn, span["rowid"], until, heard if heard is not None and heard < until else span["seen"])
    _restart(conn, ip)


def device_for_write(conn, ip: str, now: float | None = None) -> str:
    """Gerät hinter dieser Adresse, notfalls neu angelegt – in der Transaktion des Aufrufers."""
    now = time.time() if now is None else now
    st = State(conn)
    own = owner(ip, st)
    if own is not None and not own["doubt"]:
        return own["device"]["id"]
    if own is not None:
        _split_foreign(conn, st, ip)
        st = State(conn)
    return _create(conn, st, ip, now)


def drop_if_empty(conn, device: str) -> bool:
    """Zeile ohne Name, Notiz, Regel und Prüfung mit nur einem Abschnitt löschen – sie sagt nichts mehr aus."""
    if conn.execute("SELECT 1 FROM client_devices WHERE id=? AND name='' AND note=''", (device,)).fetchone() is None:
        return False
    st = State(conn)
    dev = st.devices.get(device)
    if dev is None or dev["name"] or dev["note"] or has_rule(dev) or device in st.checks or len(st.spans.get(device, ())) > 1:
        return False
    conn.execute("DELETE FROM client_devices WHERE id=?", (device,))
    conn.execute("DELETE FROM client_addresses WHERE device=?", (device,))
    return True


def _set(conn, device: str, now: float, **values) -> None:
    columns = ", ".join(f"{key}=?" for key in values)
    conn.execute(f"UPDATE client_devices SET {columns}, updated=? WHERE id=?", (*values.values(), now, device))


def set_meta(ip: str, name: str | None, note: str | None) -> dict:
    """Name/Notiz des Geräts hinter dieser Adresse (None = unverändert). Schon geprüfte Texte."""
    ensure()
    with store.transaction() as conn:
        if not name and not note and owner(ip, State(conn)) is None:
            return {"ip": ip, "name": "", "note": ""}
        device = device_for_write(conn, ip)
        values = {key: value for key, value in (("name", name), ("note", note)) if value is not None}
        if values:
            _set(conn, device, time.time(), **values)
        if name:
            conn.execute("UPDATE own_devices SET name=? WHERE device=?", (name, device))
        dev = State(conn).devices[device]
        drop_if_empty(conn, device)
    _changed()
    return {"ip": ip, "name": dev["name"], "note": dev["note"]}


def set_rule(ip: str, rule: dict) -> tuple[dict, list[tuple]]:
    """Ganze Regel des Geräts hinter dieser Adresse ersetzen. Rückgabe: (Regel samt Alarmzustand, Ereignisse, die offene
    Alarme schließen – erst nach dem Commit senden)."""
    ensure()
    empty = rule["silent_h"] is None and rule["offset_ms"] is None and not rule["mute"] and not rule["expect"]
    with store.transaction() as conn:
        if empty and owner(ip, State(conn)) is None:
            return {**rule, "state": {}}, []
        device = device_for_write(conn, ip)
        closing = _write_rule(conn, State(conn).devices[device], rule, ip)
        out = rule_of(State(conn).devices[device])
        drop_if_empty(conn, device)
    _changed()
    _forget_watch(device)
    return out, closing


def _forget_watch(device: str) -> None:
    import clients3
    clients3.WATCH.forget(device)


def _write_rule(conn, dev: dict, rule: dict, ip: str | None = None) -> list[tuple]:
    """Regel speichern. Geänderte Grenze: Alarmzustand vergessen und einen offenen Alarm ausdrücklich schließen, sonst bliebe
    der Betreff offen und jeder spätere Alarm gälte als „schon gemeldet“."""
    current, closing = dict(dev["state"]), []
    if rule["silent_h"] != dev["silent_h"]:
        closing += _close(dev["id"], current, "silent", ip, "Regel „fragt nicht mehr“ für {} geändert – Alarm beendet")
    if rule["offset_ms"] != dev["offset_ms"] or rule["offset_min"] != dev["offset_min"]:
        closing += _close(dev["id"], current, "offset", ip, "Eigene Schwelle für {} geändert – Alarm beendet")
    _set(conn, dev["id"], time.time(), silent_h=rule["silent_h"], offset_ms=rule["offset_ms"], offset_min=rule["offset_min"],
         mute=int(rule["mute"]), expect=rule["expect"], state=json.dumps(current))
    return closing


def _close(device: str, alarms: dict, kind: str, ip: str | None, title: str) -> list[tuple]:
    at = alarms.pop(f"{kind}_at", None) or ip
    if kind == "silent":
        alarms.pop("silent_last", None)
    if not alarms.pop(kind, None) or not at:
        return []
    subject = f"{at}#{'still' if kind == 'silent' else 'abw'}"
    return [("clients", "info", title.format(at), {"address": at, "device": device, "subject": subject, "rule": kind,
                                                   "resolves": True, "notify": False})]


def _close_all(dev: dict, ip: str | None = None) -> list[tuple]:
    alarms = dict(dev["state"])
    return (_close(dev["id"], alarms, "silent", ip, "Stille-Alarm für {} beendet")
            + _close(dev["id"], alarms, "offset", ip, "Alarm für {} beendet"))


# ---------------------------------------------------------------------------
# POST /api/clients/devices
# ---------------------------------------------------------------------------

class _Change:
    """Eine Änderung: alles in einer Transaktion, Ereignisse und Prüf-Thread erst nach dem Commit."""

    def __init__(self, conn, now: float) -> None:
        self.conn, self.now = conn, now
        self.after: list[Callable[[], Any]] = []
        self._st: tuple[int, State] | None = None

    @property
    def st(self) -> State:
        """Stand in dieser Transaktion, nach jeder Änderung neu gelesen (200 Einträge sperren die Datenbank sonst sekundenlang)."""
        if self._st is None or self._st[0] != self.conn.total_changes:
            self._st = (self.conn.total_changes, State(self.conn))
        return self._st[1]

    def emit(self, events_: list[tuple]) -> None:
        self.after += [lambda e=event: _emit(*e) for event in events_]

    def device(self, target: dict) -> str:
        """Geräte-ID der Zeile; für eine Adresse ohne Gerät wird eines angelegt."""
        return target["device"] or device_for_write(self.conn, target["ip"], self.now)


def _emit(*event) -> None:
    try:
        import events
        events.emit(*event)
    except Exception:  # noqa: BLE001 – Ereignisse sind nie kritisch
        pass


def act(data: Any, chrony_rows: Callable[[], list] | None = None, alarm_ips: Iterable[str] = ()) -> dict:
    """POST /api/clients/devices. Alles oder nichts. Wirft DeviceApiError."""
    import owndevices
    if not isinstance(data, dict):
        raise DeviceApiError("JSON-Objekt erwartet")
    action = data.get("action")
    run = _ACTIONS.get(action) if isinstance(action, str) else None
    if run is None:
        raise DeviceApiError("Unbekannte Aktion. Erlaubt: " + ", ".join(_ACTIONS), "action")
    items = data.get("items", [])
    if not isinstance(items, list) or len(items) > MAX_ITEMS or not all(isinstance(i, dict) for i in items):
        raise DeviceApiError(f"items: Liste mit höchstens {MAX_ITEMS} Einträgen {{\"id\": …, \"rev\": …}}", "items")
    ensure()
    try:
        with owndevices._DB_LOCK, store.transaction() as conn:
            change = _Change(conn, time.time())
            result = run(change, items, data)
    except owndevices.DeviceError as exc:
        raise DeviceApiError(str(exc), exc.field, exc.code) from None
    _changed()
    for callback in change.after:
        callback()
    if isinstance(result, str):
        rows = chrony_rows() if chrony_rows else []
        return {"device": View(rows, alarm_ips=alarm_ips).find(result)}
    return result


def _resolve(change: _Change, item: Any, missing_ok: bool = False) -> dict | None:
    """Kennung → {id, device, ip, own}: device für d:, ip für eine Adresse ohne Gerät, own für eine Prüfung ohne Gerät.
    rev: Fragt an der Adresse inzwischen ein anderes Gerät, wird nichts geändert (409)."""
    import clientinfo
    ident = item.get("id") if isinstance(item, dict) else None
    kind, _, value = ident.partition(":") if isinstance(ident, str) else ("", "", "")
    rev = item.get("rev") if isinstance(item, dict) else None
    if rev is not None and (isinstance(rev, bool) or not isinstance(rev, (int, float)) or not abs(rev) < 1e15):
        raise DeviceApiError("rev: Zahl aus der Liste erwartet", "items")
    st = change.st
    if kind == "own" and ID_RE.match(value):
        import owndevices
        check = next((c for c in owndevices.rows(change.conn) if c["id"] == value), None)
        if check is not None and check["device"] in st.devices:
            kind, value = "d", check["device"]
        elif check is not None:
            _same_rev(rev, 0)
            return {"id": ident, "device": None, "ip": None, "own": check}
    if kind == "d" and ID_RE.match(value):
        if value in st.devices:
            _same_rev(rev, 0)
            return {"id": f"d:{value}", "device": value, "ip": None, "own": None}
    elif kind == "ip" and clientinfo.clean_ip(value) == value:
        if rev is None:
            raise DeviceApiError("rev fehlt. Schick den Wert aus der Liste mit", "items")
        view = clientmon.macs().get(value) or {}
        if missing_ok and value not in st.now and hidden(value, view.get("last_seen"), st):
            return None
        _same_rev(rev, revision(view))
        own = owner(value, st)
        if own is not None and not own["doubt"]:
            return {"id": f"d:{own['device']['id']}", "device": own["device"]["id"], "ip": None, "own": None}
        return {"id": ident, "device": None, "ip": value, "own": None}
    elif kind not in ("own", "d"):
        raise DeviceApiError("Ungültige Kennung", "items")
    if missing_ok:
        return None
    raise DeviceApiError("Dieses Gerät gibt es nicht (mehr)", code="NOT_FOUND", status=404)


def revision(view: dict | None) -> int:
    """Beginn der jetzigen MAC an einer Adresse – ändert sich, sobald dort ein anderes Gerät fragt. Ohne MAC 0."""
    since = (view or {}).get("mac_since") if (view or {}).get("mac") else None
    return int(since) if isinstance(since, (int, float)) else 0


def _same_rev(sent: Any, current: int) -> None:
    if sent is not None and int(sent) != current:
        raise DeviceApiError("Hier fragt inzwischen ein anderes Gerät. Lade die Liste neu.", code="DEVICE_CHANGED", status=409)


def _exactly(items: list, count: int) -> None:
    if len(items) != count:
        raise DeviceApiError(f"Diese Aktion braucht genau {count} Eintr{'ag' if count == 1 else 'äge'} in items", "items")


def _flag(data: dict, key: str) -> bool:
    if not isinstance(data.get(key), bool):
        raise DeviceApiError(f"{key}: true oder false", key)
    return data[key]


_UPDATE_KEYS = frozenset({"action", "items", "name", "note", "mute", "auto", "rule", "check", "checks_enabled", "server_ip"})
_RULE_FIELDS = ("silent_h", "offset_ms", "offset_min", "expect")
_CHECK_FIELDS = ("address", "kind", "interval_s", "tolerance_ms", "expect_follow")


def _part(data: dict, key: str, allowed: tuple) -> dict:
    value = data[key]
    if not isinstance(value, dict):
        raise DeviceApiError(f"{key}: Objekt erwartet", key)
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        raise DeviceApiError(f"Unbekanntes Feld „{str(unknown[0])[:40]}“ in {key}", key)
    return value


def _update(change: _Change, items: list, data: dict) -> str | dict:
    import clientinfo
    import clients3
    import owndevices
    unknown = sorted(set(data) - _UPDATE_KEYS)
    if unknown:
        raise DeviceApiError(f"Unbekanntes Feld „{str(unknown[0])[:40]}“", str(unknown[0])[:40])
    new = not items
    if not new:
        _exactly(items, 1)
    target = {"id": None, "device": None, "ip": None, "own": None} if new else _resolve(change, items[0])
    conn, checked_only = change.conn, new or target["own"] is not None
    # 1. Alles prüfen
    values: dict[str, Any] = {}
    for key, clean in (("name", clientinfo.clean_name), ("note", clientinfo.clean_note)):
        if key in data:
            if not isinstance(data[key], str):
                raise DeviceApiError(f"{key}: Text erwartet", key)
            try:
                values[key] = clean(data[key])
            except clientinfo.MetaError as exc:
                raise DeviceApiError(str(exc), key) from None
    for key in ("mute", "auto"):
        if key in data:
            values[key] = _flag(data, key)
    if checked_only:
        for key in ("note", "rule", "auto"):
            if key in data:
                raise DeviceApiError("Das geht erst, wenn dieses Gerät hier auch nach der Zeit fragt", key)
        if "name" in values and not values["name"] or new and "name" not in values:
            raise DeviceApiError("Gib dem Gerät einen Namen", "name")
    if new and not (isinstance(data.get("check"), dict) and data["check"].get("address")):
        raise DeviceApiError("Gib die Adresse an, die geprüft werden soll", "address")
    check = data.get("check")
    if check is not None:
        check = _part(data, "check", _CHECK_FIELDS)
    settings_ = {}
    if "checks_enabled" in data:
        settings_["enabled"] = _flag(data, "checks_enabled")
    if "server_ip" in data:
        settings_["server_ip"] = data["server_ip"]
    # 2. Gerät
    device = target["device"]
    keep = any(values.get(key) for key in ("name", "note", "mute")) or data.get("rule") or check
    if not checked_only and device is None and keep:
        device = device_for_write(conn, target["ip"], change.now)
    if device is not None:
        dev = change.st.devices[device]
        rule = {key: dev[key] for key in ("silent_h", "offset_ms", "offset_min", "mute", "expect")}
        if "rule" in data:
            try:
                rule = clients3.clean_rule({**rule, **_part(data, "rule", _RULE_FIELDS)})
            except clients3.Clients3Error as exc:
                raise DeviceApiError(str(exc), "rule") from None
        rule["mute"] = values.get("mute", dev["mute"])
        if "rule" in data or "mute" in values:
            change.emit(_write_rule(conn, dev, rule, _main_ip(change.st, device)))
            change.after.append(lambda: _forget_watch(device))
        rest = {key: int(v) if key == "auto" else v for key, v in values.items() if key != "mute"}
        if rest:
            _set(conn, device, change.now, **rest)
    # 3. Prüfung (samt Hauptschalter und Adresse dieses Servers)
    own = target["own"]
    if device is not None:
        own = next((c for c in owndevices.rows(conn) if c["device"] == device), None)
    if "check" in data and check is None:
        if own is not None:
            change.after.append(owndevices.delete_in(conn, own))
            if device is None:
                device = ""
    else:
        fields = dict(check or {})
        if checked_only:
            fields.update({key: values[key] for key in ("name", "mute") if key in values})
        elif own is not None and "name" in values and values["name"] != own["name"]:
            fields["name"] = values["name"] or own["address"]      # Pflichtfeld: Adresse heißt „ohne Namen“
        elif own is None and check is not None:
            dev = change.st.devices[device]
            fields.setdefault("address", _main_ip(change.st, device))
            fields.update(name=dev["name"] or fields["address"] or "–", device=device)
        if fields:
            saved = owndevices.save_in(conn, {**fields, **({"id": own["id"]} if own else {})})
            change.after.append(saved["after"])
            if device is None:
                target["id"] = f"own:{saved['id']}"
    if settings_:
        change.after.append(owndevices.config_in(conn, settings_))
    if device:
        ip = _main_ip(change.st, device)
        return f"ip:{ip}" if drop_if_empty(conn, device) else f"d:{device}"
    return {"device": None} if device == "" else target["id"]


def _main_ip(st: State, device: str) -> str | None:
    """Zuletzt aktive IPv4 eines Geräts, sonst IPv6 – ohne die Adressen, an denen ein anderes fragt."""
    macs = clientmon.macs()
    clients = clientmon.status()["clients"]
    found = [(_version(s["ip"]) == 4, (clients.get(s["ip"]) or {}).get("last_seen") or s["seen"] or 0, s["ip"])
             for s in st.current(device) if not _foreign(st, s, (macs.get(s["ip"]) or {}).get("mac"))]
    return max(found)[2] if found else None


def _mute(change: _Change, items: list, data: dict) -> dict:
    mute = _flag(data, "mute")
    if not items:
        raise DeviceApiError("Wähle mindestens ein Gerät aus", "items")
    for target in [_resolve(change, item) for item in items]:
        if target["own"] is not None:
            change.conn.execute("UPDATE own_devices SET mute=? WHERE id=?", (int(mute), target["own"]["id"]))
        elif target["device"] or mute:
            device = change.device(target)
            _set(change.conn, device, change.now, mute=int(mute))
            if not mute:
                drop_if_empty(change.conn, device)
    return {"updated": len(items)}


def _remove(change: _Change, items: list, _data: dict) -> dict:
    import clients3
    import owndevices
    if not items:
        raise DeviceApiError("Wähle mindestens ein Gerät aus", "items")
    conn, now = change.conn, change.now
    targets = [_resolve(change, item, missing_ok=True) for item in items]
    st = change.st
    macs, neutral_macs = clientmon.macs(), neutral(st)
    checks = {c["device"]: c for c in owndevices.rows(conn) if c["device"]}
    ips: set[str] = set()
    gone_devices: set[str] = set()
    ranges: list[tuple] = []
    for target in {t["id"]: t for t in targets if t is not None}.values():
        if target["own"] is not None:
            change.after.append(owndevices.delete_in(conn, target["own"]))
        elif target["ip"] is not None:
            ips.add(target["ip"])
            ranges.append((target["ip"], start_of(target["ip"], st, macs.get(target["ip"]) or {}), now))
            if target["ip"] in st.now:
                _split_foreign(conn, st, target["ip"])   # ohne Messwert hieße die Adresse sonst wieder wie das alte Gerät
        else:
            gone_devices.add(target["device"])
    for device in gone_devices:
        change.emit(_close_all(st.devices[device]))
        own_macs = st.macs.get(device, set()) - neutral_macs
        for span in st.spans.get(device, ()):
            view = macs.get(span["ip"]) or {}
            foreign = span["until"] is None and _foreign(st, span, view.get("mac"))
            ranges.append((span["ip"], span["since"], view["mac_since"] if foreign else span["until"] or now))
            held = st.now.get(span["ip"])
            if not foreign and (held is None or held["device"] == device) \
                    and (not view.get("mac") or not span["mac"] or view["mac"] in st.macs.get(device, ())
                         or _says_nothing(st, device, view["mac"])):
                ips.add(span["ip"])
        # Namenlose Adressen mit derselben MAC (etwa wechselnde IPv6) gehören zum selben Gerät.
        same = [ip for ip, view in macs.items() if ip not in st.now and view["mac"] in own_macs]
        ips.update(same)
        ranges += [(ip, start_of(ip, st, macs[ip]), now) for ip in same]
        conn.execute("DELETE FROM client_devices WHERE id=?", (device,))
        conn.execute("DELETE FROM client_addresses WHERE device=?", (device,))
        if device in checks:
            change.after.append(owndevices.delete_in(conn, checks[device]))
        change.after.append(lambda d=device: _forget_watch(d))
    for ip, start, end in ranges:
        conn.execute("DELETE FROM clientmon_samples WHERE ip=? AND t >= ? AND t <= ?", (ip, start, end))
        conn.execute("DELETE FROM client_hourly WHERE ip=? AND hour >= ? AND hour <= ?", (ip, int(start // 3600), int(end // 3600)))
    # Inventar: Fragt das Gerät wieder, ist es neu. Eine MAC, die noch woanders vorkommt, bleibt bekannt.
    left = {view["mac"] for ip, view in macs.items() if ip not in ips}
    left |= {mac for device, known in st.macs.items() if device not in gone_devices for mac in known}
    keys = {"ip:" + ip for ip in ips if _version(ip) == 4}
    keys |= {"mac:" + macs[ip]["mac"] for ip in ips if ip in macs and macs[ip]["mac"] not in left}
    keys |= {"mac:" + mac for device in gone_devices for mac in st.macs.get(device, ()) if mac not in left}
    conn.executemany("DELETE FROM client_inventory WHERE key=?", [(key,) for key in keys])
    change.after += [lambda: clients3.INVENTORY.forget(keys),
                     lambda: [clients3._BACKFILL.pop(ip, None) for ip in ips]]
    _forget(conn, sorted(ips), now)
    return {"removed": len(items)}


def _join(change: _Change, items: list, data: dict) -> str:
    _exactly(items, 2)
    a, b = (_resolve(change, item) for item in items)
    if a["id"] == b["id"]:
        raise DeviceApiError("Das ist schon dasselbe Gerät", "items")
    return _merge(change, a, b, data.get("confirm") is True)


def _merge(change: _Change, a: dict, b: dict, confirmed: bool) -> str:
    """b in a aufgehen lassen. Was a hat, gilt; was nur b hat, wird übernommen."""
    import owndevices
    conn = change.conn
    if a["own"] is not None and b["own"] is not None:
        raise DeviceApiError("Beide werden regelmäßig geprüft. Entferne zuerst eine der Prüfungen.", code="CHECK_BOTH", status=409)
    if a["own"] is not None or b["own"] is not None:
        own, other = (a["own"], b) if a["own"] is not None else (b["own"], a)
        device = change.device(other)
        dev, st = change.st.devices[device], change.st
        if device in st.checks:
            raise DeviceApiError("Dieses Gerät wird schon geprüft. Entferne zuerst eine der Prüfungen.", code="CHECK_BOTH",
                                 status=409)
        if dev["name"] and own["name"] not in (dev["name"], own["address"]) and not confirmed:
            raise DeviceApiError("Beide haben einen Namen", code="JOIN_CONFLICT", status=409, fields=["name"])
        if a["own"] is not None and dev["name"] and own["name"] not in (own["address"], dev["name"]):
            # Namen reiner Prüfungen kommen nie zu den Geräten – es gilt der Name der Prüfung.
            _set(conn, device, change.now, name="")
            dev["name"] = ""
        _set(conn, device, change.now, mute=int(dev["mute"] and own["mute"]))
        conn.execute("UPDATE own_devices SET device=?, name=? WHERE id=?", (device, dev["name"] or own["name"], own["id"]))
        return f"d:{device}"
    first = change.device(a)
    st = change.st
    one = st.devices[first]
    if b["device"] is None:
        room = _room(st, first)
        if room is None:
            raise DeviceApiError(f"Höchstens {MAX_ADDRESSES} Adressen je Gerät", "items")
        for op, *args in room:
            _OPS[op](conn, *args)
        if one["mute"]:
            _set(conn, first, change.now, mute=0)   # stumm nur, wenn beide es sind
        _take(change, st, first, b["ip"])
        return f"d:{first}"
    second = b["device"]
    two = st.devices[second]
    fields = [key for key in ("name", "note") if one[key] and two[key] and one[key] != two[key]]
    limits = (("silent_h",), ("offset_ms", "offset_min"), ("expect",))
    if any(one[part[0]] and two[part[0]] and any(one[key] != two[key] for key in part) for part in limits):
        fields.append("rule")
    if fields and not confirmed:
        raise DeviceApiError("Beide haben eigene Angaben. Bestätige, welche gelten.", code="JOIN_CONFLICT", status=409, fields=fields)
    if first in st.checks and second in st.checks:
        raise DeviceApiError("Beide werden regelmäßig geprüft. Entferne zuerst eine der Prüfungen.", code="CHECK_BOTH", status=409)
    rows = st.spans.get(first, []) + st.spans.get(second, [])
    ended = sorted((s for s in rows if s["until"] is not None), key=lambda s: s["until"])
    excess = len(rows) - MAX_ADDRESSES
    if excess > len(ended):
        raise DeviceApiError(f"Höchstens {MAX_ADDRESSES} Adressen je Gerät", "items")
    conn.executemany("DELETE FROM client_addresses WHERE rowid=?", [(s["rowid"],) for s in ended[:max(0, excess)]])
    values = {key: one[key] or two[key] for key in ("name", "note")}
    for part in limits:
        values.update({key: (one if one[part[0]] else two)[key] for key in part})
    change.emit(_close_all(two))
    conn.execute("UPDATE client_addresses SET device=?, how='hand' WHERE device=?", (first, second))
    conn.execute("DELETE FROM client_devices WHERE id=?", (second,))
    _set(conn, first, change.now, **values, mute=int(one["mute"] and two["mute"]))
    conn.execute("UPDATE own_devices SET device=? WHERE device=?", (first, second))
    if values["name"]:
        conn.execute("UPDATE own_devices SET name=? WHERE device=?", (values["name"], first))
    change.after += [lambda: _forget_watch(first), lambda: _forget_watch(second)]
    return f"d:{first}"


def _take(change: _Change, st: State, device: str, ip: str) -> None:
    """Adresse ohne Gerät (oder angezweifelt) von Hand an ein Gerät hängen."""
    if ip in st.now:
        _split_foreign(change.conn, st, ip)
    _attach(change.conn, change.st, device, ip, "hand")


def _split(change: _Change, items: list, data: dict) -> str:
    import clientinfo
    import owndevices
    _exactly(items, 1)
    target = _resolve(change, items[0])
    device = target["device"]
    if device is None:
        raise DeviceApiError("Hier gibt es nichts zu trennen", "items")
    st = change.st
    dev = st.devices[device]
    if data.get("check") is True:
        own = next((c for c in owndevices.rows(change.conn) if c["device"] == device), None)
        if own is None:
            raise DeviceApiError("Dieses Gerät wird nicht geprüft", "check")
        change.conn.execute("UPDATE own_devices SET device='', mute=? WHERE id=?", (int(dev["mute"]), own["id"]))
    else:
        ip = clientinfo.clean_ip(data.get("address"))
        span = st.now.get(ip) if ip else None
        if span is None or span["device"] != device:
            raise DeviceApiError("Diese Adresse gehört nicht (mehr) zu dem Gerät", "address")
        if len(st.current(device)) < 2:
            raise DeviceApiError("Die letzte Adresse lässt sich nicht trennen. Entferne stattdessen das Gerät.", "address")
        # Der Abschnitt verschwindet ganz: Die Adresse gehörte nie dazu und behält ihren eigenen Verlauf.
        change.conn.execute("DELETE FROM client_addresses WHERE rowid=?", (span["rowid"],))
        if span["how"] == "mac" or span["mac"] and any(s["mac"] == span["mac"] for s in st.spans[device] if s is not span):
            _set(change.conn, device, change.now, auto=0)   # sonst käme sie von selbst zurück
    ip = _main_ip(change.st, device)
    return f"ip:{ip}" if drop_if_empty(change.conn, device) else f"d:{device}"


def _answer(change: _Change, items: list, data: dict) -> tuple[dict, dict]:
    """(Zeile mit dem Vorschlag, Gerät aus dem Vorschlag)"""
    _exactly(items, 1)
    if not isinstance(data.get("device"), str):
        raise DeviceApiError("device: Kennung aus dem Vorschlag erwartet", "device")
    return _resolve(change, items[0]), _resolve(change, {"id": data["device"]})


def _confirm(change: _Change, items: list, data: dict) -> str:
    row, other = _answer(change, items, data)
    if row["id"] == other["id"]:
        return row["id"]          # von selbst gelernt, während die Frage noch stand
    if row["own"] is not None or other["own"] is not None:
        return _merge(change, row if other["own"] is not None else other, other if other["own"] is not None else row, True)
    if row["ip"] is None:
        return _merge(change, other, row, False)
    device = other["device"]
    st = change.st
    ip = row["ip"]
    view = clientmon.macs().get(ip) or {}
    if len(st.spans.get(device, ())) >= MAX_ADDRESSES and _room(st, device) is None:
        raise DeviceApiError(f"Höchstens {MAX_ADDRESSES} Adressen je Gerät", "items")
    for op, *args in _room(st, device) or []:
        _OPS[op](change.conn, *args)
    _take(change, st, device, ip)
    if _version(ip) == 4 and view.get("mac"):
        # Umzug: Alte IPv4-Adressen derselben MAC enden, wenn dort seither niemand mehr fragt.
        clients = clientmon.status()["clients"]
        for span in st.current(device):
            last = (clients.get(span["ip"]) or {}).get("last_seen") or span["seen"]
            if span["ip"] != ip and _version(span["ip"]) == 4 and span["mac"] == view["mac"] and last is not None \
                    and last <= (view.get("mac_since") or 0):
                _OPS["end"](change.conn, span["rowid"], last, last)
    return f"d:{device}"


def _reject(change: _Change, items: list, data: dict) -> str:
    row, other = _answer(change, items, data)
    conn = change.conn
    if row["id"] == other["id"]:
        raise DeviceApiError("Das ist inzwischen dasselbe Gerät. Du kannst es im Dialog trennen.", code="DEVICE_CHANGED", status=409)
    if row["own"] is not None or other["own"] is not None:
        own = other["own"] or row["own"]
        conn.execute("UPDATE own_devices SET device='' WHERE id=?", (own["id"],))
        return row["id"]
    device, st = other["device"], change.st
    ip = row["ip"]
    span = st.now.get(ip) if ip else None
    if span is not None and span["device"] == device:
        _split_foreign(conn, st, ip)
        st = change.st
    ended = st.ended.get(ip) if ip else None
    if ended is not None and ended["device"] == device and ended["until"] == (clientmon.macs().get(ip) or {}).get("mac_since"):
        # „Nein, ein neues Gerät“: Der Abschnitt schließt nicht mehr nahtlos an, damit fragt die Zeile nicht noch einmal.
        end = ended["until"] - 1.0
        conn.execute("UPDATE client_addresses SET until=max(since, ?), seen=min(seen, ?) WHERE rowid=?", (end, end, ended["rowid"]))
    else:
        _set(conn, device, change.now, auto=0)
    return row["id"]


_ACTIONS: dict[str, Callable] = {"update": _update, "mute": _mute, "remove": _remove, "join": _join, "split": _split,
                                 "confirm": _confirm, "reject": _reject}


# ---------------------------------------------------------------------------
# GET /api/clients/devices und /detail
# ---------------------------------------------------------------------------

CHECKS_FAILED = "Die geprüften Geräte lassen sich gerade nicht laden."


class View:
    """Alles, was die Liste braucht, aus einem Lesestand. rows: Zeilen aus „chronyc clients“."""

    def __init__(self, rows: list[dict] | None = None, now: float | None = None, alarm_ips: Iterable[str] = ()) -> None:
        import clientinfo
        import clients3
        import owndevices
        self.now = time.time() if now is None else now
        self.status = clientmon.status()
        self.st = state()
        self.entries: dict[str, dict] = self.status["clients"]
        if not self.status["available"]:
            try:
                self.entries = {ip: clientmon.public_entry(e) for ip, e in clientmon.stored_clients().items()}
            except Exception:  # noqa: BLE001
                self.entries = {}
        self.macs = clientmon.macs()
        self.same_mac: dict[str, list] = {}
        for ip, view in self.macs.items():
            if _version(ip) == 4:
                self.same_mac.setdefault(view["mac"], []).append(view)
        self.chrony: dict[str, dict] = {}
        for row in rows or []:
            ip = clientinfo.clean_ip(row.get("address"))
            if ip is not None:
                self.chrony[ip] = {"address": ip, **{key: row.get(key) for key in ("ntp_packets", "ntp_last_rx", "ntp_interval")}}
        self.alarm_ips = set(alarm_ips)
        self.groups = clients3.groups()
        self.index = clients3.GroupIndex(self.groups)
        inventory = clients3.INVENTORY.status(self.now)
        since = inventory["since"]
        if since is None:
            try:
                since = float(clients3._meta_get("inventory_since") or "nan")
            except ValueError:
                since = float("nan")
        self.learning = not self.now - since >= clients3.INVENTORY_LEARN
        self.first: dict[str, float] = {}
        if not self.learning:
            begin = max(self.now - NEW_FOR, since + clients3.INVENTORY_LEARN)
            self.first = dict(store.query("SELECT key, first_seen FROM client_inventory WHERE first_seen >= ?", (begin,)))
        self.inventory_key = clients3.inventory_key
        self.chatty = clientinfo.is_chatty
        self.checks_error, self.checks = None, []
        self.enabled = owndevices.enabled()
        try:
            self.checks = owndevices.list_raw()
        except Exception as exc:  # noqa: BLE001 – die übrigen Geräte bleiben sichtbar
            print(f"[web] Geprüfte Geräte nicht gelesen: {type(exc).__name__}", flush=True)
            self.checks_error = CHECKS_FAILED
        self.by_device = {c["device"]: c for c in self.checks if c["device"] in self.st.devices}
        self.own = [c for c in self.checks if c["device"] not in self.st.devices]
        self.by_address: dict[str, list] = {}
        for check in self.own:
            self.by_address.setdefault(check["address"], []).append(check)
        # Je Gerät die laufenden Adressen, an denen es wirklich selbst fragt
        self.mine: dict[str, list] = {}
        self.free: set[str] = set()
        for ip, span in self.st.now.items():
            if _foreign(self.st, span, (self.macs.get(ip) or {}).get("mac")):
                self.free.add(ip)
            else:
                self.mine.setdefault(span["device"], []).append(ip)

    # -- eine Zeile --------------------------------------------------------
    def seen(self, ip: str) -> float | None:
        return _last_seen(self.entries.get(ip), self.chrony.get(ip), self.now)

    def entry(self, ip: str) -> dict | None:
        """Messwerte der Adresse ohne die eines Vorgängers."""
        entry = self.entries.get(ip)
        start = start_of(ip, self.st, self.macs.get(ip) or {}) if entry else 0.0
        if not start or (entry.get("first_seen") or FOREVER) >= start:
            return entry
        own = own_part(clientmon.client(ip), start) or entry
        return {key: own.get(key) for key in entry}     # nur die öffentlichen Felder, keine MAC

    def label(self, device: str) -> str:
        """Name für einen Vorschlag – notfalls die Adresse."""
        check = self.by_device.get(device)
        name = self.st.devices[device]["name"] or (check_name(check) if check else "")
        spans_ = self.st.spans.get(device)
        return name or (self.mine.get(device) or [spans_[-1]["ip"] if spans_ else ""])[0]

    def _row(self, ident: str, main: str | None, addresses: list[str], **extra) -> dict:
        entry = self.entry(main) if main else None
        group = self.index.find(main) if main else None
        name = extra.get("name", "")
        key = self.inventory_key(main, {"mac": (self.macs.get(main) or {}).get("mac")}) if entry else None
        row = {"id": ident, "rev": 0, "name": name, "name_from": "device" if name else "", "main": main, "addresses": addresses,
               "group": group["id"] if group else None, "mute": False, "auto": True,
               "first_seen": (entry or {}).get("first_seen"), "last_seen": self.seen(main) if main else None,
               "new": not name and key in self.first, "chatty": bool(entry) and self.chatty(entry, self.now),
               "entry": entry, "chrony": self.chrony.get(main) if main else None, "alarms": [], "check": None, "suggestion": None}
        row.update(extra)
        return row

    def device_row(self, device: str) -> dict:
        dev = self.st.devices[device]
        rows = self.st.spans.get(device, [])
        order = {s["ip"]: self.seen(s["ip"]) or s["seen"] or 0 for s in rows if s["until"] is None}
        mine = sorted(self.mine.get(device, []), key=lambda ip: (_version(ip), -order[ip], ip))
        main = mine[0] if mine else None
        check = self.by_device.get(device)
        name, name_from = dev["name"], "device" if dev["name"] else ""
        if not name and check is not None and check_name(check):
            name, name_from = check["name"], "check"
        firsts = [(self.entries.get(ip) or {}).get("first_seen") for ip in mine] + [s["since"] for s in rows if s["since"] > 0]
        lasts = [self.seen(ip) for ip in mine] + [s["seen"] for s in rows]
        alarms = [key for key in ("silent", "offset")
                  if dev["state"].get(key) or key == "offset" and self.alarm_ips.intersection(mine)]
        row = self._row(f"d:{device}", main, mine, name=name, name_from=name_from, mute=dev["mute"], auto=dev["auto"],
                        first_seen=min((t for t in firsts if t is not None), default=None),
                        last_seen=max((t for t in lasts if t is not None), default=None), alarms=alarms)
        if check is not None:
            literal = _is_ip(check["address"])
            row["check"] = self.check_view(check, not literal or not mine or check["address"] in mine)
        else:
            row["suggestion"] = self.same_address(mine)
        return row

    def ip_row(self, ip: str, detail: bool = False) -> dict:
        row = self._row(f"ip:{ip}", ip, [ip], rev=revision(self.macs.get(ip)))
        if ip in self.alarm_ips:
            row["alarms"] = ["offset"]
        row["suggestion"] = self.suggestion(ip, detail)
        return row

    def own_row(self, check: dict) -> dict:
        name = check_name(check)
        return self._row(f"own:{check['id']}", None, [], name=name, name_from="check" if name else "", mute=check["mute"],
                         check=self.check_view(check, True))

    def check_view(self, check: dict, current: bool) -> dict:
        import owndevices
        st = owndevices._status(check, self.enabled)
        return {"id": check["id"], "alias": owndevices.alias(check), "address": check["address"], "current": current,
                **{key: check[key] for key in ("kind", "interval_s", "tolerance_ms", "expect_follow")},
                **{key: st.get(key) for key in ("state", "offset_s", "follows", "last_attempt", "last_ok", "failures", "error")}}

    # -- Vorschläge --------------------------------------------------------
    def unsure(self, mac: str) -> bool:
        """Kurz nach dem Update von 1.19: Trugen zuletzt mehrere IPv4 diese MAC, kann es ein Repeater sein. Das zeigt sich erst,
        wenn ntp-gui die Adressen wieder mehrmals fragen sah."""
        views = self.same_mac.get(mac, [])
        if len(views) < 2:
            return False
        if (clientmon.listening_seconds() or 0.0) < UNSURE and any(v.get("mac_watch") is None for v in views):
            return True
        return any(v.get("mac_watch") is not None and (v.get("mac_since") or 0.0) < v["mac_watch"]
                   and (v.get("last_seen") or 0.0) <= v["mac_watch"] and self.now - v["mac_watch"] < UNSURE for v in views)

    def suggestion(self, ip: str, detail: bool = False) -> dict | None:
        """Was die Zeile einer Adresse ohne Gerät fragt. Eine bekannte MAC sagt mehr als die Adresse."""
        view = self.macs.get(ip) or {}
        mac = view.get("mac")
        known = self.st.by_mac.get(mac) if mac else None
        if known and len(known) == 1 and mac not in neutral(self.st):
            device = next(iter(known))
            if self.st.devices[device]["auto"] and (_version(ip) == 4 or detail) and not self.unsure(mac):
                return {"kind": "move" if _version(ip) == 4 else "v6", "device": f"d:{device}", "name": self.label(device)}
        before = self.st.now.get(ip)
        if before is None:
            before = self.st.ended.get(ip)
            if before is not None and (not mac or before["until"] != view.get("mac_since")):
                before = None
        if before is not None:
            return {"kind": "changed", "device": f"d:{before['device']}", "name": self.label(before["device"])}
        return self.same_address([ip])

    def same_address(self, ips: list[str]) -> dict | None:
        for ip in ips:
            checks = self.by_address.get(ip) or []
            if len(checks) == 1 and checks[0]["device"] is None:
                return {"kind": "same_address", "device": f"own:{checks[0]['id']}", "name": check_name(checks[0]) or ip}
        return None

    # -- Antworten ---------------------------------------------------------
    def rows(self) -> list[dict]:
        out = [self.device_row(device) for device in self.st.devices]
        out += [self.ip_row(ip) for ip in dict.fromkeys([*self.entries, *self.chrony, *self.free])
                if (ip in self.free or ip not in self.st.now) and not hidden(ip, self.seen(ip), self.st)]
        return out + [self.own_row(check) for check in self.own]

    def find(self, ident: str) -> dict | None:
        """Zeile zu einer Kennung. ip: einer Adresse mit Gerät und own: einer verknüpften Prüfung führen zu d:."""
        kind, _, value = str(ident).partition(":")
        if kind == "own":
            check = next((c for c in self.checks if c["id"] == value), None)
            if check is None:
                return None
            if check["device"] not in self.st.devices:
                return self.own_row(check)
            kind, value = "d", check["device"]
        if kind == "d":
            return self.device_row(value) if value in self.st.devices else None
        if kind != "ip" or not _is_ip(value):
            return None
        if value in self.st.now and value not in self.free:
            return self.device_row(self.st.now[value]["device"])
        known = value in self.entries or value in self.chrony or value in self.free or value in self.st.ended
        return self.ip_row(value, detail=True) if known else None

    def payload(self) -> dict:
        import owndevices
        return {"now": self.now, "running": bool(self.status.get("running")), "reason": self.status.get("reason"),
                "learning": self.learning,
                "checks": {"enabled": self.enabled, "server_ip": owndevices.server_ip(), "count": len(self.checks),
                           "max": owndevices.MAX_DEVICES, "error": self.checks_error},
                "groups": self.groups, "devices": self.rows()}

    def detail(self, row: dict, check_range: Any = 86400) -> dict:
        """Zusätzliche Felder der Detailseite zu einer Zeile."""
        import owndevices
        device = row["id"][2:] if row["id"].startswith("d:") else None
        rows = sorted(self.st.spans.get(device, ()), key=lambda s: (s["until"] is not None, -(s["until"] or 0), s["since"]))
        addresses = []
        for span in rows:
            ip, until = span["ip"], span["until"]
            seen = span["seen"]
            if until is None and ip in self.free:
                until = (self.macs.get(ip) or {}).get("mac_since")
            elif until is None:
                seen = max((t for t in (seen, self.seen(ip)) if t is not None), default=None)
            addresses.append({"ip": ip, "since": span["since"], "seen": seen, "until": until, "how": span["how"]})
        former = None
        if row["id"].startswith("ip:"):
            ip = row["main"]
            before = self.st.now.get(ip) or self.st.ended.get(ip)
            if before is not None:
                until = before["until"] if before["until"] is not None else (self.macs.get(ip) or {}).get("mac_since")
                former = {"id": f"d:{before['device']}", "name": self.label(before["device"]), "until": until}
        check = None
        if row["check"]:
            seconds = int(check_range) if str(check_range) in {str(r) for r in owndevices.RANGES} else owndevices.RANGES[0]
            raw = next(c for c in self.checks if c["id"] == row["check"]["id"])
            check = owndevices.public(raw, owndevices._status(raw, self.enabled), seconds)
        return {"device": row, "address_list": addresses, "former": former, "check_detail": check}


def check_name(check: dict) -> str:
    """Name einer Prüfung – leer, wenn dort nur die Adresse steht (Prüfung eines Geräts ohne Namen)."""
    return "" if check["name"] == check["address"] else check["name"]


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def detail(query: dict, cfg: dict, since: float, rows: list[dict], alarm_ips: Iterable[str] = ()) -> dict | None:
    """GET /api/clients/detail mit ip oder id. None: unbekannt. Wirft clientinfo.MetaError bei ungültiger Adresse."""
    import clientinfo
    import clients3
    ident = str(query.get("id") or "")
    addr = clientinfo.clean_ip(query.get("ip"))
    if not ident and addr is None:
        raise clientinfo.MetaError("Ungültige IP-Adresse.")
    view = View(rows, alarm_ips=alarm_ips)
    row = view.find(ident or f"ip:{addr}")
    if row is None:
        return None
    if ident:
        addr = row["main"]
    rule = None
    if addr:
        out = clientinfo.detail(addr, cfg, since, chrony_row=next(
            (r for r in rows if clientinfo.clean_ip(r.get("address")) == addr), None))
        if out is None:   # gespeichertes Gerät, zu dieser Adresse aber keine Messwerte mehr
            out = {**clientinfo.blank_detail(cfg), "address": addr}
    else:
        dev = view.st.devices.get(row["id"][2:]) or {}
        out = clientinfo.blank_detail(cfg, dev.get("name", ""), dev.get("note", ""))
        if dev:
            rule = rule_of(dev)
            out["samples"] = clientmon.samples("", since, spans=spans(dev["id"]))
    out.update(view.detail(row, query.get("check_range")))
    try:
        out.update(clients3.detail_extras(addr, out, cfg, rule=rule))
    except Exception as exc:  # noqa: BLE001 – Uhrgüte und Regeln sind ein Zusatz zur Detailseite
        print(f"[web] Uhrgüte/Regeln für die Detailseite fehlgeschlagen: {exc}", flush=True)
    return out
