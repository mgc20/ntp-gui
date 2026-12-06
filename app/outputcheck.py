"""Ausgabe einfügen und prüfen (1.16, „Im eigenen Netz“): Befund aus der Ausgabe eines Bordmittel-Befehls.

Wer ein Gerät ohne Agent prüfen will, führt dort einen Befehl aus, den das System ohnehin mitbringt, und fügt die
Ausgabe hier ein. Erkannt werden:

* Windows: ``w32tm /query /status`` (auch ``/verbose``) und ``w32tm /query /peers`` – englisch und deutsch
* systemd: ``timedatectl timesync-status`` und ``timedatectl status``
* chrony: ``chronyc -n tracking`` und ``chronyc -n sources`` (ohne ``-n`` mit Namen geht auch)
* ntpd/ntpsec: ``ntpq -pn``

Ergebnis: erkannter Typ und genau ein Befund mit nächstem Schritt („fragt time.windows.com statt ntp-gui“,
„folgt ntp-gui, Abweichung +0,3 ms“ …). Abgeglichen wird gegen die Adressen und Namen dieser Instanz und der
eigenen Instanzen im Verbund (own_targets).

Sicherheit: Nichts wird ausgeführt, aufgelöst oder gespeichert. Der Text ist höchstens MAX_TEXT Bytes groß, wird
zeilenweise mit partition/split gelesen; die wenigen regulären Ausdrücke sind fest, verankert und ohne
verschachtelte Wiederholungen, und sie sehen nur Zeilen bis MAX_LINE Zeichen. Werte aus dem Text, die im Befund
stehen, sind auf druckbare Zeichen und MAX_VALUE Zeichen gekürzt.
"""

from __future__ import annotations

import calendar
import ipaddress
import math
import re
import unicodedata
from typing import Any, Iterable

import clientinfo
import egress

MAX_TEXT = 32 * 1024
MAX_LINE = 512
MAX_VALUE = 80
MAX_ITEMS = 64  # höchstens so viele Quellen/Peers werten wir aus

# Ab dieser Abweichung übernimmt das Gerät die Zeit offenbar nicht (wie die Fehlersuche).
OFFSET_WARN = 0.5
# Ab so langer Zeit ohne Synchronisierung ist der Befund „veraltet“. Die Uhrzeit aus w32tm hat keine Zeitzone –
# daher mit einem halben Tag Spielraum.
STALE_SECONDS = 2 * 86400
TZ_SLACK = 14 * 3600

OK, WARN, CRIT, INFO = "ok", "warn", "crit", "info"

TYPES = {
    "w32tm_status": ("Windows: w32tm /query /status", "windows"),
    "w32tm_peers": ("Windows: w32tm /query /peers", "windows"),
    "w32tm_error": ("Windows: w32tm (Fehlermeldung)", "windows"),
    "timesync_status": ("Linux: timedatectl timesync-status", "timesyncd"),
    "timedatectl_status": ("Linux: timedatectl status", "timesyncd"),
    "chrony_tracking": ("chrony: chronyc tracking", "chrony"),
    "chrony_sources": ("chrony: chronyc sources", "chrony"),
    "ntpq_peers": ("ntpd: ntpq -pn", None),
}

COMMANDS = ["w32tm /query /status /verbose", "w32tm /query /peers", "timedatectl timesync-status",
            "timedatectl status", "chronyc -n tracking", "chronyc -n sources", "ntpq -pn"]

THIS = "ntp-gui"
GEN_HINT = "Passende Einstellungen erzeugt „Clients einrichten“."
NOT_OURS_HINT = ("Ist das doch diese Instanz (z. B. über eine andere Adresse oder einen Namen im DNS), trage unter "
                 "„Eigene Geräte“ die Adresse dieser Instanz ein – dann erkennt die Prüfung sie.")


class OutputError(ValueError):
    """Text nicht prüfbar – code und status für die Antwort."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


# ---------------------------------------------------------------------------
# Eigene Adressen und Namen
# ---------------------------------------------------------------------------

def _norm_name(text: Any) -> str:
    return str(text or "").strip().strip("[]").lower().rstrip(".")


def _ip(text: Any):
    value = str(text or "").strip().strip("[]")
    if not value or len(value) > 45 or "%" in value:
        return None
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return None
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip


def own_targets(addresses: Iterable[Any] = (), names: Iterable[Any] = ()) -> dict:
    """{"addresses": {ip…}, "names": {name…}} – IP-Adressen auch aus names, Loopback und „localhost“ nicht."""
    ips: set = set()
    hosts: set[str] = set()
    for item in list(addresses or []) + list(names or []):
        ip = _ip(item)
        if ip is not None:
            if not (ip.is_loopback or ip.is_unspecified):
                ips.add(ip)
            continue
        name = _norm_name(item)
        if name and name != "localhost" and len(name) <= 253 and " " not in name:
            hosts.add(name)
    return {"addresses": ips, "names": hosts}


def public_name(name: str) -> bool:
    """Bekannter öffentlicher Zeitdienst (time.windows.com, *.pool.ntp.org …)?"""
    n = _norm_name(name)
    return n in egress.PUBLIC_TIME_HOSTS or n.endswith(egress.PUBLIC_TIME_SUFFIXES)


def classify(host: str, own: dict) -> str:
    """ours | public | ip | name | none – wem gehört diese Quelle?"""
    text = _norm_name(host)
    if not text:
        return "none"
    ip = _ip(text)
    if ip is not None:
        return "ours" if ip in own.get("addresses", ()) else ("ip" if not ip.is_global else "public")
    names = own.get("names", ())
    if text in names:
        return "ours"
    first = text.split(".", 1)[0]
    for name in names:
        # Kurzname gegen FQDN: „zeit“ fragt „zeit.home.arpa“ und umgekehrt.
        if ("." not in text and name.split(".", 1)[0] == text) or ("." not in name and first == name):
            return "ours"
    if public_name(text):
        return "public"
    return "name"


# ---------------------------------------------------------------------------
# Eingabe
# ---------------------------------------------------------------------------

def _shown(value: Any) -> str:
    """Wert aus dem Text für den Befund: druckbar, gekürzt."""
    text = "".join(ch for ch in ("" if value is None else str(value)) if ch.isprintable()).strip()
    return text if len(text) <= MAX_VALUE else text[:MAX_VALUE - 1] + "…"


def prepare(text: Any) -> list[str]:
    """Zeilen des eingefügten Texts – wirft OutputError bei leerem, binärem oder zu großem Text."""
    if not isinstance(text, str):
        raise OutputError("VALIDATION", "Feld „text“ fehlt (die eingefügte Ausgabe als Text).")
    size = len(text.encode("utf-8", "surrogatepass"))
    if size > MAX_TEXT:
        raise OutputError("TOO_LARGE", f"Der Text ist zu groß ({size // 1024} KB) – höchstens 32 KB. Füge nur die "
                                       "Ausgabe eines einzelnen Befehls ein.", 413)
    text = text.lstrip("﻿")
    if not text.strip():
        raise OutputError("OUTPUT_EMPTY", "Der Text ist leer – füge die Ausgabe eines der Befehle ein.")
    bad = 0
    for ch in text:
        if ch in "\t\n\r":
            continue
        cat = unicodedata.category(ch)
        if ch == "\x00" or cat == "Cs":
            bad = len(text)
            break
        if cat == "Cc" or ch == "�":
            bad += 1
    if bad > 8 or bad * 100 > len(text):
        raise OutputError("OUTPUT_BINARY", "Das sieht nach Binärdaten aus, nicht nach der Textausgabe eines Befehls.")
    return text.splitlines()


def _key(text: str) -> str:
    return " ".join(text.lower().split())


def key_values(lines: list[str]) -> dict[str, str]:
    """„Schlüssel: Wert“ je Zeile (erster Doppelpunkt; erste Fundstelle gewinnt)."""
    out: dict[str, str] = {}
    for line in lines:
        if len(line) > MAX_LINE or ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = _key(key)
        if key and len(key) <= 64 and key not in out:
            out[key] = value.strip()
    return out


def _get(kv: dict, *names: str, prefix: tuple[str, ...] = ()) -> str | None:
    for name in names:
        if name in kv:
            return kv[name]
    for key, value in kv.items():
        if prefix and key.startswith(prefix):
            return value
    return None


# ---------------------------------------------------------------------------
# Zahlen, Zeitspannen, Daten
# ---------------------------------------------------------------------------

_NUM = re.compile(r"^[+-]?\d{1,12}(?:[.,]\d{1,12})?")
_SPAN_PART = re.compile(r"^([+-]?\d{1,12}(?:\.\d{1,12})?)(ns|us|µs|μs|ms|s|min|h|d|w)$")
_UNITS = {"ns": 1e-9, "us": 1e-6, "µs": 1e-6, "μs": 1e-6, "ms": 1e-3, "s": 1.0, "min": 60.0, "h": 3600.0,
          "d": 86400.0, "w": 604800.0}
_SAMPLE = re.compile(r"^([+-]?\d{1,12}(?:\.\d{1,9})?)(ns|us|ms|s)\b")
_DATE = re.compile(r"(\d{1,4})([./-])(\d{1,2})[./-](\d{1,4})(?:[ T,]{1,3}(\d{1,2}):(\d{2})(?::(\d{2}))?"
                   r"(?:[.,]\d{1,7})?\s?([AaPp]\.?[Mm]\.?)?)?")
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}


def number(text: Any) -> float | None:
    """Führende Zahl („0.0003412s“, „0,03125s“, „-23 (…)“) oder None."""
    match = _NUM.match(str(text or "").strip())
    if not match:
        return None
    value = float(match.group(0).replace(",", "."))
    return value if math.isfinite(value) else None


def integer(text: Any) -> int | None:
    value = number(text)
    return int(value) if value is not None and value == int(value) else None


def timespan(text: Any) -> float | None:
    """systemd-Zeitspanne in Sekunden: „-312us“, „+1.234ms“, „34min 8s“ – None, wenn unbekannt."""
    parts = str(text or "").split()
    if not parts or len(parts) > 6:
        return None
    total, sign = 0.0, 1.0
    for index, part in enumerate(parts):
        match = _SPAN_PART.match(part)
        if not match:
            return None
        value = float(match.group(1))
        if index == 0 and value < 0:
            sign, value = -1.0, -value
        total += abs(value) * _UNITS[match.group(2)]
    return sign * total


def _epoch(year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0) -> float | None:
    if not (1970 <= year <= 2200 and 1 <= month <= 12 and 1 <= day <= 31 and hour < 24 and minute < 60
            and second < 61):
        return None
    if day > calendar.monthrange(year, month)[1]:
        return None
    return float(calendar.timegm((year, month, day, hour, minute, min(second, 59), 0, 0, 0)))


def date_candidates(text: Any) -> list[float]:
    """Mögliche Zeitpunkte (UTC angenommen) einer Datumsangabe aus w32tm – M/T/J und T/M/J sind mehrdeutig."""
    value = str(text or "")
    if len(value) > MAX_LINE:
        return []
    match = _DATE.search(value)
    if not match:
        return []
    a, sep, b, c = match.group(1), match.group(2), int(match.group(3)), match.group(4)
    hour = int(match.group(5) or 0)
    minute, second = int(match.group(6) or 0), int(match.group(7) or 0)
    ampm = (match.group(8) or "").replace(".", "").lower()
    if ampm:
        if not 1 <= hour <= 12:
            return []
        hour = hour % 12 + (12 if ampm == "pm" else 0)
    orders = []
    if len(a) == 4:
        orders.append((int(a), b, int(c)))
    else:
        year = int(c) + (2000 if len(c) == 2 else 0)
        if sep == ".":
            orders.append((year, b, int(a)))
        else:
            orders += [(year, int(a), b), (year, b, int(a))]
    out = []
    for year, month, day in orders:
        stamp = _epoch(year, month, day, hour, minute, second)
        if stamp is not None and stamp not in out:
            out.append(stamp)
    return out


def age_from_date(text: Any, now: float) -> float | None:
    """Kleinstes plausibles Alter in Sekunden (nicht in der Zukunft, mit Zeitzonen-Spielraum) oder None."""
    ages = [now - stamp for stamp in date_candidates(text) if now - stamp >= -TZ_SLACK]
    return max(0.0, min(ages)) if ages else None


def chrony_time(text: Any) -> float | None:
    """„Sun Dec 06 10:15:32 2026“ (UTC, chronyc tracking) → Unix-Zeit."""
    parts = str(text or "").split()
    if len(parts) != 5 or len(parts[3]) != 8:
        return None
    month = _MONTHS.get(parts[1][:3].lower())
    clock = parts[3].split(":")
    try:
        day, year = int(parts[2]), int(parts[4])
        hour, minute, second = (int(x) for x in clock)
    except ValueError:
        return None
    if month is None or year < 1971:
        return None
    return _epoch(year, month, day, hour, minute, second)


def fmt_offset(seconds: float) -> str:
    if abs(seconds) < 0.0001:
        return f"{'−' if seconds < 0 else '+'}{round(abs(seconds) * 1e6)} µs"
    return clientinfo.fmt_offset(seconds)


def fmt_age(seconds: float) -> str:
    seconds = max(0.0, seconds)
    if seconds < 90:
        return f"vor {int(seconds)} s"
    if seconds < 5400:
        return f"vor {int(round(seconds / 60))} min"
    if seconds < 172800:
        return f"vor {int(round(seconds / 3600))} h"
    return f"vor {int(seconds // 86400)} Tagen"


# ---------------------------------------------------------------------------
# Befund
# ---------------------------------------------------------------------------

def _finding(level: str, title: str, text: str, nxt: str | None, *, follows: bool | None = None,
             facts: list | None = None) -> dict:
    return {"level": level, "title": title, "text": text, "next": nxt, "follows": follows,
            "facts": [{"label": label, "value": _shown(value)} for label, value in (facts or []) if value not in
                      (None, "")]}


def _who(host: str, kind: str) -> str:
    shown = _shown(host)
    if kind == "public":
        return f"den öffentlichen Server {shown}"
    return shown


def _foreign(host: str, kind: str, platform_next: str, facts: list, extra: str = "") -> dict:
    """Quelle ist nicht ntp-gui."""
    shown = _shown(host)
    text = f"Das Gerät fragt {_who(host, kind)} statt {THIS}." + extra
    nxt = platform_next + " " + GEN_HINT
    if kind in ("ip", "name"):
        nxt += " " + NOT_OURS_HINT
    return _finding(WARN, f"fragt {shown} statt {THIS}", text, nxt, follows=False, facts=facts)


# --- Windows --------------------------------------------------------------------------------------------------

W32_NEXT = ("Als Administrator den Zeitserver eintragen (w32tm /config /manualpeerlist:… /syncfromflags:manual "
            "/update), danach w32tm /resync /force.")
W32_LOCAL = ("local cmos clock", "free-running system clock", "lokale cmos-uhr", "freilaufende systemuhr")


def _w32_host(value: str) -> str:
    """„time.windows.com,0x9“ → „time.windows.com“; „[2001:db8::1]“ → „2001:db8::1“."""
    first = str(value or "").strip().split()[0] if str(value or "").strip() else ""
    return first.split(",", 1)[0].strip("[]")


def _w32_error(text_lines: list[str]) -> dict | None:
    joined = " ".join(line for line in text_lines if len(line) <= MAX_LINE).lower()
    if "0x80070426" in joined:
        return _finding(CRIT, "Windows-Zeitdienst läuft nicht",
                        "w32tm meldet, dass der Dienst „Windows-Zeitgeber“ (w32time) nicht gestartet ist – Windows "
                        "stellt die Uhr gerade gar nicht.",
                        "Als Administrator „net start w32time“ und „sc config w32time start= auto“ ausführen, danach "
                        "den Zeitserver eintragen. " + GEN_HINT)
    if "0x80070005" in joined:
        return _finding(WARN, "Keine Berechtigung",
                        "w32tm wurde ohne Administratorrechte ausgeführt und zeigt deshalb nichts an.",
                        "Die Eingabeaufforderung bzw. PowerShell „Als Administrator ausführen“ und den Befehl "
                        "wiederholen.")
    return None


def check_w32tm_status(kv: dict, own: dict, now: float) -> dict:
    source_raw = _get(kv, "source", "quelle") or ""
    host = _w32_host(source_raw)
    leap = integer(_get(kv, "leap indicator", "sprungindikator", prefix=("schaltsekunden",)))
    stratum = integer(_get(kv, "stratum"))
    since = number(_get(kv, "time since last good sync time", prefix=("zeit seit der letzten", "zeit seit letzter")))
    last_raw = _get(kv, "last successful sync time", prefix=("letzte erfolgr",)) or ""
    phase = number(_get(kv, "phase offset", "phasendifferenz", "phasenoffset", "phasenverschiebung"))
    error = _get(kv, "last sync error", "letzter synchronisierungsfehler") or ""
    error_code = integer(error)
    never = any(word in last_raw.lower() for word in ("unspecified", "nicht angegeben", "nicht festgelegt"))
    age = since if since is not None and since >= 0 else (None if never else age_from_date(last_raw, now))
    facts = [("Quelle", source_raw.split(",", 1)[0] if source_raw else None),
             ("Stratum", stratum), ("Abweichung", fmt_offset(phase) if phase is not None else None),
             ("Letzte Synchronisierung", "nie" if never else (fmt_age(age) if age is not None else _shown(last_raw)))]
    lower = source_raw.lower().strip()
    if any(lower.startswith(name) for name in W32_LOCAL):
        return _finding(CRIT, f"Quelle: {_shown(source_raw)} – Windows synchronisiert nicht",
                        "Windows nimmt die eigene Hardware-Uhr als Quelle: Die Uhr läuft frei und driftet.",
                        W32_NEXT + " " + GEN_HINT, follows=False, facts=facts)
    if lower.startswith("vm ic time"):
        return _finding(WARN, "Quelle: Zeitsynchronisierung des Hyper-V-Hosts",
                        "Die virtuelle Maschine übernimmt die Zeit vom Hyper-V-Host, nicht von einem Zeitserver.",
                        "Entweder den Host auf ntp-gui stellen oder in den Integrationsdiensten der VM „Zeitsynchronisierung“ "
                        "abschalten und den Zeitserver eintragen. " + GEN_HINT, follows=False, facts=facts)
    if leap == 3 or not host:
        title = "Windows ist nicht synchronisiert"
        return _finding(CRIT, title, "Der Windows-Zeitdienst meldet keine gültige Zeitquelle (Leap Indicator 3).",
                        W32_NEXT + " Danach den Befehl wiederholen. " + GEN_HINT, follows=False, facts=facts)
    kind = classify(host, own)
    stale = age is not None and age - TZ_SLACK * (since is None) > STALE_SECONDS
    stale_text = f" Die letzte Synchronisierung war {fmt_age(age)}." if stale else ""
    if kind != "ours":
        return _foreign(host, kind, W32_NEXT, facts, stale_text)
    if never:
        return _finding(CRIT, f"{THIS} eingetragen, aber noch nie synchronisiert",
                        f"Windows fragt {THIS}, hat aber noch keine Antwort übernommen.",
                        "„w32tm /resync /force“ ausführen. Hilft das nicht: die Fehlersuche „Mein Gerät bekommt keine "
                        "Zeit“ mit der IP-Adresse des Geräts starten (Firewall, erlaubte Netze, UDP-Port 123).",
                        follows=False, facts=facts)
    if error_code not in (None, 0):
        return _finding(WARN, f"{THIS} eingetragen, letzte Synchronisierung mit Fehler",
                        f"w32tm meldet einen Fehler bei der letzten Synchronisierung ({_shown(error)}).",
                        "„w32tm /resync /force“ ausführen; bleibt der Fehler, die Fehlersuche mit der IP-Adresse des "
                        "Geräts starten.", follows=True, facts=facts)
    if stale:
        return _finding(WARN, f"letzte Synchronisierung {fmt_age(age)}",
                        f"Windows fragt {THIS}, hat die Zeit aber seit {fmt_age(age)[4:]} nicht mehr übernommen.",
                        "„w32tm /resync /force“ ausführen und prüfen, ob der Dienst „Windows-Zeitgeber“ läuft. "
                        "Hilft das nicht: Fehlersuche mit der IP-Adresse des Geräts.", follows=True, facts=facts)
    if phase is not None and abs(phase) >= OFFSET_WARN:
        return _finding(WARN, f"folgt {THIS}, aber Abweichung {fmt_offset(phase)}",
                        "Windows fragt diese Instanz, liegt aber deutlich daneben.",
                        "„w32tm /resync /force“ ausführen und den Befehl wiederholen.", follows=True, facts=facts)
    if phase is not None:
        return _finding(OK, f"folgt {THIS}, Abweichung {fmt_offset(phase)}",
                        "Windows übernimmt die Zeit von dieser Instanz.", "Nichts zu tun.", follows=True, facts=facts)
    when = f" Letzte Synchronisierung {fmt_age(age)}." if age is not None else ""
    return _finding(OK, f"folgt {THIS}", "Windows übernimmt die Zeit von dieser Instanz." + when,
                    "Nichts zu tun. Mit „w32tm /query /status /verbose“ zeigt Windows auch die Abweichung.",
                    follows=True, facts=facts)


def parse_w32tm_peers(lines: list[str]) -> tuple[int | None, list[dict]]:
    count = None
    peers: list[dict] = []
    for line in lines:
        if len(line) > MAX_LINE or ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = _key(key), value.strip()
        if key == "#peers":
            count = integer(value)
        elif key == "peer":
            if len(peers) >= MAX_ITEMS:
                break
            peers.append({"host": _w32_host(value), "state": "", "stratum": None})
        elif peers and key in ("state", "status", "zustand"):
            peers[-1]["state"] = value.lower()
        elif peers and key == "stratum":
            peers[-1]["stratum"] = integer(value)
    return count, peers


def check_w32tm_peers(lines: list[str], own: dict) -> dict:
    count, peers = parse_w32tm_peers(lines)
    names = ", ".join(_shown(p["host"]) for p in peers[:4])
    facts = [("Peers", count if count is not None else len(peers)), ("Server", names)]
    if not peers:
        return _finding(CRIT, "kein Zeitserver eingetragen",
                        "Windows hat keinen Zeitserver (Peer) – die Uhr läuft frei.", W32_NEXT + " " + GEN_HINT,
                        follows=False, facts=facts)
    ours = [p for p in peers if classify(p["host"], own) == "ours"]
    if not ours:
        first = peers[0]
        return _foreign(first["host"], classify(first["host"], own), W32_NEXT, facts)
    good = [p for p in ours if p["state"].startswith(("active", "aktiv")) and (p["stratum"] or 0) in range(1, 16)]
    if good:
        others = [p for p in peers if p not in ours]
        extra = f" Daneben eingetragen: {', '.join(_shown(p['host']) for p in others[:3])}." if others else ""
        return _finding(OK, f"fragt {THIS} (Stratum {good[0]['stratum']})",
                        f"Windows fragt {THIS} und bekommt gültige Antworten." + extra,
                        "Nichts zu tun. Die Abweichung zeigt „w32tm /query /status /verbose“.", follows=True,
                        facts=facts)
    peer = ours[0]
    return _finding(CRIT, f"{THIS} eingetragen, aber keine gültige Antwort",
                    f"Windows hat {_shown(peer['host'])} eingetragen, der Eintrag steht aber auf "
                    f"„{_shown(peer['state']) or '?'}“ mit Stratum {peer['stratum'] if peer['stratum'] is not None else '?'} "
                    "– es kommt keine Antwort an.",
                    "Die Fehlersuche „Mein Gerät bekommt keine Zeit“ mit der IP-Adresse des Geräts starten "
                    "(Firewall, erlaubte Netze, UDP-Port 123), danach „w32tm /resync /force“.", follows=False,
                    facts=facts)


# --- systemd --------------------------------------------------------------------------------------------------

TSD_NEXT = ("In /etc/systemd/timesyncd.conf.d/ den Zeitserver eintragen und „sudo systemctl restart "
            "systemd-timesyncd“ ausführen.")


def check_timesync_status(kv: dict, own: dict) -> dict:
    server_raw = _get(kv, "server") or ""
    parts = server_raw.split(None, 1)
    address = parts[0] if parts else ""
    name = parts[1].strip("() ") if len(parts) > 1 else ""
    if address.lower() in ("(null)", "n/a", "-"):
        address = ""
    offset = timespan(_get(kv, "offset"))
    stratum = integer(_get(kv, "stratum"))
    packets = integer(_get(kv, "packet count"))
    leap = (_get(kv, "leap") or "").lower()
    facts = [("Server", f"{address} ({name})" if name and name != address else address or name),
             ("Stratum", stratum), ("Abweichung", fmt_offset(offset) if offset is not None else None),
             ("Pakete", packets)]
    if not address:
        if name:
            kind = classify(name, own)
            if kind == "ours":
                return _finding(CRIT, f"{THIS} eingetragen, aber keine Antwort",
                                f"timesyncd kennt {_shown(name)}, hat aber noch keine Antwort bekommen.",
                                "Die Fehlersuche mit der IP-Adresse des Geräts starten (Firewall, erlaubte Netze).",
                                follows=True, facts=facts)
            return _foreign(name, kind, TSD_NEXT, facts, " Eine Antwort hat das Gerät noch nicht bekommen.")
        return _finding(CRIT, "timesyncd hat keinen Server",
                        "systemd-timesyncd hat keinen Zeitserver erreicht oder keinen eingetragen.",
                        TSD_NEXT + " " + GEN_HINT, follows=False, facts=facts)
    kind = classify(address, own)
    name_kind = classify(name, own) if name and name != address else None
    if "ours" not in (kind, name_kind):
        if name_kind == "public":
            return _foreign(name, name_kind, TSD_NEXT, facts)
        return _foreign(address, kind, TSD_NEXT, facts)
    if packets == 0 or stratum == 0 or "not" in leap:
        return _finding(CRIT, f"{THIS} eingetragen, aber keine gültige Antwort",
                        "timesyncd fragt diese Instanz, hat aber noch keine gültige Zeit übernommen.",
                        "Die Fehlersuche mit der IP-Adresse des Geräts starten; ist der Server nicht synchron, "
                        "die Seite Zeitquellen prüfen.", follows=True, facts=facts)
    if offset is not None and abs(offset) >= OFFSET_WARN:
        return _finding(WARN, f"folgt {THIS}, aber Abweichung {fmt_offset(offset)}",
                        "timesyncd fragt diese Instanz, die Uhr liegt aber deutlich daneben.",
                        "„sudo systemctl restart systemd-timesyncd“ und den Befehl wiederholen.", follows=True,
                        facts=facts)
    shown = f", Abweichung {fmt_offset(offset)}" if offset is not None else ""
    return _finding(OK, f"folgt {THIS}{shown}", "systemd-timesyncd übernimmt die Zeit von dieser Instanz.",
                    "Nichts zu tun.", follows=True, facts=facts)


def _yes(value: str | None) -> bool | None:
    text = (value or "").strip().lower()
    if text in ("yes", "ja", "active", "aktiv"):
        return True
    if text in ("no", "nein", "inactive", "inaktiv"):
        return False
    return None


def check_timedatectl_status(kv: dict) -> dict:
    synced = _yes(_get(kv, "system clock synchronized", "ntp synchronized"))
    service_raw = (_get(kv, "ntp service", "ntp enabled", "network time on") or "").strip().lower()
    service = _yes(service_raw)
    rtc_local = _yes(_get(kv, "rtc in local tz"))
    facts = [("Uhr synchronisiert", {True: "ja", False: "nein"}.get(synced)),
             ("NTP-Dienst", {True: "an", False: "aus"}.get(service, "nicht vorhanden" if service_raw == "n/a" else None))]
    rtc = (" Die Hardware-Uhr läuft in Ortszeit (RTC in local TZ) – das führt bei Zeitumstellung und Dual-Boot "
           "zu Sprüngen; besser „sudo timedatectl set-local-rtc 0“.") if rtc_local else ""
    if service_raw == "n/a":
        return _finding(CRIT, "kein NTP-Dienst installiert",
                        "timedatectl findet keinen NTP-Dienst – die Uhr wird nicht gestellt." + rtc,
                        "chrony oder systemd-timesyncd installieren und den Zeitserver eintragen. " + GEN_HINT,
                        follows=None, facts=facts)
    if service is False:
        return _finding(CRIT, "NTP aus", "Der NTP-Dienst ist abgeschaltet – die Uhr wird nicht gestellt." + rtc,
                        "„sudo timedatectl set-ntp true“ ausführen und den Zeitserver eintragen. " + GEN_HINT,
                        follows=None, facts=facts)
    if synced is False:
        return _finding(WARN, "NTP an, aber Uhr nicht synchronisiert",
                        "Der NTP-Dienst läuft, hat die Uhr aber (noch) nicht gestellt." + rtc,
                        "Kurz warten oder „timedatectl timesync-status“ bzw. „chronyc -n sources“ einfügen – das zeigt, "
                        "welchen Server das Gerät fragt.", follows=None, facts=facts)
    return _finding(INFO, "NTP an und synchronisiert",
                    "Die Uhr wird per NTP gestellt. Welchen Server das Gerät fragt, zeigt diese Ausgabe nicht." + rtc,
                    "„timedatectl timesync-status“ (systemd-timesyncd) oder „chronyc -n sources“ (chrony) einfügen, "
                    f"um zu sehen, ob es {THIS} folgt.", follows=None, facts=facts)


# --- chrony ---------------------------------------------------------------------------------------------------

CHRONY_NEXT = ("Den Zeitserver als Drop-in eintragen (/etc/chrony/sources.d/) und „sudo chronyc reload sources“ "
               "ausführen.")


def check_chrony_tracking(kv: dict, own: dict, now: float) -> dict:
    ref_raw = _get(kv, "reference id") or ""
    parts = ref_raw.split(None, 1)
    refid = parts[0].upper() if parts else ""
    ref_name = parts[1].strip("() ") if len(parts) > 1 else ""
    stratum = integer(_get(kv, "stratum"))
    leap = (_get(kv, "leap status") or "").lower()
    system = (_get(kv, "system time") or "").split()
    offset = None
    if len(system) >= 3 and number(system[0]) is not None:
        offset = abs(number(system[0]))
        offset = offset if "fast" in system else -offset
    ref_time = chrony_time(_get(kv, "ref time (utc)"))
    age = now - ref_time if ref_time is not None else None
    facts = [("Referenz", ref_name or refid), ("Stratum", stratum),
             ("Abweichung", fmt_offset(offset) if offset is not None else None),
             ("Letzte Aktualisierung", fmt_age(age) if age is not None and age >= -60 else None)]
    if refid in ("", "00000000") or "not synchron" in leap:
        return _finding(CRIT, "chrony hat keine Quelle gewählt",
                        "chronyd ist nicht synchron – keine Quelle ist erreichbar oder brauchbar.",
                        "„chronyc -n sources“ einfügen: Das zeigt, welche Quellen eingetragen sind und warum keine "
                        "gewählt ist.", follows=False, facts=facts[:2])
    if refid == "7F7F0101" or ref_name.upper() in ("LOCAL", "LOCL"):
        return _finding(WARN, "Inselbetrieb (eigene Uhr)",
                        "chronyd liefert nur seine eigene Uhrzeit (local), weil keine Quelle erreichbar ist.",
                        CHRONY_NEXT + " " + GEN_HINT, follows=False, facts=facts)
    kind = classify(ref_name, own) if ref_name else "none"
    if kind == "none":
        return _finding(INFO, "Referenz ohne Adresse",
                        "Die Referenz ist eine lokale Quelle (z. B. GPS/PPS) oder chronyc lief ohne Namen.",
                        "„chronyc -n sources“ einfügen, um alle Quellen zu sehen.", follows=None, facts=facts)
    if kind != "ours":
        return _foreign(ref_name, kind, CHRONY_NEXT, facts)
    if age is not None and age > STALE_SECONDS:
        return _finding(WARN, f"letzte Aktualisierung {fmt_age(age)}",
                        f"chronyd folgte {THIS}, hat aber seit {fmt_age(age)[4:]} nichts mehr übernommen.",
                        "„chronyc -n sources“ einfügen bzw. die Fehlersuche mit der IP-Adresse des Geräts starten.",
                        follows=True, facts=facts)
    if offset is not None and abs(offset) >= OFFSET_WARN:
        return _finding(WARN, f"folgt {THIS}, aber Abweichung {fmt_offset(offset)}",
                        "chronyd folgt dieser Instanz, die Uhr wird aber gerade erst nachgeführt.",
                        "Kurz warten; für einen Sprung „sudo chronyc makestep“.", follows=True, facts=facts)
    shown = f", Abweichung {fmt_offset(offset)}" if offset is not None else ""
    return _finding(OK, f"folgt {THIS}{shown}", "chronyd hat diese Instanz als Referenz gewählt.", "Nichts zu tun.",
                    follows=True, facts=facts)


_CHRONY_LINE = re.compile(r"^([\^=#])([*+\-?x~ ]) ")
CHRONY_STATE = {"*": "gewählt", "+": "kombiniert", "-": "nicht kombiniert", "?": "nicht erreichbar",
                "x": "verworfen (falsche Zeit)", "~": "zu unruhig", " ": "unbekannt"}


def parse_chrony_sources(lines: list[str]) -> list[dict]:
    out = []
    for line in lines:
        if len(line) > MAX_LINE or not _CHRONY_LINE.match(line):
            continue
        parts = line[3:].split(None, 5)
        if len(parts) < 6:
            continue
        sample = _SAMPLE.match(parts[5].strip())
        offset = float(sample.group(1)) * _UNITS[sample.group(2)] if sample else None
        reach = parts[3]
        out.append({"mode": line[0], "state": line[1], "host": parts[0], "stratum": integer(parts[1]),
                    "reach": int(reach, 8) if reach.isdigit() and len(reach) <= 3 and "8" not in reach
                    and "9" not in reach else None, "offset": offset})
        if len(out) >= MAX_ITEMS:
            break
    return out


def _sources_finding(sources: list[dict], own: dict, platform_next: str, label: str, selected_marks: str) -> dict:
    for src in sources:
        src["kind"] = classify(src["host"], own)
    selected = next((s for s in sources if s["state"] in selected_marks), None)
    ours = [s for s in sources if s["kind"] == "ours"]
    facts = [("Quellen", len(sources)), ("Gewählt", selected["host"] if selected else "keine"),
             ("Abweichung", fmt_offset(selected["offset"]) if selected and selected["offset"] is not None else None)]
    if selected and selected["kind"] == "ours":
        off = selected["offset"]
        if off is not None and abs(off) >= OFFSET_WARN:
            return _finding(WARN, f"folgt {THIS}, aber Abweichung {fmt_offset(off)}",
                            f"{label} folgt dieser Instanz, die Uhr wird aber gerade erst nachgeführt.",
                            "Kurz warten und den Befehl wiederholen.", follows=True, facts=facts)
        shown = f", Abweichung {fmt_offset(off)}" if off is not None else ""
        return _finding(OK, f"folgt {THIS}{shown}", f"{label} hat diese Instanz als Quelle gewählt.",
                        "Nichts zu tun.", follows=True, facts=facts)
    if ours:
        mine = ours[0]
        state = CHRONY_STATE.get(mine["state"], "nicht gewählt") if label == "chrony" else mine.get("why", "nicht gewählt")
        unreachable = mine["reach"] == 0 or mine["state"] == "?"
        if unreachable:
            return _finding(CRIT, f"{THIS} eingetragen, aber nicht erreichbar",
                            f"{_shown(mine['host'])} steht in der Liste, hat aber noch nie geantwortet (Reach 0).",
                            "Die Fehlersuche „Mein Gerät bekommt keine Zeit“ mit der IP-Adresse des Geräts starten "
                            "(Firewall, erlaubte Netze, UDP-Port 123).", follows=False, facts=facts)
        other = f"; gewählt ist {_shown(selected['host'])}" if selected else ""
        return _finding(WARN, f"{THIS} eingetragen, aber nicht gewählt",
                        f"{_shown(mine['host'])} antwortet, ist aber „{state}“{other}.",
                        f"Weitere Quellen entfernen oder {THIS} bevorzugen (Option prefer). " + GEN_HINT,
                        follows=False, facts=facts)
    if selected:
        return _foreign(selected["host"], selected["kind"], platform_next, facts)
    if sources:
        return _finding(CRIT, f"keine Quelle gewählt, {THIS} nicht eingetragen",
                        f"{label} hat {len(sources)} Quelle(n), wählt aber keine – und {THIS} ist nicht dabei.",
                        platform_next + " " + GEN_HINT, follows=False, facts=facts)
    return _finding(CRIT, "keine Quellen",
                    f"{label} hat keine Zeitquelle eingetragen.", platform_next + " " + GEN_HINT, follows=False,
                    facts=facts)


# --- ntpd -----------------------------------------------------------------------------------------------------

NTPQ_NEXT = "In /etc/ntp.conf (bzw. /etc/ntpsec/ntp.conf) „server <Adresse> iburst“ eintragen und ntpd neu starten."
NTPQ_STATE = {" ": "verworfen", "x": "verworfen (falsche Zeit)", ".": "verworfen", "-": "Ausreißer",
              "+": "Kandidat", "#": "Reserve", "*": "gewählt", "o": "gewählt (PPS)"}


def parse_ntpq(lines: list[str]) -> list[dict]:
    out = []
    started = False
    for line in lines:
        if len(line) > MAX_LINE:
            continue
        if line.startswith("====="):
            started = True
            continue
        if not started or not line.strip():
            continue
        mark, rest = line[0], line[1:]
        if mark not in NTPQ_STATE:
            continue
        parts = rest.split()
        if len(parts) < 10:
            continue
        stratum = integer(parts[2])
        if parts[1].upper() == ".POOL." or (parts[1].upper() == ".DNS." and stratum == 16):
            continue  # Platzhalter für pool-/server-Namen, keine Quelle
        offset_ms = number(parts[8])
        reach = parts[6]
        out.append({"state": mark, "host": parts[0], "stratum": stratum, "why": NTPQ_STATE[mark],
                    "reach": int(reach, 8) if reach.isdigit() and len(reach) <= 3 and "8" not in reach
                    and "9" not in reach else None,
                    "offset": offset_ms / 1000.0 if offset_ms is not None else None})
        if len(out) >= MAX_ITEMS:
            break
    return out


# ---------------------------------------------------------------------------
# Erkennen und prüfen
# ---------------------------------------------------------------------------

def detect(lines: list[str], kv: dict) -> str | None:
    short = [line for line in lines if len(line) <= MAX_LINE]
    lowered = [line.lower() for line in short]
    if any(line.strip().startswith("#peers:") for line in lowered):
        return "w32tm_peers"
    if any("0x80070426" in line or "0x80070005" in line for line in lowered):
        return "w32tm_error"
    if (_get(kv, "leap indicator", "sprungindikator") is not None
            or (_get(kv, "source", "quelle") is not None and _get(kv, "referenceid", "referenz-id") is not None)):
        return "w32tm_status"
    if "reference id" in kv and ("leap status" in kv or "system time" in kv):
        return "chrony_tracking"
    if "server" in kv and ("poll interval" in kv or "packet count" in kv or "root distance" in kv):
        return "timesync_status"
    if any(k in kv for k in ("system clock synchronized", "ntp service", "ntp synchronized", "network time on")):
        return "timedatectl_status"
    if any("name/ip address" in line and "reach" in line for line in lowered) or parse_chrony_sources(short):
        return "chrony_sources"
    if any("remote" in line and "refid" in line and "reach" in line for line in lowered):
        return "ntpq_peers"
    return None


def analyze(text: Any, own: dict | None = None, now: float = 0.0) -> dict:
    """Befund zur eingefügten Ausgabe – wirft OutputError, wenn nichts Prüfbares darin steht."""
    lines = prepare(text)
    own = own or {"addresses": set(), "names": set()}
    kv = key_values(lines)
    kind = detect(lines, kv)
    if kind is None:
        raise OutputError("OUTPUT_UNKNOWN", "Diese Ausgabe kenne ich nicht. Unterstützt: " + ", ".join(COMMANDS) + ".")
    if kind == "w32tm_error":
        result = _w32tm_error_or_unknown(lines)
    elif kind == "w32tm_status":
        result = check_w32tm_status(kv, own, now)
    elif kind == "w32tm_peers":
        result = check_w32tm_peers(lines, own)
    elif kind == "timesync_status":
        result = check_timesync_status(kv, own)
    elif kind == "timedatectl_status":
        result = check_timedatectl_status(kv)
    elif kind == "chrony_tracking":
        result = check_chrony_tracking(kv, own, now)
    elif kind == "chrony_sources":
        result = _sources_finding(parse_chrony_sources(lines), own, CHRONY_NEXT, "chrony", "*")
    else:
        result = _sources_finding(parse_ntpq(lines), own, NTPQ_NEXT, "ntpd", "*o")
    label, generator = TYPES[kind]
    return {"type": kind, "type_label": label, "generator": generator, **result,
            "own_known": bool(own.get("addresses") or own.get("names"))}


def _w32tm_error_or_unknown(lines: list[str]) -> dict:
    found = _w32_error(lines)
    if found is None:  # detect() sah den Code, _w32_error nicht (überlange Zeile) – sicher nie, aber kein 500
        raise OutputError("OUTPUT_UNKNOWN", "Diese Ausgabe kenne ich nicht.")
    return found
