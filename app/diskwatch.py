"""Freier Platz und Schreibschutz des Datenverzeichnisses.

Ist der Datenträger voll oder nach einem Fehler nur noch lesbar (typisch für eine sterbende SD-Karte), gehen Verlauf und
Einstellungen verloren. Alle INTERVAL Sekunden wird os.statvfs gelesen – ohne Testschreiben.

  * warn:  frei unter dem Kleineren von 500 MB und 5 % der Gesamtgröße
  * crit:  frei unter dem Kleineren von 100 MB und 2 % der Gesamtgröße (kleine Datenträger warnen so nicht dauernd)
  * besser wird eine Stufe erst wieder, wenn 20 % mehr als ihre Schwelle frei sind
  * nur lesbar (ST_RDONLY): crit, eigener Betreff

Lässt sich das Datenverzeichnis nicht abfragen, gibt es keine Aussage: weder Warnung noch „behoben“. Ein Ereignis
entsteht nur beim Wechsel; nach einem Neustart gilt der Stand aus dem Ereignisprotokoll weiter. Ist die Ereignisdatenbank
selbst nicht mehr schreibbar, bleiben Hinweis, Ampel und Metriken – sie kommen ohne sie aus.

Weder Pfad noch Gerätename stehen in Hinweis, Ereignis oder Metrik.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable

import numfmt

INTERVAL = 900.0
MB = 1_000_000
WARN_BYTES, WARN_SHARE = 500 * MB, 0.05
CRIT_BYTES, CRIT_SHARE = 100 * MB, 0.02
RECOVER = 1.2
KIND = "other"
SUBJECT_SPACE, SUBJECT_READONLY = "storage", "storage_ro"
LOOKBACK_SECONDS = 90 * 86400
LEVELS = ("ok", "warn", "crit")
ST_RDONLY = getattr(os, "ST_RDONLY", 1)

TITLE_FULL = "Speicher fast voll"
TITLE_READONLY = "Speicher nur lesbar"
TEXT_READONLY = "Die SD-Karte ist vielleicht defekt. Lade jetzt eine Sicherung herunter."


def _data_dir() -> str:
    import settings  # spät: in den Tests wechselt das Datenverzeichnis
    return settings.DATA_DIR


def measure(path: str | None = None, statvfs: Callable[[str], Any] | None = None) -> dict:
    """{"free_bytes", "total_bytes", "readonly"} – alles None, wenn es keine Auskunft gibt. Wirft nie."""
    try:
        info = (statvfs or os.statvfs)(path or _data_dir())
        size = info.f_frsize or info.f_bsize
        total = int(info.f_blocks * size)
        return {"free_bytes": int(info.f_bavail * size) if total > 0 else None,
                "total_bytes": total if total > 0 else None,   # 0: Dateisystem nennt keine Größe
                "readonly": bool(info.f_flag & ST_RDONLY)}
    except Exception:  # noqa: BLE001 – etwa OSError: Laufwerk weg
        return {"free_bytes": None, "total_bytes": None, "readonly": None}


def limits(total: int) -> dict[str, float]:
    return {"warn": min(WARN_BYTES, total * WARN_SHARE), "crit": min(CRIT_BYTES, total * CRIT_SHARE)}


def level_for(free: int | None, total: int | None, before: str = "ok") -> str:
    """Stufe zum freien Platz; before: bisherige Stufe (für den Abstand bei der Entwarnung)."""
    if free is None or not total:
        return before
    for level, limit in reversed(limits(total).items()):   # crit zuerst
        held = LEVELS.index(before) >= LEVELS.index(level)
        if free < limit * (RECOVER if held else 1.0):
            return level
    return "ok"


def fmt_free(free: int) -> str:
    if free < MB:
        return "weniger als 1 MB"
    if free < 1000 * MB:
        return f"{int(free // MB)} MB"
    return f"{numfmt.number(free / 1e9, 1)} GB"


def left(free: int) -> str:
    """„noch 320 MB frei“ – unter 1 MB ohne „noch“, sonst läse es sich als „noch weniger“."""
    return f"{'' if free < MB else 'noch '}{fmt_free(free)} frei"


def _recent(since: float) -> list[dict]:
    import events
    return events.query(since=since, kinds=[KIND], limit=1000)


def _emit(*args: Any, **kwargs: Any) -> None:
    import events
    events.emit(*args, **kwargs)


class DiskWatch:
    def __init__(self, emit: Callable[..., Any] = _emit, recent: Callable[[float], list[dict]] = _recent,
                 statvfs: Callable[[str], Any] | None = None, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time, path: str | None = None) -> None:
        self._emit, self._recent, self._statvfs = emit, recent, statvfs
        self._clock, self._wall, self._path = clock, wall, path
        self._lock = threading.Lock()
        self._next: float | None = None
        self._loaded = False
        self._level = "ok"
        self._readonly = False
        self._last = {"free_bytes": None, "total_bytes": None, "readonly": None}

    def _send(self, level: str, title: str, data: dict) -> None:
        try:
            self._emit(KIND, level, title, data)
        except Exception:  # noqa: BLE001 – gerade ein voller Datenträger darf die Messung nicht anhalten
            pass

    def _load(self) -> None:
        """Offene Warnungen vom letzten Lauf: nicht noch einmal melden, aber später „behoben“ melden."""
        self._loaded = True
        try:
            newest: dict[str, tuple[float, str]] = {}
            for event in self._recent(self._wall() - LOOKBACK_SECONDS) or []:
                subject = (event.get("data") or {}).get("subject")
                if subject in (SUBJECT_SPACE, SUBJECT_READONLY):
                    newest[subject] = max(newest.get(subject, (0.0, "info")),
                                          (float(event.get("t") or 0.0), str(event.get("level"))))
        except Exception:  # noqa: BLE001
            return
        level = newest.get(SUBJECT_SPACE, (0.0, "info"))[1]
        self._level = level if level in LEVELS else "ok"
        self._readonly = newest.get(SUBJECT_READONLY, (0.0, "info"))[1] == "crit"

    def tick(self) -> None:
        """Misst, wenn es fällig ist (nur aus dem Messthread). Wirft nie."""
        now = self._clock()
        if self._next is not None and now < self._next:
            return
        self._next = now + INTERVAL
        if not self._loaded:
            self._load()
        # Außerhalb der Sperre: Hängt das Laufwerk, bleiben Übersicht und Metriken trotzdem erreichbar.
        state = measure(self._path, self._statvfs)
        before, was_readonly = self._level, self._readonly
        level = level_for(state["free_bytes"], state["total_bytes"], before)
        readonly = was_readonly if state["readonly"] is None else state["readonly"]
        with self._lock:
            self._last, self._level, self._readonly = state, level, readonly
        if readonly and not was_readonly:
            self._send("crit", TITLE_READONLY, {"subject": SUBJECT_READONLY})
        elif was_readonly and not readonly:
            self._send("info", "Speicher wieder beschreibbar", {"subject": SUBJECT_READONLY, "resolves": True})
        if level == "ok" != before:
            self._send("info", f"Wieder genug Speicher frei ({fmt_free(state['free_bytes'])})",
                       {"subject": SUBJECT_SPACE, "resolves": True})
        elif LEVELS.index(level) > LEVELS.index(before):   # von kritisch auf Warnung: keine neue Meldung
            self._send(level, f"{TITLE_FULL}: {left(state['free_bytes'])}",
                       {"subject": SUBJECT_SPACE})

    def snapshot(self) -> dict:
        """Letzte Messung mit Stufe – für Hinweise und Metriken. Vor der ersten Messung alles None."""
        with self._lock:
            return dict(self._last, level=self._level)

    def report(self) -> dict:
        """Frisch gemessen, mit der Stufe des Wächters – für den Hardware-Check. Meldet nichts."""
        return dict(measure(self._path, self._statvfs), level=self._level)


WATCH = DiskWatch()
