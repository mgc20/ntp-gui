# Lebenszeichen empfangen

ntp-gui warnt, wenn sich ein eigener Server oder eine Aufgabe nicht mehr meldet, etwa das nächtliche Backup. Der andere
Rechner ruft dafür regelmäßig eine geheime Adresse auf. ntp-gui fragt nie selbst nach und muss ihn nicht erreichen.

Ab Werk ist das **aus**. Den umgekehrten Weg, ntp-gui meldet sich bei einem Wächter, beschreibt
[Lebenszeichen an einen Wächter](zeitwaechter.md).

## Einrichten

1. Öffne **System → Benachrichtigungen → Lebenszeichen empfangen** und klick auf **+ Lebenszeichen**.
2. Trag die Werte ein:

   | Feld | Bedeutung |
   |---|---|
   | **Name** | nur für dich, z. B. „Backup NAS“ |
   | **Erwartet alle** | Abstand zwischen zwei Aufrufen, 1 Minute bis 35 Tage, Standard 1 Tag |
   | **Nachfrist** | so lange wartet ntp-gui zusätzlich, 1 Minute bis 1 Tag, Standard 30 Minuten |

3. Kopier die Adresse. Sie wird nur dieses eine Mal angezeigt.
4. Lass den anderen Rechner sie nach jedem Lauf aufrufen.

Höchstens 16 Einträge sind möglich. Aufs Handy kommt die Warnung nur mit einem
[Benachrichtigungskanal](../handbuch/benachrichtigungen.md), sonst steht sie nur im Ereignisprotokoll.

## Beispiele

In den Beispielen steht `TOKEN` für die 32 Zeichen aus deiner Adresse.

**Skript oder Cron** (meldet auch einen Fehler):

```sh
if /usr/local/bin/backup.sh; then
  curl -fsS -m 10 -o /dev/null http://192.168.1.10:8080/ping/TOKEN
else
  curl -fsS -m 10 -o /dev/null http://192.168.1.10:8080/ping/TOKEN/fail
fi
```

**Zweites ntp-gui:** Trag dort unter **Einstellungen → Dashboard & Zugang → Lebenszeichen: Adresse** die Adresse
`http://192.168.1.10:8080/ping/TOKEN` ein. Es meldet sich jede Minute. Gut passen 5 Minuten bei **Erwartet alle** und 5 Minuten
**Nachfrist**.

## Aufrufe

| Aufruf | Wirkung |
|---|---|
| `/ping/TOKEN` | gutes Lebenszeichen, die Frist beginnt neu |
| `/ping/TOKEN/fail` | meldet sofort einen Fehler, die Frist läuft weiter |

`GET`, `HEAD` und `POST` gehen. Einen mitgeschickten Inhalt liest ntp-gui nicht. Die Antwort ist `200` mit `ok`, bei jeder
anderen Adresse `404`. Eine Anmeldung ist nicht nötig, auch nicht mit gesetztem Passwort oder `WEB_READONLY=true`. Ist das
Dashboard gesperrt, weil noch ein Passwort fehlt, gilt keine Adresse.

## Zustände

| Zustand | Bedeutung |
|---|---|
| wartet | noch kein Aufruf seit dem Anlegen oder dem Neustart des Rechners |
| gut | der letzte Aufruf kam rechtzeitig |
| fehlt | Frist und Nachfrist sind vorbei |
| meldet Fehler | der letzte Aufruf war `/fail` |
| unklar | die Frist lief ab, während ntp-gui aus war |

- Je Vorfall kommt **eine** Meldung der Art „Lebenszeichen“, danach „wieder da“.
- Startet ntp-gui neu, läuft die Frist weiter. War sie schon abgelaufen, gibt es einmal die volle Frist.
- Startet der Rechner von ntp-gui neu, beginnt die Frist von vorn. Beim dritten Neustart ohne Aufruf dazwischen kommt eine
  Meldung.
- Ein Sprung der Uhrzeit löst keinen Alarm aus.

## Sicherheit und Datenschutz

- **Die Adresse ist geheim.** Wer sie kennt, kann ein Lebenszeichen senden, sonst nichts. Ist sie verloren oder bekannt
  geworden, wähle **Neue Adresse erzeugen**. Die alte gilt dann nicht mehr.
- Gespeichert ist nur ein Prüfwert der Adresse. Log, Ereignisse und Diagnosepaket enthalten sie nie.
- In Ereignissen und Benachrichtigungen steht statt des Namens ein Kürzel wie `h1`. Woher ein Aufruf kam, speichert
  ntp-gui nicht.
- Die **Sicherung** enthält keine Lebenszeichen. Auf einem neuen Gerät legst du sie neu an.
- Ein **Reverse Proxy** kann die Adresse protokollieren. Verlangt er selbst eine Anmeldung, nimm `/ping/` davon aus.
- Über `http://` ist die Adresse im Netz lesbar. Außerhalb deines Netzes nimm [HTTPS](https.md).

## API

Unter `/api/v1/pings` liest du die Einträge (Recht `read`), ohne Adresse. Mit Recht `admin` legst du sie an und änderst sie:

```sh
curl -H "Authorization: Bearer ntpg_…" -H "Content-Type: application/json" \
  -d '{"name": "Backup NAS", "interval_s": 86400, "grace_s": 1800}' http://192.168.1.10:8080/api/v1/pings
```

| Endpunkt | Wirkung |
|---|---|
| `POST /api/v1/pings` | anlegen, mit `id` ändern. Nur beim Anlegen enthält die Antwort `token` und `path`. |
| `POST /api/v1/pings/token` | neue Adresse erzeugen, Body `{"id": "…"}` |
| `POST /api/v1/pings/delete` | löschen, Body `{"id": "…"}` |

Ungültige Werte liefern `422` mit dem Code `PING_INVALID`.
