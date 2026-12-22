"""Einstellungen: Schema, Validierung, Speicherung.

Jede Einstellung hat einen Standardwert, optional eine Umgebungsvariable und
optional einen Wert, der im Dashboard gespeichert wurde. Vorrang:

    im Dashboard gespeichert  >  Umgebungsvariable  >  Standardwert

Damit bleiben bestehende Compose-Dateien gültig (Env = Startwerte), und was
im Dashboard eingestellt wird, gewinnt. Gespeichert wird als JSON im Volume
von chrony (/var/lib/chrony), das in allen Compose-Vorlagen ohnehin
persistent ist.

Alles, was hier hereinkommt, landet später in chrony.conf/ptp4l.conf. Die
Validierung ist deshalb streng: keine Zeilenumbrüche, nur erlaubte Zeichen,
Optionen nur aus einer Positivliste. Ein Wert, der die Prüfung nicht besteht,
wird abgelehnt statt "repariert".
"""

from __future__ import annotations

import base64
import contextlib
import errno
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import stat as stat_mod
import sys
import tempfile
import threading
import time
from typing import Any, Callable

import numfmt
import textsafe

DATA_DIR = os.environ.get("NTPGUI_DATA_DIR", "/var/lib/chrony/ntp-gui")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

# Abschnitte in der Reihenfolge, in der das Dashboard sie zeigt.
SECTIONS = [
    ("ntp", "Zeitquellen (NTP)", "Woher dieser Server selbst seine Zeit bezieht."),
    ("lan", "Zeitserver für das LAN", "Wer diesen Server fragen darf und wie er antwortet."),
    ("nts", "NTS (Network Time Security)", "Kryptografisch abgesicherte Zeit – als Client und optional als Server."),
    ("dns", "DNS für ntp-gui", "Über welche DNS-Server ntp-gui selbst die Namen seiner Zeitquellen auflöst – "
            "gegen Schleifen, wenn der DNS im LAN Zeitserver-Namen auf ntp-gui umschreibt."),
    ("gps", "GPS / GNSS", "Ein GPS-Empfänger als eigene Referenzuhr (Stratum 0)."),
    ("ptp", "PTP (IEEE 1588)", "Präzisionszeit über das Netzwerk – braucht passende Hardware."),
    ("web", "Dashboard", "Darstellung, Verlauf und Zugriffsschutz."),
]

# Welche Dienste eine Änderung neu starten muss.
RESTART_SERVICES = "services"  # chronyd, gpsd, ptp4l, phc2sys
RESTART_NONE = "none"          # wirkt sofort im Dashboard


class ValidationError(ValueError):
    """Ein Wert hat die Prüfung nicht bestanden."""


# ---------------------------------------------------------------------------
# Validatoren
# ---------------------------------------------------------------------------

_HOST_RE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
                      r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.?$")
_DEVICE_RE = re.compile(r"^/dev/[A-Za-z0-9._/:+-]{1,200}$")
_IFACE_RE = re.compile(r"^[A-Za-z0-9._:-]{1,15}$")
_SAFE_TEXT_RE = re.compile(r"^[^\x00-\x1f\x7f]{0,120}$")
_REFID_RE = re.compile(r"^[A-Za-z0-9]{1,4}$")
_NUMBER_RE = re.compile(r"^-?[0-9]+(\.[0-9]+)?([eE]-?[0-9]+)?$")
_INTEGER_RE = re.compile(r"^-?[0-9]+$")
_IP_CHARS_RE = re.compile(r"[0-9A-Fa-f:.]{2,45}")
_NET_CHARS_RE = re.compile(r"[0-9A-Fa-f:.]{2,45}(/[0-9.]{1,15})?")

# chrony-Optionen für server/pool/peer, die im Dashboard erlaubt sind.
# Wert = Anzahl erwarteter Zahlenargumente.
SOURCE_OPTIONS = {
    "iburst": 0, "burst": 0, "prefer": 0, "noselect": 0, "trust": 0, "require": 0,
    "nts": 0, "xleave": 0, "auto_offline": 0, "offline": 0, "copy": 0,
    "minpoll": 1, "maxpoll": 1, "presend": 1, "minstratum": 1, "polltarget": 1,
    "version": 1, "port": 1, "ntsport": 1, "maxdelay": 1, "maxdelayratio": 1,
    "maxdelaydevratio": 1, "mindelay": 1, "asymmetry": 1, "offset": 1, "filter": 1,
    "maxsamples": 1, "minsamples": 1, "maxsources": 1, "certset": 1,
}
# Diese Argumente liest chrony als Ganzzahl – „1.5“ oder „1e3“ machen die ganze Zeile ungültig.
SOURCE_INTEGER_OPTIONS = frozenset({
    "minpoll", "maxpoll", "presend", "minstratum", "polltarget", "version", "port", "ntsport",
    "filter", "maxsamples", "minsamples", "maxsources", "certset",
})
# chrony-Optionen für refclock-Zeilen.
REFCLOCK_OPTIONS = {
    "noselect": 0, "prefer": 0, "trust": 0, "require": 0, "tai": 0, "pps": 0,
    "poll": 1, "dpoll": 1, "refid": 1, "lock": 1, "rate": 1, "minsamples": 1,
    "maxsamples": 1, "offset": 1, "delay": 1, "precision": 1, "maxdispersion": 1,
    "stratum": 1, "width": 1, "filter": 1, "maxlockage": 1,
}
REFCLOCK_INTEGER_OPTIONS = frozenset({
    "poll", "dpoll", "rate", "minsamples", "maxsamples", "stratum", "filter", "maxlockage",
})
# phc2sys-Kommandozeile: Schalter -> Anzahl Argumente.
# "-rr" ist die Kurzform von "-r -r" (Systemuhr darf auch QUELLE sein, siehe
# phc2sys(8)); als eigenes Wort erlaubt, weil man es so üblicherweise schreibt.
PHC2SYS_FLAGS = {
    "-a": 0, "-r": 0, "-rr": 0, "-m": 0, "-q": 0, "-z": 1, "-s": 1, "-c": 1, "-d": 1,
    "-O": 1, "-n": 1, "-N": 1, "-R": 1, "-L": 1, "-u": 1, "-w": 0, "-t": 1,
    "-E": 1, "-P": 1, "-I": 1, "-S": 1, "-F": 1, "-M": 1, "-C": 1, "-l": 1,
}


def _ip(text: str, version: int | None = None):
    """Wie ipaddress.ip_address, aber ohne IPv6-Scope-ID („fe80::1%eth0“): Python nimmt nach dem „%“
    fast jedes Zeichen an, auch Zeilenumbrüche – und chrony versteht Scope-IDs ohnehin nicht. Wirft
    ValueError wie ip_address."""
    text = str(text)
    if not _IP_CHARS_RE.fullmatch(text):
        raise ValueError("keine IP-Adresse ohne Zusätze")
    address = ipaddress.ip_address(text)
    if version is not None and address.version != version:
        raise ValueError("falsche IP-Version")
    return address


def _net(text: str):
    """ip_network(strict=False) ohne Scope-ID und ohne fremde Zeichen (siehe _ip)."""
    text = str(text)
    if not _NET_CHARS_RE.fullmatch(text):
        raise ValueError("kein Netz ohne Zusätze")
    return ipaddress.ip_network(text, strict=False)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "ja"}:
        return True
    if text in {"0", "false", "no", "off", "nein", ""}:
        return False
    raise ValidationError(f"„{value}“ ist kein Ja/Nein-Wert")


# Zahlen als Text: nur ASCII-Ziffern in der üblichen Schreibweise (kein „1_0“, keine anderen Ziffernsysteme,
# kein „inf“/„nan“). Ganzzahl-Felder ohne Nachkommastellen.
_INT_TEXT = re.compile(r"[+-]?[0-9]+", re.ASCII)
_FLOAT_TEXT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", re.ASCII)


def _as_number(kind: type, minimum=None, maximum=None) -> Callable[[Any], Any]:
    def convert(value: Any):
        if isinstance(value, bool):
            raise ValidationError("Zahl erwartet")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValidationError("Zahl erwartet (endlicher Wert)")
        if kind is int and isinstance(value, float) and not value.is_integer():
            raise ValidationError(f"Ganze Zahl erwartet (nicht {value})")
        if not isinstance(value, (int, float)):
            text = str(value).strip()
            if not (_INT_TEXT if kind is int else _FLOAT_TEXT).fullmatch(text):
                raise ValidationError(f"„{textsafe.clean(value, 40)}“ ist keine gültige Zahl"
                                      + (" (ganze Zahl erwartet)" if kind is int else ""))
            value = text
        try:
            number = kind(value)
        except (TypeError, ValueError, OverflowError):
            raise ValidationError(f"„{textsafe.clean(value, 40)}“ ist keine gültige Zahl") from None
        if kind is float and not math.isfinite(number):
            raise ValidationError("Zahl erwartet (endlicher Wert)")
        if minimum is not None and number < minimum:
            raise ValidationError(f"Mindestens {minimum}")
        if maximum is not None and number > maximum:
            raise ValidationError(f"Höchstens {maximum}")
        return number
    return convert


# Ratelimit für NTP und NTS-KE (Stufen, chrony-Zeilen in confgen.RATELIMIT_LINES). Ja/Nein aus älteren
# Versionen und aus NTP_RATELIMIT=true/false gilt weiter: „ja“ war die heutige Stufe „streng“.
RATELIMIT_LEVELS = ("aus", "schonend", "streng")


def _as_ratelimit(value: Any) -> str:
    text = str(value).strip().lower() if not isinstance(value, bool) else ""
    if text in RATELIMIT_LEVELS:
        return text
    try:
        return "streng" if _as_bool(value) else "aus"
    except ValidationError:
        raise ValidationError(f"Erlaubt: {', '.join(RATELIMIT_LEVELS)} (oder true/false)") from None


# Netze, die nicht öffentlich erreichbar sind: privat, CGNAT, Loopback, Link-Local, ULA, Dokumentation.
_NON_PUBLIC = [ipaddress.ip_network(net) for net in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "::1/128", "::/128", "fc00::/7", "fe80::/10", "2001:db8::/32")]


def public_networks(networks: Any) -> list[str]:
    """Einträge aus „Erlaubte Netze“, die öffentliche Adressen einschließen („all“, 0.0.0.0/0, ::/0,
    ein Netz eines Providers …). Leer heißt: Der Zeitserver antwortet nur privaten Netzen."""
    out = []
    for item in networks or []:
        text = str(item).strip()
        if text.lower() == "all":
            out.append(text)
            continue
        try:
            net = ipaddress.ip_network(text, strict=False)
        except ValueError:
            continue
        if net.version == 6 and net.prefixlen >= 96 and net.network_address.ipv4_mapped:
            mapped = ipaddress.ip_network(f"{net.network_address.ipv4_mapped}/{net.prefixlen - 96}", strict=False)
            net = mapped
        if not any(net.version == other.version and net.subnet_of(other) for other in _NON_PUBLIC):
            out.append(text)
    return out


def _as_choice(*choices: str) -> Callable[[Any], str]:
    def convert(value: Any) -> str:
        text = str(value).strip()
        if text not in choices:
            raise ValidationError(f"Erlaubt: {', '.join(choices)}")
        return text
    return convert


def _as_text(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    if not _SAFE_TEXT_RE.match(text):
        raise ValidationError("Steuerzeichen oder zu lang (max. 120 Zeichen)")
    return text


def _as_bind_address(value: Any) -> str:
    """Leer (alle Adressen) oder genau eine IP-Adresse – mehr versteht chronys „bindaddress“ nicht."""
    text = str(value if value is not None else "").strip()
    if not text:
        return ""
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        address = None
    if address is None or getattr(address, "scope_id", None):
        raise ValidationError(f"„{text[:60]}“ ist keine einzelne IP-Adresse. Trag genau eine Adresse "
                              "ein, z. B. 192.168.1.5 – oder lass das Feld leer.")
    return str(address)


def _as_device(optional: bool = True) -> Callable[[Any], str]:
    def convert(value: Any) -> str:
        text = str(value if value is not None else "").strip()
        if not text and optional:
            return ""
        if not _DEVICE_RE.match(text) or ".." in text:
            raise ValidationError("Gerätepfad muss mit /dev/ beginnen, z. B. /dev/ttyACM0")
        return text
    return convert


def _as_interface(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    if text and not _IFACE_RE.match(text):
        raise ValidationError("Ungültiger Interface-Name, z. B. eth0 oder enp1s0")
    return text


def _as_host(value: Any) -> str:
    text = str(value).strip()
    try:
        _ip(text)
        return text
    except ValueError:
        pass
    if not _HOST_RE.match(text):
        raise ValidationError(f"„{text}“ ist kein gültiger Hostname oder keine IP-Adresse")
    return text


# Erlaubte Orte für Zertifikat/Schlüssel des NTS-Servers. /config ist das
# Konfigurations-Volume, /certs der empfohlene Mount für Zertifikate eines
# Reverse Proxys (z. B. NPM: /data/letsencrypt bzw. /etc/letsencrypt, Zoraxy:
# conf/certs), /etc/letsencrypt für den direkten Certbot-Mount. Die Dateien
# werden für chronyd kopiert (siehe confgen.prepare_nts_files) – deshalb darf
# hier nicht jeder Pfad stehen, sonst ließe sich über das Dashboard z. B.
# /etc/shadow in ein für _chrony lesbares Verzeichnis kopieren.
NTS_CERT_ROOTS = ("/config/", "/certs/", "/etc/letsencrypt/")
_CERT_PATH_RE = re.compile(r"^/[A-Za-z0-9._@+,~/-]{1,250}$")


def cert_path_allowed(path: str) -> bool:
    """Absolut, unter NTS_CERT_ROOTS, ohne '..', ohne Leer-/Steuerzeichen."""
    if not isinstance(path, str) or not _CERT_PATH_RE.match(path):
        return False
    parts = path.split("/")
    if any(part in {"..", "."} for part in parts) or "//" in path or path.endswith("/"):
        return False
    return any(path.startswith(root) and len(path) > len(root) for root in NTS_CERT_ROOTS)


def _as_cert_path(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    if not cert_path_allowed(text):
        raise ValidationError(
            "Absoluter Pfad unter " + ", ".join(r.rstrip("/") for r in NTS_CERT_ROOTS)
            + " erwartet, ohne Leerzeichen und ohne „..“, z. B. /certs/live/npm-1/fullchain.pem")
    return text


def _as_public_name(value: Any) -> str:
    """Öffentlicher Name des NTP-Servers für ntsntpserver; leer = keiner."""
    text = str(value if value is not None else "").strip().rstrip(".").lower()
    if not text:
        return ""
    return _as_host(text)


_URL_PATH_RE = re.compile(r"^[A-Za-z0-9._~!$&'()*+,;=:@%/-]*$")
_URL_PORT_RE = re.compile(r"^[0-9]{1,5}$")


def http_url_ok(text: str, max_len: int = 300) -> bool:
    """http(s)-URL ohne Zugangsdaten, Leer- und Steuerzeichen, mit gültigem Host.

    Für Ziele ausgehender Verbindungen (Benachrichtigungen) und Links. Zugangsdaten
    in der URL („user:pass@“) sind verboten: Sie würden unmaskiert in der Oberfläche
    stehen – dafür gibt es eigene, maskierte Felder.
    """
    if not isinstance(text, str) or not text or len(text) > max_len:
        return False
    if any(ord(c) <= 0x20 or 0x7f <= ord(c) <= 0x9f or c in "\u2028\u2029" for c in text):
        return False  # Leer- und Steuerzeichen, auch ein Zeilenumbruch am Ende
    match = re.match(r"^(https?)://([^/?#]+)([^?#]*)(\?[^#]*)?(#.*)?$", text)
    if not match:
        return False
    netloc, path = match.group(2), match.group(3)
    query, fragment = (match.group(4) or "")[1:], (match.group(5) or "")[1:]
    if "@" in netloc:
        return False
    if netloc.startswith("["):
        host, _, rest = netloc[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ("" if not rest else None)
        try:
            _ip(host, 6)
        except ValueError:
            return False
    else:
        host, _, port = netloc.partition(":")
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            if not _HOST_RE.match(host):
                return False
    if port is None or (port and not (_URL_PORT_RE.match(port) and 0 < int(port) < 65536)):
        return False
    return all(_URL_PATH_RE.match(part) for part in (path, query, fragment))


def _as_heartbeat_url(value: Any) -> str:
    """Leer (aus) oder Adresse eines eigenen Wächters (heartbeat.validate_url: Ziel erlaubt, Schlüssel in der
    Adresse über http:// nur ins eigene Netz)."""
    import heartbeat  # spät: heartbeat → notify → settings
    try:
        return heartbeat.validate_url(value)
    except ValueError as exc:
        raise ValidationError(str(exc)) from None


def _mqtt_check(name: str) -> Callable[[Any], Any]:
    """Prüfung aus mqtt.py (spät importiert: mqtt → settings)."""
    def convert(value: Any) -> Any:
        import mqtt
        try:
            return getattr(mqtt, name)(value)
        except ValueError as exc:
            raise ValidationError(str(exc)) from None
    return convert


def _as_link_url(value: Any) -> str:
    """Leer oder http(s)-URL (Adresse des Dashboards für Links in Benachrichtigungen)."""
    text = str(value if value is not None else "").strip()
    if not text:
        return ""
    if not http_url_ok(text):
        raise ValidationError("http:// oder https:// mit Hostname bzw. IP, ohne Leerzeichen und ohne "
                              "Benutzer/Passwort, z. B. http://zeitserver.lan:8080/")
    return text


MAX_HOSTNAMES = 50


def _as_host_list(value: Any) -> list[str]:
    """Liste von DNS-Namen (keine IP-Adressen), klein geschrieben, ohne Dubletten."""
    items = value if isinstance(value, list) else re.split(r"[,\s]+", str(value or ""))
    names: list[str] = []
    for item in items:
        text = str(item if item is not None else "").strip().rstrip(".").lower()
        if not text:
            continue
        try:
            ipaddress.ip_address(text)
        except ValueError:
            pass
        else:
            raise ValidationError(f"„{text}“ ist eine IP-Adresse – hier sind nur Namen sinnvoll, "
                                  "weil DNS-Umschreibung nur Namen umleiten kann")
        if not _HOST_RE.match(text) or "." not in text:
            raise ValidationError(f"„{text}“ ist kein gültiger Hostname (z. B. time.example.com)")
        if text not in names:
            names.append(text)
    if len(names) > MAX_HOSTNAMES:
        raise ValidationError(f"Höchstens {MAX_HOSTNAMES} Namen")
    return names


MAX_ALLOWED_HOSTS = 50

# Endungen, unter denen viele Fremde eigene Namen bekommen (öffentliche Suffixe, DynDNS,
# Hosting). „*.duckdns.org“ würde jeden fremden DuckDNS-Namen freigeben – und den kann
# ein Angreifer auf eine LAN-Adresse zeigen lassen. Kein vollständiges PSL, nur die Fälle,
# die man hier realistisch einträgt; zweiteilige Länder-Endungen fängt _SHARED_2LD_RE ab.
SHARED_SUFFIXES = frozenset({
    # DynDNS / No-IP / sonstige Dienste für wechselnde Adressen
    "duckdns.org", "ddns.net", "dynv6.net", "myfritz.net", "ddnss.de", "ddnss.org", "dyndns.org",
    "dyndns.com", "dynu.com", "dynu.net", "freedns.org", "afraid.org", "mooo.com", "dedyn.io",
    "desec.io", "spdns.de", "selfhost.de", "selfhost.eu", "goip.de", "feste-ip.net", "dnshome.de",
    "no-ip.org", "no-ip.com", "no-ip.biz", "no-ip.info", "no-ip.net", "hopto.org", "zapto.org",
    "sytes.net", "servebeer.com", "serveftp.com", "servehttp.com", "myddns.me", "myds.me",
    "synology.me", "dsmynas.com", "quickconnect.to", "tplinkdns.com", "asuscomm.com",
    "dns.navy", "freeddns.org", "mywire.org", "ts.net", "nip.io", "sslip.io", "xip.io",
    # Hosting/Tunnel mit Namen für jeden Kunden
    "github.io", "gitlab.io", "netlify.app", "vercel.app", "pages.dev", "workers.dev",
    "herokuapp.com", "ngrok.io", "ngrok.app", "ngrok-free.app", "trycloudflare.com",
    "azurewebsites.net", "cloudapp.net", "amazonaws.com", "appspot.com", "web.app",
    "firebaseapp.com", "onrender.com", "fly.dev", "glitch.me", "repl.co", "loca.lt",
    # zweiteilige öffentliche Endungen ohne Länderkürzel-Muster
    "eu.org", "uk.com", "us.com", "de.com", "gb.net", "in.net",
})
# co.uk, com.au, or.at, gv.at, ac.jp, ne.jp … – kurzer Gattungsteil vor Länderkürzel
_SHARED_2LD_RE = re.compile(r"^(?:co|com|net|org|gov|gv|edu|ac|or|ne|go|ltd|plc|sch|nom|biz|info|"
                            r"mil|int|priv|me|nhs|police|res|web|firm|gen|ind)\.[a-z]{2}$")


def shared_suffix(base: str) -> bool:
    """Ist „*.base“ eine Freigabe für fremde Namen (öffentliche/Mandanten-Endung)?"""
    base = str(base or "").strip().lower().rstrip(".")
    return "." not in base or base in SHARED_SUFFIXES or bool(_SHARED_2LD_RE.match(base))


def _as_allowed_hosts(value: Any) -> list[str]:
    """„Erlaubte Namen“ gegen DNS-Rebinding: Namen oder „*.domain“ – nie „*“ allein, keine IPs."""
    names: list[str] = []
    for item in _list_items(value):
        text = item.rstrip(".").lower()
        if text == "*":
            raise ValidationError("„*“ würde den Schutz vor DNS-Rebinding ganz abschalten – das geht nur "
                                  "bewusst per WEB_ALLOWED_HOSTS=* in der Compose-Datei. Besser: einzelne "
                                  "Namen oder „*.example.org“ für alle Unternamen")
        try:
            ipaddress.ip_address(text.strip("[]").split("%", 1)[0])
        except ValueError:
            pass
        else:
            raise ValidationError(f"„{text}“ ist eine IP-Adresse – IP-Adressen sind immer erlaubt, "
                                  "hier nur Namen eintragen")
        wildcard = text.startswith("*.")
        base = text[2:] if wildcard else text
        if "*" in base or not _HOST_RE.match(base) or base.endswith("."):
            raise ValidationError(f"„{text}“ ist kein gültiger Name – erlaubt sind Namen wie "
                                  "zeit.example.org oder „*.example.org“ für alle Unternamen (ohne Port)")
        if "." not in base:
            if wildcard:
                raise ValidationError(f"„{text}“ würde eine ganze Endung freigeben – mindestens "
                                      "„*.name.endung“, z. B. *.fritz.box")
            raise ValidationError(f"„{text}“: einteilige Namen sind ohnehin erlaubt – hier nur Namen "
                                  "mit Punkt, z. B. zeit.example.org")
        if base.rsplit(".", 1)[-1].isdigit():
            raise ValidationError(f"„{text}“ endet auf Ziffern – das liest der Browser als IP-Adresse, "
                                  "nicht als Namen. IP-Adressen sind ohnehin erlaubt")
        if wildcard and shared_suffix(base):
            raise ValidationError(f"„{text}“ würde die Namen aller anderen Nutzer von „{base}“ freigeben "
                                  "(DynDNS, Hosting oder öffentliche Endung) – dort kann sich jeder einen "
                                  "Namen holen und auf dein Netz zeigen lassen. Trag nur deinen eigenen "
                                  f"Namen ein, z. B. meinzeit.{base}")
        if text not in names:
            names.append(text)
    if len(names) > MAX_ALLOWED_HOSTS:
        raise ValidationError(f"Höchstens {MAX_ALLOWED_HOSTS} Namen")
    return names


def env_allowed_hosts(env: dict[str, str] | None = None) -> list[str]:
    """WEB_ALLOWED_HOSTS aus der Umgebung (gilt zusätzlich zu web_allowed_hosts, nur lesend gezeigt)."""
    env = os.environ if env is None else env
    return [h.strip().lower().rstrip(".") for h in str(env.get("WEB_ALLOWED_HOSTS", "")).split(",")
            if h.strip()]


MAX_DNS_SERVERS = 8
_DNS_PORT_RE = re.compile(r"^[0-9]{1,5}$")


def _list_items(value: Any) -> list[str]:
    items = value if isinstance(value, list) else re.split(r"[,\s]+", str(value or ""))
    return [str(item if item is not None else "").strip() for item in items if str(item or "").strip()]


def _dns_port(text: str) -> int:
    if not _DNS_PORT_RE.match(text) or not 0 < int(text) < 65536:
        raise ValidationError(f"„{text}“ ist kein gültiger Port")
    return int(text)


def _dns_target_ok(item: str, addr) -> None:
    """Ziele des DNS-Weiterleiters: nie link-local oder ein Metadaten-Dienst; Loopback nur, solange
    OUTBOUND_TARGETS nicht „public“ ist (siehe netguard)."""
    import netguard
    why = netguard.reason(addr, "dns")
    if why:
        raise ValidationError(f"„{item}“: als DNS-Server gesperrt ({why})")


def _as_dns_servers(value: Any) -> list[str]:
    """DNS-Server als IP-Adresse, optional mit Port: 9.9.9.9, 9.9.9.9:5353, [2620:fe::fe]:53."""
    out: list[str] = []
    for item in _list_items(value):
        text, port = item, 53
        if item.startswith("["):
            host, _, rest = item[1:].partition("]")
            if rest and not rest.startswith(":"):
                raise ValidationError(f"„{item}“: IPv6 mit Port als [Adresse]:Port schreiben")
            text, port = host, (_dns_port(rest[1:]) if rest else 53)
        elif item.count(":") == 1:
            text, _, raw_port = item.partition(":")
            port = _dns_port(raw_port)
        try:
            addr = _ip(text)
        except ValueError:
            raise ValidationError(f"„{item}“ ist keine IP-Adresse – hier nur Adressen, z. B. 9.9.9.9 "
                                  "(Namen bräuchten selbst wieder DNS)") from None
        if addr.version == 6 and addr.ipv4_mapped:
            addr = addr.ipv4_mapped  # ::ffff:127.0.0.1 ist 127.0.0.1
        if addr.is_unspecified or addr.is_multicast:
            raise ValidationError(f"„{item}“ ist keine Unicast-Adresse")
        if addr.is_loopback and port == 53:
            raise ValidationError(f"„{item}“ zeigt auf den Weiterleiter von ntp-gui selbst (Loopback, Port 53) "
                                  "– das wäre eine Schleife")
        _dns_target_ok(item, addr)
        norm = str(addr) if port == 53 else (f"[{addr}]:{port}" if addr.version == 6 else f"{addr}:{port}")
        if norm not in out:
            out.append(norm)
    if len(out) > MAX_DNS_SERVERS:
        raise ValidationError(f"Höchstens {MAX_DNS_SERVERS} Server")
    return out


def _as_dot_servers(value: Any) -> list[str]:
    """DNS-over-TLS-Server als Name[:Port], z. B. dns.quad9.net oder one.one.one.one:853."""
    out: list[str] = []
    for item in _list_items(value):
        host, port = item.lower().rstrip("."), None
        if host.startswith("["):
            inner, _, rest = host[1:].partition("]")
            host, port = inner, (_dns_port(rest[1:]) if rest.startswith(":") else None)
        elif host.count(":") == 1:
            host, _, raw_port = host.partition(":")
            port = _dns_port(raw_port)
        try:
            addr = _ip(host)
        except ValueError:
            if not _HOST_RE.match(host) or "." not in host:
                raise ValidationError(f"„{item}“ ist kein gültiger Servername, z. B. dns.quad9.net") from None
            norm = host
        else:
            _dns_target_ok(item, addr)
            norm = f"[{addr}]" if addr.version == 6 else str(addr)
        if port and port != 853:
            norm = f"{norm}:{port}"
        if norm not in out:
            out.append(norm)
    if len(out) > MAX_DNS_SERVERS:
        raise ValidationError(f"Höchstens {MAX_DNS_SERVERS} Server")
    return out


def _as_doh_urls(value: Any) -> list[str]:
    """DNS-over-HTTPS-Adressen (RFC 8484), nur https://, z. B. https://dns.quad9.net/dns-query."""
    out: list[str] = []
    for item in _list_items(value):
        text = item[:-len("{?dns}")] if item.endswith("{?dns}") else item
        if not text.lower().startswith("https://") or not http_url_ok(text):
            raise ValidationError(f"„{item}“: https:// mit Servername und Pfad erwartet, ohne Benutzer/Passwort, "
                                  "z. B. https://dns.quad9.net/dns-query")
        if "#" in text:
            raise ValidationError(f"„{item}“: kein #-Anteil erlaubt")
        host = re.match(r"https://(\[[^\]]*\]|[^/:?#]*)", text, re.I).group(1).strip("[]")
        try:
            literal = _ip(host)
        except ValueError:
            literal = None
        if literal is not None:
            _dns_target_ok(item, literal)
        if text not in out:
            out.append(text)
    if len(out) > MAX_DNS_SERVERS:
        raise ValidationError(f"Höchstens {MAX_DNS_SERVERS} Server")
    return out


def _as_dns_pins(value: Any) -> list[str]:
    """Feste Adressen für DoT/DoH-Server: name=IP, z. B. dns.quad9.net=9.9.9.9."""
    out: list[str] = []
    for item in _list_items(value):
        name, sep, ip = item.partition("=")
        name = name.strip().lower().rstrip(".")
        if not sep or not _HOST_RE.match(name) or "." not in name:
            raise ValidationError(f"„{item}“: Format Name=IP, z. B. dns.quad9.net=9.9.9.9")
        try:
            addr = _ip(ip.strip().strip("[]"))
        except ValueError:
            raise ValidationError(f"„{item}“: „{ip}“ ist keine IP-Adresse") from None
        if addr.is_unspecified or addr.is_multicast or addr.is_loopback:
            raise ValidationError(f"„{item}“: keine brauchbare Adresse")
        _dns_target_ok(item, addr)
        norm = f"{name}={addr}"
        if norm not in out:
            out.append(norm)
    if len(out) > 2 * MAX_DNS_SERVERS:
        raise ValidationError(f"Höchstens {2 * MAX_DNS_SERVERS} Einträge")
    return out


def _as_network_list(value: Any) -> list[str]:
    items = value if isinstance(value, list) else re.split(r"[,\s]+", str(value or ""))
    networks = []
    for item in items:
        item = str(item).strip()
        if not item:
            continue
        if item.lower() == "all":
            networks.append("all")
            continue
        try:
            networks.append(str(_net(item)))
        except ValueError:
            raise ValidationError(f"„{item}“ ist kein Netz, z. B. 192.168.0.0/16") from None
    return networks


MAX_TRUSTED_PROXIES = 16


def _as_proxy_list(value: Any) -> list[str]:
    """Vertrauenswürdige Reverse Proxys: Adressen oder kleine Netze – nie „alle“."""
    networks = []
    for item in _list_items(value):
        if item.lower() == "all":
            raise ValidationError("„all“ geht hier nicht – dann könnte jeder seine Adresse fälschen. "
                                  "Nur die Adresse des Proxys eintragen, z. B. 127.0.0.1/32")
        try:
            net = _net(item)
        except ValueError:
            raise ValidationError(f"„{item}“ ist keine Adresse und kein Netz, z. B. 127.0.0.1/32") from None
        if net.prefixlen == 0:
            raise ValidationError(f"„{item}“ umfasst alle Adressen – nur die Adresse des Proxys eintragen")
        if str(net) not in networks:
            networks.append(str(net))
    if len(networks) > MAX_TRUSTED_PROXIES:
        raise ValidationError(f"höchstens {MAX_TRUSTED_PROXIES} Einträge")
    return networks


def _check_options(text: str, allowed: dict[str, int], what: str,
                   integers: frozenset[str] = frozenset()) -> str:
    tokens = str(text or "").split()
    index = 0
    while index < len(tokens):
        word = tokens[index]
        if word not in allowed:
            raise ValidationError(f"Unbekannte {what}-Option „{word}“")
        for offset in range(1, allowed[word] + 1):
            if index + offset >= len(tokens):
                raise ValidationError(f"„{word}“ braucht einen Wert")
            argument = tokens[index + offset]
            if word in {"refid", "lock"}:
                if not _REFID_RE.match(argument):
                    raise ValidationError(f"Ungültiger Wert für {word}")
            elif word in integers:
                if not _INTEGER_RE.match(argument):
                    raise ValidationError(f"„{word}“ erwartet eine ganze Zahl, z. B. „{word} 6“")
            elif not _NUMBER_RE.match(argument):
                raise ValidationError(f"„{word}“ erwartet eine Zahl")
        index += allowed[word] + 1
    return " ".join(tokens)


def _as_source_options(value: Any) -> str:
    return _check_options(value, SOURCE_OPTIONS, "Quellen", SOURCE_INTEGER_OPTIONS)


def _as_refclock_options(value: Any) -> str:
    text = _check_options(value, REFCLOCK_OPTIONS, "Refclock", REFCLOCK_INTEGER_OPTIONS)
    tokens = text.split()
    for index, word in enumerate(tokens[:-1]):
        # chrony nimmt beim Refclock nur Stratum 0 bis 15 an, sonst bricht chronyd ab.
        if word == "stratum" and not 0 <= int(tokens[index + 1]) <= 15:
            raise ValidationError("„stratum“ geht nur von 0 bis 15")
    return text


def _as_pps_options(value: Any) -> str:
    """Wie refclock-Optionen, aber ohne die Werte, die ntp-gui selbst setzt."""
    text = _as_refclock_options(value)
    tokens = text.split()
    for word in ("refid", "lock", "poll"):
        if word in tokens:
            raise ValidationError(f"„{word}“ setzt ntp-gui selbst – bitte weglassen")
    return text


def _as_phc2sys_options(value: Any) -> str:
    tokens = str(value or "").split()
    index = 0
    while index < len(tokens):
        flag = tokens[index]
        if flag not in PHC2SYS_FLAGS:
            raise ValidationError(f"Unbekannter phc2sys-Schalter „{flag}“")
        for offset in range(1, PHC2SYS_FLAGS[flag] + 1):
            if index + offset >= len(tokens):
                raise ValidationError(f"„{flag}“ braucht einen Wert")
            argument = tokens[index + offset]
            if not re.match(r"^[A-Za-z0-9._/:-]{1,64}$", argument):
                raise ValidationError(f"Ungültiger Wert für {flag}")
        index += PHC2SYS_FLAGS[flag] + 1
    return " ".join(tokens)


def _as_makestep(value: Any) -> str:
    text = " ".join(str(value or "").split())
    if not re.match(r"^[0-9]+(\.[0-9]+)?\s-?[0-9]+$", text):
        raise ValidationError("Format: Schwelle in Sekunden und Anzahl, z. B. „1.0 3“")
    return text


def _as_timezone(value: Any) -> str:
    """Name einer Zeitzone unter /usr/share/zoneinfo (z. B. right/UTC) – relativ, ohne „..“."""
    text = str(value or "").strip()
    if text and (not re.fullmatch(r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*", text) or len(text) > 64
                 or any(part in {".", ".."} for part in text.split("/"))):
        raise ValidationError("Ungültige Zeitzone – Name wie Europe/Berlin oder right/UTC, kein Pfad")
    return text


LEAPSECLIST_DEFAULT = "/usr/share/zoneinfo/leap-seconds.list"
LEAPSECLIST_ROOTS = ("/usr/share/zoneinfo/", "/config/")


def _as_leapseclist(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if (not re.match(r"^/[A-Za-z0-9_./+-]{1,200}$", text) or ".." in text
            or not text.startswith(LEAPSECLIST_ROOTS)):
        raise ValidationError("Pfad muss unter /usr/share/zoneinfo/ oder /config/ liegen")
    return text


_TEMP_SENSOR_RE = re.compile(r"^(auto|off|thermal:[A-Za-z0-9_.+-]{1,40}(:[0-9]{1,2})?"
                             r"|hwmon:[A-Za-z0-9_.+-]{1,40}:temp[0-9]{1,2}(:[0-9]{1,2})?"
                             r"|w1:28-[0-9a-f]{12})$")


def _as_clock_profiles(value: Any) -> dict:
    """Benannte Profile der Vollbild-Uhr (clockprofiles.py): nur Schema-Parameter und Titel."""
    import clockprofiles
    try:
        return clockprofiles.clean_profiles(value)
    except clockprofiles.ProfileError as exc:
        raise ValidationError(str(exc)) from None


def _as_temp_sensor(value: Any) -> str:
    """„auto“, „off“ oder eine Kennung aus thermal.discover() – nie ein Pfad."""
    text = str(value if value is not None else "").strip() or "auto"
    if not _TEMP_SENSOR_RE.match(text):
        raise ValidationError("„auto“, „off“ oder eine Sensor-Kennung aus dem Hardware-Check "
                              "(z. B. thermal:cpu-thermal, hwmon:k10temp:temp1, w1:28-…)")
    return text


SOURCE_TYPES = ("server", "pool", "peer")


def _as_sources(value: Any) -> list[dict]:
    if not isinstance(value, list):
        raise ValidationError("Liste von Zeitquellen erwartet")
    sources, seen = [], set()
    for raw in value:
        if not isinstance(raw, dict):
            raise ValidationError("Ungültiger Eintrag in der Quellenliste")
        host = str(raw.get("host", "")).strip()
        if not host:
            continue
        kind = str(raw.get("type", "server")).strip()
        if kind not in SOURCE_TYPES:
            raise ValidationError(f"Typ muss server, pool oder peer sein (bei {host})")
        entry = {
            "type": kind,
            "host": _as_host(host),
            "nts": _as_bool(raw.get("nts", False)),
            "prefer": _as_bool(raw.get("prefer", False)),
            "noselect": _as_bool(raw.get("noselect", False)),
            "options": _as_source_options(raw.get("options", "")),
        }
        if entry["prefer"] and entry["noselect"]:
            raise ValidationError(f"{host}: „bevorzugen“ und „nur beobachten“ schließen sich aus")
        # „nts“ im Optionsfeld ist dasselbe wie das NTS-Häkchen (bei peer lehnt validate es ab).
        words = entry["options"].split()
        if "nts" in words and kind != "peer":
            entry["nts"] = True
            entry["options"] = " ".join(word for word in words if word != "nts")
        if entry["nts"] and kind == "peer":
            raise ValidationError(f"{host}: NTS gibt es nur für server und pool")
        key = (kind, entry["host"].lower())
        if key in seen:
            raise ValidationError(f"{host} steht doppelt in der Liste")
        seen.add(key)
        sources.append(entry)
    if len(sources) > 32:
        raise ValidationError("Höchstens 32 Zeitquellen")
    return sources


def _reject_peer_nts(sources: list[dict]) -> None:
    """Nur beim Speichern: Ein schon gespeicherter Eintrag soll nicht die ganze Quellenliste ungültig machen."""
    for entry in sources:
        if entry["type"] == "peer" and "nts" in entry["options"].split():
            raise ValidationError(f"{entry['host']}: NTS gibt es nur für server und pool")


def _env_sources(env: dict[str, str]) -> list[dict] | None:
    """Baut die Quellenliste aus den bisherigen Variablen NTP_POOLS/SERVERS/PEERS."""
    names = ("NTP_POOLS", "NTP_SERVERS", "NTP_PEERS", "NTP_NTS_SERVERS")
    if not any(name in env for name in names):
        return None
    sources = []
    for name, kind, nts in (("NTP_POOLS", "pool", False), ("NTP_SERVERS", "server", False),
                            ("NTP_NTS_SERVERS", "server", True), ("NTP_PEERS", "peer", False)):
        for host in re.split(r"[,\s]+", env.get(name, "") or ""):
            if host.strip():
                sources.append({"type": kind, "host": host.strip(), "nts": nts,
                                "prefer": False, "noselect": False, "options": ""})
    return sources


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

PRIVATE_NETWORKS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
                    "fc00::/7", "fe80::/10"]


def _field(key, section, label, kind, default, convert, *, env=None, help="", options=None,
           advanced=False, restart=RESTART_SERVICES, unit=None, placeholder=None, hint=None):
    return {
        "key": key, "section": section, "label": label, "type": kind, "default": default,
        "convert": convert, "env": env, "help": help, "options": options,
        "advanced": advanced, "restart": restart, "unit": unit, "placeholder": placeholder,
        "hint": hint,
    }


# --- Hilfetext: eine sichtbare Zeile, der Rest ins ⓘ (1.6, T2) -----------------------------------
# Im Dashboard steht unter jedem Feld höchstens eine Zeile (HINT_MAX Zeichen); der Rest des Hilfetexts
# wandert ins ⓘ daneben. Gekürzt wird nur an Satzgrenzen – „hint“ + „more“ ergibt wieder den ganzen
# Text. Ist schon der erste Satz zu lang, steht am Feld ein eigener Kurztext (hint=…) und das ⓘ zeigt
# den vollständigen Hilfetext.
HINT_MAX = 140
_ABBREVIATIONS = ("z. B.", "d. h.", "u. a.", "z. T.", "bzw.", "ggf.", "evtl.", "ca.", "usw.", "Nr.", "inkl.",
                  "max.", "min.", "vgl.", "etc.")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Za-zÄÖÜäöü„\"(0-9])")


def _sentences(text: str) -> list[str]:
    parts: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        head = text[start:match.start()]
        if head.endswith(_ABBREVIATIONS) or re.search(r"(?<!\w)\w\.$", head):
            continue  # „z. B. de.pool…“ – keine Satzgrenze
        parts.append(head)
        start = match.end()
    parts.append(text[start:])
    return [part for part in parts if part]


def help_parts(field: dict) -> tuple[str, str]:
    """(sichtbare Zeile, Rest fürs ⓘ) eines Feldes."""
    text = (field.get("help") or "").strip()
    if field.get("hint"):
        return field["hint"], text
    hint = ""
    rest = _sentences(text)
    while rest and len(f"{hint} {rest[0]}".strip()) <= HINT_MAX:
        hint = f"{hint} {rest.pop(0)}".strip()
    if not hint:  # erster Satz zu lang und kein eigener Kurztext (tests/test_einstellungen.py prüft das)
        return "", text
    return hint, " ".join(rest)


SCHEMA: list[dict] = [
    # --- NTP-Quellen -------------------------------------------------------
    _field("ntp_sources", "ntp", "Zeitquellen", "sources",
           [{"type": "pool", "host": "pool.ntp.org", "nts": False, "prefer": False,
             "noselect": False, "options": ""}],
           _as_sources, env=None,
           help="Server, von denen dieser Zeitserver selbst die Zeit holt. „pool“ steht für "
                "mehrere Server hinter einem Namen (z. B. de.pool.ntp.org), „server“ für genau "
                "einen. Mit NTS werden die Antworten kryptografisch geprüft. „Bevorzugen“ macht "
                "eine Quelle zur ersten Wahl, „nur beobachten“ zeigt sie an, ohne sie zu nutzen."),
    _field("ntp_source_options", "ntp", "Optionen für alle Quellen", "text", "iburst",
           _as_source_options, env="NTP_SERVER_OPTIONS", advanced=True,
           help="chrony-Optionen, die an jede Quelle angehängt werden. „iburst“ schickt beim "
                "Start vier schnelle Anfragen, damit die erste Synchronisation Sekunden statt "
                "Minuten dauert."),
    _field("ntp_pool_maxsources", "ntp", "Server je Pool", "int", 4,
           _as_number(int, 1, 16), env="NTP_POOL_MAXSOURCES", advanced=True,
           help="Wie viele Server chrony aus einem Pool-Namen gleichzeitig nutzt."),
    _field("ntp_minsources", "ntp", "Mindestens übereinstimmende Quellen", "int", 1,
           _as_number(int, 1, 8), env="NTP_MINSOURCES",
           help="Erst wenn so viele Quellen dieselbe Zeit nennen, stellt chrony die Uhr. "
                "2 oder 3 schützt davor, dass eine einzelne falsche Quelle die Zeit verbiegt – "
                "braucht dann aber auch so viele erreichbare Quellen."),
    _field("makestep", "ntp", "Uhr springen lassen", "text", "1.0 3", _as_makestep,
           env="MAKESTEP", advanced=True,
           help="Normalerweise wird die Uhr sanft nachgeregelt. Ist sie beim Start um mehr als "
                "die Schwelle (Sekunden) daneben, darf chrony in den ersten N Messungen "
                "springen. Wichtig für Geräte ohne Echtzeituhr wie den Raspberry Pi."),
    _field("leapseclist", "ntp", "Schaltsekunden-Liste", "text", LEAPSECLIST_DEFAULT,
           _as_leapseclist, env="LEAPSECLIST", advanced=True,
           help="Woher chrony bevorstehende Schaltsekunden kennt: die Liste der IERS aus dem "
                "Paket tzdata. Standard ist richtig; leer schaltet die Ankündigung ab."),
    _field("leapsectz", "ntp", "Schaltsekunden-Zeitzone (alt)", "text", "", _as_timezone,
           env="LEAPSECTZ", advanced=True,
           help="Nur für eigene Images mit „right/“-Zeitzonen. Leer lassen – dann "
                "gilt die Schaltsekunden-Liste. Ist die Zone im Image nicht vorhanden, wird "
                "die Liste genommen."),

    # --- LAN-Server --------------------------------------------------------
    _field("allow_networks", "lan", "Erlaubte Netze", "networks", PRIVATE_NETWORKS,
           _as_network_list, env="ALLOW_NETWORKS",
           help="Nur Geräte aus diesen Netzen bekommen eine Antwort. Standard: alle privaten "
                "Netze (10.x, 172.16–31.x, 192.168.x, IPv6 ULA und Link-Local). „all“ erlaubt "
                "jedem – nur mit einer Firewall davor oder für einen bewusst öffentlichen Zeitserver. "
                "Enthält die Liste öffentliche Adressen, gelten strengere Standards: Ratelimit „streng“ "
                "und kein Inselbetrieb (beides lässt sich ausdrücklich anders einstellen); Dashboard und "
                "Container-Log weisen darauf hin. Kommen die Anfragen über das Gateway des Docker-Netzes "
                "(Portfreigabe mit userland-proxy, oft bei IPv6), sieht chrony nur diese private Adresse – "
                "dann greift die Liste nicht nach der echten Adresse; die Übersicht meldet das."),
    _field("deny_networks", "lan", "Ausgenommene Netze", "networks", [], _as_network_list,
           env="DENY_NETWORKS", advanced=True,
           help="Netze innerhalb der erlaubten, die trotzdem keine Antwort bekommen, z. B. ein "
                "Gäste-WLAN."),
    _field("serve_unsynced", "lan", "Auch ohne Quelle Zeit ausliefern", "bool", True, _as_bool,
           env="SERVE_UNSYNCED",
           hint="Inselbetrieb: Ist keine Quelle erreichbar, liefert der Server trotzdem seine eigene Uhrzeit aus – mit hohem Stratum.",
           help="Inselbetrieb: Ist keine Quelle erreichbar, liefert der Server trotzdem die "
                "eigene Uhrzeit aus (mit hohem Stratum, damit Clients sie als zweite Wahl "
                "erkennen). Hält das LAN einheitlich, auch wenn das Internet ausfällt. Die Antworten "
                "gelten dabei als gültig (kein Hinweis „nicht synchron“): Clients mit nur diesem Server "
                "übernehmen die frei laufende Uhr. Standard: an – außer „Erlaubte Netze“ enthält "
                "öffentliche Adressen, dann aus, damit Clients aus dem Internet bei einem Ausfall auf "
                "andere Server ausweichen. Für einen öffentlichen Zeitserver aus lassen."),
    _field("local_stratum", "lan", "Stratum im Inselbetrieb", "int", 10,
           _as_number(int, 1, 15), env="LOCAL_STRATUM", advanced=True,
           help="Wie „weit weg“ von einer echten Referenz sich der Server im Inselbetrieb "
                "ausgibt. 10 ist üblich und sorgt dafür, dass echte Server Vorrang behalten. Ein Client, "
                "der nur diesen Server kennt, übernimmt die Inselzeit trotzdem."),
    _field("local_orphan", "lan", "Orphan-Modus (zwei Server im Verbund)", "bool", False, _as_bool,
           env="LOCAL_ORPHAN", advanced=True,
           help="Für zwei (oder mehr) ntp-gui-Server, die sich gegenseitig als Quelle eingetragen "
                "haben (Typ „peer“ oder „server“). Fällt das Internet aus, einigen sie sich so auf "
                "EINE gemeinsame Inselzeit, statt dass jeder seine eigene ausliefert: Es übernimmt "
                "der Server mit der kleinsten Referenz-ID, der andere folgt ihm. Hängt „orphan“ an "
                "die Zeile „local stratum …“ an und wirkt deshalb nur zusammen mit „Auch ohne "
                "Quelle Zeit ausliefern“. Beide Server brauchen dasselbe Stratum im Inselbetrieb."),
    _field("ntp_ratelimit", "lan", "Anfragen begrenzen", "select", "schonend", _as_ratelimit,
           env="NTP_RATELIMIT", advanced=True,
           options=[("schonend", "schonend – nur Überflutung bremsen"),
                    ("streng", "streng – öffentlicher Server"),
                    ("aus", "aus – alles beantworten")],
           hint="Begrenzt, wie oft eine einzelne Adresse fragen darf (NTP und NTS-Schlüsselaustausch).",
           help="Begrenzt, wie oft eine einzelne Adresse fragen darf (NTP und NTS-Schlüsselaustausch). "
                "„schonend“ bremst nur Überflutung (im Mittel mehr als 4 Anfragen je Sekunde, Stöße bis 32) "
                "und stört normale Clients nicht. Teilen sich Geräte eine Absenderadresse (NAT, Docker-Gateway), "
                "gilt die Grenze für alle zusammen: im Dauerbetrieb reicht sie für etwa 250 Geräte (Abfrage "
                "alle 64 s), starten aber mehr als etwa ein Dutzend gleichzeitig neu, bremst chrony kurz – "
                "dann „aus“ wählen. "
                "„streng“ erlaubt im Mittel eine Anfrage alle 2 s (Stöße bis 16) und einen "
                "Schlüsselaustausch alle 8 s (Stöße bis 8) – passend, wenn Fremde den Server erreichen. "
                "Gebremste Anfragen beantwortet chrony nur noch zum Teil (jede vierte), damit echte Clients "
                "nicht ganz abreißen. Standard: „schonend“, bei öffentlichen Adressen unter „Erlaubte Netze“ "
                "„streng“. NTP_RATELIMIT=true entspricht „streng“, false „aus“."),
    _field("ntp_port", "lan", "NTP-Port", "int", 123, _as_number(int, 1, 65535),
           env="NTP_PORT", advanced=True,
           help="Standard ist 123. Nur ändern, wenn Clients einen anderen Port erwarten."),
    _field("bind_address", "lan", "Nur auf dieser Adresse lauschen", "text", "", _as_bind_address,
           env="BIND_ADDRESS", advanced=True, placeholder="alle Adressen",
           help="Genau eine IP-Adresse dieses Hosts, z. B. 192.168.1.5. Leer lassen, um auf allen "
                "Adressen zu antworten."),
    _field("ntp_hw_timestamp", "lan", "Hardware-Zeitstempel für NTP", "bool", False, _as_bool,
           env="NTP_HW_TIMESTAMP", advanced=True,
           help="Lässt die Netzwerkkarte die Zeitstempel der NTP-Pakete setzen statt des "
                "Kernels. Bringt nur mit Host-Netzwerk und einer NIC mit Hardware-Zeitstempeln "
                "etwas (siehe PTP-Seite)."),
    _field("ntp_hw_timestamp_interface", "lan", "Interface für Hardware-Zeitstempel", "text", "*",
           lambda v: "*" if str(v).strip() in {"", "*"} else _as_interface(v),
           env="NTP_HW_TIMESTAMP_INTERFACE", advanced=True,
           help="„*“ für alle Interfaces, die es können."),
    _field("clientmon_enable", "lan", "Uhren der Clients beobachten", "bool", True, _as_bool,
           env="CLIENTMON", restart=RESTART_NONE,
           help="Schätzt aus den NTP-Anfragen, wie weit die Uhr jedes Geräts im LAN "
                "danebenliegt – rein passiv, es wird nichts an die Geräte gesendet. So siehst "
                "du, welche Geräte deinen Server wirklich nutzen und ob ihre Uhr stimmt. Die "
                "Werte bleiben auf dieser Instanz. Wirkt ohne Neustart."),
    _field("clients_alarm_ms", "lan", "Alarm, wenn eine Client-Uhr abweicht", "int", 0,
           _as_number(int, 0, 86_400_000), env="CLIENTS_ALARM_MS", restart=RESTART_NONE,
           advanced=True, unit="ms", placeholder="0 = aus",
           help="Ab dieser Abweichung (in Millisekunden) schreibt ntp-gui ein Ereignis „Uhr von … "
                "weicht um … ab“ – das kann eine Benachrichtigung auslösen. Zählt erst, wenn zwei "
                "Messungen hintereinander darüber liegen; „wieder im Rahmen“ meldet es erst unter "
                "der Hälfte der Schwelle, damit ein Gerät an der Grenze nicht ständig hin und her "
                "meldet. 0 = aus. Sinnvoll sind etwa 1000 ms (Uhr geht eine Sekunde falsch)."),
    _field("clients_rdns", "lan", "Namen der Clients per DNS nachschlagen", "bool", False, _as_bool,
           env="CLIENTS_RDNS", restart=RESTART_NONE, advanced=True,
           help="Zeigt auf der Detailseite eines Geräts seinen Namen aus dem DNS (Reverse-DNS, "
                "z. B. „nas.fritz.box“). Standard: aus – die Frage verrät die Adresse deines Geräts "
                "an den DNS-Server. Eingeschaltet fragt ntp-gui nur nach privaten LAN-Adressen, nur "
                "beim Öffnen der Detailseite und nur, wenn jeder DNS-Server, über den die Frage gehen "
                "kann, selbst eine private Adresse hat (System-DNS aus /etc/resolv.conf bzw. eigene "
                "Server samt Rückfall). Bei DoT/DoH oder einem öffentlichen Server (Docker trägt z. B. "
                "8.8.8.8 ein) wird nicht gefragt. Ein lokaler Zwischen-Resolver (127.0.0.53, "
                "127.0.0.11) zählt als privat – wohin er weiterfragt, kann ntp-gui nicht sehen. "
                "Der Name bleibt auf dieser Instanz."),
    _field("clients_new_device_alarm", "lan", "Melden, wenn ein neues Gerät nach der Zeit fragt", "bool", False,
           _as_bool, env="CLIENTS_NEW_DEVICE_ALARM", restart=RESTART_NONE, advanced=True,
           hint="Schreibt ein Ereignis, sobald ein Gerät zum ersten Mal nach der Zeit fragt, das ntp-gui noch nie gesehen hat.",
           help="Schreibt ein Ereignis „Neues Gerät fragt nach der Zeit“, sobald ein Gerät zum ersten Mal "
                "fragt, das ntp-gui noch nie gesehen hat – nützlich, um unbekannte Geräte im Netz zu "
                "bemerken. Erkannt wird an der MAC-Adresse (im selben Netz) bzw. an der IPv4-Adresse; "
                "IPv6-Adressen ohne MAC zählen nicht, weil Datenschutz-Adressen täglich wechseln. Die "
                "ersten 24 Stunden lernt ntp-gui nur (sonst wäre zu Beginn jedes Gerät „neu“), danach "
                "höchstens 5 Meldungen je Stunde. Standard: aus."),
    _field("enforce_hostnames", "lan", "Weitere Namen für „Zeitserver erzwingen“", "hostlist",
           [], _as_host_list, env="ENFORCE_HOSTNAMES", restart=RESTART_NONE, advanced=True,
           placeholder="z. B. time.example.com",
           hint="Zusätzliche Zeitserver-Namen, die die Anleitungen zum Erzwingen per DNS-Umschreibung auf diesen Server umleiten.",
           help="Zusätzliche Zeitserver-Namen, die die Anleitungen zum Erzwingen (DNS-"
                "Umschreibung in AdGuard, Pi-hole, dnsmasq) auf diesen Server umleiten sollen – "
                "etwa der fest eingetragene Server einer Kamera oder eines Fernsehers. Die "
                "üblichen Namen (pool.ntp.org, time.windows.com, time.apple.com …) sind schon "
                "enthalten. Mehrere Namen mit Komma oder Zeilenumbruch trennen."),

    # --- NTS ---------------------------------------------------------------
    _field("nts_nocerttimecheck", "nts", "Zertifikatszeit beim Start nicht prüfen", "bool", True,
           _as_bool, env="NTS_NOCERTTIMECHECK",
           help="NTS prüft TLS-Zertifikate – dafür muss die Uhr ungefähr stimmen. Ein "
                "Raspberry Pi ohne Echtzeituhr startet aber mit falscher Zeit. Diese Option "
                "erlaubt beim allerersten Abgleich eine Ausnahme. Danach wird normal geprüft."),
    _field("nts_server_enable", "nts", "NTS-Server für das LAN anbieten", "bool", False, _as_bool,
           env="NTS_SERVER", advanced=True,
           help="Bietet NTS auch den eigenen Clients an. Braucht ein TLS-Zertifikat, dem die "
                "Clients vertrauen, und Clients, die NTS sprechen (chrony, NTPsec – Windows "
                "und macOS können es nicht). Port 4460/tcp muss erreichbar sein."),
    _field("nts_server_cert", "nts", "Zertifikat (PEM)", "text", "/config/nts.crt", _as_cert_path,
           env="NTS_SERVER_CERT", advanced=True,
           help="Pfad zum Zertifikat im Container – unter /config, /certs oder /etc/letsencrypt. "
                "Am besten die volle Kette (fullchain), damit Clients auch das Zwischenzertifikat "
                "bekommen. Zertifikate eines Reverse Proxys lassen sich direkt nutzen: den "
                "Zertifikatsordner von Nginx Proxy Manager (z. B. …/letsencrypt/live/npm-1/"
                "fullchain.pem) oder Zoraxy (conf/certs/<domain>.pem) schreibgeschützt nach "
                "/certs mounten. Ändert sich die Datei (Erneuerung), startet chronyd automatisch "
                "neu, weil chrony Zertifikate nur beim Start liest."),
    _field("nts_server_key", "nts", "Privater Schlüssel (PEM)", "text", "/config/nts.key", _as_cert_path,
           env="NTS_SERVER_KEY", advanced=True,
           help="Pfad zum zugehörigen privaten Schlüssel, z. B. …/live/npm-1/privkey.pem (NPM) "
                "oder conf/certs/<domain>.key (Zoraxy). ntp-gui kopiert Zertifikat und Schlüssel "
                "beim Start in ein Verzeichnis, das nur chronyd lesen darf – die Originale dürfen "
                "also root gehören."),
    _field("nts_server_name", "nts", "Öffentlicher Name des Servers", "text", "", _as_public_name,
           env="NTS_SERVER_NAME", advanced=True, placeholder="kein eigener Name",
           help="Der Name, unter dem Clients diesen Server erreichen, z. B. time.example.com – "
                "er muss im Zertifikat stehen. Gesetzt teilt chrony ihn den Clients nach dem "
                "Schlüsselaustausch mit (ntsntpserver), und sie schicken ihre NTP-Pakete an "
                "diesen Namen. Wichtig hinter einem Reverse Proxy: Ohne Namen gehen die "
                "NTP-Pakete an die Adresse, mit der der Schlüsselaustausch lief – also an den "
                "Proxy, der UDP 123 meist gar nicht weiterreicht."),
    _field("nts_server_port", "nts", "NTS-KE-Port (TCP)", "int", 4460, _as_number(int, 1, 65535),
           env="NTS_SERVER_PORT", advanced=True,
           help="Auf diesem TCP-Port nimmt chrony den TLS-Schlüsselaustausch (NTS-KE) an. "
                "Standard ist 4460 – Clients erwarten ihn dort. Nur ändern, wenn ein Reverse "
                "Proxy außen 4460 annimmt und intern an einen anderen Port weiterreicht."),

    # --- DNS für ntp-gui ----------------------------------------------------
    _field("dns_mode", "dns", "DNS für ntp-gui", "select", "system",
           _as_choice("system", "servers", "dot", "doh"), env="DNS_MODE",
           options=[("system", "System-DNS des Containers (Standard)"),
                    ("servers", "Eigene DNS-Server (klassisches DNS)"),
                    ("dot", "DNS-over-TLS (DoT)"), ("doh", "DNS-over-HTTPS (DoH)")],
           help="Woher ntp-gui selbst Namen wie pool.ntp.org auflöst. „System-DNS“ ändert nichts. "
                "Die anderen Modi starten einen kleinen Weiterleiter auf 127.0.0.1 im Container und "
                "stellen /etc/resolv.conf darauf um – chronyd, NTS und die Prüfung „Zeitserver erzwingen“ "
                "fragen dann deine Server statt des DNS im LAN. Wichtig, wenn AdGuard Home oder Pi-hole "
                "Zeitserver-Namen auf ntp-gui umschreibt: Sonst fragt chronyd sich selbst. DoT und DoH "
                "laufen verschlüsselt über 853/tcp bzw. 443/tcp und sind damit auch von einer "
                "DNS-Umleitung per Firewall (Port 53) nicht betroffen. Steht in der Compose-Datei "
                "„dns: 127.0.0.1“, gibt es keinen System-DNS mehr: Dann bei DoT/DoH die Server unter "
                "„Feste Adressen“ eintragen oder „Eigene DNS-Server“ mit IP-Adressen nehmen."),
    _field("dns_servers", "dns", "DNS-Server (IP-Adressen)", "hostlist", [], _as_dns_servers,
           env="DNS_SERVERS", placeholder="z. B. 9.9.9.9 oder 1.1.1.1",
           help="Für den Modus „Eigene DNS-Server“: IP-Adressen, optional mit Port (9.9.9.9:53, "
                "[2620:fe::fe]:53). Nur Adressen, keine Namen – die bräuchten selbst wieder DNS. "
                "Der Reihe nach gefragt; antwortet einer nicht, kommt der nächste dran. Achtung: "
                "Leitet die Firewall Port 53 auf AdGuard/Pi-hole um, braucht ntp-gui dort eine Ausnahme "
                "– oder du nimmst DoT/DoH."),
    _field("dns_dot", "dns", "DNS-over-TLS-Server", "hostlist", [], _as_dot_servers,
           env="DNS_DOT", placeholder="z. B. dns.quad9.net",
           help="Für den Modus DoT: Servername, optional mit Port (Standard 853), z. B. dns.quad9.net, "
                "one.one.one.one oder dns.digitale-gesellschaft.ch. Das Zertifikat wird gegen die "
                "Zertifizierungsstellen des Systems und den Namen geprüft. Die Adresse des Servers "
                "ermittelt ntp-gui über den System-DNS – oder du trägst sie unter „Feste Adressen“ "
                "ein. Pflicht bei „dns: 127.0.0.1“ in der Compose-Datei: Dann fragte der System-DNS "
                "wieder ntp-gui selbst, und der Name bliebe unauflösbar."),
    _field("dns_doh", "dns", "DNS-over-HTTPS-Adressen", "hostlist", [], _as_doh_urls,
           env="DNS_DOH", placeholder="z. B. https://dns.quad9.net/dns-query",
           hint="Für den Modus DoH: vollständige https-Adresse nach RFC 8484, z. B. https://dns.quad9.net/dns-query.",
           help="Für den Modus DoH: vollständige https-Adresse nach RFC 8484, z. B. "
                "https://dns.quad9.net/dns-query oder https://cloudflare-dns.com/dns-query. ntp-gui "
                "schickt die Anfrage per POST, folgt keiner Weiterleitung und nutzt keinen Proxy. Steht "
                "im Pfad eine Konto-Kennung (z. B. NextDNS), zeigen Status, Ereignisse, Diagnose und "
                "API-Schlüssel mit Leserecht nur den Servernamen. Bei „dns: 127.0.0.1“ in der "
                "Compose-Datei den Servernamen unter „Feste Adressen“ eintragen – sonst ist er "
                "nicht auflösbar."),
    _field("dns_pin", "dns", "Feste Adressen für DoT/DoH", "hostlist", [], _as_dns_pins,
           env="DNS_PIN", advanced=True, placeholder="z. B. dns.quad9.net=9.9.9.9",
           hint="Optional, je Zeile Name=IP, z. B. dns.quad9.net=9.9.9.9 – dann braucht der Verbindungsaufbau keinen System-DNS.",
           help="Optional, je Zeile Name=IP, z. B. dns.quad9.net=9.9.9.9. Dann fragt ntp-gui für den "
                "Verbindungsaufbau keinen System-DNS – sinnvoll, wenn der DNS im LAN unzuverlässig ist "
                "oder selbst umgeleitet wird. Das Zertifikat wird weiter gegen den Namen geprüft."),
    _field("dns_fallback", "dns", "Rückfall auf den System-DNS", "bool", True, _as_bool,
           env="DNS_FALLBACK", advanced=True,
           hint="Antwortet keiner deiner Server, fragt ntp-gui den ursprünglichen DNS des Containers und meldet das als Ereignis.",
           help="Antwortet keiner deiner Server, fragt ntp-gui den ursprünglichen DNS des Containers "
                "und meldet das als Ereignis – lieber eine Antwort mit Schleifenrisiko als gar keine "
                "Zeitquelle. Aus: Dann bleibt die Anfrage unbeantwortet, und nichts geht unverschlüsselt "
                "hinaus – sinnvoll, wenn DoT/DoH aus Datenschutzgründen gewählt ist."),

    # --- GPS ---------------------------------------------------------------
    _field("gps_enable", "gps", "GPS verwenden", "bool", False, _as_bool, env="GPS_ENABLE",
           help="Startet gpsd und trägt den Empfänger als Referenzuhr in chrony ein."),
    _field("gps_device", "gps", "Gerät", "device", "/dev/ttyACM0", _as_device(optional=False),
           env="GPS_DEVICE",
           help="Der serielle Port des Empfängers. USB-Empfänger wie der VK-162 erscheinen als "
                "/dev/ttyACM0, am Raspberry-Pi-UART meist /dev/ttyAMA0. Das Gerät muss per "
                "„devices:“ in den Container gereicht werden."),
    _field("gps_offset", "gps", "Offset (Korrektur)", "float", 0.0, _as_number(float, -2.0, 2.0),
           env="GPS_OFFSET", unit="s",
           help="Gleicht die feste Verspätung aus, mit der ein Empfänger die Zeit meldet. Bei "
                "USB-Empfängern typisch 0,02–0,15 s. Den richtigen Wert misst und setzt die "
                "automatische Kalibrierung selbst (GPS-Seite → „GPS kalibrieren“ zeigt den Stand)."),
    _field("gps_delay", "gps", "Angenommene Unsicherheit (Delay)", "float", 0.2,
           _as_number(float, 0.0001, 1.0), env="GPS_DELAY", unit="s",
           help="Wie stark chrony dem GPS misstraut. 0,2 s ist vorsichtig für unkalibrierte "
                "Empfänger. Je kleiner, desto eher wird das GPS gegenüber Internet-Servern "
                "gewählt. Nach der Kalibrierung schlägt der Assistent einen passenden Wert vor. "
                "Ohne PPS und mit „Fehlerschranke: gemessen“ setzt ntp-gui den Wert selbst aus der "
                "gemessenen Streuung – dann gilt dieser hier nur mit PPS oder im Modus „von Hand“."),
    _field("gps_bound_mode", "gps", "Fehlerschranke ohne PPS", "select", "measured",
           _as_choice("measured", "manual"), env="GPS_BOUND_MODE",
           options=[("measured", "gemessen (empfohlen)"),
                    ("manual", "von Hand")],
           help="Ein GPS ohne PPS (z. B. VK-162) liefert die Zeit nur auf einige bis einige zehn "
                "Millisekunden genau. „Gemessen“ gibt chrony eine ehrliche Fehlerschranke aus der "
                "Streuung der letzten Stunden: chrony nimmt dann die guten Netzquellen und das GPS "
                "von selbst, wenn das Internet schlecht wird oder ausfällt (Rückfallebene). Bis "
                "genug gemessen ist, gilt vorsichtig ± 100 ms. Jede Anpassung steht im "
                "Ereignisprotokoll und startet chronyd kurz neu. Mit PPS wirkt diese Einstellung "
                "nicht – dort zählt der Impuls. „Von Hand“ nimmt Delay und Auflösung wie eingestellt."),
    _field("gps_select", "gps", "Rolle bei der Quellenauswahl", "select", "auto",
           _as_choice("auto", "prefer", "noselect"), env="GPS_SELECT",
           options=[("auto", "automatisch (ohne PPS: Rückfallebene)"),
                    ("prefer", "bevorzugen – GPS ist erste Wahl"),
                    ("noselect", "nur beobachten – nie zur Synchronisation")],
           hint="„Automatisch“ nimmt die genaueste Quelle, „Bevorzugen“ macht das GPS zur Hauptquelle, „Nur beobachten“ misst nur.",
           help="„Automatisch“: chrony nimmt die genaueste Quelle – ohne PPS ist das GPS damit die "
                "Rückfallebene, wenn das Internet schlecht wird oder ausfällt. „Bevorzugen“ macht "
                "das GPS zur Hauptquelle, solange es plausibel ist (sinnvoll bei Mobilfunk oder "
                "ohne Internet). „Nur beobachten“ misst nur und nutzt das GPS nie – auch nicht bei "
                "einem Internetausfall; praktisch zum Kalibrieren."),
    _field("gps_pps_device", "gps", "PPS-Gerät", "device", "", _as_device(optional=True),
           env="GPS_PPS_DEVICE", placeholder="kein PPS",
           help="Ein echter Sekundenimpuls (z. B. /dev/pps0 über GPIO am Raspberry Pi). "
                "Macht die Zeit tausendfach genauer. Der VK-162 hat keinen PPS-Ausgang."),
    _field("gps_pps_poll", "gps", "PPS-Abfrageintervall (2^n s)", "int", 3,
           _as_number(int, -4, 6), env="GPS_PPS_POLL", advanced=True,
           help="Wie oft chrony die gesammelten PPS-Pulse auswertet: 3 bedeutet alle 8 Sekunden "
                "(aus 8 Pulsen). Kleiner reagiert schneller, größer glättet stärker."),
    _field("gps_pps_options", "gps", "Weitere PPS-Optionen", "text", "", _as_pps_options,
           env="GPS_PPS_OPTIONS", advanced=True,
           help="Zusätzliche chrony-Optionen für die PPS-Zeile, z. B. „prefer“, „trust“ oder "
                "„offset 0.0000025“ (Laufzeit des Antennenkabels/Pegelwandlers). Gilt für ein "
                "/dev/pps-Gerät und für PPS über gpsd. Erlaubt sind nur bekannte refclock-Optionen."),
    _field("gps_pps_shm", "gps", "PPS über gpsd", "bool", False, _as_bool, env="GPS_PPS_SHM",
           advanced=True,
           help="Nutzt den PPS, den gpsd selbst erkennt (z. B. über die DCD-Leitung eines "
                "seriellen Adapters), statt eines /dev/pps-Geräts."),
    _field("gps_speed", "gps", "Baudrate", "text", "", lambda v: _check_digits(v),
           env="GPS_SPEED", advanced=True, placeholder="automatisch",
           help="Nur für serielle Empfänger mit fester Geschwindigkeit nötig. USB-Empfänger "
                "erkennt gpsd selbst."),
    _field("gps_poll", "gps", "Abfrageintervall (2^n s)", "int", 3, _as_number(int, -4, 6),
           env="GPS_POLL", advanced=True,
           help="Wie oft chrony die GPS-Zeit übernimmt: 3 bedeutet alle 8 Sekunden."),
    _field("gps_filter", "gps", "Medianfilter", "int", 3, _as_number(int, 0, 64),
           env="GPS_FILTER", advanced=True,
           help="Aus so vielen Rohwerten nimmt chrony den Median – glättet USB-Ausreißer."),
    _field("gps_precision", "gps", "Auflösung", "float", 0.1, _as_number(float, 1e-9, 1.0),
           env="GPS_PRECISION", unit="s", advanced=True,
           help="Wie fein die NMEA-Zeitangabe ist. 0,1 s ist vorsichtig; kalibriert passt 0,001."),
    _field("gps_refid", "gps", "Name in der Quellenliste", "text", "GPS",
           lambda v: _check_refid(v), env="GPS_REFID", advanced=True,
           help="Bis zu vier Zeichen, z. B. GPS oder NMEA."),
    _field("gps_refclock_options", "gps", "Weitere Refclock-Optionen", "text", "",
           _as_refclock_options, env="GPS_REFCLOCK_OPTIONS", advanced=True,
           help="Zusätzliche chrony-Optionen für die GPS-Zeile, z. B. „trust“."),
    _field("gps_show_position", "gps", "Position anzeigen", "bool", False, _as_bool,
           env="GPS_SHOW_POSITION", restart=RESTART_NONE,
           help="Zeigt Koordinaten im Dashboard und in der API. Standardmäßig aus, weil die "
                "Position den Standort verrät."),
    _field("gps_autocal", "gps", "Automatische Kalibrierung", "select", "auto",
           _as_choice("off", "suggest", "auto"), env="GPS_AUTOCAL", restart=RESTART_NONE,
           options=[("auto", "automatisch (Standard)"),
                    ("suggest", "vorschlagen – du entscheidest per Klick"),
                    ("off", "aus – nichts vorschlagen, nichts ändern")],
           help="USB-GPS-Empfänger liefern die Zeit (NMEA) mit einer festen Verspätung von "
                "typisch 20–150 ms. ntp-gui misst sie laufend gegen deine Netzwerkquellen. "
                "„Automatisch“ (Standard) stellt den Offset ohne dein Zutun nach: messen → "
                "einen deutlichen Versatz einmal korrigieren → danach nur kleinen Drifts folgen "
                "(nach je 24 h Messung), nie während einer GNSS-Störung, mit Eintrag im "
                "Ereignisprotokoll – jede Änderung lässt sich dort zurücknehmen. „Vorschlagen“ zeigt "
                "dir nur den passenden Offset, du übernimmst ihn selbst. Wirkt ohne Neustart; erst "
                "das Übernehmen eines neuen Offsets startet chronyd neu."),
    _field("gps_autocal_max_step_ms", "gps", "Größter Kalibrierschritt", "float", 5.0,
           _as_number(float, 0.1, 50.0), env="GPS_AUTOCAL_MAX_STEP_MS", unit="ms",
           restart=RESTART_NONE, advanced=True,
           help="So weit darf die automatische Kalibrierung den Offset auf einmal "
                "verschieben. Kleine Schritte sind sicherer: Liegt eine Messung daneben "
                "(z. B. weil eine Netzwerkquelle selbst falsch geht), richtet sie wenig "
                "Schaden an und wird beim nächsten Durchgang korrigiert."),
    _field("gps_autocal_min_hours", "gps", "Mindest-Messdauer vor dem Kalibrieren", "float", 6.0,
           _as_number(float, 0.5, 168.0), env="GPS_AUTOCAL_MIN_HOURS", unit="h",
           restart=RESTART_NONE, advanced=True,
           help="Wie lange GPS und Netzwerkquellen gemeinsam gemessen haben müssen, bevor "
                "ein Offset vorgeschlagen oder übernommen wird. Mehrere Stunden glätten "
                "Tagesschwankungen der Netzlaufzeit – darum ist das Ergebnis dann belastbar."),
    _field("gnss_guard", "gps", "Störungserkennung (Jamming/Spoofing)", "select", "report",
           _as_choice("off", "report", "lock"), env="GNSS_GUARD", restart=RESTART_NONE,
           options=[("off", "aus – nicht prüfen"),
                    ("report", "nur melden (empfohlen)"),
                    ("lock", "automatisch sperren")],
           hint="Prüft laufend, ob das GPS gestört oder gefälscht wird – nur melden oder das GPS bei starkem Befund sperren.",
           help="ntp-gui prüft laufend, ob das GPS gestört oder gefälscht wird: gleichzeitiger "
                "Signaleinbruch aller Satelliten, unnatürlich gleichmäßige Signale, GPS-Zeit weit "
                "weg von den NTS-Quellen, Positionssprung. „Nur melden“ schreibt ein Ereignis und benachrichtigt. "
                "„Automatisch sperren“ wählt das GPS bei einem starken Befund (Zeit oder Position, "
                "nie bei reinem Signaleinbruch) per chronyc selectopts ab und gibt es nach 30 min "
                "ohne Befund wieder frei – höchstens dreimal in Folge, danach nur von Hand. Erst "
                "Praxisdaten sammeln, dann ggf. einschalten."),
    _field("gnss_notify", "gps", "Störung benachrichtigen ab", "select", "stoerung",
           _as_choice("stoerung", "warnung", "hinweis"), env="GNSS_NOTIFY", restart=RESTART_NONE,
           advanced=True,
           options=[("stoerung", "Störung – nur starke Befunde (empfohlen)"),
                    ("warnung", "Warnung – auch zwei schwache Befunde"),
                    ("hinweis", "Hinweis – jeder Befund")],
           help="Ab welcher Stufe eine GNSS-Meldung über deine Benachrichtigungskanäle hinausgeht. "
                "Schnee, ein Flugzeug oder ein Lkw vor dem Fenster lassen das Signal kurz "
                "einbrechen – das ist ein „Hinweis“. Würde jeder davon gemeldet, lernt man, "
                "Alarme zu ignorieren. Im Ereignisprotokoll steht immer alles. Was du hier "
                "freigibst, geht auch an Kanäle, deren Mindeststufe höher liegt (z. B. „Warnung“) – "
                "die Auswahl der Ereignisarten im Kanal gilt weiter."),

    # --- PTP ---------------------------------------------------------------
    _field("ptp_enable", "ptp", "PTP verwenden", "bool", False, _as_bool, env="PTP_ENABLE",
           help="Startet ptp4l. Setzt Host-Netzwerk voraus (network_mode: host) und für echte "
                "Präzision eine Netzwerkkarte mit Hardware-Zeitstempeln – die PTP-Seite prüft das."),
    _field("ptp_interface", "ptp", "Netzwerk-Interface", "interface", "", _as_interface,
           env="PTP_INTERFACE",
           help="Das Interface, über das PTP läuft, z. B. eth0 oder enp1s0."),
    _field("ptp_mode", "ptp", "Rolle", "select", "auto", _as_choice("auto", "master", "slave"),
           env="PTP_MODE",
           options=[("auto", "automatisch (bester Takt im Netz)"),
                    ("master", "Grandmaster – gibt den Takt vor"),
                    ("slave", "Slave – übernimmt fremden Takt")],
           hint="Mit GPS ist „Grandmaster“ richtig; „Slave“ passt, wenn es im Netz schon einen besseren Grandmaster gibt.",
           help="Mit GPS ist „Grandmaster“ richtig: chrony stellt die Systemuhr nach GPS, "
                "phc2sys überträgt sie auf die PTP-Uhr der Netzwerkkarte und ptp4l verteilt sie. "
                "„Slave“ passt, wenn es im Netz schon einen besseren Grandmaster gibt – dann "
                "stellt phc2sys umgekehrt die Systemuhr nach PTP. „Automatisch“ verhält sich "
                "beim Uhrenstellen wie „Slave“; wer GPS-Zeit per PTP verteilen will, wählt "
                "deshalb ausdrücklich „Grandmaster“."),
    _field("ptp_profile", "ptp", "Profil", "select", "default",
           _as_choice("default", "aes67", "st2059", "gptp"), env="PTP_PROFILE",
           options=[("default", "Standard (IEEE 1588 Default-Profil)"),
                    ("aes67", "AES67 / Ravenna (Audio über IP)"),
                    ("st2059", "SMPTE ST 2059-2 (Broadcast)"),
                    ("gptp", "gPTP / IEEE 802.1AS (AVB/TSN)")],
           help="Ein Profil legt passende Grundwerte fest, damit dieser Server mit bestimmten "
                "Geräten zusammenspielt. Felder, die du selbst änderst, haben Vorrang. AES67 (Media-Profil): "
                "UDPv4, End-to-End, 8 Sync/s, Announce alle 2 s und DSCP 46 (EF) für die "
                "Pakete. SMPTE ST 2059-2 (Broadcast, ST 2110): Domain 127, UDPv4, End-to-End, 8 Sync/s, "
                "4 Announce/s, Timeout 3 – eine Voreinstellung nach den Profilwerten, keine SMPTE-Zertifizierung; "
                "Domain 0 und Announce-Intervall 1 gelten dort als „nicht geändert“ und werden zu 127 bzw. −2 – "
                "wer sie braucht, nimmt das Profil Standard mit eigenen Werten. "
                "gPTP (AVB/TSN, Automotive): Ethernet direkt (L2), Peer-to-Peer, transportSpecific 1, "
                "Priority 248 und die übrigen Werte aus linuxptp configs/gPTP.cfg – alle "
                "Switches im Weg müssen 802.1AS beherrschen."),
    _field("ptp_domain", "ptp", "Domain", "int", 0, _as_number(int, 0, 255), env="PTP_DOMAIN",
           help="Getrennte PTP-Netze im selben LAN. Alle Teilnehmer brauchen dieselbe Domain; "
                "0 ist der Standard. Mit dem Profil SMPTE ST 2059-2 gilt 127, solange hier 0 steht – "
                "wer Domain 0 braucht, nimmt das Profil Standard mit eigenen Werten."),
    _field("ptp_transport", "ptp", "Transport", "select", "UDPv4",
           _as_choice("UDPv4", "UDPv6", "L2"), env="PTP_TRANSPORT",
           options=[("UDPv4", "UDP über IPv4 (Standard)"), ("UDPv6", "UDP über IPv6"),
                    ("L2", "Ethernet direkt (Layer 2)")],
           help="Alle Teilnehmer müssen denselben Transport nutzen. UDPv4 funktioniert fast "
                "überall."),
    _field("ptp_time_stamping", "ptp", "Zeitstempel", "select", "hardware",
           _as_choice("hardware", "software"), env="PTP_TIME_STAMPING",
           options=[("hardware", "Hardware (Nanosekunden)"),
                    ("software", "Software (Mikrosekunden)")],
           help="Hardware-Zeitstempel sind auf Nanosekunden genau, brauchen aber eine passende "
                "Netzwerkkarte. Mit Software-Zeitstempeln läuft PTP auf jeder Karte, ist dann aber nicht "
                "genauer als gutes NTP."),
    _field("ptp_delay_mechanism", "ptp", "Laufzeitmessung", "select", "E2E",
           _as_choice("E2E", "P2P", "Auto"), env="PTP_DELAY_MECHANISM", advanced=True,
           options=[("E2E", "End-to-End (Standard)"), ("P2P", "Peer-to-Peer"),
                    ("Auto", "automatisch")],
           help="E2E passt für normale Netze. P2P nur, wenn alle Switches es unterstützen."),
    _field("ptp_priority1", "ptp", "Priority 1", "int", 128, _as_number(int, 0, 255),
           env="PTP_PRIORITY1", advanced=True,
           help="Kleinere Zahl = eher Grandmaster. Zum Erzwingen z. B. 100 setzen."),
    _field("ptp_priority2", "ptp", "Priority 2", "int", 128, _as_number(int, 0, 255),
           env="PTP_PRIORITY2", advanced=True,
           help="Gleichstandsentscheidung nach Priority 1."),
    _field("ptp_clock_class", "ptp", "Clock Class", "int", 248, _as_number(int, 0, 255),
           env="PTP_CLOCK_CLASS", advanced=True,
           hint="Wie gut der eigene Takt ist (IEEE 1588): 6 = an GPS gekoppelt, 7 = Holdover, 248 = Standard/unbekannt.",
           help="Wie gut der eigene Takt ist (IEEE 1588): 6 = an eine primäre Referenz wie GPS "
                "gekoppelt, 7 = gerade Holdover (Referenz verloren, läuft noch genau weiter), 248 = "
                "Standard/unbekannt. Dieser Wert gilt beim Start von ptp4l. Als Grandmaster führt "
                "ntp-gui die Angabe danach selbst nach dem Zustand von chrony nach: 6 erst, wenn "
                "chrony stabil an GPS mit PPS hängt, 7 für eine Weile nach dem Verlust, sonst 248."),
    _field("ptp_log_sync_interval", "ptp", "Sync-Intervall (2^n s)", "int", -3,
           _as_number(int, -7, 4), env="PTP_LOG_SYNC_INTERVAL", advanced=True,
           help="-3 bedeutet 8 Sync-Nachrichten pro Sekunde."),
    _field("ptp_log_announce_interval", "ptp", "Announce-Intervall (2^n s)", "int", 1,
           _as_number(int, -3, 4), env="PTP_LOG_ANNOUNCE_INTERVAL", advanced=True,
           help="Wie oft der Grandmaster sich ankündigt: 1 bedeutet alle 2 Sekunden. Alle "
                "Teilnehmer sollten denselben Wert nutzen, sonst halten Slaves den Master "
                "fälschlich für weg. Mit dem Profil SMPTE ST 2059-2 gilt −2, solange hier der "
                "Standard 1 steht – wer 1 braucht, nimmt das Profil Standard mit eigenen Werten."),
    _field("ptp_announce_receipt_timeout", "ptp", "Announce-Timeout (Anzahl)", "int", 3,
           _as_number(int, 2, 10), env="PTP_ANNOUNCE_RECEIPT_TIMEOUT", advanced=True,
           help="Nach so vielen verpassten Announce-Nachrichten gilt der Master als ausgefallen "
                "und die Auswahl beginnt neu."),
    _field("ptp_log_min_delay_req_interval", "ptp", "Delay-Request-Intervall (2^n s)", "int", -3,
           _as_number(int, -7, 6), env="PTP_LOG_MIN_DELAY_REQ_INTERVAL", advanced=True,
           help="Wie oft Slaves die Laufzeit zum Master messen dürfen (-3 = 8 pro Sekunde). "
                "Als Master gibt dieser Server den Wert an die Slaves weiter."),
    _field("ptp_summary_interval", "ptp", "Log-Zusammenfassung (2^n s)", "int", 4,
           _as_number(int, 0, 10), env="PTP_SUMMARY_INTERVAL", advanced=True,
           help="Wie oft ptp4l eine Zusammenfassung ins Log schreibt (4 = alle 16 s)."),
    _field("ptp_alarm_ns", "ptp", "Alarm, wenn der PTP-Offset abweicht", "int", 0,
           _as_number(int, 0, 1_000_000_000), env="PTP_ALARM_NS", restart=RESTART_NONE,
           advanced=True, unit="ns", placeholder="0 = aus",
           hint="Ab dieser Abweichung vom Master (in Nanosekunden, mindestens 60 s lang) schreibt ntp-gui ein Ereignis. 0 = aus.",
           help="Ab dieser Abweichung vom Master (in Nanosekunden) schreibt ntp-gui ein Ereignis „PTP-Offset "
                "über der Schwelle“ – das kann eine Benachrichtigung auslösen. Es zählt erst, wenn der Offset "
                "mindestens 60 s am Stück darüber liegt; „wieder im Rahmen“ folgt, wenn er zweimal hintereinander "
                "darunter liegt. Gilt nur, solange dieser Server einem Master folgt (als Grandmaster gibt es keinen "
                "Offset). In der Anlaufzeit nach einem Neustart von ptp4l bleibt es still. 0 = aus. Sinnvoll sind "
                "mit Hardware-Zeitstempeln etwa 1000 ns, mit Software-Zeitstempeln 100000 ns. Wirkt ohne Neustart."),
    _field("phc2sys_enable", "ptp", "Systemuhr und PTP-Uhr koppeln (phc2sys)", "bool", False,
           _as_bool, env="PHC2SYS_ENABLE",
           hint="Verbindet die Systemuhr mit der PTP-Uhr (PHC) der Netzwerkkarte – nötig bei Hardware-Zeitstempeln.",
           help="Verbindet die Systemuhr mit der PTP-Uhr (PHC) der Netzwerkkarte – nötig bei "
                "Hardware-Zeitstempeln, in beide Richtungen: Als Grandmaster überträgt phc2sys "
                "die von chrony per GPS/NTP gestellte Systemuhr auf die Karte (sonst verteilt "
                "ptp4l eine frei laufende Kartenuhr); chrony stellt weiter die Systemuhr. Als "
                "Slave überträgt phc2sys die PTP-Zeit auf die Systemuhr; dann stellt phc2sys die "
                "Uhr, und chrony liefert sie nur noch aus (läuft mit -x). Bei Software-"
                "Zeitstempeln gibt es keine Kartenuhr – dann wird phc2sys nicht gestartet."),
    _field("phc2sys_options", "ptp", "phc2sys-Optionen", "text", "", _as_phc2sys_options,
           env="PHC2SYS_OPTIONS", advanced=True, placeholder="automatisch nach Rolle",
           hint="Leer lassen = automatisch passend zur Rolle. Eigene Optionen ersetzen das.",
           help="Leer lassen = automatisch passend zur Rolle: Grandmaster „-a -rr -m“ (Systemuhr "
                "ist Quelle, die Karte folgt ihr; den UTC-Abstand von 37 s holt phc2sys aus "
                "ptp4l), Slave und Automatisch „-a -r -m“ (Karte ist Quelle, die Systemuhr folgt). "
                "Eigene Optionen ersetzen das. chrony läuft dann mit -x, sobald phc2sys die "
                "Systemuhr stellen kann („-r“ ohne „-rr“, „-c CLOCK_REALTIME“ oder -s ohne -c)."),
    _field("phc_refclock", "ptp", "PTP-Hardwareuhr als chrony-Quelle", "device", "",
           _as_device(optional=True), env="PHC_REFCLOCK", placeholder="aus",
           hint="PTP-zu-NTP-Brücke: chrony nutzt die PTP-Uhr der Netzwerkkarte (z. B. /dev/ptp0) als Referenz.",
           help="PTP-zu-NTP-Brücke: chrony nutzt die PTP-Uhr der Netzwerkkarte (z. B. "
                "/dev/ptp0) als Referenz und verteilt diese Zeit per NTP an Geräte ohne PTP."),

    # --- Dashboard ---------------------------------------------------------
    _field("web_title", "web", "Titel", "text", "NTP / PTP Time Server", _as_text,
           env="WEB_TITLE", restart=RESTART_NONE, help="Überschrift im Dashboard."),
    _field("federation_title", "web", "Titel im Verbund zeigen", "bool", False, _as_bool,
           env="FEDERATION_TITLE", restart=RESTART_NONE, advanced=True,
           hint="Nennt den Titel dieses Dashboards im Kurzzustand für deine eigenen anderen Instanzen.",
           help="Nennt den Titel dieses Dashboards im Kurzzustand für deine eigenen anderen Instanzen "
                "(GET /api/v1/summary, Schlüssel mit Recht „nur Kurzzustand“). Standard: aus – ein Titel beschreibt "
                "oft einen Raum oder Ort. Enthält der Titel Adressen, Koordinaten, Hostnamen, URLs oder eine Straße "
                "mit Hausnummer, geht er trotzdem nicht mit. Ist „MQTT an eigenen Broker“ an, steht der Titel "
                "auch in <Präfix>/state (retained, bleibt also auf deinem Broker liegen). Wirkt ohne Neustart."),
    _field("web_refresh_seconds", "web", "Aktualisierung", "float", 5.0,
           _as_number(float, 1.0, 300.0), env="WEB_REFRESH_SECONDS", unit="s",
           restart=RESTART_NONE, help="Wie oft das Dashboard neue Werte holt."),
    _field("notify_dashboard_url", "web", "Adresse des Dashboards (für Links)", "text", "",
           _as_link_url, env="NOTIFY_DASHBOARD_URL", restart=RESTART_NONE, advanced=True,
           placeholder="z. B. http://zeitserver.lan:8080/",
           hint="Wenn gesetzt, hängt jede Benachrichtigung einen Link auf die passende Seite dieses Dashboards an.",
           help="Wenn gesetzt, hängt jede Benachrichtigung einen Link auf die passende Seite dieses "
                "Dashboards an – ein Tipp auf dem Handy führt direkt zur GPS- oder Quellen-Seite. "
                "Leer = kein Link. Der Link wird nicht gefiltert, weil du ihn selbst einträgst; trag "
                "deshalb nur eine Adresse ein, die die Empfänger sehen dürfen."),
    _field("notify_lan_addresses", "web", "LAN-Adressen in Nachrichten", "bool", False, _as_bool,
           env="NOTIFY_LAN_ADDRESSES", restart=RESTART_NONE, advanced=True,
           help="Benachrichtigungen über ein Gerät nennen seinen eigenen Namen (Clients → Gerät → Name), "
                "ohne Namen „Gerät ohne Namen“. Eingeschaltet steht zusätzlich die private LAN-Adresse "
                "dabei, z. B. „NAS (192.168.1.20)“. Standard: aus – die Nachricht läuft über fremde "
                "Dienste (ntfy, Gotify, Apprise …), und die Adresse verrät dort den Aufbau deines Netzes. "
                "MAC-Adressen und öffentliche IP-Adressen gehen nie hinaus."),
    _field("history_interval", "web", "Messintervall für Diagramme", "float", 10.0,
           _as_number(float, 2.0, 600.0), env="HISTORY_INTERVAL", unit="s",
           restart=RESTART_NONE, advanced=True,
           help="Alle wie viele Sekunden ein Messpunkt für die Verlaufsdiagramme entsteht."),
    _field("temp_sensor", "web", "Temperatursensor", "text", "auto", _as_temp_sensor,
           env="TEMP_SENSOR", restart=RESTART_NONE, advanced=True, placeholder="auto",
           help="Welcher Sensor zu jedem Messpunkt die Temperatur liefert (Seite „Uhrqualität“). "
                "„auto“ nimmt den Chip neben dem Quarz (Raspberry Pi: cpu-thermal, PC: x86_pkg_temp, "
                "k10temp, coretemp), sonst einen DS18B20 am 1-Wire-Bus. „off“ schaltet die Aufzeichnung "
                "ab. Die möglichen Kennungen listet der Hardware-Check. Wirkt ohne Neustart."),
    _field("clock_public", "web", "Vollbild-Uhr ohne Anmeldung", "bool", False, _as_bool,
           env="CLOCK_PUBLIC", restart=RESTART_NONE, advanced=True,
           help="Macht /clock und /api/v1/time auch ohne Passwort erreichbar – praktisch für einen "
                "Wandmonitor oder ein altes Tablet. Sichtbar werden nur Uhrzeit, Ampel, Genauigkeit "
                "und die Art der Quelle (GPS, NTP …), keine Einstellungen, Namen oder Adressen. "
                "Eingeschaltet antwortet die Uhr über jeden Namen (keine Prüfung gegen DNS-Rebinding "
                "nötig, weil nichts Schützenswertes darin steht). Den Namen der Quelle zeigt sie ohne "
                "Anmeldung nur, wenn kein Passwort gesetzt ist und der Aufruf über einen erlaubten Namen "
                "kommt. Alle anderen Seiten bleiben geprüft. Aus = die Uhr ist wie das Dashboard "
                "geschützt. Wirkt ohne Neustart."),
    _field("clock_profiles", "web", "Uhr-Profile", "clockprofiles", {}, _as_clock_profiles,
           restart=RESTART_NONE, advanced=True,
           help="Benannte Einstellungen der Vollbild-Uhr für viele Bildschirme (/clock?p=name), bearbeitet unter "
                "Uhr & Hardware → Anzeigen. Gespeichert werden nur Anzeigewerte der Uhr und ein Titel, höchstens "
                "20 Profile. Ändert sich ein Profil, laden die Bildschirme es beim nächsten Abgleich neu. Mit "
                "„Vollbild-Uhr ohne Anmeldung“ sind die Profile im LAN für alle lesbar. Wirkt ohne Neustart."),
    _field("trusted_proxies", "web", "Vertrauenswürdige Proxys", "networks", [], _as_proxy_list,
           env="TRUSTED_PROXIES", restart=RESTART_NONE, advanced=True, placeholder="leer = niemandem trauen",
           hint="Adressen deiner Reverse Proxys, z. B. 127.0.0.1/32 für einen Proxy auf demselben Host. Leer = niemandem trauen.",
           help="Adressen deiner Reverse Proxys (Caddy, Nginx Proxy Manager, Zoraxy, Traefik), z. B. "
                "127.0.0.1/32 für einen Proxy auf demselben Host (Anleitung: docs/integrationen/https.md). Nur von diesen Adressen glaubt ntp-gui die "
                "Köpfe X-Forwarded-For und X-Forwarded-Proto: Dann nennt das Zugriffsprotokoll die echte "
                "Adresse des Browsers statt des Proxys, und der HTTPS-Hinweis erkennt, ob der Browser "
                "verschlüsselt verbunden ist. Leer (Standard) = niemandem trauen – sonst könnte jeder "
                "Browser eine falsche Adresse vorgeben. Über Anmeldung und Zugriff entscheiden die Köpfe "
                "nie. Einträge breiter als /24 (IPv4) bzw. /64 (IPv6) werden gespeichert, aber gewarnt: "
                "Ein Proxy ist ein Gerät, kein Netz. Sieht ntp-gui Proxy-Köpfe von einer nicht "
                "eingetragenen Adresse, bietet der Hinweis in der Übersicht an, genau diese Adresse per "
                "Klick einzutragen. Wirkt ohne Neustart."),
    _field("web_allowed_hosts", "web", "Erlaubte Namen", "hostlist", [], _as_allowed_hosts,
           restart=RESTART_NONE, placeholder="z. B. zeit.example.org oder *.fritz.box",
           hint="Namen, über die du das Dashboard ohne Passwort öffnen darfst – zusätzlich zu IP-Adressen und lokalen Namen.",
           help="Namen, über die du das Dashboard ohne Passwort öffnen darfst – zusätzlich zu IP-Adressen, "
                "einteiligen und lokalen Namen (*.lan, *.local, *.home.arpa …), die immer gehen. Warum die "
                "Liste? Schutz vor DNS-Rebinding: Eine fremde Webseite, die du besuchst, kann ihren eigenen "
                "Namen kurz auf die Adresse deines Zeitservers zeigen lassen. Dein Browser hält das für "
                "dieselbe Seite, und sie könnte Log, Status und Position aus deinem Netz lesen. Darum "
                "beantwortet ntp-gui ohne Passwort nur Namen, die es kennt. Ein Name pro Zeile, "
                "„*.example.org“ erlaubt alle Unternamen – aber nur unter deiner eigenen Domain: bei "
                "DynDNS (duckdns.org, myfritz.net …) oder Endungen wie co.uk nur deinen eigenen Namen "
                "eintragen, z. B. meinzeit.duckdns.org. „*“ allein (Schutz ganz aus) geht nur per "
                "WEB_ALLOWED_HOSTS in der Compose-Datei; Namen von dort gelten zusätzlich und stehen unten. "
                "Mit Passwort gilt ohnehin jeder Name. Wirkt ohne Neustart."),
    _field("update_check", "web", "Update-Hinweis (fragt GitHub)", "bool", False, _as_bool,
           env="UPDATE_CHECK", restart=RESTART_NONE,
           hint="Fragt einmal am Tag bei GitHub nach der neuesten ntp-gui-Version. Kein Download, kein automatisches Update.",
           help="Fragt einmal am Tag zu einer zufälligen Uhrzeit bei GitHub nach der neuesten "
                "ntp-gui-Version und zeigt „Neue Version x.y.z verfügbar“ samt Link zu den "
                "Release-Notizen. Gesendet wird nur eine feste Anfrage mit dem User-Agent „ntp-gui“ – "
                "ohne Version, ohne Kennung, ohne Daten dieser Instanz. Ehrlich gesagt: GitHub sieht "
                "dabei einmal am Tag deine öffentliche IP-Adresse (grob ortbar) und dass hier "
                "vermutlich ntp-gui läuft. Darum ist der Hinweis aus, bis du ihn einschaltest. Kein "
                "Download, kein automatisches Update. Wirkt ohne Neustart."),
    _field("heartbeat_url", "web", "Zeitwächter-Ping (Adresse)", "text", "", _as_heartbeat_url,
           restart=RESTART_NONE, placeholder="leer = aus, z. B. http://kuma.lan:3001/api/push/…",
           hint="Schickt regelmäßig ein Lebenszeichen an deinen eigenen Wächter (Uptime Kuma Push, Healthchecks). Leer = aus.",
           help="Schickt regelmäßig ein Lebenszeichen an deinen eigenen Wächter (Uptime Kuma mit Monitor-Typ "
                "„Push“, Healthchecks oder kompatibel). Bleibt es aus – Rechner aus, Container weg, Strom weg –, "
                "schlägt der Wächter Alarm; das können die Benachrichtigungen von ntp-gui selbst nicht. Bei "
                "kritischem Zustand meldet der Ping „ausgefallen“ (Healthchecks: …/fail, Uptime Kuma: "
                "status=down). Gesendet wird nur eine GET-Anfrage ohne Inhalt mit dem User-Agent „ntp-gui“. "
                "Ein Wächter im Internet sieht dabei deine öffentliche IP-Adresse (grob ortbar) und wie oft "
                "der Ping kommt – am besten läuft er im eigenen Netz. Die Adresse enthält den Schlüssel des "
                "Wächters: Sicherungen lassen sie weg, Lese-Schlüssel sehen sie nur gekürzt. Leer = aus, "
                "dann verlässt nichts den Server. Wirkt ohne Neustart."),
    _field("heartbeat_interval", "web", "Zeitwächter-Ping: Intervall", "int", 60, _as_number(int, 30, 3600),
           unit="s", restart=RESTART_NONE, advanced=True,
           help="Alle wie viele Sekunden der Ping hinausgeht (30 bis 3600). Stell im Wächter eine Frist ein, "
                "die etwas länger ist – z. B. Intervall 60 s, Uptime Kuma „Heartbeat Interval“ 90 s bzw. "
                "Healthchecks „Period“ 1 Minute mit „Grace“ 2 Minuten."),
    _field("heartbeat_mode", "web", "Zeitwächter-Ping: Art", "select", "auto",
           _as_choice("auto", "healthchecks", "kuma", "silent"), restart=RESTART_NONE, advanced=True,
           options=[("auto", "Automatisch erkennen (Standard)"),
                    ("healthchecks", "Healthchecks: …/fail"),
                    ("kuma", "Uptime Kuma Push: status=down"),
                    ("silent", "Nur Lebenszeichen (bei kritisch nichts)")],
           help="Wie der Ping einen kritischen Zustand meldet. „Automatisch“ erkennt Uptime-Kuma-Push-Adressen "
                "(…/api/push/<token>) und setzt dann status=up bzw. status=down; jede andere Adresse bekommt bei "
                "kritischem Zustand „/fail“ angehängt (Healthchecks). „Nur Lebenszeichen“ passt für jeden "
                "Wächter, der nur das Ausbleiben bemerkt: Bei kritischem Zustand geht dann nichts hinaus. "
                "„Kritisch“ zählt erst, wenn der Zustand mindestens 2 Minuten anhält – ein kurzes Neuladen "
                "der Zeitdienste löst keinen Alarm aus."),
    _field("mqtt_enable", "web", "MQTT an eigenen Broker", "bool", False, _as_bool, restart=RESTART_NONE,
           advanced=True,
           hint="Schickt den Kurzzustand an deinen eigenen MQTT-Broker (z. B. Mosquitto für Home Assistant). Standard aus.",
           help="Schickt den Kurzzustand dieser Instanz an deinen eigenen MQTT-Broker (Mosquitto, der Broker von "
                "Home Assistant …): retained unter <Präfix>/state, dazu <Präfix>/availability (online/offline, "
                "Last Will). Nur senden – ntp-gui abonniert nichts und nimmt keine Befehle an. Hinaus gehen genau "
                "die Felder des Kurzzustands (Urteil, Zustand, Stratum, Abweichung, Fehlerschranke, Art der "
                "Referenz, GPS-Fix, Holdover, Version; den Titel nur, wenn „Titel im Verbund zeigen“ an ist) – keine "
                "Position, keine Adressen, keine Namen von Quellen oder Geräten. Aus (Standard): kein Thread, keine "
                "Verbindung. Wirkt ohne Neustart."),
    _field("mqtt_url", "web", "MQTT: Broker", "text", "", _mqtt_check("validate_url"), restart=RESTART_NONE,
           advanced=True, placeholder="z. B. mqtts://broker.lan:8883 oder mqtt://192.168.1.10",
           hint="mqtts:// (TLS, Zertifikat wird immer geprüft) oder mqtt:// – unverschlüsselt nur im eigenen Netz.",
           help="Adresse deines Brokers: mqtts://host[:port] (TLS, Standard-Port 8883; das Zertifikat wird immer "
                "geprüft, auch der Name) oder mqtt://host[:port] (unverschlüsselt, Port 1883 – nur zu Adressen im "
                "eigenen Netz, geprüft nach der Namensauflösung). Link-local- und Metadaten-Adressen sind nie "
                "erlaubt, der Rechner selbst (Loopback) nur mit OUTBOUND_TARGETS=loopback. Benutzer und Passwort "
                "gehören in die eigenen Felder, nicht in die Adresse."),
    _field("mqtt_user", "web", "MQTT: Benutzer", "text", "", _mqtt_check("validate_user"), restart=RESTART_NONE,
           advanced=True, placeholder="leer = ohne Anmeldung",
           help="Benutzer am Broker (optional). Am besten ein eigener Benutzer, der nur unter dem Präfix schreiben "
                "darf – siehe das ACL-Beispiel in der Hilfe."),
    _field("mqtt_password", "web", "MQTT: Passwort", "secret", "", _mqtt_check("validate_password"),
           restart=RESTART_NONE, advanced=True,
           help="Passwort des Benutzers (nur zusammen mit einem Benutzer). Es steht nie im Klartext im Dashboard, "
                "in der API, in Sicherungen oder im Diagnosepaket – dort nur „gesetzt“. Leer lassen behält das "
                "gespeicherte Passwort. Es gilt nur für den Broker, mit dem es gespeichert wurde: Änderst du den "
                "Broker (Schema, Host oder Port) oder setzt die Adresse zurück, wird es entfernt und muss neu "
                "eingegeben werden."),
    _field("mqtt_prefix", "web", "MQTT: Themenpräfix", "text", "ntp-gui", _mqtt_check("validate_prefix"),
           restart=RESTART_NONE, advanced=True, placeholder="ntp-gui",
           help="Präfix der Themen: <Präfix>/state, <Präfix>/event, <Präfix>/availability. Erlaubt sind A–Z, a–z, "
                "0–9, _ und -, bis zu vier Teile mit / getrennt (z. B. haus/zeitserver). Platzhalter + und # "
                "sind nicht erlaubt."),
    _field("mqtt_interval", "web", "MQTT: Intervall", "int", 60, _as_number(int, 10, 3600), unit="s",
           restart=RESTART_NONE, advanced=True,
           help="Alle wie viele Sekunden der Zustand neu gesendet wird (10 bis 3600, Standard 60)."),
    _field("mqtt_events", "web", "MQTT: Ereignisse senden", "bool", False, _as_bool, restart=RESTART_NONE,
           advanced=True,
           help="Schickt neue Ereignisse (wie im Ereignisprotokoll) nicht retained an <Präfix>/event: Art, Stufe, "
                "Text und Zeit. Der Text läuft durch denselben Datenschutzfilter wie Benachrichtigungen – "
                "Adressen, Hostnamen und Gerätenamen werden ersetzt. Standard aus."),
    _field("mqtt_discovery", "web", "MQTT: Home-Assistant-Discovery", "bool", False, _as_bool,
           restart=RESTART_NONE, advanced=True,
           hint="Legt in Home Assistant automatisch Sensoren an – nur feste Namen, keine Adressen. Standard aus.",
           help="Legt in Home Assistant automatisch Sensoren an (Themen unter homeassistant/…/config, retained): "
                "Gesamturteil, Zustand, Abweichung, Fehlerschranke, Stratum, Referenz, Hinweise, GPS-Fix und "
                "Holdover. Die Einträge enthalten nur feste Namen, das Präfix und die Version – keine Adressen. "
                "Ausschalten löscht sie beim Broker, solange die Verbindung steht. Standard aus."),
    _field("mqtt_ca_file", "web", "MQTT: eigene CA-Datei", "text", "", _mqtt_check("validate_ca_name"),
           restart=RESTART_NONE, advanced=True, placeholder="leer = System-Zertifikate, z. B. mqtt-ca.pem",
           help="Für einen Broker mit eigener Zertifizierungsstelle: Name einer PEM-Datei direkt im "
                "Datenverzeichnis (nur der Dateiname, höchstens 256 KiB). Dann gilt nur diese CA. Die Prüfung "
                "des Zertifikats lässt sich nicht abschalten."),
    _field("ready_max_error_ms", "web", "Bereitschaft (/readyz): Fehlergrenze", "float", 100.0,
           _as_number(float, 0.001, 10000.0), env="READY_MAX_ERROR_MS", unit="ms", restart=RESTART_NONE,
           advanced=True,
           hint="/readyz meldet 200 nur, wenn chrony synchronisiert ist, eine Quelle ausgewählt hat und die "
                "Fehlerschranke darunter liegt.",
           help="Grenze für die strenge Bereitschaftsprüfung /readyz (für keepalived, Load-Balancer und "
                "Uptime-Monitore): 200 nur, wenn chrony synchronisiert ist, gerade eine Quelle ausgewählt hat "
                "(im Holdover nie) und die Fehlerschranke (|Offset| + Root-Dispersion + halber Root-Delay, wie chrony sie rechnet) "
                "unter diesem Wert liegt, sonst 503. Der Standard 100 ms passt zu Internet-NTP; mit GPS und PPS "
                "taugen z. B. 1 ms. /healthz bleibt unverändert (nur „chronyd antwortet“). Wirkt ohne Neustart."),
    _field("metrics_group_names", "web", "Gruppennamen in /metrics", "bool", False, _as_bool,
           env="METRICS_GROUP_NAMES", restart=RESTART_NONE, advanced=True,
           hint="Zeigt in den Prometheus-Metriken je Client-Gruppe deren Namen. Aus (Standard): nur die Kennung (g1, g2 …).",
           help="Zeigt in den Prometheus-Metriken je Client-Gruppe deren Namen (Label group). Standard aus: "
                "Prometheus sieht nur die Kennung der Gruppe (Label group_id, z. B. g3). Gruppennamen beschreiben "
                "oft Räume oder Orte – einschalten nur, wenn dein Monitoring sie sehen soll. Client-Adressen und "
                "Gerätenamen stehen nie in /metrics, nur Summen. Wirkt ohne Neustart."),
    _field("backup_nightly", "web", "Nächtliche Sicherung", "bool", False, _as_bool,
           env=None, restart=RESTART_NONE,
           help="Legt jede Nacht gegen 3 Uhr (Ortszeit des Servers) eine Sicherung im Datenverzeichnis ab "
                "(Ordner „sicherungen“, die letzten 7 Nächte). Inhalt wie beim Herunterladen unter "
                "„Sichern“: ohne Position, ohne Passwort, Tokens und API-Schlüssel. Sie liegt auf "
                "derselben Karte wie die Daten – gegen einen Kartendefekt hilft nur eine heruntergeladene "
                "Kopie. Nichts wird hochgeladen. Wirkt ohne Neustart."),
]


def _check_digits(value: Any) -> str:
    text = str(value or "").strip()
    if text and not re.match(r"^[0-9]{3,7}$", text):
        raise ValidationError("Baudrate als Zahl, z. B. 9600")
    return text


def _check_refid(value: Any) -> str:
    text = str(value or "").strip()
    if not _REFID_RE.match(text):
        raise ValidationError("1–4 Buchstaben oder Ziffern")
    if text.upper() == "PPS":
        raise ValidationError("„PPS“ ist für den Sekundenimpuls reserviert – z. B. GPS oder NMEA nehmen")
    return text


FIELDS = {field["key"]: field for field in SCHEMA}


# PTP-Profile. Werte nur dort, wo das Feld im Dashboard noch auf seinem
# Standard steht – was der Nutzer ausdrücklich ändert, gewinnt.
#
# gptp: IEEE 802.1AS, Werte aus linuxptp configs/gPTP.cfg (Upstream-Repository
#   richardcochran/linuxptp, "802.1AS example configuration containing those
#   attributes which differ from the defaults").
# aes67: AES67-2018 Anhang A (Media-Profil): Domain 0, Delay-Request-Response
#   (E2E) über UDP/IPv4-Multicast, logSyncInterval -3 (Standard), logAnnounceInterval
#   1, announceReceiptTimeout 3; QoS-Klasse "Clock" = DSCP 46 (EF).
# st2059: SMPTE ST 2059-2 (Broadcast-Profil, Grundlage von ST 2110): Standardwerte des Profils –
#   domainNumber 127 (zulässig 0–127), logAnnounceInterval -2 (zulässig -3 … 1), logSyncInterval -3
#   (zulässig -7 … -1), logMinDelayReqInterval -3 (zulässig logSyncInterval … logSyncInterval+5),
#   announceReceiptTimeout 3 (zulässig 2–10), priority1/priority2 128, Delay-Request-Response (E2E),
#   UDP/IPv4. Die Synchronisations-Metadaten (SM-TLV) des Profils erzeugt linuxptp nicht; DSCP schreibt
#   das Profil nicht vor (wer EF will: EXTRA_PTP4L_CONF). Eine Voreinstellung, keine Zertifizierung.
PTP_PROFILES: dict[str, dict] = {
    "default": {"fields": {}, "extra": {}},
    "aes67": {
        "fields": {"ptp_transport": "UDPv4", "ptp_delay_mechanism": "E2E",
                   "ptp_log_sync_interval": -3, "ptp_log_announce_interval": 1,
                   "ptp_announce_receipt_timeout": 3},
        "extra": {"dscp_event": "46", "dscp_general": "46"},
    },
    "st2059": {
        "fields": {"ptp_domain": 127, "ptp_transport": "UDPv4", "ptp_delay_mechanism": "E2E",
                   "ptp_priority1": 128, "ptp_priority2": 128,
                   "ptp_log_sync_interval": -3, "ptp_log_announce_interval": -2,
                   "ptp_log_min_delay_req_interval": -3, "ptp_announce_receipt_timeout": 3},
        "extra": {},
    },
    "gptp": {
        "fields": {"ptp_transport": "L2", "ptp_delay_mechanism": "P2P",
                   "ptp_priority1": 248, "ptp_priority2": 248,
                   "ptp_log_sync_interval": -3, "ptp_log_announce_interval": 0},
        "extra": {"gmCapable": "1", "syncReceiptTimeout": "3",
                  "neighborPropDelayThresh": "800", "min_neighbor_prop_delay": "-20000000",
                  "assume_two_step": "1", "path_trace_enabled": "1", "follow_up_info": "1",
                  "transportSpecific": "0x1", "ptp_dst_mac": "01:80:C2:00:00:0E"},
    },
}


# Zulässige Bereiche des Profils ST 2059-2 – ein von Hand gesetzter Wert außerhalb wird nicht verworfen
# (ptp4l läuft damit), aber als Abweichung vom Profil gemeldet.
_ST2059_RANGES = {
    "ptp_domain": (0, 127, "Domain"),
    "ptp_log_announce_interval": (-3, 1, "Announce-Intervall"),
    "ptp_log_sync_interval": (-7, -1, "Sync-Intervall"),
    "ptp_announce_receipt_timeout": (2, 10, "Announce-Timeout"),
}


def ptp_profile_warnings(cfg: dict) -> list[str]:
    """Abweichungen der wirksamen Werte vom gewählten Profil (bisher nur ST 2059-2) als Klartext."""
    if (cfg.get("ptp_profile") or "default") != "st2059":
        return []
    eff = ptp_profile_values(cfg)[0]
    out = []
    for key, (low, high, label) in _ST2059_RANGES.items():
        value = eff.get(key)
        if isinstance(value, int) and not low <= value <= high:
            out.append(f"{label} {value} liegt außerhalb von ST 2059-2 ({low} … {high})")
    sync, delay_req = eff.get("ptp_log_sync_interval"), eff.get("ptp_log_min_delay_req_interval")
    if isinstance(sync, int) and isinstance(delay_req, int) and not sync <= delay_req <= sync + 5:
        out.append(f"Delay-Request-Intervall {delay_req} liegt außerhalb von ST 2059-2 ({sync} … {sync + 5})")
    if eff.get("ptp_transport") == "L2":
        out.append("Transport L2: ST 2059-2 verlangt UDP (IPv4)")
    if eff.get("ptp_delay_mechanism") != "E2E":
        out.append(f"Laufzeitmessung {eff.get('ptp_delay_mechanism')}: ST 2059-2 verlangt End-to-End (E2E), "
                   "P2P ist nur zusätzlich erlaubt")
    return out


def ptp_effective_domain(cfg: dict) -> int:
    """Domain, mit der ptp4l wirklich läuft (ST 2059-2 setzt 127) – pmc und phc2sys brauchen dieselbe."""
    return int(ptp_profile_values(cfg)[0].get("ptp_domain") or 0)


def ptp_profile_values(cfg: dict) -> tuple[dict, dict]:
    """Effektive PTP-Werte nach Profil: (Felder, zusätzliche ptp4l-Zeilen)."""
    profile = PTP_PROFILES.get(cfg.get("ptp_profile") or "default", PTP_PROFILES["default"])
    out = dict(cfg)
    for key, value in profile["fields"].items():
        field = FIELDS.get(key)
        if field is not None and cfg.get(key, field["default"]) == field["default"]:
            out[key] = value
    return out, dict(profile["extra"])


PTP_UDS_DEFAULT = "/var/run/ptp4l"
_UDS_RE = re.compile(r"^/[A-Za-z0-9._/-]{1,100}$")


def ptp_uds_address(env: dict | None = None) -> str:
    """PTP_UDS_ADDRESS: Management-Socket von ptp4l (ptp4l.conf uds_address,
    phc2sys -z, pmc -s). Nur ein absoluter Pfad ohne Leer-/Sonderzeichen, sonst
    der Standard – der Wert landet ungequotet in ptp4l.conf und der phc2sys-Zeile."""
    env = os.environ if env is None else env
    value = (env.get("PTP_UDS_ADDRESS") or "").strip()
    if value and _UDS_RE.match(value) and ".." not in value.split("/"):
        return value
    return PTP_UDS_DEFAULT


def env_number(name: str, default: float, low: float, high: float,
               env: dict | None = None, integer: bool = False) -> float:
    """Zahl aus einer Umgebungsvariable; leer, ungültig oder außerhalb
    [low, high] ergibt den Standard."""
    env = os.environ if env is None else env
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw) if integer else float(raw)
    except ValueError:
        return default
    if value != value or not low <= value <= high:  # NaN oder außerhalb
        return default
    return value


# Nur per Umgebungsvariable – im Dashboard sichtbar, aber nicht änderbar.
ENV_ONLY = [
    ("WEB_PORT", "Port des Dashboards"),
    ("WEB_BIND", "Adresse des Dashboards"),
    ("DISABLE_CLOCK_CONTROL", "Uhrensteuerung abschalten"),
    ("EXTRA_CHRONY_CONF", "Zusätzliche chrony-Zeilen"),
    ("EXTRA_PTP4L_CONF", "Zusätzliche ptp4l-Zeilen"),
    ("CLIENTLOGLIMIT", "Speicher für die Client-Liste"),
    ("WEB_READONLY", "Einstellungen im Dashboard sperren"),
    ("WEB_REQUIRE_AUTH", "Anmeldung erzwingen (ohne Zugang gesperrt)"),
    ("OUTBOUND_TARGETS", "Erlaubte Ziele ausgehender Verbindungen"),
]


# ---------------------------------------------------------------------------
# Laden, Speichern, effektive Werte
# ---------------------------------------------------------------------------

_LOCK = threading.RLock()  # reentrant: save() ruft values() unter der Sperre
_CACHE: dict[str, Any] = {"mtime": None, "data": None, "error": None}
_UNREADABLE_NOTED: dict[str, Any] = {"error": None}
# Zum Schutzmodus: Stand der Kopie settings.json.bak und Name der aufgehobenen beschädigten Fassung. Nur in
# _broken ermittelt (bei geänderter mtime), damit storage_info() die Kopie nicht bei jeder Abfrage liest.
_BROKEN_DETAIL: dict[str, Any] = {"copy": None, "kept": None}


class SettingsUnreadable(ValidationError):
    """settings.json ist vorhanden, aber nicht lesbar: Schreiben ist gesperrt, damit die Datei (mit dem
    Passwort-Hash und allen Einstellungen) nicht durch eine fast leere ersetzt wird."""


def load_error() -> str | None:
    """Grund, wenn settings.json vorhanden, aber nicht lesbar ist (beschädigt, abgeschnitten, keine Rechte,
    kein JSON-Objekt). None, wenn sie lesbar ist oder fehlt. Liest die Datei bei Bedarf neu (mtime)."""
    with _LOCK:
        _load_file()
        return _CACHE["error"]


def _unreadable(reason: str, kept: str | None = None, copy: str | None = None, detail: bool = False) -> str:
    """Meldung zum Schutzmodus. Die kurze Fassung (detail=False) geht als Sperrgrund auch ohne Anmeldung hinaus
    (503-Seite, API) und nennt deshalb weder Zeitpunkte noch Dateinamen mit Zeitstempel; die ausführliche
    (Stand der Kopie, Name der aufgehobenen Fassung) steht nur im Container-Log."""
    extra = ""
    if detail:
        if kept:
            extra += f" Die beschädigte Fassung ist zusätzlich als {kept} aufgehoben."
        if copy:
            extra += (f" Die zuletzt fehlerfrei gespeicherte Fassung liegt als settings.json.bak daneben (Stand "
                      f"{copy}); kopierst du sie über settings.json, gilt wieder dieser Stand.")
    elif copy:
        extra = (" Die zuletzt fehlerfrei gespeicherte Fassung liegt als settings.json.bak daneben; Einzelheiten "
                 "stehen im Container-Log.")
    return (f"settings.json im Datenverzeichnis ist nicht lesbar ({reason}). Das Dashboard läuft im Schutzmodus: "
            "Ein dort gesetztes Passwort könnte sonst still wegfallen, und Speichern würde die Datei "
            f"überschreiben.{extra} Repariere die Datei oder ersetze sie durch eine funktionierende Kopie; danach "
            "entsperrt sich das Dashboard von selbst. Entfernst du sie, beginnt alles mit Standardwerten – dann ist "
            "auch ein im Dashboard gesetztes Passwort weg und das Dashboard ohne Anmeldung erreichbar; setze vorher "
            "WEB_USER/WEB_PASSWORD oder WEB_REQUIRE_AUTH=true in der Compose-Datei")


# Letzte fehlerfrei gespeicherte Fassung (bei jedem erfolgreichen Schreiben aktualisiert) und aufgehobene
# beschädigte Fassungen. Nur Kopien im selben Verzeichnis, Rechte 0600 wie settings.json.
GOOD_COPY_SUFFIX = ".bak"
DEFECT_INFIX = ".defekt-"
DEFECT_KEEP = 3


def good_copy_file() -> str:
    return SETTINGS_FILE + GOOD_COPY_SUFFIX


def _good_copy_stamp() -> str | None:
    """Stand (UTC) der Kopie settings.json.bak, wenn sie eine lesbare JSON-Objekt-Datei ist; sonst None.
    Wie settings.json: keinem Link folgen, nicht blockieren, höchstens SETTINGS_MAX_BYTES."""
    path = good_copy_file()
    try:
        raw = _read_regular(path, SETTINGS_MAX_BYTES)
        if not isinstance(json.loads(raw.decode("utf-8")), dict):
            return None
        mtime = os.lstat(path).st_mtime
    except (OSError, ValueError, RecursionError, _NotRegular):
        return None
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(mtime))


def _write_private(path: str, raw: bytes, prefix: str) -> None:
    """raw atomar nach path (0600): temporäre Datei im Datenverzeichnis, dann os.replace – ein Link an der
    Stelle wird ersetzt, nicht verfolgt."""
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, prefix=prefix, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _keep_good_copy() -> None:
    """Nach erfolgreichem Schreiben: dieselbe Fassung als settings.json.bak. Wird settings.json später
    beschädigt (Speicherkarte, abgeschnittene Datei), bleibt so der letzte funktionierende Stand. Ein Fehler
    hier verhindert das Speichern nicht."""
    try:
        raw = _read_regular(SETTINGS_FILE, SETTINGS_MAX_BYTES)
        if not isinstance(json.loads(raw.decode("utf-8")), dict):
            return
        _write_private(good_copy_file(), raw, ".settings-bak-")
    except (OSError, ValueError, RecursionError, _NotRegular) as exc:
        _log(f"Kopie settings.json.bak nicht geschrieben: {getattr(exc, 'strerror', None) or exc}")


def _keep_defect(raw: bytes) -> str | None:
    """Beschädigte settings.json als settings.json.defekt-<Zeit> aufheben, bevor sie jemand ersetzt.
    Gleicher Inhalt nur einmal, höchstens DEFECT_KEEP Fassungen (die ältesten gehen). Nur der Eigentümer des
    Datenverzeichnisses schreibt dort (root/confgen nicht). Gibt den Dateinamen oder None."""
    if not _dir_owned_by_us(DATA_DIR):
        return None
    base = os.path.basename(SETTINGS_FILE) + DEFECT_INFIX
    try:
        names = sorted(n for n in os.listdir(DATA_DIR) if n.startswith(base))
        for name in names:
            try:
                if _read_regular(os.path.join(DATA_DIR, name), SETTINGS_MAX_BYTES) == raw:
                    return name
            except (OSError, _NotRegular):
                continue
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        name, number = base + stamp, 1
        while os.path.lexists(os.path.join(DATA_DIR, name)):
            number += 1
            name = f"{base}{stamp}-{number}"
        _write_private(os.path.join(DATA_DIR, name), raw, ".settings-defekt-")
        # Älteste zuerst nach Änderungszeit (der Name kann bei einer falsch gehenden Uhr täuschen).
        def age(entry: str) -> float:
            try:
                return os.lstat(os.path.join(DATA_DIR, entry)).st_mtime
            except OSError:
                return 0.0
        others = sorted((n for n in names if n != name), key=age)
        for old in others[:max(0, len(others) + 1 - DEFECT_KEEP)]:
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(DATA_DIR, old))
        return name
    except OSError as exc:
        _log(f"Beschädigte settings.json nicht aufgehoben: {exc.strerror or type(exc).__name__}")
        return None


# Größer wird settings.json nie (Einstellungen, Passwort-Hash, Hinweise); mehr liest auch root nicht ein.
SETTINGS_MAX_BYTES = 4 * 1024 * 1024


class _NotRegular(Exception):
    """settings.json ist keine gewöhnliche Datei (Link, Pipe, Gerät …) oder zu groß."""


def _read_regular(path: str, limit: int) -> bytes:
    """Liest eine gewöhnliche Datei ohne Links zu folgen und ohne zu blockieren (höchstens limit Bytes).

    confgen.py liest settings.json als root aus dem Verzeichnis, das dem Dashboard-Benutzer gehört. Ein
    Link, eine Pipe oder ein Gerät an dieser Stelle gilt deshalb als nicht lesbar (Schutzmodus), statt
    dem Link zu folgen oder den Supervisor warten zu lassen. Geprüft wird am geöffneten Deskriptor."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise _NotRegular("ein symbolischer Link statt einer Datei") from None
        raise
    try:
        info = os.fstat(fd)
        if not stat_mod.S_ISREG(info.st_mode):
            raise _NotRegular("keine gewöhnliche Datei")
        if info.st_size > limit:
            raise _NotRegular(f"größer als {limit // (1024 * 1024)} MiB")
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, min(65536, limit + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > limit:
                raise _NotRegular(f"größer als {limit // (1024 * 1024)} MiB")
        return b"".join(chunks)
    finally:
        os.close(fd)


def _load_file() -> dict:
    try:
        # lstat: Ein Link wird nicht verfolgt (er gilt beim Öffnen ohnehin als nicht lesbar).
        stat = os.lstat(SETTINGS_FILE)
    except FileNotFoundError:
        _CACHE.update(mtime=None, data=None, error=None)
        return {}
    except OSError as exc:
        return _broken(None, f"Dateiinfo nicht lesbar: {exc.strerror or type(exc).__name__}")
    if _CACHE["mtime"] == stat.st_mtime_ns and (_CACHE["data"] is not None or _CACHE["error"]):
        return {} if _CACHE["error"] else _CACHE["data"]
    try:
        raw = _read_regular(SETTINGS_FILE, SETTINGS_MAX_BYTES)
    except FileNotFoundError:
        _CACHE.update(mtime=None, data=None, error=None)
        return {}
    except OSError as exc:
        return _broken(stat.st_mtime_ns, exc.strerror or type(exc).__name__)
    except _NotRegular as exc:
        return _broken(stat.st_mtime_ns, str(exc))
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return _broken(stat.st_mtime_ns, "kein gültiges JSON – beschädigt oder abgeschnitten", raw)
    if not isinstance(data, dict):
        return _broken(stat.st_mtime_ns, "kein JSON-Objekt", raw)
    if data and _schema_of(data) < SCHEMA_VERSION:
        with _LOCK:
            # Die Datei ist (wieder) lesbar: Ein Fehlerzustand von vorher darf das Speichern der Migration
            # nicht mehr sperren (_write_tmp prüft den Zwischenspeicher).
            _CACHE.update(error=None)
            data, notes = migrate_data(data)
            try:
                # confgen.py (root) speichert die Migration nicht in ein Verzeichnis, das dem Dashboard
                # gehört: Sie gilt dort nur im Speicher; das Dashboard speichert sie selbst.
                if os.geteuid() != 0 or _dir_owned_by_us(DATA_DIR):
                    _write_file(data)
                    stat = os.stat(SETTINGS_FILE)
            except (OSError, ValidationError) as exc:
                # Nur lesbares Volume: Migration gilt im Speicher, Hinweis bleibt sichtbar.
                _log(f"Einstellungen migriert, aber nicht gespeichert: {exc}")
            for note in notes:
                _log(f"Update der Einstellungen: {note['title']}")
    _CACHE.update(mtime=stat.st_mtime_ns, data=data, error=None)
    _UNREADABLE_NOTED["error"] = None
    return data


def _dir_owned_by_us(path: str) -> bool:
    """Verzeichnis gehört dem eigenen Benutzer, ist kein Link und für niemanden sonst beschreibbar
    (fehlt es, legt der eigene Prozess es an)."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return (stat_mod.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
            and not info.st_mode & 0o022)


def _broken(mtime: int | None, reason: str, raw: bytes | None = None) -> dict:
    """Vorhandene, aber nicht lesbare settings.json: leer weiterarbeiten, Grund merken (fail-closed über
    load_error: Dashboard gesperrt, Schreiben gesperrt). Einmal je Grund ins Log. Gelesene, aber beschädigte
    Inhalte (raw) werden zusätzlich aufgehoben (_keep_defect)."""
    kept = _keep_defect(raw) if raw is not None else None
    copy = _good_copy_stamp()
    error = _unreadable(reason, kept, copy)
    detail = _unreadable(reason, kept, copy, detail=True)
    _BROKEN_DETAIL.update(copy=copy, kept=kept)
    _CACHE.update(mtime=mtime, data=None, error=error)
    if _UNREADABLE_NOTED["error"] != detail:
        _UNREADABLE_NOTED["error"] = detail
        _log(f"FEHLER: {detail}.")
    return {}


def _log(message: str) -> None:
    """Meldung ins Container-Log – auf stderr: confgen.py gibt auf stdout Shell-Zuweisungen aus, die der
    Entrypoint per eval übernimmt; eine Meldung dort würde sie unbrauchbar machen."""
    print(f"[web] {message}", file=sys.stderr, flush=True)


def _write_tmp(data: dict) -> str:
    """settings.json-Inhalt in eine temporäre Datei im Datenverzeichnis (0600). Gibt ihren Pfad.
    Ist die vorhandene settings.json nicht lesbar, wird nichts geschrieben (SettingsUnreadable)."""
    # Alle Schreibwege lesen die Datei vorher (_load_file); der Stand steht daher im Zwischenspeicher. Nicht
    # load_error() aufrufen: Die Migration in _load_file schreibt selbst und käme sonst hierher zurück.
    if _CACHE["error"]:
        raise SettingsUnreadable(_CACHE["error"])
    data = dict(data)
    data.setdefault("schema", SCHEMA_VERSION)
    os.makedirs(DATA_DIR, mode=0o700, exist_ok=True)
    try:
        os.chmod(DATA_DIR, 0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, prefix=".settings-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fchmod(handle.fileno(), 0o600)  # am Deskriptor, nicht über den Namen
            os.fsync(handle.fileno())
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return tmp


def _write_file(data: dict) -> None:
    tmp = _write_tmp(data)
    try:
        os.replace(tmp, SETTINGS_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    _CACHE.update(mtime=None, data=None, error=None)
    _keep_good_copy()


def _env_value(field: dict, env: dict[str, str]):
    """Wert aus der Umgebung – oder None, wenn die Variable nicht gesetzt ist."""
    if field["key"] == "ntp_sources":
        sources = _env_sources(env)
        return None if sources is None else _as_sources(sources)
    name = field["env"]
    if not name or name not in env:
        return None
    raw = env[name]
    if field["type"] == "networks" and not str(raw).strip():
        return []
    return field["convert"](raw)


def effective(env: dict[str, str] | None = None, saved: dict[str, Any] | None = None) -> dict[str, dict]:
    """Alle Einstellungen mit Wert und Herkunft: gui > env > default.

    Ein ungültiger Env-Wert fällt auf den Standard zurück und wird als Fehler
    gemeldet, statt den Start zu verhindern. saved: gespeicherte Werte statt
    settings.json (Vorschau – so stünde es nach dem Speichern).
    """
    env = dict(os.environ if env is None else env)
    if saved is None:
        with _LOCK:
            saved = dict(_load_file().get("values", {}))
    result = {}
    for field in SCHEMA:
        key = field["key"]
        entry = {"value": field["default"], "source": "default", "error": None, "env": None,
                 "default": field["default"]}
        try:
            env_value = _env_value(field, env)
        except ValidationError as exc:
            env_value = None
            entry["error"] = f"Umgebungsvariable ungültig: {exc}"
        if env_value is not None:
            entry.update(value=env_value, source="env", env=env_value)
        if key in saved:
            try:
                entry.update(value=field["convert"](saved[key]), source="gui")
            except ValidationError as exc:
                entry["error"] = f"Gespeicherter Wert ungültig: {exc}"
        result[key] = entry
    _public_defaults(result)
    return result


def _public_defaults(result: dict[str, dict]) -> None:
    """Antwortet der Zeitserver auch öffentlichen Adressen, gelten sicherere Standards: Ratelimit
    „streng“ und kein Inselbetrieb (Clients aus dem Internet sollen bei einem Ausfall der Quellen
    auf andere Server ausweichen statt eine frei laufende Uhr zu übernehmen). Ausdrücklich gesetzte
    Werte (Umgebung, Dashboard) bleiben unberührt. entry["default"] ist danach der wirksame Standard –
    den zeigt das Dashboard an und darauf setzt „zurücksetzen“ zurück."""
    allow = result.get("allow_networks")
    if not allow or not public_networks(allow["value"]):
        return
    for key, value in (("ntp_ratelimit", "streng"), ("serve_unsynced", False)):
        entry = result.get(key)
        if entry:
            entry["default"] = value
            if entry["source"] == "default":
                entry["value"] = value


def values(env: dict[str, str] | None = None) -> dict[str, Any]:
    return {key: entry["value"] for key, entry in effective(env).items()}


def validate(changes: dict[str, Any]) -> dict[str, Any]:
    """Prüft eingehende Änderungen. Wirft ValidationError mit Feldbezug."""
    clean = {}
    errors = {}
    for key, raw in changes.items():
        field = FIELDS.get(key)
        if field is None:
            errors[key] = "Unbekannte Einstellung"
            continue
        try:
            clean[key] = field["convert"](raw)
            if key == "ntp_sources":
                _reject_peer_nts(clean[key])
        except ValidationError as exc:
            errors[key] = str(exc)
    if errors:
        error = ValidationError("; ".join(f"{FIELDS.get(k, {}).get('label', k)}: {v}" for k, v in errors.items()))
        error.fields = errors  # type: ignore[attr-defined]
        raise error
    return clean


def validate_defaults(keys: Any) -> list[str]:
    """Schlüssel, die auf ihren Standard zurück sollen („zurücksetzen“ im Dashboard)."""
    if keys is None:
        return []
    # Nur Schlüssel als Zeichenketten – Listen oder Objekte darin wären sonst ein TypeError (HTTP 500).
    if not isinstance(keys, list) or len(keys) > len(FIELDS) or not all(isinstance(key, str) for key in keys):
        raise ValidationError("„defaults“ muss eine Liste von Einstellungen sein")
    unknown = [str(key) for key in keys if key not in FIELDS]
    if unknown:
        error = ValidationError(f"Unbekannte Einstellung: {', '.join(unknown[:5])}")
        error.fields = {key: "Unbekannte Einstellung" for key in unknown}  # type: ignore[attr-defined]
        raise error
    return list(dict.fromkeys(str(key) for key in keys))


def _stored_after(stored: dict[str, Any], clean: dict[str, Any], defaults: list[str],
                  env: dict[str, str] | None = None) -> dict[str, Any]:
    """Gespeicherte Werte nach dem Speichern: clean übernommen, defaults auf den Standard.

    „Auf den Standard“ heißt: den Dashboard-Wert entfernen – gilt danach aber ein anderer Wert als
    der wirksame Standard (die Umgebung setzt etwas anderes), wird der Standard ausdrücklich
    gespeichert. Wirksamer Standard: bei öffentlichen Adressen unter „Erlaubte Netze“ die sichereren
    Werte aus _public_defaults, sonst der Schema-Standard.
    """
    env = dict(os.environ if env is None else env)
    out = dict(stored)
    out.update(clean)
    keys = [key for key in defaults if key not in clean]  # ausdrücklich gesetzter Wert gewinnt
    for key in keys:
        out.pop(key, None)
    if keys:
        eff = effective(env, out)
        for key in keys:
            entry = eff[key]
            if entry["value"] != entry["default"]:
                out[key] = entry["default"]
    return out


def saved_values() -> dict[str, Any]:
    """Im Dashboard gespeicherte Werte (Inhalt von settings.json, ungeprüft)."""
    with _LOCK:
        return dict(_load_file().get("values", {}))


def saved_after(changes: dict[str, Any], defaults: Any = None,
                env: dict[str, str] | None = None) -> dict[str, Any]:
    """Gespeicherte Werte, wie sie nach save(changes, defaults) stünden – ohne etwas zu schreiben.
    Prüft genauso streng wie save() (ValidationError mit Feldbezug)."""
    clean = validate(changes)
    keys = validate_defaults(defaults)
    return _stored_after(saved_values(), clean, keys, env)


def preview_values(changes: dict[str, Any], defaults: Any = None,
                   env: dict[str, str] | None = None) -> dict[str, Any]:
    """Effektive Werte, wie sie nach save(changes, defaults) gälten – ohne etwas zu schreiben.
    Prüft genauso streng wie save() (ValidationError mit Feldbezug)."""
    after = saved_after(changes, defaults, env)
    return {key: entry["value"] for key, entry in effective(env, after).items()}


def save(changes: dict[str, Any], defaults: Any = None) -> dict[str, Any]:
    """Speichert geprüfte Änderungen. Gibt zurück, welche Dienste neu starten müssen.
    defaults: Schlüssel, die auf ihren Standard zurückgehen (siehe _stored_after)."""
    clean = validate(changes)
    keys = validate_defaults(defaults)
    with _LOCK:
        data = dict(_load_file())
        stored = dict(data.get("values", {}))
        before = values()
        data["values"] = _stored_after(stored, clean, keys)
        dropped = _secrets_for_new_target(stored, data["values"], clean)
        _write_file(data)
    after = values()
    changed = [key for key in [*clean, *(k for k in keys if k not in clean), *dropped]
               if before.get(key) != after.get(key)]
    changed = list(dict.fromkeys(changed))
    restart = any(FIELDS[key]["restart"] == RESTART_SERVICES for key in changed)
    result: dict[str, Any] = {"changed": changed, "restart": restart}
    warnings = save_warnings(clean)
    if dropped:
        warnings.append(_DROPPED_WARNING)
    if warnings:
        result["warnings"] = warnings
    return result


_DROPPED_WARNING = ("MQTT: Der Broker hat sich geändert – das gespeicherte Passwort gilt nicht für das neue Ziel "
                    "und wurde entfernt. Bitte neu eingeben.")


def _secrets_for_new_target(before: dict[str, Any], after: dict[str, Any], clean: dict[str, Any]) -> list[str]:
    """Ein gespeichertes MQTT-Passwort gilt nur für den Broker, mit dem es gespeichert wurde: Ändert sich der
    Broker (Schema, Host, Port) – auch von „keine Adresse“ zu einer Adresse oder umgekehrt (Zurücksetzen) – und
    kommt kein neues Passwort mit, wird es entfernt (ändert after). Gibt die entfernten Schlüssel zurück."""
    if "mqtt_password" in clean or not after.get("mqtt_password"):
        return []
    import mqtt
    if mqtt.origin(before.get("mqtt_url")) == mqtt.origin(after.get("mqtt_url")):
        return []
    after.pop("mqtt_password", None)
    return ["mqtt_password"]


def save_warnings(clean: dict[str, Any]) -> list[str]:
    """Gültig, aber bedenklich – gespeichert wird trotzdem (z. B. ein Proxy-Eintrag als ganzes Netz)."""
    out = []
    if "trusted_proxies" in clean:
        import webtransport
        broad = webtransport.broad_entries(clean["trusted_proxies"])
        if broad:
            out.append("Vertrauenswürdige Proxys: " + webtransport.broad_warning(broad))
    return out


def reset(keys: list[str]) -> dict[str, Any]:
    """Entfernt im Dashboard gespeicherte Werte – es gilt wieder Env bzw. Standard."""
    unknown = [key for key in keys if key not in FIELDS]
    if unknown:
        raise ValidationError(f"Unbekannte Einstellung: {', '.join(unknown)}")
    with _LOCK:
        data = dict(_load_file())
        stored = dict(data.get("values", {}))
        before = values()
        previous = dict(stored)
        for key in keys:
            stored.pop(key, None)
        dropped = _secrets_for_new_target(previous, stored, {})
        data["values"] = stored
        _write_file(data)
    after = values()
    changed = [key for key in dict.fromkeys([*keys, *dropped]) if before.get(key) != after.get(key)]
    restart = any(FIELDS[key]["restart"] == RESTART_SERVICES for key in changed)
    result: dict[str, Any] = {"changed": changed, "restart": restart}
    if dropped:
        result["warnings"] = [_DROPPED_WARNING]
    return result


def replace_values(new_values: dict[str, Any], keep: Any = ()) -> dict[str, Any]:
    """Wiederherstellen (backup.py): Die gespeicherten Werte werden genau new_values – Schlüssel in keep
    behalten ihren bisherigen Wert, wenn new_values sie nicht nennt. Passwort und Hinweise bleiben."""
    return commit_replace(stage_replace(new_values, keep))


def stage_replace(new_values: dict[str, Any], keep: Any = ()) -> dict[str, Any]:
    """Erster Schritt von replace_values: prüfen und als temporäre Datei schreiben – settings.json bleibt,
    wie sie ist. commit_replace() übernimmt die Werte, discard_staged() verwirft sie. So kann
    backup.py erst alles vorbereiten und dann in einem Zug tauschen (alles oder nichts). Die temporäre Datei
    zeigt früh, ob der Platz reicht, und hält ihn bis commit_replace() frei."""
    clean = validate(new_values)
    keep = tuple(keep)
    with _LOCK:
        return {"tmp": _write_tmp(_replaced_data(clean, keep)), "values": clean, "keep": keep}


def _replaced_data(clean: dict[str, Any], keep: tuple) -> dict[str, Any]:
    """Inhalt von settings.json mit genau den Werten clean (unter _LOCK). Alles andere – Passwort, Hinweise und
    die Werte unter keep – kommt aus der jetzigen Datei."""
    data = dict(_load_file())
    stored = dict(data.get("values", {}))
    kept = {key: stored[key] for key in keep if key in stored and key not in clean}
    data["values"] = {**kept, **clean}
    _secrets_for_new_target(stored, data["values"], clean)
    return data


def commit_replace(staged: dict[str, Any]) -> dict[str, Any]:
    """Zweiter Schritt: die Werte einsetzen. Der Inhalt entsteht aus der jetzigen settings.json – ein Passwort, das
    seit stage_replace() gesetzt oder entfernt wurde, gilt weiter. Scheitert das Schreiben, bleibt die Datei."""
    with _LOCK:
        before = values()
        data = _replaced_data(staged["values"], staged["keep"])
        discard_staged(staged)  # gibt den reservierten Platz frei
        _write_file(data)
    after = values()
    changed = [key for key in FIELDS if before.get(key) != after.get(key)]
    restart = any(FIELDS[key]["restart"] == RESTART_SERVICES for key in changed)
    return {"changed": changed, "restart": restart}


def put_back(copy: str) -> None:
    """Rücknahme (backup.py): settings.json bytegenau durch die Kopie ersetzen (ohne neuen Platz zu brauchen)."""
    with _LOCK:
        os.replace(copy, SETTINGS_FILE)
        _CACHE.update(mtime=None, data=None, error=None)
        _keep_good_copy()


def discard_staged(staged: dict[str, Any]) -> None:
    try:
        os.unlink(staged["tmp"])
    except (OSError, KeyError, TypeError):
        pass


# Werte, die Konto-Kennungen oder Schlüssel enthalten können (NextDNS-ID im DoH-Pfad oder als erster Teil
# des DoT-Namens, Schlüssel des Zeitwächters im Pfad der Ping-Adresse): API-Schlüssel mit Leserecht sehen
# sie nur gekürzt.
MASKED_FOR_READ = ("dns_doh", "dns_dot", "dns_pin", "heartbeat_url", "mqtt_url", "mqtt_user")
# MQTT: Mit Leserecht nur das Schema des Brokers („mqtts://…“) und beim Benutzer nur „gesetzt“ – der Benutzer kann
# ein Personenname sein; die volle Broker-Adresse sieht nur, wer verwalten darf.
MASKED_SET = "gesetzt"
# Nur für den Lesezugriff gekürzt, aber kein Geheimnis: Sicherungen behalten diese Werte (backup.SECRET_SETTINGS).
MASKED_NOT_SECRET = ("mqtt_url", "mqtt_user")
# Geheimnisse (Feldtyp „secret“): verlassen den Server nie – das Dashboard und die API sehen nur „gesetzt“
# (secret_set), der Export und die Sicherung lassen sie weg, das Diagnosepaket schreibt nur „gesetzt“.
SECRET_FIELDS = ("mqtt_password",)


def _mask_host(host: str) -> str:
    """Servername ohne vordere Teile (z. B. Konto-Kennung vor dns.nextdns.io): nur die letzten drei."""
    import dnsfwd
    return dnsfwd.mask_host(host)


def mask_value(key: str, value: Any) -> Any:
    if key == "heartbeat_url" and isinstance(value, str):
        import heartbeat
        return heartbeat.mask_url(value)
    if key == "mqtt_url" and isinstance(value, str):
        scheme = value.strip().partition("://")[0].lower() if "://" in value else ""
        return f"{scheme}://…" if scheme in ("mqtt", "mqtts") else ("…" if value.strip() else "")
    if key == "mqtt_user" and isinstance(value, str):
        return MASKED_SET if value.strip() else ""
    if not isinstance(value, list):
        return value
    if key == "dns_doh":
        import dnsfwd
        return [dnsfwd.doh_label(str(item)) for item in value]
    if key == "dns_dot":
        out = []
        for item in map(str, value):
            host, sep, port = item.rpartition(":") if item.count(":") == 1 else (item, "", "")
            out.append(_mask_host(host) + sep + port)
        return out
    if key == "dns_pin":
        out = []
        for item in map(str, value):
            name, sep, addr = item.partition("=")
            out.append(_mask_host(name) + sep + addr)
        return out
    return value


def public_schema(masked: bool = False) -> dict:
    """Schema + aktuelle Werte für das Dashboard (ohne Funktionen und Geheimnisse).
    masked=True (API-Schlüssel mit Leserecht): MASKED_FOR_READ nur gekürzt."""
    eff = effective()
    fields = []
    for field in SCHEMA:
        entry = eff[field["key"]]
        secret = field["type"] == "secret"
        if secret:
            entry = dict(entry, value="", env=None, default="",
                         error="Wert ungültig" if entry["error"] else None)
        elif masked and field["key"] in MASKED_FOR_READ:
            entry = dict(entry, value=mask_value(field["key"], entry["value"]),
                         env=mask_value(field["key"], entry["env"]) if entry["env"] is not None else None,
                         error="Wert ungültig (Einzelheiten nur mit Admin-Recht)" if entry["error"] else None)
        hint, more = help_parts(field)
        fields.append({
            "key": field["key"], "section": field["section"], "label": field["label"],
            "type": field["type"], "help": field["help"], "hint": hint, "more": more,
            "advanced": field["advanced"],
            "restart": field["restart"], "unit": field["unit"],
            "placeholder": field["placeholder"], "env": field["env"],
            "options": [{"value": v, "label": l} for v, l in (field["options"] or [])],
            "default": entry["default"], "value": entry["value"], "source": entry["source"],
            "env_value": entry["env"], "error": entry["error"],
            **({"env_extra": {"name": "WEB_ALLOWED_HOSTS", "values": env_allowed_hosts()}}
               if field["key"] == "web_allowed_hosts" else {}),
            **({"secret_set": bool(eff[field["key"]]["value"])} if secret else {}),
        })
    env_only = [{"name": name, "label": label, "set": name in os.environ,
                 "value": ("••••" if "PASSWORD" in name else os.environ.get(name, ""))}
                for name, label in ENV_ONLY]
    return {
        "sections": [{"key": k, "label": l, "description": d} for k, l, d in SECTIONS],
        "fields": fields,
        "env_only": env_only,
        "storage": storage_info(),
    }


def storage_info() -> dict:
    """Wo gespeichert wird und ob es einen Neustart des Containers übersteht."""
    persistent = _is_mounted(os.path.dirname(DATA_DIR.rstrip("/")) or DATA_DIR)
    error = load_error()
    # Kopie und aufgehobene Fassung nur im Schutzmodus (aus _broken, ohne erneutes Lesen). Nur angemeldet
    # sichtbar: Im Schutzmodus ist das Dashboard ohne Anmeldung gesperrt.
    return {"path": SETTINGS_FILE, "persistent": persistent,
            "exists": os.path.exists(SETTINGS_FILE), "error": error,
            "good_copy": bool(error and _BROKEN_DETAIL["copy"]),
            "good_copy_stamp": _BROKEN_DETAIL["copy"] if error else None,
            "defect_copy": _BROKEN_DETAIL["kept"] if error else None}


def _is_mounted(path: str) -> bool:
    """True, wenn path (oder ein Elternverzeichnis unterhalb von /) ein Mount ist."""
    path = os.path.realpath(path)
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as handle:
            mounts = [line.split()[4] for line in handle if len(line.split()) > 4]
    except OSError:
        return True  # unbekannt – nicht fälschlich warnen
    while path not in ("", "/"):
        if path in mounts:
            return True
        path = os.path.dirname(path)
    return False


# ---------------------------------------------------------------------------
# Passwort für das Dashboard
# ---------------------------------------------------------------------------

# 1.9: 600 000 Runden (OWASP-Empfehlung für PBKDF2-HMAC-SHA256). Ältere Hashes (200 000) gelten weiter und
# werden bei der nächsten erfolgreichen Anmeldung neu berechnet (needs_rehash/upgrade_hash). Gelesene Runden
# sind nach oben begrenzt – ein Hash mit absurd hoher Zahl würde jede Anmeldung zur Dauerlast machen.
_PBKDF2_ROUNDS = 600_000
_PBKDF2_MIN_ROUNDS = 1_000
_PBKDF2_MAX_ROUNDS = 5_000_000

# Zu einfache Passwörter (Beispielwerte aus Anleitungen und Compose-Vorlagen, Allerweltswörter).
WEAK_PASSWORDS = frozenset({
    "bitte-aendern", "bitteaendern", "bitte-ändern", "changeme", "change-me", "password", "passwort",
    "password1", "passwort1", "admin", "admin123", "administrator", "geheim", "geheim123", "secret",
    "12345678", "123456789", "1234567890", "qwertz", "qwertzu", "qwertzui", "qwerty", "qwertyui",
    "letmein", "ntp-gui", "ntpgui", "chrony", "zeitserver", "timeserver",
})
RECOMMENDED_LENGTH = 12


def password_weakness(password: str, user: str = "") -> str | None:
    """Grund, warum ein Passwort zu schwach ist – oder None. Für Warnungen (Umgebung) und Ablehnung (Dashboard)."""
    password = str(password or "")
    if password.strip().lower() in WEAK_PASSWORDS:
        return "ein bekannter Beispielwert"
    if user and password.strip().lower() == str(user).strip().lower():
        return "gleich dem Benutzernamen"
    if len(set(password)) <= 2:
        return "zu gleichförmig"
    if len(password) < RECOMMENDED_LENGTH:
        return f"kürzer als {RECOMMENDED_LENGTH} Zeichen"
    return None


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return "pbkdf2_sha256${}${}${}".format(
        _PBKDF2_ROUNDS, base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, rounds, salt, digest = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        rounds_n = int(rounds)
        if not _PBKDF2_MIN_ROUNDS <= rounds_n <= _PBKDF2_MAX_ROUNDS:
            return False
        calc = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                   base64.b64decode(salt), rounds_n)
        return hmac.compare_digest(calc, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


def needs_rehash(encoded: str) -> bool:
    """True, wenn ein gespeicherter Hash mit weniger als den aktuellen Runden berechnet wurde."""
    try:
        scheme, rounds, _salt, _digest = str(encoded).split("$")
        return scheme == "pbkdf2_sha256" and int(rounds) < _PBKDF2_ROUNDS
    except (ValueError, TypeError):
        return False


def upgrade_hash(user: str, password: str, old_hash: str) -> bool:
    """Nach erfolgreicher Anmeldung: Hash mit den aktuellen Runden neu berechnen – nur, wenn der gespeicherte
    Zugang noch derselbe ist (keine gleichzeitige Änderung überschreiben). True, wenn neu geschrieben."""
    new_hash = hash_password(password)
    with _LOCK:
        data = dict(_load_file())
        auth = data.get("auth")
        if not (isinstance(auth, dict) and auth.get("user") == user and auth.get("hash") == old_hash):
            return False
        data["auth"] = {**auth, "hash": new_hash}
        _write_file(data)
    return True


def stored_credentials() -> dict | None:
    with _LOCK:
        auth = _load_file().get("auth")
    if isinstance(auth, dict) and auth.get("user") and auth.get("hash"):
        return {"user": str(auth["user"]), "hash": str(auth["hash"])}
    return None


def set_credentials(user: str, password: str | None) -> None:
    """Setzt (oder mit password=None: entfernt) den Dashboard-Zugang."""
    with _LOCK:
        data = dict(_load_file())
        if password is None:
            data.pop("auth", None)
        else:
            user = str(user or "").strip()
            if not re.match(r"^[A-Za-z0-9._@-]{1,64}$", user):
                raise ValidationError("Benutzername: 1–64 Zeichen, nur Buchstaben, Ziffern und ._@-")
            if len(password) < 8:
                raise ValidationError("Passwort: mindestens 8 Zeichen")
            weak = password_weakness(password, user)
            if weak and not weak.startswith("kürzer"):
                raise ValidationError(f"Passwort zu einfach ({weak}) – bitte ein anderes wählen")
            data["auth"] = {"user": user, "hash": hash_password(password)}
        _write_file(data)


def export_values(masked: bool = False, secrets: bool = False) -> dict:
    """Die im Dashboard gespeicherten Werte (ohne Passwort) – zum Sichern. masked=True (API-Schlüssel
    mit Leserecht): MASKED_FOR_READ gekürzt und unter „masked“ vermerkt – beim Import übersprungen.
    SECRET_FIELDS fehlen immer, außer mit secrets=True (nur intern: die Sicherung vermerkt sie als weggelassen)."""
    with _LOCK:
        values = dict(_load_file().get("values", {}))
    if not secrets:
        for key in SECRET_FIELDS:
            values.pop(key, None)
    out: dict[str, Any] = {"schema": SCHEMA_VERSION, "values": values}
    if masked:
        hidden = [key for key in MASKED_FOR_READ if key in values]
        for key in hidden:
            values[key] = mask_value(key, values[key])
        if hidden:
            out["masked"] = hidden
    return out


# ---------------------------------------------------------------------------
# Versionierte Einstellungen: Schema-Nummer + Migrationen
# ---------------------------------------------------------------------------
#
# settings.json trägt "schema": N. Fehlt die Nummer, stammt die Datei aus
# 1.2.x oder älter (= Schema 1). Jede Migration bringt die Daten von N-1 auf N,
# ändert sie direkt und gibt Hinweise zurück, die das Dashboard unter „Was sich
# beim Update geändert hat“ zeigt (migration_notes()). Migrationen werden nie
# nachträglich geändert, nur neue angehängt – sonst liefen Installationen, die
# schon migriert sind, in einen anderen Zustand als frische.
#
# Neue Migration: Funktion _migrate_<N-1>_<N>(data) -> list[dict] schreiben,
# in MIGRATIONS eintragen, SCHEMA_VERSION erhöhen, Test ergänzen.

SCHEMA_VERSION = 4
MAX_NOTES = 50


def _schema_of(data: dict) -> int:
    try:
        return max(1, int(data.get("schema", 1)))
    except (TypeError, ValueError):
        return 1


def _note(note_id: str, schema: int, title: str, text: str, keys: list[str] | None = None) -> dict:
    return {"id": note_id, "schema": schema, "title": title, "text": text,
            "keys": keys or [], "t": int(time.time()), "seen": False}


def _migrate_1_2(data: dict) -> list[dict]:
    """1.2.0 erlaubt Zertifikat/Schlüssel des NTS-Servers nur unter NTS_CERT_ROOTS.

    Ältere Versionen haben jeden Pfad gespeichert. So ein Wert würde jetzt bei
    jedem Laden als „ungültig“ gemeldet und durch den Standard ersetzt – die
    Migration räumt ihn sauber weg und erklärt, warum.
    """
    stored = data.get("values")
    if not isinstance(stored, dict):
        return []
    notes = []
    for key, what in (("nts_server_cert", "Zertifikat"), ("nts_server_key", "Schlüssel")):
        if key not in stored:
            continue
        raw = stored[key]
        if isinstance(raw, str) and cert_path_allowed(raw.strip()):
            continue
        del stored[key]
        notes.append(_note(
            f"2-{key}", 2, f"NTS-{what}: Pfad zurückgesetzt",
            f"Der gespeicherte Pfad für das {what} des NTS-Servers lag außerhalb der "
            f"erlaubten Ordner ({', '.join(r.rstrip('/') for r in NTS_CERT_ROOTS)}). "
            "Seit 1.2.0 nimmt ntp-gui nur noch Dateien von dort, weil die Datei für chronyd "
            "kopiert wird – ein beliebiger Pfad hätte sonst z. B. Systemdateien lesbar machen "
            "können. Es gilt wieder der Standard bzw. die Umgebungsvariable. Bitte das "
            "Zertifikat nach /certs (schreibgeschützt) mounten und den Pfad neu eintragen.",
            [key]))
    return notes


def _migrate_2_3(data: dict) -> list[dict]:
    """1.3.1 (Debian trixie): Schaltsekunden kommen aus leap-seconds.list.

    trixie liefert „right/UTC“ nur noch im Paket tzdata-legacy. Ein gespeichertes
    LEAPSECTZ=right/UTC (bis 1.3.0 der Standard) würde ins Leere zeigen.
    """
    stored = data.get("values")
    if not isinstance(stored, dict) or "leapsectz" not in stored:
        return []
    value = str(stored.get("leapsectz") or "").strip()
    if value not in ("", "right/UTC"):
        return []
    del stored["leapsectz"]
    if not value:
        return []
    return [_note(
        "3-leapsectz", 3, "Schaltsekunden: jetzt über die Liste",
        "Bisher hat chrony bevorstehende Schaltsekunden aus der Zeitzone „right/UTC“ gelesen. "
        "Seit 1.3.1 basiert das Image auf Debian 13 „trixie“, und dort gibt es diese Zone nicht "
        "mehr. ntp-gui nutzt stattdessen die offizielle Schaltsekunden-Liste "
        f"({LEAPSECLIST_DEFAULT}). Du musst nichts tun – das Ergebnis ist dasselbe.",
        ["leapsectz", "leapseclist"])]


def _migrate_3_4(data: dict) -> list[dict]:
    """1.5.2: Die automatische GPS-Kalibrierung ist standardmäßig an („auto“ statt „suggest“).

    Daten ändern sich nicht: Wer „vorschlagen“ oder „aus“ ausdrücklich gespeichert hat (oder
    GPS_AUTOCAL setzt), behält es – der Standard gilt nur, wo nichts gespeichert ist. Für diese
    Nutzer mit GPS nur ein Hinweis, damit die erste automatische Änderung nicht überrascht.
    """
    stored = data.get("values")
    if not isinstance(stored, dict) or "gps_autocal" in stored or "GPS_AUTOCAL" in os.environ:
        return []
    gps = stored.get("gps_enable", os.environ.get("GPS_ENABLE", ""))
    try:
        if not _as_bool(gps):
            return []
    except ValidationError:
        return []
    text = ("Die automatische GPS-Kalibrierung steht jetzt standardmäßig auf „automatisch“ (vorher "
            "„vorschlagen“). ntp-gui misst die Verspätung deines Empfängers gegen die Netzwerkquellen und "
            "stellt den Offset selbst nach – nie während einer GNSS-Störung, jede Änderung steht im "
            "Ereignisprotokoll und lässt sich auf der GPS-Seite zurücknehmen. Du musst nichts tun. Lieber "
            "selbst entscheiden: System → Einstellungen → GPS → „Automatische Kalibrierung“ auf „vorschlagen“.")
    # Ein bewusst gesetzter Offset (z. B. gegen ein asymmetrisches Netz) – ausdrücklich nennen. GPS_OFFSET=0.0
    # aus den Compose-Vorlagen ist keine eigene Wahl.
    keys = ["gps_autocal"]
    env_offset = _offset_value(os.environ.get("GPS_OFFSET"))
    if env_offset:
        text += (f" Achtung: Du setzt GPS_OFFSET={os.environ['GPS_OFFSET'].strip()} in der Compose-Datei. Ändert die "
                 "Automatik den Offset, gilt der Wert aus der Oberfläche, und GPS_OFFSET wirkt nicht mehr. Hast du "
                 "den Wert bewusst gewählt, stell die Kalibrierung auf „vorschlagen“.")
        keys.append("gps_offset")
    elif _offset_value(stored.get("gps_offset")):
        text += (f" Dein gespeicherter Offset ({numfmt.number(_offset_value(stored.get('gps_offset')), 6, group=False)} s) ist der Ausgangspunkt; die Automatik "
                 "verstellt ihn nur, wenn die Messung deutlich etwas anderes zeigt. Hast du ihn bewusst anders "
                 "gewählt (z. B. wegen eines asymmetrischen Netzes), stell die Kalibrierung auf „vorschlagen“.")
        keys.append("gps_offset")
    return [_note("4-gps-autocal", 4, "GPS-Kalibrierung: jetzt automatisch", text, keys)]


def _offset_value(value: Any) -> float:
    """Ein gesetzter GPS-Offset als Zahl (0.0, wenn leer, 0 oder ungültig)."""
    try:
        number = float(str(value).strip()) if value not in (None, "") else 0.0
    except ValueError:
        return 0.0
    return number if math.isfinite(number) else 0.0


MIGRATIONS: dict[int, Callable[[dict], list[dict]]] = {
    2: _migrate_1_2,
    3: _migrate_2_3,
    4: _migrate_3_4,
}


def migrate_data(data: dict) -> tuple[dict, list[dict]]:
    """Bringt Dateiinhalt (oder einen Export) auf SCHEMA_VERSION. Gibt (Daten, neue Hinweise)."""
    data = json.loads(json.dumps(data))  # tiefe Kopie, nur JSON-Typen
    current = _schema_of(data)
    notes: list[dict] = []
    if current > SCHEMA_VERSION:
        # Datei einer neueren Version (Downgrade): nicht anfassen, nur lesen.
        return data, notes
    for target in range(current + 1, SCHEMA_VERSION + 1):
        step = MIGRATIONS.get(target)
        if step is not None:
            notes += step(data)
        data["schema"] = target
    data["schema"] = max(current, SCHEMA_VERSION)
    if notes and "values" in data:
        stored = [n for n in data.get("migration_notes", []) if isinstance(n, dict)]
        data["migration_notes"] = (stored + notes)[-MAX_NOTES:]
    return data, notes


def migrate_import(exported: dict) -> tuple[dict, list[str]]:
    """Für /api/settings/import: Werte eines (auch älteren) Exports migrieren.

    Gibt (Werte, Hinweistexte) zurück. Ein Export ohne "schema" stammt aus 1.2.x.
    """
    if not isinstance(exported, dict) or not isinstance(exported.get("values"), dict):
        raise ValidationError("Datei enthält keine Einstellungen")
    if _schema_of(exported) > SCHEMA_VERSION:
        raise ValidationError("Die Datei stammt aus einer neueren Version von ntp-gui – "
                              "bitte zuerst aktualisieren")
    data, notes = migrate_data({"schema": exported.get("schema", 1),
                                "values": exported["values"]})
    return data["values"], [n["text"] for n in notes]


def schema_version() -> int:
    """Schema der gespeicherten Datei (SCHEMA_VERSION, wenn es noch keine gibt)."""
    with _LOCK:
        data = _load_file()
    return _schema_of(data) if data else SCHEMA_VERSION


def migration_notes(include_seen: bool = True) -> list[dict]:
    """Hinweise „Was sich beim Update geändert hat“, neueste zuletzt."""
    with _LOCK:
        notes = _load_file().get("migration_notes", [])
    return [dict(n) for n in notes if isinstance(n, dict)
            and (include_seen or not n.get("seen"))]


def ack_migration_notes() -> int:
    """Markiert alle Hinweise als gelesen. Gibt die Zahl neu markierter zurück."""
    with _LOCK:
        data = dict(_load_file())
        notes = [dict(n) for n in data.get("migration_notes", []) if isinstance(n, dict)]
        fresh = [n for n in notes if not n.get("seen")]
        if not fresh:
            return 0
        for note in notes:
            note["seen"] = True
        data["migration_notes"] = notes
        _write_file(data)
    return len(fresh)
