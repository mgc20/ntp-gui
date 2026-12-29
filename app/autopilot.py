"""Autopilot (1.21): zeigt, was ntp-gui von selbst tut, und schlägt kleine Verbesserungen vor.

Stufen (Einstellung autopilot_mode): „off“, „suggest“ (Standard) und „auto“. „off“ schaltet nur die Regeln hier ab, die
vorhandenen Automatiken (GPS-Kalibrierung, Sicherung …) behalten ihre eigenen Schalter.

Regeln:
  backup_nightly  Nächtliche Sicherung einschalten. Darf er selbst.
  source_observe  Eine dauerhaft falsche Netzquelle nur beobachten (noselect). Darf er selbst.
  nts_cert        NTS-Server ohne Zertifikat. Nur ein Hinweis mit Link, hier geschieht nie etwas.

Grenzen:
  * Geschrieben werden nur „backup_nightly“ und das Feld „noselect“ vorhandener Einträge in „ntp_sources“ (_write). Nichts
    sonst, in keiner Stufe: keine Passwörter, kein Zugriff, keine Netze, keine neuen Verbindungen, keine Updates.
  * Einen eigenen Schritt kündigt er 24 h vorher an, und es ist nie mehr als einer angekündigt – so bleibt es bei höchstens
    einem in 24 h. Der Neustart von chronyd geht über restartctl mit dessen Tagesgrenze.
  * Werte aus der Umgebung überschreibt er nie, auch nicht per Knopf.
  * Unmittelbar vor dem Schreiben prüft er alle Bedingungen neu. Rückgängig setzt nur das eine Feld zurück.
  * Was ein Mensch ändert, gilt: note_manual() vergleicht mit der zuletzt gemerkten Lage. Danach lässt er den Wert 180 Tage
    in Ruhe und schlägt ihn dann nur noch vor.

Zeit: Fristen stehen als Wanduhr in der Datenbank und zählen nur, wenn chrony die Uhr für gestellt hält. Innerhalb eines
Laufs muss die Ankündigungsfrist zusätzlich auf der monotonen Uhr vergangen sein; springt die Wanduhr, setzt die Prüfung
einmal aus. Wer bei ungestellter Uhr ablehnt, bekommt die volle Frist: Sie beginnt erst mit der gestellten Uhr.

Datenschutz: Ereignisse nennen keine Quelle, das Diagnosepaket bekommt nur Stufe, Regel, Zustand und Zeitpunkt. Die Tabellen
stehen nicht in der Sicherung – sie beschreiben dieses Gerät.
"""

from __future__ import annotations

import ipaddress
import json
import os
import threading
import time
from typing import Any, Callable
from urllib.parse import urlsplit

import settings
import store

HOUR, DAY = 3600.0, 86400.0
MODES = ("off", "suggest", "auto")
RULES = ("backup_nightly", "source_observe", "nts_cert")
SELF_RULES = ("backup_nightly", "source_observe")   # nur diese erledigt er selbst, in dieser Reihenfolge
WRITABLE = ("backup_nightly", "ntp_sources")        # mehr ändert dieses Modul nie, siehe _write
ACTIVE = ("open", "scheduled", "applying")

CHECK_SECONDS = HOUR
FIRST_CHECK = 120.0
NOTICE = DAY                    # so lange vorher angekündigt
MIN_UPTIME = HOUR               # vorher keine eigenen Schritte
DISMISS_DAYS, MANUAL_DAYS, QUIET_DAYS, FAILED_DAYS = 90, 180, 7, 1
MAX_OBSERVED = 2                # so viele Quellen hat der Autopilot höchstens gleichzeitig abgewählt
MIN_FREE = 1 << 30              # 1 GiB
BACKUPS_KEPT = 7
PROPOSE_PCT, EXPIRE_PCT = 50.0, 40.0
MIN_COVERAGE = 80.0
WEEK_HOURS = 168                # die Quelle muss selbst so lange dabei sein, nicht erst seit gestern
WITNESSES, MAX_GRADE = 3, 2
JUMP = 600.0                    # s – so weit darf die Wanduhr zwischen zwei Prüfungen von der monotonen abweichen
KEEP_ROWS, KEEP_DAYS = 200, 365
LOG_ROWS = 50
INVENTORY_TTL = 10.0

_SCHEMA = ["""
    CREATE TABLE IF NOT EXISTS autopilot_steps (
        id INTEGER PRIMARY KEY AUTOINCREMENT, rule TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '', state TEXT NOT NULL,
        created REAL NOT NULL, due REAL, changed REAL NOT NULL, actor TEXT, before TEXT, after TEXT, facts TEXT, reason TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS autopilot_steps_active ON autopilot_steps(rule, subject)
        WHERE state IN ('open', 'scheduled', 'applying');
    CREATE TABLE IF NOT EXISTS autopilot_state (key TEXT PRIMARY KEY, value TEXT);
"""]
_COLUMNS = ("id", "rule", "subject", "state", "created", "due", "changed", "actor", "before", "after", "facts", "reason")


class Conflict(ValueError):
    """Geht gerade nicht (409). reason: feste Kennung."""

    def __init__(self, reason: str) -> None:
        super().__init__(TEXTS.get(reason, "Das geht gerade nicht."))
        self.reason = reason


TEXTS = {
    "env": "Der Wert steht in der Compose-Datei. Ändere ihn dort.",
    "guard": "Gerade passen die Bedingungen nicht. Es wurde nichts geändert.",
    "changed": "Der Wert wurde inzwischen geändert.",
    "gone": "Diesen Vorschlag gibt es nicht mehr.",
    "rule": "Das erledigt der Autopilot nicht selbst.",
    "readonly": "Einstellungen sind gesperrt (WEB_READONLY).",
}


# ---------------------------------------------------------------------------------------------------------
# Quellen: Einträge, Zuordnung, Bewertung
# ---------------------------------------------------------------------------------------------------------

def _norm(value: Any) -> str:
    """Name oder Adresse zum Vergleichen: klein, ohne Punkt am Ende, IPv4 in IPv6 als IPv4."""
    text = str(value or "").strip().strip("[]").rstrip(".").lower()
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return text
    return str(getattr(address, "ipv4_mapped", None) or address)


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def subject_of(entry: dict) -> str:
    return f"{entry['type']}|{entry['host'].lower()}"


def _options(entry: dict, cfg: dict) -> list[str]:
    import confgen
    return confgen.source_options(entry, cfg)


def noselect_map(cfg: dict) -> dict[str, bool]:
    """Je Eintrag: Steht „noselect“ in den wirksamen Optionen?"""
    return {subject_of(s): "noselect" in _options(s, cfg) for s in cfg.get("ntp_sources") or []}


def noselect_running(cfg: dict) -> bool | None:
    """Enthält die laufende chrony.conf dieselben noselect-Einträge wie die Einstellungen? None = nicht prüfbar."""
    import confgen
    if os.path.isfile(confgen.CUSTOM_CHRONY):
        return None
    try:
        with open(confgen.CHRONY_CONF, encoding="utf-8", errors="replace") as handle:
            lines = [line.split() for line in handle]
    except OSError:
        return None
    running = {f"{w[0]}|{w[1].lower()}" for w in lines
               if len(w) > 2 and w[0] in settings.SOURCE_TYPES and "noselect" in w[2:]}
    return running == {subject for subject, on in noselect_map(cfg).items() if on}


def _tokens(row: dict) -> tuple[set[str], str]:
    """Adressen und Name einer Zeile aus der Bewertung oder aus chrony.detailed_sources()."""
    return {_norm(a) for a in [row.get("name"), *(row.get("addresses") or [])] if a}, _norm(row.get("hostname"))


def _entries_of(row: dict, entries: list[dict]) -> list[int]:
    """Welche Einträge meint diese Zeile? Mehr als einer oder keiner: unklar."""
    addresses, name = _tokens(row)
    return [i for i, entry in enumerate(entries)
            if (host := _norm(entry["host"])) and (host in addresses if _is_ip(host) else host == name)]


def _by_entry(rows: Any, entries: list[dict]) -> dict[int, list[dict]]:
    """Eintrag → seine Zeilen, nur eindeutige (Netzquellen)."""
    out: dict[int, list[dict]] = {}
    for row in rows or []:
        if not isinstance(row, dict) or row.get("kind") == "refclock" or row.get("mode") == "#":
            continue
        found = _entries_of(row, entries)
        if len(found) == 1:
            out.setdefault(found[0], []).append(row)
    return out


def _reachable(row: dict) -> bool:
    """Antwortet jetzt und widerspricht nicht."""
    return isinstance(row.get("reach"), int) and row["reach"] > 0 and row.get("state") not in ("?", "x")


def judge_sources(cfg: dict, week: Any, day: Any, live: Any, own: set[str] | None) -> dict[str, dict] | None:
    """Regel source_observe: je Eintrag vom Typ server {"propose", "expire", "pct", "count"}. None: keine Aussage (noch keine
    Bewertung). propose: alle Bedingungen gelten jetzt. expire: ein offener Vorschlag ist hinfällig („quiet“: danach Ruhe).
    own: Namen und Adressen der eigenen Server – sie können gemeinsam falsch gehen und zählen nirgends als Zeugen; None:
    unbekannt, dann gibt es keinen Vorschlag."""
    if not isinstance(week, dict) or week.get("status") != "ok":
        return None
    import netgps
    entries = list(cfg.get("ntp_sources") or [])
    options = [_options(e, cfg) for e in entries]
    weekly, daily = _by_entry(week.get("sources"), entries), _by_entry((day or {}).get("sources"), entries)
    current = _by_entry(live, entries)
    covered = (week.get("coverage_pct") or 0) >= MIN_COVERAGE

    def foreign(i: int) -> bool:
        """Kein eigener Server und zählt mit."""
        if own is None or entries[i]["type"] == "peer" or "noselect" in options[i]:
            return False
        known = {_norm(entries[i]["host"])}
        for row in [*weekly.get(i, []), *current.get(i, [])]:
            addresses, name = _tokens(row)
            known |= addresses | {name}
        return not known & own

    good, left = {}, 0
    for i in range(len(entries)):
        if foreign(i):
            now = [r for r in current.get(i, []) if _reachable(r)]
            left_here = len(now)
            alive = set().union(*(_tokens(r)[0] for r in now)) if now else set()
            good[i] = [r for r in weekly.get(i, []) if r.get("enough_data") and (r.get("grade") or 9) <= MAX_GRADE
                       and _tokens(r)[0] & alive]
            left += left_here
    need = max(WITNESSES, int(cfg.get("ntp_minsources") or 1) + 1)
    nts = {i for i in range(len(entries)) if "nts" in options[i] and "noselect" not in options[i]}
    gps = netgps.addresses(cfg)     # über ein GPS im Netz entscheidet der Mensch auf seiner Karte
    out = {}
    for i, entry in enumerate(entries):
        subject = subject_of(entry)
        if entry["type"] != "server" or {"noselect", "prefer", "trust", "require"} & set(options[i]) or _norm(entry["host"]) in gps:
            out[subject] = {"propose": False, "expire": True}
            continue
        rows, today = weekly.get(i, []), daily.get(i, [])
        row = rows[0] if len(rows) == 1 else None
        pct = row.get("falseticker_pct") if row and row.get("enough_data") else None
        if row is None or pct is None:
            out[subject] = {"propose": False, "expire": covered and not rows}
            continue
        witnesses = {j: found for j, found in good.items() if j != i and found}
        count = sum(len(found) for found in witnesses.values())
        spread = len(witnesses) >= 2 or any(entries[j]["type"] == "pool" for j in witnesses)
        rest = left - (sum(1 for r in current.get(i, []) if _reachable(r)) if i in good else 0)
        propose = bool(
            covered and pct > PROPOSE_PCT and (row.get("hours") or 0) >= WEEK_HOURS * MIN_COVERAGE / 100
            and len(today) == 1 and today[0].get("enough_data") and (today[0].get("falseticker_pct") or 0) > PROPOSE_PCT
            and current.get(i) and count >= WITNESSES and spread and rest >= need and nts != {i})
        out[subject] = {"propose": propose, "expire": covered and pct < EXPIRE_PCT, "quiet": True,
                        "pct": round(pct), "count": count}
    return out


def own_servers(cfg: dict) -> set[str] | None:
    """Namen und Adressen der eigenen Server („Meine Server“, „Gemeinsame Zeit“, GPS im Netz); None, wenn sie nicht lesbar
    sind."""
    try:
        import netgps
        import peers
        rows = peers.list_raw()
        found = {_norm(a) for a in cfg.get("shared_time_servers") or []} | netgps.addresses(cfg)
        for row in rows:
            found |= {_norm(row.get("ntp_address")), _norm(urlsplit(str(row.get("url") or "")).hostname)}
        if rows:
            found |= {_norm(entry.get("address")) for entry in peers.partner_entries()}
        return found - {""}
    except Exception:  # noqa: BLE001 – ohne Auskunft gibt es keine Zeugen
        return None


# ---------------------------------------------------------------------------------------------------------
# Autopilot
# ---------------------------------------------------------------------------------------------------------

def _clock() -> bool | None:
    import events
    return events.clock_state()


def _emit(level: str, title: str, data: dict) -> None:
    import events
    events.emit("autopilot", level, title, data, source="autopilot")


def _live() -> list[dict]:
    import chrony
    return chrony.detailed_sources()


def _readonly() -> bool:
    return os.environ.get("WEB_READONLY", "").strip().lower() in {"1", "true", "yes", "on"}


def _request_restart() -> Any:
    import restartctl
    return restartctl.COORD.request("autopilot", "chronyd")


def _cancel_restart() -> Any:
    import restartctl
    return restartctl.cancel("autopilot")


def _disk() -> dict:
    import diskwatch
    return diskwatch.WATCH.snapshot()


def _source_guard(cfg: dict, now: float) -> str | None:
    """Was gegen das Abwählen einer Quelle spricht, solange es gilt (feste Kennung). Fragt chronyd nicht."""
    import confgen
    import gnssguard
    import holdover
    import sharedtime
    if os.path.isfile(confgen.CUSTOM_CHRONY):
        return "custom"
    if sharedtime.place(cfg) is not None:
        return "shared"
    if cfg.get("local_orphan"):
        return "orphan"
    if holdover.TEST.running():
        return "holdover"
    ended = (holdover.TEST.last_result() or {}).get("ended")
    if isinstance(ended, (int, float)) and now - ended < DAY:
        return "holdover"
    if cfg.get("gps_enable"):
        status = gnssguard.GUARD.status(cfg)
        if status.get("stage") != "ok" or (status.get("lock") or {}).get("locked"):
            return "gnss"
    return None


TITLES = {
    ("open", "backup_nightly"): "Autopilot: Vorschlag, die nächtliche Sicherung einzuschalten",
    ("open", "source_observe"): "Autopilot: Vorschlag, eine Quelle nur noch zu beobachten",
    ("open", "nts_cert"): "Autopilot: Dem NTS-Server fehlt ein Zertifikat",
    ("scheduled", "backup_nightly"): "Autopilot: Die nächtliche Sicherung wird in einem Tag eingeschaltet",
    ("scheduled", "source_observe"): "Autopilot: Eine Quelle zählt in einem Tag nicht mehr mit",
    ("done", "backup_nightly"): "Autopilot: Nächtliche Sicherung eingeschaltet",
    ("done", "source_observe"): "Autopilot: Eine Quelle zählt nicht mehr mit",
    ("undone", "backup_nightly"): "Autopilot: Nächtliche Sicherung wieder ausgeschaltet",
    ("undone", "source_observe"): "Autopilot: Eine Quelle zählt wieder mit",
    ("failed", "backup_nightly"): "Autopilot: Nächtliche Sicherung ließ sich nicht einschalten",
    ("failed", "source_observe"): "Autopilot: Eine Quelle ließ sich nicht abwählen",
}


class Autopilot:
    def __init__(self, wall: Callable[[], float] = time.time, mono: Callable[[], float] = time.monotonic,
                 clock: Callable[[], bool | None] = _clock, emit: Callable[[str, str, dict], Any] = _emit,
                 live: Callable[[], list[dict]] = _live, readonly: Callable[[], bool] = _readonly,
                 request: Callable[[], Any] = _request_restart, cancel: Callable[[], Any] = _cancel_restart,
                 disk: Callable[[], dict] = _disk, guard: Callable[[dict, float], str | None] = _source_guard) -> None:
        self.lock = threading.RLock()
        self.wall, self.mono, self.clock, self.live = wall, mono, clock, live
        self.readonly, self.request, self.cancel, self.disk, self.guard = readonly, request, cancel, disk, guard
        self._emit_fn = emit
        self.history: Any = None
        self.reload: Callable[[], bool] = lambda: False
        self.check_shared: Callable[[dict], Any] = lambda changes: None
        self.check_chrony: Callable[[dict], Any] = lambda changes: None
        self.started = mono()
        self.wake = threading.Event()
        self._mono_due: dict[int, float] = {}
        self._drift: float | None = None
        self._ready: str | None = None
        self._inventory: tuple[float, list[dict]] | None = None

    def configure(self, history: Any, reload: Callable[[], bool], check_shared: Callable[[dict], Any],
                  check_chrony: Callable[[dict], Any]) -> None:
        """server.py: Verlauf, sofortiger Neustart (nur nach einem Klick) und dieselben Prüfungen wie beim Speichern."""
        self.history, self.reload, self.check_shared, self.check_chrony = history, reload, check_shared, check_chrony

    # --- Speicher ----------------------------------------------------------------------------------
    def _db(self) -> None:
        if self._ready != store.path():
            store.migrate("autopilot", _SCHEMA)
            self._ready = store.path()

    def _steps(self, where: str = "1", params: tuple = (), tail: str = "") -> list[dict]:
        self._db()
        out = []
        for row in store.query(f"SELECT {', '.join(_COLUMNS)} FROM autopilot_steps WHERE {where} ORDER BY id {tail}", params):
            step = dict(zip(_COLUMNS, row))
            for key in ("before", "after", "facts"):
                try:
                    step[key] = json.loads(step[key]) if step[key] else None
                except ValueError:
                    step[key] = None
            step["facts"] = step["facts"] if isinstance(step["facts"], dict) else {}
            out.append(step)
        return out

    def _active(self, *states: str) -> list[dict]:
        states = states or ACTIVE
        return self._steps(f"state IN ({','.join('?' * len(states))})", states)

    def _set(self, step: dict, **fields: Any) -> None:
        """Felder eines Schritts ändern; ein neuer Zustand bekommt den jetzigen Zeitpunkt."""
        if "state" in fields and fields["state"] != step["state"]:
            fields["changed"] = self.wall()
        step.update(fields)
        raw = {k: json.dumps(v, ensure_ascii=False) if k in ("before", "after", "facts") and v is not None else v
               for k, v in fields.items()}
        store.execute(f"UPDATE autopilot_steps SET {', '.join(f'{k} = ?' for k in raw)} WHERE id = ?", (*raw.values(), step["id"]))
        if step["state"] not in ("scheduled",):
            self._mono_due.pop(step["id"], None)

    def _get(self, key: str) -> Any:
        self._db()
        rows = store.query("SELECT value FROM autopilot_state WHERE key = ?", (key,))
        try:
            return json.loads(rows[0][0]) if rows else None
        except (TypeError, ValueError):
            return None

    def _put(self, key: str, value: Any) -> None:
        self._db()
        if value is None:
            store.execute("DELETE FROM autopilot_state WHERE key = ?", (key,))
        else:
            store.execute("INSERT INTO autopilot_state(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET "
                          "value = excluded.value", (key, json.dumps(value, ensure_ascii=False)))

    def _event(self, state: str, step: dict, level: str = "info", **data: Any) -> None:
        """Ereignis ohne Namen der Quelle."""
        try:
            self._emit_fn(level, TITLES[(state, step["rule"])], {"rule": step["rule"], "state": state, "resolves": False, **data})
        except Exception:  # noqa: BLE001 – Ereignisse sind nie kritisch
            pass

    # --- Sperren -----------------------------------------------------------------------------------
    def _lock_subject(self, step_or_key: Any, days: int, suggest_only: bool = False) -> None:
        """Ruhe für Regel und Gegenstand. Ohne gestellte Uhr beginnt die Frist erst mit ihr (set = None)."""
        key = step_or_key if isinstance(step_or_key, str) else f"lock:{step_or_key['rule']}:{step_or_key['subject']}"
        old = self._get(key) or {}
        self._put(key, {"set": self.wall() if self.clock() is True else None, "days": days,
                        "suggest_only": suggest_only or old.get("suggest_only") is True})

    def _locked(self, rule: str, subject: str, now: float) -> bool:
        lock = self._get(f"lock:{rule}:{subject}")
        if not isinstance(lock, dict):
            return False
        start = lock.get("set")
        if not isinstance(start, (int, float)) or start > now + DAY:   # bei falscher Uhr gesetzt: ab jetzt
            lock["set"] = start = now
            self._put(f"lock:{rule}:{subject}", lock)
        return now < start + float(lock.get("days") or 0) * DAY

    def _suggest_only(self, step: dict) -> bool:
        return (self._get(f"lock:{step['rule']}:{step['subject']}") or {}).get("suggest_only") is True

    # --- Lage --------------------------------------------------------------------------------------
    @staticmethod
    def _situation(cfg: dict) -> dict:
        return {"backup_nightly": bool(cfg.get("backup_nightly")), "noselect": noselect_map(cfg)}

    def _remember(self, step: dict, value: bool) -> None:
        """Nach einem eigenen Schritt nur diesen einen Wert merken, damit er nicht als Handänderung gilt."""
        seen = self._get("seen")
        if isinstance(seen, dict):
            if step["rule"] == "backup_nightly":
                seen["backup_nightly"] = value
            else:
                seen.setdefault("noselect", {})[step["subject"]] = value
            self._put("seen", seen)

    def note_manual(self) -> None:
        """Hat ein Mensch einen der beiden Werte geändert? Nach jedem Speichern und zu Beginn jeder Prüfung."""
        with self.lock:
            self._settle()
            if settings.load_error():
                return                  # die Standardwerte sind dann keine Änderung
            self._inventory = None      # Schalter der Automatiken können sich mit geändert haben
            cfg = settings.values()
            now, seen = self._situation(cfg), self._get("seen")
            if not isinstance(seen, dict):
                if not now["backup_nightly"] and self._switched_off_before():
                    self._put("manual:backup_nightly", True)
                self._put("seen", now)
            elif seen != now:
                if seen.get("backup_nightly") != now["backup_nightly"]:
                    self._put("manual:backup_nightly", None if now["backup_nightly"] else True)
                    self._supersede("backup_nightly", "")
                before = seen.get("noselect") or {}
                for subject in {*before, *now["noselect"]}:
                    # Einen Server einzutragen sagt nichts über „nur beobachten“; einen beobachteten zu löschen schon.
                    if subject in before and before[subject] != now["noselect"].get(subject, False):
                        self._lock_subject(f"lock:source_observe:{subject}", MANUAL_DAYS, suggest_only=True)
                        self._supersede("source_observe", subject)
                self._put("seen", now)
            self._sync_mode(cfg)

    def _switched_off_before(self) -> bool:
        """Vor 1.21 von Hand ausgeschaltet? Im Zweifel ja."""
        if settings.saved_values().get("backup_nightly") is False:
            return True
        import events
        rows = events.query(since=self.wall() - 90 * DAY, kinds=["settings"], limit=2000)
        return any("backup_nightly" in ((r.get("data") or {}).get("keys") or []) for r in rows if isinstance(r.get("data"), dict))

    def _supersede(self, rule: str, subject: str) -> None:
        for step in self._steps("rule = ? AND subject = ? AND state IN ('open', 'scheduled', 'done')", (rule, subject)):
            if step["state"] == "done" and rule == "source_observe":
                self.cancel()           # das Speichern von Hand startet chronyd ohnehin neu
            self._set(step, state="superseded", due=None)

    def _sync_mode(self, cfg: dict) -> str:
        mode = cfg.get("autopilot_mode")
        mode = mode if mode in MODES else "suggest"
        if mode != "auto":
            for step in self._active("scheduled"):
                self._set(step, state="open", due=None)
        if mode == "off":
            for step in self._active("open"):
                self._set(step, state="expired")
        return mode

    # --- Schreiben: der einzige Weg --------------------------------------------------------------------
    def _write(self, step: dict, value: bool, auto: bool = False, checked: dict | None = None) -> str:
        """„ok“, „changed“ (jemand war schneller), „gone“ oder „mode“. Ändert genau den Wert dieses Schritts.
        auto: ein eigener Schritt. Er gilt nur, wenn die Stufe im Moment des Schreibens noch „auto“ ist – die Prüfung davor
        dauert, und wer so lange umschaltet, hat schon gespeichert.
        checked: die Einstellungen, mit denen _valid() gerechnet hat. Gelten beim Abwählen andere, ist die Prüfung hinfällig."""
        if step["rule"] == "backup_nightly":
            with settings._LOCK:
                if auto and settings.values()["autopilot_mode"] != "auto":
                    return "mode"
                if settings.values()["backup_nightly"] == value or (value and settings.saved_values().get("backup_nightly") is False):
                    return "gone"
                if value:
                    settings.save({"backup_nightly": True})
                else:
                    settings.reset(["backup_nightly"])   # „aus“ ist der Standard, kein gespeichertes Nein
            return "ok"
        if step["rule"] != "source_observe":
            raise Conflict("rule")
        kind, _, host = step["subject"].partition("|")
        expected = (checked or settings.values())["ntp_sources"]
        changed = [{**s, "noselect": value} if subject_of(s) == step["subject"] else s for s in expected]
        if changed == expected:
            return "gone"
        self.check_shared({"ntp_sources": changed})
        self.check_chrony({"ntp_sources": changed})
        with settings._LOCK:
            cfg = settings.values()
            if auto and cfg["autopilot_mode"] != "auto":
                return "mode"
            if checked is not None and cfg != checked:
                return "changed"
            return settings.set_noselect(kind, host, value, expected)

    def _value(self, step: dict) -> bool | None:
        """Der jetzige Wert des Schritts; None, wenn es den Eintrag nicht mehr gibt."""
        cfg = settings.values()
        if step["rule"] == "backup_nightly":
            return bool(cfg["backup_nightly"])
        return next((s["noselect"] for s in cfg["ntp_sources"] if subject_of(s) == step["subject"]), None)

    def _settle(self) -> None:
        """Reste eines Abbruchs klären: „applying“ sieht unter der Sperre nur, wer nach einem Absturz kommt."""
        for step in self._active("applying"):
            if settings.load_error():
                return
            value = self._value(step)
            if value == step["after"]:
                self._remember(step, value)
                if step["rule"] == "source_observe" and not self.readonly() and noselect_running(settings.values()) is False:
                    self.request()
                self._set(step, state="done")
            elif value == step["before"]:
                self._set(step, state="failed", reason="interrupted")
                self._lock_subject(step, FAILED_DAYS)
            else:
                self._set(step, state="superseded")

    def _apply(self, step: dict, actor: str, cfg: dict) -> str:
        """Den Schritt ausführen (alle Bedingungen sind eben mit cfg geprüft). Rückgabe: der neue Zustand."""
        self._set(step, state="applying", actor=actor, before=False, after=True, due=None)
        try:
            result = self._write(step, True, actor == "auto", cfg)
            if result == "changed":
                cfg = settings.values()
                if self._valid(step, cfg):
                    result = self._write(step, True, actor == "auto", cfg)
        except Exception:
            self._set(step, state="failed", reason="rejected")
            self._lock_subject(step, FAILED_DAYS)
            self._event("failed", step, "warn", standalone=True)
            if actor == "user":
                raise
            return "failed"
        if result == "mode":            # inzwischen umgeschaltet: nichts geschrieben, wieder nur ein Vorschlag
            self._set(step, state="open", actor=None, before=None, after=None)
            return "open"
        if result != "ok":
            self._set(step, state="expired" if result == "changed" else "superseded")
            return step["state"]
        self._remember(step, True)
        if step["rule"] == "source_observe" and actor == "auto":
            self.request()
        self._set(step, state="done")
        self._event("done", step, actor=actor)
        return "done"

    # --- Bedingungen ---------------------------------------------------------------------------------
    def _blocked(self) -> str | None:
        """Gegenanzeigen für alles, auch für den Klick eines Menschen."""
        if self.readonly():
            return "readonly"
        disk = self.disk()
        if self.clock() is not True or settings.load_error() or disk.get("level") == "crit" or disk.get("readonly"):
            return "guard"
        return None

    def _judge_backup(self, cfg: dict) -> dict:
        """propose/expire wie judge_sources."""
        if cfg.get("backup_nightly") or self._get("manual:backup_nightly") or settings.saved_values().get("backup_nightly") is False:
            return {"propose": False, "expire": True}
        disk = self.disk()
        free = disk.get("free_bytes")
        if free is None:
            return {"propose": False, "expire": False}      # noch nicht gemessen
        import backup
        sizes = [b["size"] for b in backup.stored() if b.get("kind") != "update"]
        fits = disk.get("level") == "ok" and free >= MIN_FREE + BACKUPS_KEPT * (sizes[0] if sizes else 0)
        fits = bool(fits and settings.storage_info()["persistent"])
        return {"propose": fits, "expire": not fits}

    def _judge_nts(self, cfg: dict) -> dict:
        import chrony
        status = chrony.nts_server_status(cfg, {})          # {}: keine Zähler von chronyd holen
        missing = bool(status.get("enabled") and status.get("source") not in ("own", "custom")
                       and not (status.get("cert_exists") and status.get("key_exists")))
        if not status.get("enabled"):
            self._put("lock:nts_cert:", None)               # wieder eingeschaltet: neu fragen
        return {"propose": missing, "expire": not missing}

    def _judge_sources(self, cfg: dict, now: float) -> dict[str, dict] | None:
        if self.history is None:
            return None
        import sourcereport
        return judge_sources(cfg, sourcereport.build(self.history, 7, now), sourcereport.last_day(self.history, now),
                             self.live(), own_servers(cfg))

    def _valid(self, step: dict, cfg: dict) -> bool:
        """Gelten in diesem Moment mit den Einstellungen cfg alle Bedingungen des Schritts?"""
        now = self.wall()
        if step["rule"] == "backup_nightly":
            return self._judge_backup(cfg)["propose"]
        if step["rule"] != "source_observe" or self.guard(cfg, now) or self._from_env():
            return False
        return bool(((self._judge_sources(cfg, now) or {}).get(step["subject"]) or {}).get("propose"))

    @staticmethod
    def _from_env() -> bool:
        return settings.effective()["ntp_sources"]["source"] == "env"

    # --- Prüfung ---------------------------------------------------------------------------------------
    def check(self) -> None:
        """Stündlich, nach einem Speichern und zur angekündigten Zeit."""
        with self.lock:
            self.note_manual()
            wall, mono = self.wall(), self.mono()
            drift, self._drift = self._drift, wall - mono
            jump = 0.0 if drift is None else self._drift - drift
            if jump > JUMP:             # Uhr vorgestellt: die Ankündigung wandert mit, auch über einen Neustart
                for step in self._active("scheduled"):
                    self._set(step, due=(step["due"] or wall) + jump)
            if self._blocked() or abs(jump) > JUMP:
                return
            cfg = settings.values()
            mode = self._sync_mode(cfg)
            if mode == "off":
                return
            self._refresh("backup_nightly", {"": self._judge_backup(cfg)}, wall)
            self._refresh("nts_cert", {"": self._judge_nts(cfg)}, wall)
            verdicts = self._judge_sources(cfg, wall)
            if verdicts is not None:
                self._refresh("source_observe", verdicts, wall, create=not self.guard(cfg, wall))
            planned = self._auto(cfg, wall, mono) if mode == "auto" else None
            for step in self._active("open"):               # erst jetzt: Wird er gleich angekündigt, genügt eine Meldung
                if not step["facts"].get("told"):
                    self._set(step, facts={**step["facts"], "told": True})
                    if step["id"] != planned:
                        self._event("open", step, notify=False)
            self._prune(wall)

    def _refresh(self, rule: str, verdicts: dict[str, dict], now: float, create: bool = True) -> None:
        steps = {s["subject"]: s for s in self._active("open", "scheduled") if s["rule"] == rule}
        for subject, step in steps.items():
            verdict = verdicts.get(subject) or {"propose": False, "expire": True}
            if verdict["expire"]:
                self._set(step, state="expired", due=None)
                if verdict.get("quiet"):
                    self._lock_subject(step, QUIET_DAYS)
                continue
            facts = {**step["facts"], "ok": verdict["propose"]}
            facts.update({k: verdict[k] for k in ("pct", "count") if k in verdict})
            if facts != step["facts"]:
                self._set(step, facts=facts)
        for subject, verdict in verdicts.items():
            if create and verdict["propose"] and subject not in steps and not self._locked(rule, subject, now):
                facts = {"ok": True, **{k: verdict[k] for k in ("pct", "count") if k in verdict}}
                store.execute("INSERT INTO autopilot_steps(rule, subject, state, created, changed, facts) "
                              "VALUES(?, ?, 'open', ?, ?, ?)", (rule, subject, now, now, json.dumps(facts)))

    def _announce(self, step: dict, now: float, mono: float) -> None:
        """Erst melden, dann speichern: Ein Abbruch dazwischen kündigt noch einmal an, statt still zu planen."""
        self._event("scheduled", step, due=round(now + NOTICE))
        self._set(step, state="scheduled", due=now + NOTICE)
        self._mono_due[step["id"]] = mono + NOTICE

    def _auto(self, cfg: dict, now: float, mono: float) -> int | None:
        """Eigene Schritte: fälligen ausführen oder den nächsten ankündigen. Rückgabe: Nummer des angekündigten."""
        for step in self._active("scheduled"):              # höchstens einer
            due, ident = step["due"] or now, step["id"]
            if ident not in self._mono_due:                 # erste Prüfung seit dem Start
                if due < now - (mono - self.started):       # lief ab, während ntp-gui stand
                    self._announce(step, now, mono)
                    return ident
                self._mono_due[ident] = mono + min(NOTICE, max(0.0, due - now))
            if due > now + NOTICE + HOUR:                   # Uhr zurückgestellt
                self._announce(step, now, mono)
                return ident
            if now < due or mono < self._mono_due[ident] or mono - self.started < MIN_UPTIME:
                return ident
            cfg = settings.values()
            if self._valid(step, cfg) and self._room(step, cfg):
                self._apply(step, "auto", cfg)
                return None
            self._set(step, state="open", due=None)         # gilt gerade nicht: beim nächsten Mal neu ankündigen
        if mono - self.started < MIN_UPTIME:
            return None
        waiting = sorted((s for s in self._active("open") if s["rule"] in SELF_RULES),
                         key=lambda s: (SELF_RULES.index(s["rule"]), s["id"]))
        for step in waiting:
            if step["facts"].get("ok") and not self._suggest_only(step) and self._room(step, cfg) \
                    and (step["rule"] != "source_observe" or not (self.guard(cfg, now) or self._from_env())):
                self._announce(step, now, mono)
                return step["id"]
        return None

    def _room(self, step: dict, cfg: dict) -> bool:
        """Höchstens MAX_OBSERVED Quellen gleichzeitig vom Autopiloten abgewählt."""
        if step["rule"] != "source_observe":
            return True
        active = {subject for subject, on in noselect_map(cfg).items() if on}
        return len({s["subject"] for s in self._steps("rule = 'source_observe' AND state = 'done'")} & active) < MAX_OBSERVED

    def _prune(self, now: float) -> None:
        """200 Zeilen oder ein Jahr; was sich noch zurücknehmen lässt, bleibt."""
        store.execute("DELETE FROM autopilot_steps WHERE state NOT IN ('open', 'scheduled', 'applying', 'done') AND "
                      "(changed < ? OR id <= (SELECT id FROM autopilot_steps ORDER BY id DESC LIMIT 1 OFFSET ?))",
                      (now - KEEP_DAYS * DAY, KEEP_ROWS))

    # --- Von Hand ----------------------------------------------------------------------------------------
    def action(self, action: Any, ident: Any) -> dict:
        """POST /api/autopilot. Wirft Conflict (409) oder ValueError (400)."""
        if action not in ("apply", "dismiss", "undo") or isinstance(ident, bool) or not isinstance(ident, int):
            raise ValueError("action muss „apply“, „dismiss“ oder „undo“ sein, dazu id als Zahl")
        if self.readonly():
            raise Conflict("readonly")
        if not 0 < ident < 1 << 63:     # mehr kennt SQLite nicht
            raise Conflict("gone")
        with self.lock:
            self.note_manual()
            found = self._steps("id = ?", (ident,))
            if not found:
                raise Conflict("gone")
            step = found[0]
            out = getattr(self, f"_{action}_by_hand")(step)
        self.wake.set()
        return {"ok": True, "id": ident, "state": step["state"], **out}

    def _restart_now(self) -> dict:
        self.cancel()
        done = bool(self.reload())
        return {"restart": True, "reload_triggered": done, **({} if done else {"reload_note":
                "Gespeichert, aber der Zeitdienst ließ sich nicht neu starten. Bitte starte den Container neu."})}

    def _apply_by_hand(self, step: dict) -> dict:
        if step["state"] == "done":
            return {"restart": False}                       # Doppelklick
        if step["state"] not in ("open", "scheduled"):
            raise Conflict("gone")
        if step["rule"] not in SELF_RULES:
            raise Conflict("rule")
        if step["rule"] == "source_observe" and self._from_env():
            raise Conflict("env")
        cfg = settings.values()
        if self._blocked() or not self._valid(step, cfg):
            raise Conflict("guard")
        if self._apply(step, "user", cfg) != "done":
            raise Conflict("changed")
        return self._restart_now() if step["rule"] == "source_observe" else {"restart": False}

    def _dismiss_by_hand(self, step: dict) -> dict:
        if step["state"] in ("open", "scheduled"):
            self._set(step, state="dismissed", actor="user", due=None)
            self._lock_subject(step, DISMISS_DAYS)
        elif step["state"] != "dismissed":
            raise Conflict("gone")
        return {"restart": False}

    def _undo_by_hand(self, step: dict) -> dict:
        if step["state"] == "undone":
            return {"restart": False}
        if step["state"] != "done" or step["rule"] not in SELF_RULES:
            raise Conflict("changed")
        result = self._write(step, False)
        if result == "changed":
            result = self._write(step, False)
        if result == "gone":
            self._set(step, state="superseded")
        if result != "ok":
            raise Conflict("changed")
        self._remember(step, False)
        self._set(step, state="undone")
        self._lock_subject(step, MANUAL_DAYS, suggest_only=True)
        self._event("undone", step, actor="user")
        return self._restart_now() if step["rule"] == "source_observe" else {"restart": False}

    # --- Anzeige -----------------------------------------------------------------------------------------
    def summary(self) -> dict:
        """Für /api/status: nur Stufe und Zahlen."""
        mode = settings.values().get("autopilot_mode")
        states = [s["state"] for s in self._active("open", "scheduled")] if mode != "off" else []
        return {"mode": mode, "open": states.count("open"), "scheduled": states.count("scheduled")}

    def diagnostics(self) -> dict:
        """Fürs Diagnosepaket: Stufe, Regel, Zustand, Zeitpunkt – keine Quelle, keine Werte."""
        return {"mode": settings.values().get("autopilot_mode"),
                "steps": [{"rule": s["rule"], "state": s["state"], "t": round(s["changed"])}
                          for s in self._steps(tail="DESC LIMIT 50")]}

    def quiet_sources(self, report: Any, cfg: dict) -> set[str]:
        """Quellen der Bewertung, für die der Rat „nur beobachten“ entfällt: Es ist schon so, oder der Vorschlag steht offen."""
        entries = list(cfg.get("ntp_sources") or [])
        quiet = {subject for subject, on in noselect_map(cfg).items() if on}
        try:
            quiet |= {s["subject"] for s in self._active() if s["rule"] == "source_observe"}
        except Exception:  # noqa: BLE001 – ohne Datenbank gilt nur, was in den Einstellungen steht
            pass
        out = set()
        for row in (report or {}).get("sources") or []:
            found = _entries_of(row, entries)
            if found and all(subject_of(entries[i]) in quiet for i in found):
                out.add(row.get("name"))
        return out

    @staticmethod
    def _name(step: dict) -> str | None:
        return step["subject"].partition("|")[2] or None

    def payload(self) -> dict:
        """GET /api/autopilot. Fragt weder chronyd noch das Netz."""
        entry = settings.effective()["autopilot_mode"]
        cfg = settings.values()
        blocked = self._blocked()
        guard = self.guard(cfg, self.wall()) if self._active("open", "scheduled") else None
        env = self._from_env()
        proposals = []
        for step in self._active("open", "scheduled") if entry["value"] != "off" else []:
            source = step["rule"] == "source_observe"
            why = blocked
            if source and why != "readonly":
                why = "env" if env else why or ("guard" if guard or step["facts"].get("ok") is False else None)
            can = step["rule"] in SELF_RULES
            proposals.append({"id": step["id"], "rule": step["rule"], "state": step["state"], "name": self._name(step),
                              "created": step["created"], "due": step["due"], "pct": step["facts"].get("pct"),
                              "count": step["facts"].get("count"), "restart": source,
                              "can_apply": can and why is None, "blocked": why if can or why == "readonly" else None})
        proposals.sort(key=lambda p: (p["state"] != "scheduled", RULES.index(p["rule"]), p["id"]))
        return {"mode": entry["value"], "mode_source": entry["source"], "readonly": self.readonly(),
                "automations": self.automations(cfg), "proposals": proposals, "log": self.log(cfg)}

    def log(self, cfg: dict) -> list[dict]:
        """Eigene Schritte und passende Ereignisse der anderen Automatiken, neueste zuerst."""
        observed = {subject_of(s) for s in cfg["ntp_sources"] if s["noselect"]}
        running = noselect_running(cfg)
        rows = []
        for step in self._steps("state IN ('done', 'undone', 'superseded', 'dismissed', 'failed')"):   # höchstens KEEP_ROWS
            done, source = step["state"] == "done", step["rule"] == "source_observe"
            holds = step["subject"] in observed if source else bool(cfg.get("backup_nightly"))
            rows.append({"id": step["id"], "t": step["changed"], "kind": "step", "rule": step["rule"], "state": step["state"],
                         "actor": step["actor"], "name": self._name(step), "title": None,
                         "can_undo": bool(done and holds and not self.readonly()),
                         "waiting": bool(done and source and holds and running is False)})
        try:
            import events
            found = events.query(since=self.wall() - 90 * DAY, kinds=["calibration", "gps", "reload", "backup", "cert"], limit=300)
        except Exception:  # noqa: BLE001
            found = []
        rows += [{"id": None, "t": e["t"], "kind": e["kind"], "rule": None, "state": None, "actor": "auto", "name": None,
                  "title": e["title"], "can_undo": False, "waiting": False} for e in found if _belongs(e)]
        # Was sich zurücknehmen lässt, bleibt immer dabei, auch hinter vielen neueren Einträgen.
        rows.sort(key=lambda r: (not r["can_undo"], -r["t"]))
        return sorted(rows[:LOG_ROWS], key=lambda r: -r["t"])

    def automations(self, cfg: dict) -> list[dict]:
        cached = self._inventory
        if cached and 0 <= self.mono() - cached[0] < INVENTORY_TTL:
            return cached[1]
        rows = inventory(cfg, self.wall())
        self._inventory = (self.mono(), rows)
        return rows

    # --- Thread --------------------------------------------------------------------------------------------
    def pause(self) -> float:
        """Sekunden bis zur nächsten Prüfung: stündlich, zu einer angekündigten Zeit früher."""
        left = [t - self.mono() for t in list(self._mono_due.values())]
        return max(1.0, min([CHECK_SECONDS, *(x for x in left if x > 0)]) + 1.0)

    def run(self, stop: threading.Event | None = None) -> None:
        stop = stop or threading.Event()
        delay = FIRST_CHECK
        while not stop.is_set():
            if self.wake.wait(delay):
                time.sleep(2.0)         # kurz sammeln: Nach dem Speichern folgt oft noch etwas
                self.wake.clear()
            try:
                self.check()
                delay = self.pause()
            except Exception as exc:  # noqa: BLE001 – der Thread endet nie
                print(f"[autopilot] Prüfung nicht möglich: {type(exc).__name__}", flush=True)
                delay = CHECK_SECONDS


def _belongs(event: dict) -> bool:
    """Ereignisse, die eine Automatik beschreiben (nicht jede Meldung derselben Art)."""
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    kind = event.get("kind")
    return (kind == "calibration" or (kind == "gps" and "new_delay" in data) or (kind == "reload" and bool(data.get("decision")))
            or (kind == "backup" and data.get("subject") == "nightly")
            or (kind == "cert" and "erneuert" in str(event.get("title"))))


# ---------------------------------------------------------------------------------------------------------
# Bestand: was ntp-gui sonst von selbst tut. Nur lesen, nichts rechnen, nichts fragen.
# ---------------------------------------------------------------------------------------------------------

def _row(state: str, last: Any = None, done: Any = None, upcoming: Any = None) -> dict:
    """last: Zeitpunkt. done: {"key": Kennung, …Zahlen}. next: Zeitpunkt oder {"key": …}."""
    return {"state": state, "last": last, "done": done, "next": upcoming}


def _on(flag: Any) -> str:
    return "on" if flag else "off"


def _autocal(cfg: dict, now: float) -> dict | None:
    if not cfg.get("gps_enable"):
        return None
    import autocal
    import restartctl
    state = autocal.load()
    mode = autocal._mode(cfg)
    last, changes = autocal._num(state.get("last_tick")), state["changes"]
    waits = restartctl.waiting("autocal")
    done = {"key": "offset", "t": changes[-1].get("t")} if changes else None
    upcoming = {"key": "restart"} if waits else last + autocal.TICK_INTERVAL if last and mode != "off" else None
    if mode == "suggest" and not waits and (state.get("last_decision") or {}).get("action") == "suggest":
        upcoming = {"key": "proposal"}
    return _row("waiting" if waits else _on(mode != "off"), last, done, upcoming)


def _gps_bound(cfg: dict, now: float) -> dict | None:
    if not cfg.get("gps_enable"):
        return None
    import gpsquality
    import restartctl
    if not gpsquality.managed(cfg):
        return _row("off")
    state = gpsquality.load_state()
    decision, applied = state.get("decision") or {}, state.get("applied") or {}
    waits = restartctl.waiting("gps_bound")
    done = {"key": "bound", "ms": round(applied["delay"] / 2 * 1000)} if applied.get("delay") else None
    return _row("waiting" if waits else "on", decision.get("t"), done, {"key": "restart"} if waits else None)


def _gnss_guard(cfg: dict, now: float) -> dict | None:
    if not cfg.get("gps_enable"):
        return None
    import gnssguard
    status = gnssguard.GUARD.status(cfg)
    lock = status["lock"]
    problem = status["enabled"] and (lock["locked"] or status["stage"] != "ok")
    return _row("problem" if problem else _on(status["enabled"]), lock.get("since") if lock["locked"] else status["since"],
                {"key": "locked"} if lock["locked"] else None,
                {"key": "release"} if lock["locked"] and lock["auto_release"] else None)


def _restarts(cfg: dict, now: float) -> dict:
    import restartctl
    status = restartctl.status()
    pending = bool(status.get("pending_ids"))
    state = "unknown" if status["state"] == "unknown" else "problem" if status["state"] == "retry" else "waiting" if pending else "on"
    count = status.get("auto_24h")
    return _row(state, status.get("last"), None if count is None else {"key": "restarts", "count": count, "limit": status["limit"]},
                (status.get("next_try") or {"key": "restart"}) if pending else None)


def _restart_peers(cfg: dict, now: float) -> dict:
    import peers
    import restartctl
    if peers.other_ready() is None:
        return _row("off")
    waits = restartctl.status()["state"] == "peers"
    return _row("waiting" if waits else "on", None, None, {"key": "peer"} if waits else None)


def _holdover(cfg: dict, now: float) -> dict:
    import holdover
    result = holdover.TEST.last_result() or {}
    running = holdover.TEST.running()
    return _row(_on(running), result.get("ended"), {"key": "tested"} if result.get("ended") else None,
                {"key": "running"} if running else {"key": "by_hand"})


def _source_report(cfg: dict, now: float) -> dict:
    import sourcereport
    report = sourcereport.cached(7)
    if not report or report.get("status") != "ok":
        return _row("waiting", (report or {}).get("generated"))
    grades = [s["grade"] for s in report["sources"] if s.get("enough_data")]
    return _row("on", report["generated"], {"key": "grade", "grade": max(grades)} if grades else None,
                report["generated"] + sourcereport.CACHE_SECONDS)


def _client_devices(cfg: dict, now: float) -> dict:
    import clientmon
    if not clientmon.status().get("running"):
        return _row("off")
    last = store.query("SELECT max(since), count(*) FROM client_addresses WHERE how = 'mac'")[0]
    return _row("on", last[0], {"key": "devices", "count": last[1]} if last[1] else None)


def _next_night(now: float) -> float:
    import backup
    local = time.localtime(now)
    days = 1 if local.tm_hour >= backup.NIGHTLY_HOUR else 0
    return time.mktime((local.tm_year, local.tm_mon, local.tm_mday + days, backup.NIGHTLY_HOUR, 0, 0, 0, 0, -1))


def _backup(cfg: dict, now: float) -> dict:
    import backup
    rows = [b for b in backup.stored() if b["kind"] == "nightly"]
    enabled = bool(cfg.get("backup_nightly"))
    failed = enabled and (backup.NIGHTLY_RESULT.get("ok") is False or backup.NIGHTLY_FAILED_STATE.get("failed"))
    return _row("problem" if failed else _on(enabled), rows[0]["t"] if rows else None,
                {"key": "failed"} if failed else {"key": "stored", "count": len(rows)} if rows else None,
                _next_night(now) if enabled else None)


def _backup_update(cfg: dict, now: float) -> dict:
    import backup
    import versionwatch
    rows = [b for b in backup.stored() if b["kind"] == "update"]
    enabled = versionwatch.enabled()
    return _row(_on(enabled), rows[0]["t"] if rows else None, {"key": "stored", "count": len(rows)} if rows else None,
                {"key": "update"} if enabled else None)


def _cert(cfg: dict, now: float) -> dict:
    import chrony
    import events
    status = chrony.nts_server_status(cfg, {})
    if not status.get("enabled"):
        return _row("off")
    renewed = next((e for e in events.query(kinds=["cert"], limit=50) if e["level"] == "info" and "erneuert" in e["title"]), None)
    days = status.get("days_left")
    exists = status.get("source") == "custom" or (status.get("cert_exists") and status.get("key_exists"))
    problem = not exists or status.get("own_state") == "error" or bool(status.get("cert_pending")) \
        or (days is not None and days < status.get("warn_days", 0))
    return _row("problem" if problem else "on", renewed["t"] if renewed else None, {"key": "renewed"} if renewed else None,
                None if days is None else {"key": "days", "count": max(0, int(days))})


def _update_check(cfg: dict, now: float) -> dict:
    import updatecheck
    status = updatecheck.status()
    if not status["enabled"]:
        return _row("off")
    return _row("problem" if status["error"] else "on", status["last_success"] or status["last_attempt"],
                {"key": "version", "version": status["latest"]["version"]} if status["available"] else None, status["next_check"])


def _heartbeat(cfg: dict, now: float) -> dict:
    import heartbeat
    status = heartbeat.status()
    if not status["enabled"]:
        return _row("off")
    failures = status.get("failures") or 0
    return _row("problem" if failures else "on", status["last_ok"] or status["last_attempt"],
                {"key": "failures", "count": failures} if failures else None, status["next"])


def _mqtt(cfg: dict, now: float) -> dict:
    import mqtt
    status = mqtt.status()
    if not status["enabled"]:
        return _row("off")
    return _row("on" if status["connected"] else "problem", status["last_publish"], None, status["next_retry"])


def _notify(cfg: dict, now: float) -> dict:
    import notify
    channels = [c for c in notify.api_status().get("channels") or [] if c.get("enabled")]
    failing = sum(1 for c in channels if (c.get("status") or {}).get("state") == "error")
    return _row("problem" if failing else _on(channels), None,
                {"key": "channels", "count": failing or len(channels)} if channels and not failing
                else {"key": "failing", "count": failing} if failing else None)


def _disk_row(cfg: dict, now: float) -> dict:
    snapshot = _disk()
    free = snapshot.get("free_bytes")
    if free is None:
        return _row("unknown")
    bad = snapshot["level"] != "ok" or snapshot.get("readonly")
    return _row("problem" if bad else "on", None, {"key": "free", "gb": round(free / 1e9, 1)})


AUTOMATIONS: tuple[tuple[str, Callable[[dict, float], dict | None]], ...] = (
    ("autocal", _autocal), ("gps_bound", _gps_bound), ("gnss_guard", _gnss_guard), ("restarts", _restarts),
    ("restart_peers", _restart_peers), ("holdover", _holdover), ("source_report", _source_report),
    ("client_devices", _client_devices), ("backup", _backup), ("backup_update", _backup_update), ("cert", _cert),
    ("update_check", _update_check), ("heartbeat", _heartbeat), ("mqtt", _mqtt), ("notify", _notify), ("disk", _disk_row))


def inventory(cfg: dict, now: float) -> list[dict]:
    """Eine Zeile je Automatik. Ein Fehler macht nur seine Zeile „unknown“; GPS-Zeilen gibt es nur mit GPS."""
    out = []
    for ident, read in AUTOMATIONS:
        try:
            row = read(cfg, now)
        except Exception:  # noqa: BLE001 – eine kaputte Quelle darf die Seite nicht kosten
            row = _row("unknown")
        if row is not None:
            out.append({"id": ident, **row})
    return out


# ---------------------------------------------------------------------------------------------------------
# Für server.py
# ---------------------------------------------------------------------------------------------------------

PILOT = Autopilot()


def note_manual() -> None:
    """Nach jedem Speichern und beim Start. Wirft nie und weckt die Prüfung."""
    try:
        PILOT.note_manual()
    except Exception as exc:  # noqa: BLE001 – darf kein Speichern aufhalten
        print(f"[autopilot] Lage nicht gemerkt: {type(exc).__name__}", flush=True)
    PILOT.wake.set()


def start() -> None:
    """Ausgangslage merken, bevor jemand etwas ändert, dann der Thread."""
    note_manual()
    PILOT.wake.clear()
    threading.Thread(target=PILOT.run, daemon=True, name="autopilot").start()


def summary() -> dict:
    """Wirft nie (Status)."""
    try:
        return PILOT.summary()
    except Exception:  # noqa: BLE001
        return {"mode": None, "open": 0, "scheduled": 0}


def quiet_sources(report: Any, cfg: dict) -> set[str]:
    """Wirft nie (Hinweise)."""
    try:
        return PILOT.quiet_sources(report, cfg)
    except Exception:  # noqa: BLE001
        return set()
