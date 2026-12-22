// Erklärungen zu „Sichern und wiederherstellen“ (System → Einstellungen → Sichern, 1.6). Wird in help.js in HELP
// übernommen; die Schlüssel stehen gesammelt in HELP_GROUP_BACKUP, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_BACKUP = {
  backup: {
    title: "Sichern und wiederherstellen",
    text: "Eine Datei zum Herunterladen mit Einstellungen, Verlauf, Ereignissen, Geräten, Kalibrierung und "
      + "Benachrichtigungskanälen. Damit ziehst du auf eine neue SD-Karte oder einen neuen Container um. "
      + "**Nicht enthalten** sind GPS-Position, Passwort, API-Schlüssel, Tokens sowie NTS-Schlüssel und "
      + "-Zertifikate. ntp-gui lädt die Datei nirgendwohin hoch.",
  },
  backup_privacy: {
    title: "Wer die Datei sehen darf",
    text: "Die Sicherung enthält IP- und MAC-Adressen, Namen und Notizen zu Geräten in deinem Netz sowie "
      + "Servernamen. **Teile sie nicht öffentlich**, auch nicht in einem Forum oder Issue. Für Fehlerberichte "
      + "gibt es das gefilterte **Diagnosepaket** auf der Seite „Diagnose“.",
  },
  backup_contents: {
    title: "Was gesichert wird",
    text: "Verlauf, Ereignisse, Geräte mit Namen und Notizen, Gruppen, Regeln und Benachrichtigungskanäle ohne "
      + "Token, dazu Einstellungen und Kalibrierung. ntp-gui sichert nur ausdrücklich freigegebene Daten. "
      + "Gelöschte Werte stehen nicht in der Datei.",
  },
  backup_excluded: {
    title: "Was nie gesichert wird",
    text: "**Position**: GPS-Koordinaten, Höhe und Satellitenwinkel; Koordinaten in Namen und Notizen werden "
      + "ersetzt. **Geheimnisse**: Passwort, API-Schlüssel, Tokens, ntfy-Themen, geheime Webhook-Adressen, "
      + "DNS-Server mit möglicher Konto-Kennung sowie NTS-Schlüssel und -Zertifikate. Die Datei ist nicht "
      + "verschlüsselt. Gib Geheimnisse nach dem Wiederherstellen neu ein; die Vorschau listet sie auf.",
  },
  backup_restore: {
    title: "Wiederherstellen",
    text: "Wähle eine Datei, prüfe die **Vorschau** und klicke auf **Übernehmen**. Der Inhalt **ersetzt** den "
      + "jetzigen Stand; vorher legt ntp-gui automatisch eine Sicherung an. Passwort und API-Schlüssel "
      + "bleiben. Schlägt etwas fehl, bleibt alles wie zuvor. Die Zeitdienste starten nur bei Bedarf neu. "
      + "Möglich sind höchstens 200 MiB und keine Datei aus einer neueren ntp-gui-Version.",
  },
  backup_created: {
    title: "Sicherung vom",
    text: "Zeitpunkt der Sicherung und die ntp-gui-Version, die sie erstellt hat.",
  },
  backup_history: {
    title: "Verlauf in der Sicherung",
    text: "Zeitraum und Zahl der gesicherten Messpunkte. Beim Übernehmen ersetzen sie den Verlauf bis zum "
      + "Zeitpunkt der Sicherung. Neuere Messpunkte auf diesem Server bleiben erhalten. "
      + "Enthält die Sicherung keine Tage für den Jahreskalender, bleibt der vorhandene stehen.",
  },
  backup_devices: {
    title: "Geräte in der Sicherung",
    text: "Zahl der Clients, die nach der Zeit gefragt haben, und wie viele davon einen eigenen Namen haben.",
  },
  backup_groups: {
    title: "Gruppen und Regeln",
    text: "Deine Client-Gruppen und die Regeln je Gerät, etwa stumm oder eigene Schwellen. Ungültige Einträge "
      + "werden beim Übernehmen weggelassen.",
  },
  backup_events: {
    title: "Ereignisse in der Sicherung",
    text: "Einträge des Ereignisprotokolls, ohne Positions- und Satellitendaten. Übernommene Ereignisse lösen "
      + "keine Benachrichtigungen aus.",
  },
  backup_calibration: {
    title: "Kalibrierung in der Sicherung",
    text: "Letzte Änderung der GPS-Kalibrierung und der gespeicherte Offset. Auch der Messstand ist gesichert, "
      + "die Messung beginnt also nicht von vorn. Ungültige Einträge werden verworfen und hier genannt.",
  },
  backup_channels: {
    title: "Benachrichtigungskanäle",
    text: "Kanäle ohne Token und geheime Adressteile. Ist ein Kanal hier schon mit gleichem Server vorhanden, "
      + "behält er seinen Token. **Alle anderen kommen ausgeschaltet**: Prüfe Ziel und Token unter System → "
      + "Benachrichtigungen und schalte sie ein. **Vorsicht:** Kanäle, die nicht in der Sicherung stehen, "
      + "werden samt Token gelöscht oder ersetzt. Die Vorschau zeigt, welche das sind.",
  },
  backup_settings: {
    title: "Einstellungen in der Sicherung",
    text: "Die im Dashboard gespeicherten Werte. Sie ersetzen die jetzigen. Betrifft das Zeitquellen, GPS, PTP "
      + "oder Netz, starten die Zeitdienste kurz neu. Ungültige Werte werden übersprungen und hier genannt.",
  },
  backup_reenter: {
    title: "Bitte neu eingeben",
    text: "Das steht aus Sicherheitsgründen nicht in der Sicherung: Tokens, geheime Adressen, eigene DNS-Server "
      + "mit Verschlüsselung, feste DNS-Adressen und die Einträge unter **System → Meine Server**. Was hier "
      + "schon eingetragen ist, bleibt erhalten.",
  },
  backup_security: {
    title: "Sicherheitsrelevante Einstellungen",
    text: "Diese Änderungen betreffen den Zugang, senden Daten nach außen oder bestimmen die verteilte Zeit. Du "
      + "siehst jeweils den alten und neuen Wert. Stammt die Datei nicht sicher von dir, **übernimm sie "
      + "nicht**.",
  },
  backup_changes: {
    title: "Weitere Änderungen",
    text: "Alle übrigen Einstellungen, die sich beim Übernehmen ändern, mit jetzigem und neuem Wert. Geheimnisse "
      + "erscheinen hier nie.",
  },
  backup_busy: {
    title: "Während der Übernahme",
    text: "Das Dashboard reagiert einige Sekunden nicht, auf einem Raspberry Pi mit viel Verlauf auch länger. "
      + "Warte einfach ab; danach ist alles wieder da.",
  },
  backup_stored: {
    title: "Gespeicherte Sicherungen",
    text: "Sicherungen im Datenverzeichnis. ntp-gui behält die letzten 5 vor einer Wiederherstellung und die "
      + "letzten 3 vor einem Update. Ist die nächtliche Sicherung an, bleiben auch die letzten 7 Nächte. Sie "
      + "liegen auf demselben Datenträger wie die Daten. Gegen einen Defekt hilft nur eine heruntergeladene "
      + "Kopie.",
  },
  backup_update: {
    title: "Sicherung vor einem Update",
    text: "Beim ersten Start einer anderen Version kopiert ntp-gui Einstellungen und Datenbank in einen Ordner "
      + "`vor-update-…`; die letzten 3 bleiben. Abschalten mit `BACKUP_BEFORE_UPDATE=false`. **Vorsicht:** "
      + "Darin stehen auch alte Schlüssel, Tokens und das alte Passwort als Hash; herunterladen geht deshalb "
      + "nicht. Von Hand löschen, dann ohne Rückweg: `docker compose exec ntp-gui sh -c 'rm -rf "
      + "/var/lib/chrony/ntp-gui/sicherungen/vor-update-*'`.",
  },
  backup_nightly: {
    title: "Nächtliche Sicherung",
    text: "Legt gegen 3 Uhr eine Sicherung im Datenverzeichnis ab und behält die letzten 7. Standard ist aus, "
      + "weil jede einige MB auf die SD-Karte schreibt. Nichts wird hochgeladen. Schlägt sie fehl oder ist die "
      + "letzte älter als 48 Stunden, zeigt die Übersicht einen Hinweis.",
  },
};

export const HELP_GROUP_BACKUP = {
  id: "sicherung",
  title: "Sichern und wiederherstellen",
  keys: ["backup", "backup_privacy", "backup_contents", "backup_excluded", "backup_restore", "backup_created",
    "backup_history", "backup_devices", "backup_groups", "backup_events", "backup_calibration", "backup_channels",
    "backup_settings", "backup_security", "backup_changes", "backup_reenter", "backup_busy", "backup_stored", "backup_update", "backup_nightly"],
};
