# MQTT an den eigenen Broker

ntp-gui schickt seinen Zustand an deinen MQTT-Broker, z. B. Mosquitto oder das Add-on von Home Assistant. Standard
ist **aus**. Dann gibt es keine Verbindung und keine DNS-Abfrage.

ntp-gui **sendet nur**. Es abonniert nichts und nimmt keine Befehle an. Über MQTT lässt es sich nicht steuern.

## Einrichten

1. Lege im Broker einen eigenen Benutzer an, der nur unter dem Präfix schreiben darf
   ([Beispiel für Mosquitto](#mosquitto-benutzer-nur-mit-schreibrecht)).
2. Schalte **Einstellungen → Dashboard & Zugang → MQTT an eigenen Broker** (Erweitert) ein und trag den
   Broker ein. Alles wirkt ohne Neustart.
3. Prüfe unter **Meldungen** die Karte **MQTT**. **Verbindung testen** meldet sich kurz an, ohne
   etwas zu senden.

| Einstellung | Bedeutung |
|---|---|
| **MQTT: Broker** | `mqtts://broker.example.org:8883` oder `mqtt://192.168.1.10:1883` |
| **MQTT: Benutzer**, **MQTT: Passwort** | gehören hierher, nicht in die Adresse |
| **MQTT: Themenpräfix** | Standard `ntp-gui`. Bis zu vier Teile mit `/`, erlaubt sind A–Z, a–z, 0–9, `_` und `-` |
| **MQTT: Intervall** | 10 bis 3600 s, Standard 60 s |
| **MQTT: Ereignisse senden** | Standard aus |
| **MQTT: Home-Assistant-Discovery** | Standard aus |
| **MQTT: eigene CA-Datei** | nur bei eigener Zertifizierungsstelle: Dateiname im Datenverzeichnis, z. B. `mqtt-ca.pem` |

- `mqtts://` ist verschlüsselt. Zertifikat und Name werden immer geprüft. Mit eigener CA-Datei gilt nur diese CA.
- `mqtt://` ist unverschlüsselt und geht **nur im eigenen Netz**.
- Läuft der Broker auf demselben Rechner und ntp-gui mit `network_mode: host`, setz `OUTBOUND_TARGETS=loopback`. In
  einem gemeinsamen Docker-Netz geht der Containername, z. B. `mqtt://mosquitto:1883`.

**Passwort:** Es steht nie im Klartext im Dashboard, in der API, in Sicherungen oder im Diagnosepaket. Ein leeres
Feld behält es, „entfernen“ löscht es. Änderst du den Broker, löscht ntp-gui das Passwort, und du gibst es neu ein.
So geht es nie an ein falsches Ziel.

## Was gesendet wird

| Thema | retained | Inhalt |
|---|---|---|
| `<präfix>/state` | ja | Zustand als JSON, einmal je Intervall |
| `<präfix>/availability` | ja | `online` oder `offline`, auch wenn ntp-gui unerwartet wegfällt |
| `<präfix>/event` | nein | neue Ereignisse, nur mit „Ereignisse senden“ |
| `homeassistant/<art>/<knoten>/<feld>/config` | ja | Sensoren, nur mit „Home-Assistant-Discovery“ |

**Zustand:** die Felder von `GET /api/v1/summary` ohne `own_source` und `place`, dazu Messwerte und Ja/Nein-Angaben.

```json
{"schema_version":1,"verdict":"good","state":"good","hints":0,"stratum":1,
 "offset_s":2.5e-06,"error_bound_s":3.5e-05,"reference":"GPS","gps_fix":true,
 "holdover":false,"version":"1.18.0","generated":1790000000,
 "clients":14,"requests_per_min":22.4,"cpu_temp_c":47.3,"sources_reachable":5,
 "sources_used":3,"frequency_ppm":-11.482,"ready":true,"problem":false}
```

- `verdict` ist die Ampel der Übersicht: `good`, `warn` oder `crit`.
- `error_bound_s` ist der größte mögliche Fehler in Sekunden.
- `reference` nennt nur die Art der Quelle: `GPS`, `PPS`, `PTP`, `NTP`, `DCF77`, `REFCLOCK` oder `LOCAL`.
- `holdover` ist `true`, solange die Uhr im Freilauf läuft.
- `title` fehlt, solange „Titel im Status mitsenden“ aus ist oder der Titel einen Ort verrät.

| Messwert | Bedeutung |
|---|---|
| `clients` | Geräte, die seit dem Start von chronyd Zeit geholt haben, nur die Anzahl |
| `requests_per_min` | Anfragen pro Minute seit der letzten Nachricht, ab der zweiten Nachricht |
| `cpu_temp_c` | Temperatur der CPU in °C, nie die eines angeschlossenen Fühlers |
| `sources_reachable` | Quellen, die zuletzt geantwortet haben |
| `sources_used` | Quellen, aus denen chronyd die Zeit gerade bildet |
| `frequency_ppm` | so stark korrigiert chronyd den Gang der Uhr |

| Ja/Nein | Bedeutung |
|---|---|
| `ready` | Zeit bereit, dieselbe Prüfung wie [`/readyz`](../handbuch/betrieb.md#readyz) |
| `problem` | `true`, wenn die Ampel rot ist (`verdict` = `crit`) |
| `update_available` | neue Version verfügbar, nur mit eingeschaltetem Update-Hinweis |

`null` heißt: gerade nicht messbar. Ist der Temperatursensor in den Einstellungen aus, bleibt `cpu_temp_c` `null`.

**Ereignis:**

```json
{"kind":"ptp","level":"warn","text":"PTP nicht mehr synchron (Port 1)","time":1790000123}
```

Gesendet werden auch Ereignisse stummgeschalteter Geräte. Ältere Ereignisse liefert ntp-gui nicht nach.

## Datenschutz

Position, Satelliten samt ihrer Anzahl, Client-Adressen, Gerätenamen, Clock-IDs und Namen von Quellen
werden nie gesendet. Von Geräten und Quellen geht nur die Anzahl hinaus. Jede Nachricht läuft durch den
Datenschutzfilter. Findet er etwas, bleibt die Nachricht hier, und die Karte **MQTT** zählt sie als
„zurückgehalten“. Die Client-ID ist bei jeder Verbindung zufällig.

## Mosquitto: Benutzer nur mit Schreibrecht

```sh
mosquitto_passwd -c /mosquitto/config/passwd ntp-gui
```

`/mosquitto/config/acl`:

```text
user ntp-gui
topic write ntp-gui/#
# nur für Home-Assistant-Discovery (Präfix ntp-gui):
topic write homeassistant/+/ntp_gui/#
```

`mosquitto.conf`:

```text
listener 8883
certfile /mosquitto/certs/server.crt
keyfile /mosquitto/certs/server.key
password_file /mosquitto/config/passwd
acl_file /mosquitto/config/acl
allow_anonymous false
```

Mit einem anderen Präfix heißt der Knoten `ntp_gui_<präfix>`. Schrägstriche und Bindestriche werden zu `_`, z. B.
`homeassistant/+/ntp_gui_haus_zeitserver/#`.

## Home Assistant

Mit **Home-Assistant-Discovery** legt Home Assistant ein Gerät „ntp-gui“ an. Es zeigt Gesamturteil, Zustand,
Abweichung, größten möglichen Fehler, Stratum, Referenz, Hinweise, GPS-Fix und Freilauf. Fällt ntp-gui weg, gelten
alle Werte als nicht verfügbar.

- Die Entitäten heißen z. B. `sensor.ntp_gui_offset_s` und `binary_sensor.ntp_gui_gps_fix`, in alten wie neuen
  Versionen von Home Assistant. Schon angelegte Entitäten behalten ihren Namen. Nur wenn du sie löschst oder
  die Discovery aus- und wieder einschaltest, vergibt Home Assistant ihn neu.
- Für die Messwerte (Geräte, Anfragen pro Minute, CPU-Temperatur, erreichbare und genutzte Quellen, Frequenz) entsteht
  ein Sensor, sobald es den ersten Wert gibt. Fehlt er später, zeigt Home Assistant „unbekannt“.
- „Zeit bereit“, „Problem“ und „Update verfügbar“ sind Ja/Nein-Sensoren: `binary_sensor.ntp_gui_ready`,
  `binary_sensor.ntp_gui_problem` und `binary_sensor.ntp_gui_update_available`. Ist die Discovery schon an, erscheinen sie
  von selbst. Den Update-Sensor gibt es nur mit eingeschaltetem Update-Hinweis.
- Schaltest du die Discovery aus oder änderst Präfix oder Broker, löscht ntp-gui die alten Einträge.
- War ntp-gui dabei nicht verbunden, lösch sie im Broker selbst, z. B. mit
  `mosquitto_pub -r -n -t homeassistant/sensor/ntp_gui/offset_s/config`.
- Schaltest du MQTT ganz aus, bleiben die Einträge stehen und gelten als nicht verfügbar.

Ohne Discovery legst du Sensoren selbst an:

```yaml
mqtt:
  sensor:
    - name: "Zeitserver Abweichung"
      state_topic: "ntp-gui/state"
      value_template: "{{ value_json['offset_s'] }}"
      unit_of_measurement: "s"
      state_class: measurement
      availability_topic: "ntp-gui/availability"
    - name: "Zeitserver Anfragen"
      state_topic: "ntp-gui/state"
      value_template: "{{ value_json['requests_per_min'] }}"
      unit_of_measurement: "/min"
      state_class: measurement
      availability_topic: "ntp-gui/availability"
  binary_sensor:
    - name: "Zeitserver GPS-Fix"
      state_topic: "ntp-gui/state"
      value_template: "{{ 'ON' if value_json['gps_fix'] == true else 'OFF' }}"
      availability_topic: "ntp-gui/availability"
```

**Beispiel:** Bescheid geben, wenn die Zeit 5 Minuten nicht bereit ist:

```yaml
automation:
  - alias: "Zeit nicht bereit"
    trigger:
      - platform: state
        entity_id: binary_sensor.ntp_gui_ready
        to: "off"
        for: "00:05:00"
    action:
      - service: notify.notify
        data:
          title: "Zeitserver"
          message: "Die Zeit ist seit 5 Minuten nicht bereit."
```

Fällt ntp-gui ganz aus, wird der Sensor „nicht verfügbar“ statt „aus“. Willst du auch dann Bescheid bekommen, nimm
`to: ["off", "unavailable"]`.

Ohne Broker geht es per REST: [Home Assistant](home-assistant.md).

## Fehlercodes

| Code | Bedeutung |
|---|---|
| `config` | Einstellung unvollständig oder ungültig |
| `dns` | Name des Brokers nicht gefunden |
| `blocked` | Ziel nicht erlaubt (`OUTBOUND_TARGETS`, `mqtt://` nur im eigenen Netz) |
| `connect` | Broker nicht erreichbar |
| `timeout` | Zeitüberschreitung (10 s je Schritt) |
| `tls` / `tls_cert` | TLS gescheitert / Zertifikat nicht vertrauenswürdig |
| `ca` | CA-Datei fehlt oder ist ungültig |
| `auth` | Broker lehnt Benutzer oder Passwort ab |
| `refused` | Broker lehnt die Verbindung ab |
| `protocol` | Broker spricht kein MQTT 3.1.1 oder schickt Unerwartetes |
| `too_large` | Broker schickt ein zu großes Paket |
| `closed` | Broker hat die Verbindung beendet |
| `leak` | Datenschutzfilter hat eine Nachricht zurückgehalten |

Fällt der Broker weg, versucht ntp-gui es nach 5 s erneut, später in größeren Abständen bis 5 Minuten. Speichern
der Einstellungen startet sofort einen neuen Versuch.

Per API: `POST /api/v1/mqtt/test` (Recht `admin`) testet die Verbindung. Den Zustand liefern `GET /api/v1/status`
und `GET /api/v1/notify`.
