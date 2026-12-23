// Erklärungen zu den Fehlermeldungen (1.14): je Code ein Eintrag mit Ursache und „Was tun?“. Die Meldung im
// Dashboard (ui.js notice) verlinkt hierher; die Codes stehen auch in jeder JSON-Fehlerantwort der API (Feld
// „code“, Liste unter GET /api/v1 → errors). Wird in help.js in HELP übernommen.
export const HELP_FEHLER = {
  err_codes: {
    title: "Fehlermeldungen und Codes",
    text: "Jede Meldung nennt die Ursache und einen Code wie `CHRONY_UNREACHABLE`. **Was tun?** öffnet die "
      + "passende Hilfe. **Details kopieren** kopiert Code, Zeit und Seite, ohne Adressen und Namen; das "
      + "kannst du gefahrlos weitergeben. **Log dieser Minute** zeigt die Logzeilen rund um den Fehler. "
      + "Skripte lesen den Code aus dem Feld `code`.",
  },
  err_chrony_unreachable: {
    title: "Zeitdienst nicht erreichbar (CHRONY_UNREACHABLE)",
    text: "chronyd läuft nicht oder startet gerade neu. **Was tun?** Warte ein paar Sekunden, vor allem nach dem "
      + "Speichern von Einstellungen. Bleibt der Fehler, suche auf der Seite „Diagnose“ im Log nach `[chrony]`; dort "
      + "steht meist der Grund. Sonst starte den Container mit `docker compose restart` neu. Für "
      + "`CHRONY_FAILED` gilt dasselbe.",
  },
  err_chrony_timeout: {
    title: "Zeitdienst zu langsam (CHRONY_TIMEOUT)",
    text: "chronyd hat nicht innerhalb weniger Sekunden geantwortet, meist weil der Rechner kurz überlastet ist. "
      + "**Was tun?** Warte kurz, die Abfrage wiederholt sich von selbst. Kommt der Fehler oft, prüfe die "
      + "Auslastung auf der Seite „Hardware“ und starte den Container neu.",
  },
  err_chrony_unsupported: {
    title: "Befehl unbekannt (CHRONY_UNSUPPORTED)",
    text: "Die laufende Version von chrony ist zu alt für diese Anzeige. **Was tun?** Nutze das aktuelle "
      + "offizielle Image. Die übrigen Anzeigen funktionieren weiter.",
  },
  err_csrf: {
    title: "Anfrage abgelehnt (CSRF)",
    text: "Der Server hat eine Änderung abgelehnt, weil sie nicht erkennbar aus dem Dashboard kam. Das schützt "
      + "vor fremden Webseiten. **Was tun?** Lade die Seite neu und versuche es noch einmal. Ein Reverse Proxy "
      + "muss den Host-Kopf unverändert weitergeben. Skripte brauchen einen API-Schlüssel.",
  },
  err_auth: {
    title: "Anmeldung nötig (AUTH)",
    text: "Benutzer oder Passwort fehlen oder sind falsch, oder der API-Schlüssel ist ungültig. **Was tun?** "
      + "Lade die Seite neu und melde dich an. Prüfe bei Skripten den Schlüssel in den Einstellungen unter "
      + "„Dashboard & Zugang“. Nach mehreren Fehlversuchen musst du kurz warten (`RATE_LIMITED`).",
  },
  err_forbidden_scope: {
    title: "Fehlendes Recht (FORBIDDEN_SCOPE)",
    text: "Der API-Schlüssel darf das nicht. „read“ kann nur lesen; „summary“, „check“, „backup“ und „clock“ "
      + "erlauben nur eine einzige Aufgabe. Das nötige Recht steht im Feld `scope_required`. **Was tun?** Lege "
      + "einen passenden Schlüssel an. Passwort und Schlüssel verwaltest du nur im Browser mit Benutzer und "
      + "Passwort.",
  },
  err_host_not_allowed: {
    title: "Unbekannter Host-Name (HOST_NOT_ALLOWED)",
    text: "Ohne Passwort ist das Dashboard nur unter bekannten oder lokalen Namen erreichbar. **Was tun?** Öffne "
      + "es über die IP-Adresse. Trage den Namen in den Einstellungen unter „Erlaubte Namen“ ein oder setze "
      + "ein Passwort.",
  },
  err_readonly: {
    title: "Nur ansehen (READONLY)",
    text: "Änderungen sind gesperrt, weil `WEB_READONLY=true` gesetzt ist. **Was tun?** Entferne den Eintrag aus "
      + "der Compose-Datei und erstelle den Container neu.",
  },
  err_netguard_blocked: {
    title: "Ziel gesperrt (NETGUARD_BLOCKED)",
    text: "ntp-gui spricht diese Adresse zum Schutz interner Dienste nicht an, zum Beispiel den eigenen Rechner. "
      + "**Was tun?** Trage die Adresse des Dienstes im eigenen Netz ein. Läuft er auf demselben Rechner, "
      + "setze `OUTBOUND_TARGETS=loopback`.",
  },
  err_peer_invalid: {
    title: "Eintrag ungültig (PEER_INVALID)",
    text: "Ein Feld unter „Meine Server“ passt nicht; die Meldung nennt es. **Was tun?** Der Name braucht 1–64 "
      + "Zeichen, die Adresse die Form `http(s)://Host[:Port]`. `http://` geht nur im eigenen Netz. Der "
      + "Schlüssel `ntpg_…` stammt vom anderen Server und hat das Recht „summary“. Nach einer neuen Adresse "
      + "gib ihn erneut ein.",
  },
  err_ping_invalid: {
    title: "Lebenszeichen ungültig (PING_INVALID)",
    text: "Ein Feld unter „Lebenszeichen empfangen“ passt nicht; die Meldung nennt es. **Was tun?** Der Name braucht "
      + "1–64 Zeichen. „Erwartet alle“ geht von 1 Minute bis 35 Tage, „Nachfrist“ von 1 Minute bis 1 Tag. Bei 16 "
      + "Einträgen lösche zuerst einen.",
  },
  err_output: {
    title: "Ausgabe nicht prüfbar (OUTPUT_…)",
    text: "Der eingefügte Text ist leer (`OUTPUT_EMPTY`), kein Text (`OUTPUT_BINARY`) oder von einem unbekannten "
      + "Befehl (`OUTPUT_UNKNOWN`). Gespeichert wurde nichts. **Was tun?** Führe einen der genannten Befehle "
      + "auf dem Gerät aus, etwa `timedatectl timesync-status`. Füge nur dessen Ausgabe ein. Erlaubt sind 32 "
      + "KB.",
  },
  err_validation: {
    title: "Eingabe ungültig (VALIDATION)",
    text: "Ein Wert hat das falsche Format oder liegt außerhalb der Grenzen. Gespeichert wurde nichts; die alten "
      + "Werte gelten weiter. **Was tun?** Korrigiere das markierte Feld und speichere erneut.",
  },
  err_not_found: {
    title: "Nicht vorhanden (NOT_FOUND)",
    text: "Den Eintrag gibt es nicht mehr oder die Adresse ist unbekannt. Vielleicht wurde er in einem anderen "
      + "Tab gelöscht. **Was tun?** Lade die Seite neu.",
  },
  err_conflict: {
    title: "Geht gerade nicht (CONFLICT)",
    text: "Es läuft schon ein Test oder Neustart, oder eine Vorschau ist veraltet. **Was tun?** Warte kurz, lade "
      + "die Seite neu und versuche es noch einmal.",
  },
  err_rate_limited: {
    title: "Zu viele Anfragen (RATE_LIMITED)",
    text: "Der Server bremst, zum Beispiel nach mehreren falschen Anmeldungen. **Was tun?** Warte die genannte "
      + "Zeit ab und versuche es dann erneut. In der API steht sie im Feld `retry_after`.",
  },
  err_internal: {
    title: "Interner Fehler (INTERNAL)",
    text: "Im Server ist etwas Unerwartetes passiert. **Was tun?** Öffne „Log dieser Minute“; dort steht meist "
      + "der Grund. Bleibt der Fehler, erstelle auf der Seite „Diagnose“ ein Diagnosepaket. Gib es mit den "
      + "kopierten Details weiter. Das gilt auch für `UNAVAILABLE` und `SETTINGS_UNREADABLE`.",
  },
  err_network: {
    title: "Server nicht erreicht (NETWORK, TIMEOUT)",
    text: "Der Browser bekam keine gültige Antwort: Das Netz ist weg oder der Server startet neu. **Was tun?** "
      + "Warte kurz, die Seite fragt von selbst erneut. Bei `UNEXPECTED_RESPONSE` antwortet etwas anderes, "
      + "meist ein Proxy oder eine Anmeldeseite; prüfe dessen Einstellungen.",
  },
};

export const HELP_GROUP_FEHLER = {
  id: "fehlermeldungen",
  title: "Fehlermeldungen",
  keys: [
    "err_codes", "err_chrony_unreachable", "err_chrony_timeout", "err_chrony_unsupported", "err_csrf", "err_auth",
    "err_forbidden_scope", "err_host_not_allowed", "err_readonly", "err_netguard_blocked", "err_peer_invalid", "err_ping_invalid",
    "err_output", "err_validation", "err_not_found", "err_conflict", "err_rate_limited", "err_internal", "err_network",
  ],
};
