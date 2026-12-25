// Erklärungen zur Seite „Benachrichtigungen“. Wird in help.js in HELP übernommen; die Schlüssel
// stehen gesammelt in HELP_GROUP_NOTIFY, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_NOTIFY = {
  notify: {
    title: "Benachrichtigungen",
    text: "ntp-gui schreibt dir, wenn etwas passiert, etwa GPS ausgefallen oder keine Zeitquelle mehr da. Du "
      + "legst fest, **was** an **welchen Kanal** geht. Ohne Kanal wird nichts gesendet. Koordinaten, "
      + "öffentliche IP-Adressen und eigene Hostnamen filtert ntp-gui heraus.",
  },
  notify_channel: {
    title: "Kanal",
    text: "Ein Ziel für Nachrichten mit eigenen Regeln, etwa „Handy“ nur für Kritisches. Möglich sind höchstens "
      + "10. Hängt ein Ziel, laufen die anderen weiter. Anlegen und ändern dürfen nur Admins.",
  },
  notify_types: {
    title: "Kanalarten",
    text: "**ntfy**: Push aufs Handy, am schnellsten eingerichtet. **Gotify**: eigener Push-Server. **Webhook**: "
      + "JSON an eine beliebige Adresse, etwa Home Assistant. **Apprise-API**: Zusatz-Container für "
      + "Telegram, Signal und viele weitere Dienste. **E-Mail**: Text-Mail über deinen Mailserver.",
  },
  notify_email: {
    title: "E-Mail über deinen Mailserver",
    text: "Sendet Text-Mails an höchstens 5 Empfänger, Uhrzeiten in Ortszeit des Servers. Nimm "
      + "**SMTPS** (Port 465) oder **STARTTLS** (Port 587). **Unverschlüsselt** geht es nur im eigenen Netz, "
      + "dann ist auch das Passwort lesbar. Es fehlt in Sicherungen. Auf Wunsch kommt morgens eine "
      + "**Tageszusammenfassung**. Mehr: docs/integrationen/e-mail.md.",
  },
  notify_target: {
    title: "Adresse",
    text: "Hierhin geht die Nachricht, mit `http://` oder `https://`. Das Token gehört ins eigene Feld. "
      + "Weiterleitungen folgt ntp-gui nicht. Wähle bei ntfy.sh ein schwer zu erratendes **Thema**, sonst "
      + "kann jeder mitlesen; **Thema würfeln** erfindet eins. Den eigenen Rechner erreichst du nur mit `OUTBOUND_TARGETS=loopback`.",
  },
  notify_secret: {
    title: "Token",
    text: "Zugangsdaten des Ziels. Du siehst danach nur noch „gesetzt“, leer lassen behält das Token. Änderst du "
      + "Art, Server oder Port, gib es neu ein. So bekommt es kein fremder Server. Ins Internet geht es nur "
      + "über `https://`. Im Protokoll und Diagnosepaket steht es nie.",
  },
  notify_filter: {
    title: "Filter: Stufe und Arten",
    text: "**Stufe**: „nur Kritisch“ meldet Ausfälle, „ab Warnung“ auch Warnungen, „alles ab Info“ sehr viel. "
      + "**Arten**: etwa GPS oder Dienste. Keine markiert heißt **alle**. „Behoben“ kommt immer, wenn das "
      + "Problem vorher gemeldet wurde und „Behoben“ eingeschaltet ist.",
  },
  notify_debounce: {
    title: "Pause für dieselbe Meldung",
    text: "Dieselbe Meldung kommt höchstens einmal in dieser Zeit (Standard 15 min). Wiederholungen werden "
      + "gezählt, 0 schaltet die Pause aus. Besteht das Problem danach noch, kommt eine neue Nachricht. Wird es kritisch, kommt sie "
      + "sofort. Ein kurzer Neustart ändert daran nichts. War ntp-gui etwa einen Tag aus, beginnt alles neu.",
  },
  notify_rate: {
    title: "Höchstens je Stunde",
    text: "Obergrenze für diesen Kanal in 60 Minuten (Standard 30). Kritische Meldungen zählen extra, davon "
      + "gehen bis zu 30 hinaus. Alles darüber wird verworfen und gezählt, ein Hinweis steht im "
      + "Ereignisprotokoll.",
  },
  notify_resolved: {
    title: "„Behoben“ melden",
    text: "Schickt eine zweite Nachricht, wenn ein gemeldetes Problem vorbei ist, mit der Dauer. Beispiel: "
      + "„GPS-Fix wieder da – Dauer 40 min“. Ausschalten, wenn dich nur der Anfang interessiert.",
  },
  notify_enabled: {
    title: "Aktiv",
    text: "Ein ausgeschalteter Kanal behält alle Angaben, bekommt aber keine Nachrichten. Die Testnachricht geht "
      + "trotzdem.",
  },
  notify_status: {
    title: "Zustellstand",
    text: "**zugestellt**: Das Ziel hat die letzte Nachricht angenommen. **Fehler**: Der letzte Versuch ist "
      + "gescheitert, der Grund steht darunter. **noch nichts gesendet**: Bisher gab es kein passendes "
      + "Ereignis. Schick dann eine Testnachricht.",
  },
  notify_error: {
    title: "Letzter Fehler",
    text: "**Ziel nicht erreichbar oder nicht erlaubt**: Prüf Adresse, Port und Dienst. **Name nicht "
      + "auflösbar**: Tippfehler oder DNS. **Zeitüberschreitung**: keine Antwort in 10 s. **HTTP 401/403**: "
      + "falsches Token. **Weiterleitung abgelehnt**: Trag die endgültige Adresse ein, oft fehlt `https://`. "
      + "**TLS-Fehler**: Zertifikat abgelaufen oder selbst signiert.",
  },
  notify_counts: {
    title: "Gesendet, fehlgeschlagen, verworfen",
    text: "Zähler seit dem Anlegen des Kanals. **Fehlgeschlagen** zählt jeden Versuch. **Verworfen** zählt "
      + "Nachrichten, die nie ankamen: nach allen Versuchen, über dem Stundenlimit oder bei voller "
      + "Warteschlange (50 je Kanal).",
  },
  notify_retry: {
    title: "Wiederholung",
    text: "Scheitert eine Nachricht, versucht ntp-gui es nach 30 s, 2 min und 10 min noch einmal. Danach wird "
      + "sie verworfen, und ein Ereignis steht im Protokoll. Darüber kommt keine Benachrichtigung.",
  },
  notify_link: {
    title: "Link zum Dashboard",
    text: "Hängt an jede Nachricht einen Link zur passenden Seite. Dafür trägst du unter **"
      + "Einstellungen → Dashboard & Zugang** die Adresse des Dashboards ein (`NOTIFY_DASHBOARD_URL`). Diese "
      + "Adresse sehen alle Empfänger, sie wird nicht gefiltert.",
  },
  notify_webhook: {
    title: "Webhook: Format und Signatur",
    text: "Sendet JSON per POST mit `title`, `text`, `level` (info/warn/crit), `kind`, `time` (Unix-Zeit) und "
      + "`resolved`. Mit Signatur-Schlüssel kommt der Header `X-NTPGUI-Signature: sha256=<hex>` dazu, "
      + "HMAC-SHA256 über den unveränderten Body. Nachrechnen: `printf '%s' '<body>' | openssl dgst -sha256 "
      + "-hmac geheim`.",
  },
  notify_apprise: {
    title: "Apprise-API als Zusatz-Container",
    text: "Ergänze in der Compose-Datei `apprise: { image: caronc/apprise:latest, restart: unless-stopped }`. "
      + "Speichere in Apprise deine Ziele unter einem Schlüssel, etwa `ntp`. Trag hier die Adresse "
      + "`http://apprise:8000` und diesen Schlüssel ein. Die Zugangsdaten der Dienste bleiben bei Apprise.",
  },
  heartbeat: {
    title: "Lebenszeichen",
    text: "ntp-gui ruft regelmäßig die Adresse deines Wächters auf, etwa **Uptime Kuma** oder **Healthchecks**. "
      + "Bleibt der Aufruf aus, schlägt er Alarm, auch bei Stromausfall. Standard **aus**, einschalten unter "
      + "**Einstellungen → Dashboard & Zugang**. Gesendet werden keine Messwerte und keine Namen. "
      + "Ein Wächter im Internet sieht aber deine öffentliche IP-Adresse.",
  },
  heartbeat_mode: {
    title: "Lebenszeichen: Art und Intervall",
    text: "Bestimmt, wie eine Störung gemeldet wird. **Healthchecks**: `<adresse>/fail`. **Uptime Kuma Push**: "
      + "`status=down`. **nur Lebenszeichen**: Es wird nichts gesendet. Gemeldet wird erst nach 2 Minuten "
      + "Störung. Stell das Intervall (30 bis 3600 s, Standard 60 s) etwas kürzer ein als die Frist im "
      + "Wächter.",
  },
  heartbeat_status: {
    title: "Lebenszeichen: letztes Ergebnis",
    text: "Zeigt, was zuletzt gemeldet wurde und ob es ankam. „Störung erst nach 2 min“ heißt: Es gibt gerade "
      + "eine Störung, die Wartezeit läuft noch. Kommt das Lebenszeichen dreimal nicht an, steht ein "
      + "Ereignis im Protokoll. **Jetzt senden** meldet sofort den echten Zustand, höchstens alle 10 s.",
  },
  pings: {
    title: "Lebenszeichen empfangen",
    text: "Ein eigener Server oder eine Aufgabe, etwa ein Backup, ruft regelmäßig eine geheime Adresse auf. Bleibt der "
      + "Aufruf aus, warnt ntp-gui. So merkst du auch Ausfälle von Geräten, die ntp-gui nicht erreicht. Standard "
      + "**aus**, höchstens 16 Einträge. ntp-gui speichert nicht, von welcher IP-Adresse der Aufruf kam.",
  },
  pings_time: {
    title: "Erwartet alle und Nachfrist",
    text: "**Erwartet alle** ist der Abstand zwischen zwei Aufrufen, 1 Minute bis 35 Tage. Die **Nachfrist** kommt dazu, "
      + "1 Minute bis 1 Tag. Erst danach warnt ntp-gui. Beispiel: Ein Backup läuft täglich und dauert mal länger. "
      + "Dann passen 1 Tag und 30 Minuten.",
  },
  pings_address: {
    title: "Adresse des Lebenszeichens",
    text: "Der Aufruf braucht keine Anmeldung, die Adresse selbst ist das Geheimnis. Sie erscheint nur einmal. "
      + "Mit `/fail` am Ende meldet dein Skript sofort einen Fehler. Ist die Adresse verloren oder bekannt "
      + "geworden, wähle **Neue Adresse erzeugen**. Die alte gilt dann nicht mehr. Ein Reverse Proxy kann sie "
      + "protokollieren.",
  },
  pings_state: {
    title: "Zustände der Lebenszeichen",
    text: "**wartet**: noch kein Aufruf seit dem Anlegen oder dem Neustart des Rechners. **gut**: kam rechtzeitig. "
      + "**fehlt**: Frist und Nachfrist sind vorbei. **meldet Fehler**: Der Absender rief `/fail` auf. **unklar**: Die "
      + "Frist lief ab, während ntp-gui aus war. Je Vorfall kommt eine Meldung. In Meldungen steht nur das Kürzel, "
      + "etwa `h1`.",
  },
};

export const HELP_GROUP_NOTIFY = {
  id: "benachrichtigungen",
  title: "Benachrichtigungen",
  keys: ["notify", "notify_channel", "notify_types", "notify_target", "notify_secret", "notify_filter", "notify_debounce",
    "notify_rate", "notify_resolved", "notify_enabled", "notify_status", "notify_error", "notify_counts", "notify_retry",
    "notify_link", "notify_webhook", "notify_apprise", "notify_email"],
  // Das Lebenszeichen (Texte oben) steht auf der Hilfe-Unterseite „Betrieb und Überwachung“ (help-betrieb.js).
  see: ["heartbeat", "pings", "ops_overview"],
};
