# Uhren im Haus: Prometheus und Grafana für deine eigenen Rechner

Ob deine Rechner der Zeit von ntp-gui folgen, sieht dein vorhandenes Monitoring am besten selbst. ntp-gui
bringt dafür **keinen Agenten** mit und installiert nichts auf deinen Geräten: Die Vorlagen hier bauen auf
Exportern auf, die in vielen Homelabs ohnehin laufen.

| Datei | Inhalt |
|---|---|
| [`docs/prometheus/uhren-im-haus.yml`](../prometheus/uhren-im-haus.yml) | Alarmregeln für Linux (node_exporter) und Windows (windows_exporter) |
| [`docs/prometheus/uhren-im-haus.targets.json`](../prometheus/uhren-im-haus.targets.json) | Beispiel für `file_sd` – die Liste deiner Rechner in einer Datei |
| [`docs/grafana/uhren-im-haus.json`](../grafana/uhren-im-haus.json) | Grafana-Board „Uhren im Haus“: Linux, Windows und die Zeitserver, Ereignisse von ntp-gui als Anmerkungen |
| [`docs/grafana/ntp-gui-verbund.json`](../grafana/ntp-gui-verbund.json) | Grafana-Board „ntp-gui Verbund“: alle eigenen ntp-gui-Instanzen auf einen Blick |

Das bisherige Board für eine einzelne Instanz ([`ntp-gui.json`](../grafana/ntp-gui.json)) und die Regeln
für ntp-gui selbst ([`alerts.yml`](../prometheus/alerts.yml)) beschreibt
[grafana-prometheus.md](grafana-prometheus.md). Ohne Prometheus prüft ntp-gui einzelne Geräte auch selbst –
siehe [eigene-geraete.md](eigene-geraete.md); für Nagios, Icinga, Checkmk, Zabbix und Uptime Kuma gibt es den
Prüf-Endpunkt in [monitoring.md](monitoring.md).

## Welche Werte die Exporter liefern

**Linux – node_exporter**, Collector `timex` (standardmäßig an). Er liest den Zustand der Kernel-Uhr über
`adjtimex`. Was dort steht, hängt vom Zeitdienst ab:

| Metrik | Bedeutung | chrony | systemd-timesyncd, ntpd |
|---|---|---|---|
| `node_timex_sync_status` | 1 = der Kernel hält die Uhr für synchronisiert | ja | ja |
| `node_timex_offset_seconds` | Abstand zur Zeitquelle, den der Zeitdienst der Kernel-PLL zuletzt gemeldet hat | **bleibt 0** | ja |
| `node_timex_maxerror_seconds` | größter möglicher Fehler; wächst ohne Synchronisierung stetig bis 16 s | ja | ja |
| `node_timex_estimated_error_seconds` | geschätzter Fehler | ja | ja |

chrony führt die Kernel-Uhr über die Frequenz nach und nutzt die Kernel-PLL nicht – deshalb meldet
`node_timex_offset_seconds` dort immer 0, auch wenn die Uhr danebenliegt. Für chrony-Rechner sind Synchron-Status,
Fehlerschranke und geschätzter Fehler das Maß; die Regel `UhrLinuxGeschaetzterFehler` und das Feld
„Größter geschätzter Fehler“ im Board decken sie ab. Wer die genaue Abweichung von chrony sehen will, braucht
einen Exporter, der `chronyc` abfragt (etwa chrony_exporter) – das ist zusätzliche Software auf dem Gerät und
für diese Vorlagen nicht nötig.

**Windows – windows_exporter**, Collector `time`. Er ist nicht in jeder Version standardmäßig an; dann den
Dienst mit `--collectors.enabled "[defaults],time"` starten (oder `time` in die Liste der Collectors der
Konfigurationsdatei aufnehmen):

| Metrik | Bedeutung |
|---|---|
| `windows_time_computed_time_offset_seconds` | Abstand der Systemuhr zur gewählten Quelle laut w32time (Betrag) |
| `windows_time_ntp_client_time_sources` | Zahl der NTP-Quellen, die w32time gerade nutzt – 0 heißt: die Uhr läuft frei |
| `windows_time_ntp_round_trip_delay_seconds` | Laufzeit hin und zurück der letzten NTP-Antwort |

Wie du die Rechner auf ntp-gui umstellst, erzeugt der Konfigurator unter **Clients → Konfigurator öffnen**
(siehe [clients-einrichten.md](clients-einrichten.md)).

## 1. Prometheus: Rechner eintragen (`file_sd`)

Statt jede Adresse in `prometheus.yml` zu schreiben, steht die Liste in einer eigenen Datei, die
Prometheus von selbst neu liest, sobald du sie änderst:

```yaml
# prometheus.yml
rule_files:
  - /etc/prometheus/rules/uhren-im-haus.yml        # = docs/prometheus/uhren-im-haus.yml

scrape_configs:
  - job_name: uhren-im-haus
    scrape_interval: 60s
    file_sd_configs:
      - files:
          - /etc/prometheus/targets/uhren-im-haus.json   # = docs/prometheus/uhren-im-haus.targets.json
```

```json
[
  {"targets": ["nas.lan:9100", "pi-hole.lan:9100"], "labels": {"os": "linux"}},
  {"targets": ["buero-pc.lan:9182"], "labels": {"os": "windows"}}
]
```

node_exporter lauscht standardmäßig auf Port 9100, windows_exporter auf 9182. Beide Exporter liefern
weit mehr als die Uhr; wer nur die Zeitwerte speichern möchte, filtert im Scrape-Job:

```yaml
    metric_relabel_configs:
      - source_labels: [__name__]
        regex: "node_timex_.*|windows_time_.*"
        action: keep
```

Die Regel `UhrExporterWeg` meldet Rechner, deren Exporter nicht antwortet (`up{job=~"uhren-im-haus.*"}`).
Für Geräte, die nachts aus sind, lässt du sie weg oder verlängerst `for`.

Die Alarmregeln prüfen:

| Regel | Bedingung | Stufe |
|---|---|---|
| `UhrLinuxNichtSynchron` | `node_timex_sync_status == 0` seit 30 min | warning |
| `UhrLinuxAbweichung` | Betrag von `node_timex_offset_seconds` über 50 ms seit 15 min (nur systemd-timesyncd, ntpd) | warning |
| `UhrLinuxGeschaetzterFehler` | `node_timex_estimated_error_seconds` über 50 ms seit 15 min (auch chrony) | warning |
| `UhrLinuxFehlerschrankeGross` | `node_timex_maxerror_seconds` über 1 s seit 30 min | warning |
| `UhrWindowsAbweichung` | `windows_time_computed_time_offset_seconds` über 100 ms seit 30 min | warning |
| `UhrWindowsAbweichungKritisch` | über 2 s seit 15 min (w32time führt nicht mehr nach; ab 5 Minuten, dem Standard der Domäne, scheitern Kerberos-Anmeldungen) | critical |
| `UhrWindowsOhneZeitquelle` | `windows_time_ntp_client_time_sources == 0` seit 1 h | warning |
| `UhrExporterWeg` | Exporter antwortet seit 15 min nicht | info |

Prüfen: `promtool check rules uhren-im-haus.yml`. Die Schwellen sind Vorschläge fürs Heimnetz mit ntp-gui
im LAN.

## 2. Grafana: Board „Uhren im Haus“

**Dashboards → New → Import**, `uhren-im-haus.json` hochladen, Prometheus-Datenquelle wählen. Oben im Board:

- **Linux**, **Windows**, **Zeitserver** – welche Rechner (aus `node_timex_sync_status`,
  `windows_time_computed_time_offset_seconds` bzw. `ntpgui_up`); mit „All“ alle;
- **Ereignisse (Infinity)** – optional, siehe Abschnitt 4.

Das Board zeigt je Betriebssystem, wie viele Rechner synchron sind, die größte Abweichung, Verläufe je Rechner
und eine Tabelle mit dem letzten Stand. Bei Linux zeigen Abweichungsfeld und -verlauf nur Rechner mit
systemd-timesyncd oder ntpd sinnvoll an (bei chrony steht dort 0); für chrony-Rechner gilt das Feld
„Größter geschätzter Fehler“. Unten liegt zum Vergleich der Verlauf der ntp-gui-Zeitserver.

## 3. Grafana: Board „ntp-gui Verbund“

Betreibst du mehrere ntp-gui-Instanzen, trägst du sie alle in den Scrape-Job von ntp-gui ein (siehe
[grafana-prometheus.md](grafana-prometheus.md)) und importierst `ntp-gui-verbund.json`. Es zeigt alle Instanzen
nebeneinander: wie viele Prometheus nicht abfragen kann (`up == 0`), bei wie vielen chronyd antwortet und wie
viele synchron sind, die Spreizung der Abweichung (größte minus kleinste),
die größte Fehlerschranke, eine Tabelle je Instanz und die Gegenmessung aus **System → Instanzen**
(`ntpgui_federation_peer_offset_seconds`; die Gegenstelle steht dort nur als Pseudonym `p1` … `p16`).
Oben im Board steht unter **Scrape-Job** der `job_name` deines ntp-gui-Scrape-Jobs (Vorgabe `ntp-gui`) – aus
ihm kommen die Liste der Instanzen und das Feld „Nicht abfragbar“, damit eine ausgefallene Instanz nicht
still aus dem Board verschwindet.

Das Board liest nur, was Prometheus ohnehin von `/metrics` holt – es gibt keinen zentralen Dienst, und keine
Instanz meldet sich irgendwo an.

## 4. Ereignisse von ntp-gui als Anmerkungen

Grafana kann das Ereignisprotokoll von ntp-gui (`GET /api/v1/events`) als senkrechte Markierungen in die
Diagramme legen – so siehst du etwa, dass die Abweichung eines Rechners genau dann sprang, als ntp-gui die
Quelle wechselte. Dafür braucht Grafana eine Datenquelle, die JSON von einer Adresse liest:

**Infinity** (Plugin `yesoreyeram-infinity-datasource`, im Board vorbereitet):

1. Plugin installieren und eine Infinity-Datenquelle anlegen.
2. In der Datenquelle unter **URL** die Adresse des Dashboards eintragen (z. B. `https://zeitserver.lan`) und
   unter **Allowed hosts** dieselbe Adresse – dann fragt sie nur dort.
3. Unter **Authentication** „Bearer Token“ wählen bzw. einen Header `Authorization` mit `Bearer ntpg_…`
   eintragen – ein eigener Schlüssel mit Recht **nur lesen** (Grafana speichert ihn verschlüsselt in der
   Datenquelle, nicht im Board).
4. Im Board oben **Ereignisse (Infinity)** auf diese Datenquelle stellen und unter
   **Einstellungen → Anmerkungen** die Anmerkung „ntp-gui-Ereignisse“ einschalten (Standard aus).

Die Anmerkung fragt nur den sichtbaren Zeitraum ab:

```
/api/v1/events?since=${__from:date:seconds}&until=${__to:date:seconds}&level=warn&kinds=source,gps,pps,service,reload,leap,cert,startup,ptp&limit=500
```

Spalten: `t` (Unix-Sekunden) → Zeit, `title` → Text, `kind` → Schlagwort; Wurzel ist `events`.

**JSON API** (Plugin `marcusolsson-json-datasource`) geht ebenso: Datenquelle mit der Adresse des Dashboards
und dem Header `Authorization: Bearer ntpg_…`, Anmerkung mit Pfad `/api/v1/events`, denselben Parametern und
den Feldern `$.events[*].t` (Zeit, Unix-Sekunden), `$.events[*].title` (Text) und `$.events[*].kind`
(Schlagwort).

**Datenschutz:** Die Ereignisse bleiben in deinem Grafana. Trotzdem wählt die Vorlage bewusst nur Arten ohne
Bezug zu einzelnen Geräten (`kinds=…`) und nur Warnungen und Störungen (`level=warn`): Client-Alarme (Art
`clients`) nennen im Titel die Adresse des Geräts und gehören nicht in Anmerkungen, die vielleicht mehrere
Menschen sehen. Dieser Filter steht aber nur in der Abfrage des Boards. Der in der Datenquelle hinterlegte
Lese-Schlüssel erlaubt alles, was ein Lese-Schlüssel darf – auch Client-Adressen (etwa im Gesamtzustand
`/api/v1/status` oder in Ereignissen der Art `clients`). Jeder Grafana-Nutzer, der die Datenquelle in Explore nutzen oder bearbeiten darf,
kommt damit an diese Daten. Beschränke die Datenquelle darum über die Berechtigungen in Grafana auf
Administratoren oder setze sie nur in einem Grafana ein, das du allein nutzt. Der Schlüssel geht bei jeder Abfrage mit – über `http://` im Klartext. Darum einen eigenen
Lese-Schlüssel nur für Grafana anlegen und über `https://` (Reverse-Proxy) oder nur im vertrauenswürdigen
Netz abfragen.
