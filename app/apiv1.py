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
    "PEER_INVALID": "Eintrag unter „Meine Server“ ungültig (422): Name, Adresse, Schlüssel oder Toleranz.",
    "PING_INVALID": "Lebenszeichen ungültig (422): Name, „Erwartet alle“ oder „Nachfrist“, oder schon 16 Einträge.",
    "NETGUARD_BLOCKED": "Ziel gesperrt (422): geschützte Adresse oder ein Netz, das "
                        "OUTBOUND_TARGETS nicht erlaubt.",
    "OUTPUT_EMPTY": "Ausgabe prüfen: Der eingefügte Text ist leer (400).",
    "OUTPUT_BINARY": "Ausgabe prüfen: Der Text sieht nach Binärdaten aus (400).",
    "OUTPUT_UNKNOWN": "Ausgabe prüfen: Der Text passt zu keinem unterstützten Befehl (400).",
    "AUTH": "Anmeldung fehlt oder ist falsch (401) oder das bisherige Passwort ist falsch (403).",
    "AUTH_SETUP_REQUIRED": "Zugang verlangt, aber keiner eingerichtet (503, WEB_REQUIRE_AUTH).",
    "SETTINGS_UNREADABLE": "Die Einstellungen sind nicht lesbar (503).",
    "FORBIDDEN_SCOPE": "Der API-Schlüssel darf das nicht (403). „scope_required“ nennt das nötige Recht.",
    "CSRF": "Die Anfrage kam nicht aus dem Dashboard (403): X-NTP-GUI, Content-Type "
            "application/json oder Origin passen nicht.",
    "HOST_NOT_ALLOWED": "Unbekannter Host-Name ohne Anmeldung (403, Schutz vor DNS-Rebinding).",
    "READONLY": "WEB_READONLY=true ist gesetzt – Änderungen sind gesperrt (403).",
    "FORBIDDEN": "Sonstige Ablehnung (403).",
    "NOT_FOUND": "Unbekannter Pfad oder Eintrag (404).",
    "METHOD_NOT_ALLOWED": "Methode hier nicht möglich (405).",
    "CONFLICT": "Geht im aktuellen Zustand nicht (409), z. B. ein laufender Test oder eine veraltete Vorschau.",
    "DEVICE_CHANGED": "Geräte: Unter dieser Adresse fragt inzwischen ein anderes Gerät (409). Liste neu laden.",
    "JOIN_CONFLICT": "Geräte zusammenlegen: Beide haben eigene Angaben (409), „fields“ nennt sie. Mit confirm: true gilt das erste.",
    "CHECK_BOTH": "Geräte zusammenlegen: Beide werden regelmäßig geprüft (409).",
    "TOO_LARGE": "Anfrage zu groß (413).",
    "RATE_LIMITED": "Zu viele Anfragen (429). „retry_after“ oder der Kopf Retry-After nennt die Wartezeit.",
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
         "Gesamtzustand: Systemuhr, Quellen, Clients, GPS, PTP, Dienste und Hinweise. "
         "Dieselben Daten wie in der Übersicht.",
         ["system", "tracking", "sources", "activity", "serverstats", "clients", "client_count",
          "ptp", "gps", "gps_summary", "nts_server", "services", "chrony_running", "chrony_error", "update",
          "heartbeat", "mqtt", "config", "ui", "insights"])
endpoint("GET", "/history", "/api/history", "read",
         "Verlauf der Messwerte für Diagramme, auf höchstens „points“ Punkte verdichtet.",
         ["samples", "interval"],
         {"range": "Zeitraum in Sekunden: Standard 3600, 0 = alles. Bei CSV Standard 7 Tage, höchstens 92 Tage",
          "points": "Höchstzahl der Punkte, 10–3000 (Standard 600)",
          "format": "json (Standard) oder csv: Spalten t (ISO-UTC), offset_s, freq_ppm, error_bound_s, source_kind "
                    "(Art der gewählten Quelle), gps_fix_pct, ptp_offset_ns. Ohne Position, Satelliten, "
                    "Quellennamen und Adressen",
          "step": "nur CSV: Sekunden je Zeile: 300, 900, 3600 (Standard), 21600 oder 86400. Höchstens 10 000 Zeilen",
          "von": "nur CSV: erster Tag JJJJ-MM-TT (statt range)", "bis": "nur CSV: letzter Tag JJJJ-MM-TT",
          "sep": "nur CSV: comma (Standard: Komma, Dezimalpunkt) oder semicolon (Semikolon, Dezimalkomma)"})
endpoint("GET", "/history/days", "/api/history/days", "read",
         "Werte je Tag für den Jahreskalender, höchstens 400 abgeschlossene Tage, älteste zuerst: Anteil synchron und "
         "Freilauf, Abdeckung in Prozent und größte Abweichung in Sekunden. Tage ohne Messwerte fehlen. "
         "report_from ist der älteste Tag, für den es noch einen Bericht gibt.",
         ["days", "first_day", "today", "report_from"])
endpoint("GET", "/report", "/api/report", "read",
         "Bericht über einen Zeitraum: Zeit synchron und innerhalb von 1 und 10 ms, größte Abweichung, P99, Freilauf, "
         "Neustarts, GPS-Verfügbarkeit, Zahl der Clients, Ausfälle je Quelle, Werte je Tag und Stunde und "
         "Ereignisse. Quellen erscheinen nur nach Art, öffentliche Zeitdienste mit Namen. Titel laufen durch den "
         "Datenschutzfilter. Wird 5 min zwischengespeichert. Ein Schlüssel mit Recht "
         "„summary“ bekommt 403.",
         ["schema_version", "from", "to", "start", "end", "days", "coverage_pct", "synced_pct", "within_1ms_pct",
          "within_10ms_pct", "max_offset_s", "p99_offset_s", "holdover_s", "holdover_periods", "restarts", "gps_pct",
          "clients", "sources", "days_detail", "band", "hourly", "events", "estimated"],
         {"von": "erster Tag JJJJ-MM-TT (Ortszeit des Servers)", "bis": "letzter Tag JJJJ-MM-TT, höchstens 31 Tage. "
          "Ohne beide: die letzten 7 ganzen Tage"})
endpoint("GET", "/config", "/api/config", "read",
         "Die erzeugten Dateien chrony.conf und ptp4l.conf im Klartext.",
         ["path", "content", "files"])
endpoint("GET", "/settings", "/api/settings", "read",
         "Alle Einstellungen mit Wert, Herkunft (Dashboard, Umgebung, Standard) und Erklärung.",
         ["sections", "fields", "env_only", "storage", "readonly", "auth", "reload"])
endpoint("GET", "/settings/export", "/api/settings/export", "read",
         "Gespeicherte Einstellungen als Datei, ohne Passwort.",
         ["schema", "values"])
endpoint("GET", "/settings/notes", "/api/settings/notes", "read",
         "Einstellungen, die ein Update geändert hat.",
         ["schema", "notes"])
endpoint("GET", "/reload", "/api/reload", "read",
         "Stand des letzten Neustarts der Zeitdienste nach einer Änderung.",
         ["state"])
endpoint("GET", "/devices", "/api/devices", "read",
         "Gefundene Geräte: serielle Schnittstellen, PPS, PTP-Uhren, Netzwerkkarten.",
         ["serial", "pps", "ptp_clocks", "interfaces", "ptp_checks", "ethtool"])
endpoint("GET", "/hardware", "/api/hardware", "read",
         "Hardware-Check: wie genau diese Maschine sein kann und was fehlt.",
         [], {"refresh": "1 = neu prüfen statt Zwischenstand"})
endpoint("GET", "/gps/calibration", "/api/gps/calibration", "read",
         "Gemessene Verspätung des GPS gegenüber den Netzquellen mit Vorschlag für Offset und Delay.",
         ["samples", "current_offset", "current_delay", "duration_seconds", "status", "message",
          "bias", "spread", "suggested_offset", "suggested_delay", "series"],
         {"window": "nur die letzten so vielen Sekunden auswerten"})
endpoint("GET", "/events", "/api/events", "read",
         "Ereignisprotokoll, neueste zuerst: Quellenwechsel, Fix verloren, Neustarts, Änderungen. "
         "title nennt bei Client-Alarmen nur die Adresse, display_title den eigenen Namen.",
         ["events"],
         {"since": "ab Unix-Zeit", "until": "bis Unix-Zeit", "kinds": "Arten, mit Komma getrennt",
          "level": "Mindeststufe: info, warn oder crit", "limit": "höchstens so viele (1–5000)"})
endpoint("GET", "/sources/report", "/api/sources/report", "read",
         "Quellen-Bewertung über 7 oder 30 Tage, stündlich neu berechnet. Je Quelle: Erreichbarkeit, Anteil "
         "ausgewählt (*), kombiniert (+), geht falsch (x) und zu unruhig (~) in Prozent, Median und Streuung der "
         "Abweichung von den anderen Netzquellen in Sekunden, Lücken, Note 1–5 mit Gründen (flags) und Pool-Gruppe. "
         "Die Abweichung zählt nur bei mindestens drei Netzquellen. GPS, PPS und PTP bekommen dafür keine Note "
         "(offset_graded false). Unter 1 h Verlauf ist status „empty“ mit message. "
         "Ein Schlüssel mit Recht „summary“ bekommt 403.",
         ["schema_version", "status", "message", "days", "generated", "cached", "from", "to", "buckets",
          "coverage_pct", "tolerance_s", "majority_min", "net_sources", "majority", "ready_in_s", "sources", "groups"],
         {"days": "7 (Standard) oder 30"})
endpoint("GET", "/timeline", "/api/timeline", "read",
         "Zeitleiste der letzten 24 h in 5-Minuten-Schritten (states: g synchron, "
         "w Warnung, c Fehler, h Freilauf, n keine Daten), dazu Ereignisse und der Tagesbericht für gestern.",
         ["now", "start", "end", "bucket", "states", "runs", "markers", "report", "thresholds"])
endpoint("GET", "/overview/day", "/api/overview/day", "read",
         "Daten der Diagramme auf der Übersicht. day: die letzten 24 h in 5-Minuten-Schritten (series: offset in s, freq in "
         "ppm, temp in °C, snr in dB-Hz, fix 0/1, rate in Anfragen/min; sources: Zustand und Offset je Quelle). week: "
         "Anfragen/min je Stunde der letzten sieben Tage. Ohne Messwert null.",
         ["day", "week"])
endpoint("GET", "/timeline/markers", "/api/timeline/markers", "read",
         "Ereignisse zum Einzeichnen in Diagramme: Quellenwechsel, GPS-Ausfall, Neustart, Pi-Spannung, Warnungen. "
         "Älteste zuerst, höchstens 2000.",
         ["since", "until", "groups", "markers"],
         {"range": "Zeitraum in Sekunden bis jetzt (Standard 86400, höchstens 31 Tage)"})
endpoint("GET", "/timeline/at", "/api/timeline/at", "read",
         "Zustand zu einem Zeitpunkt: Quelle, Offset, größter möglicher Fehler, Anzahl der Satelliten und Ereignisse. "
         "Der Messpunkt liegt höchstens 10 min entfernt. Ohne Satellitenwinkel.",
         ["t", "sample", "events"],
         {"t": "Zeitpunkt (Unix-Zeit)"})
endpoint("GET", "/instance", None, "read",
         "Zufällige Kennung dieses Servers, nicht aus der Hardware abgeleitet.",
         ["instance_id", "since", "note"])
endpoint("GET", "/metrics", "/metrics", "read",
         "Messwerte im Prometheus-Textformat (kein JSON).", [])

# --- Verbund eigener Instanzen (eigenes Recht „summary“) --------------------------
endpoint("GET", "/summary", None, "summary",
         "Status für meine Server: So sieht ein anderer eigener Server diesen hier. Felder: "
         "schema_version, verdict (good|warn|crit), state (good|warn|crit|syncing|island|down|unknown), hints (Zahl "
         "der Warnungen und Störungen, null = unbekannt), stratum, offset_s, error_bound_s (Sekunden), reference "
         "(GPS|PPS|PTP|NTP|DCF77|REFCLOCK|LOCAL), gps_fix und holdover (true/false, null = unbekannt oder nicht "
         "genutzt), version, generated (Unix-Zeit), ready (bereit wie /readyz), own_source (Zeit aus einer eigenen "
         "Quelle, null = unbekannt), place (Platz bei gemeinsamer Zeit 1–5 oder null), nts_own_ca (NTS mit eigener "
         "Zertifizierungsstelle) und title. "
         "Sind die Hinweise unbekannt, ist state „unknown“ und verdict „warn“. "
         "title kommt nur mit „Titel im Status mitsenden“ und nur ohne Ortsangaben, Adressen und Hostnamen. "
         "Nie dabei: Quellennamen, Client-Adressen, Position, Satellitenwerte, Einstellungen. Lesbar mit "
         "Anmeldung oder einem Schlüssel mit Recht „summary“ (darf nur diesen Endpunkt), „read“ oder „admin“.",
         ["schema_version", "verdict", "state", "hints", "stratum", "offset_s", "error_bound_s", "reference",
          "gps_fix", "holdover", "version", "generated", "title", "ready", "own_source", "place",
          "nts_own_ca"])

# --- Prüf-Endpunkt für das vorhandene Monitoring (eigenes Recht „check“) ---------
endpoint("GET", "/check", None, "check",
         "Statusabfrage fürs Monitoring (Nagios, Icinga, Checkmk, Zabbix, Uptime Kuma). Urteil wie in der "
         "Übersicht. Standard ist eine Zeile Text wie bei einem Nagios-Plugin: "
         "„OK|WARNING|CRITICAL|UNKNOWN – Kurztext | offset=…s;warn;crit error_bound=…s;warn;crit stratum=… hints=…“. "
         "Mit format=json ein Objekt mit status (0 OK, 1 WARNING, 2 CRITICAL, 3 UNKNOWN), label, text, verdict, "
         "state, hints, stratum, offset_s, error_bound_s, reference (nur die Art), thresholds und generated. "
         "thresholds: warn_s ist die Grenze für /readyz, crit_s das Zehnfache. UNKNOWN heißt: Hinweise nicht "
         "lesbar. HTTP-Status ist immer 200, das Ergebnis steht im Inhalt. Keine Adressen, Quellennamen "
         "oder Position. Lesbar mit Anmeldung oder einem Schlüssel mit Recht „check“ (darf nur diesen Endpunkt), "
         "„read“ oder „admin“.",
         ["status", "label", "text", "verdict", "state", "hints", "stratum", "offset_s", "error_bound_s",
          "reference", "thresholds", "generated"],
         {"format": "text (Standard) oder json"})

# --- Ändern -------------------------------------------------------------------
endpoint("POST", "/settings", "/api/settings", "admin",
         "Einstellungen ändern. Body: {\"values\": {schlüssel: wert}}. Startet bei Bedarf die "
         "Zeitdienste neu.", ["changed", "restart", "reload_triggered"])
endpoint("POST", "/settings/preview", "/api/settings/preview", "admin",
         "Vorschau: prüft Änderungen wie /settings (gleicher Body, auch \"defaults\": [...]) und zeigt je "
         "Datei die geänderten Zeilen von chrony.conf und ptp4l.conf. Schreibt nichts, startet nichts neu.",
         ["files", "notes"])
endpoint("POST", "/settings/reset", "/api/settings/reset", "admin",
         "Im Dashboard gespeicherte Werte entfernen. Body: {\"keys\": [...]}.",
         ["changed", "restart", "reload_triggered"])
endpoint("POST", "/settings/import", "/api/settings/import", "admin",
         "Gesicherte Einstellungen einspielen. Format wie /settings/export, auch aus älteren Versionen.",
         ["changed", "restart", "reload_triggered"])
endpoint("POST", "/settings/notes/ack", "/api/settings/notes/ack", "admin",
         "Update-Hinweise als gelesen markieren.", ["acknowledged"])
endpoint("POST", "/web/proxies/trust", "/api/web/proxies/trust", "admin",
         "Einen erkannten Reverse Proxy als vertrauenswürdig eintragen. "
         "Body: {\"id\": …} aus dem Hinweis (insights[].fixes[].id). Eingetragen wird nur die "
         "erkannte Adresse als /32 oder /128.",
         ["changed", "restart", "network", "trusted_proxies"])
endpoint("POST", "/reload", "/api/reload", "admin",
         "Konfiguration neu erzeugen und Zeitdienste neu starten.",
         ["reload_triggered"])

# --- On-Air/REC-Signal der Vollbild-Uhr (eigenes Recht „clock“) ------------------
endpoint("POST", "/clock/signal", None, "clock",
         "On-Air/REC-Signal der Vollbild-Uhr setzen. Body: {\"state\": \"on_air\"|\"rec\"|\"off\", \"ttl\": Sekunden}. "
         "ttl ist optional (1–86400), danach gilt wieder „off“. Bildschirme mit signal=1 zeigen das Signal nach "
         "etwa 1 s. Es ist nur eine Anzeige, kein Tally. Andere Werte: 400. Höchstens "
         "10 Anfragen je Sekunde und Schlüssel, sonst 429. Nach einem Neustart steht das Signal auf "
         "„off“.",
         ["signal", "signal_rev", "expires_in"])

# --- Nur mit Anmeldung (nie per API-Schlüssel) -----------------------------------
endpoint("POST", "/auth", "/api/auth", "session",
         "Benutzer und Passwort des Dashboards setzen oder entfernen. Body: {\"user\": …, \"password\": …} "
         "oder {\"clear\": true}. Gibt es schon einen Zugang, zusätzlich \"current_password\". "
         "open_keys: ohne Anmeldung angelegte API-Schlüssel zum Prüfen.", ["ok", "auth", "open_keys"])
endpoint("POST", "/auth/logout", "/api/auth/logout", "session",
         "Im Browser abmelden. Liefert den Pfad, über den der Browser die Anmeldung vergisst. "
         "Benutzer und Passwort gelten weiter.", ["ok"])
endpoint("GET", "/apikeys", "/api/apikeys", "session",
         "API-Schlüssel auflisten (Name, Recht, zuletzt benutzt – nie das Geheimnis).", ["keys"])
endpoint("POST", "/apikeys", "/api/apikeys", "session",
         "API-Schlüssel anlegen. Body: {\"name\": …, \"scope\": \"read\"|\"admin\"|\"clock\"|\"summary\"|\"check\"|\"backup\"}. "
         "Den Schlüssel zeigt nur diese eine Antwort.", ["id", "token", "name", "scope"])
endpoint("POST", "/apikeys/revoke", "/api/apikeys/revoke", "session",
         "API-Schlüssel widerrufen. Body: {\"id\": …}.", ["ok"])
endpoint("POST", "/apikeys/keep", "/api/apikeys/keep", "session",
         "Einen ohne Anmeldung angelegten API-Schlüssel behalten (entfernt die Markierung open_mode). "
         "Body: {\"id\": …}.", ["ok"])
endpoint("POST", "/instance/rotate", "/api/instance/rotate", "session",
         "Neue zufällige Kennung für diesen Server erzeugen.", ["instance_id", "since", "note"])

# Umzug auf ein neues Gerät: nie per API-Schlüssel, denn die Datei enthält alle Geheimnisse.
endpoint("GET", "/move", "/api/move", "session",
         "Umzug: ob eine Umzugsdatei möglich ist (export), ob dafür ein NTS-Code nötig ist (nts) und der Stand nach einem "
         "Umzug (done, nts_open).", ["export", "reason", "nts", "readonly", "done", "nts_open"])
endpoint("POST", "/move/export", "/api/move/export", "session",
         "Umzugsdatei erstellen und herunterladen. Body: {\"password\": …, \"current_password\": …}. password schützt die "
         "Datei: 20 Zeichen aus A–Z ohne I und O sowie 2–9. Geht nur mit gesetztem Zugang.", [])
endpoint("POST", "/move/upload", "/api/move/upload", "session",
         "Umzugsdatei hochladen (Content-Type application/octet-stream). Merker „token“, 15 min gültig.",
         ["token", "expires_in"])
endpoint("POST", "/move/open", "/api/move/open", "session",
         "Hochgeladene Datei prüfen. Body: {\"token\": …, \"password\": …}. Liefert die Vorschau, ändert nichts.",
         ["token", "expires_in", "preview"])
endpoint("POST", "/move/apply", "/api/move/apply", "session",
         "Umzug übernehmen. Body: {\"token\": …}, mit NTS-Zertifikat zusätzlich \"code\" oder \"without_nts\": true. "
         "Ersetzt alles auf diesem Gerät.", ["ok", "changed", "restart", "notes", "login", "nts"])
endpoint("POST", "/move/nts", "/api/move/nts", "session",
         "NTS-Zertifikat noch einmal übernehmen. Body: {\"code\": …}.", ["ok", "nts"])
endpoint("POST", "/move/cancel", "/api/move/cancel", "session",
         "Hochgeladene Umzugsdatei verwerfen. Body: {\"token\": …}.", ["ok"])
endpoint("POST", "/move/close", "/api/move/close", "session",
         "Hinweis „Umzug fertig“ schließen.", ["ok"])

# --- Öffentlich ---------------------------------------------------------------
endpoint("GET", "/healthz", "/healthz", "public",
         "Lebenszeichen für Docker/Monitoring: läuft chronyd?", ["status", "chrony"])
endpoint("GET", "/readyz", "/readyz", "public",
         "Für keepalived und Load-Balancer: 200 nur, wenn chrony synchron ist, eine Quelle ausgewählt hat "
         "und der größte mögliche Fehler unter ready_max_error_ms liegt, sonst 503. Enthält nur Wahrheitswerte.",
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
    /api/apikeys, /api/auth oder /api/move beginnen, sind immer „session“ – auch künftige.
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
    if any(legacy == p or legacy.startswith(p + "/") for p in ("/api/apikeys", "/api/auth", "/api/move")):
        return "session"
    return "read" if method == "GET" else "admin"


def describe() -> dict:
    """JSON-Beschreibung aller v1-Endpunkte für GET /api/v1."""
    return {
        "version": VERSION,
        "base": PREFIX,
        "auth": {
            "basic": "Benutzer und Passwort des Dashboards (HTTP Basic), darf alles.",
            "bearer": "Header „Authorization: Bearer ntpg_…“ mit einem API-Schlüssel aus "
                      "Einstellungen → Dashboard & Zugang. Recht „read“: nur GET. Recht „admin“: auch "
                      "POST, aber nicht „session“-Endpunkte. Recht „clock“: nur POST /api/v1/clock/signal. "
                      "Recht „summary“: nur GET /api/v1/summary (Status für meine Server). "
                      "Recht „check“: nur GET /api/v1/check (Statusabfrage fürs Monitoring). "
                      "Recht „backup“: nur GET /api/v1/backup und /api/v1/backup/list (Sicherung abholen).",
            "csrf": "Mit API-Schlüssel ist kein X-NTP-GUI-Header nötig. POST braucht "
                    "Content-Type: application/json.",
            "note": "Ohne Passwort ist das Dashboard offen und Schlüssel sind nicht nötig. "
                    "Mit WEB_REQUIRE_AUTH=true ist ohne Zugang alles gesperrt. "
                    "Nach mehreren Fehlversuchen antwortet der Server mit 429 und Retry-After.",
        },
        "stability": "In v1 kommen höchstens neue Felder dazu. Nichts wird "
                     "umbenannt oder entfernt.",
        "errors": {
            "format": "Fehler (Status ab 400) sind JSON mit „error“ (deutscher Klartext) und „code“ (stabil, für "
                      "Skripte), je nach Fall auch „fields“, „scope_required“ oder „retry_after“.",
            "codes": dict(ERROR_CODES),
        },
        "endpoints": [{"method": e["method"], "path": PREFIX + e["path"], "scope": e["scope"],
                       "description": e["description"], "response_keys": list(e["response_keys"]),
                       "query": dict(e["query"])}
                      for e in ENDPOINTS],
    }
