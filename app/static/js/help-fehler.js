// Erklärungen zu den Fehlermeldungen (1.14): je Code ein Eintrag mit Ursache und „Was tun?“. Die Meldung im
// Dashboard (ui.js notice) verlinkt hierher; die Codes stehen auch in jeder JSON-Fehlerantwort der API (Feld
// „code“, Liste unter GET /api/v1 → errors). Wird in help.js in HELP übernommen.
export const HELP_FEHLER = {
  err_codes: {
    title: "Fehlermeldungen und Codes",
    text: "Geht etwas schief, zeigt das Dashboard eine **Meldung**: einen Titel, die Ursache in einem Satz, "
      + "„Was tun?“ (dieser Teil der Hilfe), „Details kopieren“ und „Log dieser Minute“. Der **Code** (z. B. "
      + "`CHRONY_UNREACHABLE`) steht auch in jeder JSON-Fehlerantwort der API im Feld `code` – Skripte können "
      + "sich darauf verlassen, der Text im Feld `error` kann sich ändern. **Details kopieren** legt Code, "
      + "HTTP-Status, Zeit (UTC, auf die Minute), Endpunkt und Seite in die Zwischenablage – ohne Adressen, "
      + "Rechnernamen und Meldungstexte, damit du sie gefahrlos weitergeben kannst. **Log dieser Minute** öffnet "
      + "Diagnose → Log mit den Zeilen von einer Minute davor bis einer danach.",
  },
  err_chrony_unreachable: {
    title: "chronyd nicht erreichbar (CHRONY_UNREACHABLE)",
    text: "Das Dashboard bekommt keine Antwort vom Zeitdienst chronyd – er läuft nicht, startet gerade neu oder "
      + "sein Befehlskanal ist zu. Ohne chronyd fehlen Systemuhr, Quellen und Uhrqualität. **Was tun?** Ein paar "
      + "Sekunden warten (nach dem Speichern von Einstellungen starten die Zeitdienste neu). Bleibt es so: unter "
      + "Diagnose → Log nach Zeilen mit `[chrony]` sehen – meist steht dort, warum chronyd nicht startet (z. B. "
      + "eine abgelehnte Konfiguration). Hilft das nicht, den Container neu starten (`docker compose restart`). "
      + "Code `CHRONY_FAILED`: chronyc ist mit einem anderen Fehler gescheitert – derselbe Weg.",
  },
  err_chrony_timeout: {
    title: "chronyd antwortet zu langsam (CHRONY_TIMEOUT)",
    text: "chronyd hat nicht innerhalb weniger Sekunden geantwortet. Häufig ist der Rechner kurz überlastet "
      + "(Update, Sicherung, viele Clients) oder chronyd hängt. **Was tun?** Einen Moment warten – die Abfrage "
      + "wiederholt sich von selbst. Tritt es oft auf: unter Hardware die Auslastung ansehen und im Log nach "
      + "`[chrony]` suchen; ein Neustart des Containers löst einen hängenden chronyd.",
  },
  err_chrony_unsupported: {
    title: "chronyd kennt den Befehl nicht (CHRONY_UNSUPPORTED)",
    text: "Die laufende chronyd-Version kennt eine Abfrage nicht, die diese Anzeige braucht – etwa bei einem "
      + "eigenen Image mit älterem chrony. **Was tun?** Das offizielle Image verwenden bzw. aktualisieren; die "
      + "übrigen Anzeigen funktionieren weiter.",
  },
  err_csrf: {
    title: "Anfrage abgelehnt (CSRF)",
    text: "Der Server hat eine ändernde Anfrage abgelehnt, weil sie nicht aus dem Dashboard selbst kam – es fehlte "
      + "der Kopf `X-NTP-GUI`, der Inhalt war kein JSON oder die Herkunft (Origin) passte nicht zum Host. Das "
      + "schützt davor, dass eine fremde Seite in deinem Namen etwas speichert. **Was tun?** Die Seite neu laden "
      + "und es noch einmal versuchen. Steht ein Reverse-Proxy davor, muss er den Host-Kopf unverändert "
      + "weitergeben. Skripte nehmen einen API-Schlüssel – dann ist der Kopf nicht nötig.",
  },
  err_auth: {
    title: "Anmeldung nötig oder falsch (AUTH)",
    text: "Benutzer/Passwort fehlen oder stimmen nicht, der API-Schlüssel ist ungültig bzw. widerrufen, oder beim "
      + "Ändern des Passworts stimmte das bisherige nicht. **Was tun?** Neu anmelden (Seite neu laden). Bei einem "
      + "Skript den Schlüssel unter System → Einstellungen → Dashboard & Zugang prüfen. Nach mehreren "
      + "Fehlversuchen bremst der Server kurz (Code `RATE_LIMITED`).",
  },
  err_forbidden_scope: {
    title: "Fehlendes Recht (FORBIDDEN_SCOPE)",
    text: "Der API-Schlüssel darf das nicht: „read“ nur lesen, „summary“ nur den Kurzzustand, „check“ nur den "
      + "Prüf-Endpunkt fürs Monitoring, „backup“ nur die Sicherung abholen (Download und Liste), „clock“ nur das On-Air-Signal; Zugang und Schlüssel verwalten geht nur mit Benutzer und Passwort. Das Feld "
      + "`scope_required` nennt das nötige Recht. **Was tun?** Einen Schlüssel mit passendem Recht anlegen oder im "
      + "Browser mit Benutzer und Passwort arbeiten.",
  },
  err_host_not_allowed: {
    title: "Unbekannter Host-Name (HOST_NOT_ALLOWED)",
    text: "Ohne Passwort beantwortet das Dashboard nur bekannte oder lokale Namen (Schutz vor DNS-Rebinding). "
      + "**Was tun?** Den Namen unter System → Einstellungen → Dashboard & Zugang → „Erlaubte Namen“ eintragen "
      + "(oder `WEB_ALLOWED_HOSTS`) oder ein Passwort setzen.",
  },
  err_readonly: {
    title: "Nur ansehen (READONLY)",
    text: "`WEB_READONLY=true` ist gesetzt – Änderungen sind gesperrt. **Was tun?** In der Compose-Datei "
      + "`WEB_READONLY` entfernen und den Container neu erstellen, wenn hier gespeichert werden soll.",
  },
  err_netguard_blocked: {
    title: "Ziel gesperrt (NETGUARD_BLOCKED)",
    text: "Die Adresse zeigt auf ein Ziel, das ntp-gui von sich aus nie anspricht: Link-local, den Metadaten-Dienst "
      + "von Cloud-Servern oder – ohne `OUTBOUND_TARGETS=loopback` – den eigenen Rechner. So kann eine "
      + "eingetragene Adresse nicht für Zugriffe auf interne Dienste missbraucht werden. **Was tun?** Die Adresse "
      + "der anderen Instanz bzw. des Dienstes im eigenen Netz eintragen; für einen Dienst auf demselben Rechner "
      + "`OUTBOUND_TARGETS=loopback` setzen.",
  },
  err_peer_invalid: {
    title: "Eintrag ungültig (PEER_INVALID)",
    text: "Name, Adresse, Schlüssel oder Toleranz einer eigenen Instanz passen nicht: Name 1–64 Zeichen, Adresse "
      + "`http(s)://Host[:Port]` ohne Zugangsdaten, `?` und `#` (http:// nur im eigenen Netz), Schlüssel "
      + "`ntpg_…` mit Recht „summary“ von der anderen Instanz. Hat sich das Ziel geändert, muss der Schlüssel neu "
      + "eingegeben werden. **Was tun?** Die Ursache in der Meldung nennt das Feld – korrigieren und erneut speichern.",
  },
  err_output: {
    title: "Ausgabe nicht prüfbar (OUTPUT_EMPTY, OUTPUT_BINARY, OUTPUT_UNKNOWN)",
    text: "„Ausgabe vom Gerät prüfen“ konnte den eingefügten Text nicht auswerten: Er ist **leer**, sieht nach "
      + "**Binärdaten** aus oder gehört zu **keinem unterstützten Befehl**. Zu groß (über 32 KB) meldet die Prüfung "
      + "als TOO_LARGE. Gespeichert wird in keinem Fall etwas. **Was tun?** Einen der genannten Befehle auf dem "
      + "Gerät ausführen (z. B. `w32tm /query /status /verbose`, `timedatectl timesync-status`, `chronyc -n sources`) "
      + "und nur dessen Ausgabe als Text einfügen.",
  },
  err_validation: {
    title: "Eingabe ungültig (VALIDATION)",
    text: "Ein Wert liegt außerhalb des erlaubten Bereichs oder hat das falsche Format; bei den Einstellungen "
      + "steht der Grund direkt am Feld. Nichts wurde gespeichert, die bisherigen Werte gelten weiter. **Was tun?** "
      + "Den markierten Wert korrigieren und erneut speichern. Mit „Vorschau“ siehst du vorher, was sich ändert.",
  },
  err_not_found: {
    title: "Nicht (mehr) vorhanden (NOT_FOUND)",
    text: "Den Eintrag gibt es nicht mehr (z. B. in einem zweiten Tab gelöscht) oder der Pfad ist unbekannt. "
      + "**Was tun?** Die Seite neu laden.",
  },
  err_conflict: {
    title: "Geht gerade nicht (CONFLICT)",
    text: "Die Aktion passt nicht zum aktuellen Zustand – ein Test läuft schon, eine Vorschau ist veraltet oder ein "
      + "Neustart läuft. **Was tun?** Kurz warten, die Seite neu laden und es erneut versuchen.",
  },
  err_rate_limited: {
    title: "Zu viele Anfragen (RATE_LIMITED)",
    text: "Der Server bremst, z. B. nach mehreren falschen Anmeldungen oder zu vielen Tests in kurzer Zeit. "
      + "**Was tun?** Die genannte Zeit abwarten (`retry_after`), dann erneut versuchen.",
  },
  err_internal: {
    title: "Interner Fehler (INTERNAL)",
    text: "Im Server ist etwas Unerwartetes passiert; der Klartext steht nur im Log, nicht in der Antwort. Auch "
      + "`UNAVAILABLE` (gerade nicht verfügbar) und `SETTINGS_UNREADABLE` landen hier. **Was tun?** „Log dieser "
      + "Minute“ öffnen – dort steht die Zeile `[web] Fehler INTERNAL (HTTP 500) bei …` und darüber meist der Grund. Bleibt es, ein Diagnosepaket erstellen "
      + "(Diagnose) und mit den kopierten Details weitergeben.",
  },
  err_network: {
    title: "Server nicht erreicht (NETWORK, TIMEOUT)",
    text: "Der Browser hat keine (gültige) Antwort bekommen: Netz weg, Server startet neu, Zeitüberschreitung "
      + "(`TIMEOUT`) oder ein Proxy bzw. eine Anmeldeseite liefert etwas anderes als JSON (`UNEXPECTED_RESPONSE`). "
      + "**Was tun?** Einen Moment warten – die Seite fragt von selbst erneut. Hinter einem Proxy dessen "
      + "Einstellungen prüfen.",
  },
};

export const HELP_GROUP_FEHLER = {
  id: "fehlermeldungen",
  title: "Fehlermeldungen",
  keys: [
    "err_codes", "err_chrony_unreachable", "err_chrony_timeout", "err_chrony_unsupported", "err_csrf", "err_auth",
    "err_forbidden_scope", "err_host_not_allowed", "err_readonly", "err_netguard_blocked", "err_peer_invalid",
    "err_output", "err_validation", "err_not_found", "err_conflict", "err_rate_limited", "err_internal", "err_network",
  ],
};
