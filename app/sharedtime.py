"""Woher kommt die Zeit dieses Servers wirklich? – auch dann, wenn er einem eigenen anderen Server folgt.

chronyd hält sich für synchron, sobald es irgendeiner Quelle folgt. Folgt es einem eigenen Server, der selbst frei
läuft (Partner oder Orphan), stammt die Zeit aber aus keiner echten Quelle. Dieses Modul trennt die Fälle:

  own              eine Quelle, die kein Partner ist, trägt die Zeit
  partner          folgt einem Partner, der selbst eine Quelle hat oder bereit ist
  partner_unknown  folgt einem Partner, über dessen Zustand es keine frische Auskunft gibt
  partner_lost     folgt einem Partner, der weder eine Quelle hat noch bereit ist
  holdover         keine Quelle ausgewählt, die Uhr läuft frei weiter
  island           nur die eigene Uhr oder die ungeprüfte Zeit eines anderen Servers (Inselbetrieb)
  none             nicht synchron
  None             keine Aussage (chronyc antwortet nicht)

Partner sind die Adressen aus „shared_time_servers“. Ihre Auskunft (peers.partner_info) beeinflusst nur Anzeige,
Hinweise und den eigenen Bereit-Zustand – nie chrony.conf, Dienste oder Einstellungen.

Rein: keine Verbindung, keine Datei, keine Uhr.
"""

from __future__ import annotations

import ipaddress
from typing import Any

STATES = ("own", "partner", "partner_unknown", "partner_lost", "holdover", "island", "none")
# Freilauf: Dahinter steht keine Quelle – nicht bereit, im Verlauf „Freilauf“, als PTP-Grandmaster „nicht synchron“.
FREE_RUNNING = frozenset({"partner_lost", "holdover", "island"})
# In diesen Zuständen ist der Server nicht bereit und seine Zeit gilt per PTP nicht als rückführbar.
UNPROVEN = FREE_RUNNING | {"partner_unknown"}
PARTNER_FRESH_SECONDS = 180.0    # so alt darf die letzte gültige Antwort des Partners höchstens sein
PARTNER_ISLAND_STRATUM = 10      # ab hier liefert ein Partner nur noch Freilaufzeit
MAX_PLACE = 5
MAX_SERVERS = 4                  # so viele Server mit kleinerem Platz höchstens
MAX_OFFSET_SECONDS = 1.0         # so weit darf die Uhr eines Partners beim Eintragen höchstens abweichen
KEYS = ("shared_time_place", "shared_time_servers")
# Auswahl in chrony mit Partnern. Mit den Standardwerten gewinnt ein frei laufender Partner im LAN gegen gute eigene
# Quellen: Er ist näher, und 1 ms je Stratum gleicht das nicht aus. Mit 10 ms verliert Stratum 10 gegen eigene Quellen
# (Stratum 2) bis etwa ± 80 ms, ein Partner mit GPS (Stratum 1) gewinnt weiter. Ohne combinelimit 0 mittelte chrony den
# frei laufenden Partner trotzdem ein, nach Entfernung gewichtet und damit fast allein.
SELECTION_LINES = ("stratumweight 0.01", "combinelimit 0")
COMBINE_FACTOR = 3.0             # Standard von combinelimit: so viel weiter weg gilt eine Quelle noch als gleichwertig


class SharedTimeError(ValueError):
    """Reihenfolge abgelehnt – kurzer Text für das Dashboard. key: Einstellung, an der es liegt."""

    def __init__(self, message: str, key: str = "shared_time_servers"):
        super().__init__(message)
        self.key = key


def address(value: Any) -> str | None:
    """IP-Adresse in einheitlicher Schreibweise (ohne Klammern und Zone, IPv4-mapped als IPv4), sonst None."""
    try:
        ip = ipaddress.ip_address(str(value or "").strip().strip("[]").split("%", 1)[0])
    except ValueError:
        return None
    mapped = getattr(ip, "ipv4_mapped", None)
    return str(mapped if mapped is not None else ip)


def partner_addresses(cfg: dict | None) -> frozenset[str]:
    """Adressen der Partner aus den Einstellungen; fehlt der Schlüssel oder ist er unbrauchbar: leer."""
    values = (cfg or {}).get("shared_time_servers")
    if not isinstance(values, (list, tuple)) or ("shared_time_place" in cfg and (place(cfg) or 0) < 2):
        return frozenset()
    return frozenset(a for a in map(address, values) if a)


def place(cfg: dict | None) -> int | None:
    """Eigener Platz 1–5 aus den Einstellungen, None = keiner."""
    value = (cfg or {}).get("shared_time_place")
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_PLACE:
        return None
    return value


def servers(cfg: dict | None) -> list[str]:
    """Partner in der eingetragenen Reihenfolge – leer ohne Platz und bei Platz 1."""
    if (place(cfg) or 0) < 2:
        return []
    return list(dict.fromkeys(a for a in map(address, (cfg or {}).get("shared_time_servers") or []) if a))


def selection_lines(cfg: dict | None) -> tuple[str, ...]:
    """Zeilen für chrony.conf, damit frei laufende Partner gute eigene Quellen nicht verdrängen – leer ohne Partner."""
    return SELECTION_LINES if servers(cfg) else ()


def local_stratum(cfg: dict | None) -> int | None:
    """Stratum der Freilaufzeit zum eigenen Platz: 10 bei Platz 1 bis 14 bei Platz 5; None ohne Platz."""
    own = place(cfg)
    return None if own is None else PARTNER_ISLAND_STRATUM + own - 1


def _source_hosts(cfg: dict) -> set[str]:
    return {a for a in (address(s.get("host")) for s in cfg.get("ntp_sources") or [] if isinstance(s, dict)) if a}


def _network_sources(cfg: dict) -> int:
    """Eigene Netzquellen, die chrony nutzen darf; ein Pool zählt mit seinen Servern."""
    total = 0
    for source in cfg.get("ntp_sources") or []:
        if isinstance(source, dict) and not source.get("noselect"):
            total += int(cfg.get("ntp_pool_maxsources") or 1) if source.get("type") == "pool" else 1
    return total


def _check_partner(addr: str, own_place: int, entries: list[dict]) -> None:
    """Ein eingetragener Partner muss bekannt sein, eben geantwortet haben und eine brauchbare Uhr zeigen."""
    found = [e for e in entries if e.get("address") == addr]
    if not found:
        raise SharedTimeError(f"{addr} gehört zu keinem Eintrag unter „Meine Server“. Trag den Server dort zuerst ein, "
                              "bei Bedarf mit seiner NTP-Adresse, und warte die erste Abfrage ab.")
    if len(found) > 1:
        raise SharedTimeError(f"{addr} passt zu mehreren Einträgen unter „Meine Server“. Trag dort je Server die "
                              "NTP-Adresse ein.")
    entry = found[0]
    age = entry.get("age_s")
    if not isinstance(age, (int, float)) or not 0 <= age <= PARTNER_FRESH_SECONDS:
        raise SharedTimeError(f"{addr} hat in den letzten {PARTNER_FRESH_SECONDS / 60:.0f} Minuten nicht geantwortet. "
                              "Prüfe den Eintrag unter „Meine Server“ und versuch es dann noch einmal.")
    other = entry.get("place")
    if other is None:
        raise SharedTimeError(f"{addr} nennt keinen Platz. Stell ihn dort zuerst ein und warte eine Minute. Nötig ist "
                              "mindestens Version 1.17.")
    if other >= own_place:
        raise SharedTimeError(f"{addr} hat Platz {other}. Hier gehören nur Server mit kleinerem Platz als "
                              f"{own_place} hin.")
    offset = entry.get("offset_s")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)):
        raise SharedTimeError(f"Von {addr} fehlt eine gültige NTP-Messung. Prüfe UDP-Port 123 und die NTP-Adresse unter "
                              "„Meine Server“.")
    if abs(offset) > MAX_OFFSET_SECONDS:
        raise SharedTimeError(f"Die Uhr von {addr} weicht um mehr als {MAX_OFFSET_SECONDS:.0f} s ab. Klär zuerst, welche "
                              "Uhr falsch geht.")


def changed(before: dict, after: dict) -> bool:
    """Ändert sich Platz oder Liste?"""
    return any(before.get(key) != after.get(key) for key in KEYS)


def check(before: dict, after: dict, entries: list[dict], own_addresses: Any = ()) -> list[str]:
    """Prüfung vor dem Speichern. Wirft SharedTimeError, gibt Warnungen zurück.

    Partner werden nur geprüft, wenn sich Platz oder Liste ändert: Ein ausgefallener Partner blockiert so kein
    anderes Speichern. Neue Widersprüche zu Orphan und Zeitquellen fallen immer auf.
    entries: peers.partner_entries()."""
    own_place = place(after)
    raw = after.get("shared_time_servers") or []
    new = changed(before, after)
    if own_place is not None and after.get("local_orphan") and (new or not before.get("local_orphan")):
        raise SharedTimeError("„Gemeinsame Zeit“ und „Zwei Server als gegenseitiger Ersatz (Orphan)“ gehen nicht "
                              "zusammen. Schalte eines davon aus.", "shared_time_place" if new else "local_orphan")
    double = [a for a in servers(after) if a in _source_hosts(after)]
    if double and (new or not set(double) <= (set(servers(before)) & _source_hosts(before))):
        raise SharedTimeError(f"{double[0]} steht auch unter „Zeitquellen“. Trag den Server nur an einer Stelle ein.",
                              "shared_time_servers" if new else "ntp_sources")
    if not new:
        return []
    if (own_place or 0) < 2:
        if raw:
            raise SharedTimeError("Mit Platz 0 oder 1 bleibt die Liste „Server mit kleinerem Platz“ leer.")
    elif not raw:
        raise SharedTimeError(f"Mit Platz {own_place} fehlt mindestens ein Server mit kleinerem Platz.")
    own = {a for a in map(address, own_addresses or ()) if a}
    for addr in servers(after):
        if addr in own:
            raise SharedTimeError(f"{addr} ist dieser Server selbst.")
        _check_partner(addr, own_place, entries)
    if own_place is None:
        return []
    warnings = []
    if (after.get("ntp_minsources") or 1) > 1:
        warnings.append("Gemeinsame Zeit: „Mindestens übereinstimmende Quellen“ ist größer als 1. Ein anderer Server "
                        "allein genügt dann nicht, wenn alle Quellen ausfallen.")
    if _network_sources(after) < 3:
        warnings.append("Gemeinsame Zeit: Dieser Server hat weniger als drei eigene Netzquellen. Mit drei erkennt "
                        "chrony eine falsch gehende.")
    return warnings


def conflicts(cfg: dict, entries: list[dict]) -> list[tuple[str, str]]:
    """Widersprüche, die erst nach dem Speichern auftreten: [(Art, Pseudonym)], ohne Namen und Adressen.

    double: anderer Server mit demselben Platz · order: Partner mit größerem Platz · unknown: Partner nennt keinen
    Platz · gone: Adresse gehört zu keinem Eintrag mehr · source: Partner ist auch Zeitquelle · empty: Liste fehlt.
    Zählt die letzte gültige Antwort; ohne Antwort seit dem Start gibt es dazu keine Aussage."""
    own_place = place(cfg)
    if own_place is None:
        return []
    listed = servers(cfg)
    out = [("double", e["alias"]) for e in entries if e.get("place") == own_place]
    if own_place > 1 and not listed:
        out.append(("empty", ""))
    # Ein Eintrag mit Hostnamen, der noch nie geantwortet hat, könnte zu jeder Adresse gehören.
    all_known = all(e.get("address") for e in entries)
    for addr in listed:
        found = [e for e in entries if e.get("address") == addr]
        if not found:
            if all_known:
                out.append(("gone", ""))
            continue
        for entry in found:
            other = entry.get("place")
            if other is None:
                if entry.get("age_s") is not None:
                    out.append(("unknown", entry["alias"]))
            elif other > own_place:
                out.append(("order", entry["alias"]))
    if any(addr in _source_hosts(cfg) for addr in listed):
        out.append(("source", ""))
    return list(dict.fromkeys(out))


def mark(sources: list[dict], cfg: dict | None) -> list[dict]:
    """Quellen, die Partner sind, mit partner=True kennzeichnen, ein GPS im eigenen Netz mit netgps=True (an Ort und Stelle).

    alternate=True: eigene Netzquelle, die chrony nur wegen combinelimit 0 nicht mit der gewählten mittelt oder weil sie
    weiter weg ist als das gewählte GPS im eigenen Netz. Als Vergleich für das GPS zählt sie weiter (is_used)."""
    import netgps
    partners, gps = partner_addresses(cfg), netgps.addresses(cfg)
    for source in sources if gps else []:
        if source.get("mode") in ("^", "=") and address(source.get("name")) in gps:
            source["netgps"] = True
    gps_chosen = any(s.get("netgps") and s.get("state") == "*" for s in sources)
    if partners or gps_chosen:
        own = []
        for source in sources:
            if source.get("mode") in ("^", "="):
                if address(source.get("name")) in partners:
                    source["partner"] = True
                elif not source.get("netgps"):
                    own.append(source)
        limit = next((s.get("error") for s in own if s.get("state") == "*"), None)
        if gps_chosen:      # keine fremde Quelle ist gewählt: Maßstab ist die beste, die chrony für richtig hält
            limit = min((s["error"] for s in own if s.get("state") == "-" and isinstance(s.get("error"), (int, float))), default=None)
        for source in own:
            error = source.get("error")
            if source.get("state") == "-" and isinstance(limit, (int, float)) and isinstance(error, (int, float)) \
                    and error <= COMBINE_FACTOR * limit:
                source["alternate"] = True
    return sources


def is_used(source: dict) -> bool:
    """Trägt die Quelle die Zeit, oder wäre sie ohne combinelimit 0 dabei?"""
    return source.get("state") in ("*", "+") or source.get("alternate") is True


def is_partner(source: Any) -> bool:
    return isinstance(source, dict) and source.get("partner") is True


def is_own(source: Any) -> bool:
    """Partner oder GPS im eigenen Netz: kein unabhängiger Zeuge für das GPS. Ein Störsender trifft beide Empfänger."""
    return is_partner(source) or (isinstance(source, dict) and source.get("netgps") is True)


def _own_network(value: Any) -> bool:
    return isinstance(value, dict) and value.get("k") in ("^", "=")


def without_partners(samples: list[dict], cfg: dict | None) -> list[dict]:
    """Verlaufspunkte ohne die Werte der Partner und der GPS-Geräte im eigenen Netz – sie sind keine Messreferenz. Ohne
    beides unverändert.

    Mit Partnern mittelt chrony nicht (combinelimit 0). Trägt eine eigene Netzquelle die Zeit, zählen die übrigen („-“)
    hier deshalb als mitgenutzt („+“), sonst fehlte der GPS-Kalibrierung die zweite Quelle zum Vergleich. Ebenso, wenn ein
    GPS im eigenen Netz gewählt ist: Fremde Quellen sind dann nur weiter weg."""
    import netgps
    partners, gps = partner_addresses(cfg), netgps.addresses(cfg)
    own = partners | gps
    if not own:
        return samples
    out = []
    for sample in samples:
        values = sample.get("sources") if isinstance(sample, dict) else None
        gps_chosen = isinstance(values, dict) and any(
            address(n) in gps and _own_network(v) and v.get("s") == "*" for n, v in values.items())
        if isinstance(values, dict) and any(address(name) in own for name in values):
            values = {n: v for n, v in values.items() if address(n) not in own}
            sample = {**sample, "sources": values}
        if gps_chosen or partners and isinstance(values, dict) and any(
                _own_network(v) and v.get("s") == "*" for v in values.values()):
            sample = {**sample, "sources": {n: {**v, "s": "+"} if _own_network(v) and v.get("s") == "-" else v
                                            for n, v in values.items()}}
        out.append(sample)
    return out


def _stratum(tracking: dict) -> int | None:
    value = tracking.get("stratum")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _partner_state(info: Any) -> str:
    """Zustand aus der Auskunft des gewählten Partners: {"age_s", "ready", "own_source"} oder None."""
    if not isinstance(info, dict):
        return "partner_unknown"
    age = info.get("age_s")
    if isinstance(age, bool) or not isinstance(age, (int, float)) or not 0 <= age <= PARTNER_FRESH_SECONDS:
        return "partner_unknown"
    if info.get("own_source") is True or info.get("ready") is True:
        return "partner"
    if info.get("own_source") is False and info.get("ready") is False:
        return "partner_lost"
    return "partner_unknown"   # Partner mit älterer Version nennt die Werte nicht


def _follows_partner(tracking: dict, cfg: dict) -> bool:
    """Nennt schon tracking einen Partner als Referenz? Bei IPv4 ist die Referenz-ID seine Adresse."""
    partners = partner_addresses(cfg)
    if not partners:
        return False
    try:
        by_id = str(ipaddress.IPv4Address(int(str(tracking.get("ref_id")), 16)))
    except ValueError:
        by_id = None
    return address(tracking.get("ref_name")) in partners or by_id in partners


def partner_is_island(state: str | None, tracking: dict) -> bool:
    """Folgt der Server einem Partner, dessen Stratum nur noch Freilaufzeit bedeutet?"""
    stratum = _stratum(tracking)
    return state in ("partner", "partner_unknown", "partner_lost") and stratum is not None \
        and stratum >= PARTNER_ISLAND_STRATUM


def reference_state(tracking: Any, sources: Any, cfg: dict | None, partner_info: dict | None = None) -> str | None:
    """Einer der Werte aus STATES oder None. Die Reihenfolge der Prüfungen ist verbindlich.

    sources wie chrony.sources() (mit „partner“ aus mark), partner_info: Adresse → Auskunft (peers.partner_info)."""
    if not isinstance(tracking, dict) or not tracking:
        return None
    if tracking.get("local_reference"):
        return "island"
    if not tracking.get("synchronised"):
        return "none"
    cfg = cfg or {}
    stratum = _stratum(tracking)
    if cfg.get("local_orphan") and cfg.get("serve_unsynced") and place(cfg) is None and stratum is not None:
        limit = cfg.get("local_stratum")
        if isinstance(limit, int) and stratum > limit:
            return "island"   # folgt per Orphan einem Server, der selbst nur seine eigene Uhr hat
    rows = [s for s in sources if isinstance(s, dict)] if isinstance(sources, (list, tuple)) else []
    free_running = stratum is not None and stratum >= PARTNER_ISLAND_STRATUM
    if not rows:
        return "island" if free_running and _follows_partner(tracking, cfg) else None
    selected = next((s for s in rows if s.get("state") == "*"), None)
    if selected is None:
        return "holdover"
    if free_running and (is_partner(selected) or _follows_partner(tracking, cfg)):
        return "island"   # auch neben guten eigenen Quellen: Die Uhr folgt gerade der Freilaufzeit
    if any(s.get("state") in ("*", "+", "-") and not is_partner(s) for s in rows):
        return "own"
    return _partner_state((partner_info or {}).get(address(selected.get("name"))))
