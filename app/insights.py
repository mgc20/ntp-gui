"""Hinweise im Klartext: was gerade los ist und was man tun kann.

Jeder Hinweis: level (ok|info|warn|crit), title, text, optional action
(Seite im Dashboard, auf die verlinkt wird). Die Regeln arbeiten nur auf den
Daten, die /api/status ohnehin liefert – dadurch sind sie leicht testbar.
"""

from __future__ import annotations

from typing import Any

import certwatch
import diskwatch
import numfmt
import sharedtime


def _ms(seconds: float | None) -> str:
    """Messwert in Sekunden mit Einheit, deutsch („1,4 ms“, „−250 µs“) – wie fmtSeconds im Dashboard."""
    return numfmt.seconds(seconds, 2, empty="?")


# 1.13: 21 statt 14 Tage – ACME-Clients erneuern bei etwa 30 Tagen Restlaufzeit; drei Wochen vor Ablauf ist
# also schon über eine Woche lang etwas schiefgegangen. Bei kurzer Laufzeit gilt die Schwelle aus
# chrony.nts_server_status (warn_days), damit die planmäßige Erneuerung nicht als Warnung erscheint.
NTS_CERT_WARN_DAYS = certwatch.WARN_DAYS


# Eigene Stelle (ntsca.py): Zustand statt „lege Dateien ab“.
_OWN_NTS_TEXT = {
    "no_volume": "Ohne Volume ginge das Zertifikat beim nächsten Update verloren. Häng /var/lib/chrony als Volume ein.",
    "ca_untrusted": "Der gespeicherte Schlüssel war nicht mehr geschützt. Stell das Zertifikat neu aus.",
    "ca_broken": "Die gespeicherte Stelle ist beschädigt. Stell das Zertifikat neu aus.",
    "ca_missing": "Die gespeicherte Stelle fehlt. Stell das Zertifikat neu aus.",
    "too_often": "Heute schon zweimal ausgestellt. Prüf die Uhr des Servers. Morgen geht es weiter.",
    "clock_unsynced": "Die Uhr ist noch nicht gestellt. Versuch es später noch einmal."}
_OWN_NTS_FAILED = "Die Erneuerung läuft nicht. Starte den Container neu und sieh ins Protokoll."


def _own_nts(nts: dict[str, Any], add) -> None:
    state, reason, has_cert = nts.get("own_state"), nts.get("own_reason"), nts.get("cert_exists")
    if state == "error":
        add("warn", "Eigenes NTS-Zertifikat: Fehler", _OWN_NTS_TEXT.get(reason, _OWN_NTS_FAILED), "nts_server_files")
    elif state == "name_changed":
        add("warn", "NTS-Zertifikat passt nicht zum Namen",
            "Der Name des Servers hat sich geändert, das Zertifikat gilt noch für den alten. Stell es neu aus und "
            "verteil die neue Datei an deine Geräte.", "nts_name_mismatch")
    elif state == "name_missing":
        add("warn", "NTS-Server ohne Namen",
            "Für ein eigenes Zertifikat braucht der Server einen Namen. Trag ihn in den Einstellungen ein.",
            "nts_no_name")
    elif state == "waiting_clock" and reason == "no_source" and not has_cert:
        add("warn", "NTS wartet auf die Uhrzeit",
            "chrony hat keine Zeitquelle. Ohne sie gibt es kein Zertifikat.", "nts_server_files")
    elif not has_cert:
        add("info", "NTS-Zertifikat noch nicht da",
            "ntp-gui stellt es aus, sobald die Uhr gestellt ist. Du musst nichts tun.", "nts_server_files")


def nts_server_insights(nts: dict[str, Any]) -> list[dict[str, Any]]:
    """Eigener NTS-Server: fehlende/unlesbare Dateien und ablaufendes Zertifikat."""
    if not nts.get("enabled"):
        return []
    out: list[dict[str, Any]] = []

    def add(level, title, text, key):
        out.append({"level": level, "title": title, "text": text, "action": "settings", "key": key})

    missing = [path for path, ok in ((nts.get("cert"), nts.get("cert_exists")),
                                     (nts.get("key"), nts.get("key_exists"))) if not ok]
    unreadable = [path for path, exists, ok in (
        (nts.get("cert"), nts.get("cert_exists"), nts.get("cert_readable")),
        (nts.get("key"), nts.get("key_exists"), nts.get("key_readable", True))) if exists and not ok]
    own = nts.get("source") == "own"
    custom = nts.get("source") == "custom"   # eigene chrony.conf: Was sie benutzt, weiß ntp-gui nicht
    if nts.get("cert_pending"):
        add("warn", "Neues NTS-Zertifikat wartet",
            "Neues Zertifikat noch nicht aktiv. Starte den Container neu.", "nts_cert_pending")
    if own:
        _own_nts(nts, add)
    elif custom:
        pass
    elif missing:
        add("warn", "NTS-Server ohne Zertifikat",
            f"Der NTS-Server ist eingeschaltet, aber {' und '.join(p or '(kein Pfad)' for p in missing)} "
            f"{'fehlen' if len(missing) > 1 else 'fehlt'}. Deshalb gibt es kein NTS, normales NTP läuft weiter. "
            "Leg Zertifikat und Schlüssel nach /config oder ändere die Pfade in den Einstellungen.",
            "nts_server_files")
    elif unreadable:
        add("warn", "NTS-Zertifikat nicht lesbar",
            f"{' und '.join(unreadable)} "
            f"{'existieren, lassen sich' if len(unreadable) > 1 else 'existiert, lässt sich'} "
            "aber nicht lesen. Meist stimmen die Dateirechte nicht. Gib dem Container Leserechte, "
            "z. B. mit chmod 640 und passender Gruppe.", "nts_server_files")
    name = nts.get("name") or ""
    if own or custom:
        pass   # eigene Stelle: Der Name steht schon im Zustand
    elif name and nts.get("name_matches_cert") is False:
        cert_names = ", ".join(nts.get("names") or []) or "keine"
        add("warn", "Zertifikat passt nicht zum Namen",
            f"Zertifikat passt nicht zum Namen {name}: Es gilt nur für {cert_names}. Clients, die "
            f"„{name}“ ansprechen, lehnen NTS deshalb ab. Trag ein passendes Zertifikat ein "
            "oder ändere den öffentlichen Namen.",
            "nts_name_mismatch")
    # Nur, wenn der Status das Feld überhaupt kennt (chrony.nts_server_status ab 1.2.0)
    # und sonst alles stimmt – ein fehlendes Zertifikat ist dann wichtiger.
    elif "name" in nts and not name and not missing and not unreadable:
        add("info", "NTS-Server ohne öffentlichen Namen",
            "Ohne öffentlichen Namen schicken die Clients ihre NTP-Pakete an die Adresse, unter der sie den "
            "Schlüssel geholt haben. Im LAN passt das. Hinter einem Reverse Proxy kommen die NTP-Pakete "
            "(UDP 123) meist nicht an. Trag dann den öffentlichen Namen ein und leite UDP 123 im Router "
            "direkt an diesen Server.", "nts_no_name")
    days = nts.get("days_left")
    if isinstance(days, (int, float)):
        if days < 0:
            add("crit", "NTS-Zertifikat abgelaufen",
                f"Das Zertifikat des NTS-Servers ist seit {numfmt.number(abs(days))} Tagen abgelaufen. Clients "
                "bekommen darüber keine Zeit mehr. "
                + ("ntp-gui erneuert es sonst selbst. Prüf die Uhr des Servers und sieh ins Protokoll." if own else
                   "Leg ein neues ab. ntp-gui bemerkt es nach etwa einer Minute und startet chronyd neu."),
                "nts_cert_expired")
        elif days < (nts.get("warn_days") if isinstance(nts.get("warn_days"), (int, float))
                     else NTS_CERT_WARN_DAYS):
            add("warn", "NTS-Zertifikat läuft bald ab",
                f"Das Zertifikat des NTS-Servers ist nur noch {numfmt.number(days)} Tage gültig. Danach lehnen "
                "die Clients NTS ab. "
                + ("ntp-gui erneuert es sonst selbst. Starte den Container neu und sieh ins Protokoll." if own else
                   "Erneuere es rechtzeitig, ntp-gui startet chronyd dann selbst neu. "
                   "Erneuert es sonst ein Programm wie certbot, sieh in dessen Protokoll."), "nts_cert_expiring")
    if nts.get("cert_chain_missing") and not custom and not missing and not unreadable:
        add("warn", "Zwischenzertifikat fehlt",
            "In der Zertifikatsdatei fehlt das Zwischenzertifikat der Zertifizierungsstelle. Die meisten "
            "Clients lehnen NTS dann ab. Trag die Datei mit der ganzen Kette ein, "
            "bei Let's Encrypt fullchain.pem statt cert.pem.",
            "nts_cert_chain")
    return out


def ptp_role_insights(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """PTP-Rolle passt nicht zu phc2sys/Zeitstempeln: die Warnungen, die confgen
    sonst nur ins Container-Log schreibt."""
    if not (cfg.get("ptp_enable") and cfg.get("ptp_interface")):
        return []
    import confgen  # spät importieren: insights bleibt ohne confgen testbar
    import settings
    full = {key: field["default"] for key, field in settings.FIELDS.items()}
    full.update(cfg)
    mode = full.get("ptp_mode")
    software = full.get("ptp_time_stamping") == "software"
    plan = confgen.phc2sys_plan(full, {})
    out: list[dict[str, Any]] = []

    def add(title, text, key):
        out.append({"level": "warn", "title": title, "text": text, "action": "settings", "key": key})

    if mode == "master" and not software and not full.get("phc2sys_enable"):
        add("PTP-Grandmaster verteilt eine frei laufende Uhr",
            "Der PTP-Grandmaster verteilt gerade die frei laufende Uhr der Netzwerkkarte, nicht die Zeit von "
            "chrony oder GPS. Grund: phc2sys ist aus. Schalte in den Einstellungen „Systemuhr und PTP-Uhr "
            "koppeln (phc2sys)“ ein (PHC2SYS_ENABLE=true).", "ptp_gm_free_running")
    elif mode == "master" and plan["start"] and plan["nocontrol"]:
        add("PTP-Grandmaster folgt der Kartenuhr",
            f"Mit deinen phc2sys-Optionen „{full.get('phc2sys_options')}“ folgt die Systemuhr der frei "
            "laufenden Uhr der Netzwerkkarte. GPS und NTP werden nicht genutzt. Lass die phc2sys-Optionen "
            f"leer oder trag „{confgen.PHC2SYS_AUTO['master']}“ ein.", "ptp_gm_phc2sys_options")
    elif mode == "auto" and software:
        add("PTP-Rolle „automatisch“ mit Software-Zeitstempeln",
            "Wird dieser Server PTP-Slave, stellen ptp4l und chronyd dieselbe Systemuhr und stören sich "
            "gegenseitig. Leg die Rolle fest: „Grandmaster“ verteilt die Zeit von chrony, bei „Slave“ "
            "liefert chronyd die Zeit nur aus.", "ptp_auto_software")
    elif mode == "auto" and plan["start"] and plan["nocontrol"]:
        add("PTP-Rolle „automatisch“ mit phc2sys",
            "Wird dieser Server selbst Grandmaster, regelt niemand mehr die Systemuhr. NTP und PTP verteilen "
            "dann eine Zeit, die langsam falsch geht. Leg die Rolle fest: "
            "„Grandmaster“ oder „Slave“.", "ptp_auto_phc2sys")
    return out


# 1.14: Hinweise aus dem Quellen-Zeugnis (sourcereport.py, 7 Tage). Nur Hinweise – an den Quellen ändert ntp-gui
# nichts. Grenzen: Falseticker ab 5 % der Zeit, Versatz ab der Toleranz des Zeugnisses (1 ms), Erreichbarkeit
# unter 80 %. Alle mit level "info": Sie blicken bis zu 7 Tage zurück und zählen deshalb nicht zum Gesamturteil
# (Ampel, summary.overall) – sonst stünde eine Instanz tagelang auf „Warnung“, obwohl chrony die Quelle längst
# verwirft oder sie wieder gut ist. Aktuelle Störungen melden die übrigen Hinweise.
REPORT_FALSETICKER_PCT = 5.0
REPORT_REACH_INFO_PCT = 80.0
REPORT_LEVEL = "info"


def _report_label(src: dict) -> str:
    name = src.get("hostname") or src.get("name") or "?"
    if src.get("group") and src.get("hostname") == src.get("group"):
        return f"{src.get('name')} (aus {src['group']})"
    return str(name)


def _pct_text(value: Any) -> str:
    return f"{numfmt.number(value, 1)} %" if isinstance(value, (int, float)) else "?"


def source_report_insights(report: dict[str, Any] | None,
                           current: set[str] | None = None, observed: Any = ()) -> list[dict[str, Any]]:
    """Regelbasierte Hinweise aus dem Quellen-Zeugnis: hoher Falseticker-Anteil, systematischer Versatz, geringe
    Erreichbarkeit und „nur eine Netzquelle“. Ohne Zeugnis (noch nicht berechnet, zu wenig Verlauf): keine.
    current: die Quellen, die chrony gerade kennt – eine schon entfernte Quelle bekommt keinen Hinweis mehr, auch
    wenn sie noch im Zeitraum des Zeugnisses liegt (None: nicht filtern).
    observed: Namen der Quellen, die schon „nur beobachten“ sind oder für die der Autopilot das gerade vorschlägt – für sie
    entfällt der Rat, genau das zu tun."""
    if not isinstance(report, dict) or report.get("status") != "ok":
        return []
    out: list[dict[str, Any]] = []
    days = report.get("days") or 7
    tolerance = report.get("tolerance_s") or 0.001

    def add(level, title, text, key):
        out.append({"level": level, "title": title, "text": text, "action": "sources", "key": key})

    for src in report.get("sources") or []:
        if not isinstance(src, dict) or src.get("kind") != "net" or not src.get("enough_data"):
            continue
        if current is not None and not current.intersection(src.get("addresses") or [src.get("name")]):
            continue
        label = _report_label(src)
        name = src.get("name")
        pool = " Bei einem Pool hilft oft ein anderer, z. B. ein Länder-Pool, oder mehr Server je Pool." \
            if src.get("group") else ""
        falseticker = src.get("falseticker_pct") or 0
        if falseticker >= REPORT_FALSETICKER_PCT and name not in observed:
            add(REPORT_LEVEL, f"{label} widerspricht oft den anderen Quellen",
                f"In den letzten {days} Tagen ging {label} {_pct_text(falseticker)} der Zeit falsch (x): Die Quelle "
                "widersprach der Mehrheit, chrony hat sie verworfen. Sieh in die Quellen-Bewertung. Bleibt es so, "
                "entferne die Quelle oder setze sie auf „nur beobachten“." + pool, f"report_falseticker:{name}")
        offset = src.get("offset_median_s")
        if isinstance(offset, (int, float)) and abs(offset) > tolerance:
            add(REPORT_LEVEL, f"{label} liegt systematisch daneben",
                f"In den letzten {days} Tagen lag {label} im Median "
                f"{numfmt.seconds(offset, 2, signed=True)} neben den anderen Netzquellen "
                f"(Toleranz {_ms(tolerance)}). Häufige Ursachen: ein ungenauer Server oder ein Netzweg, der "
                "hin und zurück verschieden lang dauert, z. B. Mobilfunk oder VPN." + pool,
                f"report_offset:{name}")
        reach = src.get("reach_pct")
        if isinstance(reach, (int, float)) and reach < REPORT_REACH_INFO_PCT:
            gaps = src.get("gaps") or 0
            add(REPORT_LEVEL, f"{label} ist oft nicht erreichbar",
                f"In den letzten {days} Tagen lieferte {label} nur {_pct_text(reach)} der Zeit Messwerte "
                f"({gaps} {'Lücke' if gaps == 1 else 'Lücken'}). Häufige Ursachen: Server überlastet oder abgeschaltet, Port "
                "123/udp gesperrt oder zu viele Anfragen an den Anbieter." + pool,
                f"report_reach:{name}")
    nets = [s for s in report.get("sources") or [] if isinstance(s, dict) and s.get("kind") == "net"
            and s.get("enough_data")]
    if report.get("net_sources") == 1 and len(nets) >= 1:
        add(REPORT_LEVEL, "Nur eine Netzquelle: Fehler fallen nicht auf",
            f"In den letzten {days} Tagen war nur eine Netzquelle verlässlich da. Geht sie falsch, merkt chrony das "
            "nicht. Erst drei Quellen können sich gegenseitig prüfen. Trag weitere Server oder einen Pool ein "
            "(Einstellungen → Quellen).", "report_single_source")
    return out


def _plain_ip(text: Any) -> str:
    """„::ffff:172.17.0.1“ → „172.17.0.1“ (chrony meldet IPv4 über IPv6-Sockets so)."""
    import ipaddress
    try:
        addr = ipaddress.ip_address(str(text or "").strip())
    except ValueError:
        return str(text or "")
    if addr.version == 6 and addr.ipv4_mapped:
        return str(addr.ipv4_mapped)
    return str(addr)


def exposure_insights(cfg: dict[str, Any], clients: list[dict] | None = None, gateway: str | None = None,
                      network: str = "unknown") -> list[dict[str, Any]]:
    """Erreichbarkeit des Zeitservers: öffentliche Adressen unter „Erlaubte Netze“ und Anfragen, die über
    das Gateway des Docker-Netzes kommen (Portfreigabe mit userland-proxy) – dann sieht chrony nicht die
    echte Adresse, und „Erlaubte Netze“ sowie das Ratelimit wirken auf alle Clients zusammen."""
    import settings  # spät importieren: insights bleibt leicht testbar
    out: list[dict[str, Any]] = []
    public = settings.public_networks(cfg.get("allow_networks"))
    level = cfg.get("ntp_ratelimit")
    if public:
        missing = []
        if level != "streng":
            missing.append("„Anfragen begrenzen“ auf „streng“ stellen (NTP_RATELIMIT=streng)")
        if cfg.get("serve_unsynced"):
            missing.append("„Auch ohne Quelle Zeit ausliefern“ ausschalten (SERVE_UNSYNCED=false), sonst "
                           "bekommen Fremde bei einem Ausfall eine ungeprüfte Zeit")
        text = (f"Unter „Erlaubte Netze“ steht {', '.join(public)[:60]}. Der Zeitserver antwortet damit jedem, der "
                "ihn erreicht. Das ist nur mit einer Firewall davor oder als bewusst öffentlicher "
                "Zeitserver richtig.")
        if missing:
            text += " Dann außerdem: " + "; ".join(missing) + "."
        else:
            text += " „Anfragen begrenzen“ steht auf „streng“, Inselbetrieb ist aus."
        out.append({"level": "warn" if missing else "info", "title": "Zeitserver für alle Adressen offen",
                    "text": text, "action": "settings", "key": "allow_public"})
    gw = _plain_ip(gateway) if gateway else ""
    addresses = {_plain_ip(c.get("address")) for c in clients or []} - {""}
    if gw and network == "bridge" and gw in addresses:
        # Wie clientmon.nat_hint: Nur wenn ausschließlich das Gateway fragt, ist die Umschreibung durch
        # Docker wahrscheinlich. Neben echten Adressen ist das Gateway oft ein legitimer Absender – der
        # Docker-Host selbst über die Portfreigabe, im macvlan-/ipvlan-Netz der Router –, dann nur „info“.
        only = addresses == {gw}
        if only:
            text = (f"Alle Anfragen kommen vom Gateway des Docker-Netzes ({gw}). Vermutlich leitet Docker sie über "
                    "den userland-proxy weiter. chrony sieht dann nur diese Adresse statt der echten Absender.")
        else:
            text = (f"Mindestens ein Client erscheint als Gateway des Docker-Netzes ({gw}). Ist das der "
                    "Docker-Host selbst oder dein Router (macvlan/ipvlan), ist alles in Ordnung. Leitet dagegen "
                    "Docker Anfragen über den userland-proxy weiter, sieht chrony nur diese Adresse statt der echten Absender.")
        text += (" Folgen: „Erlaubte Netze“ lässt alle weitergeleiteten Anfragen durch, bei einem Server im "
                 "Internet also jeden. Die Clients-Seite zeigt sie als ein Gerät.")
        if level != "aus":
            text += (f" Die Grenze für Anfragen („{level}“) gilt dann für alle zusammen. Starten viele "
                     "gleichzeitig neu, bremst chrony sie.")
        if only and cfg.get("serve_unsynced"):
            text += " Fallen die Quellen aus, bekommen sie die ungeprüfte Zeit dieses Servers (Inselbetrieb)."
        text += (" Abhilfe: network_mode: host. Oder im Docker-Daemon IPv6 mit ip6tables bzw. „userland-proxy“: "
                 "false einstellen.")
        out.append({"level": "warn" if only else "info",
                    "title": "Clients erscheinen als Docker-Gateway", "text": text, "action": "clients",
                    "key": "docker_gateway"})
    return out


DNS_MODE_HINT = ("Trag unter Einstellungen → Quellen → „DNS für ntp-gui“ eigene Server ein, "
                 "am besten mit DNS-over-TLS oder DNS-over-HTTPS. Oder nimm ntp-gui im DNS-Server von der "
                 "Umschreibung aus.")


def _own_loop_sources(sources: list[dict], own: list[str]) -> list[str]:
    """Quellen mit Namen, deren Adresse eine eigene ist (chrony fragt sich selbst)."""
    import ipaddress
    mine = set()
    for addr in own or []:
        try:
            mine.add(ipaddress.ip_address(str(addr).split("%")[0]))
        except ValueError:
            continue
    out = []
    for source in sources or []:
        if source.get("mode") not in {"^", "="} or not source.get("hostname"):
            continue
        try:
            ip = ipaddress.ip_address(str(source.get("name") or ""))
        except ValueError:
            continue
        if ip in mine or ip.is_loopback:
            out.append(str(source["hostname"]))
    return out


def dns_insights(dns: dict[str, Any], cfg: dict[str, Any], sources: list[dict] | None = None,
                 own_addresses: list[str] | None = None, enforce_loops: list[dict] | None = None,
                 enforce_used: bool = False) -> list[dict[str, Any]]:
    """DNS für ntp-gui: Zustand des Weiterleiters und Schleifen durch DNS-Umschreibung."""
    out: list[dict[str, Any]] = []

    def add(level, title, text, key):
        out.append({"level": level, "title": title, "text": text, "action": "settings", "key": key})

    dns = dns or {}
    mode = dns.get("mode") or cfg.get("dns_mode") or "system"
    if mode == "system":
        loops = list(dict.fromkeys(_own_loop_sources(sources or [], own_addresses or [])
                                   + [str(l.get("host")) for l in enforce_loops or []
                                      if l.get("host") and l.get("cause", "dns") == "dns"]))
        if loops:
            add("warn", "Schleife durch DNS-Umschreibung",
                f"{', '.join(loops)} zeigt per DNS auf ntp-gui selbst. chronyd fragt dann sich selbst und "
                "hat keine echte Quelle. Meist schreibt ein DNS-Server wie AdGuard Home oder Pi-hole "
                "die Namen um. " + DNS_MODE_HINT, "dns_loop")
        elif enforce_used:
            import enforce
            hosts = [str(s.get("host")) for s in cfg.get("ntp_sources") or [] if s.get("host")]
            risky = enforce.rewritten_sources(hosts, cfg.get("enforce_hostnames") or [])
            if risky:
                add("info", "Schleifengefahr durch DNS-Umschreibung",
                    f"Deine Quelle{'n' if len(risky) > 1 else ''} {', '.join(risky)} "
                    f"{'stehen' if len(risky) > 1 else 'steht'} auch in der Liste „Zeitserver erzwingen“. "
                    "Schreibt dein DNS-Server diese Namen auch für ntp-gui um, fragt chronyd sich selbst. "
                    + DNS_MODE_HINT, "dns_loop_risk")
        return out

    if dns.get("effective_mode") == "system":
        add("warn", "DNS-Modus ohne Server",
            f"Eingestellt ist „{dns.get('mode_label') or mode}“, aber es ist kein Server eingetragen. "
            "ntp-gui nutzt deshalb weiter den System-DNS. Trag unter Einstellungen → Quellen → "
            "„DNS für ntp-gui“ mindestens einen Server ein.", "dns_no_servers")
        return out
    if dns.get("error"):
        add("warn", "DNS-Weiterleiter startet nicht",
            f"{dns['error']}. ntp-gui nutzt so lange den System-DNS.", "dns_error")
    resolv = dns.get("resolv") or {}
    if resolv.get("state") == "readonly":
        add("warn", "resolv.conf ist schreibgeschützt",
            "ntp-gui kann /etc/resolv.conf nicht ändern, z. B. wegen „read_only: true“. chronyd fragt "
            "deshalb weiter den System-DNS. Trag in der Compose-Datei beim Dienst „dns: 127.0.0.1“ ein. "
            "Danach fehlt der System-DNS für die Namen der DoT/DoH-Server. Trag sie unter „Feste Adressen "
            "für DoT/DoH“ ein (z. B. dns.quad9.net=9.9.9.9) oder nutze „Eigene DNS-Server“ mit IP-Adressen.",
            "dns_resolv_readonly")
    elif resolv.get("state") == "error" or (resolv.get("state") == "local" and resolv.get("message")):
        add("warn", "resolv.conf-Problem", f"{resolv.get('message')}.", "dns_resolv_error")
    stats = dns.get("stats") or {}
    loop_recent = _recent(stats.get("loop_last"), dns.get("time"))
    unpinned = [str(u.get("host")) for u in dns.get("upstreams") or []
                if u.get("host") and u.get("pinned") is False
                and (u.get("bootstrap_failed") or loop_recent)]
    if mode in ("dot", "doh") and unpinned:
        add("warn", "Adresse des DoT/DoH-Servers nicht ermittelbar",
            f"ntp-gui findet die Adresse von {', '.join(dict.fromkeys(unpinned))} nicht über den "
            "System-DNS. Das passiert oft bei „dns: 127.0.0.1“ in der Compose-Datei. Trag die Adresse "
            "unter Einstellungen → Quellen → „DNS für ntp-gui“ → Erweitert → „Feste Adressen "
            "für DoT/DoH“ ein, z. B. dns.quad9.net=9.9.9.9.", "dns_pin_needed")
    if dns.get("nts_note"):
        add("info", "NTS hängt an einem einzigen DNS-Server", str(dns["nts_note"]), "dns_nts_single")
    state = dns.get("state")
    ups = [u for u in dns.get("upstreams") or [] if isinstance(u, dict)]
    refused = bool(ups) and all("REFUSED" in str(u.get("last_error") or "") for u in ups)
    if state == "fallback" and refused:
        # 1.6.1: REFUSED ist eine Antwort – die Server sind erreichbar, sie lehnen nur ab.
        add("warn", "Eigene DNS-Server lehnen Anfragen ab",
            "Deine DNS-Server antworten, lehnen die Anfragen von ntp-gui aber ab (REFUSED). "
            "ntp-gui fragt deshalb den ursprünglichen DNS des Containers"
            + (" – unverschlüsselt" if mode in ("dot", "doh") else "")
            + ". Meist erlaubt der Server nur bestimmte Netze oder kennt nur eigene Zonen. "
            "Erlaube dort das Netz des Containers oder trag einen anderen Server ein.", "dns_fallback")
    elif state == "fallback":
        why = _upstream_errors(ups)
        add("warn", "Eigene DNS-Server nicht erreichbar",
            "Keiner deiner DNS-Server hat zuletzt geantwortet"
            + (f" ({why})" if why else "")
            + ". ntp-gui fragt deshalb den ursprünglichen DNS des Containers"
            + (" – unverschlüsselt" if mode in ("dot", "doh") else "")
            + ". Schreibt der die Namen der Zeitserver um, droht wieder eine Schleife. "
            + ("" if why and "HTTP/2" in why else
               "Prüfe Adressen, Firewall (853/tcp für DoT, 443/tcp für DoH) und Uhrzeit."),
            "dns_fallback")
    elif state == "failing":
        add("crit", "Keine Namensauflösung",
            "Weder deine DNS-Server noch der System-DNS antworten. chronyd findet Namen wie "
            "pool.ntp.org nicht. Quellen mit fester IP-Adresse laufen weiter.", "dns_failing")
    if loop_recent:
        add("warn", "System-DNS fragt ntp-gui zurück",
            "Weitergegebene DNS-Anfragen kamen in den letzten 10 Minuten wieder bei ntp-gui an, z. B. über "
            "Docker-DNS mit „dns: 127.0.0.1“. ntp-gui bricht sie ab. Der System-DNS hilft hier nicht "
            "als Ersatz. Prüfe, ob deine DNS-Server erreichbar sind, und trag bei DoT/DoH feste "
            "Adressen ein.", "dns_loop_fallback")
    return out


def _upstream_errors(ups: list[dict], limit: int = 3) -> str:
    """Letzter Fehler je eigenem DNS-Server, knapp („dns.example: verweigert die Verbindung auf Port 853 –
    …“) – damit der Hinweis sagt, was zu tun ist. Die Texte kommen schon gesäubert aus dnsfwd; hier nur
    noch einmal begrenzt (dns.json ist eine Datei, die auch ein älterer Weiterleiter geschrieben haben kann)."""
    import textsafe
    parts = []
    for up in ups:
        error = textsafe.clean(up.get("last_error") or "", 120)
        if error:
            parts.append(f"{textsafe.clean(up.get('label') or up.get('host') or '?', 60)}: {error}")
    if len(parts) > limit:
        parts = parts[:limit] + [f"und {len(parts) - limit} weitere"]
    return "; ".join(parts)


def _recent(when: Any, now: Any = None, window: float = 600.0) -> bool:
    """Liegt der Zeitpunkt (Unix-Sekunden) höchstens window Sekunden zurück?"""
    import time
    if not isinstance(when, (int, float)) or isinstance(when, bool):
        return False
    ref = now if isinstance(now, (int, float)) and not isinstance(now, bool) else time.time()
    return ref - when <= window


AUTOCAL_FIXING = {"measure", "correct", "follow", "step_wait"}


def _autocal_corrects() -> bool:
    """Misst oder korrigiert die automatische Kalibrierung gerade (letzte stündliche Entscheidung)?"""
    try:
        import autocal
        if autocal._readonly():
            return False
        phase = (autocal.load().get("last_decision") or {}).get("phase")
    except Exception:
        return False
    return phase in AUTOCAL_FIXING


_SHARED_TIME_TEXTS = {
    "double": "Mein Server {alias} hat denselben Platz wie dieser. Gib jedem Server eine andere Zahl.",
    "order": "Mein Server {alias} hat einen größeren Platz als dieser, steht aber in der Liste. Nimm ihn heraus oder "
             "ändere die Plätze.",
    "unknown": "Mein Server {alias} nennt keinen Platz. Stell ihn dort ein. Nötig ist mindestens Version 1.17.",
    "gone": "Eine Adresse der Liste gehört zu keinem Eintrag unter „Meine Server“ mehr. Trag den Server wieder ein "
            "oder nimm die Adresse heraus.",
    "source": "Ein Server der Liste steht auch unter „Zeitquellen“. Entferne ihn dort.",
    "empty": "Es fehlt mindestens ein Server mit kleinerem Platz.",
}


def shared_time_insights(cfg: dict[str, Any], entries: list[dict]) -> list[dict[str, Any]]:
    """Gemeinsame Zeit: Die Plätze der eigenen Server passen nicht (mehr) zusammen. Geändert wird nichts."""
    found = sharedtime.conflicts(cfg, entries)
    if not found:
        return []
    texts = [_SHARED_TIME_TEXTS[kind].format(alias=alias) for kind, alias in found]
    return [{"level": "warn", "title": "Reihenfolge der Server prüfen", "action": "settings", "key": "shared_time_order",
             "text": "Für die gemeinsame Zeit braucht jeder Server einen eigenen Platz. " + " ".join(texts)}]


def storage_insights(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Datenverzeichnis fast voll oder nur noch lesbar (diskwatch.WATCH.snapshot). Ohne Messung kein Hinweis."""
    out: list[dict[str, Any]] = []
    if state.get("readonly"):
        out.append({"level": "crit", "title": diskwatch.TITLE_READONLY, "text": diskwatch.TEXT_READONLY,
                    "action": "hardware", "key": "storage_readonly"})
    if state.get("free_bytes") is not None and state.get("level") in ("warn", "crit"):
        left = diskwatch.left(state["free_bytes"])
        out.append({"level": state["level"], "title": diskwatch.TITLE_FULL,
                    "text": f"{left[0].upper()}{left[1:]}. Ist er voll, gehen Verlauf und "
                            "Einstellungen verloren.", "action": "hardware", "key": "storage_low"})
    return out


def _ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 90:
        return "gut einer Minute" if seconds >= 60 else "wenigen Sekunden"
    if seconds < 3600:
        return f"{seconds // 60} min"
    hours, rest = divmod(seconds // 60, 60)
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def build(status: dict[str, Any], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(level, title, text, action=None, key=None):
        out.append({"level": level, "title": title, "text": text, "action": action,
                    "key": key or title})

    tracking = status.get("tracking") or {}
    sources = status.get("sources") or []
    system = status.get("system") or {}

    if not status.get("chrony_running"):
        add("crit", "chronyd antwortet nicht",
            "Der Zeitdienst läuft nicht oder startet gerade neu. Die Clients bekommen so lange "
            "keine Zeit. Den Grund nennt das Container-Log.", key="chrony_down")
        return out

    if system.get("clock_control") is False:
        add("warn", "Die Systemuhr wird nicht geregelt",
            "Der Server verteilt die Uhrzeit des Hosts, ohne sie zu korrigieren. Es fehlt die "
            "Berechtigung SYS_TIME, oder die Uhrensteuerung ist abgeschaltet. Abhilfe: "
            "„cap_add: [SYS_TIME]“ in der Compose-Datei.",
            key="no_clock_control")

    state = tracking.get("reference_state") if tracking.get("synchronised") else None
    if state == "island":
        add("warn", "Inselbetrieb – keine Quelle erreichbar",
            "Dieser Server folgt einem anderen, der selbst keine Zeitquelle hat. Die Geräte bekommen eine "
            f"gemeinsame, aber ungeprüfte Zeit mit Stratum {tracking.get('stratum')}. Prüfe "
            "Internetverbindung, Quellen und GPS.",
            action="sources", key="island")
    elif state == "partner_lost":
        add("warn", "Kein Server hat eine Quelle",
            "Dieser Server folgt einem deiner Server, der gerade selbst keine Zeitquelle hat. Die Zeit wird "
            "langsam ungenauer. Prüfe auf beiden Servern Internetverbindung, Quellen und GPS.",
            action="sources", key="partner_lost")
    elif tracking.get("synchronised"):
        ref = next((s for s in sources if s.get("state") == "*"), None)
        name = (ref or {}).get("hostname") or (ref or {}).get("name") or tracking.get("ref_name")
        if (ref or {}).get("netgps"):
            name = "GPS im Netz"        # Hinweise nennen die Adresse des Geräts nicht
        add("ok", f"Synchron mit {name}",
            f"Stratum {tracking.get('stratum')}: Die Systemuhr folgt {name}, aktuelle "
            f"Abweichung {_ms(tracking.get('system_time_offset'))}. "
            f"Clients im LAN bekommen Stratum {tracking.get('stratum')}.", key="synced")
        if state == "partner_unknown":
            add("info", "Status des Partners unbekannt",
                "Dieser Server folgt einem deiner Server. Ob der selbst eine Zeitquelle hat, ist gerade nicht "
                "bekannt. /readyz meldet so lange „nicht bereit“. Prüfe unter „Meine Server“, ob er antwortet "
                "und mindestens Version 1.17 hat.", key="partner_unknown")
    elif tracking.get("local_reference"):
        add("warn", "Inselbetrieb – keine Quelle erreichbar",
            "Keine Zeitquelle ist gerade nutzbar. Der Server liefert seine eigene Uhrzeit mit "
            f"Stratum {tracking.get('stratum')} aus. Die wird mit der Zeit ungenauer. Prüfe "
            "Internetverbindung, Quellen und GPS.",
            action="sources", key="island")
    else:
        add("warn", "Noch nicht synchron",
            "chrony sammelt gerade Messwerte. Das dauert nach einem Start einige Sekunden bis "
            "wenige Minuten.", key="syncing")

    network = [s for s in sources if s.get("mode") in {"^", "="}]
    unreachable = [s for s in network if not s.get("reach") and not s.get("netgps")]   # dazu: netgps.insights
    for source in unreachable:
        name = source.get("hostname") or source.get("name")
        add("warn", f"{name} antwortet nicht",
            "Die letzten acht Anfragen an diese Quelle blieben ohne Antwort. Mögliche Ursachen: Name "
            "unbekannt, Port 123/udp nach außen gesperrt oder Server abgeschaltet.",
            action="sources", key=f"unreach:{source.get('name')}")
    usable = len([s for s in sources if s.get("reach")])
    if cfg.get("ntp_minsources", 1) > 1 and usable < cfg["ntp_minsources"]:
        add("warn", "Zu wenige Quellen für die Mindestanzahl",
            f"Eingestellt sind mindestens {cfg['ntp_minsources']} übereinstimmende Quellen, "
            f"erreichbar sind {usable}. chrony stellt die Uhr so lange nicht.",
            action="settings", key="minsources")

    for source in network:
        auth = source.get("auth") or {}
        if auth.get("mode") == "NTS":
            name = source.get("hostname") or source.get("name")
            if not source.get("authenticated") and (auth.get("nak") or not auth.get("cookies")):
                add("warn", f"NTS mit {name} klappt nicht",
                    "ntp-gui bekommt von diesem Server keine NTS-Schlüssel. Meist ist TCP-Port 4460 nach außen "
                    "gesperrt. Oder die Uhr geht beim Start zu falsch für das TLS-Zertifikat, oder der Server "
                    "kann kein NTS.",
                    action="sources", key=f"nts:{source.get('name')}")

    out.extend(nts_server_insights(status.get("nts_server") or {}))

    gps = status.get("gps") or {}
    if gps.get("enabled"):
        refclock = next((s for s in sources if s.get("mode") == "#"
                         and s.get("name") == cfg.get("gps_refid")), None)
        if not gps.get("running"):
            add("crit", "gpsd antwortet nicht",
                "Der GPS-Dienst läuft nicht. Prüfe in der Compose-Datei, ob der Empfänger unter "
                "„devices:“ steht, und den Pfad in den Einstellungen.",
                action="gps", key="gpsd_down")
        elif not gps.get("has_fix"):
            # 1.5.4: Ohne PPS ist das GPS die Rückfallebene – tragen die Netzquellen, ist ein fehlender
            # Fix nur eine Info. Gab es vor kurzem noch einen Fix (schwacher Empfang drinnen), sagt der
            # Hinweis das, statt „noch keinen Fix“ wie nach einem Kaltstart.
            summary = status.get("gps_summary") or {}
            net_ok = any(s.get("mode") in {"^", "="} and s.get("state") in {"*", "+"}
                         and not sharedtime.is_partner(s) for s in sources)
            level = "info" if net_ok and not gps.get("pps") else "warn"
            seen = f"{gps.get('satellites_seen', 0)} Satelliten in Sicht, {gps.get('satellites_used', 0)} genutzt."
            last_fix = summary.get("last_fix_s")
            recent = summary.get("weak") or (isinstance(last_fix, (int, float)) and last_fix < 3600)
            carry = (" Die Netzquellen liefern die Zeit, das GPS ist nur Ersatz."
                     if net_ok else " Gerade liefert keine Netzquelle die Zeit, das GPS wird gebraucht.")
            if recent:
                ago = f" Den letzten Fix gab es vor {_ago(last_fix)}." if isinstance(last_fix, (int, float)) else ""
                add(level, "GPS gerade ohne Fix – schwacher Empfang, kommt und geht",
                    f"{seen}{ago} Drinnen oder am Fenster ist das normal.{carry} Einen besseren Platz "
                    "findest du mit dem Antennen-Test auf der GPS-Seite.",
                    action="gps", key="gps_nofix")
            else:
                add(level, "GPS hat noch keinen Fix",
                    f"{seen} Der Empfänger braucht mindestens vier und freie Sicht zum Himmel. "
                    f"Nach einem Kaltstart dauert das bis zu 15 Minuten.{carry}",
                    action="gps", key="gps_nofix")
        elif refclock:
            state = refclock.get("select_state")
            offset = refclock.get("offset")
            # Modus „automatisch“ (Standard ab 1.5.2): ntp-gui kalibriert selbst – kein Klick nötig.
            auto = cfg.get("gps_autocal") == "auto"
            if state == "falseticker":
                # Nur Entwarnung, wenn die Automatik gerade wirklich misst oder korrigiert – nicht bei einer
                # Sperre (GNSS-Störung), „bitte prüfen“, WEB_READONLY oder wenn sie kalibriert zu haben meint.
                fixing = auto and _autocal_corrects()
                add("info" if fixing else "warn", "GPS widerspricht den anderen Quellen",
                    f"Die GPS-Zeit weicht um {_ms(offset)} von den Netzquellen ab. Das ist "
                    "fast immer die feste Verspätung des USB-Empfängers. "
                    + ("Die automatische Kalibrierung korrigiert sie selbst, du musst nichts tun. "
                       "Den Stand zeigt die GPS-Seite unter „GPS kalibrieren“."
                       if fixing else "Kalibriere das GPS auf der GPS-Seite."
                       if auto else "Lösung: GPS kalibrieren."),
                    action="gps", key="gps_falseticker")
            elif state in {"large_distance", "distance"}:
                add("info", "GPS wird nur beobachtet, nicht genutzt",
                    "chrony hält das GPS für deutlich ungenauer als die Netzquellen. "
                    "Mit Internet ist das unkritisch"
                    + (" und ohne PPS so gewollt: Das GPS springt ein, wenn das Internet ausfällt. "
                       "Offset und größten möglichen Fehler stellt ntp-gui selbst ein."
                       if auto else ". Soll das GPS mitzählen, übernimm im Kalibrier-Assistenten Offset "
                       "und Delay."),
                    action="gps", key="gps_distance")
            elif state in {"best", "combined"}:
                # „+“ (combined) heißt nicht „GPS trägt die Zeit“ – chrony mittelt es nur mit
                # kleinem Gewicht neben guten Netzquellen ein. Und bei schwachem Empfang ist das kein „ok“.
                weak = (status.get("gps_summary") or {}).get("level") == "red"
                if state == "best":
                    title, text = "GPS wird genutzt", f"Das GPS bestimmt die Zeit mit (Abweichung {_ms(offset)})."
                else:
                    title = "GPS wird mitgerechnet"
                    text = (f"Das GPS zählt mit kleinem Gewicht mit (Abweichung {_ms(offset)}). "
                            "Die Netzquellen bestimmen die Zeit.")
                if weak:
                    text += (" Der Empfang ist schwach. Mehr dazu zeigen Empfangsbewertung und Antennen-Test "
                             "auf der GPS-Seite.")
                add("info" if weak else "ok", title, text, action="gps" if weak else None, key="gps_used")
            if abs(offset or 0) > 0.02 and state in {"best", "combined", "not_combined"}:
                add("info", "GPS-Offset noch nicht kalibriert",
                    f"Das GPS liegt {_ms(offset)} neben der Systemzeit. "
                    + ("Die automatische Kalibrierung misst den Korrekturwert und stellt ihn selbst "
                       "ein. Den Stand zeigt die GPS-Seite." if auto else
                       "Der Assistent auf der GPS-Seite misst den richtigen Korrekturwert."),
                    action="gps", key="gps_uncal")

    ptp = status.get("ptp") or {}
    if ptp.get("enabled") and not ptp.get("running"):
        add("crit", "ptp4l antwortet nicht",
            "PTP ist eingeschaltet, aber ptp4l läuft nicht oder antwortet nicht. Die Ursache "
            "findest du auf der PTP-Seite.", action="ptp", key="ptp_down")
    out.extend(ptp_role_insights(cfg))

    ui = status.get("ui") or {}
    storage = ui.get("storage") or {}
    if storage.get("error"):
        copy = ""
        if storage.get("defect_copy"):
            copy += f" Die beschädigte Datei liegt als {storage['defect_copy']} daneben."
        if storage.get("good_copy"):
            stamp = f" (Stand {storage['good_copy_stamp']})" if storage.get("good_copy_stamp") else ""
            copy += f" Die letzte fehlerfreie Fassung ist settings.json.bak{stamp}."
        add("crit", "Einstellungen nicht lesbar – Speichern gesperrt",
            "ntp-gui kann settings.json nicht lesen. Es gelten Umgebungsvariablen und Standardwerte. "
            "Der Zeitserver läuft im Notbetrieb: Er antwortet nur Netzen aus ALLOW_NETWORKS und "
            "begrenzt Anfragen streng. Speichern ist gesperrt, damit nichts überschrieben wird." + copy
            + " Repariere oder ersetze die Datei und starte den Container neu.", key="settings_unreadable")
    if not (ui.get("storage") or {}).get("persistent", True):
        add("warn", "Einstellungen gehen beim Neuerstellen verloren",
            "/var/lib/chrony liegt nicht auf einem Volume. Erstellst du den Container neu, "
            "verlierst du Einstellungen und Verlauf. "
            "Leg in der Compose-Datei ein Volume für /var/lib/chrony an.", key="storage")
    if not (ui.get("auth") or {}).get("enabled") and not ui.get("readonly"):
        add("info", "Dashboard ohne Passwort",
            "Jeder im LAN kann die Einstellungen ändern. Setz ein Passwort unter "
            "Einstellungen → Dashboard & Zugang.", action="settings", key="no_auth")
    if (ui.get("auth") or {}).get("weak"):
        add("warn", "Schwaches Passwort aus der Umgebung",
            "Das Passwort in WEB_PASSWORD bzw. WEB_PASSWORD_FILE ist kurz oder ein bekannter Beispielwert. "
            "Setz in der Compose-Datei eines mit mindestens 12 Zeichen und erstelle den Container neu.",
            action="settings", key="weak_auth")

    if status.get("client_count") == 0 and tracking.get("synchronised"):
        add("info", "Noch keine Clients",
            "Bisher hat kein Gerät nach der Zeit gefragt. Verteile die Adresse dieses Servers "
            "per DHCP-Option 42. Wie das geht, zeigt die Clients-Seite.", action="clients",
            key="no_clients")
    return out
