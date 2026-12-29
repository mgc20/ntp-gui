"""Clients 2.0: Detailseite, Netzüberblick und „Aktiv nachmessen“ (1.4).

Baut auf clientmon.py auf (passive Messung, Verlauf in SQLite) und ergänzt:

  * eigene Namen und Notizen (stehen seit 1.20 am Gerät, siehe clientdev.py) –
    nur lokal; im Diagnosepaket und in Benachrichtigungen ersetzt egress die Namen
    (diagnostics._known_values, Kategorie „name“);
  * Reverse-DNS über den System-Resolver (nur eingeschaltet, 1 s Zeitlimit, zwischengespeichert),
    nur für private Adressen und nie über DoT/DoH oder öffentliche DNS-Server;
  * Hersteller zur MAC-Adresse, wenn eine OUI-Liste im Image liegt (kein Paket nötig);
  * eine VERMUTUNG, welche Client-Software fragt – aus NTP-Version, Poll-Feld,
    Kopffeldern, Abstand der Anfragen, Hersteller und Namen;
  * den Netzüberblick (Histogramm, schlechteste Geräte, verstummte und auffällig oft
    fragende Geräte);
  * eine einzelne aktive NTP-Anfrage an ein Gerät (nur bekannte Clients mit privater
    Adresse, mit Ratenbegrenzung je Gerät und insgesamt).

Alles hier ist reine Standardbibliothek. Nichts davon verlässt die Instanz von selbst.
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import struct
import threading
import time
import unicodedata
from typing import Any, Callable, Iterable

import numfmt
import clientmon

NTP_EPOCH_OFFSET = 2208988800

MAX_NAME = 64
MAX_NOTE = 500

# ---------------------------------------------------------------------------
# Adressen
# ---------------------------------------------------------------------------


def clean_ip(value: Any) -> str | None:
    """Normalisierte IP-Adresse oder None (Allowlist: nur, was ipaddress versteht)."""
    text = str(value or "").strip().strip("[]")
    if not text or len(text) > 45 or "%" in text:
        return None
    try:
        return clientmon._norm_ip(str(ipaddress.ip_address(text)))
    except ValueError:
        return None


# Explizite Liste statt „nicht global“: 6to4 (2002::/16), Teredo (2001::/32), NAT64 und andere
# IANA-Sonderbereiche gelten bei ipaddress als „nicht global“, werden aber über das Internet
# geroutet (6to4/Teredo tragen sogar eine öffentliche IPv4-Adresse in sich).
LAN_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16", "127.0.0.0/8",
    "fc00::/7", "fe80::/10", "::1/128"))


def is_lan(ip: str) -> bool:
    """Private (RFC 1918), CGNAT-, Link-lokale, ULA- oder Loopback-Adresse – nur diese."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return any(addr.version == net.version and addr in net for net in LAN_NETWORKS)


def is_link_local(ip: str) -> bool:
    """IPv6-Link-lokal (fe80::/10): ohne Schnittstelle (Scope-ID) nicht ansprechbar."""
    try:
        addr = ipaddress.ip_address(ip)
        return addr.version == 6 and addr.is_link_local
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Eigene Namen und Notizen
# ---------------------------------------------------------------------------

class MetaError(ValueError):
    """Ungültiger Name oder ungültige Notiz (Text für die Oberfläche)."""


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _has_control(text: str) -> bool:
    """Steuer- und unsichtbare Formatzeichen: Unicode-Kategorien Cc und Cf (Bidi-Steuerung wie
    U+202E/U+2066, LRM/RLM/ALM, Nullbreite-Zeichen, BOM) sowie Zeilen-/Absatztrenner. Sie
    könnten Text in Liste, Ereignissen und Meldungen umsortieren oder Namen unsichtbar verändern."""
    return bool(_CONTROL.search(text)) or any(unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") for ch in text)


def clean_name(value: Any) -> str:
    text = " ".join(str(value or "").split())
    if _has_control(text):
        raise MetaError("Der Name darf keine Steuerzeichen enthalten.")
    if len(text) > MAX_NAME:
        raise MetaError(f"Der Name darf höchstens {MAX_NAME} Zeichen lang sein.")
    return text


def clean_note(value: Any) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\t", " ").strip()
    if _has_control(text.replace("\n", " ")):
        raise MetaError("Die Notiz darf keine Steuerzeichen enthalten.")
    if len(text) > MAX_NOTE:
        raise MetaError(f"Die Notiz darf höchstens {MAX_NOTE} Zeichen lang sein.")
    return text


def all_meta(fresh: bool = False) -> dict[str, dict]:
    """{ip: {"name", "note", "updated"}} – nur Adressen, an denen gerade das benannte Gerät fragt (clientdev)."""
    try:
        import clientdev
        if fresh:
            clientdev.drop_cache()
        return clientdev.all_meta()
    except Exception:  # noqa: BLE001 – Namen sind nur ein Zusatz
        return {}


def names() -> dict[str, str]:
    """{ip: Name} für alle Clients mit eigenem Namen."""
    return {ip: m["name"] for ip, m in all_meta().items() if m.get("name")}


def export_names() -> list[str]:
    """Eigene Namen für den Datenschutzfilter (egress, Kategorie „name“) – auch von Geräten ohne aktuelle Adresse."""
    import clientdev
    return clientdev.export_names()


def set_meta(ip: Any, name: Any = None, note: Any = None) -> dict:
    """Name/Notiz des Geräts hinter dieser Adresse setzen (None = unverändert, "" = löschen)."""
    addr = clean_ip(ip)
    if addr is None:
        raise MetaError("Ungültige IP-Adresse.")
    import clientdev
    try:
        return clientdev.set_meta(addr, None if name is None else clean_name(name), None if note is None else clean_note(note))
    except clientdev.DeviceApiError as exc:
        raise MetaError(str(exc)) from None


def label(ip: str, meta: dict | None = None) -> str:
    """Bezeichnung für die lokale Anzeige: eigener Name oder die Adresse.

    Nie in gespeicherte Texte (Ereignistitel) schreiben – dort steht nur die Adresse, die egress
    beim Export pseudonymisiert. Ein Name im Titel bliebe nach Umbenennen/Löschen stehen, und der
    Filter kennt nur die aktuellen Namen."""
    name = ((meta if meta is not None else all_meta()).get(ip) or {}).get("name") or ""
    return name or ip


def _number(value: Any) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def client_event_title(row: dict) -> str | None:
    """Titel eines „clients“-Ereignisses neu aus den Daten gebaut (nur Adresse, kein Name) –
    für Export und Diagnosepaket. None, wenn das Ereignis keine gültige Adresse trägt
    (Ausnahme: die Sammelmeldung über neue Geräte)."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    addr = clean_ip(data.get("address"))
    rule = data.get("rule")
    if addr is None:
        count = _number(data.get("count"))
        if rule == "new_device" and count is not None:
            return f"{count:g} weitere neue Geräte fragen nach der Zeit"
        return None
    info = row.get("level") == "info"
    if rule == "new_device":
        return f"Neues Gerät fragt nach der Zeit: {addr}"
    if rule == "silent":
        if info:  # resolves: Regel geändert, sonst hat sich das Gerät wieder gemeldet
            return (f"Stille-Alarm für {addr} beendet" if data.get("resolves") is True
                    else f"{addr} fragt wieder nach der Zeit")
        hours = _number(data.get("silent_h"))
        since = f"seit über {hours:g} h ".replace(".", ",") if hours is not None else ""
        return f"{addr} fragt {since}nicht mehr nach der Zeit"
    if rule not in (None, "offset"):
        return f"Meldung zu {addr}"
    offset = _number(data.get("offset"))
    value = fmt_offset(offset) if offset is not None else None
    if info and value is None and data.get("resolves") is True:  # beendet, ohne dass neu gemessen wurde
        return (f"Eigene Schwelle für {addr} geändert – Alarm beendet" if rule == "offset"
                else f"Alarm für {addr} beendet")
    if info:
        return f"Uhr von {addr} wieder im Rahmen ({value})" if value else f"Uhr von {addr} wieder im Rahmen"
    return f"Uhr von {addr} weicht um {value} ab" if value else f"Uhr von {addr} weicht ab"


def _title_without_address(row: dict) -> str:
    """Titel ohne Adresse – der gespeicherte könnte einen Gerätenamen enthalten."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    rule, info = data.get("rule"), row.get("level") == "info"
    if rule == "new_device":
        return "Neues Gerät fragt nach der Zeit"
    if rule == "silent":
        return "Stille-Alarm eines Clients beendet" if info else "Ein Client fragt nicht mehr nach der Zeit"
    if rule not in (None, "offset"):
        return "Meldung zu einem Client"
    return "Uhr eines Clients wieder im Rahmen" if info else "Uhr eines Clients weicht ab"


def without_client_name(row: Any) -> Any:
    """Ereignis für den Export: Titel eines „clients“-Ereignisses ohne frei gewählten Namen
    (Entwicklungsstände von 1.4 schrieben ihn noch hinein)."""
    if not isinstance(row, dict) or row.get("kind") != "clients":
        return row
    title = client_event_title(row)
    if title is None:
        title = _title_without_address(row)
    return {**row, "title": title}


def with_display_titles(rows: list, meta: dict | None = None) -> list:
    """Für die lokale Anzeige: „clients“-Ereignisse bekommen display_title mit dem heutigen Namen des Geräts, um das es ging
    (der gespeicherte Titel enthält nur die Adresse). Gehörte die Adresse damals einem anderen Gerät, steht dessen Name da."""
    out = []
    for row in rows:
        if isinstance(row, dict) and row.get("kind") == "clients":
            title = client_event_title(row)
            if title is not None:
                data = row.get("data") or {}
                addr = clean_ip(data.get("address"))
                name = event_name(addr, row.get("t"), data.get("device")) if meta is None else (meta.get(addr) or {}).get("name")
                row = {**row, "display_title": title.replace(addr, name, 1) if addr and name else title}
        out.append(row)
    return out


def event_name(addr: str | None, t: Any = None, device: Any = None) -> str:
    """Name zu einem Ereignis: über die Geräte-ID, sonst wem die Adresse zu dieser Zeit gehörte."""
    try:
        import clientdev
        return clientdev.name_for(addr, t, device)
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------------------
# Reverse-DNS (System-Resolver, 1 s, zwischengespeichert)
# ---------------------------------------------------------------------------

RDNS_TIMEOUT = 1.0
RDNS_TTL = 3600.0
RDNS_FAIL_TTL = 600.0
RDNS_PARALLEL = 4
_RDNS: dict[str, tuple[float, str | None]] = {}
_RDNS_LOCK = threading.Lock()
_RDNS_SLOTS = threading.BoundedSemaphore(RDNS_PARALLEL)
_HOSTNAME = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,62})(?:\.[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,62}))*\.?$")


def _system_resolvers() -> list[str] | None:
    """Adressen der System-Resolver (resolv.conf bzw. ihre Sicherung) – None, wenn unlesbar."""
    try:
        import dnsfwd
        return [host for host, _port in dnsfwd.system_servers()]
    except Exception:  # noqa: BLE001
        return None


def _public_resolver_reason(resolvers: list[str] | None) -> str | None:
    if not resolvers:
        return ("Der System-DNS ist unbekannt (/etc/resolv.conf nennt keinen Server). "
                "ntp-gui schlägt deshalb keine Namen nach.")
    public = [r for r in resolvers if not is_lan(r)]
    if public:
        return (f"Im System-DNS steht ein öffentlicher Server ({public[0]}). Damit deine "
                "LAN-Adressen nicht ins Internet gehen, schlägt ntp-gui keine Namen nach. Docker trägt z. B. "
                "8.8.8.8 ein, wenn der Host nur 127.0.0.53 kennt.")
    return None


def rdns_allowed(ip: str, cfg: dict, resolvers: Callable[[], list[str] | None] = _system_resolvers) -> str | None:
    """None, wenn nachgeschlagen werden darf – sonst der Grund (für die Oberfläche).

    Nur, wenn eingeschaltet (Standard: aus), nur für private Adressen und nur, wenn JEDER
    Resolver, über den die Frage gehen kann, selbst eine private Adresse hat. Ein lokaler
    Stub (127.0.0.53, Dockers 127.0.0.11) zählt als privat – wohin er weiterfragt, sieht
    ntp-gui nicht; das hast du mit dem Einschalten bewusst in Kauf genommen (Hilfe-Text)."""
    if not cfg.get("clients_rdns", False):
        return "In den Einstellungen ausgeschaltet („Client-Namen per DNS nachschlagen“)."
    if not is_lan(ip):
        return "Keine private Adresse. Die Frage ginge an öffentliche DNS-Server."
    try:
        import dnsfwd
        mode = dnsfwd.effective_mode(cfg)
    except Exception:  # noqa: BLE001
        mode = "system"
    if mode in ("dot", "doh"):
        return ("ntp-gui nutzt DNS-over-TLS/HTTPS. Damit deine LAN-Adressen nicht zu einem "
                "öffentlichen Dienst gehen, schlägt ntp-gui keine Namen nach.")
    if mode == "servers":
        servers = [str(s) for s in cfg.get("dns_servers") or []]
        hosts = [dnsfwd.split_host_port(s, 53)[0] for s in servers]
        if not hosts or not all(is_lan(h) for h in hosts):
            return ("Unter deinen DNS-Servern ist ein öffentlicher. Damit deine "
                    "LAN-Adressen nicht ins Internet gehen, schlägt ntp-gui keine Namen nach.")
        # Auch ohne „Rückfall“ prüfen, wohin resolv.conf gerade zeigt: Ist der Weiterleiter nicht aktiv
        # (abgestürzt, resolv.conf nicht übernommen), ginge die Frage an den ursprünglichen DNS –
        # bei Docker oft 8.8.8.8. Zeigt resolv.conf auf den Weiterleiter (127.0.0.1), ist das privat.
    return _public_resolver_reason(resolvers())


def reverse_name(ip: str, resolver: Callable[[str], Any] = socket.gethostbyaddr,
                 timeout: float = RDNS_TIMEOUT) -> str | None:
    """PTR-Name über den System-Resolver. Höchstens `timeout` Sekunden, Ergebnis 1 h gemerkt."""
    now = time.monotonic()
    with _RDNS_LOCK:
        hit = _RDNS.get(ip)
        if hit and now < hit[0]:
            return hit[1]
    if not _RDNS_SLOTS.acquire(blocking=False):
        return None  # schon genug Abfragen unterwegs – beim nächsten Laden erneut
    result: dict[str, Any] = {}

    def work() -> None:
        try:
            result["name"] = resolver(ip)[0]
        except (OSError, UnicodeError, IndexError, TypeError):
            result["name"] = None
        finally:
            _RDNS_SLOTS.release()

    thread = threading.Thread(target=work, daemon=True, name="rdns")
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        name = None
        ttl = RDNS_FAIL_TTL
    else:
        raw = result.get("name")
        name = str(raw).rstrip(".") if raw and _HOSTNAME.match(str(raw)) else None
        if name and name == ip:
            name = None
        ttl = RDNS_TTL if name else RDNS_FAIL_TTL
    with _RDNS_LOCK:
        if len(_RDNS) > 4000:
            _RDNS.clear()
        _RDNS[ip] = (time.monotonic() + ttl, name)
    return name


# ---------------------------------------------------------------------------
# Hersteller zur MAC (nur, wenn eine OUI-Liste vorhanden ist)
# ---------------------------------------------------------------------------

OUI_PATHS = ("/config/oui.txt", "/usr/share/ieee-data/oui.txt", "/usr/share/hwdata/oui.txt",
             "/usr/share/misc/oui.txt", "/var/lib/ieee-data/oui.txt", "/usr/share/nmap/nmap-mac-prefixes")
_OUI: dict[str, Any] = {"loaded": False, "table": {}, "path": None}
_OUI_LOCK = threading.Lock()
_OUI_LINE = re.compile(r"^\s*([0-9A-Fa-f]{2})[-:]?([0-9A-Fa-f]{2})[-:]?([0-9A-Fa-f]{2})\s+(?:\((?:hex|base 16)\)\s*)?(.+?)\s*$")
OUI_MAX_BYTES = 16 * 1024 * 1024


def parse_oui(lines: Iterable[str]) -> dict[str, str]:
    """IEEE-oui.txt („00-00-0C   (hex)  Cisco“) oder nmap-mac-prefixes („00000C Cisco“)."""
    table: dict[str, str] = {}
    for line in lines:
        if line.startswith("#"):
            continue
        m = _OUI_LINE.match(line)
        if not m:
            continue
        key = (m.group(1) + m.group(2) + m.group(3)).upper()
        vendor = " ".join(m.group(4).split())[:80]
        if vendor and key not in table and not _has_control(vendor):
            table[key] = vendor
    return table


def _load_oui(paths: Iterable[str] = OUI_PATHS) -> None:
    for path in paths:
        try:
            if os.path.getsize(path) > OUI_MAX_BYTES:
                continue
            with open(path, encoding="utf-8", errors="replace") as handle:
                table = parse_oui(handle)
        except OSError:
            continue
        if table:
            _OUI.update(table=table, path=path)
            break
    _OUI["loaded"] = True


def mac_info(mac: str | None, paths: Iterable[str] = OUI_PATHS) -> dict | None:
    """{"mac", "vendor"|None, "random": bool, "source"} – random = lokal verwaltete Adresse
    (Smartphones und Laptops wählen sie aus Datenschutzgründen je WLAN zufällig)."""
    if not mac or not re.match(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$", mac):
        return None
    first = int(mac[:2], 16)
    random_mac = bool(first & 0x02)
    with _OUI_LOCK:
        if not _OUI["loaded"]:
            _load_oui(paths)
    vendor = None if random_mac else _OUI["table"].get(mac.replace(":", "")[:6].upper())
    return {"mac": mac, "vendor": vendor, "random": random_mac, "vendor_list": bool(_OUI["table"])}


# ---------------------------------------------------------------------------
# Vermutete Client-Software
# ---------------------------------------------------------------------------

def _poll_text(poll: Any) -> str:
    if poll == 0:
        return "Poll-Feld 0 (nicht gesetzt)"
    if isinstance(poll, int) and -6 <= poll <= 17:
        return f"Poll-Feld {poll} (2^{poll} = {_fmt_seconds(2.0 ** poll)})"
    return f"Poll-Feld {poll}"


def _fmt_seconds(value: float) -> str:
    if value < 1:
        return f"{numfmt.number(value * 1000, group=False)} ms"
    if value < 120:
        return f"{numfmt.number(value, group=False)} s"
    if value < 7200:
        return f"{numfmt.number(value / 60, group=False)} min"
    return f"{numfmt.number(value / 3600, group=False)} h"


_IOT_VENDORS = ("espressif", "tuya", "shelly", "allterco", "sonoff", "itead", "raspberry", "texas instruments",
                "silicon labs", "nordic", "realtek semiconductor", "azurewave", "murata", "hui zhou gaoshengda",
                "beijing xiaomi", "xiaomi", "signify", "philips lighting", "ubiquiti", "tp-link", "avm")
_APPLE_HINT = re.compile(r"(?i)(iphone|ipad|macbook|imac|mac-?mini|apple-?tv|homepod|\bmbp\b|\bapple\b)")
_WINDOWS_HINT = re.compile(r"(?i)^(desktop|laptop|win)-[a-z0-9]{4,}|windows")
_IOT_HINT = re.compile(r"(?i)(esp[-_]?(32|8266)?[-_][0-9a-f]{4,}|esp32|esp8266|shelly|tasmota|sonoff|tuya|wled|"
                       r"espressif|hue-?bridge|\bplug\b)")
_ANDROID_HINT = re.compile(r"(?i)(android|galaxy|pixel)")


def guess_software(entry: dict, mac: dict | None = None, hostnames: Iterable[str] = ()) -> dict:
    """Vermutung, welche Software hinter den Anfragen steckt. Kein Beweis – nur Indizien.

    Rückgabe: {"candidates": [{"label", "confidence": "wahrscheinlich"|"möglich",
    "reasons": [...]}], "basis": [...]} – höchstens drei Kandidaten, bester zuerst.
    """
    version = entry.get("version")
    poll = entry.get("poll")
    state = entry.get("state")
    bare = entry.get("bare")
    stratum = entry.get("stratum")
    interval = entry.get("interval")
    vendor = ((mac or {}).get("vendor") or "").lower()
    names = " ".join(h for h in hostnames if h)
    scores: dict[str, list] = {}

    def add(key: str, points: int, reason: str) -> None:
        scores.setdefault(key, [0, []])
        scores[key][0] += points
        scores[key][1].append(reason)

    poll_ok = isinstance(poll, int) and not isinstance(poll, bool)
    # Windows-Zeitdienst (w32time): NTP-Version 3, Poll-Feld meist 10 … 15 (17 = eine Woche).
    if version == 3 and poll_ok and 10 <= poll <= 17:
        add("windows", 3, f"NTP-Version 3 und {_poll_text(poll)} – typisch für den Windows-Zeitdienst")
    elif version == 3:
        add("windows", 1, "NTP-Version 3, typisch für Windows und ältere einfache Geräte (SNTP)")
        add("sntp", 1, "NTP-Version 3, typisch für Windows und ältere einfache Geräte (SNTP)")
    if version in (1, 2):
        add("sntp", 3, f"NTP-Version {version} – sehr alter oder sehr einfacher Client")
    if state == clientmon.OBFUSCATED:
        add("chrony", 3, "Zufallszahl statt Uhrzeit, typisch für chrony, NTPsec und OpenNTPD")
        if poll_ok and 6 <= poll <= 10:
            add("chrony", 1, f"{_poll_text(poll)} – Standardbereich von chrony")
    if state == clientmon.NO_TIMESTAMP:
        add("sntp", 3, "Keine Uhrzeit in der Anfrage, typisch für kleine Geräte mit SNTP")
    if state in (clientmon.OK, clientmon.WRONG_CLOCK) and version == 4:
        if bare:
            add("timesyncd", 2, "NTP-Version 4, nur die Uhrzeit ausgefüllt, typisch für "
                                "systemd-timesyncd und andere einfache Clients")
            add("sntp", 1, "Nur Sendezeit gefüllt – schlanker SNTP-Client")
            add("apple", 1, "Nur Sendezeit gefüllt – fragen auch Apple-Geräte so")
            if isinstance(interval, (int, float)) and 30 <= interval <= 2100:
                add("timesyncd", 1, f"Fragt etwa alle {_fmt_seconds(interval)}, passend zu "
                                    "systemd-timesyncd (32 s … 34 min)")
        elif isinstance(stratum, int) and stratum > 0:
            add("ntpd", 3, f"Uhrzeit und eigenes Stratum ({stratum}) in der Anfrage, typisch für den "
                           "klassischen ntpd")
            if poll_ok and 6 <= poll <= 10:
                add("ntpd", 1, f"{_poll_text(poll)} – Standardbereich von ntpd")
    if isinstance(interval, (int, float)) and interval >= 3000 and bare is not False:
        add("sntp", 1, f"Fragt nur etwa alle {_fmt_seconds(interval)}, typisch für IoT-Geräte "
                       "(ESP-IDF fragt stündlich)")
    if vendor:
        if "apple" in vendor:
            add("apple", 4, f"Hersteller laut MAC: {mac.get('vendor')}")
        elif "microsoft" in vendor:
            add("windows", 2, f"Hersteller laut MAC: {mac.get('vendor')}")
        elif any(v in vendor for v in _IOT_VENDORS):
            add("sntp", 3, f"Hersteller laut MAC: {mac.get('vendor')}, baut vor allem Funkmodule und IoT-Technik")
    if (mac or {}).get("random"):
        add("apple", 1, "Zufällige MAC-Adresse, typisch für iPhone, Android und Windows im WLAN")
        add("mobile", 2, "Zufällige MAC-Adresse, typisch für iPhone, Android und Windows im WLAN")
    if names:
        if _APPLE_HINT.search(names):
            add("apple", 3, "Name deutet auf ein Apple-Gerät hin")
        if _WINDOWS_HINT.search(names):
            add("windows", 3, "Name sieht nach einem Windows-PC aus (DESKTOP-…/LAPTOP-…)")
        if _IOT_HINT.search(names):
            add("sntp", 3, "Name deutet auf ein IoT-Gerät hin (ESP, Shelly, Tasmota …)")
        if _ANDROID_HINT.search(names):
            add("mobile", 2, "Name deutet auf ein Android-Gerät hin")

    labels = {
        "windows": "Windows (Zeitdienst w32time)",
        "timesyncd": "Linux mit systemd-timesyncd",
        "chrony": "chrony, NTPsec oder OpenNTPD (Linux/BSD, Router, NAS)",
        "ntpd": "ntpd (klassischer NTP-Dienst, z. B. ältere NAS und Router)",
        "sntp": "Einfacher SNTP-Client (ESP32/ESP8266, IoT, Kameras, Drucker)",
        "apple": "Apple (macOS, iOS, tvOS)",
        "mobile": "Smartphone oder Laptop",
    }
    ranked = sorted(scores.items(), key=lambda kv: -kv[1][0])
    candidates = []
    for key, (points, reasons) in ranked[:3]:
        if points < 2 and candidates:
            continue
        candidates.append({"key": key, "label": labels[key],
                           "confidence": "wahrscheinlich" if points >= 4 else "möglich",
                           "reasons": reasons})
    basis = []
    if version is not None:
        basis.append(f"NTP-Version {version}")
    if poll is not None:
        basis.append(_poll_text(poll))
    if isinstance(interval, (int, float)):
        basis.append(f"Abstand der Anfragen ≈ {_fmt_seconds(interval)}")
    return {"candidates": candidates, "basis": basis}


# ---------------------------------------------------------------------------
# Netzüberblick
# ---------------------------------------------------------------------------

BINS = (("lt1ms", "< 1 ms", 0.001), ("1-10ms", "1–10 ms", 0.01), ("10-100ms", "10–100 ms", 0.1),
        ("0.1-1s", "0,1–1 s", 1.0), ("gt1s", "> 1 s", float("inf")))
CHATTY_INTERVAL = 8.0
CHATTY_MIN_REQUESTS = 5
CHATTY_RECENT = 600.0
SILENT_FACTOR = 3.0
SILENT_MAX = 86400.0
SILENT_MIN = 120.0
LIST_LIMIT = 10


def expected_interval(entry: dict) -> float | None:
    """Gemessener typischer Abstand, sonst das Poll-Feld (2^poll) als Ersatz."""
    interval = entry.get("interval")
    if isinstance(interval, (int, float)) and interval > 0:
        return float(interval)
    poll = entry.get("poll")
    if isinstance(poll, int) and not isinstance(poll, bool) and 4 <= poll <= 17:
        return float(2 ** poll)
    return None


def silent_reason(entry: dict, now: float) -> str | None:
    """Warum ein Gerät als verstummt gilt – oder None."""
    last = entry.get("last_seen")
    if not isinstance(last, (int, float)) or (entry.get("requests") or 0) < 2:
        return None
    age = now - last
    if age > SILENT_MAX:
        return "seit über 24 h keine Anfrage"
    expected = expected_interval(entry)
    if expected and age > max(SILENT_FACTOR * expected, SILENT_MIN):
        return f"fragt sonst etwa alle {_fmt_seconds(expected)}, seit {_fmt_seconds(age)} still"
    return None


def is_chatty(entry: dict, now: float) -> bool:
    """Fragt ungewöhnlich oft (und gerade noch)."""
    interval, last = entry.get("interval"), entry.get("last_seen")
    return (isinstance(interval, (int, float)) and 0 < interval < CHATTY_INTERVAL
            and (entry.get("requests") or 0) >= CHATTY_MIN_REQUESTS
            and isinstance(last, (int, float)) and now - last < CHATTY_RECENT)


def overview(clients: dict[str, dict], meta: dict[str, dict] | None = None,
             now: float | None = None) -> dict:
    """Netzüberblick aus clientmon.status()["clients"]."""
    now = time.time() if now is None else now
    meta = meta or {}
    bins = {key: 0 for key, _label, _limit in BINS}
    bins["wrong"] = 0
    unmeasurable = 0
    measured = []
    silent = []
    chatty = []

    def item(ip: str, entry: dict, **extra) -> dict:
        out = {"address": ip, "name": (meta.get(ip) or {}).get("name") or None,
               "offset": entry.get("ewma"), "state": entry.get("state"),
               "last_seen": entry.get("last_seen"), "interval": entry.get("interval")}
        out.update(extra)
        return out

    for ip, entry in clients.items():
        if not isinstance(entry, dict):
            continue
        reason = silent_reason(entry, now)
        if reason:
            silent.append(item(ip, entry, reason=reason))
        last = entry.get("last_seen")
        if is_chatty(entry, now):
            chatty.append(item(ip, entry, rate_per_min=60.0 / entry["interval"]))
        if not entry.get("measurable") or not isinstance(entry.get("ewma"), (int, float)):
            unmeasurable += 1
            continue
        if reason and now - (last or 0) > SILENT_MAX:
            continue  # alte Werte verzerren das „jetzt“
        value = abs(entry["ewma"])
        if entry.get("state") == clientmon.WRONG_CLOCK or value > clientmon.ABSURD:
            bins["wrong"] += 1
        else:
            for key, _label, limit in BINS:
                if value < limit:
                    bins[key] += 1
                    break
        measured.append(item(ip, entry))
    worst = sorted(measured, key=lambda c: -abs(c["offset"]))[:5]
    silent.sort(key=lambda c: -(c.get("last_seen") or 0))
    chatty.sort(key=lambda c: c.get("interval") or 0)
    labels = [{"key": key, "label": label_text} for key, label_text, _ in BINS]
    labels.append({"key": "wrong", "label": "falsche Uhr"})
    return {
        "histogram": [{**b, "count": bins[b["key"]]} for b in labels],
        "measured": len(measured), "unmeasurable": unmeasurable, "total": len(clients),
        "worst": worst,
        "silent": silent[:LIST_LIMIT], "silent_total": len(silent),
        "chatty": chatty[:LIST_LIMIT], "chatty_total": len(chatty),
        "limits": {"chatty_interval": CHATTY_INTERVAL, "silent_factor": SILENT_FACTOR,
                   "silent_max": SILENT_MAX},
    }


# ---------------------------------------------------------------------------
# Messbar? – mit Grund
# ---------------------------------------------------------------------------

def measurable_reason(entry: dict) -> str:
    state = entry.get("state")
    total = entry.get("requests") or 0
    measured = entry.get("count") or 0
    obf = entry.get("obfuscated") or 0
    nots = entry.get("no_timestamp") or 0
    counts = f"{measured} von {total} Anfragen mit echter Uhrzeit"
    if state == clientmon.OK:
        return f"Das Gerät schickt seine echte Uhrzeit mit ({counts})."
    if state == clientmon.WRONG_CLOCK:
        return (f"Die Uhr des Geräts ist falsch gestellt. Sie liegt gleichbleibend mehr als einen Tag "
                f"daneben ({counts}).")
    if state == clientmon.OBFUSCATED:
        return (f"Das Gerät schickt zum Schutz eine Zufallszahl statt seiner Uhrzeit "
                f"({obf} von {total} Anfragen). Das ist gut, nur messen lässt es sich so nicht.")
    if state == clientmon.NO_TIMESTAMP:
        return f"Das Gerät schickt keine Uhrzeit mit, nur Nullen ({nots} von {total} Anfragen)."
    return "Noch keine Anfrage gesehen."


# ---------------------------------------------------------------------------
# Aktiv nachmessen: eine NTP-Anfrage an das Gerät
# ---------------------------------------------------------------------------

PROBE_TIMEOUT = 2.0
PROBE_PER_CLIENT = 30.0       # Sekunden zwischen zwei Messungen desselben Geräts
PROBE_GLOBAL = 10             # höchstens so viele Messungen …
PROBE_WINDOW = 60.0           # … in diesem Zeitraum
_PROBE_LOCK = threading.Lock()
_PROBE_LAST: dict[str, float] = {}
_PROBE_RECENT: list[float] = []


LINK_LOCAL_PROBE = ("Adressen mit fe80:: lassen sich nicht nachmessen: ntp-gui weiß nicht, an welcher "
                    "Netzwerkkarte das Gerät hängt.")


class ProbeLimited(Exception):
    def __init__(self, text: str, retry_after: float) -> None:
        super().__init__(text)
        self.retry_after = retry_after


def _ntp_ts(raw: bytes) -> float:
    sec, frac = struct.unpack("!II", raw)
    return sec - NTP_EPOCH_OFFSET + frac / 2**32


def parse_server_reply(data: bytes, nonce: bytes) -> dict | None:
    """Antwort im Server-Modus (4) mit unserer Zufalls-Sendezeit als Origin – sonst None."""
    if len(data) < 48:
        return None
    lvm, stratum = data[0], data[1]
    if lvm & 7 != 4 or data[24:32] != nonce:
        return None
    if stratum == 0:  # Kiss-o'-Death oder nicht synchron
        return {"kod": data[12:16].decode("ascii", "replace").strip("\x00 "), "stratum": 0,
                "leap": lvm >> 6, "version": (lvm >> 3) & 7}
    # refid: Referenz-ID als 8 Hex-Zeichen (Stratum 1: Kürzel wie „GPS“, sonst IPv4 bzw. Hash einer IPv6-Adresse).
    return {"stratum": stratum, "leap": lvm >> 6, "version": (lvm >> 3) & 7, "refid": data[12:16].hex().upper(),
            "ref_time": _ntp_ts(data[16:24]) if any(data[16:24]) else None,
            "rx": _ntp_ts(data[32:40]), "tx": _ntp_ts(data[40:48])}


def _reset_probe_limits() -> None:
    with _PROBE_LOCK:
        _PROBE_LAST.clear()
        _PROBE_RECENT.clear()


def _reserve(ip: str, now: float) -> None:
    with _PROBE_LOCK:
        last = _PROBE_LAST.get(ip)
        if last is not None and now - last < PROBE_PER_CLIENT:
            wait = PROBE_PER_CLIENT - (now - last)
            raise ProbeLimited(f"Dieses Gerät wurde gerade erst gemessen – erneut in {wait:.0f} s.", wait)
        _PROBE_RECENT[:] = [t for t in _PROBE_RECENT if now - t < PROBE_WINDOW]
        if len(_PROBE_RECENT) >= PROBE_GLOBAL:
            wait = PROBE_WINDOW - (now - _PROBE_RECENT[0])
            raise ProbeLimited(f"Höchstens {PROBE_GLOBAL} Messungen pro Minute – erneut in {wait:.0f} s.", wait)
        _PROBE_LAST[ip] = now
        _PROBE_RECENT.append(now)
        if len(_PROBE_LAST) > 4000:
            for key, t in list(_PROBE_LAST.items()):
                if now - t >= PROBE_PER_CLIENT:
                    del _PROBE_LAST[key]


def ntp_query(ip: str, port: int = 123, timeout: float = PROBE_TIMEOUT) -> dict | None:
    """Eine Anfrage im Client-Modus (Sendezeit zufällig – verrät nichts über unsere Uhr)."""
    nonce = os.urandom(8)
    packet = b"\x23" + bytes(39) + nonce
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_DGRAM)
    try:
        sock.settimeout(timeout)
        sock.connect((ip, port))  # nur Antworten genau dieses Geräts annehmen
        t1 = time.time()
        m1 = time.monotonic()
        sock.send(packet)
        deadline = m1 + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            sock.settimeout(left)
            try:
                data = sock.recv(512)
            except (socket.timeout, ConnectionRefusedError):
                return None
            m4 = time.monotonic()
            reply = parse_server_reply(data, nonce)
            if reply is not None:
                break
        t4 = t1 + (m4 - m1)
        if "rx" in reply:
            reply["offset"] = ((reply["rx"] - t1) + (reply["tx"] - t4)) / 2
            reply["rtt"] = max(0.0, (t4 - t1) - (reply["tx"] - reply["rx"]))
            del reply["rx"], reply["tx"]
        else:
            reply["rtt"] = m4 - m1
        return reply
    except OSError:
        return None
    finally:
        sock.close()


def probe(ip: Any, known: Callable[[str], bool], query: Callable[..., dict | None] = ntp_query,
          now: float | None = None) -> dict:
    """„Aktiv nachmessen“: nur bekannte Clients mit privater Adresse; Ratenbegrenzung."""
    addr = clean_ip(ip)
    if addr is None:
        raise MetaError("Ungültige IP-Adresse.")
    if not is_lan(addr):
        raise MetaError("Nachmessen geht nur bei privaten Adressen im LAN.")
    if is_link_local(addr):
        raise MetaError(LINK_LOCAL_PROBE)
    if not known(addr):
        raise MetaError("Dieses Gerät hat hier noch nie nach der Zeit gefragt. Nachmessen geht nur bei bekannten Clients.")
    _reserve(addr, time.monotonic() if now is None else now)
    reply = query(addr)
    stamp = time.time()
    if reply is None:
        return {"ip": addr, "t": stamp, "answered": False,
                "text": "antwortet nicht auf NTP (bei den meisten Geräten normal)"}
    if reply.get("kod") is not None:
        return {"ip": addr, "t": stamp, "answered": True, "offset": None, "rtt": reply.get("rtt"),
                "stratum": 0, "text": f"antwortet, hat aber selbst keine gültige Zeit (Stratum 0, „{reply['kod']}“)"}
    return {"ip": addr, "t": stamp, "answered": True, "offset": reply.get("offset"), "rtt": reply.get("rtt"),
            "stratum": reply.get("stratum"), "leap": reply.get("leap"), "version": reply.get("version"),
            "text": "antwortet auf NTP, ist also selbst ein Zeitserver"}


# ---------------------------------------------------------------------------
# Detailseite
# ---------------------------------------------------------------------------

def detail(ip: Any, cfg: dict, since: float | None = None,
           resolver: Callable[[str], Any] = socket.gethostbyaddr,
           chrony_row: dict | None = None) -> dict | None:
    """Detailseite eines Clients. chrony_row: die Zeile aus „chronyc clients“ zu dieser Adresse – damit
    hat auch ein Gerät, das nur chronyd kennt (Messung aus oder gerade gestartet), eine Detailseite."""
    addr = clean_ip(ip)
    if addr is None:
        raise MetaError("Ungültige IP-Adresse.")
    import clientdev
    entry = clientmon.client(addr)
    meta = all_meta().get(addr, {})
    try:
        # Nur, was zu diesem Gerät gehört – auch von seinen früheren Adressen, nie vom Vorgänger an dieser.
        entry = clientdev.own_part(entry, clientdev.start_of(addr))
        history = clientmon.samples(addr, since, spans=clientdev.spans_at(addr))
    except Exception:  # noqa: BLE001
        history = []
    if entry is None and not history and not meta and not chrony_row:
        return None
    entry = dict(entry or {})
    # Zuerst gesehen: auch ein älterer gespeicherter Messpunkt zählt (Tabelle nach Verlust neu begonnen).
    if history and (not isinstance(entry.get("first_seen"), (int, float)) or history[0][0] < entry["first_seen"]):
        entry["first_seen"] = history[0][0]
    mac = mac_info(entry.get("mac"))
    rdns_reason = rdns_allowed(addr, cfg)
    rdns = reverse_name(addr, resolver) if rdns_reason is None else None
    software = guess_software(entry, mac, [rdns or "", meta.get("name") or ""])
    out = {
        "address": addr,
        "entry": {k: v for k, v in entry.items() if k not in clientmon.MAC_KEYS},
        "samples": history,
        "name": meta.get("name") or "",
        "note": meta.get("note") or "",
        "rdns": rdns,
        "rdns_skipped": rdns_reason,
        "mac": mac,
        "measurable_reason": (measurable_reason(entry) if entry or history or not chrony_row
                              else "Die Messung hat noch keine Anfrage gesehen. chronyd kennt das Gerät "
                                   "schon (Karte „Laut chrony“)."),
        "software": software,
        "silent": silent_reason(entry, time.time()) if entry else None,
        "probe_allowed": is_lan(addr) and not is_link_local(addr) and bool(entry),
        "probe_blocked": LINK_LOCAL_PROBE if is_link_local(addr) else None,
        "retention_days": clientmon.SAMPLE_RETENTION // 86400,
        "chrony": _chrony_view(chrony_row),
    }
    return out


def blank_detail(cfg: dict, name: str = "", note: str = "") -> dict:
    """Detailseite eines Geräts ohne aktuelle Adresse (nur geprüft oder lange weg) – gleiche Felder, keine Messwerte."""
    return {"address": None, "entry": {}, "samples": [], "name": name, "note": note, "rdns": None,
            "rdns_skipped": None if cfg.get("clients_rdns", False) else rdns_allowed("", cfg), "mac": None,
            "measurable_reason": "", "software": {"candidates": [], "basis": []}, "silent": None, "probe_allowed": False,
            "probe_blocked": None, "retention_days": clientmon.SAMPLE_RETENTION // 86400, "chrony": None}


def _chrony_view(row: dict | None) -> dict | None:
    """Nur die Zähler aus chronyd, die die Detailseite zeigt."""
    if not row:
        return None
    return {key: row.get(key) for key in ("ntp_packets", "ntp_dropped", "ntp_interval", "ntp_last_rx")}


def fmt_offset(value: float) -> str:
    """Abweichung deutsch formatiert, mit Vorzeichen: „+12,3 ms“, „−1,25 s“, „+3 Tage“."""
    a = abs(value)
    if a >= 86400:
        days = value / 86400
        return f"{numfmt.number(days, 0 if a >= 2 * 86400 else 1, signed=True, group=False)} Tage"
    if a >= 1:
        return f"{numfmt.number(value, 2, signed=True, group=False)} s"
    return numfmt.ms(value, 0 if a >= 0.01 else 1, signed=True)
