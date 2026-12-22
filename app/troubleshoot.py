"""Geführte Fehlersuche „Mein Gerät bekommt keine Zeit“ (1.11).

Vom Symptom her: Für eine eingegebene IP-Adresse geht ntp-gui eine feste Prüfliste durch und endet mit
genau einem Befund und dem nächsten Schritt.

  1. Erlaubte/ausgenommene Netze (ALLOW_NETWORKS, DENY_NETWORKS) – wie chronyd sie auswertet
  2. Dienst lauscht (NTP-Port, BIND_ADDRESS) – aus /proc/net/udp und /proc/net/udp6
  3. Server synchron bzw. Inselbetrieb (SERVE_UNSYNCED, mit der Regel für öffentliche Netze)
  4. Bridge- statt Host-Netz (Anfragen erscheinen als Gateway des Docker-Netzes)
  5. Anfragen dieser Adresse gesehen (chronyd und eigene passive Messung)
  6. Verworfen durch die Begrenzung (Ratelimit)
  7. Uhr des Geräts messbar und wie weit daneben

Rein lesend: Die Prüfung schickt nichts ins Netz und löst keine Namen auf – nur IP-Adressen werden
angenommen. Nachmessen bleibt beim vorhandenen, gedrosselten „Aktiv nachmessen“ (clientinfo.probe,
nur private Adressen bekannter Geräte). Der Befund ist die erste Prüfung mit Ergebnis „fail“, sonst die
erste mit „warn“, sonst „ok“.
"""

from __future__ import annotations

import ipaddress
import socket
import struct
import time
from typing import Any, Iterable

import clientinfo
import clientmon
import settings

OK, WARN, FAIL, INFO, SKIP = "ok", "warn", "fail", "info", "skip"
LEVEL = {OK: "ok", WARN: "warn", FAIL: "crit"}

# Ab dieser Abweichung übernimmt das Gerät die Zeit offenbar nicht (normale Clients liegen weit darunter).
OFFSET_WARN = 0.5
# Anteil verworfener Anfragen, ab dem das Gerät praktisch keine Antworten mehr bekommt.
DROP_FAIL = 0.5

UDP_PATHS = ("/proc/net/udp", "/proc/net/udp6")


class InputError(ValueError):
    """Ungültige Eingabe – Text für die Antwort 400."""


def clean_target(value: Any) -> str:
    """Nur eine IP-Adresse (IPv4/IPv6, ohne Zonen-Angabe). Namen werden bewusst nicht aufgelöst."""
    text = str(value or "").strip()
    if not text:
        raise InputError("Bitte die IP-Adresse des Geräts eingeben.")
    if len(text) > 45:
        raise InputError("Das ist keine IP-Adresse.")
    addr = clientinfo.clean_ip(text)
    if addr is None:
        if any(ch.isalpha() for ch in text) and ":" not in text:
            raise InputError("Bitte eine IP-Adresse eingeben. Namen funktionieren hier nicht.")
        raise InputError("Das ist keine gültige IPv4- oder IPv6-Adresse.")
    ip = ipaddress.ip_address(addr)
    if ip.is_unspecified or ip.is_multicast or (ip.version == 4 and addr == "255.255.255.255"):
        raise InputError("Das ist keine Adresse eines einzelnen Geräts.")
    return addr


# ---------------------------------------------------------------------------
# Erlaubte Netze wie chronyd (chrony.conf, allow/deny): confgen schreibt erst alle allow-, dann alle
# deny-Zeilen. Jede Zeile setzt die Regel für ihr Netz (dieselbe Zeile später gewinnt), für eine Adresse gilt
# das genaueste Netz mit Regel. „all“ wirkt anders als 0.0.0.0/0: Es setzt die Regel für alle Adressen
# beider Familien und verwirft dabei alle vorher gesetzten genaueren Regeln.
# ---------------------------------------------------------------------------

def _networks(items: Iterable[Any]) -> list[tuple[Any, str]]:
    """(Netz, Text) je gültigem Eintrag; „all“ als (None, Text)."""
    out = []
    for item in items or []:
        text = str(item).strip()
        if text.lower() == "all":
            out.append((None, text))
            continue
        try:
            out.append((ipaddress.ip_network(text, strict=False), text))
        except ValueError:
            continue
    return out


def access(addr: str, allow: Iterable[Any], deny: Iterable[Any]) -> dict:
    """{"allowed": bool, "allow": Eintrag|None, "deny": Eintrag|None} für eine (bereinigte) Adresse."""
    ip = ipaddress.ip_address(addr)
    rules: dict[Any, tuple[str, str]] = {}
    for action, items in (("allow", allow), ("deny", deny)):
        for net, text in _networks(items):
            if net is None:
                rules = {ipaddress.ip_network("0.0.0.0/0"): (action, text),
                         ipaddress.ip_network("::/0"): (action, text)}
            else:
                rules[net] = (action, text)
    hits = [(net.prefixlen, rule) for net, rule in rules.items() if net.version == ip.version and ip in net]
    if not hits:
        return {"allowed": False, "allow": None, "deny": None}
    action, text = max(hits, key=lambda hit: hit[0])[1]
    allowed = action == "allow"
    return {"allowed": allowed, "allow": text if allowed else None, "deny": None if allowed else text}


# ---------------------------------------------------------------------------
# Lauscht chronyd? – /proc/net/udp{,6}
# ---------------------------------------------------------------------------

def _hex_addr(text: str) -> str | None:
    try:
        if len(text) == 8:
            return socket.inet_ntoa(struct.pack("<I", int(text, 16)))
        if len(text) == 32:
            raw = b"".join(struct.pack("<I", int(text[i:i + 8], 16)) for i in range(0, 32, 8))
            return str(ipaddress.IPv6Address(raw))
    except (ValueError, OSError):
        return None
    return None


def udp_listeners(port: int, paths: Iterable[str] = UDP_PATHS) -> list[str] | None:
    """Lokale Adressen mit einem UDP-Socket auf diesem Port; None, wenn nichts lesbar war."""
    found: list[str] = []
    readable = False
    for path in paths:
        try:
            with open(path, encoding="ascii", errors="replace") as handle:
                readable = True
                next(handle, None)
                for line in handle:
                    parts = line.split()
                    if len(parts) < 4 or ":" not in parts[1]:
                        continue
                    host, _, hexport = parts[1].rpartition(":")
                    try:
                        if int(hexport, 16) != port:
                            continue
                    except ValueError:
                        continue
                    addr = _hex_addr(host)
                    if addr and addr not in found:
                        found.append(addr)
        except OSError:
            continue
    return found if readable else None


# ---------------------------------------------------------------------------
# Die Prüfliste
# ---------------------------------------------------------------------------

def _check(key: str, title: str, status: str, text: str, nxt: str | None = None, *,
           snippets: bool = False, action: str | None = None) -> dict:
    return {"key": key, "title": title, "status": status, "text": text, "next": nxt,
            "snippets": snippets, "action": action}


def _ago(seconds: float) -> str:
    seconds = max(0.0, seconds)
    if seconds < 90:
        return f"vor {int(seconds)} s"
    if seconds < 5400:
        return f"vor {int(round(seconds / 60))} min"
    if seconds < 172800:
        return f"vor {int(round(seconds / 3600))} h"
    return f"vor {int(round(seconds / 86400))} Tagen"


def _check_access(addr: str, cfg: dict) -> dict:
    title = "Erlaubte Netze"
    result = access(addr, cfg.get("allow_networks") or [], cfg.get("deny_networks") or [])
    if result["deny"] and result["deny"].lower() == "all":
        return _check("access", title, FAIL,
                      "„Ausgenommene Netze“ (DENY_NETWORKS) enthält „all“. Damit bekommt kein Gerät Zeit, "
                      "auch nicht aus „Erlaubte Netze“.",
                      "Nimm unter System → Einstellungen → LAN-Server „all“ aus „Ausgenommene Netze“ (DENY_NETWORKS). "
                      "Trag dort nur Netze ein, die keine Zeit bekommen sollen.", action="settings")
    if result["deny"]:
        return _check("access", title, FAIL,
                      f"{addr} liegt in „Ausgenommene Netze“ ({result['deny']}). chronyd antwortet diesem Gerät nicht.",
                      "Nimm das Netz unter System → Einstellungen → LAN-Server aus „Ausgenommene Netze“ (DENY_NETWORKS) "
                      "oder trag es kleiner ein.", action="settings")
    if not result["allowed"]:
        listed = ", ".join(str(n) for n in cfg.get("allow_networks") or []) or "leer"
        return _check("access", title, FAIL,
                      f"{addr} liegt in keinem erlaubten Netz ({listed}). chronyd antwortet diesem Gerät nicht.",
                      "Trag das Netz des Geräts unter System → Einstellungen → LAN-Server in „Erlaubte Netze“ (ALLOW_NETWORKS) "
                      "ein.", action="settings")
    text = f"{addr} ist erlaubt (passt zu {result['allow']})."
    if not clientinfo.is_lan(addr):
        text += (" Die Adresse ist öffentlich. Dafür gilt strenger: Begrenzung „streng“ und "
                 "kein Inselbetrieb.")
    return _check("access", title, OK, text)


def _check_listen(addr: str, cfg: dict, listeners: list[str] | None, net_mode: str, seen: bool = False) -> dict:
    title = "Dienst lauscht"
    port = int(cfg.get("ntp_port") or 123)
    bind = str(cfg.get("bind_address") or "").strip()
    if listeners is None:
        return _check("listen", title, INFO, "Nicht prüfbar: ntp-gui kann die offenen Ports des Systems nicht lesen.")
    if not listeners:
        return _check("listen", title, FAIL,
                      f"Auf UDP-Port {port} lauscht kein Dienst. chronyd nimmt keine NTP-Anfragen an.",
                      "Den Grund nennt meist das Container-Log auf der Diagnose-Seite: Port belegt, oder die Adresse in "
                      "„Nur auf dieser Adresse lauschen“ gibt es hier nicht.",
                      action="diagnose")
    version = ipaddress.ip_address(addr).version
    wildcard = {4: "0.0.0.0", 6: "::"}[version]
    same_family = [a for a in listeners if ipaddress.ip_address(a).version == version]
    if wildcard not in listeners and not same_family and "::" not in listeners:
        family = "IPv6" if version == 6 else "IPv4"
        return _check("listen", title, FAIL,
                      f"chronyd lauscht nur auf {', '.join(listeners)}. Für ein {family}-Gerät ist keine "
                      f"Adresse offen.",
                      "Leere „Nur auf dieser Adresse lauschen“ (BIND_ADDRESS) oder stelle im Gerät die Adresse ein, "
                      "auf der chronyd lauscht.", action="settings")
    text = f"chronyd lauscht auf UDP-Port {port}"
    bound_here = bool(bind) and clientinfo.clean_ip(bind) is not None and ipaddress.ip_address(
        clientinfo.clean_ip(bind)).version == version
    text += f" nur auf {bind}. Das Gerät muss genau diese Adresse fragen." if bound_here else " (alle Adressen)."
    if port != 123:
        if net_mode == "bridge":
            text += (f" Im Bridge-Netz zählt der Port, den die Compose-Datei freigibt "
                     f"(z. B. „123:{port}/udp“).")
        elif seen:
            # Das Gerät fragt nachweislich auf diesem Port – kein Grund, den Port zu ändern.
            text += f" Das ist nicht der übliche Port 123, aber dieses Gerät fragt schon Port {port}."
        else:
            return _check("listen", title, WARN,
                          f"chronyd lauscht auf UDP-Port {port} statt 123. Die meisten Geräte (Windows-Zeitdienst, "
                          "systemd-timesyncd, Router) fragen nur Port 123.",
                          "Stelle „NTP-Port“ (NTP_PORT) auf 123 zurück. Oder trag den Port im Gerät ein, falls es "
                          "das kann.", action="settings")
    elif net_mode == "bridge":
        text += " Im Bridge-Netz muss die Compose-Datei den Port freigeben (ports: „123:123/udp“)."
    return _check("listen", title, OK, text)


def _check_server(cfg: dict, tracking: dict) -> dict:
    title = "Server synchron"
    if not tracking:
        return _check("server", title, FAIL, "chronyd läuft nicht. Gerade bekommt kein Gerät Zeit.",
                      "Den Grund nennt meist das Container-Log auf der Diagnose-Seite.", action="diagnose")
    if tracking.get("synchronised"):
        stratum = tracking.get("stratum")
        if tracking.get("reference_state") in ("island", "partner_lost"):
            return _check("server", title, WARN,
                          "Dieser Server folgt einem anderen, der selbst keine Zeitquelle hat. Geräte bekommen eine "
                          f"ungeprüfte Zeit (Stratum {stratum}).",
                          "Prüfe auf beiden Servern, warum keine Quelle erreichbar ist.", action="sources")
        return _check("server", title, OK, f"Der Server ist synchron (Stratum {stratum}) und liefert gültige Zeit.")
    if tracking.get("local_reference"):
        return _check("server", title, WARN,
                      "Inselbetrieb: Keine Quelle ist erreichbar, der Server liefert seine eigene Uhrzeit "
                      f"(Stratum {tracking.get('stratum')}). Geräte mit mehreren Zeitservern nehmen dann einen anderen.",
                      "Prüfe auf der Seite Zeitquellen, warum keine Quelle erreichbar ist.", action="sources")
    if cfg.get("serve_unsynced"):
        return _check("server", title, WARN,
                      "Der Server ist noch nicht synchron. Bis er eine Quelle gewählt hat, antwortet er "
                      "mit „nicht synchron“. Geräte übernehmen diese Zeit nicht.",
                      "Warte kurz, nach dem Start dauert es meist unter einer Minute. Sonst sieh auf der Seite "
                      "Zeitquellen nach.", action="sources")
    text = ("Der Server ist nicht synchron, und „Auch ohne Quelle Zeit ausliefern“ (SERVE_UNSYNCED) ist aus. "
            "Er antwortet mit „nicht synchron“, Geräte übernehmen diese Zeit nicht.")
    nxt = "Prüfe auf der Seite Zeitquellen, warum keine Quelle erreichbar ist."
    if settings.public_networks(cfg.get("allow_networks")):
        text += (" Weil „Erlaubte Netze“ öffentliche Adressen enthält, ist der Inselbetrieb standardmäßig aus. "
                 "Geräte aus dem Internet sollen dann andere Server nehmen.")
        nxt += " Schalte den Inselbetrieb nur für ein reines LAN ein (SERVE_UNSYNCED=true)."
    else:
        nxt += " Soll das LAN auch ohne Quelle Zeit bekommen, setze SERVE_UNSYNCED=true."
    return _check("server", title, FAIL, text, nxt, action="sources")


def _check_bridge(addr: str, seen: bool, net_mode: str, gateway: str | None, others: set[str]) -> dict:
    title = "Netzmodus"
    gw_only = bool(gateway) and gateway != addr and gateway in others
    if not seen and gw_only and net_mode != "host":
        return _check("bridge", title, FAIL,
                      f"Von {addr} kommt nichts an, aber vom Gateway des Docker-Netzes ({gateway}). "
                      "Im Bridge-Netz ersetzt Docker oft die Absender. Das Gerät bekommt vermutlich Zeit, "
                      "erscheint hier aber als Gateway. Erlaubte Netze und Begrenzung gelten dann für diese "
                      "eine Adresse.",
                      "Starte den Container im Host-Netz (network_mode: host), dann siehst du echte Adressen. Oder prüfe auf "
                      "dem Gerät selbst, ob es die Zeit übernimmt.")
    if net_mode == "host":
        return _check("bridge", title, OK, "Host-Netz: chronyd sieht die echten Adressen der Geräte.")
    if net_mode == "bridge":
        return _check("bridge", title, INFO,
                      "Bridge-Netz: chronyd sieht die echten Adressen nur, wenn Docker sie nicht ersetzt. Sicher ist "
                      "das nur im Host-Netz (network_mode: host).")
    return _check("bridge", title, INFO, "Netzmodus nicht erkennbar.")


def _check_seen(addr: str, row: dict | None, entry: dict | None, now: float, port: int = 123) -> tuple[dict, bool]:
    title = "Anfragen angekommen"
    packets = (row or {}).get("ntp_packets") or 0
    requests = (entry or {}).get("requests") or 0
    if not packets and not requests:
        return _check("seen", title, FAIL,
                      f"Von {addr} kam bisher keine NTP-Anfrage an. Weder chronyd noch die eigene "
                      "Messung kennen das Gerät.",
                      "Stelle das Gerät auf diesen Server ein (Anleitungen unten). Fragt es schon? Dann prüfe die Firewall "
                      f"dazwischen (UDP-Port {port}) und ob das Gerät wirklich diese Adresse "
                      "hat (DHCP, wechselnde IPv6-Adressen).", snippets=True), False
    parts = []
    if packets:
        parts.append(f"chronyd: {packets} Anfragen")
    if requests:
        parts.append(f"eigene Messung: {requests} Anfragen")
    last = (entry or {}).get("last_seen")
    last_rx = (row or {}).get("ntp_last_rx")
    age = None
    if isinstance(last_rx, (int, float)):
        age = float(last_rx)
    if isinstance(last, (int, float)):
        age = min(age, now - last) if age is not None else now - last
    text = "Anfragen kommen an (" + ", ".join(parts) + ")"
    text += f", zuletzt {_ago(age)}." if age is not None else "."
    silent = clientinfo.silent_reason(entry, now) if entry else None
    if silent and (age is None or age > clientinfo.SILENT_MIN):
        return _check("seen", title, WARN,
                      f"Das Gerät hat früher gefragt, jetzt nicht mehr ({silent}).",
                      "Prüfe, ob das Gerät eine neue Adresse hat oder inzwischen einen anderen "
                      "Zeitserver fragt.", snippets=True), True
    return _check("seen", title, OK, text), True


def _check_drops(addr: str, cfg: dict, row: dict | None) -> dict:
    title = "Begrenzung (Ratelimit)"
    if not row:
        return _check("ratelimit", title, INFO,
                      "chronyd hat für dieses Gerät gerade keine Zähler (nach jedem Neustart leer).")
    packets = row.get("ntp_packets") or 0
    dropped = row.get("ntp_dropped") or 0
    if not dropped:
        return _check("ratelimit", title, OK, "Keine Anfrage dieses Geräts wurde verworfen.")
    share = dropped / packets if packets else 1.0
    level = (cfg.get("ntp_ratelimit") or "")
    text = (f"Die Begrenzung hat {dropped} von {packets} Anfragen verworfen "
            f"(Stufe „{level or '?'}“). Das Gerät fragt zu oft, oder viele Geräte teilen sich diese Adresse "
            "(NAT, Docker-Gateway).")
    if not clientinfo.is_lan(addr) or settings.public_networks(cfg.get("allow_networks")):
        # Öffentlich erreichbar: Die Begrenzung bleibt (seit 1.9 „streng“), nur das Gerät fragt seltener.
        nxt = ("Stelle im Gerät ein längeres Abfrageintervall ein, höchstens eine Anfrage je 64 s. "
               "Lockere „Anfragen begrenzen“ (NTP_RATELIMIT) nicht: Der Server ist öffentlich erreichbar, "
               "die Begrenzung schützt ihn vor Missbrauch.")
    else:
        nxt = ("Lockere unter System → Einstellungen → LAN-Server „Anfragen begrenzen“ (NTP_RATELIMIT), z. B. auf "
               "„schonend“. Hinter NAT im reinen LAN geht auch „aus“. Ist es nur ein Gerät, stelle dort ein längeres "
               "Abfrageintervall ein.")
    return _check("ratelimit", title, FAIL if share >= DROP_FAIL else WARN, text, nxt, action="settings")


def _check_clock(addr: str, entry: dict | None, probe_allowed: bool) -> dict:
    title = "Uhr des Geräts"
    if not entry or not entry.get("requests"):
        return _check("clock", title, INFO,
                      "Die eigene Messung hat dieses Gerät noch nicht gesehen. Sie ist aus, gerade gestartet "
                      "oder läuft im Bridge-Netz. Die Abweichung ist unbekannt.")
    state = entry.get("state")
    ewma = entry.get("ewma")
    if state == clientmon.WRONG_CLOCK:
        return _check("clock", title, FAIL,
                      "Das Gerät fragt, seine Uhr geht aber über einen Tag falsch. Es übernimmt die "
                      "Antworten nicht.",
                      "Prüfe den Zeitdienst auf dem Gerät. Windows korrigiert große Sprünge nur nach "
                      "„w32tm /resync /force“. Linux-Dienste brauchen manchmal einen Neustart (Anleitungen unten).",
                      snippets=True)
    if entry.get("measurable") and isinstance(ewma, (int, float)):
        shown = clientinfo.fmt_offset(ewma)
        if abs(ewma) >= OFFSET_WARN:
            return _check("clock", title, WARN,
                          f"Das Gerät fragt, seine Uhr weicht aber um {shown} ab. Es übernimmt die Zeit "
                          "offenbar nicht oder nur langsam.",
                          "Richte den Zeitdienst auf dem Gerät neu ein (Anleitungen unten) und frage danach den "
                          "Status ab.", snippets=True)
        return _check("clock", title, OK, f"Die Uhr des Geräts weicht nur um {shown} ab. Es bekommt Zeit.")
    text = clientinfo.measurable_reason(entry)
    if probe_allowed:
        text += " Versuche es mit „Aktiv nachmessen“ per NTP-Anfrage."
    return _check("clock", title, INFO, text)


def run(ip: Any, cfg: dict, *, tracking: dict | None, chrony_row: dict | None, entry: dict | None,
        listeners: list[str] | None, net_mode: str, gateway: str | None, others: Iterable[str] = (),
        now: float | None = None) -> dict:
    """Prüfliste und genau ein Befund. others: alle Adressen, die chronyd oder die Messung gerade kennen."""
    addr = clean_target(ip)
    now = time.time() if now is None else now
    gw = clientinfo.clean_ip(gateway) if gateway else None
    known = {clientinfo.clean_ip(a) for a in others}
    seen_check, seen = _check_seen(addr, chrony_row, entry, now, int(cfg.get("ntp_port") or 123))
    probe_allowed = (clientinfo.is_lan(addr) and not clientinfo.is_link_local(addr) and bool(entry))
    checks = [
        _check_access(addr, cfg),
        _check_listen(addr, cfg, listeners, net_mode, seen),
        _check_server(cfg, tracking or {}),
        _check_bridge(addr, seen, net_mode, gw, known),
        seen_check,
    ]
    if seen:
        checks += [_check_drops(addr, cfg, chrony_row), _check_clock(addr, entry, probe_allowed)]
    else:
        checks += [_check("ratelimit", "Begrenzung (Ratelimit)", SKIP, "Entfällt – keine Anfrage gesehen."),
                   _check("clock", "Uhr des Geräts", SKIP, "Entfällt – keine Anfrage gesehen.")]
    found = (next((c for c in checks if c["status"] == FAIL), None)
             or next((c for c in checks if c["status"] == WARN), None))
    if found:
        verdict = {"key": found["key"], "level": LEVEL[found["status"]], "title": found["title"],
                   "text": found["text"], "next": found["next"], "snippets": found["snippets"],
                   "action": found["action"]}
    else:
        verdict = {"key": "ok", "level": "ok", "title": "Alles in Ordnung",
                   "text": "Dieses Gerät fragt den Server und bekommt Antworten.",
                   "next": "Nichts zu tun. Zeigt das Gerät trotzdem eine falsche Zeit, prüfe dort die Zeitzone.",
                   "snippets": False, "action": None}
    return {"address": addr, "lan": clientinfo.is_lan(addr), "known": seen, "probe_allowed": probe_allowed,
            "checks": checks, "verdict": verdict}
