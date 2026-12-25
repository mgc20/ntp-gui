# ntp-gui in Home Assistant

Home Assistant fragt den Zustand des Zeitservers einmal je Minute über `/api/v1/status` ab. Du brauchst keine
Zusatz-Integration. Hast du einen MQTT-Broker, geht es auch darüber: [MQTT](mqtt.md). Dort legt Home Assistant alle
Sensoren selbst an, auch „Zeit bereit“ und „Problem“, samt [Beispiel für eine Meldung](mqtt.md#home-assistant).

## 1. API-Schlüssel anlegen

Lege unter **Einstellungen → Dashboard & Zugang → API-Schlüssel** einen Schlüssel mit dem Recht
**nur lesen** an. Er wird nur einmal angezeigt. Trag ihn in `secrets.yaml` ein:

```yaml
ntpgui_auth: "Bearer ntpg_DEIN_SCHLUESSEL"
```

Ohne Dashboard-Passwort geht es auch ohne Schlüssel. Mit Schlüssel klappt es aber auch dann noch, wenn du später
ein Passwort setzt.

> **Der Schlüssel ist über `http://` im Netz mitlesbar.** Er zeigt Client-Adressen, Quellennamen und
> Einstellungen. Nimm darum [HTTPS](https.md) oder ein vertrauenswürdiges Netz, und je Programm einen eigenen
> Schlüssel.

## 2. REST-Sensoren (configuration.yaml)

```yaml
rest:
  - resource: http://zeitserver.lan:8080/api/v1/status
    headers:
      Authorization: !secret ntpgui_auth
    scan_interval: 60
    timeout: 10
    # Mit Reverse-Proxy (empfohlen, Schlüssel verschlüsselt):
    #   resource: https://zeitserver.example.lan/api/v1/status
    #   verify_ssl: true
    sensor:
      - name: "Zeitserver Abweichung"
        unique_id: ntpgui_offset
        # chrony liefert Sekunden – für die Anzeige in Mikrosekunden
        value_template: "{{ ((value_json.tracking.system_time_offset | float(0)) * 1000000) | round(1) }}"
        unit_of_measurement: "µs"
        state_class: measurement
        icon: mdi:clock-time-four-outline

      - name: "Zeitserver Stratum"
        unique_id: ntpgui_stratum
        value_template: "{{ value_json.tracking.stratum | int(16) }}"
        state_class: measurement
        icon: mdi:layers-triple-outline

      - name: "Zeitserver max. Fehler"
        unique_id: ntpgui_max_error
        # |Offset| + Root Dispersion + Root Delay / 2 – der größte mögliche Fehler
        value_template: >-
          {% set t = value_json.tracking %}
          {{ (((t.system_time_offset | float(0)) | abs + (t.root_dispersion | float(0))
              + (t.root_delay | float(0)) / 2) * 1000) | round(3) }}
        unit_of_measurement: "ms"
        state_class: measurement

      - name: "Zeitserver Frequenz"
        unique_id: ntpgui_frequency
        value_template: "{{ value_json.tracking.frequency_ppm | float(0) | round(3) }}"
        unit_of_measurement: "ppm"
        state_class: measurement

      - name: "Zeitserver Clients"
        unique_id: ntpgui_clients
        # Geräte, die seit dem Start von chronyd Zeit geholt haben
        value_template: "{{ value_json.client_count }}"
        availability: "{{ value_json.chrony_running }}"
        state_class: measurement
        icon: mdi:lan

      - name: "Zeitserver Anfragen gesamt"
        unique_id: ntpgui_requests_total
        # Zähler seit dem Start von chronyd, „Anfragen pro Minute“ siehe unten
        value_template: "{{ value_json.serverstats.ntp_packets_received }}"
        availability: "{{ value_json.serverstats.ntp_packets_received is number }}"
        state_class: total_increasing
        icon: mdi:counter

      - name: "Zeitserver erreichbare Quellen"
        unique_id: ntpgui_sources_reachable
        value_template: "{{ value_json.sources | selectattr('reach') | list | count }}"
        availability: "{{ value_json.chrony_running }}"
        state_class: measurement
        icon: mdi:server-network

      - name: "Zeitserver genutzte Quellen"
        unique_id: ntpgui_sources_used
        value_template: "{{ value_json.sources | selectattr('state', 'in', ['*', '+']) | list | count }}"
        availability: "{{ value_json.chrony_running }}"
        state_class: measurement
        icon: mdi:server-network

      - name: "Zeitserver Hinweise"
        unique_id: ntpgui_warnings
        # Anzahl der Warnungen und Störungen, wie das Badge im Dashboard
        value_template: >-
          {{ value_json.insights | selectattr('level', 'in', ['warn', 'crit']) | list | count }}
        state_class: measurement
        icon: mdi:alert-circle-outline

    binary_sensor:
      - name: "Zeitserver synchron"
        unique_id: ntpgui_synchronised
        value_template: "{{ value_json.tracking.synchronised | default(false) }}"
        device_class: connectivity

      - name: "Zeitserver GPS-Fix"
        unique_id: ntpgui_gps_fix
        # gpsd-Modus 2 = 2D-Fix, 3 = 3D-Fix
        value_template: "{{ (value_json.gps.mode | default(0) | int(0)) >= 2 }}"
        device_class: connectivity

      - name: "Zeitserver Update verfügbar"
        unique_id: ntpgui_update
        # nur mit eingeschaltetem Update-Hinweis (Einstellungen → Dashboard & Zugang)
        value_template: "{{ value_json.update.available | default(false) }}"
        device_class: update

  # Art der Referenz (GPS, PPS, PTP, NTP …), nie der Name einer Quelle
  - resource: http://zeitserver.lan:8080/api/v1/summary
    headers:
      Authorization: !secret ntpgui_auth
    scan_interval: 60
    timeout: 10
    sensor:
      - name: "Zeitserver Referenz"
        unique_id: ntpgui_reference
        value_template: "{{ value_json.reference or 'keine' }}"

  # CPU-Temperatur – weglassen, wenn dein Gerät keinen Sensor hat
  - resource: http://zeitserver.lan:8080/api/v1/temperature?range=3600&points=100
    headers:
      Authorization: !secret ntpgui_auth
    scan_interval: 60
    timeout: 10
    sensor:
      - name: "Zeitserver CPU-Temperatur"
        unique_id: ntpgui_cpu_temp
        value_template: "{{ value_json.celsius | round(1) }}"
        # nur der eingebaute Sensor, kein angeschlossener Fühler (w1)
        availability: "{{ value_json.celsius is number and value_json.sensor.kind != 'w1' }}"
        unit_of_measurement: "°C"
        device_class: temperature
        state_class: measurement

sensor:
  - platform: derivative
    name: "Zeitserver Anfragen pro Minute"
    unique_id: ntpgui_requests_per_min
    source: sensor.zeitserver_anfragen_gesamt
    unit_time: min
    time_window: "00:05:00"
    round: 1
```

Pass Adresse und Port an. Ohne GPS lässt du den Sensor „GPS-Fix“ weg.

Satellitenzahl und Position stehen hier absichtlich nicht: Ihr Verlauf kann verraten, wo das Gerät
steht.

## 3. Template-Sensoren

Sie machen aus den Werten lesbare Zustände, z. B. für eine Karte:

```yaml
template:
  - sensor:
      - name: "Zeitserver Zustand"
        unique_id: ntpgui_state
        state: >-
          {% if is_state('binary_sensor.zeitserver_synchron', 'off') %}
            nicht synchron
          {% elif states('sensor.zeitserver_stratum') | int(16) == 1 %}
            Stratum 1 ({{ states('sensor.zeitserver_referenz') }})
          {% else %}
            synchron, Stratum {{ states('sensor.zeitserver_stratum') }}
          {% endif %}
        icon: mdi:clock-check-outline

      - name: "Zeitserver Genauigkeit"
        unique_id: ntpgui_quality
        # grob wie die Ampel der Vollbild-Uhr: unter 1 ms sehr gut, unter 100 ms brauchbar
        state: >-
          {% set e = states('sensor.zeitserver_max_fehler') | float(999) %}
          {{ 'sehr gut' if e < 1 else ('gut' if e < 10 else ('brauchbar' if e < 100 else 'schlecht')) }}

  - binary_sensor:
      - name: "Zeitserver Abweichung zu groß"
        unique_id: ntpgui_offset_problem
        # 10 ms: für GPS/LAN viel. Nur über Internet-NTP eher 50 ms nehmen.
        state: "{{ (states('sensor.zeitserver_abweichung') | float(0)) | abs > 10000 }}"
        device_class: problem
        delay_on: "00:10:00"
```

## 4. Automation: Bescheid geben, wenn die Zeit nicht mehr stimmt

```yaml
automation:
  - alias: "Zeitserver nicht synchron"
    trigger:
      - platform: state
        entity_id: binary_sensor.zeitserver_synchron
        to: "off"
        for: "00:10:00"
    action:
      - service: notify.notify
        data:
          title: "Zeitserver"
          message: "Seit 10 Minuten nicht synchron – Dashboard → Quellen prüfen."
```

ntp-gui kann das auch selbst melden, z. B. per Webhook an Home Assistant
([Benachrichtigungen](../handbuch/benachrichtigungen.md)).

## Gut zu wissen

- **Nur ein Sensor?** Dann reicht `/api/v1/time` mit `synchronised`, `accuracy`, `stratum` und `source_kind`. Mit
  „Vollbild-Uhr ohne Anmeldung“ geht das ohne Schlüssel.
- **Einheiten:** Zeiten sind Sekunden, Frequenzen ppm.
- **Stabil:** In Version 1.x kommen unter `/api/v1` höchstens Felder dazu. Alle Endpunkte listet `GET /api/v1`.
