# MQTT: ntp-gui berichtet an deinen eigenen Broker

Wer Home Assistant, Node-RED oder ein eigenes Monitoring mit einem MQTT-Broker betreibt (Mosquitto,
der Broker-Add-on von Home Assistant, EMQX …), kann ntp-gui den Zustand dorthin schicken lassen.
MQTT ist **standardmäßig aus**. Ausgeschaltet gibt es weder Thread noch Verbindung noch DNS-Abfrage.

ntp-gui **sendet nur**. Es abonniert nichts, hat kein Befehlsthema und liest vom Broker nur dessen
Bestätigungen (CONNACK, PUBACK, PINGRESP). Die werden streng geprüft; ein anderes, unaufgefordertes
oder zu großes Paket beendet die Verbindung mit einem Fehlercode. Über MQTT lässt sich ntp-gui also
nicht steuern.

## Was gesendet wird

| Thema | retained | Inhalt |
|---|---|---|
| `<präfix>/state` | ja | Kurzzustand als JSON, alle 60 s (einstellbar 10–3600 s) |
| `<präfix>/availability` | ja | `online` nach dem Verbinden, `offline` als Last Will und beim Ausschalten |
| `<präfix>/event` | nein | nur mit „Ereignisse senden“: neue Ereignisse aus dem Ereignisprotokoll |
| `homeassistant/<art>/<knoten>/<feld>/config` | ja | nur mit „Home-Assistant-Discovery“: Sensoren für Home Assistant |

Das Präfix ist standardmäßig `ntp-gui`. Erlaubt sind A–Z, a–z, 0–9, `_` und `-`, bis zu vier Teile mit
`/` getrennt (z. B. `haus/zeitserver`). Die Platzhalter `+` und `#` lehnt ntp-gui ab.

**Zustand** (`<präfix>/state`) – genau die Felder des Kurzzustands, den auch `GET /api/v1/summary`
liefert:

```json
{"schema_version":1,"verdict":"good","state":"good","hints":0,"stratum":1,
 "offset_s":2.5e-06,"error_bound_s":3.5e-05,"reference":"GPS","gps_fix":true,
 "holdover":false,"version":"1.16.1","generated":1790000000}
```

`verdict` ist das Gesamturteil wie die Ampel im Dashboard (`good`, `warn`, `crit`), `reference` nur die
Art der Referenz (`GPS`, `PPS`, `PTP`, `NTP`, `DCF77`, `REFCLOCK`, `LOCAL`) – nie Quellennamen, Refids
oder Adressen. `title` steht nur darin, wenn „Titel im Verbund zeigen“ an ist und der Titel nichts
Ortsbezogenes enthält.

**Ereignis** (`<präfix>/event`):

```json
{"kind":"ptp","level":"warn","text":"PTP nicht mehr synchron (Port 1)","time":1790000123}
```

Der Text läuft durch denselben Datenschutzfilter wie Benachrichtigungen: Adressen, eigene Hostnamen
und Gerätenamen werden ersetzt. Ereignisse aus der Zeit vor dem Einschalten werden nicht nachgeliefert.
Auch Ereignisse stummgeschalteter Geräte und andere, die nicht als Benachrichtigung hinausgehen, werden gesendet.

## Datenschutz

- Feste Feldlisten je Thema (Zweck `mqtt` im Datenschutzfilter, `app/egress.py`). Jede Nachricht läuft
  vor dem Senden durch beide Schlussprüfungen (`check_no_leaks`, `backstop`); findet eine davon etwas,
  geht die Nachricht nicht hinaus und der Zähler „zurückgehalten“ steigt.
- Nie enthalten: Position, Satelliten, Client-Adressen, Gerätenamen, Clock-IDs, Namen von Quellen.
- Die Client-ID ist zufällig je Verbindung (`ntp-gui-` und 12 Hex-Zeichen), keine Kennung des Geräts.
- Die Discovery-Einträge enthalten nur feste Namen, das Präfix und die Version.
- In `/metrics` stehen nur `ntpgui_mqtt_enabled`, `ntpgui_mqtt_connected` und
  `ntpgui_mqtt_last_publish_timestamp_seconds` – ohne Labels, nie Broker oder Thema.

## Einrichten

1. Im Broker einen eigenen Benutzer für ntp-gui anlegen, der nur unter dem Präfix **schreiben** darf
   (Beispiel unten).
2. In ntp-gui unter **System → Einstellungen → Dashboard & Zugang** unter **Erweitert** „MQTT an
   eigenen Broker“ einschalten und den Broker eintragen, dazu nach Bedarf Benutzer, Passwort, Präfix,
   Intervall und die beiden Schalter. Ist MQTT an, stehen Schalter und Broker auch ohne „Erweitert“
   da (die Suche der Einstellungen findet sie mit „mqtt“).
3. Auf der Seite **Benachrichtigungen** steht die Karte **MQTT an eigenen Broker** mit Verbindung,
   letzter Sendung und dem letzten Fehler. **Verbindung testen** meldet sich einmal beim Broker an und
   gleich wieder ab, ohne etwas zu senden (höchstens alle 10 s, nur mit Verwaltungsrecht).

Alle Einstellungen wirken ohne Neustart.

### Broker-Adresse und Verschlüsselung

- `mqtts://broker.example.org:8883` – TLS. Das Zertifikat wird **immer** geprüft, auch der Name;
  abschalten lässt sich das nicht. Für einen Broker mit eigener Zertifizierungsstelle legst du die
  CA als PEM-Datei ins Datenverzeichnis (z. B. `./data/mqtt-ca.pem`) und trägst unter
  „MQTT: eigene CA-Datei“ nur den Dateinamen ein (`mqtt-ca.pem`). Dann gilt nur diese CA.
- `mqtt://192.168.1.10:1883` – unverschlüsselt, **nur zu Adressen im eigenen Netz**. ntp-gui prüft das
  nach der Namensauflösung; zeigt der Name auf eine öffentliche Adresse, wird nicht verbunden.
- Wie bei Benachrichtigungen gilt `OUTBOUND_TARGETS`: Link-local- und Metadaten-Adressen nie, der
  Rechner selbst (Loopback) nur mit `OUTBOUND_TARGETS=loopback`, mit `OUTBOUND_TARGETS=public` nur
  öffentliche Ziele. Läuft Mosquitto auf demselben Rechner und ntp-gui mit `network_mode: host`, also
  `OUTBOUND_TARGETS=loopback` setzen. In einem gemeinsamen Docker-Netz geht der Name des Containers
  (`mqtt://mosquitto:1883`).
- Benutzer und Passwort gehören in die eigenen Felder, nicht in die Adresse.

### Das Passwort

Das Passwort steht nie im Klartext im Dashboard, in der API, in Sicherungen, im Einstellungs-Export
oder im Diagnosepaket – dort nur „gesetzt“; der Benutzer steht im Diagnosepaket ebenfalls nur als
„gesetzt“. Ein API-Schlüssel mit Recht „read“ sieht in den Einstellungen und im Einstellungs-Export
vom Broker nur das Schema (`mqtts://…`) und vom Benutzer nur „gesetzt“.
Ein leeres Feld behält das gespeicherte Passwort, „entfernen“ löscht es. Das Passwort gilt
nur für den Broker, mit dem es gespeichert wurde: Änderst du den Broker (Schema, Host oder Port) oder
setzt die Adresse zurück, entfernt ntp-gui das gespeicherte Passwort und du gibst es neu ein. Ein
Passwort, das ohne Adresse gespeichert wurde, gilt nicht für eine später eingetragene Adresse. So geht
es nie an ein Ziel, für das es nicht gedacht war.

Die Sicherung enthält das Passwort nicht. Spielst du sie auf demselben Gerät ein, bleibt das jetzige
Passwort erhalten, solange der Broker gleich bleibt; auf einer neuen Installation oder bei einem
anderen Broker gibst du es neu ein. Die Vorschau der Wiederherstellung nennt ein geändertes MQTT-Ziel
(Schalter, Broker, Ereignisse, Discovery, CA-Datei) bei den sicherheitsrelevanten Änderungen.

### Mosquitto: Benutzer mit Schreibrecht nur auf das Präfix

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

Mit einem anderen Präfix heißt der Knoten der Discovery `ntp_gui_<präfix>` (Schrägstriche und
Bindestriche werden zu `_`), z. B. `homeassistant/+/ntp_gui_haus_zeitserver/#`. Ein Leserecht braucht
ntp-gui nicht.

## Home Assistant

Mit **Home-Assistant-Discovery** legt Home Assistant (MQTT-Integration eingerichtet) ein Gerät
„ntp-gui“ mit diesen Entitäten an: Gesamturteil, Zustand, Abweichung (s), Fehlerschranke (s), Stratum,
Referenz, Hinweise sowie die Binärsensoren GPS-Fix und Holdover. Alle lesen `<präfix>/state` und gelten
als nicht verfügbar, sobald `<präfix>/availability` auf `offline` steht – also auch, wenn ntp-gui
unerwartet wegfällt (Last Will).

Schaltest du die Discovery aus oder änderst das Themenpräfix oder den Broker, löscht ntp-gui die
Einträge des bisherigen Präfixes beim bisherigen Broker (leere retained Nachricht), solange die
Verbindung steht; mit dem neuen Präfix legt Home Assistant das Gerät neu an. Schaltest du MQTT ganz
aus, bleiben die Einträge stehen und das Gerät gilt als nicht verfügbar. War ntp-gui dabei nicht verbunden, löschst du sie im Broker selbst,
z. B. mit `mosquitto_pub -r -n -t homeassistant/sensor/ntp_gui/offset_s/config`.

Ohne Discovery gehen eigene Sensoren genauso:

```yaml
mqtt:
  sensor:
    - name: "Zeitserver Abweichung"
      state_topic: "ntp-gui/state"
      value_template: "{{ value_json['offset_s'] }}"
      unit_of_measurement: "s"
      availability_topic: "ntp-gui/availability"
  binary_sensor:
    - name: "Zeitserver GPS-Fix"
      state_topic: "ntp-gui/state"
      value_template: "{{ 'ON' if value_json['gps_fix'] == true else 'OFF' }}"
      availability_topic: "ntp-gui/availability"
```

Wer lieber ohne Broker arbeitet, liest den Zustand per REST: [Home Assistant](home-assistant.md).

## Fehlercodes

| Code | Bedeutung |
|---|---|
| `config` | Einstellung unvollständig oder ungültig |
| `dns` | Name des Brokers lässt sich nicht auflösen |
| `blocked` | Ziel nicht erlaubt (`OUTBOUND_TARGETS`, `mqtt://` nur im eigenen Netz) |
| `connect` | Broker nicht erreichbar |
| `timeout` | Zeitüberschreitung (10 s je Schritt) |
| `tls` / `tls_cert` | TLS gescheitert / Zertifikat nicht vertrauenswürdig |
| `ca` | CA-Datei fehlt oder ist ungültig |
| `auth` | Broker lehnt Benutzer oder Passwort ab |
| `refused` | Broker lehnt die Verbindung ab (z. B. Client-ID) |
| `protocol` | Broker antwortet nicht nach MQTT 3.1.1 oder schickt Unaufgefordertes |
| `too_large` | Broker schickt ein zu großes Paket |
| `closed` | Broker hat die Verbindung beendet |
| `leak` | Datenschutzfilter hat eine Nachricht zurückgehalten |

Fällt der Broker weg, versucht ntp-gui es nach 5 s erneut, dann mit wachsendem Abstand (10, 20, 40 …
Sekunden) bis höchstens 5 Minuten. Speichern der Einstellungen versucht es sofort wieder.

Per API: `POST /api/v1/mqtt/test` (Recht „verwalten“), Zustand in `GET /api/v1/status` unter `mqtt`
(ohne Broker) und in `GET /api/v1/notify` (mit Broker, ohne Zugangsdaten).
