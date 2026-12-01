"""Zufällige Kennung dieser Instanz.

Eine UUID4, beim ersten Start erzeugt und in DATA_DIR/instance-id gespeichert.
Sie ist bewusst NICHT aus der Hardware abgeleitet (keine MAC-Adresse,
Seriennummer oder Maschinen-ID): Sie verrät nichts über das Gerät, und mit
rotate() lässt sich jederzeit eine neue ziehen – dann ist die Instanz für
spätere, freiwillige Gemeinschaftsfunktionen nicht mehr mit früheren Daten
verknüpfbar. Sie wird nur unter /api/v1/instance angezeigt und verlässt die
Instanz nie von selbst.

Ist DATA_DIR nicht beschreibbar, gilt eine nur im Speicher gehaltene Kennung für
diesen Lauf. rotate() ersetzt sie dann ebenfalls nur im Speicher. Liegt dagegen
schon eine gültige Kennung auf der Festplatte, scheitert rotate() mit RotateError,
wenn die neue nicht geschrieben werden kann – die bisherige bliebe sonst aktiv.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import uuid

import settings

FILE_NAME = "instance-id"
_LOCK = threading.Lock()
# Nur, wenn DATA_DIR nicht schreibbar ist: {"id": Kennung, "since": Unix-Zeit der Erzeugung}.
_MEMORY: dict = {}
_MAX_READ = 4096


class RotateError(Exception):
    """Die neue Kennung ließ sich nicht speichern; die bisherige gespeicherte bleibt gültig."""


def _path() -> str:
    return os.path.join(settings.DATA_DIR, FILE_NAME)


def _valid(text: str) -> bool:
    try:
        return str(uuid.UUID(text)) == text and uuid.UUID(text).version == 4
    except (ValueError, TypeError):
        return False


def _read() -> str | None:
    """Die gespeicherte Kennung oder None (fehlt, unlesbar, kein UTF-8, keine UUID4)."""
    try:
        with open(_path(), "rb") as handle:
            raw = handle.read(_MAX_READ)
        value = raw.decode("utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return value if _valid(value) else None


def _stored_since(fallback: int) -> int:
    try:
        return int(os.stat(_path()).st_mtime)
    except OSError:
        return fallback


def _write(value: str) -> None:
    directory = os.path.dirname(_path())
    os.makedirs(directory, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".instance-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(value + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, _path())
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _current() -> tuple[str, int]:
    """(Kennung, Zeitpunkt der Erzeugung); erzeugt bei Bedarf eine neue. Nur unter _LOCK aufrufen."""
    stored = _read()
    if stored:
        return stored, _stored_since(int(time.time()))
    if _MEMORY.get("id"):
        return _MEMORY["id"], _MEMORY["since"]
    value, now = str(uuid.uuid4()), int(time.time())
    try:
        _write(value)
    except OSError:
        _MEMORY.update(id=value, since=now)
        return value, now
    return value, _stored_since(now)


def get() -> str:
    """Die Kennung; beim ersten Aufruf erzeugt. Ohne schreibbares Volume: nur für diesen Lauf."""
    with _LOCK:
        return _current()[0]


def rotate() -> str:
    """Zieht eine neue Kennung. Die alte ist danach nirgends mehr gespeichert.

    Liegt eine gültige Kennung auf der Festplatte und lässt sich die neue nicht schreiben,
    wirft das RotateError: Die bisherige bleibt dann unverändert aktiv, und es entsteht kein
    Ereignis. War die Kennung bisher nur im Speicher (DATA_DIR nicht beschreibbar), gilt
    die neue ebenso nur für diesen Lauf."""
    with _LOCK:
        persisted = _read() is not None
        value = str(uuid.uuid4())
        try:
            _write(value)
        except OSError as exc:
            if persisted:
                # Nur Art und Ursache ins Log, ohne Pfad (str(exc) enthielte den Dateinamen).
                print(f"[instance] Neue Kennung nicht gespeichert: {type(exc).__name__}: "
                      f"{exc.strerror or 'unbekannte Ursache'}", flush=True)
                raise RotateError("Neue Instanz-Kennung nicht gespeichert (Details im Log). "
                                  "Die bisherige Kennung bleibt gültig.") from exc
            _MEMORY.update(id=value, since=int(time.time()))
            detail = {"note": "Nur für diesen Lauf: Das Datenverzeichnis ist nicht beschreibbar."}
        else:
            _MEMORY.clear()
            detail = None
    try:
        import events
        events.emit("settings", "info", "Instanz-Kennung neu erzeugt", detail)
    except Exception:
        pass
    return value


def info() -> dict:
    """Für /api/v1/instance."""
    with _LOCK:
        value, created = _current()
    return {"instance_id": value, "since": created,
            "note": "Zufällige Kennung, nicht aus der Hardware abgeleitet. Sie verlässt die "
                    "Instanz nie von selbst und lässt sich jederzeit neu erzeugen."}
