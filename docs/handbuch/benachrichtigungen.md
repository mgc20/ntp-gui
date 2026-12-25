# Benachrichtigungen

Unter **Meldungen** legst du Kanäle an. Je Kanal wählst du, ab welcher Stufe und für welche Themen er
Nachrichten bekommt. Höchstens 10 Kanäle sind möglich. **Ohne Kanal verlässt nichts den Server.**

**Anlegen und Test senden** prüft den Kanal gleich, das Ergebnis steht danach in seiner Karte. **Nur anlegen** sendet
nichts. Name, Arten, Pause und Grenze findest du unter **Mehr Einstellungen**.

| Kanal | Adresse | Thema oder Schlüssel | Token |
|---|---|---|---|
| ntfy | `https://ntfy.sh` oder dein Server | langes, zufälliges Thema (**Thema würfeln**) | optional |
| Gotify | `http://gotify.lan` | – | App-Token (Pflicht) |
| Webhook | beliebige Adresse | – | optional: Schlüssel für die Signatur |
| Apprise-API | `http://apprise:8000` | Schlüssel einer gespeicherten Konfiguration | oder direkt Apprise-URLs |
| E-Mail | Mailserver, Port, Verschlüsselung | Absender, bis zu 5 Empfänger | optional: Benutzer und Passwort |

Bei ntfy, Gotify und Apprise trägst du nur die Server-Adresse ein.

- **Weniger Wiederholungen:** Dieselbe Meldung kommt höchstens einmal je eingestelltem Zeitraum. „Behoben“ nennt die Dauer.
  „Kritisch“ kommt immer sofort.
- **Zustellung:** Bei Fehlern versucht ntp-gui es nach 30 s, 2 min und 10 min erneut. Danach verwirft es die Nachricht und
  notiert das im Ereignisprotokoll.
- **Grenze:** 30 Nachrichten je Stunde und Kanal. „Kritisch“ hat eine eigene Grenze von 30.
- **Link zum Dashboard:** Setz `NOTIFY_DASHBOARD_URL=http://zeitserver.lan:8080/`.
- **Neustart:** Offene Meldungen bleiben erhalten. War der Container länger als 21 Stunden aus, meldet er ein bestehendes
  Problem neu.

## Datenschutz und Sicherheit

- Nachrichten enthalten keine Koordinaten, keine öffentlichen IP-Adressen und keine Rechnernamen. LAN-Adressen stehen nur mit
  `NOTIFY_LAN_ADDRESSES=true` darin. Namen, die du Clients selbst gibst, stehen in Meldungen zu diesem Client.
- Kanäle anlegen darf nur, wer Verwaltungsrecht hat.
- Tokens zeigt das Dashboard nie wieder an. Sie fehlen auch im Diagnosepaket und in Sicherungen. Über `http://` gehen sie nur
  an Adressen im eigenen Netz. Änderst du das Ziel, gib das Token neu ein.
- **Gesperrte Ziele:** Link-local- und Metadaten-Adressen immer, der eigene Rechner (Loopback) ab Werk. Steuern kannst du das
  mit [`OUTBOUND_TARGETS`](einstellungen.md#dashboard). Weiterleitungen und Proxys aus der Umgebung nutzt ntp-gui nicht.

Auf einem VPS sperr die Metadaten-Dienste zusätzlich am Host:

```bash
iptables -I DOCKER-USER -d 169.254.0.0/16 -j DROP
```

## E-Mail

ntp-gui sendet reine Text-Mails über deinen Mailserver: SMTPS (465), STARTTLS (587) oder unverschlüsselt (25). Unverschlüsselt
geht nur im eigenen Netz, ein Passwort ist dann dort lesbar. Uhrzeiten im Text stehen in Ortszeit des Servers. Auf Wunsch kommt
morgens ab 6 Uhr eine **Tageszusammenfassung**, Standard ist aus. Details: [E-Mail](../integrationen/e-mail.md).

## Webhook

ntp-gui sendet `POST` mit JSON: `source` („ntp-gui“), `version` (1), `title`, `text`, `level` (info/warn/crit), `kind`, `time`
(Unix-Zeit), `resolved`, `duration_s` (bei „behoben“), optional `link`, `suppressed`, `event_id` und `test`.

Mit Signatur-Schlüssel kommt der Kopf `X-NTPGUI-Signature: sha256=<hex>` dazu: HMAC-SHA256 über den unveränderten Body. Zum
Prüfen:

```bash
printf '%s' '{"source":"ntp-gui","test":true}' | openssl dgst -sha256 -hmac geheim
# sha256=aa6b045120327114063405a2160f1f0e2257424dfb0c0a0728d2881de0104c6e
```

## Telegram, Matrix und andere über Apprise

Ergänze den Container in der Compose-Datei:

```yaml
services:
  apprise:
    image: caronc/apprise:latest
    restart: unless-stopped
    volumes:
      - apprise-config:/config
volumes:
  apprise-config:
```

1. Speichere in der Apprise-Oberfläche die Ziele unter einem Schlüssel wie `ntp`, etwa `tgram://bottoken/chatid`.
2. Leg in ntp-gui einen Kanal **Apprise-API** mit `http://apprise:8000` und Schlüssel `ntp` an.

Mit `network_mode: host` erreicht ntp-gui den Namen `apprise` nicht. Gib Apprise dann `ports: ["127.0.0.1:8000:8000"]`, setz
`OUTBOUND_TARGETS=loopback` und trag `http://127.0.0.1:8000` ein.

Mach die Apprise-API nie öffentlich erreichbar: Sie sendet selbst an beliebige Ziele, die Sperren von ntp-gui gelten dort
nicht.

## Lebenszeichen

Fällt der ganze Rechner aus, kann ntp-gui nichts mehr melden. Dafür gibt es das Lebenszeichen: ntp-gui ruft regelmäßig die
Adresse deines Wächters auf, etwa Uptime Kuma oder Healthchecks. Bleibt der Aufruf aus, schlägt der Wächter Alarm.

Trag die Adresse unter **Einstellungen → Dashboard & Zugang → Lebenszeichen: Adresse** ein. Leer heißt aus, das ist der
Standard. Der Abstand ist 60 s (30–3600 s). Dauert eine kritische Störung länger als 2 Minuten, meldet ntp-gui sie dem Wächter
sofort.

Gesendet wird nur der Aufruf, ohne Daten. Ein Wächter im Internet sieht aber deine öffentliche IP-Adresse. Die Adresse enthält
den Schlüssel des Wächters und gilt deshalb als Geheimnis. **Jetzt senden** testet es. Anleitung:
[Lebenszeichen](../integrationen/zeitwaechter.md).

### Lebenszeichen empfangen

Umgekehrt warnt ntp-gui, wenn sich ein eigener Server oder eine Aufgabe nicht mehr meldet, etwa ein Backup. Leg unter
**Meldungen → Lebenszeichen empfangen** einen Eintrag an und lass die angezeigte Adresse regelmäßig aufrufen.
Die Adresse ist geheim und wird nur einmal angezeigt. Standard ist aus. Anleitung:
[Lebenszeichen empfangen](../integrationen/lebenszeichen-empfangen.md).

## MQTT

Unter **Einstellungen → Dashboard & Zugang → MQTT an eigenen Broker** schickst du den Zustand an Mosquitto, Home Assistant oder
Node-RED. Standard ist aus.

| Topic | Inhalt |
|---|---|
| `<präfix>/state` | alle 60 s die Felder von [`/api/v1/summary`](api.md#status-für-meine-server) ohne `ready`, `own_source` und `place` |
| `<präfix>/availability` | `online` oder `offline` |
| `<präfix>/event` | optional: neue Ereignisse |

ntp-gui **sendet nur** und nimmt keine Befehle an. Bei `mqtts://` prüft es das Zertifikat immer, `mqtt://` geht nur im eigenen
Netz. **Verbindung testen** steht auf der Seite Meldungen. Anleitung mit Home Assistant und Rechten für Mosquitto:
[MQTT](../integrationen/mqtt.md).
