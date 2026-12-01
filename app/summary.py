"""Kurzzustand einer Instanz für den Verbund eigener Instanzen (GET /api/v1/summary).

Wer mehrere eigene Instanzen betreibt, kann sie sich gegenseitig zeigen lassen: Eine Instanz fragt die
andere mit einem API-Schlüssel mit Recht „summary“ ab (Pull, selbst eingerichtet, standardmäßig aus).
Dieser Schlüssel darf ausschließlich diesen einen Endpunkt lesen.

Die Antwort ist bewusst inhaltsarm und hat eine feste Allowlist (FIELDS):

  schema_version  Form dieser Antwort (SCHEMA_VERSION)
  verdict         Gesamturteil wie die Ampel im Dashboard: good | warn | crit
  state           genauer: good | warn | crit | syncing | island | down
  hints           Zahl der Hinweise (Warnungen und Störungen)
  stratum         Stratum der Instanz (1–15) oder null
  offset_s        Abweichung der Systemuhr in Sekunden (auf 100 ns gerundet) oder null
  error_bound_s   Fehlerschranke in Sekunden (auf 100 ns gerundet) oder null
  reference       Art der Referenz: GPS | PPS | PTP | NTP | DCF77 | REFCLOCK | LOCAL oder null –
                  nie Quellennamen, Refids oder Adressen
  gps_fix         GPS hat einen Fix (true/false), null = GPS nicht genutzt
  holdover        läuft ohne Referenz weiter (true/false), null = unbekannt
  version         Version von ntp-gui
  generated       Zeitpunkt der Antwort (Unix-Zeit, ganze Sekunden)
  title           nur mit „Titel im Verbund zeigen“ (federation_title, Standard aus)

Nie enthalten: Client-Adressen, Position, Satellitenwerte, Einstellungen, Namen von Quellen.
"""

from __future__ import annotations

import math
from typing import Any, Callable

SCHEMA_VERSION = 1
FIELDS = ("schema_version", "verdict", "state", "hints", "stratum", "offset_s", "error_bound_s", "reference",
          "gps_fix", "holdover", "version", "generated", "title")
VERDICTS = ("good", "warn", "crit")
STATES = ("good", "warn", "crit", "syncing", "island", "down")
REFERENCES = ("GPS", "PPS", "PTP", "NTP", "DCF77", "REFCLOCK", "LOCAL")
TITLE_MAX = 64

# Art der Stratum-1-Quelle (server.source_kind) → Kategorie im Verbund.
_KIND_TO_REFERENCE = {"GPS": "GPS", "GNSS": "GPS", "GPS + PPS": "PPS", "PTP": "PTP", "DCF77": "DCF77",
                      "NTP": "NTP"}


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _seconds(value: float | None) -> float | None:
    """Auf 100 ns runden – genug für den Vergleich, ohne Rauschen in den hinteren Stellen."""
    if value is None or abs(value) >= 1e6:
        return None
    return round(value, 7) + 0.0  # + 0.0: aus -0.0 wird 0.0


def overall(tracking: dict, insights: list) -> tuple[str, str, int]:
    """(verdict, state, hints) – dieselbe Reihenfolge wie das Gesamturteil der Übersicht (overview.js)."""
    items = [i for i in insights or [] if isinstance(i, dict)]
    crit = sum(1 for i in items if i.get("level") == "crit")
    warn = sum(1 for i in items if i.get("level") == "warn")
    hints = crit + warn
    if not tracking:
        return "crit", "down", hints
    if crit:
        return "crit", "crit", hints
    if not tracking.get("synchronised"):
        return "warn", ("island" if tracking.get("local_reference") else "syncing"), hints
    if warn:
        return "warn", "warn", hints
    return "good", "good", hints


def reference(tracking: dict, kind_of: Callable[[Any], str]) -> str | None:
    """Kategorie der Referenz. kind_of: Refid → Art (server.source_kind), nie die Refid selbst."""
    if not tracking:
        return None
    if tracking.get("local_reference"):
        return "LOCAL"
    if not tracking.get("synchronised"):
        return None
    if tracking.get("stratum") != 1:
        return "NTP"
    try:
        kind = kind_of(tracking.get("ref_name"))
    except Exception:
        kind = None
    return _KIND_TO_REFERENCE.get(str(kind or ""), "REFCLOCK")


def _title(cfg: dict) -> str | None:
    if not cfg.get("federation_title"):
        return None
    text = " ".join("".join(c for c in str(cfg.get("web_title") or "") if c.isprintable()).split())
    return text[:TITLE_MAX] or None


def gps_fix(cfg: dict, gps_state: dict | None) -> bool | None:
    """Fix ja/nein aus dem gpsd-Zustand – übernommen wird nur der Wahrheitswert."""
    if not cfg.get("gps_enable") or not isinstance(gps_state, dict) or not gps_state.get("enabled"):
        return None
    mode = _num(gps_state.get("mode"))
    return bool(mode is not None and mode >= 2)


def build(tracking: dict | None, insights: list | None, cfg: dict | None, gps_state: dict | None,
          extra: dict | None, version: str, now: float, kind_of: Callable[[Any], str]) -> dict:
    """Antwort von GET /api/v1/summary. Nur Felder aus FIELDS; was fehlt, ist null."""
    tracking = tracking if isinstance(tracking, dict) else {}
    cfg = cfg if isinstance(cfg, dict) else {}
    extra = extra if isinstance(extra, dict) else {}
    verdict, state, hints = overall(tracking, insights or [])
    stratum = tracking.get("stratum")
    stratum = stratum if isinstance(stratum, int) and not isinstance(stratum, bool) and 0 < stratum < 16 else None
    offset = _num(tracking.get("system_time_offset")) if tracking else None
    delay, disp = _num(tracking.get("root_delay")), _num(tracking.get("root_dispersion"))
    bound = None
    if delay is not None and disp is not None:
        bound = abs(delay) / 2 + abs(disp) + (abs(offset) if offset is not None else 0.0)
    hold = extra.get("holdover") if tracking and isinstance(extra.get("holdover"), bool) else None
    out = {
        "schema_version": SCHEMA_VERSION,
        "verdict": verdict,
        "state": state,
        "hints": hints,
        "stratum": stratum,
        "offset_s": _seconds(offset),
        "error_bound_s": _seconds(bound),
        "reference": reference(tracking, kind_of),
        "gps_fix": gps_fix(cfg, gps_state),
        "holdover": hold,
        "version": str(version or "")[:32],
        "generated": int(now),
    }
    title = _title(cfg)
    if title:
        out["title"] = title
    return {key: out[key] for key in FIELDS if key in out}
