// Erklärungen für den Dauerbetrieb (1.11): wer meldet was, Bereitschaftsprüfung /readyz und die
// Betriebsmetriken in /metrics. Der Zeitwächter-Ping hat seine Texte in help-notify.js, steht auf der
// Hilfe aber hier (HELP_GROUP_BETRIEB). Wird in help.js in HELP übernommen.
export const HELP_BETRIEB = {
  ops_overview: {
    title: "Betrieb im Blick: was wofür",
    text: "Für den Dauerbetrieb gibt es mehrere Bausteine, die sich ergänzen. **Benachrichtigungen** melden "
      + "Ereignisse (GPS weg, Quelle gewechselt, Dienst ausgefallen) an deine Kanäle – aber nur, solange ntp-gui "
      + "selbst läuft. Der **Zeitwächter-Ping** dreht das um: Ein eigener Wächter (Uptime Kuma, Healthchecks) "
      + "schlägt Alarm, wenn der Ping ausbleibt – auch bei Stromausfall oder gestopptem Container. `/healthz` "
      + "sagt nur, ob chronyd antwortet (für den Docker-Healthcheck), `/readyz`, ob dieser Server gerade Zeit "
      + "verteilen sollte (keepalived, Load-Balancer). `/metrics` liefert Zahlen für Prometheus und Grafana. "
      + "Bekommt ein einzelnes Gerät keine Zeit, hilft die **Fehlersuche** auf der Seite Clients. Was etwas "
      + "hinausschickt (Benachrichtigungen, Zeitwächter-Ping, Abfrage eigener Instanzen), ist aus, bis du es "
      + "einrichtest, und geht nur an Ziele, die du selbst einträgst. Mehrere eigene Server siehst du unter "
      + "**System → Instanzen** nebeneinander.",
  },
  readyz: {
    title: "Bereitschaft (/readyz)",
    text: "`/readyz` antwortet mit **200**, wenn chronyd antwortet, synchronisiert ist (kein Inselbetrieb), gerade "
      + "eine Quelle ausgewählt hat (kein Holdover, kein laufender Holdover-Test) und die Fehlerschranke "
      + "– |Offset| + Root-Dispersion + halber Root-Delay, wie chrony sie rechnet – **unter der Fehlergrenze** "
      + "liegt. Sonst kommt **503**. Die Antwort enthält nur Wahrheitswerte (`chrony`, `synchronised`, "
      + "`source_selected`, `within_limit`), keine Messwerte, und braucht keine Anmeldung. Die Grenze stellst du "
      + "unter **System → Einstellungen → Dashboard & Zugang** (erweitert) ein oder per `READY_MAX_ERROR_MS`: "
      + "Standard 100 ms passt zu Internet-NTP, mit GPS und PPS eher 1 ms. Einen Holdover sieht ntp-gui in der "
      + "regelmäßigen Messung – bis dahin kann ein Messintervall vergehen. `/healthz` bleibt der Lebenszeichen-Test "
      + "für Docker und meldet nur, ob chronyd antwortet. Für keepalived nimmst du `/readyz`, damit ein Server "
      + "ohne Zeitquelle die virtuelle Adresse abgibt.",
  },
  metrics_ops: {
    title: "Betriebsmetriken in /metrics",
    text: "Neben den Messwerten der Uhr, der Quellen, von GPS und PTP stehen in `/metrics` Summen für den "
      + "Betrieb. **Clients**: `ntpgui_clients_monitored`, `ntpgui_clients_quality` (Anzahl je Gütestufe), "
      + "`ntpgui_clients_silent` und die Alarmzähler, je Gruppe `ntpgui_client_group_…` (Kennung wie `g3`, Namen "
      + "nur per Schalter). **Alarmweg**: `ntpgui_notify_channels`, `…_enabled`, `…_failing`, "
      + "`ntpgui_notify_deliveries_total` und `ntpgui_notify_dropped_total`. **Sicherung**: "
      + "`ntpgui_backup_nightly_…` (an, Alter, fehlgeschlagen, gespeichert). **Ereignisse**: "
      + "`ntpgui_events_total` je Art und Stufe. **Holdover-Test**: `ntpgui_holdover_last_…` (Ergebnis, Dauer, "
      + "Abweichung, Drift). **GPS-Automatik**: `ntpgui_gps_autocal_…`. **Zeitwächter-Ping**: "
      + "`ntpgui_heartbeat_…` (an, Fehlversuche in Folge, letzter Erfolg, kritisch gemeldet). **Eigene Instanzen**: "
      + "`ntpgui_federation_peer_up` und `ntpgui_federation_peer_offset_seconds` je Gegenstelle – Label nur das "
      + "Pseudonym (`peer=\"p1\"`), nie Name, Adresse oder IP. Fällt ein Teil aus, "
      + "fehlt nur dieser – `/metrics` bleibt erreichbar. Fertige Alarmregeln liegen im Repository unter "
      + "`docs/prometheus/alerts.yml`, ein Grafana-Dashboard unter `docs/grafana/ntp-gui.json`.",
  },
  instances: {
    title: "Eigene Instanzen im Verbund",
    text: "Betreibst du mehrere ntp-gui-Server (zu Hause, im Büro, im Ferienhaus), zeigt dir **System → Instanzen** "
      + "alle auf einen Blick: Ampel, Urteil, Stratum, Abweichung, Fehlerschranke, Zahl der Hinweise, Version und "
      + "letzter Kontakt. Das Prinzip: **Jede Instanz fragt deine anderen eigenen Instanzen selbst ab** (Pull) – alle "
      + "60 s, gestaffelt, mit einem Schlüssel, den du auf der Gegenstelle anlegst. Es gibt keinen zentralen Dienst, "
      + "keinen Server des Projekts, keine automatische Suche und keine Community-Funktion. Ohne Eintrag läuft kein "
      + "Abfrage-Thread und nichts verlässt den Server. So richtest du es ein: auf der anderen Instanz unter "
      + "**System → Einstellungen → Dashboard & Zugang → API-Schlüssel** einen Schlüssel mit Recht **„summary“** anlegen, hier Name, "
      + "Adresse des Dashboards und Schlüssel eintragen. Sollen sich zwei Server gegenseitig sehen, trägst du es auf "
      + "beiden Seiten ein. Höchstens 16 Einträge.",
  },
  instances_tile: {
    title: "Kachel einer eigenen Instanz",
    text: "Jede Kachel zeigt den zuletzt abgefragten **Kurzzustand** der Gegenstelle (`GET /api/v1/summary`): das "
      + "**Urteil** wie die Ampel ihrer Übersicht (alles gut, Warnung, Störung) mit dem genaueren Zustand "
      + "(synchron, synchronisiert noch, Inselbetrieb …), **Stratum**, **Abweichung** der Systemuhr, "
      + "**Fehlerschranke** (|Offset| + Root-Dispersion + halber Root-Delay), die Zahl der **Hinweise**, die Art der "
      + "Referenz (GPS, PPS, NTP …), die **Version** und den **letzten Kontakt**. Ist die Gegenstelle nicht erreichbar, "
      + "nennt der Badge die Art („nicht erreichbar“, „Schlüssel abgelehnt“, „ungültige Antwort“) und darunter den "
      + "Grund – z. B. „Gegenstelle liefert ungültige Daten“, wenn die Antwort nicht genau das erwartete Schema hat "
      + "oder größer als 64 KB ist. Hat die Gegenstelle noch nie richtig geantwortet, heißt es gröber „antwortet nicht "
      + "wie ntp-gui“. Bei einem Fehler zeigt die Kachel keine alten Werte, nur den letzten Kontakt. Scheitert eine "
      + "Gegenstelle dreimal hintereinander, wird sie seltener abgefragt (bis alle 5 min). Darunter die **Abweichung "
      + "zu mir** aus der NTP-Gegenmessung mit Verlauf und Toleranzband (siehe dort). Neben dem Namen steht das "
      + "Pseudonym (p1 …), unter dem die Instanz in Ereignissen und Metriken erscheint. Der Name auf der Kachel ist dein eigener; den "
      + "Titel der Gegenstelle gibt es nur, wenn sie „Titel im Verbund zeigen“ eingeschaltet hat (Standard aus). "
      + "Alles von der Gegenstelle erscheint nur als Text.",
  },
  instances_offset: {
    title: "Abweichung zu mir (NTP-Gegenmessung)",
    text: "Hat eine Gegenstelle gerade gültig geantwortet, stellt diese Instanz im selben Takt (alle 60 s) **eine "
      + "NTP-Anfrage an Port 123** ihres Hosts – wie ein ganz normaler NTP-Client, und zwar genau an die Adresse, mit "
      + "der die Abfrage eben verbunden war (der Name wird nicht noch einmal aufgelöst). Daraus ergibt sich die "
      + "**Abweichung zu mir**: Uhr der Gegenstelle minus eigene Uhr (positiv = die Gegenstelle geht vor). Die Kachel "
      + "zeigt den letzten Wert, einen Verlauf über **24 h** (nur im Arbeitsspeicher, nach einem Neustart leer) und "
      + "das **Toleranzband** (Standard ± 1 ms, je Gegenstelle einstellbar). Liegen **zwei Messungen hintereinander** "
      + "außerhalb, entsteht ein Ereignis „Abweichung über Toleranz“ (Art „Eigene Instanzen“), nach zwei Messungen "
      + "innerhalb ein „wieder innerhalb“. Eine Runde ohne Messwert (keine NTP-Antwort, Abfrage gescheitert) "
      + "unterbricht die Folge; eine offene Meldung bleibt bis zur nächsten gültigen Messung offen. Liegt die Uhr der "
      + "Gegenstelle Tage daneben, ist das ein Messwert wie jeder andere; antwortet sie ohne gültige Zeit (nicht "
      + "synchron, Stratum 0), zählt das wie eine Messung außerhalb („Gegenmessung ohne gültige Zeit“). Ebenso nach "
      + "zwei Fehlschlägen derselben Art in Folge „nicht erreichbar“, „lehnt den Schlüssel ab“ oder „antwortet nicht "
      + "wie erwartet“ – jeweils mit genau einem „wieder …“. In Ereignissen, Benachrichtigungen und `/metrics` steht nur das **Pseudonym** (p1, p2 …), nie "
      + "Name oder Adresse. Gemessen wird **nur im eigenen Netz** (privat oder VPN wie WireGuard/Tailscale, mit "
      + "`OUTBOUND_TARGETS=loopback` auch der eigene Rechner) und mit derselben Zielprüfung wie die Abfrage – eine "
      + "Gegenstelle mit öffentlicher Adresse (oder einer 6to4-/NAT64-Adresse) wird nicht per NTP angefragt. An `chrony.conf` ändert sich nichts: Die "
      + "Gegenstelle wird **keine Zeitquelle**. Über WLAN oder VPN schwankt der Wert um einige Zehntel Millisekunden "
      + "– dann die Toleranz großzügiger wählen.",
  },
  instances_key: {
    title: "Schlüssel der Gegenstelle",
    text: "Der API-Schlüssel mit Recht **„summary“** darf auf der Gegenstelle ausschließlich den Kurzzustand lesen "
      + "(`GET /api/v1/summary`) – keine Einstellungen, keine Clients, nichts schreiben. Er geht nur im Kopf "
      + "`Authorization` der Abfrage hinaus (Zweck „federation“ im Datenschutzfilter, leere Feldliste: über diese "
      + "Instanz selbst geht nichts mit). Hier wird er wie ein Kanal-Token behandelt: nie wieder angezeigt (nur "
      + "„gesetzt“), nicht in der Sicherung (nach dem Einspielen neu eintragen), im Diagnosepaket nur „gesetzt“, nie "
      + "im Ereignisprotokoll. Änderst du Schema, Host oder Port der Adresse, musst du ihn neu eingeben – so geht ein "
      + "gespeicherter Schlüssel nie an ein neues Ziel. Widerrufen kannst du ihn jederzeit auf der Gegenstelle.",
  },
  instances_net: {
    title: "Adresse und Netz: WireGuard, Tailscale",
    text: "Trag die Adresse ein, unter der du das Dashboard der Gegenstelle im Browser öffnest, z. B. "
      + "`http://192.168.1.20:8080`. Über `http://` geht der Schlüssel **nur an Adressen im eigenen Netz** (privat "
      + "oder VPN): IP-Adressen schon beim Speichern, Namen wie `zeit.fritz.box` oder `pi.tail….ts.net` bei jeder "
      + "Abfrage nach der Namensauflösung. Für Server an anderen Orten ist ein VPN der "
      + "einfachste und sicherste Weg: Mit **WireGuard** oder **Tailscale** bekommt jede Instanz eine private Adresse "
      + "(Tailscale: `100.x.y.z`), und das Dashboard muss nicht ins Internet. Sonst nur über `https://` mit gültigem "
      + "Zertifikat. Gesperrt sind immer Link-local und Metadaten-Dienste (169.254.0.0/16); Loopback nur mit "
      + "`OUTBOUND_TARGETS=loopback` (zweite Instanz auf demselben Rechner), mit `OUTBOUND_TARGETS=public` nur "
      + "öffentliche Adressen – auf einem VPS mit dieser Vorlage gehen VPN-Adressen erst mit "
      + "`OUTBOUND_TARGETS=lan`, was auch Benachrichtigungen und den DNS-Weiterleiter für private Ziele öffnet. "
      + "Weiterleitungen werden nicht befolgt, jede Abfrage hat 5 s Frist; nach dem Speichern fragt die Instanz "
      + "höchstens alle 10 s sofort ab, sonst im normalen Takt.",
  },
  report: {
    title: "Wochen- und Monatsbericht",
    text: "Unter **System → Bericht** fasst ntp-gui einen Zeitraum von 1 bis 31 ganzen Tagen zusammen – zum Ablegen, "
      + "für einen Nachweis oder einfach zum Nachsehen. Die Knöpfe **Woche** (letzte 7 Tage), **30 Tage** und "
      + "**Vormonat** setzen den Zeitraum, mit **von** und **bis** wählst du ihn selbst; die Adresse "
      + "(`#/system/bericht?von=…&bis=…`) kannst du als Lesezeichen speichern. Tage gelten in der Zeitzone des Servers, "
      + "der laufende Tag zählt bis jetzt. **Drucken** öffnet den Druckdialog des Browsers: Der Bericht kommt immer hell, "
      + "auf A4, ohne Navigation und Knöpfe – „Als PDF speichern“ ergibt eine Datei. Gerechnet wird aus der "
      + "5-Minuten-Verdichtung des Verlaufs, also nur für Tage, die der Verlauf noch hat (Standard 30 Tage, "
      + "`HISTORY_DAYS`). Der Bericht wird nur angezeigt, nichts wird verschickt; mit der API: `GET /api/v1/report`.",
  },
  report_figures: {
    title: "Kennzahlen im Bericht",
    text: "**Synchron**: Anteil der Messpunkte, in denen chrony einer Quelle folgte und die Abweichung unter 50 ms lag – "
      + "dieselbe Regel wie der Tagesbericht der Zeitleiste. **Innerhalb 1 ms / 10 ms**: Anteil der Messpunkte mit "
      + "|Offset| darunter. **Größte Abweichung** ist der größte gemessene |Offset|; **P99** ist die Obergrenze der "
      + "1-2-5-Stufe (… 100 µs, 200 µs, 500 µs, 1 ms …), in der das 99. Perzentil liegt – also „99 % lagen darunter“. "
      + "**Holdover**: Zeit ohne ausgewählte Quelle, dazu die längsten Abschnitte. **Neustarts** zählt Starts und "
      + "Updates aus dem Ereignisprotokoll. **GPS verfügbar**: Anteil der Messpunkte mit Fix. **Clients**: nur die "
      + "Anzahl (höchste und mittlere), nie Adressen. **Quellen** stehen nur mit ihrer Art da (GPS, PPS, NTP 1 …); "
      + "bekannte öffentliche Zeitdienste mit Namen – eigene Adressen und Hostnamen nie. Ein **Ausfall** ist eine "
      + "zusammenhängende Zeit ohne Messung der Quelle. Das **Zustandsband** zeigt je Tag 5-Minuten-Fenster wie die "
      + "Zeitleiste „Heute“. Ereignistitel laufen durch den Datenschutzfilter (Adressen als Pseudonym). Stammt ein Teil "
      + "des Verlaufs aus einer älteren Version ohne Berichtszählung, sind Anteile und P99 dort aus 5-Minuten-Mitteln geschätzt; der "
      + "Bericht sagt das dann.",
  },
  report_csv: {
    title: "Verlauf als CSV",
    text: "Der Knopf **CSV herunterladen** im Bericht liefert den Verlauf des gewählten Zeitraums als Tabelle, "
      + "verdichtet auf 5 min, 15 min, 1 h, 6 h oder 1 Tag. Spalten: `t` (Zeit in UTC, ISO 8601), `offset_s`, "
      + "`freq_ppm`, `error_bound_s` (halber Root-Delay plus Root-Dispersion), `source_kind` (Art der gewählten "
      + "Quelle: GPS, PPS, PTP, NTP, DCF77, REFCLOCK oder HOLDOVER), `gps_fix_pct` und `ptp_offset_ns`. Keine "
      + "Position, keine Satellitenzahl, kein HDOP, keine Quellennamen, keine Client-Adressen. **Trennzeichen**: "
      + "Standard ist Komma mit Dezimalpunkt (international, für Skripte); **Semikolon** liefert Semikolon mit "
      + "Dezimalkomma – so öffnen ein deutsches Excel oder LibreOffice die Datei direkt richtig. Kleine Werte stehen in "
      + "Exponentenschreibweise (`1.234560e-06`), das lesen alle Tabellenkalkulationen als Zahl. Höchstens 92 Tage "
      + "und 10 000 Zeilen – für längere Zeiträume eine gröbere Stufe wählen. Die Zeilen beginnen ab Mitternacht in der "
      + "Ortszeit des Servers, Tageszeilen decken sich also mit den Tagen des Berichts. Unplausible Werte (etwa ein "
      + "riesiger PTP-Offset beim Einrasten auf eine noch nicht gestellte PHC) zählen nicht mit, die Zelle bleibt dann "
      + "leer. Klappt der Export nicht (zu viele Zeilen, Anmeldung abgelaufen), steht die Meldung unter dem Knopf. "
      + "Per API: "
      + "`GET /api/v1/history?format=csv&step=3600&von=…&bis=…&sep=semicolon` (Recht „read“).",
  },
};

export const HELP_GROUP_BETRIEB = {
  id: "betrieb",
  title: "Betrieb und Überwachung",
  keys: ["ops_overview", "heartbeat", "heartbeat_mode", "heartbeat_status", "instances", "instances_tile", "instances_offset",
    "instances_key", "instances_net", "report", "report_figures", "report_csv", "readyz", "metrics_ops"],
  see: ["troubleshoot", "metrics_privacy", "notify", "diag_page"],
};
