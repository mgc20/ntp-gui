"""Tagesbild der Übersicht: die letzten 24 h und die Anfragen der letzten sieben Tage, fertig für die Diagramme.

Grundlage ist der vorhandene Verlauf – keine zusätzliche Messung, nichts geht hinaus:

* **Tag** (day): 288 Abschnitte zu 5 Minuten aus der Vorverdichtung (History.rollup_points, ≈ 289 Zeilen). Je Abschnitt
  Abweichung, Frequenz, Temperatur, GPS-Signal (mittleres Signal/Rauschen in dB-Hz), GPS-Fix, Anfragen/min und je
  Quelle Zustand und gemittelter Offset. Ohne Messwert steht None – nichts wird aufgefüllt oder geschätzt.
* **Woche** (week): Anfragen/min je Stunde der letzten sieben Kalendertage in Ortszeit des Servers
  (History.rollup_values liest dafür nur den Zählerstand).

Anfragen entstehen aus dem Zähler von chronyd: Differenz zweier benachbarter Abschnitte durch ihren Abstand. Nach einem
Neustart (Zähler springt zurück) und über Lücken gibt es keinen Wert.

Zwischengespeichert: Tag 30 s, Woche 10 min; höchstens eine Rechnung gleichzeitig. Keine Satellitenwinkel, keine
Position, keine Client-Adressen – nur Kennzahlen.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any

import timeline

BUCKET = timeline.BUCKET
BUCKETS = timeline.BUCKETS
DAY_TTL = 30.0           # s (monoton)
WEEK_TTL = 600.0
MAX_STEP = 900.0         # s zwischen zwei Zählerständen – weiter auseinander gilt als Lücke
MIN_HOUR = 600.0         # s Messzeit, ab der eine Stunde einen Wert bekommt
MAX_SOURCES = 24
# Zustände, die chrony für eine Quelle meldet; alles andere wird zu „?“ (keine Messung).
SOURCE_STATES = frozenset("*+-x~")

_LOCK = threading.Lock()
_CACHE: dict[str, tuple[Any, float, dict]] = {}   # Art → (id(Verlauf), Zeitpunkt monoton, Ergebnis)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _sig(value: float | None, digits: int = 5) -> float | None:
    """Auf wenige gültige Stellen gerundet – hält die Antwort klein."""
    return None if value is None else float(f"{value:.{digits}g}")


def _group(point: dict, name: str) -> dict:
    value = point.get(name)
    return value if isinstance(value, dict) else {}


def _fix(point: dict) -> int | None:
    """1/0: In mindestens der Hälfte der Messpunkte mit bzw. ohne Fix; None ohne GPS-Daten."""
    if not isinstance(point.get("gps"), dict):
        return None
    counts = _group(point, "r")
    total, fixed = _num(counts.get("g")), _num(counts.get("f"))
    if total:
        return 1 if (fixed or 0) * 2 >= total else 0
    mode = _num(point["gps"].get("mode"))
    return None if mode is None else int(mode >= 2)


def _source(values: dict) -> tuple[str, float | None]:
    """(Zustand, Offset) einer Quelle in einem Abschnitt; ohne Messung („?“, None)."""
    measured = values.get("m")
    offset = _num(values.get("o"))
    if measured == 0 or values.get("n") or (measured is None and offset is None):
        return "?", None
    state = values.get("s")
    return (state if state in SOURCE_STATES else "?"), offset


def rates(stands: list[tuple[int, float | None, float | None]]) -> dict[int, tuple[float, float]]:
    """{b: (Anfragen, Sekunden)} je Abschnitt aus [(b, t, Zählerstand)] – ohne Rücksprünge und Lücken."""
    out: dict[int, tuple[float, float]] = {}
    before: tuple[float, float] | None = None
    for b, t, served in stands:
        t, served = _num(t), _num(served)
        if t is None or served is None:
            before = None
            continue
        if before is not None:
            step, delta = t - before[0], served - before[1]
            if 0 < step <= MAX_STEP and delta >= 0:
                out[b] = (delta, step)
        before = (t, served)
    return out


def day(hist, now: float | None = None) -> dict[str, Any]:
    """Die letzten 24 h in 288 Abschnitten (ohne Zwischenspeicher)."""
    now = time.time() if now is None else float(now)
    end_b = int(now) // BUCKET
    start_b = end_b - BUCKETS + 1
    rows = hist.rollup_points((start_b - 1) * BUCKET, (end_b + 1) * BUCKET - 1)
    out: dict[str, Any] = {"start": start_b * BUCKET, "bucket": BUCKET, "count": BUCKETS, "measured": 0}
    series: dict[str, list] = {key: [None] * BUCKETS for key in ("offset", "freq", "temp", "snr", "fix", "rate")}
    sources: dict[str, dict[str, Any]] = {}
    for b, point in rows:
        i = b - start_b
        if not 0 <= i < BUCKETS:
            continue
        out["measured"] += 1
        series["offset"][i] = _sig(_num(point.get("offset")))
        series["freq"][i] = _sig(_num(point.get("freq")), 6)
        series["temp"][i] = _sig(_num(point.get("temp")), 4)
        series["fix"][i] = _fix(point)
        if series["fix"][i]:   # ohne Fix bliebe der letzte oder ein halber Wert stehen
            series["snr"][i] = _sig(_num(_group(point, "gps").get("snr")), 4)
        for name, values in _group(point, "sources").items():
            if not isinstance(values, dict):
                continue
            entry = sources.get(name)
            if entry is None:
                if len(sources) >= MAX_SOURCES:
                    continue
                entry = sources[name] = {"kind": "net", "states": [" "] * BUCKETS, "offsets": [None] * BUCKETS}
            if values.get("k") == "#":
                entry["kind"] = "refclock"
            entry["states"][i], offset = _source(values)
            entry["offsets"][i] = _sig(offset, 4)
    for b, (count, seconds) in rates([(b, p.get("t"), p.get("served")) for b, p in rows]).items():
        if 0 <= b - start_b < BUCKETS:
            series["rate"][b - start_b] = _sig(count / seconds * 60, 4)
    for entry in sources.values():
        entry["states"] = "".join(entry["states"])
    return {**out, "series": series, "sources": sources}


def week(hist, now: float | None = None, days: int = 7) -> dict[str, Any]:
    """Anfragen/min je Stunde der letzten `days` Kalendertage (Ortszeit), ältester zuerst (ohne Zwischenspeicher).
    Die doppelte Stunde der Zeitumstellung zählt zusammen, die übersprungene bleibt leer."""
    now = time.time() if now is None else float(now)
    lt = time.localtime(now)
    # mktime rechnet auch über Monatsgrenzen (Tag 0 = letzter Tag des Vormonats); 12 Uhr ist nie von der Umstellung betroffen.
    dates = [time.localtime(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday - back, 12, 0, 0, 0, 0, -1)))
             for back in range(days - 1, -1, -1)]
    index = {(d.tm_year, d.tm_yday): i for i, d in enumerate(dates)}
    first = dates[0]
    start = time.mktime((first.tm_year, first.tm_mon, first.tm_mday, 0, 0, 0, 0, 0, -1))
    sums = [[[0.0, 0.0] for _hour in range(24)] for _day in dates]
    rows = hist.rollup_values("served", start - BUCKET, now)
    for b, (count, seconds) in rates(rows).items():
        at = time.localtime(b * BUCKET)
        row = index.get((at.tm_year, at.tm_yday))
        if row is not None:
            cell = sums[row][at.tm_hour]
            cell[0] += count
            cell[1] += seconds
    return {"unit": "per_minute",
            "days": [{"date": time.strftime("%Y-%m-%d", d), "weekday": d.tm_wday,
                      "hours": [_sig(count / seconds * 60, 4) if seconds >= MIN_HOUR else None
                                for count, seconds in sums[i]]} for i, d in enumerate(dates)]}


def _cached(kind: str, hist, ttl: float, make) -> dict[str, Any]:
    """Aufruf unter _LOCK."""
    entry = _CACHE.get(kind)
    if entry and entry[0] == id(hist) and time.monotonic() - entry[1] < ttl:
        return entry[2]
    value = make(hist)
    _CACHE[kind] = (id(hist), time.monotonic(), value)
    return value


def build(hist) -> dict[str, Any]:
    """GET /api/overview/day."""
    with _LOCK:
        return {"day": _cached("day", hist, DAY_TTL, day), "week": _cached("week", hist, WEEK_TTL, week)}


def reset() -> None:
    """Zwischenspeicher leeren (Tests, Wiederherstellung einer Sicherung)."""
    with _LOCK:
        _CACHE.clear()
