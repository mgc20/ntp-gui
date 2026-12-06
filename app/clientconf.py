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

MAX_SERVERS = 8
MAX_QUERY = 2048
POLL_MIN, POLL_MAX = 4, 10       # 2^4 = 16 s (Untergrenze von timesyncd) … 2^10 = 17 min
NTS_DEFAULT_PORT = 4460
NTP_DEFAULT_PORT = 123
FORMATS = ("chrony", "timesyncd", "windows", "cloudinit", "ansible", "dhcp")

CHRONY_PATH = "/etc/chrony/sources.d/ntp-gui.sources"
TIMESYNCD_PATH = "/etc/systemd/timesyncd.conf.d/ntp-gui.conf"
REG_KEY_PARAMS = r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\W32Time\Parameters"
REG_KEY_CLIENT = r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\W32Time\TimeProviders\NtpClient"
GPO_PATH = ("Computerkonfiguration\\Administrative Vorlagen\\System\\Windows-Zeitdienst\\Zeitanbieter, "
            "„Windows-NTP-Client konfigurieren“ (NtpServer, Type = NTP, SpecialPollInterval) und "
            "„Windows-NTP-Client aktivieren“")

# Ein Label nach RFC 1123: 1–63 Zeichen, Buchstabe/Ziffer am Anfang und Ende. Feste Obergrenzen, keine
# verschachtelten Wiederholungen – kein Rückverfolgungs-Risiko (ReDoS).
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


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
        raise ConfigError("Notfall-Quelle: Text erwartet.")
    fallback = clean_host(fb_raw, "Notfall-Quelle") if isinstance(fb_raw, str) and fb_raw.strip() else None
    if fallback and (fallback in servers or fallback == shared):
        raise ConfigError("Notfall-Quelle: muss sich von den Servern unterscheiden.")
    nts = parse_bool(query.get("nts"), "nts")
    if nts and not nts_available:
        raise ConfigError("NTS ist auf dieser Instanz nicht aktiv – erst unter System → Einstellungen → Quellen (Abschnitt NTS) den "
                          "NTS-Server einschalten.")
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


def _nts_ip_note(params: dict) -> list[str]:
    if params.get("nts") and any(is_ip(h) for h in _ours(params)):
        return ["NTS prüft das Zertifikat gegen den Servernamen – mit einer IP-Adresse klappt das nur, wenn sie im "
                "Zertifikat steht. Besser den Namen aus dem Zertifikat eintragen."]
    return []


# ---------------------------------------------------------------------------
# Formate
# ---------------------------------------------------------------------------

def chrony_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT, nts_port: int = NTS_DEFAULT_PORT) -> dict:
    lines = ["# ntp-gui als Zeitquelle (Client-Konfigurator)", *_chrony_lines(params, ntp_port, nts_port)]
    code = "\n".join(lines) + "\n"
    notes = ["chrony liest das Verzeichnis nur mit „sourcedir /etc/chrony/sources.d“ in chrony.conf (Debian und "
             "Ubuntu haben das schon). Sonst die Zeile ergänzen und chrony einmal neu starten.",
             "Andere server-/pool-Zeilen in chrony.conf bleiben aktiv – wer nur ntp-gui will, kommentiert sie aus."]
    if params.get("fallback"):
        notes.append("Die eigenen Server tragen „prefer“: Die Notfall-Quelle zählt nur, wenn keiner von ihnen "
                     "brauchbar ist.")
    if params.get("nts"):
        notes.append("Ist das Zertifikat selbst signiert, braucht der Client es als vertrauenswürdige CA: "
                     "„ntstrustedcerts /etc/chrony/ntp-gui-ca.crt“ in chrony.conf.")
    notes += _nts_ip_note(params)
    return _entry("chrony", "Linux mit chrony",
                  [_block("Drop-in für chrony", code, CHRONY_PATH, "ntp-gui.sources")],
                  "sudo chronyc reload sources", "chronyc sources" + (" && chronyc -N authdata" if params.get("nts")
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
    notes = ["Das Verzeichnis gibt es eventuell noch nicht: „sudo mkdir -p /etc/systemd/timesyncd.conf.d“."]
    if params.get("fallback"):
        notes.append("Die Notfall-Quelle steht als letzter Eintrag in NTP=: timesyncd fragt die Server der Reihe "
                     "nach und wechselt zum nächsten, wenn einer nicht antwortet. Einen festen Vorrang kennt "
                     "timesyncd nicht – FallbackNTP= greift nur, wenn gar kein Server eingetragen ist.")
    if params.get("nts"):
        notes.append("systemd-timesyncd kann kein NTS – die Zeilen gelten ohne NTS. Für NTS chrony nutzen.")
    if ntp_port != NTP_DEFAULT_PORT:
        notes.append(f"systemd-timesyncd fragt immer Port 123 – ntp-gui lauscht auf {ntp_port}.")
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
             "Die .reg-Datei per Doppelklick oder „reg import ntp-gui.reg“ einspielen, danach "
             "„w32tm /config /update“ und „w32tm /resync /force“.",
             f"Für viele Rechner im Active Directory per Gruppenrichtlinie: {GPO_PATH}.",
             "Domänenmitglieder holen ihre Zeit sonst vom Domänencontroller (Typ NT5DS) – dort ntp-gui eintragen "
             "oder die Richtlinie nutzen."]
    if params.get("nts"):
        notes.append("Windows kann kein NTS – die Einträge gelten ohne NTS.")
    if ntp_port != NTP_DEFAULT_PORT:
        notes.append(f"Windows fragt immer Port 123 – ntp-gui lauscht auf {ntp_port}.")
    return _entry("windows", "Windows (w32time)",
                  [_block("Einzelrechner (Eingabeaufforderung als Administrator)", "\n".join(cmds) + "\n",
                          None, "ntp-gui.cmd", "bat", crlf=True),
                   _block("Registry-Datei", reg_code, None, "ntp-gui.reg", "reg", crlf=True)],
                  None, "w32tm /query /status && w32tm /query /peers", notes)


def cloudinit_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT, nts_port: int = NTS_DEFAULT_PORT) -> dict:
    servers = [h for h in _ours(params) if not (params.get("shared") == h and not is_ip(h))]
    pools = [params["shared"]] if params.get("shared") and not is_ip(params["shared"]) else []
    lines = ["#cloud-config", "ntp:", "  enabled: true", "  ntp_client: chrony"]
    if pools:
        lines.append("  pools:")
        lines += [f"    - {_yaml_str(h)}" for h in pools]
    if servers:
        lines.append("  servers:")
        lines += [f"    - {_yaml_str(h)}" for h in servers]
    notes = ["Der ntp:-Block wirkt beim ersten Start einer neuen Maschine und ersetzt dort die Zeitquellen."]
    if params.get("nts"):
        drop = chrony_conf(params, ntp_port, nts_port)["blocks"][0]["code"]
        lines = [line for line in lines if line != "ntp:" and not line.startswith("  ")]
        lines += ["ntp:", "  enabled: false", "write_files:", f"  - path: {CHRONY_PATH}",
                  "    permissions: \"0644\"", "    content: |"]
        lines += [f"      {line}" for line in drop.rstrip("\n").split("\n")]
        lines += ["runcmd:", "  - [chronyc, reload, sources]"]
        notes = ["Der ntp:-Block von cloud-init kennt kein NTS – deshalb legt write_files das chrony-Drop-in ab "
                 "(chrony muss im Image sein)."]
    if params.get("fallback") and not params.get("nts"):
        notes.append("Die Notfall-Quelle fehlt hier absichtlich: der ntp:-Block kennt keinen Vorrang. Nach dem "
                     "Start das chrony-Drop-in nutzen, wenn eine gebraucht wird.")
    if ntp_port != NTP_DEFAULT_PORT and not params.get("nts"):
        notes.append(f"Der ntp:-Block kennt keinen Port – die Geräte fragen Port 123, ntp-gui lauscht auf "
                     f"{ntp_port}. Dafür das chrony-Drop-in nutzen.")
    if params.get("poll") is not None and not params.get("nts"):
        notes.append("Das Poll-Intervall kann der ntp:-Block nicht setzen – dafür das chrony-Drop-in nutzen.")
    return _entry("cloudinit", "cloud-init",
                  [_block("user-data", "\n".join(lines) + "\n", None, "user-data.yaml", "yaml")],
                  None, "cloud-init status --long && chronyc sources", notes)


def ansible_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT, nts_port: int = NTS_DEFAULT_PORT) -> dict:
    drop = chrony_conf(params, ntp_port, nts_port)["blocks"][0]["code"]
    lines = ["- name: ntp-gui als Zeitquelle", "  hosts: all", "  become: true", "  tasks:",
             "    - name: chrony-Drop-in für ntp-gui",
             "      ansible.builtin.copy:",
             f"        dest: {CHRONY_PATH}",
             "        owner: root", "        group: root", "        mode: \"0644\"",
             "        content: |"]
    lines += [f"          {line}" for line in drop.rstrip("\n").split("\n")]
    lines += ["      notify: chrony Quellen neu laden", "  handlers:", "    - name: chrony Quellen neu laden",
              "      ansible.builtin.command: chronyc reload sources",
              "      changed_when: true"]
    notes = ["Setzt chrony und „sourcedir /etc/chrony/sources.d“ voraus (Debian/Ubuntu); für andere Systeme "
             "zuerst chrony installieren und die Zeile ergänzen."]
    return _entry("ansible", "Ansible",
                  [_block("Playbook", "\n".join(lines) + "\n", None, "ntp-gui.yml", "yaml")],
                  "ansible-playbook ntp-gui.yml", "ansible all -b -m ansible.builtin.command -a \"chronyc sources\"",
                  notes)


def dhcp_conf(params: dict, ntp_port: int = NTP_DEFAULT_PORT) -> dict:
    hosts = _ours(params)
    v4 = [h for h in hosts if is_ip(h) and ipaddress.ip_address(h).version == 4]
    v6 = [h for h in hosts if is_ip(h) and ipaddress.ip_address(h).version == 6]
    names = [h for h in hosts if not is_ip(h)]
    notes = ["DHCP verteilt nur Adressen: Option 42 (IPv4) und DHCPv6 Option 56 bzw. 31. Ob ein Gerät sie "
             "nutzt, entscheidet das Gerät – viele Linux-Clients, Windows dagegen nicht."]
    if names:
        notes.append("Ohne Namen: " + ", ".join(names) + " – DHCP-Optionen für NTP tragen nur IP-Adressen.")
    if params.get("fallback"):
        notes.append("Die Notfall-Quelle steht nicht im DHCP – die Liste gilt für alle Geräte gleich.")
    if ntp_port != NTP_DEFAULT_PORT:
        notes.append(f"DHCP verteilt keinen Port – die Geräte fragen Port 123, ntp-gui lauscht auf {ntp_port}.")
    blocks = []
    if not v4 and not v6:
        notes.insert(0, "Keine IP-Adresse unter den Servern – für DHCP mindestens eine IP eintragen.")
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
        notes.append("Kea DHCPv6: sntp-servers ist Option 31. Neuere Kea-Versionen kennen auch Option 56 "
                     "(ntp-server mit der Unteroption ntp-server-address) – siehe Kea-Handbuch.")
    notes.append("Kea: die option-data-Liste in den vorhandenen Abschnitt Dhcp4/Dhcp6 (oder ein Subnetz) "
                 "übernehmen, nicht die Datei ersetzen.")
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
    notes.append("Prüfen: nur die Zeile des DHCP-Servers ausführen, der hier läuft.")
    return _entry("dhcp", "DHCP", blocks, None, check, notes)


def generate(params: dict, ntp_port: int = NTP_DEFAULT_PORT, nts_port: int = NTS_DEFAULT_PORT,
             only: str | None = None) -> list[dict]:
    """Alle Formate (oder nur eines) zu geprüften Parametern."""
    if not _ours(params):
        return []
    makers = {
        "chrony": lambda: chrony_conf(params, ntp_port, nts_port),
        "timesyncd": lambda: timesyncd_conf(params, ntp_port),
        "windows": lambda: windows_conf(params, ntp_port),
        "cloudinit": lambda: cloudinit_conf(params, ntp_port, nts_port),
        "ansible": lambda: ansible_conf(params, ntp_port, nts_port),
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
    return present(cfg.get("nts_server_cert"), "server.crt") and present(cfg.get("nts_server_key"), "server.key")


def peer_hosts(peer_list: list[dict]) -> list[dict]:
    """Weitere eigene Instanzen aus dem Verbund: Name und Rechner aus der Dashboard-Adresse (ohne Schlüssel)."""
    out = []
    for peer in peer_list or []:
        try:
            host = urlsplit(str(peer.get("url") or "")).hostname or ""
            host = clean_host(host)
        except (ConfigError, ValueError):
            continue
        name = "".join(ch for ch in str(peer.get("name") or "") if ch.isprintable())[:64]
        if all(item["host"] != host for item in out):
            out.append({"name": name, "host": host})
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
    name = cfg.get("nts_server_name") or ""
    try:
        name = clean_host(name) if name else ""
    except ConfigError:
        name = ""
    return {
        "params": params,
        "formats": generate(params, ntp_port, nts_port, only),
        "format_ids": list(FORMATS),
        "peers": peer_hosts(peer_list or []),
        "nts": {"available": available, "name": name, "port": nts_port},
        "ntp_port": ntp_port,
        "limits": {"servers": MAX_SERVERS, "poll_min": POLL_MIN, "poll_max": POLL_MAX},
    }
