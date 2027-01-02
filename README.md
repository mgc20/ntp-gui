<p align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/graphics/banner-dark.svg">
  <img alt="ntp-gui – Zeitserver-Appliance für das LAN" src="docs/graphics/banner-light.svg">
</picture>
</p>

<p align="center">
  <a href="https://github.com/mgc20/ntp-gui/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/mgc20/ntp-gui/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/mgc20/ntp-gui/releases/latest"><img alt="Release" src="https://img.shields.io/badge/release-v1.22.0-0969da"></a>
  <img alt="Plattformen" src="https://img.shields.io/badge/platform-amd64%20%7C%20arm64-1a7f37">
  <img alt="Image" src="https://img.shields.io/badge/image-ghcr.io-8250df">
  <a href="LICENSE"><img alt="Lizenz: MIT" src="https://img.shields.io/badge/license-MIT-59636e"></a>
</p>

<p align="center">
  <a href="#schnellstart">Schnellstart</a> ·
  <a href="#häufige-aufbauten">Häufige Aufbauten</a> ·
  <a href="#datenschutz">Datenschutz</a> ·
  <a href="#aktualisieren">Aktualisieren</a> ·
  <a href="#wenn-etwas-nicht-klappt">Hilfe</a> ·
  <a href="docs/handbuch/README.md">Handbuch</a> ·
  <a href="ROADMAP.md">Roadmap</a> ·
  <a href="CONTRIBUTING.md">Mitmachen</a>
</p>

ntp-gui ist ein Zeitserver für dein eigenes Netz. Er läuft als ein Docker-Container auf einem Raspberry Pi, einem Mini-PC oder
in einer VM. Deine Geräte holen die Uhrzeit bei ihm statt aus dem Internet. Alles stellst du im Browser ein.

**Wozu?** Deine Geräte haben eine gemeinsame, geprüfte Zeit. Mit einem GPS-Empfänger läuft sie auch ohne Internet. Und du siehst,
welches Gerät falsch geht.

- **Ein Container:** Zeitserver (chrony), GPS (gpsd), PTP (linuxptp) und Dashboard
- **Alles im Dashboard:** Zeitquellen, NTS, GPS, Zugang und Benachrichtigungen, mit Vorschau vor dem Speichern
- **Erklärt sich selbst:** ⓘ an jedem Wert. Hinweise sagen, was los ist und was du tun kannst.
- **Geschützte Zeit:** NTS mit Servern von PTB, Cloudflare oder Netnod, auf Wunsch auch für dein eigenes Netz
- **GPS ab etwa 15 €:** kalibriert sich selbst und erkennt gestörte oder gefälschte Signale
- **Blick auf deine Geräte:** wie genau ihre Uhren gehen, dazu Fehlersuche und fertige Einstellungen
- **Meldet sich:** per ntfy, Gotify, E-Mail, Webhook, Apprise oder MQTT
- **Für dein Monitoring:** API, Prometheus, Grafana, Home Assistant, Nagios, Uptime Kuma
- **Bleibt bei dir:** keine Cloud, kein Konto, keine Statistik an den Hersteller

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/dashboard-dark.png">
  <img alt="Übersicht von ntp-gui: Hinweise zum aktuellen Zustand, Kennzahlen und Verlaufsdiagramme" src="docs/screenshots/dashboard-light.png">
</picture>

## So funktioniert's

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/graphics/architecture-dark.svg">
  <img alt="Architektur: Internet-NTP, GPS und PTP speisen chronyd im Container, der die Zeit per NTP ins LAN verteilt" src="docs/graphics/architecture-light.svg">
</picture>

chrony vergleicht alle Zeitquellen, wählt die besten und stellt damit die Uhr. Deine Geräte fragen ntp-gui per NTP auf Port 123.
Welche Adresse sie fragen sollen, sagt ihnen dein DHCP-Server.

### Was brauchst du?

Jede Stufe baut auf der vorigen auf. **Für die meisten Heimnetze reicht NTP mit NTS.**

| Aufbau | Genauigkeit | Hardware | Wann sinnvoll |
|---|---|---|---|
| **NTP aus dem Internet** | 1–50 ms | keine | PCs, Server, Smart Home, Logs, Zertifikate |
| **+ NTS** | wie oben | keine | dieselbe Genauigkeit, aber gegen gefälschte Zeit geschützt. Empfohlen. |
| **+ USB-GPS ohne PPS** | 1–10 ms | etwa 15 €, etwa VK-162 | ohne Internet, bei Mobilfunk oder Satellit, als Reserve. **Nicht** genauer als NTP über Festnetz. |
| **+ GPS mit PPS** | unter 1 µs | 30–60 €, GPS-HAT oder Modul | Messaufbauten, Audio und Video über IP, Basis für PTP |
| **+ PTP** | unter 1 µs im LAN | Netzwerkkarte mit Hardware-Zeitstempeln | nur mit GPS + PPS und Geräten, die PTP sprechen |

### Kurz erklärt

- **NTP:** Der Standard, mit dem Geräte die Uhrzeit abfragen. Fast jedes Gerät kann das.
- **Stratum:** Abstand zur Referenzuhr. GPS ist 0, ein Server daran 1, dessen Clients 2.
- **NTS:** NTP mit Verschlüsselungstechnik. Es schützt vor gefälschten Antworten, macht die Zeit aber nicht genauer.
- **PPS:** Ein elektrischer Impuls genau zur vollen Sekunde. Erst er macht GPS auf Mikrosekunden genau.
- **PTP:** Zeitverteilung, bei der die Netzwerkkarte die Pakete stempelt. Sie braucht passende Hardware auf beiden Seiten.

Alles Weitere erklärt das Dashboard unter **Hilfe**.

## Schnellstart

Du brauchst einen Rechner mit Docker, am besten nur für diese Aufgabe. **Der Container stellt die Uhr des ganzen Rechners.** Nimm
also keinen Host, auf dem noch andere wichtige Dienste laufen.

**Am schnellsten** geht es mit dem Skript, unter Debian, Ubuntu und Raspberry Pi OS (64 Bit):

```bash
curl -fsSLO https://raw.githubusercontent.com/mgc20/ntp-gui/main/scripts/install.sh && sudo bash install.sh
```

Es installiert Docker, falls es fehlt, schaltet den alten Zeitdienst aus und startet ntp-gui. Mit `--gps` nutzt es gleich deinen
USB-Empfänger. Noch einmal gestartet, aktualisiert es ntp-gui. Mehr zeigt `--hilfe`. In Proxmox hilft die
[Anleitung für die VM](docs/integrationen/proxmox.md).

Danach geht es bei Schritt 3 weiter. Von Hand:

**1. Port 123 freimachen.** Läuft auf dem Rechner schon ein Zeitdienst, schalte ihn ab. Er würde sonst den Port belegen oder
ebenfalls an der Uhr drehen:

```bash
sudo systemctl disable --now systemd-timesyncd
sudo systemctl disable --now chrony        # nur falls installiert
```

**2. Starten.**

```bash
mkdir ntp-gui && cd ntp-gui
curl -fsSLo docker-compose.yml \
  https://raw.githubusercontent.com/mgc20/ntp-gui/main/docker-compose.all-in-one.yml
docker compose up -d
```

**3. Einrichten.** Öffne `http://<host>:8080`. Der Assistent führt dich in wenigen Minuten durch Zeitquellen, GPS, Clients und
Benachrichtigung. Du kannst jeden Schritt überspringen.

**4. Passwort setzen.** Ohne Passwort kann jedes Gerät im Netz alles ändern. Vergib eins unter **Einstellungen → Dashboard &
Zugang**.

**5. Prüfen.** Die Übersicht zeigt nach etwa einer Minute „Synchron“. Von einem anderen Rechner aus:

```bash
ntpdate -q <host>                                      # oder
chronyd -Q -t 5 "server <host> iburst maxsamples 1"
```

Ohne Compose geht es auch:

```bash
docker run -d --name ntp-gui \
  -p 123:123/udp -p 8080:8080 \
  --cap-add SYS_TIME \
  -v ntp-gui-daten:/var/lib/chrony \
  -e TZ=Europe/Berlin \
  -e NTP_POOLS=de.pool.ntp.org \
  -e ALLOW_NETWORKS=192.168.0.0/16 \
  ghcr.io/mgc20/ntp-gui:latest
```

Zwei Dinge sind wichtig:

- **`SYS_TIME`** erlaubt dem Container, die Uhr zu stellen. Ohne dieses Recht verteilt er die Zeit nur, und die Genauigkeit hängt
  allein am Rechner.
- **Das Volume für `/var/lib/chrony`** speichert Einstellungen und Verlauf. Ohne sind sie nach dem nächsten Update weg.

## Häufige Aufbauten

Die Datei [`docker-compose.all-in-one.yml`](docker-compose.all-in-one.yml) enthält für jeden Aufbau einen auskommentierten Block.
**Uhr & Hardware → Hardware** zeigt dir, welche davon zu deinem Gerät passen. Nach jeder Änderung an der Datei führst du
`docker compose up -d` aus. Mehr dazu: [Einrichten](docs/handbuch/einrichtung.md).

Fertige Vorlagen:

| Datei | Wofür |
|---|---|
| [`docker-compose.yml`](docker-compose.yml) | nur Zeit aus dem Internet |
| [`docker-compose.all-in-one.yml`](docker-compose.all-in-one.yml) | alle Optionen zum Einkommentieren |
| [`docker-compose.gps.yml`](docker-compose.gps.yml) | mit GPS-Empfänger |
| [`docker-compose.pi-gps.yml`](docker-compose.pi-gps.yml) | Raspberry Pi mit USB-GPS |
| [`docker-compose.ptp.yml`](docker-compose.ptp.yml) | PTP |
| [`docker-compose.vps.yml`](docker-compose.vps.yml) | Server im Internet |

### Zeit an alle Geräte verteilen

Trag die Adresse von ntp-gui in deinem Router oder DHCP-Server als **NTP-Server** ein (DHCP-Option 42). Beispiel für dnsmasq und
Pi-hole:

```
dhcp-option=42,192.168.1.10
```

Anleitungen für andere DHCP-Server, FRITZ!Box, OPNsense, UniFi und Windows Server stehen unter
[Clients](docs/handbuch/clients.md#per-dhcp-verteilen-option-42).

Einzelne Rechner stellst du mit **Geräte → Gerät einrichten** um. Dort gibt es fertige Einstellungen für Linux,
Windows, cloud-init und Ansible.

**Geräte ignorieren deinen Zeitserver?** Viele Fernseher, Kameras und PCs fragen fest eingebaute Namen. Unter **Geräte →
Gerät einrichten → Gerät ignoriert den Router** gibt es Anleitungen für AdGuard Home, Pi-hole, OPNsense, MikroTik,
OpenWrt und UniFi. **Wichtig:** Nimm dabei ntp-gui selbst aus, sonst fragt es am Ende sich selbst. Mehr: [Zeitserver erzwingen](docs/handbuch/erzwingen.md).

### Geschützte Zeit mit NTS

Setz unter **Einstellungen → Quellen** bei einer Quelle den Haken **NTS** oder nimm eine Vorlage. In der Compose-Datei:

```yaml
environment:
  NTP_NTS_SERVERS: "ptbtime1.ptb.de,ptbtime2.ptb.de,nts.netnod.se,time.cloudflare.com"
```

Nimm mindestens zwei, besser drei verschiedene Betreiber. Dann fällt eine falsche Quelle auf. ntp-gui muss TCP-Port 4460 nach außen
erreichen. Wie du selbst NTS anbietest, auch hinter einem Reverse Proxy, steht unter [NTS](docs/handbuch/nts.md).

### Raspberry Pi mit GPS

1. Steck einen USB-Empfänger wie den VK-162 an und stell ihn ans Fenster.
2. Schau mit `ls -l /dev/ttyACM*` nach, wie er heißt.
3. Folge den Hinweisen oben in [`docker-compose.pi-gps.yml`](docker-compose.pi-gps.yml) und starte:

   ```bash
   docker compose -f docker-compose.pi-gps.yml up -d
   ```

Der erste Fix kann 15 Minuten dauern. Danach misst ntp-gui etwa 6 Stunden lang, wie viel zu spät das GPS über USB ankommt, und
korrigiert das selbst. Bis dahin steht es auf „nicht kombiniert“, das ist normal.

**Lass die Internet-Quellen eingetragen.** ntp-gui braucht sie als Vergleich. Solange sie genauer sind, nutzt chrony sie. Fallen
sie aus, übernimmt das GPS von selbst.

Kalibrieren, PPS mit GPS-HAT, Empfang verbessern und Störungen: [GPS](docs/handbuch/gps.md). Was du kaufen kannst: [Welche Hardware?](docs/handbuch/hardware.md).

### Server im Internet (VPS)

Nimm [`docker-compose.vps.yml`](docker-compose.vps.yml) und folge der [VPS-Anleitung](docs/integrationen/vps.md).

**Achtung:** Ein Dashboard ohne Passwort im Internet kann jeder übernehmen. Die Vorlage verlangt deshalb ein Passwort und lässt das
Dashboard nur auf dem Server selbst erreichbar. Öffne `ALLOW_NETWORKS` erst, wenn du wirklich fremde Clients bedienen willst. Was
dann gilt, steht unter [Öffentlich erreichbarer Zeitserver](docs/handbuch/einstellungen.md#öffentlich-erreichbarer-zeitserver).

### Dashboard mit HTTPS

ntp-gui spricht nur HTTP. Dein Passwort geht dann lesbar durchs Netz. Ein Reverse Proxy davor löst das. Fertige Beispiele für Caddy,
Nginx Proxy Manager, Zoraxy und Traefik: [HTTPS](docs/integrationen/https.md).

### Benachrichtigungen aufs Handy

Leg unter **Meldungen** einen Kanal an, zum Beispiel ntfy, und schick eine Testnachricht. Du wählst, ab welcher Stufe und
für welche Themen er meldet.

Fällt der ganze Rechner aus, kann ntp-gui nichts mehr senden. Dafür gibt es das **Lebenszeichen**: Uptime Kuma oder Healthchecks
schlägt Alarm, wenn es ausbleibt. Umgekehrt kann ntp-gui warnen, wenn sich ein anderer Server oder dein Backup nicht mehr meldet, siehe
[Lebenszeichen empfangen](docs/integrationen/lebenszeichen-empfangen.md). Mehr: [Benachrichtigungen](docs/handbuch/benachrichtigungen.md).

### Mehrere Server für mehr Ausfallsicherheit

Verteil die Adressen aller Server per DHCP. Unter **Meine Server** siehst du sie auf einer Seite: wer
bereit ist, wie weit die Uhren auseinanderliegen und wer bei einem Ausfall übernimmt, siehe
[Status für meine Server](docs/handbuch/api.md#status-für-meine-server).

Sollen sie auch ohne Internet und GPS dieselbe Zeit behalten, gib jedem einen festen Platz: Karte **Gemeinsame Zeit** unter
**Meine Server**. Der Server mit dem kleinsten Platz führt dann. So geht es: [Gemeinsame Zeit](docs/handbuch/einstellungen.md#gemeinsame-zeit).
Starten alle ohne Internet und GPS neu, liefert keiner Zeit. Für genau zwei Server gibt es weiter den Schalter **Zwei Server als
gegenseitiger Ersatz (Orphan)** (`LOCAL_ORPHAN`).

Auf Klick vergleicht ntp-gui auch die [Einstellungen](docs/handbuch/api.md#einstellungen-vergleichen) deiner Server. Auf Wunsch prüfen
sie gegenseitig [NTS und Zertifikat](docs/handbuch/api.md#nts-gegenseitig-prüfen).

### Wanduhr und Studiouhr

`http://<host>:8080/clock` zeigt eine große, genaue Uhr für Tablet, Fernseher oder OBS. Es gibt acht Designs, Countdown, Weltzeit und
ein On-Air-Signal. Mehr: [Vollbild-Uhr](docs/handbuch/uhr.md).

### PTP

PTP lohnt sich nur mit GPS + PPS, passender Netzwerkkarte und Geräten, die es verstehen. PTP kennt keine Anmeldung: Betreib es nur in
einem Netz, dem du vertraust. Mehr: [PTP](docs/handbuch/ptp.md).

## Einstellungen

Fast alles stellst du im Dashboard ein. Umgebungsvariablen in der Compose-Datei sind **Startwerte**, der Wert im Dashboard hat
Vorrang. Diese brauchst du am ehesten:

| Variable | Standard | Bedeutung |
|---|---|---|
| `TZ` | – | Zeitzone des Servers, etwa `Europe/Berlin` |
| `NTP_POOLS`, `NTP_SERVERS` | `pool.ntp.org`, – | Zeitquellen ohne NTS |
| `NTP_NTS_SERVERS` | – | Zeitquellen mit NTS |
| `ALLOW_NETWORKS` | alle privaten Netze | Wer die Zeit abfragen darf |
| `GPS_ENABLE`, `GPS_DEVICE` | `false`, `/dev/ttyACM0` | GPS einschalten, Gerätepfad |
| `WEB_PORT` | `8080` | Port des Dashboards |
| `WEB_USER`, `WEB_PASSWORD` | – | Anmeldung. Gilt vor dem Passwort aus dem Dashboard. |
| `WEB_REQUIRE_AUTH` | `false` | `true`: ohne Passwort bleibt das Dashboard gesperrt |

Alle übrigen: [Einstellungen](docs/handbuch/einstellungen.md).

## Datenschutz

**Ab Werk schickt ntp-gui nichts über dich hinaus.** Es fragt nur die eingestellten Zeitserver und dafür deinen DNS. Die Betreiber
sehen wie bei jeder Verbindung deine öffentliche IP-Adresse.

- **Alles andere ist aus, bis du es einschaltest:** Benachrichtigungen, Lebenszeichen, MQTT, Meine Server, Eigene Geräte und der
  Update-Hinweis. Es gibt keinen Dienst des Projekts, der Daten sammelt.
- **Deine Position bleibt auf dem Gerät.** ntp-gui zeigt Koordinaten nur mit `GPS_SHOW_POSITION=true` an und schreibt sie in keine
  Nachricht, keinen Export und keine Sicherung zum Herunterladen.
- **Daten über deine Geräte** (Adressen, Namen, Uhren) bleiben auf dem Server. In Benachrichtigungen steht höchstens der Name, den du
  selbst vergeben hast. LAN-Adressen kommen nur auf Wunsch dazu.
- **Das Diagnosepaket** für Fehlerberichte ist gefiltert: kein Standort, keine Seriennummern, keine öffentlichen IP-Adressen. Du
  siehst vorher eine Vorschau, und hochgeladen wird nichts. [Was genau entfernt
  wird](docs/handbuch/diagnose.md#was-der-datenschutzfilter-entfernt)

**Vorsicht bei Sicherungen:** Sie enthalten Adressen, Namen und Notizen deiner Geräte. Teile sie nicht.

## Sichern

Unter **Einstellungen → Sichern** lädst du alles in einer Datei herunter: Einstellungen, Verlauf, Geräte und Kalibrierung. Passwörter,
Schlüssel und Position sind nicht dabei.

Die **nächtliche Sicherung** liegt auf demselben Datenträger. Geht die SD-Karte kaputt, ist sie auch weg. Lade also regelmäßig eine
herunter oder lass sie von deinem NAS abholen. Mehr: [Sichern](docs/handbuch/sichern.md).

## Aktualisieren

```bash
docker compose pull && docker compose up -d
```

- **Version festhalten:** `:1.22` statt `:latest` bringt nur Fehlerbehebungen, `:1.22.0` bleibt genau auf dieser Version.
- **Adresse des Images:** `ghcr.io/mgc20/ntp-gui`. Steht bei dir noch eine ältere, ändere sie. Am alten Ort erscheinen keine neuen
  Versionen mehr.
- **Vorher sichern musst du nicht:** ntp-gui kopiert vor dem ersten Start einer neuen Version Einstellungen und Datenbank. So kommst du
  [auf die alte Version zurück](docs/handbuch/sichern.md#zurück-auf-eine-ältere-version).
- **Einstellungen** übernimmt ntp-gui. Ändert ein Update eine davon, steht das oben auf der Einstellungsseite.
- **Aktualisiere regelmäßig:** Das Image enthält auch die Liste der Schaltsekunden und Sicherheitskorrekturen von Debian.

Alle Änderungen stehen im [CHANGELOG](CHANGELOG.md).

## Update-Hinweise

Lies vor dem Update den Abschnitt zu deiner Version. Überspringst du Versionen, lies auch die dazwischen.

### Von 1.21 auf 1.22

Umbauen musst du nichts. [Umzug](docs/handbuch/sichern.md#umziehen) und [GPS im Netz](docs/integrationen/gps-im-netz.md) nutzt du
nur, wenn du sie brauchst.

- **Umziehen:** Aktualisiere zuerst das alte Gerät. Die Umzugsdatei gibt es erst ab 1.22.

### Von 1.20 auf 1.21

Umbauen musst du nichts. Der [Autopilot](docs/handbuch/betrieb.md#autopilot) schlägt nur vor und ändert von sich aus nichts.

- **Zertifikat für NTS selbst erzeugen:** Gib dafür in der Compose-Datei Port `4460/tcp` frei ([NTS](docs/handbuch/nts.md#zertifikat-selbst-erzeugen)).

### Von 1.19 auf 1.20

Umbauen musst du nichts. Namen, Notizen und Regeln hängen jetzt am Gerät statt an der IP-Adresse.

- **Namen prüfen:** Geh die Geräteliste einmal durch. Stand ein Name schon vorher am falschen Gerät, merkt das Update das nicht.
- **Sicherungen:** 1.19 und älter können eine Sicherung aus 1.20 nicht einspielen. Ältere Sicherungen gehen in 1.20 weiter.
- **Zurück auf 1.19:** Namen und Regeln aus 1.20 fehlen dort. Nach dem nächsten Update sind sie wieder da.

### Von 1.18 auf 1.19

Umbauen musst du nichts.

- **Home Assistant über MQTT:** Mit Discovery erscheinen neue Sensoren von selbst. Vorhandene behalten ihren Namen.
- **Prometheus:** Es gibt neue Alarmregeln für Speicher und eigene Geräte. Hast du die Regeln kopiert, übernimm sie
  [neu](docs/prometheus/alerts.yml).

### Von 1.17 auf 1.18

Umbauen musst du nichts. Die Oberfläche ist neu, alte Adressen und Lesezeichen gehen weiter.

- **Sieht das Dashboard verschoben aus?** Lade es einmal mit Strg+F5 neu.
- **Menü:** „System“ gibt es nicht mehr. Meldungen, Einstellungen, Diagnose und „Meine Server“ sind eigene Einträge.
- **Kennzahlen und Verlauf** stehen jetzt unter **Uhr & Hardware → Uhrqualität**.
- **Tastenkürzel:** `g y` öffnet jetzt die Diagnose.
- **MQTT:** Ist es schon eingeschaltet, sendet ntp-gui mehr Werte an deinen Broker, etwa Gerätezahl und CPU-Temperatur.

### Von 1.16 auf 1.17

Umbauen musst du nichts. Umgebungsvariablen, API-Felder und Ereignisarten heißen wie bisher. Die Texte sind kürzer, und einige Dinge
heißen im Dashboard anders:

| Bisher | Jetzt |
|---|---|
| Zeitwächter-Ping | Lebenszeichen |
| Instanzen, Verbund | Meine Server |
| Kurzzustand für eigene Instanzen | Status für meine Server |
| Quellen-Zeugnis | Quellen-Bewertung |
| Prüf-Endpunkt | Statusabfrage fürs Monitoring |
| Gerätepass | Steckbrief |
| Holdover, Holdover-Test | Freilauf, Freilauf-Test |
| Falseticker | geht falsch (x) |
| Fehlerschranke | größter möglicher Fehler (Max. Fehler) |

- **Skripte, die Meldungstexte auswerten:** Auch Titel von Ereignissen und Benachrichtigungen lauten anders. Werte statt des Textes
  `kind`, `level` und `code` aus.
- **Sicherungen:** 1.16 und älter können eine Sicherung aus 1.17 nicht einspielen, weil sie den
  [Jahreskalender](docs/handbuch/uhrqualitaet.md#jahreskalender) enthält. Ältere Sicherungen gehen in 1.17 weiter.
- **Dokumentation:** Einzelheiten stehen jetzt im [Handbuch](docs/handbuch/README.md), nicht mehr in dieser Datei.
- **Zurück auf 1.16:** wie unter [Zurück auf eine ältere Version](docs/handbuch/sichern.md#zurück-auf-eine-ältere-version), mit dem
  Ordner `vor-update-1.16…`.

### Von 1.15 auf 1.16

Umbauen musst du nichts. Alles Neue ist aus, bis du es einrichtest: Eigene Geräte, E-Mail, Tageszusammenfassung, Statusabfrage fürs
Monitoring und das Abholen von Sicherungen. Geändert hat sich:

- **Sicherung per API-Schlüssel:** Je Schlüssel geht nur noch eine Abholung pro Minute, auch mit Recht „lesen und verwalten“. Sonst
  kommt `429` mit `Retry-After`. Skripte müssen dazwischen warten. Für das Abholen reicht jetzt das Recht `backup`.
- **Neue Ereignisart `device`:** Sie entsteht nur, wenn du **Eigene Geräte** einschaltest. Kanäle ohne gewählte Themen melden sie mit.
- **Neue Rechte `check` und `backup`:** Vorhandene Schlüssel behalten ihr Recht.
- **E-Mail-Passwort:** Es steht nie in einer Sicherung. Gib es nach dem Wiederherstellen neu ein.
- **Zurück auf 1.15:** siehe [Zurück auf eine ältere Version](docs/handbuch/sichern.md#zurück-auf-eine-ältere-version).

### Ältere Versionen

<a id="von-18-auf-19"></a><a id="von-19-auf-110"></a><a id="von-110-auf-111"></a><a id="von-111-auf-112"></a><a id="von-112-auf-113"></a><a id="von-113-auf-114"></a><a id="von-114-auf-115"></a>

Kommst du von 1.14 oder älter, lies im [CHANGELOG](CHANGELOG.md) die Abschnitte seit deiner Version, besonders „Achtung beim Update“.
Überspringen darfst du Versionen, die Einstellungen wandelt ntp-gui in einem Schritt um. Darauf musst du achten:

**Du kommst von 1.14 oder älter:**

- **PTP-Ereignisse:** Mit PTP melden Kanäle ohne gewählte Themen auch Warnungen der neuen Art PTP.

**Du kommst von 1.13 oder älter:**

- **`ntp-gui.log`:** Jede Zeile beginnt mit `@<Unix-Sekunden>`. Skripte, die die Datei lesen, müssen das abschneiden.

**Du kommst von 1.12 oder älter:**

- **Alarm `NtpGuiNtsCertExpiring`:** Hast du die Regel kopiert, übernimm sie [neu](docs/prometheus/alerts.yml).

**Du kommst von 1.10 oder älter:**

- **`/metrics` ohne Satellitenzahlen:** Eigene Panels und Alarme dafür bleiben leer. Lade
  [Dashboard und Alarmregeln](docs/integrationen/grafana-prometheus.md) neu.

**Du kommst von 1.8 oder älter:**

- **Anfragen begrenzen:** Standard ist jetzt „schonend“. Stehen viele Geräte hinter einer Adresse (Docker-Bridge, NAT), kann das
  bremsen. Dann setz `NTP_RATELIMIT=aus`.
- **`CLIENTLOGLIMIT`:** Standard sind 2 MiB statt 10 MB, das reicht für etwa 16 000 Adressen. Den alten Wert bringt `10000000`.
- **Benachrichtigungen an den eigenen Rechner** (`127.0.0.1`) brauchen `OUTBOUND_TARGETS=loopback`.
- **`WEB_USER` ohne Passwort** sperrt das Dashboard. `WEB_PASSWORD` geht einem im Dashboard gesetzten Passwort vor.
- **Datenverzeichnis:** Es gehört jetzt dem Benutzer `ntpgui` (UID/GID 990). Achte darauf bei Ordnern auf dem Host und beim
  Zurückkopieren.
- **Eigene `cap_drop`-Liste:** Erlaube `SETUID` und `SETGID`. Sonst läuft das Dashboard weiter als root.

### Update-Hinweis (opt-in)

ntp-gui kann dir sagen, wenn es eine neue Version gibt. Standard ist **aus**. Einschalten: **Einstellungen → Dashboard & Zugang →
Update-Hinweis** oder `UPDATE_CHECK=true`.

Es fragt dann einmal am Tag zu einer zufälligen Uhrzeit bei GitHub nach. **GitHub sieht dabei deine öffentliche IP-Adresse** und dass
dort vermutlich ntp-gui läuft. Version, Kennung und andere Daten werden nicht gesendet. ntp-gui lädt nichts herunter und aktualisiert
sich nicht selbst.

## Wenn etwas nicht klappt

| Problem | Was tun? |
|---|---|
| Container startet nicht, Port 123 belegt | Zeitdienst des Rechners abschalten, siehe [Schnellstart](#schnellstart) |
| Hinweis „Die Systemuhr wird nicht geregelt“ | `SYS_TIME` fehlt. Unter Compose: `cap_add: [SYS_TIME]`. |
| Einstellungen nach Update weg | Volume für `/var/lib/chrony` fehlt |
| Ein Gerät bekommt keine Zeit | **Geräte → Mein Gerät bekommt keine Zeit** und seine Adresse eingeben |
| Alle Clients haben dieselbe Adresse | Docker-Bridge oder Router verdeckt sie. Nimm `network_mode: host`. |
| GPS hat keinen Fix | Freie Sicht zum Himmel, bis zu 15 Minuten warten. [Mehr](docs/handbuch/gps.md#wenn-das-gps-nicht-anspringt) |
| Dashboard zeigt `403` | [Name nicht erlaubt](docs/handbuch/zugang.md#erlaubte-namen): IP-Adresse nutzen oder Passwort setzen |
| Dashboard zeigt „Einstellungen nicht lesbar“ | [Letzten Stand wiederherstellen](docs/handbuch/einstellungen.md#schutzmodus-settingsjson-nicht-lesbar) |

Log, Ereignisse und Diagnosepaket findest du unter **Diagnose**. Einen Fehler meldest du am besten mit diesem Paket über die
[Issues](https://github.com/mgc20/ntp-gui/issues). Sicherheitslücken bitte vertraulich, siehe [SECURITY.md](SECURITY.md).

### Bekannte Einschränkungen

- Beim Speichern mancher Einstellungen antwortet der Zeitserver einige Sekunden nicht.
- Uhren von Geräten mit chrony oder NTS sind nicht messbar. Sie verschleiern ihre Zeit absichtlich.
- Eine sehr langsam gefälschte GPS-Zeit erkennt ntp-gui nur, wenn genug Netzquellen zum Vergleich da sind.
- PTP und das spätere Einstecken von Geräten gehen nicht mit Docker Desktop.
- Die englische Oberfläche ist eine Beta. Wo eine Übersetzung fehlt, steht der deutsche Text.

## Mehr lesen

**[Handbuch](docs/handbuch/README.md)**

| Thema | Seiten |
|---|---|
| Einrichten | [Einrichten](docs/handbuch/einrichtung.md) · [Einstellungen](docs/handbuch/einstellungen.md) · [Zugang](docs/handbuch/zugang.md) · [Sichern](docs/handbuch/sichern.md) |
| Zeit | [GPS](docs/handbuch/gps.md) · [NTS](docs/handbuch/nts.md) · [PTP](docs/handbuch/ptp.md) · [Uhrqualität und Bericht](docs/handbuch/uhrqualitaet.md) · [Vollbild-Uhr](docs/handbuch/uhr.md) |
| Geräte | [Clients](docs/handbuch/clients.md) · [Zeitserver erzwingen](docs/handbuch/erzwingen.md) |
| Betrieb | [Benachrichtigungen](docs/handbuch/benachrichtigungen.md) · [Diagnose](docs/handbuch/diagnose.md) · [Betrieb](docs/handbuch/betrieb.md) · [API](docs/handbuch/api.md) |
| Mitarbeiten | [Entwicklung](docs/handbuch/entwicklung.md) · [Messblatt für den Raspberry Pi](docs/messblatt-pi.md) |

**Anleitungen für andere Programme**

| Zweck | Anleitung |
|---|---|
| Monitoring | [Grafana und Prometheus](docs/integrationen/grafana-prometheus.md) · [Nagios, Icinga, Checkmk, Zabbix](docs/integrationen/monitoring.md) · [Uptime Kuma](docs/integrationen/uptime-kuma.md) · [Uhren im Haus](docs/integrationen/uhren-im-haus.md) |
| Smart Home und Startseiten | [Home Assistant](docs/integrationen/home-assistant.md) · [MQTT](docs/integrationen/mqtt.md) · [Homepage und Glance](docs/integrationen/homepage-glance.md) |
| Nachrichten | [E-Mail](docs/integrationen/e-mail.md) · [Lebenszeichen](docs/integrationen/zeitwaechter.md) · [Lebenszeichen empfangen](docs/integrationen/lebenszeichen-empfangen.md) |
| Betrieb | [Proxmox](docs/integrationen/proxmox.md) · [HTTPS](docs/integrationen/https.md) · [VPS](docs/integrationen/vps.md) · [keepalived und Load-Balancer](docs/integrationen/bereitschaft.md) · [Sicherung abholen](docs/integrationen/sicherung-abholen.md) |
| Geräte | [Clients einrichten](docs/integrationen/clients-einrichten.md) · [Ausgabe prüfen](docs/integrationen/ausgabe-pruefen.md) · [Eigene Geräte](docs/integrationen/eigene-geraete.md) · [GPS im Netz](docs/integrationen/gps-im-netz.md) |
| Studio | [Studiouhr in OBS, vMix, CasparCG](docs/integrationen/studiouhr.md) |

## Mitmachen

ntp-gui ist ein Community-Projekt. Du hilfst auch ohne Programmieren, etwa mit einem Hardware-Bericht oder einer besseren Erklärung.
Wie, steht in [CONTRIBUTING.md](CONTRIBUTING.md). Was geplant ist, steht in der [Roadmap](ROADMAP.md).

## Lizenz

[MIT](LICENSE)

Die mitgelieferten Schriften Inter und Space Grotesk stehen unter der SIL Open Font License 1.1, Texte in
`app/static/fonts/`.
