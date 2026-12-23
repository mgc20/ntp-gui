// Erklärungen zur Seite „Diagnose“: Log, Ereignisse, Diagnosepaket, Aufzeichnung.
// Wird in help.js in HELP übernommen; die Schlüssel stehen gesammelt in
// HELP_GROUP_DIAGNOSE, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_DIAGNOSE = {
  diag_page: {
    title: "Diagnose",
    text: "Log, Ereignisse und **Diagnosepaket** für die Fehlersuche. Das Paket kannst du jemandem geben, der "
      + "dir hilft. Nichts davon wird von selbst verschickt.",
  },
  diag_log: {
    title: "Log",
    text: "Die Meldungen aller Dienste, wie bei `docker logs`. Das Kürzel in Klammern nennt den Absender: "
      + "`[chrony]`, `[gps]`, `[ptp]`, `[main]` (Container) oder `[web]` (Dashboard). Nach einem Neustart des "
      + "Containers beginnt das Log neu. Kommst du über „Log dieser Minute“, siehst du nur die Zeilen rund um "
      + "den Fehler; ✕ hebt das auf.",
  },
  diag_log_filter: {
    title: "Log filtern",
    text: "Zeigt nur Zeilen mit diesem Text, zum Beispiel `gpsd`, `Neustart` oder `ttyACM0`. Groß- und "
      + "Kleinschreibung sind egal.",
  },
  diag_log_problems: {
    title: "Nur Warnungen und Fehler",
    text: "Blendet normale Meldungen aus. ntp-gui erkennt Warnungen und Fehler nur an Stichwörtern. Schau im "
      + "Zweifel ins ganze Log.",
  },
  diag_log_auto: {
    title: "Automatisch aktualisieren",
    text: "Lädt das Log alle 5 Sekunden neu. Schalte es aus, wenn du ältere Zeilen in Ruhe lesen willst.",
  },
  diag_log_level: {
    title: "Farben im Log",
    text: "**Rot**: Fehler, etwa ein ausgefallener Dienst. **Gelb**: Warnung, etwa ein fehlendes Gerät. **Ohne "
      + "Farbe**: normaler Betrieb.",
  },
  diag_events: {
    title: "Ereignisse",
    text: "Die wichtigen Momente im Betrieb: Neustarts, Quellenwechsel, GPS-Ausfälle oder geänderte "
      + "Einstellungen. So siehst du, **wann** ein Problem anfing. Sie bleiben auch nach einem Neustart "
      + "gespeichert.",
  },
  diag_event_kind: {
    title: "Art des Ereignisses",
    text: "Zeigt nur Ereignisse einer Art. **Dienst**: Neustart oder Ausfall. **Neuladen**: Einstellungen "
      + "übernommen oder Gerät eingesteckt. **Quelle**: andere Zeitquelle gewählt. **GPS**: Empfang oder "
      + "Gerät. **Zertifikat**: NTS. Angelegte und widerrufene API-Schlüssel stehen unter **Einstellungen**.",
  },
  diag_event_level: {
    title: "Stufe",
    text: "**Info**: normaler Vorgang. **Warnung**: Etwas läuft schlechter als möglich, etwa ohne GPS-Fix. "
      + "**Kritisch**: Der Zeitdienst ist betroffen. „ab Warnung“ zeigt die letzten beiden Stufen.",
  },
  diag_bundle: {
    title: "Diagnosepaket",
    text: "Ein Archiv (`.tar.gz`) mit allem für die Fehlersuche: Version, Konfiguration, Status, Ereignisse, Log "
      + "und Einstellungen, alles gefiltert. `MANIFEST.txt` erklärt den Inhalt und was entfernt wurde. Das "
      + "Paket wird **nur heruntergeladen**, nie hochgeladen.",
  },
  diag_privacy: {
    title: "Datenschutzfilter",
    text: "Entfernt alles, was **Standort** oder **Geräte** verrät: Koordinaten, Satellitenwinkel, "
      + "Seriennummern, MAC-Adressen, öffentliche IP-Adressen, eigene Domains, Zeitzone und Passwörter. Findet "
      + "die Schlussprüfung noch etwas davon, bricht der Export ab.",
  },
  diag_include_clients: {
    title: "Client-Liste einschließen",
    text: "Nützlich, wenn einzelne Geräte keine Zeit bekommen. Statt Adressen stehen Platzhalter wie `client-01` "
      + "im Paket, dazu Paketzahlen und Abfrageintervalle. Ohne diesen Schalter enthält es nur die Zahl der "
      + "Clients.",
  },
  diag_include_recording: {
    title: "Aufzeichnung einschließen",
    text: "Fügt die letzte Aufzeichnung gefiltert hinzu. Damit lässt sich dein Problem auf einem anderen Rechner "
      + "nachstellen.",
  },
  diag_preview: {
    title: "Vorschau",
    text: "Zeigt **genau**, was im Paket steht, schon gefiltert. Sieh es dir an, bevor du das Paket weitergibst.",
  },
  diag_removed: {
    title: "Entfernt oder ersetzt",
    text: "Was der Filter in diesem Paket gefunden hat, mit Anzahl und Grund. Ersetzte Werte erkennst du an "
      + "Platzhaltern wie `<öffentliche-IP>` oder `<hostname-1>`.",
  },
  diag_pseudonyms: {
    title: "Platzhalter",
    text: "Ersetzen private Adressen und eigene Namen, zum Beispiel `client-01`. Innerhalb eines Pakets steht "
      + "derselbe Platzhalter immer für dasselbe Gerät. Zurückrechnen lässt er sich nicht; das nächste Paket "
      + "vergibt neue.",
  },
  diag_sections: {
    title: "Abschnitte",
    text: "Jeder Abschnitt wird eine eigene Datei im Paket. Sehr lange Abschnitte werden vorn gekürzt; das Ende "
      + "bleibt.",
  },
  diag_download: {
    title: "Herunterladen",
    text: "Speichert genau das Paket aus der Vorschau in deinem Browser. Ist sie älter als 10 Minuten oder passt "
      + "nicht mehr, erstellt ntp-gui zuerst eine neue. Die Datei wird nirgendwohin geschickt; du kannst sie "
      + "an ein GitHub-Issue anhängen.",
  },
  diag_recording: {
    title: "Aufzeichnung",
    text: "Speichert für einige Minuten, was ntp-gui von Zeitdienst, GPS, PTP und Netzwerkkarte liest. "
      + "Entwickler können dein Problem damit ohne deine Hardware nachstellen. Die Datei bleibt auf dem "
      + "Server, bis du sie gefiltert ins Diagnosepaket aufnimmst.",
  },
  diag_recording_duration: {
    title: "Dauer",
    text: "1 bis 60 Minuten; meist reichen 5. Tritt ein Fehler selten auf, zeichne so lange auf, bis er einmal "
      + "vorkam.",
  },
  diag_recording_status: {
    title: "Zustand der Aufzeichnung",
    text: "Zeigt, ob und bis wann eine Aufzeichnung läuft. Die Datei bleibt bis zur nächsten Aufzeichnung oder "
      + "zum Neustart des Containers.",
  },
  diag_recording_entries: {
    title: "Einträge",
    text: "Zahl der bisher aufgezeichneten Antworten.",
  },
  diag_recording_size: {
    title: "Größe",
    text: "Größe der Aufzeichnung auf dem Server, vor dem Filtern.",
  },
  diag_no_upload: {
    title: "Nichts wird hochgeladen",
    text: "Log, Diagnosepaket und Aufzeichnung bleiben auf dem Server. Sie verlassen ihn nur, wenn du auf "
      + "„Herunterladen“ klickst.",
  },
};

export const HELP_GROUP_DIAGNOSE = {
  id: "diagnose",
  title: "Diagnose",
  keys: [
    "diag_page", "diag_log", "diag_log_filter", "diag_log_problems", "diag_log_auto", "diag_log_level",
    "diag_events", "diag_event_kind", "diag_event_level", "diag_bundle", "diag_privacy",
    "diag_include_clients", "diag_include_recording", "diag_preview", "diag_removed", "diag_pseudonyms",
    "diag_sections", "diag_download", "diag_recording", "diag_recording_duration", "diag_recording_status",
    "diag_recording_entries", "diag_recording_size", "diag_no_upload",
  ],
};
