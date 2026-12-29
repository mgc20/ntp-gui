"""HTTP-Server für Dashboard und API – nur Python-Standardbibliothek.

Lesend: Status, Verlauf, Konfiguration, Geräte, Metriken.
Schreibend (POST): Einstellungen, Passwort, Neustart der Zeitdienste.
Versionierte API: /api/v1/<pfad> ist ein Alias der bisherigen Pfade (apiv1.py).

Schutz der schreibenden Routen:
  * ist ein Zugang gesetzt (Env oder Dashboard), gilt Basic-Auth für alles
    außer /healthz und /readyz – oder ein API-Schlüssel („Authorization: Bearer ntpg_…“)
    mit dem Recht, das apiv1.required_scope() für den Pfad verlangt;
  * ein mitgeschickter API-Schlüssel gilt immer mit seinem Recht, auch wenn
    kein Passwort gesetzt ist – ein „read“-Schlüssel kann nie schreiben;
  * WEB_READONLY=true sperrt alle Änderungen;
  * gegen Cross-Site-Requests (Browser mit Basic-Auth): nur JSON, Pflicht-Header
    X-NTP-GUI, und ein mitgeschickter Origin muss zum Host passen. Mit
    API-Schlüssel entfällt X-NTP-GUI – den Schlüssel schickt kein Browser von
    sich aus mit;
  * gegen DNS-Rebinding (eine fremde Webseite lässt ihren Namen auf die
    LAN-Adresse zeigen und liest dann Log, Status und Position): ohne Passwort
    werden nur Anfragen an IP-Adressen, localhost, den eigenen Hostnamen,
    lokale Namen (*.local, *.lan, *.home.arpa, *.internal …), den
    NTS-Namen, WEB_ALLOWED_HOSTS und die „Erlaubten Namen“ aus dem Dashboard
    beantwortet (host_allowed). Mit Passwort schützt die Anmeldung, dann gilt
    jeder Name. /healthz und /readyz sind immer offen (nur Wahrheitswerte);
  * clock_public: /clock, /api/v1/time und ihre vier statischen Dateien
    antworten ohne Anmeldung und für jeden Host-Namen – der Inhalt ist bewusst
    öffentlich (Uhrzeit, Ampel, Genauigkeit, Art der Quelle). Den Quellennamen
    gibt es nur angemeldet oder ohne Passwort über einen erlaubten Namen; über
    einen fremden Namen kommt immer die öffentliche Antwort.
"""

from __future__ import annotations

import base64
import email.errors
import errno
import hashlib
import hmac
import html
import http.client
import ipaddress
import json
import math
import os
import re
import signal
import socket
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import allan
import apikeys
import authguard
import apiv1
import autocal
import autopilot
import backup
import certwatch
import gnssguard
import gpsquality
import holdover
import loopguard
import netgps
import chrony
import clientinfo
import clockprofiles
import clocksignal
import clientmon
import clientdev
import clients3
import daystats
import dayview
import devices
import diagnostics
import diskwatch
import dnsfwd
import egress
import enforce
import events
import gps
import hardware
import heartbeat
import monitorcheck
import mqtt
import history as historymod
import insights
import instance
import leap
import notify
import opsmetrics
import owndevices
import clientconf
import peercompare
import peers
import pingwatch
import restartctl
import onboarding  # vor dem eigenen Code: merkt sich, ob das Datenverzeichnis schon Daten hatte
import providers
import ptp
import report
import settings
import sourcereport
import confgen
import statewatch
import sharedtime
import summary
import pistate
import thermal
import timeline
import troubleshoot
import umzug
import umzugbox
import outputcheck
import updatecheck
import versionwatch
import webtransport

STATIC_DIR = Path(__file__).with_name("static")
CHRONY_CONF = os.environ.get("CHRONY_CONF", "/etc/chrony/chrony.conf")
PTP4L_CONF = os.environ.get("PTP4L_CONF", "/etc/linuxptp/ptp4l.conf")
RUN_DIR = os.environ.get("NTPGUI_RUN_DIR", "/run/ntp-gui")
START_MONO = time.monotonic()  # Laufzeit nach monotoner Uhr – ein Uhrsprung verfälscht sie nicht
MAX_BODY = 64 * 1024
VERSION = os.environ.get("NTPGUI_VERSION", "1.21.0")
if __name__ == "__main__":
    # 1.13: Versionswechsel – Einstellungen und Datenbank sichern, bevor der Verlauf unten die Datenbank öffnet
    # und migriert (und bevor irgendetwas settings.json migriert). Wirft nie, blockiert den Start nie.
    versionwatch.prepare(VERSION)
EVENTS_INTERVAL = 5.0          # so oft liest der Server die Supervisor-Ereignisse ein
CALIBRATION_DEFAULT_WINDOW = 86400.0  # /api/gps/calibration ohne window: letzte 24 h
CALIBRATION_MAX_WINDOW = 7 * 86400.0  # … und höchstens 7 Tage (0 = „so viel wie möglich“ = 7 Tage)


def calibration_window(raw) -> float | None:
    """window/seconds aus der Anfrage → Sekunden (1 … 7 Tage); None bei Unsinn (NaN, negativ, kein Wert).
    1.5.4: window=0 hieß „gesamter Verlauf“ – über 30 Tage SQLite 14 s und 1 GB, alle 15 s."""
    if raw in (None, ""):
        return CALIBRATION_DEFAULT_WINDOW
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value != value or value < 0:
        return None
    if value == 0:
        return CALIBRATION_MAX_WINDOW  # ältere Dashboards: „gesamter Verlauf“
    return min(value, CALIBRATION_MAX_WINDOW)



def env_number(name: str, default, kind=float, minimum=None):
    """Zahl aus der Umgebung, die den Container nie abstürzen lässt.

    Ein Tippfehler in der Compose-Datei darf keine Neustartschleife auslösen:
    ein unbrauchbarer Wert fällt auf den Standard zurück.
    """
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = kind(str(raw).strip())
    except (TypeError, ValueError):
        print(f"[web] {name}={raw!r} ist keine Zahl – verwende {default}", flush=True)
        return default
    if minimum is not None and value < minimum:
        print(f"[web] {name}={value} ist zu klein – verwende {minimum}", flush=True)
        return minimum
    return value


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


# 24 h bei 10 s Abstand. Komprimiert gesichert sind das wenige MB.
HISTORY_SIZE = env_number("HISTORY_SIZE", 8640, int, minimum=2)
HISTORY = historymod.History(HISTORY_SIZE, os.path.join(settings.DATA_DIR, "history.json.gz"))
# 1.5.4: Allan-Abweichung der Systemuhr aus der Frequenz im ganzen Verlauf, 10 min zwischengespeichert.
# Nur die letzten 30 Tage laden – bei großem HISTORY_DAYS sonst Speicher im GB-Bereich.
# Ohne die Holdover-Tests (Frequenz eingefroren, täuscht Stabilität vor).
ALLAN = allan.Cache(lambda: HISTORY.series("freq", since=time.time() - allan.MAX_SPAN),
                    exclude=lambda: holdover.TEST.freeze_intervals())

# 1.6 (T5): Vor jeder Sicherung den Verlauf und die Client-Messpunkte aus dem Speicher schreiben.
backup.add_flusher(lambda: HISTORY.save(force=True))
backup.add_flusher(lambda: clientmon._MONITOR.flush_samples(prune=False) if clientmon._MONITOR else None)
UPLOAD_READ_DEADLINE = 900.0  # Upload einer Sicherung (bis 200 MiB) – statt REQUEST_READ_DEADLINE

# Endpunkte von 1.3, die auch unter /api/v1 erreichbar sind (Recht je Endpunkt).
apiv1.endpoint("GET", "/logs", "/api/logs", "read",
               "Die letzten Zeilen des Container-Logs, lokal und ungefiltert. Je Zeile n, text, level, source und "
               "t (Unix-Sekunden, null bei Zeilen vor 1.14).",
               ["available", "file", "total", "truncated", "lines"],
               {"lines": "Anzahl (1–5000, Standard 500)", "q": "Text, der vorkommen muss",
                "level": "warn oder crit: nur Warnungen/Fehler",
                "minute": "Unix-Sekunden: nur Zeilen rund um diese Minute (± 1 min)"})
apiv1.endpoint("GET", "/diagnostics/preview", "/api/diagnostics/preview", "read",
               "Vorschau des Diagnosepakets: genau der gefilterte Inhalt, der heruntergeladen wird.",
               ["ok", "generated", "filename", "sections", "removed", "content", "reuse"],
               {"clients": "1 = Client-Liste einschließen (pseudonymisiert)",
                "recording": "1 = letzte Aufzeichnung einschließen (gefiltert)",
                "async": "1 = im Hintergrund bauen. Antwort nach höchstens 10 s: fertig oder 202 mit job "
                         "(429, wenn schon zwei laufen)",
                "job": "Stand eines Auftrags abfragen (202 = läuft noch)"})
apiv1.endpoint("GET", "/diagnostics/bundle", "/api/diagnostics/bundle", "read",
               "Diagnosepaket als tar.gz (gefiltert, mit MANIFEST.txt). Wird nie hochgeladen.", [],
               {"clients": "wie bei der Vorschau", "recording": "wie bei der Vorschau",
                "reuse": "Merker „reuse“ einer Vorschau: liefert genau dieses Paket sofort. Gilt höchstens "
                         "10 min und nur bei gleichen Schaltern und Einstellungen, "
                         "sonst 409. Ohne Merker wird neu gebaut."})
# 1.16: Sicherung per Schlüssel abholen lassen (Recht „backup“) – je Schlüssel höchstens eine Abholung je Minute.
BACKUP_PICKUP_INTERVAL = backup.PICKUP_INTERVAL
BACKUP_PICKUP = backup.PickupGate(BACKUP_PICKUP_INTERVAL)
apiv1.endpoint("GET", "/backup", "/api/backup", "backup",
               "Sicherung als tar.gz: Einstellungen, Verlauf, Ereignisse, Clients mit Namen, Gruppen und "
               "Regeln, Kalibrierung, Kanäle. Ohne Position, Passwort, Tokens und API-Schlüssel. Wird nie "
               "hochgeladen. Lesbar mit Anmeldung oder einem Schlüssel mit Recht „backup“ oder „admin“. "
               "Jede Abholung per Schlüssel steht im Ereignisprotokoll, "
               f"höchstens eine je Schlüssel in {BACKUP_PICKUP_INTERVAL} s (sonst 429 mit Retry-After).", [],
               {"name": "eine gespeicherte Sicherung aus /backup/list statt einer neuen"})
apiv1.endpoint("GET", "/backup/list", "/api/backup/list", "backup",
               "Gespeicherte Sicherungen im Datenverzeichnis (nächtlich und vor jeder Wiederherstellung). Lesbar mit "
               "Anmeldung oder einem Schlüssel mit Recht „backup“ oder „admin“.",
               ["backups", "nightly"])
apiv1.endpoint("POST", "/restore/preview", "/api/restore/preview", "admin",
               "Sicherung hochladen und prüfen (Body: die .tar.gz, Content-Type application/gzip, höchstens 200 MiB). "
               "Antwort: Vorschau und Merker „token“ (15 min gültig). Schreibt nichts.",
               ["token", "expires_in", "preview"])
apiv1.endpoint("POST", "/restore/apply", "/api/restore/apply", "admin",
               "Geprüfte Sicherung übernehmen ({\"token\": …}). Der jetzige Stand wird vorher im "
               "Datenverzeichnis gesichert.", ["ok", "created", "rows", "before", "changed", "restart", "reenter"])
apiv1.endpoint("POST", "/restore/cancel", "/api/restore/cancel", "admin",
               "Hochgeladene Sicherung verwerfen ({\"token\": …}).", ["ok"])
apiv1.endpoint("GET", "/recording", "/api/recording", "read",
               "Zustand der Aufzeichnung der Datenquellen.", ["active", "ends", "entries", "size", "available"])
apiv1.endpoint("POST", "/recording", "/api/recording", "admin",
               "Aufzeichnung starten ({\"seconds\": 300}) oder beenden ({\"action\": \"stop\"}).",
               ["active", "ends", "entries", "size", "available"])
apiv1.endpoint("GET", "/enforce/snippets", "/api/enforce/snippets", "read",
               "Anleitungen, um Zeitserver per DNS oder Firewall auf diesen Server umzuleiten.",
               ["server_ip", "systems", "hostnames", "snippets"],
               {"system": "adguard, pihole, dnsmasq, unbound, opnsense, mikrotik, openwrt, nftables, unifi oder all",
                "ip": "Adresse dieses Servers aus Sicht der Clients",
                "dns_ip": "Adresse von AdGuard Home/Pi-hole für die optionale DNS-Umleitung per Firewall"})
apiv1.endpoint("GET", "/enforce/check", "/api/enforce/check", "read",
               "Prüft, ob die Umleitung wirkt (höchstens alle 30 s). „upstream“ zeigt je eigene Quelle, wohin "
               "ihr Name führt und wer antwortet, und erkennt Schleifen (DNS-Umschreibung, NAT-Umleitung).",
               ["level", "summary", "hosts", "public", "loops", "upstream", "resolver"],
               {"ip": "Adresse dieses Servers aus Sicht der Clients"})
apiv1.endpoint("GET", "/dns", "/api/dns", "read",
               "DNS für ntp-gui: Modus, Zustand des Weiterleiters auf 127.0.0.1, eigene "
               "Server mit letzter Antwort oder letztem Fehler, System-DNS als Ersatz, resolv.conf. "
               "DoH-Adressen nur mit Servername, denn der Pfad kann eine Konto-Kennung enthalten.",
               ["mode", "effective_mode", "running", "state", "upstreams", "resolv", "stats", "last_success",
                "reachable", "upstream_count", "nts_note"])
apiv1.endpoint("GET", "/clients/offsets", "/api/clients/offsets", "read",
               "Abweichung der Client-Uhren, gemessen aus ihren Anfragen, dazu eigene Namen der Geräte (names).",
               ["available", "running", "reason", "clients", "names"])
apiv1.endpoint("GET", "/clients/overview", "/api/clients/overview", "read",
               "Netzüberblick: Verteilung der Abweichungen, schlechteste Geräte, Geräte, die nicht mehr oder "
               "auffällig oft fragen.",
               ["histogram", "measured", "unmeasurable", "total", "worst", "silent", "chatty"])
apiv1.endpoint("GET", "/clients/detail", "/api/clients/detail", "read",
               "Ein Client im Detail: Verlauf der Abweichung (7 Tage), Abfrageintervall, Zustand mit Grund, "
               "vermutete Software, Name aus dem DNS, MAC/Hersteller (nur im selben Netz), eigener Name und Notiz. Dazu die Zeile aus "
               "der Geräteliste (device), alle Adressen mit Zeitraum (address_list) und die regelmäßige Prüfung (check_detail).",
               ["address", "entry", "samples", "name", "note", "rdns", "mac", "software", "measurable_reason", "device",
                "address_list", "former", "check_detail"],
               {"ip": "Adresse des Clients", "id": "statt ip: Kennung aus /clients/devices",
                "range": "Zeitraum in Sekunden (Standard 7 Tage)", "check_range": "Verlauf der Prüfung: 86400 (Standard) oder 604800"})
apiv1.endpoint("GET", "/clients/devices", "/api/clients/devices", "read",
               "Geräteliste: jedes Gerät einmal, mit allen aktuellen Adressen, Messwert, offenen Alarmen, regelmäßiger Prüfung "
               "und Vorschlag („Ist das …?“). id: d:… (Gerät mit Name oder Regel), ip:… (nur Adresse), own:… (nur geprüft).",
               ["now", "running", "reason", "learning", "checks", "groups", "devices"])
apiv1.endpoint("POST", "/clients/devices", "/api/clients/devices", "admin",
               "Geräte ändern, alles oder nichts. Body: {\"action\": \"update\", \"items\": [{\"id\": …, \"rev\": …}], …}. action: update "
               "(name, note, mute, auto, rule, check, checks_enabled, server_ip; leere items = neues geprüftes Gerät), mute, remove, "
               "join, split, confirm, reject. Bei ip:… gehört rev aus der Liste dazu: Fragt dort inzwischen ein anderes "
               "Gerät, kommt 409 DEVICE_CHANGED.", ["device", "updated", "removed"])
apiv1.endpoint("POST", "/clients/meta", "/api/clients/meta", "admin",
               "Eigenen Namen und Notiz eines Clients setzen. Body: {\"ip\": …, \"name\": …, \"note\": …} "
               "(weglassen = unverändert, \"\" = löschen). Bleibt lokal, im Export steht ein Pseudonym.",
               ["ip", "name", "note"])
apiv1.endpoint("POST", "/clients/probe", "/api/clients/probe", "admin",
               "Aktiv nachmessen: eine NTP-Anfrage an einen bekannten Client im LAN (2 s Zeitlimit, je Gerät "
               "alle 30 s, insgesamt 10 pro Minute). Body: {\"ip\": …}.",
               ["ip", "answered", "offset", "rtt", "stratum", "text"])
apiv1.endpoint("GET", "/clients/troubleshoot", "/api/clients/troubleshoot", "read",
               "Fehlersuche „Mein Gerät bekommt keine Zeit“: feste Prüfliste für eine IP-Adresse (erlaubte Netze, "
               "Dienst, Server synchron, Netzmodus, Anfragen, Begrenzung, Uhr des Geräts) und "
               "ein Befund mit nächstem Schritt. Nur lesend, ohne Namensauflösung und Messung.",
               ["address", "lan", "known", "probe_allowed", "checks", "verdict"],
               {"ip": "IPv4- oder IPv6-Adresse des Geräts (Pflicht, kein Name)"})
apiv1.endpoint("POST", "/clients/outputcheck", "/api/clients/outputcheck", "read",
               "Ausgabe prüfen: Ausgabe von w32tm /query /status oder /peers, timedatectl status oder "
               "timesync-status, chronyc -n tracking oder sources, ntpq -pn ({\"text\": \"…\"}, höchstens 32 KB). "
               "Antwort: erkannter Typ und ein Befund mit nächstem Schritt, abgeglichen mit den Adressen und Namen dieses "
               "und deiner anderen Server. Ändert, speichert und startet nichts. Daher Recht „read“ "
               "(auch bei WEB_READONLY).",
               ["type", "type_label", "generator", "level", "title", "text", "next", "follows", "facts", "own_known"],
               {"text": "die eingefügte Ausgabe (Pflicht)"})
apiv1.endpoint("GET", "/clients/config", "/api/clients/config", "read",
               "Fertige Client-Einstellungen für chrony (sources.d), systemd-timesyncd, Windows (w32tm, "
               ".reg, Gruppenrichtlinie), cloud-init, Ansible und DHCP (dnsmasq, ISC dhcpd, Kea) mit Prüfzeile. "
               "Reine Textausgabe ohne Netzverbindung. Nimmt nur IP-Adressen und Hostnamen nach RFC 1123.",
               ["params", "formats", "format_ids", "peers", "nts", "ntp_port", "limits"],
               {"servers": "Server, mit Komma getrennt (höchstens 8)", "shared": "gemeinsame Adresse (optional)",
                "fallback": "Notfall-Quelle (optional)", "nts": "1 = NTS (nur, wenn NTS hier aktiv ist)",
                "poll": "Abfrageintervall als Zweierpotenz 4–10 (leer = Standard des Clients)",
                "format": "chrony, timesyncd, windows, cloudinit, ansible, dhcp oder all"})
apiv1.endpoint("GET", "/nts/certificate", "/api/nts/certificate", "read",
               "Zertifikat des NTS-Servers: Herkunft (own = eigene Stelle, files, none, custom = eigene chrony.conf), "
               "Zustand der eigenen Stelle, Namen, Ablauf und Fingerabdruck der Stelle. Nie ein Schlüssel.",
               ["enabled", "source", "fixed", "name", "state", "reason", "names", "not_after", "renew_at", "ca",
                "readonly", "can_replace"])
apiv1.endpoint("GET", "/nts/ca.crt", "/api/nts/ca.crt", "read",
               "Zertifikat der eigenen Stelle als Datei für deine Geräte (PEM). 404, solange es keine gibt.", [])
apiv1.endpoint("GET", "/nts/found", "/api/nts/found", "admin",
               "Letztes Ergebnis der Suche nach vorhandenen Zertifikaten (Pfade, Namen, Ablauf, brauchbar oder "
               "warum nicht). scanned: null = noch nie gesucht.", ["scanned", "truncated", "traefik", "items"])
apiv1.endpoint("POST", "/nts/certificate", "/api/nts/certificate", "admin",
               "Zertifikat einrichten. Body: {\"action\": \"create\", \"name\": …} stellt selbst aus, {\"action\": "
               "\"select\", \"id\": …, \"scanned\": …} nimmt einen Fund, {\"action\": \"off\"} schaltet das Selbst-"
               "Ausstellen ab, {\"action\": \"scan\"} sucht (Antwort 202, höchstens alle 10 s).",
               ["changed", "restart", "reload_triggered", "requested"])
apiv1.endpoint("POST", "/nts/replace", "/api/nts/replace", "session",
               "Eigene Stelle neu ausstellen. Body: {\"confirm\": true}. Alle Geräte brauchen danach die neue Datei. "
               "Nur mit Benutzer und Passwort, höchstens einmal je Minute. Antwort 202.", ["requested"])
apiv1.endpoint("GET", "/clients/groups", "/api/clients/groups", "read",
               "Geräte nach Gruppe (eigene Netze, das kleinste passende gilt), VLAN oder Software. Je "
               "Gruppe Anzahl, aktive, messbare, Median der Abweichung, Anteil „gut“ (< 10 ms), Hinweis bei leerer Gruppe. "
               "Bei by=group auch Vorschläge aus gesehenen /24- und /64-Netzen.",
               ["by", "groups", "total", "defined", "suggestions"], {"by": "group (Standard), vlan oder software"})
apiv1.endpoint("POST", "/clients/groups", "/api/clients/groups", "admin",
               "Gruppe anlegen (ohne id) oder ändern (mit id). Body: {\"name\": …, \"network\": \"10.0.30.0/24\"}.",
               ["id", "name", "network"])
apiv1.endpoint("POST", "/clients/groups/delete", "/api/clients/groups/delete", "admin",
               "Gruppe löschen. Body: {\"id\": …}.", ["ok"])
apiv1.endpoint("GET", "/clients/quality", "/api/clients/quality", "read",
               "Uhrgüte je Gerät (0–100 aus Abweichung, Stabilität, Regelmäßigkeit und Messbarkeit) und die "
               "schlechtesten Uhren.", ["scores", "worst", "rated", "total"])
apiv1.endpoint("GET", "/clients/rules", "/api/clients/rules", "read",
               "Regeln je Gerät: Stunden ohne Anfrage, eigene Schwelle (ms, Minuten), stumm, erwartete Software. "
               "Dazu offene Alarme und ob ntp-gui die Geräte noch kennenlernt („neues Gerät“).", ["rules", "inventory"])
apiv1.endpoint("POST", "/clients/rules", "/api/clients/rules", "admin",
               "Regeln eines Geräts setzen. Body: {\"ip\": …, \"silent_h\": 6, \"offset_ms\": 500, "
               "\"offset_min\": 10, \"mute\": false, \"expect\": \"windows\"} (null/\"\" = aus).",
               ["ip", "silent_h", "offset_ms", "offset_min", "mute", "expect"])
apiv1.endpoint("GET", "/clients/pass", "/api/clients/pass", "read",
               "Steckbrief: alles Wichtige zu einem Gerät für die Druckseite (lokal). Mit share=1 nur eine "
               "gefilterte Textkopie zum Weitergeben: Pseudonyme statt Adressen und Namen, ohne Notiz.",
               ["address", "name", "group", "software", "entry", "week", "daily", "month", "quality", "nts",
                "recommendations"], {"ip": "Adresse des Clients (Pflicht)", "share": "1 = gefilterte Textkopie"})
apiv1.endpoint("GET", "/notify", "/api/notify", "admin",
               "Benachrichtigungen: Kanäle mit Filtern und Zustellstand. Tokens nur als „gesetzt“ "
               "(secret_set), nie im Klartext. Adressen mit Pfad/Abfrage nur gekürzt (url_hidden). heartbeat: "
               "Zustand des Lebenszeichens (Adresse nur gekürzt). mqtt: Zustand der MQTT-Anbindung (Broker ohne "
               "Zugangsdaten, Passwort nur password_set).", ["channels", "types", "levels", "kinds",
                                                                       "defaults", "limits", "dashboard_url",
                                                                       "running", "heartbeat", "mqtt"])
apiv1.endpoint("GET", "/notify/status", "/api/notify/status", "read",
               "Zustellstand je Benachrichtigungskanal (Kennung, Art, zuletzt gesendet, letzter Fehler), "
               "ohne Namen, Adressen und Tokens.", ["channels", "running"])
apiv1.endpoint("POST", "/notify/channels", "/api/notify/channels", "admin",
               "Benachrichtigungskanal anlegen (ohne id) oder ändern (mit id). Body: name, type "
               "(webhook|ntfy|gotify|apprise), url (beim Ändern weglassen = behalten), topic, secret "
               "(weglassen = behalten, nur bei gleichem Ziel und gleicher Art; \"\" = löschen), "
               "min_level, kinds, debounce_min, rate_per_hour, resolved, enabled.", ["channel"])
apiv1.endpoint("POST", "/notify/channels/delete", "/api/notify/channels/delete", "admin",
               "Benachrichtigungskanal löschen. Body: {\"id\": …}.", ["ok"])
apiv1.endpoint("POST", "/notify/test", "/api/notify/test", "admin",
               "Testnachricht sofort über einen Kanal senden (ohne Wiederholung). Body: {\"id\": …}.",
               ["ok", "error", "status"])
apiv1.endpoint("POST", "/notify/heartbeat/test", "/api/notify/heartbeat/test", "admin",
               "Lebenszeichen sofort senden, mit dem echten Zustand (gut oder kritisch, „kritisch“ erst nach "
               "2 min). Höchstens alle 10 s. ok nur, wenn es angekommen ist. note, wenn bei "
               "„nur Lebenszeichen“ nichts gesendet wurde. 409, solange noch eins läuft. Body: {}.",
               ["ok", "error", "note", "heartbeat"])
apiv1.endpoint("POST", "/mqtt/test", "/api/mqtt/test", "admin",
               "MQTT: Verbindung zum eingetragenen Broker testen (CONNECT, CONNACK, DISCONNECT, ohne Nachricht und "
               "Last Will), höchstens alle 10 s. error ist ein fester Code (config, dns, blocked, connect, "
               "timeout, tls, tls_cert, ca, auth, refused, protocol, too_large, closed). Body: {}.",
               ["ok", "error", "message", "mqtt"])
apiv1.endpoint("GET", "/peers", "/api/peers", "read",
               "Meine Server (opt-in): deine anderen eingetragenen ntp-gui-Server mit Name, "
               "Dashboard-Adresse und letztem Status (GET /api/v1/summary dort, "
               "alle 60 s). Dazu Pseudonym (alias), Toleranz und die Messung per NTP "
               "(status.ntp: Abweichung zu mir, Verlauf 24 h in history). group: wie viele Server bereit sind "
               "(total, ready, unknown), je Server Zustand und Art der Quelle (servers, dieser Server heißt self) und "
               "was nach seinem Ausfall bleibt (outage: result yes, island, no oder unknown, by = Kennungen), ohne "
               "Eintrag null. nts: letzte NTS-Prüfung (t, problem, not_after), problem null = in Ordnung. "
               "Der Schlüssel steht nie in der Antwort, nur key_set.",
               ["peers", "group", "limits", "interval_s", "timeout_s", "running", "outbound_targets", "tolerance_default_ms",
                "tolerance_limits_ms", "confirm", "history_hours", "nts_interval_s"])
apiv1.endpoint("POST", "/peers", "/api/peers", "admin",
               "Eigenen Server eintragen (ohne id) oder ändern (mit id). Body: name, url (Dashboard-Adresse, "
               "http:// nur im eigenen Netz), key (API-Schlüssel des anderen Servers mit Recht „summary“, beim Ändern "
               "weglassen = behalten, nur bei gleichem Ziel), tolerance_ms (Toleranz der Abweichung in ms, "
               "0,01 bis 10000, leer = 1), ntp_address (feste IP-Adresse des Zeitservers im eigenen Netz, falls sie nicht "
               "die des Dashboards ist, leer = wie das Dashboard), nts_check (NTS und Zertifikat höchstens stündlich prüfen, "
               "Standard false), nts_name (Name im Zertifikat, leer = Name aus url). Höchstens 16 Einträge.", ["peer"])
apiv1.endpoint("POST", "/peers/compare", "/api/peers/compare", "admin",
               "Einstellungen mit einem eigenen Server vergleichen. Body: {\"id\": …}. Liest dort GET /api/v1/settings; "
               "der hinterlegte Schlüssel braucht das Recht „read“. rows nennt nur eine feste Liste von Schwellen, "
               "Anzeige- und Auswahlwerten mit key, own, other und state (same, differs, missing, invalid). Bei ok false "
               "steht der Grund in error (scope, key, data, net) und message. Ändert nichts, höchstens alle 5 s, sonst 429.",
               ["ok", "id", "error", "message", "rows"])
apiv1.endpoint("POST", "/peers/delete", "/api/peers/delete", "admin",
               "Eigenen Server entfernen. Body: {\"id\": …}.", ["ok"])
apiv1.endpoint("GET", "/pings", "/api/pings", "read",
               "Lebenszeichen empfangen (opt-in): Server und Aufgaben, die sich hier regelmäßig melden. Je Eintrag "
               "name, Pseudonym (alias h1 … h16), interval_s, grace_s, state (waiting, ok, late, failed, unclear), "
               "last_seen (Unix-Zeit oder null) und due_in_s (Sekunden bis zum Alarm, null = schon gemeldet). Die "
               "geheime Adresse steht nie in der Antwort.",
               ["pings", "running", "limits", "defaults"])
apiv1.endpoint("POST", "/pings", "/api/pings", "admin",
               "Lebenszeichen anlegen (ohne id) oder ändern (mit id). Body: name, interval_s (60 bis 3024000, Standard "
               "86400), grace_s (60 bis 86400, Standard 1800). Nur die Antwort auf das Anlegen enthält token und path "
               "(/ping/<token>). Höchstens 16 Einträge.", ["ping"])
apiv1.endpoint("POST", "/pings/token", "/api/pings/token", "admin",
               "Neue geheime Adresse für ein Lebenszeichen erzeugen, die alte gilt sofort nicht mehr. "
               "Body: {\"id\": …}. Nur diese Antwort enthält token und path.", ["ping"])
apiv1.endpoint("POST", "/pings/delete", "/api/pings/delete", "admin",
               "Lebenszeichen löschen. Body: {\"id\": …}.", ["ok"])
apiv1.endpoint("GET", "/owndevices", "/api/owndevices", "read",
               "Eigene Geräte (opt-in, Standard aus): eingetragene Geräte im eigenen Netz mit Name, Adresse, Art "
               "(ntp oder chrony), Pseudonym (alias d1 … d64), letztem Ergebnis (Abweichung, Stratum, "
               "Referenz-ID, folgt ntp-gui) und Verlauf. Bei chrony-Geräten auch die Zeilen für deren chrony.conf.",
               ["enabled", "server_ip", "devices", "limits", "running", "outbound_targets", "min_interval_s",
                "tolerance_default_ms", "confirm", "range", "ranges", "kinds"],
               {"range": "Verlauf in Sekunden: 86400 (Standard) oder 604800"})
apiv1.endpoint("POST", "/owndevices", "/api/owndevices", "admin",
               "Eigenes Gerät eintragen (ohne id) oder ändern (mit id). Body: name, address (IP oder Name im eigenen "
               "Netz), kind (ntp oder chrony), interval_s (ntp ab 64 s, chrony ab 300 s), tolerance_ms (Standard 10), "
               "expect_follow (soll ntp-gui folgen, Standard true). Höchstens 64 Einträge.", ["device"])
apiv1.endpoint("POST", "/owndevices/delete", "/api/owndevices/delete", "admin",
               "Eigenes Gerät entfernen. Body: {\"id\": …}.", ["ok"])
apiv1.endpoint("POST", "/owndevices/config", "/api/owndevices/config", "admin",
               "Prüfung ein- oder ausschalten und die Adresse dieses Servers aus Sicht der Geräte setzen. Body: "
               "{\"enabled\": true, \"server_ip\": \"192.168.1.10\"} (Felder weglassen = unverändert).",
               ["enabled", "server_ip"])
apiv1.endpoint("GET", "/gps/autocal", "/api/gps/autocal", "read",
               "Automatische GPS-Kalibrierung: Modus, aktuelle Entscheidung, letzte Änderungen.",
               ["mode", "decision", "changes", "rollback"], {"fresh": "0 = letzte gespeicherte Entscheidung"})
apiv1.endpoint("POST", "/gps/autocal/rollback", "/api/gps/autocal/rollback", "admin",
               "Letzte automatische Änderung(en) zurücknehmen. Body: {\"steps\": 1}.",
               ["ok", "restored_offset", "restored_delay", "reload_triggered", "change"])

apiv1.endpoint("GET", "/loops", "/api/loops", "read",
               "Schleifen je Zeitquelle: Quellen, über die chronyd sich selbst fragt (DNS-Umschreibung "
               "oder NAT-Umleitung ohne Ausnahme für ntp-gui), mit Ursache, Belegen und Abhilfe. Geprüft im "
               "halben kleinsten Abfrageintervall, bestätigt nach zwei Prüfungen.",
               ["loops", "checked", "interval_s", "confirm", "level"])
apiv1.endpoint("GET", "/gps/quality", "/api/gps/quality", "read",
               "GPS-Empfang über 24 h (Ampel, Satz, Gründe, Fix-Anteil, "
               "Fix-Wechsel je Stunde, Median-C/N0 der vier stärksten Satelliten, genutzte Satelliten), Zustand "
               "des Fix (stetig/unstet), Rolle des GPS (Rückfallebene, Referenz, nur beobachten) und sein "
               "größter möglicher Fehler in chrony. Ohne Position und Satellitenwinkel.",
               ["enabled", "available", "assessment", "stability", "role", "bound"])
apiv1.endpoint("POST", "/gps/bound", "/api/gps/bound", "admin",
               "Gemessenen Wert für „GPS: max. Fehler“ auf den vorsichtigen Standard (± 100 ms) zurücksetzen. "
               "Body: {\"action\": \"reset\"}. Startet die Zeitdienste neu, Eintrag im Ereignisprotokoll.",
               ["ok", "reload_triggered", "delay"])
apiv1.endpoint("GET", "/gps/antenna", "/api/gps/antenna", "read",
               "Antennen-Test: laufende und gespeicherte Messungen (Fix-Anteil, C/N0 der vier stärksten, "
               "Satelliten) und der Vergleich zweier Messungen. Bleibt lokal, ohne Satellitenwinkel.",
               ["test", "results", "comparison", "default_seconds"],
               {"a": "id der ersten Messung (Standard: vorletzte)", "b": "id der zweiten (Standard: letzte)"})
apiv1.endpoint("POST", "/gps/antenna", "/api/gps/antenna", "admin",
               "Antennen-Test steuern. Body: {\"action\": \"start\", \"label\": \"Fensterbank\", \"seconds\": 300} "
               "(60–900 s), {\"action\": \"stop\"} oder {\"action\": \"delete\", \"id\": …}.",
               ["test", "results", "comparison", "default_seconds"])

apiv1.endpoint("GET", "/gnss", "/api/gnss", "read",
               "GNSS-Störungserkennung: Stufe (ok, hinweis, warnung, stoerung), Signale (C/N0-Einbruch, gleichmäßige "
               "Signale, GPS geht laut chrony falsch, Zeitabweichung zu den NTS-Quellen, Positionssprung in Metern) und die GPS-Sperre. "
               "Ohne Koordinaten und Satellitenwinkel.",
               ["enabled", "mode", "stage", "stage_label", "signals", "time", "position", "cn0", "lock"])
apiv1.endpoint("POST", "/gnss", "/api/gnss", "admin",
               "GPS-Sperre von Hand: {\"action\": \"lock\"} bzw. {\"action\": \"unlock\"} (chronyc selectopts), "
               "{\"action\": \"relearn\"} lernt Referenzposition und Zeitabstand neu. Jede Aktion steht im "
               "Ereignisprotokoll.", ["stage", "lock"])
apiv1.endpoint("GET", "/netgps", "/api/netgps", "read",
               "GPS im Netz: Geräte im eigenen Netz, die Zeit vom GPS per NTP liefern, mit Zustand (state: ok, waiting, loop, "
               "unsynced, no_answer, false, no_gps, lost, off, server_off), Abweichung und counting (zählt mit). hints: few, minsources, nts. "
               "Dazu Schnipsel für den Raspberry Pi. Schickt nichts ins Netz.",
               ["devices", "hints", "blocked", "undo", "server_ip", "snippets", "limits"])
apiv1.endpoint("POST", "/netgps", "/api/netgps", "admin",
               "Gerät prüfen und eintragen. Body: {\"action\": \"check\"|\"apply\", \"address\": …, \"kind\": \"ntpgui\"|\"chrony\"|"
               "\"other\", \"link\": \"lan\"|\"wlan\"}. apply prüft noch einmal und trägt das Gerät als „nur beobachten“ ein. "
               "\"server\": Adresse dieses Servers, damit eine Schleife auffällt. "
               "{\"action\": \"count\"|\"observe\"|\"remove\", \"address\": …} ändert es, mit \"preview\": true nur als Vorschau. "
               "{\"action\": \"undo\"} nimmt die letzte Änderung zurück. Geht es nicht, kommt 409 mit reason.",
               ["device", "preview", "effects", "changed", "restart", "reload_triggered"])
apiv1.endpoint("GET", "/autopilot", "/api/autopilot", "read",
               "Autopilot: Stufe, was ntp-gui von selbst tut (automations), offene und geplante Vorschläge und Protokoll. "
               "Texte stehen als Kennungen darin. Fragt weder chronyd noch das Netz.",
               ["mode", "mode_source", "readonly", "automations", "proposals", "log"])
apiv1.endpoint("POST", "/autopilot", "/api/autopilot", "admin",
               "Vorschlag übernehmen, ablehnen oder einen Schritt zurücknehmen. Body: {\"action\": \"apply\"|\"dismiss\"|"
               "\"undo\", \"id\": Nummer}. Geht es gerade nicht, kommt 409. Die Stufe änderst du über POST /settings "
               "(autopilot_mode).", ["ok", "id", "state", "restart"])

apiv1.endpoint("GET", "/holdover", "/api/holdover", "read",
               "Freilauf-Test: laufender Test (Fortschritt, Zeitfehler gegen die Messreferenzen), Vorprüfung "
               "und die letzten Ergebnisse („Die Uhr hält X ms in Y h“).",
               ["active", "run", "check", "results", "defaults"])
apiv1.endpoint("POST", "/holdover", "/api/holdover", "admin",
               "Freilauf-Test starten oder abbrechen. Body: {\"action\": \"start\", \"hours\": 2, "
               "\"include_network\": true, \"limit_ms\": 10} (1–24 h, 1–1000 ms) oder {\"action\": \"abort\"}. "
               "Wählt die Quellen per chronyc selectopts ab und stellt sie danach automatisch zurück.",
               ["active", "run", "results"])

apiv1.endpoint("GET", "/temperature", "/api/temperature", "read",
               "Temperatur und Frequenz: gewählter Sensor, gefundene Sensoren, Paare (Zeit, °C, ppm) aus dem "
               "Verlauf und Kennzahlen (Dauer, Spanne, Korrelation). ntp-gui misst nur und gleicht nichts aus.",
               ["available", "setting", "reason", "sensor", "celsius", "candidates", "pairs", "summary"],
               {"range": "Zeitraum in Sekunden (Standard 7 Tage, höchstens 30 Tage)",
                "points": "Höchstzahl der Paare, 100–3000 (Standard 1500)"})
apiv1.endpoint("GET", "/clockquality/allan", "/api/clockquality/allan", "read",
               "Allan-Abweichung (überlappend) der Systemuhr, berechnet aus der Quarz-Frequenz, die chrony im "
               "Verlauf gelernt hat. Je τ (s, log-gestuft bis ¼ der Messdauer) Wert als Bruchteil "
               "(1e-9 = 1 ppb), 68-%-Bereich (lo, hi), unabhängige Paare n und „short“ (τ unter 15 min: zeigt "
               "vor allem, wie chrony nachregelt). Dazu Einordnung (summary) und Datenbasis (tau0, span, "
               "coverage). 10 min zwischengespeichert.",
               ["available", "reason", "source", "unit", "tau0", "span", "samples", "coverage", "points",
                "summary", "short_tau", "resolution", "cached"])
apiv1.endpoint("GET", "/leap", "/api/leap", "read",
               "Schaltsekunden: TAI−UTC, letzte und angekündigte Schaltsekunde, Ablaufdatum und "
               "Prüfsumme der leap-seconds.list, Leap-Status von chrony.",
               ["available", "path", "tai_utc", "last_leap_date", "next_leap_date", "expires_date", "days_left",
                "expired", "hash_ok", "level", "reason", "chrony_leap"])
apiv1.endpoint("GET", "/time", None, "read",
               "Zeit für die Vollbild-Uhr (/clock): Empfangszeit (t1) und Sendezeit (t2) des Servers in Unix-Sekunden, "
               "dazu Synchronstatus, Genauigkeit, Art der Quelle und das "
               "Datum der nächsten angekündigten Schaltsekunde (leap_next). "
               "Mit „Vollbild-Uhr ohne Anmeldung“ (clock_public) ohne Login und über jeden Host-Namen erreichbar, "
               "dann ohne Quellennamen. profiles_rev ändert sich, sobald ein Uhr-Profil gespeichert wird. "
               "ptp_state nennt nur den Zustand von PTP (off, down, master, locked, acquiring, passive, fault, "
               "unknown), nie Grandmaster-Kennung oder Schnittstelle. holdover: Die Serveruhr läuft ohne "
               "Referenz weiter (true/false, null = unbekannt), holdover_seconds: seit wie vielen Sekunden. "
               "signal ist das On-Air/REC-Signal (off, on_air, rec, gesetzt über POST /api/v1/clock/signal), "
               "signal_rev ändert sich mit jedem Wechsel. tai_utc ist der heutige Abstand TAI−UTC in "
               "Sekunden (null ohne lesbare Liste).",
               ["t1", "t2", "synchronised", "level", "accuracy", "stratum", "leap", "leap_next", "tai_utc",
                "source_kind", "source", "public", "zone", "profiles_rev", "ptp_state", "holdover", "holdover_seconds",
                "signal", "signal_rev"])
apiv1.endpoint("GET", "/clock/profile", None, "read",
               "Ein Profil der Vollbild-Uhr (/clock?p=name): Voreinstellung oder im Dashboard gespeichert. "
               "Enthält nur Titel und Anzeigewerte (params, wie in der Adresse). Mit „Vollbild-Uhr "
               "ohne Anmeldung“ (clock_public) ohne Login lesbar, sonst mit Leserecht.",
               ["name", "title", "params", "builtin", "profiles_rev"],
               {"p": "Profilname, 1–32 Zeichen aus a–z, 0–9 und Bindestrich (ohne p: Namen der Voreinstellungen)"})

# 1.6 (T3): Willkommens-Assistent – Zustand, Prüfpunkte und Checkliste; Schreiben nur mit Verwaltungsrecht.
apiv1.endpoint("GET", "/setup", "/api/setup", "read",
               "Willkommens-Assistent: Erststart oder Update, Einrichtung abgeschlossen oder nicht, Prüfpunkte aus "
               "dem Hardware-Check (Volume, SYS_TIME, GPS, Pi-Zustand) mit Abhilfe und die Checkliste der "
               "Übersicht. Liest nur.",
               ["install", "done", "auto_open", "hint", "readonly", "can_write", "checks", "checklist", "sources",
                "gps", "clients", "notify"])
apiv1.endpoint("POST", "/setup", "/api/setup", "admin",
               "Zustand des Assistenten ändern. Body: {\"action\": \"done\"} (Einrichtung abgeschlossen), \"never\" "
               "(abgeschlossen, auch die Checkliste nicht mehr zeigen), "
               "\"close_hint\" (Hinweis „Einrichtung prüfen“ schließen), \"close_checklist\" (Checkliste schließen) "
               "oder \"reset\" (wieder anzeigen). Ändert keine Einstellungen.",
               ["install", "done", "hint_closed", "checklist_closed"])

# 1.13: Hinweis „Was ist neu“ nach einem Versionswechsel quittieren (steht in /api/status unter ui.version_change).
apiv1.endpoint("POST", "/version/notice", "/api/version/notice", "admin",
               "Hinweis „Was ist neu“ nach einem Versionswechsel schließen. Body: {\"action\": \"close\"}. "
               "Ändert keine Einstellungen.",
               ["closed"])

apiv1.endpoint("GET", "/update", "/api/update", "read",
               "Update-Hinweis (opt-in, Einstellung update_check): installierte und neueste Version auf GitHub, "
               "Update vorhanden, „Achtung beim Update“, übersprungene Versionen mit ihren "
               "Achtung-Zeilen und README-Abschnitten (skipped), letzte und nächste "
               "Prüfung. Ausgeschaltet geht keine Anfrage nach außen.",
               ["enabled", "current", "current_valid", "latest", "available", "attention", "skipped", "last_attempt",
                "last_success", "error", "next_check", "releases_url", "changelog_url", "automation"])

# Ohne Anmeldung erreichbar, wenn „Vollbild-Uhr ohne Anmeldung“ an ist: nur die Uhrseite, ihre
# statischen Dateien (kein Inhalt aus der Konfiguration) und /api/v1/time.
# 1.6 (T6): Designs, Ton und Sprache brauchen clockkit.js, util.js und i18n.js samt Sprachkatalogen –
# alles feste Texte und Code, nichts aus Konfiguration oder Status.
# Studiouhr A6: Profile lesen (/api/v1/clock/profile, nur Allowlist-Felder) und der Link-Baukasten (clocklink.js).
# Studiouhr B1: Rechnungen der Timecode-Anzeige (clocktc.js) – nur Code.
# Studiouhr C: Spielereien (clockextras.js: Eieruhr, Pomodoro, eingebaute Countdowns, Nachtmodus) – nur Code.
# 1.13: Ampel im Symbol des Browser-Tabs (tabstate.js) – nur Code.
CLOCK_PUBLIC_PATHS = {"/clock", "/api/v1/time", "/api/v1/clock/profile", "/static/app.css", "/static/clock.css",
                      "/static/js/clock.js", "/static/js/clocksync.js", "/static/js/clockkit.js",
                      "/static/js/clockfaces.js", "/static/js/clockcount.js", "/static/js/clocklink.js",
                      "/static/js/clocktc.js", "/static/js/clockworld.js", "/static/js/clockextras.js",
                      "/static/js/tabstate.js",
                      "/static/js/util.js", "/static/js/i18n.js", "/static/i18n/de.json", "/static/i18n/en.json"}

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",  # Sprachkataloge (static/i18n)
    ".woff2": "font/woff2",                      # Schriften (static/fonts)
    ".txt": "text/plain; charset=utf-8",         # Lizenztexte der Schriften
}
# Schriften ändern sich nie unter demselben Namen – sonst lüde jeder Seitenaufruf sie neu, mit sichtbarem Schriftwechsel.
CACHED_SUFFIXES = {".woff2": "private, max-age=2592000"}


# ---------------------------------------------------------------------------
# Datensammlung
# ---------------------------------------------------------------------------

def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def collect_sample() -> dict:
    tracking = chrony.tracking()
    events.note_tracking(tracking)  # B4: Plausibilität fürs Aufräumen – außerhalb von events._LOCK
    stats = chrony.serverstats()
    sample: dict = {
        "t": int(time.time()),
        "offset": tracking.get("system_time_offset"),
        "rms": tracking.get("rms_offset"),
        "freq": tracking.get("frequency_ppm"),
        "skew": tracking.get("skew_ppm"),
        "root_delay": tracking.get("root_delay"),
        "root_dispersion": tracking.get("root_dispersion"),
        "stratum": tracking.get("stratum"),
        "served": stats.get("ntp_packets_received"),
        "clients": len(chrony.clients()),
        "sources": {},
    }
    sources = chrony.merged_sources()
    for source in sources:
        name = source.get("name")
        if name:
            entry = {"o": source.get("offset"), "s": source.get("state"),
                     "k": source.get("mode"), "j": source.get("std_dev")}
            # 1.13: „n“ = ohne Messung (Reach 0 bzw. „?“/„x“ ohne Messreihe) – der Offset ist dann
            # chronycs 0 bzw. ein alter Wert und darf weder ins Diagramm noch in Mittelwerte.
            if not historymod.source_has_measurement(source):
                entry["n"] = 1
            sample["sources"][name] = entry
    # Freilauf auch dann, wenn chronyd einem Server folgt, der selbst keine Quelle hat (timeline.sample_state).
    if reference_state(tracking, sources) in sharedtime.FREE_RUNNING:
        sample["hold"] = 1
    try:
        temp = thermal.MONITOR.sample(settings.values().get("temp_sensor"))
    except Exception:  # Sensor weg – der Messpunkt entsteht trotzdem
        temp = None
    if temp is not None:
        sample["temp"] = temp
    # 1.6 (T4): Unterspannung/Drosselung am Pi – entprellte Ereignisse, ein Feld im Verlauf; wirft nie.
    pi_value = pistate.severity(pistate.MONITOR.sample(events.emit))
    if pi_value is not None:
        sample["pi_state"] = pi_value
    if gps.enabled():
        g = gps.status()
        sample["gps"] = {"used": _num(g.get("satellites_used")), "seen": _num(g.get("satellites_seen")),
                         "hdop": _num(g.get("hdop")), "snr": _num(g.get("snr_avg")),
                         "mode": _num(g.get("mode")), "cn4": _num(g.get("cn0_top4"))}
    if ptp.enabled():
        p = ptp.status()
        metrics = p.get("log_metrics") or {}
        sample["ptp"] = {
            "offset_ns": _num(p.get("offset_ns")),
            "delay_ns": _num(p.get("meanPathDelay")) or _num(metrics.get("path_delay_ns")),
            "freq_ppb": _num(metrics.get("freq_ppb")),
            "rms_ns": _num(metrics.get("rms_ns")),
        }
    return sample


# Erkennt Quellenwechsel, GPS-Fix verloren/wieder da und PPS-Ausfälle → Ereignisprotokoll.
# 1.5.4: Schwacher Empfang laut 24-h-Bewertung gilt gleich nach dem Start – keine Einzelmeldungen.
def _ptp_gm_label(ident: str) -> str:
    """Kurze Kennung eines PTP-Grandmasters für Ereignisse: HMAC mit dem lokalen Schlüssel der Benachrichtigungen
    (bleibt über Neustarts gleich), sonst mit einem Schlüssel nur für diesen Lauf. Nie die Clock-ID selbst."""
    try:
        keyed = notify.target_id("ptp-gm", ident)
    except Exception:
        keyed = None
    return keyed[:6] if keyed else statewatch.gm_label(ident)


STATE_WATCH = statewatch.StateWatcher(events.emit, weak_reception=lambda: gpsquality.reception_weak(HISTORY),
                                      gm_label=_ptp_gm_label)


def ptp_public(cfg: dict) -> dict:
    """PTP-Zustand für das Dashboard; in der Rolle „Grandmaster“ mit dem Kürzel eines zweiten Grandmasters."""
    status = ptp.status()
    if status.get("enabled") and cfg.get("ptp_mode") == "master":
        status["foreign_gm"] = STATE_WATCH.ptp_foreign()
    return status


def ptp_track() -> None:
    """PTP-Spur (1.15): Portzustand, Grandmaster und Offset-Alarm. Ohne PTP keine Spur. Wirft nie."""
    try:
        cfg = settings.values()
        status = ptp.status() if cfg.get("ptp_enable") else None
        starting = bool(status) and restartctl.starting("ptp4l")
        if status:
            status = {**status, **ptp.foreign_state()}
        STATE_WATCH.ptp(status, cfg.get("ptp_alarm_ns"), cfg.get("ptp_mode") == "master", starting)
    except Exception as exc:  # die Spur darf die Messung nie aufhalten
        print(f"[web] PTP-Spur nicht ausgewertet: {exc}", flush=True)


def collector() -> None:
    restored = HISTORY.load()
    if restored:
        print(f"[web] Verlauf wiederhergestellt: {restored} Messpunkte", flush=True)
    while True:
        try:
            sample = collect_sample()
            HISTORY.add(sample)
            HISTORY.save()
            timeline.warm_report(HISTORY)  # Tagesbericht für gestern im Hintergrund, einmal am Tag; wirft nie
            sourcereport.warm(HISTORY)     # Quellen-Zeugnis (7 Tage) im Hintergrund, stündlich; wirft nie
            daystats.tick(HISTORY)         # Tageswerte für den Jahreskalender im Hintergrund; wirft nie
            STATE_WATCH.sample(sample)
            ptp_track()
            clientdev.tick()       # Wem gehört welche Adresse? Vor den Alarmen; wirft nie
            client_alarms()
            clients3.tick(settings.values(), events.emit)  # Regeln je Gerät, Inventar, Stundenwerte; wirft nie
            gpsquality.note_offset(settings.values())  # Offset-Änderung merken (Schranke, Kalibrierung)
            autocal.maybe_tick()   # höchstens einmal pro Stunde, wirft nie
            gpsquality.maybe_tick(settings.values)  # Fehlerschranke GPS ohne PPS, stündlich, wirft nie
            restartctl.tick()      # gesammelte automatische Neustarts anwenden (Obergrenze je Tag), wirft nie
        except Exception as exc:  # ein Messfehler darf den Thread nie beenden
            print(f"[web] Messung fehlgeschlagen: {exc}", flush=True)
        diskwatch.WATCH.tick()   # getrennt von der Messung: gerade ein voller Datenträger lässt sie scheitern; wirft nie
        tracking, sources = None, None
        try:
            tracking, sources = chrony.tracking(), chrony.detailed_sources()
        except Exception as exc:
            print(f"[web] Quellen nicht gelesen: {exc}", flush=True)
        sourcereport.note_names(sources)      # Name je Adresse für die Quellen-Bewertung; wirft nie
        note_clock_extra(tracking, sources)   # Herkunft der Zeit, PTP-Zustand und Holdover merken; wirft nie
        try:
            # Als PTP-Grandmaster die angekündigte Uhrqualität an den Zustand von chrony anpassen.
            ptp.update_grandmaster(settings.values(), tracking, sources, reference_state_now(tracking))
        except Exception as exc:
            print(f"[web] Grandmaster-Daten nicht gesetzt: {exc}", flush=True)
        try:
            interval = float(settings.values()["history_interval"])
        except Exception:
            interval = 10.0
        time.sleep(max(2.0, interval))


# 1.5: Schleifen-Erkennung je Quelle (DNS-Umschreibung / NAT-Umleitung ohne Ausnahme für ntp-gui).
LOOP_GUARD = loopguard.LoopGuard(events.emit, prober=enforce.probe_many, tracker=chrony.tracking)


def host_addresses() -> list[str]:
    """Eigene Adressen: alle Interfaces (/proc/net, je Namensraum) plus die Adressen des Hostnamens."""
    out: list[str] = loopguard.interface_addresses()
    try:
        for _family, _, _, _, sockaddr in socket.getaddrinfo(socket.gethostname(), None):
            if sockaddr[0] not in out:
                out.append(sockaddr[0])
    except (socket.gaierror, UnicodeError):
        pass
    return out


def loop_check() -> None:
    """Schleifen-Prüfung im Takt des halben kleinsten Poll-Intervalls (wirft nie)."""
    try:
        if not LOOP_GUARD.due():
            return
        cfg = settings.values()
        LOOP_GUARD.check(chrony.detailed_sources(), chrony.tracking(), host_addresses(), cfg.get("ntp_port", 123))
    except Exception as exc:  # die Prüfung darf die Messung nie aufhalten
        print(f"[web] Schleifen-Prüfung fehlgeschlagen: {exc}", flush=True)


def loop_guard_runner(stop: threading.Event | None = None) -> None:
    """Eigener Takt für die Schleifen-Prüfung (halbes kleinstes Poll-Intervall, 10–60 s) –
    unabhängig vom Verlaufs-Takt (history_interval bis 600 s), damit „≤ 2 Poll-Intervalle“ gilt."""
    stop = stop or threading.Event()
    while not stop.is_set():
        loop_check()
        stop.wait(min(loopguard.MAX_INTERVAL, max(1.0, LOOP_GUARD.seconds_until_due())))


CLIENT_ALARMS_KEY = "client_alarms"   # notify_meta: Adressen mit offenem Client-Alarm (überlebt Neustart)
_CLIENT_ALARMS: dict = {"loaded": False, "saved": None}


def _client_alarms_persist(restamp: bool = False) -> None:
    """Offene Client-Alarme sichern bzw. nach dem Start einmal übernehmen (notify_meta, mit Zeitstempel:
    nach mehr als notify.STATE_MAX_AGE ohne Dashboard gelten sie nicht mehr)."""
    saved = _CLIENT_ALARMS["saved"]
    if saved is None:
        saved = _CLIENT_ALARMS["saved"] = notify.SavedState(CLIENT_ALARMS_KEY)
    if not _CLIENT_ALARMS["loaded"]:
        _CLIENT_ALARMS["loaded"] = True
        try:
            STATE_WATCH.restore_client_alarms(saved.load() or [])
        except (ValueError, TypeError, RecursionError):
            pass
        return
    saved.save(STATE_WATCH.client_alarm_ips(), restamp=restamp)


def client_alarms() -> None:
    """Alarm-Schwelle für Client-Uhren (clients_alarm_ms) prüfen – Ereignis „clients“."""
    try:
        if not _CLIENT_ALARMS["loaded"]:
            _client_alarms_persist()
        threshold = settings.values().get("clients_alarm_ms") or 0
        if not threshold:
            STATE_WATCH.clients({}, 0)
            _client_alarms_persist()
            return
        # Titel nur mit der Adresse (egress pseudonymisiert sie): Ein eigener Name im gespeicherten
        # Titel bliebe nach Umbenennen/Löschen 90 Tage stehen und ginge dann ungefiltert hinaus.
        # Den Namen setzt erst die Anzeige ein (/api/events → display_title).
        # 1.5: Geräte mit eigener Schwelle prüft clients3 (Regeln je Gerät); stumme bleiben lokal.
        rule_map = clients3.rules()
        clients = clientdev.alarm_clients(clientmon.status()["clients"])
        STATE_WATCH.clients(clients3.global_alarm_filter(clients, rule_map), threshold,
                            fmt=clientinfo.fmt_offset, data_for=clientdev.event_data,
                            handover=clients3.own_threshold_ips(rule_map))
        _client_alarms_persist()
    except Exception as exc:  # ein Alarm darf die Messung nie aufhalten
        print(f"[web] Alarm für Client-Uhren nicht geprüft: {exc}", flush=True)


LEAP_WATCH = leap.Watch(events.emit, lambda since: events.query(since=since, kinds=["leap"], limit=50))


def leap_check() -> None:
    """Ereignis leap/warn, wenn die Schaltsekunden-Liste bald abläuft (wirft nie)."""
    try:
        LEAP_WATCH.check(leap.status(settings.values()))
    except Exception as exc:
        print(f"[web] Schaltsekunden-Liste nicht geprüft: {exc}", flush=True)


# 1.13: Ablauf des NTS-Zertifikats als Ereignis cert/warn|crit (30/14/7/1 Tage, abgelaufen) und „behoben“.
CERT_WATCH = certwatch.NtsCertWatch(events.emit, lambda since: events.query(since=since, kinds=["cert"], limit=200))


def cert_check() -> None:
    """Ereignis zum Ablauf des NTS-Zertifikats (wirft nie). Ohne chronyc-Aufruf (stats={})."""
    try:
        CERT_WATCH.check(chrony.nts_server_status(settings.values(), stats={}))
    except Exception as exc:
        print(f"[web] NTS-Zertifikat nicht geprüft: {exc}", flush=True)


HARDWARE_FIRST_DELAY = 5.0
HARDWARE_INTERVAL = 300.0


def hardware_refresher(stop: threading.Event | None = None) -> None:
    """Erzeugt den Hardware-Bericht im Hintergrund, damit Hinweise und Metriken
    Daten haben, ohne dass eine Anfrage auf die PPS-Probe (≈ 1 s) wartet."""
    stop = stop or threading.Event()
    if stop.wait(HARDWARE_FIRST_DELAY):
        return
    while True:
        try:
            STATE_WATCH.hardware(hardware.report(settings.values(), refresh=True))
        except Exception as exc:  # die Prüfung darf das Dashboard nie stören
            print(f"[web] Hardware-Prüfung fehlgeschlagen: {exc}", flush=True)
        leap_check()
        cert_check()
        if stop.wait(HARDWARE_INTERVAL):
            return


def ingest_events() -> None:
    """Übernimmt die Ereignisse des Supervisors (RUN_DIR/events.jsonl) und des DNS-Weiterleiters
    (events.jsonl in NTPGUI_REQUEST_DIR, wenn der ohne root läuft) ins Protokoll. Wirft nie."""
    paths = [os.path.join(RUN_DIR, "events.jsonl")]
    request_dir = os.environ.get("NTPGUI_REQUEST_DIR")
    if request_dir and os.path.abspath(request_dir) != os.path.abspath(RUN_DIR):
        paths.append(os.path.join(request_dir, "events.jsonl"))
    for path in paths:
        try:
            events.ingest_supervisor(path)
        except Exception as exc:  # nie den Thread verlieren
            print(f"[web] Ereignisse des Supervisors nicht gelesen: {exc}", flush=True)


def events_ingester(stop: threading.Event | None = None, interval: float = EVENTS_INTERVAL) -> None:
    """Liest die Ereignisse im festen Takt ein, zuletzt noch einmal beim Beenden (save_and_exit)."""
    stop = stop or threading.Event()
    while True:
        ingest_events()
        if stop.wait(interval):
            return


def recording_status() -> dict:
    """Zustand der Aufzeichnung für die Diagnose-Seite – ohne vollen Dateipfad."""
    raw = providers.status()
    out = {key: raw.get(key) for key in ("active", "until", "started", "bytes", "entries", "stopped",
                                         "reason", "max_seconds", "max_bytes", "replay")}
    path = raw.get("path")
    out["file"] = os.path.basename(path) if path else None
    out["available"] = bool(path and os.path.isfile(path))
    out["ends"] = raw.get("until")     # Namen, die pages/diagnose.js liest
    out["size"] = raw.get("bytes")
    return out


def clock_control() -> dict:
    """Läuft chronyd mit -x? Liest die Kommandozeile aus /proc."""
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/comm", encoding="utf-8") as handle:
                if handle.read().strip() != "chronyd":
                    continue
            with open(f"/proc/{entry}/cmdline", "rb") as handle:
                args = handle.read().split(b"\0")
        except OSError:
            continue
        return {"clock_control": b"-x" not in args, "chronyd_pid": int(entry)}
    return {"clock_control": None, "chronyd_pid": None}


_IANA_NAME = re.compile(r"^(UTC|[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+){1,2})$")


def iana_timezone(env: dict | None = None, localtime: str = "/etc/localtime",
                  timezone_file: str = "/etc/timezone") -> str | None:
    """IANA-Name der Zeitzone des Servers: TZ-Variable, sonst /etc/timezone, sonst das Ziel des Links
    /etc/localtime (…/zoneinfo/Europe/Berlin). None, wenn nichts davon einen gültigen Namen liefert
    (POSIX-Angaben wie „CET-1CEST,M3.5.0,M10.5.0/3“ kennt Intl nicht)."""
    env = os.environ if env is None else env

    def ok(name: Any) -> str | None:
        name = str(name or "").strip().lstrip(":")
        if name.startswith("posix/") or name.startswith("right/"):
            name = name.split("/", 1)[1]
        return name if _IANA_NAME.match(name) and ".." not in name else None
    tz = env.get("TZ")
    if tz:
        tz = str(tz).lstrip(":")
        if "/zoneinfo/" in tz:
            tz = tz.split("/zoneinfo/", 1)[1]
        return ok(tz)
    try:
        with open(timezone_file, encoding="utf-8") as handle:
            name = ok(handle.readline())
        if name:
            return name
    except OSError:
        pass
    try:
        target = os.path.realpath(localtime)
    except OSError:
        return None
    if "/zoneinfo/" in target:
        return ok(target.split("/zoneinfo/", 1)[1])
    return None


def chrony_client_row(addr: str | None) -> dict | None:
    """Zeile aus „chronyc clients“ zu einer (bereinigten) Adresse – für Detailseite und Gerätepass."""
    if addr is None:
        return None
    return next((c for c in chrony.clients() if clientinfo.clean_ip(c.get("address")) == addr), None)


def troubleshoot_view(ip) -> dict:
    """Fehlersuche für eine Adresse: sammelt nur Lokales (chronyc, eigene Messung, /proc) – nichts geht ins Netz."""
    addr = troubleshoot.clean_target(ip)
    cfg = settings.values()
    rows = chrony.clients()
    row = next((c for c in rows if clientinfo.clean_ip(c.get("address")) == addr), None)
    mon = clientmon.status()
    others = [c.get("address") for c in rows if (c.get("ntp_packets") or 0) > 0] + list(mon.get("clients") or {})
    tracking = chrony.tracking()
    if tracking:
        tracking = {**tracking, "reference_state": reference_state_now(tracking, interval=cfg.get("history_interval"))}
    return troubleshoot.run(addr, cfg, tracking=tracking, chrony_row=row, entry=clientmon.client(addr),
                            listeners=troubleshoot.udp_listeners(int(cfg["ntp_port"])),
                            net_mode=devices.network_mode(), gateway=clientmon.default_gateway(),
                            others=[a for a in others if a])


# POST-Pfade, die nichts ändern (Recht „read“, auch bei WEB_READONLY).
READ_ONLY_POSTS = frozenset({"/api/clients/outputcheck"})
# Enge Schlüsselrechte für genau einen Endpunkt (apiv1) → Rechte, die diesen Endpunkt nutzen dürfen.
NARROW_SCOPES = {
    "clock": ("clock", "admin"),                       # On-Air-Signal der Uhr setzen
    "summary": ("summary", *apikeys.READ_SCOPES),      # Kurzzustand für eigene andere Instanzen
    "check": ("check", *apikeys.READ_SCOPES),          # Prüf-Endpunkt für das Monitoring
    "backup": ("backup", "admin"),                     # Sicherung abholen (Download und Liste)
}


def outputcheck_view(text, host_header: str | None = None) -> dict:
    """Ausgabe prüfen: eigene Adressen (Interfaces, Adresse dieser Instanz, Verbund) und Namen (Rechnername,
    NTS-Name, Verbund, Host der Anfrage) sammeln – ohne Namensauflösung – und den Text auswerten."""
    addresses = set(owndevices.own_addresses())
    names: set = set(diagnostics.own_hostnames())
    names.add(settings.values().get("nts_server_name") or "")
    for peer in peers.list_addresses():
        try:
            names.add(urlparse(str(peer.get("url") or "")).hostname or "")
            names.add(peer.get("nts_name") or "")
        except ValueError:
            continue
    if host_header and len(host_header) <= 300:
        try:
            names.add(urlparse("//" + host_header).hostname or "")
        except ValueError:
            pass
    return outputcheck.analyze(text, outputcheck.own_targets(addresses, names), time.time())


def system_info(cfg: dict) -> dict:
    info = {
        "hostname": socket.gethostname(),
        "time": time.time(),
        "timezone": time.strftime("%Z"),
        # Abstand zu UTC in Sekunden: Die Abkürzung oben („CEST“) kennt Intl im Browser nicht – damit
        # zeigt die Kopfzeile die Uhrzeit des Servers statt der des Browsers.
        "utc_offset": time.localtime().tm_gmtoff,
        # IANA-Name der Zeitzone („Europe/Berlin“), falls bekannt: Damit formatiert der Browser jedes
        # Ereignis sommerzeitrichtig; utc_offset gilt nur für jetzt und bleibt der Rückfall.
        "tz_name": iana_timezone(),
        "uptime_seconds": int(time.monotonic() - START_MONO),
        "title": cfg["web_title"],
        "refresh_seconds": cfg["web_refresh_seconds"],
        "ntp_port": cfg["ntp_port"],
        "version": VERSION,
        "addresses": [],
    }
    info.update(clock_control())
    try:
        with open("/proc/uptime", encoding="utf-8") as handle:
            info["host_uptime_seconds"] = int(float(handle.read().split()[0]))
    except OSError:
        pass
    try:
        for _family, _, _, _, sockaddr in socket.getaddrinfo(socket.gethostname(), None):
            if sockaddr[0] not in info["addresses"]:
                info["addresses"].append(sockaddr[0])
    except socket.gaierror:
        pass
    return info


def reload_status() -> dict:
    try:
        with open(os.path.join(RUN_DIR, "reload.json"), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {"state": "unknown"}


SERVICE_LABELS = {"chronyd": "chronyd (NTP)", "gpsd": "gpsd (GPS)", "ptp4l": "ptp4l (PTP)",
                  "phc2sys": "phc2sys (PTP-Uhr ↔ Systemuhr)", "dnsfwd": "dnsfwd (DNS für ntp-gui)",
                  "web": "Dashboard"}
SERVICE_STATES = {"running", "restarting", "failed", "stopped"}


def services_status() -> dict:
    """Zustand der Dienste aus RUN_DIR/services.json (schreibt der Supervisor).

    Fehlt die Datei oder ist sie kaputt (z. B. Dashboard ohne Supervisor
    gestartet), gibt es ein leeres Ergebnis – das Dashboard läuft trotzdem.
    """
    try:
        with open(os.path.join(RUN_DIR, "services.json"), encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return {}
    entries = raw.get("services") if isinstance(raw, dict) else None
    if not isinstance(entries, dict):
        return {}
    out: dict = {}
    for name, entry in entries.items():
        if not isinstance(entry, dict):
            continue
        state = entry.get("state")
        restarts = entry.get("restarts")
        out[str(name)] = {
            "state": state if state in SERVICE_STATES else "unknown",
            "restarts": restarts if isinstance(restarts, int) and not isinstance(restarts, bool) else 0,
            "last_exit": entry.get("last_exit") if isinstance(entry.get("last_exit"), int) else None,
            "since": entry.get("since") if isinstance(entry.get("since"), (int, float)) else None,
            "pid": entry.get("pid") if isinstance(entry.get("pid"), int) else None,
            "optional": entry.get("optional") is True,
            # Soll laut Einstellungen laufen? Ältere services.json ohne das Feld: „stopped“ = absichtlich aus.
            "enabled": (entry["enabled"] if isinstance(entry.get("enabled"), bool)
                        else state in SERVICE_STATES and state != "stopped"),
            "next_retry": entry.get("next_retry") if isinstance(entry.get("next_retry"), (int, float)) else None,
            "message": str(entry.get("message") or ""),
            "label": SERVICE_LABELS.get(str(name), str(name)),
        }
    return out


# Hinweis-Schlüssel → Schlüssel, deren Anwesenheit ihn überflüssig macht (gleiche
# Ursache, schon ausführlicher gemeldet). Explizit statt Textvergleich.
INSIGHT_SUPPRESSED_BY = {
    # Läuft gpsd nicht, meldet "gpsd antwortet nicht" das Problem bereits; der
    # Hardware-Hinweis zum Empfänger wäre ein zweiter Eintrag für dieselbe Ursache.
    "hw_gps_usb": {"gpsd_down"},
}


def combine_insights(*lists: list[dict]) -> list[dict]:
    """Hinweislisten zusammenführen: doppelte Schlüssel und unterdrückte Hinweise
    (INSIGHT_SUPPRESSED_BY) entfernen, Reihenfolge beibehalten."""
    merged = [item for items in lists for item in items]
    keys = {item.get("key") for item in merged}
    out, seen = [], set()
    for item in merged:
        key = item.get("key")
        if (key is not None and key in seen) or INSIGHT_SUPPRESSED_BY.get(key, set()) & keys:
            continue
        seen.add(key)
        out.append(item)
    return out


def service_insights(services: dict, now: float | None = None) -> list[dict]:
    """Hinweise zu ausgefallenen Diensten (nur die optionalen startet der Supervisor neu)."""
    now = time.time() if now is None else now
    out: list[dict] = []
    for name, svc in services.items():
        label = svc.get("label") or name
        note = f" Letzte Meldung: {svc['message']}" if svc.get("message") else ""
        exit_text = f" (Exit-Code {svc['last_exit']})" if svc.get("last_exit") is not None else ""
        if name == "dnsfwd" and svc.get("state") in ("restarting", "failed"):
            out.append({
                "level": "warn", "key": f"service_{name}",
                "title": f"{label} ist ausgefallen" + (" und wird neu gestartet" if svc.get("state") == "restarting" else ""),
                "text": f"Der DNS-Weiterleiter hat sich beendet{exit_text}.{note} Bis er wieder läuft, nutzt der "
                        "Container seinen ursprünglichen DNS. Namen lösen sich weiter "
                        "auf, aber ohne deine eigenen Server. Den Grund nennt das Container-Log, z. B. Port 53 "
                        "belegt.",
                "action": "settings",
            })
            continue
        if svc.get("state") == "restarting":
            attempt = (svc.get("restarts") or 0) + 1  # restarts = bisherige Neustarts, dieser ist der nächste
            retry = svc.get("next_retry")
            wait = f" Nächster Versuch in etwa {max(0, int(retry - now))} s." if isinstance(retry, (int, float)) else ""
            out.append({
                "level": "warn", "key": f"service_{name}",
                "title": f"{label} ist ausgefallen und wird neu gestartet (Versuch {attempt})",
                "text": f"Der Dienst hat sich beendet{exit_text}. ntp-gui startet ihn neu, mit immer "
                        "längerer Pause. "
                        f"Die übrigen Zeitdienste laufen weiter.{wait or note} Häufige Ursache: Das Gerät "
                        "(GPS-Empfänger, Netzwerkkarte) ist abgesteckt oder im Container nicht freigegeben.",
                "action": "hardware",
            })
        elif svc.get("state") == "failed":
            out.append({
                "level": "crit", "key": f"service_{name}",
                "title": f"{label} läuft nicht",
                "text": f"Der Dienst ist eingeschaltet, läuft aber nicht{exit_text}.{note} Fehlt ein Gerät, "
                        "startet der Dienst von selbst, sobald es wieder da ist (Prüfung "
                        "alle 30 s). Prüfe auf der Hardware-Seite, ob der Container das Gerät sieht. "
                        "Speicherst du die Einstellungen, starten die Dienste neu.",
                "action": "hardware",
            })
    return out


RELOAD_REQUEST = "reload.request"
RELOAD_CHRONYD_REQUEST = "reload-chronyd.request"


def trigger_reload() -> bool:
    """Bittet den Supervisor, die Zeitdienste neu zu starten: Anforderungsdatei in RUN_DIR, die
    seine Hauptschleife alle 2 s prüft.

    Früher per SIGHUP. Traf das Signal die bash genau beim Auswerten eines „$( … )“ (z. B. während
    ein Dienst gerade startete), verlor ihr Parser den Faden („trap: unexpected EOF while looking
    for matching `)'“) – und der Supervisor samt Container beendete sich. Eine Datei kann das nicht.

    Ein angeforderter Neustart startet auch ptp4l neu: restartctl.note_restart merkt sich das, damit die
    PTP-Spur (statewatch) in der Anlaufzeit keine Alarme meldet.
    """
    requested = _request_reload(RELOAD_REQUEST)
    if requested:
        restartctl.note_restart("all")
    return requested


def trigger_reload_chronyd() -> bool:
    """Nur chronyd neu laden (Konfiguration neu erzeugen, nur chronyd neu starten): für Änderungen, die nur
    chrony.conf betreffen – die automatische GPS-Fehlerschranke und der automatisch kalibrierte Offset.
    gpsd, ptp4l, phc2sys und dnsfwd laufen weiter: Der GPS-Fix muss nicht neu einrasten, und der
    DNS-Weiterleiter meldet einen bekannten Ausfall nicht bei jeder Anpassung erneut."""
    return _request_reload(RELOAD_CHRONYD_REQUEST)


def _request_reload(name: str) -> bool:
    return _write_request(name, f"{time.time():.3f}\n")


NTS_CA_REQUEST = "nts-ca.request"
NTS_SCAN_SECONDS, NTS_REPLACE_SECONDS = 10.0, 60.0
_NTS_REQUESTED: dict[str, float] = {}
_NTS_LOCK = threading.Lock()


def request_nts(action: str, seconds: float) -> tuple[bool, int]:
    """Anforderung an ntsca.py im Supervisor („scan“ oder „replace“): (angenommen, Wartezeit in s)."""
    with _NTS_LOCK:
        now = time.monotonic()
        wait = _NTS_REQUESTED.get(action, float("-inf")) + seconds - now
        if wait > 0:
            return False, math.ceil(wait)
        # Eine noch nicht abgeholte Anforderung nicht überschreiben („scan“ direkt nach „replace“).
        if os.path.lexists(os.path.join(os.environ.get("NTPGUI_REQUEST_DIR") or RUN_DIR, NTS_CA_REQUEST)):
            return False, 2
        if not _write_request(NTS_CA_REQUEST, action):
            return False, 0
        _NTS_REQUESTED[action] = now
        return True, 0


def nts_found() -> dict:
    """Suchergebnis von ntsca.py – nur die bekannten Felder."""
    empty = {"scanned": None, "truncated": False, "traefik": False, "items": []}
    try:
        with open(os.path.join(RUN_DIR, "nts-found.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data.get("scanned"), int):
            return empty
        keys = ("id", "cert", "key", "names", "issuer", "not_after", "reason", "usable")
        return {"scanned": data["scanned"], "truncated": bool(data.get("truncated")),
                "traefik": bool(data.get("traefik")),
                "items": [{key: item.get(key) for key in keys} for item in data["items"]]}
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return empty


CONFIG_LOCKED = "Das Dashboard darf den Ordner /config nicht lesen. Gib ihn auf dem Host mit chmod 755 frei."


def nts_certificate(cfg: dict, can_replace: bool) -> dict:
    """GET /api/nts/certificate."""
    source = settings.nts_cert_source(cfg)
    own = chrony.nts_own_status(cfg)
    custom = os.path.isfile(confgen.CUSTOM_CHRONY)
    out = {"enabled": bool(cfg.get("nts_server_enable")), "source": "custom" if custom else source["source"],
           "fixed": None if custom else source["fixed"], "name": cfg.get("nts_server_name") or "",
           "state": None, "reason": None, "names": [], "not_after": None, "renew_at": None,
           "ca": {"not_after": own["ca_not_after"], "fingerprint": own["ca_fingerprint"]}
           if own["ca_fingerprint"] else None,
           "readonly": env_flag("WEB_READONLY"), "can_replace": can_replace}
    if out["source"] == "own":
        out.update(state=own["state"], reason=own["reason"], names=[own["name"]] if own["name"] else [],
                   not_after=own["not_after"], renew_at=own["renew_at"])
    elif out["source"] == "files":
        status = chrony.nts_server_status(cfg, stats={})
        out.update(names=status.get("names") or [], not_after=status.get("not_after"))
    return out


def _write_request(name: str, text: str) -> bool:
    supervisor = os.path.join(RUN_DIR, "supervisor.pid")
    if not os.path.exists(supervisor):
        return False  # kein Supervisor (Entwicklung, Tests) – niemand würde die Datei lesen
    # Nur in das eigene Verzeichnis (NTPGUI_REQUEST_DIR): RUN_DIR gehört dem Supervisor (root).
    path = os.path.join(os.environ.get("NTPGUI_REQUEST_DIR") or RUN_DIR, name)
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(path + ".tmp", path)
        return True
    except OSError:
        return False


MAX_PASSWORD_FILE = 4096


def env_credentials() -> dict:
    """Zugang aus der Umgebung: WEB_USER und WEB_PASSWORD bzw. WEB_PASSWORD_FILE (z. B. Docker Secret).

    Rückgabe: user, password (beide "" = nicht gesetzt), error (Text, wenn die Angaben unvollständig oder
    unlesbar sind – dann gilt fail-closed, siehe auth_info), defaulted_user (nur ein Passwort gesetzt:
    Benutzer „admin“), from_file.
    """
    user = os.environ.get("WEB_USER", "").strip()
    password = os.environ.get("WEB_PASSWORD", "")
    path = os.environ.get("WEB_PASSWORD_FILE", "").strip()
    out = {"user": "", "password": "", "error": None, "defaulted_user": False, "from_file": bool(path)}
    if path:
        try:
            with open(path, "rb") as handle:
                raw = handle.read(MAX_PASSWORD_FILE + 1)
            if len(raw) > MAX_PASSWORD_FILE:
                raise ValueError("zu groß")
            password = raw.decode("utf-8").rstrip("\r\n")
        except (OSError, ValueError, UnicodeDecodeError):
            out["error"] = "WEB_PASSWORD_FILE ist gesetzt, die Datei aber nicht lesbar"
            return out
        if not password:
            out["error"] = "WEB_PASSWORD_FILE ist gesetzt, die Datei aber leer"
            return out
    if password and not user:
        user = "admin"
        out["defaulted_user"] = True
    if user and not password:
        out["error"] = "WEB_USER ist gesetzt, aber kein WEB_PASSWORD bzw. WEB_PASSWORD_FILE"
        return out
    weak = settings.password_weakness(password, user) if password and require_auth() else None
    if weak:
        # Mit WEB_REQUIRE_AUTH (VPS) gilt ein schwaches Passwort aus der Umgebung als nicht gesetzt – wie im
        # Dashboard, das solche Passwörter ablehnt. Ohne WEB_REQUIRE_AUTH bleibt es bei der Warnung.
        out["error"] = (f"Das Passwort aus der Umgebung ist zu schwach ({weak}) und gilt mit WEB_REQUIRE_AUTH=true "
                        f"nicht. Nötig sind mindestens {settings.RECOMMENDED_LENGTH} Zeichen, kein Beispielwert, nicht gleich "
                        "dem Benutzernamen")
        return out
    out["user"], out["password"] = user, password
    return out


def require_auth() -> bool:
    """WEB_REQUIRE_AUTH=true: ohne Zugang (Passwort) bleibt das Dashboard gesperrt (VPS-Betrieb)."""
    return env_flag("WEB_REQUIRE_AUTH")


def auth_info() -> dict:
    """Stand der Anmeldung: enabled, source ("env"|"gui"|None), user, locked (+ reason), weak (nur env).

    locked: kein Zugang gesetzt, aber einer verlangt (WEB_REQUIRE_AUTH) oder die Angaben aus der Umgebung
    sind unvollständig/unlesbar – dann ist das Dashboard gesperrt statt offen (fail-closed).
    """
    env = env_credentials()
    if env["user"] and env["password"]:
        # gui_overridden: Ein im Dashboard gesetztes Passwort gilt nicht, solange eines aus der Umgebung gesetzt
        # ist (ab 1.9 genügt dafür WEB_PASSWORD allein) – Start-Log und Einstellungsseite sagen es.
        return {"enabled": True, "source": "env", "user": env["user"], "locked": False,
                "weak": bool(settings.password_weakness(env["password"], env["user"])),
                "gui_overridden": bool(settings.stored_credentials())}
    broken = settings.load_error()
    if broken:
        # settings.json nicht lesbar: Ein dort gesetztes Passwort wäre still weg – gesperrt statt offen.
        return {"enabled": False, "source": None, "user": None, "locked": True, "reason": broken,
                "code": "settings_unreadable"}
    stored = settings.stored_credentials()
    if stored:
        return {"enabled": True, "source": "gui", "user": stored["user"], "locked": False}
    if env["error"]:
        return {"enabled": False, "source": None, "user": None, "locked": True, "reason": env["error"]}
    if require_auth():
        return {"enabled": False, "source": None, "user": None, "locked": True,
                "reason": "WEB_REQUIRE_AUTH=true ist gesetzt, aber noch kein Zugang"}
    return {"enabled": False, "source": None, "user": None, "locked": False}


def auth_public(info: dict, ident: dict | None) -> dict:
    """auth_info() für eine Antwort: den Benutzernamen nur für eine Anmeldung mit Benutzer/Passwort – ein
    API-Schlüssel (auch „read“) braucht ihn nicht. login: diese Anfrage kam mit Benutzer/Passwort."""
    kind = (ident or {}).get("kind")
    out = {k: v for k, v in info.items() if k != "user" or kind == "basic"}
    out["login"] = kind == "basic"
    return out


def _visible_rows(rows: list[dict]) -> list[dict]:
    """Zeilen aus „chronyc clients“ ohne entfernte Geräte und ohne verlassene Adressen."""
    try:
        return clientdev.visible_rows(rows)
    except Exception as exc:  # noqa: BLE001 – lieber eine Zeile zu viel als gar keine
        print(f"[web] Verlassene Adressen nicht gefiltert: {type(exc).__name__}", flush=True)
        return rows


def _visible(clients: dict) -> dict:
    try:
        return clientdev.visible(clients)
    except Exception as exc:  # noqa: BLE001
        print(f"[web] Verlassene Adressen nicht gefiltert: {type(exc).__name__}", flush=True)
        return clients


def build_status() -> dict:
    cfg = settings.values()
    tracking = chrony.tracking()
    tracking_kind = chrony.last_tracking_error()   # je Thread gemerkt: gehört zu genau dieser Abfrage
    if tracking:
        # Woher die Zeit wirklich kommt (sharedtime.STATES), null = keine Aussage.
        tracking = {**tracking, "reference_state": reference_state_now(tracking, interval=cfg.get("history_interval"))}
    clients = _visible_rows(chrony.clients())
    status = {
        "system": system_info(cfg),
        "tracking": tracking,
        "sources": chrony.detailed_sources(),
        "activity": chrony.activity(),
        "serverstats": chrony.serverstats(),
        "clients": clients,
        "client_count": len(clients),
        "ptp": ptp_public(cfg),
        "gps": gps.status(),
        "nts_server": chrony.nts_server_status(cfg),
        "services": services_status(),
        "dns": dnsfwd.api_status(cfg),
        "chrony_running": bool(tracking),
        # 1.14: Warum chronyd nicht antwortet, als Code (CHRONY_TIMEOUT, CHRONY_UNREACHABLE …) – für die Meldung.
        "chrony_error": None if tracking else {"code": chrony.error_code(tracking_kind) or "CHRONY_UNREACHABLE"},
        "update": _update_status(),
        "config": {key: cfg[key] for key in (
            "gps_enable", "gps_device", "gps_offset", "gps_delay", "gps_select", "gps_refid", "gps_bound_mode",
            "gps_pps_device", "ptp_enable", "ptp_interface", "ptp_mode", "ptp_time_stamping",
            "ntp_minsources", "serve_unsynced", "allow_networks", "ntp_port", "phc2sys_enable",
            "phc_refclock")},
        "ui": {
            "readonly": env_flag("WEB_READONLY"),
            "auth": auth_public(auth_info(), None),  # Benutzername ergänzt der Handler nur für Basic
            "storage": settings.storage_info(),
            "reload": reload_status(),
            # 1.6 (T3): Assistent von selbst öffnen (Erststart) bzw. Hinweis „Einrichtung prüfen“ (Update).
            "setup": onboarding.brief(env_flag("WEB_READONLY")),
            # 1.13: einmaliger Hinweis „Was ist neu“ nach einem Versionswechsel (Downgrade: Warnung).
            "version_change": versionwatch.brief(env_flag("WEB_READONLY")),
            "move_done": umzug.finished(),   # Karte „Umzug fertig“ (Einzelheiten: GET /api/move)
        },
    }
    # GPS-Seite: wirklich aktiver PPS-Refclock und der Delay, den chrony nutzt (gemessen/Standard).
    status["config"]["gps_bound"] = gpsquality.status_hint(cfg)
    # Übersicht: Rolle des GPS, Empfangsampel (24 h) und „unstet“ in einer Kurzfassung.
    try:
        status["gps_summary"] = gpsquality.overview(cfg, HISTORY, status["sources"], STATE_WATCH.gps_stability())
    except Exception:
        status["gps_summary"] = None
    leap_info = leap.status(cfg, tracking)
    status["leap"] = _leap_summary(leap_info)
    # 1.5.3: Einstellungsseite fragt nach, bevor Speichern chronyd neu startet (bräche den Test ab).
    try:
        status["holdover_active"] = holdover.TEST.running()
    except Exception:
        status["holdover_active"] = False
    status["notify"] = _notify_summary()
    status["restarts"] = restartctl.status()   # 1.12: automatische Neustarts (Zahl, Grenze, wartend)
    # Rückfrage vor einem Neustart von Hand: Es gibt andere eigene Server, aber keiner meldet sich als bereit.
    status["restart_alone"] = peers.other_ready() is False
    status["heartbeat"] = _heartbeat_status()
    status["mqtt"] = _mqtt_status()
    status["autopilot"] = autopilot.summary()
    status["insights"] = combine_insights(insights.build(status, cfg),
                                          insights.storage_insights(diskwatch.WATCH.snapshot()),
                                          insights.exposure_insights(cfg, clients, clientmon.default_gateway(),
                                                                     devices.network_mode()),
                                          loopguard.insights(LOOP_GUARD.loops()),
                                          insights.dns_insights(status["dns"], cfg, status["sources"],
                                                                status["system"].get("addresses") or [],
                                                                enforce.last_loops(),
                                                                bool(cfg.get("enforce_hostnames"))
                                                                or enforce.check_ran()),
                                          service_insights(status["services"]),
                                          hardware.cached_insights(cfg),
                                          leap.insights(leap_info),
                                          backup.insights(bool(cfg.get("backup_nightly"))),
                                          updatecheck.insights(status["update"]),
                                          gpsquality.insights(status.get("gps_summary")),
                                          gnssguard.insights(gnssguard.GUARD.status(cfg)),
                                          _netgps_insights(cfg, status["sources"], status["tracking"]),
                                          holdover.insights(holdover.TEST.status()),
                                          webtransport.WATCH.insights(cfg.get("trusted_proxies")),
                                          _shared_time_insights(cfg),
                                          _report_insights(status["sources"], cfg))
    global _last_insights
    _last_insights = (time.monotonic(), status["insights"])
    return status


def _netgps_insights(cfg: dict, sources: list, tracking: dict) -> list[dict]:
    try:
        return netgps.insights(cfg, sources, tracking)
    except Exception:  # noqa: BLE001 – ein Fehler hier darf den Status nicht kosten
        return []


def netgps_payload(host_header: str | None) -> dict:
    """GET /api/netgps: Geräte mit Zustand (aus chronyd), Hinweise und die Schnipsel für den Pi. Schickt kein Paket."""
    cfg = settings.values()
    rows = netgps.devices(cfg)
    sources, tracking = (chrony.detailed_sources(), chrony.tracking()) if rows else ([], {})
    host = netgps.host_address(host_header)
    server_ip = owndevices.server_ip() or host or next((d["server"] for d in rows if d.get("server")), "")
    blocked = "readonly" if env_flag("WEB_READONLY") else "custom" if os.path.isfile(confgen.CUSTOM_CHRONY) else None
    return {"devices": netgps.status(cfg, sources, tracking, host=host), "hints": netgps.hints(cfg), "blocked": blocked,
            "undo": netgps.undo_ready(cfg), "server_ip": server_ip, "snippets": netgps.snippets(server_ip),
            "limits": {"devices": netgps.MAX_DEVICES}}


def _shared_time_insights(cfg: dict) -> list[dict]:
    """Hinweis „Reihenfolge der Server prüfen“ – nur mit Platz, sonst wird „Meine Server“ nicht gelesen."""
    if sharedtime.place(cfg) is None:
        return []
    try:
        return insights.shared_time_insights(cfg, peers.partner_entries())
    except Exception:  # noqa: BLE001
        return []


def _report_insights(sources: list[dict] | None = None, cfg: dict | None = None) -> list[dict]:
    """1.14: Hinweise aus dem zwischengespeicherten Quellen-Zeugnis (7 Tage) – rechnet nie selbst; neu berechnet
    wird im Takt der Messung (sourcereport.warm). Nur für Quellen, die chrony gerade kennt: Eine entfernte Quelle
    bleibt sonst bis zu 7 Tage im Zeugnis. Meldet chrony gar keine Quelle (nicht erreichbar), wird nicht gefiltert."""
    try:
        current = {str(s.get("name")) for s in sources or [] if isinstance(s, dict) and s.get("name")} or None
        report = sourcereport.cached()
        # 1.21: Schon nur beobachtet, oder der Autopilot schlägt es gerade vor: kein zweiter Hinweis dazu.
        observed = autopilot.quiet_sources(report, settings.values() if cfg is None else cfg)
        return insights.source_report_insights(report, current, observed)
    except Exception:  # noqa: BLE001 – ein Fehler im Zeugnis darf den Status nicht kosten
        return []


# Diagnosepaket: die zuletzt angezeigten Hinweise (das Dashboard fragt den Status alle paar
# Sekunden ab). Ist die Liste älter, wird der Status einmal neu gebaut.
HINTS_MAX_AGE = 60.0
_last_insights: tuple[float, list] | None = None


def current_insights() -> list:
    cached = _last_insights
    if cached and time.monotonic() - cached[0] <= HINTS_MAX_AGE:
        return cached[1]
    return build_status()["insights"]


diagnostics.set_hints_source(current_insights)


def _leap_summary(info: dict) -> dict:
    """Kurzfassung der Schaltsekunden-Liste für die Übersicht (volle Angaben: /api/leap)."""
    return {key: info.get(key) for key in ("available", "source", "level", "reason", "days_left", "expired",
                                            "expires_date", "tai_utc")}


def _heartbeat_status(full: bool = False) -> dict:
    """Zeitwächter-Ping für Übersicht und Benachrichtigungsseite (wirft nie). Ohne full keine Adresse."""
    try:
        return heartbeat.status(full)
    except Exception:
        return {"enabled": False}


def _mqtt_status(full: bool = False) -> dict:
    """MQTT-Anbindung (wirft nie). Ohne full weder Broker noch Hinweis auf Zugangsdaten."""
    try:
        return mqtt.status(full)
    except Exception:
        return {"enabled": False, "connected": False}


def heartbeat_state() -> str:
    """„down“, sobald die Übersicht einen kritischen Hinweis zeigt (wie die rote Ampel), sonst „up“."""
    items = current_insights()
    return "down" if any(isinstance(i, dict) and i.get("level") == "crit" for i in items or []) else "up"


def _notify_summary() -> dict:
    """Kanäle und Zustellstand für die Übersicht – nur Zähler, keine Namen, Adressen oder Tokens."""
    try:
        channels = notify.api_status().get("channels") or []
    except Exception:
        channels = []
    enabled = [c for c in channels if c.get("enabled")]
    failing = [c for c in enabled if (c.get("status") or {}).get("state") == "error"]
    return {"channels": len(channels), "enabled": len(enabled), "failing": len(failing)}


def setup_payload(readonly: bool, can_write: bool) -> dict:
    """GET /api/setup (1.6, T3): Prüfpunkte aus dem Hardware-Check (zwischengespeichert, 30 s) und Checkliste."""
    cfg = settings.values()
    try:
        report = hardware.report(cfg)
    except Exception:  # der Assistent darf am Hardware-Check nie scheitern
        report = None
    try:
        channels = len(notify.list_channels())
    except Exception:
        channels = 0
    return onboarding.summary(cfg, report, settings.storage_info(), chrony.tracking(), len(chrony.clients()),
                              channels, readonly, can_write)


def _update_status() -> dict:
    """Update-Hinweis (wirft nie; ausgeschaltet nur {"enabled": False, …} ohne Netz)."""
    try:
        return updatecheck.checker(VERSION).status()
    except Exception:
        return {"enabled": False, "available": False}


# ---------------------------------------------------------------------------
# Vollbild-Uhr und Temperatur
# ---------------------------------------------------------------------------

# Refids, die als Art der Quelle öffentlich gezeigt werden dürfen (eigene Refids sind Einstellungen).
KNOWN_REFIDS = {"GPS": "GPS", "PPS": "GPS + PPS", "NMEA": "GPS", "GNSS": "GNSS", "PHC": "PTP", "PTP": "PTP",
                "SHM0": "GPS", "SHM1": "GPS + PPS", "DCF": "DCF77"}
# chrony vergibt ohne „refid“ den Treibernamen plus Nummer (PHC0, PHC1 …) – so schreibt confgen den PHC-Refclock.
_DRIVER_REFID = re.compile(r"^(PHC|SHM|PPS|SOCK)(\d+)$")
_DRIVER_KIND = {"PHC": "PTP", "SHM": "GPS", "PPS": "GPS + PPS", "SOCK": "GPS"}


def report_titles(titles: list) -> list:
    """Ereignistitel für den Wochen-/Monatsbericht (1.15) durch den Datenschutzfilter (Zweck „report“, eigene Namen
    wie beim Diagnosepaket): Adressen als Pseudonym, eigene Host- und Gerätenamen ersetzt. Bleibt nach dem Filter
    noch ein Fund, fällt der Titel weg (None) – Zeit, Art und Stufe bleiben."""
    cfg = settings.values()
    sanitizer = egress.Sanitizer("report", diagnostics._known_names(cfg), diagnostics._known_values(cfg))
    out = []
    for title in titles:
        clean = sanitizer.text(str(title or ""))
        out.append(None if egress.check_no_leaks(clean) else clean)
    return out


def source_kind(ref: str, cfg: dict | None = None) -> str:
    """Art einer Stratum-1-Quelle aus ihrer Refid – nie die Refid selbst (eigene Namen sind Einstellungen)."""
    ref = str(ref or "").strip().upper()
    if ref in KNOWN_REFIDS:
        return KNOWN_REFIDS[ref]
    match = _DRIVER_REFID.match(ref)
    if match:
        return _DRIVER_KIND[match.group(1)]
    gps_refid = str((cfg or {}).get("gps_refid") or "").strip().upper()
    if gps_refid and ref == gps_refid:
        return "GPS"   # confgen: refclock SHM … refid <gps_refid>; PPS hat immer die Refid „PPS“
    return "Referenzuhr"


# Studiouhr B3: Zustand von PTP als fester Wert. Aus dem Status von ptp4l wird nur der Zustand des Ports gelesen –
# Kennungen (Grandmaster, Uhr, Port), Schnittstelle und Domäne kommen hier nie vor.
PTP_STATES = ("off", "down", "master", "locked", "acquiring", "passive", "fault", "unknown")
_PTP_PORT_STATES = {"SLAVE": "locked", "MASTER": "master", "GRAND_MASTER": "master", "LISTENING": "acquiring",
                    "UNCALIBRATED": "acquiring", "PRE_MASTER": "acquiring", "INITIALIZING": "acquiring",
                    "PASSIVE": "passive", "FAULTY": "fault", "DISABLED": "fault"}
HOLDOVER_REF_MAX = 366 * 86400.0   # ältere „letzte Korrektur“ ist keine Angabe (Uhr stand beim Start auf 1970)
CLOCK_EXTRA_MAX_AGE = 300.0        # so alt darf die letzte Beobachtung des Messthreads sein, sonst „unbekannt“
# t: letzte Beobachtung (PTP), lost_t: letzte Beobachtung mit einer Aussage zum Holdover (lost, since).
# ref_state: Herkunft der Zeit (sharedtime.reference_state), ref_synced: war chronyd dabei synchron, ref_t: wann.
_CLOCK_EXTRA: dict = {"t": None, "ptp_state": "unknown", "lost": None, "since": None, "lost_t": None,
                      "ref_state": None, "ref_synced": False, "ref_t": None}
_CLOCK_EXTRA_LOCK = threading.Lock()


def ptp_state(status) -> str:
    """Zustand von PTP für /clock: einer der Werte aus PTP_STATES, sonst nichts aus ptp.status()."""
    if not isinstance(status, dict):
        return "unknown"
    if not status.get("enabled"):
        return "off"
    if not status.get("running"):
        return "down"
    port = status.get("portState")
    return _PTP_PORT_STATES.get(port, "unknown") if isinstance(port, str) else "unknown"


def reference_state(tracking, sources) -> str | None:
    """Herkunft der Zeit (sharedtime.STATES) aus Einstellungen und Auskunft der Partner. Ohne Partner wird deren
    Zustand nicht gefragt. Wirft nie; None = keine Aussage."""
    try:
        cfg = settings.values()
        info = peers.partner_info() if sharedtime.partner_addresses(cfg) else None
        return sharedtime.reference_state(tracking, sources, cfg, info)
    except Exception:
        return None


def reference_lost(tracking, sources, test_active: bool = False, was_lost: bool = False,
                   state: str | None = None) -> bool | None:
    """Läuft die Serveruhr ohne Referenz weiter (Holdover)? chronyd läuft, aber: der Holdover-Test hat die Quellen
    abgewählt, chrony gibt nur noch die eigene Uhr weiter (Inselbetrieb), oder es nennt zwar noch eine Referenz,
    hat aber keine Quelle mehr ausgewählt. None: keine Aussage – chronyc antwortete nicht (kein tracking, keine
    Quellenliste). was_lost: Zuletzt lief ein Holdover. Er endet erst, wenn wieder eine Quelle ausgewählt ist –
    auch wenn chrony die Referenz inzwischen ganz aufgegeben hat („nicht synchronisiert“). Ohne vorherigen
    Holdover ist „nicht synchronisiert“ keiner: Die Uhr war seit dem Start nie abgeglichen.
    state: Ergebnis von reference_state – im Freilauf ist auch, wer einem Server ohne Quelle folgt."""
    if not isinstance(tracking, dict) or not tracking:
        return None
    if test_active or tracking.get("local_reference") or state in sharedtime.FREE_RUNNING:
        return True
    if not isinstance(sources, (list, tuple)) or not sources:
        return None
    if any(isinstance(src, dict) and src.get("state") == "*" for src in sources):
        return False
    return bool(tracking.get("synchronised")) or bool(was_lost)


def note_clock_extra(tracking, sources, mono: float | None = None, wall: float | None = None) -> None:
    """Beobachtung des Messthreads merken: Zustand von PTP und Beginn des Holdovers. /api/v1/time liest nur diesen
    Stand (clock_extra) und startet dafür selbst keinen Prozess. Der Beginn ist die letzte Korrektur der Uhr
    (ref_time), solange chrony sie noch nennt, sonst der Moment der ersten Beobachtung. Wirft nie."""
    try:
        mono = time.monotonic() if mono is None else mono
        wall = time.time() if wall is None else wall
        try:
            state = ptp_state(ptp.status())
        except Exception:
            state = "unknown"
        try:
            test_active = holdover.TEST.running()
        except Exception:
            test_active = False
        ref_state = reference_state(tracking, sources)
        with _CLOCK_EXTRA_LOCK:
            lost = reference_lost(tracking, sources, test_active, was_lost=_CLOCK_EXTRA["lost"] is True,
                                  state=ref_state)
            _CLOCK_EXTRA.update(t=mono, ptp_state=state)
            if ref_state is not None:
                _CLOCK_EXTRA.update(ref_state=ref_state, ref_synced=bool(tracking.get("synchronised")), ref_t=mono)
            if ref_state == "partner_unknown" and not test_active:
                _CLOCK_EXTRA.update(lost=None, since=None, lost_t=mono)   # weder Freilauf noch Quelle belegt
                return
            if lost is None:
                return   # keine Aussage: Der letzte Stand bleibt (samt Beginn) und altert über lost_t
            since = _CLOCK_EXTRA["since"] if lost else None
            if lost and since is None:
                ref = tracking.get("ref_time")
                age = wall - ref if _num(ref) is not None and tracking.get("synchronised") else 0.0
                since = mono - (age if 0.0 < age < HOLDOVER_REF_MAX else 0.0)
            _CLOCK_EXTRA.update(lost=lost, since=since, lost_t=mono)
    except Exception as exc:
        print(f"[web] Zustand für die Uhr nicht bestimmt: {exc}", flush=True)


def clock_extra(mono: float | None = None, interval=None) -> dict:
    """Letzter Stand aus note_clock_extra: {"ptp_state", "holdover", "holdover_seconds"}; zu alt oder nie
    beobachtet: unbekannt. Antwortet chronyc einzelne Male nicht, gilt beim Holdover der letzte Stand weiter, bis
    auch er zu alt ist. Ist PTP ausgeschaltet, steht das sofort da (nur eine Einstellung, kein Prozess).
    interval: Messintervall (history_interval) – bei langen Intervallen gilt der Stand drei Messungen lang."""
    mono = time.monotonic() if mono is None else mono
    with _CLOCK_EXTRA_LOCK:
        seen = dict(_CLOCK_EXTRA)
    max_age = max(CLOCK_EXTRA_MAX_AGE, 3.0 * interval) if _num(interval) is not None and 0 < interval <= 3600 else CLOCK_EXTRA_MAX_AGE
    fresh = seen["t"] is not None and 0.0 <= mono - seen["t"] <= max_age
    out = {"ptp_state": seen["ptp_state"] if fresh else "unknown", "holdover": None, "holdover_seconds": None}
    try:
        if not ptp.enabled():
            out["ptp_state"] = "off"
    except Exception:
        pass
    known = seen["lost_t"] is not None and 0.0 <= mono - seen["lost_t"] <= max_age
    if known and isinstance(seen["lost"], bool):
        out["holdover"] = seen["lost"]
        if seen["lost"] and seen["since"] is not None:
            out["holdover_seconds"] = max(0, int(mono - seen["since"]))
    return out


def reference_state_now(tracking=None, mono: float | None = None, interval=None) -> str | None:
    """Letzte Herkunft der Zeit aus note_clock_extra, None = nie beobachtet oder zu alt (Grenze wie clock_extra).
    tracking: frischer Stand – was er allein schon belegt (Inselbetrieb, nicht synchron), gilt sofort und nicht erst
    nach der nächsten Messung. Hat sich „synchron“ seit der Beobachtung geändert, gilt der alte Zustand nicht mehr."""
    mono = time.monotonic() if mono is None else mono
    if tracking is not None:
        if not tracking:
            return None
        try:
            cfg = settings.values()
        except Exception:
            cfg = {}
        proven = sharedtime.reference_state(tracking, None, cfg)
        if proven is not None:
            return proven
    with _CLOCK_EXTRA_LOCK:
        seen = dict(_CLOCK_EXTRA)
    max_age = CLOCK_EXTRA_MAX_AGE
    if _num(interval) is not None and 0 < interval <= 3600:
        max_age = max(max_age, 3.0 * interval)
    if any(seen[key] is None or not 0.0 <= mono - seen[key] <= max_age for key in ("t", "ref_t")):
        return None
    if tracking is not None:
        if not seen["ref_synced"]:
            return None
        if sharedtime.partner_is_island(seen["ref_state"], tracking):
            return "island"
    return seen["ref_state"]


def clock_status(tracking: dict, cfg: dict | None = None, extra: dict | None = None) -> dict:
    """Ampel und Quelle für /clock – ohne Namen, Adressen oder Einstellungen. extra (clock_extra): Zustand von PTP
    und Holdover; übernommen werden nur feste Werte, Wahrheitswert und Sekunden."""
    running = bool(tracking)
    synced = bool(tracking.get("synchronised"))
    delay, disp = tracking.get("root_delay"), tracking.get("root_dispersion")
    accuracy = None
    if isinstance(delay, (int, float)) and isinstance(disp, (int, float)):
        offset = tracking.get("system_time_offset")
        accuracy = abs(delay) / 2 + abs(disp) + (abs(offset) if isinstance(offset, (int, float)) else 0.0)
    stratum = tracking.get("stratum") if isinstance(tracking.get("stratum"), int) else None
    if not running:
        kind, level = None, "crit"
    elif tracking.get("local_reference"):
        kind, level = "lokal (Inselbetrieb)", "warn"
    elif not synced:
        kind, level = None, "warn"
    else:
        kind = source_kind(tracking.get("ref_name"), cfg) if stratum == 1 else "NTP"
        level = "good" if accuracy is None or accuracy < 0.1 else "warn"
    extra = extra if isinstance(extra, dict) else {}
    state = extra.get("ptp_state")
    hold = extra.get("holdover") if running and isinstance(extra.get("holdover"), bool) else None
    seconds = extra.get("holdover_seconds")
    seconds = int(seconds) if hold and _num(seconds) is not None and 0 <= seconds < 1e9 else None
    return {"synchronised": synced, "running": running, "level": level, "accuracy": accuracy,
            "stratum": stratum, "leap": tracking.get("leap_status") or None, "source_kind": kind,
            "ptp_state": state if isinstance(state, str) and state in PTP_STATES else "unknown",
            "holdover": hold, "holdover_seconds": seconds}


CLOCK_CACHE_SECONDS = 1.0
_CLOCK_CACHE: dict = {"t": None, "tracking": None}
_CLOCK_CACHE_LOCK = threading.Lock()


def _clock_tracking() -> dict:
    """chronyc tracking für /api/v1/time, höchstens einmal je Sekunde.

    Viele Wanduhren (je 5 Anfragen pro Abgleich plus Status alle 5 s) und – mit
    clock_public – Anfragen ohne Anmeldung sollen nicht je einen chronyc-Prozess
    starten. t1/t2 bleiben pro Anfrage; nur der Status ist bis zu 1 s alt.
    """
    with _CLOCK_CACHE_LOCK:
        now = time.monotonic()
        if _CLOCK_CACHE["t"] is not None and now - _CLOCK_CACHE["t"] < CLOCK_CACHE_SECONDS:
            return _CLOCK_CACHE["tracking"]
        tracking = chrony.tracking()
        _CLOCK_CACHE.update(t=time.monotonic(), tracking=tracking)
        return tracking


_HEALTHZ_CACHE: dict = {"t": None, "tracking": None}
_HEALTHZ_LOCK = threading.Lock()


def _healthz_tracking() -> dict:
    """chronyc tracking für /healthz, höchstens einmal je HEALTHZ_CACHE_SECONDS.

    /healthz ist auch ohne Anmeldung erreichbar – viele Anfragen sollen nicht je einen chronyc-Prozess starten.
    Wer gleichzeitig fragt, wartet auf dieselbe Abfrage (Sperre), statt eine eigene zu starten.
    """
    with _HEALTHZ_LOCK:
        now = time.monotonic()
        if _HEALTHZ_CACHE["t"] is not None and now - _HEALTHZ_CACHE["t"] < HEALTHZ_CACHE_SECONDS:
            return _HEALTHZ_CACHE["tracking"]
        tracking = chrony.tracking()
        _HEALTHZ_CACHE.update(t=time.monotonic(), tracking=tracking)
        return tracking


READY_MAX_ERROR_DEFAULT_MS = 100.0


def ready_limit_ms() -> float:
    """Grenze der Fehlerschranke für /readyz in Millisekunden (Einstellung ready_max_error_ms bzw.
    READY_MAX_ERROR_MS). Sind die Einstellungen nicht lesbar, gilt die Umgebungsvariable oder der Standard –
    /readyz darf daran nie scheitern."""
    try:
        value = settings.values().get("ready_max_error_ms")
    except Exception:
        value = settings.env_number("READY_MAX_ERROR_MS", READY_MAX_ERROR_DEFAULT_MS, 0.001, 10000.0)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 10000:
        return READY_MAX_ERROR_DEFAULT_MS
    return float(value)


def readiness(tracking: dict, limit_ms: float, holdover: bool | None = None, state: str | None = None) -> dict:
    """Strenge Bereitschaft für /readyz: bereit nur, wenn chronyd antwortet, synchronisiert ist (kein
    Inselbetrieb, Stratum unter 16), gerade eine Quelle ausgewählt hat (kein Holdover, kein Holdover-Test) und
    die Fehlerschranke (|Offset| + Root-Dispersion + Root-Delay/2, wie chrony sie rechnet) unter der Grenze
    liegt. Fehlt einer der drei Werte oder ist er nicht lesbar, ist der Server nicht bereit.
    holdover: aus ready_holdover() – True: keine Quelle ausgewählt; None: keine Aussage, zählt nicht dagegen.
    state: aus ready_reference_state() – folgt chronyd einem anderen eigenen Server, muss belegt sein, dass dahinter
    eine Quelle steht.
    Die Antwort enthält nur Wahrheitswerte – keine Zahlen, keine Quellen, keine Grenze."""
    running = bool(tracking)
    synced = bool(running and tracking.get("synchronised"))
    selected = synced and holdover is not True and state not in sharedtime.UNPROVEN
    within = False
    if synced:
        try:
            parts = [float(tracking[key]) for key in ("system_time_offset", "root_dispersion", "root_delay")]
            error = abs(parts[0]) + abs(parts[1]) + abs(parts[2]) / 2
            within = math.isfinite(error) and error * 1000.0 < limit_ms
        except (KeyError, TypeError, ValueError):
            within = False
    ready = running and synced and selected and within
    return {"status": "ready" if ready else "not_ready", "chrony": running,
            "synchronised": synced, "source_selected": selected, "within_limit": within}


def ready_holdover() -> bool | None:
    """Holdover für /readyz: True, solange ein Holdover-Test läuft oder der Messthread zuletzt gesehen hat, dass
    chrony keine Quelle mehr ausgewählt hat (clock_extra); None ohne frische Aussage. Startet keinen Prozess und
    wirft nie."""
    try:
        if holdover.TEST.running():
            return True
    except Exception:
        pass
    try:
        try:
            interval = settings.values().get("history_interval")
        except Exception:
            interval = None
        value = clock_extra(interval=interval).get("holdover")
    except Exception:
        return None
    return value if isinstance(value, bool) else None


def ready_reference_state(tracking: dict | None = None) -> str | None:
    """Herkunft der Zeit für /readyz (reference_state_now, tracking: frischer Stand). Sind Partner eingetragen und
    fehlt eine Aussage (Neustart, gerade erst wieder synchron), gilt „partner_unknown“: Es könnte Freilaufzeit sein.
    Startet keinen Prozess und wirft nie."""
    try:
        cfg = settings.values()
    except Exception:
        cfg = {}
    try:
        state = reference_state_now(tracking, interval=cfg.get("history_interval"))
        return "partner_unknown" if state is None and sharedtime.partner_addresses(cfg) else state
    except Exception:
        return None


def _clock_leap(cfg: dict) -> dict:
    """Schaltsekunden-Angaben für /clock: {"leap_next", "tai_utc"} – öffentliche Information aus der
    leap-seconds.list (IERS Bulletin C), kein Pfad, keine Einstellung. Nie ein Fehler: im Zweifel None.

    leap_next: Datum der nächsten angekündigten Schaltsekunde (Beginn des neuen TAI−UTC, „2017-01-01“) – die Uhr
    zeigt damit am 30.6./31.12. ein kleines Banner. tai_utc: der heute gültige Abstand TAI−UTC in ganzen Sekunden
    (10 … 100) – die Nerd-Zeile rechnet damit TAI und GPS-Zeit, statt ihn fest einzubauen.
    """
    out = {"leap_next": None, "tai_utc": None}
    try:
        info = leap.status(cfg)
    except Exception:
        return out
    if not info.get("available"):
        return out
    value = info.get("next_leap_date")
    if isinstance(value, str) and len(value) == 10:
        out["leap_next"] = value
    tai = info.get("tai_utc")
    if isinstance(tai, int) and not isinstance(tai, bool) and 10 <= tai <= 100:
        out["tai_utc"] = tai
    return out


def _clock_leap_next(cfg: dict) -> str | None:
    """Datum der nächsten angekündigten Schaltsekunde für /clock (siehe _clock_leap)."""
    return _clock_leap(cfg)["leap_next"]


def _clock_tai_utc(cfg: dict) -> int | None:
    """TAI−UTC in Sekunden für /clock (siehe _clock_leap)."""
    return _clock_leap(cfg)["tai_utc"]


_CLOCK_ZONE: dict = {"t": None, "zone": None}


def _clock_zone() -> str | None:
    """IANA-Name der Zeitzone des Servers für /clock (höchstens einmal je Minute gelesen).

    Countdown-Ziele wie ?until=20:15 gelten in dieser Zone – so zeigen alle Bildschirme dasselbe Ziel, egal welche
    Zeitzone das Anzeigegerät hat. Nur ein Name wie „Europe/Berlin“ oder None, nie ein Pfad.
    """
    with _CLOCK_CACHE_LOCK:
        now = time.monotonic()
        if _CLOCK_ZONE["t"] is None or now - _CLOCK_ZONE["t"] >= 60.0:
            _CLOCK_ZONE.update(t=now, zone=iana_timezone())
        return _CLOCK_ZONE["zone"]


# Studiouhr B4: On-Air/REC-Signal. Nur im Speicher (clocksignal.py) – nach einem Neustart „off“, nie in der Sicherung.
CLOCK_SIGNAL = clocksignal.Signal()
CLOCK_SIGNAL_RATE = clocksignal.RateLimit()
BACKUP_SLOT_WAIT = 2.0   # s
BACKUP_DOWNLOAD_SLOT = threading.BoundedSemaphore(1)   # GET /api/backup: eine neue Sicherung gleichzeitig
BACKUP_BUSY_RETRY = 15   # Retry-After (s), solange eine andere Sicherung erstellt oder heruntergeladen wird
SIGNAL_TITLES = {"off": "aus", "on_air": "ON AIR", "rec": "REC"}
SIGNAL_AUDIT_TITLE = "On-Air-Signal der Uhr:"
# Einträge ins Ereignisprotokoll: Die ersten SIGNAL_AUDIT_BURST stehen sofort da (ein Abend mit vielen Wechseln), danach
# kommt je SIGNAL_AUDIT_SECONDS ein Platz nach. Wer im Sekundentakt schaltet, erzeugt also höchstens einen Eintrag je
# Minute (wie last_used der API-Schlüssel) – das Protokoll und die SD-Karte bleiben in Ruhe. Zusätzlich hält events.py
# nur die neuesten SIGNAL_AUDIT_ROWS dieser Einträge: Sie verdrängen nie andere Ereignisse aus dem Protokoll.
SIGNAL_AUDIT_BURST = 10
SIGNAL_AUDIT_SECONDS = 60.0
SIGNAL_AUDIT_ROWS = 2_000
SIGNAL_AUDIT_KEYS_MAX = 8    # so viele Schlüsselkennungen übersprungener Wechsel nennt ein Nachtrag höchstens
_SIGNAL_AUDIT: dict = {"t": None, "tokens": SIGNAL_AUDIT_BURST, "pending": None, "skipped": 0, "keys": []}
_SIGNAL_AUDIT_LOCK = threading.Lock()
events.set_quota("settings", SIGNAL_AUDIT_TITLE, SIGNAL_AUDIT_ROWS)
events.set_quota(*pingwatch.EVENT_QUOTA)
for _title in statewatch.CLIENT_EVENT_TITLES:  # von außen auslösbar: verdrängt nie andere Ereignisse
    events.set_quota("clients", _title, statewatch.CLIENT_EVENT_ROWS)
_SIGNAL_TIMERS: dict = {"audit": None, "expiry": None}
_SIGNAL_TIMERS_LOCK = threading.Lock()


def _signal_timer(name: str, delay: float | None, action=None) -> None:
    """Einen der beiden Zeitgeber des Signals neu stellen (delay None: nur abstellen). Daemon-Threads – sie halten
    das Beenden nie auf."""
    def run() -> None:
        with _SIGNAL_TIMERS_LOCK:
            if _SIGNAL_TIMERS.get(name) is timer:
                _SIGNAL_TIMERS[name] = None
        try:
            action()
        except Exception:
            pass

    with _SIGNAL_TIMERS_LOCK:
        old = _SIGNAL_TIMERS.get(name)
        if old is not None:
            old.cancel()
        _SIGNAL_TIMERS[name] = None
        if delay is None:
            return
        timer = threading.Timer(max(0.0, delay), run)
        timer.daemon = True
        _SIGNAL_TIMERS[name] = timer
        timer.start()


def signal_audit(entry: dict | None = None, mono: float | None = None) -> None:
    """Wechsel des On-Air-Signals ins Ereignisprotokoll: Zustand, Ablaufzeit und – bei einem API-Schlüssel – dessen
    Kennung. Keine Adresse des Aufrufers. Gedrosselt mit einem Vorrat: SIGNAL_AUDIT_BURST Einträge sofort, danach
    einer je SIGNAL_AUDIT_SECONDS. Ist der Vorrat leer, wird nur der letzte Stand nachgetragen, sobald wieder ein
    Platz frei ist – mit der Zahl der übersprungenen Wechsel (skipped) und den Kennungen der Schlüssel, die dabei
    geschaltet haben (api_keys). Dafür läuft ein Zeitgeber, der diese Funktion ohne entry aufruft – auch wenn gerade
    kein Bildschirm abfragt."""
    mono = time.monotonic() if mono is None else mono
    with _SIGNAL_AUDIT_LOCK:
        audit = _SIGNAL_AUDIT
        if audit["t"] is None or mono < audit["t"]:
            audit.update(t=mono, tokens=SIGNAL_AUDIT_BURST)
        else:
            gained = int((mono - audit["t"]) // SIGNAL_AUDIT_SECONDS)
            if gained > 0:
                audit["tokens"] = min(SIGNAL_AUDIT_BURST, audit["tokens"] + gained)
                audit["t"] = mono if audit["tokens"] >= SIGNAL_AUDIT_BURST else audit["t"] + gained * SIGNAL_AUDIT_SECONDS
            elif audit["tokens"] >= SIGNAL_AUDIT_BURST:
                audit["t"] = mono   # voller Vorrat: Die Wartezeit auf den nächsten Platz beginnt mit dem ersten Eintrag
        if entry is not None:
            old = audit["pending"]
            if old is not None:
                audit["skipped"] += 1
                key = old.get("api_key")
                if key is not None and key not in audit["keys"] and len(audit["keys"]) < SIGNAL_AUDIT_KEYS_MAX:
                    audit["keys"].append(key)
            audit["pending"] = entry
        if audit["pending"] is None:
            return
        if audit["tokens"] <= 0:
            _signal_timer("audit", SIGNAL_AUDIT_SECONDS - (mono - audit["t"]) + 0.02, signal_audit)
            return
        entry, skipped, keys = audit["pending"], audit["skipped"], audit["keys"]
        audit.update(tokens=audit["tokens"] - 1, pending=None, skipped=0, keys=[])
    state = entry.get("state")
    data = {"state": state}
    for key in ("ttl", "api_key", "reason", "set_by"):
        if entry.get(key) is not None:
            data[key] = entry[key]
    if skipped:
        data["skipped"] = skipped
        others = [key for key in keys if key != entry.get("api_key")]
        if others:
            data["api_keys"] = others
    title = f"{SIGNAL_AUDIT_TITLE} {SIGNAL_TITLES.get(state, 'aus')}"
    if entry.get("reason") == "ttl_changed":
        title += " – Ablaufzeit geändert" if entry.get("ttl") else " – Ablaufzeit aufgehoben"
    try:
        events.emit("settings", "info", title, data, source=entry.get("source") or "web")
    except Exception:
        pass  # das Protokoll darf das Signal nie aufhalten


def signal_expired_entry(by: Any = None) -> dict:
    """Protokolleintrag „aus, weil die Ablaufzeit um ist“ – mit dem Vermerk, wer diese Ablaufzeit gesetzt hat
    (set_by: „api“ oder „web“, bei einem API-Schlüssel dessen Kennung)."""
    entry = {"state": "off", "reason": "ttl", "source": "system"}
    if isinstance(by, dict):
        entry["set_by"] = by.get("source")
        entry["api_key"] = by.get("api_key")
    return entry


def clock_signal() -> dict:
    """{"signal", "signal_rev"} für /api/v1/time – nur der feste Wert und die Kennung des Stands."""
    try:
        now = CLOCK_SIGNAL.read()
        signal_audit(signal_expired_entry(now.get("expired_by")) if now["expired"] else None)
        return {"signal": now["signal"], "signal_rev": now["signal_rev"]}
    except Exception:
        return {"signal": "off", "signal_rev": ""}


def time_payload(received: float, public: bool) -> dict:
    """Antwort von /api/v1/time. t2 wird so spät wie möglich genommen."""
    tracking = _clock_tracking()
    try:
        cfg = settings.values()
    except Exception:
        cfg = {}
    out = clock_status(tracking, cfg, clock_extra(interval=cfg.get("history_interval")))
    out.update(_clock_leap(cfg))   # leap_next und tai_utc
    out["zone"] = _clock_zone()
    out["profiles_rev"] = clockprofiles.revision(cfg.get("clock_profiles"))
    out.update(clock_signal())
    out.update(t1=received, public=public,
               source=None if public else (str(tracking.get("ref_name") or "") or None))
    out["t2"] = time.time()
    return out


def check_payload(now: float | None = None) -> dict:
    """GET /api/v1/check: Urteil wie summary_payload (ohne Titel), Schwellen aus der Grenze für /readyz.
    Lässt sich der Zustand nicht ermitteln, UNKNOWN statt eines Fehlers – das Monitoring soll das sehen."""
    try:
        state = summary_payload(now)
        state.pop("title", None)
    except Exception:
        state = None
    out = monitorcheck.build(state, ready_limit_ms())
    # Schlussprüfung wie bei jedem Export – nur die Textfelder: Die Zahlenfelder sind in monitorcheck.build
    # typgeprüft (endliche Zahlen, Stratum, Anzahl), und ein Paar aus Abweichung und Fehlerschranke um 1 s sähe
    # für die Koordinatenerkennung wie eine Position aus – gerade dann, wenn die Uhr danebenliegt.
    if egress.check_no_leaks({key: out[key] for key in monitorcheck.TEXT_FIELDS}):
        out = monitorcheck.build(None, ready_limit_ms())
    return out


def peer_summary_payload(now: float | None = None) -> dict:
    """GET /api/v1/summary: Kurzzustand für die eigenen anderen Server – summary_payload plus summary.PEER_FIELDS."""
    out = summary_payload(now)
    try:
        cfg = settings.values()
    except Exception:
        cfg = {}
    out.update(_own_peer_fields(cfg, _clock_tracking()))
    return out


def _own_peer_fields(cfg: dict, tracking: dict) -> dict:
    ready = current_readiness(tracking)
    state = reference_state_now(tracking, interval=cfg.get("history_interval"))
    own_ca = bool(cfg.get("nts_server_enable")) and settings.nts_cert_source(cfg)["source"] == "own" \
        and not os.path.isfile(confgen.CUSTOM_CHRONY)
    return summary.peer_fields(ready["status"] == "ready", state, sharedtime.place(cfg), own_ca)


def own_group_member() -> dict:
    """Dieser Server für peers.group_state: dieselben Angaben, die er seinen anderen Servern nennt."""
    cfg, tracking = settings.values(), _clock_tracking()
    return {**_own_peer_fields(cfg, tracking), "reference": summary.reference(tracking, lambda ref: source_kind(ref, cfg))}


def summary_payload(now: float | None = None) -> dict:
    """Kurzzustand für MQTT, /api/v1/check und als Grundlage von peer_summary_payload (summary.py, feste
    Allowlist)."""
    try:
        cfg = settings.values()
    except Exception:
        cfg = {}
    tracking = _clock_tracking()
    try:
        hints = current_insights()
    except Exception:
        hints = None   # nicht ermittelbar: summary meldet dann state=unknown (nie good) und hints=null
    try:
        gps_state = gps.status() if cfg.get("gps_enable") else None
    except Exception:
        gps_state = None
    extra = clock_extra(interval=cfg.get("history_interval"))
    out = summary.build(tracking, hints, cfg, gps_state, extra, VERSION, time.time() if now is None else now,
                        lambda ref: source_kind(ref, cfg),
                        reference_state_now(tracking, interval=cfg.get("history_interval")))
    # Schlussprüfung wie bei jedem Export: Findet der egress-Filter etwas, geht der Titel nicht mit.
    if "title" in out and egress.check_no_leaks(out):
        out.pop("title", None)
    return out


def current_readiness(tracking: dict) -> dict:
    """Bereitschaft wie /readyz – auch für die eigenen anderen Server und MQTT."""
    return readiness(tracking, ready_limit_ms(), ready_holdover(), ready_reference_state(tracking))


def mqtt_flags(state: dict) -> dict:
    """Ja/Nein-Angaben für MQTT (egress.MQTT_FLAGS) zum Kurzzustand state. update_available nur mit eingeschaltetem
    Update-Hinweis; null, bis die erste Prüfung gelungen ist."""
    out = {"ready": current_readiness(_clock_tracking())["status"] == "ready",
           "problem": None if state.get("state") == "unknown" else state.get("verdict") == "crit"}
    update = _update_status()
    if update.get("enabled"):
        out["update_available"] = bool(update.get("available")) if update.get("last_success") else None
    return out


def profile_payload(name) -> tuple[dict, HTTPStatus]:
    """GET /api/v1/clock/profile?p=…: (Antwort, Status). Nur Allowlist-Felder, unbekannt → 404, Name ungültig → 400.
    Ohne p nur die Namen der festen Voreinstellungen (nie die Namen gespeicherter Profile)."""
    if name is None or name == "":
        return {"presets": list(clockprofiles.PRESETS)}, HTTPStatus.OK
    if not isinstance(name, str) or not clockprofiles.NAME_RE.fullmatch(name):
        return {"error": "Profilname: 1–32 Zeichen aus a–z, 0–9 und Bindestrich"}, HTTPStatus.BAD_REQUEST
    try:
        stored = settings.values().get("clock_profiles") or {}
    except Exception:
        stored = {}
    profile = clockprofiles.public_profile(name, stored)
    if profile is None:
        return {"error": "Profil nicht gefunden"}, HTTPStatus.NOT_FOUND
    profile["profiles_rev"] = clockprofiles.revision(stored)
    return profile, HTTPStatus.OK


TEMPERATURE_DEFAULT_RANGE = 7 * 86400.0


def temperature_payload(query: dict) -> dict:
    seconds = env_like(query.get("range"), TEMPERATURE_DEFAULT_RANGE)
    seconds = max(3600.0, min(seconds, 30 * 86400.0))
    points = int(max(100, min(env_like(query.get("points"), 1500), 3000)))
    out = thermal.MONITOR.status(settings.values().get("temp_sensor"))
    pairs = thermal.pairs_from_samples(HISTORY.query(seconds, points))
    out.update(pairs=pairs, summary=thermal.summarize(pairs), range=seconds)
    return out


# ---------------------------------------------------------------------------
# Prometheus
# ---------------------------------------------------------------------------

def _metric(lines: list[str], name: str, value, help_text: str, kind: str = "gauge", labels: str = "") -> None:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return
    if not any(line.startswith(f"# TYPE {name} ") for line in lines):
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} {kind}")
    lines.append(f"{name}{labels} {value}")


def _escape_label(value) -> str:
    """Prometheus label values escape backslash, quote and newline."""
    return opsmetrics.escape_label(value)


def build_metrics() -> str:
    tracking = chrony.tracking()
    lines: list[str] = []
    _metric(lines, "ntpgui_up", 1 if tracking else 0, "1 when chronyd answers")
    _metric(lines, "ntpgui_stratum", tracking.get("stratum"), "Stratum reported by chronyd")
    _metric(lines, "ntpgui_system_time_offset_seconds", tracking.get("system_time_offset"), "System clock offset")
    _metric(lines, "ntpgui_last_offset_seconds", tracking.get("last_offset"), "Last measured offset")
    _metric(lines, "ntpgui_rms_offset_seconds", tracking.get("rms_offset"), "Long term RMS offset")
    _metric(lines, "ntpgui_frequency_ppm", tracking.get("frequency_ppm"), "Clock frequency error")
    _metric(lines, "ntpgui_skew_ppm", tracking.get("skew_ppm"), "Estimated frequency error bound")
    _metric(lines, "ntpgui_root_delay_seconds", tracking.get("root_delay"), "Root delay")
    _metric(lines, "ntpgui_root_dispersion_seconds", tracking.get("root_dispersion"), "Root dispersion")
    _metric(lines, "ntpgui_synchronised", 1 if tracking.get("synchronised") else 0, "1 when the clock is synchronised")
    _metric(lines, "ntpgui_max_error_seconds", clock_status(tracking)["accuracy"] if tracking else None,
            "Maximum error bound of the system clock: |offset| + root dispersion + root delay / 2")
    lines.append("# HELP ntpgui_info Build information (value is always 1)")
    lines.append("# TYPE ntpgui_info gauge")
    lines.append('ntpgui_info{version="%s"} 1' % _escape_label(VERSION))

    sources = chrony.detailed_sources()
    _metric(lines, "ntpgui_sources", len(sources), "Configured time sources known to chronyd")
    _metric(lines, "ntpgui_sources_usable", sum(1 for s in sources if s.get("state") in {"*", "+"}),
            "Sources currently used by chronyd (selected or combined)")
    gps_in_net = [s for s in sources if s.get("netgps")]     # ohne Adresse: „netgps“, das zweite Gerät „netgps-2“
    names = {id(s): "netgps" if n == 1 else f"netgps-{n}" for n, s in enumerate(gps_in_net, 1)}
    labelled = [('{source="%s",mode="%s"}' % (_escape_label(names.get(id(source)) or source.get("name", "")),
                                               _escape_label(source.get("mode_label", ""))), source)
                for source in sources]
    # Je Metrik ein zusammenhängender Block über alle Quellen (Textformat: eine Familie am Stück).
    per_source = (
        ("ntpgui_source_offset_seconds", lambda s: s.get("offset"), "Offset per source"),
        ("ntpgui_source_stratum", lambda s: s.get("stratum"), "Stratum per source"),
        ("ntpgui_source_reach_percent", lambda s: s.get("reach_percent"), "Reachability per source"),
        ("ntpgui_source_jitter_seconds", lambda s: s.get("std_dev"), "Standard deviation per source"),
        ("ntpgui_source_selected", lambda s: 1 if s.get("state") == "*" else 0, "1 for the selected source"),
        ("ntpgui_source_combined", lambda s: 1 if s.get("state") in {"*", "+"} else 0, "1 when the source is used"),
        ("ntpgui_source_authenticated", lambda s: 1 if s.get("authenticated") else 0, "1 when NTS-authenticated"),
    )
    for name, value_of, help_text in per_source:
        for labels, source in labelled:
            _metric(lines, name, value_of(source), help_text, labels=labels)

    stats = chrony.serverstats()
    _metric(lines, "ntpgui_ntp_packets_received_total", stats.get("ntp_packets_received"), "NTP packets served", kind="counter")
    _metric(lines, "ntpgui_ntp_packets_dropped_total", stats.get("ntp_packets_dropped"), "NTP packets dropped", kind="counter")
    _metric(lines, "ntpgui_nts_ke_connections_accepted_total", stats.get("nts_ke_connections_accepted"), "NTS-KE connections accepted", kind="counter")
    _metric(lines, "ntpgui_clients", len(chrony.clients()), "Known NTP clients")

    gps_state = gps.status()
    if gps_state.get("enabled"):
        _metric(lines, "ntpgui_gps_running", 1 if gps_state.get("running") else 0, "1 when gpsd answers")
        _metric(lines, "ntpgui_gps_fix_mode", gps_state.get("mode"), "gpsd fix mode (0-3)")
        # Keine Satellitenzahlen und HDOP nur als Stufe: Als Zeitreihe markiert jeder Sprung den Auf- oder
        # Untergang eines Satelliten und grenzt so die Region ein (wie in der Aufzeichnung des Diagnosepakets).
        _metric(lines, "ntpgui_gps_hdop", egress.hdop_step(gps_state.get("hdop")),
                "Horizontal dilution of precision as step (upper bound 1, 2, 5, 10 or 20)")
        # Signalstärke nur als stärkster Wert: Der Mittelwert springt, wenn ein schwacher Satellit tief am
        # Horizont dazukommt oder untergeht – dieselbe Spur wie die Satellitenzahl.
        _metric(lines, "ntpgui_gps_snr_max_db", gps_state.get("snr_max"), "Strongest SNR of used satellites")
        _gps15_metrics(lines)

    ptp_state = ptp.status()
    if ptp_state.get("enabled"):
        _metric(lines, "ntpgui_ptp_running", 1 if ptp_state.get("running") else 0, "1 when ptp4l answers")
        offset = ptp_state.get("offset_ns")
        delay = ptp_state.get("meanPathDelay")
        _metric(lines, "ntpgui_ptp_offset_seconds", offset / 1e9 if isinstance(offset, (int, float)) else None, "PTP offset from master")
        _metric(lines, "ntpgui_ptp_mean_path_delay_seconds", delay / 1e9 if isinstance(delay, (int, float)) else None, "PTP mean path delay")
        _metric(lines, "ntpgui_ptp_steps_removed", ptp_state.get("stepsRemoved"), "Steps removed from the grandmaster")

    services = [('{service="%s"}' % _escape_label(name), svc) for name, svc in services_status().items()]
    # Je Metrik ein zusammenhängender Block (Prometheus-Textformat).
    for labels, svc in services:
        _metric(lines, "ntpgui_service_up", 1 if svc["state"] == "running" else 0,
                "1 when the supervised service is running", labels=labels)
    for labels, svc in services:
        _metric(lines, "ntpgui_service_enabled", 1 if svc.get("enabled", True) else 0,
                "1 when the service should run per settings (0 = switched off on purpose, e.g. GPS/PTP off)",
                labels=labels)
    for labels, svc in services:
        _metric(lines, "ntpgui_service_restarts_total", svc["restarts"],
                "Restarts of the service by the supervisor", kind="counter", labels=labels)

    nts = chrony.nts_server_status(settings.values(), stats)
    if nts.get("enabled"):
        _metric(lines, "ntpgui_nts_server_cert_days_left", nts.get("days_left"),
                "Days until the NTS server certificate expires")
        if isinstance(nts.get("days_left"), (int, float)):
            warn = nts.get("warn_days")
            if not isinstance(warn, (int, float)) or isinstance(warn, bool):
                warn = certwatch.warn_days(nts.get("not_before"), nts.get("not_after"))
            _metric(lines, "ntpgui_nts_server_cert_warn_days", warn,
                    "Remaining days below which ntp-gui warns about the NTS certificate (21, earlier for "
                    "short-lived certificates)")

    pi = pistate.MONITOR.metrics_state()
    if pi is not None:
        uv, thr = pi.get("undervoltage") or {}, pi.get("throttled") or {}
        if uv.get("now") is not None:
            _metric(lines, "ntpgui_pi_undervoltage", 1 if uv["now"] else 0,
                    "1 when the Raspberry Pi reports under-voltage right now (firmware/hwmon, last history sample)")
        if thr.get("now") is not None:
            _metric(lines, "ntpgui_pi_throttled", 1 if thr["now"] else 0,
                    "1 when the Raspberry Pi firmware throttles the CPU right now (last history sample)")
    last = thermal.MONITOR.last
    if isinstance(last.get("t"), (int, float)) and time.time() - last["t"] < 900:
        _metric(lines, "ntpgui_temperature_celsius", last.get("celsius"),
                "Temperature of the selected sensor (Uhrqualitaet, last history sample)")
    leap_info = leap.status(settings.values(), tracking)
    if leap_info.get("available") and leap_info.get("source") == "list":
        # Nur die Datei, die chrony wirklich liest – sonst meldet die Metrik ein Ablaufdatum ohne Bedeutung.
        _metric(lines, "ntpgui_leapseconds_list_days_left", leap_info.get("days_left"),
                "Days until leap-seconds.list expires (negative = expired)")
        _metric(lines, "ntpgui_tai_utc_offset_seconds", leap_info.get("tai_utc"), "TAI-UTC from leap-seconds.list")

    upd = _update_status()
    if upd.get("enabled") and upd.get("last_success"):
        _metric(lines, "ntpgui_update_available", 1 if upd.get("available") else 0,
                "1 when GitHub lists a newer ntp-gui release (opt-in update check)")
        _metric(lines, "ntpgui_update_check_last_success_timestamp_seconds", upd.get("last_success"),
                "Unix time of the last successful update check")

    loops = LOOP_GUARD.loops()
    _metric(lines, "ntpgui_source_loops", len(loops),
            "Own time sources that point back to ntp-gui (DNS rewrite / NAT redirect without exception)")
    try:
        running = 1 if holdover.TEST.state().get("active") else 0
    except Exception:
        running = None
    _metric(lines, "ntpgui_holdover_test_running", running,
            "1 while a holdover test runs (sources deselected on purpose, clients get less accurate time)")
    restarts = restartctl.status()
    _metric(lines, "ntpgui_auto_restarts_24h", restarts.get("auto_24h"),
            "Automatic chronyd restarts in the last 24 h (calibration, GPS error bound), coordinated")
    _metric(lines, "ntpgui_auto_restart_limit", restarts.get("limit"),
            "Maximum automatic chronyd restarts per 24 h; changes from the user are not limited")
    _metric(lines, "ntpgui_auto_restart_pending", 1 if restarts.get("pending") else 0,
            "1 while an automatic change waits for its chronyd restart (collecting, daily limit or holdover test)")
    _metric(lines, "ntpgui_auto_restart_limited", 1 if restarts.get("state") == "limit" else 0,
            "1 while an automatic change waits because the daily restart limit is reached")
    _hardware_metrics(lines)
    for name, value, help_text, kind, labels in opsmetrics.collect(settings.values(), STATE_WATCH):
        _metric(lines, name, value, help_text, kind=kind, labels=labels)
    return "\n".join(lines) + "\n"


GNSS_STAGE_VALUE = {"ok": 0, "hinweis": 1, "warnung": 2, "stoerung": 3}
RECEPTION_VALUE = {"green": 0, "yellow": 1, "red": 2}


def _gps15_metrics(lines: list[str]) -> None:
    """1.5: Fehlerschranke ohne PPS, Empfangsampel, „unstet“, GNSS-Stufe und GPS-Sperre."""
    cfg = settings.values()
    try:
        hint = gpsquality.status_hint(cfg)
        delay = hint.get("delay")
        _metric(lines, "ntpgui_gps_error_bound_seconds", delay / 2 if isinstance(delay, (int, float)) else None,
                "Error bound chrony assumes for the GPS refclock (delay/2; measured spread without PPS)")
    except Exception:
        pass
    try:
        summary = gpsquality.overview(cfg, HISTORY, None, STATE_WATCH.gps_stability()) or {}
        _metric(lines, "ntpgui_gps_reception_level", RECEPTION_VALUE.get(summary.get("level")),
                "GPS reception over 24 h: 0 good, 1 moderate, 2 weak (absent while unknown)")
        _metric(lines, "ntpgui_gps_unstable", 1 if summary.get("stability") == "unstet" else 0,
                "1 while the GPS fix flaps (state unstet)")
    except Exception:
        pass
    try:
        with gnssguard.GUARD.lock:
            stage = gnssguard.GUARD.stage
            locked = gnssguard.GUARD.lock_status().get("locked")
        _metric(lines, "ntpgui_gnss_stage", GNSS_STAGE_VALUE.get(stage),
                "GNSS interference detection: 0 normal, 1 hint, 2 warning, 3 disturbance")
        _metric(lines, "ntpgui_gps_locked", 1 if locked else 0,
                "1 while ntp-gui keeps the GPS deselected (chronyc selectopts +noselect)")
    except Exception:
        pass


def _hardware_metrics(lines: list[str]) -> None:
    """Nur aus dem zwischengespeicherten Hardware-Bericht – /metrics wartet nie auf PPS-Proben."""
    getter = getattr(hardware, "cached_report", None)
    try:
        rep = getter() if callable(getter) else getattr(hardware, "_REPORT", None)
    except Exception:  # Bericht kaputt → Metriken ohne Hardwareteil
        return
    if not isinstance(rep, dict):
        return
    for pps in rep.get("pps") or []:
        if isinstance(pps, dict) and pps.get("dev"):
            _metric(lines, "ntpgui_pps_live", 1 if pps.get("state") == "live" else 0,
                    "1 when pulses arrive on the PPS device", labels='{device="%s"}' % _escape_label(pps["dev"]))
    for row in rep.get("matrix") or []:
        if isinstance(row, dict) and row.get("key") and row.get("status"):
            labels = '{key="%s",status="%s"}' % (_escape_label(row["key"]), _escape_label(row["status"]))
            _metric(lines, "ntpgui_hardware_capability", 1, "Result of the hardware check per capability",
                    labels=labels)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

class AuthCache:
    """PBKDF2 kostet auf einem Pi spürbar Zeit – geprüfte Zugänge kurz merken."""

    def __init__(self, clock=time.monotonic) -> None:
        self._ok: dict[str, float] = {}  # Schlüssel → gültig bis (monotonic: Uhrsprünge zählen nicht)
        self._lock = threading.Lock()
        self._generation = 0  # erhöht bei jedem clear()
        self.clock = clock

    def generation(self) -> int:
        """Stand vor einer Prüfung – remember() merkt nur, wenn seitdem kein clear() lief."""
        with self._lock:
            return self._generation

    def known(self, header: str) -> bool:
        key = hashlib.sha256(header.encode()).hexdigest()
        with self._lock:
            return self._ok.get(key, 0) > self.clock()

    def remember(self, header: str, generation: int | None = None) -> None:
        key = hashlib.sha256(header.encode()).hexdigest()
        now = self.clock()
        with self._lock:
            if generation is not None and generation != self._generation:
                return  # Passwort inzwischen geändert: Prüfung mit dem alten Stand nicht merken
            self._ok = {k: v for k, v in self._ok.items() if v > now}
            self._ok[key] = now + 300

    def forget(self, header: str) -> None:
        key = hashlib.sha256(header.encode()).hexdigest()
        with self._lock:
            self._ok.pop(key, None)

    def check(self, header: str, verify) -> bool:
        if self.known(header):
            return True
        if verify():
            self.remember(header)
            return True
        return False

    def clear(self) -> None:
        with self._lock:
            self._ok.clear()
            self._generation += 1


AUTH_CACHE = AuthCache()


def auth_cache_key(header: str, info: dict) -> str:
    """Schlüssel für AUTH_CACHE. Bei WEB_PASSWORD_FILE gehört der Stand der Datei dazu: Ändert sich das
    Passwort in der Datei, gilt ein gemerkter Zugang mit dem alten nicht weiter."""
    key = header + "|" + str(info.get("source"))
    path = os.environ.get("WEB_PASSWORD_FILE", "").strip()
    if info.get("source") == "env" and path:
        try:
            st = os.stat(path)
            key += f"|{st.st_ino}:{st.st_size}:{st.st_mtime_ns}"
        except OSError:
            key += "|-"
    return key


class SingleFlight:
    """Gleiche Prüfungen bündeln: Kommt derselbe Anmeldekopf mehrmals gleichzeitig (Seite mit mehreren
    Abrufen), prüft nur die erste Anfrage; die übrigen warten auf deren Ergebnis statt selbst zu prüfen."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._calls: dict[str, dict] = {}

    def do(self, key: str, fn, timeout: float):
        """Ergebnis von fn() – für Wartende das der laufenden Prüfung; None, wenn sie zu lange dauert."""
        digest = hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()
        with self._lock:
            call = self._calls.get(digest)
            leader = call is None
            if leader:
                call = {"done": threading.Event(), "result": None}
                self._calls[digest] = call
        if not leader:
            return call["result"] if call["done"].wait(timeout) else None
        try:
            call["result"] = fn()
        finally:
            with self._lock:
                self._calls.pop(digest, None)
            call["done"].set()
        return call["result"]


AUTH_FLIGHT = SingleFlight()


# --- Schutz vor DNS-Rebinding -------------------------------------------------

# Namen, die keine fremde Webseite für sich auf eine LAN-Adresse zeigen lassen
# kann: reservierte bzw. nie öffentlich vergebene Endungen. Bewusst NICHT dabei:
# ".fritz.box" – ".box" ist eine echte, öffentlich vergebene Endung (fritz.box war
# schon fremd registriert). Wer das Dashboard über name.fritz.box öffnet, trägt
# WEB_ALLOWED_HOSTS=*.fritz.box ein oder setzt ein Passwort.
LOCAL_HOST_SUFFIXES = (".localhost", ".local", ".lan", ".home.arpa", ".internal", ".home", ".corp",
                       ".localdomain", ".intranet", ".private", ".speedport.ip")
_REJECTED_HOSTS: set[str] = set()
_REJECTED_LOCK = threading.Lock()


# --- Fehlercodes im Log (1.14) ------------------------------------------------------------------------------
# JSON-Fehlerantworten auf erkannte Anfragen (Anmeldung bzw. offener Zugang und Host-Name geprüft) bekommen eine
# Logzeile mit Code, Status, Methode und Pfad – damit führt der Link „Log dieser Minute“ aus einer Meldung im
# Dashboard zu etwas. Abweisungen vor der Erkennung (falscher Schlüssel, fremder Host-Name, Einrichtung nötig)
# stehen nicht darin: Ein falsch eingerichteter Abrufer soll das Log nicht dauerhaft füllen. Ohne Adresse des
# Absenders und ohne Abfrageteil; alles nach /ping/ und Pfadteile außer einfachen Wörtern (z. B. eine Client-Adresse
# in /api/clients/<ip>) werden zu „…“. 4xx heißt „Antwort“ (Bedienung, Eingabe – im Log neutral), nur 5xx „Fehler“
# (rot). Höchstens API_ERROR_LOG_RATE Zeilen je Minute und Budget: Abrufe mit API-Schlüssel („key“) und das
# Dashboard („dashboard“) zählen getrennt, damit Skripte die Zeilen des Dashboards nicht verdrängen.
API_ERROR_LOG_RATE = 20
_API_ERROR_LOG: dict[str, dict[str, int]] = {}
_API_ERROR_LOCK = threading.Lock()
_PATH_WORD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")


def log_path_text(raw: str) -> str:
    """Pfad für Log und kopierte Details: ohne Abfrage, nur einfache Wörter, höchstens 8 Teile."""
    path = urlparse(pingwatch.redact(raw)).path if raw else ""
    parts = [p for p in path.split("/") if p][:8]
    return "/" + "/".join(p if _PATH_WORD_RE.match(p) else "…" for p in parts)


def note_api_error(method: str | None, raw_path: str | None, status: int, code: str,
                   budget: str = "dashboard") -> None:
    """Fehlerantwort ins Log (gedrosselt je Budget). Wirft nie."""
    try:
        minute = int(time.time() // 60)
        bucket = "key" if budget == "key" else "dashboard"
        with _API_ERROR_LOCK:
            entry = _API_ERROR_LOG.setdefault(bucket, {"minute": 0, "count": 0})
            if entry["minute"] != minute:
                entry.update(minute=minute, count=0)
            entry["count"] += 1
            count = entry["count"]
        if count > API_ERROR_LOG_RATE:
            return
        method_text = method if method in {"GET", "HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"} else "?"
        word = "Fehler" if int(status) >= 500 else "Antwort"
        line = f"[web] {word} {code} (HTTP {status}) bei {method_text} {log_path_text(raw_path or '')}"
        if count == API_ERROR_LOG_RATE:
            line += " – weitere solche Antworten stehen in dieser Minute nicht im Log"
        print(line, flush=True)
    except Exception:  # noqa: BLE001 – das Log darf keine Antwort kosten
        pass


def _host_name(header: str) -> str:
    """Host-Header → Name ohne Port, klein, ohne Schlusspunkt ('[::1]:80' → '::1')."""
    host = (header or "").strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    if host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host.rstrip(".")


def safe_host_for_log(host: str) -> str:
    """Host-Header für Log und Fehlermeldung: nur [a-z0-9.-:], Labels ≤ 63 Zeichen, sonst „<ungültig>“.

    Der Wert kommt ungeprüft von außen; ein überlanger oder seltsamer Name im Log würde sonst
    später das Diagnosepaket stören (Schlussprüfung).
    """
    host = (host or "").strip().lower()
    if not host or len(host) > 253 or not re.fullmatch(r"[a-z0-9.:-]+", host):
        return "<ungültig>"
    if any(len(label) > 63 for label in host.split(".")):
        return "<ungültig>"
    return host


def _env_allowed_hosts() -> list[str]:
    return settings.env_allowed_hosts()


def _matches_allowed(host: str, entries) -> bool:
    """Name gegen Einträge „name“ bzw. „*.domain“ (Domain selbst eingeschlossen)."""
    for entry in entries:
        entry = str(entry or "").strip().lower().rstrip(".")
        if not entry or entry == "*":
            continue  # „*“ zählt nur aus der Umgebung (host_allowed)
        if entry.startswith("*."):
            if host.endswith(entry[1:]) or host == entry[2:]:
                return True
        elif host == entry:
            return True
    return False


def host_allowed(header: str | None, nts_name: str = "", extra=None) -> bool:
    """Darf eine Anfrage mit diesem Host-Header ohne Anmeldung beantwortet werden?

    extra: „Erlaubte Namen“ aus dem Dashboard (settings web_allowed_hosts) – gelten
    zusätzlich zu WEB_ALLOWED_HOSTS. Kein DNS je Anfrage, nur Textvergleiche.
    """
    if header is None or not header.strip():
        return True  # HTTP/1.0 ohne Host – das schickt kein Browser
    host = _host_name(header)
    allowed = _env_allowed_hosts()
    if "*" in allowed:
        return True
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        return True
    except ValueError:
        pass
    if not host or "." not in host:
        return True  # einteilige Namen (raspberrypi, localhost) löst kein öffentliches DNS auf
    if host.endswith(LOCAL_HOST_SUFFIXES):
        return True
    if nts_name and host == str(nts_name).strip().lower().rstrip("."):
        return True
    if _matches_allowed(host, allowed) or _matches_allowed(host, extra or ()):
        return True
    # Gemerkte eigene Namen: kein Rückwärts-DNS je Anfrage (ein fremder Host-Kopf hätte sonst
    # jedes Mal einen Handler-Thread für die Dauer der DNS-Abfrage blockiert).
    return host in diagnostics.own_hostnames(wait=1.0)


def host_rejection_text(host: str) -> str:
    return (f"Zugriff über den Namen „{host}“ abgelehnt. Ohne Passwort antwortet ntp-gui nur auf "
            "IP-Adressen, localhost, eigene, einteilige und erlaubte Namen sowie *.local, *.lan, *.home.arpa "
            "und *.internal. Sonst könnte jede Webseite, die du besuchst, Log, Status und Position aus deinem "
            "Netz lesen (DNS-Rebinding). Abhilfe: Öffne das Dashboard über die IP-Adresse und erlaube den Namen unter Einstellungen → "
            "Dashboard & Zugang → „Erlaubte Namen“. Oder setze die Umgebungsvariable "
            f"WEB_ALLOWED_HOSTS={host} (mehrere mit Komma, „*.example.org“ für alle Unternamen). Oder "
            "setze ein Passwort, im Dashboard oder per WEB_USER/WEB_PASSWORD: Dann gilt jeder Name. "
            "Die Vollbild-Uhr /clock ist mit „Vollbild-Uhr ohne Anmeldung“ über jeden Namen erreichbar.")


# 1.5.4: Fristen je Verbindung. Ohne sie hielt ein Client, der Content-Length ankündigt und weniger
# schickt, oder eine still offene Keep-alive-Verbindung einen Thread für immer.
# Leerlauf zwischen Anfragen und Frist je Socket-Vorgang. Länger als die Verbindungs-Pools gängiger
# Reverse Proxys (Caddy 2 min, nginx keepalive_timeout 60 s): Schließt ntp-gui eine Verbindung, die der
# Proxy gerade wiederverwendet, bekommt der Browser ein 502 – bei POST ohne neuen Versuch.
REQUEST_IDLE_TIMEOUT = 125.0
REQUEST_READ_DEADLINE = 60.0  # Anfragezeile + Köpfe + Body zusammen, ab dem ersten Byte der Anfrage
WRITE_CHUNK = 64 * 1024       # Antwort in Stücken: die Socket-Frist gilt je sendall(), nicht je Antwort


class _Reaper:
    """Schließt Verbindungen, die ihre Anfrage nicht in REQUEST_READ_DEADLINE zu Ende schicken.

    Die Socket-Frist allein hilft nicht gegen Tröpfeln (alle 29 s ein Byte). Ein Thread für alle
    Verbindungen, gestartet beim ersten Gebrauch; armiert wird nur, solange gelesen wird – eine
    lange Antwort (Diagnosepaket) läuft ohne Frist."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._due: dict[object, float] = {}
        self._reaped: set[int] = set()
        self._thread: threading.Thread | None = None

    def arm(self, conn, seconds: float) -> None:
        with self._lock:
            self._due[conn] = time.monotonic() + seconds
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, daemon=True, name="http-reaper")
                self._thread.start()

    def disarm(self, conn) -> bool:
        """Frist aufheben. Gibt zurück, ob sie die Verbindung schon geschlossen hatte – Prüfen und
        Aufheben in einem Schritt, sonst könnte die Frist genau dazwischen zuschlagen."""
        with self._lock:
            self._due.pop(conn, None)
            reaped = id(conn) in self._reaped
            self._reaped.discard(id(conn))
            return reaped

    def was_reaped(self, conn) -> bool:
        """Hat die Frist diese Verbindung geschlossen? Dann ist, was gelesen wurde, unvollständig –
        auch wenn das Ende der Köpfe danach wie eine Leerzeile aussieht."""
        with self._lock:
            return id(conn) in self._reaped

    def reap(self, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        with self._lock:
            late = [conn for conn, due in self._due.items() if due <= now]
            for conn in late:
                self._due.pop(conn, None)
                self._reaped.add(id(conn))
        for conn in late:
            try:
                conn.shutdown(socket.SHUT_RDWR)  # wartendes recv() kehrt sofort zurück
            except OSError:
                pass
        return len(late)

    def _run(self) -> None:
        while True:
            time.sleep(1.0)
            try:
                self.reap()
            except Exception:
                pass


REAPER = _Reaper()


# Content-Security-Policy: nur eigene Skripte, Stylesheets und Verbindungen. Inline-Skripte,
# on…-Attribute und style-Attribute sind gesperrt (el() setzt Stile per CSSOM, das bleibt erlaubt);
# data: nur für Bilder (Favicon). Gilt für jede Antwort, auch für JSON und Fehlerseiten.
# Trusted Types: Das Frontend setzt Inhalte nur als Text bzw. per DOM-Knoten – HTML-Senken wie innerHTML sind damit
# auch künftig gesperrt (Tiefenverteidigung gegen eingeschleustes Markup).
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; "
       "require-trusted-types-for 'script'; trusted-types 'none'")
# Gerätezugriffe, die weder Dashboard noch Uhr brauchen, gar nicht erst anbieten. Vollbild, Wachhalten des
# Bildschirms, Ton und Zwischenablage nutzt die Uhr bzw. das Dashboard – die bleiben erlaubt.
PERMISSIONS_POLICY = ("accelerometer=(), camera=(), display-capture=(), geolocation=(), gyroscope=(), hid=(), "
                      "magnetometer=(), microphone=(), midi=(), payment=(), serial=(), usb=()")
# Abmelden bei Basic-Auth: Die Seite ruft diesen Pfad mit dem Benutzer LOGOUT_USER auf; die Antwort 200 bringt
# den Browser dazu, diese (wertlosen) Angaben statt der echten zu merken. Der Pfad prüft nichts und gibt nichts preis.
LOGOUT_PATH = "/logout"
LOGOUT_USER = "abgemeldet"
HSTS_VALUE = "max-age=31536000"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": CSP,
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": PERMISSIONS_POLICY,
}

# GET-Routen, die spürbar Arbeit machen (Sicherung bauen, Diagnose sammeln, Hardware neu prüfen). Ein Browser
# schickt GETs auch für fremde Seiten (<img>, Links) samt gemerkter Anmeldung mit – diese Routen nehmen darum nur
# Aufrufe aus dem Dashboard selbst, direkt eingegebene Adressen und Werkzeuge ohne Sec-Fetch-Site an.
COSTLY_GET_PATHS = frozenset({"/api/backup", "/api/diagnostics/preview", "/api/diagnostics/bundle"})
# Gilt eine Sec-Fetch-Site-Angabe als „aus dem Dashboard“? „none“: Adresszeile, Lesezeichen, Download-Manager.
SAME_ORIGIN_FETCH = frozenset({"same-origin", "none"})

# Höchstzahl gleichzeitig offener Verbindungen zum Dashboard. Jede Verbindung belegt einen Thread; ohne Grenze
# könnten viele offen gehaltene Verbindungen Speicher und Prozessgrenze (pids-limit) des Containers aufbrauchen.
# Darüber hinaus wird eine neue Verbindung sofort geschlossen, ohne Thread.
MAX_CONNECTIONS_DEFAULT = 200

# Höchstgröße aller Kopfzeilen einer Anfrage zusammen. http.client begrenzt nur die einzelne Zeile (64 KB) und die
# Anzahl (100) – ohne Summe belegten wenige Verbindungen vor der Anmeldung über 100 MB.
MAX_HEADER_BYTES = 32 * 1024
# Längste angenommene Content-Length in Ziffern: Eine sehr lange Zahl ließe int() scheitern.
MAX_LENGTH_DIGITS = 18


# Darüber hinaus darf eine einzelne Quelladresse (IPv6: ein /64-Netz) nur einen Teil der Plätze belegen – sonst
# sperrte ein einzelnes Gerät mit offen gehaltenen leeren Verbindungen alle anderen aus. Ausgenommen sind die
# eigene Maschine (Loopback) und eingetragene vertrauenswürdige Proxys.
def per_source_limit(max_connections: int) -> int:
    return max(8, max_connections // 8)


# So viele Plätze bleiben Verbindungen von der eigenen Maschine vorbehalten (Docker-Healthcheck auf /healthz).
def local_reserve(max_connections: int) -> int:
    return min(4, max_connections // 4)


# Ist mehr als dieser Anteil belegt, bekommt eine Verbindung ohne Anfrage nur noch diese kurze Frist (statt
# REQUEST_IDLE_TIMEOUT), bevor sie geschlossen wird – Loopback und vertrauenswürdige Proxys ausgenommen.
BUSY_SHARE = 0.75
BUSY_IDLE_TIMEOUT = 10.0
# Jede Verbindung belegt einen Thread und damit einen Platz der Prozessgrenze (pids-limit) des Containers.
# So viele Plätze bleiben dort für Watchdog, Zeitdienste, chronyc und Healthcheck frei.
PIDS_RESERVE = 64
PIDS_MAX_FILES = ("/sys/fs/cgroup/pids.max", "/sys/fs/cgroup/pids/pids.max")


def pids_capped_connections(max_connections: int, files=PIDS_MAX_FILES) -> tuple[int, str]:
    """max_connections passend zur Prozessgrenze des Containers – mit Hinweis, falls gekürzt."""
    for name in files:
        try:
            with open(name, encoding="ascii") as fh:
                text = fh.read().strip()
        except (OSError, ValueError):
            continue
        if not text.isdigit():
            return max_connections, ""  # „max“: keine Grenze
        cap = max(8, int(text) - PIDS_RESERVE)
        if cap < max_connections:
            return cap, (f"[web] Hinweis: Prozessgrenze des Containers ist {text} – höchstens {cap} gleichzeitige "
                         f"Verbindungen statt {max_connections}, damit Platz für die Zeitdienste bleibt. "
                         "Setze pids-limit deutlich über WEB_MAX_CONNECTIONS + 64.")
        return max_connections, ""
    return max_connections, ""


def _is_local_peer(address) -> bool:
    return address is not None and address.is_loopback


def _source_key(address) -> str:
    if address is None:
        return "?"
    if address.version == 6:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)
# /healthz fragt chronyd höchstens so oft (Docker-Healthcheck, Überwachung) – nie ein chronyc-Prozess je Anfrage.
HEALTHZ_CACHE_SECONDS = 2.0


# Kopfzeilen ohne Doppelpunkt, ohne Namen oder mit Leerzeichen vor dem Doppelpunkt („Content-Length : 5“).
_BROKEN_HEADERS = (email.errors.MissingHeaderBodySeparatorDefect, email.errors.InvalidHeaderDefect,
                   email.errors.FirstHeaderLineIsContinuationDefect)


class _HeaderReader:
    """Liest Kopfzeilen, zusammen höchstens `budget` Bytes; darüber LineTooLong (http.server antwortet mit 431)."""

    def __init__(self, raw, budget: int) -> None:
        self._raw = raw
        self._left = budget

    def readline(self, limit: int = -1) -> bytes:
        room = self._left + 1
        line = self._raw.readline(room if limit < 0 else min(limit, room))
        self._left -= len(line)
        if self._left < 0:
            raise http.client.LineTooLong("header")
        return line


class Handler(BaseHTTPRequestHandler):
    server_version = "ntp-gui"
    sys_version = ""  # keine Python-Version im Server-Kopf
    protocol_version = "HTTP/1.1"
    timeout = REQUEST_IDLE_TIMEOUT  # StreamRequestHandler.setup(): settimeout() auf der Verbindung

    def version_string(self) -> str:
        return self.server_version

    def handle_one_request(self) -> None:
        # Leerlauf (bis REQUEST_IDLE_TIMEOUT) ohne Frist abwarten; die Lesefrist beginnt erst mit dem
        # ersten Byte – sonst schlösse sie still offene Keep-alive-Verbindungen schon nach 60 s.
        # Bei hoher Auslastung wartet eine Verbindung ohne Anfrage nur kurz – leere Verbindungen halten so
        # keinen Platz bis REQUEST_IDLE_TIMEOUT.
        busy = getattr(self.server, "busy_for", None)
        short = bool(busy and busy(self.request))
        try:
            if short:
                self.connection.settimeout(BUSY_IDLE_TIMEOUT)
            if not self.rfile.peek(1):
                self.close_connection = True  # Gegenstelle hat geschlossen
                return
            if short:
                self.connection.settimeout(self.timeout)
        except OSError:
            self.close_connection = True  # Leerlauf zu lang oder Verbindung weg
            return
        REAPER.arm(self.connection, REQUEST_READ_DEADLINE)
        try:
            super().handle_one_request()
        finally:
            REAPER.disarm(self.connection)

    def send_error(self, code, message=None, explain=None) -> None:
        if getattr(self, "request_version", None) == self.default_request_version:
            # Vor dem Erkennen der Version abgewiesen (ungültige oder nicht unterstützte Version, kaputte
            # Anfragezeile): Mit dem HTTP/0.9-Vorgabewert ließe http.server je nach Python-Version (auch
            # frühe 3.13.x) Statuszeile und Köpfe weg – also auch Schutzköpfe und Connection: close.
            # Explizit als HTTP/1.x antworten.
            self.request_version = ""
        super().send_error(code, message, explain)  # setzt Connection: close

    def parse_request(self) -> bool:
        self._body_unread = False
        requestline = str(self.raw_requestline, "iso-8859-1").rstrip("\r\n")
        if len(requestline.split()) == 2:  # dieselbe Zerlegung wie http.server
            # Echte HTTP/0.9-Anfrage („GET /pfad“ ohne Version): bewusst abweisen, bevor http.server je nach
            # Python-Version auf Köpfe wartet oder Inhalt ohne Statuszeile und Schutzköpfe ausliefert.
            self.command, self.requestline, self.request_version = None, requestline, ""
            self.send_error(HTTPStatus.HTTP_VERSION_NOT_SUPPORTED, "HTTP/0.9 not supported")
            return False
        rfile = self.rfile
        self.rfile = _HeaderReader(rfile, MAX_HEADER_BYTES)
        try:
            ok = super().parse_request()
        finally:
            self.rfile = rfile
        if not ok:
            return ok
        if self.request_version == "HTTP/0.9":
            # Ausdrücklich angegebenes HTTP/0.9: http.server ließe sonst bei jeder Antwort Statuszeile und
            # alle Köpfe weg. Wie die Form ohne Version abweisen.
            self.command, self.request_version = None, ""
            self.send_error(HTTPStatus.HTTP_VERSION_NOT_SUPPORTED, "HTTP/0.9 not supported")
            return False
        if not (self.headers.get("Content-Length") or "").strip("0 "):
            reaped = REAPER.disarm(self.connection)  # kein Body: die Anfrage ist vollständig gelesen
        else:
            reaped = REAPER.was_reaped(self.connection)
            # Bis _read_json ihn liest, gilt der Body als ungelesen: Jede Antwort davor (GET/HEAD,
            # 405, 401 …) schließt die Verbindung – sonst liefe er als nächste Anfrage (CL.0-Desync).
            self._body_unread = True
        if reaped:
            self.close_connection = True
            return False  # Frist abgelaufen: Köpfe abgeschnitten – nicht ausführen
        try:
            urlparse(self.path)
        except ValueError:  # z. B. „http://[“ – sonst bräche jede Route ohne Antwort ab
            self._body_unread = True
            self._error(HTTPStatus.BAD_REQUEST, "Ungültige Adresse.")
            return False
        if any(isinstance(defect, _BROKEN_HEADERS) for defect in self.headers.defects):
            # Ab so einer Zeile liest Python keine Köpfe mehr: Eine Länge dahinter fehlte, und der Body liefe als
            # nächste Anfrage. Ablehnen und schließen (RFC 9112, 5.1).
            self._body_unread = True
            self._error(HTTPStatus.BAD_REQUEST, "Ungültige Kopfzeile.")
            return False
        lengths = [v.strip() for v in self.headers.get_all("Content-Length") or []]
        if lengths and (not all(v.isascii() and v.isdigit() and len(v) <= MAX_LENGTH_DIGITS for v in lengths)
                        or len({int(v) for v in lengths}) > 1):
            # Widersprüchliche oder ungültige Längen: headers.get() sähe nur den ersten Kopf – bei
            # „0“ vor „N“ liefen die N Bytes sonst als nächste Anfrage. Ablehnen (RFC 9112, 6.3).
            self._body_unread = True
            self._error(HTTPStatus.BAD_REQUEST, "Ungültige oder widersprüchliche Content-Length.")
            return False
        if self.headers.get_all("Transfer-Encoding"):
            # Nicht unterstützt: Der Body hätte sonst als leer gegolten und die Chunk-Bytes als
            # nächste Anfrage. Ablehnen und schließen (RFC 9112, 6.1).
            self._body_unread = True
            self._error(HTTPStatus.NOT_IMPLEMENTED,
                        "Transfer-Encoding wird nicht unterstützt. Sende den Inhalt mit Content-Length.")
            return False
        return ok

    # --- Helfer --------------------------------------------------------------
    def log_message(self, fmt: str, *args) -> None:
        if env_flag("WEB_ACCESS_LOG"):
            # Erst zusammensetzen, dann schwärzen: Die Adresse eines Lebenszeichens ist geheim.
            super().log_message("%s", pingwatch.redact_log(fmt % args))

    def _transport(self) -> dict:
        """Echte Gegenstelle und Protokoll – Proxy-Köpfe nur von TRUSTED_PROXIES (webtransport)."""
        try:
            trusted = webtransport.parse_networks(settings.values().get("trusted_proxies"))
        except Exception:
            trusted = []
        return webtransport.resolve(self.client_address[0] if self.client_address else "", self.headers, trusted)

    def address_string(self) -> str:
        # Zugriffsprotokoll: hinter einem eingetragenen Proxy die Adresse des Browsers.
        try:
            return self._transport()["client"]
        except Exception:
            return super().address_string()

    def _via_https(self) -> bool:
        try:
            info = self._transport()
        except Exception:
            return False
        return bool(info.get("proxied") and info.get("scheme") == "https")

    def _logout_probe(self) -> None:
        """LOGOUT_PATH: prüft nichts und gibt nichts preis.

        Im Browser (Accept: text/html) die Seite „Abgemeldet“. Für den Abruf aus der Seite: 200 nur für den
        Platzhalter-Benutzer LOGOUT_USER, ganz ohne Angaben 401 mit Basic-Aufforderung (damit der Browser die
        Platzhalter-Angaben überhaupt schickt), mit anderen Angaben 401 ohne Aufforderung (kein Anmeldedialog).
        """
        if "text/html" in self.headers.get("Accept", ""):
            body = ("<!doctype html><html lang=\"de\"><meta charset=\"utf-8\">"
                    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                    "<title>Abgemeldet</title><body><h1>Abgemeldet</h1>"
                    "<p>Du bist abgemeldet. Fragt der Browser beim nächsten Aufruf nicht nach dem "
                    "Passwort, schließ alle seine Fenster.</p>"
                    "<p><a href=\"/\">Wieder anmelden</a></p></body></html>\n")
            self._send(HTTPStatus.OK, body.encode("utf-8"), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
            return
        header = self.headers.get("Authorization", "")
        user = None
        if header.startswith("Basic "):
            try:
                user = base64.b64decode(header[6:], validate=True).decode("utf-8").partition(":")[0]
            except Exception:
                user = ""
        if user == LOGOUT_USER:
            self._send_json({"ok": True, "logged_out": True})
        elif user is None:
            self._send_json({"ok": False, "logged_out": False, "error": "Nicht angemeldet", "code": "AUTH"},
                            HTTPStatus.UNAUTHORIZED, {"WWW-Authenticate": 'Basic realm="ntp-gui", charset="UTF-8"'})
        else:
            self._send_json({"ok": False, "logged_out": False, "error": "Noch angemeldet – Abmelden nicht bestätigt",
                             "code": "AUTH"}, HTTPStatus.UNAUTHORIZED)

    def _set_auth(self, data: dict) -> None:
        """POST /api/auth: Zugang setzen, ändern oder entfernen.

        Besteht schon ein Zugang, ist das bisherige Passwort nötig (current_password) – derselbe Schutz wie bei
        der Anmeldung (Bremse je Quelle). Jede Änderung landet im Ereignisprotokoll (Art „access“, Stufe warn).
        """
        info = auth_info()
        if info["source"] == "env":
            raise settings.ValidationError("Der Zugang ist per WEB_USER/WEB_PASSWORD festgelegt. "
                                           "Hier kannst du ihn nicht ändern.")
        clear = bool(data.get("clear"))
        if info["enabled"]:
            if clear and require_auth():
                raise settings.ValidationError("WEB_REQUIRE_AUTH=true ist gesetzt. Du kannst den Zugang "
                                               "ändern, aber nicht entfernen.")
            key = self._client_key()
            wait = authguard.GUARD.reserve(key)
            if wait > 0:
                self._auth_retry = wait
                self._deny_auth()
                return
            try:
                stored = settings.stored_credentials()
                current = str(data.get("current_password") or "")
                with authguard.GUARD.slot() as got:
                    if not got:
                        self._auth_retry = 2.0
                        self._deny_auth()
                        return
                    ok = bool(stored and current and settings.verify_password(current, stored["hash"]))
                if not ok:
                    self._auth_retry = 0.0
                    self._auth_failed(key)
            finally:
                authguard.GUARD.release(key)
            if not ok:
                if self._auth_retry > 0:
                    self._deny_auth()
                    return
                self._error(HTTPStatus.FORBIDDEN, "Das bisherige Passwort stimmt nicht.", code="AUTH",
                            fields={"current_password": "Bitte das bisherige Passwort eingeben"})
                return
        if not info["enabled"]:
            apikeys.prepare()  # Migration vor dem ersten Passwort: markiert Schlüssel aus der Zeit ohne Zugang
        if clear:
            if info["enabled"]:
                settings.set_credentials("", None)
                events.emit("access", "warn", "Zugang zum Dashboard entfernt – Dashboard ohne Passwort",
                            {}, source="web")
        else:
            settings.set_credentials(str(data.get("user", "")), str(data.get("password", "")))
            events.emit("access", "warn", "Passwort des Dashboards geändert" if info["enabled"]
                        else "Zugang zum Dashboard eingerichtet", {}, source="web")
        AUTH_CACHE.clear()
        out = {"ok": True, "auth": auth_public(auth_info(), {"kind": "basic"})}
        if not clear:
            # Ohne Passwort konnte jeder im Netz Schlüssel anlegen – zur Prüfung zeigen (behalten/widerrufen).
            out["open_keys"] = apikeys.open_mode_keys()
        self._send_json(out)

    def _note_transport(self, ident: dict) -> None:
        try:
            # Nur Passwort und Verwaltungsschlüssel dürfen eine Adresse für „per Klick eintragen“
            # vorschlagen – ein Lese-Schlüssel könnte sich sonst als Proxy nach vorn drängen.
            can_admin = ident.get("kind") == "basic" or ident.get("scope") == "admin"
            webtransport.WATCH.note(self._transport(), ident.get("kind"), can_admin=can_admin)
        except Exception:
            pass  # nur für einen Hinweis – nie eine Anfrage daran scheitern lassen

    def send_response(self, code, message=None) -> None:
        # Hier statt in _send: auch die Fehlerseiten von http.server (send_error) bekommen die Köpfe.
        super().send_response(code, message)
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        if self._via_https():
            # Nur, wenn die Anfrage nachweislich per HTTPS kam (vertrauenswürdiger Proxy) – über reines HTTP
            # wäre der Kopf wirkungslos bzw. könnte ein Dashboard ohne Proxy unerreichbar machen.
            self.send_header("Strict-Transport-Security", HSTS_VALUE)
        if getattr(self, "_body_unread", False):
            # Antwort vor dem Lesen des Bodys: ankündigen und danach schließen (setzt close_connection).
            self._body_unread = False
            self.send_header("Connection", "close")

    def _send(self, status: HTTPStatus, body: bytes, content_type: str, extra_headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self._write_body(body)

    def _write_body(self, body: bytes) -> None:
        """In Stücken schreiben: Seit Python 3.5 gilt die Socket-Frist für ein ganzes sendall() – ein
        großes Diagnosepaket über eine langsame Mobil- oder VPN-Verbindung brach sonst nach der Frist
        still ab. Je Stück bleibt die Frist: Wer gar nichts mehr liest, hält keinen Thread fest."""
        view = memoryview(body)
        for start in range(0, len(view), WRITE_CHUNK):
            self.wfile.write(view[start:start + WRITE_CHUNK])

    def _send_file(self, path: str, content_type: str, extra_headers: dict | None = None) -> None:
        """Datei in Stücken senden (Sicherungen können groß sein – nicht ganz in den Speicher laden)."""
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if self.command == "HEAD":
                return
            for chunk in iter(lambda: handle.read(WRITE_CHUNK), b""):
                self.wfile.write(chunk)

    def _send_json(self, payload, status: HTTPStatus = HTTPStatus.OK, extra: dict | None = None) -> None:
        if int(status) >= 400 and isinstance(payload, dict) and "error" in payload:
            # 1.14: Jede JSON-Fehlerantwort trägt einen Code (apiv1.ERROR_CODES) – auch, wo die Stelle keinen nennt.
            if payload.get("code") not in apiv1.ERROR_CODES:
                payload = {**payload, "code": apiv1.error_code(status, payload.get("code"))}
            logged = getattr(self, "_log_ident", None)
            if logged:   # nur erkannte Anfragen (Anmeldung/offener Zugang und Host-Name geprüft)
                note_api_error(self.command, self.path, int(status), payload["code"], logged)
        try:
            body = json.dumps(payload, default=str, allow_nan=False).encode()
        except ValueError:
            # NaN/Infinity ist kein gültiges JSON – der Browser verwürfe die ganze Antwort. Nur dann der
            # langsamere Weg, der solche Werte durch null ersetzt.
            body = json.dumps(historymod._finite(payload), allow_nan=False).encode()
        headers = {"Cache-Control": "no-store"}
        headers.update(extra or {})
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _send_check(self, fmt: str) -> None:
        """GET /api/v1/check: Nagios-Stil als Text oder JSON (monitorcheck.py), immer HTTP 200."""
        if fmt not in monitorcheck.FORMATS:
            self._error(HTTPStatus.BAD_REQUEST, "format muss text oder json sein")
            return
        result = check_payload()
        if fmt == "json":
            self._send_json(result)
        else:
            self._send(HTTPStatus.OK, monitorcheck.text_line(result).encode("utf-8"), "text/plain; charset=utf-8",
                       {"Cache-Control": "no-store"})

    def _send_history_csv(self, query: dict) -> None:
        """1.15: Verlauf als CSV (report.csv_rows → egress.report_csv, Zweck „report“, feste Spaltenliste)."""
        sep = query.get("sep") or "comma"
        if sep not in egress.REPORT_SEPARATORS:
            self._error(HTTPStatus.BAD_REQUEST, "sep muss comma oder semicolon sein")
            return
        try:
            step = report.parse_step(query.get("step"))
            span = report.csv_span(query)
            cfg = settings.values()
            rows = report.csv_rows(HISTORY, span["start"], span["end"], step, kind_of=lambda name: source_kind(name, cfg))
            text = egress.report_csv(rows, sep)
        except report.ReportError as exc:
            self._error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except egress.ReportRejected as exc:
            print(f"[web] CSV-Export zurückgehalten: {exc} ({', '.join(sorted({f.get('kind', '?') for f in exc.findings}))})",
                  flush=True)
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "Der Datenschutzfilter hat den CSV-Export zurückgehalten"
                        if exc.privacy else "Der CSV-Export enthielt einen unerwarteten Wert und wurde nicht erstellt")
            return
        name = report.csv_filename(span["start"], span["end"], step)
        self._send(HTTPStatus.OK, text.encode("utf-8"), "text/csv; charset=utf-8",
                   {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})

    def _error(self, status: HTTPStatus, message: str, code: str | None = None, **extra) -> None:
        """JSON-Fehlerantwort mit Klartext und Code (ohne code: Standard zum Status, apiv1.error_code)."""
        self._send_json({"error": message, "code": apiv1.error_code(status, code), **extra}, status)

    def _identity(self) -> dict | None:
        """Wer fragt? {"kind": "open"|"basic"|"key", "scope"?} oder None (abgelehnt).

        Ein API-Schlüssel gilt immer mit seinem Recht – auch ohne gesetztes
        Passwort. Sonst: ohne Passwort ist alles offen, mit Passwort Basic-Auth.
        """
        self._auth_retry = 0.0  # Handler lebt bei Keep-Alive über mehrere Anfragen
        info = auth_info()
        if info.get("locked"):
            return {"kind": "locked"}  # Zugang verlangt, aber keiner eingerichtet: nichts geht (auch kein Schlüssel)
        header = self.headers.get("Authorization", "")
        if header[:7].lower() == "bearer ":
            key = apikeys.verify(header[7:].strip())
            return {"kind": "key", "scope": key["scope"], "id": key["id"]} if key else None
        if not info["enabled"]:
            return {"kind": "open"}
        return {"kind": "basic"} if self._authorised(info) else None

    def _deny_locked(self) -> None:
        """WEB_REQUIRE_AUTH ohne Zugang bzw. unvollständige Angaben in der Umgebung: Einrichtungs-Meldung (503)."""
        self.close_connection = True
        info = auth_info()
        reason = info.get("reason") or "Noch kein Zugang eingerichtet"
        if info.get("code") == "settings_unreadable":
            code, heading = "settings_unreadable", "Einstellungen nicht lesbar"
            text = (f"{reason}. Setz WEB_USER und WEB_PASSWORD in der Compose-Datei, dann ist das Dashboard "
                    "mit Anmeldung erreichbar (Speichern bleibt gesperrt). /healthz und /readyz bleiben erreichbar.")
        else:
            code, heading = "auth_setup_required", "Einrichtung nötig"
            text = (f"{reason}. Das Dashboard bleibt gesperrt, bis ein Zugang gesetzt ist. Trag in der Compose-Datei "
                    "WEB_USER und WEB_PASSWORD (oder WEB_PASSWORD_FILE für ein Docker Secret) ein und erstelle den "
                    "Container neu. /healthz und /readyz bleiben erreichbar.")
        path = urlparse(self.path).path
        if path.startswith("/api") or path == "/metrics" or "json" in self.headers.get("Accept", ""):
            self._error(HTTPStatus.SERVICE_UNAVAILABLE, text, code=code.upper(), reason=code)
            return
        body = (f"<!doctype html><html lang=\"de\"><meta charset=\"utf-8\"><title>{heading}</title>"
                f"<body><h1>{heading}</h1><p>{html.escape(text)}</p></body></html>\n")
        self._send(HTTPStatus.SERVICE_UNAVAILABLE, body.encode("utf-8"), "text/html; charset=utf-8",
                   {"Cache-Control": "no-store"})

    def _host_known(self) -> bool:
        """Host-Kopf bekannt/lokal/erlaubt (host_allowed) – ohne selbst zu antworten."""
        try:
            cfg = settings.values()
        except Exception:
            cfg = {}
        nts_name = str(cfg.get("nts_server_name") or "")
        extra = cfg.get("web_allowed_hosts") or []
        return host_allowed(self.headers.get("Host"), nts_name, extra if isinstance(extra, list) else [])

    def _host_ok(self, ident: dict) -> bool:
        """DNS-Rebinding: ohne Anmeldung nur bekannte/lokale Namen. Antwortet selbst mit 403."""
        if ident.get("kind") != "open":
            return True  # Passwort oder API-Schlüssel schützen
        if self._host_known():
            return True
        header = self.headers.get("Host")
        host = safe_host_for_log(_host_name(header or ""))
        with _REJECTED_LOCK:
            first = host not in _REJECTED_HOSTS and len(_REJECTED_HOSTS) < 1000
            if first:
                _REJECTED_HOSTS.add(host)
        if first:
            print(f"[web] Anfrage für unbekannten Host-Namen „{host}“ abgelehnt (Schutz vor DNS-Rebinding). "
                  "Erlaube ihn unter Einstellungen → Dashboard & Zugang → „Erlaubte Namen“ oder "
                  "mit WEB_ALLOWED_HOSTS. Oder setze ein Passwort.", flush=True)
        text = host_rejection_text(host)
        self.close_connection = True  # ein evtl. POST-Body bleibt ungelesen
        path = urlparse(self.path).path
        if path.startswith("/api") or path == "/metrics" or "json" in self.headers.get("Accept", ""):
            self._error(HTTPStatus.FORBIDDEN, text, code="HOST_NOT_ALLOWED", reason="host_not_allowed")
        else:
            body = ("<!doctype html><html lang=\"de\"><meta charset=\"utf-8\"><title>Zugriff abgelehnt</title>"
                    "<body>"
                    f"<h1>Zugriff abgelehnt</h1><p>{html.escape(text)}</p></body></html>\n")
            self._send(HTTPStatus.FORBIDDEN, body.encode("utf-8"), "text/html; charset=utf-8",
                       {"Cache-Control": "no-store"})
        return False

    def _read_only_key(self) -> bool:
        """Anfrage mit einem API-Schlüssel ohne Admin-Recht (sieht z. B. den DoH-Pfad nur gekürzt)."""
        ident = getattr(self, "_ident", None) or {}
        return ident.get("kind") == "key" and ident.get("scope") != "admin"

    def _scope_ok(self, ident: dict, method: str, path: str) -> bool:
        """Darf diese Identität die Methode auf dem Pfad nutzen (apiv1.required_scope)?"""
        if ident["kind"] != "key":
            return True
        needed = apiv1.required_scope(method, path)
        if needed == "session":
            return False  # Zugang und Schlüssel nur mit Benutzer/Passwort verwalten
        for narrow, allowed in NARROW_SCOPES.items():
            # Enge Rechte gelten für genau einen Endpunkt (dort dürfen auch die genannten weiteren Rechte).
            # Umgekehrt darf ein Schlüssel mit engem Recht nichts anderes – weder sonst lesen noch schreiben.
            if needed == narrow or ident["scope"] == narrow:
                return needed == narrow and ident["scope"] in allowed
        if needed == "admin" and ident["scope"] != "admin":
            return False
        if needed == "read" and path in READ_ONLY_POSTS:
            return ident["scope"] in apikeys.READ_SCOPES   # POST, der nichts ändert (Ausgabe prüfen)
        return apikeys.allows(ident["scope"], method)

    def _deny_scope(self, ident: dict, method: str, path: str) -> None:
        needed = apiv1.required_scope(method, path)
        if needed == "session":
            text = ("Das geht nur mit Benutzer und Passwort, nicht mit einem API-Schlüssel. "
                    "So kann ein gestohlener Schlüssel weder das Passwort ändern noch neue Schlüssel anlegen.")
        elif ident.get("scope") == "clock":
            text = ("Dieser API-Schlüssel hat das Recht „clock“ und darf nur das On-Air-Signal der Uhr setzen "
                    "(POST /api/v1/clock/signal).")
        elif ident.get("scope") == "summary":
            text = ("Dieser API-Schlüssel hat das Recht „summary“ und darf nur den Status für deine anderen "
                    "Server lesen (GET /api/v1/summary).")
        elif ident.get("scope") == "check":
            text = ("Dieser API-Schlüssel hat das Recht „check“ und darf nur die Statusabfrage fürs Monitoring "
                    "lesen (GET /api/v1/check).")
        elif ident.get("scope") == "backup":
            text = ("Dieser API-Schlüssel hat das Recht „backup“ und darf nur Sicherungen abholen "
                    "(GET /api/v1/backup und /api/v1/backup/list), nichts zurückspielen oder ändern.")
        else:
            text = (f"Dieser API-Schlüssel hat das Recht „{ident.get('scope')}“. Hier ist "
                    f"„{needed}“ nötig.")
        self._error(HTTPStatus.FORBIDDEN, text, code="FORBIDDEN_SCOPE", scope_required=needed)

    def _client_key(self) -> str:
        """Zählschlüssel für die Anmeldebremse: echte Adresse (Proxy-Köpfe nur von TRUSTED_PROXIES)."""
        try:
            info = self._transport()
            if info.get("forward_conflict"):
                return authguard.conflict_key(info["peer"])
            return authguard.source_key(info["client"])
        except Exception:
            return authguard.source_key(self.client_address[0] if self.client_address else "")

    def _client_text(self) -> str:
        try:
            info = self._transport()
            conflict = info.get("forward_conflict")
            if conflict:
                # Welche Angabe vom Proxy stammt, ist unklar: beide nennen, keine als Absender.
                return (f"unklarer Adresse (Proxy {safe_host_for_log(info['peer'])}: X-Forwarded-For "
                        f"{safe_host_for_log(conflict[0])}, X-Real-IP {safe_host_for_log(conflict[1])})")
            return safe_host_for_log(info["client"])
        except Exception:
            return "?"

    def _authorised(self, info: dict | None = None) -> bool:
        """Basic-Anmeldung prüfen – mit Merker für gültige Zugänge und Bremse vor der teuren Prüfung.

        Ist die Quelle gerade gebremst, steht in self._auth_retry die Wartezeit (→ 429 in _deny_auth).
        Der Platzhalter-Benutzer nach dem Abmelden (LOGOUT_USER) und die Wiederholung eines gerade
        abgelehnten Anmeldekopfs werden ohne Prüfung und ohne neuen Fehlversuch abgewiesen.
        """
        self._auth_retry = 0.0
        info = info or auth_info()
        if not info["enabled"]:
            return True
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header[6:], validate=True).decode("utf-8")
        except Exception:
            return False
        user, _, password = decoded.partition(":")
        if user == LOGOUT_USER and info.get("user") != LOGOUT_USER:
            return False  # abgemeldeter Browser: nur erneut fragen, kein Fehlversuch
        cache_key = auth_cache_key(header, info)
        if AUTH_CACHE.known(cache_key):
            return True  # schon geprüft und gültig: nie gebremst
        key = self._client_key()
        if authguard.GUARD.is_negative(cache_key):
            self._auth_retry = authguard.GUARD.retry_after(key)
            return False
        outcome = AUTH_FLIGHT.do(cache_key + "|" + key,
                                 lambda: self._verify_login(info, user, password, key, cache_key),
                                 authguard.SLOT_WAIT + 30.0)
        if outcome is None:
            self._auth_retry = 2.0
            return False
        ok, retry = outcome
        self._auth_retry = retry
        return ok

    def _verify_login(self, info: dict, user: str, password: str, key: str, cache_key: str) -> tuple[bool, float]:
        """Eine Prüfung: Platz bei der Bremse reservieren, Passwort prüfen, Ergebnis festhalten."""
        wait = authguard.GUARD.reserve(key)
        if wait > 0:
            return False, wait
        try:
            with authguard.GUARD.slot() as got:
                if not got:
                    return False, 2.0  # zu viele Prüfungen gleichzeitig
                if AUTH_CACHE.known(cache_key):
                    return True, 0.0  # inzwischen von einer anderen Anfrage geprüft
                generation = AUTH_CACHE.generation()
                ok = self._check_password(info, user, password)
            if ok:
                AUTH_CACHE.remember(cache_key, generation)
                authguard.GUARD.success(key)
                return True, 0.0
            self._auth_retry = 0.0
            self._auth_failed(key, cache_key)  # zählen, bevor die Reservierung frei wird
            return False, self._auth_retry
        finally:
            authguard.GUARD.release(key)

    @staticmethod
    def _check_password(info: dict, user: str, password: str) -> bool:
        if info["source"] == "env":
            env = env_credentials()
            ok_user = hmac.compare_digest(user.encode(), env["user"].encode())
            ok_pass = hmac.compare_digest(password.encode(), env["password"].encode())
            return bool(ok_user & ok_pass)
        stored = settings.stored_credentials()
        if not stored:
            return False
        ok = bool(hmac.compare_digest(user.encode(), stored["user"].encode())
                  & settings.verify_password(password, stored["hash"]))
        if ok and settings.needs_rehash(stored["hash"]):
            try:
                settings.upgrade_hash(stored["user"], password, stored["hash"])
            except Exception as exc:  # die Anmeldung gilt trotzdem
                print(f"[web] Passwort-Hash nicht aktualisiert: {type(exc).__name__}", flush=True)
        return ok

    def _auth_failed(self, key: str, cache_key: str | None = None) -> None:
        """Fehlversuch zählen, ins Log (mit Adresse) und gedrosselt ins Ereignisprotokoll (ohne Adresse)."""
        result = authguard.GUARD.failure(key, cache_key)
        if not result.get("counted", True):
            return  # derselbe falsche Anmeldekopf wie zuvor (z. B. offener Tab mit altem Passwort)
        client = self._client_text()
        if result["blocked_for"]:
            self._auth_retry = result["blocked_for"]
        line = f"[web] Anmeldung fehlgeschlagen von {client} ({result['count']}. Fehlversuch)"
        if result["started"]:
            line += f" – Quelle für {int(result['blocked_for'])} s gebremst"
        print(line, flush=True)
        if result["report"]:
            events.emit("access", "warn", "Anmeldung fehlgeschlagen",
                        {"attempts": result["reported"], "blocked_sources": authguard.GUARD.blocked_sources()},
                        source="web")

    def _deny_auth(self) -> None:
        retry = float(getattr(self, "_auth_retry", 0.0) or 0.0)
        if retry > 0:
            seconds = max(1, int(retry + 0.999))
            self.close_connection = True
            text = (f"Zu viele fehlgeschlagene Anmeldungen. Bitte in {seconds} s erneut versuchen.")
            self._send_json({"error": text, "code": "RATE_LIMITED", "retry_after": seconds}, HTTPStatus.TOO_MANY_REQUESTS,
                            {"Retry-After": str(seconds)})
            return
        if self.headers.get("Authorization", "")[:7].lower() == "bearer ":
            # Kein Basic-Dialog im Browser für ein Skript mit falschem Schlüssel.
            self._send_json({"error": "API-Schlüssel ungültig oder widerrufen", "code": "AUTH"}, HTTPStatus.UNAUTHORIZED,
                            {"WWW-Authenticate": 'Bearer realm="ntp-gui"'})
            return
        self._send(HTTPStatus.UNAUTHORIZED, b"authentication required\n", "text/plain; charset=utf-8",
                   {"WWW-Authenticate": 'Basic realm="ntp-gui", charset="UTF-8"'})

    @staticmethod
    def _api_path(raw: str) -> tuple[str, bool]:
        """Normalisiert den Pfad: /api/v1/<x> → bisheriger Pfad, /api/keys → /api/apikeys.

        Gibt (Pfad, ist_v1_index) zurück. Unbekannte /api/v1/-Pfade bleiben, wie sie
        sind (→ 404).
        """
        path = urlparse(raw).path.rstrip("/") or "/"
        if apiv1.is_index(path):
            return path, True
        legacy = apiv1.resolve(path)
        if legacy:
            path = legacy
        if path == "/api/keys" or path.startswith("/api/keys/"):
            path = "/api/apikeys" + path[len("/api/keys"):]
        return path, False

    def _serve_static(self, name: str) -> None:
        try:
            # Steuerzeichen und überlange Namen gibt es unter static/ nicht – gar nicht erst ans Dateisystem.
            if len(name) > 200 or any(ord(c) < 32 for c in name):
                raise ValueError("ungültiger Name")
            path = (STATIC_DIR / name).resolve()
            found = path.is_file() and STATIC_DIR.resolve() in path.parents
        except (OSError, ValueError):
            found = False
        if not found:
            self._send(HTTPStatus.NOT_FOUND, b"not found\n", "text/plain; charset=utf-8")
            return
        content_type = CONTENT_TYPES.get(path.suffix, "application/octet-stream")
        self._send(HTTPStatus.OK, path.read_bytes(), content_type,
                   {"Cache-Control": CACHED_SUFFIXES.get(path.suffix, "no-cache")})

    def _internal_error(self, where: str, exc: BaseException) -> None:
        """Unerwarteter Fehler: Einzelheiten nur ins Log, an den Client eine allgemeine Meldung (keine Pfade)."""
        print(pingwatch.redact(f"[web] Fehler bei {self.command} {where}: {type(exc).__name__}: {exc}"), flush=True)
        self.close_connection = True
        try:
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "Interner Fehler – Einzelheiten stehen im Log.")
        except OSError:
            pass

    def _cross_site_get(self, ident: dict, path: str) -> bool:
        """Teure GET-Route, angestoßen von einer fremden Seite? (Bearer-Schlüssel hängt kein Browser von sich aus an.)"""
        if not self._costly_get(path):
            return False
        if ident.get("kind") == "key":
            return False
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        return bool(site) and site not in SAME_ORIGIN_FETCH

    def _costly_get(self, path: str) -> bool:
        """GET-Route, die spürbar Arbeit macht (Sicherung, Diagnose, Hardware neu prüfen)?"""
        return path in COSTLY_GET_PATHS or (path == "/api/hardware"
                                            and self._query().get("refresh") in {"1", "true"})

    def _query(self) -> dict:
        return {k: v[-1] for k, v in parse_qs(urlparse(self.path).query).items()}

    def _ping(self) -> bool:
        """Lebenszeichen unter /ping beantworten; False: Anfrage gehört nicht hierher. Vor Anmeldung und Host-Prüfung,
        denn das Token in der Adresse ist der Zugang. Der Body bleibt ungelesen, danach schließt die Verbindung."""
        if not pingwatch.is_ping_path(self.path):
            return False
        self._log_ident = None
        if self._body_unread:
            self.close_connection = True
        status, body = pingwatch.handle(self.path, locked=bool(auth_info().get("locked")))
        try:
            self._send(HTTPStatus(status), body, "text/plain; charset=utf-8", {"Cache-Control": "no-store"})
        except BrokenPipeError:
            pass
        return True

    # --- GET -----------------------------------------------------------------
    def do_HEAD(self) -> None:
        path, _ = self._api_path(self.path)
        if self._costly_get(path):
            # Nur Köpfe, aber dieselbe Arbeit wie ein Download – dafür gibt es GET.
            self._send(HTTPStatus.METHOD_NOT_ALLOWED, b"", "text/plain; charset=utf-8", {"Allow": "GET"})
            return
        self.do_GET()

    def do_GET(self) -> None:
        received = time.time()   # t1 für /api/v1/time – so früh wie möglich
        if self._ping():
            return
        self._log_ident = None   # Handler lebt bei Keep-Alive über mehrere Anfragen
        path, index = self._api_path(self.path)
        if path in CLOCK_PUBLIC_PATHS and self._clock_public() and not auth_info().get("locked"):
            # Wer gültig angemeldet ist, bekommt die volle Antwort (mit Quellennamen); sonst die
            # öffentliche – nie 401 und für jeden Host-Namen (kein 403): Die öffentliche Antwort
            # enthält nur Zeit, Ampel, Genauigkeit und Art der Quelle, nichts, was DNS-Rebinding
            # lohnen würde. Ohne Passwort gibt es den Quellennamen nur über einen erlaubten Namen.
            ident = self._identity()
            full = (ident is not None and ident.get("kind") != "open"
                    and self._scope_ok(ident, "GET", path))
            open_known = (ident or {}).get("kind") == "open" and self._host_known()
            try:
                self._route_clock(path, received, public=not (full or open_known))
            except BrokenPipeError:
                pass
            return
        if path == "/healthz":
            healthy = bool(_healthz_tracking())
            if healthy:
                self._send_json({"status": "ok", "chrony": True})
            else:
                # Inhaltsarm wie bisher, aber wie jede JSON-Fehlerantwort mit error und code (nicht im Log:
                # der Docker-Healthcheck fragt alle 30 s).
                self._send_json({"status": "degraded", "chrony": False, "error": "chronyd antwortet nicht",
                                 "code": "CHRONY_UNREACHABLE"}, HTTPStatus.SERVICE_UNAVAILABLE)
            return
        if path == "/readyz":
            # Strenge Variante für keepalived, Load-Balancer und Uptime-Monitore: wie /healthz ohne Anmeldung
            # und für jeden Host-Namen, die Antwort enthält nur Wahrheitswerte.
            tracking = _healthz_tracking()
            state = current_readiness(tracking)
            if state["status"] == "ready":
                self._send_json(state)
            else:
                code = "CHRONY_UNREACHABLE" if not state.get("chrony") else "UNAVAILABLE"
                self._send_json({**state, "error": "nicht bereit", "code": code}, HTTPStatus.SERVICE_UNAVAILABLE)
            return
        if path == LOGOUT_PATH:
            self._logout_probe()
            return
        ident = self._identity()
        if ident is None:
            self._deny_auth()
            return
        if ident["kind"] == "locked":
            self._deny_locked()
            return
        if not self._host_ok(ident):
            return
        self._log_ident = "key" if ident.get("kind") == "key" else "dashboard"
        if not self._scope_ok(ident, "GET", path):
            self._deny_scope(ident, "GET", path)
            return
        if self._cross_site_get(ident, path):
            self._error(HTTPStatus.FORBIDDEN, "Anfrage abgelehnt (nur aus dem Dashboard heraus)", code="CSRF")
            return
        self._ident = ident
        self._note_transport(ident)
        try:
            if index:
                self._send_json(apiv1.describe())
            else:
                self._route_get(path, received)
        except BrokenPipeError:
            pass
        except Exception as exc:  # nie wegen eines Parserfehlers ausfallen
            self._internal_error(path, exc)

    @staticmethod
    def _clock_public() -> bool:
        try:
            return bool(settings.values().get("clock_public"))
        except Exception:
            return False

    def _route_clock(self, path: str, received: float, public: bool) -> None:
        """/clock, ihre statischen Dateien und /api/v1/time."""
        if path == "/api/v1/time":
            self._send_json(time_payload(received, public))
        elif path == "/api/v1/clock/profile":
            self._send_json(*profile_payload(self._query().get("p")))
        elif path == "/clock":
            self._serve_static("clock.html")
        else:
            self._serve_static(path[len("/static/"):])

    def _route_get(self, path: str, received: float | None = None) -> None:
        query = self._query()
        if path in ("/clock", "/api/v1/time", "/api/v1/clock/profile"):
            self._route_clock(path, received or time.time(), public=False)
        elif path == "/":
            self._serve_static("index.html")
        elif path.startswith("/static/"):
            self._serve_static(path[len("/static/"):])
        elif path == "/api/v1/summary":
            self._send_json(peer_summary_payload())
        elif path == "/api/v1/check":
            self._send_check(query.get("format") or "text")
        elif path == "/api/status":
            status = build_status()
            if isinstance(status.get("ui"), dict):
                status["ui"]["auth"] = auth_public(auth_info(), getattr(self, "_ident", None))
            if self._read_only_key() or env_flag("WEB_READONLY"):
                # Knöpfe „per Klick beheben“ nur für den, der sie auch drücken darf (Admin).
                status["insights"] = [{k: v for k, v in item.items() if k != "fixes"}
                                      if isinstance(item, dict) else item for item in status["insights"]]
            self._send_json(status)
        elif path == "/api/history" and query.get("format") == "csv":
            self._send_history_csv(query)
        elif path == "/api/history" and query.get("format") not in (None, "", "json"):
            self._error(HTTPStatus.BAD_REQUEST, "format muss json oder csv sein")
        elif path == "/api/report":
            # 1.15: Wochen-/Monatsbericht aus der 5-Minuten-Verdichtung (report.py), 5 min zwischengespeichert.
            try:
                cfg = settings.values()
                self._send_json(report.cached(HISTORY, query.get("von"), query.get("bis"),
                                              kind_of=lambda name: source_kind(name, cfg), scrub=report_titles))
            except report.ReportError as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
        elif path == "/api/history/days":
            self._send_json(daystats.payload(HISTORY))  # Tageswerte für den Jahreskalender (daystats.py)
        elif path == "/api/history":
            seconds = env_like(query.get("range"), 3600.0)
            points = int(env_like(query.get("points"), 600))
            samples = HISTORY.query(seconds if seconds > 0 else None, max(10, min(points, 3000)))
            self._send_json({"samples": samples,
                             "interval": settings.values()["history_interval"]})
        elif path == "/api/config":
            files = []
            for name, file_path in (("chrony.conf", CHRONY_CONF), ("ptp4l.conf", PTP4L_CONF)):
                try:
                    files.append({"name": name, "path": file_path,
                                  "content": Path(file_path).read_text()})
                except OSError:
                    continue
            primary = files[0] if files else {"path": CHRONY_CONF, "content": f"# {CHRONY_CONF} nicht lesbar"}
            self._send_json({"path": primary["path"], "content": primary["content"], "files": files})
        elif path == "/api/settings":
            schema = settings.public_schema(masked=self._read_only_key())
            schema["readonly"] = env_flag("WEB_READONLY")
            schema["auth"] = auth_public(auth_info(), getattr(self, "_ident", None))
            schema["reload"] = reload_status()
            schema["schema_version"] = settings.SCHEMA_VERSION
            schema["notes"] = settings.migration_notes(include_seen=False)
            self._send_json(schema)
        elif path == "/api/settings/notes":
            self._send_json({"schema": settings.schema_version(), "notes": settings.migration_notes()})
        elif path == "/api/backup":
            self._send_backup(query)
        elif path == "/api/move":
            self._send_json(self._move_state())
        elif path == "/api/backup/list":
            self._send_json({"backups": backup.stored(), "nightly": bool(settings.values().get("backup_nightly")),
                             "keep_nightly": backup.KEEP_NIGHTLY, "keep_auto": backup.KEEP_AUTO,
                             "keep_update": backup.KEEP_UPDATE})
        elif path == "/api/settings/export":
            body = json.dumps(settings.export_values(masked=self._read_only_key()), indent=2,
                              ensure_ascii=False).encode()
            self._send(HTTPStatus.OK, body, "application/json; charset=utf-8",
                       {"Content-Disposition": 'attachment; filename="ntp-gui-einstellungen.json"',
                        "Cache-Control": "no-store"})
        elif path == "/api/reload":
            self._send_json(reload_status())
        elif path == "/api/devices":
            self._send_json(devices.summary(settings.values()))
        elif path == "/api/hardware":
            refresh = query.get("refresh") in {"1", "true"}
            self._send_json(hardware.report(settings.values(), refresh=refresh))
        elif path == "/api/gps/calibration":
            cfg = settings.values()
            # Ohne window die letzten 24 h: über 30 Tage SQLite-Verlauf dauert es sonst Sekunden.
            window = calibration_window(query.get("window", query.get("seconds")))
            if window is None:
                self._error(HTTPStatus.BAD_REQUEST, "window muss eine Zahl ≥ 0 sein (Sekunden, höchstens "
                            f"{int(CALIBRATION_MAX_WINDOW)})")
                return
            since = time.time() - window
            # Nur Messpunkte seit der letzten Offset-Änderung: davor lief ein anderer Offset.
            not_before = gpsquality.offset_not_before(cfg)
            if not_before is not None and not_before > since:
                since = not_before
            samples = sharedtime.without_partners(HISTORY.snapshot(since), cfg)
            result = historymod.calibrate(samples, cfg["gps_refid"],
                                          float(cfg["gps_offset"]), float(cfg["gps_delay"]))
            result["since_offset_change"] = not_before
            # Im Modus „gemessen“ gilt nicht gps_delay, sondern die gemessene Schranke.
            self._send_json(gpsquality.annotate_calibration(result, cfg))
        elif path == "/api/gps/autocal":
            self._send_json(autocal.api_status(settings.values(), fresh=query.get("fresh") != "0"))
        elif path == "/api/gps/quality":
            cfg = settings.values()
            sources = chrony.detailed_sources() if cfg.get("gps_enable") else None
            self._send_json(gpsquality.api_status(cfg, HISTORY, sources, STATE_WATCH.gps_stability()))
        elif path == "/api/gps/antenna":
            self._send_json(gpsquality.antenna_status(query.get("a"), query.get("b")))
        elif path == "/api/gnss":
            self._send_json(gnssguard.GUARD.status(settings.values()))
        elif path == "/api/netgps":
            self._send_json(netgps_payload(self.headers.get("Host")))
        elif path == "/api/autopilot":
            self._send_json(autopilot.PILOT.payload())
        elif path == "/api/holdover":
            self._send_json(holdover.api_status())
        elif path == "/api/sources/report":
            # 1.14: Quellen-Zeugnis über 7/30 Tage (sourcereport.py), stündlich zwischengespeichert.
            days = sourcereport.parse_days(query.get("days"))
            if days is None:
                self._send_json({"error": "days muss 7 oder 30 sein"}, HTTPStatus.BAD_REQUEST)
            else:
                self._send_json(sourcereport.build(HISTORY, days))
        elif path == "/api/timeline":
            # 1.6 (T7): Zustandsband 24 h, Marker darin, Tagesbericht für gestern – vorverdichtet (timeline.py).
            self._send_json(timeline.build(HISTORY, titles=clientinfo.with_display_titles))
        elif path == "/api/overview/day":
            self._send_json(dayview.build(HISTORY))   # Tagesbild und Wochenmuster (dayview.py), zwischengespeichert
        elif path == "/api/timeline/markers":
            self._send_json(timeline.chart_markers(env_like(query.get("range"), 86400.0),
                                                   titles=clientinfo.with_display_titles))
        elif path == "/api/timeline/at":
            at = env_like(query.get("t"), float("nan"))
            if not math.isfinite(at):
                self._send_json({"error": "t fehlt (Unix-Zeit)"}, HTTPStatus.BAD_REQUEST)
            else:
                self._send_json(timeline.moment(HISTORY, at, titles=clientinfo.with_display_titles))
        elif path == "/api/events":
            limit = int(env_like(query.get("limit"), 500))
            since = env_like(query.get("since"), 0.0) or None
            until = env_like(query.get("until"), 0.0) or None
            level = query.get("level") if query.get("level") in events.LEVELS else None
            rows = events.query(since=since, until=until, kinds=query.get("kinds") or None,
                                level=level, limit=max(1, min(limit, 5000)))
            self._send_json({"events": clientinfo.with_display_titles(rows)})
        elif path == "/api/logs":
            level = query.get("level") if query.get("level") in {"warn", "crit"} else ""
            self._send_json(diagnostics.logs(int(env_like(query.get("lines"), 500)),
                                             str(query.get("q") or ""), level,
                                             diagnostics.parse_minute(query.get("minute"))))
        elif path == "/api/diagnostics/preview":
            # ?async=1 (die Seite): Bau im Hintergrund, Antwort spätestens nach JOB_WAIT – fertig
            # oder 202 mit Auftragsnummer; ?job=… fragt den Stand ab. Ohne beides wie bisher
            # (API: die Anfrage wartet, bis die Vorschau fertig ist).
            try:
                job_id = str(query.get("job") or "")
                if not job_id and str(query.get("async") or "") == "1":
                    job_id = diagnostics.start_job(settings.values(), self._diag_options(query))
                if job_id:
                    view = diagnostics.job_result(job_id, wait=diagnostics.JOB_WAIT)
                    if view is None:
                        self._send_json({"ok": False, "error": "Diese Vorschau gibt es nicht mehr. Bitte "
                                         "neu starten."}, HTTPStatus.NOT_FOUND)
                    elif view.get("pending"):
                        self._send_json(view, HTTPStatus.ACCEPTED)
                    else:
                        self._send_json(view)
                    return
                self._send_json(diagnostics.preview_locked(settings.values(), self._diag_options(query)))
            except diagnostics.BusyError as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.TOO_MANY_REQUESTS)
            except (diagnostics.LeakError, RuntimeError) as exc:
                self._leak_error(exc)
        elif path == "/api/diagnostics/bundle":
            try:
                body, filename = diagnostics.bundle_locked(settings.values(), self._diag_options(query),
                                                           reuse=str(query.get("reuse") or "") or None)
            except diagnostics.StaleError as exc:
                self._send_json({"ok": False, "stale": True, "error": str(exc)}, HTTPStatus.CONFLICT)
                return
            except (diagnostics.LeakError, RuntimeError) as exc:
                self._leak_error(exc)
                return
            # Name aus dem Zeitpunkt des Pakets (wie Ordner und MANIFEST darin), nicht des Downloads.
            self._send(HTTPStatus.OK, body, "application/gzip",
                       {"Content-Disposition": f'attachment; filename="{filename}"',
                        "Cache-Control": "no-store"})
        elif path == "/api/recording":
            self._send_json(recording_status())
        elif path == "/api/temperature":
            self._send_json(temperature_payload(query))
        elif path == "/api/leap":
            self._send_json(leap.status(settings.values(), chrony.tracking()))
        elif path == "/api/clockquality/allan":
            self._send_json(ALLAN.get())
        elif path == "/api/enforce/snippets":
            self._send_json(enforce.api_snippets(query, settings.values()))
        elif path == "/api/enforce/check":
            cfg = settings.values()
            self._send_json(enforce.api_check(query, cfg, system_info(cfg)["addresses"], chrony.tracking(),
                                              dnsfwd.api_status(cfg)))
        elif path == "/api/loops":
            self._send_json(LOOP_GUARD.status())
        elif path == "/api/dns":
            self._send_json(dnsfwd.api_status(settings.values()))
        elif path == "/api/clients/offsets":
            payload = clientmon.status()
            payload["clients"] = _visible(payload["clients"])
            payload["names"] = clientinfo.names()
            self._send_json(payload)
        elif path == "/api/clients/devices":
            self._send_json(clientdev.View(chrony.clients(), alarm_ips=STATE_WATCH.client_alarm_ips()).payload())
        elif path == "/api/clients/overview":
            self._send_json(clientinfo.overview(_visible(clientmon.status()["clients"]), clientinfo.all_meta()))
        elif path == "/api/clients/detail":
            seconds = env_like(query.get("range"), float(clientmon.SAMPLE_RETENTION))
            seconds = max(60.0, min(seconds, float(clientmon.SAMPLE_RETENTION)))
            try:
                # Auch Geräte, die nur chronyd kennt, haben eine Detailseite (die Liste verlinkt jedes).
                result = clientdev.detail(query, settings.values(), time.time() - seconds, chrony.clients(),
                                          STATE_WATCH.client_alarm_ips())
            except clientinfo.MetaError as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
                return
            if result is None:
                self._error(HTTPStatus.NOT_FOUND, "Dieses Gerät ist (noch) nicht bekannt.")
                return
            self._send_json(result)
        elif path == "/api/clients/troubleshoot":
            try:
                result = troubleshoot_view(query.get("ip"))
            except troubleshoot.InputError as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
                return
            self._send_json(result)
        elif path == "/api/clients/config":
            try:
                result = clientconf.api_payload(query, settings.values(), peers.client_entries())
            except clientconf.ConfigError as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
                return
            self._send_json(result)
        elif path == "/api/nts/certificate":
            basic = (getattr(self, "_ident", None) or {}).get("kind") == "basic"
            self._send_json(nts_certificate(settings.values(), basic and not env_flag("WEB_READONLY")))
        elif path == "/api/nts/ca.crt":
            text = clientconf.ca_certificate()
            if not text:
                self._error(HTTPStatus.NOT_FOUND, "Es gibt noch keine eigene Zertifizierungsstelle.")
                return
            self._send(HTTPStatus.OK, text.encode("ascii"), "application/x-x509-ca-cert",
                       {"Content-Disposition": 'attachment; filename="ntp-gui-ca.crt"', "Cache-Control": "no-store"})
        elif path == "/api/nts/found":
            self._send_json(nts_found())
        elif path == "/api/clients/groups":
            status = clientmon.status()
            # Wie Detailseite und Uhrgüte: private Einträge (MAC, Kopffelder) – sonst fiele die
            # Software-Vermutung schwächer aus als auf der Detailseite. Ohne Messung: gespeicherter Stand.
            snap = _visible(clientmon.private_snapshot())
            self._send_json(clients3.view(snap, str(query.get("by") or "group"), clientinfo.all_meta(),
                                          clients3.rules(), clients3.quality_all(), now=time.time(),
                                          monitor_since=status.get("since"), running=bool(status.get("running"))))
        elif path == "/api/clients/quality":
            seen = _visible(clientmon.private_snapshot())
            self._send_json(clients3.quality_overview({ip: q for ip, q in clients3.quality_all().items() if ip in seen}))
        elif path == "/api/clients/rules":
            self._send_json({"rules": {ip: clients3.public_rule(r) for ip, r in clients3.rules().items()},
                             "inventory": clients3.INVENTORY.status()})
        elif path == "/api/clients/pass":
            addr = clientinfo.clean_ip(query.get("ip"))
            if addr is None:
                self._error(HTTPStatus.BAD_REQUEST, "Ungültige IP-Adresse.")
                return
            cfg = settings.values()
            data = clients3.device_pass(addr, cfg, chrony_row=chrony_client_row(addr))
            if data is None:
                self._error(HTTPStatus.NOT_FOUND, "Dieses Gerät ist (noch) nicht bekannt.")
                return
            if str(query.get("share") or "") == "1":
                try:
                    self._send_json(clients3.shared_pass(data, cfg))
                except clients3.PassLeak as exc:
                    self._error(HTTPStatus.CONFLICT, str(exc))
                return
            self._send_json(data)
        elif path == "/api/notify":
            payload = notify.api_config()
            payload["heartbeat"] = _heartbeat_status(full=True)
            payload["mqtt"] = _mqtt_status(full=True)
            self._send_json(payload)
        elif path == "/api/notify/status":
            self._send_json(notify.api_status())
        elif path == "/api/peers":
            self._send_json(peers.api_payload(own_group_member))
        elif path == "/api/pings":
            self._send_json(pingwatch.api_payload())
        elif path == "/api/owndevices":
            self._send_json(owndevices.api_payload(self._query().get("range", 86400)))
        elif path == "/api/apikeys":
            self._send_json({"keys": apikeys.list(), "auth_enabled": auth_info()["enabled"]})
        elif path == "/api/v1/instance":
            self._send_json(instance.info())
        elif path == "/api/setup":
            self._send_json(setup_payload(readonly=env_flag("WEB_READONLY"), can_write=not self._read_only_key()))
        elif path == "/api/update":
            self._send_json(updatecheck.checker(VERSION).status())
        elif path == "/metrics":
            self._send(HTTPStatus.OK, build_metrics().encode(), "text/plain; version=0.0.4; charset=utf-8")
        elif path == "/api" or path.startswith("/api/"):
            self._error(HTTPStatus.NOT_FOUND, "Unbekannter API-Pfad. Die Liste steht unter GET /api/v1.")
        else:
            self._send(HTTPStatus.NOT_FOUND, b"not found\n", "text/plain; charset=utf-8")

    def _diag_options(self, query: dict) -> dict:
        options = diagnostics.options_from_query(query)
        options.update(version=VERSION, uptime_seconds=int(time.monotonic() - START_MONO),
                       chrony_conf=CHRONY_CONF,
                       history=HISTORY.snapshot(time.time() - 86400))
        try:
            options["allan"] = allan.compact(ALLAN.get(wait=False))  # nicht auf eine laufende Rechnung warten
        except Exception:  # nie das Paket deswegen verlieren
            options["allan"] = None
        return options

    def _pickup_key(self) -> str | None:
        """Kennung des API-Schlüssels, mit dem diese Anfrage kommt (Abholung der Sicherung), sonst None."""
        ident = getattr(self, "_ident", None) or {}
        return str(ident.get("id") or "?") if ident.get("kind") == "key" else None

    def _pickup_take(self, key_id: str | None) -> bool:
        """Drossel je Schlüssel (BACKUP_PICKUP). False: 429 mit Retry-After ist schon gesendet."""
        if key_id is None:
            return True   # Anmeldung im Dashboard: wie bisher ohne eigene Drossel
        wait = BACKUP_PICKUP.take(key_id)
        if wait <= 0:
            return True
        seconds = max(1, int(wait + 0.999))
        self._send_json({"error": f"Mit diesem Schlüssel wurde die Sicherung gerade erst abgeholt (höchstens eine "
                                  f"Abholung je {BACKUP_PICKUP_INTERVAL} s). Bitte in {seconds} s erneut versuchen.",
                         "code": "RATE_LIMITED", "retry_after": seconds}, HTTPStatus.TOO_MANY_REQUESTS,
                        {"Retry-After": str(seconds)})
        return False

    def _send_backup(self, query: dict) -> None:
        """GET /api/backup: neue Sicherung (oder mit name= eine gespeicherte) als Download. Per API-Schlüssel
        (Recht „backup“ oder „admin“) gedrosselt und mit einem Eintrag im Ereignisprotokoll je Abholung."""
        headers = {"Cache-Control": "no-store"}  # nosniff kommt mit SECURITY_HEADERS
        name = query.get("name")
        key_id = self._pickup_key()
        if name is not None:
            path = backup.stored_path(name)
            if path is None:
                self._error(HTTPStatus.NOT_FOUND, "Diese gespeicherte Sicherung gibt es nicht (mehr).")
                return
            if not self._pickup_take(key_id):
                return
            headers["Content-Disposition"] = f'attachment; filename="ntp-gui-{name}"'
            try:
                self._send_file(path, "application/gzip", headers)
            except Exception:
                if key_id is not None:
                    BACKUP_PICKUP.refund(key_id)   # nicht abgeholt – nächster Versuch sofort möglich
                raise
            if key_id is not None:
                backup.pickup_event(key_id, stored=True)   # erst nach vollständiger Auslieferung
            return
        if not self._pickup_take(key_id):
            return
        # Nur eine neue Sicherung gleichzeitig: Jede legt bis zur Auslieferung eine volle Kopie im
        # Datenverzeichnis ab – viele langsam gelesene Downloads füllten sonst den Speicher.
        # Kurz warten: Der vorige Empfänger hat das letzte Byte schon, bevor hier aufgeräumt ist.
        if not BACKUP_DOWNLOAD_SLOT.acquire(timeout=BACKUP_SLOT_WAIT):
            if key_id is not None:
                BACKUP_PICKUP.refund(key_id)
            seconds = BACKUP_BUSY_RETRY
            self._send_json({"error": f"Gerade läuft schon eine Sicherung. Bitte in "
                                      f"{seconds} s erneut versuchen.", "code": "RATE_LIMITED",
                             "retry_after": seconds}, HTTPStatus.TOO_MANY_REQUESTS, {"Retry-After": str(seconds)})
            return
        try:
            dest = backup.download_path()
            try:
                try:
                    manifest = backup.create(dest, VERSION)
                except Exception:
                    if key_id is not None:
                        BACKUP_PICKUP.refund(key_id)   # keine Abholung – nächster Versuch sofort möglich
                    raise
                headers["Content-Disposition"] = f'attachment; filename="{backup.file_name(manifest["created"])}"'
                if key_id is not None:
                    backup.pickup_event(key_id, stored=False)
                self._send_file(dest, "application/gzip", headers)
            finally:
                backup.drop_download(dest)
        finally:
            BACKUP_DOWNLOAD_SLOT.release()

    def _csrf_upload_ok(self, ident: dict | None) -> bool:
        """Wie _csrf_ok, aber für den Upload einer Sicherung (Body ist die .tar.gz, kein JSON).
        Schutz vor fremden Seiten: Pflicht-Kopf X-NTP-GUI (erzwingt eine CORS-Vorabfrage, die
        niemand beantwortet) und ein mitgeschickter Origin muss zum Host passen."""
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype not in ("application/gzip", "application/x-gzip", "application/octet-stream"):
            return False
        if ident is not None and ident.get("kind") == "key":
            return True
        if self.headers.get("X-NTP-GUI") != "1":
            return False
        origin = self.headers.get("Origin")
        return not origin or self._origin_host(origin) == self.headers.get("Host", "")

    @staticmethod
    def _origin_host(origin: str) -> str | None:
        """Host aus dem Origin-Kopf, None = unlesbar (passt zu keinem Host)."""
        try:
            return urlparse(origin).netloc
        except ValueError:
            return None

    def _restore_preview(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        self.close_connection = True  # nach einem Upload immer neu verbinden (Body evtl. ungelesen)
        if length > backup.MAX_UPLOAD:
            self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                        f"Die Datei ist zu groß (höchstens {backup.MAX_UPLOAD // (1024 * 1024)} MiB).")
            return
        if length <= 0:
            self._error(HTTPStatus.BAD_REQUEST, "Keine Datei hochgeladen.")
            return
        REAPER.arm(self.connection, UPLOAD_READ_DEADLINE)
        try:
            result = backup.stage_upload(self.rfile, length)
        except backup.RestoreError as exc:
            if not REAPER.disarm(self.connection):  # Frist abgelaufen: Verbindung ist schon zu
                status = (HTTPStatus.CONFLICT if isinstance(exc, backup.RestoreBusy)
                          else HTTPStatus.UNPROCESSABLE_ENTITY)
                self._error(status, str(exc), written=False)
            return
        if REAPER.disarm(self.connection):
            backup.discard(result["token"])
            return
        self._send_json(result)

    # --- Umzug auf ein neues Gerät (umzug.py) ----------------------------------
    def _move_state(self) -> dict:
        """GET /api/move."""
        login = (getattr(self, "_ident", None) or {}).get("kind") == "basic"
        return {"export": login, "reason": None if login else "password_required",
                "nts": umzug.nts_active(settings.values()), "readonly": env_flag("WEB_READONLY"), **umzug.state()}

    def _move_error(self, exc: umzug.MoveError) -> None:
        status = HTTPStatus.CONFLICT if exc.code in ("busy", "expired", "apply", "nts") else (
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE if exc.code == "size" else HTTPStatus.UNPROCESSABLE_ENTITY)
        self._error(status, str(exc), reason=exc.code, **({"values": exc.values} if exc.values else {}))

    def _move_upload(self) -> None:
        """POST /api/move/upload: verschlüsselte Datei ablegen. Geprüft wird sie erst mit dem Passwort."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        self.close_connection = True   # wie _restore_preview
        if length <= 0:
            self._error(HTTPStatus.BAD_REQUEST, "Keine Datei hochgeladen.")
            return
        REAPER.arm(self.connection, UPLOAD_READ_DEADLINE)
        try:
            result = umzug.upload(self.rfile, length)
        except umzug.MoveError as exc:
            if not REAPER.disarm(self.connection):
                self._move_error(exc)
            return
        if REAPER.disarm(self.connection):
            umzug.cancel(result["token"])
            return
        self._send_json(result)

    def _password_confirmed(self, password: str) -> bool:
        """Dashboard-Passwort noch einmal prüfen, mit derselben Bremse wie die Anmeldung. Antwortet selbst, wenn es nicht passt."""
        info, key = auth_info(), self._client_key()
        self._auth_retry = authguard.GUARD.reserve(key)
        if self._auth_retry > 0:
            self._deny_auth()
            return False
        try:
            with authguard.GUARD.slot() as got:
                if not got:
                    self._auth_retry = 2.0
                ok = got and bool(password) and self._check_password(info, str(info["user"] or ""), password)
            if got and not ok:
                self._auth_failed(key)
        finally:
            authguard.GUARD.release(key)
        if self._auth_retry > 0:
            self._deny_auth()
        elif not ok:
            self._error(HTTPStatus.FORBIDDEN, "Das Passwort für das Dashboard stimmt nicht.", code="AUTH",
                        reason="current_password",
                        fields={"current_password": "Gib das Passwort ein, mit dem du dich hier anmeldest"})
        return bool(ok)

    def _move(self, action: str, data: dict, ident: dict) -> None:
        """POST /api/move/… – Passwort und Code nur im Body, nie in Log, Ereignis oder Fehlertext."""
        def nts(word: str) -> bool:
            return request_nts(word, 0.0)[0]
        try:
            if action == "export":
                self._move_export(data, ident, nts)
            elif action == "open":
                self._send_json(umzug.open_file(data.get("token"), data.get("password"), VERSION, auth_info()["enabled"]))
            elif action == "apply":
                result = umzug.apply(data.get("token"), VERSION, auth_info()["enabled"], code=data.get("code"),
                                     without_nts=data.get("without_nts") is True, request=nts)
                AUTH_CACHE.clear()
                autopilot.note_manual()
                events.emit("settings", "warn", "Umzug übernommen", {"rows": result.pop("rows", None)}, source="web")
                for module in (sourcereport, report, dayview):   # wie nach dem Wiederherstellen
                    module.reset()
                self._send_json(self._after_change(result))
            elif action == "nts":
                state = umzug.nts_again(data.get("code"), nts)
                if state != "done":
                    raise umzug.MoveError("nts", "Das NTS-Zertifikat ließ sich nicht übernehmen. Versuch es noch einmal.")
                self._send_json({"ok": True, "nts": state, "reload_triggered": trigger_reload()})
            else:
                if action == "cancel":
                    umzug.cancel(data.get("token"))
                else:
                    umzug.close()
                self._send_json({"ok": True})
        except umzug.MoveError as exc:
            self._move_error(exc)

    def _move_export(self, data: dict, ident: dict, nts) -> None:
        if ident.get("kind") != "basic":
            self._error(HTTPStatus.FORBIDDEN, "Setz zuerst ein Passwort für das Dashboard. Sonst käme jeder im Netz an "
                        "deine Schlüssel.", reason="password_required")
            return
        try:
            password = umzugbox.clean_secret(data.get("password"))
        except umzugbox.BoxError as exc:
            raise umzug.MoveError(exc.code, str(exc)) from None
        current = data.get("current_password")
        if not self._password_confirmed(current if isinstance(current, str) else ""):
            return
        if not BACKUP_DOWNLOAD_SLOT.acquire(timeout=BACKUP_SLOT_WAIT):
            self._send_json({"error": f"Gerade läuft schon eine Sicherung. Bitte in {BACKUP_BUSY_RETRY} s erneut versuchen.",
                             "code": "RATE_LIMITED", "retry_after": BACKUP_BUSY_RETRY}, HTTPStatus.TOO_MANY_REQUESTS,
                            {"Retry-After": str(BACKUP_BUSY_RETRY)})
            return
        try:
            # Ohne Stelle nur auf ausdrücklichen Wunsch, etwa wenn sie sich nicht einpacken lässt.
            wanted = data.get("without_nts") is not True and umzug.nts_active(settings.values())
            box = umzug.nts_request_box(nts) if wanted else None
            if box and umzug._looks_like_place(box["name"]):   # die Stelle gilt für einen Namen, der einen Ort verrät
                box = None
            env = env_credentials()
            login = {"user": env["user"], "password": env["password"]} if env["password"] else settings.stored_credentials()
            dest = backup.download_path()
            try:
                backup.create(dest, VERSION, moving=True)   # die normale Sicherung, ohne Geheimnisse
                meta = umzug.build(VERSION, login, _host_name(self.headers.get("Host") or ""),
                                   umzug.nts_public(box) if box else None)
                with open(dest, "rb") as handle:
                    self._send_move(password, meta, box, handle)
            finally:
                backup.drop_download(dest)
        finally:
            BACKUP_DOWNLOAD_SLOT.release()

    def _send_move(self, password: str, meta: bytes, box: dict | None, handle) -> None:
        size = os.fstat(handle.fileno()).st_size
        if size > backup.MAX_UPLOAD:
            raise umzug.MoveError("size", "Der Verlauf ist zu groß für eine Datei. Behalte weniger Tage.")
        try:
            length, chunks = umzugbox.seal_move(password, meta, box["box"] if box else b"", handle, size)
            first = next(chunks)   # startet openssl: Fehlt es, kommt noch eine richtige Fehlerantwort
        except umzugbox.BoxError as exc:
            raise umzug.MoveError("invalid", str(exc)) from None
        events.emit("access", "warn", "Umzugsdatei erstellt", {}, source="web")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", umzug.MEDIA_TYPE)
        self.send_header("Content-Length", str(length))
        self.send_header("Content-Disposition", f'attachment; filename="{umzug.file_name()}"')
        self.send_header("Cache-Control", "no-store")
        if box:
            self.send_header("X-NTPGUI-NTS", box["number"])
        self.end_headers()
        try:
            self.wfile.write(first)
            for chunk in chunks:
                for start in range(0, len(chunk), WRITE_CHUNK):
                    self.wfile.write(chunk[start:start + WRITE_CHUNK])
        except Exception as exc:   # noqa: BLE001 – die Antwort läuft schon: abbrechen, nie eine Fehlerseite anhängen
            self.close_connection = True
            print(f"[umzug] Datei nicht fertig gesendet: {type(exc).__name__}", flush=True)
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        finally:
            chunks.close()

    def _leak_error(self, exc: Exception) -> None:
        # Nur Art und Fundstelle – den gefundenen Text selbst nicht noch einmal ausgeben.
        leaks = [{"kind": f.get("kind"), "path": f.get("path")} for f in getattr(exc, "findings", [])]
        self._send_json({"ok": False, "error": str(exc), "leaks": leaks}, HTTPStatus.INTERNAL_SERVER_ERROR)

    # --- POST ----------------------------------------------------------------
    def _csrf_ok(self, ident: dict | None = None) -> bool:
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return False
        if ident is not None and ident.get("kind") == "key":
            # Einen Bearer-Schlüssel hängt kein Browser von sich aus an eine fremde Anfrage.
            return True
        if self.headers.get("X-NTP-GUI") != "1":
            return False
        origin = self.headers.get("Origin")
        if origin:
            host = self.headers.get("Host", "")
            if self._origin_host(origin) != host:
                return False
        return True

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            raise ValueError("Anfrage zu groß")
        raw = self.rfile.read(length) if length else b"{}"
        reaped = REAPER.disarm(self.connection)
        if len(raw) < length or reaped:
            self.close_connection = True
            raise ValueError("Anfrage unvollständig")
        self._body_unread = False
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except RecursionError:
            raise ValueError("JSON zu tief verschachtelt") from None
        if not isinstance(data, dict):
            raise ValueError("JSON-Objekt erwartet")
        return data

    def do_POST(self) -> None:
        if self._ping():
            return
        self._log_ident = None
        path, index = self._api_path(self.path)
        ident = self._identity()
        if ident is None:
            self.close_connection = True  # Body bleibt ungelesen – nicht als nächste Anfrage deuten
            self._deny_auth()
            return
        if ident["kind"] == "locked":
            self._deny_locked()
            return
        if not self._host_ok(ident):
            return
        self._log_ident = "key" if ident.get("kind") == "key" else "dashboard"
        self._note_transport(ident)
        if index:
            self._error(HTTPStatus.METHOD_NOT_ALLOWED, "GET /api/v1 beschreibt die API. Hier gibt es nichts zu senden")
            return
        if not self._scope_ok(ident, "POST", path):
            self.close_connection = True
            self._deny_scope(ident, "POST", path)
            return
        upload = path in ("/api/restore/preview", "/api/move/upload")
        if not (self._csrf_upload_ok(ident) if upload else self._csrf_ok(ident)):
            self.close_connection = True  # ein evtl. Body bleibt ungelesen
            self._error(HTTPStatus.FORBIDDEN, "Anfrage abgelehnt (nur aus dem Dashboard heraus)", code="CSRF")
            return
        if env_flag("WEB_READONLY") and path not in READ_ONLY_POSTS:
            self.close_connection = True
            self._error(HTTPStatus.FORBIDDEN, "Einstellungen sind gesperrt (WEB_READONLY)", code="READONLY")
            return
        if upload:
            try:
                if path == "/api/move/upload":
                    self._move_upload()
                else:
                    self._restore_preview()
            except BrokenPipeError:
                pass
            except Exception as exc:
                # Kein roher Ausnahmetext an die Seite – Einzelheiten nur ins Log.
                print(f"[backup] Prüfung der Sicherung fehlgeschlagen: {type(exc).__name__}: {exc}", flush=True)
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR,
                            "Die Sicherung ließ sich nicht prüfen (Details im Log). Es wurde nichts geändert.")
            return
        try:
            data = self._read_json()
        except (ValueError, UnicodeDecodeError) as exc:
            try:
                if path in READ_ONLY_POSTS and str(exc) == "Anfrage zu groß":
                    self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                                "Der Text ist zu groß – höchstens 32 KB.", code="TOO_LARGE")
                    return
                self._error(HTTPStatus.BAD_REQUEST, f"Ungültige Anfrage: {exc}")
            except OSError:
                pass  # Verbindung nach Fristablauf schon geschlossen
            return
        try:
            self._route_post(path, data, ident)
        except settings.ValidationError as exc:
            self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc),
                        fields=getattr(exc, "fields", {}))
        except BrokenPipeError:
            pass
        except Exception as exc:
            self._internal_error(path, exc)

    def _after_change(self, result: dict) -> dict:
        changed = result.get("changed")
        if isinstance(changed, (list, dict, set, tuple)) and "trusted_proxies" in changed:
            # Neue Proxy-Liste gilt sofort – alte HTTPS-Hinweise beruhten auf der alten.
            webtransport.WATCH.reset()
        try:
            mqtt.start(summary_payload, VERSION, mqtt_flags)   # MQTT folgt seinen Einstellungen ohne Neustart (Thread nur, wenn an)
        except Exception:
            pass
        reloaded = trigger_reload() if result.get("restart") else False
        result["reload_triggered"] = reloaded
        if result.get("restart") and not reloaded:
            result["reload_note"] = ("Gespeichert, aber die Zeitdienste ließen sich nicht neu starten. "
                                     "Bitte starte den Container neu.")
        return result

    @staticmethod
    def _settings_event(title: str, result: dict, ident: dict) -> None:
        """Nur die Schlüssel ins Protokoll, nie die Werte (Hostnamen, Pfade …)."""
        autopilot.note_manual()
        changed = result.get("changed")
        keys = sorted(changed) if isinstance(changed, (list, dict, set, tuple)) else []
        if not keys:
            return
        data = {"keys": keys[:50], "restart": bool(result.get("restart"))}
        if ident.get("kind") == "key":
            data["api_key"] = ident.get("id")
        events.emit("settings", "info", f"{title}: {', '.join(keys[:8])}{' …' if len(keys) > 8 else ''}",
                    data, source="api" if ident.get("kind") == "key" else "web")

    def _clock_signal(self, data: dict, ident: dict) -> None:
        """POST /api/v1/clock/signal: On-Air/REC-Signal setzen. Rate-Limit je Schlüssel (alle Anmeldungen teilen sich
        einen Zähler), nur feste Werte; ins Protokoll kommt der Wechsel ohne Adresse des Aufrufers."""
        by_key = ident.get("kind") == "key"
        if not CLOCK_SIGNAL_RATE.allow(f"key:{ident.get('id')}" if by_key else "session"):
            self._send_json({"error": f"Zu viele Anfragen – höchstens {CLOCK_SIGNAL_RATE.rate} je Sekunde."},
                            HTTPStatus.TOO_MANY_REQUESTS, {"Retry-After": "1"})
            return
        try:
            state, ttl = clocksignal.parse(data)
        except clocksignal.SignalError as exc:
            self._error(HTTPStatus.BAD_REQUEST, str(exc), states=list(clocksignal.STATES))
            return
        by = {"source": "api" if by_key else "web", "api_key": ident.get("id") if by_key else None}
        result = CLOCK_SIGNAL.set(state, ttl, by)
        # Mit Ablaufzeit: Ein Zeitgeber liest den Zustand, sobald sie um ist – so steht „aus“ auch dann rechtzeitig
        # im Protokoll, wenn kein Bildschirm abfragt. Ohne Ablaufzeit wird er abgestellt.
        _signal_timer("expiry", result["expires_in"] + 0.05 if result["expires_in"] else None, clock_signal)
        expired_by = result.pop("expired_by")
        if result.pop("expired"):   # war schon abgelaufen, aber noch nicht eingetragen
            signal_audit(signal_expired_entry(expired_by))
        changed, ttl_changed = result.pop("changed"), result.pop("ttl_changed")
        if changed or ttl_changed:
            # Auch derselbe Zustand mit anderer Ablaufzeit steht im Protokoll: Wer eine Ablaufzeit setzt, verkürzt
            # oder aufhebt, bestimmt, wann das Signal ausgeht.
            signal_audit({"state": state, "ttl": result["expires_in"], **by,
                          "reason": None if changed else "ttl_changed"})
        self._send_json(result)

    def _save_settings(self, changes: dict, defaults, ident: dict) -> None:
        """Der Weg von POST /api/settings: prüfen, speichern, protokollieren, Dienste neu laden."""
        warnings = self._check_shared_time(changes, defaults)
        self._chrony_accepts(changes, defaults)
        result = settings.save(changes, defaults)
        if warnings:
            result["warnings"] = [*result.get("warnings", []), *warnings]
        self._settings_event("Einstellungen geändert", result, ident)
        self._send_json(self._after_change(result))

    def _netgps(self, data: dict, ident: dict) -> None:
        """POST /api/netgps: prüfen, eintragen, mitzählen lassen, zurücknehmen."""
        action, cfg = data.get("action"), settings.values()
        if action not in ("check", "apply", "count", "observe", "remove", "undo"):
            raise netgps.NetGpsError("input", "action muss check, apply, count, observe, remove oder undo sein")
        if os.path.isfile(confgen.CUSTOM_CHRONY):
            raise netgps.NetGpsError("custom", "Eine eigene chrony.conf ist eingehängt. Trag das Gerät dort ein.")
        device, defaults, effects, host = None, [], [], netgps.host_address(self.headers.get("Host"))
        if action in ("check", "apply"):
            server_ip = netgps.clean_server(data.get("server")) or owndevices.server_ip() or host
            device = netgps.check(data.get("address"), data.get("kind"), data.get("link"), cfg, chrony.tracking(),
                                  netgps.own_addresses([server_ip, host]), server_ip)
            if not device["ok"]:
                if action == "apply":
                    self._error(HTTPStatus.CONFLICT, "Das Gerät lässt sich so nicht übernehmen. Prüfe es noch einmal.",
                                reason=device["code"])
                else:
                    self._send_json({"device": device, "preview": None})
                return
            names = [s.get("hostname") for s in chrony.detailed_sources() if sharedtime.address(s.get("name")) == device["address"]]
            changes = netgps.adopt(cfg, device["address"], device["kind"], device["link"], names, server_ip)
        elif action == "undo":
            netgps.undo_changes(cfg)
            rows = netgps.status(cfg, chrony.detailed_sources(), chrony.tracking(), host=host)
            changes, defaults, effects = netgps.undo_safely(cfg, rows, settings.preview_values)
        else:
            address = sharedtime.address(data.get("address")) or ""
            changes = netgps.remove(cfg, address) if action == "remove" else netgps.set_counting(cfg, address, action == "count")
            row = next(d for d in netgps.status(cfg, chrony.detailed_sources(), chrony.tracking(), host=host) if d["address"] == address)
            if action == "count" and not (row["can_count"] or row["counting"]):
                raise netgps.NetGpsError("not_ready", "Das Gerät liefert gerade keine brauchbare Zeit vom GPS.")
        effects = [*effects, *netgps.effects(cfg, settings.preview_values(changes, defaults), action in ("check", "apply"))]
        if action == "check" or data.get("preview") is True:
            self._check_shared_time(changes, defaults)
            self._send_json({"device": device, "preview": confgen.preview(changes, defaults), "effects": effects})
            return
        warnings = self._check_shared_time(changes, defaults)
        self._chrony_accepts(changes, defaults)
        with settings._LOCK:    # Prüfen dauert: Gespeichert wird nur auf den Stand, der geprüft wurde.
            if any(settings.values()[key] != cfg[key] for key in netgps.KEYS):
                raise netgps.NetGpsError("changed", "Die Zeitquellen wurden gerade geändert. Versuch es noch einmal.")
            before = settings.saved_values()
            result = settings.save(changes, defaults)
            if action == "undo":
                netgps.forget()
            else:
                netgps.remember(before, settings.values())
        if warnings:
            result["warnings"] = [*result.get("warnings", []), *warnings]
        self._settings_event("GPS im Netz geändert", result, ident)
        self._send_json({"device": device, "effects": effects, **self._after_change(result)})

    def _nts_request(self, action: str, seconds: float) -> None:
        done, wait = request_nts(action, seconds)
        if done:
            self._send_json({"requested": True}, HTTPStatus.ACCEPTED)
        elif wait:
            self._send_json({"error": f"Zu viele Anfragen. Versuch es in {wait} s noch einmal.", "code": "RATE_LIMITED",
                             "retry_after": wait}, HTTPStatus.TOO_MANY_REQUESTS, {"Retry-After": str(wait)})
        else:
            self._error(HTTPStatus.SERVICE_UNAVAILABLE, "Der Container nimmt gerade keine Anforderung an. "
                        "Starte ihn neu.")

    def _nts_certificate(self, data: dict, ident: dict) -> None:
        """POST /api/nts/certificate."""
        action, cfg = data.get("action"), settings.values()
        if action == "scan":
            self._nts_request("scan", NTS_SCAN_SECONDS)
        elif action == "create":
            name = data.get("name", cfg.get("nts_server_name"))
            if not isinstance(name, str) or not name.strip():
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "Trag einen Namen für diesen Server ein.",
                            reason="name_missing")
                return
            changes = {"nts_own_ca": True, "nts_server_enable": True, "nts_server_name": name}
            defaults = ["nts_server_cert", "nts_server_key"]
            after = settings.nts_cert_source(settings.preview_values(changes, defaults))
            if after["fixed"] == "locked":
                self._error(HTTPStatus.CONFLICT, CONFIG_LOCKED, reason="config_locked")
                return
            if after["source"] != "own" or os.path.isfile(confgen.CUSTOM_CHRONY):
                self._error(HTTPStatus.CONFLICT, "Eigene Zertifikatsdateien oder eine eigene chrony.conf gehen vor. "
                            "Nimm sie zuerst heraus.", reason="source_fixed")
                return
            self._save_settings(changes, defaults, ident)
        elif action == "select":
            found, number = nts_found(), data.get("id")
            if found["scanned"] is None or data.get("scanned") != found["scanned"]:
                self._error(HTTPStatus.CONFLICT, "Die Liste ist veraltet. Such noch einmal.", reason="stale_scan")
                return
            item = next((i for i in found["items"] if i["id"] == number and not isinstance(number, bool)), None)
            if item is None or not item["usable"] or not item["key"]:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "Dieses Zertifikat ist nicht nutzbar.")
                return
            # Die Pfade kommen aus dem Suchergebnis, nie aus der Anfrage, und gehen durch die übliche Prüfung.
            self._save_settings({"nts_server_cert": item["cert"], "nts_server_key": item["key"],
                                 "nts_server_enable": True}, None, ident)
        elif action == "off":
            changes = {"nts_own_ca": False}
            if settings.nts_cert_source(settings.preview_values(changes))["source"] == "none":
                changes["nts_server_enable"] = False   # sonst bliebe der NTS-Server an, aber ohne Zertifikat
            self._save_settings(changes, None, ident)
        else:
            raise settings.ValidationError("„action“ muss create, select, off oder scan sein")

    def _nts_replace(self, data: dict, ident: dict) -> None:
        """POST /api/nts/replace: nur mit Benutzer und Passwort – ohne Zugang dürfte es sonst jeder im Netz."""
        cfg = settings.values()
        if ident.get("kind") != "basic":
            self._error(HTTPStatus.FORBIDDEN, "Setz zuerst ein Passwort.", reason="password_required")
        elif data.get("confirm") is not True:
            raise settings.ValidationError("„confirm“ muss true sein")
        elif settings.nts_cert_source(cfg)["fixed"] == "locked":
            self._error(HTTPStatus.CONFLICT, CONFIG_LOCKED, reason="config_locked")
        elif os.path.isfile(confgen.CUSTOM_CHRONY) or settings.nts_cert_source(cfg)["source"] != "own":
            self._error(HTTPStatus.CONFLICT, "ntp-gui stellt das Zertifikat hier nicht selbst aus.", reason="source_fixed")
        elif not cfg.get("nts_server_name"):
            self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "Trag einen Namen für diesen Server ein.", reason="name_missing")
        else:
            self._nts_request("replace", NTS_REPLACE_SECONDS)

    def _trust_proxy(self, data: dict, ident: dict) -> None:
        """1.5.4: „Als vertrauenswürdigen Proxy eintragen“ aus dem HTTPS-Hinweis.

        Die Anfrage nennt nur die Kennung des Hinweises; die Adresse kommt aus der eigenen Liste
        beobachteter Proxys (webtransport.WATCH) – nie aus der Anfrage. Eingetragen wird genau diese
        eine Adresse (/32 bzw. /128), kein Netz."""
        peer = webtransport.WATCH.untrusted_peer(str(data.get("id") or ""))
        if peer is None:
            self._error(HTTPStatus.CONFLICT, "Diesen Proxy hat ntp-gui in den letzten 24 Stunden nicht "
                        "gesehen. Lade die Übersicht neu.")
            return
        network = webtransport.TransportWatch.host_network(peer)
        current = [str(item) for item in (settings.values().get("trusted_proxies") or [])]
        if any(webtransport.parse_ip(peer) in net for net in webtransport.parse_networks(current)):
            webtransport.WATCH.reset()
            self._send_json({"changed": [], "restart": False, "network": network, "already": True,
                             "trusted_proxies": current})
            return
        result = settings.save({"trusted_proxies": current + [network]})
        self._settings_event("Vertrauenswürdigen Proxy eingetragen", result, ident)
        result = self._after_change(result)
        webtransport.WATCH.reset()  # auch, wenn sich nichts geändert hat: die Lage beginnt neu
        result["network"] = network
        result["trusted_proxies"] = settings.values().get("trusted_proxies")
        self._send_json(result)

    @staticmethod
    def _chrony_accepts(changes: dict, defaults=None) -> None:
        """Vor dem Speichern: Lehnte chronyd die Konfiguration mit diesen Werten ab, wird nichts gespeichert
        (sonst stünde der Wert in settings.json und gälte beim nächsten Start)."""
        problem = confgen.check_changes(changes, defaults)
        if problem:
            raise settings.ValidationError(f"chronyd würde diese Konfiguration ablehnen ({problem}). Nichts "
                                           "gespeichert, die bisherige Einstellung bleibt.")

    @staticmethod
    def _check_shared_time(changes: dict, defaults=None) -> list[str]:
        """Vor Speichern und Vorschau: Passen Platz und Server der „Gemeinsamen Zeit“ zusammen? Gibt Warnungen zurück."""
        before, after = settings.values(), settings.preview_values(changes, defaults)
        try:
            entries, own = [], []
            if sharedtime.servers(after) and sharedtime.changed(before, after):
                # Nur dann nachsehen: Datenbank und Namensauflösung dürfen kein anderes Speichern aufhalten.
                entries, own = peers.partner_entries(), [*host_addresses(), owndevices.server_ip()]
            return sharedtime.check(before, after, entries, own)
        except sharedtime.SharedTimeError as exc:
            error = settings.ValidationError(str(exc))
            error.fields = {exc.key: str(exc)}  # type: ignore[attr-defined]
            raise error from None

    def _route_post(self, path: str, data: dict, ident: dict | None = None) -> None:
        ident = ident or {"kind": "open"}
        if path in {"/api/settings", "/api/settings/preview"}:
            # „changes“ (Dashboard) oder „values“ (so beschreibt es /api/v1); „defaults“: Schlüssel, die
            # auf ihren Standard zurückgehen („zurücksetzen“ im Dashboard, wirkt erst mit dem Speichern).
            changes = data.get("changes", data.get("values"))
            defaults = data.get("defaults")
            if changes is None and defaults:
                changes = {}
            if not isinstance(changes, dict) or not (changes or defaults):
                raise settings.ValidationError("Keine Änderungen übergeben")
            if path == "/api/settings/preview":
                # Prüft wie Speichern, rendert mit confgen – schreibt nichts, startet nichts neu.
                # Kein Pfad aus der Anfrage: verglichen wird mit den Dateien, die confgen selbst schreibt.
                warnings = self._check_shared_time(changes, defaults)
                preview = confgen.preview(changes, defaults)
                preview["notes"] = [*warnings, *preview["notes"]]
                self._send_json(preview)
                return
            self._save_settings(changes, defaults, ident)
        elif path == "/api/nts/certificate":
            self._nts_certificate(data, ident)
        elif path == "/api/nts/replace":
            self._nts_replace(data, ident)
        elif path == "/api/settings/reset":
            keys = data.get("keys")
            if not isinstance(keys, list) or not keys:
                raise settings.ValidationError("Keine Einstellungen zum Zurücksetzen übergeben")
            result = settings.reset([str(k) for k in keys])
            self._settings_event("Einstellungen zurückgesetzt", result, ident)
            self._send_json(self._after_change(result))
        elif path == "/api/settings/import":
            values = data.get("values")
            if not isinstance(values, dict):
                raise settings.ValidationError("Datei enthält keine Einstellungen")
            # Export mit Leserecht: gekürzte Werte (z. B. DoH-Pfad) nicht über die echten schreiben.
            masked = data.get("masked")
            values = {k: v for k, v in values.items()
                      if not (isinstance(masked, list) and k in masked)}
            # Auch Sicherungen älterer Versionen: erst auf das aktuelle Schema bringen.
            values, notes = settings.migrate_import({"schema": data.get("schema", 1), "values": values})
            if values:
                self._chrony_accepts(values)
            with settings._LOCK:    # die Prüfung dauert: Es zählt die Stufe des Autopiloten im Moment des Speicherns
                notes = [*notes, *backup.cap_autopilot(values)]
                result = settings.save(values) if values else {"changed": [], "restart": False}
            self._settings_event("Einstellungen importiert", result, ident)
            result = self._after_change(result)
            result["notes"] = notes
            self._send_json(result)
        elif path == "/api/restore/apply":
            try:
                result = backup.apply(data.get("token"), VERSION, emit=events.emit)
            except backup.RestoreError as exc:
                self._error(HTTPStatus.CONFLICT, str(exc))
                return
            self._settings_event("Einstellungen wiederhergestellt", result, ident)
            onboarding.restored()  # Sicherung auf frischer Installation: „Einrichtung prüfen“ statt Assistent
            sourcereport.reset()   # Quellen-Zeugnis aus dem eingespielten Verlauf neu rechnen
            report.reset()         # Wochen-/Monatsbericht ebenso
            dayview.reset()        # Tagesbild der Übersicht ebenso
            self._send_json(self._after_change(result))
        elif path == "/api/restore/cancel":
            token = data.get("token")
            backup.discard(token if isinstance(token, str) and token else "-")
            self._send_json({"ok": True})
        elif path in ("/api/move/export", "/api/move/open", "/api/move/apply", "/api/move/nts", "/api/move/cancel",
                      "/api/move/close"):
            self._move(path.rpartition("/")[2], data, ident)
        elif path == "/api/settings/notes/ack":
            self._send_json({"acknowledged": settings.ack_migration_notes()})
        elif path == "/api/gps/autocal/rollback":
            try:
                self._send_json(autocal.rollback(data.get("steps", 1), cfg=settings.values()))
            except autocal.AutocalError as exc:
                self._error(HTTPStatus.CONFLICT, str(exc))
        elif path in {"/api/gps/antenna", "/api/gps/bound"}:
            try:
                if path == "/api/gps/antenna":
                    self._send_json(gpsquality.antenna_action(data))
                elif data.get("action") == "reset":
                    self._send_json(gpsquality.reset(settings.values()))
                else:
                    self._error(HTTPStatus.BAD_REQUEST, "action muss „reset“ sein")
            except gpsquality.QualityError as exc:
                self._error(HTTPStatus.CONFLICT if exc.conflict else HTTPStatus.BAD_REQUEST, str(exc))
        elif path == "/api/gnss":
            try:
                self._send_json(gnssguard.GUARD.action(settings.values(), data))
            except gnssguard.GuardError as exc:
                self._error(HTTPStatus.CONFLICT if exc.conflict else HTTPStatus.BAD_REQUEST, str(exc),
                            code=chrony.error_code(getattr(exc, "kind", None)))
        elif path == "/api/netgps":
            try:
                self._netgps(data, ident)
            except netgps.NetGpsError as exc:
                self._error(HTTPStatus.BAD_REQUEST if exc.reason == "input" else HTTPStatus.CONFLICT, str(exc), reason=exc.reason)
        elif path == "/api/autopilot":
            try:
                self._send_json(autopilot.PILOT.action(data.get("action"), data.get("id")))
            except autopilot.Conflict as exc:
                self._error(HTTPStatus.CONFLICT, str(exc), reason=exc.reason)
            except settings.ValidationError:
                raise
            except ValueError as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
        elif path == "/api/holdover":
            try:
                self._send_json(holdover.action(data))
            except holdover.HoldoverError as exc:
                # An chronyd gescheitert: Code der Fehlerklasse (CHRONY_UNREACHABLE, CHRONY_TIMEOUT …).
                self._error(HTTPStatus.CONFLICT if exc.conflict else HTTPStatus.BAD_REQUEST, str(exc),
                            code=chrony.error_code(exc.kind))
        elif path == "/api/recording":
            action = "stop" if data.get("stop") else str(data.get("action", "start"))
            if action == "stop":
                providers.stop()
                self._send_json(recording_status())
            elif action == "start":
                try:
                    providers.start_recording(data.get("seconds", 300))
                except ValueError as exc:
                    self._error(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                events.emit("settings", "info", "Aufzeichnung der Datenquellen gestartet",
                            {"seconds": data.get("seconds", 300)})
                self._send_json(recording_status())
            else:
                self._error(HTTPStatus.BAD_REQUEST, "action muss „start“ oder „stop“ sein")
        elif path == "/api/clients/meta":
            try:
                result = clientinfo.set_meta(data.get("ip"), data.get("name"), data.get("note"))
            except clientinfo.MetaError as exc:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc))
                return
            self._send_json(result)
        elif path == "/api/clients/devices":
            try:
                self._send_json(clientdev.act(data, chrony.clients, STATE_WATCH.client_alarm_ips()))
            except clientdev.DeviceApiError as exc:
                self._error(HTTPStatus(exc.status), str(exc), code=exc.code, **exc.extra)
        elif path == "/api/clients/outputcheck":
            # Der Text wird nur ausgewertet: nicht gespeichert, nicht protokolliert, nichts ausgeführt.
            try:
                self._send_json(outputcheck_view(data.get("text"), self.headers.get("Host")))
            except outputcheck.OutputError as exc:
                self._error(HTTPStatus(exc.status), str(exc), code=exc.code)
        elif path == "/api/clients/probe":
            try:
                self._send_json(clientinfo.probe(data.get("ip"), lambda ip: clientmon.client(ip) is not None))
            except clientinfo.ProbeLimited as exc:
                self._error(HTTPStatus.TOO_MANY_REQUESTS, str(exc), retry_after=round(exc.retry_after))
            except clientinfo.MetaError as exc:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc))
        elif path in ("/api/clients/groups", "/api/clients/groups/delete", "/api/clients/rules"):
            try:
                if path == "/api/clients/groups":
                    self._send_json(clients3.save_group(data))
                elif path == "/api/clients/groups/delete":
                    if not clients3.delete_group(data.get("id")):
                        self._error(HTTPStatus.NOT_FOUND, "Diese Gruppe gibt es nicht (mehr).")
                        return
                    self._send_json({"ok": True})
                else:
                    self._send_json(clients3.save_rule(data.get("ip"), data, emit=events.emit))
            except clients3.Clients3Error as exc:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc))
        elif path == "/api/notify/channels":
            try:
                self._send_json({"channel": notify.save_channel(data)})
            except notify.NotifyError as exc:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc), code=getattr(exc, "code", None))
        elif path == "/api/peers":
            try:
                self._send_json({"peer": peers.save_peer(data)})
            except peers.PeerError as exc:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc), code=exc.code)
        elif path == "/api/peers/compare":
            try:
                result = peercompare.run(data.get("id"))
            except peercompare.TooSoon as exc:
                self._error(HTTPStatus.TOO_MANY_REQUESTS, str(exc), retry_after=exc.retry_after)
                return
            if result is None:
                self._error(HTTPStatus.NOT_FOUND, "Diesen Eintrag gibt es nicht (mehr)")
                return
            self._send_json(result)
        elif path in ("/api/pings", "/api/pings/token"):
            try:
                self._send_json({"ping": pingwatch.save_check(data) if path == "/api/pings"
                                 else pingwatch.new_token(data.get("id"))})
            except pingwatch.CheckError as exc:
                self._error(HTTPStatus.NOT_FOUND if exc.code == "NOT_FOUND" else HTTPStatus.UNPROCESSABLE_ENTITY,
                            str(exc), code=exc.code)
        elif path == "/api/pings/delete":
            if not pingwatch.delete_check(data.get("id")):
                self._error(HTTPStatus.NOT_FOUND, "Diesen Eintrag gibt es nicht (mehr)")
                return
            self._send_json({"ok": True})
        elif path in ("/api/owndevices", "/api/owndevices/config"):
            try:
                if path == "/api/owndevices":
                    self._send_json({"device": owndevices.save_device(data)})
                else:
                    self._send_json(owndevices.save_config(data))
            except owndevices.DeviceError as exc:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc), code=exc.code)
        elif path == "/api/owndevices/delete":
            if not owndevices.delete_device(data.get("id")):
                self._error(HTTPStatus.NOT_FOUND, "Dieses Gerät gibt es nicht (mehr)")
                return
            self._send_json({"ok": True})
        elif path == "/api/peers/delete":
            if not peers.delete_peer(data.get("id")):
                self._error(HTTPStatus.NOT_FOUND, "Diesen Eintrag gibt es nicht (mehr)")
                return
            self._send_json({"ok": True})
        elif path == "/api/notify/channels/delete":
            if not notify.delete_channel(str(data.get("id", ""))):
                self._error(HTTPStatus.NOT_FOUND, "Diesen Kanal gibt es nicht (mehr)")
                return
            self._send_json({"ok": True})
        elif path == "/api/notify/test":
            try:
                self._send_json(notify.send_test(str(data.get("id", ""))))
            except notify.TestRateLimited as exc:
                self._error(HTTPStatus.TOO_MANY_REQUESTS, str(exc))
            except notify.NotifyError as exc:
                self._error(HTTPStatus.NOT_FOUND, str(exc))
        elif path == "/api/notify/heartbeat/test":
            try:
                result = heartbeat.pinger(heartbeat_state).test()
            except heartbeat.TestRateLimited as exc:
                self._error(HTTPStatus.TOO_MANY_REQUESTS, str(exc))
                return
            except heartbeat.TestBusy as exc:
                self._error(HTTPStatus.CONFLICT, str(exc))
                return
            except heartbeat.PingError as exc:
                self._error(HTTPStatus.CONFLICT, str(exc))
                return
            result = dict(result, url=heartbeat.mask_url(settings.values().get("heartbeat_url") or ""))
            # ok nur, wenn wirklich etwas angekommen ist – „nur Lebenszeichen“ bei kritisch sendet nichts.
            delivered = result.get("error") is None and result.get("last_sent") is not None
            note = "Zustand kritisch – nichts gesendet (Art: nur Lebenszeichen)" \
                if result.get("error") is None and result.get("last_sent") is None else None
            self._send_json({"ok": delivered, "error": result.get("error"), "note": note, "heartbeat": result})
        elif path == "/api/mqtt/test":
            try:
                result = mqtt.test()
            except mqtt.TestRateLimited as exc:
                self._error(HTTPStatus.TOO_MANY_REQUESTS, str(exc))
                return
            self._send_json(dict(result, mqtt=_mqtt_status(full=True)))
        elif path == "/api/v1/clock/signal":
            self._clock_signal(data, ident)
        elif path == "/api/apikeys":
            key_id, token = apikeys.create(data.get("name"), data.get("scope"),
                                           open_mode=ident.get("kind") == "open")
            entry = next((k for k in apikeys.list() if k["id"] == key_id), {})
            self._send_json({"id": key_id, "token": token, "name": entry.get("name"),
                             "scope": entry.get("scope"), "scope_label": entry.get("scope_label")})
        elif path == "/api/apikeys/revoke":
            if not apikeys.revoke(str(data.get("id", ""))):
                self._error(HTTPStatus.NOT_FOUND, "Diesen Schlüssel gibt es nicht (mehr)")
                return
            self._send_json({"ok": True})
        elif path == "/api/instance/rotate":
            try:
                instance.rotate()  # schreibt selbst ein Ereignis
            except instance.RotateError as exc:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                return
            self._send_json(instance.info())
        elif path == "/api/auth":
            self._set_auth(data)
        elif path == "/api/auth/logout":
            # Basic-Auth kennt kein Abmelden: Die Seite bringt den Browser über LOGOUT_PATH dazu, die Angaben zu
            # vergessen. Der Server streicht nur seinen Merker; derselbe Kopf bleibt gültig, bis das Passwort
            # geändert wird.
            header = self.headers.get("Authorization", "")
            info = auth_info()
            AUTH_CACHE.forget(auth_cache_key(header, info))
            self._send_json({"ok": True, "probe": LOGOUT_PATH, "probe_user": LOGOUT_USER})
        elif path == "/api/apikeys/keep":
            if ident.get("kind") != "basic":
                # Behalten bestätigt die Prüfung beim ersten Passwort – das darf nur, wer es kennt.
                self._error(HTTPStatus.FORBIDDEN, "Schlüssel behalten geht nur mit Anmeldung (Passwort)")
                return
            if not apikeys.keep(str(data.get("id", ""))):
                self._error(HTTPStatus.NOT_FOUND, "Diesen Schlüssel gibt es nicht (mehr)")
                return
            self._send_json({"ok": True})
        elif path == "/api/web/proxies/trust":
            self._trust_proxy(data, ident)
        elif path == "/api/version/notice":
            if data.get("action") != "close":
                self._error(HTTPStatus.BAD_REQUEST, "action muss „close“ sein")
                return
            self._send_json({"closed": versionwatch.close()})
        elif path == "/api/setup":
            try:
                result = onboarding.action(data.get("action"))
            except ValueError as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
                return
            self._send_json({k: result.get(k) for k in ("install", "done", "hint_closed", "checklist_closed")})
        elif path == "/api/reload":
            self._send_json({"reload_triggered": trigger_reload()})
        else:
            self._error(HTTPStatus.NOT_FOUND, "Unbekannte Aktion")


def env_like(raw, default: float) -> float:
    """Zahl aus einem Abfrage- oder Umgebungswert; leer, ungültig oder nicht endlich (nan, inf) → default."""
    try:
        value = float(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


# Netzfehler einer einzelnen Verbindung: Gegenstelle weg, Route weg (WLAN-Gerät schläft), Zeitüberschreitung.
QUIET_ERRNOS = frozenset(getattr(errno, name) for name in (
    "ECONNRESET", "EPIPE", "ECONNABORTED", "ETIMEDOUT", "EHOSTUNREACH", "ENETUNREACH", "ENETDOWN", "EHOSTDOWN")
    if hasattr(errno, name))


def quiet_network_error(exc: BaseException | None) -> bool:
    """Abbruch durch das Netz (kein Programmfehler)? Dann kein Traceback ins Log."""
    if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, TimeoutError,
                        socket.timeout)):
        return True
    return isinstance(exc, OSError) and exc.errno in QUIET_ERRNOS


# Unerwartete Fehler außerhalb der Routen: höchstens so viele Tracebacks je Minute ins Log.
TRACEBACK_LOG_RATE = 20
_TRACEBACK_LOG = {"minute": 0, "count": 0}
_TRACEBACK_LOCK = threading.Lock()


class QuietHTTPServer(ThreadingHTTPServer):
    """Browser, die eine Verbindung mittendrin abbrechen (Tab zu, Reload, Handy im Standby),
    sind Alltag und kein Fehler. Ohne das hier schreibt socketserver für jeden Abbruch einen
    vollständigen Traceback ins Log – mehrere Threads gleichzeitig und ineinander verschränkt.
    Dazu zählen auch „No route to host“ und Co.: ein Gerät, das mitten in der Antwort das WLAN
    verlässt. Alles andere wird vollständig protokolliert, höchstens TRACEBACK_LOG_RATE-mal je Minute."""

    def handle_error(self, request, client_address):
        if quiet_network_error(sys.exc_info()[1]):
            return
        minute = int(time.time() // 60)
        with _TRACEBACK_LOCK:
            if _TRACEBACK_LOG["minute"] != minute:
                _TRACEBACK_LOG.update(minute=minute, count=0)
            _TRACEBACK_LOG["count"] += 1
            count = _TRACEBACK_LOG["count"]
        if count > TRACEBACK_LOG_RATE:
            return
        super().handle_error(request, client_address)
        if count == TRACEBACK_LOG_RATE:
            print("[web] Weitere Fehler dieser Art in dieser Minute nicht mehr im Log", file=sys.stderr, flush=True)

    max_connections = MAX_CONNECTIONS_DEFAULT
    # Warteschlange bis zur Annahme. Mit dem Standard (5) verwirft der Kernel bei einem Stoß neue Verbindungen, und
    # der Browser versucht es erst nach 1 s, 3 s … wieder. Eine wartende Verbindung belegt noch keinen Thread.
    request_queue_size = 128

    def __init__(self, *args, **kwargs):
        self._conn_lock = threading.Lock()
        self._conns: dict = {}           # Socket -> (Quellschlüssel oder None, ausgenommen?)
        self._per_source: dict[str, int] = {}
        self.active_connections = 0
        self.rejected_connections = 0
        super().__init__(*args, **kwargs)

    def _classify(self, client_address) -> tuple[str | None, bool]:
        """(Schlüssel für die Grenze je Quelle oder None, von der eigenen Maschine?)"""
        address = webtransport.parse_ip(client_address[0] if client_address else "")
        if _is_local_peer(address):
            return None, True
        try:
            trusted = webtransport.parse_networks(settings.values().get("trusted_proxies"))
        except Exception:
            trusted = []
        if address is not None and any(address.version == net.version and address in net for net in trusted):
            return None, False
        return _source_key(address), False

    def _admit(self, request, client_address) -> bool:
        key, local = self._classify(client_address)
        limit = self.max_connections if local else self.max_connections - local_reserve(self.max_connections)
        with self._conn_lock:
            if self.active_connections >= limit:
                return False
            if key is not None and self._per_source.get(key, 0) >= per_source_limit(self.max_connections):
                return False
            self.active_connections += 1
            if key is not None:
                self._per_source[key] = self._per_source.get(key, 0) + 1
            self._conns[request] = (key, local or key is None)
        return True

    def _release(self, request) -> None:
        with self._conn_lock:
            entry = self._conns.pop(request, None)
            if entry is None:
                return
            self.active_connections -= 1
            key = entry[0]
            if key is not None:
                left = self._per_source.get(key, 0) - 1
                if left > 0:
                    self._per_source[key] = left
                else:
                    self._per_source.pop(key, None)

    def busy_for(self, request) -> bool:
        """Soll diese Verbindung nur die kurze Frist bis zur ersten Anfrage bekommen?"""
        with self._conn_lock:
            entry = self._conns.get(request)
            return (entry is not None and not entry[1]
                    and self.active_connections > self.max_connections * BUSY_SHARE)

    def process_request(self, request, client_address):
        # Ein Thread je Verbindung, aber höchstens max_connections zugleich und je Quelle nur ein Teil davon.
        # Ist kein Platz frei, wird die neue Verbindung sofort geschlossen – ohne Thread, ohne Antwort (eine
        # Antwort kostete wieder Zeit und Speicher).
        if not self._admit(request, client_address):
            self.rejected_connections += 1
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except RuntimeError:
            # Thread ließ sich nicht starten (Prozessgrenze erreicht): Platz freigeben, Verbindung schließen –
            # der Server selbst läuft weiter.
            self._release(request)
            self.rejected_connections += 1
            self.shutdown_request(request)
        except BaseException:
            self._release(request)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._release(request)

    def server_activate(self):
        # Lauschender Socket nicht blockierend: select() meldet eine wartende Verbindung, der Client
        # bricht sie aber vor accept() ab (RST) – ein blockierendes accept() wartete dann bis zur
        # nächsten Verbindung, und shutdown() hinge so lange. So liefert accept() BlockingIOError,
        # das socketserver still übergeht. Angenommene Verbindungen bleiben blockierend (mit Timeout).
        super().server_activate()
        self.socket.setblocking(False)


class QuietHTTPServer6(QuietHTTPServer):
    """Dasselbe für eine IPv6-Adresse in WEB_BIND. „::“ nimmt auch IPv4 an: IPV6_V6ONLY wird
    ausdrücklich auf 0 gesetzt (wie http.server.DualStackServer), sonst entschiede die Sysctl
    net.ipv6.bindv6only des Hosts, ob IPv4 und der Docker-Healthcheck noch durchkommen."""
    address_family = socket.AF_INET6

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        except (OSError, AttributeError):
            pass  # Plattform ohne IPV6_V6ONLY: Standard des Systems gilt
        super().server_bind()


def make_server(bind: str, port: int) -> QuietHTTPServer:
    """Server für WEB_BIND (IPv4 oder IPv6, auch in [ ]) – mit verständlicher Meldung, falls das scheitert."""
    bind = bind.strip().strip("[]")
    cls = QuietHTTPServer6 if ":" in bind else QuietHTTPServer
    try:
        return cls((bind, port), Handler)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            hint = "Port belegt. Ändere WEB_PORT oder beende den anderen Dienst."
        elif exc.errno in (errno.EACCES, errno.EPERM):
            hint = ("Ein Port unter 1024 braucht CAP_NET_BIND_SERVICE. Oder nimm einen höheren WEB_PORT "
                    "(z. B. 8080).")
        else:
            hint = "Prüfe WEB_BIND: Gibt es die Adresse auf diesem Host? Ist IPv6 aktiv?"
        raise SystemExit(f"[web] {bind}:{port} nicht nutzbar ({exc}). {hint}") from None


def _binds_everywhere(bind: str) -> bool:
    return bind.strip().strip("[]") in {"0.0.0.0", "::", ""}


def startup_auth_warnings(bind: str) -> list[str]:
    """Hinweise zur Anmeldung beim Start: gesperrt, offen auf allen Adressen, schwaches Passwort, Angaben unklar."""
    out: list[str] = []
    env = env_credentials()
    info = auth_info()
    if env["from_file"] and os.environ.get("WEB_PASSWORD"):
        out.append("[web] Hinweis: WEB_PASSWORD und WEB_PASSWORD_FILE sind gesetzt – es gilt WEB_PASSWORD_FILE.")
    if env["defaulted_user"]:
        out.append("[web] Hinweis: Nur ein Passwort aus der Umgebung, kein WEB_USER – Benutzername ist „admin“.")
    if info.get("code") == "settings_unreadable":
        out.append(f"[web] WARNUNG: {info['reason']}. Das Dashboard bleibt GESPERRT (nur /healthz und /readyz antworten). "
                   "Mit WEB_USER und WEB_PASSWORD ist es mit Anmeldung erreichbar, Speichern bleibt gesperrt.")
    elif env["error"]:
        if info["enabled"]:
            out.append(f"[web] WARNUNG: {env['error']} – es gilt das im Dashboard gesetzte Passwort.")
        else:
            out.append(f"[web] WARNUNG: {env['error']}. Das Dashboard bleibt GESPERRT (nur /healthz und /readyz antworten), "
                       "bis WEB_USER und WEB_PASSWORD (oder WEB_PASSWORD_FILE) vollständig gesetzt sind.")
    elif info.get("locked"):
        out.append("[web] WARNUNG: WEB_REQUIRE_AUTH=true, aber kein Zugang gesetzt. Das Dashboard bleibt GESPERRT "
                   "(nur /healthz und /readyz antworten). WEB_USER und WEB_PASSWORD (oder WEB_PASSWORD_FILE) setzen und den "
                   "Container neu erstellen.")
    elif not info["enabled"] and _binds_everywhere(bind):
        out.append("[web] WARNUNG: Dashboard OHNE PASSWORT auf allen Adressen (WEB_BIND=" + (bind or "0.0.0.0") + "). "
                   "Jeder, der Port und Adresse erreicht, kann alles ändern, ein eigenes Passwort setzen und "
                   "API-Schlüssel anlegen. Im eigenen LAN ist das so gewollt. Ist der Server aus dem Internet "
                   "erreichbar (VPS), setze WEB_REQUIRE_AUTH=true und WEB_USER/WEB_PASSWORD.")
    if info.get("gui_overridden"):
        out.append("[web] WARNUNG: Im Dashboard ist ein eigenes Passwort gesetzt, es gilt aber nicht, solange "
                   "WEB_PASSWORD bzw. WEB_PASSWORD_FILE gesetzt ist – angemeldet wird mit Benutzer "
                   f"„{env['user']}“ und dem Passwort aus der Umgebung. Soll das Dashboard-Passwort gelten, "
                   "entferne WEB_PASSWORD (und WEB_USER) aus der Compose-Datei.")
    if info.get("source") == "env":
        weak = settings.password_weakness(env["password"], env["user"])
        if weak:
            out.append(f"[web] WARNUNG: Das Passwort aus der Umgebung ist schwach ({weak}). Empfohlen: mindestens "
                       f"{settings.RECOMMENDED_LENGTH} Zeichen, kein Beispielwert.")
    return out


def main() -> None:
    if backup.recover():    # ein Stromausfall mitten im Wiederherstellen: zuerst den alten Stand zurück
        trigger_reload()
    HISTORY.keep_days = umzug.history_days
    port = env_number("WEB_PORT", 8080, int, minimum=1)
    bind = os.environ.get("WEB_BIND", "0.0.0.0")
    for line in startup_auth_warnings(bind):
        print(line, flush=True)

    for entry in settings.env_allowed_hosts():
        if entry.startswith("*.") and settings.shared_suffix(entry[2:]):
            print(f"[web] WARNUNG: WEB_ALLOWED_HOSTS enthält „{entry}“ – das gibt auch fremde Namen "
                  f"unter {entry[2:]} frei (DNS-Rebinding möglich). Besser nur den eigenen Namen "
                  f"eintragen, z. B. meinzeit.{entry[2:]}", flush=True)
    # 1.6 (T3): Erststart oder Update festschreiben, bevor irgendetwas anderes ins Datenverzeichnis schreibt.
    onboarding.remember()
    # 1.13: Ereignis „Update von X auf Y“ (Zeitleiste, Protokoll; geht an keinen Kanal) – Sicherung lief oben.
    versionwatch.emit_pending(events.emit)
    # 1.9: Bekannte Quellen für die Anmeldebremse über Neustarts halten (nur HMAC-Werte, keine Adressen).
    authguard.GUARD.persist(os.path.join(settings.DATA_DIR, ".anmeldung-bekannt.json"))
    try:
        apikeys.prepare()  # Migration jetzt: Schlüssel aus der Zeit ohne Passwort markieren
    except Exception as exc:
        print(f"[web] API-Schlüssel: Datenbank nicht vorbereitet ({type(exc).__name__})", flush=True)
    # 1.5.3: Folgen eines laufenden Holdover-Tests (keine Quelle ausgewählt …) nur als „info“, ohne Meldung.
    events.add_filter(holdover.event_filter)
    holdover.configure(trigger_reload=trigger_reload)
    # Schranke und Offset stehen nur in chrony.conf: nur chronyd neu laden (gpsd und dnsfwd laufen weiter).
    # 1.12: Automatische Neustarts gehen über den Neustart-Koordinator (sammeln, Obergrenze je Tag);
    # was du auslöst (Rückgängig, Zurücksetzen, Speichern), startet weiter sofort neu.
    restartctl.COORD.configure(chronyd=trigger_reload_chronyd, full=trigger_reload)
    # Eine größere Fehlerschranke hat Vorrang vor der Tagesgrenze (grow); die Wartezeit zeigt die GPS-Seite.
    autocal.configure(history=HISTORY, trigger_reload=trigger_reload_chronyd,
                      auto_reload=restartctl.trigger_for("autocal"),
                      restart_wait=lambda: restartctl.waiting("autocal"))
    gpsquality.configure(history=HISTORY, trigger_reload=trigger_reload_chronyd,
                         auto_reload=restartctl.trigger_for("gps_bound"),
                         auto_reload_grow=restartctl.trigger_for("gps_bound", grow=True),
                         restart_wait=restartctl.waiting,
                         net_distance=lambda: gpsquality.nts_distance(chrony.detailed_sources()))
    # 1.21: Autopilot – prüft stündlich, schreibt nur zwei Werte (autopilot.py); ein Klick startet chronyd sofort neu.
    autopilot.PILOT.configure(HISTORY, trigger_reload_chronyd, Handler._check_shared_time, Handler._chrony_accepts)
    autopilot.start()
    threading.Thread(target=collector, daemon=True, name="collector").start()
    threading.Thread(target=loop_guard_runner, daemon=True, name="loopguard").start()
    threading.Thread(target=hardware_refresher, daemon=True, name="hardware").start()
    # 1.5: GNSS-Störungen, GPS-Sperre und Holdover-Test im festen 10-s-Takt (eigener Thread).
    threading.Thread(target=gnssguard.run, args=(settings.values,), daemon=True, name="gnssguard").start()
    threading.Thread(target=events_ingester, daemon=True, name="events").start()
    backup.cleanup_staging()  # Reste eines abgebrochenen Uploads vom letzten Lauf
    backup.cleanup_downloads(0.0)
    umzug.cleanup(start=True)
    # 1.6: nächtliche Sicherung ins Datenverzeichnis (Schalter backup_nightly, Standard aus).
    threading.Thread(target=backup.nightly_runner, args=(settings.values, VERSION), daemon=True,
                     name="backup").start()
    notify.start(VERSION)  # eigener Thread je Kanal; ohne angelegte Kanäle geht nichts hinaus
    updatecheck.start(VERSION)  # opt-in; ausgeschaltet keine Anfrage nach außen
    heartbeat.start(heartbeat_state)  # opt-in (heartbeat_url); ohne Adresse keine Verbindung
    peers.start()  # 1.14 Verbund eigener Instanzen: Thread nur mit Eintrag, ohne Eintrag keine Verbindung
    pingwatch.start()  # Lebenszeichen empfangen: Einträge laden, bevor Anfragen kommen. Thread nur mit Eintrag
    owndevices.start()  # 1.16 Eigene Geräte: Thread nur eingeschaltet und mit Eintrag, sonst kein Paket
    mqtt.start(summary_payload, VERSION, mqtt_flags)  # 1.15: nur eingeschaltet ein Thread, sonst keine Verbindung
    diagnostics.own_hostnames()  # eigenen FQDN schon jetzt im Hintergrund auflösen (Host-Prüfung)
    # Folgt clientmon_enable/ntp_port ohne Neustart.
    threading.Thread(target=clientmon.watch, args=(settings.values,), daemon=True, name="clientmon-watch").start()

    stopping = threading.Event()

    def save_and_exit(*_):
        # Ein zweites SIGTERM (z. B. an die ganze Prozessgruppe und danach noch einmal an den Server) darf den
        # laufenden Handler nicht unterbrechen: clientmon.stop() hält eine nicht-reentrante Sperre, ein zweiter
        # Aufruf würde für immer darauf warten. Daher nur der erste Aufruf speichert und beendet.
        if stopping.is_set():
            return
        stopping.set()
        clientmon.stop()
        HISTORY.save(force=True)
        # „Container wird beendet“ steht erst seit eben in RUN_DIR. Beim Neuerstellen des Containers ist die Datei weg,
        # der nächste Durchgang des Einlesens (alle EVENTS_INTERVAL s) käme zu spät.
        # Benachrichtigt wird darüber erst nach dem Neustart: Jetzt endet der Prozess, bevor die Meldung hinausgeht.
        notify.hold()
        ingest_events()
        notify.flush()  # Position der verteilten Ereignisse – sonst kommt Zugestelltes nach dem Neustart doppelt
        if _CLIENT_ALARMS["loaded"]:
            _client_alarms_persist(restamp=True)
        heartbeat.flush()
        pingwatch.flush()   # letzte Signale sichern – sonst gälte nach dem Neustart eine zu alte Frist
        mqtt.stop(2.0)  # „offline“ an den Broker, sauber trennen
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, save_and_exit)

    wanted = env_number("WEB_MAX_CONNECTIONS", MAX_CONNECTIONS_DEFAULT, int, minimum=8)
    QuietHTTPServer.max_connections, pids_note = pids_capped_connections(wanted)
    if pids_note:
        print(pids_note, flush=True)
    server = make_server(bind, port)
    server.daemon_threads = True
    info = auth_info()
    note = {"env": "mit Basic-Auth (Umgebungsvariable)", "gui": "mit Passwort aus dem Dashboard",
            None: "GESPERRT – kein Zugang eingerichtet" if info.get("locked") else "ohne Passwort"}[info["source"]]
    shown = f"[{bind.strip().strip('[]')}]" if ":" in bind else bind
    print(f"[web] Dashboard auf http://{shown}:{port} ({note})", flush=True)
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        clientmon.stop()
        HISTORY.save(force=True)
        server.server_close()


if __name__ == "__main__":
    main()
