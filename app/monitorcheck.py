"""Prüf-Endpunkt für das vorhandene Monitoring (GET /api/v1/check).

Nagios, Icinga, Checkmk, Zabbix oder Uptime Kuma fragen ntp-gui mit einem eigenen engen Schlüsselrecht
„check“ ab – ohne Agent, ohne zusätzliche Software auf dem Zeitserver. Ein „check“-Schlüssel darf nur diesen
einen Endpunkt lesen; Lese- und Verwaltungsschlüssel und die Anmeldung dürfen ihn auch.

Das Urteil ist dasselbe wie im Kurzzustand (summary.overall, also die Ampel der Übersicht):

  good → 0 OK, warn → 1 WARNING, crit → 2 CRITICAL
  state „unknown“ (Hinweise nicht ermittelbar) und jeder Fehler beim Ermitteln → 3 UNKNOWN

Antwort als Text im Stil eines Nagios-Plugins (eine Zeile, Leistungsdaten hinter „|“):

  OK – synchron, Stratum 1, Referenz PPS | offset=0.0000002s;-0.1:0.1;-1:1 error_bound=0.0000045s;0.1;1 stratum=1;;;0;16 hints=0

oder mit ?format=json als Objekt mit fester Allowlist (FIELDS). Die Schwellen in den Leistungsdaten stammen aus
der vorhandenen Einstellung „Grenze der Fehlerschranke für /readyz“ (ready_max_error_ms): Warnung ab dieser
Grenze, kritisch ab dem Zehnfachen. Sie dienen Diagrammen und eigenen Regeln im Monitoring; den Status selbst
bestimmt allein das Gesamturteil.

Nie enthalten: Adressen, Namen von Quellen oder Clients, Position, Titel des Dashboards, Einstellungen.
"""

from __future__ import annotations

import math
from typing import Any

LABELS = ("OK", "WARNING", "CRITICAL", "UNKNOWN")
STATUS_OF_VERDICT = {"good": 0, "warn": 1, "crit": 2}
FORMATS = ("text", "json")
FIELDS = ("status", "label", "text", "verdict", "state", "hints", "stratum", "offset_s", "error_bound_s",
          "reference", "thresholds", "generated")
# Freitextfelder – nur sie prüft die Schlussprüfung im egress-Filter; alle übrigen sind Zahlen oder None.
TEXT_FIELDS = ("label", "text", "verdict", "state", "reference")
CRIT_FACTOR = 10.0
# Kategorien wie im Kurzzustand – nie Quellennamen, Refids oder Adressen.
_REFERENCES = ("GPS", "PPS", "PTP", "NTP", "DCF77", "REFCLOCK", "LOCAL")


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _stratum(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 16 else None


def _hints(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 100000 else None


def status_of(verdict: Any, state: Any) -> int:
    """Nagios-Status 0–3 aus dem Gesamturteil. Nicht ermittelbar (state unknown) oder unbekannte Werte → 3."""
    if state == "unknown":
        return 3
    return STATUS_OF_VERDICT.get(verdict if isinstance(verdict, str) else "", 3)


def thresholds(limit_ms: Any) -> dict:
    """Warn- und Kritisch-Schwelle in Sekunden aus der Grenze für /readyz (Millisekunden)."""
    limit = _num(limit_ms)
    if limit is None or not 0 < limit <= 10000:
        limit = 100.0
    warn = limit / 1000.0
    return {"warn_s": round(warn, 9), "crit_s": round(warn * CRIT_FACTOR, 9)}


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def short_text(summary: dict) -> str:
    """Kurztext ohne Namen und Adressen – nur Zustand, Zahlen und die Art der Referenz."""
    state = summary.get("state")
    stratum = _stratum(summary.get("stratum"))
    hints = _hints(summary.get("hints"))
    reference = summary.get("reference") if summary.get("reference") in _REFERENCES else None
    if state == "down":
        return "chronyd antwortet nicht"
    if state == "syncing":
        return "noch nicht synchron"
    if state == "island":
        return "Inselbetrieb, keine Zeitquelle erreichbar"
    if state == "crit":
        return "Störung in der Übersicht" + (f" ({_plural(hints, 'Hinweis', 'Hinweise')})" if hints else "")
    parts = []
    if state == "unknown":
        parts.append("Hinweise nicht ermittelbar")
    elif state == "warn":
        parts.append(_plural(hints, "Hinweis", "Hinweise") + " in der Übersicht" if hints else "Hinweis in der Übersicht")
    elif state == "good":
        parts.append("synchron")
    else:
        return "Zustand nicht ermittelbar"
    if stratum is not None:
        parts.append(f"Stratum {stratum}")
    if reference:
        parts.append(f"Referenz {reference}")
    return ", ".join(parts)


def build(summary: dict | None, limit_ms: Any) -> dict:
    """Antwort von GET /api/v1/check?format=json aus dem Kurzzustand (summary.build). Nur Felder aus FIELDS.

    summary=None heißt: Der Zustand ließ sich nicht ermitteln (Fehler) – dann UNKNOWN."""
    limits = thresholds(limit_ms)
    if not isinstance(summary, dict):
        return {"status": 3, "label": LABELS[3], "text": "Zustand nicht ermittelbar", "verdict": None,
                "state": None, "hints": None, "stratum": None, "offset_s": None, "error_bound_s": None,
                "reference": None, "thresholds": limits, "generated": None}
    status = status_of(summary.get("verdict"), summary.get("state"))
    generated = summary.get("generated")
    out = {
        "status": status,
        "label": LABELS[status],
        "text": short_text(summary) if status != 3 or summary.get("state") == "unknown" else "Zustand nicht ermittelbar",
        "verdict": summary.get("verdict") if summary.get("verdict") in STATUS_OF_VERDICT else None,
        "state": summary.get("state") if isinstance(summary.get("state"), str) else None,
        "hints": _hints(summary.get("hints")),
        "stratum": _stratum(summary.get("stratum")),
        "offset_s": _num(summary.get("offset_s")),
        "error_bound_s": _num(summary.get("error_bound_s")),
        "reference": summary.get("reference") if summary.get("reference") in _REFERENCES else None,
        "thresholds": limits,
        "generated": generated if isinstance(generated, int) and not isinstance(generated, bool) else None,
    }
    return {key: out[key] for key in FIELDS}


def _perf_number(value: float | None) -> str:
    """Leistungsdaten ohne Exponentenschreibweise (die viele Auswerter nicht lesen); fehlend = „U“."""
    if value is None:
        return "U"
    text = f"{value:.9f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _perf_seconds(value: Any) -> str:
    """Sekunden mit Einheit „s“; ein fehlender Wert ist nur „U“ (ohne Einheit, wie die Plugin-Richtlinien)."""
    text = _perf_number(_num(value))
    return text if text == "U" else text + "s"


def text_line(result: dict) -> str:
    """Eine Zeile im Stil eines Nagios-Plugins: „LABEL – Kurztext | Leistungsdaten“."""
    warn = _perf_number(_num((result.get("thresholds") or {}).get("warn_s")))
    crit = _perf_number(_num((result.get("thresholds") or {}).get("crit_s")))
    text = " ".join(str(result.get("text") or "").replace("|", "/").split())
    perf = [f"offset={_perf_seconds(result.get('offset_s'))};-{warn}:{warn};-{crit}:{crit}",
            f"error_bound={_perf_seconds(result.get('error_bound_s'))};{warn};{crit}"]
    stratum = result.get("stratum")
    perf.append(f"stratum={stratum if stratum is not None else 'U'};;;0;16")
    hints = result.get("hints")
    perf.append(f"hints={hints if hints is not None else 'U'};;;0")
    label = result.get("label") if result.get("label") in LABELS else LABELS[3]
    return f"{label} – {text} | {' '.join(perf)}\n"
