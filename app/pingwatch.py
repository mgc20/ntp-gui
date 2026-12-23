"""Lebenszeichen empfangen (opt-in, Standard aus): warnt, wenn ein eigener Server oder eine Aufgabe schweigt.

Je Eintrag gibt es eine geheime Adresse /ping/<token>. Der überwachte Rechner ruft sie regelmäßig auf, ntp-gui
fragt nie selbst nach. Bleibt der Aufruf länger als Intervall plus Nachfrist aus, meldet ntp-gui das einmal.
/ping/<token>/fail meldet sofort einen Fehler. Ohne Eintrag: kein Thread, jede Adresse unter /ping ist unbekannt.

* Token: nur beim Anlegen sichtbar, gespeichert ist der SHA-256-Wert. Ereignisse und Diagnose nennen nur das
  Pseudonym h1 … h16. Absender-Adressen werden nirgends festgehalten.
* Fristen laufen über CLOCK_BOOTTIME. Ein Sprung der Uhrzeit löst weder Alarm noch Entwarnung aus.
* Eine Anfrage ändert nur den Zustand im Arbeitsspeicher. Datenbank und Ereignisse erledigt der eigene Thread,
  so kann niemand mit vielen Aufrufen die SD-Karte beschäftigen.

Zustände: waiting (noch kein Signal seit Anlegen oder Rechnerneustart), ok, late (fehlt), failed (meldet Fehler),
unclear (Frist lief ab, während ntp-gui aus war). late und failed sind ein offener Vorfall: Erst ein Signal beendet
ihn, auch über Neustarts hinweg.

Nur Standardbibliothek.
"""

from __future__ import annotations

import hashlib
import math
import re
import secrets
import threading
import time
from typing import Any, Callable

import store

MAX_CHECKS = 16
INTERVAL_MIN = 60                  # s
INTERVAL_MAX = 35 * 86400
INTERVAL_DEFAULT = 86400
GRACE_MIN = 60
GRACE_MAX = 86400
GRACE_DEFAULT = 1800
CHANGE_GAP = 1.0                   # s: höchstens eine Zustandsänderung je Eintrag durch Anfragen
WRITE_GAP = 60.0                   # s: höchstens ein Schreibvorgang je Eintrag, außer bei Zustandswechsel und Ende
TICK = 1.0
REBOOT_LIMIT = 3                   # so viele Rechnerneustarts in Folge ohne Signal, dann melden
FLUSH_WAIT = 2.0                   # s: so lange wartet das Beenden höchstens auf einen laufenden Takt

STATES = ("waiting", "ok", "late", "failed", "unclear")
OPEN_STATES = ("late", "failed")

# Eigenes Kontingent im Ereignisprotokoll (events.set_quota): Wer ein Token kennt, darf mit wechselnden Signalen
# nicht die übrigen Ereignisse verdrängen.
EVENT_QUOTA = ("heartbeat", "Lebenszeichen h", 2000)

PATH = "/ping/"
_PATH_RE = re.compile(r"/ping/([0-9a-f]{32})(/fail)?")
_ABSOLUTE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/?#]*")
# Alles nach /ping/ – auch vertippt (/Ping/, /ping?), ein- oder mehrfach prozentkodiert (%2f, %252F) oder in JSON
# maskiert (\/ping\/). Ohne Trenner (/ping<token>) nur, wenn etwas wie ein Token folgt: /pings bleibt lesbar.
_PCT = r"%(?:25)*"
_SEP = rf"(?:\\{{0,4}}/|{_PCT}2f)"
_REDACT_RE = re.compile(
    rf"(?i)({_SEP}(?:p|{_PCT}[57]0)(?:i|{_PCT}[46]9)(?:n|{_PCT}[46]e)(?:g|{_PCT}[46]7))"
    rf"(?:({_SEP}|[?#]|{_PCT}(?:3f|23))[^\s\"'<>]+|[^\s\"'<>]{{0,40}}?[0-9a-f]{{16}}[^\s\"'<>]*)")
_TOKEN_RE = re.compile(r"(?i)(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")

_ID_RE = re.compile(r"[a-f0-9]{10}")
_NAME_RE = re.compile(r"[^\x00-\x1f\x7f]{1,64}")

_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS ping_checks (
        id TEXT PRIMARY KEY,
        slot INTEGER NOT NULL UNIQUE,
        name TEXT NOT NULL,
        token_hash TEXT NOT NULL UNIQUE,
        interval_s INTEGER NOT NULL,
        grace_s INTEGER NOT NULL,
        state TEXT NOT NULL,
        boot_id TEXT NOT NULL,
        last_boottime REAL NOT NULL,
        last_wall REAL,
        reboots INTEGER NOT NULL DEFAULT 0,
        created REAL NOT NULL,
        updated REAL NOT NULL
    );
    """,
]
_COLUMNS = ("id", "slot", "name", "token_hash", "interval_s", "grace_s", "state", "boot_id", "last_boottime",
            "last_wall", "reboots", "created", "updated")


class CheckError(ValueError):
    """Eingabe ungültig (→ HTTP 422) – kurzer deutscher Text ohne Token. code: Fehlercode der Antwort."""

    def __init__(self, message: str = "", code: str = "PING_INVALID"):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Uhr, Pfad, Token
# ---------------------------------------------------------------------------

def boottime() -> float:
    """Sekunden seit dem Start des Rechners samt Ruhezustand; gilt über Neustarts von ntp-gui hinweg."""
    try:
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    except (AttributeError, OSError):
        return time.monotonic()


def read_boot_id(path: str = "/proc/sys/kernel/random/boot_id") -> str:
    """Kennung dieses Rechnerstarts; leer, wenn nicht lesbar (dann zählt nur die rückwärts gelaufene Uhr)."""
    try:
        with open(path, encoding="ascii") as handle:
            return handle.read(64).strip()
    except (OSError, ValueError):
        return ""


def _path_of(raw: Any) -> str:
    text = _ABSOLUTE_RE.sub("", raw if isinstance(raw, str) else "", count=1)
    return re.split(r"[?#]", text, maxsplit=1)[0]


def is_ping_path(raw: Any) -> bool:
    """Gehört die Anfrage hierher (/ping und alles darunter, ob gültig oder nicht)?"""
    path = _path_of(raw)
    return path == "/ping" or path.startswith(PATH)


def redact(text: Any) -> str:
    """Alles nach /ping/ durch „…“ ersetzen – für Log, Ereignisse, Diagnose und Meldungen."""
    text = _REDACT_RE.sub(lambda m: f"{m.group(1)}{m.group(2) or ''}…", str(text if text is not None else ""))
    # Auch „/ping/ <token>“ oder „/ping/<<token>>“: Leerzeichen, Anführungszeichen und Klammern beenden die Regel oben.
    return _TOKEN_RE.sub("…", text) if "ping" in text.lower() else text


def redact_log(text: Any) -> str:
    """Zugriffsprotokoll: jede Folge in Form eines Tokens ersetzen. Bei einer zerbrochenen Anfragezeile nennt
    http.server nur das Token selbst, ohne /ping davor."""
    return _TOKEN_RE.sub("…", redact(text))


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def alias(slot: int) -> str:
    """Pseudonym eines Eintrags: h1 … h16 – fest je Eintrag, sagt nichts über den Namen."""
    return f"h{slot}"


# ---------------------------------------------------------------------------
# Eingaben prüfen
# ---------------------------------------------------------------------------

def _seconds(value: Any, label: str, low: int, high: int, text: str) -> int:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high
    if not ok or value != int(value):
        raise CheckError(f"{label}: ganze Zahl in Sekunden von {low} bis {high} ({text})")
    return int(value)


def validate(data: Any, existing: dict | None = None) -> dict:
    """Eingabe → {name, interval_s, grace_s}. Fehlende Felder behalten ihren Wert bzw. bekommen den Standard."""
    if not isinstance(data, dict):
        raise CheckError("JSON-Objekt erwartet")
    base = existing or {"name": "", "interval_s": INTERVAL_DEFAULT, "grace_s": GRACE_DEFAULT}
    raw = data.get("name", base["name"])
    name = " ".join(raw.split()) if isinstance(raw, str) else ""
    if not _NAME_RE.fullmatch(name) or any("\ud800" <= char <= "\udfff" for char in name):   # halbe Zeichen aus JSON
        raise CheckError("Name: 1 bis 64 Zeichen, ohne Steuerzeichen")
    return {"name": name,
            "interval_s": _seconds(data.get("interval_s", base["interval_s"]), "Erwartet alle",
                                   INTERVAL_MIN, INTERVAL_MAX, "1 min bis 35 Tage"),
            "grace_s": _seconds(data.get("grace_s", base["grace_s"]), "Nachfrist",
                                GRACE_MIN, GRACE_MAX, "1 min bis 1 Tag")}


# ---------------------------------------------------------------------------
# Zustand
# ---------------------------------------------------------------------------

def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _emit(*args) -> None:
    try:
        import events
        events.emit(*args)
    except Exception:  # noqa: BLE001
        pass


def _forget_known_names() -> None:
    """Der Filter der Meldungen kennt neue Namen sofort, nicht erst nach 10 min."""
    try:
        import notify
        notify._KNOWN["t"] = float("-inf")
    except Exception:  # noqa: BLE001
        pass


class Watcher:
    """Einträge im Arbeitsspeicher. handle() nimmt Signale an, tick() prüft Fristen, schreibt und meldet.

    Sperren immer in der Reihenfolge work → lock. handle() braucht nur lock und wartet nie auf die Datenbank.
    last_boottime ist der Beginn der laufenden Frist: letztes gutes Signal oder Neubeginn nach einem Neustart."""

    def __init__(self, clock: Callable[[], float] = boottime, wall: Callable[[], float] = time.time,
                 boot_id: Callable[[], str] = read_boot_id, emit: Callable[..., None] | None = None) -> None:
        self.clock = clock
        self.wall = wall
        self.boot_id = boot_id
        self.emit = emit if emit is not None else _emit
        self.work = threading.RLock()   # Datenbank, Ereignisse, Verwaltung
        self.lock = threading.Lock()    # Einträge im Arbeitsspeicher
        self.wake = threading.Event()   # Zustandswechsel: nicht bis zum nächsten Takt warten
        self.db: str | None = None      # geladen aus dieser Datei
        self.boot = ""
        self.entries: dict[str, dict] = {}    # id → Eintrag
        self.by_hash: dict[str, dict] = {}    # SHA-256 des Tokens → derselbe Eintrag
        self.queue: list[tuple] = []          # Ereignisse in der Reihenfolge der Zustandswechsel

    # --- Laden ---------------------------------------------------------------
    def load(self) -> None:
        """Einträge lesen und Fristen über den Neustart hinweg fortsetzen. Wirft bei einem Datenbankfehler."""
        with self.work:
            db = store.path()
            if self.db == db:
                return
            store.migrate("pingwatch", _SCHEMA)
            rows = store.query("SELECT " + ", ".join(_COLUMNS) + " FROM ping_checks ORDER BY slot")
            boot = self.boot_id()
            with self.lock:
                self.boot = boot
                self.entries, self.by_hash = {}, {}
                now = self.clock()
                for row in rows:
                    entry = self._entry(dict(zip(_COLUMNS, row)))
                    self._add(entry)
                    self._resume(entry, now)
                self.db = db

    @staticmethod
    def _entry(row: dict) -> dict:
        return {**row, "changed": float("-inf"), "saved": float("-inf"), "pending": None, "dirty": False,
                "urgent": False}

    def _add(self, entry: dict) -> None:
        self.entries[entry["id"]] = entry
        self.by_hash[entry["token_hash"]] = entry

    def _resume(self, entry: dict, now: float) -> None:
        """Nach einem Neustart von ntp-gui oder des Rechners (unter lock)."""
        if entry["state"] not in STATES:
            entry["state"] = "waiting"
        if not _number(entry["last_boottime"]):
            entry["last_boottime"] = now
        known = bool(self.boot and entry["boot_id"])
        if (known and self.boot != entry["boot_id"]) or now < entry["last_boottime"]:
            entry.update(boot_id=self.boot, last_boottime=now, dirty=True, urgent=True)
            if entry["state"] in OPEN_STATES:
                return   # schon gemeldet: Der Vorfall endet erst mit einem Signal
            entry["reboots"] += 1
            if entry["reboots"] >= REBOOT_LIMIT:
                # Sonst bliebe ein Rechner, der öfter neu startet als die Frist lang ist, für immer stumm.
                self._change(entry, "late", now)
            else:
                entry["state"] = "waiting"
        elif entry["state"] not in OPEN_STATES and now >= self._deadline(entry):
            if entry["state"] == "unclear":
                self._change(entry, "late", now)   # die zusätzliche Frist gibt es nur einmal
            else:
                entry.update(state="unclear", last_boottime=now, dirty=True, urgent=True)

    # --- Zustandswechsel (unter lock) ------------------------------------------
    @staticmethod
    def _deadline(entry: dict) -> float:
        return entry["last_boottime"] + entry["interval_s"] + entry["grace_s"]

    def _change(self, entry: dict, state: str, now: float) -> None:
        was_open = entry["state"] in OPEN_STATES
        entry.update(state=state, changed=now, pending=None, dirty=True, urgent=True)
        name = f"Lebenszeichen {alias(entry['slot'])}"
        # Je Vorfall ein Alarm: Ein Fehler nach „fehlt“ ändert die Anzeige, meldet aber nicht noch einmal.
        if state in OPEN_STATES and not was_open:
            self._queue(entry, "warn", f"{name} fehlt" if state == "late" else f"{name} meldet Fehler", False)
        elif state == "ok" and was_open:
            self._queue(entry, "info", f"{name} wieder da", True)
        self.wake.set()

    def _queue(self, entry: dict, level: str, title: str, resolves: bool, **extra) -> None:
        self.queue.append(("heartbeat", level, title,
                           {"subject": alias(entry["slot"]), "resolves": resolves, **extra}, "pingwatch"))

    # --- Anfrage ---------------------------------------------------------------
    def handle(self, raw_path: Any, locked: bool = False) -> tuple[int, bytes]:
        """Antwort auf eine Anfrage unter /ping: (200, ok) oder für alles andere dieselbe 404.
        locked: Zugang gesperrt – dann gilt kein Token."""
        match = None if locked else _PATH_RE.fullmatch(_path_of(raw_path))
        if match and self._signal(_hash(match.group(1)), bool(match.group(2))):
            return 200, b"ok\n"
        return 404, b"not found\n"

    def _signal(self, token_hash: str, fail: bool) -> bool:
        with self.lock:
            entry = self.by_hash.get(token_hash)
            if entry is None:
                return False
            now = self.clock()
            if not fail:
                entry.update(last_boottime=now, last_wall=self.wall(), reboots=0, dirty=True)
            target = "failed" if fail else "ok"
            if entry["state"] == target:
                entry["pending"] = None
            elif now - entry["changed"] < CHANGE_GAP:
                entry["pending"] = target   # nicht verwerfen: tick() holt den letzten Stand nach
            else:
                self._change(entry, target, now)
            return True

    # --- Takt --------------------------------------------------------------------
    def tick(self, final: bool = False) -> None:
        """Fristen prüfen, aufgeschobene Wechsel nachholen, melden und speichern. final: alles, ohne Schreibpause."""
        with self.work:
            with self.lock:
                now = self.clock()
                for entry in self.entries.values():
                    if entry["pending"] and (final or now - entry["changed"] >= CHANGE_GAP):
                        self._change(entry, entry["pending"], now)
                    if entry["state"] not in OPEN_STATES and now >= self._deadline(entry):
                        self._change(entry, "late", now)
                queue, self.queue = self.queue, []
                rows = [self._snapshot(entry, now) for entry in self.entries.values()
                        if entry["dirty"] and (final or entry["urgent"] or now - entry["saved"] >= WRITE_GAP)]
            # Erst melden, dann speichern: Bei einem Absturz dazwischen lieber doppelt melden als gar nicht.
            for event in queue:
                self.emit(*event)
            if rows:
                self._save(rows)

    @staticmethod
    def _snapshot(entry: dict, now: float) -> tuple:
        entry.update(dirty=False, urgent=False, saved=now)
        return (entry["state"], entry["boot_id"], entry["last_boottime"], entry["last_wall"], entry["reboots"],
                entry["id"])

    def _save(self, rows: list[tuple]) -> None:
        try:
            with store.transaction() as conn:
                conn.executemany("UPDATE ping_checks SET state=?, boot_id=?, last_boottime=?, last_wall=?, reboots=? "
                                 "WHERE id=?", rows)
        except Exception as exc:  # noqa: BLE001 – die Überwachung läuft im Speicher weiter
            print(f"[web] Lebenszeichen: Zustand nicht gespeichert ({type(exc).__name__})", flush=True)
            with self.lock:
                for row in rows:
                    if row[-1] in self.entries:
                        self.entries[row[-1]]["dirty"] = True   # nächster Versuch nach WRITE_GAP

    def flush(self) -> None:
        """Beim Beenden: alles sichern. Wartet höchstens FLUSH_WAIT auf einen laufenden Takt."""
        if self.db is None or not self.work.acquire(timeout=FLUSH_WAIT):
            return
        try:
            self.tick(final=True)
        finally:
            self.work.release()

    # --- Verwaltung ----------------------------------------------------------------
    def save(self, data: Any) -> dict:
        """Anlegen (ohne id) oder ändern (mit id). Nur die Antwort auf das Anlegen enthält token und path."""
        if not isinstance(data, dict):
            raise CheckError("JSON-Objekt erwartet")
        with self.work:
            self.load()
            if data.get("id") not in (None, ""):
                return self._update(self._get(data["id"]), data)
            clean = validate(data)
            used = {entry["slot"] for entry in self.entries.values()}
            slot = next((n for n in range(1, MAX_CHECKS + 1) if n not in used), None)
            if slot is None:
                raise CheckError(f"Höchstens {MAX_CHECKS} Lebenszeichen")
            token = secrets.token_hex(16)
            stamp = self.wall()
            entry = self._entry({"id": secrets.token_hex(5), "slot": slot, **clean, "token_hash": _hash(token),
                                 "state": "waiting", "boot_id": self.boot, "last_boottime": self.clock(),
                                 "last_wall": None, "reboots": 0, "created": stamp, "updated": stamp})
            with store.transaction() as conn:
                conn.execute(f"INSERT INTO ping_checks({', '.join(_COLUMNS)}) "
                             f"VALUES ({', '.join('?' * len(_COLUMNS))})", [entry[c] for c in _COLUMNS])
            with self.lock:
                self._add(entry)
            self._note("Eintrag angelegt", entry)
            return {**self._public(entry), "token": token, "path": PATH + token}

    def _get(self, entry_id: Any) -> dict:
        entry = self.entries.get(entry_id) if isinstance(entry_id, str) and _ID_RE.fullmatch(entry_id) else None
        if entry is None:
            raise CheckError("Diesen Eintrag gibt es nicht (mehr)", code="NOT_FOUND")
        return entry

    def _update(self, entry: dict, data: dict) -> dict:
        clean = validate(data, entry)
        stamp = self.wall()
        with store.transaction() as conn:
            conn.execute("UPDATE ping_checks SET name=?, interval_s=?, grace_s=?, updated=? WHERE id=?",
                         (clean["name"], clean["interval_s"], clean["grace_s"], stamp, entry["id"]))
        with self.lock:
            now = self.clock()
            running = now < self._deadline(entry)
            entry.update(clean, updated=stamp)
            if running and now >= self._deadline(entry):
                # Kürzere Frist wäre schon vorbei: neu beginnen statt sofort zu alarmieren.
                entry.update(last_boottime=now, dirty=True, urgent=True)
        self._note("Eintrag geändert", entry)
        return self._public(entry)

    def new_token(self, entry_id: Any) -> dict:
        """„Neue Adresse erzeugen“: Die alte gilt ab sofort nicht mehr. Zustand und Frist bleiben."""
        with self.work:
            self.load()
            entry = self._get(entry_id)
            token = secrets.token_hex(16)
            stamp = self.wall()
            with store.transaction() as conn:
                conn.execute("UPDATE ping_checks SET token_hash=?, updated=? WHERE id=?",
                             (_hash(token), stamp, entry["id"]))
            with self.lock:
                self.by_hash.pop(entry["token_hash"], None)
                entry.update(token_hash=_hash(token), updated=stamp)
                self.by_hash[entry["token_hash"]] = entry
            self._note("Neue Adresse erzeugt", entry)
            return {**self._public(entry), "token": token, "path": PATH + token}

    def delete(self, entry_id: Any) -> bool:
        with self.work:
            self.load()
            try:
                entry = self._get(entry_id)
            except CheckError:
                return False
            store.execute("DELETE FROM ping_checks WHERE id=?", (entry["id"],))
            with self.lock:
                self.entries.pop(entry["id"], None)
                self.by_hash.pop(entry["token_hash"], None)
                if entry["state"] in OPEN_STATES:
                    # Sonst erbte der nächste Eintrag auf diesem Platz die offene Meldung.
                    self._queue(entry, "info", f"Meldung zum Lebenszeichen {alias(entry['slot'])} beendet – "
                                               "Eintrag entfernt", True, notify=False)
            self.tick()   # noch offene Ereignisse vor einem neuen Eintrag auf demselben Platz melden
            self._note("Eintrag entfernt", entry)
            return True

    def _note(self, what: str, entry: dict) -> None:
        name = alias(entry["slot"])
        self.emit("settings", "info", f"Lebenszeichen: {what}: {name}", {"ping": name})
        _forget_known_names()

    # --- Lesen -------------------------------------------------------------------
    def _view(self, entry: dict) -> dict:
        """Eintrag für die Oberfläche (unter lock)."""
        left = None if entry["state"] in OPEN_STATES else max(0, round(self._deadline(entry) - self.clock()))
        return {"id": entry["id"], "alias": alias(entry["slot"]), "name": entry["name"],
                "interval_s": entry["interval_s"], "grace_s": entry["grace_s"], "state": entry["state"],
                "last_seen": entry["last_wall"], "due_in_s": left, "created": entry["created"],
                "updated": entry["updated"]}

    def _public(self, entry: dict) -> dict:
        with self.lock:
            return self._view(entry)

    def overview(self) -> list[dict]:
        """Alle Einträge für die Oberfläche – nie mit Token oder dessen Prüfwert."""
        # Geladen: ohne work. Wer dabei store.lock hält, während tick() auf die Datenbank wartet, hinge sonst fest.
        if self.db != store.path():
            self.load()
        with self.lock:
            return [self._view(entry) for entry in sorted(self.entries.values(), key=lambda e: e["slot"])]

    def empty(self) -> bool:
        with self.lock:
            return self.db is not None and not self.entries and not self.queue


# ---------------------------------------------------------------------------
# Thread: läuft nur, solange es mindestens einen Eintrag gibt
# ---------------------------------------------------------------------------

WATCHER: Watcher | None = None
_THREAD: threading.Thread | None = None
_START_LOCK = threading.Lock()
_STOP = threading.Event()
_UNREADABLE_LOG_EVERY = 600.0   # höchstens eine Logzeile je 10 min, solange die Einträge nicht lesbar sind


def watcher() -> Watcher:
    global WATCHER
    with _START_LOCK:
        if WATCHER is None:
            WATCHER = Watcher()
        return WATCHER


def _run(watch: Watcher, stop: threading.Event) -> None:
    global _THREAD
    logged = float("-inf")
    while not stop.is_set():
        with _START_LOCK:
            # Unter der Sperre prüfen: ensure_running() wartet, bis hier entschieden ist.
            if watch.empty():
                if _THREAD is threading.current_thread():
                    _THREAD = None
                return
        watch.wake.clear()
        try:
            watch.load()
            watch.tick()
        except Exception as exc:  # noqa: BLE001 – nie den Thread verlieren
            if time.monotonic() - logged >= _UNREADABLE_LOG_EVERY:
                logged = time.monotonic()
                print(f"[web] Lebenszeichen: {type(exc).__name__} – neuer Versuch im nächsten Takt", flush=True)
        watch.wake.wait(TICK)


def ensure_running() -> bool:
    """Startet den Thread, wenn es Einträge gibt oder sie sich noch nicht lesen ließen. True = läuft."""
    global _THREAD
    watch = watcher()
    with _START_LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return True
        if watch.empty():
            return False
        _THREAD = threading.Thread(target=_run, args=(watch, _STOP), daemon=True, name="pingwatch")
        _THREAD.start()
        return True


def running() -> bool:
    return _THREAD is not None and _THREAD.is_alive()


def start() -> bool:
    """Beim Start des Servers, bevor er Anfragen annimmt: Einträge laden, Thread nur mit Eintrag."""
    try:
        watcher().load()
    except Exception as exc:  # noqa: BLE001 – der Thread versucht es weiter
        print(f"[web] Lebenszeichen: Einträge nicht lesbar ({type(exc).__name__})", flush=True)
    return ensure_running()


def flush() -> None:
    """Beim Beenden aufrufen."""
    if WATCHER is not None:
        WATCHER.flush()


# ---------------------------------------------------------------------------
# API und Diagnose
# ---------------------------------------------------------------------------

def handle(raw_path: Any, locked: bool = False) -> tuple[int, bytes]:
    """Anfrage unter /ping beantworten: (Status, Text) – ohne Datenbank, ohne Hinweis auf den Grund einer 404."""
    return watcher().handle(raw_path, locked)


def save_check(data: Any) -> dict:
    saved = watcher().save(data)
    ensure_running()
    return saved


def new_token(entry_id: Any) -> dict:
    return watcher().new_token(entry_id)


def delete_check(entry_id: Any) -> bool:
    return watcher().delete(entry_id)


def api_payload() -> dict:
    """GET /api/pings: Einträge ohne Token, dazu Grenzen und Standardwerte."""
    return {"pings": watcher().overview(), "running": running(),
            "limits": {"pings": MAX_CHECKS, "interval_s": [INTERVAL_MIN, INTERVAL_MAX],
                       "grace_s": [GRACE_MIN, GRACE_MAX]},
            "defaults": {"interval_s": INTERVAL_DEFAULT, "grace_s": GRACE_DEFAULT}}


def count() -> int:
    return len(watcher().overview())


def names() -> list[str]:
    """Selbst vergebene Namen – der Filter ersetzt sie in Diagnose und Meldungen."""
    return sorted({entry["name"] for entry in watcher().overview()})


def diagnose() -> dict:
    """Für das Diagnosepaket: nur Anzahl und Zustände, keine Namen und Zeiten."""
    states = [entry["state"] for entry in watcher().overview()]
    return {"count": len(states), "states": {state: states.count(state) for state in STATES if state in states}}
