"""Versionswechsel erkennen (1.13): Sicherung vor der Migration, Ereignis und Hinweis „Was ist neu“.

Beim Start vergleicht prepare() die laufende Version mit der des letzten Laufs (DATA_DIR/versionswechsel.json):

    {"v": 1, "last_version": "1.13.0", "t": 1795000000.0, "event_id": 4711,
     "change": null | {"from": "1.12.1" | null, "to": "1.13.0", "direction": "up" | "down" | "unknown",
                       "t": …, "backup": "vor-update-1.12.1-20261130-120000" | null,
                       "backup_error": null | "Datenträger voll", "backup_disabled": false,
                       "event": false | true, "closed": null | Zeit}}

Bei einem Wechsel legt prepare() **vor** jeder Migration von Einstellungen und Datenbank eine günstige Sicherung
an (backup.save_update: rohe Kopie von settings.json und ntp-gui.db, die letzten KEEP_UPDATE bleiben). server.py
ruft prepare() darum ganz oben auf, bevor der Verlauf die Datenbank öffnet. Ein Fehler dabei wird protokolliert
und als Hinweis gezeigt – der Start läuft immer weiter. BACKUP_BEFORE_UPDATE=false schaltet die Sicherung ab.

Die Version des letzten Laufs steht in der Datei. Fehlt sie (Update von einer Version vor 1.13) oder lief
inzwischen eine ältere Version, die die Datei nicht kennt, nennt sie das jüngste Start-Ereignis im Protokoll
(der Supervisor schreibt bei jedem Start „ntp-gui gestartet“ mit version=…). „Jüngst“ und „inzwischen“ gehen
nach der Ereignis-Nummer (event_id: die höchste beim letzten Lauf), nicht nach der Uhr – ein Start mit falscher
Uhr zählt sonst immer wieder als Zwischenlauf. Die Datenbank wird dafür nur lesend geöffnet. Grenze: Das
Protokoll behält Ereignisse 90 Tage; lief die alte Version länger ohne Neustart und gibt es die Datei noch nicht
(erstes Update auf 1.13), ist die Vorversion unbekannt (Ordner vor-update-unbekannt-…).

Danach (main): emit_pending() schreibt einmal das Ereignis update/info „Update von X auf Y“ (Downgrade:
update/warn) – mit eigenem Betreff (subject „version_change“) und notify=false: Es steht im Protokoll und als
Marker in der Zeitleiste, geht aber an keinen Kanal und ist nie „Neue Version verfügbar“. Die Übersicht zeigt
einmal den Hinweis „Was ist neu“ (brief(), in /api/status unter ui.version_change), bis jemand ihn mit
POST /api/version/notice quittiert. Der Hinweis verweist auf die Hilfe im Dashboard – keine Netzabfrage.

Datenschutz: keine Verbindung nach außen; in Datei, Ereignis und Hinweis stehen nur Versionen, Zeiten und der
Name des Sicherungsordners.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import threading
import time
import urllib.parse
from typing import Any, Callable

import backup
import onboarding
import settings
import store

STATE_NAME = "versionswechsel.json"
STATE_VERSION = 1
ENV_SWITCH = "BACKUP_BEFORE_UPDATE"
SUBJECT = "version_change"
_VERSION_RE = re.compile(r"^[0-9]{1,4}(\.[0-9]{1,4}){1,3}([-+][0-9A-Za-z.]{1,20})?\Z")
_FALSE = {"0", "false", "no", "off", "nein", "aus"}

_LOCK = threading.Lock()
_MEMORY: dict[str, dict] = {}   # Datenverzeichnis nicht schreibbar: Zustand nur für diesen Lauf


def valid(version: Any) -> bool:
    return isinstance(version, str) and bool(_VERSION_RE.match(version))


def _parts(version: str) -> tuple[tuple[int, ...], str]:
    match = re.match(r"([0-9.]+)(.*)\Z", version)
    core, suffix = match.group(1), match.group(2)
    numbers = tuple(int(x) for x in core.split("."))
    return numbers + (0,) * (4 - len(numbers)), suffix


def direction(old: Any, new: Any) -> str:
    """up | down | same | unknown (alte Version unbekannt oder nicht vergleichbar)."""
    if not valid(old) or not valid(new):
        return "unknown"
    if old == new:
        return "same"
    (a, a_suffix), (b, b_suffix) = _parts(old), _parts(new)
    if a != b:
        return "up" if b > a else "down"
    # Gleiche Zahlen: 1.13.0-rc1 → 1.13.0 ist ein Update, 1.13.0 → 1.13.0-rc1 zurück; sonst unklar.
    if a_suffix.startswith("-") and not b_suffix:
        return "up"
    if b_suffix.startswith("-") and not a_suffix:
        return "down"
    return "unknown"


def enabled(env: dict[str, str] | None = None) -> bool:
    raw = (os.environ if env is None else env).get(ENV_SWITCH)
    return raw is None or str(raw).strip().lower() not in _FALSE


def _path() -> str:
    return os.path.join(settings.DATA_DIR, STATE_NAME)


def _clean(data: Any) -> dict | None:
    if not isinstance(data, dict) or not valid(data.get("last_version")):
        return None

    def num(value: Any) -> float | None:
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    change = data.get("change")
    clean_change = None
    if isinstance(change, dict) and valid(change.get("to")):
        name = change.get("backup")
        error = change.get("backup_error")
        clean_change = {
            "from": change.get("from") if valid(change.get("from")) else None,
            "to": change["to"],
            "direction": change.get("direction") if change.get("direction") in ("up", "down", "unknown") else "unknown",
            "t": num(change.get("t")),
            "backup": name if isinstance(name, str) and backup._UPDATE_RE.match(name) else None,
            "backup_error": str(error)[:160] if isinstance(error, str) and error else None,
            "backup_disabled": change.get("backup_disabled") is True,
            "event": change.get("event") is True,
            "closed": num(change.get("closed")),
        }
    event_id = data.get("event_id")
    event_id = event_id if isinstance(event_id, int) and not isinstance(event_id, bool) and event_id >= 0 else None
    return {"v": STATE_VERSION, "last_version": data["last_version"], "t": num(data.get("t")),
            "event_id": event_id, "change": clean_change}


def _read() -> dict | None:
    key = os.path.realpath(settings.DATA_DIR)
    if key in _MEMORY:
        return json.loads(json.dumps(_MEMORY[key]))
    try:
        with open(_path(), encoding="utf-8") as handle:
            return _clean(json.load(handle))
    except (OSError, ValueError):
        return None


def _write(state: dict) -> bool:
    """Zustand speichern; nicht schreibbar: nur im Speicher (False)."""
    key = os.path.realpath(settings.DATA_DIR)
    try:
        os.makedirs(settings.DATA_DIR, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=settings.DATA_DIR, prefix=".versionswechsel-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(state, handle, indent=2, sort_keys=True)
                handle.write("\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, _path())
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    except OSError:
        _MEMORY[key] = json.loads(json.dumps(state))
        return False
    _MEMORY.pop(key, None)
    return True


def _open_ro() -> sqlite3.Connection | None:
    db = store.path()
    try:
        # Kein Link, keine Gerätedatei – wie bei der Sicherung vor dem Update (backup.regular_file).
        if not backup.regular_file(db):
            return None
    except OSError:
        return None
    try:
        conn = sqlite3.connect(f"file:{urllib.parse.quote(db)}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return None
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'events'").fetchone():
            return conn
    except sqlite3.Error:
        pass
    conn.close()
    return None


def last_started(after_id: int | None = None, since: float | None = None,
                 until: float | None = None) -> tuple[str | None, int | None]:
    """Version aus dem jüngsten Start-Ereignis im Protokoll und die höchste Ereignis-Nummer (nur lesend, vor
    jeder Migration). „Jüngst“ heißt zuletzt eingetragen (id), nicht nach Zeitstempel: Ein Start mit falscher
    Uhr (Zeit in der Zukunft) soll nicht bei jedem weiteren Start als Zwischenlauf zählen. after_id: nur
    Ereignisse danach; ohne after_id, aber mit since/until (Zustandsdatei ohne Nummer): nur in diesem
    Zeitfenster. (None, None) ohne Datenbank."""
    conn = _open_ro()
    if conn is None:
        return None, None
    try:
        top = conn.execute("SELECT max(id) FROM events").fetchone()[0]
        if after_id is not None:
            row = conn.execute("SELECT data FROM events WHERE kind = 'startup' AND id > ? ORDER BY id DESC "
                               "LIMIT 1", (int(after_id),)).fetchone()
        else:
            row = conn.execute("SELECT data FROM events WHERE kind = 'startup' AND t > ? AND t <= ? "
                               "ORDER BY id DESC LIMIT 1",
                               (float(since or 0.0), float("inf") if until is None else float(until))).fetchone()
    except sqlite3.Error:
        return None, None
    finally:
        conn.close()
    top = int(top) if isinstance(top, int) else 0
    try:
        version = json.loads(row[0]).get("version") if row and row[0] else None
    except (ValueError, AttributeError):
        return None, top
    return (version if valid(version) else None), top


def prepare(version: str, now: float | None = None, env: dict[str, str] | None = None) -> dict | None:
    """Beim Start, vor jeder Migration: Wechsel erkennen und sichern. Gibt den Wechsel (oder None). Wirft nie."""
    try:
        with _LOCK:
            return _prepare(version, time.time() if now is None else float(now), env)
    except Exception as exc:  # der Start darf daran nie scheitern
        print(f"[web] Versionswechsel nicht geprüft: {type(exc).__name__}", flush=True)
        return None


def _prepare(version: str, now: float, env: dict[str, str] | None) -> dict | None:
    if not valid(version):
        return None   # selbst gebautes Image ohne Versionsnummer: nichts zu vergleichen
    state = _read()
    if state:
        old = state["last_version"]
        # Lief seit dem letzten Wechsel eine ältere Version, die diese Datei nicht kennt? Gesucht wird nach
        # der Ereignis-Nummer, die beim letzten Lauf schon vergeben war – nicht nach der Wanduhr.
        between, top = (None, None)
        if state.get("event_id") is not None:
            between, top = last_started(after_id=state["event_id"])
        if top is None or top < (state.get("event_id") or 0):
            # Datei ohne Nummer oder Datenbank inzwischen ersetzt (Nummern kleiner): nach Zeitfenster
            between, top = last_started(since=state.get("t"), until=now)
        if between and between != old:
            old = between
    else:
        old, top = last_started()
        if old is None and not onboarding.existing_install(settings.DATA_DIR):
            _write(_state(version, now, top, None))
            return None   # frische Installation: kein Update, kein Hinweis
    if old == version:
        if not state or state.get("event_id") != top:
            _write(_state(version, now, top, state.get("change") if state else None))
        return None
    way = direction(old, version)
    change = {"from": old if valid(old) else None, "to": version, "direction": way, "t": now, "backup": None,
              "backup_error": None, "backup_disabled": not enabled(env), "event": False, "closed": None}
    if change["backup_disabled"]:
        print(f"[web] Versionswechsel {old or 'unbekannt'} → {version}: Sicherung vorher abgeschaltet "
              f"({ENV_SWITCH}=false).", flush=True)
    else:
        start = time.monotonic()
        try:
            change["backup"] = backup.save_update(old, now)
            print(f"[web] Versionswechsel {old or 'unbekannt'} → {version}: Einstellungen und Datenbank gesichert "
                  f"in sicherungen/{change['backup']} ({time.monotonic() - start:.1f} s).", flush=True)
        except Exception as exc:
            change["backup_error"] = backup.failure_text(exc)
            print(f"[web] WARNUNG: Sicherung vor dem Update fehlgeschlagen ({change['backup_error']}) – der Start "
                  "läuft trotzdem weiter.", flush=True)
    _write(_state(version, now, top, change))
    return dict(change)


def _state(version: str, now: float, event_id: int | None, change: dict | None) -> dict:
    return {"v": STATE_VERSION, "last_version": version, "t": now, "event_id": event_id, "change": change}


def title(change: dict) -> str:
    old, new = change.get("from"), change.get("to")
    if change.get("direction") == "down":
        return f"Ältere Version gestartet: {old} → {new}"
    if not old:
        return f"Update auf {new} (vorherige Version unbekannt)"
    return f"Update von {old} auf {new}"


def emit_pending(emit: Callable[..., Any]) -> bool:
    """Ereignis zum Wechsel einmal schreiben (nach dem Start der Datenbank). True, wenn geschrieben. Wirft nie."""
    try:
        with _LOCK:
            state = _read()
            change = (state or {}).get("change")
            if not change or change.get("event"):
                return False
            level = "warn" if change["direction"] == "down" else "info"
            emit("update", level, title(change),
                 {"subject": SUBJECT, "from": change["from"], "to": change["to"],
                  "direction": change["direction"], "backup": change["backup"],
                  "backup_error": change["backup_error"], "notify": False, "resolves": False})
            change["event"] = True
            _write(state)
            return True
    except Exception as exc:
        print(f"[web] Ereignis zum Versionswechsel nicht geschrieben: {type(exc).__name__}", flush=True)
        return False


def _previous_backup(version: str) -> str | None:
    """Jüngste Sicherung vor einem Update, die den Stand von `version` enthält (für den Downgrade-Hinweis)."""
    names = [item["name"] for item in backup.stored()
             if item.get("kind") == "update" and item.get("from_version") == version]
    if not names:
        return None
    return max(names, key=lambda n: (backup.update_order(n), backup._UPDATE_RE.match(n).group("stamp")))


def brief(readonly: bool) -> dict | None:
    """Hinweis für die Übersicht (/api/status → ui.version_change): None, wenn nichts offen ist. Wirft nie."""
    if readonly:
        return None
    try:
        with _LOCK:
            state = _read()
        change = (state or {}).get("change")
        if not change or change.get("closed"):
            return None
        out = {key: change[key] for key in ("from", "to", "direction", "backup", "backup_error", "backup_disabled")}
        out["keep"] = backup.KEEP_UPDATE
        out["previous_backup"] = _previous_backup(change["to"]) if change["direction"] == "down" else None
        return out
    except Exception:
        return None


def close(now: float | None = None) -> bool:
    """POST /api/version/notice: Hinweis quittieren. True, wenn er offen war."""
    with _LOCK:
        state = _read()
        change = (state or {}).get("change")
        if not change or change.get("closed"):
            return False
        change["closed"] = float(time.time() if now is None else now)
        _write(state)
        return True
