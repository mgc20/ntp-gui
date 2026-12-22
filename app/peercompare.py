"""Einstellungen mit einem eigenen Server vergleichen (System → Meine Server).

* Nur auf Klick des Admins, nie im Takt: eine Anfrage ``GET <Adresse>/api/v1/settings`` mit dem Schlüssel, der beim Eintrag
  steht. Fehlt ihm das Recht „read“, sagt die Antwort genau das. Beim anderen Server ändert sich nichts.
* Ausgewertet werden nur die Schlüssel in KEYS: Zahlen, Schalter und Auswahlen ohne Bezug zu Gerät, Netz oder Zugang.
  Alles andere in der Antwort wird nicht angesehen, nicht gespeichert und nicht protokolliert.
* Jeder Wert läuft durch dieselbe Prüfung wie eine Eingabe im Dashboard (settings.validate). Was sie nicht besteht, gilt
  als ungültig und wird nicht gezeigt.
* Übernehmen gibt es hier nicht: Das Dashboard nutzt dafür einzeln den normalen Weg (Vorschau, Speichern, „Rückgängig“).
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable

import egress
import peers
import settings

# Quellenauswahl, Schwellen und Anzeige. Nie hierher: Geheimnisse, Adressen und Quellenlisten, Geräte, Schnittstellen,
# Netz, Zugang, eigene Namen und Titel, Position, Benachrichtigungen, shared_time_*, local_* (tests/test_peercompare.py).
KEYS = ("ntp_pool_maxsources", "ntp_minsources", "clients_alarm_ms", "gps_select", "gps_bound_mode", "gps_autocal",
        "gps_autocal_max_step_ms", "gps_autocal_min_hours", "gnss_guard", "ptp_alarm_ns", "web_refresh_seconds",
        "history_interval", "ready_max_error_ms")
MAX_RESPONSE = 512 * 1024     # Byte – /api/v1/settings hat etwa 80 KB
MAX_FIELDS = 1000
TIMEOUT = 10.0                # s für alles; die Antwort ist größer als der Status
GAP = 5.0                     # s zwischen zwei Abfragen
_BUSY = threading.Lock()
_LAST = {"mono": float("-inf")}


class TooSoon(Exception):
    """Gerade erst verglichen oder noch dabei. retry_after in Sekunden."""

    def __init__(self, retry_after: float) -> None:
        super().__init__("Der letzte Vergleich ist erst wenige Sekunden her")
        self.retry_after = max(1, round(retry_after))


def parse(raw: bytes) -> dict[str, Any]:
    """Antwort von GET /api/v1/settings → {Schlüssel aus KEYS: Rohwert}. Wirft peers.FetchError."""
    try:
        data = json.loads(bytes(raw).decode("utf-8"), object_pairs_hook=peers._no_duplicates,
                          parse_constant=peers._reject_constant)
        fields = data["fields"]
        if not isinstance(fields, list) or not 0 < len(fields) <= MAX_FIELDS:
            raise ValueError("fields")
        out: dict[str, Any] = {}
        for field in fields:
            key = field["key"]
            if key in KEYS:
                if key in out:
                    raise ValueError("doppelt")
                out[key] = field["value"]
        return out
    except (ValueError, KeyError, TypeError, RecursionError):
        raise peers.FetchError(f"{peers.INVALID_TEXT} (falsches Schema)", kind="data") from None


def compare(own: dict[str, Any], other: dict[str, Any]) -> list[dict]:
    """Je Schlüssel aus KEYS: {"key", "own", "other", "state"} mit state same, differs, missing (der andere Server kennt
    die Einstellung nicht) oder invalid (Wert besteht die Prüfung nicht)."""
    rows = []
    for key in KEYS:
        row = {"key": key, "own": own[key], "other": None, "state": "missing"}
        if key in other:
            value = other[key]
            try:
                if not isinstance(value, (bool, int, float, str)):
                    raise ValueError("Typ")
                row["other"] = settings.validate({key: value})[key]
                row["state"] = "same" if row["other"] == own[key] else "differs"
            except Exception:  # noqa: BLE001 – der Text könnte den fremden Wert nennen, darum nicht weitergeben
                row["state"] = "invalid"
        rows.append(row)
    return rows


def fetch(base_url: str, key: str) -> dict[str, Any]:
    try:
        url, headers = egress.federation_request(base_url, key, path=egress.FEDERATION_SETTINGS_PATH)
    except egress.FederationRejected as exc:
        raise peers.FetchError(str(exc)) from None
    return parse(peers.download(url, headers, TIMEOUT, MAX_RESPONSE)[0])


_MESSAGES = {
    "scope": "Der hinterlegte Schlüssel darf nur den Status lesen. Leg auf dem anderen Server einen mit dem Recht „nur "
             "lesen“ an und trag ihn beim Eintrag ein.",
    "key": "Der andere Server lehnt den hinterlegten Schlüssel ab.",
}


def run(peer_id: Any, fetcher: Callable[[str, str], dict] = fetch, clock: Callable[[], float] = time.monotonic) -> dict | None:
    """POST /api/peers/compare. None: Eintrag unbekannt. Bei einem Fehler ok false mit festem Code: scope (dem Schlüssel
    fehlt „read“), key (abgelehnt), data (keine brauchbare Antwort) oder net (nicht erreichbar)."""
    peer = peers.entry(peer_id)
    if peer is None:
        return None
    if not _BUSY.acquire(blocking=False):
        raise TooSoon(GAP)
    try:
        wait = _LAST["mono"] + GAP - clock()
        if wait > 0:
            raise TooSoon(wait)
        _LAST["mono"] = clock()
        try:
            other = fetcher(peer["url"], peer["key"])
        except peers.FetchError as exc:
            kind = exc.kind or peers.error_kind(str(exc))
            text = _MESSAGES.get(kind) or str(exc)
            if kind == "data" and peers.poller().status_of(peer["id"])["last_ok"] is None:
                text = peers.FOREIGN_TEXT   # wie beim Abfragen: nicht verraten, welcher Dienst dort läuft
            return {"ok": False, "id": peer["id"], "error": kind, "message": text, "rows": []}
        return {"ok": True, "id": peer["id"], "error": None, "message": None, "rows": compare(settings.values(), other)}
    finally:
        _BUSY.release()
