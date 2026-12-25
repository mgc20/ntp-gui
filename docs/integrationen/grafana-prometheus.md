# Grafana-Dashboard und Prometheus-Alarme

ntp-gui liefert unter `/metrics` Werte für Prometheus. Dazu gibt es zwei fertige Dateien:

- [`docs/grafana/ntp-gui.json`](../grafana/ntp-gui.json): Dashboard für Uhr, Quellen, Clients, GPS und Betrieb
- [`docs/prometheus/alerts.yml`](../prometheus/alerts.yml): Alarmregeln, z. B. nicht synchron, Abweichung zu groß,
  GPS ohne Fix, Zertifikat läuft ab, Sicherung fehlgeschlagen

Verwandte Vorlagen: mehrere eigene Server und die Uhren deiner Rechner in [uhren-im-haus.md](uhren-im-haus.md),
Nagios, Icinga, Checkmk und Zabbix in [monitoring.md](monitoring.md).

## 1. Prometheus

Ist ein Passwort gesetzt, braucht `/metrics` einen API-Schlüssel mit dem Recht **nur lesen** (**Einstellungen →
Dashboard & Zugang → API-Schlüssel**):

```yaml
# prometheus.yml
rule_files:
  - /etc/prometheus/rules/ntp-gui-alerts.yml   # = docs/prometheus/alerts.yml

scrape_configs:
  - job_name: ntp-gui
    scrape_interval: 30s
    metrics_path: /metrics
    authorization:
      type: Bearer
      credentials_file: /etc/prometheus/ntp-gui.key   # enthält nur: ntpg_…
    static_configs:
      - targets: ["zeitserver.lan:8080"]
```

Über `http://` ist der Schlüssel im Netz mitlesbar. Nimm einen eigenen nur für Prometheus und möglichst
[HTTPS](https.md) (`scheme: https`).

- `NtpGuiServiceDown` meldet nur Dienste, die laufen sollen. gpsd ohne GPS löst z. B. keinen Alarm aus.
- Die Schwellen passen für GPS und gute Quellen im eigenen Netz: Abweichung 10 ms, größter möglicher Fehler
  100 ms. Nur mit Internet-NTP setz die Abweichung auf etwa 50 ms.
- Prüfen: `promtool check rules alerts.yml`.

## 2. Grafana

Lade `ntp-gui.json` unter **Dashboards → New → Import** hoch und wähle deine Prometheus-Datenquelle. Oben stellst
du **Datenquelle** und **Instanz** ein. „Instanz“ meint hier einen oder mehrere Zeitserver, mit „All“ siehst du
alle.

Panels zu ausgeschalteten Funktionen bleiben leer.

## Metriken für eigene Panels

**Uhr und Quellen**

| Metrik | Bedeutung |
|---|---|
| `ntpgui_synchronised` | 1 = synchron |
| `ntpgui_system_time_offset_seconds` | Abweichung der Systemuhr |
| `ntpgui_max_error_seconds` | größter möglicher Fehler |
| `ntpgui_frequency_ppm`, `ntpgui_skew_ppm` | Gangfehler der Uhr und seine Unsicherheit |
| `ntpgui_stratum` | Stratum |
| `ntpgui_sources`, `ntpgui_sources_usable` | bekannte und nutzbare Quellen |
| `ntpgui_source_*{source=…}` | Offset, Erreichbarkeit, Jitter und Auswahl je Quelle |
| `ntpgui_source_loops` | Quellen, die auf ntp-gui selbst zeigen |
| `ntpgui_tai_utc_offset_seconds` | Abstand von TAI zu UTC |
| `ntpgui_leapseconds_list_days_left` | Tage bis zum Ablauf der Schaltsekunden-Liste |
| `ntpgui_nts_server_cert_days_left` | Tage bis zum Ablauf des NTS-Zertifikats |
| `ntpgui_nts_server_cert_warn_days` | ab so vielen Tagen warnt ntp-gui (21, bei kurzlebigen Zertifikaten weniger) |

**GPS, PPS und PTP**

| Metrik | Bedeutung |
|---|---|
| `ntpgui_gps_running`, `ntpgui_gps_fix_mode` | gpsd erreichbar, Art des Fix |
| `ntpgui_gps_hdop` | HDOP als Stufe (1, 2, 5, 10, 20) |
| `ntpgui_gps_snr_max_db` | stärkste Signalstärke der genutzten Satelliten |
| `ntpgui_gps_error_bound_seconds` | größter möglicher Fehler, mit dem chrony das GPS rechnet |
| `ntpgui_gps_reception_level`, `ntpgui_gps_unstable` | Empfang über 24 h (0 gut, 1 mäßig, 2 schwach), 1 = Fix geht oft verloren |
| `ntpgui_gnss_stage`, `ntpgui_gps_locked` | GNSS-Störung (0 unauffällig bis 3 Störung), 1 = GPS gesperrt |
| `ntpgui_gps_autocal_mode{mode=…}`, `ntpgui_gps_autocal_phase{phase=…}` | GPS-Automatik: Modus und Phase, dazu `_active_changes`, `_last_change_timestamp_seconds` |
| `ntpgui_gps_offset_seconds` | eingestellter GPS-Offset |
| `ntpgui_pps_live{device=…}` | 1 = PPS-Pulse kommen an |
| `ntpgui_ptp_gm_changes_total` | Wechsel des PTP-Grandmasters, z. B. `increase(ntpgui_ptp_gm_changes_total[1h]) > 2` |

**Clients**

| Metrik | Bedeutung |
|---|---|
| `ntpgui_clients`, `ntpgui_ntp_packets_received_total` | Clients und Anfragen |
| `ntpgui_clients_monitored`, `ntpgui_clients_listening_seconds` | gemessene Geräte, Dauer der laufenden Messung |
| `ntpgui_clients_quality{grade=…}` | Geräte je Güte: `very_good` (ab 85), `good` (ab 70), `moderate` (ab 50), `poor`, `unrated` |
| `ntpgui_clients_silent` | Geräte, die nicht mehr fragen |
| `ntpgui_clients_offset_alarm`, `ntpgui_clients_silent_alarm` | Geräte mit offenem Alarm |
| `ntpgui_client_group_*{group_id=…}` | je Gruppe: `_devices`, `_active` (24 h), `_silent`, `_measured`, `_median_offset_seconds`, `_good_ratio`, `_quality_median`. `group_id="none"` = ohne Gruppe |

**Eigene Geräte und meine Server**

| Metrik | Bedeutung |
|---|---|
| `ntpgui_own_device_up{device=…}` | 1 = letzte Prüfung beantwortet |
| `ntpgui_own_device_offset_seconds{device=…}` | Abweichung: NTP-Geräte zu diesem Server, chrony-Geräte laut eigener Angabe |
| `ntpgui_own_device_follows{device=…}` | 1 = folgt diesem oder einem deiner anderen Server |
| `ntpgui_federation_peer_up{peer=…}` | 1 = letzte Abfrage des anderen Servers beantwortet |
| `ntpgui_federation_peer_offset_seconds{peer=…}` | Abweichung zu diesem Server, fehlt ohne gültige Messung |

**Betrieb**

| Metrik | Bedeutung |
|---|---|
| `ntpgui_info{version=…}`, `ntpgui_update_available` | installierte Version, 1 = neuere verfügbar (nur mit Update-Hinweis) |
| `ntpgui_update_check_last_success_timestamp_seconds` | letzte erfolgreiche Update-Prüfung |
| `ntpgui_up` | 1 = chronyd antwortet |
| `ntpgui_service_enabled`, `ntpgui_service_up`, `ntpgui_service_restarts_total` (je `{service=…}`) | 1 = Dienst soll laufen, 1 = Dienst läuft, Zahl seiner Neustarts |
| `ntpgui_hardware_capability{key=…,status=…}` | Ergebnis der Hardware-Prüfung |
| `ntpgui_auto_restarts_24h`, `ntpgui_auto_restart_limit` | automatische Neustarts von chronyd in 24 h und ihre Obergrenze |
| `ntpgui_auto_restart_pending`, `ntpgui_auto_restart_limited` | 1 = eine Änderung wartet auf den Neustart, 1 = wegen der Obergrenze |
| `ntpgui_holdover_test_running` | 1 = Freilauf-Test läuft |
| `ntpgui_holdover_last_result{outcome=…}` | letzter Freilauf-Test (`done`, `limit`, `invalid`, `restart`, `aborted`), dazu `_last_deviation_seconds`, `_last_duration_seconds`, `_last_drift_ppm`, `_last_end_timestamp_seconds`, `_last_free_running` |
| `ntpgui_temperature_celsius` | Temperatur des gewählten Sensors |
| `ntpgui_pi_undervoltage`, `ntpgui_pi_throttled` | 1 = Raspberry Pi hat Unterspannung oder drosselt |
| `ntpgui_notify_channels{type=…}`, `_channels_enabled`, `_channels_failing`, `_queue` | Benachrichtigungskanäle: angelegt, an, gestört, wartende Meldungen |
| `ntpgui_notify_deliveries_total{type=…,result=ok\|failed}`, `ntpgui_notify_dropped_total{type=…}` | Zustellversuche und verworfene Meldungen |
| `ntpgui_notify_running` | 1 = Versand läuft |
| `ntpgui_backup_nightly_enabled`, `_stored`, `_age_seconds`, `_failed` | nächtliche Sicherung: an, Anzahl, Alter der neuesten, 1 = letzter Versuch fehlgeschlagen |
| `ntpgui_data_free_bytes`, `ntpgui_data_readonly` | freier Platz im Datenverzeichnis (alle 15 min gelesen), 1 = nur lesbar |
| `ntpgui_events_total{kind=…,level=…}` | Ereignisse je Art und Stufe |
| `ntpgui_heartbeat_enabled`, `_consecutive_failures`, `_last_success_timestamp_seconds`, `_reported_down` | Lebenszeichen: an, Fehlschläge in Folge, letzter Erfolg, 1 = zuletzt Störung gemeldet |
| `ntpgui_mqtt_enabled`, `ntpgui_mqtt_connected`, `ntpgui_mqtt_last_publish_timestamp_seconds` | MQTT: an, verbunden, zuletzt gesendet |

Zähler (`*_total`) beginnen nach einem Neustart bei 0. `rate()` und `increase()` kommen damit zurecht.

## Datenschutz in den Metriken

`/metrics` enthält keine Client-Adressen, keine Gerätenamen und keine Adressen von Kanälen, Wächter, Broker oder
anderen Servern. Geräte und Server heißen dort nur `d1` oder `p1`. Zwei Ausnahmen:

- **Zeitquellen** (Label `source`) heißen so, wie du sie eingetragen hast, auch private Adressen. Dazu kommt das
  PPS-Gerät, z. B. `/dev/pps0`.
- **Client-Gruppen** erscheinen nur mit Namen, wenn du **Gruppennamen in /metrics** oder `METRICS_GROUP_NAMES=true`
  einschaltest. Standard ist aus, dann steht dort nur eine Kennung wie `g3`.

Die Zahl der Satelliten fehlt absichtlich, HDOP gibt es nur als Stufe: Aus dem genauen Verlauf ließe sich deine
Region eingrenzen. Die genauen Werte zeigt die GPS-Seite.
