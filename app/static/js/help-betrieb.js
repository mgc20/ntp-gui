// Erklärungen für den Dauerbetrieb (1.11): wer meldet was, /readyz und die
// Betriebsmetriken in /metrics. Das Lebenszeichen hat seine Texte in help-notify.js, steht auf der
// Hilfe aber hier (HELP_GROUP_BETRIEB). Wird in help.js in HELP übernommen.
export const HELP_BETRIEB = {
  ops_overview: {
    title: "Überwachung: was wofür",
    text: "**Benachrichtigungen** melden Ereignisse, solange ntp-gui läuft. Bleibt das **Lebenszeichen** aus, "
      + "schlägt dein Wächter Alarm, auch bei Stromausfall. `/healthz` zeigt, ob chronyd antwortet, `/readyz`, "
      + "ob die Zeit gut genug ist. `/metrics` liefert Zahlen für Prometheus, **MQTT** den Zustand für Home "
      + "Assistant. Benachrichtigungen, Lebenszeichen und MQTT senden erst, wenn du sie einrichtest.",
  },
  readyz: {
    title: "/readyz: Zeit gut genug?",
    text: "Antwortet mit **200**, wenn der Server synchron ist, eine Quelle nutzt und sein größter möglicher "
      + "Fehler unter der Grenze liegt. Sonst kommt **503**. Gut für keepalived und Load-Balancer. Die "
      + "Grenze stellst du unter **Dashboard & Zugang** oder mit `READY_MAX_ERROR_MS` ein (Standard 100 ms). "
      + "Eine Anmeldung ist nicht nötig, Messwerte stehen nicht drin.",
  },
  metrics_ops: {
    title: "Betriebswerte in /metrics",
    text: "`/metrics` enthält auch Zahlen zu Clients, Benachrichtigungen, Sicherung, Ereignissen, Freilauf-Test, "
      + "Lebenszeichen, MQTT und deinen Servern. Eigene Geräte und Server erscheinen nur als Kürzel wie `d1` "
      + "oder `p1`, nie mit Name oder Adresse. Fertige Alarmregeln: `docs/prometheus/alerts.yml`. "
      + "Grafana-Dashboard: `docs/grafana/ntp-gui.json`.",
  },
  instances: {
    title: "Meine Server",
    text: "Zeigt deine anderen ntp-gui-Server mit Ampel, Abweichung und Version. Jeder Server wird alle 60 s "
      + "direkt abgefragt, ohne zentralen Dienst. Leg dort unter **System → Einstellungen → Dashboard & "
      + "Zugang → API-Schlüssel** einen Schlüssel mit „nur Status für meine Server“ an. Trag ihn hier mit "
      + "Name und Adresse ein. Möglich sind höchstens 16.",
  },
  instances_tile: {
    title: "Kachel eines Servers",
    text: "Zeigt, was der Server zuletzt gemeldet hat: Zustand, Stratum, Abweichung, max. Fehler, Hinweise und "
      + "Version. Ist er nicht erreichbar, siehst du den Grund und den letzten Kontakt, aber keine alten "
      + "Werte. Nach drei Fehlern fragt ntp-gui seltener, bis alle 5 min. Das Kürzel (p1 …) steht in "
      + "Ereignissen und Metriken.",
  },
  instances_group: {
    title: "Alle Server",
    text: "Zeigt, wie viele Server bereit sind, woher ihre Zeit kommt und was bei einem Ausfall bleibt. „Übernimmt“ heißt: "
      + "Der andere ist bereit und hat eine eigene Quelle. **Freilaufzeit** ist gemeinsam, aber ungeprüft. "
      + "„Unbekannt“ heißt: keine Antwort oder eine ältere Version. Umschalten müssen deine Geräte selbst, trag dort alle "
      + "Server ein.",
  },
  instances_scale: {
    title: "Abstand der Uhren",
    text: "Dieser Server steht bei 0. Rechts heißt: Die andere Uhr geht vor. Das Band ist die Toleranz, die du je Server "
      + "einstellst. Ein Pfeil heißt: Der Wert liegt außerhalb der Skala. „Nicht gemessen“ heißt: Per NTP kam keine "
      + "gültige Zeit.",
  },
  instances_pendulum: {
    title: "Pendel",
    text: "Zeigt dieselben Abstände wie die Skala, als Ausschlag. Es schwingt nur, wenn eine neue Messung da ist, danach "
      + "steht es wieder. Ebenso leuchtet eine Linie der Skizze nur nach einer neuen Messung einmal auf. Wünscht dein System "
      + "weniger Bewegung, bleibt alles still. Die Werte stehen immer auch als Text da.",
  },
  instances_offset: {
    title: "Abweichung zu diesem Server",
    text: "Uhr des anderen Servers minus Uhr dieses Servers, jede Minute per NTP gemessen. Positiv heißt: Die "
      + "andere Uhr geht vor. Liegen zwei Messungen in Folge außerhalb der Toleranz (Standard ± 1 ms), kommt "
      + "ein Ereignis. Gemessen wird nur im eigenen Netz oder VPN. Zur Zeitquelle wird der Server dadurch nicht.",
  },
  instances_ntp: {
    title: "NTP-Adresse",
    text: "Unter dieser festen IP-Adresse antwortet der Zeitserver des anderen Servers. Leer gilt die Adresse, unter "
      + "der das Dashboard zuletzt antwortete. Trag sie ein, wenn ein Reverse Proxy davor liegt. Sonst misst ntp-gui "
      + "die Uhr des Proxys. „Gemeinsame Zeit“ ordnet die Server über diese Adresse zu.",
  },
  instances_key: {
    title: "API-Schlüssel des anderen Servers",
    text: "Mit „nur Status für meine Server“ liest der Schlüssel nur den Status des anderen Servers. Zum Vergleichen "
      + "der Einstellungen braucht er „nur lesen“ und sieht dann mehr, etwa Geräte im Netz. Du siehst danach nur noch "
      + "„gesetzt“. In Sicherungen fehlt er. Änderst du Server oder Port, gib ihn neu ein.",
  },
  instances_compare: {
    title: "Einstellungen vergleichen",
    text: "Liest auf Klick Schwellen, Anzeige und Quellenauswahl des anderen Servers und zeigt Unterschiede. "
      + "**Übernehmen** ändert nur diesen Server, einzeln und mit **Rückgängig**. Adressen, Geräte, Position, Zugang und "
      + "eigene Namen vergleicht ntp-gui nie. Der hinterlegte Schlüssel braucht das Recht „nur lesen“.",
  },
  instances_nts: {
    title: "NTS prüfen",
    text: "Prüft NTS und Zertifikat des anderen Servers höchstens stündlich: Ablauf, Name und Kette. Schalte es "
      + "ein, wenn deine Geräte dort NTS nutzen. Probleme kommen als Ereignis. Geprüft wird nur Port 4460 im eigenen "
      + "Netz oder VPN. Selbst ausgestellte Zertifikate gelten als Problem, ntp-gui kennt sie nicht.",
  },
  instances_net: {
    title: "Adresse und Netz",
    text: "Trag die Adresse ein, unter der du das andere Dashboard öffnest, etwa `http://192.168.1.20:8080`. "
      + "`http://` geht nur im eigenen Netz oder VPN, sonst nimm `https://` mit gültigem Zertifikat. Für "
      + "andere Orte ist ein VPN wie **WireGuard** oder **Tailscale** am sichersten. Einen zweiten Server "
      + "auf demselben Rechner erlaubt `OUTBOUND_TARGETS=loopback`.",
  },
  report: {
    title: "Wochen- und Monatsbericht",
    text: "Fasst 1 bis 31 Tage zusammen, etwa als Nachweis. Wähle **Woche**, **30 Tage**, **Vormonat** oder "
      + "eigene Daten. **Drucken / PDF** druckt den Bericht oder speichert ihn als PDF. Er reicht so weit "
      + "zurück wie der Verlauf (Standard 30 Tage, `HISTORY_DAYS`). ntp-gui verschickt ihn nicht.",
  },
  report_figures: {
    title: "Kennzahlen im Bericht",
    text: "**Synchron**: Zeit mit ausgewählter Quelle und Abweichung unter 50 ms. **99 %**: In 99 % der Zeit "
      + "lag die Abweichung nicht darüber. **Freilauf**: Zeit ohne Quelle. **GPS verfügbar**: Zeit mit Fix. "
      + "**Ausfall**: Zeit ohne Messung einer Quelle. Von Clients steht nur die Anzahl da. Eigene Adressen und "
      + "Hostnamen fehlen im Bericht.",
  },
  report_calendar: {
    title: "Jahreskalender",
    text: "Zeigt je Tag, wie lange die Uhr synchron war: **gut** ab 99 %, **eingeschränkt** ab 90 %, darunter "
      + "**schlecht**. **Keine Daten** heißt: Weniger als die Hälfte des Tages wurde erfasst. Ein Klick öffnet "
      + "den Bericht des Tages, solange der Verlauf so weit reicht (Standard 30 Tage). Die Tageswerte bleiben "
      + "400 Tage.",
  },
  report_csv: {
    title: "Verlauf als CSV",
    text: "Lädt den Verlauf als Tabelle herunter: Zeit in UTC, Abweichung, Frequenz, max. Fehler, Art der "
      + "Quelle, GPS und PTP. Nimm **Semikolon** für deutsches Excel, **Komma** für Skripte. Möglich sind "
      + "höchstens 92 Tage und 10 000 Zeilen, sonst wähle eine gröbere Stufe. Position, Quellennamen und "
      + "Client-Adressen sind nicht enthalten.",
  },
  mqtt: {
    title: "MQTT an den eigenen Broker",
    text: "Schickt den Zustand des Servers an deinen MQTT-Broker, etwa für Home Assistant. Standard **aus**, "
      + "einschalten unter **System → Einstellungen → Dashboard & Zugang → Erweitert**. ntp-gui sendet nur und "
      + "nimmt keine Befehle an. Position, Adressen und Namen von Quellen oder Geräten werden nie gesendet. Den "
      + "Titel des Dashboards sendet es nur, wenn du das einschaltest.",
  },
  mqtt_topics: {
    title: "MQTT: Themen und Nachrichten",
    text: "`<präfix>/state` enthält den Zustand als JSON, Standard alle 60 s. `<präfix>/availability` ist "
      + "`online` oder `offline`. `<präfix>/event` gibt es nur mit „Ereignisse senden“, gefiltert wie "
      + "Benachrichtigungen. **Home-Assistant-Discovery** (Standard aus) legt die Sensoren dort von selbst "
      + "an. Alle Felder: docs/integrationen/mqtt.md.",
  },
  mqtt_security: {
    title: "MQTT: Zugang und Verschlüsselung",
    text: "`mqtts://host:8883` verschlüsselt und prüft immer das Zertifikat. Für eine eigene "
      + "Zertifizierungsstelle leg die CA-Datei ins Datenverzeichnis. `mqtt://host:1883` ist unverschlüsselt "
      + "und geht nur im eigenen Netz. Das Passwort wird nie angezeigt und fehlt in Sicherungen. Gib ntp-gui "
      + "am besten einen eigenen Benutzer, der nur unter seinem Präfix schreiben darf.",
  },
  mqtt_status: {
    title: "MQTT: Zustand",
    text: "Zeigt, ob der Broker verbunden ist und wann er zuletzt eine Nachricht bestätigt hat. Fällt er aus, "
      + "versucht ntp-gui es nach 5 s wieder, dann in wachsenden Abständen bis 5 Minuten. **Verbindung testen** "
      + "meldet sich nur kurz an und sendet nichts. „Zurückgehalten“ zählt Nachrichten, die der "
      + "Datenschutzfilter gestoppt hat.",
  },
};

export const HELP_GROUP_BETRIEB = {
  id: "betrieb",
  title: "Betrieb und Überwachung",
  keys: ["ops_overview", "heartbeat", "heartbeat_mode", "heartbeat_status", "pings", "pings_time", "pings_address", "pings_state", "instances", "instances_group", "instances_scale", "instances_pendulum", "instances_tile",
    "instances_offset", "instances_key", "instances_net", "instances_ntp", "instances_nts", "instances_compare", "report", "report_figures", "report_calendar", "report_csv", "mqtt", "mqtt_topics", "mqtt_security",
    "mqtt_status", "readyz", "metrics_ops"],
  see: ["troubleshoot", "metrics_privacy", "notify", "diag_page"],
};
