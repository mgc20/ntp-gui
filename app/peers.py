"""Verbund eigener Instanzen (1.14): andere EIGENE ntp-gui-Instanzen eintragen und ihren Kurzzustand zeigen.

Wer mehrere Zeitserver betreibt (zu Hause, im Ferienhaus, im Verein), kann sie sich gegenseitig zeigen lassen.
Das Prinzip ist bewusst einfach und bleibt in deiner Hand:

* Pull, selbst gehostet, opt-in: Auf der Gegenstelle legst du einen API-Schlüssel mit Recht „summary“ an und
  trägst ihn hier mit Name und Dashboard-Adresse ein (System → Instanzen). Es gibt keinen zentralen Dienst,
  keine automatische Entdeckung und keinen Server des Projekts – nur Verbindungen zwischen deinen Instanzen.
* Ohne Eintrag passiert nichts: kein Thread, keine DNS-Abfrage, keine Verbindung (tests/test_peers.py mit
  Socket-Attrappe). Der Abfrage-Thread startet mit dem ersten Eintrag und endet mit dem letzten.
* Je Gegenstelle alle INTERVAL Sekunden, gestaffelt: ``GET <Adresse>/api/v1/summary`` (egress-Zweck
  „federation“, leere Feldliste – hinaus geht nur der Schlüssel der Gegenstelle im Authorization-Kopf).
* Zielschutz wie bei den Benachrichtigungen: Prüfung der Adresse NACH der Namensauflösung (netguard,
  OUTBOUND_TARGETS – Standard lan, Loopback nur mit „loopback“, Link-local und Metadaten-Dienste nie), keine
  Weiterleitungen, keine Proxys aus der Umgebung, Gesamtfrist TIMEOUT, Antwort höchstens MAX_RESPONSE Byte.
  Über http:// geht der Schlüssel nur an Adressen im eigenen Netz (privat, VPN wie WireGuard/Tailscale);
  sonst ist https:// Pflicht.
* Die Antwort muss genau das Schema von summary.py haben (schema_version 1, feste Werte für Urteil und Zustand,
  Zahlen in festen Bereichen); jeder Text läuft durch textsafe. Sonst: „Gegenstelle liefert ungültige Daten“.
* Der Schlüssel ist ein Geheimnis wie ein Kanal-Token: nie in einer Antwort der API (nur „gesetzt“), nie in
  der Sicherung (eigene Tabelle federation_peers, nicht auf der Allowlist von backup.py), im Diagnosepaket nur
  „gesetzt“, nie im Ereignisprotokoll. Ändert sich das Ziel (Schema, Host, Port), muss er neu eingegeben werden.
"""

from __future__ import annotations

import ipaddress
import json
import math
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

import egress
import netguard
import notify
import settings
import store
import summary
import textsafe

MAX_PEERS = 16
INTERVAL = 60.0               # s je Gegenstelle
TIMEOUT = 5.0                 # s für alles: Namensauflösung, Verbindung, TLS, Antwort
MAX_RESPONSE = 64 * 1024      # Byte – mehr ist keine Kurzantwort
TICK = 1.0
QUICK_GAP = 10.0              # s: Sofortabfragen nach dem Speichern höchstens so oft (je Instanz, kein Scanner)
BACKOFF_AFTER = 3             # so viele Fehler hintereinander, dann seltener abfragen …
BACKOFF_MAX = 300.0           # … bis höchstens alle 5 min
MAX_KEYS_IN_ANSWER = 32
INVALID_TEXT = "Gegenstelle liefert ungültige Daten"
# Vor dem ersten erfolgreichen Kontakt ein Text für 404, andere HTTP-Status, Weiterleitung und ungültige Daten:
# So verrät ein frisch eingetragenes Ziel nicht genauer, welcher Dienst dort läuft.
FOREIGN_TEXT = ("Gegenstelle antwortet nicht wie ntp-gui ab Version 1.14 – Adresse des Dashboards und Port "
                "prüfen")
_KEY_PREFIX = "Gegenstelle lehnt den Schlüssel ab"
_DATA_PREFIXES = (INVALID_TEXT, "Gegenstelle kennt", "Gegenstelle antwortet mit HTTP", "Weiterleitung abgelehnt")

_ID_RE = re.compile(r"^[a-f0-9]{10}$")
_NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")
_KEY_RE = re.compile(r"^ntpg_[A-Za-z0-9_-]{32}$")
_VERSION_RE = re.compile(r"^[0-9A-Za-z.+_-]{1,32}$")

_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS federation_peers (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        url TEXT NOT NULL,
        key TEXT NOT NULL,
        created REAL NOT NULL,
        updated REAL NOT NULL
    );
    """,
]
_READY: dict[str, Any] = {"db": None}
_DB_LOCK = threading.Lock()


class PeerError(ValueError):
    """Eingabe ungültig (→ HTTP 422) – kurzer deutscher Text ohne Schlüssel."""


class FetchError(Exception):
    """Abfrage gescheitert – kurzer deutscher Text ohne Adresse und Schlüssel."""


def _ensure() -> None:
    db = store.path()
    if _READY["db"] != db:
        store.migrate("peers", _SCHEMA)
        _READY["db"] = db


# ---------------------------------------------------------------------------
# Eingaben prüfen
# ---------------------------------------------------------------------------

def _blocked(host: str, env: dict | None = None) -> str | None:
    """Gesperrtes Ziel schon in der Adresse (IP in jeder Schreibweise oder localhost)? Klartext-Grund."""
    target = netguard.literal(host)
    if target is None and (host == "localhost" or host.endswith(".localhost")):
        target = ipaddress.ip_address("127.0.0.1")
    if target is None:
        return None
    why = netguard.reason(target, "notify", env)
    if why is None:
        return None
    hint = (" Für eine zweite Instanz auf demselben Rechner OUTBOUND_TARGETS=loopback in der Compose-Datei setzen."
            if netguard.unwrap(target).is_loopback else "")
    return f"Dieses Ziel ist gesperrt ({why}).{hint}"


def validate_url(text: Any, env: dict | None = None) -> str:
    """Dashboard-Adresse der Gegenstelle: http(s)://Host[:Port][/Präfix] – ohne Abfrage, Fragment, Zugangsdaten."""
    url = str(text if text is not None else "").strip()
    if not settings.http_url_ok(url, max_len=300):
        raise PeerError("Adresse: http:// oder https:// mit Hostname bzw. IP, ohne Leerzeichen und ohne "
                        "Benutzer/Passwort, z. B. http://192.168.1.20:8080 oder https://zeit.example.org")
    parts = urllib.parse.urlsplit(url)
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise PeerError("Adresse: nur die Adresse des Dashboards, ohne ?… und #…")
    scheme, host, _port = notify._origin(url)
    blocked = _blocked(host, env)
    if blocked:
        raise PeerError(f"Adresse: {blocked}")
    # IP-Adressen lassen sich schon hier prüfen. Namen (zeit.fritz.box, MagicDNS *.ts.net …) prüft die Abfrage
    # nach der Namensauflösung: Zeigt der Name nicht ins eigene Netz, geht der Schlüssel nicht hinaus.
    if scheme == "http" and netguard.literal(host) is not None and not notify.local_host(host):
        raise PeerError("Über http:// geht der Schlüssel nur an Adressen im eigenen Netz (privat oder VPN wie "
                        "WireGuard/Tailscale) – für eine öffentliche Adresse bitte https:// verwenden.")
    path = parts.path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, parts.netloc, path, "", ""))


def validate(data: Any, existing: dict | None = None, env: dict | None = None) -> dict:
    """Eingabe aus dem Dashboard → gespeicherte Felder. key fehlt/None → bisherigen behalten (nur bei gleichem
    Ziel: Schema, Host, Port); sonst neu. Ein leerer Schlüssel ist nicht erlaubt – ohne geht keine Abfrage."""
    if not isinstance(data, dict):
        raise PeerError("JSON-Objekt erwartet")
    base = dict(existing or {})
    name = " ".join(str(data.get("name", base.get("name", "")) or "").split())
    if not _NAME_RE.match(name):
        raise PeerError("Name: 1 bis 64 Zeichen, ohne Steuerzeichen")
    raw_url = data.get("url")
    url = validate_url(raw_url if raw_url not in (None, "") else base.get("url", ""), env)
    key = data.get("key")
    if key is None or (isinstance(key, str) and not key.strip() and base.get("key")):
        key = str(base.get("key") or "")
        if not key:
            raise PeerError("Schlüssel: bitte den API-Schlüssel der Gegenstelle mit Recht „summary“ eintragen")
        if notify._origin(url) != notify._origin(str(base.get("url") or "")):
            # Sonst ließe sich das Ziel auf einen fremden Server umbiegen, der den gespeicherten Schlüssel bekäme.
            raise PeerError("Ziel geändert – der gespeicherte Schlüssel geht nicht an ein neues Ziel. "
                            "Bitte den Schlüssel neu eingeben.")
    key = str(key).strip()
    if not _KEY_RE.match(key):
        raise PeerError("Schlüssel: API-Schlüssel der Gegenstelle in der Form ntpg_… (dort unter System → "
                        "Einstellungen → Dashboard & Zugang → API-Schlüssel mit Recht „summary“ anlegen)")
    return {"name": name, "url": url, "key": key}


# ---------------------------------------------------------------------------
# Speicher
# ---------------------------------------------------------------------------

_COLUMNS = ("id", "name", "url", "key", "created", "updated")


def list_raw() -> list[dict]:
    """Alle Einträge MIT Schlüssel – nur für den Abfrage-Thread, nie für eine Antwort."""
    _ensure()
    rows = store.query("SELECT " + ", ".join(_COLUMNS) + " FROM federation_peers ORDER BY created, id")
    return [dict(zip(_COLUMNS, row)) for row in rows]


def count() -> int:
    try:
        return len(list_raw())
    except Exception:  # noqa: BLE001
        return 0


def _get(peer_id: str) -> dict | None:
    return next((p for p in list_raw() if p["id"] == peer_id), None)


def save_peer(data: Any) -> dict:
    """Anlegen (ohne id) oder ändern (mit id). Gibt den öffentlichen Eintrag zurück (ohne Schlüssel)."""
    if not isinstance(data, dict):
        raise PeerError("JSON-Objekt erwartet")
    with _DB_LOCK:
        peer_id = str(data.get("id") or "").strip()
        now = time.time()
        if peer_id:
            existing = _get(peer_id) if _ID_RE.match(peer_id) else None
            if existing is None:
                raise PeerError("Diesen Eintrag gibt es nicht (mehr)")
            clean = validate(data, existing)
            with store.transaction() as conn:
                conn.execute("UPDATE federation_peers SET name=?, url=?, key=?, updated=? WHERE id=?",
                             (clean["name"], clean["url"], clean["key"], now, peer_id))
            title = "Eigene Instanz geändert"
        else:
            if len(list_raw()) >= MAX_PEERS:
                raise PeerError(f"Höchstens {MAX_PEERS} eigene Instanzen")
            clean = validate(data)
            peer_id = secrets.token_hex(5)
            with store.transaction() as conn:
                conn.execute("INSERT INTO federation_peers(id, name, url, key, created, updated) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (peer_id, clean["name"], clean["url"], clean["key"], now, now))
            title = "Eigene Instanz eingetragen"
    _emit("settings", "info", f"{title}: {peer_id}", {"peer": peer_id})  # nur die Kennung, nie Adresse/Schlüssel
    poller().reset(peer_id)
    ensure_running()
    return public(_get(peer_id) or {"id": peer_id, **clean})


def delete_peer(peer_id: Any) -> bool:
    peer_id = str(peer_id or "")
    if not _ID_RE.match(peer_id):
        return False
    with _DB_LOCK:
        _ensure()
        removed = store.execute("DELETE FROM federation_peers WHERE id=?", (peer_id,))
    if removed:
        poller().forget(peer_id)
        _emit("settings", "info", f"Eigene Instanz entfernt: {peer_id}", {"peer": peer_id})
    return bool(removed)


def public(peer: dict, status: dict | None = None) -> dict:
    """Eintrag für UI/API: Schlüssel nur als „gesetzt“."""
    return {"id": peer["id"], "name": peer["name"], "url": peer["url"], "key_set": bool(peer.get("key")),
            "status": status if status is not None else poller().status_of(peer["id"])}


# ---------------------------------------------------------------------------
# Antwort der Gegenstelle prüfen
# ---------------------------------------------------------------------------

def _no_duplicates(pairs: list) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("doppelter Schlüssel")
        out[key] = value
    return out


def _reject_constant(_name: str):
    raise ValueError("NaN/Infinity")


def _int_or_none(value: Any, low: int, high: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError("Zahl außerhalb des Bereichs")
    return value


def _seconds_or_none(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Zahl erwartet")
    value = float(value)
    if not math.isfinite(value) or abs(value) >= 1e6:
        raise ValueError("Zahl außerhalb des Bereichs")
    return value


def _bool_or_none(value: Any) -> bool | None:
    if value is None or isinstance(value, bool):
        return value
    raise ValueError("Wahrheitswert erwartet")


def _choice_or_none(value: Any, allowed: tuple, required: bool = False) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or value not in allowed:
        raise ValueError("unbekannter Wert")
    return value


def parse_summary(raw: bytes) -> dict:
    """Antwort von GET /api/v1/summary → geprüfter Kurzzustand. Wirft FetchError(INVALID_TEXT …).

    Streng: JSON-Objekt ohne doppelte Schlüssel, schema_version genau summary.SCHEMA_VERSION, verdict und
    state aus den festen Listen, Zahlen in festen Bereichen, Texte begrenzt und durch textsafe. Unbekannte
    Felder fallen weg (höchstens MAX_KEYS_IN_ANSWER)."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_RESPONSE:
        raise FetchError(f"{INVALID_TEXT} (Antwort größer als {MAX_RESPONSE // 1024} KB)")
    try:
        data = json.loads(bytes(raw).decode("utf-8"), object_pairs_hook=_no_duplicates,
                          parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise FetchError(f"{INVALID_TEXT} (kein gültiges JSON)") from None
    if not isinstance(data, dict) or len(data) > MAX_KEYS_IN_ANSWER:
        raise FetchError(f"{INVALID_TEXT} (falsches Schema)")
    version = data.get("schema_version")
    if isinstance(version, bool) or version != summary.SCHEMA_VERSION:
        raise FetchError(f"{INVALID_TEXT} (falsches Schema)")
    try:
        verdict = _choice_or_none(data.get("verdict"), summary.VERDICTS, required=True)
        state = _choice_or_none(data.get("state"), summary.STATES, required=True)
        out: dict[str, Any] = {
            "schema_version": summary.SCHEMA_VERSION,
            "verdict": verdict,
            "state": state,
            "hints": _int_or_none(data.get("hints"), 0, 100000),
            "stratum": _int_or_none(data.get("stratum"), 1, 15),
            "offset_s": _seconds_or_none(data.get("offset_s")),
            "error_bound_s": _seconds_or_none(data.get("error_bound_s")),
            "reference": _choice_or_none(data.get("reference"), summary.REFERENCES),
            "gps_fix": _bool_or_none(data.get("gps_fix")),
            "holdover": _bool_or_none(data.get("holdover")),
            "generated": _int_or_none(data.get("generated"), 0, 2 ** 40),
        }
        version_text = data.get("version")
        if version_text is not None and not isinstance(version_text, str):
            raise ValueError("Text erwartet")
        title = data.get("title")
        if title is not None and not isinstance(title, str):
            raise ValueError("Text erwartet")
    except ValueError:
        raise FetchError(f"{INVALID_TEXT} (falsches Schema)") from None
    version_text = textsafe.clean(version_text, 32) if version_text else ""
    out["version"] = version_text if _VERSION_RE.match(version_text) else None
    title = textsafe.clean(title, summary.TITLE_MAX) if title else ""
    out["title"] = title or None
    return out


# ---------------------------------------------------------------------------
# Abfrage
# ---------------------------------------------------------------------------

def _describe(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        code = exc.code
        if 300 <= code < 400:
            return f"Weiterleitung abgelehnt (HTTP {code}) – trag die Adresse des Dashboards direkt ein"
        if code in (401, 403):
            return (f"Gegenstelle lehnt den Schlüssel ab (HTTP {code}) – dort einen Schlüssel mit Recht "
                    "„summary“ anlegen und hier eintragen")
        if code == 404:
            return "Gegenstelle kennt den Kurzzustand nicht (HTTP 404) – läuft dort ntp-gui ab Version 1.14?"
        return f"Gegenstelle antwortet mit HTTP {code}"
    text = notify._describe(exc)
    if text.startswith("Zeitüberschreitung"):
        return _timeout_text()
    return text


def _timeout_text() -> str:
    return f"Zeitüberschreitung ({int(TIMEOUT)} s)"


def fetch(base_url: str, key: str, timeout: float = TIMEOUT) -> dict:
    """Kurzzustand einer Gegenstelle holen und prüfen. Wirft FetchError (kurz, deutsch, ohne Adresse/Schlüssel)."""
    try:
        url, headers = egress.federation_request(base_url, key)
    except egress.FederationRejected as exc:
        raise FetchError(str(exc)) from None
    if not settings.http_url_ok(url, max_len=340):
        raise FetchError("Adresse ungültig")
    _scheme, host, _port = notify._origin(url)
    blocked = _blocked(host)
    if blocked:
        raise FetchError(blocked)
    # Der Schlüssel steht im Klartext im Kopf: über http:// nur an Adressen im eigenen Netz (nach der Auflösung).
    plain = urllib.parse.urlsplit(url).scheme == "http"
    deadline = notify._Deadline(timeout, local_only=plain)
    request = urllib.request.Request(url, headers=headers, method="GET")
    opener = notify._opener(deadline)
    opener.addheaders = []  # kein „Python-urllib/3.x“
    body = bytearray()
    try:
        with opener.open(request, timeout=timeout) as response:
            while len(body) <= MAX_RESPONSE and not deadline.fired:
                chunk = response.read(min(8192, MAX_RESPONSE + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
        if deadline.fired:
            raise FetchError(_timeout_text())
    except FetchError:
        raise
    except (notify.DeliveryError, urllib.error.URLError) as exc:
        reason = exc if isinstance(exc, notify.DeliveryError) else getattr(exc, "reason", None)
        if isinstance(exc, urllib.error.HTTPError):
            raise FetchError(_describe(exc)) from None
        if not isinstance(reason, notify.DeliveryError):
            raise FetchError(_timeout_text() if deadline.fired else _describe(exc)) from None
        text = str(reason)
        if text.startswith("Token über http://"):
            text = ("Über http:// geht der Schlüssel nur an Adressen im eigenen Netz – dieser Name zeigt nicht ins "
                    "eigene Netz. Bitte https:// verwenden.")
        elif text.startswith("Weiterleitung abgelehnt"):
            text = text.replace("Zieladresse", "Adresse des Dashboards")
        raise FetchError(text) from None
    except Exception as exc:  # noqa: BLE001 – alles wird zu einer kurzen Meldung
        raise FetchError(_timeout_text() if deadline.fired else _describe(exc)) from None
    finally:
        deadline.close()
    return parse_summary(bytes(body))


# ---------------------------------------------------------------------------
# Zeitplan und Zustand
# ---------------------------------------------------------------------------

def error_kind(text: str) -> str:
    """Art eines Abfragefehlers für die Kachel: key (Schlüssel abgelehnt), data (antwortet, aber nicht wie
    erwartet) oder net (nicht erreichbar, TLS, Zeitüberschreitung, gesperrt)."""
    text = str(text or "")
    if text.startswith(_KEY_PREFIX):
        return "key"
    if text.startswith(_DATA_PREFIXES) or text == FOREIGN_TEXT:
        return "data"
    return "net"


class Poller:
    """Fragt jede Gegenstelle alle INTERVAL s ab, gestaffelt über das Intervall, nacheinander in einem Thread.
    Nach BACKOFF_AFTER Fehlern hintereinander seltener (bis BACKOFF_MAX), damit hängende Gegenstellen die Runde
    nicht dauerhaft verlängern. tick() ist billig."""

    def __init__(self, load: Callable[[], list[dict]] = list_raw, fetcher: Callable[..., dict] = fetch,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time) -> None:
        self.load = load
        self.fetcher = fetcher
        self.clock = clock
        self.wall = wall
        self.lock = threading.Lock()
        self.due: dict[str, float] = {}
        self.results: dict[str, dict] = {}
        self.quick_after = float("-inf")  # frühester Zeitpunkt der nächsten Sofortabfrage
        self.generation: dict[str, int] = {}  # steigt mit jedem reset(): Ergebnis zu einem alten Ziel verwerfen

    @staticmethod
    def _blank() -> dict:
        return {"state": "pending", "last_attempt": None, "last_ok": None, "error": None, "error_kind": None,
                "failures": 0, "summary": None}

    def reset(self, peer_id: str) -> None:
        """Neuer oder geänderter Eintrag: Zustand verwerfen und bald abfragen – gedrosselt. Sofortabfragen gibt es
        höchstens alle QUICK_GAP s (für alle Einträge zusammen); sonst wartet der Eintrag, aber nie länger als
        bis zum normalen Takt. Häufiges Speichern erzeugt so keine schnelle Folge von Abfragen."""
        with self.lock:
            now = self.clock()
            self.results.pop(peer_id, None)
            self.generation[peer_id] = self.generation.get(peer_id, 0) + 1
            when = max(now, self.quick_after)
            if when <= now + INTERVAL:
                self.quick_after = when + QUICK_GAP
            self.due[peer_id] = min(when, now + INTERVAL)

    def poke(self, peer_id: str) -> None:
        """Gleich abfragen – nur für Tests und den Start; Speichern geht über reset()."""
        with self.lock:
            self.due[peer_id] = self.clock()

    def forget(self, peer_id: str) -> None:
        with self.lock:
            self.due.pop(peer_id, None)
            self.results.pop(peer_id, None)
            self.generation.pop(peer_id, None)

    def status_of(self, peer_id: str) -> dict:
        with self.lock:
            res = dict(self.results.get(peer_id) or self._blank())
        if res.get("summary") is not None:
            res["summary"] = dict(res["summary"])
        return res

    def _schedule(self, peers: list[dict]) -> list[dict]:
        """Fällige Einträge. Neue bekommen einen Startpunkt, gestaffelt über das Intervall."""
        now = self.clock()
        ids = [p["id"] for p in peers]
        with self.lock:
            for stale in set(self.due) - set(ids):
                self.due.pop(stale, None)
                self.results.pop(stale, None)
                self.generation.pop(stale, None)
            step = INTERVAL / max(1, len(ids))
            fresh = [pid for pid in ids if pid not in self.due]
            for n, pid in enumerate(fresh):
                self.due[pid] = now + n * step
            return [p for p in peers if self.due.get(p["id"], now) <= now]

    def tick(self) -> int:
        """Fällige Gegenstellen abfragen. Gibt die Zahl der Abfragen zurück."""
        try:
            peers = self.load()
        except Exception:  # noqa: BLE001 – Datenbank kurz nicht lesbar: später nochmal
            return 0
        done = 0
        for peer in self._schedule(peers):
            start = self.clock()
            with self.lock:
                self.due[peer["id"]] = start + INTERVAL
            self._poll(peer, start)
            done += 1
        return done

    def _interval(self, peer_id: str) -> float:
        """Abstand bis zur nächsten Abfrage: INTERVAL; nach BACKOFF_AFTER Fehlern hintereinander doppelt so lang
        je weiterem Fehler, höchstens BACKOFF_MAX – unerreichbare Gegenstellen halten die anderen nicht auf."""
        failures = int((self.results.get(peer_id) or {}).get("failures") or 0)
        if failures < BACKOFF_AFTER:
            return INTERVAL
        return min(BACKOFF_MAX, INTERVAL * 2 ** (failures - BACKOFF_AFTER + 1))

    def _poll(self, peer: dict, start: float | None = None) -> None:
        now = self.wall()
        with self.lock:
            generation = self.generation.get(peer["id"], 0)
        error, result = None, None
        try:
            result = self.fetcher(peer["url"], peer["key"])
        except FetchError as exc:
            error = textsafe.clean(exc, 200)
        except Exception:  # noqa: BLE001 – nie den Thread verlieren
            error = "Abfrage fehlgeschlagen"
        with self.lock:
            if peer["id"] not in self.due or self.generation.get(peer["id"], 0) != generation:
                return  # inzwischen entfernt oder geändert – das Ergebnis gehört zum alten Ziel
            res = self.results.setdefault(peer["id"], self._blank())
            res["last_attempt"] = now
            if error is None:
                res.update(state="ok", last_ok=now, error=None, error_kind=None, failures=0, summary=result)
            else:
                kind = error_kind(error)
                if kind == "data" and res["last_ok"] is None:
                    error = FOREIGN_TEXT
                # Keine alten Werte neben einem Fehler – die Kachel zeigt dann nur den letzten Kontakt.
                res.update(state="error", error=error, error_kind=kind, failures=res["failures"] + 1, summary=None)
            if start is not None and self.due.get(peer["id"]) == start + INTERVAL:  # nicht inzwischen neu gesetzt
                self.due[peer["id"]] = start + self._interval(peer["id"])


# ---------------------------------------------------------------------------
# Thread: läuft nur, solange es mindestens einen Eintrag gibt
# ---------------------------------------------------------------------------

POLLER: Poller | None = None
_THREAD: threading.Thread | None = None
_START_LOCK = threading.Lock()
_STOP = threading.Event()


def _emit(*args) -> None:
    try:
        import events
        events.emit(*args)
    except Exception:  # noqa: BLE001
        pass


def poller() -> Poller:
    global POLLER
    with _START_LOCK:
        if POLLER is None:
            POLLER = Poller()
        return POLLER


def running() -> bool:
    thread = _THREAD
    return thread is not None and thread.is_alive()


def _run(poll: Poller, stop: threading.Event) -> None:
    global _THREAD
    while not stop.is_set():
        with _START_LOCK:
            # Unter der Sperre prüfen: ensure_running() wartet, bis hier entschieden ist.
            if count() == 0:
                if _THREAD is threading.current_thread():
                    _THREAD = None
                return
        try:
            poll.tick()
        except Exception as exc:  # noqa: BLE001 – nie den Thread verlieren
            print(f"[web] Eigene Instanzen: {type(exc).__name__}", flush=True)
        stop.wait(TICK)


def ensure_running() -> bool:
    """Startet den Abfrage-Thread, wenn es Einträge gibt und er noch nicht läuft. True = läuft."""
    global _THREAD
    poll = poller()
    with _START_LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return True
        if count() == 0:
            return False
        _THREAD = threading.Thread(target=_run, args=(poll, _STOP), daemon=True, name="federation")
        _THREAD.start()
        return True


def start() -> bool:
    """Beim Start des Servers: nur mit Einträgen ein Thread – ohne Eintrag keine Verbindung."""
    return ensure_running()


# ---------------------------------------------------------------------------
# API und Diagnose
# ---------------------------------------------------------------------------

def api_payload() -> dict:
    """GET /api/peers: Einträge mit Zustand – Schlüssel nur als „gesetzt“."""
    try:
        peers = list_raw()
    except Exception:  # noqa: BLE001
        peers = []
    return {"peers": [public(p) for p in peers], "limits": {"peers": MAX_PEERS},
            "interval_s": int(INTERVAL), "timeout_s": int(TIMEOUT), "running": running(),
            "outbound_targets": netguard.mode()}


def diagnostics_info() -> dict:
    """Für das Diagnosepaket: nur Anzahl und ob die Schlüssel gesetzt sind – keine Namen, Adressen, Schlüssel."""
    try:
        peers = list_raw()
    except Exception:  # noqa: BLE001
        return {"anzahl": 0}
    states = [poller().status_of(p["id"]).get("state") for p in peers]
    return {"anzahl": len(peers),
            "schluessel": ["gesetzt" if p.get("key") else "" for p in peers],
            "zustand": states}
