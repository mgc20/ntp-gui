"""GPS im eigenen Netz: Ein anderes Gerät macht aus GPS Zeit und gibt sie per NTP weiter (Karte auf der GPS-Seite).

Übernommen wird ein normaler Eintrag unter „Zeitquellen“ (Typ server) mit der geprüften IP-Adresse, nie dem Namen: chronyd
löste ihn später selbst neu auf, vielleicht nach draußen. Die Einstellung „netgps_devices“ merkt sich dazu nur, dass es ein
GPS-Gerät ist. Fehlt die Zeitquelle, gibt es auch das Gerät nicht mehr (devices()).

* Kein eigener Thread. Pakete gehen nur beim Prüfen und Übernehmen hinaus (check()); danach misst chronyd. Den Zustand liest
  status() aus dem, was chronyd ohnehin über die Quelle weiß.
* Das Gerät beginnt mit „nur beobachten“. „prefer“ und „trust“ setzt ntp-gui nie.
* Es ist kein unabhängiger Zeuge: Ein Störsender trifft beide Empfänger. Autopilot, Störungserkennung und Kalibrierung
  zählen es nicht mit (sharedtime.mark, sharedtime.without_partners, autopilot.own_servers).
* „require“ steht nur in der erzeugten chrony.conf und nur, wenn das Gerät mitzählt UND eine andere mitzählende Quelle NTS
  nutzt (needs_require). Sonst schadet es: chrony verlangt dann, dass eine Quelle mit „require“ brauchbar ist, und zählt
  dafür auch eine mit „noselect“. Ohne NTS bliebe der Server also ohne Zeit, solange das Gerät nur beobachtet wird oder
  ausfällt (mit chronyd 4.6.1 gemessen: tests/lab/netgps/driver.py).
* Adressen stehen nur in der Karte, bei den Zeitquellen und in den Einstellungen, nie in Hinweisen, Ereignissen, Metriken
  oder im Diagnosepaket.
"""

from __future__ import annotations

import ipaddress
import math
import re
import threading
import time
from typing import Any, Callable

import sharedtime

KEY = "netgps_devices"
KEYS = ("ntp_sources", KEY)
KINDS = ("ntpgui", "chrony", "other")
LINKS = ("lan", "wlan")
MAX_DEVICES = 4
MAX_OFFSET_SECONDS = 1.0            # so weit darf das Gerät beim Übernehmen höchstens abweichen
LIMIT_SECONDS = {"lan": 0.010, "wlan": 0.050}   # Startwerte (Schätzung), ab hier „weicht ab“
LOST_SECONDS = 300.0                # Referenzzeit älter: kein GPS mehr, die Uhr läuft frei
MISSED = 2                          # so viele Anfragen ohne Antwort: „antwortet nicht“
MIN_OTHERS = 2                      # mit weniger anderen Quellen fällt eine falsche Zeit nicht sicher auf
QUERIES = 3
QUERY_PAUSE = 0.3
CHECK_GAP = 1.0
PROBLEMS = ("loop", "unsynced", "no_answer", "false", "no_gps", "lost", "off")
COUNTABLE = ("ok", "server_off")    # so darf das Gerät mitzählen
OLD_SECONDS = 30 * 86400.0          # ältere Referenzzeit: gilt als „kein GPS mehr“, die Dauer sagt aber nichts
GPS_NAMES = {"GPS", "GNSS", "PPS", "GPPS", "NMEA", "GAL", "GLO", "BDS"}     # Referenz bei Stratum 1
OWN_CLOCK_NAMES = {"LOCL", "LOCA", "LOC", "LCL", "FREE"}                    # freie eigene Uhr, trotz Stratum 1
NOT_SHARED = {"nts", "prefer", "trust", "noselect", "require"}      # aus den gemeinsamen Optionen nie übernommen (confgen)


class NetGpsError(ValueError):
    """Geht so nicht. reason: feste Kennung (Text dazu im Katalog der Oberfläche)."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


# ---------------------------------------------------------------------------
# Einstellungen (rein)
# ---------------------------------------------------------------------------

def clean(value: Any) -> list[dict]:
    """Konverter der Einstellung: Liste aus {address, kind, link}. Wirft ValueError."""
    import netguard
    if not isinstance(value, list):
        raise ValueError("Liste von Geräten erwartet")
    out: dict[str, dict] = {}
    for raw in value:
        if not isinstance(raw, dict):
            raise ValueError("Ungültiger Eintrag in der Geräteliste")
        ip, address = netguard.parse(str(raw.get("address") or "")), sharedtime.address(raw.get("address"))
        if ip is None or address is None:
            raise ValueError("Gerät: IP-Adresse erwartet, z. B. 192.168.1.30")
        if not netguard.local_address(ip) or (ip.version == 6 and ip.ipv4_mapped is None and netguard.unwrap(ip) != ip):
            raise ValueError("Gerät: Erlaubt sind nur Adressen im eigenen Netz")
        kind, link = raw.get("kind", "other"), raw.get("link", "lan")
        if kind not in KINDS or link not in LINKS:
            raise ValueError("Gerät: unbekannte Art oder Verbindung")
        server = clean_server(raw.get("server"))
        out[address] = {"address": address, "kind": kind, "link": link, **({"server": server} if server else {})}
    if len(out) > MAX_DEVICES:
        raise ValueError(f"Höchstens {MAX_DEVICES} Geräte")
    return list(out.values())


def clean_server(value: Any) -> str:
    """Adresse dieses Servers im eigenen Netz, leer = unbekannt. Hinter Docker kennt der Server sie nicht selbst; ohne sie
    fällt nicht auf, wenn das Gerät seine Zeit von hier holt."""
    import netguard
    text = str(value if value is not None else "").strip()
    if not text:
        return ""
    ip = netguard.parse(text)
    if ip is None or netguard.unwrap(ip).is_loopback or not netguard.local_address(ip):
        raise NetGpsError("server", "Adresse dieses Servers: IP-Adresse im eigenen Netz erwartet, z. B. 192.168.1.10")
    return str(netguard.unwrap(ip))


def _entry(cfg: dict, address: str) -> dict | None:
    return next((s for s in cfg.get("ntp_sources") or [] if isinstance(s, dict) and s.get("type") in ("server", "peer")
                 and sharedtime.address(s.get("host")) == address), None)


def devices(cfg: dict | None) -> list[dict]:
    """Geräte, deren Zeitquelle noch eingetragen ist."""
    rows = (cfg or {}).get(KEY)
    return [d for d in rows if isinstance(d, dict) and _entry(cfg, d.get("address"))] if isinstance(rows, list) else []


def addresses(cfg: dict | None) -> frozenset[str]:
    return frozenset(d["address"] for d in devices(cfg))


def needs_require(entry: dict, cfg: dict, options: list[str], nts: Callable[[dict], bool]) -> bool:
    """Braucht dieser Eintrag „require“? Nur ein mitzählendes Gerät neben einer mitzählenden Quelle mit NTS: Ohne nutzte
    chrony es nicht, wenn chronyd ohne Internet neu startet. nts: gilt der andere Eintrag als mitzählende Quelle mit NTS?"""
    if entry.get("type") == "pool" or "noselect" in options or sharedtime.address(entry.get("host")) not in addresses(cfg):
        return False
    return any(nts(other) for other in cfg.get("ntp_sources") or [] if other is not entry)


def source_entry(address: str, kind: str, counting: bool = False) -> dict:
    return {"type": "server", "host": address, "nts": False, "prefer": False, "noselect": not counting,
            "options": "minpoll 2 maxpoll 4" + ("" if kind == "other" else " xleave")}


def adopt(cfg: dict, address: str, kind: str, link: str, names: Any = (), server: str = "") -> dict:
    """Änderung an den Einstellungen: Gerät eintragen, zuerst nur beobachten. names: weitere Namen dieser Adresse in der
    Quellenliste; so ein Eintrag wird ersetzt, statt dieselbe Uhr zweimal zu zählen. server: Adresse dieses Servers."""
    same = {str(n).lower().rstrip(".") for n in names if n}
    sources, new = [], source_entry(address, kind)
    for source in cfg.get("ntp_sources") or []:
        host = str(source["host"]).lower().rstrip(".")
        if source["type"] != "pool" and (sharedtime.address(host) == address or host in same):
            if new not in sources:
                sources.append(new)
        else:
            sources.append(dict(source))
    if new not in sources:
        sources.append(new)
    known = [d for d in devices(cfg) if d["address"] != address]
    if len(known) >= MAX_DEVICES:
        raise NetGpsError("full", f"Höchstens {MAX_DEVICES} Geräte. Entfern zuerst eines.")
    return {"ntp_sources": sources, KEY: [*known, {"address": address, "kind": kind, "link": link,
                                                      **({"server": server} if server else {})}]}


def set_counting(cfg: dict, address: str, counting: bool) -> dict:
    _known(cfg, address)
    entry = _entry(cfg, address)
    # „noselect“ kann auch von Hand im Optionsfeld stehen, dann bliebe der Klick ohne Wirkung.
    new = {**entry, "noselect": not counting, "prefer": counting and entry.get("prefer", False),
           "options": " ".join(w for w in str(entry.get("options") or "").split() if w != "noselect")}
    return {"ntp_sources": [new if s is entry else dict(s) for s in cfg["ntp_sources"]]}


def remove(cfg: dict, address: str) -> dict:
    _known(cfg, address)
    entry = _entry(cfg, address)
    return {"ntp_sources": [dict(s) for s in cfg["ntp_sources"] if s is not entry],
            KEY: [d for d in devices(cfg) if d["address"] != address]}


def _known(cfg: dict, address: str) -> dict:
    found = next((d for d in devices(cfg) if d["address"] == address), None)
    if found is None:
        raise NetGpsError("gone", "Dieses Gerät ist nicht mehr eingetragen. Lade die Seite neu.")
    return found


def without_orphans(rows: Any, sources: list[dict]) -> list[dict]:
    """Beim Speichern (settings.py): nur Geräte, deren Zeitquelle es noch gibt. Sonst lebte ein von Hand gelöschtes Gerät
    wieder auf, sobald seine Adresse später als gewöhnliche Quelle eingetragen wird."""
    return devices({KEY: rows, "ntp_sources": sources})


def renamed(before: dict, after: dict) -> bool:
    """Ist die Adresse eines Geräts aus den Zeitquellen verschwunden und zugleich ein neuer Name dazugekommen? Dann gilt es
    vermutlich unbemerkt als unabhängige Quelle."""
    def names(cfg: dict) -> set[str]:
        return {str(s.get("host")).lower() for s in cfg.get("ntp_sources") or [] if sharedtime.address(s.get("host")) is None}
    return bool(addresses(before) - {sharedtime.address(s.get("host")) for s in after.get("ntp_sources") or []}
                and names(after) - names(before))


def _usable(cfg: dict) -> int:
    """Quellen, denen chrony folgen darf: Netz, eigene Server und die Uhren an diesem Gerät."""
    import confgen
    return (sum("noselect" not in confgen.source_options(s, cfg) for s in cfg.get("ntp_sources") or [])
            + len(sharedtime.servers(cfg)) + bool(cfg.get("gps_enable") and cfg.get("gps_select") != "noselect")
            + bool(cfg.get("phc_refclock")))


def effects(before: dict, after: dict, adopted: bool = False) -> list[str]:
    """Folgen einer Änderung, vor denen die Karte eigens warnt (feste Kennungen).

    replaced: Beim Übernehmen weicht ein vorhandener Eintrag, der mitzählt · nts_lost: Er nutzte NTS ·
    none_left: Danach zählt keine Quelle mehr mit."""
    import confgen
    out = []
    if adopted:
        gone = [s for s in before.get("ntp_sources") or [] if s not in (after.get("ntp_sources") or [])
                and "noselect" not in confgen.source_options(s, before)]
        out += ["replaced"] * bool(gone) + ["nts_lost"] * any(confgen.counts_with_nts(s, before) for s in gone)
    if _usable(before) and not _usable(after):
        out.append("none_left")
    return out


def others(cfg: dict) -> int:
    """Andere mitzählende Netzquellen; ein Pool zählt mit seinen Servern."""
    own = addresses(cfg)
    return sharedtime._network_sources({**cfg, "ntp_sources": [
        s for s in cfg.get("ntp_sources") or [] if sharedtime.address(s.get("host")) not in own]})


def nts_beside(cfg: dict) -> bool:
    """Gibt es eine mitzählende Quelle mit NTS?"""
    import confgen
    return any(confgen.counts_with_nts(s, cfg) for s in cfg.get("ntp_sources") or [])


def hints(cfg: dict) -> list[str]:
    """Hinweise zur Lage dieses Servers, unabhängig vom Zustand des Geräts (feste Kennungen)."""
    out = []
    if others(cfg) < MIN_OTHERS:
        out.append("few")
    if (cfg.get("ntp_minsources") or 1) > 1:
        out.append("minsources")
    if nts_beside(cfg):
        out.append("nts")
    return out


# ---------------------------------------------------------------------------
# Prüfen (einzige Stelle, die Pakete schickt)
# ---------------------------------------------------------------------------

_CHECK_LOCK = threading.Lock()
_LAST_CHECK = [-math.inf]


def host_address(host_header: str | None) -> str:
    """Eigene Adresse aus dem Host der Anfrage, wenn dort eine Adresse im eigenen Netz steht, sonst leer."""
    import netguard
    from urllib.parse import urlsplit
    if not host_header or len(host_header) > 300:
        return ""
    try:
        text = urlsplit("//" + host_header).hostname or ""
        return clean_server(text) if netguard.parse(text) is not None else ""
    except ValueError:
        return ""


def own_addresses(extra: Any = ()) -> frozenset[str]:
    """Adressen nur dieses Servers – ohne die anderen unter „Meine Server“, denn dort darf das Gerät stehen."""
    import loopguard
    import owndevices
    try:
        found = {*loopguard.interface_addresses(), owndevices.server_ip(), *extra}
    except Exception:  # noqa: BLE001 – dann zählen nur die übergebenen Adressen
        found = set(extra)
    return frozenset(a for a in map(sharedtime.address, found) if a and not a.startswith("127.") and a != "::1")


def _loop_checked(address: str, own: Any, server: Any) -> bool:
    """Fiele eine Schleife auf? Nur mit der Adresse, unter der das Gerät diesen Server kennt: angegeben (server) oder am
    Interface im selben Netz. Im Docker-Bridge-Netz kennt der Container nur seine eigene, z. B. 172.18.0.2."""
    ip = ipaddress.ip_address(address)
    net = ipaddress.ip_network(f"{address}/{24 if ip.version == 4 else 64}", strict=False)
    return bool(server) or any(ipaddress.ip_address(a) in net for a in own)


def _synced(tracking: dict | None) -> bool:
    """Folgt dieser Server gerade einer Quelle? Der Inselbetrieb zählt nicht: Dann hat er nur seine eigene Uhr."""
    return bool((tracking or {}).get("synchronised")) and not (tracking or {}).get("local_reference")


def _server_ip() -> str:
    import owndevices
    return owndevices.server_ip()


def _is_self(reply: dict, tracking: dict | None) -> bool:
    """Dieselbe Antwort wie der eigene chronyd: gleiche Quelle, gleiches Stratum, gleiche Referenzzeit. Hinter Docker kennt
    der Server die Adresse seines Hosts nicht."""
    ref, own = reply.get("ref_time"), (tracking or {}).get("ref_time")
    return bool(tracking and ref and own and abs(ref - own) < 0.01 and tracking.get("stratum") == reply.get("stratum")
                and str(tracking.get("ref_id") or "").upper() == reply.get("refid_raw"))


def _measure(ip: Any, query: Callable, pause: float) -> dict:
    """QUERIES Abfragen, die mit der kürzesten Laufzeit zählt. Nach zwei Fehlversuchen ist Schluss."""
    import owndevices
    replies, errors = [], []
    while len(replies) + len(errors) < QUERIES and len(errors) < MISSED:
        if replies or errors:
            time.sleep(pause)
        try:
            replies.append(owndevices.check_ntp(ip, query))
        except owndevices.CheckError as exc:
            errors.append(exc)
    if not replies:
        raise errors[-1]
    return min(replies, key=lambda r: math.inf if r["rtt_s"] is None else r["rtt_s"])


def check(address: Any, kind: Any, link: Any, cfg: dict, tracking: dict | None = None, own: Any = (), server: str = "",
          query: Callable | None = None, resolver: Callable | None = None, pause: float = QUERY_PAUSE) -> dict:
    """Gerät fragen. ok: darf übernommen werden. code: Ergebnis (Text im Katalog der Oberfläche). own: Adressen dieses
    Servers; server: die, unter der ihn das Gerät kennt, leer = unbekannt (dann loop_checked = False)."""
    import clientinfo
    import netguard
    import owndevices
    if kind not in KINDS or link not in LINKS:
        raise NetGpsError("input", "kind: ntpgui, chrony oder other; link: lan oder wlan")
    out: dict[str, Any] = {"address": None, "kind": kind, "link": link, "ok": False, "code": "", "stratum": None, "offset_s": None,
                           "rtt_s": None, "refid": None, "ref_age_s": None, "gps": None, "limit_ms": LIMIT_SECONDS[link] * 1000, "loop_checked": None,
                           "message": None}
    try:
        text = owndevices.clean_address(address)
    except owndevices.DeviceError as exc:
        literal = netguard.literal(str(address))
        if literal is not None and netguard.unwrap(literal).is_loopback:
            return {**out, "code": "self"}
        return {**out, "code": "blocked" if exc.code == "NETGUARD_BLOCKED" else "address", "message": str(exc)}
    if netguard.literal(text) is None and re.fullmatch(r"[0-9.]+", text):   # Tippfehler wie 192.168.1.300, kein Name
        return {**out, "code": "address"}
    with _CHECK_LOCK:
        time.sleep(min(CHECK_GAP, max(0.0, _LAST_CHECK[0] + CHECK_GAP - time.monotonic())))
        try:
            ip = owndevices.pick_target(text, *([resolver] if resolver else []))
        except owndevices.CheckError as exc:
            return {**out, "code": "name", "message": str(exc)}
        plain = sharedtime.address(ip)
        out["address"] = plain
        if plain in own:
            return {**out, "code": "self"}
        if plain in sharedtime.partner_addresses(cfg):
            return {**out, "code": "partner"}
        try:
            reply = _measure(ip, query or clientinfo.ntp_query, pause)
        except owndevices.UnsyncedError:
            return {**out, "code": "unsynced"}
        except owndevices.CheckError:
            return {**out, "code": "no_answer"}
        finally:
            _LAST_CHECK[0] = time.monotonic()
    stratum, offset = reply["stratum"], reply["offset_s"]
    age = _age(reply.get("ref_time"), time.time() + offset)
    name = _clock_name(reply["refid_raw"], stratum)
    out.update(stratum=stratum, offset_s=offset, rtt_s=reply["rtt_s"], ref_age_s=_shown_age(reply["refid_raw"], stratum, age),
               refid=name, gps=name in GPS_NAMES if stratum == 1 else None, loop_checked=_loop_checked(plain, own, server))
    if _is_self(reply, tracking):
        return {**out, "code": "self"}
    if owndevices.follows_ntp(reply["refid_raw"], stratum, frozenset(own)):
        return {**out, "code": "loop"}
    if abs(offset) > MAX_OFFSET_SECONDS and _synced(tracking):
        return {**out, "code": "far"}
    return {**out, "ok": True, "code": _judge(_state(reply["refid_raw"], stratum, age), offset, link, _synced(tracking))}


def _judge(state: str, offset: float | None, link: str, synced: bool) -> str:
    """„ok“ mit zu großer Abweichung: „off“. Ist dieser Server selbst nicht synchron, sagt sie nichts über das Gerät
    („server_off“). Dann darf es trotzdem mitzählen: Ohne Internet ist es vielleicht seine einzige Quelle."""
    if state != "ok" or offset is None or abs(offset) <= LIMIT_SECONDS[link]:
        return state
    return "off" if synced else "server_off"


def _clock_name(refid: Any, stratum: Any) -> str | None:
    """Kürzel der Quelle bei Stratum 1, z. B. „GPS“ oder „DCF“."""
    import owndevices
    name = owndevices.refid_view(refid, stratum)["refid"] if stratum == 1 else None
    return name.upper() if name else None


def _free_running(refid: Any, stratum: Any) -> bool:
    """Das Gerät gibt nur seine eigene Uhr weiter: „local“ bei chrony (127.127.1.1) oder „LOCL“ mit Stratum 1."""
    return str(refid or "").upper() == "7F7F0101" or _clock_name(refid, stratum) in OWN_CLOCK_NAMES


def _state(refid: Any, stratum: Any, age: float | None) -> str:
    if _free_running(refid, stratum) or (stratum == 1 and age is not None and age >= LOST_SECONDS):
        return "lost"
    return "no_gps" if stratum and stratum > 1 else "ok"


def _age(then: Any, now: float) -> float | None:
    """Alter der Referenzzeit; None, wenn das Gerät keine nennt (fehlt, 0) oder sie in der Zukunft liegt."""
    if isinstance(then, bool) or not isinstance(then, (int, float)) or then <= 0 or now - then < -5.0:
        return None
    return max(0.0, now - then)


def _shown_age(refid: Any, stratum: Any, age: float | None) -> float | None:
    """Alter für die Anzeige „seit … kein GPS“. Bei freier Uhr ist die Referenzzeit immer frisch, nach Wochen beliebig."""
    return None if age is None or age > OLD_SECONDS or _free_running(refid, stratum) else age


# ---------------------------------------------------------------------------
# Zustand aus dem, was chronyd misst
# ---------------------------------------------------------------------------

_SEEN: dict[str, tuple[float, float]] = {}      # Adresse → (Anfragen, Antworten) bei der letzten neuen Antwort
_SEEN_LOCK = threading.Lock()


def _missed(address: str, ntp: dict) -> float | None:
    """Anfragen seit der letzten Antwort (auch „keine gültige Zeit“ ist eine), None ohne Zähler."""
    sent, got = ntp.get("total_tx"), ntp.get("total_rx")
    if not isinstance(sent, (int, float)) or not isinstance(got, (int, float)):
        return None
    if not got:
        return sent
    with _SEEN_LOCK:
        before = _SEEN.get(address)
        if before is None or got != before[1] or sent < before[0]:
            before = _SEEN[address] = (sent, got)
        return sent - before[0]


def state_of(device: dict, source: dict | None, synced: bool, own: frozenset, now: float) -> dict:
    """{"state", "offset_s", "age_s", "stratum"} eines eingetragenen Geräts."""
    import loopguard
    import owndevices
    out: dict[str, Any] = {"state": "waiting", "offset_s": None, "age_s": None, "stratum": None}
    if not isinstance(source, dict):
        return out
    ntp = source.get("ntp") if isinstance(source.get("ntp"), dict) else {}
    reach = source.get("reach")
    reach = reach if isinstance(reach, int) and not isinstance(reach, bool) else 0
    missed = _missed(device["address"], ntp)
    unsynced = bool(ntp.get("total_rx")) and (ntp.get("stratum") == 0 or "not" in str(ntp.get("leap") or "").lower())
    if missed is not None and missed >= MISSED:
        return {**out, "state": "no_answer"}
    if unsynced:
        return {**out, "state": "unsynced"}
    if not reach:
        return {**out, "state": "no_answer" if missed is None else "waiting"}
    stratum = next((v for v in (ntp.get("stratum"), source.get("stratum")) if isinstance(v, (int, float)) and v), None)
    offset = source.get("offset")
    offset = offset if isinstance(offset, (int, float)) and not isinstance(offset, bool) else None
    # Nach der Uhr des Geräts gerechnet: Geht dieser Server falsch, sähe sonst jede Referenzzeit alt aus. chrony meldet die
    # Abweichung positiv, wenn dieser Server vorgeht.
    age = _age(loopguard.parse_reftime(ntp.get("reference_time")), now - (offset or 0.0))
    stratum = int(stratum) if stratum else None
    out.update(stratum=stratum, offset_s=offset, age_s=_shown_age(ntp.get("reference_id"), stratum, age))
    if owndevices.follows_ntp(ntp.get("reference_id"), out["stratum"], own):
        state = "loop"
    elif source.get("state") == "x":
        state = "false"
    else:
        state = _judge(_state(ntp.get("reference_id"), stratum, age), offset, device["link"], synced)
    return {**out, "state": state}


def status(cfg: dict, sources: Any, tracking: dict | None, now: float | None = None, own: frozenset | None = None,
           host: str = "") -> list[dict]:
    """Je Gerät Eintrag und Zustand. Fragt weder das Netz noch chronyd; sources: chrony.detailed_sources(). host: Adresse
    dieses Servers aus der Anfrage (host_address)."""
    rows = devices(cfg)
    if not rows:
        return []
    import confgen
    now = time.time() if now is None else now
    own = own_addresses([host]) if own is None else own
    synced, server = _synced(tracking), host or _server_ip()
    shift = (tracking or {}).get("system_time_offset")      # noch nicht an der Systemuhr (ohne SYS_TIME bleibt es dabei)
    now += shift if isinstance(shift, (int, float)) else 0.0
    found = {sharedtime.address(s.get("name")): s for s in sources or [] if isinstance(s, dict)}
    out = []
    for device in rows:
        entry = _entry(cfg, device["address"])
        known = device.get("server")
        mine = own | {known} if known else own
        state = state_of(device, found.get(device["address"]), synced, mine, now)
        counting = "noselect" not in confgen.source_options(entry, cfg)
        out.append({**device, "counting": counting, "limit_ms": LIMIT_SECONDS[device["link"]] * 1000, **state,
                    "loop_checked": _loop_checked(device["address"], mine, known or server),
                    "can_count": not counting and state["state"] in COUNTABLE})
    return out


# Kennung → (Titel, Text) für die Übersicht. Ohne Adresse: Hinweise stehen auch im Diagnosepaket.
_INSIGHT = {
    "loop": ("GPS im Netz: Das Gerät holt seine Zeit von hier",
             "So prüft sich dieser Server selbst. Nimm ihn auf dem Gerät aus den Zeitquellen."),
    "unsynced": ("GPS im Netz: Das Gerät hat keine gültige Zeit", "Es antwortet, vermutlich fehlt aber der GPS-Empfang."),
    "no_answer": ("GPS im Netz: Das Gerät antwortet nicht", "Prüfe, ob es läuft und ob es noch dieselbe Adresse hat."),
    "false": ("GPS im Netz: Das Gerät geht falsch", "chrony verwirft es, weil es den anderen Quellen widerspricht."),
    "no_gps": ("GPS im Netz: Das Gerät nutzt gerade kein GPS", "Es holt die Zeit aus dem Netz."),
    "lost": ("GPS im Netz: Das Gerät hat kein GPS mehr", "Seine Uhr läuft frei weiter und wird langsam ungenauer."),
    "off": ("GPS im Netz: Das Gerät weicht ab", "Die Abweichung ist größer als üblich."),
}


def insights(cfg: dict, sources: Any, tracking: dict | None) -> list[dict]:
    """Hinweise für die Übersicht: nur Störungen, je Zustand einer."""
    out = []
    for row in status(cfg, sources, tracking):
        if row["state"] in _INSIGHT and not any(o["key"] == f"netgps:{row['state']}" for o in out):
            title, text = _INSIGHT[row["state"]]
            out.append({"level": "warn" if row["counting"] or row["state"] == "loop" else "info", "title": title,
                        "text": f"{text} Mehr dazu steht auf der GPS-Seite.", "action": "gps", "key": f"netgps:{row['state']}"})
    return out


# ---------------------------------------------------------------------------
# Rückgängig: der Stand vor der letzten Änderung aus der Karte. Nur im Speicher; „Entfernen“ geht immer.
# ---------------------------------------------------------------------------

_UNDO: dict[str, Any] = {"before": None, "after": None}


def remember(before_saved: dict, after: dict) -> None:
    """before_saved: gespeicherte Werte vor der Änderung (ohne Schlüssel, die nicht gespeichert waren)."""
    _UNDO.update(before={k: before_saved[k] for k in KEYS if k in before_saved}, after={k: after.get(k) for k in KEYS})


def forget() -> None:
    _UNDO.update(before=None, after=None)


def undo_ready(cfg: dict) -> bool:
    return _UNDO["before"] is not None and all(cfg.get(k) == _UNDO["after"][k] for k in KEYS)


def undo_changes(cfg: dict) -> tuple[dict, list[str]]:
    """(Werte, Schlüssel, die auf ihren Standard zurückgehen)."""
    if not undo_ready(cfg):
        raise NetGpsError("undo_gone", "Die Zeitquellen wurden inzwischen geändert. Rückgängig geht nicht mehr.")
    before = dict(_UNDO["before"])
    return before, [k for k in KEYS if k not in before]


def undo_safely(cfg: dict, rows: list[dict], after_of: Callable[[dict, list[str]], dict]) -> tuple[dict, list[str], list[str]]:
    """Wie undo_changes, aber kein Umweg ums Prüfen: Zählte ein Gerät dadurch wieder mit, muss es jetzt gute Zeit liefern.
    Ein entferntes misst chronyd nicht mehr, das kommt deshalb nur beobachtet zurück („held“).
    rows: status(); after_of(Werte, Standardschlüssel): alle Einstellungen danach. Rückgabe zusätzlich: Folgen."""
    import confgen
    changes, defaults = undo_changes(cfg)
    after, found, held = after_of(changes, defaults), {r["address"]: r for r in rows}, []
    for address in sorted(addresses(after)):
        if "noselect" in confgen.source_options(_entry(after, address), after):
            continue
        row = found.get(address)
        if row is None:
            after = {**after, **set_counting(after, address, False)}
            changes["ntp_sources"], held = after["ntp_sources"], ["held"]
            defaults = [k for k in defaults if k != "ntp_sources"]
        elif not (row["counting"] or row["can_count"]):
            raise NetGpsError("not_ready", "Das Gerät liefert gerade keine brauchbare Zeit vom GPS.")
    return changes, defaults, held


# ---------------------------------------------------------------------------
# Schnipsel für den Raspberry Pi
# ---------------------------------------------------------------------------

SERVER_PLACEHOLDER = "<IP-dieses-Servers>"
COMMENT = "# Zeit nur vom GPS. Trag hier nie den Server ein, der dieses Gerät als Quelle nutzt."    # die Karte übersetzt ihn


def chrony_conf(server: str, pps: bool) -> str:
    """chrony.conf für einen Pi, der nur GPS nutzt. Bewusst ohne Internetquellen."""
    clock = ("refclock SHM 0 refid GPS precision 1e-1 offset 0.0 delay 0.2 poll 3 noselect\n"
             "refclock PPS /dev/pps0 lock GPS refid PPS poll 3\n" if pps else
             "refclock SHM 0 refid GPS precision 1e-1 offset 0.0 delay 0.2 poll 3\n")
    return (f"{COMMENT}\n{clock}allow {server}\ndriftfile /var/lib/chrony/chrony.drift\nmakestep 1 3\nrtcsync\n")


def snippet(server: str, pps: bool) -> str:
    """Ein Block zum Einfügen im Terminal des Pi (Raspberry Pi OS, Debian). gpsd hört dort von Haus aus nur lokal."""
    dev = "/dev/serial0 /dev/pps0" if pps else "/dev/ttyACM0"
    return ("sudo apt-get update && sudo apt-get install -y gpsd chrony\n"
            "sudo tee /etc/default/gpsd >/dev/null <<'EOF'\n"
            f'DEVICES="{dev}"\nGPSD_OPTIONS="-n"\nUSBAUTO="false"\nSTART_DAEMON="true"\nEOF\n'
            "sudo cp -n /etc/chrony/chrony.conf /etc/chrony/chrony.conf.vorher\n"
            "sudo tee /etc/chrony/chrony.conf >/dev/null <<'EOF'\n"
            f"{chrony_conf(server, pps)}EOF\n"
            "sudo systemctl enable gpsd chrony\n"
            "sudo systemctl restart gpsd.socket gpsd chrony\n")


def snippets(server: str) -> dict:
    text = server or SERVER_PLACEHOLDER
    return {"usb": snippet(text, False), "pps": snippet(text, True), "placeholder": SERVER_PLACEHOLDER, "comment": COMMENT}
