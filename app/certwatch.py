"""Ablaufwächter für das Zertifikat des eigenen NTS-Servers (1.13).

Stufen: cert/warn bei 30, 14, 7 und 1 Tag Restlaufzeit, cert/crit, sobald es abgelaufen ist. Jede
Stufe eines Zertifikats wird einmal gemeldet, danach höchstens einmal je Woche erinnert. Kommt ein
neues Zertifikat (anderes not_after), solange eine Warnung offen ist, folgt cert/info „behoben“.

ACME-Clients (certbot, acme.sh, Caddy, Traefik, lego) erneuern ein Zertifikat, wenn noch etwa ein
Drittel der Laufzeit übrig ist – bei 90 Tagen also 30 Tage vor Ablauf, bei kurzlebigen Zertifikaten
entsprechend später. Damit nicht jede planmäßige Erneuerung kurz als Warnung auftaucht, gilt eine
Stufe erst, wenn diese Erneuerung seit einem Tag fällig ist (Laufzeit bekannt: notBefore). Stufen
oberhalb des Erneuerungszeitpunkts entfallen dann ganz: Bei 90 Tagen Laufzeit kommt die 30-Tage-Stufe
bei 29 Tagen (die Erneuerung ist seit einem Tag überfällig), bei 47 Tagen beginnt es mit der Stufe
14 Tage, bei 6 Tagen gibt es nur die Stufe 1 Tag und „abgelaufen“. Ohne bekannte Laufzeit gelten die
Stufen wie angegeben.

Alle Meldungen eines Zertifikats haben denselben Betreff; jede neue Stufe und jede Erinnerung trägt
data.remind, damit sie trotz offenem Problem an die Benachrichtigungskanäle geht (notify.ChannelRouter).

Beim ersten Aufruf nach einem Neustart wird im Ereignisprotokoll nachgesehen, was schon gemeldet
wurde – ein Neustart erzeugt so keine zweite Meldung. Gilt die Uhr nicht ausdrücklich als plausibel
(chrony meldet sie als synchron, events.clock_state() ist True), wird nichts gemeldet: Ein falsches
Datum (Pi ohne RTC kurz nach dem Start) ergäbe sonst „abgelaufen“. Geht die Stufe ohne neues
Zertifikat zurück (die Uhr war doch falsch), wird die offene Meldung als „behoben“ geschlossen.

Nur Standardbibliothek, keine Netzverbindung; das Modul liest keine Dateien.
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable

STAGES = (30, 14, 7, 1)            # Tage Restlaufzeit, ab denen cert/warn kommt
WARN_DAYS = 21                     # Hinweis in der Übersicht (insights) ab dieser Restlaufzeit
RENEW_SHARE = 1 / 3                # ACME erneuert bei etwa einem Drittel Restlaufzeit
RENEW_GRACE_DAYS = 1.0             # … und hat dafür einen Tag Zeit, bevor gewarnt wird
REMIND_SECONDS = 7 * 86400         # Erinnerung höchstens wöchentlich
LOOKBACK_SECONDS = 400 * 86400     # so weit zurück wird nach einem Neustart im Protokoll gesucht
STAGE_TOLERANCE_DAYS = 0.5         # siehe stage()
FUTURE_SLACK_SECONDS = 3600        # gemerkte Meldezeiten weiter in der Zukunft stammen von einer falschen Uhr
WATCH_ID = "nts_cert"
SUBJECT = "nts"


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value) else None


def renew_limit(not_before: Any, not_after: Any) -> float | None:
    """Restlaufzeit in Tagen, ab der eine planmäßige ACME-Erneuerung überfällig ist; None ohne Laufzeit."""
    start, end = _num(not_before), _num(not_after)
    if start is None or end is None or end <= start:
        return None
    lifetime = (end - start) / 86400
    limit = lifetime * RENEW_SHARE - RENEW_GRACE_DAYS
    return limit if limit > 0 else lifetime * RENEW_SHARE / 2


def renew_at(not_before: Any, not_after: Any) -> float | None:
    """Restlaufzeit in Tagen, bei der ACME planmäßig erneuert (ein Drittel der Laufzeit); None ohne Laufzeit."""
    start, end = _num(not_before), _num(not_after)
    if start is None or end is None or end <= start:
        return None
    return (end - start) / 86400 * RENEW_SHARE


def warn_days(not_before: Any = None, not_after: Any = None) -> float:
    """Schwelle des Übersichtshinweises: 21 Tage, bei kurzer Laufzeit früher nicht (siehe renew_limit)."""
    limit = renew_limit(not_before, not_after)
    return WARN_DAYS if limit is None else round(min(WARN_DAYS, limit), 1)


def stage(days_left: Any, not_before: Any = None, not_after: Any = None) -> str | None:
    """Stufe zur Restlaufzeit: "expired", "1", "7", "14", "30" oder None (alles gut)."""
    days = _num(days_left)
    if days is None:
        return None
    if days < 0:
        return "expired"
    limit = renew_limit(not_before, not_after)
    if limit is not None and days > limit:
        return None
    # Stufen oberhalb des Erneuerungszeitpunkts gibt es nicht (Toleranz: Let's Encrypt stellt eine Stunde
    # zurückdatiert aus, 90 Tage Laufzeit ergeben so knapp über 30 Tage).
    top = None if limit is None else renew_at(not_before, not_after) + STAGE_TOLERANCE_DAYS
    reached = [value for value in STAGES if days <= value and (top is None or value <= top)]
    return str(min(reached)) if reached else None


# Rangfolge der Stufen: je kleiner, desto dringender (für „Stufe ging zurück“ nach einer Uhrkorrektur).
_RANK = {"expired": 0, "1": 1, "7": 2, "14": 3, "30": 4, None: 5}


def title_for(level_stage: str, days: float) -> str:
    if level_stage == "expired":
        return "NTS-Zertifikat abgelaufen"
    if days <= 1:
        return "NTS-Zertifikat läuft in weniger als einem Tag ab"
    return f"NTS-Zertifikat läuft in {math.ceil(days)} Tagen ab"


class NtsCertWatch:
    """Schreibt cert/warn, cert/crit und cert/info („behoben“) für das NTS-Zertifikat.

    emit wie events.emit, recent(since) wie events.query(since=…, kinds=["cert"]), plausible wie
    events.clock_plausible – alles eingespeist, damit die Tests eine gefälschte Uhr nutzen können.
    """

    def __init__(self, emit: Callable[..., Any], recent: Callable[[float], list[dict]],
                 plausible: Callable[[], bool] | None = None) -> None:
        self._emit = emit
        self._recent = recent
        self._plausible = plausible
        self._sent: dict[str, float] = {}
        self._not_after: float | None = None
        self._open = False
        self._stage: str | None = None     # zuletzt gemeldete Stufe (solange offen)
        self._loaded = False

    def _load(self, now: float) -> None:
        self._loaded = True
        try:
            rows = self._recent(now - LOOKBACK_SECONDS)
        except Exception:
            return
        newest = None
        for event in rows or []:
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if data.get("watch") != WATCH_ID:
                continue
            t = _num(event.get("t")) or 0.0
            key = data.get("key")
            if isinstance(key, str) and key:
                self._sent[key] = max(self._sent.get(key, 0.0), t)
            if newest is None or t > newest[0]:
                newest = (t, event, data)
        if newest is not None:
            _, event, data = newest
            self._not_after = _num(data.get("not_after"))
            self._open = event.get("level") in ("warn", "crit")
            stage_value = data.get("stage")
            self._stage = stage_value if self._open and stage_value in _RANK else None

    def _clock_ok(self) -> bool:
        if self._plausible is None:
            import events  # spät: das Modul bleibt ohne Datenbank testbar
            # Nur ein ausdrückliches „plausibel“ von chrony zählt; unbekannt (chronyd noch nicht oben) = abwarten.
            return events.clock_state() is True
        return bool(self._plausible())

    def check(self, nts: dict[str, Any] | None, now: float | None = None) -> str | None:
        """Prüft den Zustand aus chrony.nts_server_status. Liefert die geschriebene Stufe ("resolved" für
        „behoben“) oder None, wenn nichts geschrieben wurde. Wirft nie."""
        try:
            return self._check(nts or {}, time.time() if now is None else now)
        except Exception:
            return None

    def _check(self, nts: dict[str, Any], now: float) -> str | None:
        not_after = _num(nts.get("not_after"))
        if not nts.get("enabled") or not_after is None:
            return None
        if not self._clock_ok():
            return None
        if not self._loaded:
            self._load(now)
        not_before = nts.get("not_before")
        days = (not_after - now) / 86400
        current = stage(days, not_before, not_after)
        # Meldezeiten aus der Zukunft (Uhr war vorgestellt) verwerfen – sonst bliebe die Stufe stumm.
        for key in [k for k, t in self._sent.items() if t > now + FUTURE_SLACK_SECONDS]:
            del self._sent[key]
        resolved = False
        if self._not_after is not None and self._not_after != not_after:
            was_open = self._open
            self._not_after, self._open, self._stage = not_after, False, None
            if was_open:
                self._emit("cert", "info", "NTS-Zertifikat erneuert – Ablaufwarnung behoben",
                           {"subject": SUBJECT, "watch": WATCH_ID, "not_after": int(not_after),
                            "key": f"{int(not_after)}:ok", "resolves": True})
                resolved = True
        elif self._open and _RANK.get(current, 5) > _RANK.get(self._stage, 5):
            # Gleiches Zertifikat, aber weniger dringend als gemeldet: Die Uhr stand vorher falsch.
            self._open, self._stage = False, None
            self._emit("cert", "info", "Ablaufwarnung zum NTS-Zertifikat aufgehoben – Systemuhr korrigiert",
                       {"subject": SUBJECT, "watch": WATCH_ID, "not_after": int(not_after),
                        "key": f"{int(not_after)}:ok", "resolves": True})
            resolved = True
            if current is not None:
                self._sent.pop(f"{int(not_after)}:{current}", None)   # die richtige Stufe gleich (wieder) melden
        self._not_after = not_after
        if current is None:
            return "resolved" if resolved else None
        key = f"{int(not_after)}:{current}"
        if now - self._sent.get(key, 0.0) < REMIND_SECONDS:
            return None
        self._sent[key] = now
        self._open, self._stage = True, current
        level = "crit" if current == "expired" else "warn"
        # remind: neue Stufe oder Erinnerung geht trotz offenem Problem an die Kanäle (notify.ChannelRouter).
        self._emit("cert", level, title_for(current, days),
                   {"subject": SUBJECT, "watch": WATCH_ID, "key": key, "stage": current,
                    "not_after": int(not_after), "days_left": round(days, 1), "remind": True})
        return current
