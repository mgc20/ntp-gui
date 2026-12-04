"""Update-Hinweis (opt-in, Standard aus): gibt es eine neuere ntp-gui-Version?

Eingeschaltet fragt ntp-gui **höchstens einmal am Tag** zu einer zufälligen Uhrzeit
``GET https://api.github.com/repos/mgc20/ntp-gui/releases?per_page=20`` – eine Anfrage mit dem
festen User-Agent ``ntp-gui`` ohne Version und Kennung (egress.update_check_request, Zweck
„update_check“). Der Vergleich mit der eigenen Version passiert lokal. Ergebnis: ein
Hinweis „Neue Version x.y.z verfügbar“ mit Link zum Release und – wenn ein Release-Text
zwischen der installierten und der neuesten Version „BREAKING“ oder „Achtung“ enthält – der
Markierung „Achtung beim Update“ samt diesen Zeilen. Wer mehrere Versionen überspringt, sieht
„Du überspringst N Versionen“ und Links auf die Update-Abschnitte der README (1.15).
Aus der Liste gelesen werden nur tag_name, name, draft, prerelease, published_at und die
markierten Zeilen aus body; Vorabversionen, Entwürfe und fehlerhafte Einträge fallen weg.

Bewusst nicht:

* kein Download, kein automatisches Update. Wer das automatisieren will, nimmt Diun
  oder What's up Docker (WUD) – nicht Watchtower (seit 17.12.2025 archiviert);
* keine Weiterleitungen (eigener Handler), keine Proxys aus der Umgebung, Timeout 10 s,
  Antwort höchstens 512 KiB;
* keine Links oder Texte ungeprüft aus der Antwort: Der Link zum Release wird aus der
  geprüften Versionsnummer gebaut, Titel und Hinweiszeile werden gekürzt und von
  Steuerzeichen befreit (das Dashboard zeigt sie ohnehin nur als Text).

Datenschutz ehrlich: GitHub sieht dabei einmal am Tag die öffentliche IP-Adresse
(grob ortbar per GeoIP) und dass dort vermutlich ntp-gui läuft. Das lässt sich
technisch nicht vermeiden – darum ist der Hinweis aus, bis du ihn einschaltest.

Ausgeschaltet: kein Thread-Zugriff aufs Netz, keine DNS-Abfrage, nichts
(Test: tests/test_updatecheck.py mit Socket-Attrappe).
"""

from __future__ import annotations

import calendar
import http.client
import json
import math
import random
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

import egress
import textsafe

DAY = 86400
TICK = 60.0
TIMEOUT = 10.0
# Obergrenze für die ganze Anfrage (DNS + Verbindung + TLS + Lesen). TIMEOUT gilt je Socket-Schritt,
# getaddrinfo() hat gar keinen – ein toter DNS-Server hielte den Abruf sonst beliebig lange auf.
DEADLINE = 20.0
MAX_RESPONSE = 512 * 1024
MAX_TITLE = 120
MAX_NOTE = 300
REPO_URL = "https://github.com/mgc20/ntp-gui"
RELEASES_URL = REPO_URL + "/releases"
CHANGELOG_URL = REPO_URL + "/blob/main/CHANGELOG.md"
# Update-Abschnitte der README („### Von 1.10 auf 1.11“ → Anker von-110-auf-111) – aus geprüften
# Versionsnummern gebaut, nie aus der Antwort übernommen.
README_UPDATE_URL = REPO_URL + "#update-hinweise"
MAX_ENTRIES = 100          # mehr Einträge liest der Parser nicht (angefragt sind 20)
MAX_NOTES_PER_RELEASE = 3
MAX_NOTES = 12
MAX_LINKS = 8
README_FIRST_SECTION = (1, 8)  # ältester Abschnitt „Von 1.8 auf 1.9“ – davor gibt es keinen
# Markierung im Release-Text für „Achtung beim Update“ (Umbenennungen, Handarbeit nötig …).
MARKER_RE = re.compile(r"\bBREAKING\b|\b[Aa]chtung\b|⚠")
_VERSION_RE = re.compile(r"^v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?:-([0-9A-Za-z.-]{1,40}))?$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f​-‏‪-‮⁦-⁩]")
# Unterstriche nur am Wortrand (Hervorhebung „_so_“), nicht in Namen wie GPS_AUTOCAL.
_MARKDOWN_RE = re.compile(r"[*`#>]+|(?<!\w)_+|_+(?!\w)")
# Aufzählungszeichen am Zeilenanfang („- “, „* “, „1. “) und Markdown-Links [Text](Adresse) → nur der Text.
_LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
_LINK_RE = re.compile(r"\[([^\]\n]*)\]\([^)\s]*\)")
# Release-Text aus dem Release-Workflow: „## Vor dem Update lesen“ (je Punkt eine Zeile „Achtung: …“). Steht der
# Abschnitt da, zählt nur er (bis zur nächsten „## “-Überschrift). Ohne ihn endet die Suche vor den automatisch
# erzeugten Release-Notizen (Liste der Änderungen) – deren Titel sind keine Hinweise zum Update.
_ATTENTION_HEADING_RE = re.compile(r"^##[ \t]+Vor dem Update lesen[ \t]*$", re.M)
_NEXT_SECTION_RE = re.compile(r"^##[ \t]", re.M)
_GENERATED_RE = re.compile(r"^(?:##[ \t]+(?:What's Changed|New Contributors)\b|\*\*Full Changelog\*\*)", re.M)

AUTOMATION_NOTE = ("Automatisch aktualisieren kann ntp-gui sich nicht – mit Absicht. Wer das will, nimmt "
                   "Diun (meldet neue Images) oder What's up Docker (WUD); Watchtower ist seit Dezember 2025 "
                   "archiviert.")


class UpdateError(Exception):
    """Prüfung gescheitert – kurzer deutscher Text ohne Adresse."""


# ---------------------------------------------------------------------------
# Versionen und Antwort
# ---------------------------------------------------------------------------

def parse_version(text: Any) -> tuple | None:
    """'1.4.0', 'v1.4.0', '1.4.0-rc.1' → Vergleichsschlüssel (SemVer-Reihenfolge), sonst None."""
    match = _VERSION_RE.match(str(text or "").strip())
    if not match:
        return None
    major, minor, patch, pre = match.groups()
    if pre is None:
        return int(major), int(minor), int(patch), 1, ()
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return int(major), int(minor), int(patch), 0, parts


def plain_version(text: Any) -> str | None:
    """Geprüfte Versionsnummer ohne führendes v (nur Ziffern, Punkte, Bindestrich-Zusatz)."""
    text = str(text or "").strip()
    return text[1:] if text[:1] == "v" and parse_version(text) else (text if parse_version(text) else None)


def is_newer(latest: Any, current: Any) -> bool | None:
    """True, wenn latest neuer als current ist; None, wenn eine der beiden keine Version ist."""
    a, b = parse_version(latest), parse_version(current)
    if a is None or b is None:
        return None
    return a > b


def _clean_text(value: Any, limit: int) -> str:
    text = _CONTROL_RE.sub(" ", str(value or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _published(value: Any) -> float | None:
    try:
        return float(calendar.timegm(time.strptime(str(value), "%Y-%m-%dT%H:%M:%SZ")))
    except (TypeError, ValueError, OverflowError):
        return None


def _note_text(line: str) -> str:
    """Eine markierte Zeile ohne Aufzählungszeichen, Link-Adressen und Markdown-Zeichen, gekürzt."""
    line = _LINK_RE.sub(r"\1", _LIST_RE.sub("", line))
    return _clean_text(_MARKDOWN_RE.sub("", line), MAX_NOTE)


def _attention_scope(body: str) -> str:
    """Der Teil des Release-Texts, in dem Achtung-Zeilen zählen (siehe _ATTENTION_HEADING_RE)."""
    text = str(body or "")
    match = _ATTENTION_HEADING_RE.search(text)
    if match:
        rest = text[match.end():]
        end = _NEXT_SECTION_RE.search(rest)
        return rest[:end.start()] if end else rest
    generated = _GENERATED_RE.search(text)
    return text[:generated.start()] if generated else text


def attention_note(body: str) -> str | None:
    """Erste Zeile des Release-Texts mit Markierung – gekürzt, ohne Markdown-Zeichen."""
    for line in _attention_scope(body).splitlines():
        if MARKER_RE.search(line):
            return _note_text(line) or "Achtung beim Update"
    return None


def attention_notes(body: str, limit: int = MAX_NOTES_PER_RELEASE) -> list[str]:
    """Alle markierten Zeilen des Release-Texts (höchstens limit) – gekürzt, ohne Markdown-Zeichen."""
    notes: list[str] = []
    for line in _attention_scope(body).splitlines():
        if MARKER_RE.search(line):
            note = _note_text(line) or "Achtung beim Update"
            if note not in notes:
                notes.append(note)
            if len(notes) >= limit:
                break
    return notes


def _entry(data: Any) -> dict | None:
    """Ein Listeneintrag → geprüfte Felder; None für Entwürfe, Vorabversionen und Fehlerhaftes."""
    if not isinstance(data, dict):
        return None
    draft, prerelease = data.get("draft", False), data.get("prerelease", False)
    # Streng: nur echte Wahrheitswerte. Was fehlt oder seltsam aussieht, gilt als nicht veröffentlicht.
    if draft is not False or prerelease is not False:
        return None
    version = plain_version(data.get("tag_name")) if isinstance(data.get("tag_name"), str) else None
    if not version or parse_version(version)[3] == 0:  # Vorabversion an der Nummer erkannt
        return None
    body = data.get("body") if isinstance(data.get("body"), str) else ""
    notes = attention_notes(body[:200_000])
    name = data.get("name") if isinstance(data.get("name"), str) else ""
    return {
        "version": version,
        "title": _clean_text(name, MAX_TITLE) or f"ntp-gui {version}",
        # Nie den Link aus der Antwort übernehmen: aus der geprüften Version gebaut.
        "url": f"{RELEASES_URL}/tag/v{version}",
        "published": _published(data.get("published_at")),
        "notes": notes,
    }


def _latest_fields(entry: dict) -> dict:
    note = entry["notes"][0] if entry["notes"] else None
    return {
        "version": entry["version"],
        "title": entry["title"],
        "url": entry["url"],
        "published": entry["published"],
        "attention": note is not None,
        "attention_note": note,
    }


def _load_json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise UpdateError("Antwort von GitHub ist kein gültiges JSON") from None


def parse_release(raw: bytes) -> dict:
    """Ein einzelnes Release (Form von /releases/latest) → geprüfte Felder. Wirft UpdateError."""
    data = _load_json(raw)
    if not isinstance(data, dict):
        raise UpdateError("Antwort von GitHub hat ein unerwartetes Format")
    if data.get("draft") or data.get("prerelease"):
        raise UpdateError("GitHub meldet eine Vorabversion als neueste – wird ignoriert")
    entry = _entry({**data, "draft": False, "prerelease": False})
    if not entry:
        raise UpdateError("Release ohne gültige Versionsnummer")
    return _latest_fields(entry)


def parse_releases(raw: bytes) -> dict:
    """Antwort von /releases?per_page=20 → {"latest": …, "releases": [{version, notes}, …]}.

    Die Liste wird nach Versionsnummer sortiert (nicht nach der Reihenfolge der Antwort); Entwürfe,
    Vorabversionen und fehlerhafte Einträge werden übergangen. Ein einzelnes Objekt gilt als Liste mit
    einem Eintrag. Wirft UpdateError, wenn kein gültiges Release übrig bleibt."""
    data = _load_json(raw)
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise UpdateError("Antwort von GitHub hat ein unerwartetes Format")
    entries: dict[str, dict] = {}
    for item in data[:MAX_ENTRIES]:
        entry = _entry(item)
        if entry and entry["version"] not in entries:
            entries[entry["version"]] = entry
    if not entries:
        raise UpdateError("GitHub nennt kein gültiges Release")
    ordered = sorted(entries.values(), key=lambda e: parse_version(e["version"]), reverse=True)
    return {
        "latest": _latest_fields(ordered[0]),
        "releases": [{"version": e["version"], "notes": e["notes"]} for e in ordered],
    }


def _anchor(major: int, a: int, b: int) -> str:
    return f"{REPO_URL}#von-{major}{a}-auf-{major}{b}"


def readme_links(current: Any, latest: Any) -> list[dict]:
    """Update-Abschnitte der README für den Sprung current → latest (je Nebenversion ein Abschnitt)."""
    a, b = parse_version(current), parse_version(latest)
    if a is None or b is None or b <= a:
        return []
    if a[0] != b[0] or b[1] - a[1] > MAX_LINKS or (a[0], a[1]) < README_FIRST_SECTION:
        return [{"label": "Update-Hinweise", "url": README_UPDATE_URL}]
    major = a[0]
    return [{"label": f"Von {major}.{m} auf {major}.{m + 1}", "url": _anchor(major, m, m + 1)}
            for m in range(a[1], b[1])]


def skipped(releases: Any, current: Any, latest: Any) -> dict | None:
    """Was zwischen current und latest liegt: Zahl der übersprungenen Versionen, ihre Achtung-Zeilen
    (einschließlich latest) und die README-Abschnitte. None, wenn nichts übersprungen wird und
    keine Achtung-Zeile anfällt."""
    cur, new = parse_version(current), parse_version(latest)
    if cur is None or new is None or new <= cur or not isinstance(releases, list):
        return None
    between, notes, oldest = [], [], None
    for item in releases:
        if not isinstance(item, dict):
            continue
        key = parse_version(item.get("version"))
        if key is None:
            continue
        oldest = key if oldest is None or key < oldest else oldest
        if cur < key <= new:
            if key < new:
                between.append(item["version"])
            for note in item.get("notes") or []:
                if isinstance(note, str) and len(notes) < MAX_NOTES:
                    notes.append({"version": item["version"], "note": note})
    # Reicht die Liste nicht bis zur installierten Version zurück, sind es mindestens so viele.
    more = oldest is None or oldest > cur
    if not between and not notes:
        return None
    return {"count": len(between), "more": more, "versions": between[:20], "notes": notes,
            "links": readme_links(current, latest)}


def skipped_text(info: dict | None) -> str:
    if not info or not info.get("count"):
        return ""
    count = info["count"]
    word = "Version" if count == 1 else "Versionen"
    return f"{'mindestens ' if info.get('more') else ''}{count} {word} übersprungen"


# ---------------------------------------------------------------------------
# Netz
# ---------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Weiterleitungen nie folgen – sonst ginge die Anfrage still an ein anderes Ziel."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise UpdateError(f"Weiterleitung abgelehnt (HTTP {code})")


def _opener() -> urllib.request.OpenerDirector:
    opener = urllib.request.OpenerDirector()
    opener.addheaders = []  # kein „Python-urllib/3.x“ – nur die festen Kopfzeilen aus egress
    for handler in (urllib.request.HTTPSHandler(context=ssl.create_default_context()), _NoRedirect(),
                    urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor()):
        opener.add_handler(handler)
    return opener  # ohne ProxyHandler, HTTPHandler (nur https), FileHandler, FTPHandler, DataHandler


def _describe(exc: BaseException) -> str:
    if isinstance(exc, UpdateError):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 403 or exc.code == 429:
            return f"GitHub begrenzt gerade die Anfragen (HTTP {exc.code}) – morgen klappt es wieder"
        if exc.code == 404:
            return "GitHub kennt (noch) kein Release (HTTP 404)"
        return f"GitHub antwortet mit HTTP {exc.code}"
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, (socket.timeout, TimeoutError)):
        return f"Zeitüberschreitung ({int(TIMEOUT)} s)"
    if isinstance(reason, ssl.SSLError) or isinstance(exc, ssl.SSLError):
        return "TLS-Fehler (Zertifikat nicht vertrauenswürdig – Systemzeit oder CA-Zertifikate prüfen)"
    if isinstance(reason, socket.gaierror):
        return "api.github.com nicht auflösbar – DNS prüfen"
    if isinstance(reason, OSError):
        return "GitHub nicht erreichbar – Internetzugang des Containers prüfen"
    if isinstance(exc, http.client.HTTPException):
        return "Ungültige Antwort von GitHub"
    return "Prüfung fehlgeschlagen"


def fetch(opener=None) -> bytes:
    """Die eine Anfrage – feste URL und Kopfzeilen aus egress. Wirft UpdateError."""
    url, headers = egress.update_check_request()
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with (opener or _opener()).open(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_RESPONSE + 1)
            code = getattr(response, "status", 200)
    except UpdateError:
        raise
    except Exception as exc:  # noqa: BLE001 – alles wird zu einer kurzen Meldung
        raise UpdateError(_describe(exc)) from None
    if not 200 <= code < 300:
        raise UpdateError(f"GitHub antwortet mit HTTP {code}")
    if len(raw) > MAX_RESPONSE:
        raise UpdateError("Antwort von GitHub ist zu groß")
    return raw


# ---------------------------------------------------------------------------
# Zustand (SQLite) und Zeitplan
# ---------------------------------------------------------------------------

_SCHEMA = [
    "CREATE TABLE IF NOT EXISTS update_check (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL)",
]


class Store:
    """Ein JSON-Datensatz in ntp-gui.db; fällt bei Fehlern auf den Arbeitsspeicher zurück."""

    def __init__(self) -> None:
        self.memory: dict = {}
        self.ready_for: str | None = None

    def load(self) -> dict:
        try:
            import store
            self._ensure(store)
            rows = store.query("SELECT data FROM update_check WHERE id=1")
            if rows:
                data = json.loads(rows[0][0])
                if isinstance(data, dict):
                    self.memory = data
        except Exception:
            pass
        return dict(self.memory)

    def save(self, data: dict) -> None:
        self.memory = dict(data)
        try:
            import store
            self._ensure(store)
            store.execute("INSERT INTO update_check(id, data) VALUES(1, ?) "
                          "ON CONFLICT(id) DO UPDATE SET data=excluded.data", (json.dumps(data),))
        except Exception:
            pass

    def _ensure(self, store) -> None:
        path = store.path()
        if self.ready_for != path:
            store.migrate("update_check", _SCHEMA)
            self.ready_for = path


def _day(t: float) -> int:
    return int(t // DAY)


class Checker:
    """Zeitplan + Prüfung. tick() ist billig und fragt nur, wenn eingeschaltet und fällig."""

    def __init__(self, version: str, enabled: Callable[[], bool], *, fetcher: Callable[[], bytes] = fetch,
                 state: Store | None = None, rng: random.Random | None = None,
                 emit: Callable[..., None] | None = None, deadline: float = DEADLINE) -> None:
        self.version = version
        self.enabled = enabled
        self.fetcher = fetcher
        self.state = state or Store()
        self.rng = rng or random.SystemRandom()
        self.emit = emit
        self.deadline = deadline
        self.slots: dict[int, float] = {}
        # Schützt nur den Zustand – nie während der Netzanfrage gehalten, sonst warteten
        # /api/status und /metrics auf GitHub.
        self.lock = threading.Lock()
        self.busy = False
        self.data: dict | None = None

    def _data(self) -> dict:
        if self.data is None:
            self.data = self.state.load()
        return self.data

    def slot(self, day: int) -> float:
        """Zufällige Uhrzeit (Sekunden nach 00:00 UTC) für diesen Tag – einmal gewürfelt."""
        if day not in self.slots:
            self.slots = {d: s for d, s in self.slots.items() if d >= day - 1}
            self.slots[day] = self.rng.uniform(0, DAY - 1)
        return self.slots[day]

    def is_enabled(self) -> bool:
        try:
            return bool(self.enabled())
        except Exception:
            return False

    def _last_attempt(self, now: float) -> float | None:
        """Letzter Versuch – ohne einen Zeitpunkt in der Zukunft: Lief eine Prüfung, während die Systemuhr
        vorging, gälte sonst jede weitere bis zu diesem Datum als „heute schon gefragt“."""
        last = self._data().get("last_attempt")
        if not isinstance(last, (int, float)) or isinstance(last, bool) or not math.isfinite(last):
            return None
        return last if last <= now + DAY else None

    def next_check(self, now: float) -> float | None:
        if not self.is_enabled():
            return None
        today = _day(now)
        last = self._last_attempt(now)
        day = today + 1 if last is not None and _day(last) >= today else today
        return max(now, day * DAY + self.slot(day))

    def due(self, now: float) -> bool:
        if not self.is_enabled():
            return False
        last = self._last_attempt(now)
        today = _day(now)
        if last is not None and _day(last) >= today:
            return False  # heute schon gefragt (auch bei Fehler: höchstens eine Anfrage am Tag)
        return now >= today * DAY + self.slot(today)

    def tick(self, now: float | None = None) -> bool:
        """Prüft, wenn fällig. True, wenn eine Anfrage gestellt wurde."""
        now = time.time() if now is None else now
        with self.lock:
            if self.busy or not self.due(now):
                return False
            self.busy = True
        try:
            self.check(now)
        finally:
            with self.lock:
                self.busy = False
        return True

    def _fetch(self) -> bytes:
        """fetcher() mit Gesamtfrist: läuft in einem eigenen Thread; hängt er, wird er aufgegeben."""
        box: dict = {}

        def work() -> None:
            try:
                box["raw"] = self.fetcher()
            except BaseException as exc:  # noqa: BLE001 – wird im aufrufenden Thread ausgewertet
                box["exc"] = exc

        worker = threading.Thread(target=work, daemon=True, name="update-fetch")
        worker.start()
        worker.join(self.deadline)
        if worker.is_alive():
            raise UpdateError(f"Zeitüberschreitung ({int(self.deadline)} s) – GitHub antwortet nicht rechtzeitig")
        if "exc" in box:
            raise box["exc"]
        return box["raw"]

    def check(self, now: float) -> dict:
        # 1. Versuch vermerken (kurz unter der Sperre) – auch ein Absturz zählt als „heute gefragt“.
        with self.lock:
            data = self._data()
            data["last_attempt"] = now
            self.state.save(data)
        # 2. Netz ohne Sperre.
        latest = None
        releases: list = []
        error = None
        try:
            parsed = parse_releases(self._fetch())
            latest, releases = parsed["latest"], parsed["releases"]
        except UpdateError as exc:
            error = textsafe.clean(exc, 200)
        except Exception:  # noqa: BLE001 – nie den Thread verlieren
            error = "Prüfung fehlgeschlagen"
        # 3. Ergebnis speichern (kurz unter der Sperre), Ereignis danach.
        event = None
        with self.lock:
            data = self._data()
            if latest is None:
                data["error"] = error
            else:
                data.update(error=None, last_success=now, latest=latest, releases=releases)
                newer = is_newer(latest["version"], self.version)
                if newer and data.get("announced") != latest["version"]:
                    data["announced"] = latest["version"]
                    event = dict(latest)
                    jump = skipped(releases, self.version, latest["version"])
                    event["attention"] = bool(latest["attention"] or (jump and jump["notes"]))
                    event["skipped"] = skipped_text(jump)
            self.state.save(data)
            result = dict(data)
        if event and self.emit:
            # Eigene Art „update“ mit Betreff je Version: kein offenes Problem, das ein späteres
            # Ereignis „beheben“ oder unterdrücken könnte (notify.STANDALONE_KINDS).
            self.emit("update", "warn" if event["attention"] else "info",
                      f"Neue Version {event['version']} verfügbar"
                      + (" – Achtung beim Update" if event["attention"] else "")
                      + (f" ({event['skipped']})" if event["skipped"] else ""),
                      {"subject": f"update:{event['version']}", "resolves": False,
                       "version": event["version"], "current": self.version}, "update")
        return result

    def status(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        with self.lock:
            data = dict(self._data())
            enabled = self.is_enabled()
            latest = data.get("latest") if isinstance(data.get("latest"), dict) else None
            newer = is_newer(latest["version"], self.version) if latest else None
            jump = skipped(data.get("releases"), self.version, latest["version"]) if latest and enabled and newer else None
            return {
                "enabled": enabled,
                "current": self.version,
                "current_valid": parse_version(self.version) is not None,
                "latest": latest if enabled else None,
                "available": bool(enabled and newer),
                "attention": bool(enabled and newer and latest
                                  and (latest.get("attention") or (jump and jump["notes"]))),
                "skipped": jump,
                "last_attempt": data.get("last_attempt") if enabled else None,
                "last_success": data.get("last_success") if enabled else None,
                "error": data.get("error") if enabled else None,
                "next_check": self.next_check(now),
                "releases_url": RELEASES_URL,
                "changelog_url": CHANGELOG_URL,
                "automation": AUTOMATION_NOTE,
            }


def insights(status: dict) -> list[dict]:
    """Hinweis für die Übersicht – nur, wenn eingeschaltet und wirklich neuer."""
    if not status.get("available"):
        return []
    latest = status.get("latest") or {}
    version = latest.get("version", "?")
    jump = status.get("skipped") if isinstance(status.get("skipped"), dict) else None
    text = (f"Installiert ist {status.get('current')}, auf GitHub gibt es {version} („{latest.get('title', '')}“). "
            "Was neu ist, steht im Changelog und im Release. ")
    if jump and jump.get("count"):
        count = jump["count"]
        text += (f"Du überspringst {'mindestens ' if jump.get('more') else ''}{count} "
                 f"{'Version' if count == 1 else 'Versionen'} – lies auch deren Update-Hinweise in der README"
                 + (f" ({', '.join(link['label'] for link in jump.get('links') or [])})" if jump.get("links") else "")
                 + ". ")
    notes = (jump or {}).get("notes") or []
    if notes:
        text += ("Achtung beim Update: " + " · ".join(f"{n['version']}: {n['note']}" for n in notes) + ". "
                 "Lies die Release-Notizen, bevor du das Image tauschst. ")
    elif latest.get("attention"):
        text += (f"Achtung beim Update: {latest.get('attention_note') or 'der Release-Text nennt Punkte, die du vorher lesen solltest'}. "
                 "Lies die Release-Notizen, bevor du das Image tauschst. ")
    text += ("Aktualisieren: neues Image ziehen und den Container neu erstellen (docker compose pull && docker compose up -d) – "
             "Einstellungen und Verlauf liegen im Volume. " + AUTOMATION_NOTE)
    return [{
        # Immer „info“: Ein Update ändert nichts an der Zeit – die Ampel und das Zählbadge bleiben ruhig.
        "level": "info",
        "key": "update_available",
        "title": f"Neue Version {version} verfügbar"
                 + (" – Achtung beim Update" if status.get("attention") else "")
                 + (f" · {skipped_text(jump)}" if skipped_text(jump) else ""),
        "text": text,
        "action": "settings",
        "link": latest.get("url") or RELEASES_URL,
    }]


# ---------------------------------------------------------------------------
# Thread
# ---------------------------------------------------------------------------

CHECKER: Checker | None = None
_START_LOCK = threading.Lock()


def _enabled_from_settings() -> bool:
    import settings
    return bool(settings.values().get("update_check"))


def _emit(*args) -> None:
    try:
        import events
        events.emit(*args)
    except Exception:
        pass


def checker(version: str = "") -> Checker:
    global CHECKER
    with _START_LOCK:
        if CHECKER is None:
            CHECKER = Checker(version, _enabled_from_settings, emit=_emit)
        elif version:
            CHECKER.version = version
        return CHECKER


def run(check: Checker, stop: threading.Event | None = None, interval: float = TICK) -> None:
    stop = stop or threading.Event()
    while not stop.is_set():
        try:
            check.tick()
        except Exception as exc:  # nie den Thread verlieren
            print(f"[web] Update-Hinweis nicht geprüft: {exc}", flush=True)
        stop.wait(interval)


def start(version: str) -> threading.Thread:
    """Thread starten. Ausgeschaltet prüft er nur einmal pro Minute die Einstellung – ohne Netz."""
    thread = threading.Thread(target=run, args=(checker(version),), daemon=True, name="update-check")
    thread.start()
    return thread


def status() -> dict:
    return checker().status()
