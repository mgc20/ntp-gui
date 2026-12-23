// Erklärungen zu API-Schlüsseln, der versionierten API, der Instanz-Kennung und den
// Update-Hinweisen der Einstellungen. Wird in help.js in HELP übernommen; die Schlüssel
// stehen gesammelt in HELP_GROUP_API, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_API = {
  api_keys: {
    title: "API-Schlüssel",
    text: "Damit greifen Programme wie Home Assistant oder Prometheus zu, ohne dein Passwort zu kennen. Sie "
      + "senden ihn als Header `Authorization: Bearer ntpg_…`. Du siehst den Schlüssel **nur einmal**, direkt "
      + "nach dem Anlegen. Widerrufen wirkt sofort. Gespeichert wird nur ein Hash. Alte Hashes bleiben in den "
      + "Ordnern `vor-update-…`, siehe „Sicherung vor einem Update“.",
  },
  api_key_scope: {
    title: "Recht eines Schlüssels",
    text: "Gib jedem Programm nur das nötige Recht. **nur lesen** (`read`): Werte abfragen. **lesen und "
      + "verwalten** (`admin`): auch Einstellungen ändern. **Weitere** erlauben jeweils nur eine Aufgabe: "
      + "On-Air-Signal (`clock`), Status für meine Server (`summary`), Statusabfrage fürs Monitoring (`check`) "
      + "oder Sicherung abholen (`backup`). Passwort und Schlüssel verwaltest du nur mit Benutzer und Passwort.",
  },
  api_key_token: {
    title: "Neuer Schlüssel",
    text: "Kopiere ihn jetzt in dein Programm oder einen Passwort-Manager; später zeigt ntp-gui ihn nicht mehr. "
      + "Hast du ihn verloren, widerrufe ihn und lege einen neuen an.",
  },
  api_key_used: {
    title: "Zuletzt benutzt",
    text: "Letzte erfolgreiche Verwendung, auf etwa eine Minute genau. Ist das Monate her, braucht den Schlüssel "
      + "wahrscheinlich niemand mehr. Dann widerrufe ihn.",
  },
  api_v1: {
    title: "API für Skripte (/api/v1)",
    text: "Stabile Schnittstelle für eigene Skripte. Innerhalb von v1 kommen höchstens neue Felder dazu; nichts "
      + "wird umbenannt oder entfernt. `GET /api/v1` listet alle Adressen mit dem nötigen Recht auf.",
  },
  federation_summary: {
    title: "Status für meine Server",
    text: "Darüber fragt ein ntp-gui-Server den Zustand eines anderen ab (`GET /api/v1/summary`). Lege dafür auf "
      + "dem abgefragten Server einen Schlüssel mit dem Recht `summary` an. Die Antwort enthält Ampel, "
      + "Messwerte und Version, nie Adressen, Position oder Einstellungen. Der Titel kommt nur mit, wenn du es "
      + "einschaltest. `unknown` heißt: Zustand nicht ermittelbar.",
  },
  monitoring_check: {
    title: "Statusabfrage fürs Monitoring",
    text: "Nagios, Checkmk, Zabbix oder Uptime Kuma fragen ntp-gui unter `GET /api/v1/check` ab. Lege dafür "
      + "einen Schlüssel mit dem Recht `check` an. Die Antwort ist eine Zeile mit `OK`, `WARNING`, `CRITICAL` "
      + "oder `UNKNOWN` und Messwerten, mit `?format=json` als JSON. Sie enthält keine Adressen, Quellennamen "
      + "oder Position. Vorlagen stehen in `docs/integrationen/monitoring.md`.",
  },
  backup_pickup: {
    title: "Sicherung abholen lassen",
    text: "Ein NAS oder Skript lädt die Sicherung regelmäßig über `GET /api/v1/backup`, höchstens einmal pro "
      + "Minute. Lege dafür einen Schlüssel mit dem Recht `backup` an; er darf nichts anderes. Die Sicherung "
      + "enthält keine Passwörter, aber Einstellungen und Gerätedaten. Nutze den Schlüssel deshalb nur über "
      + "HTTPS oder im eigenen Netz. Anleitungen stehen in `docs/integrationen/sicherung-abholen.md`.",
  },
  instance_id: {
    title: "Kennung dieser Installation",
    text: "Eine Zufallskennung. Sie verrät nichts über Gerät oder Ort und wird nie von selbst gesendet. „Neu "
      + "erzeugen“ ersetzt sie; danach lässt sich Neues nicht mehr mit früher Geteiltem verknüpfen.",
  },
  metrics_privacy: {
    title: "Prometheus-Metriken (/metrics)",
    text: "Liefert Messwerte für Prometheus und Grafana. Ist ein Passwort gesetzt, brauchst du einen Schlüssel "
      + "mit dem Recht `read`. Zu Clients gibt es nur Summen, nie Adressen oder Gerätenamen. Die Namen deiner "
      + "Zeitquellen sind enthalten. Gruppennamen der Clients erscheinen nur, wenn du es einschaltest; "
      + "Standard ist aus.",
  },
  settings_notes: {
    title: "Geänderte Einstellungen nach Update",
    text: "Hier steht, welche gespeicherten Einstellungen das Update geändert oder entfernt hat und **warum**. "
      + "„Gelesen“ blendet die Hinweise aus.",
  },
};

export const HELP_GROUP_API = {
  id: "api",
  title: "API und Schlüssel",
  keys: ["api_keys", "api_key_scope", "api_key_token", "api_key_used", "api_v1", "federation_summary", "monitoring_check", "backup_pickup", "instance_id", "metrics_privacy", "settings_notes"],
};
