// Erklärungen zu API-Schlüsseln, der versionierten API, der Instanz-Kennung und den
// Update-Hinweisen der Einstellungen. Wird in help.js in HELP übernommen; die Schlüssel
// stehen gesammelt in HELP_GROUP_API, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_API = {
  api_keys: {
    title: "API-Schlüssel",
    text: "Ein Schlüssel für Skripte und Programme wie Home Assistant, Prometheus oder ein eigenes "
      + "Monitoring – damit die nicht dein Dashboard-Passwort kennen müssen. Mitschicken als Header "
      + "`Authorization: Bearer ntpg_…`. Jeder Schlüssel hat einen Namen, damit du später weißt, wer ihn "
      + "benutzt, und lässt sich einzeln widerrufen, ohne dass sich für die anderen etwas ändert. "
      + "Gespeichert wird nur ein Hash (wie beim Passwort) – den Schlüssel selbst siehst du **genau einmal**, "
      + "direkt nach dem Anlegen. Solange kein Passwort gesetzt ist, ist das Dashboard ohnehin offen; "
      + "Schlüssel werden erst mit Passwort wirklich gebraucht. "
      + "Widerrufen (und ein neues Passwort) wirkt sofort, die alten Hashes stehen aber noch in den Ordnern "
      + "`vor-update-…` der Sicherung vor einem Update, bis neuere sie verdrängen – siehe „Sicherung vor einem Update“.",
  },
  api_key_scope: {
    title: "Recht eines Schlüssels",
    text: "**nur lesen**: alle Werte abfragen (GET auf `/api/v1/…` und `/metrics`), aber nichts ändern – "
      + "das reicht für Monitoring und Diagramme. **lesen und verwalten**: zusätzlich Einstellungen ändern "
      + "und die Zeitdienste neu starten. **nur On-Air-Signal der Uhr**: darf allein das On-Air/REC-Signal der "
      + "Vollbild-Uhr setzen (`POST /api/v1/clock/signal`) – für Stream Deck oder Bitfocus Companion. Dieser Schlüssel "
      + "liest nichts und ändert sonst nichts. **nur Kurzzustand (eigene Instanzen)**: für eigene andere Instanzen, darf allein "
      + "`GET /api/v1/summary` lesen – gedacht für den Verbund deiner eigenen Instanzen, siehe „Kurzzustand für eigene "
      + "Instanzen“. **nur Prüf-Endpunkt (Monitoring)**: darf allein `GET /api/v1/check` lesen – für Nagios, Icinga, "
      + "Checkmk, Zabbix oder Uptime Kuma, siehe „Prüf-Endpunkt fürs Monitoring“. **nur Sicherung abholen**: darf allein "
      + "die Sicherung herunterladen und die gespeicherten Sicherungen auflisten, siehe „Sicherung abholen lassen“. "
      + "Gib einem Programm nur so viel Recht, wie es braucht: Gerät ein "
      + "Lese-Schlüssel in falsche Hände, kann damit niemand deine Zeitversorgung verstellen. Passwort und "
      + "Schlüssel selbst lassen sich mit **keinem** Schlüssel verwalten, nur mit Benutzer und Passwort – so "
      + "reicht Widerrufen, um einen entwendeten Schlüssel loszuwerden.",
  },
  api_key_token: {
    title: "Neuer Schlüssel",
    text: "Kopiere ihn jetzt in dein Programm oder einen Passwort-Manager. ntp-gui speichert ihn nicht im "
      + "Klartext und kann ihn dir später nicht noch einmal zeigen. Verloren? Einfach widerrufen und einen "
      + "neuen anlegen.",
  },
  api_key_used: {
    title: "Zuletzt benutzt",
    text: "Wann der Schlüssel zuletzt erfolgreich verwendet wurde (auf etwa eine Minute genau – öfter wird "
      + "nicht gespeichert, um die SD-Karte zu schonen). Ein Schlüssel, der seit Monaten nicht benutzt "
      + "wurde, gehört wahrscheinlich zu einem Programm, das es nicht mehr gibt: widerrufen.",
  },
  api_v1: {
    title: "Versionierte API (/api/v1)",
    text: "Für Skripte gibt es eine stabile Schnittstelle unter `/api/v1`. Was dort steht, ändert sich innerhalb "
      + "von v1 nur so, dass bestehende Skripte weiterlaufen: Es kommen höchstens neue Felder hinzu, nichts "
      + "wird umbenannt oder entfernt. `GET /api/v1` beschreibt alle Endpunkte mit dem nötigen Recht.",
  },
  federation_summary: {
    title: "Kurzzustand für eigene Instanzen (/api/v1/summary)",
    text: "Betreibst du mehrere Instanzen, kann jede die anderen abfragen – selbst eingerichtet, Instanz zu Instanz, "
      + "ohne zentralen Dienst und ohne automatische Suche. Dafür legst du auf der abgefragten Instanz einen Schlüssel "
      + "mit Recht **nur Kurzzustand** an. Er liest ausschließlich `GET /api/v1/summary`; jede andere Seite antwortet "
      + "mit 403. Die Antwort hat feste Felder: `schema_version`, `verdict` (good, warn, crit), `state` (zusätzlich "
      + "syncing, island, down und unknown – Hinweise nicht ermittelbar, dann nie good), `hints` (Zahl der "
      + "Warnungen und Störungen, null = nicht ermittelbar), `stratum`, `offset_s` und `error_bound_s` "
      + "(Sekunden), `reference` (GPS, PPS, PTP, NTP, DCF77, REFCLOCK, LOCAL – nie Namen oder Adressen der Quellen), "
      + "`gps_fix` und `holdover` (true/false, null = unbekannt bzw. GPS nicht genutzt), `version` und `generated` "
      + "(Unix-Zeit). **Nie** dabei: Client-Adressen, Position, Satellitenwerte, Einstellungen. Den Titel des "
      + "Dashboards (`title`) gibt die Antwort nur mit, wenn du **Titel im Verbund zeigen** einschaltest – Standard "
      + "aus, weil ein Titel oft einen Raum oder Ort beschreibt. Enthält er Adressen, Koordinaten, Hostnamen, URLs "
      + "oder eine Straße mit Hausnummer, bleibt er auch dann weg. Lese-Schlüssel und Anmeldung dürfen den Kurzzustand "
      + "ebenfalls lesen.",
  },
  monitoring_check: {
    title: "Prüf-Endpunkt fürs Monitoring (/api/v1/check)",
    text: "Dein vorhandenes Monitoring fragt ntp-gui ab wie ein Nagios-Plugin – ohne Agent und ohne zusätzliche "
      + "Software. Lege dafür einen Schlüssel mit Recht **nur Prüf-Endpunkt (Monitoring)** an. Er liest ausschließlich "
      + "`GET /api/v1/check`; jede andere Seite antwortet mit 403 (auch `/api/v1/summary` – und ein Kurzzustand-Schlüssel "
      + "darf umgekehrt den Prüf-Endpunkt nicht). Die Antwort ist eine Zeile Text: `OK`, `WARNING`, `CRITICAL` oder "
      + "`UNKNOWN`, ein Kurztext und hinter `|` die Leistungsdaten `offset`, `error_bound`, `stratum` und `hints`. Mit "
      + "`?format=json` kommt dasselbe als JSON mit `status` 0 bis 3. Das Urteil ist dasselbe wie die Ampel der Übersicht; "
      + "UNKNOWN heißt, die Hinweise ließen sich nicht ermitteln. Die Schwellen in den Leistungsdaten folgen der "
      + "**Bereitschaft (/readyz): Fehlergrenze** (Warnung ab der Grenze, kritisch ab dem Zehnfachen). Keine "
      + "Adressen, keine Namen von Quellen, keine Position. Vorlagen für Zabbix, Checkmk, Icinga/Nagios und Uptime Kuma "
      + "stehen in `docs/integrationen/monitoring.md`.",
  },
  backup_pickup: {
    title: "Sicherung abholen lassen (/api/v1/backup)",
    text: "Dein NAS, restic, rclone oder ein systemd-Timer holt die Sicherung regelmäßig ab – ohne Software auf "
      + "ntp-gui. Lege dafür einen Schlüssel mit Recht **nur Sicherung abholen** an. Er darf ausschließlich "
      + "`GET /api/v1/backup` (neue Sicherung als .tar.gz, mit `?name=` eine gespeicherte) und "
      + "`GET /api/v1/backup/list`; Zurückspielen, Löschen, Einstellungen und alle anderen Seiten antworten mit 403. "
      + "Je Schlüssel geht höchstens eine Abholung pro Minute (sonst 429 mit `Retry-After`), und jede Abholung "
      + "steht als Info im Ereignisprotokoll – mit der Kennung des Schlüssels aus der Schlüsselliste, ohne Geheimnis und ohne "
      + "Benachrichtigung. Die Sicherung enthält **keine** Passwörter, Tokens, API-Schlüssel oder die Position, "
      + "aber Einstellungen, Verlauf, Ereignisse und die Clients mit Adressen, Namen und Notizen – sie bleibt vertraulich. Verwende den Schlüssel "
      + "darum nur über HTTPS oder im eigenen Netz und leg ihn beim Ziel in eine Datei, nicht in die Kommandozeile. "
      + "Rezepte stehen in `docs/integrationen/sicherung-abholen.md`.",
  },
  instance_id: {
    title: "Instanz-Kennung",
    text: "Eine zufällige Kennung dieser Installation. Sie ist bewusst **nicht** aus der Hardware abgeleitet "
      + "(keine MAC-Adresse, keine Seriennummer) und verrät deshalb nichts über dein Gerät oder deinen Ort. "
      + "Sie verlässt die Instanz nie von selbst. „Neu erzeugen“ zieht eine neue – danach lässt sich nichts, "
      + "was du künftig freiwillig teilst, mit früher Geteiltem verknüpfen.",
  },
  metrics_privacy: {
    title: "Prometheus-Metriken (/metrics)",
    text: "`/metrics` liefert Messwerte für Prometheus und Grafana – mit einem **nur lesen**-Schlüssel, sobald ein "
      + "Passwort gesetzt ist. Zu Clients, Benachrichtigungen, nächtlicher Sicherung, Ereignissen, Holdover-Test, "
      + "GPS-Automatik und Zeitwächter-Ping stehen dort nur **Summen und feste Werte**: keine Client-Adressen, keine "
      + "Gerätenamen, keine Kanal-Adressen, keine Satellitenzahlen, HDOP nur als Stufe und von der Signalstärke nur "
      + "der stärkste Wert. Frei vergebene Texte sind die Namen bzw. Adressen deiner **Zeitquellen** (Label `source`) "
      + "und – nur wenn du **Gruppennamen in /metrics** einschaltest – die Namen deiner Client-Gruppen. Standard ist "
      + "aus: Prometheus sieht dann nur die Kennung (z. B. `g3`), denn Gruppennamen beschreiben oft Räume oder Orte. "
      + "Wirkt ohne Neustart.",
  },
  settings_notes: {
    title: "Was sich beim Update geändert hat",
    text: "Neue Versionen von ntp-gui bringen deine gespeicherten Einstellungen beim ersten Start automatisch "
      + "auf den neuen Stand. Musste dabei ein Wert geändert oder entfernt werden, steht hier, welcher und "
      + "**warum** – damit nichts stillschweigend anders ist als vorher. „Gelesen“ blendet die Hinweise aus.",
  },
};

export const HELP_GROUP_API = {
  id: "api",
  title: "API, Schlüssel und Updates",
  keys: ["api_keys", "api_key_scope", "api_key_token", "api_key_used", "api_v1", "federation_summary", "monitoring_check", "backup_pickup", "instance_id", "metrics_privacy", "settings_notes"],
};
