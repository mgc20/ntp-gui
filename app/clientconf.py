"""Client-Konfigurator (1.16, „Im eigenen Netz“): fertige Einstellungen für Geräte, die ntp-gui als Zeit nutzen.

Reine Funktionen Parameter → Text, ohne Netzverbindung und ohne Namensauflösung. Formate:

* chrony – Drop-in /etc/chrony/sources.d/ntp-gui.sources (danach ``chronyc reload sources``)
* systemd-timesyncd – /etc/systemd/timesyncd.conf.d/ntp-gui.conf
* Windows – w32tm-Befehle für Einzelrechner, .reg-Datei und der Pfad der Gruppenrichtlinie
* cloud-init – ``ntp:``-Block (mit NTS zusätzlich das chrony-Drop-in per write_files)
* Ansible – Task mit dem chrony-Drop-in und Handler „reload sources“
* DHCP – dnsmasq (Option 42, DHCPv6 Option 56), ISC dhcpd (ntp-servers, dhcp6.sntp-servers), Kea (JSON)

Keine Befehlszeilen für Netzgeräte (Router, Switches). Jede Ausgabe hat eine Prüfzeile (check).

Eingaben werden streng geprüft, bevor sie in Dateien, Registry, YAML oder JSON landen: nur IPv4/IPv6-Adressen
und Hostnamen nach RFC 1123 (Buchstaben, Ziffern, Bindestrich, Punkt; höchstens 253 Zeichen). Damit sind
Zeilenumbrüche, Steuerzeichen, Anführungszeichen, Leerzeichen, ``;``, ``$`` und Klammern ausgeschlossen – ein
Wert kann weder eine neue Zeile noch eine neue Option, einen neuen Registry-Wert oder einen neuen YAML-/JSON-
Schlüssel beginnen. Zusätzlich escapen die Ausgaben trotzdem nach ihrem Format (Tiefenverteidigung).
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
from typing import Any
from urllib.parse import urlsplit

import settings

MAX_SERVERS = 8
MAX_QUERY = 2048
POLL_MIN, POLL_MAX = 4, 10       # 2^4 = 16 s (Untergrenze von timesyncd) … 2^10 = 17 min
NTS_DEFAULT_PORT = 4460
NTP_DEFAULT_PORT = 123
FORMATS = ("chrony", "timesyncd", "windows", "cloudinit", "ansible", "dhcp")

CHRONY_PATH = "/etc/chrony/sources.d/ntp-gui.sources"
# Eigene Zertifizierungsstelle: chronyd liest die Datei erst nach dem Abgeben der Root-Rechte, darum 0644.
# ntstrustedcerts gehört nach conf.d, in sources.d sind nur Quellen erlaubt.
CA_PATH = "/etc/chrony/ntp-gui-ca.crt"
CA_CONF_PATH = "/etc/chrony/conf.d/ntp-gui-nts.conf"
CA_CONF = f"# Zertifizierungsstelle von ntp-gui für NTS\nntstrustedcerts {CA_PATH}\n"
TIMESYNCD_PATH = "/etc/systemd/timesyncd.conf.d/ntp-gui.conf"
REG_KEY_PARAMS = r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\W32Time\Parameters"
REG_KEY_CLIENT = r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\W32Time\TimeProviders\NtpClient"
GPO_PATH = ("Computerkonfiguration\\Administrative Vorlagen\\System\\Windows-Zeitdienst\\Zeitanbieter, "
            "„Windows-NTP-Client konfigurieren“ (NtpServer, Type = NTP, SpecialPollInterval) und "
            "„Windows-NTP-Client aktivieren“")

# Ein Label nach RFC 1123: 1–63 Zeichen, Buchstabe/Ziffer am Anfang und Ende. Feste Obergrenzen, keine
# verschachtelten Wiederholungen – kein Rückverfolgungs-Risiko (ReDoS).
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


_PEM_CERT = re.compile(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]*?-----END CERTIFICATE-----")


class ConfigError(ValueError):
    """Ungültige Eingabe – Text für die Anzeige (API: 400, Code VALIDATION)."""


# ---------------------------------------------------------------------------
# Eingaben
# ---------------------------------------------------------------------------

def clean_host(value: Any, what: str = "Server") -> str:
    """IPv4-/IPv6-Adresse (normalisiert) oder Hostname nach RFC 1123 (klein geschrieben) – sonst ConfigError."""
    if not isinstance(value, str):
        raise ConfigError(f"{what}: Text erwartet.")
    text = value.strip()
    if not text:
        raise ConfigError(f"{what}: leer.")
    if len(text) > 253:
        raise ConfigError(f"{what}: höchstens 253 Zeichen.")
    if text.startswith("[") and text.endswith("]") and ":" in text:
        text = text[1:-1]
    if "%" in text:
        raise ConfigError(f"{what}: Adressen mit Zonenangabe (%) gehen nicht.")
    if ":" in text or text.replace(".", "").isdigit():
        try:
            addr = ipaddress.ip_address(text)
        except ValueError:
            raise ConfigError(f"{what}: „{_shown(text)}“ ist keine gültige IP-Adresse.") from None
        if addr.is_unspecified or addr.is_multicast:
            raise ConfigError(f"{what}: {addr} ist keine Adresse eines Zeitservers.")
        return str(addr)
    name = text[:-1] if text.endswith(".") else text
    labels = name.split(".")
    if not name or not all(_LABEL.fullmatch(label) for label in labels):
        raise ConfigError(f"{what}: „{_shown(text)}“ ist weder IP-Adresse noch Hostname "
                          "(erlaubt: Buchstaben, Ziffern, Bindestrich und Punkt).")
    if labels[-1].isdigit():
        raise ConfigError(f"{what}: „{_shown(text)}“ ist weder IP-Adresse noch Hostname.")
    return name.lower()


def _shown(text: str) -> str:
    """Eingabe für eine Fehlermeldung: nur druckbare ASCII-Zeichen, gekürzt."""
    safe = "".join(ch if 32 < ord(ch) < 127 else "?" for ch in text[:64])
    return safe + ("…" if len(text) > 64 else "")


def is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _split(value: Any) -> list[str]:
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    out: list[str] = []
    for item in items:
        if not isinstance(item, str):
            raise ConfigError("servers: Text erwartet.")
        out += [part for part in (p.strip() for p in item.split(",")) if part]
    return out


def parse_poll(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        poll = int(str(value).strip())
    except (TypeError, ValueError):
        raise ConfigError(f"poll: ganze Zahl von {POLL_MIN} bis {POLL_MAX} (2^poll Sekunden) oder leer.") from None
    if not POLL_MIN <= poll <= POLL_MAX:
        raise ConfigError(f"poll: ganze Zahl von {POLL_MIN} bis {POLL_MAX} (2^poll Sekunden) oder leer.")
    return poll


def parse_bool(value: Any, name: str) -> bool:
    text = "" if value is None else str(value).strip().lower()
    if text in ("", "0", "false", "nein", "no"):
        return False
    if text in ("1", "true", "ja", "yes"):
        return True
    raise ConfigError(f"{name}: 1 oder 0.")


def parse_params(query: dict, nts_available: bool = False) -> dict:
    """Abfrage (servers, shared, fallback, nts, poll) → geprüfte Parameter. Wirft ConfigError."""
    total = sum(len(str(v)) for v in query.values() if v is not None)
    if total > MAX_QUERY:
        raise ConfigError(f"Eingaben zu lang (höchstens {MAX_QUERY} Zeichen).")
    servers: list[str] = []
    for raw in _split(query.get("servers")):
        host = clean_host(raw)
        if host not in servers:
            servers.append(host)
    if len(servers) > MAX_SERVERS:
        raise ConfigError(f"Höchstens {MAX_SERVERS} Server.")
    shared_raw = query.get("shared")
    shared = clean_host(shared_raw, "Gemeinsame Adresse") if isinstance(shared_raw, str) and shared_raw.strip() else None
    if shared_raw is not None and not isinstance(shared_raw, str):
        raise ConfigError("Gemeinsame Adresse: Text erwartet.")
    if shared in servers:
        servers.remove(shared)
    fb_raw = query.get("fallback")
    if fb_raw is not None and not isinstance(fb_raw, str):
        raise ConfigError("Ersatzquelle: Text erwartet.")
    fallback = clean_host(fb_raw, "Ersatzquelle") if isinstance(fb_raw, str) and fb_raw.strip() else None
    if fallback and (fallback in servers or fallback == shared):
        raise ConfigError("Ersatzquelle: muss sich von den Servern unterscheiden.")
    nts = parse_bool(query.get("nts"), "nts")
    if nts and not nts_available:
        raise ConfigError("Der NTS-Server ist hier nicht aktiv. Schalte ihn zuerst ein: Einstellungen → Quellen, "
                          "Abschnitt NTS.")
    return {"servers": servers, "shared": shared, "fallback": fallback, "nts": nts,
            "poll": parse_poll(query.get("poll"))}


# ---------------------------------------------------------------------------
# Hilfen für die Formate
# ---------------------------------------------------------------------------

def _ours(params: dict) -> list[str]:
    """Alle ntp-gui-Adressen in Reihenfolge: gemeinsame Adresse zuerst, dann die einzelnen Server."""
    return ([params["shared"]] if params.get("shared") else []) + list(params.get("servers") or [])


def _yaml_str(value: str) -> str:
    """Doppelt gequoteter YAML-/JSON-kompatibler Skalar (json.dumps ist gültiges YAML)."""
    return json.dumps(value, ensure_ascii=True)


def reg_escape(value: str) -> str:
    """Zeichenkette für eine .reg-Datei: Backslash und Anführungszeichen escapen; Zeilenumbrüche gibt es nicht."""
    if any(ch in value for ch in "\r\n\x00"):
        raise ConfigError("Registry-Wert mit Zeilenumbruch.")
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _chrony_lines(params: dict, ntp_port: int, nts_port: int) -> list[str]:
    poll = params.get("poll")
    opts = ["iburst"]
    if poll is not None:
        opts += ["minpoll", str(poll), "maxpoll", str(poll)]
    if ntp_port != NTP_DEFAULT_PORT:
        opts += ["port", str(ntp_port)]
    if params.get("fallback"):
        opts.append("prefer")
    if params.get("nts"):
        opts.append("nts")
        if nts_port != NTS_DEFAULT_PORT:
            opts += ["ntsport", str(nts_port)]
    lines = []
    if params.get("shared"):
        kind = "server" if is_ip(params["shared"]) else "pool"
        lines.append(f"{kind} {params['shared']} " + " ".join(opts))
    for host in params.get("servers") or []:
        lines.append(f"server {host} " + " ".join(opts))
    if params.get("fallback"):
        kind = "server" if is_ip(params["fallback"]) else "pool"
        extra = " maxsources 2" if kind == "pool" else ""
        lines.append(f"{kind} {params['fallback']} iburst{extra}")
    return lines


def _block(title: str, code: str, path: str | None = None, filename: str | None = None,
           lang: str = "text", crlf: bool = False) -> dict:
    """crlf: beim Herunterladen Zeilenenden CRLF (Windows); angezeigt und kopiert wird mit LF."""
    return {"title": title, "code": code, "path": path, "filename": filename, "lang": lang, "crlf": crlf}


def _entry(fid: str, title: str, blocks: list[dict], apply: str | None, check: str, notes: list[str]) -> dict:
    return {"id": fid, "title": title, "blocks": blocks, "apply": apply, "check": check, "notes": notes}


def _nts_ip_note(params: dict, ca: str = "", name: str = "") -> list[str]:
    if ca and params.get("nts") and name:
        if any(h != name for h in _ours(params)):
            return [f"Das Zertifikat gilt nur für {name}. Trag genau diesen Namen als Server ein."]
        return []
    if params.get("nts") and any(is_ip(h) for h in _ours(params)):
        return ["NTS prüft das Zertifikat gegen den Servernamen. Mit einer IP-Adresse klappt das nur, wenn sie im "
                "Zertifikat steht. Trag besser den Namen aus dem Zertifikat ein."]
    return []


# ---------------------------------------------------------------------------
# Formate
# ---------------------------------------------------------------------------

def ca_certificate() -> str:
    """Zertifikat der eigenen Stelle für die Geräte (nur Zertifikatsblöcke); "" ohne Datei."""
    path = os.path.join(os.environ.get("NTPGUI_RUN_DIR", "/run/ntp-gui"), "ntp-gui-ca.crt")
    try:
        with open(path, encoding="ascii") as handle:
            text = handle.read(65536)
    except (OSError, UnicodeDecodeError):
        return ""
    return "".join(f"{block}\n" for block in _PEM_CERT.findall(text))


def chrony_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT, nts_port: int = NTS_DEFAULT_PORT,
                ca: str = "", name: str = "") -> dict:
    """ca: Zertifikat der eigenen Stelle, name: der Name, für den sie gilt – nur bei NTS von Belang."""
    ca = ca if params.get("nts") else ""
    lines = ["# ntp-gui als Zeitquelle (Client-Konfigurator)", *_chrony_lines(params, ntp_port, nts_port)]
    code = "\n".join(lines) + "\n"
    notes = ["In chrony.conf muss die Zeile „sourcedir /etc/chrony/sources.d“ stehen. Bei Debian und "
             "Ubuntu ist sie schon da. Sonst ergänze sie und starte chrony neu.",
             "Andere server-/pool-Zeilen in chrony.conf bleiben aktiv. Willst du nur ntp-gui, kommentiere sie aus."]
    if params.get("fallback"):
        notes.append("Deine Server haben Vorrang („prefer“). Die Ersatzquelle zählt nur, wenn keiner von ihnen "
                     "brauchbar ist.")
    if ca:
        notes.append("In chrony.conf muss auch „confdir /etc/chrony/conf.d“ stehen. Fehlt sie, trag die Zeile "
                     "„ntstrustedcerts“ dort direkt ein. Bei Fedora und RHEL heißt der Dienst chronyd.")
        notes.append("Leg die Datei der Zertifizierungsstelle nur hier ab, nicht im System oder im Browser.")
    elif params.get("nts"):
        notes.append("Bei einem selbst signierten Zertifikat trag beim Client in chrony.conf ein: "
                     "„ntstrustedcerts /etc/chrony/ntp-gui-ca.crt“.")
    notes += _nts_ip_note(params, ca, name)
    blocks = [_block("Drop-in für chrony", code, CHRONY_PATH, "ntp-gui.sources")]
    if ca:
        blocks += [_block("Zertifizierungsstelle (Rechte 0644)", ca, CA_PATH, "ntp-gui-ca.crt"),
                   _block("Vertrauen für NTS", CA_CONF, CA_CONF_PATH, "ntp-gui-nts.conf")]
    return _entry("chrony", "Linux mit chrony", blocks,
                  "sudo systemctl restart chrony" if ca else "sudo chronyc reload sources", "chronyc sources" + (" && chronyc -N authdata" if params.get("nts")
                                                                      else ""), notes)


def timesyncd_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT) -> dict:
    # Die Notfall-Quelle steht als letzter Eintrag in NTP=: FallbackNTP= nutzt timesyncd nur, wenn gar kein
    # anderer Server bekannt ist – neben NTP= griffe sie also nie. Antwortet ein Server nicht, nimmt timesyncd
    # den nächsten der Liste.
    hosts = _ours(params) + ([params["fallback"]] if params.get("fallback") else [])
    lines = ["# ntp-gui als Zeitquelle (Client-Konfigurator)", "[Time]", "NTP=" + " ".join(hosts)]
    if params.get("poll") is not None:
        seconds = 2 ** params["poll"]
        lines += [f"PollIntervalMinSec={seconds}", f"PollIntervalMaxSec={seconds}"]
    code = "\n".join(lines) + "\n"
    notes = ["Fehlt das Verzeichnis, lege es an: „sudo mkdir -p /etc/systemd/timesyncd.conf.d“."]
    if params.get("fallback"):
        notes.append("Die Ersatzquelle steht als Letztes in NTP=. timesyncd wechselt zum nächsten Server, wenn "
                     "einer nicht antwortet. Einen festen Vorrang gibt es nicht. "
                     "FallbackNTP= wirkt nur, wenn gar kein Server eingetragen ist.")
    if params.get("nts"):
        notes.append("systemd-timesyncd kann kein NTS. Die Zeilen gelten ohne NTS, sonst nimm chrony.")
    if ntp_port != NTP_DEFAULT_PORT:
        notes.append(f"systemd-timesyncd fragt immer Port 123, ntp-gui lauscht aber auf {ntp_port}.")
    return _entry("timesyncd", "Linux mit systemd-timesyncd",
                  [_block("Drop-in für systemd-timesyncd", code, TIMESYNCD_PATH, "ntp-gui.conf", "ini")],
                  "sudo systemctl restart systemd-timesyncd", "timedatectl timesync-status", notes)


def _w32_peers(params: dict) -> str:
    # Flags: 0x8 = Client-Modus, 0x1 = SpecialPollInterval, 0x2 = nur als Ausweich (UseAsFallbackOnly).
    # 0x4 (SymmetricActive) bleibt aus: Client-Modus für alle Einträge.
    special = 0x1 if params.get("poll") is not None else 0
    peers = [f"{host},{hex(0x8 | special)}" for host in _ours(params)]
    if params.get("fallback"):
        peers.append(f"{params['fallback']},{hex(0x8 | 0x2 | special)}")
    return " ".join(peers)


def windows_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT) -> dict:
    peers = _w32_peers(params)
    cmds = []
    if params.get("poll") is not None:
        cmds.append(r"reg add HKLM\SYSTEM\CurrentControlSet\Services\W32Time\TimeProviders\NtpClient "
                    f"/v SpecialPollInterval /t REG_DWORD /d {2 ** params['poll']} /f")
    cmds += [f'w32tm /config /manualpeerlist:"{peers}" /syncfromflags:manual /update',
             "w32tm /resync /force"]
    reg = ["Windows Registry Editor Version 5.00", "",
           f"[{REG_KEY_PARAMS}]",
           '"Type"="NTP"',
           f'"NtpServer"="{reg_escape(peers)}"']
    if params.get("poll") is not None:
        reg += ["", f"[{REG_KEY_CLIENT}]", f'"SpecialPollInterval"=dword:{2 ** params["poll"]:08x}']
    reg_code = "\n".join(reg) + "\n"
    notes = ["Befehle in einer Eingabeaufforderung als Administrator ausführen.",
             "Öffne die .reg-Datei per Doppelklick oder mit „reg import ntp-gui.reg“. Führe danach "
             "„w32tm /config /update“ und „w32tm /resync /force“ aus.",
             f"Für viele Rechner im Active Directory per Gruppenrichtlinie: {GPO_PATH}.",
             "PCs in einer Domäne holen die Zeit vom Domänencontroller (NT5DS). Trag ntp-gui dort ein "
             "oder nutze die Richtlinie."]
    if params.get("nts"):
        notes.append("Windows kann kein NTS. Die Einträge gelten ohne NTS.")
    if ntp_port != NTP_DEFAULT_PORT:
        notes.append(f"Windows fragt immer Port 123 – ntp-gui lauscht auf {ntp_port}.")
    return _entry("windows", "Windows (w32time)",
                  [_block("Einzelrechner (Eingabeaufforderung als Administrator)", "\n".join(cmds) + "\n",
                          None, "ntp-gui.cmd", "bat", crlf=True),
                   _block("Registry-Datei", reg_code, None, "ntp-gui.reg", "reg", crlf=True)],
                  None, "w32tm /query /status && w32tm /query /peers", notes)


def _indent(text: str, width: int) -> list[str]:
    return [" " * width + line for line in text.rstrip("\n").split("\n")]


def cloudinit_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT, nts_port: int = NTS_DEFAULT_PORT,
                   ca: str = "", name: str = "") -> dict:
    servers = [h for h in _ours(params) if not (params.get("shared") == h and not is_ip(h))]
    pools = [params["shared"]] if params.get("shared") and not is_ip(params["shared"]) else []
    lines = ["#cloud-config", "ntp:", "  enabled: true", "  ntp_client: chrony"]
    if pools:
        lines.append("  pools:")
        lines += [f"    - {_yaml_str(h)}" for h in pools]
    if servers:
        lines.append("  servers:")
        lines += [f"    - {_yaml_str(h)}" for h in servers]
    notes = ["Der ntp:-Block wirkt nur beim ersten Start einer neuen Maschine und ersetzt dort die Zeitquellen."]
    if params.get("nts"):
        drop = chrony_conf(params, ntp_port, nts_port)["blocks"][0]["code"]
        lines = [line for line in lines if line != "ntp:" and not line.startswith("  ")]
        lines += ["ntp:", "  enabled: false", "write_files:", f"  - path: {CHRONY_PATH}",
                  "    permissions: \"0644\"", "    content: |"]
        lines += _indent(drop, 6)
        for path, text in ((CA_PATH, ca), (CA_CONF_PATH, CA_CONF)) if ca else ():
            lines += [f"  - path: {path}", "    permissions: \"0644\"", "    content: |", *_indent(text, 6)]
        lines += ["runcmd:", "  - [systemctl, restart, chrony]" if ca else "  - [chronyc, reload, sources]"]
        notes = ["Der ntp:-Block von cloud-init kann kein NTS. Deshalb legt write_files "
                 f"{'Dateien' if ca else 'eine Datei'} für chrony an. chrony muss im Image sein."]
        notes += _nts_ip_note(params, ca, name) if ca else []
    if params.get("fallback") and not params.get("nts"):
        notes.append("Ohne Ersatzquelle: Der ntp:-Block kennt keinen Vorrang. Brauchst du eine, "
                     "nimm nach dem Start das Format für chrony.")
    if ntp_port != NTP_DEFAULT_PORT and not params.get("nts"):
        notes.append(f"Der ntp:-Block kennt keinen Port. Die Geräte fragen Port 123, ntp-gui lauscht aber auf "
                     f"{ntp_port}. Nimm dafür das Format für chrony.")
    if params.get("poll") is not None and not params.get("nts"):
        notes.append("Der ntp:-Block kann kein Abfrageintervall setzen. Nimm dafür das Format für chrony.")
    return _entry("cloudinit", "cloud-init",
                  [_block("user-data", "\n".join(lines) + "\n", None, "user-data.yaml", "yaml")],
                  None, "cloud-init status --long && chronyc sources", notes)


def ansible_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT, nts_port: int = NTS_DEFAULT_PORT,
                 ca: str = "", name: str = "") -> dict:
    ca = ca if params.get("nts") else ""
    handler = "chrony neu starten" if ca else "chrony Quellen neu laden"
    drop = chrony_conf(params, ntp_port, nts_port)["blocks"][0]["code"]
    lines = ["- name: ntp-gui als Zeitquelle", "  hosts: all", "  become: true", "  tasks:",
             "    - name: chrony-Drop-in für ntp-gui",
             "      ansible.builtin.copy:",
             f"        dest: {CHRONY_PATH}",
             "        owner: root", "        group: root", "        mode: \"0644\"",
             "        content: |"]
    lines += [*_indent(drop, 10), f"      notify: {handler}"]
    for title, path, text in (("Zertifizierungsstelle von ntp-gui", CA_PATH, ca),
                              ("Vertrauen für NTS", CA_CONF_PATH, CA_CONF)) if ca else ():
        lines += [f"    - name: {title}", "      ansible.builtin.copy:", f"        dest: {path}",
                  "        owner: root", "        group: root", "        mode: \"0644\"", "        content: |",
                  *_indent(text, 10), f"      notify: {handler}"]
    lines += ["  handlers:", f"    - name: {handler}"]
    lines += (["      ansible.builtin.service:", "        name: chrony", "        state: restarted"] if ca else
              ["      ansible.builtin.command: chronyc reload sources", "      changed_when: true"])
    notes = ["Auf den Geräten muss chrony installiert sein und in chrony.conf die Zeile "
             "„sourcedir /etc/chrony/sources.d“ stehen (Standard bei Debian und Ubuntu)."]
    if ca:
        notes.append("Ebenso „confdir /etc/chrony/conf.d“. Bei Fedora und RHEL heißt der Dienst chronyd.")
        notes += _nts_ip_note(params, ca, name)
    return _entry("ansible", "Ansible",
                  [_block("Playbook", "\n".join(lines) + "\n", None, "ntp-gui.yml", "yaml")],
                  "ansible-playbook ntp-gui.yml", "ansible all -b -m ansible.builtin.command -a \"chronyc sources\"",
                  notes)


def dhcp_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT) -> dict:
    hosts = _ours(params)
    v4 = [h for h in hosts if is_ip(h) and ipaddress.ip_address(h).version == 4]
    v6 = [h for h in hosts if is_ip(h) and ipaddress.ip_address(h).version == 6]
    names = [h for h in hosts if not is_ip(h)]
    notes = ["DHCP verteilt nur Adressen: Option 42 (IPv4) und DHCPv6-Option 56 oder 31. Viele Linux-Geräte "
             "nutzen sie, Windows nicht."]
    if names:
        notes.append("Ohne Namen: " + ", ".join(names) + " – DHCP-Optionen für NTP tragen nur IP-Adressen.")
    if params.get("fallback"):
        notes.append("Die Ersatzquelle fehlt hier, weil DHCP keinen Vorrang kennt.")
    if ntp_port != NTP_DEFAULT_PORT:
        notes.append(f"DHCP verteilt keinen Port. Die Geräte fragen Port 123, ntp-gui lauscht aber auf {ntp_port}.")
    blocks = []
    if not v4 and not v6:
        notes.insert(0, "Trag mindestens eine IP-Adresse ein. DHCP kann keine Namen verteilen.")
        return _entry("dhcp", "DHCP", blocks, None, "", notes)
    dnsmasq = ["# ntp-gui per DHCP (dnsmasq, Pi-hole)"]
    if v4:
        dnsmasq.append("dhcp-option=option:ntp-server," + ",".join(v4))
    if v6:
        dnsmasq.append("dhcp-option=option6:ntp-server," + ",".join(f"[{h}]" for h in v6))
    blocks.append(_block("dnsmasq / Pi-hole", "\n".join(dnsmasq) + "\n", "/etc/dnsmasq.d/ntp-gui.conf",
                         "ntp-gui-dnsmasq.conf"))
    isc = []
    if v4:
        isc += ["# dhcpd.conf", "option ntp-servers " + ", ".join(v4) + ";"]
    if v6:
        isc += ["# dhcpd6.conf", "option dhcp6.sntp-servers " + ", ".join(v6) + ";"]
    blocks.append(_block("ISC dhcpd", "\n".join(isc) + "\n", None, "ntp-gui-dhcpd.conf"))
    if v4:
        kea4 = {"Dhcp4": {"option-data": [{"name": "ntp-servers", "data": ", ".join(v4)}]}}
        blocks.append(_block("Kea DHCPv4", json.dumps(kea4, indent=2) + "\n", None, "ntp-gui-kea-dhcp4.json",
                             "json"))
    if v6:
        kea6 = {"Dhcp6": {"option-data": [{"name": "sntp-servers", "data": ", ".join(v6)}]}}
        blocks.append(_block("Kea DHCPv6", json.dumps(kea6, indent=2) + "\n", None, "ntp-gui-kea-dhcp6.json",
                             "json"))
        notes.append("Kea DHCPv6: sntp-servers ist Option 31. Neuere Versionen kennen auch Option 56 "
                     "(ntp-server mit ntp-server-address), siehe Kea-Handbuch.")
    notes.append("Kea: Übernimm nur die option-data-Liste in den Abschnitt Dhcp4/Dhcp6 oder ein Subnetz. "
                 "Ersetze nicht die ganze Datei.")
    # Eine Zeile je erzeugtem Block – jede für sich ausführbar; nur die des genutzten DHCP-Servers zählt.
    check_lines = ["dnsmasq --test"]
    if v4:
        check_lines.append("dhcpd -t -cf /etc/dhcp/dhcpd.conf")
    if v6:
        check_lines.append("dhcpd -6 -t -cf /etc/dhcp/dhcpd6.conf")
    if v4:
        check_lines.append("kea-dhcp4 -t /etc/kea/kea-dhcp4.conf")
    if v6:
        check_lines.append("kea-dhcp6 -t /etc/kea/kea-dhcp6.conf")
    check = "\n".join(check_lines)
    notes.append("Führe nur die Zeile für deinen DHCP-Server aus.")
    return _entry("dhcp", "DHCP", blocks, None, check, notes)


def generate(params: dict, ntp_port: int = NTP_DEFAULT_PORT, nts_port: int = NTS_DEFAULT_PORT,
             only: str | None = None, ca: str = "", name: str = "") -> list[dict]:
    """Alle Formate (oder nur eines) zu geprüften Parametern."""
    if not _ours(params):
        return []
    makers = {
        "chrony": lambda: chrony_conf(params, ntp_port, nts_port, ca, name),
        "timesyncd": lambda: timesyncd_conf(params, ntp_port),
        "windows": lambda: windows_conf(params, ntp_port),
        "cloudinit": lambda: cloudinit_conf(params, ntp_port, nts_port, ca, name),
        "ansible": lambda: ansible_conf(params, ntp_port, nts_port, ca, name),
        "dhcp": lambda: dhcp_conf(params, ntp_port),
    }
    return [makers[fid]() for fid in FORMATS if only in (None, "", "all", fid)]


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def nts_available(cfg: dict) -> bool:
    """NTS-Server eingeschaltet und Zertifikat und Schlüssel vorhanden (Original oder Kopie des Supervisors)."""
    if not cfg.get("nts_server_enable"):
        return False
    copy_dir = os.environ.get("NTPGUI_NTS_CERT_DIR", "/var/lib/chrony/nts-certs")

    def present(path: Any, copy: str) -> bool:
        if not isinstance(path, str) or not path:
            return False
        try:
            os.stat(path)
        except PermissionError:
            return os.path.isfile(os.path.join(copy_dir, copy))
        except OSError:
            return False
        return os.path.isfile(path)
    source = settings.nts_cert_source(cfg)
    if source["source"] == "own":   # der Ordner der Stelle ist nur für root: Es zählen die Kopien für chronyd
        return all(os.path.isfile(os.path.join(copy_dir, copy)) for copy in ("server.crt", "server.key"))
    return present(source["cert"], "server.crt") and present(source["key"], "server.key")


def peer_hosts(peer_list: list[dict]) -> list[dict]:
    """Meine anderen Server: Name und Adresse (NTP-Adresse, sonst Rechner aus der Dashboard-Adresse) ohne Schlüssel.
    ntp: letzte NTP-Messung – ok, off (Uhr weicht stark ab) oder none. Die Oberfläche wählt nur „ok“ vor."""
    out = []
    for peer in peer_list or []:
        try:
            host = str(peer.get("ntp_address") or "") or urlsplit(str(peer.get("url") or "")).hostname or ""
            host = clean_host(host)
        except (ConfigError, ValueError):
            continue
        name = "".join(ch for ch in str(peer.get("name") or "") if ch.isprintable())[:64]
        if all(item["host"] != host for item in out):
            state = peer.get("ntp")
            out.append({"name": name, "host": host, "ntp": state if state in ("ok", "off") else "none"})
    return out


def _int(value: Any, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if 1 <= number <= 65535 else default


def api_payload(query: dict, cfg: dict, peer_list: list[dict] | None = None) -> dict:
    """GET /api/clients/config – wirft ConfigError bei ungültigen Eingaben."""
    available = nts_available(cfg)
    only = query.get("format")
    if only not in (None, "", "all") and only not in FORMATS:
        raise ConfigError("format: " + ", ".join(FORMATS) + " oder all.")
    params = parse_params(query, available)
    ntp_port = _int(cfg.get("ntp_port"), NTP_DEFAULT_PORT)
    nts_port = _int(cfg.get("nts_server_port"), NTS_DEFAULT_PORT)
    name, changed = cfg.get("nts_server_name") or "", False
    own_ca = settings.nts_cert_source(cfg)["source"] == "own"
    if own_ca:   # gültig ist der Name im Zertifikat, auch wenn die Einstellung schon anders lautet
        import chrony
        own = chrony.nts_own_status(cfg)
        name, changed = own["name"] or name, own["state"] == "name_changed"
    try:
        name = clean_host(name) if name else ""
    except ConfigError:
        name = ""
    formats = generate(params, ntp_port, nts_port, only, ca_certificate() if own_ca else "", name)
    if changed and params.get("nts"):
        for entry in formats:
            if entry["id"] in ("chrony", "cloudinit", "ansible"):
                entry["notes"].insert(0, f"Der Name hat sich geändert, das Zertifikat gilt noch für {name}. Stell es "
                                         "zuerst neu aus. Danach brauchen die Geräte die neue Datei.")
    return {
        "params": params,
        "formats": formats,
        "format_ids": list(FORMATS),
        "peers": peer_hosts(peer_list or []),
        "nts": {"available": available, "name": name, "port": nts_port, "own_ca": own_ca},
        "ntp_port": ntp_port,
        "limits": {"servers": MAX_SERVERS, "poll_min": POLL_MIN, "poll_max": POLL_MAX},
    }
