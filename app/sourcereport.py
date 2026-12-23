"""Quellen-Zeugnis (1.14): Wie gut waren die Zeitquellen in den letzten 7 bzw. 30 Tagen?

Grundlage ist der vorhandene Verlauf – keine zusätzliche Messung, nichts geht hinaus. Gelesen wird die
5-Minuten-Vorverdichtung (History.source_buckets: SQLite liest je Zeile das Objekt „sources“ per json_extract,
ausgewertet wird in Python): Für 30 Tage sind das etwa 8640 Zeilen
statt etwa 260 000 Rohpunkten, so bleibt die Auswertung auch auf einem Raspberry Pi schnell. Seit 1.14 trägt
jeder 5-Minuten-Punkt je Quelle Zähler (history.SOURCE_COUNTS); ältere Punkte ohne Zähler zählen mit ihrem
letzten Zustand und ihrem gemittelten Offset.

Je Quelle:
  reach_pct        Anteil der Zeit mit Messung (zwischen erstem und letztem Auftreten der Quelle)
  selected_pct     Anteil „ausgewählt“ (*)
  combined_pct     Anteil „kombiniert“ (+)
  falseticker_pct  Anteil „Falseticker“ (x)
  unusable_pct     Anteil „zu unruhig“ (~), für chrony unbrauchbar
  offset_median_s  Median der Abweichung vom Median der Netzquellen mit Messung im selben 5-Minuten-Fenster, nur
                   aus Fenstern mit mindestens MAJORITY Netzquellen mit Messung – bei zweien lässt sich nicht sagen,
                   welche danebenliegt. Verglichen wird mit dem Median ALLER Netzquellen: Ab drei verschiebt ein
                   Ausreißer ihn nicht, und die Quelle, die selbst der Median ist, ist nicht der Ausreißer. Bleiben
                   ohne die Quelle selbst noch mindestens MAJORITY übrig, wird eine Netzquelle mit dem Median der
                   übrigen verglichen (dann genauso robust, aber ohne den eigenen Einfluss). Bei genau drei Quellen
                   wäre der Median der übrigen zwei ihr Mittelwert – ein Ausreißer zöge die guten mit. Referenzuhren
                   (GPS, PPS) werden mit dem Median aller Netzquellen verglichen. Vorzeichen wie die Spalte „Offset“.
  offset_iqr_s     Interquartilsabstand derselben Abweichungen (Streuung über die Zeit)
                   Bei einer Referenzuhr werden Versatz und Streuung nur angezeigt, nicht benotet: Netzquellen liegen
                   oft gemeinsam ein bis drei Millisekunden neben PPS (asymmetrische Wege), das ist kein Fehler der Uhr.
  gaps             Zahl der Lücken (mindestens ein 5-Minuten-Fenster ohne Messung), longest_gap_s die längste
  grade            Note 1 (sehr gut) bis 5 (mangelhaft), flags: was die Note drückt

Pool-Mitglieder werden, wo der Name bekannt ist (chrony sourcename, nur aus dem Zwischenspeicher), unter dem
Namen des Pools gruppiert. Das Ergebnis wird je Zeitraum eine Stunde zwischengespeichert. Die Hinweise daraus
(insights.source_report_insights) sind nur Hinweise – ntp-gui ändert an den Quellen nichts.
"""

from __future__ import annotations

import bisect
import copy
import math
import threading
import time
from typing import Any, Callable

ROLLUP_SECONDS = 300
DAYS = (7, 30)
DEFAULT_DAYS = 7
CACHE_SECONDS = 3600.0       # Ergebnis stündlich neu
EMPTY_CACHE_SECONDS = 300.0  # ohne genug Verlauf früher nachsehen
MIN_BUCKETS = 12             # mindestens 1 h Verlauf (12 × 5 min), sonst „noch keine Daten“
MAJORITY = 3                 # Netzquellen mit Messung im Fenster, damit eine Abweichung zählt
TOLERANCE_S = 0.001          # systematischer Versatz ab 1 ms
EMPTY_MESSAGE = "noch keine Daten, erste Auswertung nach 1 h"
NET_MODES = ("^", "=")
GRADE_LABELS = {1: "sehr gut", 2: "gut", 3: "befriedigend", 4: "schwach", 5: "mangelhaft"}

_CACHE: dict[int, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
_COMPUTE_LOCK = threading.Lock()
_WARMING = threading.Event()
_STATE = {"generation": 0, "failed_until": 0.0}   # unter _CACHE_LOCK


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def _median_without(ordered: list[float], value: float) -> float:
    """Median einer sortierten Liste ohne ein Vorkommen von value (die Quelle selbst) – ohne Kopie."""
    skip = bisect.bisect_left(ordered, value)
    n = len(ordered) - 1

    def at(j: int) -> float:
        return ordered[j if j < skip else j + 1]

    mid = n // 2
    return at(mid) if n % 2 else (at(mid - 1) + at(mid)) / 2


def _quantile(ordered: list[float], q: float) -> float:
    """Lineare Interpolation wie numpy (Methode „linear“) auf einer sortierten Liste."""
    pos = (len(ordered) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def _seconds(value: float | None) -> float | None:
    return None if value is None else round(value, 7) + 0.0


def _pct(value: float) -> float:
    """Anteil 0–1 als Prozent mit einer Nachkommastelle (begrenzt: Zähler aus einer Sicherung könnten unstimmig sein)."""
    return round(100.0 * min(1.0, max(0.0, value)), 1) + 0.0


def parse_days(value: Any) -> int | None:
    """„7“ oder „30“ (Standard 7); alles andere None."""
    if value in (None, ""):
        return DEFAULT_DAYS
    try:
        days = int(str(value).strip())
    except ValueError:
        return None
    return days if days in DAYS else None


# ---------------------------------------------------------------------------
# Auswertung
# ---------------------------------------------------------------------------

def grade(src: dict, days: int) -> tuple[int, list[str]]:
    """Note 1–5 und die Gründe (flags). Die schlechteste Einzelbewertung zählt."""
    marks: list[tuple[int, str]] = []

    def worse(value: float | None, steps: list[tuple[float, int]], flag: str, flag_from: int, low: bool = False):
        if value is None:
            return
        for limit, mark in steps:
            if (value < limit) if low else (value > limit):
                marks.append((mark, flag if mark >= flag_from else ""))
                return

    worse(src.get("reach_pct"), [(50, 5), (80, 4), (95, 3), (99, 2)], "reach", 3, low=True)
    worse(src.get("falseticker_pct"), [(50, 5), (20, 4), (5, 3), (1, 2)], "falseticker", 3)
    worse(src.get("unusable_pct"), [(50, 4), (20, 3), (5, 2)], "jitter", 3)
    offset = src.get("offset_median_s")
    worse(abs(offset) if offset is not None else None,
          [(10 * TOLERANCE_S, 5), (TOLERANCE_S, 4), (TOLERANCE_S / 4, 2)], "offset", 4)
    worse(src.get("offset_iqr_s"), [(5 * TOLERANCE_S, 3), (TOLERANCE_S, 2)], "spread", 3)
    per_day = (src.get("gaps") or 0) / max(1, days)
    worse(per_day, [(2, 3), (0.5, 2)], "gaps", 3)
    note = max([1] + [mark for mark, _ in marks])
    flags = []
    for _mark, flag in sorted(marks, key=lambda item: -item[0]):
        if flag and flag not in flags:
            flags.append(flag)
    return note, flags


def _finite(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _count(value: Any) -> float:
    """Zähler aus einem 5-Minuten-Punkt: nur endliche Zahlen ab 0 (kein Text, kein bool) – sonst 0. Eingespielte
    Sicherungen dürfen die Auswertung nicht abbrechen."""
    return value if type(value) in (int, float) and math.isfinite(value) and value > 0 else 0


class _Acc:
    """Sammelt die Werte einer Quelle über die Fenster (Index in der Liste der aufgezeichneten Fenster)."""
    __slots__ = ("present", "a", "p", "f", "u", "devs", "mode")

    def __init__(self) -> None:
        self.present: list[tuple[int, float]] = []   # (Index, Anteil mit Messung)
        self.a = self.p = self.f = self.u = 0.0
        self.devs: list[float] = []
        self.mode: str | None = None


def compute(buckets: list[tuple[int, dict]], days: int, now: float) -> dict:
    """Zeugnis aus History.source_buckets (ohne Zwischenspeicher)."""
    rows = [(int(b), entries) for b, entries in buckets if isinstance(entries, dict) and entries]
    base = {"schema_version": 1, "days": days, "generated": int(now), "from": int(now - days * 86400),
            "to": int(now), "buckets": len(rows),
            "coverage_pct": _pct(min(1.0, len(rows) * ROLLUP_SECONDS / (days * 86400))),
            "tolerance_s": TOLERANCE_S, "majority_min": MAJORITY}
    if len(rows) < MIN_BUCKETS:
        return {**base, "status": "empty", "message": EMPTY_MESSAGE,
                "ready_in_s": (MIN_BUCKETS - len(rows)) * ROLLUP_SECONDS, "net_sources": 0,
                "majority": False, "sources": []}
    acc: dict[str, _Acc] = {}
    net_modes = NET_MODES
    for idx, (_b, entries) in enumerate(rows):
        # Erst der Median der Netzquellen mit Messung in diesem Fenster, dann je Quelle sammeln.
        net = []
        for v in entries.values():
            if type(v) is dict and v.get("k") in net_modes:
                offset = v.get("o")
                count = v.get("c")
                if _finite(offset) and (not (type(count) is int and count > 0) or _count(v.get("m")) > 0):
                    net.append(offset)
        net.sort()
        count_net = len(net)
        median = _median(net) if net else None
        for name, v in entries.items():
            if type(v) is not dict:
                continue
            a = acc.get(name)
            if a is None:
                a = acc[name] = _Acc()
            get = v.get
            offset = get("o")
            if not _finite(offset):
                offset = None
            count = get("c")
            if type(count) is int and count > 0:
                inv = 1.0 / count
                # Ganzzahl ab 0 ist der Normalfall (schnell), alles andere prüft _count.
                m, sel, comb, false, rough = get("m", 0), get("a", 0), get("p", 0), get("f", 0), get("u", 0)
                if type(m) is not int or m < 0:
                    m = _count(m)
                if type(sel) is not int or sel < 0:
                    sel = _count(sel)
                if type(comb) is not int or comb < 0:
                    comb = _count(comb)
                if type(false) is not int or false < 0:
                    false = _count(false)
                if type(rough) is not int or rough < 0:
                    rough = _count(rough)
                frac = min(1.0, m * inv)
                a.a += sel * inv
                a.p += comb * inv
                a.f += false * inv
                a.u += rough * inv
            else:  # 5-Minuten-Punkt von vor 1.14: letzter Zustand, Offset nur bei Messung
                frac = 1.0 if offset is not None else 0.0
                state = get("s")
                if state == "*":
                    a.a += 1
                elif state == "+":
                    a.p += 1
                elif state == "x":
                    a.f += 1
                elif state == "~":
                    a.u += 1
            a.present.append((idx, frac))
            mode = get("k")
            if mode:
                a.mode = mode
            if offset is None or frac <= 0 or count_net < MAJORITY:
                continue
            if mode == "#":
                a.devs.append(offset - median)
            elif mode in net_modes:
                a.devs.append(offset - (_median_without(net, offset) if count_net > MAJORITY else median))
    sources = []
    for name in sorted(acc):
        a = acc[name]
        first, last = a.present[0][0], a.present[-1][0]
        span = last - first + 1
        gaps = longest = run = 0
        previous = first - 1
        measured = 0.0
        for idx, frac in a.present:
            run += idx - previous - 1          # aufgezeichnete Fenster ohne diese Quelle
            if frac > 0:
                if run:
                    gaps, longest = gaps + 1, max(longest, run)
                run = 0
                measured += frac
            else:
                run += 1
            previous = idx
        if run:
            gaps, longest = gaps + 1, max(longest, run)
        present = len(a.present)
        refclock = a.mode == "#"
        ordered = sorted(a.devs)
        enough = len(ordered) >= MIN_BUCKETS
        src = {
            "name": name,
            "kind": "refclock" if refclock else "net",
            "mode": a.mode,
            "hours": round(span * ROLLUP_SECONDS / 3600, 1),
            "reach_pct": _pct(measured / span),
            "selected_pct": _pct(a.a / present),
            "combined_pct": _pct(a.p / present),
            "falseticker_pct": _pct(a.f / present),
            "unusable_pct": _pct(a.u / present),
            "offset_median_s": _seconds(_median(ordered)) if enough else None,
            "offset_iqr_s": _seconds(_quantile(ordered, 0.75) - _quantile(ordered, 0.25)) if enough else None,
            "offset_points": len(ordered),
            "gaps": gaps,
            "longest_gap_s": longest * ROLLUP_SECONDS,
            "enough_data": present >= MIN_BUCKETS,
        }
        # Referenzuhr: Versatz und Streuung gegen das Netz nur zeigen, nicht benoten (siehe Modulkopf).
        src["offset_graded"] = not refclock
        src["grade"], src["flags"] = grade({**src, "offset_median_s": None, "offset_iqr_s": None}
                                           if refclock else src, days)
        src["grade_label"] = GRADE_LABELS[src["grade"]]
        sources.append(src)
    usable_net = [s for s in sources if s["kind"] == "net" and s["enough_data"] and s["reach_pct"] >= 50]
    sources.sort(key=lambda s: (s["kind"] != "net", s["name"]))
    return {**base, "status": "ok", "message": None, "ready_in_s": 0, "net_sources": len(usable_net),
            "majority": len(usable_net) >= MAJORITY, "sources": sources}


# ---------------------------------------------------------------------------
# Gruppen (Pool) und Zwischenspeicher
# ---------------------------------------------------------------------------

def _pool_hosts() -> set[str]:
    try:
        import settings
        return {str(s.get("host")) for s in settings.values().get("ntp_sources") or []
                if isinstance(s, dict) and s.get("type") == "pool" and s.get("host")}
    except Exception:  # noqa: BLE001 – ohne Einstellungen keine Gruppen
        return set()


def _cached_name(address: str) -> str | None:
    try:
        import chrony
        return chrony.cached_source_name(address)
    except Exception:  # noqa: BLE001
        return None


def decorate(result: dict, names: Callable[[str], str | None] | None = None,
             pools: set[str] | None = None) -> dict:
    """Konfigurierte Namen und Pool-Gruppen ergänzen (billig, deshalb nicht im Zwischenspeicher). Gruppiert wird
    nach dem Namen, unter dem chrony die Quelle kennt – wenn er ein eingetragener Pool ist oder mehrere Quellen
    ihn teilen. Unbekannte Namen (Quelle schon länger weg) bleiben ohne Gruppe."""
    names = names or _cached_name
    pools = _pool_hosts() if pools is None else pools
    sources = result.get("sources") or []
    host = {}
    for src in sources:
        name = names(src["name"]) if src.get("kind") == "net" else None
        host[src["name"]] = name if name and name != src["name"] else None
    shared: dict[str, int] = {}
    for name in host.values():
        if name:
            shared[name] = shared.get(name, 0) + 1
    groups: dict[str, list[str]] = {}
    for src in sources:
        name = host.get(src["name"])
        src["hostname"] = name
        src["group"] = name if name and (name in pools or shared.get(name, 0) > 1) else None
        if src["group"]:
            groups.setdefault(src["group"], []).append(src["name"])
    sources.sort(key=lambda s: (s.get("kind") != "net", s.get("group") or s.get("hostname") or s["name"],
                                s["name"]))
    result["groups"] = [{"name": name, "members": members} for name, members in sorted(groups.items())]
    return result


def _fresh(entry: tuple[float, dict] | None, now_mono: float) -> bool:
    if not entry:
        return False
    ttl = EMPTY_CACHE_SECONDS if entry[1].get("status") == "empty" else CACHE_SECONDS
    return now_mono - entry[0] < ttl


def build(history, days: int = DEFAULT_DAYS, now: float | None = None,
          names: Callable[[str], str | None] | None = None, pools: set[str] | None = None) -> dict:
    """Zeugnis für GET /api/sources/report: aus dem Zwischenspeicher, sonst neu (höchstens eine Auswertung
    gleichzeitig)."""
    if days not in DAYS:
        raise ValueError("days muss 7 oder 30 sein")
    with _COMPUTE_LOCK:
        with _CACHE_LOCK:
            entry = _CACHE.get(days)
            generation = _STATE["generation"]
        cached = _fresh(entry, time.monotonic())
        if not cached:
            wall = time.time() if now is None else now
            result = compute(history.source_buckets(wall - days * 86400, wall), days, wall)
            entry = (time.monotonic(), result)
            with _CACHE_LOCK:
                # Nach reset() (eingespielte Sicherung) nicht das Ergebnis aus dem alten Verlauf ablegen.
                if _STATE["generation"] == generation:
                    _CACHE[days] = entry
    out = copy.deepcopy(entry[1])
    out["cached"] = cached
    return decorate(out, names, pools)


def cached(days: int = DEFAULT_DAYS) -> dict | None:
    """Das zwischengespeicherte Zeugnis (auch älter als eine Stunde) oder None – rechnet nie (für die Hinweise im
    Status, der alle paar Sekunden abgefragt wird)."""
    with _CACHE_LOCK:
        entry = _CACHE.get(days)
    if not entry:
        return None
    out = copy.deepcopy(entry[1])
    out["cached"] = True
    return decorate(out)


def warm(history) -> None:
    """Im Takt der Messung: Ist das 7-Tage-Zeugnis älter als eine Stunde, im Hintergrund neu rechnen. Wirft nie."""
    try:
        with _CACHE_LOCK:
            entry = _CACHE.get(DEFAULT_DAYS)
            failed_until = _STATE["failed_until"]
        now_mono = time.monotonic()
        if _fresh(entry, now_mono) or now_mono < failed_until or _WARMING.is_set():
            return
        _WARMING.set()

        def run():
            try:
                build(history, DEFAULT_DAYS)
            except Exception as exc:  # noqa: BLE001 – die Auswertung darf nichts aufhalten
                with _CACHE_LOCK:   # nicht in jedem Messtakt erneut versuchen
                    _STATE["failed_until"] = time.monotonic() + EMPTY_CACHE_SECONDS
                print(f"[web] Quellen-Bewertung nicht berechnet: {exc}", flush=True)
            finally:
                _WARMING.clear()

        threading.Thread(target=run, name="sourcereport", daemon=True).start()
    except Exception:  # noqa: BLE001
        _WARMING.clear()


def reset() -> None:
    """Zwischenspeicher leeren (Tests, Wiederherstellung einer Sicherung)."""
    with _CACHE_LOCK:
        _CACHE.clear()
        _STATE["generation"] += 1
        _STATE["failed_until"] = 0.0
