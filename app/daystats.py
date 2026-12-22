"""Tageswerte für den Jahreskalender: ein Datensatz je Tag, höchstens MAX_DAYS Tage.

Der Verlauf (history.py) reicht nur HISTORY_DAYS zurück. Damit der Kalender ein Jahr zeigen kann, bleibt von jedem
abgeschlossenen Tag (Ortszeit des Servers) eine Zeile in der Tabelle history_days: Anteil synchron und Freilauf,
Abdeckung und größter |Offset|. Nur Datum und Zahlen – keine Quellen, keine Adressen, keine Geräte.

* **Berechnung** (update): aus den 5-Minuten-Punkten über report.Tally, also nach denselben Regeln wie der Bericht.
  Jeder Tag wird einmal gerechnet und danach nicht mehr geändert. Beim ersten Start füllt update() alle Tage nach,
  die der Verlauf noch kennt. Ein Tag ohne Messpunkte bekommt keine Zeile; im Kalender ist er „keine Daten“.
* **Takt** (tick): aus der Messschleife, höchstens alle CHECK_SECONDS und im Hintergrund. Wirft nie.
* **Falsche Uhr:** Nichts rechnen und nichts löschen, solange events.clock_plausible() nein sagt. Zeilen ab heute
  stammen aus einer Zeit, in der die Uhr vorging. Sie zählen nie mit und verschwinden, sobald chrony die Uhr
  bestätigt; der Tag wird dann neu gerechnet. Gelöscht wird sonst nur nach Anzahl, nie nach Alter – eine
  vorgestellte Uhr kann den Kalender so nicht leeren.

Ohne SQLite gibt es keine Tageswerte, die Antwort ist dann leer.
"""

from __future__ import annotations

import datetime
import math
import threading
import time
from typing import Any

import events
import report
import store
import timeline

MAX_DAYS = 400                # Zeilen in history_days
CHECK_SECONDS = 600.0         # s (monoton) – so oft sieht tick() höchstens nach
SETTLE = timeline.REPORT_SETTLE  # s nach Mitternacht – erst dann gilt gestern als abgeschlossen
BUCKET = report.BUCKET

COLUMNS = ("day", "synced_pct", "holdover_pct", "coverage_pct", "max_offset_s")

_SCHEMA = [
    "CREATE TABLE IF NOT EXISTS history_days (day TEXT PRIMARY KEY, synced_pct REAL, holdover_pct REAL, "
    "coverage_pct REAL, max_offset_s REAL)",
]

_LOCK = threading.Lock()
# done: (Datenbank, letzter abgeschlossener Tag) – bis dahin ist alles gerechnet, auch Tage ohne Messpunkte.
_STATE: dict[str, Any] = {"next": 0.0, "done": None, "gen": 0}
_IDLE = threading.Event()
_IDLE.set()


def _ensure(db_path: str | None = None) -> None:
    store.migrate("daystats", _SCHEMA, db_path)


def _today(now: float) -> datetime.date:
    lt = time.localtime(now)
    return datetime.date(lt.tm_year, lt.tm_mon, lt.tm_mday)


def _covered_buckets(buckets: list[tuple[int, int]], end_b: int) -> int:
    """Zahl der abgedeckten 5-Minuten-Fenster aus [(Fenster, Messpunkte darin)]. Bei einem Messintervall über
    5 Minuten hat nur jedes zweite Fenster einen Punkt. Ein einzelner Punkt zählt darum wie im Tagesbericht bis zum
    nächsten, höchstens timeline.MAX_STEP – sonst wäre jeder Tag „keine Daten“."""
    step = int(timeline.MAX_STEP) // BUCKET
    following = [b for b, _count in buckets[1:]] + [end_b]
    return sum(min(nxt - b, step) if count == 1 else 1 for (b, count), nxt in zip(buckets, following))


def compute(hist, day: str, start: float, end: float) -> tuple | None:
    """Zeile (COLUMNS) für den Tag [start, end) aus dem Verlauf – None ohne Messpunkte."""
    tally = report.Tally()
    buckets = []
    for b, point in hist.rollup_points(start, end - 1):
        if start <= b * BUCKET < end:
            before = tally.total
            tally.add(point)
            if tally.total > before:
                buckets.append((b, tally.total - before))
    if not buckets:
        return None
    covered = _covered_buckets(buckets, math.ceil(end / BUCKET)) * BUCKET
    return (day, tally.pct(tally.synced), min(100.0, 100.0 * tally.holdover_s / (tally.buckets * BUCKET)),
            min(100.0, 100.0 * covered / (end - start)), tally.max)


def _prune(conn) -> None:
    conn.execute("DELETE FROM history_days WHERE day IN "
                 "(SELECT day FROM history_days ORDER BY day DESC LIMIT -1 OFFSET ?)", (MAX_DAYS,))


def _tidy(db_path: str | None, today: datetime.date) -> None:
    """Zeilen ab heute (nur bei bestätigter Uhr) und überzählige löschen. Schreibt nur, wenn es etwas gibt."""
    count, ahead = store.query("SELECT count(*), coalesce(sum(day >= ?), 0) FROM history_days",
                               (today.isoformat(),), db_path)[0]
    drop = bool(ahead) and events.clock_state() is True
    if not drop and count <= MAX_DAYS:
        return
    with store.transaction(db_path) as conn:
        if drop:
            conn.execute("DELETE FROM history_days WHERE day >= ?", (today.isoformat(),))
        _prune(conn)
    if drop:
        with _LOCK:
            _STATE["done"] = None


def update(hist, now: float | None = None) -> int:
    """Fehlende abgeschlossene Tage rechnen und speichern. Gibt die Zahl neuer Zeilen zurück. Wirft bei
    Datenbankfehlern (tick() fängt sie)."""
    if hist.backend != "sqlite" or not events.clock_plausible():
        return 0
    now = time.time() if now is None else float(now)
    db_path = hist.db_path
    with _LOCK:
        gen = _STATE["gen"]
    _ensure(db_path)
    today = _today(now)
    _tidy(db_path, today)
    last = _today(now - SETTLE) - datetime.timedelta(days=1)
    key = (db_path, last)
    with _LOCK:
        if _STATE["done"] == key:
            return 0
    oldest = store.query("SELECT min(b) FROM samples_5m", (), db_path)[0][0]
    if oldest is None:
        return 0
    first = max(today - datetime.timedelta(days=MAX_DAYS), _today(oldest * BUCKET))
    known = {day for (day,) in store.query("SELECT day FROM history_days", (), db_path)}
    rows = []
    for day, start, end in report.day_list(first.isoformat(), last.isoformat()):
        if day in known:
            continue
        row = compute(hist, day, start, end)
        if row is not None:
            rows.append(row)
        time.sleep(0)  # wartende Threads kommen zwischen zwei Tagen dran
    if rows:
        if not events.clock_plausible():
            return 0
        with store.transaction(db_path) as conn:
            with _LOCK:
                if _STATE["gen"] != gen:  # inzwischen wurde eine Sicherung eingespielt
                    return 0
            conn.executemany(f"INSERT OR IGNORE INTO history_days({', '.join(COLUMNS)}) VALUES(?, ?, ?, ?, ?)", rows)
            _prune(conn)
    with _LOCK:
        if _STATE["gen"] == gen:
            _STATE["done"] = key
    return len(rows)


def tick(hist) -> None:
    """Aus der Messschleife (server.collector): höchstens alle CHECK_SECONDS im Hintergrund nachsehen, ob ein Tag
    fehlt. Wartet nicht, wirft nie."""
    try:
        with _LOCK:
            now_mono = time.monotonic()
            if not _IDLE.is_set() or now_mono < _STATE["next"]:
                return
            _STATE["next"] = now_mono + CHECK_SECONDS
            _IDLE.clear()
    except Exception:
        return

    def run() -> None:
        try:
            update(hist)
        except Exception as exc:  # die Tageswerte dürfen nichts aufhalten
            print(f"[web] Tageswerte nicht berechnet: {exc}", flush=True)
        finally:
            _IDLE.set()

    try:
        threading.Thread(target=run, name="tageswerte", daemon=True).start()
    except Exception:
        _IDLE.set()


def reset() -> None:
    """Der Verlauf wurde ausgetauscht (Wiederherstellung): beim nächsten Takt neu nachsehen; eine laufende Rechnung
    trägt nichts mehr ein. Wartet nicht, wirft nie."""
    with _LOCK:
        _STATE.update(next=0.0, done=None, gen=_STATE["gen"] + 1)


def wait_idle(timeout: float) -> bool:
    """Für Tests: warten, bis keine Rechnung mehr läuft."""
    return _IDLE.wait(timeout)


def payload(hist, now: float | None = None) -> dict[str, Any]:
    """/api/history/days: {"days": [{day, synced_pct, holdover_pct, coverage_pct, max_offset_s}], "first_day",
    "today", "report_from"}, älteste zuerst, nur abgeschlossene Tage. Tage ohne Messpunkte fehlen. report_from: ältester
    Tag, für den der Verlauf noch einen Bericht hergibt, sonst None. Ohne SQLite oder bei einem Datenbankfehler leer.
    Rechnet nie."""
    today = _today(time.time() if now is None else float(now)).isoformat()
    rows: list[tuple] = []
    report_from = None
    if hist.backend == "sqlite":
        try:
            _ensure(hist.db_path)
            rows = store.query(f"SELECT {', '.join(COLUMNS)} FROM history_days WHERE day < ? ORDER BY day DESC LIMIT ?",
                               (today, MAX_DAYS), hist.db_path)[::-1]
            oldest = store.query("SELECT min(b) FROM samples_5m", (), hist.db_path)[0][0]
            if oldest is not None:
                report_from = _today(oldest * BUCKET).isoformat()
        except Exception as exc:
            print(f"[web] Tageswerte nicht lesbar: {exc}", flush=True)
    return {"days": [dict(zip(COLUMNS, row)) for row in rows],
            "first_day": rows[0][0] if rows else None, "today": today, "report_from": report_from}


# ---------------------------------------------------------------------------
# Sicherung
# ---------------------------------------------------------------------------

def _within(value: Any, limit: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= limit


def clean_row(row: tuple) -> tuple | None:
    """Zeile (COLUMNS) aus einer Sicherung prüfen: echtes Datum JJJJ-MM-TT und Zahlen im erlaubten Bereich, sonst
    None. Die Datei kann verändert sein – hier kommt kein Text außer dem Datum durch."""
    if len(row) != len(COLUMNS):
        return None
    day, synced, holdover, coverage, offset = row
    if not isinstance(day, str):
        return None
    try:
        if datetime.date.fromisoformat(day).isoformat() != day:
            return None
    except ValueError:
        return None
    if not _within(coverage, 100.0) or any(v is not None and not _within(v, 100.0) for v in (synced, holdover)):
        return None
    if offset is not None and not _within(offset, 1e13):
        return None
    return day, synced, holdover, coverage, offset
