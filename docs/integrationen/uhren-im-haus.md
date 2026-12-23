# Uhren im Haus: Prometheus und Grafana für deine Rechner

Mit diesen Vorlagen sieht dein Monitoring, ob deine Rechner richtig gehen. Sie nutzen node_exporter und
windows_exporter. ntp-gui selbst installiert nichts auf deinen Geräten.

| Datei | Inhalt |
|---|---|
| [`docs/prometheus/uhren-im-haus.yml`](../prometheus/uhren-im-haus.yml) | Alarmregeln für Linux und Windows |
| [`docs/prometheus/uhren-im-haus.targets.json`](../prometheus/uhren-im-haus.targets.json) | Beispiel für die Liste deiner Rechner (`file_sd`) |
| [`docs/grafana/uhren-im-haus.json`](../grafana/uhren-im-haus.json) | Board „Uhren im Haus“ |
| [`docs/grafana/ntp-gui-verbund.json`](../grafana/ntp-gui-verbund.json) | Board „ntp-gui: Meine Server“ für mehrere eigene ntp-gui-Server |

Ohne Prometheus prüft ntp-gui einzelne Geräte selbst: [Eigene Geräte](eigene-geraete.md). Board und Regeln für
ntp-gui stehen in [grafana-prometheus.md](grafana-prometheus.md).

## Welche Werte die Exporter liefern

**Linux:** node_exporter, Collector `timex` (standardmäßig an).

| Metrik | Bedeutung | chrony | systemd-timesyncd, ntpd |
|---|---|---|---|
| `node_timex_sync_status` | 1 = Uhr ist synchronisiert | ja | ja |
| `node_timex_offset_seconds` | Abstand zur Zeitquelle | **bleibt 0** | ja |
| `node_timex_maxerror_seconds` | größter möglicher Fehler, wächst ohne Synchronisierung bis 16 s | ja | ja |
| `node_timex_estimated_error_seconds` | geschätzter Fehler | ja | ja |

Achtung bei chrony: `node_timex_offset_seconds` ist dort immer 0, auch wenn die Uhr falsch geht. Richte dich bei
diesen Rechnern nach dem geschätzten Fehler. Die Regel `UhrLinuxGeschaetzterFehler` prüft ihn. Die genaue
Abweichung liefert nur ein eigener Exporter wie chrony_exporter.

**Windows:** windows_exporter, Collector `time`. Er ist nicht immer an. Starte den Dienst dann mit
`--collectors.enabled "[defaults],time"`.

| Metrik | Bedeutung |
|---|---|
| `windows_time_computed_time_offset_seconds` | Abstand der Uhr zur Zeitquelle (ohne Vorzeichen) |
| `windows_time_ntp_client_time_sources` | Zahl der genutzten Quellen, 0 = die Uhr läuft frei |
| `windows_time_ntp_round_trip_delay_seconds` | Laufzeit der letzten NTP-Antwort |

Die Einstellungen für deine Rechner erzeugt der [Konfigurator](clients-einrichten.md).

## 1. Prometheus: Rechner eintragen

Deine Rechner stehen in einer eigenen Datei. Prometheus liest sie bei jeder Änderung neu.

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

Standard-Ports: node_exporter 9100, windows_exporter 9182. Willst du nur die Zeitwerte speichern, filtere im
Scrape-Job:

```yaml
    metric_relabel_configs:
      - source_labels: [__name__]
        regex: "node_timex_.*|windows_time_.*"
        action: keep
```

Die Alarmregeln:

| Regel | Bedingung | Stufe |
|---|---|---|
| `UhrLinuxNichtSynchron` | seit 30 min nicht synchron | warning |
| `UhrLinuxAbweichung` | Abweichung über 50 ms seit 15 min (nicht für chrony) | warning |
| `UhrLinuxGeschaetzterFehler` | geschätzter Fehler über 50 ms seit 15 min (auch chrony) | warning |
| `UhrLinuxFehlerschrankeGross` | größter möglicher Fehler über 1 s seit 30 min | warning |
| `UhrWindowsAbweichung` | Abweichung über 100 ms seit 30 min | warning |
| `UhrWindowsAbweichungKritisch` | Abweichung über 2 s seit 15 min. Ab 5 Minuten scheitern Anmeldungen an der Domäne (Kerberos) | critical |
| `UhrWindowsOhneZeitquelle` | seit 1 h keine Quelle | warning |
| `UhrExporterWeg` | Exporter antwortet seit 15 min nicht. Für Geräte, die nachts aus sind, weglassen oder `for` verlängern | info |

Prüfen: `promtool check rules uhren-im-haus.yml`.

## 2. Grafana: Board „Uhren im Haus“

Lade `uhren-im-haus.json` unter **Dashboards → New → Import** hoch und wähle die Prometheus-Datenquelle. Oben
wählst du die Rechner aus (**Linux**, **Windows**, **Zeitserver**).

Das Board zeigt synchrone Rechner, die größte Abweichung, Verläufe und den letzten Stand. Für chrony-Rechner gilt
das Feld „Größter geschätzter Fehler“.

## 3. Grafana: Board „ntp-gui: Meine Server“

Dieses Board zeigt mehrere eigene ntp-gui-Server nebeneinander. Trag sie alle in den
[Scrape-Job von ntp-gui](grafana-prometheus.md) ein und importiere `ntp-gui-verbund.json`. Stell oben unter
**Scrape-Job** den `job_name` ein (Vorgabe `ntp-gui`), sonst fehlen ausgefallene Server.

Das Board nutzt nur Werte aus `/metrics`. Die Gegenmessung stammt aus **System → Meine Server**, die Server heißen
dort `p1` bis `p16`.

## 4. Ereignisse von ntp-gui als Anmerkungen

Grafana kann Ereignisse von ntp-gui als Markierungen in die Diagramme legen. So siehst du z. B., ob eine Uhr genau
beim Quellenwechsel sprang.

**Infinity** (Plugin `yesoreyeram-infinity-datasource`, im Board vorbereitet):

1. Installiere das Plugin und lege eine Infinity-Datenquelle an.
2. Trag unter **URL** und unter **Allowed hosts** die Adresse des Dashboards ein, z. B. `https://zeitserver.lan`.
3. Wähle unter **Authentication** „Bearer Token“ und trag einen eigenen Schlüssel mit dem Recht **nur lesen** ein.
4. Wähle im Board oben unter **Ereignisse (Infinity)** diese Datenquelle. Schalte unter **Einstellungen →
   Anmerkungen** „ntp-gui-Ereignisse“ ein.

Abgefragt wird nur der sichtbare Zeitraum:

```
/api/v1/events?since=${__from:date:seconds}&until=${__to:date:seconds}&level=warn&kinds=source,gps,pps,service,reload,leap,cert,startup,ptp&limit=500
```

Spalten: `t` (Unix-Sekunden) → Zeit, `title` → Text, `kind` → Schlagwort. Wurzel ist `events`.

**JSON API** (Plugin `marcusolsson-json-datasource`) geht ebenso: gleiche Adresse, Header
`Authorization: Bearer ntpg_…`, Pfad `/api/v1/events` mit denselben Parametern und den Feldern `$.events[*].t`,
`$.events[*].title` und `$.events[*].kind`.

**Datenschutz:** Die Vorlage fragt nur Ereignisse ohne Bezug zu einzelnen Geräten ab. Der Schlüssel in der
Datenquelle darf aber mehr lesen, auch Client-Adressen. Wer die Datenquelle in Grafana unter Explore nutzen darf,
sieht diese Daten. Gib sie darum nur Administratoren frei. Nimm einen eigenen Schlüssel nur für Grafana und
möglichst [HTTPS](https.md).
