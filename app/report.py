"""Wochen- und Monatsbericht (1.15) und CSV-Export des Verlaufs.

**Bericht** (GET /api/report?von=JJJJ-MM-TT&bis=JJJJ-MM-TT, Recht „read“): Kennzahlen eines Zeitraums von 1 bis
MAX_DAYS ganzen Tagen (Ortszeit des Servers, bis einschließlich „bis“; der laufende Tag endet jetzt):

* Anteil synchron (Zustand „synchron“ oder „Warnung“ der Zeitleiste: Quelle ausgewählt, |Offset| < 50 ms – genau
  die Regel des Tagesberichts), Anteil innerhalb 1 ms und 10 ms, größter |Offset| und P99,
* Holdover-Zeit und die längsten Holdover-Abschnitte, Neustarts, GPS-Verfügbarkeit (Anteil der Messpunkte mit
  Fix), Zahl der Clients (nur die Anzahl: höchste und mittlere),
* je Quelle (Server, nicht Adresse) Verfügbarkeit, Zahl und Länge der Ausfälle – benannt nur nach Kategorie (GPS, PPS, PTP, NTP …), mit
  Namen nur bei bekannten öffentlichen Zeitdiensten (egress.is_public_host); nie eine eigene Adresse oder ein
  eigener Hostname,
* Zustandsband je Tag (5-Minuten-Fenster wie die Zeitleiste), Tageswerte, |Offset| je Stunde für das Diagramm und
  die Ereignisliste (Marker der Zeitleiste; Titel durch den Datenschutzfilter, Zweck „report“).

Gerechnet wird aus der 5-Minuten-Verdichtung (history.rollup_points): Zähler je Zustand „z“ (timeline) und die
Kennzahlen „r“ (history.report_counts: Betragsklassen des Offsets, Maximum, GPS-Fix, Clients). So sind Maximum und
Anteile exakt wie aus den Rohpunkten; P99 ist die Obergrenze der Betragsklasse (1-2-5-Stufen), in der das
99. Perzentil liegt, höchstens das Maximum. Ältere 5-Minuten-Punkte ohne „r“ (vor 1.15) gehen mit ihrem Mittelwert
ein – dann steht im Bericht „estimated“.

**CSV** (GET /api/history?format=csv, siehe csv_rows): feste Spalten über egress.report_csv. Keine Position, keine
Satellitenzahl, kein HDOP, keine Quellennamen, keine Client-Angaben.

Nichts verlässt den Server von selbst: Bericht und CSV holt sich nur, wer angemeldet ist oder einen Schlüssel mit
Recht „read“ hat (ein Schlüssel mit Recht „summary“ bekommt 403).
"""

from __future__ import annotations

import datetime
import math
import re
import threading
import time
from typing import Any, Callable

import egress
import history
import sourcereport
import timeline

SCHEMA_VERSION = 1
BUCKET = history.ROLLUP_SECONDS
MAX_DAYS = 31                 # Bericht: höchstens so viele Tage
CSV_MAX_DAYS = 92             # CSV: Zeitraum höchstens so lang
CSV_MAX_ROWS = 10_000         # CSV: höchstens so viele Zeilen (sonst gröbere Stufe wählen)
CSV_STEPS = (300, 900, 3600, 21600, 86400)
CSV_DEFAULT_STEP = 3600
EVENTS_SHOWN = 300            # Ereignisliste im Bericht: die neuesten so vielen
EVENTS_COUNTED = 5000         # gezählt (Neustarts) werden bis zu so viele
HOLDOVER_SHOWN = 20
SOURCES_SHOWN = 16
CACHE_TTL = 300.0             # s (monoton) – so lange gilt ein gerechneter Bericht
CACHE_SIZE = 4
WITHIN = (1e-3, 1e-2)          # Grenzen der Anteile „innerhalb 1 ms / 10 ms“ (Kanten in history.REPORT_EDGES)

# Kategorie einer Quelle: Refclocks über server.source_kind (wie /api/v1/summary), alles andere ist NTP.
_KIND_TO_CATEGORY = {"GPS": "GPS", "GNSS": "GPS", "GPS + PPS": "PPS", "PTP": "PTP", "DCF77": "DCF77", "NTP": "NTP"}
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ReportError(ValueError):
    """Ungültiger Zeitraum oder ungültige Stufe (→ 400 mit Klartext)."""


# ---------------------------------------------------------------------------
# Zeitraum
# ---------------------------------------------------------------------------

def _local_midnight(day: datetime.date) -> float:
    return time.mktime((day.year, day.month, day.day, 0, 0, 0, 0, 0, -1))


def _today(now: float) -> datetime.date:
    lt = time.localtime(now)
    return datetime.date(lt.tm_year, lt.tm_mon, lt.tm_mday)


def parse_day(text: Any, name: str) -> datetime.date:
    value = str(text or "").strip()
    if not _DAY_RE.match(value):
        raise ReportError(f"{name} muss ein Datum JJJJ-MM-TT sein")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise ReportError(f"{name} ist kein gültiges Datum") from None


def preset(name: str, now: float | None = None) -> tuple[datetime.date, datetime.date]:
    """Vorgaben: „week“ = die letzten 7 ganzen Tage, „month“ = die letzten 30 ganzen Tage, „last_month“ = der
    Vormonat (jeweils bis gestern)."""
    today = _today(time.time() if now is None else float(now))
    yesterday = today - datetime.timedelta(days=1)
    if name == "month":
        return today - datetime.timedelta(days=30), yesterday
    if name == "last_month":
        last = today.replace(day=1) - datetime.timedelta(days=1)
        return last.replace(day=1), last
    return today - datetime.timedelta(days=7), yesterday


def period(von: Any, bis: Any, now: float | None = None, max_days: int = MAX_DAYS) -> dict[str, Any]:
    """Zeitraum aus von/bis (Ortszeit des Servers, beide einschließlich). Ohne Angabe: die letzten 7 ganzen Tage.
    → {"from", "to", "start", "end", "days"}; end ist höchstens jetzt. ReportError bei Unsinn."""
    now = time.time() if now is None else float(now)
    if (von in (None, "")) != (bis in (None, "")):
        raise ReportError("von und bis gehören zusammen")
    if von in (None, ""):
        first, last = preset("week", now)
    else:
        first, last = parse_day(von, "von"), parse_day(bis, "bis")
    if last < first:
        raise ReportError("bis liegt vor von")
    today = _today(now)
    if first > today:
        raise ReportError("der Zeitraum liegt in der Zukunft")
    last = min(last, today)
    days = (last - first).days + 1
    if days > max_days:
        raise ReportError(f"höchstens {max_days} Tage")
    start = _local_midnight(first)
    end = min(_local_midnight(last + datetime.timedelta(days=1)), now)
    return {"from": first.isoformat(), "to": last.isoformat(), "start": start, "end": end, "days": days}


def day_list(first: str, last: str) -> list[tuple[str, float, float]]:
    """[(JJJJ-MM-TT, Beginn, Ende)] je Tag in Ortszeit (sommerzeitrichtig: 23 oder 25 Stunden möglich)."""
    a, b = datetime.date.fromisoformat(first), datetime.date.fromisoformat(last)
    out = []
    while a <= b:
        nxt = a + datetime.timedelta(days=1)
        out.append((a.isoformat(), _local_midnight(a), _local_midnight(nxt)))
        a = nxt
    return out


# ---------------------------------------------------------------------------
# Kennzahlen aus 5-Minuten-Punkten
# ---------------------------------------------------------------------------

def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def point_counts(point: dict) -> dict[str, int]:
    """Zähler je Zustand eines 5-Minuten-Punkts (Feld „z“, sonst aus dem gemittelten Punkt)."""
    z = point.get("z")
    if isinstance(z, dict):
        return {k: int(v) for k, v in z.items() if k in timeline.CODES and _num(v) and v > 0}
    return timeline.state_counts([point])


def point_stats(point: dict, total: int) -> tuple[dict[str, Any], bool]:
    """Feld „r“ (history.report_counts) eines 5-Minuten-Punkts – bei älteren Punkten aus dem Mittelwert geschätzt.
    → (Kennzahlen, geschätzt)."""
    r = point.get("r")
    if isinstance(r, dict) and _num(r.get("n")):
        return r, False
    weight = max(1, total)
    out: dict[str, Any] = {"n": 0}
    offset = point.get("offset")
    if _num(offset):
        out.update(n=weight, x=abs(float(offset)))
        out[f"b{history.offset_class(offset)}"] = weight
    gps = point.get("gps")
    if isinstance(gps, dict):
        out["g"] = weight
        if _num(gps.get("mode")) and gps["mode"] >= 2:
            out["f"] = weight
    if _num(point.get("clients")):
        out["c"] = int(round(point["clients"]))
    return out, True


class Tally:
    """Summen über eine Menge von 5-Minuten-Punkten (Zeitraum, ein Tag, eine Stunde)."""

    def __init__(self) -> None:
        self.buckets = 0
        self.total = 0
        self.synced = 0
        self.holdover_s = 0.0
        self.n = 0
        self.max: float | None = None
        self.bins = [0] * (len(history.REPORT_EDGES) + 1)
        self.gps = 0
        self.fix = 0
        self.clients_max: int | None = None
        self.clients_sum = 0.0
        self.clients_buckets = 0
        self.estimated = 0

    def add(self, point: dict) -> None:
        counts = point_counts(point)
        total = sum(counts.values())
        if total <= 0:
            return
        self.buckets += 1
        self.total += total
        self.synced += counts.get("g", 0) + counts.get("w", 0)
        self.holdover_s += BUCKET * counts.get("h", 0) / total
        stats, guessed = point_stats(point, total)
        if guessed:
            self.estimated += 1
        self.n += int(stats.get("n") or 0)
        if _num(stats.get("x")):
            self.max = float(stats["x"]) if self.max is None else max(self.max, float(stats["x"]))
        for i in range(len(self.bins)):
            value = stats.get(f"b{i}")
            if _num(value):
                self.bins[i] += int(value)
        self.gps += int(stats.get("g") or 0)
        self.fix += int(stats.get("f") or 0)
        if _num(stats.get("c")):
            self.clients_max = int(stats["c"]) if self.clients_max is None else max(self.clients_max, int(stats["c"]))
        if _num(point.get("clients")):
            self.clients_sum += float(point["clients"])
            self.clients_buckets += 1

    def pct(self, part: float) -> float | None:
        return 100.0 * part / self.total if self.total else None

    def within(self, limit: float) -> float | None:
        edge = history.REPORT_EDGES.index(limit)
        return self.pct(sum(self.bins[:edge + 1]))

    def p99(self) -> float | None:
        if not self.n:
            return None
        target = math.ceil(0.99 * self.n)
        seen = 0
        for i, count in enumerate(self.bins):
            seen += count
            if seen >= target:
                upper = history.REPORT_EDGES[i] if i < len(history.REPORT_EDGES) else self.max
                return min(upper, self.max) if self.max is not None and upper is not None else upper
        return self.max

    def summary(self) -> dict[str, Any]:
        return {
            "samples": self.total, "covered_s": self.buckets * BUCKET,
            "synced_pct": self.pct(self.synced),
            "within_1ms_pct": self.within(WITHIN[0]), "within_10ms_pct": self.within(WITHIN[1]),
            "max_offset_s": self.max, "p99_offset_s": self.p99(),
            "holdover_s": self.holdover_s if self.total else None,
            "gps_pct": 100.0 * self.fix / self.gps if self.gps else None,
        }


def category(name: str, values: dict, kind_of: Callable[[str], str] | None) -> str:
    """Kategorie einer Quelle aus Name und chrony-Modus („#“ Referenzuhr)."""
    if isinstance(values, dict) and values.get("k") == "#":
        try:
            kind = kind_of(name) if kind_of else None
        except Exception:
            kind = None
        return _KIND_TO_CATEGORY.get(str(kind or ""), "REFCLOCK")
    return "NTP"


def _measured(values: Any) -> bool:
    if not isinstance(values, dict):
        return False
    if _num(values.get("m")):
        return values["m"] > 0
    return history.point_measured(values)


def selected(sources: Any) -> str | None:
    """Gewählte Quelle eines 5-Minuten-Punkts: die mit den meisten „*“-Punkten (a), sonst die mit Zustand „*“."""
    if not isinstance(sources, dict):
        return None
    best, count = None, 0
    for name, values in sources.items():
        if isinstance(values, dict) and _num(values.get("a")) and values["a"] > count:
            best, count = name, values["a"]
    if best is not None:
        return best
    for name, values in sources.items():
        if isinstance(values, dict) and values.get("s") == "*":
            return name
    return None


def source_names() -> tuple[Callable[[str], str | None], set[str]]:
    """Name je Adresse und Namen der Pools, wie sie auch die Quellen-Bewertung nimmt (sourcereport.build)."""
    literal = sourcereport._literal_hosts()
    return (lambda address: address if address in literal else sourcereport._cached_name(address)), sourcereport._pool_hosts()


def source_table(points: list[tuple[int, dict]], kind_of, names: Callable[[str], str | None] | None = None,
                 pools: set[str] | None = None) -> list[dict]:
    """Je Quelle: Verfügbarkeit (Fenster mit Messung vom ersten bis zum letzten Auftreten in der Quellenliste),
    Ausfälle (zusammenhängende Fenster ohne Messung, auch ein noch offener am Ende), längster Ausfall und Ausfallzeit.
    Eine entfernte Quelle zählt nach ihrem letzten Auftreten nicht mehr. Fehlen am Ende alle Quellen (chronyd aus),
    ist das für die zuletzt gelisteten ein Ausfall. Bezeichnung nur nach Kategorie.

    Gezählt wird je Server, nicht je Adresse (sourcereport._merge_addresses). Ohne Namen (alter Verlauf) zählen Fenster, in
    denen der Server womöglich unter anderer Adresse lief, weder als Messung noch als Ausfall (sourcereport._replaced)."""
    rows = [(b, p.get("sources") if isinstance(p.get("sources"), dict) else {}) for b, p in points]
    known = {}
    for address in set().union(*(sourcereport._net_names(entries) for _b, entries in rows)) if names else ():
        name = sourcereport._norm_name(names(address))
        if name:
            known[address] = name
    rows, _members = sourcereport._merge_addresses(rows, known, {sourcereport._norm_name(p) for p in pools or ()})
    listed = [entries for _b, entries in rows]
    replaced = _replaced_windows(rows, known)
    ends: dict[str, int] = {}     # je Quelle: Zahl der Fenster bis einschließlich des letzten, das für sie zählt
    newest = max((i for i, sources in enumerate(listed) if sources), default=-1)
    for index, sources in enumerate(listed):
        for name in sources:
            ends[name] = len(points) if index == newest else index + 1
    stats: dict[str, dict[str, Any]] = {}
    for index, sources in enumerate(listed):
        for name, values in sources.items():
            entry = stats.get(name)
            if entry is None:
                entry = stats[name] = {"first": index, "up": 0, "kind": category(name, values, kind_of),
                                       "outages": 0, "longest": 0, "down": 0, "run": 0, "elsewhere": 0}
            if isinstance(values, dict) and values.get("k") == "#":
                entry["kind"] = category(name, values, kind_of)
        for name, entry in stats.items():
            if index >= ends[name]:
                continue
            if index in replaced.get(name, ()):
                entry["elsewhere"] += 1
                continue
            if _measured(sources.get(name)):
                entry["up"] += 1
                if entry["run"]:
                    entry["outages"] += 1
                    entry["longest"] = max(entry["longest"], entry["run"])
                    entry["run"] = 0
            elif entry["up"]:   # vor der ersten Messung zählt nichts als Ausfall (Quelle gerade erst eingetragen)
                entry["run"] += 1
                entry["down"] += 1
    out = []
    for name, entry in stats.items():
        if entry["run"]:
            entry["outages"] += 1
            entry["longest"] = max(entry["longest"], entry["run"])
        span = ends[name] - entry["first"] - entry["elsewhere"]
        out.append({"name": name, "kind": entry["kind"],
                    "available_pct": 100.0 * entry["up"] / span if span else None,
                    "outages": entry["outages"], "longest_s": entry["longest"] * BUCKET,
                    "down_s": entry["down"] * BUCKET})
    # Bezeichnung: öffentlicher Zeitdienst mit Namen, sonst Kategorie mit Nummer (NTP 1, NTP 2 …).
    out.sort(key=lambda e: (e["kind"] != "GPS", e["kind"], str(e["name"])))
    per_kind: dict[str, int] = {}
    for entry in out:
        per_kind[entry["kind"]] = per_kind.get(entry["kind"], 0) + 1
    numbered: dict[str, int] = {}
    for entry in out:
        name = str(entry.pop("name"))
        if entry["kind"] == "NTP" and egress.is_public_host(name):
            entry["label"] = name
            continue
        numbered[entry["kind"]] = numbered.get(entry["kind"], 0) + 1
        entry["label"] = (f"{entry['kind']} {numbered[entry['kind']]}" if per_kind[entry["kind"]] > 1
                          else entry["kind"])
    out.sort(key=lambda e: (e["available_pct"] if e["available_pct"] is not None else 101.0, e["label"]))
    return out[:SOURCES_SHOWN]


def _replaced_windows(rows: list[tuple[int, dict]], known: dict[str, str]) -> dict[str, set[int]]:
    """Je Netzquelle die Fenster ohne sie, in denen eine andere, sonst nicht gelistete an ihrer Stelle da war."""
    last: dict[str, int] = {}
    out: dict[str, set[int]] = {}
    for index, (_b, entries) in enumerate(rows):
        for name in sourcereport._net_names(entries):
            if name in last and index - last[name] > 1:
                out.setdefault(name, set()).update(sourcereport._replaced(rows, name, last[name], index, known))
            last[name] = index
    return out


def _band(points_by_b: dict[int, dict], start: float, end: float) -> str:
    first = int(start) // BUCKET
    last = (int(math.ceil(end)) - 1) // BUCKET
    return "".join(timeline.bucket_state(point_counts(points_by_b[b]) if b in points_by_b else None)
                   for b in range(first, last + 1))


def build(hist, von: Any = None, bis: Any = None, now: float | None = None, kind_of=None,
          scrub: Callable[[list[str]], list[str]] | None = None) -> dict[str, Any]:
    """Bericht für den Zeitraum von/bis (siehe Modul-Doku). scrub: Ereignistitel → gefilterte Titel (Datenschutz-
    filter, Zweck „report“); ohne scrub bleiben nur Art, Stufe und Zeit der Ereignisse."""
    now = time.time() if now is None else float(now)
    span = period(von, bis, now)
    start, end = span["start"], span["end"]
    points = [(b, p) for b, p in hist.rollup_points(start, end - 1) if start <= b * BUCKET < end]
    by_b = dict(points)
    total = Tally()
    for _b, point in points:
        total.add(point)
    summary = total.summary()
    days = []
    band = []
    for day, day_start, day_end in day_list(span["from"], span["to"]):
        tally = Tally()
        for b in range(int(day_start) // BUCKET, int(math.ceil(min(day_end, end))) // BUCKET + 1):
            if b in by_b and day_start <= b * BUCKET < day_end:
                tally.add(by_b[b])
        length = min(day_end, end) - day_start
        entry = tally.summary()
        entry.update(day=day, coverage_pct=100.0 * entry["covered_s"] / length if length > 0 else None)
        days.append(entry)
        band.append({"day": day, "start": day_start, "states": _band(by_b, day_start, min(day_end, end))})
    hourly: dict[int, float | None] = {}
    for b, point in points:
        stats, _ = point_stats(point, sum(point_counts(point).values()))
        hour = (b * BUCKET) // 3600 * 3600
        value = float(stats["x"]) if _num(stats.get("x")) else None
        if value is not None:
            hourly[hour] = value if hourly.get(hour) is None else max(hourly[hour], value)
        else:
            hourly.setdefault(hour, None)
    # Holdover-Abschnitte aus dem Band (Fenster im Zustand „h“), die längsten zuerst gewählt, zeitlich sortiert.
    runs = [r for r in timeline.runs(_band(by_b, start, end), int(start) // BUCKET * BUCKET) if r["state"] == "holdover"]
    longest = sorted(runs, key=lambda r: r["to"] - r["from"], reverse=True)[:HOLDOVER_SHOWN]
    marks, truncated = timeline.marker_page(start, end, limit=EVENTS_COUNTED)
    restarts = sum(1 for m in marks if m["group"] == "restart")
    shown = marks[-EVENTS_SHOWN:]
    titles = [m["title"] for m in shown]
    if scrub is not None:
        try:
            titles = scrub(titles)
        except Exception:
            titles = [None] * len(shown)
    else:
        titles = [None] * len(shown)
    events = [{"t": m["t"], "group": m["group"], "level": m["level"], "title": title}
              for m, title in zip(shown, titles)]
    covered_span = max(0.0, end - start)
    return {
        "schema_version": SCHEMA_VERSION, "generated": now, **span,
        "bucket": BUCKET, "coverage_pct": 100.0 * summary["covered_s"] / covered_span if covered_span else None,
        **summary,
        "estimated": total.estimated > 0,
        "holdover_periods": sorted(({"from": r["from"], "to": r["to"]} for r in longest), key=lambda r: r["from"]),
        "holdover_count": len(runs),
        "restarts": restarts,
        "gps_used": total.gps > 0,
        "clients": {"max": total.clients_max,
                    "mean": total.clients_sum / total.clients_buckets if total.clients_buckets else None},
        "sources": source_table(points, kind_of, *source_names()),
        "days_detail": days, "band": band,
        "hourly": [[t, hourly[t]] for t in sorted(hourly)],
        "events": events, "events_total": len(marks), "events_truncated": truncated or len(marks) > len(shown),
        "thresholds": {"warn": timeline.WARN_OFFSET, "crit": timeline.CRIT_OFFSET, "within": list(WITHIN)},
    }


_CACHE: dict[Any, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
_GATE = threading.BoundedSemaphore(1)     # höchstens eine Rechnung gleichzeitig


def cached(hist, von: Any = None, bis: Any = None, now: float | None = None, kind_of=None, scrub=None) -> dict:
    """build() mit Zwischenspeicher (CACHE_TTL, je Zeitraum) – höchstens eine Rechnung gleichzeitig."""
    span = period(von, bis, now)
    key = (id(hist), span["from"], span["to"])
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and 0 <= time.monotonic() - hit[0] < CACHE_TTL:
            return {**hit[1], "cached": True}
    with _GATE:
        value = build(hist, span["from"], span["to"], now, kind_of, scrub)
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic(), value)
        while len(_CACHE) > CACHE_SIZE:
            _CACHE.pop(min(_CACHE, key=lambda k: _CACHE[k][0]))
    return {**value, "cached": False}


def reset() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


# ---------------------------------------------------------------------------
# CSV-Export des Verlaufs
# ---------------------------------------------------------------------------

def parse_step(value: Any) -> int:
    if value in (None, ""):
        return CSV_DEFAULT_STEP
    try:
        step = int(str(value).strip())
    except ValueError:
        raise ReportError("step muss eine dieser Stufen sein: " + ", ".join(map(str, CSV_STEPS))) from None
    if step not in CSV_STEPS:
        raise ReportError("step muss eine dieser Stufen sein: " + ", ".join(map(str, CSV_STEPS)))
    return step


def csv_span(query: dict, now: float | None = None) -> dict[str, Any]:
    """Zeitraum des CSV-Exports: von/bis wie beim Bericht (höchstens CSV_MAX_DAYS) oder range in Sekunden bis jetzt
    (Standard 7 Tage)."""
    now = time.time() if now is None else float(now)
    if query.get("von") or query.get("bis"):
        return period(query.get("von"), query.get("bis"), now, CSV_MAX_DAYS)
    raw = query.get("range")
    try:
        seconds = float(raw) if raw not in (None, "") else 7 * 86400.0
    except ValueError:
        raise ReportError("range muss eine Zahl (Sekunden) sein") from None
    if not math.isfinite(seconds) or seconds <= 0:
        raise ReportError("range muss größer als 0 sein")
    if seconds > CSV_MAX_DAYS * 86400:
        raise ReportError(f"höchstens {CSV_MAX_DAYS} Tage")
    return {"start": now - seconds, "end": now}


def _weighted(pairs: list[tuple[float, float]]) -> float | None:
    weight = sum(w for _v, w in pairs)
    return sum(v * w for v, w in pairs) / weight if weight else None


# Rohwerte außerhalb dieser Beträge gehen nicht in die Mittel des CSV-Exports ein (ptp4l meldet beim Einrasten auf
# eine noch nicht gestellte PHC Offsets bis 1e18 ns; ein solcher Punkt würde die ganze Zeile unbrauchbar machen).
CSV_PTP_LIMIT_NS = 1e11
CSV_FREQ_LIMIT_PPM = 1e6


def _window(t: int, step: int, midnights: dict) -> int:
    """Beginn des Fensters zu t: Fenster von step Sekunden ab Mitternacht Ortszeit des Servers (wie die Tage des
    Berichts, sommerzeitrichtig; an Umstellungstagen ist das letzte Fenster kürzer oder länger)."""
    day = datetime.date.fromtimestamp(t)
    midnight = midnights.get(day)
    if midnight is None:
        midnight = midnights[day] = int(_local_midnight(day))
    if step >= 86400:
        return midnight
    return midnight + (t - midnight) // step * step


def csv_rows(hist, start: float, end: float, step: int, kind_of=None) -> list[dict]:
    """Zeilen für egress.report_csv: je Fenster von step Sekunden (ab Mitternacht Ortszeit) Offset, Frequenz und
    Fehlerschranke (gewichtetes Mittel der 5-Minuten-Punkte), die häufigste Kategorie der gewählten Quelle (HOLDOVER,
    wenn keine), Anteil der GPS-Punkte mit Fix in Prozent und PTP-Offset in ns. ReportError, wenn es mehr als
    CSV_MAX_ROWS Zeilen würden."""
    if (end - start) / step > CSV_MAX_ROWS + 1:
        raise ReportError(f"zu viele Zeilen (höchstens {CSV_MAX_ROWS}). Wähle eine gröbere Stufe (step)")
    groups: dict[int, list[dict]] = {}
    midnights: dict = {}
    for b, point in hist.rollup_points(start, end):
        t = b * BUCKET
        if start - BUCKET < t <= end:
            groups.setdefault(_window(t, step, midnights), []).append(point)
    rows = []
    for t in sorted(groups):
        offsets, freqs, bounds, ptps = [], [], [], []
        kinds: dict[str, int] = {}
        gps_n = fix_n = 0
        for point in groups[t]:
            weight = max(1, sum(point_counts(point).values()))
            if _num(point.get("offset")):
                offsets.append((float(point["offset"]), weight))
            if _num(point.get("freq")) and abs(point["freq"]) < CSV_FREQ_LIMIT_PPM:
                freqs.append((float(point["freq"]), weight))
            if _num(point.get("root_delay")) and _num(point.get("root_dispersion")):
                bounds.append((point["root_delay"] / 2 + point["root_dispersion"], weight))
            ptp = point.get("ptp") if isinstance(point.get("ptp"), dict) else {}
            if _num(ptp.get("offset_ns")) and abs(ptp["offset_ns"]) < CSV_PTP_LIMIT_NS:
                ptps.append((float(ptp["offset_ns"]), weight))
            name = selected(point.get("sources"))
            sources = point.get("sources") if isinstance(point.get("sources"), dict) else {}
            kind = category(name, sources.get(name) or {}, kind_of) if name else "HOLDOVER"
            kinds[kind] = kinds.get(kind, 0) + weight
            stats, _ = point_stats(point, weight)
            gps_n += int(stats.get("g") or 0)
            fix_n += int(stats.get("f") or 0)
        rows.append({
            "t": t, "offset_s": _weighted(offsets), "freq_ppm": _weighted(freqs), "error_bound_s": _weighted(bounds),
            "source_kind": max(sorted(kinds), key=lambda k: kinds[k]) if kinds else "",
            "gps_fix_pct": 100.0 * fix_n / gps_n if gps_n else None,
            "ptp_offset_ns": _weighted(ptps),
        })
    return rows[-CSV_MAX_ROWS:]


def csv_filename(start: float, end: float, step: int) -> str:
    a = time.strftime("%Y%m%d", time.localtime(start))
    b = time.strftime("%Y%m%d", time.localtime(max(start, end - 1)))
    return f"ntp-gui-verlauf-{a}-{b}-{step}s.csv"
