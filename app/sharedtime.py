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
    if not isinstance(values, (list, tuple)):
        return frozenset()
    return frozenset(a for a in map(address, values) if a)


def place(cfg: dict | None) -> int | None:
    """Eigener Platz 1–5 aus den Einstellungen, None = keiner."""
    value = (cfg or {}).get("shared_time_place")
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_PLACE:
        return None
    return value


def mark(sources: list[dict], cfg: dict | None) -> list[dict]:
    """Quellen, die Partner sind, mit partner=True kennzeichnen (an Ort und Stelle)."""
    partners = partner_addresses(cfg)
    if partners:
        for source in sources:
            if source.get("mode") in ("^", "=") and address(source.get("name")) in partners:
                source["partner"] = True
    return sources


def is_partner(source: Any) -> bool:
    return isinstance(source, dict) and source.get("partner") is True


def without_partners(samples: list[dict], cfg: dict | None) -> list[dict]:
    """Verlaufspunkte ohne die Werte der Partner – sie sind keine Messreferenz. Ohne Partner unverändert."""
    partners = partner_addresses(cfg)
    if not partners:
        return samples
    out = []
    for sample in samples:
        values = sample.get("sources") if isinstance(sample, dict) else None
        if isinstance(values, dict) and any(address(name) in partners for name in values):
            sample = {**sample, "sources": {n: v for n, v in values.items() if address(n) not in partners}}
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
    if cfg.get("local_orphan") and cfg.get("serve_unsynced") and stratum is not None:
        limit = cfg.get("local_stratum")
        if isinstance(limit, int) and stratum > limit:
            return "island"   # folgt per Orphan einem Server, der selbst nur seine eigene Uhr hat
    rows = [s for s in sources if isinstance(s, dict)] if isinstance(sources, (list, tuple)) else []
    if not rows:
        return None
    selected = next((s for s in rows if s.get("state") == "*"), None)
    if selected is None:
        return "holdover"
    if any(s.get("state") in ("*", "+", "-") and not is_partner(s) for s in rows):
        return "own"
    state = _partner_state((partner_info or {}).get(address(selected.get("name"))))
    return "island" if partner_is_island(state, tracking) else state
