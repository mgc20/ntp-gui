# Einrichten

Der kürzeste Weg steht in der [README](../../README.md#schnellstart). Hier geht es um alles darüber hinaus.

## Eine Compose-Datei für alles

[`docker-compose.all-in-one.yml`](../../docker-compose.all-in-one.yml) enthält alle Optionen. Eingeschaltet ist nur,
was jeder braucht: Zeit aus dem Internet mit NTS, Zeitserver für alle privaten Netze, Host-Netzwerk und Healthcheck.
Der Rest steht als auskommentierter Block mit Erklärung darunter.

```bash
mkdir ntp-gui && cd ntp-gui
curl -fsSLo docker-compose.yml \
  https://raw.githubusercontent.com/mgc20/ntp-gui/main/docker-compose.all-in-one.yml
docker compose up -d
```

1. Öffne im Dashboard **Uhr & Hardware → Hardware**. Dort steht, welche Blöcke zu deinem Gerät passen.
2. Kommentiere sie ein. Optionszeilen beginnen mit `#` und **zwei** Leerzeichen (`      #  - NET_ADMIN`). Lösche genau
   diese drei Zeichen, dann stimmt die Einrückung. Zeilen mit nur einem Leerzeichen sind Erklärungen und bleiben.
3. Führe `docker compose up -d` aus. Ein reiner Neustart reicht nicht, denn Docker vergibt Geräte und Rechte nur beim
   Erzeugen des Containers.

Blöcke gibt es für Bridge-Netzwerk, einzelne Geräte, GPS, PTP, NTS-Server hinter einem Reverse Proxy, zwei Server als
gegenseitigen Ersatz, Passwort, Nur-Lesen-Betrieb, anderen Port und das spätere Einstecken von Geräten.

Umgebungsvariablen sind **Startwerte**. Was du im Dashboard speicherst, hat Vorrang.

## Warum `SYS_TIME`?

Nur mit diesem Recht darf chronyd die Uhr stellen. Fehlt es, startet ntp-gui chronyd mit `-x`: Er verteilt weiter Zeit,
stellt die Uhr aber nicht. Die Genauigkeit hängt dann allein am Host.

**Wichtig:** Container teilen sich die Uhr mit dem Host. ntp-gui stellt mit `SYS_TIME` also die Uhr des **Hosts**. Nimm
dafür eine eigene VM oder ein eigenes Gerät, keinen Docker-Host mit anderen Diensten.

## Geräte später einstecken (Hotplug)

Ein Gerät unter `devices:` muss beim Start vorhanden sein. Sonst bricht `docker compose up` mit „error gathering device
information“ ab. Ein später eingestecktes Gerät sieht der Container nie. Der Hotplug-Block der All-in-one-Datei hängt
stattdessen `/dev` ein und erlaubt nur diese Gerätetypen:

| Regel | Geräte |
|---|---|
| `c 166:* rwm` | `ttyACM*`: USB-GPS wie VK-162 |
| `c 188:* rwm` | `ttyUSB*`: GPS hinter einem USB-Seriell-Adapter |
| `c 204:* rwm` | `ttyAMA*`: serielle Schnittstelle des Raspberry Pi |
| `c ${PPS_MAJOR:-136}:* rwm` | `/dev/ppsN`: PPS-Signal |
| `c ${PTP_MAJOR:-0}:* rwm` | `/dev/ptpN`: Uhr der Netzwerkkarte |
| `c 4:* rwm` (optional) | `ttyS*`: etwa Mini-UART am Pi 3/4. Gibt auch die virtuellen Konsolen frei. |

Die Nummern für PPS und PTP vergibt der Kernel beim Booten. Die Hardware-Seite zeigt sie an. Trag sie in eine `.env`
neben der Compose-Datei ein, etwa `PPS_MAJOR=245` und `PTP_MAJOR=246`. Ohne `.env` startet der Container, aber PPS und
PTP bleiben gesperrt.

**Nie `c *:* rwm` setzen:** Damit wäre auch `/dev/watchdog` offen, und schon das Öffnen kann den Host neu starten.

Fehlt ein eingestelltes Gerät, sucht ntp-gui es alle 30 Sekunden. Hotplug gibt es nur auf Linux-Hosts, nicht mit Docker
Desktop.

## Willkommens-Assistent

Beim ersten Start fragt er, ob du neu einrichten oder [von einem alten Gerät umziehen](sichern.md#umziehen) willst. Sonst führt er in fünf Schritten durch Prüfung, Zeitquellen, GPS, Clients und Benachrichtigung. Jeder Schritt
ist freiwillig, gespeichert wird nur mit **Übernehmen**. Danach zeigt die Übersicht eine Checkliste. Du findest den
Assistenten jederzeit unter **Einstellungen → Einrichtung**. Nichts davon verlässt den Server.

## Hardware-Check

**Uhr & Hardware → Hardware** zeigt, was auf deinem Gerät geht, was eine Änderung braucht und was nicht geht. Bei „geht
mit Änderung“ steht der fertige Ausschnitt für Compose-Datei, `.env` oder Boot-Konfiguration daneben. Der Check liest nur
und läuft alle 5 Minuten. Erkannt werden:

| Bereich | Was |
|---|---|
| GPS-Empfänger | Modell und Anschluss (USB, USB-Seriell, UART). Daraus folgt, ob PPS möglich ist. |
| PPS | Weg des Impulses und ob gerade Impulse ankommen |
| PTP | Treiber, Hardware-Zeitstempel und PTP-Uhr je Netzwerkkarte |
| Plattform | Pi-Modell, VM, Docker Desktop, WSL, Host- oder Bridge-Netz |
| Rechte | `SYS_TIME`, `NET_ADMIN`, `NET_RAW`, eingehängtes `/dev` |
| RTC | Echtzeituhr und ihre Abweichung. Ohne RTC startet ein Pi mit falscher Zeit. |
| Pi-Zustand | Unterspannung, gedrosselter Takt, Lüfter |

Beispiel VK-162: „USB-GPS: geht“, aber „GPS + PPS: geht nicht“. Über seinen USB-Anschluss kommt kein Sekundenimpuls an.

## Bedienung

| Bereich | Inhalt |
|---|---|
| Übersicht | Hinweise, Zeitfluss mit den letzten 24 Stunden, „Tag abspielen“, Zeitleiste, Dienste |
| Zeitquellen | jede Quelle mit Zustand und Grund, Quellen-Bewertung |
| GPS | Empfang, Kalibrierung, Störungen |
| Clients | wer fragt, wie genau die Uhren gehen, Einrichten und Fehlersuche |
| Uhr & Hardware | Uhrqualität, Hardware, PTP, Anzeigen |
| System | Diagnose, Benachrichtigungen, Meine Server, Bericht, Einstellungen, Einrichtung |
| Hilfe | alle Erklärungen mit Suche |

- **Tasten:** `g o` Übersicht, `g s` Zeitquellen, `g g` GPS, `g c` Clients, `g u` Uhr & Hardware, `g y` System, `/` Suche,
  `?` alle Kürzel.
- **Diagramme:** Maus, Finger oder Pfeiltasten zeigen denselben Zeitpunkt in allen Diagrammen. Esc blendet das aus.
- **Farben:** Zustände sind auch ohne Farbe erkennbar: synchron flach, Warnung schraffiert, Fehler kariert, Freilauf
  gepunktet, ohne Daten grau gestreift.
- **Browser-Tab:** Symbol und Titel zeigen den Zustand und die Zahl der Hinweise. Der Schalter steht unter
  **Einstellungen → Dashboard & Zugang** und gilt nur für diesen Browser.
- **Sprache:** Deutsch oder Englisch (Beta), umschaltbar oben rechts. Fehlt eine Übersetzung, steht dort der deutsche Text.
- Eine Quelle ohne Messung zeigt „–“ statt 0. Ihre Linie endet beim Ausfall.
