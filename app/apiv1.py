"""Versionierte API /api/v1 – eine stabile Schnittstelle für Skripte und Integrationen.

/api/v1/<pfad> ist ein Alias der bisherigen Pfade (/api/v1/status == /api/status).
Die alten Pfade bleiben, weil das Dashboard sie nutzt; Skripte sollten /api/v1
verwenden: Was hier steht, ändert sich innerhalb von v1 nur abwärtskompatibel
(neue Schlüssel ja, umbenannte oder entfernte nein).

server.py nutzt:
    legacy = apiv1.resolve(path)        # "/api/v1/status" -> "/api/status", sonst None
    scope = apiv1.required_scope(method, legacy_or_path)
    apiv1.describe()                    # Beschreibung für GET /api/v1

Rechte (scope):
    public   – ohne Anmeldung (/healthz, /readyz)
    read     – Anmeldung oder API-Schlüssel mit Recht „read“ oder „admin“
    admin    – Anmeldung oder API-Schlüssel mit Recht „admin“
    clock    – Anmeldung oder API-Schlüssel mit Recht „clock“ oder „admin“ (nur POST /clock/signal). Ein
               Schlüssel mit Recht „clock“ darf nichts anderes: weder lesen noch sonst etwas ändern.
    summary  – Anmeldung oder API-Schlüssel mit Recht „summary“, „read“ oder „admin“ (nur GET /summary). Ein
               Schlüssel mit Recht „summary“ darf nichts anderes lesen und nichts ändern.
    check    – Anmeldung oder API-Schlüssel mit Recht „check“, „read“ oder „admin“ (nur GET /check). Ein
               Schlüssel mit Recht „check“ darf nichts anderes lesen und nichts ändern.
    backup   – Anmeldung oder API-Schlüssel mit Recht „backup“ oder „admin“ (nur GET /backup und
               /backup/list). Ein Schlüssel mit Recht „backup“ darf nichts anderes lesen, nichts zurückspielen
               und nichts ändern.
    session  – nur mit Anmeldung (Benutzer/Passwort), nie per API-Schlüssel:
               Zugang und Schlüssel selbst verwalten. So kann ein entwendeter
               Schlüssel weder das Passwort ändern noch sich neue Schlüssel
               ausstellen – Widerrufen reicht, um ihn loszuwerden.
"""

from __future__ import annotations

from typing import Any

PREFIX = "/api/v1"
VERSION = "1"

# --- Fehlercodes (1.14) -------------------------------------------------------------------------------------
# Jede JSON-Fehlerantwort (Status ab 400) hat neben „error“ (deutscher Klartext) ein Feld „code“: stabil, in
# Großbuchstaben, für Skripte und für die Meldung im Dashboard (Titel, Ursache, „Was tun?“). Innerhalb von v1
# kommen höchstens neue Codes hinzu.
ERROR_CODES: dict[str, str] = {
    "VALIDATION": "Eingabe ungültig (400/422); bei Einstellungen nennt „fields“ die betroffenen Felder.",
    "PEER_INVALID": "Eintrag einer eigenen Instanz ungültig (422): Name, Adresse, Schlüssel oder Toleranz.",
    "NETGUARD_BLOCKED": "Ziel gesperrt (422): Link-local, Metadaten-Dienst, Loopback oder ein Netz, das "
                        "OUTBOUND_TARGETS nicht erlaubt.",
    "OUTPUT_EMPTY": "Ausgabe prüfen: Der eingefügte Text ist leer (400).",
    "OUTPUT_BINARY": "Ausgabe prüfen: Der eingefügte Text sieht nach Binärdaten aus (400).",
    "OUTPUT_UNKNOWN": "Ausgabe prüfen: Die Ausgabe gehört zu keinem unterstützten Befehl (400).",
    "AUTH": "Anmeldung fehlt oder stimmt nicht (401), bzw. das bisherige Passwort stimmt nicht (403).",
    "AUTH_SETUP_REQUIRED": "Zugang verlangt, aber keiner eingerichtet (503, WEB_REQUIRE_AUTH).",
    "SETTINGS_UNREADABLE": "Die Einstellungen sind nicht lesbar (503).",
    "FORBIDDEN_SCOPE": "Der API-Schlüssel hat nicht das nötige Recht (403); „scope_required“ nennt es.",
    "CSRF": "Anfrage abgelehnt, weil sie nicht aus dem Dashboard kam (403): Kopf X-NTP-GUI, Content-Type "
            "application/json oder Origin passen nicht.",
    "HOST_NOT_ALLOWED": "Unbekannter Host-Name ohne Anmeldung (403, Schutz vor DNS-Rebinding).",
    "READONLY": "WEB_READONLY=true ist gesetzt – Änderungen sind gesperrt (403).",
    "FORBIDDEN": "Sonstige Ablehnung (403).",
    "NOT_FOUND": "Unbekannter Pfad oder Eintrag (404).",
    "METHOD_NOT_ALLOWED": "Methode hier nicht möglich (405).",
    "CONFLICT": "Geht im aktuellen Zustand nicht (409), z. B. ein laufender Test oder eine veraltete Vorschau.",
    "TOO_LARGE": "Anfrage zu groß (413).",
    "RATE_LIMITED": "Zu viele Anfragen (429); „retry_after“ bzw. der Kopf Retry-After nennt die Wartezeit.",
    "INTERNAL": "Interner Fehler (500); Einzelheiten stehen nur im Log.",
    "NOT_IMPLEMENTED": "Nicht unterstützt (501), z. B. Transfer-Encoding.",
    "UNAVAILABLE": "Gerade nicht verfügbar (503).",
    "CHRONY_TIMEOUT": "chronyd hat nicht rechtzeitig geantwortet (überlastet oder hängt).",
    "CHRONY_UNREACHABLE": "chronyd ist nicht erreichbar (läuft nicht oder Befehlskanal zu).",
    "CHRONY_UNSUPPORTED": "Diese chronyd-Version kennt den Befehl nicht.",
    "CHRONY_FAILED": "chronyc ist mit einem anderen Fehler gescheitert.",
}

# Standardcode je HTTP-Status, wenn die Stelle keinen eigenen nennt.
STATUS_CODES: dict[int, str] = {
    400: "VALIDATION", 401: "AUTH", 403: "FORBIDDEN", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT", 413: "TOO_LARGE", 422: "VALIDATION", 429: "RATE_LIMITED", 500: "INTERNAL",
    501: "NOT_IMPLEMENTED", 503: "UNAVAILABLE",
}


def error_code(status: int, code: str | None = None) -> str:
    """Code einer Fehlerantwort: der genannte (wenn bekannt), sonst der Standard zum Status."""
    if code in ERROR_CODES:
        return str(code)
    try:
        status = int(status)
    except (TypeError, ValueError):
        status = 500
    return STATUS_CODES.get(status, "INTERNAL" if status >= 500 else "VALIDATION")


# (Methode, v1-Pfad, bisheriger Pfad oder None = nur v1, Recht, Beschreibung, Antwortschlüssel)
ENDPOINTS: list[dict[str, Any]] = []


def endpoint(method: str, path: str, legacy: str | None, scope: str, description: str,
             keys: list[str] | None = None, query: dict[str, str] | None = None) -> None:
    """Trägt einen Endpunkt ein (auch für andere Module, die eigene Endpunkte mitbringen)."""
    assert path.startswith("/") and scope in {"public", "read", "admin", "clock", "summary", "check", "backup",
                                              "session"}
    method = method.upper()
    for entry in ENDPOINTS:
        if entry["method"] == method and entry["path"] == path:
            ENDPOINTS.remove(entry)
            break
    ENDPOINTS.append({"method": method, "path": path, "legacy": legacy, "scope": scope,
                      "description": description, "response_keys": keys or [],
                      "query": query or {}})


# --- Lesen ----------------------------------------------------------------------
endpoint("GET", "/status", "/api/status", "read",
         "Gesamtzustand: Systemuhr, Quellen, Clients, GPS, PTP, Dienste und Hinweise – "
         "dieselben Daten wie die Übersicht im Dashboard.",
         ["system", "tracking", "sources", "activity", "serverstats", "clients", "client_count",
          "ptp", "gps", "gps_summary", "nts_server", "services", "chrony_running", "chrony_error", "update",
          "heartbeat", "mqtt", "config", "ui", "insights"])
endpoint("GET", "/history", "/api/history", "read",
         "Verlauf der Messwerte für Diagramme, auf höchstens „points“ Punkte verdichtet.",
         ["samples", "interval"],
         {"range": "Zeitraum in Sekunden (Standard 3600, 0 = alles; bei CSV Standard 7 Tage, höchstens 92 Tage)",
          "points": "Höchstzahl der Punkte, 10–3000 (Standard 600)",
          "format": "json (Standard) oder csv: Spalten t (ISO-UTC), offset_s, freq_ppm, error_bound_s, source_kind "
                    "(Kategorie der gewählten Quelle), gps_fix_pct, ptp_offset_ns – keine Position, keine Satelliten, "
                    "keine Quellennamen oder Adressen",
          "step": "nur CSV: Verdichtung in Sekunden, 300, 900, 3600 (Standard), 21600 oder 86400; höchstens 10 000 Zeilen",
          "von": "nur CSV: erster Tag JJJJ-MM-TT (statt range)", "bis": "nur CSV: letzter Tag JJJJ-MM-TT",
          "sep": "nur CSV: comma (Standard: Komma, Dezimalpunkt) oder semicolon (Semikolon, Dezimalkomma)"})
endpoint("GET", "/report", "/api/report", "read",
         "Wochen- und Monatsbericht (1.15) aus der 5-Minuten-Verdichtung: Anteil synchron, Anteil innerhalb 1 ms und "
         "10 ms, größter |Offset| und P99 (Obergrenze der 1-2-5-Betragsklasse), Holdover-Zeit und -Abschnitte, "
         "Neustarts, GPS-Verfügbarkeit, Zahl der Clients (nur Anzahl), je Quelle Verfügbarkeit und Ausfälle (benannt "
         "nach Kategorie, öffentliche Zeitdienste mit Namen), Zustandsband und Werte je Tag, |Offset| je Stunde und "
         "Ereignisse (Titel durch den Datenschutzfilter). 5 min zwischengespeichert. Ein Schlüssel mit Recht "
         "„summary“ bekommt 403.",
         ["schema_version", "from", "to", "start", "end", "days", "coverage_pct", "synced_pct", "within_1ms_pct",
          "within_10ms_pct", "max_offset_s", "p99_offset_s", "holdover_s", "holdover_periods", "restarts", "gps_pct",
          "clients", "sources", "days_detail", "band", "hourly", "events", "estimated"],
         {"von": "erster Tag JJJJ-MM-TT (Ortszeit des Servers)", "bis": "letzter Tag JJJJ-MM-TT, höchstens 31 Tage "
          "(ohne beide: die letzten 7 ganzen Tage)"})
endpoint("GET", "/config", "/api/config", "read",
         "Die erzeugten Konfigurationsdateien (chrony.conf, ptp4l.conf) im Klartext.",
         ["path", "content", "files"])
endpoint("GET", "/settings", "/api/settings", "read",
         "Alle Einstellungen mit Wert, Herkunft (Dashboard, Umgebung, Standard) und Erklärung.",
         ["sections", "fields", "env_only", "storage", "readonly", "auth", "reload"])
endpoint("GET", "/settings/export", "/api/settings/export", "read",
         "Die im Dashboard gespeicherten Einstellungen als Datei zum Sichern (ohne Passwort).",
         ["schema", "values"])
endpoint("GET", "/settings/notes", "/api/settings/notes", "read",
         "Was sich beim Update an deinen Einstellungen geändert hat (Migrationshinweise).",
         ["schema", "notes"])
endpoint("GET", "/reload", "/api/reload", "read",
         "Stand des letzten Neustarts der Zeitdienste nach einer Änderung.",
         ["state"])
endpoint("GET", "/devices", "/api/devices", "read",
         "Gefundene Geräte: serielle Schnittstellen, PPS, PTP-Uhren, Netzwerkkarten.",
         ["serial", "pps", "ptp_clocks", "interfaces", "ptp_checks", "ethtool"])
endpoint("GET", "/hardware", "/api/hardware", "read",
         "Hardware-Check: was diese Maschine für genaue Zeit kann und was fehlt.",
         [], {"refresh": "1 = neu prüfen statt Zwischenstand"})
endpoint("GET", "/gps/calibration", "/api/gps/calibration", "read",
         "Messung der GPS-Verspätung gegen die Netzwerkquellen mit Vorschlag für Offset/Delay.",
         ["samples", "current_offset", "current_delay", "duration_seconds", "status", "message",
          "bias", "spread", "suggested_offset", "suggested_delay", "series"],
         {"window": "nur die letzten so vielen Sekunden auswerten"})
endpoint("GET", "/events", "/api/events", "read",
         "Ereignisprotokoll (Quellenwechsel, Fix verloren, Neustarts, Änderungen), neueste zuerst. "
         "Client-Alarme tragen im Titel nur die Adresse; display_title nennt den aktuellen eigenen Namen.",
         ["events"],
         {"since": "ab Unix-Zeit", "until": "bis Unix-Zeit", "kinds": "Arten, mit Komma getrennt",
          "level": "Mindeststufe: info, warn oder crit", "limit": "höchstens so viele (1–5000)"})
endpoint("GET", "/sources/report", "/api/sources/report", "read",
         "Quellen-Zeugnis über 7 oder 30 Tage aus dem vorhandenen Verlauf (5-Minuten-Verdichtung), stündlich "
         "zwischengespeichert: je Quelle Erreichbarkeit, Anteil ausgewählt (*), kombiniert (+), Falseticker (x) und zu "
         "unruhig (~) in Prozent, Median und Interquartilsabstand der Abweichung vom Median aller "
         "Netzquellen (Sekunden, nur Fenster mit mindestens drei Netzquellen, ab vier ohne die Quelle selbst; bei Referenzuhren nicht benotet, "
         "offset_graded false), Lücken, Note 1–5 mit Gründen (flags) und Pool-Gruppe, soweit bekannt. status „empty“ mit "
         "message, solange weniger als 1 h Verlauf da ist. Nur lesen; ein Schlüssel mit Recht „summary“ bekommt 403.",
         ["schema_version", "status", "message", "days", "generated", "cached", "from", "to", "buckets",
          "coverage_pct", "tolerance_s", "majority_min", "net_sources", "majority", "ready_in_s", "sources", "groups"],
         {"days": "7 (Standard) oder 30"})
endpoint("GET", "/timeline", "/api/timeline", "read",
         "„Heute“-Zeitleiste: Zustandsband der letzten 24 h in 5-Minuten-Fenstern (states: g synchron, "
         "w Warnung, c Fehler, h Holdover, n keine Daten), Ereignismarker darin und Tagesbericht für gestern. "
         "Vorverdichtet, ohne Rohverlauf.",
         ["now", "start", "end", "bucket", "states", "runs", "markers", "report", "thresholds"])
endpoint("GET", "/timeline/markers", "/api/timeline/markers", "read",
         "Ereignismarker für Diagramme (Quellenwechsel, GPS-Ausfall, Neustart, Pi-Spannung, Warnungen), "
         "älteste zuerst, höchstens 2000.",
         ["since", "until", "groups", "markers"],
         {"range": "Zeitraum in Sekunden bis jetzt (Standard 86400, höchstens 31 Tage)"})
endpoint("GET", "/timeline/at", "/api/timeline/at", "read",
         "„So sah es um … aus“: Quelle, Offset, Fehlerschranke und Anzahl der Satelliten aus dem "
         "nächstgelegenen Messpunkt (höchstens 10 min entfernt) und Ereignisse daneben. Keine Satellitenwinkel.",
         ["t", "sample", "events"],
         {"t": "Zeitpunkt (Unix-Zeit)"})
endpoint("GET", "/instance", None, "read",
         "Zufällige Kennung dieser Instanz (nicht aus der Hardware abgeleitet).",
         ["instance_id", "since", "note"])
endpoint("GET", "/metrics", "/metrics", "read",
         "Messwerte im Prometheus-Textformat (kein JSON).", [])

# --- Verbund eigener Instanzen (eigenes Recht „summary“) --------------------------
endpoint("GET", "/summary", None, "summary",
         "Kurzzustand dieser Instanz für deine eigenen anderen Instanzen (Verbund, Pull). Feste Felder: "
         "schema_version, verdict (good|warn|crit), state (good|warn|crit|syncing|island|down|unknown – unknown: "
         "Hinweise nicht ermittelbar, dann verdict warn), hints (Zahl der Warnungen und Störungen, null = nicht "
         "ermittelbar), stratum, offset_s, error_bound_s (Sekunden), reference (GPS|PPS|PTP|NTP|DCF77|"
         "REFCLOCK|LOCAL – nie Quellennamen oder Adressen), gps_fix und holdover (true/false, null = unbekannt bzw. "
         "nicht genutzt), version, generated (Unix-Zeit) und title – nur mit „Titel im Verbund zeigen“ und nur, wenn er "
         "nichts Ortsbezogenes enthält (Adressen, Koordinaten, Hostnamen, URLs, Straße mit Hausnummer). Keine "
         "Client-Adressen, keine Position, keine Satellitenwerte, keine Einstellungen. Lesbar mit einem Schlüssel "
         "mit Recht „summary“ (darf nur diesen Endpunkt), „read“ oder „admin“ und mit Anmeldung.",
         ["schema_version", "verdict", "state", "hints", "stratum", "offset_s", "error_bound_s", "reference",
          "gps_fix", "holdover", "version", "generated", "title"])

# --- Prüf-Endpunkt für das vorhandene Monitoring (eigenes Recht „check“) ---------
endpoint("GET", "/check", None, "check",
         "Zustand für Nagios, Icinga, Checkmk, Zabbix und Uptime Kuma – dasselbe Gesamturteil wie die Ampel der "
         "Übersicht und /api/v1/summary. Standard: eine Zeile text/plain im Stil eines Nagios-Plugins, "
         "„OK|WARNING|CRITICAL|UNKNOWN – Kurztext | offset=…s;warn;crit error_bound=…s;warn;crit stratum=… hints=…“. "
         "Mit format=json ein Objekt mit status (0 OK, 1 WARNING, 2 CRITICAL, 3 UNKNOWN), label, text, verdict, "
         "state, hints, stratum, offset_s, error_bound_s, reference (nur die Art), thresholds (warn_s, crit_s aus der "
         "Grenze für /readyz, kritisch ab dem Zehnfachen) und generated. UNKNOWN, wenn die Hinweise nicht "
         "ermittelbar sind. HTTP-Status immer 200 – das Ergebnis steht im Inhalt. Keine Adressen, keine Namen von "
         "Quellen, keine Position. Lesbar mit einem Schlüssel mit Recht „check“ (darf nur diesen Endpunkt), „read“ "
         "oder „admin“ und mit Anmeldung.",
         ["status", "label", "text", "verdict", "state", "hints", "stratum", "offset_s", "error_bound_s",
          "reference", "thresholds", "generated"],
         {"format": "text (Standard) oder json"})

# --- Ändern -------------------------------------------------------------------
endpoint("POST", "/settings", "/api/settings", "admin",
         "Einstellungen ändern. Body: {\"values\": {schlüssel: wert}}. Startet bei Bedarf die "
         "Zeitdienste neu.", ["changed", "restart", "reload_triggered"])
endpoint("POST", "/settings/preview", "/api/settings/preview", "admin",
         "Vorschau: prüft Änderungen wie /settings (Body gleich, auch \"defaults\": [...]) und liefert je "
         "Datei den Zeilen-Diff von chrony.conf/ptp4l.conf – schreibt nichts, startet nichts neu.",
         ["files", "notes"])
endpoint("POST", "/settings/reset", "/api/settings/reset", "admin",
         "Im Dashboard gespeicherte Werte entfernen. Body: {\"keys\": [...]}.",
         ["changed", "restart", "reload_triggered"])
endpoint("POST", "/settings/import", "/api/settings/import", "admin",
         "Gesicherte Einstellungen einspielen (Format wie /settings/export, auch ältere Versionen).",
         ["changed", "restart", "reload_triggered"])
endpoint("POST", "/settings/notes/ack", "/api/settings/notes/ack", "admin",
         "Update-Hinweise als gelesen markieren.", ["acknowledged"])
endpoint("POST", "/web/proxies/trust", "/api/web/proxies/trust", "admin",
         "Einen beobachteten, noch nicht eingetragenen Reverse Proxy als vertrauenswürdig eintragen. "
         "Body: {\"id\": …} aus dem Hinweis (insights[].fixes[].id); eingetragen wird genau die "
         "beobachtete Adresse als /32 bzw. /128.",
         ["changed", "restart", "network", "trusted_proxies"])
endpoint("POST", "/reload", "/api/reload", "admin",
         "Zeitdienste neu laden (Konfiguration neu erzeugen und Dienste neu starten).",
         ["reload_triggered"])

# --- On-Air/REC-Signal der Vollbild-Uhr (eigenes Recht „clock“) ------------------
endpoint("POST", "/clock/signal", None, "clock",
         "On-Air/REC-Signal der Vollbild-Uhr setzen. Body: {\"state\": \"on_air\"|\"rec\"|\"off\", \"ttl\": Sekunden "
         "(optional, 1–86400: danach wieder „off“)}. Bildschirme mit signal=1 zeigen den Zustand nach höchstens "
         "etwa 1 s als Rahmen mit Text – eine gespiegelte Anzeige, kein Tally. Andere Werte: 400. Höchstens "
         "10 Anfragen je Sekunde und Schlüssel, sonst 429. Der Zustand steht nur im Speicher (nach einem Neustart "
         "„off“) und nicht in der Sicherung.",
         ["signal", "signal_rev", "expires_in"])

# --- Nur mit Anmeldung (nie per API-Schlüssel) -----------------------------------
endpoint("POST", "/auth", "/api/auth", "session",
         "Benutzer und Passwort des Dashboards setzen oder entfernen. Body: {\"user\": …, \"password\": …} "
         "bzw. {\"clear\": true}; ist schon ein Zugang gesetzt, zusätzlich \"current_password\". "
         "open_keys: ohne Anmeldung angelegte API-Schlüssel zur Prüfung.", ["ok", "auth", "open_keys"])
endpoint("POST", "/auth/logout", "/api/auth/logout", "session",
         "Abmelden im Browser: liefert den Pfad, über den die Seite den Browser die Angaben vergessen lässt. "
         "Benutzer und Passwort bleiben gültig, bis das Passwort geändert wird.", ["ok"])
endpoint("GET", "/apikeys", "/api/apikeys", "session",
         "API-Schlüssel auflisten (Name, Recht, zuletzt benutzt – nie das Geheimnis).", ["keys"])
endpoint("POST", "/apikeys", "/api/apikeys", "session",
         "API-Schlüssel anlegen. Body: {\"name\": …, \"scope\": \"read\"|\"admin\"|\"clock\"|\"summary\"|\"check\"|\"backup\"}. Der Schlüssel "
         "steht nur in dieser einen Antwort.", ["id", "token", "name", "scope"])
endpoint("POST", "/apikeys/revoke", "/api/apikeys/revoke", "session",
         "API-Schlüssel widerrufen. Body: {\"id\": …}.", ["ok"])
endpoint("POST", "/apikeys/keep", "/api/apikeys/keep", "session",
         "Einen ohne Anmeldung angelegten API-Schlüssel bewusst behalten (Markierung open_mode entfernen). "
         "Body: {\"id\": …}.", ["ok"])
endpoint("POST", "/instance/rotate", "/api/instance/rotate", "session",
         "Neue zufällige Instanz-Kennung erzeugen.", ["instance_id", "since", "note"])

# --- Öffentlich ---------------------------------------------------------------
endpoint("GET", "/healthz", "/healthz", "public",
         "Lebenszeichen für Docker/Monitoring: läuft chronyd?", ["status", "chrony"])
endpoint("GET", "/readyz", "/readyz", "public",
         "Strenge Bereitschaft (keepalived, Load-Balancer): 200 nur, wenn chrony synchronisiert ist, eine Quelle "
         "ausgewählt hat (kein Holdover) und die Fehlerschranke unter ready_max_error_ms liegt, sonst 503. Nur Wahrheitswerte.",
         ["status", "chrony", "synchronised", "source_selected", "within_limit"])


def _normalise(path: str) -> str:
    path = (path or "").split("?", 1)[0]
    return path.rstrip("/") or "/"


def resolve(path: str) -> str | None:
    """/api/v1/<x> → bisheriger Pfad. Nur-v1-Endpunkte → derselbe v1-Pfad. Sonst None.

    "/api/v1" selbst gibt None zurück – dafür ist describe() da (is_index()).
    """
    path = _normalise(path)
    if not path.startswith(PREFIX + "/"):
        return None
    sub = path[len(PREFIX):]
    for entry in ENDPOINTS:
        if entry["path"] == sub:
            return entry["legacy"] or path
    return None


def is_index(path: str) -> bool:
    return _normalise(path) == PREFIX


def required_scope(method: str, path: str) -> str:
    """Nötiges Recht für Methode + Pfad (v1- oder bisheriger Pfad).

    Unbekannte Pfade: GET/HEAD → read, alles andere → admin. Pfade, die mit
    /api/apikeys oder /api/auth beginnen, sind immer „session“ – auch künftige.
    """
    method = "GET" if str(method).upper() == "HEAD" else str(method).upper()
    path = _normalise(path)
    if path == PREFIX:
        return "read"
    legacy = resolve(path) or path
    sub = path[len(PREFIX):] if path.startswith(PREFIX + "/") else None
    for entry in ENDPOINTS:
        if entry["method"] != method:
            continue
        if (sub is not None and entry["path"] == sub) or entry["legacy"] == legacy:
            return entry["scope"]
    if any(legacy == p or legacy.startswith(p + "/") for p in ("/api/apikeys", "/api/auth")):
        return "session"
    return "read" if method == "GET" else "admin"


def describe() -> dict:
    """JSON-Beschreibung aller v1-Endpunkte für GET /api/v1."""
    return {
        "version": VERSION,
        "base": PREFIX,
        "auth": {
            "basic": "Benutzer und Passwort des Dashboards (HTTP Basic) – darf alles.",
            "bearer": "Header „Authorization: Bearer ntpg_…“ mit einem API-Schlüssel aus "
                      "System → Einstellungen → Dashboard & Zugang. Recht „read“: nur GET. Recht „admin“: auch "
                      "POST, aber nicht „session“-Endpunkte. Recht „clock“: nur POST /api/v1/clock/signal. "
                      "Recht „summary“: nur GET /api/v1/summary (Kurzzustand für eigene andere Instanzen). "
                      "Recht „check“: nur GET /api/v1/check (Prüf-Endpunkt für das Monitoring). "
                      "Recht „backup“: nur GET /api/v1/backup und /api/v1/backup/list (Sicherung abholen).",
            "csrf": "Mit API-Schlüssel ist kein X-NTP-GUI-Header nötig; POST braucht "
                    "Content-Type: application/json.",
            "note": "Ist kein Passwort gesetzt, ist das Dashboard offen und Schlüssel werden "
                    "nicht gebraucht – außer mit WEB_REQUIRE_AUTH=true: dann ist ohne Zugang alles gesperrt. "
                    "Nach wiederholten Fehlversuchen antwortet der Server mit 429 und Retry-After.",
        },
        "stability": "Innerhalb von v1 kommen höchstens neue Felder hinzu; nichts wird "
                     "umbenannt oder entfernt.",
        "errors": {
            "format": "Fehlerantworten (Status ab 400) sind JSON mit „error“ (Klartext, deutsch) und „code“ "
                      "(stabil, für Skripte); je nach Fall dazu „fields“, „scope_required“ oder „retry_after“.",
            "codes": dict(ERROR_CODES),
        },
        "endpoints": [{"method": e["method"], "path": PREFIX + e["path"], "scope": e["scope"],
                       "description": e["description"], "response_keys": list(e["response_keys"]),
                       "query": dict(e["query"])}
                      for e in ENDPOINTS],
    }
