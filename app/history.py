"""Verlauf der Messwerte für die Diagramme – in SQLite, mit Rückfall auf .json.gz.

Ein Messpunkt enthält die Systemuhr (tracking), den Offset jeder Quelle, den
Zähler der beantworteten Anfragen sowie GPS- und PTP-Werte. Ab 1.4 dazu „temp“:
die Temperatur des gewählten Sensors in °C (thermal.py), falls es einen gibt. Weil
ein Messpunkt als JSON gespeichert wird, braucht das neue Feld keine Migration –
ältere Punkte haben es einfach nicht, die Verdichtung (Mittelwert je Fenster)
behandelt es wie die übrigen Zahlen. Ab 1.6 ebenso „pi_state“ (pistate.py: 0 alles gut,
1 gedrosselt, 2 Unterspannung; nur auf einem Raspberry Pi) – abwärtskompatibel, ältere
Punkte und Geräte ohne die Quelle haben das Feld nicht.

Speicher (ab 1.3): Tabelle samples(t INTEGER PRIMARY KEY, json TEXT) in
DATA_DIR/ntp-gui.db (store.py). Neue Messpunkte sammeln sich im Speicher und
werden alle FLUSH_SECONDS (5 min), beim Beenden und bei save(force=True) in
einer Transaktion geschrieben – so bleibt die Schreiblast auf der SD-Karte
eines Raspberry Pi klein; ein Absturz kostet höchstens die letzten Minuten.
Abfragen sehen trotzdem sofort alle Punkte (Datenbank + Puffer).

Aufbewahrung:
  * HISTORY_DAYS (Standard 30): Messpunkte, die mehr als so viele Tage älter
    sind als der neueste, werden gelöscht. Bezug ist der neueste Messpunkt,
    nicht die Uhr – ein Pi ohne Echtzeituhr, der mit falschem Datum startet,
    löscht so nicht versehentlich den ganzen Verlauf. Umgekehrt zählt als
    „neuester“ höchstens jetzt + FUTURE_SLACK: Ein einzelner Messpunkt mit
    Zeitstempel in der Zukunft (falsches Datum von Hand, Quelle stellt die Uhr
    vor, importierte Datei) löscht sonst bei jedem Schreiben den ganzen
    Verlauf. Solche Punkte werden gar nicht erst gespeichert (auch nicht bei der
    Übernahme der .json.gz); bereits vorhandene zählen nicht als „neuester“
    und werden gelöscht, sobald chrony die Systemzeit als plausibel meldet.
    Nach Alter wird nur bei plausibler Systemzeit gelöscht (events.clock_plausible):
    Ging die Uhr beim Schreiben weit vor, wären sonst alle bisherigen Punkte
    „zu alt“. Abfragen enden spätestens jetzt.
  * HISTORY_SIZE (wie in 1.2: Anzahl Messpunkte) bleibt eine OBERGRENZE, wenn
    die Variable gesetzt ist. Ist sie nicht gesetzt, übergibt server.py den
    alten Standard 8640 – der wird hier als „keine Obergrenze, nur Tage“
    gedeutet, sonst bliebe es bei 24 Stunden. Wer HISTORY_SIZE ausdrücklich
    setzt, behält genau das Verhalten von 1.2.

Diagramme über 30 Tage (≈ 260 000 Punkte bei 10 s) werden in SQL nach
Zeitfenstern verdichtet (json_extract/json_each + GROUP BY), statt alle
Punkte in Python zu laden.

Erster Start mit 1.3: eine vorhandene history.json.gz wird vollständig
übernommen und danach in history.json.gz.migrated umbenannt.

Rückfall: Lässt sich SQLite nicht öffnen (Datei beschädigt, Volume nur
lesbar, sqlite3 fehlt), arbeitet der Verlauf wie in 1.2 im Speicher
(höchstens HISTORY_SIZE bzw. 8640 Punkte) und sichert als .json.gz. Das
Dashboard läuft also weiter, nur mit kürzerem Verlauf; stats() meldet den
Modus, damit die Diagnose es zeigen kann.
"""

from __future__ import annotations

import copy
import gzip
import json
import math
import os
import threading
import time
from collections import deque
from typing import Any, Callable
from urllib.parse import quote

try:
    import sqlite3
except ImportError:  # pragma: no cover – Python ohne sqlite3
    sqlite3 = None  # type: ignore[assignment]

import gpsquality
import store
import timeline

_NUMERIC_TOP = ("offset", "rms", "freq", "skew", "root_delay", "root_dispersion",
                "stratum", "served", "clients", "temp", "pi_state")
_GROUPS = ("gps", "ptp")

LEGACY_SIZE = 8640          # Standard von HISTORY_SIZE in 1.2 (24 h bei 10 s)
DEFAULT_DAYS = 30.0
FLUSH_SECONDS = 300.0
MAX_PENDING = 5000          # Puffer, falls die Datenbank zeitweise nicht schreibbar ist
FUTURE_SLACK = 86400.0      # Messpunkte mehr als 1 Tag in der Zukunft werden verworfen
NOW_SLACK = 300.0           # Abfragen enden spätestens so viele Sekunden nach „jetzt“

ROLLUP_SECONDS = 300        # Vorverdichtung: ein Punkt je 5 Minuten
RAW_LIMIT = 30_000          # mehr Rohpunkte → aus der Vorverdichtung lesen

_SCHEMA = [
    "CREATE TABLE IF NOT EXISTS samples (t INTEGER PRIMARY KEY, json TEXT NOT NULL)",
    # b = t // ROLLUP_SECONDS; t = Zeit des letzten Punkts im Fenster; json = gemittelter Punkt.
    "CREATE TABLE IF NOT EXISTS samples_5m (b INTEGER PRIMARY KEY, t INTEGER NOT NULL, "
    "json TEXT NOT NULL); CREATE INDEX IF NOT EXISTS samples_5m_t ON samples_5m(t)",
]


def retention_days(env: dict | None = None) -> float:
    env = os.environ if env is None else env
    try:
        days = float(str(env.get("HISTORY_DAYS", DEFAULT_DAYS)).strip())
    except ValueError:
        return DEFAULT_DAYS
    if not math.isfinite(days):
        return DEFAULT_DAYS
    return min(3650.0, max(1.0, days))


def effective_size(size: int | None, env: dict | None = None) -> int | None:
    """Obergrenze an Messpunkten oder None (nur Tage zählen). Siehe Modul-Doku."""
    env = os.environ if env is None else env
    if size is None:
        return None
    if int(size) == LEGACY_SIZE and "HISTORY_SIZE" not in env:
        return None
    return max(2, int(size))


def _valid(sample: Any) -> bool:
    return isinstance(sample, dict) and isinstance(sample.get("t"), (int, float)) \
        and not isinstance(sample.get("t"), bool) and math.isfinite(sample["t"])


def _latest_allowed(now: float | None = None) -> float:
    """Spätester Zeitstempel, der noch als Gegenwart gilt."""
    return (time.time() if now is None else now) + FUTURE_SLACK


def _recent() -> float:
    try:
        import events
        return float(events.CLOCK_RECENT)
    except Exception:  # noqa: BLE001
        return 300.0


def _clock_ok(due: int, older: int) -> bool:
    """Darf nach Alter gelöscht werden? events.clock_plausible (ohne chronyc-Aufruf); im Zweifel nein."""
    try:
        import events
        return events.clock_plausible(due, older)
    except Exception:  # noqa: BLE001
        return False


def _jumped(conn, cutoff: float, days: float) -> bool:
    """Liegt zwischen den zu alten Punkten und den übrigen eine Lücke von mehr als der Aufbewahrungszeit?
    Dann stammen die neuen Punkte womöglich von einer vorgestellten Uhr – auch wenn chrony synchron meldet
    (die Quelle selbst kann falsch gehen). Aufräumen nach Alter aussetzen, bis die neue Strecke selbst alt
    genug ist; die Diagramme zeigen ohnehin nur die letzten `days` Tage."""
    last_due = conn.execute("SELECT max(t) FROM samples WHERE t < ?", (cutoff,)).fetchone()[0]
    first_kept = conn.execute("SELECT min(t) FROM samples WHERE t >= ?", (cutoff,)).fetchone()[0]
    return last_due is not None and first_kept is not None and first_kept - last_due > days * 86400


def _clock_confirmed() -> bool:
    """chrony meldet die Systemzeit ausdrücklich als plausibel (nicht nur „unbekannt“)."""
    try:
        import events
        return events.clock_state() is True
    except Exception:  # noqa: BLE001
        return False


def _note_paused() -> None:
    """Einmal je Vorfall das Ereignis „Aufräumen ausgesetzt“ (außerhalb der Schreib-Transaktion)."""
    try:
        import events
        events.note_prune_paused()
    except Exception:  # noqa: BLE001
        pass


def _storable(sample: Any, now: float | None = None) -> bool:
    return _valid(sample) and sample["t"] <= _latest_allowed(now)


_QUERY_GATE = threading.BoundedSemaphore(1)  # History.query(): höchstens eine Verdichtung gleichzeitig
SNAPSHOT_CHUNK = 6 * 3600  # snapshot(): so viele Sekunden Verlauf je Griff nach dem Lock


class History:
    def __init__(self, size: int | None, path: str | None = None, days: float | None = None,
                 db_path: str | None = None) -> None:
        self.size = effective_size(size)
        self.days = float(days) if days else retention_days()
        self.keep_days: Callable[[], float] = lambda: 0.0   # Umzug: mitgebrachte Tage vorerst behalten (umzug.history_days)
        self.path = path
        self._lock = threading.RLock()
        self._last_save = time.monotonic()  # nur Abstände – nicht die Wanduhr
        self._pending: list[dict] = []
        self.error: str | None = None
        self.db_path: str | None = None
        self.backend = "memory"
        if path and sqlite3 is not None:
            candidate = db_path or os.path.join(os.path.dirname(os.path.abspath(path)), store.DB_NAME)
            try:
                store.migrate("history", _SCHEMA, candidate)
                self.db_path, self.backend = candidate, "sqlite"
            except Exception as exc:  # Rückfall wie 1.2
                self.error = f"SQLite nicht nutzbar ({exc}) – der Verlauf geht beim Neustart verloren"
                print(f"[web] {self.error}", flush=True)
        self._samples: deque[dict] = deque(maxlen=self.size or LEGACY_SIZE)

    # --- Hilfen ---------------------------------------------------------------
    @property
    def _sql(self) -> bool:
        return self.backend == "sqlite"

    def _db(self, sql: str, params: Any = ()) -> list[tuple]:
        return store.query(sql, params, self.db_path)

    def _pending_json(self) -> str:
        return _dumps([s for s in self._pending if _valid(s)])

    def _pending_rollup_json(self) -> str:
        """Puffer als 5-Minuten-Mittel, wie _flush sie in samples_5m schreiben würde: je Bucket
        die schon gespeicherten Punkte plus die aus dem Puffer (der Puffer ersetzt gleiche t).
        Aufruf unter self._lock."""
        buckets: dict[int, dict[int, dict]] = {}
        for sample in self._pending:
            if _valid(sample):
                t = int(sample["t"])
                buckets.setdefault(t // ROLLUP_SECONDS, {})[t] = sample
        merged = []
        for b, points in sorted(buckets.items()):
            stored = self._db("SELECT t, json FROM samples WHERE t >= ? AND t < ?",
                              (b * ROLLUP_SECONDS, (b + 1) * ROLLUP_SECONDS))
            for t, text in stored:
                if t not in points:
                    try:
                        points[t] = json.loads(text)
                    except ValueError:
                        continue
            merged.append(_rollup_point([points[t] for t in sorted(points)]))
        return _dumps(merged)

    # --- schreiben -----------------------------------------------------------
    def add(self, sample: dict) -> None:
        sample.setdefault("t", int(time.time()))
        if not _storable(sample):
            return  # Zeitstempel weit in der Zukunft – würde den Verlauf verdrängen
        with self._lock:
            if self._sql:
                self._pending.append(sample)
                if len(self._pending) >= MAX_PENDING:
                    if not self._flush():
                        del self._pending[:len(self._pending) - MAX_PENDING]
            else:
                self._samples.append(sample)

    def resize(self, size: int | None) -> None:
        with self._lock:
            self.size = None if size is None else max(2, int(size))
            if self._samples.maxlen != (self.size or LEGACY_SIZE):
                self._samples = deque(self._samples, maxlen=self.size or LEGACY_SIZE)

    def _flush(self) -> bool:
        """Puffer in die Datenbank schreiben und aufräumen. Aufruf unter self._lock."""
        if not self._sql:
            return False
        latest = _latest_allowed()
        rows = [(int(s["t"]), _dumps(s))
                for s in self._pending if _valid(s) and s["t"] <= latest]
        paused = False
        try:
            with store.transaction(self.db_path) as conn:
                if rows:
                    conn.executemany("INSERT OR REPLACE INTO samples(t, json) VALUES(?, ?)", rows)
                newest = conn.execute("SELECT max(t) FROM samples").fetchone()[0]
                if newest is not None:
                    newest = min(newest, latest)
                    days = max(self.days, self.keep_days())
                    cutoff = newest - days * 86400
                    due, older = conn.execute("SELECT sum(t < ?), sum(t < ?) FROM samples",
                                              (cutoff, newest - _recent())).fetchone()
                    # Nach Alter nur bei plausibler Systemzeit: Geht die Uhr weit vor, wären sonst alle
                    # bisherigen Punkte „zu alt“ und der ganze Verlauf weg (wie events.prune).
                    if due and _jumped(conn, cutoff, days):
                        paused = True
                    elif due and _clock_ok(due, older or 0):
                        conn.execute("DELETE FROM samples WHERE t < ?", (cutoff,))
                    elif due:
                        paused = True
                if _clock_confirmed():
                    # Punkte aus einer Zeit, in der die Uhr vorging, liegen jetzt in der Zukunft. Erst
                    # löschen, wenn chrony die Uhr als plausibel meldet – nicht bei unbekanntem Stand.
                    conn.execute("DELETE FROM samples WHERE t > ?", (latest,))
                    conn.execute("DELETE FROM samples_5m WHERE b > ?", (int(latest) // ROLLUP_SECONDS,))
                if self.size:
                    conn.execute("DELETE FROM samples WHERE t < (SELECT t FROM samples "
                                 "ORDER BY t DESC LIMIT 1 OFFSET ?)", (self.size - 1,))
                _update_rollup(conn, {t // ROLLUP_SECONDS for t, _ in rows})
                conn.execute("DELETE FROM samples_5m WHERE b < coalesce("
                             "(SELECT min(t) FROM samples) / ?, b)", (ROLLUP_SECONDS,))
        except Exception as exc:
            self.error = f"Verlauf nicht gespeichert: {exc}"
            return False
        if paused:
            _note_paused()
        self._pending = []
        self.error = None
        return True

    # --- lesen ---------------------------------------------------------------
    def _bounds(self) -> tuple[float | None, float | None]:
        """(älteste erlaubte Zeit, neueste Zeit) nach Tagen und Obergrenze."""
        rows = self._db("SELECT max(t) FROM samples")
        newest = rows[0][0]
        pend = [s["t"] for s in self._pending if _valid(s)]
        if pend:
            newest = max(pend) if newest is None else max(newest, max(pend))
        if newest is None:
            return None, None
        # Fenster an „jetzt“ verankern: Liegen noch Punkte aus einer Zeit in der Zukunft (Uhr ging vor),
        # endete „die letzte Stunde“ sonst dort und das Diagramm bliebe leer. Wenige Minuten Spielraum für
        # kleine Schritte der Uhr.
        newest = min(newest, time.time() + NOW_SLACK)
        lower = newest - self.days * 86400
        if self.size:
            extra = len(set(pend))
            if extra >= self.size:
                lower = max(lower, sorted(set(pend))[-self.size])
            else:
                row = self._db("SELECT t FROM samples ORDER BY t DESC LIMIT 1 OFFSET ?",
                               (self.size - extra - 1,))
                if row:
                    lower = max(lower, row[0][0])
        # Auf den tatsächlich ältesten Punkt im Fenster hochziehen: davon hängt die
        # Breite der Verdichtungsfenster ab.
        first = self._db("SELECT min(t) FROM samples WHERE t >= ?", (lower,))[0][0]
        candidates = [t for t in pend if t >= lower] + ([first] if first is not None else [])
        if candidates:
            lower = max(lower, min(candidates))
        return lower, newest

    def _raw_rows(self, lower: float, upper: float) -> list[str]:
        """JSON-Texte der Punkte im Fenster (unter self._lock aufrufen)."""
        rows = self._db(_cte("samples") + "SELECT j FROM d ORDER BY t",
                        {"lo": lower, "hi": upper, "p": self._pending_json()})
        return [text for (text,) in rows]

    @staticmethod
    def _decode(texts: list[str]) -> list[dict]:
        """JSON dekodieren – bewusst AUSSERHALB von self._lock (bei 60 000 Punkten
        dauert das auf einem Pi Sekunden, add() der Messschleife soll nicht warten)."""
        out = []
        for text in texts:
            try:
                out.append(json.loads(text))
            except (TypeError, ValueError):
                continue
        return out

    def _rows(self, lower: float, upper: float) -> list[dict]:
        return self._decode(self._raw_rows(lower, upper))

    def _snapshot_texts(self, since: float | None) -> list[str]:
        """Rohtexte ab since – in Abschnitten von SNAPSHOT_CHUNK Sekunden, jeder unter self._lock
        für sich. So wartet add() der Messschleife höchstens einen Abschnitt lang, auch wenn
        jemand Tage des Verlaufs liest (1.5.4: vorher die ganze Abfrage lang)."""
        with self._lock:
            lower, newest = self._bounds()
        if newest is None:
            return []
        if since is not None:
            lower = max(lower, since)
        texts: list[str] = []
        lo = lower
        while lo <= newest:
            # t ist ganzzahlig: [lo, hi] und danach hi + 1 – keine Lücke, nichts doppelt.
            hi = min(newest, math.floor(lo) + SNAPSHOT_CHUNK - 1)
            with self._lock:
                texts += self._raw_rows(lo, hi)
            lo = math.floor(hi) + 1
            time.sleep(0)  # wartende Threads (add()) kommen zwischen zwei Abschnitten dran
        return texts

    def snapshot(self, since: float | None = None) -> list[dict]:
        texts = None
        if self._sql:
            try:
                texts = self._snapshot_texts(since)
            except Exception as exc:
                self.error = f"Verlauf nicht lesbar: {exc}"
                with self._lock:
                    data = list(self._pending)
        else:
            with self._lock:
                data = list(self._samples)
        if texts is not None:
            return self._decode(texts)
        if data:
            latest = _latest_allowed()
            data = [s for s in data if s.get("t", 0) <= latest]
        if data:
            cutoff = data[-1].get("t", 0) - self.days * 86400
            data = [s for s in data if s.get("t", 0) >= cutoff]
        if since is not None:
            data = [s for s in data if s.get("t", 0) >= since]
        return data

    def series(self, key: str, since: float | None = None) -> list[tuple[int, float]]:
        """(t, Wert) einer Zahl auf oberster Ebene (z. B. „freq“), zeitlich sortiert – ohne die
        Messpunkte als JSON zu dekodieren (1.5.4, Allan-Abweichung: 30 Tage ≈ 260 000 Punkte).
        In SQL wie snapshot() abschnittsweise, damit add() nicht lange wartet."""
        assert key in _NUMERIC_TOP
        out: list[tuple[int, float]] = []
        if self._sql:
            try:
                with self._lock:
                    lower, newest = self._bounds()
                if newest is None:
                    return []
                if since is not None:
                    lower = max(lower, since)
                expr = _num_expr("j", "$." + key)
                lo = lower
                while lo <= newest:
                    hi = min(newest, math.floor(lo) + SNAPSHOT_CHUNK - 1)
                    with self._lock:
                        rows = self._db(_cte("samples") + f"SELECT t, {expr} FROM d ORDER BY t",
                                        {"lo": lo, "hi": hi, "p": self._pending_json()})
                    out += [(int(t), float(v)) for t, v in rows if v is not None]
                    lo = math.floor(hi) + 1
                    time.sleep(0)
                return out
            except Exception as exc:
                # Nicht still [] liefern – sonst zeigt die Seite „noch kein Verlauf“ statt des Fehlers.
                self.error = f"Verlauf nicht lesbar: {exc}"
                raise
        for sample in self.snapshot(since):
            value = sample.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                out.append((int(sample.get("t", 0)), float(value)))
        return out

    def query(self, seconds: float | None = None, points: int = 600) -> list[dict]:
        """Ausschnitt der letzten `seconds` Sekunden, auf höchstens `points` verdichtet.

        Die Verdichtung kann auf einem Pi rund eine Sekunde dauern. Sie läuft darum über eine eigene
        Leseverbindung (WAL: Leser halten den Schreiber nicht auf) auf einer Kopie des Puffers – weder
        self._lock noch die Sperre der gemeinsamen Verbindung bleiben so lange belegt, die Messschleife
        wartet nicht. Höchstens eine Verdichtung läuft gleichzeitig (_QUERY_GATE)."""
        if self._sql:
            with _QUERY_GATE:
                try:
                    texts, result = self._query_sql_unlocked(seconds, points)
                except Exception as exc:
                    self.error = f"Verlauf nicht lesbar: {exc}"
                    texts, result = None, None
            if texts is not None:
                return self._decode(texts)
            if result is not None:
                return result
        data = self.snapshot()
        if seconds and data:
            cutoff = data[-1]["t"] - seconds
            data = [s for s in data if s["t"] >= cutoff]
        return downsample(data, points)

    def _query_sql_unlocked(self, seconds: float | None, points: int) -> tuple[list[str] | None, list[dict] | None]:
        try:
            conn = sqlite3.connect(f"file:{quote(os.path.abspath(self.db_path))}?mode=ro", uri=True,
                                   timeout=10.0, check_same_thread=False)
        except sqlite3.Error:
            conn = None
        if conn is None:  # ohne eigene Leseverbindung wie bisher unter den Sperren
            with self._lock:
                return self._query_sql(seconds, points)
        try:
            view = copy.copy(self)
            with self._lock:
                view._pending = list(self._pending)  # Kopie: ein _flush() danach ändert sie nicht
            view._db = lambda sql, params=(): conn.execute(sql, params).fetchall()  # type: ignore[method-assign]
            return view._query_sql(seconds, points)
        finally:
            conn.close()

    def _query_sql(self, seconds: float | None, points: int) -> tuple[list[str] | None, list[dict] | None]:
        """(Rohtexte zum Dekodieren außerhalb der Sperre, None) oder (None, fertige Punkte)."""
        lower, newest = self._bounds()
        if newest is None:
            return None, []
        if seconds:
            lower = max(lower, newest - seconds)
        params = {"lo": lower, "hi": newest, "p": self._pending_json()}
        width = max(1, math.ceil((newest - lower + 1) / max(1, points)))
        table = "samples_5m"
        if width < ROLLUP_SECONDS:
            count = self._db(_cte("samples") + "SELECT count(*) FROM d", params)[0][0]
            if points <= 0 or count <= points:
                return self._raw_rows(lower, newest), None
            if count <= RAW_LIMIT:
                table = "samples"
        if table == "samples_5m":
            # Grob genug für die Vorverdichtung: ~8640 statt ~260 000 Zeilen für 30 Tage.
            # Fenster beginnen an der 5-Minuten-Grenze, damit jede 5-Minuten-Zeile
            # vollständig in genau ein Fenster fällt.
            width = max(ROLLUP_SECONDS, math.ceil(width / ROLLUP_SECONDS) * ROLLUP_SECONDS)
            params["lo"] = (int(lower) // ROLLUP_SECONDS) * ROLLUP_SECONDS
            params["p"] = self._pending_rollup_json()
        params["w"] = width
        return None, _aggregate(self._db, table, params)

    # --- Zeitleiste (1.6, T7) ----------------------------------------------------
    def band_counts(self, lower: float, upper: float) -> dict[int, dict]:
        """Zähler je Zustand (timeline.state_counts) je 5-Minuten-Fenster b = t // ROLLUP_SECONDS in
        [lower, upper]. Aus der Vorverdichtung (samples_5m, Feld „z“); nur die Fenster, die der Puffer der
        letzten Minuten berührt, werden aus Rohpunkten neu gezählt (höchstens ein, zwei Fenster)."""
        lo_b, hi_b = int(lower) // ROLLUP_SECONDS, int(upper) // ROLLUP_SECONDS
        out: dict[int, dict] = {}
        if not self._sql:
            groups: dict[int, list[dict]] = {}
            for sample in self.snapshot(lo_b * ROLLUP_SECONDS):
                b = int(sample["t"]) // ROLLUP_SECONDS
                if lo_b <= b <= hi_b:
                    groups.setdefault(b, []).append(sample)
            return {b: timeline.state_counts(chunk) for b, chunk in groups.items()}
        with self._lock:
            rows = self._db("SELECT b, json FROM samples_5m WHERE b >= ? AND b <= ?", (lo_b, hi_b))
            pending = [s for s in self._pending if _valid(s) and lo_b <= int(s["t"]) // ROLLUP_SECONDS <= hi_b]
            touched: dict[int, dict[int, Any]] = {}
            for b in {int(s["t"]) // ROLLUP_SECONDS for s in pending}:
                raw = self._db("SELECT t, json FROM samples WHERE t >= ? AND t < ?",
                               (b * ROLLUP_SECONDS, (b + 1) * ROLLUP_SECONDS))
                touched[b] = {int(t): text for t, text in raw}
        for b, text in rows:
            try:
                point = json.loads(text)
            except (TypeError, ValueError):
                continue
            z = point.get("z") if isinstance(point, dict) else None
            out[b] = z if isinstance(z, dict) else timeline.state_counts([point])
        for b, raw in touched.items():
            merged: dict[int, Any] = dict(raw)
            for sample in pending:
                if int(sample["t"]) // ROLLUP_SECONDS == b:
                    merged[int(sample["t"])] = sample
            chunk = []
            for value in merged.values():
                if isinstance(value, str):
                    try:
                        value = json.loads(value)
                    except ValueError:
                        continue
                chunk.append(value)
            out[b] = timeline.state_counts(chunk)
        return out

    # --- Quellen-Zeugnis (1.14) -------------------------------------------------
    def source_buckets(self, lower: float, upper: float) -> list[tuple[int, Any]]:
        """Je 5-Minuten-Fenster b = t // ROLLUP_SECONDS in [lower, upper] die Quellen des 5-Minuten-Punkts:
        [(b, {Name: {"o", "s", "k", Zähler wie SOURCE_COUNTS}})], nach b sortiert – für das Quellen-Zeugnis
        (sourcereport.py). Aus der Vorverdichtung samples_5m (30 Tage ≈ 8640 Zeilen statt ≈ 260 000 Rohpunkten);
        die Fenster, die der Puffer berührt, kommen frisch verdichtet dazu. SQLite liest je Zeile nur das Objekt
        „sources“ (json_extract) – je Quelle einzeln per json_each und json_extract war es dreimal so langsam."""
        lo_b = int(lower) // ROLLUP_SECONDS
        if not self._sql:
            groups: dict[int, list[dict]] = {}
            for sample in self.snapshot(lo_b * ROLLUP_SECONDS):
                if sample["t"] <= upper:
                    groups.setdefault(int(sample["t"]) // ROLLUP_SECONDS, []).append(sample)
            return [(b, _rollup_point(groups[b]).get("sources") or {}) for b in sorted(groups)]
        with self._lock:
            pending = self._pending_rollup_json()
        sql = (_cte("samples_5m") + f"SELECT CAST(d.t / {ROLLUP_SECONDS} AS INTEGER), json_extract(d.j, '$.sources') "
               "FROM d WHERE json_type(d.j, '$.sources') = 'object' ORDER BY d.t")
        params = {"lo": lo_b * ROLLUP_SECONDS, "hi": upper, "p": pending}
        # Eigene Leseverbindung wie query(): Die Auswertung hält die gemeinsame Verbindung nicht auf.
        try:
            conn = sqlite3.connect(f"file:{quote(os.path.abspath(self.db_path))}?mode=ro", uri=True,
                                   timeout=10.0, check_same_thread=False)
        except sqlite3.Error:
            conn = None
        try:
            rows = conn.execute(sql, params).fetchall() if conn else self._db(sql, params)
        finally:
            if conn:
                conn.close()
        # Ein json.loads für alle Zeilen statt eines je Zeile (spart auf dem Pi spürbar Zeit); scheitert es an einer
        # kaputten Zeile, einzeln.
        try:
            values = json.loads("[" + ",".join(text for _b, text in rows) + "]")
        except (TypeError, ValueError):
            values = []
            for _b, text in rows:
                try:
                    values.append(json.loads(text))
                except (TypeError, ValueError):
                    values.append(None)
        return [(int(b), value) for (b, _text), value in zip(rows, values) if isinstance(value, dict)]

    # --- Wochen-/Monatsbericht (1.15) ------------------------------------------------------------------
    def rollup_points(self, lower: float, upper: float) -> list[tuple[int, dict]]:
        """Die 5-Minuten-Punkte b = t // ROLLUP_SECONDS mit lower ≤ b·300 und t ≤ upper: [(b, Punkt)], nach b sortiert –
        für den Bericht (report.py) und den CSV-Export. Aus samples_5m, die Fenster des Puffers frisch verdichtet;
        eigene Leseverbindung wie query(). Ohne SQLite aus dem Speicher verdichtet."""
        lo_b = int(lower) // ROLLUP_SECONDS
        if not self._sql:
            groups: dict[int, list[dict]] = {}
            for sample in self.snapshot(lo_b * ROLLUP_SECONDS):
                if sample["t"] <= upper:
                    groups.setdefault(int(sample["t"]) // ROLLUP_SECONDS, []).append(sample)
            return [(b, _rollup_point(groups[b])) for b in sorted(groups)]
        with self._lock:
            pending = self._pending_rollup_json()
        sql = _cte("samples_5m") + f"SELECT CAST(d.t / {ROLLUP_SECONDS} AS INTEGER), d.j FROM d ORDER BY d.t"
        params = {"lo": lo_b * ROLLUP_SECONDS, "hi": upper, "p": pending}
        try:
            conn = sqlite3.connect(f"file:{quote(os.path.abspath(self.db_path))}?mode=ro", uri=True,
                                   timeout=10.0, check_same_thread=False)
        except sqlite3.Error:
            conn = None
        try:
            rows = conn.execute(sql, params).fetchall() if conn else self._db(sql, params)
        finally:
            if conn:
                conn.close()
        out: list[tuple[int, dict]] = []
        for b, text in rows:
            try:
                point = json.loads(text) if isinstance(text, str) else None
            except ValueError:
                point = None
            if isinstance(point, dict) and (not out or out[-1][0] != int(b)):
                out.append((int(b), point))
        return out

    def rollup_values(self, key: str, lower: float, upper: float) -> list[tuple[int, float, float | None]]:
        """[(b, t, Wert)] einer Zahl auf oberster Ebene der 5-Minuten-Punkte, nach b sortiert – wie rollup_points, aber
        ohne die Punkte zu dekodieren (eine Woche ≈ 2016 Zeilen)."""
        assert key == "served" or key in _NUMERIC_TOP
        lo = int(lower) // ROLLUP_SECONDS * ROLLUP_SECONDS
        if not self._sql:
            return [(b, point["t"], point.get(key)) for b, point in self.rollup_points(lower, upper)]
        with self._lock:
            return [(int(t) // ROLLUP_SECONDS, t, value) for t, value in self._db(
                _cte("samples_5m") + f"SELECT d.t, {_num_expr('d.j', '$.' + key)} FROM d ORDER BY d.t",
                {"lo": lo, "hi": upper, "p": self._pending_rollup_json()})]

    def nearest(self, at: float, window: float) -> dict | None:
        """Der Messpunkt, der `at` am nächsten liegt (höchstens `window` Sekunden entfernt), sonst None."""
        best = None
        if self._sql:
            with self._lock:
                rows = self._db("SELECT t, json FROM samples WHERE t >= ? AND t <= ? "
                                "ORDER BY abs(t - ?), t LIMIT 1", (at - window, at + window, at))
                pending = [s for s in self._pending if _valid(s) and abs(s["t"] - at) <= window]
            if rows:
                try:
                    best = json.loads(rows[0][1])
                except (TypeError, ValueError):
                    best = None
            for sample in pending:
                if best is None or abs(sample["t"] - at) < abs(best.get("t", 0) - at):
                    best = sample
            return best
        for sample in self.snapshot(at - window):
            if abs(sample.get("t", 0) - at) <= window and (best is None or abs(sample["t"] - at) < abs(best["t"] - at)):
                best = sample
        return best

    def report_rows(self, start: float, end: float) -> list[tuple]:
        """Messpunkte in [start, end) für den Tagesbericht, zeitlich sortiert, ohne JSON zu dekodieren:
        (t, offset, Quelle ausgewählt und kein Freilauf („hold“), clients, GPS-Feld vorhanden, GPS-Fix-Modus,
        pi_state)."""
        if self._sql:
            sql = (_cte("samples") + "SELECT t, " + _num_expr("j", "$.offset") + ", "
                   "coalesce(json_extract(j, '$.hold'), 0) = 0 AND "
                   "EXISTS (SELECT 1 FROM json_each(j, '$.sources') e WHERE json_extract(e.value, '$.s') = '*'), "
                   + _num_expr("j", "$.clients") + ", json_type(j, '$.gps') = 'object', "
                   + _num_expr("j", "$.gps.mode") + ", " + _num_expr("j", "$.pi_state") + " FROM d ORDER BY t")
            with self._lock:
                params = {"lo": start, "hi": math.ceil(end) - 1, "p": self._pending_json()}
            return [tuple(row) for row in self._db(sql, params)]
        out = []
        for s in self.snapshot(start):
            if not start <= s.get("t", 0) < end:
                continue
            gps = s.get("gps")
            num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None  # noqa: E731
            selected = timeline.selected_source(s) is not None and not s.get("hold")
            out.append((s["t"], num(s.get("offset")), selected, num(s.get("clients")),
                        isinstance(gps, dict), num(gps.get("mode")) if isinstance(gps, dict) else None,
                        num(s.get("pi_state"))))
        return out

    def stats(self) -> dict:
        """Zustand für Diagnose/Statusseite (ohne Messwerte)."""
        info = {"backend": self.backend, "days": self.days, "size": self.size,
                "pending": len(self._pending), "error": self.error, "rows": None,
                "oldest": None, "newest": None}
        with self._lock:
            try:
                if self._sql:
                    count, oldest, newest = self._db("SELECT count(*), min(t), max(t) FROM samples")[0]
                else:
                    count = len(self._samples)
                    oldest = self._samples[0]["t"] if self._samples else None
                    newest = self._samples[-1]["t"] if self._samples else None
                info.update(rows=count, oldest=oldest, newest=newest)
            except Exception as exc:
                info["error"] = str(exc)
        return info

    # --- sichern -------------------------------------------------------------
    def load(self) -> int:
        """Startet den Verlauf: übernimmt ggf. history.json.gz. Gibt die Zahl der Punkte zurück."""
        if self._sql:
            with self._lock:
                self._migrate_gzip()
                try:
                    _backfill_rollup(self.db_path)
                    self._flush()  # wendet Aufbewahrung/Obergrenze an
                    return int(self._db("SELECT count(*) FROM samples")[0][0])
                except Exception:
                    return 0
        data = _read_gzip(self.path)
        with self._lock:
            for sample in [s for s in data if _storable(s)][-self._samples.maxlen:]:
                if _valid(sample):
                    self._samples.append(sample)
            return len(self._samples)

    def _migrate_gzip(self) -> None:
        if not self.path or not os.path.exists(self.path):
            return
        latest = _latest_allowed()
        data = [s for s in _read_gzip(self.path) if _valid(s)]
        skipped = sum(1 for s in data if s["t"] > latest)
        rows = [(int(s["t"]), _dumps(s)) for s in data if s["t"] <= latest]
        if skipped:
            print(f"[web] Verlauf: {skipped} Messpunkt(e) mit Zeitstempel in der Zukunft "
                  "nicht übernommen", flush=True)
        try:
            with store.transaction(self.db_path) as conn:
                conn.executemany("INSERT OR IGNORE INTO samples(t, json) VALUES(?, ?)", rows)
            os.replace(self.path, self.path + ".migrated")
            print(f"[web] Verlauf aus {os.path.basename(self.path)} übernommen: {len(rows)} "
                  f"Messpunkte (alte Datei: {os.path.basename(self.path)}.migrated)", flush=True)
        except Exception as exc:
            self.error = f"Alter Verlauf nicht übernommen: {exc}"

    def save(self, force: bool = False, every: float = 3600.0) -> bool:
        """SQLite: Puffer schreiben (alle FLUSH_SECONDS oder force). Sonst .json.gz wie in 1.2."""
        now = time.monotonic()  # Abstand zu _last_save; ein Uhrsprung darf das Speichern nicht aussetzen
        if self._sql:
            with self._lock:
                if not force and now - self._last_save < min(every, FLUSH_SECONDS):
                    return False
                ok = self._flush()
                if ok:
                    self._last_save = now
                return ok
        if not self.path:
            return False
        if not force and now - self._last_save < every:
            return False
        data = self.snapshot()
        directory = os.path.dirname(self.path)
        try:
            os.makedirs(directory, mode=0o700, exist_ok=True)
            tmp = self.path + ".tmp"
            with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as handle:
                json.dump(data, handle, separators=(",", ":"))
            os.replace(tmp, self.path)
        except OSError:
            return False
        self._last_save = now
        return True


def _finite(value: Any) -> Any:
    """NaN/Inf → None (SQLite-JSON kennt sie nicht), Unbekanntes → Text."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


def _dumps(value: Any) -> str:
    try:
        return json.dumps(value, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return json.dumps(_finite(value), separators=(",", ":"), allow_nan=False)


def _read_gzip(path: str | None) -> list:
    if not path or not os.path.exists(path):
        return []
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, EOFError):
        return []
    return data if isinstance(data, list) else []


# ---------------------------------------------------------------------------
# Verdichten in SQL
# ---------------------------------------------------------------------------

# d(t, j): Messpunkte im Fenster [lo, hi] aus Datenbank UND Puffer (:p, JSON-Liste);
# ein Punkt im Puffer ersetzt einen gleichen Zeitstempel aus der Datenbank.
# Bei samples_5m stehen 5-Minuten-Mittel statt Rohpunkten in d. Dann muss :p ebenfalls
# 5-Minuten-Mittel enthalten (History._pending_rollup_json), je einer ersetzt die Zeile
# seines Buckets – rohe Punkte zählten sonst so viel wie ein ganzes 5-Minuten-Mittel.
def _cte(table: str) -> str:
    assert table in {"samples", "samples_5m"}
    replaced = (f"b NOT IN (SELECT t / {ROLLUP_SECONDS} FROM pend)" if table == "samples_5m"
                else "t NOT IN (SELECT t FROM pend)")
    return f"""
WITH pend(t, j) AS (
    SELECT CAST(json_extract(value, '$.t') AS INTEGER), value FROM json_each(:p)
), d(t, j) AS (
    SELECT t, json FROM {table}
     WHERE t >= :lo AND t <= :hi AND {replaced}
    UNION ALL
    SELECT t, j FROM pend WHERE t >= :lo AND t <= :hi
)
"""


def _update_rollup(conn, buckets: set[int]) -> None:
    """Berechnet die 5-Minuten-Punkte der genannten Fenster aus den Rohdaten neu."""
    for b in sorted(buckets):
        rows = conn.execute("SELECT json FROM samples WHERE t >= ? AND t < ? ORDER BY t",
                            (b * ROLLUP_SECONDS, (b + 1) * ROLLUP_SECONDS)).fetchall()
        _store_bucket(conn, b, rows)


def _store_bucket(conn, b: int, rows: list[tuple]) -> None:
    chunk = []
    for (text,) in rows:
        try:
            chunk.append(json.loads(text))
        except ValueError:
            continue
    if not chunk:
        conn.execute("DELETE FROM samples_5m WHERE b = ?", (b,))
        return
    merged = _rollup_point(chunk)
    conn.execute("INSERT OR REPLACE INTO samples_5m(b, t, json) VALUES(?, ?, ?)",
                 (b, int(merged["t"]), _dumps(merged)))


# 1.15: Kennzahlen für den Wochen-/Monatsbericht (report.py) im 5-Minuten-Punkt, Feld „r“ – so rechnet der Bericht
# auch über 31 Tage aus ≈ 8900 Zeilen statt aus ≈ 270 000 Rohpunkten, und Maximum, Anteile und P99 stimmen trotzdem
# mit den Rohpunkten überein (ein Mittelwert je Fenster verwischt Ausreißer):
#   n  Punkte mit Offset, x größter |Offset| (s), b<i> Zähler je Betragsklasse (REPORT_EDGES, nur belegte Klassen),
#   g  Punkte mit GPS-Feld, f davon mit Fix (Modus ≥ 2), c größte Zahl der Clients (nur die Anzahl).
# Ältere Zeilen ohne „r“ wertet der Bericht über den Mittelwert des Fensters aus (und sagt das).
REPORT_EDGES = (1e-6, 2e-6, 5e-6, 1e-5, 2e-5, 5e-5, 1e-4, 2e-4, 5e-4, 1e-3, 2e-3, 5e-3, 1e-2, 2e-2, 5e-2,
                0.1, 0.2, 0.5, 1.0)   # s – Klasse i: REPORT_EDGES[i-1] ≤ |Offset| < REPORT_EDGES[i], letzte ≥ 1 s
REPORT_KEYS = frozenset({"n", "x", "g", "f", "c"} | {f"b{i}" for i in range(len(REPORT_EDGES) + 1)})


def offset_class(value: float) -> int:
    """Betragsklasse eines Offsets (Index in REPORT_EDGES, len(REPORT_EDGES) = ab 1 s)."""
    magnitude = abs(value)
    for index, edge in enumerate(REPORT_EDGES):
        if magnitude < edge:
            return index
    return len(REPORT_EDGES)


def report_counts(chunk: list[dict]) -> dict[str, Any]:
    """Feld „r“ eines 5-Minuten-Punkts aus den Rohpunkten (siehe REPORT_EDGES)."""
    out: dict[str, Any] = {"n": 0}
    for sample in chunk:
        offset = sample.get("offset")
        if isinstance(offset, (int, float)) and not isinstance(offset, bool) and math.isfinite(offset):
            out["n"] += 1
            out["x"] = max(out.get("x", 0.0), abs(float(offset)))
            key = f"b{offset_class(offset)}"
            out[key] = out.get(key, 0) + 1
        gps = sample.get("gps")
        if isinstance(gps, dict):
            out["g"] = out.get("g", 0) + 1
            mode = gps.get("mode")
            if isinstance(mode, (int, float)) and not isinstance(mode, bool) and mode >= 2:
                out["f"] = out.get("f", 0) + 1
        clients = sample.get("clients")
        if isinstance(clients, (int, float)) and not isinstance(clients, bool) and math.isfinite(clients):
            out["c"] = max(out.get("c", 0), int(clients))
    return out


# 1.14: Zähler je Quelle im 5-Minuten-Punkt für das Quellen-Zeugnis (sourcereport.py) – einzelne Zahlen statt
# einer Liste, damit die Sicherung sie wie die übrigen Felder einer Quelle übernimmt (backup._SAMPLE_SOURCE):
# c Punkte mit dieser Quelle, m davon mit Messung (point_measured), a ausgewählt („*“), p kombiniert („+“),
# f Falseticker („x“), u zu unruhig („~“). Ältere Zeilen ohne diese Zähler wertet das Zeugnis über „s“/„o“ aus.
SOURCE_COUNTS = {"*": "a", "+": "p", "x": "f", "~": "u"}


def _rollup_point(chunk: list[dict]) -> dict:
    """Ein 5-Minuten-Punkt aus den Rohpunkten des Fensters: Mittel (downsample), Zähler je Zustand „z“ und
    Zähler je Quelle (SOURCE_COUNTS)."""
    merged = downsample(chunk, 1)[0]
    if len(chunk) <= 1:
        merged = copy.deepcopy(merged)  # downsample gibt einen einzelnen Punkt unverändert zurück (Puffer!)
    # 1.6 (T7): Zähler je Zustand für das Zustandsband (timeline.py) – so liest das Band 288 Zeilen statt
    # des Rohverlaufs. Ältere Zeilen ohne „z“ leitet timeline aus dem gemittelten Punkt ab.
    merged["z"] = timeline.state_counts(chunk)
    merged["r"] = report_counts(chunk)   # 1.15: Wochen-/Monatsbericht
    counts: dict[str, dict[str, int]] = {}
    for sample in chunk:
        for name, values in (sample.get("sources") or {}).items():
            if not isinstance(values, dict):
                continue
            entry = counts.setdefault(name, {"c": 0, "m": 0})
            entry["c"] += 1
            if point_measured(values):
                entry["m"] += 1
            key = SOURCE_COUNTS.get(values.get("s"))
            if key:
                entry[key] = entry.get(key, 0) + 1
    if counts:
        sources = merged.setdefault("sources", {})
        for name, entry in counts.items():
            sources.setdefault(name, {"o": None, "s": None, "k": None}).update(entry)
    return merged


def _backfill_rollup(db_path: str | None) -> int:
    """Ergänzt fehlende 5-Minuten-Punkte (nach Übernahme der .json.gz). Gibt die Zahl zurück."""
    missing = [row[0] for row in store.query(
        "SELECT DISTINCT t / ? FROM samples EXCEPT SELECT b FROM samples_5m",
        (ROLLUP_SECONDS,), db_path)]
    for start in range(0, len(missing), 500):
        with store.transaction(db_path) as conn:
            _update_rollup(conn, set(missing[start:start + 500]))
    return len(missing)


def _num_expr(doc: str, path: str) -> str:
    return (f"CASE WHEN json_type({doc}, '{path}') IN ('integer', 'real') "
            f"THEN json_extract({doc}, '{path}') END")


def source_has_measurement(source: dict) -> bool:
    """Aktueller Quelleneintrag (chrony.merged_sources) mit echter Messung? Wie hasMeasurement() in
    sources.js: nicht bei Reach 0 und nicht bei „?“/„x“ ohne Messreihe (samples 0)."""
    reach = source.get("reach")
    if isinstance(reach, int) and not isinstance(reach, bool) and reach == 0:
        return False
    samples = source.get("samples")
    has_samples = isinstance(samples, (int, float)) and not isinstance(samples, bool) and samples > 0
    return not (source.get("state") in ("?", "x") and not has_samples)


def point_measured(values: Any) -> bool:
    """Verlaufspunkt einer Quelle (sources[name]) mit Messung? „n“ (ab 1.13) zählt; ältere Punkte ohne
    Kennzeichen: „?“/„x“ mit Offset genau 0 ist chronycs „keine Messung“."""
    if not isinstance(values, dict):
        return False
    if values.get("n"):
        return False
    offset = values.get("o")
    return not (values.get("s") in ("?", "x") and offset == 0 and not isinstance(offset, bool))


# SQL-Gegenstück zu point_measured für json_each(...) e: Offset nur aus Punkten mit Messung mitteln.
_MEASURED_SQL = ("coalesce(json_extract(e.value, '$.n'), 0) = 0 AND NOT ("
                 "coalesce(json_extract(e.value, '$.s'), '') IN ('?', 'x') "
                 "AND coalesce(json_extract(e.value, '$.o'), 1) = 0)")


def _aggregate(db, table: str, params: dict) -> list[dict]:
    cte = _cte(table)
    bucket = "CAST((d.t - :lo) / :w AS INTEGER)"
    avgs = ", ".join(f"avg({_num_expr('d.j', '$.' + key)})" for key in _NUMERIC_TOP)
    # Genau ein max(): die übrigen „nackten“ Spalten stammen aus dem neuesten Punkt
    # des Fensters (SQLite-Garantie) – Zählerstand „served“ = letzter Wert.
    top = db(cte + f"SELECT {bucket} AS b, max(d.t), json_extract(d.j, '$.served'), {avgs} "
                    f"FROM d GROUP BY b ORDER BY b", params)
    out: dict[int, dict] = {}
    for row in top:
        merged: dict[str, Any] = {"t": row[1]}
        for key, value in zip(_NUMERIC_TOP, row[3:]):
            if value is not None:
                merged[key] = value
        if row[2] is not None:
            merged["served"] = row[2]
        out[row[0]] = merged
    sources = db(cte + f"SELECT {bucket} AS b, e.key, max(d.t), "
                        "json_extract(e.value, '$.s'), json_extract(e.value, '$.k'), "
                        f"avg(CASE WHEN {_MEASURED_SQL} THEN {_num_expr('e.value', '$.o')} END) "
                        "FROM d, json_each(d.j, '$.sources') e "
                        "WHERE e.type = 'object' GROUP BY b, e.key", params)
    for b, name, _t, state, mode, offset in sources:
        if b in out:
            out[b].setdefault("sources", {})[name] = {"o": offset, "s": state, "k": mode}
    for group in _GROUPS:
        rows = db(cte + f"SELECT {bucket} AS b, e.key, "
                         "avg(CASE WHEN e.type IN ('integer', 'real') THEN e.value END) "
                         f"FROM d, json_each(d.j, '$.{group}') e GROUP BY b, e.key", params)
        for b, key, value in rows:
            if b in out:
                out[b].setdefault(group, {})[key] = value
    return [out[b] for b in sorted(out)]


# ---------------------------------------------------------------------------
# Verdichten in Python (Rückfall ohne SQLite, kleine Mengen)
# ---------------------------------------------------------------------------

def _mean(values: list[float]) -> float | None:
    values = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)
              and math.isfinite(v)]
    return sum(values) / len(values) if values else None


def downsample(data: list[dict], points: int) -> list[dict]:
    """Mittelt numerische Werte in gleich großen Zeitfenstern; Zustände: letzter Wert."""
    if points <= 0 or len(data) <= points:
        return data
    bucket = math.ceil(len(data) / points)
    out = []
    for start in range(0, len(data), bucket):
        chunk = data[start:start + bucket]
        merged: dict[str, Any] = {"t": chunk[-1]["t"]}
        for key in _NUMERIC_TOP:
            value = _mean([s.get(key) for s in chunk])
            if value is not None:
                merged[key] = value
        # Zählerstände: letzter Wert, nicht Mittel (sonst stimmt die Rate nicht).
        if "served" in chunk[-1]:
            merged["served"] = chunk[-1]["served"]
        sources: dict[str, dict] = {}
        for sample in chunk:
            for name, values in (sample.get("sources") or {}).items():
                sources.setdefault(name, {"o": [], "s": None, "k": None})
                # Ohne Messung (0 bzw. alter Wert) nicht mitteln – sonst zieht ein Ausfall oder eine
                # Erholung im Fenster den Offset Richtung 0. Kein Punkt mit Messung: o = None.
                if point_measured(values):
                    sources[name]["o"].append(values.get("o"))
                sources[name]["s"] = values.get("s", sources[name]["s"])
                sources[name]["k"] = values.get("k", sources[name]["k"])
        if sources:
            merged["sources"] = {name: {"o": _mean(v["o"]), "s": v["s"], "k": v["k"]}
                                 for name, v in sources.items()}
        for group in ("gps", "ptp"):
            keys = {k for s in chunk for k in (s.get(group) or {})}
            if keys:
                merged[group] = {k: _mean([(s.get(group) or {}).get(k) for s in chunk])
                                 for k in keys}
        out.append(merged)
    return out


# ---------------------------------------------------------------------------
# GPS-Kalibrierung
# ---------------------------------------------------------------------------

def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


GPS_UNMEASURED_STATES = frozenset({"?", "x", "~"})


def gps_measured(gps: Any) -> bool:
    """Ist dieser GPS-Wert eines Messpunkts wirklich gemessen?

    chrony meldet für eine Refclock ohne Daten weiter einen Offset (0 ns) –
    mit Zustand „?“ (nicht erreichbar) und Reach 0. „x“ (Falschgeber) und „~“
    (zu unruhig) taugen ebenfalls nicht als Messwert. Ältere Messpunkte haben
    keinen Reach-Wert („r“), dann entscheidet nur der Zustand.
    """
    if not isinstance(gps, dict):
        return False
    offset = gps.get("o")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(offset):
        return False
    if gps.get("s") in GPS_UNMEASURED_STATES:
        return False
    reach = gps.get("r", gps.get("reach"))
    if isinstance(reach, (int, float)) and not isinstance(reach, bool) and reach == 0:
        return False
    return True


def _gps_has_data(gps: Any) -> bool:
    """Weicher als gps_measured(): nur „keine Daten“ („?“, Reach 0) fällt heraus.

    Für die Fehlerschranke zählen auch „x“ (Falschgeber) und „~“ (zu unruhig) – das sind
    genau die Momente, in denen die NMEA-Zeit weiter danebenliegt als ihre Schranke. Ließe
    man sie weg, sähe die Messung nur die braven Werte, und jede kleinere Schranke machte
    noch mehr Ausreißer zu „x“ – die Schranke schrumpfte sich selbst klein."""
    if not isinstance(gps, dict):
        return False
    offset = gps.get("o")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(offset):
        return False
    if gps.get("s") == "?":
        return False
    reach = gps.get("r", gps.get("reach"))
    if isinstance(reach, (int, float)) and not isinstance(reach, bool) and reach == 0:
        return False
    return True


def _net_offsets(sources: dict, gps_name: str, states: set[str]) -> list[float]:
    return [v.get("o") for name, v in sources.items()
            if name != gps_name and isinstance(v, dict) and v.get("s") in states
            and v.get("k") != "#"
            and isinstance(v.get("o"), (int, float)) and not isinstance(v.get("o"), bool)
            and math.isfinite(v.get("o"))]


CONSENSUS_SOURCES = 2   # „x“-Werte zählen für den Offset, wenn so viele genutzte Netzquellen dagegenstehen


def calibration_usable(sources: dict, gps_name: str) -> bool:
    """Taugt der GPS-Wert dieses Messpunkts für die Offset-Kalibrierung?

    Wie gps_measured(), aber ein „x“ (Falschgeber) zählt mit, wenn mindestens CONSENSUS_SOURCES
    genutzte Netzquellen („*“/„+“) im selben Messpunkt den Vergleich liefern (1.5.1). Genau dann
    ist das GPS ja wegen eines bleibenden Versatzes „x“ – ließe man diese Werte weg, hätte der
    Kalibrier-Assistent keine Daten, bis die Fehlerschranke über den Versatz gewachsen ist. Der
    Median bleibt robust gegen einzelne Ausreißer; „~“ (zu unruhig) zählt weiter nicht."""
    gps = (sources or {}).get(gps_name)
    if gps_measured(gps):
        return True
    if not isinstance(gps, dict) or gps.get("s") != "x" or not _gps_has_data(gps):
        return False
    return len(_net_offsets(sources, gps_name, {"*", "+"})) >= CONSENSUS_SOURCES


def gps_differences(samples: list[dict], gps_name: str, for_bound: bool = False,
                    consensus_x: bool = False) -> tuple[list[float], list[float]]:
    """Differenzen GPS − Mittel der genutzten Netzwerkquellen („*“/„+“) je Messpunkt.

    Grundlage für den Kalibrier-Assistenten (Median = Verspätung) und für die ehrliche
    Fehlerschranke des GPS ohne PPS (gpsquality.measure, Streuung).

    for_bound=True (Fehlerschranke, Delay-Vorschlag): GPS-Werte mit „x“/„~“ zählen mit
    (siehe _gps_has_data). Gibt es keine genutzte Netzquelle – etwa weil chrony gerade das
    GPS gewählt hat und die Netzquellen darum als „-“ führt –, dienen die übrigen
    erreichbaren Netzquellen („-“) als Vergleich. Sonst fiele die Messung genau dann aus,
    wenn das GPS gewinnt, und die (kleine) Schranke bliebe eingefroren.

    consensus_x=True (Offset-Kalibrierung): „x“ zählt mit, wenn ≥ 2 genutzte Netzquellen
    dagegenstehen (siehe calibration_usable)."""
    diffs, times = [], []
    valid = _gps_has_data if for_bound else gps_measured
    for sample in samples:
        if not isinstance(sample, dict):
            continue
        sources = sample.get("sources") or {}
        gps = sources.get(gps_name)
        if not (valid(gps) or (consensus_x and calibration_usable(sources, gps_name))):
            continue  # GPS ohne Daten („?“, Reach 0 …) – sonst zählte 0 − Netz als Verspätung
        reference = _net_offsets(sources, gps_name, {"*", "+"})
        if not reference and for_bound:
            reference = _net_offsets(sources, gps_name, {"-"})
        if not reference:
            continue
        diffs.append(gps["o"] - sum(reference) / len(reference))
        times.append(sample["t"])
    return diffs, times


def _half_shift(diffs: list[float], times: list[float]) -> float | None:
    """Median der zweiten minus Median der ersten Hälfte des Messzeitraums (Sprung im Fenster?)."""
    if len(diffs) < 20 or not times:
        return None
    middle = (times[0] + times[-1]) / 2
    first = [d for d, t in zip(diffs, times) if t <= middle]
    second = [d for d, t in zip(diffs, times) if t > middle]
    if len(first) < 10 or len(second) < 10:
        return None
    return _median(second) - _median(first)


def calibrate(samples: list[dict], gps_name: str, current_offset: float,
              current_delay: float) -> dict[str, Any]:
    """Vergleicht den GPS-Offset mit den aktiven Netzwerkquellen.

    Alle Offsets sind relativ zur Systemuhr. Die Differenz GPS − Netz ist
    deshalb unabhängig davon, welche Quelle die Uhr gerade regelt, genau die
    Verspätung des GPS. Die Refclock-Option „offset“ verschiebt die GPS-Zeit
    um ihren Wert nach vorn: neuer Offset = aktueller Offset + gemessene
    Differenz.
    """
    diffs, times = gps_differences(samples, gps_name, consensus_x=True)

    result: dict[str, Any] = {
        "samples": len(diffs), "current_offset": current_offset,
        "current_delay": current_delay, "duration_seconds": (times[-1] - times[0]) if times else 0,
    }
    if len(diffs) < 10:
        result.update(status="insufficient",
                      message="Noch zu wenige Messungen. Nötig sind gleichzeitige Werte vom GPS und "
                              "von mindestens einer Netzquelle.")
        return result

    median = _median(diffs)
    # Robuste Streuung: MAD skaliert auf die Standardabweichung einer Normalverteilung.
    mad = _median([abs(d - median) for d in diffs]) * 1.4826
    # Delay ab 1.5 (E16): nie kleiner als die gemessene Streuung. Gerechnet um den Median
    # (nach dem Übernehmen des Offsets liegt das GPS dort), mit 95-%-Quantil statt nur MAD –
    # sonst übersieht ein kleiner MAD die Ausreißer von ± 60 ms, und chrony hielte das GPS
    # für genauer als gute NTS-Quellen.
    # Für die Streuung zählen auch die Werte, die chrony als „x“/„~“ verworfen hat (siehe
    # gps_differences(for_bound=True)) – sonst wäre der Vorschlag zu klein.
    all_diffs, _ = gps_differences(samples, gps_name, for_bound=True)
    honest = gpsquality.spread([d - median for d in (all_diffs or diffs)]) or {}
    result.update(
        bias=median, spread=mad, spread_p95=honest.get("p95_abs"),
        suggested_offset=round(current_offset + median, 4),
        suggested_delay=honest.get("delay", gpsquality.DEFAULT_DELAY),
        suggested_precision=honest.get("precision"),
        series=[{"t": t, "d": d} for t, d in zip(times[-600:], diffs[-600:])],
        half_shift=_half_shift(diffs, times),
    )
    if result["duration_seconds"] < 1800:
        result.update(status="preliminary",
                      message="Vorläufiger Wert. Miss mindestens 30 "
                              "Minuten, besser einige Stunden.")
    elif abs(median) < max(0.5 * mad, 0.0005):
        result.update(status="calibrated",
                      message="Das GPS ist gut kalibriert. Die Abweichung ist kleiner "
                              "als die übliche Streuung.")
    else:
        result.update(status="ready",
                      message="Genug Messungen für einen belastbaren Vorschlag.")
    return result
