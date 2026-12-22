<p align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/graphics/banner-dark.svg">
  <img alt="ntp-gui – Zeitserver-Appliance für das LAN" src="docs/graphics/banner-light.svg">
</picture>
</p>

<p align="center">
  <a href="https://github.com/mgc20/ntp-gui/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/mgc20/ntp-gui/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/mgc20/ntp-gui/releases/latest"><img alt="Release" src="https://img.shields.io/badge/release-v1.16.1-0969da"></a>
  <img alt="Plattformen" src="https://img.shields.io/badge/platform-amd64%20%7C%20arm64-1a7f37">
  <img alt="Image" src="https://img.shields.io/badge/image-ghcr.io-8250df">
  <a href="LICENSE"><img alt="Lizenz: MIT" src="https://img.shields.io/badge/license-MIT-59636e"></a>
</p>

<p align="center">
  <a href="#schnellstart">Schnellstart</a> ·
  <a href="#alles-in-einem">Alles in einem</a> ·
  <a href="#hardware-check">Hardware-Check</a> ·
  <a href="#per-dhcp-verteilen-option-42">DHCP</a> ·
  <a href="#zeitserver-erzwingen">Erzwingen</a> ·
  <a href="#dns-für-ntp-gui-gegen-schleifen-durch-dns-umschreibung">DNS</a> ·
  <a href="#was-ist-möglich">Was ist möglich?</a> ·
  <a href="#nts--abgesicherte-zeit">NTS</a> ·
  <a href="#stratum-1-mit-gps">GPS</a> ·
  <a href="#ptp">PTP</a> ·
  <a href="#uhrqualität-temperatur-schaltsekunden-vollbild-uhr">Uhrqualität</a> ·
  <a href="#benachrichtigungen">Benachrichtigungen</a> ·
  <a href="#diagnose--fehlersuche">Diagnose</a> ·
  <a href="#konfiguration">Konfiguration</a> ·
  <a href="#api--automatisierung">API</a> ·
  <a href="ROADMAP.md">Roadmap</a> ·
  <a href="CONTRIBUTING.md">Mitmachen</a>
</p>

Ein Container, der **NTP (chrony)**, optional einen **GPS-Empfänger** und **PTP (linuxptp)**
zusammenbringt und alles in einem Web-Dashboard sichtbar macht. Gedacht als kleine
Zeitserver-Appliance für das eigene Netz: in einer VM, auf einem Mini-PC oder einem
Raspberry Pi starten, die Adresse per **DHCP Option 42** verteilen – fertig.

- **Ein Container, alles drin** – chronyd, gpsd, ptp4l/phc2sys und das Dashboard, überwacht von einem Supervisor
- **Stratum 1 ohne Internet** – mit einem USB-GPS wie dem VK-162 für ~15 €, auf Wunsch mit PPS
- **Alles im Dashboard einstellbar** – Zeitquellen, NTS, GPS, PTP, Zugriff; Umgebungsvariablen dienen nur noch als Startwerte
- **Erklärt sich selbst** – zu jedem Wert ein ⓘ mit Erklärung, ein Hinweis-Kasten sagt, was gerade los ist und was zu tun ist
- **GPS-Kalibrierassistent** – misst die USB-Verspätung gegen die Netzwerkquellen und übernimmt Offset und Delay per Klick – auf Wunsch auch automatisch, behutsam und umkehrbar
- **NTS** – kryptografisch abgesicherte Zeit von PTB, Cloudflare, Netnod & Co., optional auch als NTS-Server – auch hinter einem Reverse Proxy, mit dessen Let's-Encrypt-Zertifikat
- **Hardware-Check** – erkennt GPS-Empfänger, PPS, PTP-Netzwerkkarten, VM und Container-Rechte und sagt, was geht und welche Zeile in der Compose-Datei fehlt
- **Zeitserver erzwingen** – fertige Anleitungen für AdGuard, Pi-hole, dnsmasq, Unbound, OPNsense, MikroTik, OpenWrt, nftables und UniFi, damit auch Geräte mit fest eingebautem Zeitserver bei dir landen – samt Prüfung per Klick
- **„Mein Gerät bekommt keine Zeit“** – geführte Fehlersuche für eine IP-Adresse: feste Prüfliste, genau ein Befund mit nächstem Schritt und passender Anleitung
- **Ausgabe vom Gerät prüfen** – die Ausgabe von `w32tm`, `timedatectl`, `chronyc` oder `ntpq` einfügen und erfahren, ob das Gerät ntp-gui folgt („fragt time.windows.com statt ntp-gui“, „folgt ntp-gui, Abweichung +0,3 ms“) – ohne Software auf dem Gerät
- **Wie genau gehen meine Clients?** – misst passiv aus den NTP-Anfragen, wie weit die Uhr jedes Geräts im LAN danebenliegt – mit 7-Tage-Verlauf und Detailseite je Gerät, Netzüberblick und Alarm bei falsch gehender Uhr
- **Benachrichtigungen** – per ntfy, Gotify, Webhook, E-Mail über dein eigenes Mail-Relay oder Apprise (Telegram, Matrix …), entprellt, mit „behoben“-Meldung und durch den Datenschutzfilter
- **Uhrqualität** – Temperatur gegen Frequenz, Ablauf der Schaltsekunden-Liste und eine Vollbild-Uhr unter `/clock` für Wandmonitor und Tablet
- **Eigener DNS für ntp-gui** – DNS-over-TLS/-HTTPS oder feste Server, damit eine DNS-Umschreibung im LAN keine Schleife baut
- **Diagnose ohne Datenleck** – Log-Seite, Ereignisprotokoll und ein Diagnosepaket mit Vorschau; ein zentraler Datenschutzfilter sorgt dafür, dass sich aus dem Paket kein Standort ablesen lässt. Hochgeladen wird nichts
- **Fällt nicht um** – stirbt gpsd oder ptp4l (Kabel gezogen, Karte weg), startet der Supervisor nur diesen Dienst neu; NTP läuft weiter
- **Dashboard ohne Ballast** – reines Python aus der Distribution, kein npm, kein pip; Diagramme in eigenem SVG
- **Monitoring eingebaut** – versionierte JSON-API `/api/v1` mit API-Schlüsseln (nur lesen / verwalten / Kurzzustand für eigene Instanzen), Prometheus-`/metrics` und `/healthz`; Verlauf über 30 Tage (SQLite), übersteht Neustarts; fertiges Grafana-Dashboard, Alarmregeln und Anleitungen für Home Assistant, Homepage, Glance und Uptime Kuma; optional ein Zeitwächter-Ping an deinen eigenen Wächter und MQTT an deinen eigenen Broker (nur senden, mit Home-Assistant-Discovery)
- **Sichern und wiederherstellen** – eine Datei mit Einstellungen, Verlauf, Ereignissen, Geräten und Kalibrierung, ohne Position und Geheimnisse; auf Wunsch jede Nacht, Wiederherstellen mit Vorschau ([mehr](#sichern-und-wiederherstellen))
- **Nachprüfbare Lieferkette** – SBOM, Schwachstellen-Bericht und Herkunftsnachweis zu jedem Release
- **Getestet** – knapp 2000 Unittests und ein 173-Punkte-Integrationstest gegen das gebaute Image in der CI

## Auf einen Blick

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/dashboard-dark.png">
  <img alt="Übersicht von ntp-gui: Hinweise zum aktuellen Zustand, Kennzahlen und Verlaufsdiagramme" src="docs/screenshots/dashboard-light.png">
</picture>

Sieben Bereiche: **Übersicht** (Hinweise, Kennzahlen, Verlauf, Zustand der Dienste, „Heute“-Zeitleiste
der letzten 24 h mit Tagesbericht für gestern; die Verläufe stehen ab etwa 1100 px Breite zu zweit nebeneinander,
ruhige Kurven als schmale Zeile mit kleinem Verlauf und aktuellem Wert, und ein Fadenkreuz aus Maus, Finger oder
Pfeiltasten zeigt denselben Zeitpunkt in allen Diagrammen und auf der Zeitleiste; Bild auf springt weiter nach
später, Bild ab nach früher, Esc blendet es aus), **Zeitquellen**
(jede Quelle mit Zustand *und Grund* – ausgewählt, kombiniert, nicht kombiniert, Falseticker … – und einem
Zeugnis über 7/30 Tage),
**GPS** (Himmelskarte, Signalstärken, Kalibrierassistent, Empfangsbewertung, Antennen-Test,
Störungserkennung), **Clients** (wer fragt, wie oft,
wie genau seine Uhr geht – mit Uhrgüte, Gruppen, Regeln und Gerätepass –, Snippets für DHCP-Server und
Betriebssysteme, Zeitserver erzwingen), **Uhr & Hardware** mit den Reitern Uhrqualität (Temperatur und
Frequenz, Schaltsekunden, Holdover-Test), Hardware (was diese Hardware kann und was dafür fehlt) und PTP
(Voraussetzungs-Check, Netzwerkkarten, Port-Zustand), **System** mit den Reitern Diagnose (Log,
Ereignisse, Diagnosepaket), Benachrichtigungen (Kanäle und Zustellstand), Instanzen, Bericht (Wochen- und
Monatsbericht zum Drucken, CSV-Export), Einstellungen (Quellen ·
LAN-Server · GPS · PTP · Dashboard & Zugang · Sichern) und Einrichtung (Willkommens-Assistent) sowie
**Hilfe** (Glossar und Entscheidungshilfe). Dazu die **Vollbild-Uhr** unter `/clock` mit
Uhr-Werkstatt (`?design=`, `?kiosk=1`, `?eink=1`, `?tz=`, siehe
[Uhrqualität](#uhrqualität-temperatur-schaltsekunden-vollbild-uhr)).

Die Statuspille oben rechts zeigt auf jeder Breite dasselbe Urteil wie das Statusband – breit z. B.
„Synchron · 2 Hinweise“, auf dem Handy kurz „2 Hinweise“ (oder „Synchron“, „Störung“). Das Stratum steht
im Tooltip und, zusammen mit der Zahl der Hinweise, im Text für Screenreader. Eine Zeitquelle ohne Messung
(„Letzte 8“ leer, nicht erreichbar) zeigt bei Offset und Unsicherheit „–“ statt „0 s“, und ihre Linie in
„Offset je Quelle“ reißt ab dem Ausfall ab; ihre Endbeschriftung steht abgeschwächt mit „bis hh:mm“ da, und
der Tooltip nennt sie danach mit „–“. Hatte sie im gewählten Zeitraum gar keine Messung, steht ihr Eintrag
in der Legende gestrichelt mit „keine Messung im Zeitraum“ da. Die GPS-Seite zeigt für den GPS-Refclock ohne
Messung ebenso „–“ bei Offset und Jitter. Der Verlauf merkt sich solche Punkte (Feld `n` je Quelle), damit sie auch
in verdichteten Zeiträumen (6 h und länger) nicht in den Mittelwert eingehen; ein Fenster ganz ohne Messung hat
den Offset `null`. API und Prometheus-Metriken geben weiter aus, was chrony meldet.

Zustände hängen nicht an der Farbe allein: In der „Heute“-Zeitleiste, ihrer Legende und ihrem Tooltip (dort
mit dem Zustand als Wort), auf den Zustandschips und am Punkt der Statuspille ist **synchron flach**,
**Warnung schraffiert**, **Fehler kariert** und **Holdover gepunktet**; ohne Daten bleibt es grau gestreift
(im Kontrastmodus mit Rand um das Band). Das bleibt in Graustufen und im Windows-Kontrastmodus (`forced-colors`)
unterscheidbar. Wünscht das System **mehr Kontrast** (`prefers-contrast: more`), hat Schrift mindestens 7:1 auf jeder Fläche (auch Zähler und
Symbole auf gefüllten Statuspunkten), Ränder sind kräftiger, getönte Flächen entfallen (Zustandschips
bekommen einen Rand in ihrer Farbe) und Diagrammlinien sind mindestens 2 px stark. Knöpfe im Linkstil und
aufklappbare Erklärungen haben mindestens 24 px Tippfläche.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/sources-dark.png">
  <img alt="Zeitquellen-Seite: GPS mit Zustand „nicht kombiniert“ und Grund „Unsicherheit zu groß“, zwei Server ausgewählt bzw. kombiniert" src="docs/screenshots/sources-light.png">
</picture>

## So funktioniert's

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/graphics/architecture-dark.svg">
  <img alt="Architektur: Internet-NTP, GPS und PTP speisen chronyd im Container, der die Zeit per NTP ins LAN verteilt" src="docs/graphics/architecture-light.svg">
</picture>

chronyd im Container sammelt die Zeit aus allen verfügbaren Quellen, wählt die beste und
stellt damit die Uhr. Ein GPS-Empfänger kommt über `gpsd` dazu, PTP über `ptp4l`. Die
Clients im LAN fragen per NTP auf Port 123 – welche Adresse sie fragen sollen, erfahren
sie beim Verbindungsaufbau per DHCP.

| Komponente | Zweck |
|---|---|
| `chronyd` | NTP-Server für das LAN (Port 123/udp) und NTP-Client zu den Upstream-Quellen |
| `gpsd` | Optional: USB-/serieller GPS-Empfänger als Stratum-0-Referenz, inkl. PPS |
| `ptp4l` / `phc2sys` | PTP (IEEE 1588) als Grandmaster oder Slave, optional zuschaltbar |
| `dnsfwd` | Optional: kleiner DNS-Weiterleiter auf 127.0.0.1 für ntp-gui selbst (DoT/DoH/feste Server), siehe [DNS für ntp-gui](#dns-für-ntp-gui-gegen-schleifen-durch-dns-umschreibung) |
| Dashboard | Status, Offset-Verlauf, Zeitquellen, Clients, GPS-Fix, PTP-Zustand, aktive Konfiguration |
| `/metrics` | Prometheus-Endpunkt (Offset, Stratum, Quellen, Paketzähler, GPS, GNSS-Störungen, Schleifen, PTP) |
| `/healthz` | Health-Check für Docker/Kubernetes (ohne Login erreichbar) |

## Was ist möglich?

Jede Stufe baut auf der vorigen auf. Für die meisten Heimnetze reicht die zweite Zeile.

| Aufbau | Genauigkeit im LAN | Hardware | Wann sinnvoll |
|---|---|---|---|
| **NTP aus dem Internet** | 1–50 ms | keine | Standard. Reicht für PCs, Server, Smart-Home, Logs und Zertifikate – bei stabiler Festnetz-/Glasfaserleitung. |
| **+ NTS** | wie oben | keine | Gleiche Genauigkeit, aber gegen gefälschte Zeit abgesichert. Empfehlenswert. |
| **+ USB-GPS ohne PPS** | 1–10 ms | ~15 € (z. B. VK-162) | *Nicht* genauer als gutes Festnetz-NTP. Lohnt bei Mobilfunk/LTE/5G, Starlink, häufigen Ausfällen, Netzen ohne Internet oder als unabhängige Kontrolle. ntp-gui macht es zur [Rückfallebene mit ehrlicher Fehlerschranke](#gps-ohne-pps-z-b-vk-162-rückfallebene-mit-ehrlicher-fehlerschranke). Einmal kalibrieren. |
| **+ GPS mit PPS** | < 1 µs | ~30–60 € (GPS-HAT oder Modul an GPIO) | Tausendfach genauer. Für Messaufbauten, Audio/Video über IP und als Basis für PTP. |
| **+ PTP** | < 1 µs im LAN | NIC mit Hardware-Zeitstempeln (z. B. Intel i210) | Nur mit GPS+PPS als Referenz und Clients, die PTP sprechen. AES67 (Dante nur im AES67-Modus), Labor, Lernen. |

**Kurz zu den Begriffen:**

- **NTP** (Network Time Protocol) – der Standard, den jedes Gerät spricht. Der Client fragt,
  der Server antwortet mit Zeitstempeln; aus Hin- und Rückweg errechnet der Client seine
  Abweichung. Genauigkeit begrenzt durch schwankende Laufzeiten im Netz.
- **Stratum** – Abstand zur Referenzuhr. Ein GPS ist Stratum 0, der Server daran Stratum 1,
  wer von ihm lernt Stratum 2 usw. Kleiner ist nicht automatisch genauer, aber kürzer.
- **NTS** (Network Time Security, RFC 8915) – NTP mit TLS-Schlüsselaustausch und signierten
  Paketen. Schützt gegen gefälschte Antworten, nicht gegen Ungenauigkeit.
- **GPS/GNSS** – Satelliten tragen Atomuhren; der Empfänger kennt daraus die Zeit. Über USB
  kommt sie aber als Textzeile (NMEA) mit Puffer-Verzögerung an – daher die Millisekunden.
- **PPS** (Pulse Per Second) – ein elektrischer Impuls exakt zum Sekundenwechsel, an einem
  GPIO-Pin oder einer seriellen Steuerleitung. Erst er macht GPS mikrosekundengenau.
- **PTP** (Precision Time Protocol, IEEE 1588) – Zeitverteilung, bei der die *Netzwerkkarte*
  die Pakete stempelt. Erreicht Nanosekunden, braucht aber passende Hardware auf beiden
  Seiten und taugt nur so viel wie die Referenz dahinter.

Alle Begriffe erklärt das Dashboard auch selbst: auf der Seite **Hilfe** und per ⓘ neben jedem Wert.

## Schnellstart

```bash
docker compose up -d
# Dashboard: http://<host>:8080
```

Alle weiteren Optionen (GPS, PPS, PTP, NTS-Server, Hotplug) stehen zum Einkommentieren in
[`docker-compose.all-in-one.yml`](docker-compose.all-in-one.yml) – siehe
[Alles in einem](#alles-in-einem).

Oder ohne Compose:

```bash
docker run -d --name ntp-gui \
  -p 123:123/udp -p 8080:8080 \
  --cap-add SYS_TIME \
  -e TZ=Europe/Berlin \
  -e NTP_POOLS=de.pool.ntp.org \
  -e ALLOW_NETWORKS=192.168.0.0/16 \
  ghcr.io/mgc20/ntp-gui:latest
```

Version festhalten statt `:latest`: `:1.5` bleibt auf 1.5.x, `:1.5.1` bleibt fest auf genau
dieser Version (der Hinweis steht auch in jeder Compose-Vorlage). Das Image ist nach
`ghcr.io/mgc20/ntp-gui` umgezogen; am alten Ort erscheinen
keine neuen Versionen mehr.

Beim ersten Öffnen des Dashboards (leeres Datenverzeichnis) erscheint der **Willkommens-Assistent**
„In 3 Minuten fertig“: fünf Schritte – Prüfen (Volume, `SYS_TIME`, GPS, Pi-Zustand, je mit einer
Compose-Zeile zum Kopieren), Zeitquellen (NTS-Vorlagen PTB, Cloudflare, Netnod – deine Auswahl bleibt),
GPS ja/nein, Adresse und Schnipsel für die Clients, optional eine Benachrichtigung. Jeder Schritt ist
freiwillig; gespeichert wird nur mit „Übernehmen“, mit derselben Prüfung und Vorschau wie unter
Einstellungen. Danach zeigt die Übersicht eine Checkliste („3 von 5 erledigt“), bis alles erledigt ist oder
du sie schließt. Nach einem Update von 1.5.x öffnet sich nichts von selbst, die Übersicht zeigt einmalig den
Hinweis „Einrichtung prüfen“. Jederzeit erreichbar unter **System → Einrichtung**; mit `WEB_READONLY`
nur lesend. Der Zustand liegt in `DATA_DIR/einrichtung.json` und gehört nicht in die Sicherung (er
beschreibt das Gerät, nicht die Einstellungen). Nichts davon verlässt den Server.

Prüfen, ob der Server antwortet (von einem Client aus – `chronyc -h` funktioniert
hier nicht, weil der Kommando-Port des Containers bewusst deaktiviert ist):

```bash
ntpdate -q <host>                                      # oder
chronyd -Q -t 5 "server <host> iburst maxsamples 1"    # oder im Container:
docker exec ntp-gui chronyc tracking
```

### Warum `--cap-add SYS_TIME`?

Ohne diese Capability darf `chronyd` die Uhr nicht stellen. Der Container erkennt das
beim Start selbst und startet chronyd dann automatisch mit `-x`: er verteilt weiterhin
Zeit, diszipliniert aber die Uhr nicht mehr – die Genauigkeit hängt dann allein am Host.
Für einen echten Zeitserver also `SYS_TIME` setzen.

**Wichtig:** Container teilen sich die Uhr mit dem Host. Ein Container mit `SYS_TIME`
stellt damit die Uhr des *Hosts*. Deshalb gehört dieser Dienst in eine eigene VM oder auf
einen dedizierten Host – nicht auf einen Docker-Host, auf dem noch anderes läuft.

## Alles in einem

Für alles, was über den Schnellstart hinausgeht, gibt es **eine** Datei mit allen
Optionen: [`docker-compose.all-in-one.yml`](docker-compose.all-in-one.yml). Aktiv ist darin
nur, was jeder braucht – NTP aus dem Internet (mit NTS abgesichert), Zeitserver für alle
privaten Netze, Host-Netzwerk, Healthcheck, Log-Begrenzung. Alles Weitere steht als
auskommentierter Block mit Erklärung darunter: was er tut, wann du ihn brauchst, welche
Zeilen dazugehören.

```bash
mkdir ntp-gui && cd ntp-gui
curl -fsSLo docker-compose.yml \
  https://raw.githubusercontent.com/mgc20/ntp-gui/main/docker-compose.all-in-one.yml
docker compose up -d
# Dashboard: http://<host>:8080  ->  Uhr & Hardware → Hardware
```

1. **Kopieren und starten** – so wie sie ist, läuft die Datei auf jedem Linux-Host.
2. **„Uhr & Hardware“ → Reiter „Hardware“ öffnen** – sie erkennt Empfänger, PPS, PTP-Karten und fehlende
   Rechte und nennt die Blöcke, die du einkommentieren musst, mit fertigem Ausschnitt.
3. **Einkommentieren** – Optionszeilen sind eingerückt und beginnen mit `#` und **zwei**
   Leerzeichen (`      #  - NET_ADMIN`); genau diese drei Zeichen löschen, alles davor
   stehen lassen, dann stimmt die Einrückung. Erklärungen haben nur ein Leerzeichen nach
   `#` und bleiben stehen. Die Regel ist mechanisch: Keine andere Zeile der Datei hat dieses
   Muster, selbst `sed -E 's/^( +)#  /\1/'` über die ganze Datei ergibt gültiges YAML.
4. **`docker compose up -d`** – Geräte, Capabilities und Mounts übernimmt Docker nur beim
   Erzeugen des Containers; ein reiner Neustart reicht dafür nicht.

Die Blöcke: Bridge-Netzwerk als Alternative (ohne PTP), Geräte einzeln durchreichen
(USB-GPS, Pi-UART, PPS, PTP-Uhr), `NET_ADMIN`/`NET_RAW` für PTP (`NET_RAW` braucht auch die
passive Messung der Client-Uhren – in Docker ist es ohnehin Standard), GPS, PTP mit Profil und
phc2sys, NTS-Server hinter einem Reverse Proxy, zwei Server im Verbund (`LOCAL_ORPHAN`),
Dashboard-Passwort, `WEB_READONLY`, anderer Dashboard-Port und **Hotplug**.

Umgebungsvariablen bleiben dabei **Startwerte**: Was du später im Dashboard speicherst, hat
Vorrang. Die Compose-Datei musst du nur für das anfassen, was Docker selbst regelt.

### Hotplug: GPS einstecken, wann du willst

Ein Eintrag unter `devices:` hat zwei Haken: Fehlt das Gerät beim Start, bricht
`docker compose up` mit „error gathering device information“ ab, und ein später
eingestecktes Gerät sieht der Container nie – Docker vergibt Geräte nur beim Erzeugen.
Der Hotplug-Block hängt deshalb stattdessen `/dev` des Hosts ein und erlaubt per
`device_cgroup_rules` nur die Gerätetypen, die ntp-gui braucht:

| Regel | Geräte |
|---|---|
| `c 166:* rwm` | `ttyACM*` – USB-GPS wie VK-162/u-blox |
| `c 188:* rwm` | `ttyUSB*` – GPS hinter USB-Seriell-Adapter (CP210x, FTDI, PL2303) |
| `c 204:* rwm` | `ttyAMA*` – UART des Raspberry Pi (GPS-HAT; Pi 5, Pi 3/4 nur mit `disable-bt`) |
| `c ${PPS_MAJOR:-136}:* rwm` | `/dev/ppsN` – PPS-Signal |
| `c ${PTP_MAJOR:-0}:* rwm` | `/dev/ptpN` – PTP-Hardwareuhr der Netzwerkkarte |
| `c 4:* rwm` (optional) | `ttyS*` – z. B. Mini-UART am Pi 3/4 ohne `disable-bt` (auch wenn `/dev/serial0` darauf zeigt); gibt auch die virtuellen Konsolen frei |

PPS und PTP bekommen ihre Gerätenummer (Major) vom Kernel erst beim Booten, sie
unterscheidet sich je System. Die Hardware-Seite zeigt sie an; du schreibst sie in eine
`.env` neben der Compose-Datei (`PPS_MAJOR=245`, `PTP_MAJOR=246`). Ohne `.env` greifen
Ersatzwerte, die nichts zusätzlich freigeben – der Container startet, nur PPS/PTP bleiben
gesperrt. Bewusst **nie** `c *:* rwm`: mit eingehängtem `/dev` wäre dann z. B. auch
`/dev/watchdog` offen, und schon das Öffnen kann den Host neu starten. Ein konfiguriertes,
aber fehlendes Gerät sucht der Container alle 30 Sekunden und übernimmt es, sobald es da
ist. Gilt nur für Linux-Hosts – Docker Desktop (macOS/Windows) reicht keine USB-Geräte durch.

## Hardware-Check

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/hardware-dark.png">
  <img alt="Hardware-Seite: Was diese Hardware kann – NTP-Server geht, USB-GPS nicht angeschlossen, Hardware-PTP nicht möglich wegen virtueller Netzwerkkarte" src="docs/screenshots/hardware-light.png">
</picture>

Der Reiter **Hardware** (Bereich „Uhr & Hardware“) beantwortet die Frage „Was kann *diese* Hardware von dem, was ntp-gui
kann?“ – ohne dass du `dmesg`, `ethtool` und `/proc` selbst lesen musst. Sie liest nur
(sysfs, `/proc`, `/dev`, die Geräteliste von gpsd, chrony-Tracking); serielle Geräte öffnet
sie nicht, weil schon das Schließen über die DTR-Leitung manche Boards zurücksetzt.

| Bereich | Was erkannt wird |
|---|---|
| **GPS-Empfänger** | Über USB-ID (z. B. `1546:01a7` = u-blox 7), die Geräteliste von gpsd und die Anschlussart: USB-Modem (`ttyACM`), USB-Seriell-Adapter (`ttyUSB`) oder UART (`ttyAMA`/`ttyS`). Daraus folgt, ob PPS überhaupt möglich ist. |
| **PPS** | Weg des Impulses – GPIO (`pps-gpio`, ~1 µs), DCD-Leitung am UART (~5 µs), DCD über USB (~1 ms) oder gar keiner – und ob **gerade Impulse ankommen** (live, keine Impulse, noch nie). |
| **PTP** | Je Netzwerkkarte: Treiber, Hardware-Zeitstempel (`ethtool -T`), eigene PTP-Uhr, ob sie im Container nutzbar ist; virtuelle Karten werden als solche erkannt. |
| **Plattform** | Raspberry-Pi-Modell, VM und Hypervisor, Docker Desktop/WSL, Netzwerkmodus (Host/Bridge). |
| **Container-Rechte** | `SYS_TIME`, `NET_ADMIN`, `NET_RAW`, ob `/dev` eingehängt ist, Major-Nummern für PPS/PTP. |
| **RTC** | Hat das System eine Echtzeituhr – und wie weit liegt sie daneben? Ohne RTC startet ein Pi mit falscher Zeit. |
| **Pi-Zustand** | Nur auf dem Raspberry Pi: Unterspannung und Takt-Drosselung (jetzt und seit dem Start des Pi), aktueller Takt und Lüfterdrehzahl – gelesen aus sysfs (`get_throttled`, `rpi_volt`), ohne `vcgencmd` und ohne zusätzliche Rechte. Wechsel erscheinen als Ereignis „Unterspannung erkannt“ bzw. „Takt gedrosselt“, dazu die Metriken `ntpgui_pi_undervoltage` und `ntpgui_pi_throttled`. Auf PCs fehlt die Karte. |

Darunter steht eine **Matrix**: NTP-Server, Uhr stellen, NTS, USB-GPS, GPS + PPS, PTP mit
Hardware- bzw. Software-Zeitstempeln, PTP→NTP-Brücke, GPS→PTP-Grandmaster und auf dem Pi die
Stromversorgung (mit Hinweis auf das offizielle Netzteil) – jeweils mit
*geht*, *geht mit Änderung*, *eingeschränkt*, *geht nicht* oder *unklar*, der erreichbaren
Genauigkeit und bei „geht mit Änderung“ dem fertigen Ausschnitt für Compose-Datei, `.env`
oder Boot-Konfiguration.

**Beispiel VK-162:** erkannt als u-blox 7 an `ttyACM0`, also USB-Modem. Die Matrix zeigt
„USB-GPS: geht (1–10 ms nach Kalibrierung)“ und „GPS + PPS: geht nicht“ – über USB-CDC
kommt kein Sekundenimpuls beim Rechner an, die Leitung trägt nur die Datenzeilen. Wer
Mikrosekunden will, braucht einen Empfänger mit PPS-Pin an einem GPIO oder einer echten
seriellen Schnittstelle.

Die Prüfung läuft im Hintergrund kurz nach dem Start und dann alle 5 Minuten; ihre
Ergebnisse erscheinen auch im Hinweis-Kasten der Übersicht und unter `/metrics`.
`/api/hardware?refresh=1` erzwingt eine neue Prüfung.

## Einstellungen im Dashboard

Alles Wesentliche lässt sich unter **System → Einstellungen** ändern, aufgeteilt in die Reiter
**Quellen** (Zeitquellen mit Vorlagen für PTB, Cloudflare, Netnod und pool.ntp.org, NTS, DNS für
ntp-gui), **LAN-Server**, **GPS**, **PTP**, **Dashboard & Zugang** (Darstellung, Passwort,
API-Schlüssel, erlaubte Namen, Update-Hinweis) und **Sichern**. Die Suche oben findet jede Einstellung
über alle Reiter (`/` setzt den Cursor hinein), „nur Geänderte“ zeigt nur Werte, die vom Standard
abweichen.

Unter **Dashboard & Zugang** stehen außerdem zwei Schalter, die nur im jeweiligen Browser gelten: die
Sprache und **Zustand im Browser-Tab** (Standard an). Dann zeigt das Symbol des Tabs eine Ampel, die sich auch
ohne Farbe unterscheiden lässt (grüner Punkt, gelbes Dreieck, roter Punkt mit „!“, grauer durchgestrichener
Ring bei „keine Verbindung“), und der Titel beginnt mit der Zahl der Hinweise, z. B. „(2) Übersicht · ntp-gui“
oder „⚠ Keine Verbindung · …“. „Keine Verbindung“ kommt erst nach 10 s ohne Antwort und zwei gescheiterten
Abfragen in Folge; die Seite selbst (Statuspille, Band „Keine Verbindung“) zeigt einen Abbruch schon beim
ersten Fehlschlag, das Tab bewusst erst nach dieser Frist, damit ein kurzer Aussetzer es nicht flackern lässt.
Gemessen wird auf der monotonen Uhr des Browsers, ein Sprung der Geräteuhr verschiebt die Frist nicht. Die Vollbild-Uhr `/clock` zeigt dieselbe Ampel ohne Zahl. Das Symbol entsteht im Browser,
ohne Netzverbindung; ein Tab im Hintergrund fragt dafür alle 30 s nur den Status ab. Wird der Schalter in einem anderen Tab
eingeschaltet, fragt ein Tab im Hintergrund sofort ab; einen Zustand von vor dem Verbergen zeigt er nicht wieder an.

Ein Feld trägt nur dann ein Abzeichen, wenn sein Wert vom Standard abweicht: „geändert · zurücksetzen“,
bei einem Wert aus der Compose-Datei mit dem Namen der Variablen („aus `WEB_TITLE`“). Im Dashboard
gespeicherte Werte haben Vorrang; Umgebungsvariablen funktionieren also weiter, sind aber nur noch
**Startwerte**. „zurücksetzen“ stellt den Standard ein – auch gegen einen Wert aus der Compose-Datei – und
wirkt erst mit „Speichern“. Die Speicherleiste unten zählt die Änderungen, sagt, ob ein Neustart der
Zeitdienste nötig ist, und zeigt mit **Vorschau** als Diff, welche Zeilen sich in `chrony.conf` und
`ptp4l.conf` ändern würden, ohne etwas zu schreiben. Nach dem Speichern startet der
Container die Zeitdienste bei Bedarf mit der neuen Konfiguration neu (wenige Sekunden, chrony behält
dabei seine Messwerte). Vorher prüft chronyd die neue `chrony.conf`: Würde er sie ablehnen, speichert
ntp-gui die Änderung nicht und nennt den Grund (auch schon in der Vorschau); lehnt er eine Datei beim
Neuladen ab, bleibt die bisherige aktiv, und Übersicht und Ereignisprotokoll nennen den Grund. Ist eine
gespeicherte Einstellung beim Start des Containers ungültig, startet ntp-gui ohne genau diesen Wert und
meldet das, statt gar nicht zu starten. Schützende Einstellungen (Bind-Adresse, erlaubte und gesperrte
Netze, Ratelimit) lässt es dabei nie weg – betrifft die Ablehnung eine davon, startet der Container nicht.
Liegt die Ursache in der Compose-Datei (z. B. `EXTRA_CHRONY_CONF`), sagt das Start-Log das. Werte, die in `chrony.conf` oder
`ptp4l.conf` landen, dürfen keine Steuerzeichen enthalten; IPv6-Adressen und Netze nehmen keine
Scope-ID (`%eth0`) an.

- Gespeichert wird in `/var/lib/chrony/ntp-gui/settings.json` (Rechte `0600`). Damit das eine
  Neuerstellung des Containers übersteht, muss `/var/lib/chrony` auf einem **Volume** liegen –
  die mitgelieferten Compose-Dateien tun das; das Dashboard warnt, wenn nicht.
- **Schutzmodus bei nicht lesbarer `settings.json`:** Ist die Datei vorhanden, aber beschädigt,
  abgeschnitten oder nicht lesbar, läuft ntp-gui nicht still mit Standardwerten weiter (ein dort
  gesetztes Passwort fiele sonst weg):
  - Das Dashboard antwortet bis auf `/healthz` mit 503 „Einstellungen nicht lesbar“ – auch `/metrics`
    und die API. Mit `WEB_USER`/`WEB_PASSWORD` aus der Umgebung kommst du nach der Anmeldung
    trotzdem hinein; Speichern, Passwort ändern und das Wiederherstellen einer Sicherung bleiben
    gesperrt, damit die Datei nicht überschrieben wird.
  - Der Zeitserver läuft im Notbetrieb: Die gespeicherten schützenden Einstellungen sind unbekannt,
    deshalb antwortet er nur Netzen aus `ALLOW_NETWORKS` (ohne die Variable keinem Client) und mit
    Ratelimit „streng“. Sonst gelten Umgebung und Standardwerte.
  - Jedes erfolgreiche Speichern legt dieselbe Fassung zusätzlich als `settings.json.bak` ab (Rechte
    `0600`). Ist `settings.json` beschädigt, hebt das Dashboard sie als `settings.json.defekt-<Zeit>`
    auf (höchstens drei Fassungen), bevor du sie ersetzt. Das Container-Log und der Hinweis im
    angemeldeten Dashboard nennen beide Dateien samt Stand der Kopie; die Sperrseite ohne Anmeldung sagt
    nur, dass `settings.json.bak` daneben liegt.
    Zurück zum letzten funktionierenden Stand:
    `docker compose exec -u ntpgui ntp-gui cp /var/lib/chrony/ntp-gui/settings.json.bak /var/lib/chrony/ntp-gui/settings.json`
  - Repariere die Datei oder ersetze sie durch eine funktionierende Kopie (`settings.json.bak` oder
    aus einer Sicherung entpackt); danach entsperrt sich das Dashboard von selbst, für den Zeitserver
    starte den Container neu. Löschst du sie stattdessen, beginnt alles mit Standardwerten – dann ist auch ein
    im Dashboard gesetztes Passwort weg. Setze vorher `WEB_USER`/`WEB_PASSWORD` oder
    `WEB_REQUIRE_AUTH=true`.
- Ein **Passwort** fürs Dashboard lässt sich direkt dort setzen (gespeichert als PBKDF2-Hash).
  `WEB_USER`/`WEB_PASSWORD` aus der Umgebung haben Vorrang. Mehr dazu, auch zum Betrieb auf einem
  VPS, unter [Anmeldung und Zugang](#anmeldung-und-zugang).
- `WEB_READONLY=true` sperrt alle Änderungen – das Dashboard zeigt dann nur an.
- **Exportieren/Importieren** (Reiter Sichern → „Nur Einstellungen übertragen“) überträgt nur die
  Dashboard-Werte als JSON (ohne Passwort). Alles andere sichert
  [Sichern und wiederherstellen](#sichern-und-wiederherstellen).
- Eine gemountete `/config/chrony.conf` bzw. `/config/ptp4l.conf` ersetzt die erzeugte
  Konfiguration weiterhin komplett.

Änderungen per API sind gegen CSRF geschützt: sie brauchen den Header `X-NTP-GUI: 1`, JSON
als Inhalt und – falls der Browser einen `Origin` mitschickt – denselben Host. Für Skripte
gibt es [API-Schlüssel](#api-schlüssel); mit ihnen entfällt der Header.

## Per DHCP verteilen (Option 42)

Der Zeitserver nützt nur etwas, wenn die Clients ihn kennen. DHCP Option 42 (`ntp-servers`)
verteilt die Adresse automatisch, der Client fragt danach direkt bei ntp-gui an:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/graphics/dhcp-flow-dark.svg">
  <img alt="Ablauf: DHCP-Offer und -Ack enthalten Option 42 mit der Adresse von ntp-gui, danach fragt der Client per NTP an" src="docs/graphics/dhcp-flow-light.svg">
</picture>

Die Option wird im DHCP-Server eingetragen. Beispiele mit der Server-IP `192.168.1.10`:

**ISC dhcpd** (`/etc/dhcp/dhcpd.conf`)
```
option ntp-servers 192.168.1.10;
```

**Kea DHCPv4** (`kea-dhcp4.conf`)
```json
"option-data": [
  { "name": "ntp-servers", "data": "192.168.1.10" }
]
```

**dnsmasq**
```
dhcp-option=42,192.168.1.10
```

**OPNsense / pfSense**
Services → DHCP Server → (Interface) → *NTP Server 1* = `192.168.1.10`

**MikroTik RouterOS**
```
/ip dhcp-server network set [find] ntp-server=192.168.1.10
```

**UniFi**
Settings → Networks → (Netzwerk) → DHCP → *NTP Server* = `192.168.1.10`

**Windows Server DHCP**
Bereichsoptionen → *042 NTP-Server* → `192.168.1.10`

**FRITZ!Box**
Die FRITZ!Box verteilt Option 42 nicht frei konfigurierbar. Dort entweder Heimnetz →
Netzwerk → Netzwerkeinstellungen → *Zeitserver* setzen (sofern das Modell es anbietet),
oder die Clients direkt konfigurieren.

Für IPv6 ist Option 42 nicht zuständig – dort verteilt man NTP über DHCPv6 Option 56
(`OPTION_NTP_SERVER`) bzw. über den Router Advertisement Daemon.

### Clients einrichten – Konfigurator (ab 1.16)

Unter **Clients → Konfigurator öffnen** (`#/clients/einrichten`) baut ntp-gui fertige Einstellungen für deine
Geräte – zum Kopieren oder Herunterladen, jeweils mit einer **Prüfzeile**:

| Format | Ausgabe | Prüfen |
|---|---|---|
| chrony | `/etc/chrony/sources.d/ntp-gui.sources`, danach `chronyc reload sources` | `chronyc sources` |
| systemd-timesyncd | `/etc/systemd/timesyncd.conf.d/ntp-gui.conf` | `timedatectl timesync-status` |
| Windows | `w32tm`-Befehle für Einzelrechner, `.reg`-Datei, Pfad der Gruppenrichtlinie | `w32tm /query /status` |
| cloud-init | `ntp:`-Block (mit NTS: chrony-Drop-in per `write_files`) | `cloud-init status --long` |
| Ansible | Task mit dem chrony-Drop-in und Handler `chronyc reload sources` | `chronyc sources` |
| DHCP | dnsmasq (Option 42, DHCPv6 Option 56), ISC dhcpd, Kea (JSON) | `dnsmasq --test`, `dhcpd -t` bzw. `dhcpd -6 -t`, `kea-dhcp4 -t` bzw. `kea-dhcp6 -t` (je nach erzeugtem Block) |

Eingaben: diese Instanz, weitere eigene Instanzen aus dem Verbund, frei eingetragene Server, optional eine
gemeinsame Adresse (Name oder virtuelle IP für mehrere Instanzen), NTS (nur angeboten, wenn diese Instanz NTS
anbietet), Poll-Intervall und eine Notfall-Quelle. Angenommen werden nur IP-Adressen und Hostnamen nach RFC 1123 –
Zeilenumbrüche, Anführungszeichen, Leerzeichen, `;` oder `$()` lehnt ntp-gui ab. ntp-gui baut nur Text: keine
Verbindung zu den Geräten, keine Software auf den Geräten, keine Befehle für Router oder Switches. Danach zeigt der
Bereich **„Hat es geklappt?“**, ob das Gerät schon fragt – passiv aus der Client-Liste. Ausführlich:
[docs/integrationen/clients-einrichten.md](docs/integrationen/clients-einrichten.md). API:
`GET /api/v1/clients/config?servers=192.168.1.10&poll=6` (Recht `read`).

## Zeitserver erzwingen

Option 42 ist nur ein Angebot. Viele Geräte ignorieren es und fragen fest eingebaute
Namen: Windows `time.windows.com`, Apple `time.apple.com`, Android `time.android.com`,
Sonos, Fire TV, Router, IoT-Geräte meist `pool.ntp.org`. Das ist nicht nur unschön: Ohne
Internet gehen diese Uhren falsch, und auf der Seite **Clients** tauchen sie gar nicht auf.
Die Seite **Clients → Zeitserver erzwingen** liefert dafür fertige Anleitungen – mit der
Adresse deines Servers schon eingesetzt – und eine Prüfung.

Es gibt zwei Wege, beide zusammen sind am gründlichsten:

| Weg | Wie | Erreicht | Erreicht nicht |
|---|---|---|---|
| **DNS-Umschreibung** | Der DNS-Server im LAN beantwortet `time.windows.com` & Co. mit der Adresse von ntp-gui | Geräte, die einen Namen fragen und deinen DNS-Server nutzen | fest eingetragene IP-Adressen, Geräte mit eigenem DNS (DNS-over-HTTPS, `8.8.8.8` fest) |
| **Firewall-Umleitung** (DNAT) | Der Router leitet jedes NTP-Paket (UDP 123), das ins Internet will, auf ntp-gui um | wirklich jedes Gerät | – |

**Unterstützte Systeme:** DNS – AdGuard Home, Pi-hole, dnsmasq, Unbound; Firewall –
OPNsense/pfSense, MikroTik, OpenWrt, nftables (Linux) und UniFi. Die Namensliste deckt
Windows/Xbox, Apple, Google/Android, Amazon, die Linux-Distributionen, OpenWrt/pfSense/OPNsense,
Ubiquiti, Sonos, die FRITZ!Box als Client, VMware, NIST und `*.pool.ntp.org` ab. Eigene
Namen (etwa den fest eingetragenen Server einer Kamera) trägst du unter **Einstellungen → LAN-Server →
Erweitert → Weitere Namen für „Zeitserver erzwingen“** ein (`ENFORCE_HOSTNAMES`).

Worauf die Anleitungen achten – und warum:

- **ntp-gui selbst ist ausgenommen.** Sonst landen auch die Anfragen von ntp-gui an seine
  eigenen Quellen wieder bei ntp-gui – eine Schleife, die Uhr hätte keine echte Quelle mehr.
  Bei der Firewall heißt das: eine Ausnahme für die Adresse des Servers. Beim DNS: Der
  ntp-gui-Host bekommt einen anderen DNS-Server oder ist in AdGuard/Pi-hole von der Regel
  ausgenommen (AdGuard: `client=~<IP>`).
- **Hairpin.** Stehen Gerät und ntp-gui im selben Netz, geht die Antwort von ntp-gui direkt
  ans Gerät – am Router vorbei, mit dem falschen Absender, und das Gerät verwirft sie. Die
  Firewall-Anleitungen enthalten dafür eine Masquerade-/SNAT-Regel. Nachteil: ntp-gui sieht
  diese Geräte dann alle unter der Adresse des Routers. Sauberer ist ein eigenes VLAN für
  ntp-gui.
- **NTS-Namen werden nie umgeschrieben.** Ein NTS-Client prüft per TLS-Zertifikat, dass er
  wirklich mit `time.cloudflare.com` oder `ptbtime1.ptb.de` spricht. Biegst du den Namen um,
  scheitert die Prüfung, und das Gerät bekommt *gar keine* Zeit mehr. Deshalb fehlen
  `time.cloudflare.com`, `nts.netnod.se`, `ptbtime1–4.ptb.de`, `nts.time.nl` und
  `ntp.zeitgitter.net` absichtlich – und eignen sich umgekehrt gut als Quellen für ntp-gui
  selbst, weil sie nie zu dir zurückgebogen werden. Ebenso nie umgeschrieben: `fritz.box`.
- **Samsung- und LG-Fernseher** holen die Zeit per HTTPS vom Hersteller, nicht per NTP. Eine
  Umschreibung würde dort nur die Uhr kaputtmachen; sie stehen darum nicht auf der Liste.
- **Anderer NTP-Port als 123?** DNS biegt nur die Adresse um, nicht den Port – dann hilft nur
  die Firewall-Umleitung.

Der Knopf **Prüfen** löst die Namen über den DNS-Server des Containers auf, schickt je eine
NTP-Anfrage an sie und an zwei öffentliche Server und vergleicht die Antworten mit diesem
Server. Ergebnis je Name: *DNS-Umschreibung wirkt*, *teilweise* (meist fehlt die
AAAA-Sperre für IPv6), *nicht umgeschrieben* oder *keine Antwort*. Wird die Anfrage von
ntp-gui an einen öffentlichen Server zu ntp-gui selbst zurückgeleitet, meldet die Prüfung
eine **Schleife**, ebenso, wenn eine eigene Zeitquelle per DNS auf ntp-gui zeigt. Gesendet
wird nur auf deinen Klick, höchstens einmal je 30 Sekunden, und nur NTP-Anfragen – keine
Daten über deine Instanz. Ob ein *Gerät* wirklich umgeleitet wird, kann der Server nicht von
innen sehen; dafür zeigt die Seite einen Selbsttest für Windows, macOS und Linux.

### DNS für ntp-gui (gegen Schleifen durch DNS-Umschreibung)

Schreibt dein DNS-Server im LAN (AdGuard Home, Pi-hole, dnsmasq) Zeitserver-Namen auf ntp-gui um
und nutzt ntp-gui denselben DNS, fragt chronyd für `pool.ntp.org` sich selbst. Abhilfe:
ntp-gui eigene DNS-Server geben – im Dashboard unter **Einstellungen → Quellen → DNS für ntp-gui** oder
per Umgebungsvariable:

```yaml
environment:
  DNS_MODE: dot                      # system (Standard) | servers | dot | doh
  DNS_DOT: "dns.quad9.net one.one.one.one"
  # DNS_SERVERS: "9.9.9.9 149.112.112.112"          # Modus servers (nur IP-Adressen)
  # DNS_DOH: "https://dns.quad9.net/dns-query"      # Modus doh
  # DNS_PIN: "dns.quad9.net=9.9.9.9"                # optional: feste Adressen für DoT/DoH
  # DNS_FALLBACK: "false"                           # kein Rückfall auf den System-DNS
```

ntp-gui startet dann einen kleinen Weiterleiter **nur auf 127.0.0.1** im Container und trägt
ihn in `/etc/resolv.conf` ein (das Original wird gesichert und beim Zurückschalten, Beenden
und nach einem Absturz zurückgeschrieben). chronyd, NTS und die Prüfung „Zeitserver erzwingen“
nutzen ab da deine Server. DNS-over-TLS (853/tcp) und DNS-over-HTTPS (443/tcp) sind
verschlüsselt, prüfen das Zertifikat und sind auch von einer DNS-Umleitung per Firewall
(Port 53) nicht betroffen. Antwortet keiner deiner Server, fragt ntp-gui den ursprünglichen
DNS (abschaltbar mit `DNS_FALLBACK=false`) und meldet das als Ereignis „DNS“. Den Zustand
zeigen **Einstellungen → Quellen → DNS für ntp-gui**, die Kachel **Dienste** der Übersicht und
`/api/v1/dns`.

Ist das Dateisystem schreibgeschützt (`read_only: true`), setz zusätzlich `dns: 127.0.0.1`
beim Dienst in der Compose-Datei. Dann gibt es keinen System-DNS mehr, der die Namen von
DoT/DoH-Servern auflösen kann: Trag die Server unter „Feste Adressen für DoT/DoH“ ein
(`DNS_PIN=dns.quad9.net=9.9.9.9`) oder nutze den Modus „Eigene DNS-Server“ mit IP-Adressen.

Die Firewall-Anleitungen unter **Zeitserver erzwingen** enthalten außerdem eine optionale
**DNS-Umleitung per Firewall** (Port 53 auf AdGuard/Pi-hole) – mit Pflicht-Ausnahme für
ntp-gui und den DNS-Server selbst.

Fällt einer deiner eigenen DNS-Server aus oder antwortet wieder, steht das je Server im
Ereignisprotokoll. ntp-gui prüft alle eigenen Server 20 s nach dem Start und dann alle 15 min;
die Einstellungen zeigen „Letzte erfolgreiche Auflösung“ und „Erreichbar“. NTS-Quellen brauchen
ihren Namen – mit nur einem eigenen DNS-Server rät ntp-gui zu einem zweiten, unabhängigen.

Link-local-Adressen (`169.254.0.0/16`, `fe80::/10`) und bekannte Metadaten-Adressen nimmt ntp-gui
nie als DNS-Server, DoT-/DoH-Server oder feste Adresse an. Ein Resolver auf Loopback (anderer Port
als 53) bleibt im LAN möglich; mit `OUTBOUND_TARGETS=public` sind nur öffentliche Adressen erlaubt.

### Wochen- und Monatsbericht, CSV-Export

Unter **System → Bericht** (`#/system/bericht?von=JJJJ-MM-TT&bis=JJJJ-MM-TT`) fasst ntp-gui 1 bis 31 ganze Tage
zusammen – Vorgaben **Woche** (letzte 7 Tage), **30 Tage** und **Vormonat**, Tage in der Zeitzone des Servers.
Gerechnet wird aus der 5-Minuten-Verdichtung des Verlaufs (nur, was der Verlauf noch hat, Standard 30 Tage):

- **Anteil synchron** (Quelle ausgewählt und |Offset| unter 50 ms – dieselbe Regel wie der Tagesbericht der
  Zeitleiste), **Anteil innerhalb 1 ms und 10 ms**, **größte Abweichung** und **P99** (Obergrenze der
  1-2-5-Stufe, in der das 99. Perzentil liegt),
- **Holdover**-Zeit mit den längsten Abschnitten, **Neustarts**, **GPS-Verfügbarkeit** (Anteil mit Fix),
  **Clients** nur als Anzahl (höchste und mittlere),
- je Quelle Verfügbarkeit und **Ausfälle** – benannt nur nach Art (GPS, PPS, NTP 1 …), bekannte öffentliche
  Zeitdienste mit Namen, eigene Adressen und Hostnamen nie,
- zwei Diagramme (größte Abweichung je Stunde, Anteil synchron je Tag), **Zustandsband** je Tag, Werte je Tag und
  die **Ereignisliste** (Titel durch den Datenschutzfilter, Adressen als Pseudonym).

**Drucken / PDF** öffnet den Druckdialog des Browsers: immer hell, A4, ohne Navigation und Knöpfe. Für Skripte:
`GET /api/v1/report?von=…&bis=…` (Leserecht, ein `summary`-Schlüssel bekommt `403`).

**CSV**: `GET /api/v1/history?format=csv&step=3600&von=…&bis=…` (oder `range=` in Sekunden, Standard 7 Tage) liefert
die feste Spaltenliste `t` (UTC, ISO 8601), `offset_s`, `freq_ppm`, `error_bound_s`, `source_kind` (Art der gewählten
Quelle: GPS, PPS, PTP, NTP, DCF77, REFCLOCK oder HOLDOVER), `gps_fix_pct`, `ptp_offset_ns` – keine Position, keine
Satellitenzahl, kein HDOP, keine Quellennamen, keine Client-Adressen. Stufen `step`: 300, 900, 3600, 21600, 86400 s;
höchstens 92 Tage und 10 000 Zeilen. Die Zeilen beginnen ab Mitternacht in der Ortszeit des Servers (`t` nennt den
Beginn in UTC); mit `von`/`bis` decken sich die Tageszeilen also mit den Tagen des Berichts. Unplausible Rohwerte
(PTP-Offset ab 10¹¹ ns, also 100 s, etwa beim Einrasten auf eine noch nicht gestellte PHC, Frequenz ab 10⁶ ppm) gehen nicht in
die Mittel ein; liegt ein Mittel trotzdem außerhalb, bleibt die Zelle leer. **Trennzeichen:** Standard ist Komma mit Dezimalpunkt (RFC 4180, für Skripte und
englische Tabellenkalkulationen); `sep=semicolon` liefert Semikolon mit Dezimalkomma, so öffnen ein deutsches Excel
oder LibreOffice die Datei direkt richtig. Offset und Fehlerschranke stehen in Exponentenschreibweise
(`1.234560e-06`). Textzellen sind gegen Formel-Injektion geschützt (ein `'` vor `=`, `+`, `-`, `@`, Tab, CR). Den
Download gibt es auch im Bericht (Knopf **CSV herunterladen**).

### Quellen-Zeugnis

Auf der Seite **Zeitquellen** steht unter der Tabelle das **Zeugnis**: wie sich jede Quelle in den letzten
**7 oder 30 Tagen** geschlagen hat (Umschalter in der Karte). Berechnet wird es aus dem vorhandenen Verlauf –
ohne zusätzliche Abfragen, nichts davon geht hinaus – und höchstens stündlich neu:

- **Erreichbar**: Anteil der Zeit mit Messung (vom ersten bis zum letzten Auftreten der Quelle),
- **ausgewählt / kombiniert** (`*` / `+`) und **Falseticker / zu unruhig** (`x` / `~`) in Prozent,
- **Versatz**: Median der Abweichung vom Median aller Netzquellen im selben 5-Minuten-Fenster (nur
  Fenster mit mindestens drei Netzquellen – mit zweien lässt sich nicht sagen, welche danebenliegt; ab drei
  verschiebt eine einzelne verstellte Quelle den Median nicht; ab vier zählen für eine Netzquelle die übrigen
  ohne sie selbst), dazu die **Streuung** (Interquartilsabstand).
  Bei einer Referenzuhr wie GPS oder PPS stehen beide nur zur Information da und zählen nicht zur Note,
- **Lücken**: wie oft die Quelle mindestens 5 Minuten ohne Messung war, und die längste Lücke,
- eine **Note** von 1 (sehr gut) bis 5 (mangelhaft) mit dem Grund, jede Spalte mit ⓘ.

Mitglieder eines Pools stehen, soweit chrony den Namen kennt, unter dem Pool-Namen. Mit weniger als einer
Stunde Verlauf steht „Noch keine Daten, erste Auswertung nach 1 h“ da. Aus dem 7-Tage-Zeugnis entstehen
**Hinweise** in der Übersicht – Falseticker in mindestens 5 % der Zeit, Versatz über 1 ms, Erreichbarkeit
unter 80 % und „Nur eine Netzquelle: keine Mehrheitsentscheidung möglich“; zu einer Quelle nur, solange chrony sie
kennt. Es sind nur Hinweise (Stufe „Info“): Sie zählen nicht zum Gesamturteil, färben die Ampel also nicht
gelb – auch nicht im Verbund –, und ntp-gui ändert an den Quellen nichts. Für Skripte: `GET /api/v1/sources/report?days=7|30` (Leserecht).

### Schleifen erkennen (DNS-Umschreibung / NAT-Umleitung)

Leitest du Zeitserver-Anfragen im LAN auf ntp-gui um (AdGuard/Pi-hole per DNS, UniFi/OPNsense per NAT), braucht **ntp-gui selbst eine Ausnahme**. Sonst fragt chronyd beim Versuch, `pool.ntp.org` zu erreichen, am Ende sich selbst. ntp-gui erkennt das von allein:

- **Ereignis** „pool.ntp.org zeigt auf dich selbst – vermutlich DNS-Umschreibung ohne Ausnahme für ntp-gui“ bzw. „… NAT-Umleitung ohne Ausnahme für ntp-gui“, spätestens zwei Poll-Intervalle nach der ersten Antwort. Dazu ein kritischer Hinweis in der Übersicht, `GET /api/v1/loops` und die Metrik `ntpgui_source_loops`.
- **Selbsttest** unter Clients → Zeitserver erzwingen → Prüfen: Für jede eigene Quelle siehst du die Kette *Name → Resolver → Adresse → Antwort*, für alle Adressen eines Namens.
- **Abhilfe DNS:** Unter Einstellungen → Quellen → „DNS für ntp-gui“ eigene Server eintragen, am besten zwei unabhängige DoT/DoH-Server. Oder in AdGuard eine Ausnahme für ntp-gui anlegen (`@@||pool.ntp.org^$dnsrewrite,client=<IP-von-ntp-gui>` oder ein eigener Client).
- **Abhilfe NAT:** In der Umleitungsregel die Adresse von ntp-gui als Quelle ausnehmen (UniFi: Quelle ≠ ntp-gui) oder ntp-gui in ein eigenes VLAN legen.

Für die Gegenprobe fragt ntp-gui den eigenen chronyd über 127.0.0.1 und die eigene LAN-Adresse; das klappt mit den Standard-Freigaben. Die Erkennung liest nur – an der Zeit ändert sie nichts. Ist die Schleife weg, folgt „Schleife behoben“.

### Wie genau gehen meine Clients?

Die Seite **Clients** zeigt je Gerät, wie weit seine Uhr danebenliegt – **rein passiv**: Jede
NTP-Anfrage trägt die Uhrzeit des Clients beim Absenden, der Kernel stempelt sie beim
Empfang mit der Zeit dieses Servers. Die Differenz ist die Abweichung der Client-Uhr (plus
die Laufzeit im LAN, meist unter 1 ms). Positiv heißt: die Uhr des Geräts geht vor. An die
Geräte wird dabei nichts gesendet – nur auf deinen Klick „Aktiv nachmessen“ (siehe unten).

| Zustand | Bedeutung |
|---|---|
| **messbar** | Der Client schreibt seine echte Uhrzeit in die Anfrage – das tun die meisten einfachen Clients (SNTP), etwa Windows, systemd-timesyncd, klassisches ntpd und viele IoT-Geräte |
| **nicht messbar (verschleiert)** | chrony, OpenNTPD, NTPsec und NTS-Clients schreiben absichtlich eine Zufallszahl, damit Dritte ihre Uhr nicht auslesen können – gutes Verhalten, kein Fehler |
| **nicht messbar (ohne Zeitstempel)** | Der Client sendet gar keine Uhrzeit mit |
| **Uhr liegt mehr als einen Tag daneben** | gleichbleibend absurde Werte, z. B. 1970 nach einem Batterietausch – die Uhr ist wirklich falsch |

Voraussetzungen:

- **`CAP_NET_RAW`** – der Container liest NTP-Pakete über einen Paket-Socket mit; ein Filter
  im Kernel lässt nur UDP an den NTP-Port durch. In Docker ist `NET_RAW` Standard; wer
  Capabilities mit `cap_drop: [ALL]` entfernt, ergänzt `cap_add: [NET_RAW]` (die Vorlagen tun das).
  Hat der Container `NET_RAW`, bekommt das Dashboard sie immer – die Messung lässt sich deshalb
  jederzeit ohne Neustart ein- und ausschalten.
- **Host-Netzwerk** (`network_mode: host`, wie in der All-in-one-Datei) – nur ohne NAT sieht
  der Container die echten Client-Adressen. Hinter der Docker-Bridge erscheinen alle Geräte
  unter einer Adresse.

**Datenschutz:** Die Messwerte bleiben auf dieser Instanz (in `ntp-gui.db`). Ins
Diagnosepaket kommt die Client-Liste nur, wenn du es ankreuzt – und dann mit Pseudonymen
(`client-07`) statt Adressen. Abschalten: `CLIENTMON=false` oder in den Einstellungen
(wirkt ohne Neustart). API: `/api/clients/offsets`.

### Ein Gerät im Detail

Ein Klick auf ein Gerät in der Liste unter **Clients** öffnet seine eigene Seite
(`#/clients/192.168.1.23`).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/clients-detail-dark.png">
  <img alt="Detailseite eines Clients: Abweichung über die Zeit, Abstand der Anfragen, vermutete Software und Gerätedaten" src="docs/screenshots/clients-detail-light.png">
</picture>

Dort siehst du:

- wie die Uhr des Geräts in den letzten 7 Tagen lag: Sägezahn = läuft weg und wird
  nachgestellt, Sprung = stellt selten nach;
- wie oft das Gerät fragt (tatsächlicher Abstand und das Poll-Feld aus der Anfrage);
- ob es messbar ist, und wenn nicht, warum;
- welche Software vermutlich fragt (Windows, systemd-timesyncd, chrony/NTPsec, ntpd,
  ESP32/IoT, Apple), mit Begründung und klar als **Vermutung** markiert;
- seinen Namen aus dem DNS – nur wenn du `CLIENTS_RDNS=true` setzt, nur für private Adressen
  und nur, wenn kein beteiligter DNS-Server öffentlich ist; nie über DoT/DoH;
- seine MAC-Adresse, nur wenn das Gerät im selben Netz steht. Den Hersteller zeigt ntp-gui nur,
  wenn eine OUI-Liste vorliegt, z. B. als Datei `/config/oui.txt` aus
  https://standards-oui.ieee.org/oui/oui.txt. MAC-Adressen verlassen die Instanz nie.

Du kannst jedem Gerät einen **eigenen Namen und eine Notiz** geben. Beides bleibt auf der
Instanz. Gespeicherte Ereignisse nennen nur die Adresse, den Namen setzt erst die Anzeige ein.
Ins Diagnosepaket gelangt nie ein Name, Notizen werden nie exportiert. **Benachrichtigungen**
nennen ab 1.5 den Namen, den du dem Gerät gegeben hast („Uhr von NAS Keller weicht um +1,2 s
ab“), ohne Namen „Gerät ohne Namen“ – die LAN-Adresse nur mit `NOTIFY_LAN_ADDRESSES=true`.

**Aktiv nachmessen** schickt genau eine NTP-Anfrage an das Gerät. Router, NAS und manche
Kameras sind selbst Zeitserver und antworten; dann siehst du ihre Uhr, auch wenn sie ihre
Sendezeit verschleiern. Die meisten Geräte antworten nicht, das ist normal. Das geht nur bei
bekannten Geräten mit privater Adresse (nicht fe80::), pro Gerät höchstens alle 30 s.

Der **Netzüberblick** auf der Clients-Seite zeigt die Verteilung der Abweichungen, die Geräte
mit der größten Abweichung, verstummte Geräte und Geräte, die öfter als alle 8 s fragen.

**Alarm:** Mit `CLIENTS_ALARM_MS=1000` (oder in den Einstellungen unter LAN-Server → Erweitert)
meldet ntp-gui das Ereignis „Uhr von … weicht um … ab“, sobald ein Gerät zweimal in Folge mehr
als eine Sekunde danebenliegt. Mit einem [Benachrichtigungskanal](#benachrichtigungen) für die
Art „Clients“ landet die Meldung z. B. auf dem Handy.

### „Mein Gerät bekommt keine Zeit“: geführte Fehlersuche (ab 1.11)

Die Karte **Clients → Mein Gerät bekommt keine Zeit** fängt beim Symptom an. Du gibst die
IP-Adresse des Geräts ein (IPv4 oder IPv6; Namen werden bewusst nicht aufgelöst), ntp-gui geht
eine feste Prüfliste durch und nennt **genau einen Befund** mit dem nächsten Schritt:

1. **Erlaubte Netze** – liegt die Adresse in `ALLOW_NETWORKS` und nicht in `DENY_NETWORKS`
   (die genaueste Zeile gilt, wie bei chronyd; `all` in `DENY_NETWORKS` sperrt alle Geräte)?
2. **Dienst lauscht** – hat chronyd einen UDP-Socket auf dem NTP-Port, passt `BIND_ADDRESS` zur
   Adressfamilie des Geräts, ist der Port 123 (oder fragt das Gerät schon den eingestellten Port)?
3. **Server synchron** – oder im Inselbetrieb; ist `SERVE_UNSYNCED` aus (Standard, sobald
   „Erlaubte Netze“ öffentliche Adressen enthält), bekommen Geräte ohne Quelle keine gültige Zeit.
4. **Netzmodus** – erscheinen im Bridge-Netz alle Anfragen als Gateway des Docker-Netzes?
5. **Anfragen angekommen** – kennen chronyd oder die eigene Messung das Gerät, ist es verstummt?
6. **Begrenzung** – hat das Ratelimit Anfragen dieses Geräts verworfen? Bei öffentlich erreichbarem
   Server rät die Prüfung nicht zum Lockern, sondern zu einem längeren Abfrageintervall des Geräts.
7. **Uhr des Geräts** – messbar, und wie weit liegt sie daneben?

Befund ist das erste Problem, sonst der erste Hinweis. Wo es passt, stehen die Anleitungen für
Windows (`w32tm`), systemd-timesyncd, chrony und macOS darunter. Die Prüfung braucht eine
Anmeldung, liest nur, was der Server schon weiß, und schickt nichts ins Netz. Nachmessen geht
weiter nur über **Aktiv nachmessen** auf der Seite des Geräts (private Adressen, gedrosselt).
API: `/api/clients/troubleshoot?ip=` (Leserecht). Direkt zur Karte springt `#/clients?s=fehlersuche`
(so verlinkt auch die Diagnose-Seite).

### Ausgabe vom Gerät prüfen (ab 1.16)

Die Fehlersuche sieht das Gerät von außen. Kommst du an das Gerät heran, sagt seine eigene Sicht oft mehr:
Führe dort einen Befehl aus, den das System ohnehin mitbringt, und füge die Ausgabe in die Karte
**Clients → Ausgabe vom Gerät prüfen** ein (`#/clients?s=ausgabe`). Keine Software, kein Agent auf dem Gerät.

| System | Befehl |
|---|---|
| Windows (englisch und deutsch) | `w32tm /query /status /verbose` (auch ohne `/verbose`), `w32tm /query /peers` |
| Linux mit systemd | `timedatectl timesync-status`, `timedatectl status` |
| chrony | `chronyc -n tracking`, `chronyc -n sources` |
| ntpd/ntpsec | `ntpq -pn` |

ntp-gui erkennt den Befehl und nennt **genau einen Befund** mit dem nächsten Schritt, zum Beispiel
„fragt time.windows.com statt ntp-gui“, „Quelle: Local CMOS Clock – Windows synchronisiert nicht“,
„letzte Synchronisierung vor 9 Tagen“, „NTP aus“ oder „folgt ntp-gui, Abweichung +0,3 ms“. Verglichen wird
mit den Adressen dieser Instanz (Netzwerkschnittstellen, die unter „Eigene Geräte“ eingetragene Adresse), ihren
Namen (Rechnername, NTS-Name, Name in der Adresszeile des Browsers) und den eigenen Instanzen im Verbund – ohne
Namensauflösung; bei Windows zählt auch die Quell-IP aus `w32tm /query /status`. Ein Kurzname der Instanz wie
„time“ macht time.windows.com nicht zu ntp-gui. Läuft ntp-gui im Bridge-Netz, trage unter „Eigene Geräte“ die
Adresse des Docker-Hosts ein, sonst erkennt die Prüfung diese Instanz nicht. Eine eigene GPS-/PPS-Referenzuhr
meldet die Prüfung als „eigene Referenzuhr, keine Netzquelle“. Der Befund verlinkt auf **Clients einrichten** mit dem passenden
Format und auf die Fehlersuche.

Der Text bleibt bei der Prüfung: höchstens 32 KB, zeilenweise gelesen, nichts wird ausgeführt, gespeichert,
protokolliert oder weitergegeben. API: `POST /api/v1/clients/outputcheck` mit `{"text": "…"}` (Recht `read`, aus
dem Dashboard mit der üblichen CSRF-Prüfung; geht auch bei `WEB_READONLY`, weil es nichts ändert). Fehlercodes:
`OUTPUT_EMPTY`, `OUTPUT_BINARY`, `OUTPUT_UNKNOWN` (400) und `TOO_LARGE` (413). Ausführlich:
[docs/integrationen/ausgabe-pruefen.md](docs/integrationen/ausgabe-pruefen.md).

### Clients 3: Uhrgüte, Gruppen, Regeln, Gerätepass (ab 1.5)

Auf der Seite **Clients** siehst du, wie gut die Uhren in deinem Netz gehen:

- **Uhrgüte** (0–100) je Gerät und die **schlechtesten Uhren im Haus**; auf der Detailseite dazu die Gangabweichung in ppm („die Uhr läuft 50 ppm zu schnell“). Fragt ein Gerät in ganz gleichmäßigen Abständen, lassen sich fester Versatz und Gang nicht trennen – dann steht dort ehrlich „höchstens … ppm“.
- **Gruppen und Netze:** Benenne deine Netze (z. B. `IoT = 10.0.30.0/24`) und vergleiche je Gruppe Anzahl, Median-Abweichung und Anteil „gut“ – auch nach VLAN oder Software. Fragt in einem Netz kein Gerät, fehlt dort meist die DHCP-Option 42 oder die Umleitung.
- **Regeln je Gerät:** „melden, wenn die Kamera seit 6 h nicht mehr fragt“, eine eigene Alarm-Schwelle, stumm schalten, erwartete Software.
- **NTS für Clients:** ob ein Gerät NTS nutzt (bei eingeschaltetem NTS-Server) und ob seine Software es könnte.
- **Gerätepass:** eine druckbare Seite je Gerät mit Empfehlung und passendem Befehl, z. B. für die Doku im Homelab. Eine gefilterte Kopie (ohne Adressen und Namen) kannst du in Foren posten.

Alles bleibt auf deiner Instanz. Benachrichtigungen nennen den Namen, den du einem Gerät gegeben hast. Die LAN-Adresse steht nur mit `NOTIFY_LAN_ADDRESSES=true` dabei.

| Variable | Standard | Wirkung |
|---|---|---|
| `CLIENTS_NEW_DEVICE_ALARM` | `false` | Ereignis „Neues Gerät fragt nach der Zeit“ (nach 24 h Lernzeit, höchstens 5/h) |
| `NOTIFY_LAN_ADDRESSES` | `false` | Private LAN-Adresse zusätzlich zum Gerätenamen in Benachrichtigungen |

### Eigene Geräte prüfen (ab 1.16)

Auf der Seite **Clients** gibt es den Bereich **Eigene Geräte**: Trag Router, NAS, Raspberry Pis oder einen
zweiten Zeitserver ein, und ntp-gui prüft sie regelmäßig – **ohne Agent und ohne Software auf den Geräten**, nur
mit dem, was sie ohnehin können:

- **NTP-Server** (Router, NAS, Zeitserver): eine NTP-Abfrage wie „Aktiv nachmessen“ (Zeitlimit 2 s, höchstens alle
  64 s). Ergebnis: Abweichung zu ntp-gui, Stratum, Referenz-ID, Erreichbarkeit.
- **Linux mit chrony**: `chronyc tracking` und `chronyc sources` an das Gerät (nur lesend, höchstens alle 5 min).
  Auf dem Gerät gehören dafür zwei Zeilen in die `chrony.conf` – die Kachel zeigt sie fertig zum Kopieren:
  `bindcmdaddress <IP des Geräts>` und `cmdallow <IP dieser Instanz>`; den Neustart von chronyd zeigt sie getrennt
  als Shell-Befehl. Damit beantwortet der Monitoring-Port UDP 323 nur diese eine Adresse; aus dem Netz beantwortet
  chronyd ohnehin nur Abfragen, nie Änderungen. Achtung: `bindcmdaddress` ersetzt die IPv4-Bindung an `127.0.0.1` –
  ein lokales Monitoring über `127.0.0.1:323` (z. B. ein Exporter) muss danach `::1` oder die LAN-Adresse fragen.

Je Gerät: Ampel, Abweichung mit Toleranzband (Standard 10 ms), Verlauf über 24 Stunden oder 7 Tage und der Hinweis
**„folgt nicht ntp-gui“**, wenn die Referenz-ID bzw. die ausgewählte Quelle weder auf diese Instanz noch auf eine
eigene Instanz im Verbund zeigt. Trag dafür die LAN-Adresse des Hosts als „Adresse dieser Instanz“ ein – ohne sie
meldet ntp-gui nie „folgt nicht“, weil der Container im Docker-Bridge-Netz seine LAN-Adresse nicht kennt. Dieselbe
Adresse füllt auch den Konfigurator „Clients einrichten“ und die Schnipsel der Clients-Seite vor.
Ausgeschaltet zeigen Kacheln und `/metrics` keine alten Werte; ein Ergebnis älter als drei Intervalle gilt als
veraltet. Ereignisse (Art „Eigene Geräte“) gibt es nach zwei Prüfungen in Folge: nicht
erreichbar, Abweichung über der Toleranz, folgt nicht ntp-gui – jeweils mit genau einem „behoben“.

Grenzen: Standard **aus**; ohne Schalter und ohne Eintrag läuft kein Thread und geht kein Paket hinaus. Geprüft
werden nur Adressen im eigenen Netz (privat oder VPN; Loopback nur mit `OUTBOUND_TARGETS=loopback`), Namen nach der
Auflösung. Höchstens 64 Geräte, eine Prüfung je Sekunde. Ereignisse, Benachrichtigungen und `/metrics`
(`ntpgui_own_device_up{device="d1"}`, `…_offset_seconds`, `…_follows`) nennen nur das Pseudonym `d1` … `d64`; das
Diagnosepaket nur Anzahl, Art und Zustand. Die Geräteliste steht nicht in der Sicherung. Die Ergebnisse sind nur zur
Anzeige – chrony nutzt sie nie als Zeitquelle, die eigene `chrony.conf` bleibt unverändert (`cmdport 0`).
Ausführlich: [docs/integrationen/eigene-geraete.md](docs/integrationen/eigene-geraete.md).

API: `GET /api/v1/owndevices` (Recht `read`), `POST /api/v1/owndevices`, `POST /api/v1/owndevices/delete` und
`POST /api/v1/owndevices/config` (Recht `admin`).

## NTS – abgesicherte Zeit

Klassisches NTP ist unverschlüsselt und unsigniert: Wer im Pfad sitzt, kann eine falsche
Uhrzeit unterschieben – und mit falscher Zeit scheitern Zertifikate, 2FA-Codes und Logs.
**NTS** (RFC 8915) holt per TLS (TCP-Port **4460**) Schlüssel ab und signiert danach jedes
NTP-Paket. Die Genauigkeit bleibt gleich.

Einschalten: in den Einstellungen bei einer Quelle den Haken **NTS** setzen – oder eine
der Vorlagen nehmen. Per Umgebung:

```yaml
environment:
  NTP_NTS_SERVERS: "ptbtime1.ptb.de,ptbtime2.ptb.de,nts.netnod.se,time.cloudflare.com"
```

Öffentliche NTS-Server: `ptbtime1/2/3.ptb.de` (PTB, Braunschweig), `time.cloudflare.com`,
`nts.netnod.se`, `ntp.zeitgitter.net`, `nts.time.nl`. Auf der Seite **Zeitquellen** zeigt
jede Quelle, ob ihre Antworten authentifiziert sind, wie viele Cookies vorrätig sind und
wann der letzte Schlüsselaustausch war.

**Henne-Ei-Problem:** Für TLS muss die Uhr ungefähr stimmen – ein Raspberry Pi ohne
Echtzeituhr startet aber mit falscher Zeit. Deshalb ist `nocerttimecheck 1` voreingestellt
(„Zertifikatszeit beim Start nicht prüfen“): Beim allerersten Abgleich wird die
Gültigkeitszeit des Zertifikats nicht geprüft, danach normal.

### NTS-Server für das LAN

ntp-gui kann NTS auch selbst anbieten. Sinnvoll ist das nur, wenn die Clients NTS können
(chrony ≥ 4, NTPsec) und dem Zertifikat vertrauen – für Windows, macOS und die meisten
Geräte bleibt es bei normalem NTP.

1. Zertifikat (am besten die volle Kette, `fullchain`) und Schlüssel einhängen – nach
   `/config/nts.crt` und `/config/nts.key` (Standard) oder unter `/certs` bzw.
   `/etc/letsencrypt`. **Andere Pfade lehnt ntp-gui ab:** Die Dateien werden in ein
   Verzeichnis kopiert, das chronyd lesen darf; ein freier Pfad würde erlauben, z. B.
   `/etc/shadow` dorthin zu kopieren.
2. `NTS_SERVER=true` setzen (oder im Dashboard unter NTS einschalten) und Port `4460/tcp`
   erreichbar machen.
3. `NTS_SERVER_NAME` auf den Namen setzen, unter dem die Clients den Server erreichen. Er
   muss im Zertifikat stehen (ohne Reverse Proxy ist das derselbe Name wie für NTS-KE).

Beim Start prüft ntp-gui das Paar (PEM-Format, höchstens 1 MB, Schlüssel passt zum
Zertifikat) und legt Kopien für chronyd an (Zertifikat `root:_chrony` `0640`, Schlüssel
`_chrony` `0400` – chronyd darf lesen, aber nicht schreiben; das Dashboard kann den Schlüssel nicht
lesen). Passt das Paar nicht – typisch mitten in einer Erneuerung –, bleiben die
letzten gültigen Kopien aktiv; gibt es keine, bleibt der NTS-Server aus, statt chronyd am
Start zu hindern. Die Seite **Zeitquellen** zeigt Name, Aussteller, Restlaufzeit, ob der
Name im Zertifikat steht und wie viele Zertifikate die Datei enthält. Steht darin nur das
Zertifikat des Servers und stammt es von einer öffentlichen CA (Let's Encrypt, ZeroSSL, Google Trust
Services, Buypass …), meldet die Übersicht „Zwischenzertifikat fehlt“ – dann `fullchain.pem` statt
`cert.pem` eintragen (ntp-gui zählt nur die PEM-Blöcke und liest den Aussteller, ohne
Netzverbindung). Bei einer eigenen CA, die direkt mit der Wurzel signiert (z. B. mkcert), ist ein
einzelnes Zertifikat vollständig; dort gibt es keinen Hinweis.

**Ablauf im Blick:** Die Übersicht warnt 21 Tage vor Ablauf (ACME-Clients erneuern bei etwa einem
Drittel Restlaufzeit, bei 90 Tagen also nach rund 60 Tagen; bei kurzlebigen Zertifikaten später). Ins
Ereignisprotokoll – und damit an deine Benachrichtigungskanäle – kommt bei 30, 14, 7 und 1 Tag
Restlaufzeit je ein Ereignis „Zertifikat“ (Warnung), bei Ablauf ein kritisches; jede Stufe einmal,
danach höchstens wöchentlich eine Erinnerung, auch über Neustarts hinweg. Jede Stufe und jede
Erinnerung geht an die Kanäle, obwohl die Warnung noch offen ist; ein neues Zertifikat meldet einmal
„behoben“. Ist die Laufzeit bekannt, gilt eine Stufe erst, wenn die planmäßige Erneuerung seit einem Tag
fällig ist, und Stufen oberhalb des Erneuerungszeitpunkts entfallen: Bei 90 Tagen kommt die erste
Warnung bei 29 Tagen, bei 47 Tagen beginnt es mit 14 Tagen, bei 6 Tagen gibt es nur „weniger als
einem Tag“ und „abgelaufen“. Hat chrony die Systemuhr (noch) nicht als synchron gemeldet – etwa beim Pi
ohne RTC kurz nach dem Start –, meldet ntp-gui nichts; stellt sich ein gemeldetes „abgelaufen“ nach
einer Uhrkorrektur als falsch heraus, schließt ntp-gui es als „behoben“.

**Erneuerung ohne Handarbeit:** chrony liest Zertifikate nur beim Start. Deshalb prüft der
Container jede Minute, ob sich Zertifikat oder Schlüssel geändert haben. Bleibt die Änderung
10 Sekunden stabil (damit beide Dateien geschrieben sind), schreibt er die Konfiguration neu
und startet nur chronyd neu – gpsd, ptp4l und phc2sys laufen weiter. Im Log steht dann
`[nts] Zertifikat erneuert – chronyd lädt neu`. Scheitert das Neuschreiben, läuft der alte
chronyd weiter, und der Status zeigt den Fehler.

### NTS hinter einem Reverse Proxy

Läuft im Netz schon ein Reverse Proxy mit Let's-Encrypt-Zertifikaten (Nginx Proxy Manager,
Zoraxy, Traefik, nginx, HAProxy), kann ntp-gui dessen Zertifikat mitbenutzen. Zwei Dinge
sind dabei anders als bei einer Webseite:

**Nur TLS-Passthrough, kein Terminieren.** Beim NTS-Schlüsselaustausch (NTS-KE, TCP 4460)
leiten Client und Server die Schlüssel für die NTP-Pakete aus der TLS-Sitzung selbst ab
(RFC 8915, TLS-Exporter). Entschlüsselt der Proxy die Verbindung, kennt *er* die Schlüssel,
chronyd aber nicht – die Pakete danach lassen sich nicht prüfen. Der Proxy muss den
TCP-Strom deshalb unverändert durchreichen (Stream/TCP-Modus), und chronyd braucht das
Zertifikat selbst: Du hängst den Zertifikatsordner des Proxys schreibgeschützt ein.

**UDP 123 geht direkt.** Nach dem Schlüsselaustausch schickt der Client seine NTP-Pakete
(UDP) an die Adresse, mit der er den Schlüsselaustausch gemacht hat – also an den Proxy,
der UDP meist gar nicht weiterreicht. `NTS_SERVER_NAME` setzt in chrony `ntsntpserver`:
Der Server nennt dem Client dann diesen Namen, und die NTP-Pakete gehen dorthin. Es geht um
zwei Namen:

- Der Name, unter dem die Clients den **Proxy** ansprechen (NTS-KE, TCP 4460), muss im
  **Zertifikat** stehen – nur er wird per TLS geprüft.
- `NTS_SERVER_NAME` muss auf den **Host von ntp-gui** zeigen (NTP, UDP 123). Für ihn prüft
  niemand ein Zertifikat.

Laufen Proxy und ntp-gui auf demselben Host, ist es derselbe Name, und beides ist mit einem
Eintrag erfüllt.

Außerdem: chronyd sieht hinter dem Proxy nur dessen IP-Adresse und beantwortet NTS-KE nur
aus Netzen in `ALLOW_NETWORKS`. Mit den Standardwerten (alle privaten Netze, inklusive
Docker-Bridges in `172.16.0.0/12`) passt das.

Der übliche Aufbau – Proxy und ntp-gui auf demselben Host. Der Proxy belegt außen 4460,
chronyd lauscht deshalb auf 4461 (`NTS_SERVER_PORT`):

```
Client ──TCP 4460 (TLS, NTS-KE)──▶ Reverse Proxy ──TCP 4461, unverändert──▶ chronyd (ntp-gui)
Client ──UDP 123 (NTP mit NTS)────────────────────────────────────────────▶ chronyd (ntp-gui)
```

In der [All-in-one-Datei](docker-compose.all-in-one.yml) ist das der Block
„[OPTION NTS-Server hinter Reverse Proxy]“:

```yaml
volumes:
  - /opt/npm/letsencrypt:/certs:ro            # Zertifikatsordner des Proxys
environment:
  NTS_SERVER: "true"
  NTS_SERVER_CERT: "/certs/live/npm-1/fullchain.pem"
  NTS_SERVER_KEY: "/certs/live/npm-1/privkey.pem"
  NTS_SERVER_NAME: "zeit.example.com"
  NTS_SERVER_PORT: "4461"
```

#### Nginx Proxy Manager

1. Unter **SSL Certificates** ein Let's-Encrypt-Zertifikat für `zeit.example.com` anlegen
   (aus dem LAN heraus mit DNS-Challenge).
2. Herausfinden, in welchem Ordner es liegt: NPM legt je Zertifikat `live/npm-N/` an.
   Diese Schleife zeigt je Ordner die Namen im Zertifikat (sie funktioniert auch mit
   DNS-Challenge, deren `renewal/*.conf` keinen Domainnamen enthält):
   ```bash
   for d in /opt/npm/letsencrypt/live/npm-*/; do
     echo "$d: $(openssl x509 -noout -ext subjectAltName -in "$d/cert.pem" | tail -1)"
   done
   ```
3. Den **ganzen** `letsencrypt`-Ordner nach `/certs` einhängen, nicht nur `live/npm-N` –
   die Dateien dort sind Verweise auf `../../archive/`.
4. Unter **Streams → Add Stream**: Incoming Port `4460`, Forward Host = IP des Hosts,
   Forward Port `4461`, *TCP Forwarding* an, *UDP Forwarding* aus. **Kein** SSL-Zertifikat
   am Stream auswählen – das würde TLS terminieren.
5. Im Compose von NPM den Port `4460:4460` veröffentlichen (siehe unten).

**Für alle Proxys gilt:** Läuft der Proxy selbst in Docker mit Bridge-Netzwerk, muss
sein Compose den äußeren NTS-Port veröffentlichen (`4460:4460/tcp`), sonst kommt keine
Verbindung an. Läuft ntp-gui mit Bridge-Netzwerk statt Host-Netzwerk, folgt dessen
Port-Mapping `NTS_SERVER_PORT` (bei `4461` also `4461:4461/tcp`).

#### Zoraxy

1. Das Zertifikat für `zeit.example.com` in Zoraxy anlegen (ACME oder hochgeladen). Zoraxy
   speichert es als `<domain>.pem` und `<domain>.key` im Ordner `conf/certs`.
2. Diesen Ordner nach `/certs` einhängen und `NTS_SERVER_CERT=/certs/zeit.example.com.pem`,
   `NTS_SERVER_KEY=/certs/zeit.example.com.key` setzen.
3. Unter **Stream Proxy** eine Regel anlegen: Listening Port `4460`, Proxy Target
   `<host-ip>:4461`, nur TCP.

#### Traefik

Traefik leitet per SNI weiter, ohne zu entschlüsseln (`passthrough: true`). Seine eigenen
Zertifikate liegen allerdings in `acme.json`; für ntp-gui brauchst du PEM-Dateien – z. B. von
certbot oder per [traefik-certs-dumper](https://github.com/ldez/traefik-certs-dumper).

```yaml
# statische Konfiguration
entryPoints:
  nts:
    address: ":4460"

# dynamische Konfiguration (File-Provider)
tcp:
  routers:
    nts:
      entryPoints: [nts]
      rule: "HostSNI(`zeit.example.com`)"
      service: ntp-gui-nts
      tls:
        passthrough: true
  services:
    ntp-gui-nts:
      loadBalancer:
        servers:
          - address: "192.168.1.10:4461"
```

#### nginx (stream)

```nginx
stream {
    map $ssl_preread_server_name $nts_backend {
        zeit.example.com  192.168.1.10:4461;
        default           "";    # ohne passenden SNI-Namen: Verbindung wird abgewiesen
    }
    server {
        listen 4460;
        ssl_preread on;          # liest nur den SNI-Namen, entschlüsselt nichts
        proxy_pass $nts_backend;
    }
}
```

Mit certbot liegen die Zertifikate unter `/etc/letsencrypt`; den Ordner genauso nach
`/etc/letsencrypt:ro` einhängen und `…/live/zeit.example.com/fullchain.pem` bzw.
`privkey.pem` eintragen.

#### HAProxy

```
frontend nts
    bind :4460
    mode tcp
    tcp-request inspect-delay 5s
    tcp-request content accept if { req_ssl_hello_type 1 }
    use_backend ntp_gui_nts if { req_ssl_sni -i zeit.example.com }

backend ntp_gui_nts
    mode tcp
    server ntpgui 192.168.1.10:4461 check
```

#### Clients einrichten und prüfen

```
# chrony.conf auf dem Client
server zeit.example.com iburst nts
# nur wenn der Proxy außen NICHT auf 4460 lauscht:
# server zeit.example.com iburst nts ntsport 4461
```

```bash
# Liefert der Proxy das richtige Zertifikat durch?
openssl s_client -connect zeit.example.com:4460 -servername zeit.example.com -alpn ntske/1 </dev/null \
  | openssl x509 -noout -subject -issuer -dates
# Auf dem Client: Mode „NTS“, KeyID und Cookies > 0
chronyc -N authdata
```

## Stratum 1 mit GPS

Mit einem GPS-Empfänger wird der Container unabhängig vom Internet: `gpsd` liest den
Empfänger, chrony nutzt ihn als Referenzuhr und liefert die Zeit als Stratum 1 ins LAN.

Ein **VK-162** (u-blox 7, ~15 €) ist dafür der einfachste Einstieg: einstecken, er meldet
sich als `/dev/ttyACM0`, kein Treiber nötig. Antenne ans Fenster oder nach draußen –
ohne Himmelssicht gibt es keinen Fix.

```bash
dmesg | grep -i -E "ttyACM|ttyUSB|u-blox"   # welches Gerät ist es?
docker compose -f docker-compose.gps.yml up -d
```

**Auf einem Raspberry Pi** gibt es eine eigene Vorlage mit Host-Netzwerk und den nötigen
Vorbereitungen im Kopfkommentar (Zeitdienst des Pi abschalten, Gerät finden):
[`docker-compose.pi-gps.yml`](docker-compose.pi-gps.yml).

```bash
docker compose -f docker-compose.pi-gps.yml up -d
```

Oder direkt:

```bash
docker run -d --name ntp-gui \
  -p 123:123/udp -p 8080:8080 \
  --cap-add SYS_TIME \
  --device /dev/ttyACM0 \
  -e GPS_ENABLE=true -e GPS_DEVICE=/dev/ttyACM0 \
  -e ALLOW_NETWORKS=192.168.0.0/16 \
  ghcr.io/mgc20/ntp-gui:latest
```

Das Gerät **muss** per `--device` bzw. `devices:` durchgereicht werden – ein Container
sieht `/dev/ttyACM0` sonst nicht. Steckt der Empfänger nicht immer (oder soll er sich
später einstecken lassen), nimm den Hotplug-Block der
[All-in-one-Datei](#hotplug-gps-einstecken-wann-du-willst). Welche Variante passt, zeigt
die Seite **Hardware**.

### Wie genau wird das?

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/graphics/accuracy-dark.svg">
  <img alt="Typische Genauigkeit: Internet-NTP 1–50 ms, USB-GPS 1–10 ms, GPS mit PPS 0,1–1 µs, PTP mit Hardware-Zeitstempeln 20 ns–1 µs" src="docs/graphics/accuracy-light.svg">
</picture>

Die Bremse beim USB-Empfänger ist nicht das GPS, sondern der Weg: die Zeit kommt als
NMEA-Textzeile, gepuffert und mit schwankender Verzögerung. **Ohne PPS ist ein USB-GPS
deshalb nicht genauer als NTP über eine gute Festnetzleitung** – beides landet im
einstelligen Millisekundenbereich. Sein Wert liegt woanders:

- **Unabhängigkeit** – die Zeit stimmt auch ohne Internet (Ausfall, abgeschottetes Netz).
- **Schlechte Uplinks** – über Mobilfunk/LTE/5G, Starlink oder Satellit schwanken die
  Laufzeiten um zig Millisekunden; dort ist das USB-GPS klar besser als Internet-NTP.
- **Kontrolle** – eine zweite, unabhängige Meinung, die gefälschte oder falsche
  Internetzeit als Falseticker entlarvt.

Mehr Genauigkeit bringt erst ein **PPS-Signal**.

Wer die Mikrosekunden-Klasse will, braucht einen Empfänger mit PPS-Ausgang. Zum Vergleich
Jeff Geerlings [time-pi](https://github.com/geerlingguy/time-pi): ein Raspberry Pi 5 mit
TimeHAT (Intel-i226-Netzwerkkarte mit eigener PTP-Uhr) und einem u-blox ZED-F9T. Dort geht
der PPS-Impuls direkt in die Netzwerkkarte und `ts2phc` stellt deren PTP-Uhr danach – der
genaueste Weg zum PTP-Grandmaster. ntp-gui geht einen anderen Weg: chrony stellt die
**Systemuhr** nach GPS + PPS (`GPS_PPS_DEVICE`), und `phc2sys` kopiert sie im
Grandmaster-Betrieb auf die Netzwerkkarte (`PTP_MODE=master`). Das reicht für
Mikrosekunden, kostet gegenüber `ts2phc` aber einen Zwischenschritt. `ts2phc` (PPS direkt
in die Netzwerkkarte) unterstützt ntp-gui nicht.

### Warum steht das GPS auf „nicht kombiniert“ – und der Offset bei +57 ms?

Typisches Bild nach ein paar Stunden mit USB-GPS: Die Internetquellen sind *ausgewählt*
bzw. *kombiniert*, das GPS steht mit einem konstanten Offset von z. B. **+57 ms** daneben
und wird nicht genutzt. Das ist kein Fehler, sondern zwei Einstellungen, die ab Werk
bewusst vorsichtig sind:

1. **Offset** – der Empfänger meldet die Zeit immer um denselben Betrag zu spät
   (NMEA-Zeile + serielle Übertragung + USB-Puffer, typisch 20–150 ms). Dieser Wert ist je
   Empfänger, Firmware und Baudrate konstant – er wird nicht besser, wenn man wartet,
   sondern muss einmal eingetragen werden.
2. **Delay** – sagt chrony, wie unsicher die GPS-Zeit ist. Mit dem Standard `0.2` s gilt
   das GPS als „± 100 ms“ und verliert gegen jede Internetquelle mit ± 5 ms
   (*Unsicherheit zu groß*). Mit falschem Offset *und* kleinem Delay wäre es dagegen ein
   **Falseticker**: es widerspricht den anderen und wird verworfen.

Erst beides zusammen – richtiger Offset, passender Delay – macht das GPS konkurrenzfähig.
Bei funktionierendem Internet ist das optional; wichtig wird es, wenn das GPS bei einem
Ausfall übernehmen soll. Ab 1.5 setzt ntp-gui den Delay ohne PPS selbst aus der gemessenen
Streuung (nächster Abschnitt); den Offset kalibrierst du wie unten beschrieben.

### GPS ohne PPS (z. B. VK-162): Rückfallebene mit ehrlicher Fehlerschranke

Ein USB-Empfänger ohne PPS liefert die Zeit nur auf einige bis einige zehn Millisekunden genau. Mit gutem Internet sind NTS-Quellen meist genauer. Ohne Internet oder mit wackeligem Mobilfunk ist das GPS dagegen die bessere oder einzige Quelle. ntp-gui macht das GPS deshalb zur **Rückfallebene**: Es misst, wie stark das GPS gegenüber deinen Netzquellen streut (letzte 6 Stunden), und gibt chrony daraus eine ehrliche Fehlerschranke. chrony nimmt dann die guten Netzquellen und übernimmt das GPS von selbst, wenn das Internet schlecht wird oder ausfällt. Bis genug gemessen ist, gilt vorsichtig ± 100 ms. Die Schranke wächst sofort mit (höchstens stündlich) und schrumpft nur deutlich und frühestens nach 12 Stunden (ab 1.5.4: nur, wenn die neue Schranke höchstens 0,6 × die jetzige ist und auch die Messung der letzten 48 Stunden mit Reserve hineinpasst – sonst pendelt sie bei wechselndem Empfang und startet chronyd jedes Mal neu); jede neue Schranke bekommt 25 % Reserve, damit leichtes Kriechen chronyd nicht stündlich neu startet. Enger als das 1,5-Fache der Root Distance deiner besten genutzten NTS-Quelle wird sie nie – sonst wählte chrony das GPS ohne PPS den Netzquellen vor. Jede Anpassung steht im Ereignisprotokoll. Ein eingestelltes, aber fehlendes PPS-Gerät zählt als „ohne PPS“.

| Variable | Standard | Bedeutung |
|---|---|---|
| `GPS_BOUND_MODE` | `measured` | `measured`: Fehlerschranke aus der gemessenen Streuung (nur ohne PPS). `manual`: `GPS_DELAY`/`GPS_PRECISION` gelten wie eingestellt. |

„Nur beobachten“ (`GPS_SELECT=noselect`) bleibt möglich, ist aber nie Standard: Dann nutzt chrony das GPS auch bei einem Internetausfall nicht. Damit die Rückfallebene greift, muss „Mindestzahl Quellen“ (`NTP_MINSOURCES`) auf 1 stehen – die GPS-Seite warnt sonst.

Die GPS-Seite zeigt außerdem eine **Empfangsbewertung über 24 Stunden** (Ampel mit Begründung, auch in der Übersicht), fasst Fix-Flattern zu einem Ereignis „unstet“ zusammen (ab 1.5.4: bei schwachem Empfang 24 h lang keine Einzelmeldungen „verloren/wieder da“, höchstens eine Info-Zeile je Stunde; eine Warnung, wenn das GPS gebraucht wird und der Fix 10 min fehlt, sonst nach 1 h nur eine Info) und bietet einen **Antennen-Test** („5 Minuten messen“, umstellen, vergleichen). Der Antennen-Test bleibt auf deinem Gerät, ohne Satellitenwinkel. Praxistipps stehen im ⓘ: USB-Verlängerung ans Fenster, USB-3-Buchsen stören das GPS-Band, Wärmeschutzglas dämpft stark.

API (lesen): `GET /api/v1/gps/quality`, `GET /api/v1/gps/antenna`.
API (admin): `POST /api/v1/gps/antenna` (`start`/`stop`/`delete`), `POST /api/v1/gps/bound` (`{"action":"reset"}`).

### GPS kalibrieren – im Dashboard

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/gps-calibration-dark.png">
  <img alt="GPS-Kalibrierassistent: gemessene Verspätung +56,99 ms, vorgeschlagener Offset 0,057 s und Delay 0,005 s, Diagramm der Differenz GPS minus Netzwerk" src="docs/screenshots/gps-calibration-light.png">
</picture>

Der Assistent auf der Seite **GPS** vergleicht laufend jede GPS-Messung mit den gerade
genutzten Netzwerkquellen (Median der Differenz, robuste Streuung) und schlägt vor:

- **Offset** = bisheriger Offset + gemessene Verspätung,
- **Delay** = etwa die sechsfache Streuung (mindestens 5 ms, höchstens 0,2 s),
- **Rolle**: automatisch, bevorzugt (`prefer`) oder nur beobachten (`noselect`).

Seit 1.5.2 musst du dafür nichts tun: Die [automatische Kalibrierung](#gps-automatisch-kalibrieren)
ist standardmäßig an und übernimmt den Wert nach gut 6 Stunden selbst. Von Hand (Modus
„vorschlagen“ oder wenn du nicht warten willst): GPS mit Internetquellen **einige Stunden**
mitlaufen lassen (ab 30 Minuten gibt es einen vorläufigen Wert), dann **Vorschlag übernehmen**. chrony startet neu, die Abweichung im
Diagramm pendelt danach um 0 und das GPS wird *kombiniert* oder *ausgewählt*. Neu
kalibrieren nur nach einem Wechsel von Empfänger, USB-Port, Baudrate oder Firmware.

Ohne Dashboard geht es auch per Umgebung (`GPS_OFFSET`, `GPS_DELAY`, `GPS_SELECT`); den
Offset liest man dann mit `chronyc sourcestats` ab (Spalte *Offset* der Zeile `GPS`). Den
Vorschlag gibt es auch per API: `/api/gps/calibration?window=21600` (Zeitfenster in
Sekunden, `?seconds=` geht ebenso; ohne Angabe die letzten 24 h, `window=0` den ganzen Verlauf).

### GPS automatisch kalibrieren

Die Verspätung eines USB-GPS ist fest, aber nicht für immer: Firmware, USB-Port oder Baudrate
ändern sie. Damit du nicht daran denken musst, misst ntp-gui laufend weiter und stellt den
Offset selbst nach. Einstellung **GPS → Automatische Kalibrierung** (`GPS_AUTOCAL`):

| Modus | Was passiert |
|---|---|
| `auto` (Standard ab 1.5.2) | ntp-gui stellt den Offset selbst nach – nach festen Regeln, mit Eintrag im Ereignisprotokoll. Du musst nichts tun. |
| `suggest` | Die Seite **GPS** zeigt einen Vorschlag, sobald er belastbar ist. Du übernimmst ihn per Klick. |
| `off` | nichts – kein Vorschlag, keine Änderung |

Was das bei einer frischen Installation heißt (USB-GPS ohne PPS, mehrere NTS-Quellen): Die ersten
gut 6 Stunden misst ntp-gui nur; das GPS läuft mit der vorsichtigen Fehlerschranke (± 100 ms) als
Rückfallebene mit. Dann korrigiert es den Versatz (typisch 20–150 ms) in einem Schritt und schreibt
im selben Neustart von chronyd die gemessene Fehlerschranke mit. Spätestens nach einem Tag gleicht
es den Tagesgang der Netzlaufzeit aus (ein kleiner Schritt). Danach ändert sich nur noch etwas,
wenn sich die Verspätung wirklich ändert. Ein Neustart des Containers unterbricht die Messung nicht,
ein GPS-Ausfall auch nicht; stellst du in den Einstellungen einen anderen Empfänger ein (Gerät, Name,
PPS), beginnt die Messung von selbst neu. Selbst entscheiden musst du nur bei einer **GNSS-Störung**
– die Seite **GPS** sagt dann genau, was zu tun ist (Empfänger oder Antenne gewechselt → bei den
GNSS-Störungen **Neu lernen**; sonst Antenne und Umgebung prüfen).

Der Ablauf im Modus `auto` ist immer derselbe, und die Seite **GPS** zeigt ihn als **Phase** samt
nächstem Schritt: **messen** → einen deutlichen Versatz **einmal korrigieren** → danach nur noch
**kleinen Drifts folgen**.

Die Regeln sind bewusst vorsichtig – lieber eine Änderung zu wenig als eine falsche:

- **Genug Messdauer:** erst nach `GPS_AUTOCAL_MIN_HOURS` (Standard 6 h) gemeinsamer Messung
  von GPS und Netzwerkquellen. Mehrere Stunden glätten Tagesschwankungen der Netzlaufzeit.
  Nach jeder Offset-Änderung (auch von Hand), einem anderen Empfänger und „Neu lernen“ bei den
  GNSS-Störungen beginnt die Messung neu.
- **Vertrauenswürdige Referenz:** mindestens zwei genutzte Netzwerkquellen oder eine genutzte
  NTS-Quelle. Eine einzelne ungeschützte Quelle könnte selbst danebenliegen. Ohne
  Netzwerkquelle (Internet weg) passiert nichts.
- **Nur echte Abweichungen:** mindestens 1 ms und deutlich größer als die Messunsicherheit.
  Eine Korrektur in die Gegenrichtung der letzten braucht die doppelte Schwelle – so pendelt
  der Offset nicht hin und her. Hast du den Offset seitdem von Hand geändert, gilt diese Regel
  nicht.
- **Einmal korrigieren:** Ohne PPS (GPS als Rückfallebene, Fehlerschranke „gemessen“) wird ein
  deutlicher Versatz (ab 10 ms, über mindestens 6 h gegen mindestens zwei NTS-Quellen gemessen –
  ohne NTS über mindestens 12 h gegen mindestens drei Netzquellen –, ohne Sprung im Messzeitraum)
  in **einem** Schritt ganz korrigiert – etwa nach „Offset zurücksetzen“. Fehlen die Quellen dafür
  nur gerade (wackelige Verbindung), wartet die Automatik bis zu 24 h Messung, statt vorher einen
  Teilschritt zu machen. Nach **Rückgängig** korrigiert sie nie mehr in einem Zug, nur noch in
  kleinen Schritten – bis du den Offset von Hand änderst, einen anderen Empfänger einstellst oder
  „Neu lernen“ drückst; soll sie gar nichts mehr ändern, stell sie auf `suggest`. Die passende Fehlerschranke schreibt ntp-gui im selben Neustart von chronyd mit;
  bis dahin bleibt sie beim vorsichtigen Standard, statt vorher noch einmal neu zu starten.
  Mit PPS oder als bevorzugte Quelle bleibt es bei Schritten von höchstens
  `GPS_AUTOCAL_MAX_STEP_MS` (Standard 5 ms) je 24 h. Den Delay verkleinert ntp-gui dort erst beim
  letzten Schritt – ein kleiner Delay macht das GPS für chrony attraktiver, das soll erst mit
  stimmendem Offset passieren.
- **Kleinen Drifts folgen:** Kleinere Abweichungen zieht die Automatik nur nach einer ganzen
  24-h-Messung nach, höchstens einmal je 24 h. Die Netzlaufzeit schwankt im Tageslauf um einige
  Millisekunden; ein kürzeres Fenster sähe darin eine Drift, und der Offset pendelte hin und her.
- **Nie während einer GNSS-Störung:** Meldet die Störungserkennung im Messzeitraum eine Warnung
  oder Störung, ist die Automatik gesperrt (Phase „gesperrt wegen GNSS-Störung“) – ein Versatz,
  den ein Spoofer verursacht, wird so nie eingerechnet. Hast du selbst Empfänger oder Antenne
  gewechselt, bestätigst du das mit **Neu lernen** (Karte „GNSS-Störungen“); die Automatik misst
  dann neu und korrigiert selbst – in einem Schritt erst nach einer ganzen 24-h-Messung ohne
  Störung. Mit PPS nummeriert die NMEA-Zeile nur die Sekunden: Liegt sie bei genutztem PPS unter
  0,5 s neben dem Netz, ist ihr Falseticker nur ein Hinweis, keine Störung.
- **Im Zweifel ein Mensch:** Streut die Messung über 25 ms oder liegt sie über 0,5 s daneben,
  stimmt etwas Grundsätzliches nicht (falsches Gerät, wackelige Leitung). Dann gibt es nur
  einen Vorschlag.

**Rücknahme:** Jede automatische Änderung steht mit Grund in der Tabelle auf der Seite **GPS**
und im Ereignisprotokoll. **Rückgängig** stellt den vorigen Offset wieder her
(`POST /api/gps/autocal/rollback`). Hast du den Offset seitdem von Hand geändert, verweigert
ntp-gui die Rücknahme, statt deine Änderung zu überschreiben. Nach einer Rücknahme wartet die
Automatik 24 h und korrigiert danach nur noch in kleinen Schritten. Eine übernommene Änderung
startet chronyd kurz neu. Mit `WEB_READONLY=true` ändert auch die Automatik nichts.

**Kein Schritt auf unbestätigter Grundlage:** Bevor die Automatik erneut stellt, prüft sie, ob
die letzte Änderung wirklich wirkt – der Offset in der laufenden `chrony.conf` muss stimmen und
das Neuladen erfolgreich gewesen sein. Ist das nicht belegbar (z. B. Neuladen fehlgeschlagen),
passiert nichts weiter, und der Grund steht auf der Seite **GPS**. Gemessen wird erst ab dem
Zeitpunkt, an dem die Änderung tatsächlich aktiv wurde.

### PPS zusätzlich nutzen

Empfänger mit PPS-Ausgang (GPS-HAT, Modul an einem GPIO, USB-Adapter mit DCD-Leitung)
liefern eine Sekundenflanke, die um Größenordnungen genauer ist als die NMEA-Sätze.

**GPS-HAT am Raspberry Pi vorbereiten:**

1. **Serielle Konsole abschalten.** Sonst schreiben Kernel und Login-Prompt auf die
   GPS-Leitung, und gpsd liest Unsinn. `sudo raspi-config` → *Interface Options* →
   *Serial Port* → Login-Shell über seriell: **Nein**, serielle Hardware: **Ja**. Das
   entfernt `console=serial0,115200` aus `/boot/firmware/cmdline.txt` (von Hand geht es
   auch).
2. **UART und PPS-Pin** in `/boot/firmware/config.txt` freischalten:
   ```
   enable_uart=1
   dtoverlay=pps-gpio,gpiopin=18
   ```
3. **Nur Pi 3/4:** Dort liegt auf den Header-Pins 8/10 standardmäßig der Mini-UART
   (`/dev/ttyS0`), dessen Takt an der CPU-Frequenz hängt; der gute UART (`/dev/ttyAMA0`)
   gehört Bluetooth. Mit
   ```
   dtoverlay=disable-bt
   ```
   in `config.txt` und `sudo systemctl disable hciuart` wechselt der Header auf
   `/dev/ttyAMA0` (Bluetooth ist dann aus). Beim **Pi 5** ist der Header-UART ohnehin
   `/dev/ttyAMA0`.
4. Neu starten.

Am einfachsten nimmst du danach **`/dev/serial0`**: Ist der UART wie oben eingeschaltet
(`enable_uart=1`), zeigt der Symlink auf den UART an den Header-Pins. Prüfe es mit
`ls -l /dev/serial0` – beim Pi 5 sollte dort `ttyAMA0` stehen; steht `ttyAMA10`, ist es der
Debug-Anschluss zwischen den HDMI-Buchsen und `enable_uart=1` fehlt noch. Docker löst ihn
beim Durchreichen auf:

```yaml
devices:
  - /dev/serial0:/dev/serial0
  - /dev/pps0:/dev/pps0
environment:
  GPS_ENABLE: "true"
  GPS_DEVICE: "/dev/serial0"
  GPS_PPS_DEVICE: "/dev/pps0"
```

Mit dem Hotplug-Block (`/dev:/dev`) braucht der Container die Regel für das echte Gerät:
`c 204:* rwm` für `ttyAMA0`, für den Mini-UART `ttyS0` zusätzlich `c 4:* rwm`.

chrony bekommt dann zwei Refclocks: `GPS` liefert die grobe Zeit (welche Sekunde),
`PPS` die exakte Flanke (`lock GPS`). Der VK-162 hat **kein** PPS. Ob Impulse wirklich
ankommen, zeigt die Seite **Hardware** live („Impulse kommen regelmäßig an“).

### Wenn der Refclock nicht anspringt

`chronyc sources` zeigt den GPS-Refclock als `#? GPS` (keine Samples) statt `#* GPS`:

| Symptom | Ursache |
|---|---|
| Dashboard: „gpsd antwortet nicht" | Gerät nicht durchgereicht (`--device`) oder falscher Pfad |
| GPS-Fix bleibt „kein Fix" | Antenne ohne Himmelssicht; ein Kaltstart dauert bis zu 15 Minuten |
| Fix vorhanden, Refclock trotzdem `#?` | gpsd schreibt in ein anderes SHM-Segment → `GPS_SHM_UNIT=2` probieren |
| PPS-Zeile fehlt in der chrony.conf | `GPS_PPS_DEVICE` zeigt auf ein Gerät, das im Container nicht existiert – der Container überspringt sie bewusst, weil chronyd sonst gar nicht startet |
| Offset konstant einige zehn bis hundert ms | normal bei USB – Kalibrierassistent auf der GPS-Seite |
| Zustand „Falseticker“ | Offset nicht kalibriert, aber Delay schon verkleinert – erst kalibrieren |

Ein Detail für Tests: **gpsd akzeptiert keine PTY- oder TCP-Quellen als Zeitreferenz**
(`ntpshm_alloc: sourcetype ... not using for NTP`). Ein per `socat` simulierter Empfänger
liefert also Position und Satelliten, aber niemals Samples für chrony – dafür braucht es
ein echtes serielles bzw. USB-Gerät.

### GNSS-Störungen, GPS-Sperre und Holdover-Test (ab 1.5)

ntp-gui erkennt, wenn das GPS gestört (Jamming) oder gefälscht (Spoofing) wird. Gelesen wird nur aus gpsd und chrony, auf den Empfänger wird nichts geschrieben. Das klappt mit jedem Empfänger, auch mit einem USB-Stick ohne PPS. Die GPS-Seite zeigt Stufe und Befunde:

| Befund | Stärke |
|---|---|
| Signale fast aller Satelliten brechen in einer Minute um ≥ 6 dB ein | schwach |
| Alle Satelliten fast gleich stark | schwach |
| chrony hält das GPS für falsch | schwach (5 min lang bei ≥ 2 NTS-Quellen: stark; mit genutztem PPS und NMEA unter 0,5 s daneben: schwach) |
| GPS-Zeit weicht vom Median von ≥ 2 NTS-Quellen ab | stark |
| Position springt um > 100 m – nur verlässliche Fixe (3D, ≥ 5 Satelliten, HDOP ≤ 4), ≥ 50 s anhaltend (ab 1.5.4); bei schwachem Empfang zählen für den Sprung nur ≥ 6 Satelliten, HDOP ≤ 2, ≥ 120 s (ab 1.12.1) | stark |

Ein schwacher Befund ist ein „Hinweis“, zwei zugleich eine „Warnung“, ein starker eine „Störung“. Zeit und Position werden gegen einen langsam nachgeführten Anker geprüft (höchstens 10 ms bzw. 20 m pro Stunde) – auch ein Spoofer, der die Zeit langsam wegzieht, fällt so auf. Insgesamt darf der Zeitanker höchstens 30 ms von seinem Startwert (Start bzw. letzte Änderung der GPS-Einstellungen) wegwandern, danach wird es „Störung“ – so fällt auch ein Spoofer auf, der so langsam zieht, dass chrony das GPS nie verwirft. Benachrichtigt wird standardmäßig nur bei „Störung“. Die Position verlässt das Gerät nie: Es wird nur die Abweichung in Metern genannt.

**Schwacher Empfang (ab 1.12.1):** Ohne freie Himmelssicht (meist wenige genutzte Satelliten, HDOP über 2) liegt die Position durch Mehrwegeempfang auch in kurzen besseren Phasen oft 150–230 m daneben. Die Erkennung stuft den Empfang darum über die letzten 3 Stunden ein (Median der genutzten Satelliten und des HDOP – nur im Arbeitsspeicher): „schwach“ bei meist weniger als 7 Satelliten oder HDOP über 2. Fix-Verluste zählen dafür bewusst nicht, weil sie sich mit kurzem Jamming erzeugen lassen. Bei „schwach“ zählen für einen Sprung nur Fixe mit ≥ 6 Satelliten und HDOP ≤ 2, und er muss ≥ 120 s anhalten. Die Referenzposition lernt weiter mit ≥ 5 Satelliten und HDOP ≤ 4 (Median aus rund 5 Minuten solcher Fixe innerhalb einer Stunde) – so bekommt auch ein schwacher Empfänger eine Referenz, und ein sauberer Spoofer wird nicht selbst zur Referenz. Ein guter Empfänger behält die bisherigen Werte. War er seit dem Start schon einmal „normal“ und wird später „schwach“, bleibt es bei 5 Satelliten / HDOP 4, nur muss der Sprung 120 s statt 50 s anhalten; dasselbe gilt in den ersten 20 Minuten nach dem Start. Von „normal“ auf „schwach“ geht es erst, wenn die Einstufung der letzten 3 Stunden 1 Stunde am Stück schwach ist, zurück auf „normal“, wenn sie 30 Minuten am Stück nicht mehr schwach ist – weil die Mediane über 3 Stunden gebildet werden, dauert das nach einer langen schwachen Phase entsprechend länger. Während eines Positionsbefunds, eines starken Signals oder eines C/N0-Einbruchs ist die Einstufung eingefroren, und beide Fristen beginnen danach von vorn – ein Spoofer, der den schwachen Empfang durch ein sauberes Signal ersetzt, fällt so nach rund 2 Minuten auf. Die GPS-Seite und `/api/gnss` (`position.reception`, `position.strict`, `position.strict_geometry`) zeigen nur die Einstufung.

**Vermutlicher Kalibrierfehler statt Störung (ab 1.5.1):** Liegt das GPS seit dem Start bzw. seit einer Änderung der GPS-Einstellungen gleichbleibend neben dem Netz – typisch nach „Offset zurücksetzen“ ohne PPS, z. B. dauerhaft rund +51 ms – und verwirft chrony es deshalb als Falseticker, ist das kein Angriff, sondern ein falscher `gps_offset`. Dann bleibt es beim „Hinweis“ mit dem Rat „Offset kalibrieren“: keine Benachrichtigung, keine Sperre; im Modus „automatisch“ korrigiert die [automatische Kalibrierung](#gps-automatisch-kalibrieren) das selbst. Die Ausnahme gilt nur ohne PPS, mit NTS-Vergleich und nur, solange das GPS seit Start bzw. Änderung noch nie 15 Minuten brauchbar war. Wandert die GPS-Zeit um ≥ 20 ms von diesem Abstand weg oder liegt sie mehr als 1 s daneben, wird es wieder „Störung“. Ein Neustart macht aus einer erkannten Störung nie einen Kalibrierfehler.

```yaml
environment:
  GNSS_GUARD: report    # off | report (Standard) | lock = GPS bei Störung automatisch abwählen
  GNSS_NOTIFY: stoerung # ab welcher Stufe benachrichtigt wird: stoerung | warnung | hinweis
```

**`lock`:** ntp-gui wählt GPS (und PPS) per `chronyc selectopts GPS +noselect` ab. chrony nimmt dann die Netzquellen. Automatisch gesperrt wird nur, wenn mindestens zwei andere auswählbare Netzquellen bleiben – ein reiner GPS-Server läuft also nie wegen eines Fehlalarms frei. Nach 30 min ohne Befund gibt ntp-gui das GPS wieder frei, höchstens dreimal hintereinander, danach nur von Hand. Sperren und Freigeben geht auch von Hand auf der GPS-Seite oder per API (`POST /api/v1/gnss {"action":"lock"|"unlock"}`). Solange das GPS gesperrt ist, steht es in `DATA_DIR/noselect.list`; der Supervisor wählt es direkt nach jedem chronyd-Start (auch nach dem Speichern von Einstellungen) wieder ab.

**Holdover-Test (Seite Uhrqualität):** Wie lange hält die Uhr ohne Zeitquelle? Auf Knopfdruck werden GPS/PPS und alle Netzquellen für 1–24 h abgewählt. chrony misst die Netzquellen weiter und nutzt sie als Messlatte. Das Ergebnis lautet z. B. „Die Uhr hält 3,6 ms in 2 h“. Über 10 ms Abweichung, bei einem Neustart von chronyd oder per Knopf bricht der Test ab, danach sind alle Quellen automatisch wieder auswählbar. Während des Tests bekommen Clients eine ungenauere Zeit – am besten nachts laufen lassen. API: `GET/POST /api/v1/holdover`. Startet der Test nicht, nennt die Vorprüfung den Grund (`check.cause`): Zeitüberschreitung der Abfrage, eine Abfrage, die dieses chronyd nicht kennt (selectdata ab chrony 4.3), keine Quellen, eine leere Quellenauswahl, obwohl chrony Quellen führt (`empty_select`) – „chronyd antwortet nicht“ nur, wenn chronyd auch insgesamt nicht antwortet.

## Uhrqualität: Temperatur, Schaltsekunden, Vollbild-Uhr

Die Seite **Uhrqualität** zeigt, was die Uhr deines Servers langfristig beeinflusst:

- **Temperatur und Frequenz:** Der Quarz der Systemuhr läuft je nach Temperatur etwas schneller
  oder langsamer. ntp-gui speichert zu jedem Messpunkt die Temperatur und zeigt sie als
  Streudiagramm gegen chronys Frequenzfehler. Sensoren werden automatisch gefunden (Raspberry Pi
  `cpu-thermal`, PC `x86_pkg_temp`/`k10temp`/`coretemp`, DS18B20 am 1-Wire-Bus); welchen ntp-gui
  nutzt, legst du mit `TEMP_SENSOR` fest (`auto`, `off` oder eine Kennung aus dem Hardware-Check,
  z. B. `w1:28-0316a2794bff`). Für eine Aussage braucht es 1–3 Tage mit Tag-/Nacht-Wechsel. In
  VMs gibt es meist keinen Sensor. Einen Temperaturausgleich gibt es vorerst nicht: Mit dem
  CPU-Sensor ist der Zusammenhang oft schwach (auf einem Raspberry Pi folgte die Frequenz eher der
  Tageszeit als der CPU-Temperatur), siehe [Roadmap](ROADMAP.md).
- **Allan-Abweichung (ab 1.5.4):** Wie stabil ist der Quarz über 10 s … 1 Tag? Gerechnet aus der
  Frequenz, die chrony für den Quarz gelernt hat (nicht aus dem Offset – der zeigt nur, was nach dem
  Nachregeln übrig bleibt), als log-log-Diagramm mit Tabelle und Einordnung. Faustregel: Wert × τ ≈
  Zeitfehler, den die Uhr frei laufend in τ sammeln würde (1 ppb über 1 h ≈ 3,6 µs). Ein Pi-Quarz ohne
  Temperaturkontrolle liegt drinnen typisch bei 1–10 ppb um 1 h. Für τ ≈ 1 Tag braucht es 4 Tage Verlauf.
  API: `GET /api/v1/clockquality/allan`.
- **Schaltsekunden:** TAI−UTC, letzte Schaltsekunde und wie lange die `leap-seconds.list` im
  Image noch gilt – für die Datei, die chrony wirklich liest. Läuft sie in weniger als 60 Tagen
  ab, meldet ntp-gui „Image zu alt“ – dann `docker compose pull && docker compose up -d`.
- **Vollbild-Uhr:** `http://<server>:8080/clock` (Uhr-Symbol oben rechts im Dashboard) zeigt
  eine große, mit dem Server abgeglichene Uhr (Ortszeit, UTC, Datum, Kalenderwoche, Status) –
  ideal für Wandmonitor oder altes Tablet. Rotlicht-Modus und Vollbild (Taste F) inklusive. Der
  Abgleich läuft wie bei NTP mit vier Zeitstempeln; die Uhr des Tablets ist egal.
- **Uhr-Werkstatt (ab 1.6):** vier weitere Designs – Bahnhofsuhr (Sekundenzeiger hält kurz auf
  der 12), Nixie-Röhren, Klappzahlen und Wortuhr („ES IST VIERTEL NACH ZEHN“, Englisch als Beta).
  Der Browser merkt sich deine Wahl; per Adresse geht es auch: `/clock?design=bahnhof`
  (`digital`, `bahnhof`, `nixie`, `flip`, `wort`). `?kiosk=1` blendet Leiste und Mauszeiger aus,
  `?eink=1` zeigt schwarz auf weiß und ändert die Anzeige nur zur vollen Minute, `?tz=Europe/London`
  zeigt eine zweite Zeitzone (mehrere Zonen: siehe Weltzeit unten). Unbekannte Werte werden ignoriert. **Ton** piept nach einem Klick auf
  jeder vollen Sekunde (langer Ton zur Minute) oder zählt zum Uhrenstellen die letzten 10 s bis zur
  vollen Minute herunter. **Mein Gerät** zeigt, wie falsch die Uhr deines Handys oder PCs geht –
  das Ergebnis bleibt im Browser, nichts wird gespeichert oder gesendet.
- **Ehrliche Anzeige (ab 1.7, Studiouhr):** Die Uhr rechnet mit der monotonen Uhr des Browsers ab dem
  letzten Abgleich – verstellt das Gerät seine eigene Uhr, springt die Anzeige nicht mit. Unter der Uhr
  steht immer der Zustand mit Fehlerschranke: abgeglichen, frei laufend (Server antwortet nicht),
  unsicher (Schranke über `?maxerr=`, Standard 100 ms) oder „Gerätezeit, nicht abgeglichen“.
  `?lead=0…200` lässt die Anzeige für Fernseher mit Bildverzögerung so viele Millisekunden vorlaufen.
- **Jede Fläche, eigenes Aussehen (ab 1.7, Studiouhr):** Die Uhr richtet sich nach ihrer eigenen Fläche statt nach
  dem Fenster: Streifen (unter 120 px Höhe: nur die Zeit), Banner (ab 3:1, z. B. 32:9 oder 1920×200: Zeit links,
  Datum und Zustand rechts), Spalte (Hochformat), Kachel (kleiner als 480×270) oder normal. `?layout=auto|normal|banner|column|strip|tile|world` legt das
  Layout fest (`tile` blendet zusätzlich Leiste und Band aus), `?safe=0…10` lässt einen Sicherheitsrand in Prozent,
  `?scale=50…200` ändert die Größe, `?show=time,seconds,date,weekday,week,utc,tz,status` zeigt nur diese Elemente,
  `?bg=black|transparent` (durchsichtig zum Keyen in OBS), `?weight=thin|regular|bold` und `?shift=1|2` verschiebt
  die Anzeige alle 2 min um wenige Pixel gegen Einbrennen. Neues Design `studio`: Kranz aus 60 Sekundenpunkten mit
  7-Segment-Ziffern (`?color=amber|red|green|cyan|white|ice`, `?sub=utc|tz2|date|off`, `?seconds=ring|digits|both`,
  `?h12=1`). `digital` kann mit `?face=seg` dieselben Ziffern zeigen (`mono`, `sans`), dazu `?colon=blink`, `?lz=0`
  und `?date=long|short|iso|off`. Themen per `?look=studio|contrast|warm|terminal|paper|pastel`, eine Akzentfarbe per
  `?accent=` (Name oder `ff8800`); reicht ihr Kontrast nicht, nimmt die Uhr die nächste lesbare Stufe.
- **Countdown, Timer und Tasten (ab 1.7, Studiouhr):** `?until=20:15[:00]` zählt bis zu dieser Uhrzeit in der
  Zeitzone des Servers (ist sie vorbei, bis morgen), `?until=2026-12-31T23:59:59` bis zu einem Zeitpunkt. Gerechnet wird
  auf der abgeglichenen Serverzeit – alle Bildschirme zeigen dasselbe, auch an Umstellungstagen. Danach zählt die Uhr
  hoch (`?after=up`, bei Uhrzeiten eine Stunde lang) oder steht auf 00:00 (`?after=stop`). `?warn=300,60,10` setzt die
  Farbstufen gelb, rot und fett rot, jeweils mit Symbol und Text, ohne Blinken. `?beep=10` piept in den letzten
  Sekunden über den Ton der Uhr (Browser brauchen dafür eine erste Berührung oder Taste), `?label=` beschriftet den
  Countdown (bis 24 Zeichen), `?cd=main` macht ihn zur Hauptanzeige statt der Zeile unter der Uhr. `?timer=90s|25m|1h30m`
  ist eine Eieruhr nur für dieses Gerät (Leertaste startet und hält an, R setzt zurück); ohne Ziel startet die Leertaste
  eine Stoppuhr. Tasten: F Vollbild, D Design, L Layout, U UTC groß, T Zehntel (im Design `tc`: Zehntel oder
  Frames; ist dort der Countdown mit `?cd=main` die Hauptanzeige, schaltet T dessen Zehntel), O On Air nur auf diesem Gerät, N Nachtmodus, + und − Größe, A Uhrzeit ansagen
  (Screenreader), ? Übersicht. `?lock=1` schaltet die Tasten ab und blendet Design, Ton und Anpassen aus; Vollbild,
  Hell/Dunkel, Rotlicht und „Mein Gerät“ bleiben (Rotlicht und Hell/Dunkel gelten je Gerät und haben keinen Parameter).
- **Eieruhr, Pomodoro, eigene Countdowns und Nachtmodus (ab 1.10, Studiouhr):** Der Knopf **Timer** öffnet ein Panel
  mit einer **Eieruhr** (1, 3, 5, 10, 15 oder 30 min oder eine eigene Dauer wie `7`, `7:30` oder `1h30m`), am
  Countdown dann Start/Anhalten, **+1 min** und Zurücksetzen. Ist die Zeit um, steht „Zeit ist um!“ mit Rahmen da und
  die Uhr zählt die Überzeit hoch – ohne Blinken. **Pomodoro** wechselt von selbst zwischen Arbeit und Pause (jede
  vierte Pause ist lang, dreimal so lang, höchstens 30 min, aber nie kürzer als die normale Pause) und zählt die
  geschafften Runden; Dauern per Adresse mit `?pomo=50m&pause=10m`. „Ton am Ende“ piept dreimal kurz und einmal lang,
  aber erst nach deinem Klick und nur, solange die Seite offen ist – ein Wecker ist das nicht. Wechselst du in einen
  anderen Tab, plant die Uhr die Töne bis zum Ende voraus (Browser drosseln Hintergrund-Tabs); beendet der Browser den
  Tab oder schläft das Gerät, bleibt der Ton aus. Lässt der Browser kein Speichern zu (privates Fenster), sagt das
  Panel das beim Merken. **Eigene Countdowns** (bis zu fünf, Beschriftung und Ziel wie `?label=` und `?until=`) merkt
  sich nur dieser Browser; ein Klick öffnet `/clock?until=…&label=…`. Eingebaut sind `?goal=newyear` (Neujahr),
  `?goal=dst` (nächste Zeitumstellung), `?goal=unix` (Unixzeit 2 000 000 000), `?goal=ntp` (Ende der NTP-Ära 2036) und `?goal=y2038`
  (Jahr-2038-Problem: Unixzeit 2³¹ am 19.01.2038 03:14:08 UTC),
  gerechnet wie `?until=` in der Zeitzone des Servers. Der **Nachtmodus** dimmt die Uhr (Knopf **Nacht** oder Taste
  N); mit `?dim=22-6` schaltet er nach Uhrzeit (volle Stunden in der Ortszeit des Geräts, auch wenn groß UTC oder die
  Zone des Servers steht), `?dimlevel=20..80` setzt die Helligkeit in % (Standard 40), `?dimred=1` macht ihn rot.
  Gedimmt sinkt der Kontrast bewusst (bei 40 % etwa 2,6:1); wünscht das System mehr Kontrast (`prefers-contrast:
  more`), bleibt die Uhr mindestens zu 60 % hell. Von Hand umgeschaltet gilt bis zum nächsten Wechsel des Zeitplans.
  Das On-Air/REC-Signal (`?signal=1`) dimmt der Nachtmodus nicht: Band und Rahmen bleiben rot und voll deckend.
  Timer, Pomodoro und eigene Countdowns laufen nur im Browser, nichts geht an den Server. Mit `?fun=0` (in den
  Voreinstellungen `studio`, `tile` und `banner`), im Kiosk, mit `?lock=1`, in der Kachel und in einer
  OBS-Browserquelle gibt es diese Knöpfe nicht; in OBS fehlen auch Leiste und Knöpfe am Countdown. Lädt ein Profil
  (`?p=`) nicht, etwa weil der Server kurz nicht antwortet, bleiben Spielereien und Ostereier vorsichtshalber aus, bis
  das Profil da ist (die Seite lädt dann neu). In Fenstern bis 480 px Höhe (Handy quer, Streifen) bleibt die Leiste
  einzeilig: Passen nicht alle Knöpfe hinein, wischst bzw. rollst du die Knopfgruppe seitlich.
- **Binäruhr, Mondphase, Nerd-Zeile und Fortschrittsbalken (ab 1.10, Studiouhr):** `?design=binary` zeigt die Zeit
  als Lämpchen – je Ziffer eine Spalte mit 8-4-2-1 (BCD, Standard) oder mit `?bin=plain` Stunde, Minute und Sekunde je
  als Dualzahl (32 … 1); die Dezimalwerte stehen zum Ablesen daneben. Unter der Uhr gibt es drei Zusätze, alle
  standardmäßig aus und einzeln per `?show=` einzuschalten (nennt `show` nur Zusätze, bleibt der Rest der Uhr, wie er
  ist; mit Profil bleibt dessen Auswahl): `moon` zeigt die **Mondphase** mit Name und beleuchtetem Anteil, rein rechnerisch im Browser ohne Standort
  (Neu- und Vollmond auf etwa ±1 Tag, meist viel genauer); ein Klick auf den Mond zeigt ihn wie auf der Südhalbkugel,
  das merkt sich nur dieser Browser. `nerd` zeigt die **Nerd-Zeile**: Unixzeit, TAI (mit dem Abstand TAI−UTC, den der
  Server aus seiner leap-seconds.list kennt – ohne lesbare Liste steht dort „–“), GPS-Woche und -Sekunde, MJD, Tag im
  Jahr und ISO-Datum mit Woche (`2026-W48-1`); wo Höhe frei ist (Bühne ab 700 px, nicht im Banner), dazu die Unixzeit
  hexadezimal und Stunde:Minute römisch (Mitternacht „N:N“). Unix-Millisekunden zeigt die Zeile bewusst nicht: Sie
  wird einmal je Sekunde gezeichnet, die Millisekunden stünden also fast still. `progress` zeigt
  **Fortschrittsbalken** für Tag und Jahr („dieses Jahr ist zu 89 % vorbei“), mit laufender Eieruhr oder Pomodoro
  deren Balken und den Tag; `?bars=day,week,month,year,timer` wählt selbst. Tag im Jahr, ISO-Datum und Balken gelten
  für das angezeigte Datum – sonst die Ortszeit deines Geräts, im Design `tc` mit abweichender Zone des Servers dessen
  Zone. Die Voreinstellung `nerd` bringt alle drei mit. Mit `?fun=0` (Voreinstellungen `studio`, `tile`, `banner`), im
  Kiosk, in der Kachel und im Streifen gibt es keine Zusätze, auf E-Ink keine Nerd-Zeile; im Banner neben Countdown
  oder Weltzeit-Leiste nur, wenn er mindestens 360 px hoch ist. Den Mond umschalten kannst du nur, wo es auch die
  Knöpfe Timer und Nacht gibt. `/api/v1/time` meldet
  dafür zusätzlich `tai_utc` (eine Zahl aus der öffentlichen Schaltsekunden-Liste); sonst geht nichts an den Server.
- **Spiel, Zeitzeichen und Ostereier (ab 1.10, Studiouhr):** Der Knopf **Spiel** öffnet **„Tippe auf :00“**: Tippe auf
  „Jetzt!“, genau wenn die Uhr auf die volle Sekunde (oder wahlweise die volle Minute) springt. Die Uhr nimmt den
  Zeitstempel deines Tippens, rechnet ihn auf ihre Serverzeit um und zeigt die Abweichung in ms („12 ms zu spät“) samt
  Wertung, daneben die Messgenauigkeit (Abgleich ± halbe Laufzeit, Genauigkeit der Serveruhr, eine Bildauffrischung).
  Den Bestwert merkt sich nur dieser Browser; lässt er kein Speichern zu, gilt er bis zum Neuladen. Im Panel **Ton**
  gibt es dazu das **Zeitzeichen** wie im Radio: fünf kurze Töne und ein langer auf der vollen Stunde (oder jede
  Minute), auf die volle Stunde deiner Ortszeit. Es startet nur nach deinem Klick und ist ausdrücklich keine Referenz:
  Browser-Audio und Lautsprecher verzögern den Ton um einige bis weit über 100 ms (Bluetooth mehr). Im Hintergrund-Tab
  plant die Uhr die Töne bis zur nächsten vollen Stunde bzw. Minute voraus; schläft das Gerät oder beendet der Browser
  den Tab, bleibt das Zeitzeichen aus. **Ostereier**
  zeigt die Uhr als Zeile über der Bühne: um 13:37, um 12:34:56, in den ersten zehn Minuten des neuen Jahres (mit
  **Konfetti**), am Tag einer möglichen oder angekündigten Schaltsekunde und am Tag der Zeitumstellung. Der
  **Konami-Code** (↑ ↑ ↓ ↓ ← → ← → B A) bringt Konfetti und schaltet bis zum Neuladen auf die Binäruhr. Konfetti fällt
  nur per CSS (zwei Durchläufe, dann ist es weg); wünscht dein System weniger Bewegung, bleibt es beim Text.
  Die Ostereier richten sich nach der großen Zeit (Taste U: UTC, dann ohne Zeitumstellung; Design `tc` mit Zone des
  Servers: deren Zeit und Tag). `?eggs=0` schaltet alle Ostereier ab. Spiel und Zeitzeichen gibt es nur, wo auch
  Timer und Nacht erscheinen: nie mit `?fun=0` (Voreinstellungen `studio`, `tile`, `banner`), im Kiosk, mit `?lock=1`,
  in der Kachel und in OBS – dort gibt es auch keine Ostereier und kein Konfetti. Im Layout Streifen (auch per Taste L)
  steht nur die Zeit: kein Osterei, kein Konfetti. Während des Prüfbilds (`?test=sync`) ebenso.
  **Ab 1.15 ist eine angekündigte Schaltsekunde kein Osterei mehr**, sondern eine Zeitinformation: Die Zeile „Heute
  Nacht gibt es eine Schaltsekunde“ bzw. „Heute fällt eine Sekunde aus“ steht auch mit `?fun=0`, `?eggs=0`, im Kiosk
  und in der Voreinstellung `studio` da, auch auf E-Ink – nur nicht in Kachel, Streifen und Banner (dort steht nur die
  Zeit, auch mit eingeschalteten Spielereien), in einer OBS-Browserquelle (ihr Bild geht auf Sendung; die Ankündigung
  steht dort weiter im Statusband, sofern es eingeblendet ist), in sehr flachen Fenstern und über dem Prüfbild. Der Hinweis „23:59:60 wäre heute möglich“ ohne Ankündigung bleibt ein Osterei.
- **Timecode-Anzeige (Studiouhr, Design `tc`):** `/clock?design=tc` zeigt die Tageszeit des Servers als Timecode
  `HH:MM:SS` mit einer Feinstelle, gerechnet in der Zeitzone des Servers; weicht sie von der deines Geräts ab, gehören
  auch Datum und Woche darunter zur Zone des Servers, und nach Taste U steht dessen Zeit mit Zonenname in der
  Nebenzeile. `?fps=24|25|30|50|60|29.97|59.94` wählt die
  Bildrate (Standard 25); bei 29,97 und 59,94 zählt die Uhr Drop-Frame mit `;` vor den Frames. Die Feinstelle zeigt
  Zehntel; Frames gibt es nur auf ausdrücklichen Wunsch mit `?sub=frames` oder Taste T (`?sub=off` blendet sie aus,
  `?sub=tenths` ist der Standard; mit `?sub=off` wechselt T aus → Zehntel → Frames → aus). Über der Zeit steht immer **„Anzeige-Timecode – nicht genlocked“**: Es gibt kein
  Hausreferenzsignal, der Monitor zeichnet in seinem eigenen Takt, rechne mit ± 1 bis 2 Frames. Die Feinstelle wird
  grau, wenn die Fehlerschranke größer ist als ein halbes Frame (bei Zehnteln 50 ms) oder der Browser seine Zeitgeber
  grob rundet (der Grund steht darunter, auf kleinen Flächen kurz in der Kopfzeile), und verschwindet über `?maxerr=`
  – dann zeigen die Sekunden die Wanduhr, und die Zeit rückt nach drei Sekunden zur Mitte. E-Ink zeigt keine Feinstelle; wünscht dein
  System weniger Bewegung, bleiben es Zehntel. Echten Timecode liefern LTC- oder VITC-Generatoren.
- **Weltzeit (Studiouhr):** `?tz=` nimmt bis zu sechs Zeitzonen, mit Komma getrennt oder mehrfach genannt:
  `/clock?tz=Europe/London,America/New_York,Asia/Tokyo&tzl=LON,NYC,TYO`. `?tzl=` gibt Kurznamen in derselben
  Reihenfolge (je bis 16 Zeichen aus Buchstaben, Ziffern, Leerzeichen, Punkt und Bindestrich; ein leerer Eintrag
  nimmt den Ortsnamen der Zone). Eine Zone steht wie bisher als zweite Zeitzone unter der Uhr. Ab zwei Zonen gibt es
  eine Leiste: je Zone Uhrzeit, Abweichung zur großen Zeit („+6 h“, „+5:30 h“), Tageswechsel („+1 Tag“, „−1 Tag“)
  und Tag oder Nacht als Symbol (6 bis 18 Uhr der Zone gilt als Tag – einen Standort kennt die Uhr nicht).
  `?layout=world` macht daraus ein Raster als Hauptinhalt: auf 16:9 drei Spalten, im Hochformat eine Zeile je Zone, auf
  sehr breiten Flächen alle Zonen neben der Uhr. Gerechnet wird für jeden Zeitpunkt neu, darum stimmt die Abweichung
  auch an Umstellungstagen, wenn erst eine Seite umgestellt hat. Was nicht passt, wird ausgeblendet („+2“ nennt die
  fehlenden Zonen); im Streifen und in der Kachel fehlt die Leiste. Ein Doppelter oder ein unbekannter Name verwirft
  die ganze Liste; Leerzeichen nach dem Komma stören nicht. Mit `?h12=1` stehen auch die Zonen zwölfstündig mit AM/PM.
  Die Leiste wächst, wo unter der Uhr Höhe frei ist; für Bildwände und große Abstände nimm `?layout=world`. Passt im
  Layout `world` keine einzige Zone auf die Fläche oder blendet `?show=` die Weltzeit aus (ohne `tz`), steht die Uhr
  im automatischen Layout.
- **Statuszeile, Kachel und Prüfbild:** Das Band unten nennt neben Ampel und Quelle den Zustand von PTP („PTP
  eingerastet“, „PTP Grandmaster“, „PTP sucht“, „PTP gestört“) und einen Holdover mit Dauer („Holdover seit 12 min“:
  Die Serveruhr läuft gerade ohne Referenz weiter) – immer als Symbol mit Text. `?show=` ohne `status` blendet beides
  und die Zustandszeile unter der Uhr aus. In der Kachel (`?layout=tile`) steht der Titel des Profils oben links, der
  Zustand als Symbol in der Ecke (bei Holdover zusätzlich ein „H“), ein Countdown mit dem Symbol seiner Stufe.
  `?test=sync` zeigt ein Prüfbild zum Einmessen von `?lead=`: Eine Fläche wechselt genau zur vollen Sekunde zwischen
  hell und dunkel (ein Wechsel je Sekunde), auf Wunsch klickt es dazu. Mit den Pfeiltasten stellst du den Vorlauf, bis
  Wechsel und Klick zusammenfallen; Esc beendet und schreibt `lead=` in die Adresse (gilt der im Panel „Anpassen“
  gemerkte Stand, wird der Vorlauf dort gemerkt). Das Prüfbild startet nur mit dem
  Parameter in der Adresse, nie aus einem Profil, und nicht, wenn dein System weniger Bewegung wünscht. Nicht ins
  Sendebild und nicht vor Publikum zeigen.
- **Anzeigen und Profile (ab 1.7, Studiouhr):** Unter **Uhr & Hardware → Anzeigen** baust du den Link aus einem
  Formular zusammen, kopierst ihn und öffnest eine Vorschau in fester Größe (Handy, Monitor, Banner, Kachel, Stele) in
  einem neuen Fenster. Auf der Uhr selbst geht dasselbe über **Anpassen**; der Stand gilt auf diesem Gerät, wenn
  `/clock` ohne Parameter aufgerufen wird. Benannte Profile (`/clock?p=regie`, bis zu 20) stellen viele Bildschirme
  zentral um: Speicherst du ein Profil neu, laden die Bildschirme es beim nächsten Abgleich. Fest eingebaut sind
  `studio`, `tile`, `banner`, `kitchen`, `workshop`, `night` und `nerd`. Parameter in der Adresse gehen vor dem Profil.
  Profile kommen mit in die Sicherung. Browserquellen in OBS, vMix und CasparCG sowie der Pi-Kiosk:
  [docs/integrationen/studiouhr.md](docs/integrationen/studiouhr.md).
- **On-Air-Signal (Studiouhr):** Ein roter Rahmen mit „ON AIR“ oder „REC“ – immer mit Text und Symbol, ohne Blinken.
  Zentral setzt du es unter **Uhr & Hardware → Anzeigen → On-Air-Signal** oder per `POST /api/v1/clock/signal`
  (API-Schlüssel mit dem Recht „nur On-Air-Signal der Uhr“, z. B. für Stream Deck über Bitfocus Companion), auf
  Wunsch mit Ablaufzeit. Es zeigen nur Bildschirme mit `signal=1` im Link oder Profil; sie fragen dafür jede Sekunde
  ab statt alle 5 s. Die Taste **O** schaltet „On Air“ nur auf diesem einen Gerät; solange der
  Bildschirm das zentrale Signal zeigt, wirkt sie nicht. Es ist eine gespiegelte Anzeige mit
  bis zu etwa 1 s Verzögerung, kein Tally am Bildmischer. Der Zustand steht nur im Arbeitsspeicher: Nach einem
  Neustart ist er aus, in der Sicherung steht er nicht.
- **Holdover-Test:** misst, wie lange die Uhr ohne Zeitquelle hält – siehe
  [GNSS-Störungen, GPS-Sperre und Holdover-Test](#gnss-störungen-gps-sperre-und-holdover-test-ab-15).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/clock-dark.png">
  <img alt="Vollbild-Uhr: große Ortszeit, UTC, Datum, Kalenderwoche und Statusband" src="docs/screenshots/clock-light.png">
</picture>

Mit `CLOCK_PUBLIC=true` sind `/clock` und `/api/v1/time` ohne Anmeldung erreichbar (nur Zeit,
Ampel, Genauigkeit, Art der Quelle, der Zustand von PTP als fester Wert, Holdover mit Dauer, die Zeitzone des
Servers, der Zustand des On-Air-Signals (`off`, `on_air`, `rec`), das Datum einer angekündigten Schaltsekunde
sowie Anzeigewerte und Titel der Uhr-Profile – keine Namen, Adressen oder Einstellungen; dazu die
Skripte und Sprachkataloge der Uhr). Ab 1.5.1
antwortet die Uhr dann über **jeden** Namen, auch über einen eigenen DNS-Namen des
Wandmonitors – die Namensprüfung gegen DNS-Rebinding entfällt nur hier, weil darin nichts
Schützenswertes steht (siehe [Schutz vor DNS-Rebinding](#schutz-vor-dns-rebinding)). Alle
anderen Seiten bleiben geprüft. Nicht einschalten, wenn das Dashboard aus dem Internet
erreichbar ist.

Neue API-Endpunkte (lesend): `/api/v1/temperature`, `/api/v1/leap`, `/api/v1/time`, `/api/v1/clock/profile?p=name`
(mit `CLOCK_PUBLIC=true` ebenfalls ohne Anmeldung, nur Anzeigewerte und Titel). Metriken:
`ntpgui_temperature_celsius`, `ntpgui_leapseconds_list_days_left`, `ntpgui_tai_utc_offset_seconds`.

## Benachrichtigungen

Auf der Seite **Benachrichtigungen** legst du Kanäle an. Jeder Kanal hat eigene Regeln: ab
welcher Stufe (Warnung, Kritisch …) und für welche Arten (GPS, PPS, Dienste, Zeitquellen,
Clients, DNS, PTP …) er Nachrichten bekommt. **Ohne angelegten Kanal verlässt nichts den Server.**
Die Kachel **Dienste** der Übersicht zeigt, ob die Zustellung klappt.

| Kanal | Adresse | Thema/Schlüssel | Token |
|---|---|---|---|
| ntfy | `https://ntfy.sh` oder dein ntfy-Server (`https://ntfy.sh/mein-thema` geht auch) | Thema (z. B. `zeitserver-8f3k`) | optional (`tk_…`) |
| Gotify | `http://gotify.lan` | – | App-Token (Pflicht) |
| Webhook | beliebige URL, z. B. Home-Assistant-Webhook | – | optional: Schlüssel für die Signatur |
| Apprise-API | `http://apprise:8000` | Schlüssel einer gespeicherten Konfiguration | oder direkt Apprise-URLs |
| E-Mail | Mailserver, Port und Verschlüsselung (SMTPS 465, STARTTLS 587, unverschlüsselt 25 nur im eigenen Netz) | Absender, bis zu 5 Empfänger | optional: Benutzer und Passwort |

- **Entprellen:** dieselbe Meldung höchstens einmal je N Minuten; „behoben“ kommt mit Dauer,
  „Kritisch“ immer sofort. Offene Probleme, Sperrzeiten, offene Client-Alarme und der Fehlerzähler
  des Zeitwächter-Pings überstehen einen Neustart des Containers (in der Datenbank): Kein doppelter
  Alarm, und „behoben“ fehlt nicht. War der Container länger als 21 Stunden aus, gilt der gespeicherte
  Zustand der Kanäle nicht mehr (der von Zeitwächter-Ping und Client-Alarmen nach 24 Stunden) – ein
  weiter bestehendes Problem wird dann neu gemeldet. Das gilt auch für Zustand aus einer älteren Version
  (gemessen an der letzten Meldung darin). Steht die Uhr nach dem Start noch zurück (Pi ohne RTC), gilt
  er weiter. Ändert sich das Ziel eines Kanals (Art, Adresse oder Thema – auch durch eine zurückgespielte
  Sicherung), beginnt sein Zustand neu; ebenso der des Zeitwächter-Pings bei einer neuen Adresse. Gespeichert
  wird dafür nie die Adresse, sondern eine Kennung mit einem lokalen Zufallsschlüssel.
- **Wiederholung:** nach 30 s, 2 min und 10 min, danach verworfen (steht im Ereignisprotokoll).
- **Limit:** standardmäßig höchstens 30 Nachrichten je Stunde und Kanal. „Kritisch“ zählt nicht
  mit, sondern hat einen eigenen Rahmen von 30 je Stunde – ein voller Kanal verschluckt keinen Ausfall.
- **Link:** Mit `NOTIFY_DASHBOARD_URL=http://zeitserver.lan:8080/` enthält jede Nachricht einen
  Link auf die passende Seite.

Für ntfy, Gotify und Apprise nur die Server-Adresse eintragen (ohne `?…`).

**Sicherheit:** Kanäle anlegen darf nur, wer das Verwaltungsrecht hat (Passwort oder
API-Schlüssel „lesen und verwalten“). Damit kann nur ein Admin den Server Anfragen an beliebige
Adressen schicken lassen (SSRF) – und Admins können die Zeitversorgung ohnehin umstellen.
Erlaubt sind nur `http`/`https`. Weiterleitungen werden nicht befolgt, Proxys aus der Umgebung
nicht benutzt, Gesamtfrist 10 s, Antwort höchstens 64 KiB. **Gesperrte Ziele:** link-local
(`169.254.0.0/16`, `fe80::/10` – dort antworten bei Cloud-Anbietern die Metadaten-Dienste), bekannte
Metadaten-Adressen, Multicast, reservierte Bereiche und standardmäßig auch Loopback (der Server selbst).
Geprüft wird die Adresse nach der Namensauflösung, auch in IPv6-Hüllen. Ziele im Heimnetz (ntfy, Gotify,
Apprise im LAN oder im Docker-Netz) gehen weiter. Den Rahmen setzt `OUTBOUND_TARGETS` (nur per Umgebung):
`lan` (Standard), `loopback` (zusätzlich Dienste auf demselben Rechner, z. B. Apprise bei
`network_mode: host`) oder `public` (nur öffentliche Ziele, für einen VPS). Fehler nennen nur „Ziel nicht
erreichbar oder nicht erlaubt“, ohne zu unterscheiden, ob gesperrt, abgelehnt oder kein HTTP-Dienst; der
Test-Knopf geht höchstens fünfmal je Minute und je Kanal alle 5 s. Tokens gehen nur über `https://`
hinaus oder über `http://` an Adressen im eigenen Netz (private IP, auch `100.64.0.0/10` wie bei Tailscale, `*.lan`, `*.local`,
`*.home.arpa`, Name ohne Punkt wie `apprise`) – entscheidend ist die aufgelöste Adresse: Zeigt der Name
ins Internet, geht über `http://` nichts hinaus. Änderst du Ziel oder Art eines Kanals, musst du
das Token neu eingeben. Tokens liegen in der Datenbank im Volume, werden im Dashboard und in der
API nie wieder angezeigt und landen nie im Diagnosepaket; Adressen mit Pfad zeigen Dashboard
und API nur gekürzt. Jede Nachricht läuft durch den Datenschutzfilter: keine Koordinaten, keine
öffentlichen IP-Adressen, keine eigenen Hostnamen, keine Client-Namen.

**E-Mail:** reine Text-Mail (UTF-8) über dein eigenes Mail-Relay, ohne Zusatz-Container. Zertifikat und
Hostname werden immer geprüft; für ein Relay mit eigener CA legst du die CA-Datei ins Datenverzeichnis und
trägst nur ihren Namen ein (wie bei MQTT). Unverschlüsselt (Port 25) geht nur an Adressen im eigenen Netz,
geprüft beim Speichern und nach der Namensauflösung; mit Anmeldung geht das Passwort dann im Klartext durchs
eigene Netz (wenn möglich STARTTLS oder SMTPS wählen). Betreff und Kopfzeilen enthalten keine Zeilenumbrüche,
der Date-Kopf steht in UTC (Uhrzeiten im Text wie bei den anderen Kanälen in Ortszeit des Servers), EHLO und
Message-ID nennen nie den Namen des Rechners. Das Passwort wird nie angezeigt,
steht nicht in Sicherungen (nach dem Einspielen neu eingeben) und im Diagnosepaket nicht. Optional (Standard
aus) kommt jeden Morgen ab 6 Uhr eine **Tageszusammenfassung** mit den Ereignissen des Vortags. Details:
[docs/integrationen/e-mail.md](docs/integrationen/e-mail.md).

**Webhook-Format:** `POST` mit JSON-Feldern `source` („ntp-gui“), `version` (1), `title`,
`text`, `level` (info/warn/crit), `kind`, `time` (Unix-Zeit), `resolved`, `duration_s` (bei
„behoben“), optional `link`, `suppressed`, `event_id` und `test`. Ist ein Signatur-Schlüssel
gesetzt, kommt der Header `X-NTPGUI-Signature: sha256=<hex>` mit: HMAC-SHA256 über die
unveränderten Bytes des Bodys.

Testvektor: Schlüssel `geheim`, Body `{"source":"ntp-gui","test":true}` →

```bash
printf '%s' '{"source":"ntp-gui","test":true}' | openssl dgst -sha256 -hmac geheim
# sha256=aa6b045120327114063405a2160f1f0e2257424dfb0c0a0728d2881de0104c6e
```

**E-Mail, Telegram, Matrix & Co. über Apprise** (optionaler Zusatz-Container in der
Compose-Datei):

```yaml
services:
  ntp-gui:
    # … wie bisher …
  # apprise:                        # optional: leitet Benachrichtigungen weiter
  #   image: caronc/apprise:latest
  #   restart: unless-stopped
  #   # kein ports: nötig – ntp-gui erreicht ihn im Compose-Netz als http://apprise:8000
  #   volumes:
  #     - apprise-config:/config
# volumes:
#   apprise-config:
```

In der Apprise-Oberfläche unter einem Schlüssel wie `ntp` die Ziele speichern (z. B.
`mailto://user:pass@mail.example.org`, `tgram://bottoken/chatid`). In ntp-gui dann einen Kanal
„Apprise-API“ mit Adresse `http://apprise:8000` und Schlüssel `ntp` anlegen. So liegen
E-Mail-Passwörter nur bei Apprise. Läuft ntp-gui mit `network_mode: host`, erreicht es den
Apprise-Container nicht über den Dienstnamen – dann Apprise einen Port geben
(`ports: ["127.0.0.1:8000:8000"]`), `OUTBOUND_TARGETS=loopback` setzen und `http://127.0.0.1:8000`
eintragen. **Nach dem Update von 1.8:** Ein so eingerichteter Kanal braucht die Freigabe
`OUTBOUND_TARGETS=loopback` neu. Bis dahin meldet er bei jeder Zustellung „Dieses Ziel ist gesperrt
(Loopback …)“, und das Start-Log sowie das Ereignisprotokoll warnen je betroffenem Kanal.

Trägst du statt eines Schlüssels Apprise-URLs direkt ein, sendet der Apprise-Container selbst an diese
Ziele – die Sperren oben gelten dann nur für den Weg zu Apprise. Die Apprise-API also nie öffentlich
erreichbar betreiben und Ziele lieber als gespeicherte Konfiguration unter einem Schlüssel ablegen.

**Auf einem VPS** zusätzlich den ausgehenden Verkehr des Containers am Host begrenzen. ntp-gui nutzt
bewusst keinen Proxy aus der Umgebung; eine Firewall-Regel sperrt die Metadaten-Dienste für alle
Programme im Container, z. B. mit iptables:

```bash
iptables -I DOCKER-USER -d 169.254.0.0/16 -j DROP
```

Zustand für Monitoring (Lese-Schlüssel genügt): `GET /api/v1/notify/status` – je Kanal nur
Kennung, Art und Zustellstand.

### Zeitwächter-Ping (opt-in)

Fällt der ganze Rechner aus, kann ntp-gui keine Nachricht mehr schicken. Dafür meldet es sich auf
Wunsch regelmäßig bei **deinem eigenen Wächter** (Uptime Kuma Push, Healthchecks): Adresse unter
**System → Einstellungen → Dashboard & Zugang → Zeitwächter-Ping** eintragen (Standard: leer = aus, keine
Verbindung). Bei gutem Zustand geht `GET <adresse>` hinaus, bei kritischem Zustand `<adresse>/fail`
(Healthchecks) bzw. `?status=down` (Uptime Kuma, automatisch am Pfad `/api/push/…` erkannt) –
„kritisch“ erst, wenn der Zustand mindestens 2 Minuten anhält (ein Neuladen der Zeitdienste löst
also keinen Alarm aus); bleibt der Ping aus, schlägt der Wächter Alarm. Nur eine GET-Anfrage ohne Inhalt (Zweck
`heartbeat` im Datenschutzfilter, leere Feldliste), keine Weiterleitungen, höchstens 5 s, Ziel
geprüft wie bei den Benachrichtigungen. Zustand, letztes Ergebnis und **Jetzt senden** stehen auf
der Seite **Benachrichtigungen**. Ein Wächter im Internet sieht deine öffentliche IP-Adresse – am
besten läuft er im eigenen Netz. Die Adresse enthält den Schlüssel des Wächters und wird wie ein
Geheimnis behandelt (nicht in Sicherungen und im Diagnosepaket, für Lese-Schlüssel gekürzt).
Anleitung: [docs/integrationen/zeitwaechter.md](docs/integrationen/zeitwaechter.md).

### MQTT an den eigenen Broker (opt-in)

Läuft bei dir ein MQTT-Broker (Mosquitto, Home Assistant, Node-RED), schickt ntp-gui auf Wunsch den
Kurzzustand dorthin: **System → Einstellungen → Dashboard & Zugang → MQTT an eigenen Broker**
(Standard: aus – kein Thread, keine Verbindung). `<präfix>/state` (retained, alle 60 s) enthält genau
die Felder von `GET /api/v1/summary`, `<präfix>/availability` steht auf `online` bzw. `offline` (Last
Will). Optional: neue Ereignisse auf `<präfix>/event` (nicht retained, Text gefiltert wie bei
Benachrichtigungen) und **Home-Assistant-Discovery** (Sensoren ohne Adressen). ntp-gui **sendet nur**:
kein Abonnement, kein Befehlsthema, vom Broker werden nur dessen Bestätigungen gelesen.
`mqtts://` prüft das Zertifikat immer (eigene CA als Datei im Datenverzeichnis möglich), `mqtt://`
geht nur an Adressen im eigenen Netz; das Ziel wird nach der Namensauflösung geprüft wie bei den
Benachrichtigungen. Das Passwort steht nie im Klartext im Dashboard, in der API, in Sicherungen oder
im Diagnosepaket. Zustand und **Verbindung testen** stehen auf der Seite **Benachrichtigungen**,
`ntpgui_mqtt_connected` in `/metrics`. Das Passwort gilt nur für den Broker, mit dem es gespeichert
wurde. Anleitung mit Mosquitto-ACL (Schreibrecht nur auf das Präfix):
[docs/integrationen/mqtt.md](docs/integrationen/mqtt.md).

## Diagnose & Fehlersuche

Die Seite **Diagnose** bündelt alles, was du für die Fehlersuche brauchst – ohne
`docker logs` und ohne Shell im Container.

**Log.** Der Supervisor schreibt seine Ausgabe zusätzlich nach `/run/ntp-gui/ntp-gui.log`
(ab 2 MB wird sie zu `ntp-gui.log.1`; `docker logs` bekommt weiter alles). Die Seite zeigt die
letzten Zeilen, filtert nach Text und nach *nur Warnungen* / *nur Fehler*. Das Log bleibt auf
dem Server und wird darum nicht gefiltert. Abschalten lässt sich die Kopie mit
`NTPGUI_LOGTEE=0`. Seit 1.14 trägt jede Zeile in der Datei vorn einen Zeitstempel `@<Unix-Sekunden>`
(`docker logs` bleibt unverändert; Seite und Diagnosepaket nehmen ihn wieder ab) – damit zeigt der Link
**Log dieser Minute** aus einer Fehlermeldung nur die Zeilen von einer Minute davor bis einer danach
(`#/system/diagnose?minute=…`, für Skripte `GET /api/v1/logs?minute=<Unix-Sekunden>`). JSON-Fehlerantworten der
API auf angemeldete bzw. erlaubte Anfragen stehen dort als Zeile `[web] Antwort <CODE> (HTTP <Status>) bei <Methode>
<Pfad>` (4xx, Eingabe und Bedienung – im Log neutral) bzw. `[web] Fehler <CODE> …` (5xx, rot) – ohne Absender, ohne
Abfrageteil, Adressen im Pfad als „…“, höchstens 20 je Minute für das Dashboard und getrennt davon 20 für Abrufe mit
API-Schlüssel. Abweisungen vor der Anmeldung (falscher Schlüssel, fremder Host-Name, Zugang noch nicht eingerichtet)
und die Antworten von `/healthz` und `/readyz` stehen nicht darin, damit ein falsch eingerichteter Abrufer das Log
nicht füllt.

**Fehlermeldungen (ab 1.14).** Geht etwas schief, zeigt das Dashboard statt einer flüchtigen Einblendung eine
**Meldung**: Titel, die Ursache in einem Satz (der Rest im ⓘ), **Was tun?** (Eintrag im Hilfe-Thema
„Fehlermeldungen“), **Details kopieren** und **Log dieser Minute**. Kopiert werden nur Code, HTTP-Status, Zeit (UTC,
auf die Minute), Endpunkt und Seite – keine Meldungstexte, Adressen oder Rechnernamen (Pfadteile wie eine
Client-Adresse werden zu „…“), so lässt sich das gefahrlos weitergeben. Zuerst umgestellt: Uhrqualität und
Zeitquellen (z. B. „chronyd antwortet nicht“ mit `CHRONY_UNREACHABLE` oder `CHRONY_TIMEOUT`), Einstellungen
speichern und Instanzen; die übrigen Seiten folgen. Die Codes stehen unter [Fehlercodes](#fehlercodes).

**Ereignisprotokoll.** Was passiert ist, in einer Zeitleiste: Neustarts und Ausfälle von
Diensten, angewendete Einstellungen (nur die Namen der Felder, nie die Werte), Wechsel der
ausgewählten Zeitquelle, GPS-Fix verloren/wieder da, PPS-Impulse ausgeblieben/wieder da,
GPS-Gerät abgezogen/neu angesteckt, Zertifikatswechsel, Kalibrierung. Ein Zustand zählt erst
als gewechselt, wenn er zweimal hintereinander gemessen wurde – ein kurzes Flackern erzeugt
kein Ereignis. Gespeichert in `ntp-gui.db` für 90 Tage (höchstens 50 000 Einträge); API:
`/api/events?since=&kinds=&level=`.

**Diagnosepaket.** Ein Klick erzeugt ein `.tar.gz` für einen Fehlerbericht: Version und
Plattform, die gerade angezeigten Hinweise (`hints.json`, Adressen darin pseudonymisiert), die erzeugte `chrony.conf`/`ptp4l.conf`, die Ausgaben von `chronyc` (tracking,
sources, sourcestats, selectdata, ntpdata, serverstats, activity, authdata), GPS- und
PTP-Zustand, Hardware-Check, Dienste, die Ereignisse der letzten 7 Tage, die letzten 2000
Log-Zeilen, die Einstellungen ohne Zugangsdaten und vom Verlauf der letzten 24 h nur
Kennzahlen. Die Client-Liste und eine Aufzeichnung kommen nur hinein, wenn du sie ankreuzt.
**Vorschau** zeigt vorher genau den Inhalt, der im Paket landet, und was der Filter entfernt
hat. Das Paket wird **nur heruntergeladen – hochgeladen wird nichts**. Ob und wo du es
teilst, entscheidest du.

### Was der Datenschutzfilter entfernt – und warum

Alles, was die Instanz verlässt, läuft durch **einen** Filter (`app/egress.py`). Sein Ziel:
Aus dem Paket darf sich **kein Standort ablesen lassen** und kein Gerät wiedererkennen.
Ein GPS-Zeitserver kennt seine Position auf wenige Meter genau – das gehört in keinen
Fehlerbericht.

| Entfernt / ersetzt | Warum |
|---|---|
| Koordinaten, Höhe – auch in NMEA-Sätzen, gpsd-Meldungen und freiem Text | verraten den Standort direkt |
| Geschwindigkeit, Kurs, Steigrate, **Azimut und Elevation der Satelliten** | Aus den Satellitenwinkeln zu einer bekannten Uhrzeit lässt sich die Position zurückrechnen |
| **Liste der einzelnen Satelliten** (Nummern) | Welche Satelliten zu einer Uhrzeit sichtbar sind, grenzt die Region ein. Übrig bleiben Summen je System: empfangene (mit Signal) und genutzte Satelliten, mittlere und höchste Signalstärke. In der Aufzeichnung (Zeitreihe) bleibt je System nur die höchste Signalstärke – die Zahlen sprängen mit jedem Auf- und Untergang |
| **Laufzeiten** zu Servern (Root/Peer delay, Fehlerschranken, RTT – auch in Aufzeichnungen) → auf 10 ms gerundet | Viele genaue Laufzeiten zu bekannten Servern erlauben eine grobe Ortung |
| Seriennummern (USB, DMI, `/dev/serial/by-id/…`, `iSerial`, `S/N`), lange Hex-Kennungen (machine-id, Container-ID) | machen ein Gerät eindeutig wiedererkennbar |
| MAC-Adressen und PTP-Clock-IDs (aus der MAC gebildet) | ebenso; außerdem verrät der Herstellerteil die Hardware |
| Öffentliche IP-Adressen (auch in chrony-Referenz-IDs und Reverse-DNS-Namen wie `ip-1-2-3-4`) → `<öffentliche-IP>` | verorten den Anschluss bis auf Stadt oder Provider |
| Private Adressen → stabile Pseudonyme `client-07` | Im Paket bleibt erkennbar, *dass* es dasselbe Gerät ist, aber nicht welches |
| Eigene Hostnamen, Domains, per Reverse-DNS aufgelöste Gerätenamen von Clients und Quellen, Zertifikatsangaben (Name, Ort, Organisation), E-Mail-Adressen, Zugangsdaten | Eine eigene Domain oder ein Gerätename führt direkt zu dir |
| Eigener Dashboard-Titel, Namen und Titel der Uhr-Profile, Zeitzonen-Namen (nur der UTC-Versatz bleibt) | Titel und Zeitzone engen den Ort ein |

Lesbar bleiben die bekannten öffentlichen Zeitserver (PTB, Cloudflare, Netnod,
`*.pool.ntp.org` …), Netzbereiche wie `192.168.0.0/16`, Gerätenamen wie `ttyACM0` und
Dateinamen wie `chrony.conf` – ohne sie wäre der Bericht nutzlos.

Nach dem Filtern prüfen **zwei Schlussprüfungen** den Inhalt und jede Datei im Paket: eine
mit den Regeln des Filters (was der Filter noch ändern würde, ist ein Fund) und eine davon
unabhängige, bewusst einfache Suche auf den fertigen Bytes. In Log und Aufzeichnung wird eine
beanstandete Zeile durch `[Zeile entfernt – Datenschutz]` ersetzt – so kann niemand den Export
blockieren, indem er seltsamen Text ins Log schreibt. Findet danach noch eine Prüfung etwas,
wird **gar nichts** exportiert – die Fehlermeldung nennt nur Art und Stelle des Fundes, nie
den Inhalt. Im Paket liegt eine
`MANIFEST.txt`, die auf Deutsch auflistet, was drin ist und was aus welchem Grund wie oft
entfernt wurde.

### Aufzeichnung für Entwickler

Manche Fehler zeigen sich nur mit genau deiner Hardware. Dafür kann ntp-gui für eine Weile
mitschneiden, was es von `chronyc`, `pmc`, `ethtool` und gpsd zu sehen bekommt
(**Diagnose → Aufzeichnung**, 1 bis 60 Minuten, höchstens 20 MB; die letzten drei
Aufzeichnungen bleiben unter `/run/ntp-gui`). Ins Diagnosepaket kommt sie nur, wenn du es
ankreuzt – gefiltert wie alles andere, also ohne Position und Satellitenwinkel.

Entwickler spielen eine Aufzeichnung ohne echte Hardware wieder ab:

```bash
NTPGUI_REPLAY=/pfad/recording.jsonl NTPGUI_REPLAY_SPEED=10 …   # Dashboard zeigt die aufgezeichneten Daten
python3 app/providers.py replay-info /pfad/recording.jsonl      # Inhalt einer Aufzeichnung
```

## Sichern und wiederherstellen

Unter **System → Einstellungen → Sichern** lädt „Sicherung herunterladen“ eine `.tar.gz` mit allem,
was du sonst bei einer neuen SD-Karte oder einem neuen Container verlierst: Einstellungen, Verlauf der
Messwerte, Ereignisprotokoll, Geräte mit eigenen Namen und Notizen, Gruppen, Regeln, GPS-Kalibrierung und
Benachrichtigungskanäle. Die Datenbank darin wird neu angelegt und nur mit festgelegten Tabellen und
Spalten gefüllt; gelöschte Werte aus der alten Datei kommen nicht mit.

**Nie enthalten:** GPS-Position und Satellitenwinkel, Passwort, API-Schlüssel, Tokens der Kanäle,
ntfy-Themen, Apprise-Schlüssel, Webhook-Pfade, DNS-over-HTTPS-/DNS-over-TLS-Server und feste
DNS-Adressen, NTS-Schlüssel und -Zertifikate. Was davon auf dem Zielgerät fehlt, gibst du nach dem
Wiederherstellen neu ein; die Vorschau nennt es.

> **Datenschutz:** Die Sicherung enthält Daten über die Geräte in deinem Netz – Client-IP-Adressen,
> Gerätenamen und Notizen, wann ein Gerät nach der Zeit gefragt hat – sowie Servernamen und Netze aus
> den Einstellungen. **Nicht teilen**, auch nicht in einem Issue oder Forum. Für Fehlerberichte gibt es
> das gefilterte [Diagnosepaket](#diagnose--fehlersuche). ntp-gui lädt die Sicherung nirgendwohin hoch.
>
> Vom GPS enthält der Verlauf in der Sicherung nur den Fix und die Signalstärke der vier stärksten Satelliten
> (ab 1.16.1). Satellitenzahlen, HDOP und mittlere Signalstärke fehlen: Sie springen mit jedem Auf- und
> Untergang, und über Tage grenzt das die Region ein. Nach dem Wiederherstellen haben diese Diagramme für die
> Zeit davor deshalb eine Lücke. **Sicherungen aus älteren Versionen enthalten diese Werte noch** – lösche sie
> oder bewahre sie so auf, dass nur du herankommst.

**Nächtliche Sicherung** (Schalter im selben Reiter, Standard aus): gegen 3 Uhr Ortszeit des Servers
landet eine Sicherung im Datenverzeichnis unter `/var/lib/chrony/ntp-gui/sicherungen/`, die letzten
7 Nächte bleiben. Unter „Gespeicherte Sicherungen“ kannst du sie herunterladen. Sie liegt auf demselben
Datenträger wie die Daten – gegen einen Kartendefekt hilft nur eine heruntergeladene Kopie. Schlägt sie
fehl (z. B. Datenträger voll), schreibt ntp-gui ein Ereignis der Art „Sicherung“ (Warnung, geht an die
Benachrichtigungskanäle) und zeigt einen Hinweis in der Übersicht; die nächste gelungene Sicherung meldet
„behoben“; jeder weitere Fehlschlag mit neuer Ursache oder in einer späteren Nacht meldet sich erneut. Ist
die letzte nächtliche Sicherung älter als 48 Stunden, weist die Übersicht ebenfalls darauf hin – frühestens
48 Stunden nach dem Einschalten bzw. Start. Der Fehlertext nennt nur die Ursache, keine Pfade. Ist der
Datenträger wirklich voll, kann ntp-gui auch das Ereignis nicht speichern: Der Hinweis in der Übersicht
und `ntpgui_backup_nightly_failed` erscheinen sofort, die Benachrichtigung erst, wenn wieder Platz ist
(startet der Container vorher neu, entfällt sie).

**Sicherung vor einem Update** (seit 1.13, Standard an): Startet ntp-gui mit einer anderen Version als beim
letzten Lauf, kopiert es noch **vor** jeder Umstellung `settings.json` und `ntp-gui.db` unverändert nach
`sicherungen/vor-update-<alte Version>-<Datum>-<Uhrzeit>/`; die letzten 3 bleiben. Die Datenbank kopiert
die Backup-Funktion von SQLite, also in sich stimmig. Das ist schnell (auf dem Testsystem mit 4 Kernen und
SSD 0,2 s für 30 Tage Verlauf mit 73 MiB, rund 1 s für 396 MiB; auf einem Pi misst du es mit dem
[Messblatt](docs/messblatt-pi.md#5-startverzögerung-durch-die-sicherung-vor-einem-update)) und genau der
Stand, den die alte Version braucht, falls du zurück willst. Weil es eine rohe Kopie ist – mit
Passwort-Hash, Schlüssel-Hashes, Tokens der Kanäle und gespeicherter Position –, steht sie unter
„Gespeicherte Sicherungen“ nur als Name, lässt sich **nicht herunterladen** und bleibt im Datenverzeichnis
(nur für den Dienst lesbar). Schlägt sie fehl (z. B. Datenträger voll), startet ntp-gui trotzdem; das Log
und der Hinweis in der Übersicht nennen die Ursache. `BACKUP_BEFORE_UPDATE=false` schaltet sie ab.
Welche Ordner bleiben, richtet sich nach der Reihenfolge des Anlegens (Datei `reihenfolge.txt` im Ordner),
nicht nach der Uhrzeit im Namen – eine beim Start falsch gehende Uhr verdrängt so keine Sicherung, und die
gerade angelegte bleibt immer. Zurückspielen: siehe [Von 1.12 auf 1.13](#von-112-auf-113).

**Alte Werte leben in diesen Ordnern weiter:** Änderst du das Passwort, widerrufst einen API-Schlüssel oder
löschst einen Kanal, stehen die alten Werte noch in den `vor-update-…`-Ordnern, bis drei weitere
Versionswechsel sie verdrängt haben. Dashboard und API löschen sie bewusst nicht; brauchst du sie nicht mehr,
entferne sie von Hand:

```sh
docker compose exec ntp-gui sh -c 'rm -rf /var/lib/chrony/ntp-gui/sicherungen/vor-update-*'
```

Danach gibt es keinen Rückweg auf die alte Version mit ihrem Stand von damals mehr; lade vorher eine
Sicherung herunter, wenn du eine willst (die enthält diese Geheimnisse nicht).

**Wiederherstellen in zwei Schritten:** „Wiederherstellen …“ → Datei wählen; ntp-gui prüft sie und zeigt
eine Vorschau (Zeitraum, Geräte, Regeln, Kanäle, sicherheitsrelevante Einstellungen – Zugang,
Erreichbarkeit, ausgehende Verbindungen und die ausgelieferte Zeit wie Port, Stratum und Quellen-Optionen –
und darunter alle weiteren geänderten Einstellungen, jeweils mit altem und neuem Wert, was verworfen
wird), ohne etwas zu ändern. Es wird immer nur eine Sicherung gleichzeitig hochgeladen und erstellt; vor
dem Hochladen prüft ntp-gui, ob genug Platz frei bleibt. Erst „Übernehmen“ schreibt – vorher sichert ntp-gui den
jetzigen Stand automatisch in denselben Ordner. Kanäle, die es hier noch nicht gibt, kommen
ausgeschaltet an, bis du Ziel und Token geprüft hast.

**Versionsregel:** Sicherungen älterer Versionen werden beim Einspielen umgewandelt, Sicherungen aus
einer neueren Version lehnt ntp-gui ab. API (nur mit Verwaltungsrecht): `GET /api/v1/backup`,
`/api/v1/backup/list`, `POST /api/v1/restore/preview`, `/apply`, `/cancel`. Die beiden lesenden Endpunkte
(`GET /api/v1/backup` und `/api/v1/backup/list`) darf auch ein Schlüssel mit Recht **nur Sicherung abholen**
(`backup`) – für NAS, restic oder einen systemd-Timer, siehe [Sicherung abholen lassen](#sicherung-abholen-lassen).

## Konfiguration

Alle Werte lassen sich **im Dashboard** einstellen (siehe [Einstellungen im Dashboard](#einstellungen-im-dashboard));
die Umgebungsvariablen unten setzen die Startwerte. Daraus entsteht beim Start bzw. nach
dem Speichern eine `chrony.conf`, die unter `/api/config` einsehbar ist.

### NTP

| Variable | Default | Bedeutung |
|---|---|---|
| `NTP_POOLS` | `pool.ntp.org` | Pools, kommagetrennt |
| `NTP_SERVERS` | – | Einzelne Server, kommagetrennt |
| `NTP_NTS_SERVERS` | – | Server mit NTS, kommagetrennt (z. B. `ptbtime1.ptb.de`) |
| `NTP_PEERS` | – | Symmetrische Peers (z. B. ein zweiter Zeitserver im Cluster) |
| `NTP_MINSOURCES` | `1` | So viele Quellen müssen übereinstimmen, bevor die Uhr gestellt wird |
| `NTP_SERVER_OPTIONS` | `iburst` | Optionen hinter jedem Server/Pool (z. B. `iburst minpoll 4`) |
| `NTP_POOL_MAXSOURCES` | `4` | Quellen je Pool |
| `ALLOW_NETWORKS` | alle privaten Netze | Wer die Zeit abfragen darf. Stehen hier öffentliche Adressen (`all`, `0.0.0.0/0`, ein Provider-Netz), gelten strengere Standards für `NTP_RATELIMIT` und `SERVE_UNSYNCED`, siehe [Öffentlich erreichbarer Zeitserver](#öffentlich-erreichbarer-zeitserver) |
| `DENY_NETWORKS` | – | Ausnahmen dazu |
| `SERVE_UNSYNCED` | `true` (`false` bei öffentlichen Adressen in `ALLOW_NETWORKS`) | Zeit auch ohne Uplink ausliefern (Inselbetrieb). Die Antworten gelten dann als gültig – ein Client, der nur diesen Server kennt, übernimmt die frei laufende Uhr |
| `LOCAL_STRATUM` | `10` | Stratum im Inselbetrieb |
| `LOCAL_ORPHAN` | `false` | Orphan-Modus: zwei ntp-gui-Server, die sich gegenseitig als Quelle haben, einigen sich ohne Internet auf **eine** Inselzeit (der mit der kleinsten Referenz-ID gibt sie vor). Wirkt nur mit `SERVE_UNSYNCED` |
| `NTP_RATELIMIT` | `schonend` (`streng` bei öffentlichen Adressen in `ALLOW_NETWORKS`) | Anfragen je Adresse begrenzen, für NTP (`ratelimit`) und den NTS-Schlüsselaustausch (`ntsratelimit`): `schonend` bremst nur Überflutung, `streng` passt für einen öffentlich erreichbaren Server, `aus` beantwortet alles. `true` entspricht `streng`, `false` `aus` (wie bis 1.8) |
| `LEAPSECLIST` | `/usr/share/zoneinfo/leap-seconds.list` | Schaltsekunden-Liste der IERS aus tzdata (`leapseclist`); eigene Liste unter `/config/` möglich, leer schaltet die Ankündigung ab |
| `LEAPSECTZ` | – | Nur für eigene Images mit `right/`-Zeitzonen (`leapsectz`). Nur ein Zonenname unter `/usr/share/zoneinfo` (z. B. `right/UTC`), kein Pfad. Bis 1.3.0 Standard `right/UTC`; fehlt die Zone, gilt die Liste |
| `NTS_NOCERTTIMECHECK` | `true` | Zertifikatszeit beim ersten NTS-Abgleich nicht prüfen |
| `NTS_SERVER` | `false` | Selbst NTS-Server sein, siehe [NTS-Server für das LAN](#nts-server-für-das-lan) |
| `NTS_SERVER_CERT` / `NTS_SERVER_KEY` | `/config/nts.crt` / `/config/nts.key` | Zertifikat (PEM, am besten fullchain) und Schlüssel. Nur Pfade unter `/config`, `/certs` oder `/etc/letsencrypt` |
| `NTS_SERVER_NAME` | – | Name, unter dem Clients den Server erreichen; muss im Zertifikat stehen. Wird als `ntsntpserver` an die Clients gegeben – wichtig hinter einem Reverse Proxy |
| `NTS_SERVER_PORT` | `4460` | TCP-Port für NTS-KE (`ntsport`). Nur ändern, wenn ein Proxy außen 4460 belegt |
| `NTP_PORT` | `123` | NTP-Port |
| `BIND_ADDRESS` | – | Auf eine Adresse beschränken |
| `NTP_HW_TIMESTAMP` | `false` | Hardware-Zeitstempel für NTP (`hwtimestamp`) |
| `NTP_HW_TIMESTAMP_INTERFACE` | `*` | Interface dafür; `*` = alle, die es können |
| `DISABLE_CLOCK_CONTROL` | `auto` | `true` erzwingt `-x` (Uhr wird nie gestellt). Bei `auto` und bei `false` prüft der Container `CAP_SYS_TIME` und ergänzt `-x` nur, wenn die Capability fehlt |
| `MAKESTEP` | `1.0 3` | `makestep`-Parameter |
| `MAXUPDATESKEW` | `100.0` | `maxupdateskew` in ppm |
| `EXTRA_CHRONY_CONF` | – | Beliebige zusätzliche Zeilen (`\n` als Trenner) |
| `CHRONY_LOG` | – | Inhalt einer `log`-Zeile, z. B. `measurements statistics tracking` (Logs unter `/var/log/chrony`); erlaubt sind `measurements`, `statistics`, `tracking`, `rtc`, `refclocks`, `tempcomp`, `rawmeasurements`, `selection` |
| `CLIENTLOGLIMIT` | `2097152` | Speicher (Bytes) für die Client-Liste von chronyd, auch Grundlage des Ratelimits. 2 MiB reichen für etwa 16 000 gleichzeitig bekannte Adressen (bis 1.8: 10 MB) |
| `CUSTOM_CHRONY_CONF` | `/config/chrony.conf` | Pfad einer eigenen chrony.conf, die – falls vorhanden – die erzeugte ersetzt |

Reicht das nicht, mountet man eine eigene Datei nach `/config/chrony.conf` – die wird dann
unverändert übernommen und alle NTP-Variablen ignoriert.

### Öffentlich erreichbarer Zeitserver

Standardmäßig antwortet der Zeitserver nur privaten Netzen. Auf einem Server im Internet (VPS)
bekommen fremde Clients also keine Antwort, bis du `ALLOW_NETWORKS` bewusst öffnest. Eine Vorlage
mit passenden Werten ist [`docker-compose.vps.yml`](docker-compose.vps.yml), die Anleitung dazu (Firewall,
Caddy mit Let's Encrypt, Cloudflare Tunnel, NTS, Updates, Sicherung) steht in
[docs/integrationen/vps.md](docs/integrationen/vps.md).

Stehen unter `ALLOW_NETWORKS` öffentliche Adressen (`all`, `0.0.0.0/0`, `::/0` oder ein
Provider-Netz), gilt:

* **Ratelimit „streng“** (sofern nicht ausdrücklich gesetzt): im Mittel eine NTP-Anfrage alle 2 s
  je Adresse (Stöße bis 16) und ein NTS-Schlüsselaustausch alle 8 s (Stöße bis 8). Gebremste
  Anfragen beantwortet chrony nur noch zum Teil (jede vierte). Ohne öffentliche Adressen gilt
  „schonend“: Erst im Mittel mehr als 4 Anfragen je Sekunde (Stöße bis 32) werden gebremst – das
  stört einzelne Geräte im LAN nicht. Teilen sich Geräte eine Absenderadresse (NAT, Docker-Gateway),
  gilt die Grenze für alle zusammen: im Dauerbetrieb reicht sie für etwa 250 Geräte (Abfrage alle
  64 s); starten mehr als etwa ein Dutzend gleichzeitig neu (z. B. nach einem Stromausfall), bremst
  chrony sie kurz. Dann „aus“ wählen oder `network_mode: host` nutzen.
* **Kein Inselbetrieb** (sofern nicht ausdrücklich gesetzt): Im Inselbetrieb liefert chrony die
  eigene, frei laufende Uhr als gültige Zeit (Stratum 10, ohne Hinweis „nicht synchron“). Im LAN
  hält das alle Geräte beisammen; Clients aus dem Internet sollen bei einem Ausfall der Quellen
  dagegen auf andere Server ausweichen.
* **Hinweis in Übersicht und Container-Log:** „Zeitserver für alle Adressen offen“, mit dem, was
  noch fehlt.

**Docker-Gateway statt echter Adressen.** Bei einer Portfreigabe im Bridge-Netz reicht Docker
manche Anfragen über den userland-proxy weiter: Freigaben auf `127.0.0.1` und oft IPv6, wenn
der Docker-Daemon IPv6 nicht per ip6tables weiterleitet. chrony sieht dann als Absender nur das
Gateway des Docker-Netzes (z. B. `172.17.0.1`). Diese Adresse liegt in `172.16.0.0/12` – die
Standardliste lässt damit **alle** so weitergereichten Anfragen durch, auch aus dem Internet. Alle
diese Clients teilen sich außerdem ein Ratelimit und erscheinen auf der Clients-Seite als ein
Gerät. Die Übersicht meldet den Fall („Clients erscheinen als Docker-Gateway“): als Warnung, wenn
alle Anfragen vom Gateway kommen, sonst als Information – fragt der Docker-Host selbst über die
Portfreigabe, erscheint auch er als Gateway, und in einem macvlan-/ipvlan-Netz ist das Gateway dein
Router. Abhilfe:
`network_mode: host` (wie in der VPS-Vorlage) oder im Docker-Daemon IPv6 mit ip6tables bzw.
`"userland-proxy": false`; danach `ALLOW_NETWORKS` bewusst setzen.

**NTS-Schlüsselaustausch (TCP 4460).** Das Ratelimit begrenzt, wie oft eine Adresse einen
Schlüsselaustausch bekommt, nicht wie viele Verbindungen sie gleichzeitig offen hält. Ist 4460
aus dem Internet erreichbar, begrenze die gleichzeitigen Verbindungen je Adresse zusätzlich in
der Firewall (z. B. nftables `ct count`) oder im Reverse Proxy, siehe
[NTS hinter einem Reverse Proxy](#nts-hinter-einem-reverse-proxy).

**Client-Log.** chronyd merkt sich je Adresse Zähler für Ratelimit und Client-Liste, begrenzt
durch `CLIENTLOGLIMIT` (Standard 2 MiB, etwa 16 000 Adressen). Ist der Speicher voll, ersetzt
chronyd die ältesten Einträge.

### GPS

| Variable | Default | Bedeutung |
|---|---|---|
| `GPS_ENABLE` | `false` | gpsd starten und Refclock in die chrony.conf schreiben |
| `GPS_DEVICE` | `/dev/ttyACM0` | Gerätepfad des Empfängers |
| `GPS_SPEED` | – | Feste Baudrate (nur bei seriellen Empfängern nötig) |
| `GPS_OFFSET` | `0.0` | Konstanter Zeitversatz in Sekunden (Kalibrierung) |
| `GPS_SELECT` | `auto` | Rolle in chrony: `auto`, `prefer` oder `noselect` |
| `GPS_REFID` | `GPS` | Name des Refclocks in `chronyc sources` |
| `GPS_SHM_UNIT` | `0` | SHM-Segment, über das gpsd die Zeit übergibt |
| `GPS_POLL` / `GPS_FILTER` | `3` / `3` | Poll-Intervall (2^n s) und Medianfilter |
| `GPS_DELAY` / `GPS_PRECISION` | `0.2` / `1e-1` | Angenommene Verzögerung und Auflösung (ohne PPS nur mit `GPS_BOUND_MODE=manual`) |
| `GPS_BOUND_MODE` | `measured` | Fehlerschranke ohne PPS: `measured` (aus der gemessenen Streuung) oder `manual`, siehe [GPS ohne PPS](#gps-ohne-pps-z-b-vk-162-rückfallebene-mit-ehrlicher-fehlerschranke) |
| `GNSS_GUARD` | `report` | Störungserkennung: `off`, `report` (nur melden) oder `lock` (GPS bei Störung automatisch abwählen), siehe [GNSS-Störungen](#gnss-störungen-gps-sperre-und-holdover-test-ab-15) |
| `GNSS_NOTIFY` | `stoerung` | Ab welcher Stufe GNSS-Befunde benachrichtigt werden: `stoerung`, `warnung` oder `hinweis` |
| `GPS_PPS_DEVICE` | – | PPS-Gerät, z. B. `/dev/pps0` |
| `GPS_PPS_POLL` | `3` | Poll-Intervall des PPS-Refclocks (2^n s) |
| `GPS_PPS_OPTIONS` | – | Zusätzliche Optionen für die PPS-Refclock-Zeile |
| `GPS_PPS_SHM` | `false` | PPS stattdessen über gpsd (SHM-Segment `GPS_PPS_SHM_UNIT`, Standard `1`) |
| `GPS_WAIT_SECONDS` | `10` | So lange auf das Gerät warten (USB taucht nach dem Boot verzögert auf) |
| `GPS_SHOW_POSITION` | `false` | Koordinaten im Dashboard anzeigen |
| `GPS_AUTOCAL` | `auto` | Automatische Kalibrierung: `auto` (Standard ab 1.5.2), `suggest` (vorschlagen) oder `off`, siehe [GPS automatisch kalibrieren](#gps-automatisch-kalibrieren) |
| `GPS_AUTOCAL_MAX_STEP_MS` | `5.0` | Größter automatischer Kalibrierschritt in ms (0,1–50) |
| `GPS_AUTOCAL_MIN_HOURS` | `6.0` | Mindest-Messdauer in Stunden, bevor vorgeschlagen oder geändert wird (0,5–168) |
| `GPS_REFCLOCK_OPTIONS` | – | Zusätzliche chrony-Refclock-Optionen |
| `GPS_OPTIONS` | – | Zusätzliche Argumente für gpsd (Wortliste, z. B. `-b` für nur lesen) |
| `GPSD_HOST` / `GPSD_PORT` | `127.0.0.1` / `2947` | Wo das Dashboard gpsd abfragt |

### PTP

PTP lohnt sich nur, wenn alle Voraussetzungen erfüllt sind – sonst ist NTP genauso gut:

| Voraussetzung | Warum |
|---|---|
| **Gute Referenz** – GPS **mit PPS** | PTP verteilt nur so genau, wie die Quelle ist. Mit Internet-NTP als Quelle verteilt man Millisekunden-Fehler auf Nanosekunden genau. |
| **NIC mit Hardware-Zeitstempeln** | z. B. Intel i210/i211/i225/i226, Raspberry Pi 5/CM4. Virtuelle NICs (virtio, Hyper-V, VMware) haben keine – in VMs nur Software-PTP. |
| **Host-Netzwerk** (`network_mode: host`) | PTP braucht Multicast und die echte Netzwerkkarte; über die Docker-Bridge geht es nicht. |
| **`NET_ADMIN`, `NET_RAW`** und `/dev/ptp0` | um Hardware-Zeitstempel einzuschalten und die PTP-Uhr der Karte zu lesen. |
| **Netzwerk** | Jeder einfache Switch kostet Mikrosekunden. Für Nanosekunden: PTP-fähige Switches (Transparent/Boundary Clock) oder direkte Verbindung. |
| **Clients, die PTP sprechen** | Linux (linuxptp), viele Audio-/Video- und Netzwerkgeräte. Windows nur eingeschränkt, macOS nicht – die bleiben bei NTP. |

**Keine Authentifizierung.** PTP (IEEE 1588 in dem Profil, das linuxptp hier nutzt) prüft nicht,
wer einen Takt ankündigt. Jedes Gerät im selben Netzsegment kann sich als besserer Grandmaster
ausgeben; Teilnehmer mit der Rolle „automatisch“ oder „Slave“ folgen ihm. Betreibe PTP deshalb
nur in einem Netz, dem du vertraust (eigenes VLAN, keine Gäste), und gib einem Server mit GPS die
Rolle **Grandmaster** (`PTP_MODE=master`): Dann folgt er keinem fremden Takt. Clients im selben
Segment schützt das nicht – das kann nur die Trennung des Netzes.

Die Seite **PTP** im Dashboard prüft das live: Host-Netzwerk, Interface, Hardware-Zeitstempel
(`ethtool -T`) und PTP-Uhr je Netzwerkkarte. Von Hand:

```bash
ethtool -T eth0   # "hardware-transmit"/"hardware-receive" und "PTP Hardware Clock: 0"
```

```bash
docker compose -f docker-compose.ptp.yml up -d
```

| Variable | Default | Bedeutung |
|---|---|---|
| `PTP_ENABLE` | `false` | ptp4l starten |
| `PTP_INTERFACE` | – | Interface, z. B. `eth0` (Pflicht, wenn aktiviert) |
| `PTP_MODE` | `auto` | `auto` (BMCA entscheidet), `master` (Grandmaster), `slave` |
| `PTP_PROFILE` | `default` | `default` (IEEE 1588), `aes67` (Audio über IP), `st2059` (SMPTE ST 2059-2, Broadcast) oder `gptp` (IEEE 802.1AS) – siehe unten |
| `PTP_DOMAIN` | `0` | PTP-Domain |
| `PTP_TRANSPORT` | `UDPv4` | `UDPv4`, `UDPv6` oder `L2` |
| `PTP_TIME_STAMPING` | `hardware` | `hardware` oder `software` |
| `PTP_DELAY_MECHANISM` | `E2E` | `E2E`, `P2P` oder `Auto` |
| `PTP_PRIORITY1` / `PTP_PRIORITY2` | `128` | BMCA-Priorität (kleiner = eher Grandmaster) |
| `PTP_CLOCK_CLASS` | `248` | Startwert der Uhrqualität; als Grandmaster setzt ntp-gui sie danach selbst (siehe unten) |
| `PTP_LOG_SYNC_INTERVAL` | `-3` | Sync-Intervall als 2^n s (−3 = 8 pro Sekunde) |
| `PTP_LOG_ANNOUNCE_INTERVAL` | `1` | Announce-Intervall als 2^n s |
| `PTP_ANNOUNCE_RECEIPT_TIMEOUT` | `3` | So viele Announce-Intervalle ohne Nachricht, bis der Grandmaster als weg gilt |
| `PTP_LOG_MIN_DELAY_REQ_INTERVAL` | `-3` | Delay-Request-Intervall als 2^n s |
| `PTP_SUMMARY_INTERVAL` | `4` | Wie oft ptp4l Kennzahlen ins Log schreibt (2^n s) |
| `PTP_ALARM_NS` | `0` | Alarm, wenn der Offset zum Master mindestens 60 s über diesem Wert (ns) liegt; `0` = aus (siehe [PTP-Ereignisse](#ptp-ereignisse-und-benachrichtigungen)). Wirkt ohne Neustart |
| `PHC2SYS_ENABLE` | `false` | Systemuhr und PTP-Hardwareuhr koppeln |
| `PHC2SYS_OPTIONS` | automatisch | Leer = passend zur Rolle: Grandmaster `-a -rr -m`, sonst `-a -r -m`. Der alte Standard `-a -r -m` (bis 1.1.0) gilt als Grandmaster ebenfalls als „automatisch“ und wird zu `-a -rr -m` (HINWEIS im Log). Andere eigene Optionen, mit denen phc2sys als Grandmaster die Systemuhr stellen würde, laufen wie angegeben, erzeugen aber eine WARNUNG im Log und im Dashboard |
| `PHC_REFCLOCK` | – | PTP-Uhr als chrony-Referenz, z. B. `/dev/ptp0` (PTP→NTP-Brücke). **Nur als PTP-Slave** (`PTP_MODE` `slave` oder `auto`), nicht mit `master`: Dort stellt phc2sys die PTP-Uhr nach der Systemuhr, chrony bekäme seine eigene Zeit zurück. ntp-gui lässt die Refclock-Zeile dann weg und schreibt eine WARNUNG ins Log |
| `PHC_REFCLOCK_OPTIONS` | `poll 0 dpoll -2 offset 0 stratum 1` | Optionen der PHC-Refclock-Zeile (Refclock-Optionen von chrony, z. B. `tai`, `local`, `offset -37`). Ein ungültiger Wert verhindert bei aktivem PHC-Refclock den Start (mit Meldung im Log), statt still auf den Standard zu fallen |
| `EXTRA_PTP4L_CONF` | – | Zusätzliche Zeilen im `[global]`-Abschnitt |
| `CUSTOM_PTP4L_CONF` | `/config/ptp4l.conf` | Pfad einer eigenen ptp4l.conf, die – falls vorhanden – die erzeugte ersetzt |
| `PTP_UTC_OFFSET` | `37` | Expertenwert, nur per Umgebung: TAI−UTC in Sekunden (0–100), den ein Grandmaster als `currentUtcOffset` ankündigt; weicht er von 37 ab, steht er auch als `utc_offset` in der ptp4l.conf. Erst nach einer neuen Schaltsekunde ändern |
| `PTP_HOLDOVER_SECONDS` | `900` | Expertenwert, nur per Umgebung: So lange (0–86400 s, `0` = kein Holdover) kündigt ein Grandmaster nach dem letzten stabilen GPS+PPS-Lock noch `clockClass 7` (Holdover) an |
| `PTP_TX_TIMESTAMP_TIMEOUT` | `10` | Expertenwert, nur per Umgebung: Wartezeit in ms (1–10000) auf den Sende-Zeitstempel der Karte (ptp4l `tx_timestamp_timeout`). Erhöhen, wenn ptp4l „timed out while polling for tx timestamp“ meldet |
| `PTP_UDS_ADDRESS` | `/var/run/ptp4l` | Expertenwert, nur per Umgebung: Management-Socket von ptp4l (`uds_address`; phc2sys bekommt ihn per `-z`, pmc per `-s`). Nur ein absoluter Pfad ohne Leer- und Sonderzeichen |

Ungültige Expertenwerte (außerhalb des Bereichs, kein gültiger Pfad) ersetzt ntp-gui durch den
Standard und schreibt eine WARNUNG ins Log.

Auch hier lässt sich alternativ eine eigene `/config/ptp4l.conf` mounten.

**Wer stellt welche Uhr?** Auf einem Rechner mit PTP gibt es zwei Uhren: die Systemuhr und
die PTP-Hardwareuhr (PHC) der Netzwerkkarte. `phc2sys` verbindet sie – die Richtung hängt
von der Rolle ab, und es darf immer nur **ein** Regler an der Systemuhr drehen:

| Rolle | phc2sys | chronyd | Zeitfluss |
|---|---|---|---|
| **Grandmaster** (`master`) | `-a -rr` | regelt weiter | GPS/NTP → chronyd → Systemuhr → phc2sys → PHC → ptp4l → PTP-Clients |
| **Slave** (`slave`, `auto`) | `-a -r` | läuft mit `-x` | PTP-Grandmaster → ptp4l → PHC → phc2sys → Systemuhr → chronyd → NTP-Clients |

In der Rolle `auto` behandelt ntp-gui den Container wie einen Slave. Das Dashboard warnt
deshalb, wenn `auto` mit Software-Zeitstempeln läuft oder phc2sys dabei die Systemuhr stellt:
Soll der Container GPS-/NTP-Zeit per PTP verteilen, `PTP_MODE=master` wählen.

**Grandmaster mit GPS:** chronyd stellt die Systemuhr nach GPS + PPS, `phc2sys -a -rr`
überträgt sie auf die Netzwerkkarte, ptp4l verteilt sie. Damit die Clients wissen, wie gut
diese Zeit ist, passt ntp-gui die Angaben im PTP-Announce laufend an den Zustand von chrony
an (`GRANDMASTER_SETTINGS_NP`): Mit stabilem GPS + PPS kündigt der Grandmaster
`clockClass 6` und `timeSource GPS` an. Nur mit NMEA (USB-GPS ohne PPS) meldet er zwar
`timeSource GPS`, bleibt aber bei `clockClass 248` mit grober `clockAccuracy`. Fällt
GPS + PPS weg, während chrony synchron bleibt, meldet er noch `PTP_HOLDOVER_SECONDS` lang
(Standard 900 s) `clockClass 7` (Holdover: die Uhr läuft mit der gelernten Frequenz weiter),
danach wieder 248. Hat chrony nur Internet-NTP als Quelle, kündigt er `timeSource NTP`
(`0x50`) mit `clockClass 248` an; ohne Synchronisation 248 und „interner Oszillator“. Ohne
eingeschaltetes phc2sys läuft die PHC frei – das Dashboard warnt dann.

#### PTP-Ereignisse und Benachrichtigungen

Mit eingeschaltetem PTP beobachtet ntp-gui ptp4l bei jedem Messpunkt und schreibt Ereignisse der Art
**PTP** (`ptp`) ins Protokoll – Benachrichtigungskanäle bekommen sie wie jede andere Art, „behoben“
inklusive. Ohne PTP gibt es weder diese Beobachtung noch Ereignisse.

- **Port synchron ↔ nicht synchron:** Wechselt der Port aus `SLAVE`/`MASTER` heraus (z. B. `LISTENING`,
  `FAULTY`) und bleibt mindestens 30 s (zwei Messpunkte) so, kommt eine Warnung „PTP nicht mehr synchron“;
  zurück eine Info „PTP wieder synchron“, die die Warnung schließt.
- **Grandmaster-Wechsel:** eine Info mit kurzer Kennung (`GM-3fa9c1`) – nie die Clock-ID, denn die wird aus
  der MAC-Adresse gebildet. Die Kennung ist ein HMAC mit einem lokalen Zufallsschlüssel: gleiche Uhr, gleiche
  Kennung, aber nicht zurückzurechnen. Steht die Rolle auf **Grandmaster** und gewinnt ein fremder Takt, ist
  es eine Warnung mit dessen `clockClass` und `priority1` – auch, wenn die Rolle erst umgestellt wird, während
  der fremde Takt schon gewinnt. Übernimmt dieser Server wieder, ist sie behoben; wird die Rolle auf Slave
  oder Automatisch gestellt, schließt sie still (ohne Benachrichtigung).
- **Offset-Alarm:** `PTP_ALARM_NS` (System → Einstellungen → PTP, erweitert; Standard aus) – Warnung, wenn
  |Offset zum Master| mindestens 60 s darüber liegt; „wieder im Rahmen“ nach zwei Messpunkten darunter.
- **Anlaufzeit:** Ein Neustart von ptp4l – Speichern einer Einstellung, zurückgespielte Sicherung, Neustart
  durch den Supervisor – ist kein Ausfall. Der Neustart-Koordinator merkt ihn sich; 150 s lang wird nichts
  bewertet. Die Frist läuft auf der monotonen Uhr, ein Stellen der Systemuhr (Gerät ohne Echtzeituhr) verkürzt
  sie nicht.
- **Flattern:** Wechselt der Port viermal in 10 Minuten, gibt es **eine** Warnung „PTP-Port flattert“ statt
  vieler Paare und erst nach 10 ruhigen Minuten den Abschluss.

Die Ereignisse erscheinen als Marker (P) in den Diagrammen der PTP-Seite (und der Zeitleiste). `/metrics`
zählt bestätigte Grandmaster-Wechsel seit dem Start in `ntpgui_ptp_gm_changes_total` – ohne Labels.

**Profile:**

| Profil | Wofür | Was es setzt |
|---|---|---|
| `default` | IEEE 1588 Standard, Labor, Linux-Clients | nichts |
| `aes67` | Audio über IP: AES67, Ravenna, **Dante nur im AES67-Modus** | UDPv4, E2E, Sync 2^−3 s, Announce 2^1 s, Timeout 3, DSCP 46 |
| `st2059` | Broadcast: SMPTE ST 2059-2 (Grundlage von ST 2110) | Domain 127, UDPv4, E2E, Sync 2^−3 s, Delay-Request 2^−3 s, Announce 2^−2 s, Timeout 3, Priority 128/128 |
| `gptp` | IEEE 802.1AS (AVB/TSN, Automotive) | Layer 2, P2P, Priorität 248, Announce 2^0 s und weitere Werte aus linuxptp `gPTP.cfg` |

Ein Profil setzt nur Felder, die noch auf ihrem Standard stehen – was du ausdrücklich
änderst, gewinnt. Der wirksame Wert gilt überall: Mit `gptp` nutzt ptp4l Layer 2, auch wenn
`PTP_TRANSPORT` auf dem Standard `UDPv4` steht – die PTP-Seite zeigt dann `L2`, und die
Hardware-Prüfung verlangt `NET_RAW`.

`st2059` ist eine **Voreinstellung nach den Standardwerten des Profils SMPTE ST 2059-2, keine
SMPTE-Zertifizierung**: linuxptp sendet die Metadaten-Nachrichten des Profils (SM-TLV) nicht, und
DSCP schreibt das Profil nicht vor (wer EF/46 möchte: `EXTRA_PTP4L_CONF="dscp_event 46\ndscp_general 46"`).
Die Felder bleiben einzeln überschreibbar (z. B. `PTP_DOMAIN=10`, `PTP_LOG_SYNC_INTERVAL=-4`). Liegt
ein Wert außerhalb der Bereiche des Profils (Domain 0–127, Announce −3…1, Sync −7…−1,
Delay-Request Sync…Sync+5, Timeout 2–10, Transport UDP, Laufzeitmessung E2E), läuft ptp4l trotzdem; die
PTP-Seite meldet die Abweichung, und in `ptp4l.conf` steht ein `# HINWEIS`. Weil ein Profil nur
Felder auf ihrem Standard ersetzt, wird Domain `0` mit `st2059` zu `127` und Announce-Intervall `1`
(der allgemeine Standard, in ST 2059-2 zulässig) zu `−2` – wer Domain 0 oder Announce 1 braucht,
nimmt das Profil `default` mit eigenen Werten. pmc, phc2sys und die PTP-Seite nutzen die wirksame
Domain.

**PTP → NTP-Brücke:** Läuft der Container als PTP-Slave, kann chrony die PTP-Hardwareuhr
direkt als Referenz benutzen und die Zeit als ganz normaler NTP-Server ins LAN geben:

```yaml
environment:
  PTP_ENABLE: "true"
  PTP_INTERFACE: "eth0"
  PTP_MODE: "slave"
  PHC_REFCLOCK: "/dev/ptp0"       # chrony: refclock PHC /dev/ptp0
  PHC2SYS_ENABLE: "true"
```

In dieser Kombination stellt **phc2sys** die Systemuhr (`-a -r`), und chronyd läuft
automatisch mit `-x` – zwei Regler auf derselben Uhr würden sich sonst gegenseitig die
Frequenzkorrekturen überschreiben. chronyd bleibt dabei voller NTP-Server; der
PHC-Refclock dient ihm als Referenz für Stratum und Statistik.

### Web

| Variable | Default | Bedeutung |
|---|---|---|
| `WEB_PORT` / `WEB_BIND` | `8080` / `0.0.0.0` | Adresse des Dashboards. IPv6 geht auch: `::` nimmt IPv4 und IPv6 an; mit `::1` oder einer anderen einzelnen Adresse erreicht der Docker-Healthcheck (fragt `127.0.0.1`) das Dashboard nicht. |
| `WEB_TITLE` | `NTP / PTP Time Server` | Überschrift |
| `WEB_USER` / `WEB_PASSWORD` | – | HTTP Basic Auth (alternativ Passwort im Dashboard setzen). Nur `WEB_PASSWORD` ⇒ Benutzer `admin`; nur `WEB_USER` ⇒ Dashboard gesperrt, bis auch das Passwort gesetzt ist. Siehe [Anmeldung und Zugang](#anmeldung-und-zugang) |
| `WEB_PASSWORD_FILE` | – | Passwort aus einer Datei statt aus der Umgebung (z. B. Docker Secret `/run/secrets/…`); hat Vorrang vor `WEB_PASSWORD`. Unlesbar oder leer ⇒ Dashboard gesperrt. Im Container gilt ein geänderter Inhalt nach spätestens etwa 30 s (ohne Neustart, im Log „Passwortdatei geändert“) – aber nur, wenn die Datei überschrieben wird (`… > datei`). Wird sie ersetzt (`mv`, `sed -i`, viele Editoren), sieht ein als Datei eingehängtes Secret weiter den alten Inhalt; dann den Container neu erstellen (`docker compose up -d --force-recreate`) |
| `WEB_REQUIRE_AUTH` | `false` | `true` = ohne Zugang (Passwort) bleibt das Dashboard gesperrt: Nur `/healthz`, `/readyz` und eine Einrichtungs-Meldung antworten. Für Server, die aus dem Internet erreichbar sind (VPS) |
| `WEB_ALLOWED_HOSTS` | – | Weitere Namen, unter denen das Dashboard **ohne Passwort** antworten darf, kommagetrennt; `*.example.org` für alle Unternamen, `*` schaltet die Prüfung ab. Gilt zusätzlich zu „Erlaubte Namen“ im Dashboard (Einstellungen → Dashboard & Zugang). Siehe [Schutz vor DNS-Rebinding](#schutz-vor-dns-rebinding) |
| `WEB_READONLY` | `false` | Einstellungen im Dashboard sperren |
| `WEB_MAX_CONNECTIONS` | `200` | Höchstzahl gleichzeitig offener Verbindungen zum Dashboard (mindestens 8). Weitere Verbindungen schließt der Server sofort, statt für jede einen Thread zu starten. Eine einzelne Adresse (IPv6: ein /64-Netz) darf höchstens ein Achtel davon belegen (mindestens 8); Verbindungen von der eigenen Maschine (Healthcheck) und von eingetragenen vertrauenswürdigen Proxys sind davon ausgenommen und haben einige Plätze für sich. Ist mehr als ¾ belegt, schließt der Server Verbindungen ohne Anfrage schon nach 10 s. Jede Verbindung braucht einen Thread: Setzt du für den Container ein `pids-limit`, muss es deutlich über `WEB_MAX_CONNECTIONS` + 64 liegen – sonst senkt der Server die Grenze beim Start selbst (Hinweis im Log). Auf einem VPS zusätzlich im Reverse Proxy die Verbindungen je Adresse begrenzen |
| `WEB_REFRESH_SECONDS` | `5` | Aktualisierungsintervall im Browser |
| `HISTORY_INTERVAL` | `10` | Messintervall des Verlaufs in Sekunden |
| `HISTORY_DAYS` | `30` | So viele Tage hält der Verlauf (SQLite, `ntp-gui.db`; 1–3650). Neue Punkte werden gesammelt und alle 5 Minuten sowie beim Stoppen geschrieben – das schont SD-Karten |
| `HISTORY_SIZE` | – | Nur wenn gesetzt: harte Obergrenze an Messpunkten (wie bis 1.2, z. B. `8640` = 24 h bei 10 s) |
| `WEB_ACCESS_LOG` | `false` | Zugriffe protokollieren |
| `METRICS_GROUP_NAMES` | `false` | `true` = Namen der Client-Gruppen zusätzlich als Label `group` in `/metrics`; Standard nur die Kennung (`group_id`, z. B. `g3`), weil Gruppennamen oft Räume oder Orte beschreiben. Auch im Dashboard (Einstellungen → Dashboard & Zugang, erweitert) |
| `READY_MAX_ERROR_MS` | `100` | Fehlergrenze für [`/readyz`](#bereitschaft-readyz) in Millisekunden (0,001–10000); auch im Dashboard (Einstellungen → Dashboard & Zugang, erweitert) |
| `NOTIFY_DASHBOARD_URL` | – | Adresse des Dashboards für Links in [Benachrichtigungen](#benachrichtigungen) (nur `http`/`https`, ohne Benutzer/Passwort) |
| `NOTIFY_LAN_ADDRESSES` | `false` | Private LAN-Adresse eines Geräts zusätzlich zu seinem Namen in Benachrichtigungen |
| `TRUSTED_PROXIES` | – (niemandem trauen) | Adressen deiner Reverse Proxys, siehe [HTTPS fürs Dashboard](#https-fürs-dashboard) |
| `TEMP_SENSOR` | `auto` | Temperatursensor für die Seite [Uhrqualität](#uhrqualität-temperatur-schaltsekunden-vollbild-uhr) (`auto`, `off` oder Kennung aus dem Hardware-Check) |
| `FEDERATION_TITLE` | `false` | `true` = `GET /api/v1/summary` (Kurzzustand für eigene andere Instanzen) nennt auch den Titel des Dashboards; bei eingeschaltetem MQTT steht er dann auch retained in `<präfix>/state` |
| `CLOCK_PUBLIC` | `false` | `true` = `/clock` und `/api/v1/time` ohne Anmeldung und über jeden Host-Namen (nur Zeit und Status; alle anderen Seiten bleiben gegen DNS-Rebinding geprüft). Nicht einschalten, wenn das Dashboard aus dem Internet erreichbar ist |
| `BACKUP_BEFORE_UPDATE` | `true` | Beim ersten Start einer anderen Version `settings.json` und `ntp-gui.db` vorher nach `sicherungen/vor-update-…` kopieren (die letzten 3 bleiben), siehe [Sichern und wiederherstellen](#sichern-und-wiederherstellen) |
| `UPDATE_CHECK` | `false` | Einmal am Tag bei GitHub nach einer neuen Version fragen, siehe [Update-Hinweis](#update-hinweis-opt-in) |
| `OUTBOUND_TARGETS` | `lan` | Erlaubte Ziele für Benachrichtigungen, Zeitwächter-Ping, MQTT, eigene Instanzen und den DNS-Weiterleiter: `lan` (öffentliche und private Adressen, kein Loopback), `loopback` (zusätzlich der Rechner selbst), `public` (nur öffentliche Adressen, für einen VPS). Link-local und Metadaten-Dienste sind immer gesperrt, siehe [Benachrichtigungen](#benachrichtigungen) |

Nur per Umgebung (sie betreffen den Start selbst oder sind Expertenwerte): `WEB_PORT`,
`WEB_BIND`, `WEB_READONLY`, `WEB_USER`/`WEB_PASSWORD`/`WEB_PASSWORD_FILE`, `WEB_REQUIRE_AUTH`, `WEB_ALLOWED_HOSTS`, `WEB_ACCESS_LOG`, `WEB_MAX_CONNECTIONS`, `OUTBOUND_TARGETS`, `HISTORY_SIZE`, `BACKUP_BEFORE_UPDATE`,
`HISTORY_DAYS`, `NTPGUI_LOGTEE`, `NTPGUI_REPLAY`/`NTPGUI_REPLAY_SPEED`,
`DISABLE_CLOCK_CONTROL`, `EXTRA_CHRONY_CONF`, `EXTRA_PTP4L_CONF`, `CHRONY_LOG`,
`CLIENTLOGLIMIT`, `MAXUPDATESKEW`, `CUSTOM_CHRONY_CONF`, `CUSTOM_PTP4L_CONF`, `GPS_OPTIONS`,
`GPS_SHM_UNIT`, `GPS_PPS_SHM_UNIT`, `GPS_WAIT_SECONDS`, `GPSD_HOST`/`GPSD_PORT`,
`PHC_REFCLOCK_OPTIONS`, `PTP_UTC_OFFSET`, `PTP_HOLDOVER_SECONDS`, `PTP_TX_TIMESTAMP_TIMEOUT`,
`PTP_UDS_ADDRESS`. Expertenwerte, die in `chrony.conf` landen (`GPS_SHM_UNIT`, `GPS_PPS_SHM_UNIT`,
`MAXUPDATESKEW`, `CLIENTLOGLIMIT`, `CHRONY_LOG`, `PHC_REFCLOCK_OPTIONS`), werden geprüft; ein ungültiger
Wert fällt mit Warnung im Start-Log auf den Standard zurück – außer `PHC_REFCLOCK_OPTIONS`: Ohne `tai` oder
`offset` wäre die übernommene Zeit falsch, deshalb startet ntp-gui dann mit klarer Meldung nicht. Nur `EXTRA_CHRONY_CONF` bleibt bewusst frei.

### Clients, Diagnose und Entwicklung

| Variable | Default | Bedeutung |
|---|---|---|
| `CLIENTMON` | `true` | Uhren der Clients passiv messen, siehe [Wie genau gehen meine Clients?](#wie-genau-gehen-meine-clients) |
| `CLIENTS_ALARM_MS` | `0` | Ereignis, wenn eine Client-Uhr mehr als so viele Millisekunden abweicht (0 = aus), siehe [Ein Gerät im Detail](#ein-gerät-im-detail) |
| `CLIENTS_RDNS` | `false` | Namen der Clients per Reverse-DNS nachschlagen – nur private Adressen, nur wenn kein beteiligter DNS-Server öffentlich ist, nie über DoT/DoH |
| `CLIENTS_NEW_DEVICE_ALARM` | `false` | Ereignis „Neues Gerät fragt nach der Zeit“ (nach 24 h Lernzeit, höchstens 5/h), siehe [Clients 3](#clients-3-uhrgüte-gruppen-regeln-gerätepass-ab-15) |
| `ENFORCE_HOSTNAMES` | – | Weitere Zeitserver-Namen für die Anleitungen unter [Zeitserver erzwingen](#zeitserver-erzwingen), kommagetrennt (nur DNS-Namen, höchstens 50) |
| `NTPGUI_LOGTEE` | `1` | `0` schaltet die Log-Kopie für die Seite **Diagnose** ab |
| `NTPGUI_REPLAY` | – | Nur für Entwicklung/Demo: Aufzeichnung (`.jsonl`) statt echter Dienste abspielen |
| `NTPGUI_REPLAY_SPEED` | `1` | Tempo der Wiedergabe |

Der Healthcheck (Dockerfile und alle Compose-Dateien) liest `WEB_PORT` selbst; bei einem
anderen Port musst du ihn nicht anpassen.

### Anmeldung und Zugang

**Im eigenen LAN** darf das Dashboard ohne Passwort laufen – das ist der Auslieferungszustand. Dann kann
aber jedes Gerät im Netz alles ändern, ein eigenes Passwort setzen und API-Schlüssel anlegen. Lauscht
das Dashboard dabei auf allen Adressen (`WEB_BIND` `0.0.0.0` oder `::`), warnt das Start-Log deutlich.

**Auf einem VPS** oder überall, wo Fremde Port 8080 erreichen könnten, setz
`WEB_REQUIRE_AUTH=true` und einen Zugang:

```yaml
    environment:
      WEB_REQUIRE_AUTH: "true"
      WEB_USER: "admin"
      WEB_PASSWORD_FILE: /run/secrets/ntp_gui_password   # oder WEB_PASSWORD: "…"
    secrets: [ntp_gui_password]
secrets:
  ntp_gui_password:
    file: ./ntp-gui-passwort.txt
```

Ohne Zugang antwortet das Dashboard dann nur mit einer Einrichtungs-Meldung (`503`), auch API-Schlüssel
wirken nicht; `/healthz` bleibt für den Docker-Healthcheck offen. Unvollständige Angaben gelten nie als
„offen“: Nur `WEB_USER` ohne Passwort oder eine unlesbare `WEB_PASSWORD_FILE` sperren das Dashboard
ebenso (ein im Dashboard gesetztes Passwort gilt dann weiter). Nur `WEB_PASSWORD` ohne `WEB_USER` heißt:
Benutzer `admin`, und es gilt vor einem im Dashboard gesetzten Passwort – das Start-Log und die
Einstellungsseite weisen darauf hin, wenn dort zusätzlich eines gespeichert ist. Ein Passwort aus
der Umgebung unter 12 Zeichen, ein bekannter Beispielwert (`bitte-aendern`) oder eines gleich dem
Benutzernamen wird beim Start und in der Übersicht als schwach gemeldet. Mit `WEB_REQUIRE_AUTH=true`
gilt es als nicht gesetzt, wie unvollständige Angaben: Das Dashboard bleibt gesperrt, außer im
Dashboard ist ein eigenes Passwort gesetzt (das Dashboard lehnt solche Passwörter ohnehin ab).

- **Bremse gegen Passwort-Raten:** Nach 5 Fehlversuchen von einer Adresse (IPv6: je /64) muss diese
  warten – 2 s, 4 s, 8 s … bis 15 min; in der Zeit antwortet der Server mit `429` und `Retry-After`,
  ohne das Passwort zu prüfen. Laufende Prüfungen zählen dabei mit: Auch viele gleichzeitige Anfragen
  einer Adresse bekommen zusammen nicht mehr als 5 Prüfungen. Derselbe falsche Anmeldekopf (z. B. ein
  offener Tab mit dem alten Passwort, der regelmäßig nachfragt) zählt nur einmal; der Platzhalter nach
  dem Abmelden zählt gar nicht. Häufen sich Fehlversuche aus vielen Quellen (mehr als 30 je Minute),
  werden neue Anmeldungen 1 min lang gebremst; ausgenommen sind Adressen, von denen in den letzten
  30 Tagen eine Anmeldung gelang (übersteht Neustarts; gespeichert nur als HMAC-Wert, ohne Adresse),
  und bereits angemeldete Browser. Höchstens zwei Passwortprüfungen laufen gleichzeitig. Hinter einem
  Reverse Proxy zählt die echte Adresse nur, wenn der Proxy in `TRUSTED_PROXIES` steht – sonst zählen
  alle Zugriffe über ihn zusammen.
- **Grenze der Gesamtbremse:** Wer über viele Adressen (etwa ein ganzes IPv6-Netz) dauerhaft Fehlversuche
  schickt, kann die Gesamtbremse immer wieder auslösen. Wer sich dann von einer neuen Adresse anmeldet
  (Mobilfunk, neues Gerät), bekommt `429`, solange das anhält. Auf einem VPS also das Dashboard nicht
  offen ins Internet stellen: Reverse Proxy mit eigener Zugangsbeschränkung (Allowlist, VPN, Client-
  Zertifikat) oder fail2ban auf die Log-Zeile unten – das sperrt die Absender, bevor sie ntp-gui erreichen.
- **Protokoll:** Jeder gezählte Fehlversuch steht mit Absenderadresse im Container-Log
  (`[web] Anmeldung fehlgeschlagen von …`) – darauf kann z. B. fail2ban am Host oder am Reverse Proxy
  aufsetzen. Ins Ereignisprotokoll (Art „Zugang“) kommt höchstens eine Zusammenfassung je Minute, ohne
  Adresse; ebenso jede Änderung oder Entfernung des Zugangs.
- **Passwort ändern oder entfernen** verlangt im Dashboard das bisherige Passwort. Mit
  `WEB_REQUIRE_AUTH=true` lässt sich der Zugang ändern, aber nicht entfernen.
- **Schlüssel aus der Zeit ohne Passwort:** Wer im offenen Modus API-Schlüssel anlegt, markiert sie.
  Beim Update auf 1.9 gilt das für alle vorhandenen Schlüssel, wenn bis dahin kein Zugang eingerichtet
  war. Setzt du danach ein Passwort, zeigt das Dashboard sie unter „API-Schlüssel“ mit „ohne Passwort
  angelegt“ – behalte nur, was du selbst angelegt hast, und widerrufe den Rest.
- **Abmelden:** Knopf unten auf der Seite bzw. in Einstellungen → Dashboard & Zugang. Basic-Auth kennt
  kein Abmelden: Das Abmelden wirkt nur im Browser, der dazu gebracht wird, die Angaben zu vergessen.
  Klappt das in einem Browser nicht, alle Fenster schließen. Benutzer und Passwort bleiben gültig, bis du
  das Passwort änderst – wer befürchtet, dass es mitgelesen wurde, ändert es.
- **Speicherung:** Ein im Dashboard gesetztes Passwort liegt als PBKDF2-SHA256-Hash mit 600 000 Runden
  in `settings.json`; ältere Hashes (200 000 Runden) werden bei der nächsten Anmeldung umgestellt.
  Ein Lese-Schlüssel sieht den Benutzernamen nicht.
- **HTTPS:** Kommt eine Anfrage über einen eingetragenen Reverse Proxy per HTTPS an, sendet ntp-gui
  `Strict-Transport-Security`. Ohne HTTPS geht das Passwort bei jedem Aufruf lesbar durchs Netz –
  aus dem Internet also nur mit Proxy, siehe nächster Abschnitt.

### HTTPS fürs Dashboard

ntp-gui spricht selbst nur HTTP – mit Absicht: Ein Reverse Proxy kann TLS besser, und in vielen Heimnetzen läuft schon einer. Ohne HTTPS gehen Passwort und API-Schlüssel lesbar durchs Netz. Darum zeigt die Übersicht einen Hinweis, sobald sie per HTTP aus dem Netz ankommen.

Am schnellsten geht es mit Caddy als eigenem Stack neben ntp-gui. Das fertige Compose-Beispiel und alle Schritte stehen in [docs/integrationen/https.md](docs/integrationen/https.md#variante-a-caddy-als-eigener-stack-fertiges-beispiel); die Compose-Vorlagen von ntp-gui enthalten bewusst keinen Caddy-Container:

1. Bei ntp-gui `WEB_BIND=127.0.0.1` und `TRUSTED_PROXIES=127.0.0.1/32,::1/128` setzen (in `docker-compose.all-in-one.yml` der Block **[OPTION Reverse Proxy auf diesem Rechner]**).
2. Caddy aus dem Beispiel in einem eigenen Ordner anlegen, `zeitserver.lan` durch deinen Namen oder die feste IP-Adresse ersetzen und dort `docker compose up -d` ausführen. Das Dashboard ist dann unter `https://zeitserver.lan` erreichbar.
3. Damit der Browser nicht warnt, Caddys Root-Zertifikat einmal auf deinen Geräten als vertrauenswürdig eintragen. Herausholen kannst du es im Caddy-Ordner mit `docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .`

Nginx Proxy Manager, Zoraxy und Traefik gehen genauso. Die Anleitung dazu steht in [docs/integrationen/https.md](docs/integrationen/https.md). Läuft der Reverse Proxy auf einem anderen Gerät, ist nur die Strecke Browser → Proxy verschlüsselt; ntp-gui weist darauf hin. Am sichersten läuft der Proxy auf demselben Host (Caddy-Beispiel, `WEB_BIND=127.0.0.1`).

**Der HTTPS-Hinweis nennt Ursache und Absender (ab 1.5.1):** „Dashboard über unverschlüsseltes HTTP mit Anmeldung“ sagt, wer ungeschützt kam (Adresse, Passwort oder API-Schlüssel, „zuletzt vor 3 h“, bis zu drei Absender) und warum: „direkt per HTTP“ (Lesezeichen auf `http://…:8080`, Home Assistant, Widget, Skript), „über den eingetragenen Proxy, aber der Browser sprach mit ihm nur HTTP“ oder „über eine Gegenstelle mit Proxy-Köpfen, die nicht in `TRUSTED_PROXIES` steht“. Schickt ein eingetragener Proxy keinen Proto-Kopf (nur `X-Forwarded-For` oder `X-Real-IP`, `Forwarded` ohne `proto=`), ist unbekannt, ob der Browser HTTPS sprach – dafür gibt es den Info-Hinweis „Eingetragener Proxy meldet nicht, ob HTTPS benutzt wurde“ mit den Köpfen, die der Proxy tatsächlich schickt, und einer Anleitung je Proxy. Ein Hinweis verschwindet 1 Stunde nach dem letzten ungeschützten Zugriff, wenn danach nur geschützte kommen, sonst nach 24 Stunden; Speichern von `TRUSTED_PROXIES` setzt ihn sofort zurück.

**Proxy per Klick eintragen (ab 1.5.4):** Kommen Proxy-Köpfe von einer Adresse, die nicht in `TRUSTED_PROXIES` steht, nennt der Hinweis „Reverse Proxy erkannt, aber nicht eingetragen“ diese Adresse und bietet „Als vertrauenswürdigen Proxy eintragen (…/32 bzw. /128)“ an – genau die beobachtete Adresse, nie ein Netz, nur mit Admin-Recht und Rückfrage. Einträge breiter als /24 (IPv4) bzw. /64 (IPv6) werden gewarnt.

| Variable | Standard | Bedeutung |
|---|---|---|
| `TRUSTED_PROXIES` | – (niemandem trauen) | Adressen deiner Reverse Proxys, z. B. `127.0.0.1/32,::1/128` für einen Proxy auf demselben Host. Nur von ihnen glaubt ntp-gui `X-Forwarded-For`/`-Proto` bzw. `Forwarded` (echte Client-Adresse im Zugriffsprotokoll, HTTPS-Hinweis). „all“ und `/0` sind nicht erlaubt. |

### Navigation und Tastenkürzel

Sieben Bereiche: Übersicht · Zeitquellen · GPS · Clients · Uhr & Hardware (Reiter Uhrqualität,
Hardware, PTP) · System (Reiter Diagnose, Benachrichtigungen, Einstellungen, Einrichtung) · Hilfe. Auf dem Handy
sitzen Übersicht, Quellen, GPS und Clients in einer Leiste unten, der Rest unter „Mehr“. Alte
Lesezeichen aus 1.5 und früher leiten automatisch auf die neue Adresse weiter.

Die **Hilfe** beginnt mit einem Inhaltsverzeichnis; jedes Thema hat eine eigene Unterseite (`#/hilfe/gps`,
`#/hilfe/betrieb`) mit Verweisen auf das vorige und nächste Thema, jeder Eintrag eine feste Adresse zum Teilen
(`#/hilfe/gps/pps`). Dorthin führen „Mehr in der Hilfe →“ in jedem ⓘ und der Verweis unter den Seiten (außer den
Einstellungen – dort über das ⓘ jedes Felds). Die Suche durchsucht alle Themen, „Zurück“ im Browser geht den Weg
zurück, und alte Links wie `#/hilfe?t=pps` zeigen weiter den Eintrag – auch wenn er inzwischen unter einem anderen
Thema steht. Das Thema **Betrieb und Überwachung** fasst Zeitwächter-Ping, MQTT, Bereitschaft (`/readyz`) und die
Betriebsmetriken in `/metrics` zusammen und verweist auf die Fehlersuche unter Clients.

Mit der Tastatur: `g o` Übersicht, `g s` Zeitquellen, `g g` GPS, `g c` Clients, `g u` Uhr & Hardware,
`g y` System, `/` Suche der Seite, `?` Übersicht der Kürzel. In Eingabefeldern sind die Kürzel aus.

### Sprache / Language

Das Dashboard gibt es auf Deutsch und – als Beta – auf Englisch. Die Sprache wählst du mit dem Knopf „DE/EN“ oben rechts oder unter Einstellungen → Dashboard & Zugang. Sie gilt nur in deinem Browser; ohne Wahl gilt Deutsch, Englisch nur, wenn du es ausdrücklich wählst („English (Beta)“). Übersetzt sind bisher Navigation, Kopfzeile, das Statusband der Übersicht und die Abschnitte der Einstellungen; die ⓘ-Erklärungen sind vorerst deutsch. Wie du beim Übersetzen hilfst, steht in [CONTRIBUTING.md](CONTRIBUTING.md#übersetzen).

#### Schutz vor DNS-Rebinding

Ohne Passwort könnte sonst jede Webseite, die du im Browser öffnest, ihren eigenen Namen kurz
auf die LAN-Adresse von ntp-gui zeigen lassen und dann Log, Status und GPS-Position lesen
(„DNS-Rebinding“). Darum beantwortet ntp-gui **ohne Passwort** nur Anfragen an:

- IP-Adressen (`http://192.168.1.10:8080`), `localhost` und `*.localhost`,
- den eigenen Hostnamen des Containers und einteilige Namen (`http://raspberrypi:8080`) –
  solche Namen kann kein öffentliches DNS liefern,
- lokale Endungen: `*.local`, `*.lan`, `*.home.arpa`, `*.internal`, `*.home`, `*.corp`,
  `*.localdomain`, `*.intranet`, `*.private`, `*.speedport.ip`,
- den NTS-Namen (`NTS_SERVER_NAME`),
- die **erlaubten Namen**: Einstellungen → Dashboard & Zugang → **Erlaubte Namen** und
  `WEB_ALLOWED_HOSTS` (beide gelten zusammen).

Jeder andere Name bekommt `403` mit einer Erklärung; im Log steht er einmal (bereinigt).
**`*.fritz.box` ist absichtlich nicht dabei:** `.box` ist eine echte, öffentlich vergebene
Endung. Öffnest du das Dashboard als `ntp.fritz.box`, trage `*.fritz.box` unter „Erlaubte
Namen“ (oder in `WEB_ALLOWED_HOSTS`) ein oder setze ein Passwort. Mit Passwort oder
API-Schlüssel gilt jeder Name – die Anmeldung schützt dann. `/healthz` antwortet immer.

**Erlaubte Namen im Dashboard (ab 1.5.1):** ein Name pro Zeile, `*.example.org` erlaubt alle
Unternamen (und `example.org` selbst). Die Prüfung ist streng: keine IP-Adressen (die gehen
ohnehin), keine Ports, keine ganzen Endungen (`*.com`, `*.co.uk`), keine Wildcards auf DynDNS-
und Hosting-Domains (`*.duckdns.org`, `*.myfritz.net`, `*.github.io` – dort trägst du nur deinen
eigenen Namen ein, z. B. `meinzeit.duckdns.org`) und nicht `*` allein – den Schutz ganz
abschalten geht nur bewusst mit `WEB_ALLOWED_HOSTS=*` in der Compose-Datei. Namen aus
`WEB_ALLOWED_HOSTS` stehen unter dem Feld (nur lesend). Wirkt ohne Neustart, nur mit
Admin-Recht änderbar und Teil von Sichern/Wiederherstellen. Bist du schon ausgesperrt: das
Dashboard über die IP-Adresse öffnen und den Namen dort eintragen.

**Vollbild-Uhr über jeden Namen (ab 1.5.1):** Ist „Vollbild-Uhr ohne Anmeldung“
(`CLOCK_PUBLIC`) an, antworten `/clock`, ihre statischen Dateien und `/api/v1/time` über
**jeden** Namen, auch über einen eigenen DNS-Namen ohne Eintrag. Das ist gefahrlos, weil
darin nur steht, was ohnehin öffentlich ist: Uhrzeit, Ampel, Genauigkeit und die Art der
Quelle (GPS, NTP …). Den Namen der Quelle gibt es ohne Anmeldung nur über einen erlaubten
Namen. Alle anderen Seiten und die übrige API bleiben geprüft.

### DNS für ntp-gui

| Variable | Default | Bedeutung |
|---|---|---|
| `DNS_MODE` | `system` | `system` (wie bisher), `servers` (klassisches DNS an feste IPs), `dot` (DNS-over-TLS), `doh` (DNS-over-HTTPS), siehe [DNS für ntp-gui](#dns-für-ntp-gui-gegen-schleifen-durch-dns-umschreibung) |
| `DNS_SERVERS` | – | Modus `servers`: IP-Adressen (optional `:port`), leerzeichen- oder kommagetrennt; keine Namen, kein Loopback auf Port 53 |
| `DNS_DOT` | – | Modus `dot`: Servernamen (optional `:port`, Standard 853) |
| `DNS_DOH` | – | Modus `doh`: `https://`-Adressen, ohne Benutzer/Passwort |
| `DNS_PIN` | – | Feste Adressen für DoT/DoH-Namen (`name=IP`), nötig bei `dns: 127.0.0.1` |
| `DNS_FALLBACK` | `true` | Antwortet keiner der eigenen Server, den ursprünglichen DNS des Containers fragen |

### Was im Container unter welchem Benutzer läuft

| Prozess | Benutzer | Rechte |
|---|---|---|
| Supervisor (`entrypoint.sh`) | root | startet und überwacht die Dienste, erzeugt die Konfiguration |
| `chronyd` | `_chrony` | legt die Rechte nach dem Start selbst ab, behält nur `SYS_TIME` (und `NET_BIND_SERVICE` für den NTP-Port) |
| `gpsd` | `gpsd` | legt die Rechte nach dem Öffnen des Geräts selbst ab |
| `ptp4l` / `phc2sys` | root | brauchen `NET_ADMIN`/`SYS_TIME` für Hardware-Zeitstempel und die PTP-Uhr |
| Dashboard (`python3 server.py`) | `ntpgui` (ab 1.9) | keine Capabilities außer `NET_RAW` für die Client-Messung (sofern der Container sie hat) und `NET_BIND_SERVICE` nur bei `WEB_PORT` unter 1024; `no-new-privs` |
| DNS-Weiterleiter (`dnsfwd.py`) | `ntpgui` (ab 1.9) | nur `NET_BIND_SERVICE` für Port 53 |

Das Dashboard schreibt nur in sein Datenverzeichnis `/var/lib/chrony/ntp-gui` (Einstellungen, die
Datenbank `ntp-gui.db` mit Verlauf, Ereignissen, Client-Messwerten und API-Schlüssel-Hashes,
`autocal.json`, `instance-id`) und nach `/run/ntp-gui/web` (Aufzeichnungen, Anforderungen an den
Supervisor). `/run/ntp-gui` selbst (Log, Zustand der Dienste) gehört dem Supervisor. Neustarts der
Zeitdienste fordert das Dashboard nur über zwei feste Dateien an (`reload.request` für alle Dienste,
`reload-chronyd.request` nur für chronyd); was dann geschieht, entscheidet der Supervisor. Den
Kommando-Socket von chronyd erreicht das Dashboard über die Gruppe `_chrony`; die Kopie des
NTS-Schlüssels kann es nicht lesen. Es führt keine Shell-Kommandos aus (alle Aufrufe nutzen feste
Argumentlisten) und prüft jeden Wert gegen eine Positivliste, bevor er in eine Konfigurationsdatei
gelangt. Das Image enthält keine SUID-Programme.

Beim ersten Start nach dem Update übergibt der Supervisor das Datenverzeichnis an den Benutzer
`ntpgui` (UID/GID 990); das steht einmal im Container-Log. Fehlt dem Container `SETUID`/`SETGID`
(oder läuft er nicht als root), laufen Dashboard und Weiterleiter wie bis 1.8 als root – mit
deutlicher Warnung im Log.

**Container-Härtung.** Alle Compose-Vorlagen setzen `no-new-privileges`, entfernen alle
Capabilities und geben nur die nötigen zurück, begrenzen Prozesse, Speicher und Log:

| Capability | wofür |
|---|---|
| `SYS_TIME` | chronyd stellt die Uhr (ohne: `-x`, nur Ausliefern) |
| `SETUID`, `SETGID` | Rechte abgeben (chronyd, gpsd, Dashboard) |
| `CHOWN`, `FOWNER`, `DAC_OVERRIDE` | Verzeichnisse beim Start vorbereiten, Dateien der Dienste lesen. **Ohne DAC_OVERRIDE** erreicht der Supervisor die Verzeichnisse von chronyd und Dashboard nicht und bricht den Start mit einer Meldung im Log ab. |
| `KILL` | Dienste beim Speichern neu starten. **Ohne KILL** kann der Supervisor chronyd (anderer Benutzer) nicht beenden: Er warnt beim Start, lässt beim Speichern alle Dienste unverändert weiterlaufen und meldet den gescheiterten Neustart. |
| `NET_BIND_SERVICE` | Port 123 (und 53 für den DNS-Weiterleiter) mit `network_mode: host` |
| `NET_RAW` | Messung der Client-Uhren; PTP über Ethernet |
| `NET_ADMIN` | nur PTP: Hardware-Zeitstempel |

**Schreibgeschütztes Root-Dateisystem.** Mit `read_only: true` legt der Container die erzeugte
`chrony.conf`/`ptp4l.conf` selbst unter `/run/ntp-gui-conf` ab (sofern `CHRONY_CONF`/`PTP4L_CONF`
nicht gesetzt sind). Nötig sind dann nur tmpfs für `/run`, `/tmp` und `/var/log` und das Volume
für `/var/lib/chrony` – siehe [`docker-compose.vps.yml`](docker-compose.vps.yml). Die DNS-Modi des
Dashboards können `/etc/resolv.conf` dann nicht umstellen; dafür `dns: [127.0.0.1]` setzen.

`/healthz` ist **bewusst ohne Login** erreichbar, damit der Docker-Healthcheck funktioniert.
Der Endpunkt verrät nur, ob chronyd antwortet. Dasselbe gilt für `/readyz` (nur Wahrheitswerte, keine
Messwerte), siehe [Bereitschaft](#bereitschaft-readyz).

### Dienste und Neustarts

Ein Supervisor im Container startet und überwacht alle Dienste. Er unterscheidet:

- **chronyd und das Dashboard** sind der Kern. Fällt einer aus, beendet sich der Container
  mit Exit-Code 1 – die Restart-Policy (`restart: unless-stopped`) startet ihn dann neu.
- **gpsd, ptp4l und phc2sys** sind optional. Fällt einer aus (Empfänger abgezogen,
  Netzwerkkarte weg), startet der Supervisor nur diesen Dienst neu – nach 5 s, 15 s, 60 s
  und danach alle 5 Minuten. Lief ein Dienst 10 Minuten stabil, beginnt die Pause wieder bei
  5 s. NTP läuft währenddessen weiter.
- **Fehlt ein konfiguriertes Gerät**, wartet der Supervisor darauf und prüft alle
  30 Sekunden; taucht es auf (oder wird es ersetzt), übernimmt er es automatisch. Das klappt
  nur, wenn `/dev` eingehängt ist (Hotplug-Block der All-in-one-Datei).

Die Übersicht zeigt den Zustand in der Karte **Dienste** (läuft, wird neu gestartet, ausgefallen,
aus) mit Anzahl der Neustarts; ein ausgefallener Dienst erscheint auch im Hinweis-Kasten.
Für Prometheus gibt es `ntpgui_service_up`, `ntpgui_service_enabled` (1 = soll laut
Einstellungen laufen) und `ntpgui_service_restarts_total`. Der mitgelieferte Alarm
`NtpGuiServiceDown` meldet nur eingeschaltete Dienste, die nicht laufen.

**Automatische Neustarts von chronyd** (ab 1.12): Die GPS-Kalibrierung und die gemessene
Fehlerschranke ändern Werte in `chrony.conf` und brauchen dafür einen Neustart von chronyd. Diese
Neustarts gehen über einen gemeinsamen Koordinator: Er sammelt Änderungen zwei Minuten lang und
übernimmt sie in **einem** Neustart, erlaubt höchstens **4 automatische Neustarts in 24 Stunden**
(gleitend) und wartet, solange ein Holdover-Test läuft (ohne ihn mitzuzählen). Ist die Grenze
erreicht, gilt bis zum nächsten freien Neustart die bisherige Einstellung (Ereignis „Tagesgrenze
erreicht“); die GPS-Seite zeigt dann bei Kalibrierung und Delay „gespeichert, wird mit dem nächsten
Neustart aktiv“ samt Uhrzeit. Ausnahme: Wird die Fehlerschranke **größer** (die vorsichtigere
Richtung bei schlechter werdendem Empfang), darf sie bis zu 4 weitere Neustarts in 24 h nutzen –
sonst hielte chronyd das GPS bis zu einem Tag für genauer, als es ist. Startet chronyd vorher aus
einem anderen Grund neu, ist die Änderung damit schon aktiv; ob sie wirklich in der laufenden
`chrony.conf` steht, wird nachgesehen – sonst folgt ein eigener Neustart. Was du selbst
auslöst (Speichern, Sicherung zurückspielen, „Rückgängig“, „Auf Standard zurücksetzen“), wirkt
wie bisher sofort und zählt nicht mit; steht danach ein anderer Wert in den Einstellungen als der
angeforderte, ist die wartende Änderung verworfen (Ereignis „verworfen“, kein „übernommen“); erneuertes NTS-Zertifikat und Gerätewechsel behandelt
weiter der Supervisor. Jede Entscheidung steht im Ereignisprotokoll, der Zustand in der Karte
**Dienste** (Zeile „Automatische Neustarts“, mit GPS) und in `ntpgui_auto_restarts_24h`,
`ntpgui_auto_restart_limit`, `ntpgui_auto_restart_pending` und `ntpgui_auto_restart_limited`.

## Endpunkte

| Pfad | Inhalt |
|---|---|
| `/` | Dashboard |
| `/api/status` | Kompletter Zustand als JSON, inkl. Hinweisen (`insights`) |
| `/api/history?range=3600&points=600` | Verlauf (System, Quellen, GPS, PTP), ausgedünnt |
| `/api/history?format=csv&step=3600&von=…&bis=…` | Verlauf als CSV mit fester Spaltenliste, `sep=semicolon` für Semikolon und Dezimalkomma, siehe [Wochen- und Monatsbericht](#wochen--und-monatsbericht-csv-export) |
| `/api/report?von=…&bis=…` | Wochen-/Monatsbericht (1–31 Tage) aus der 5-Minuten-Verdichtung, siehe [Wochen- und Monatsbericht](#wochen--und-monatsbericht-csv-export) |
| `/api/config` | Aktive `chrony.conf` / `ptp4l.conf` |
| `/api/settings` | Einstellungen mit Schema, Wert und Herkunft; `POST` speichert |
| `/api/settings/reset`, `/import`, `/export` | Dashboard-Werte zurücksetzen, importieren (auch Exporte älterer Versionen), exportieren |
| `/api/settings/preview` | `POST` mit Verwaltungsrecht: prüft Änderungen wie das Speichern und liefert den Diff von `chrony.conf`/`ptp4l.conf` – schreibt nichts, startet nichts neu |
| `/api/backup`, `/api/backup/list` | Sicherung als `.tar.gz` (ohne Position und Geheimnisse) bzw. die gespeicherten Sicherungen im Datenverzeichnis; mit Verwaltungsrecht oder Recht `backup` (per Schlüssel höchstens eine Abholung je Minute, jede steht im Ereignisprotokoll), siehe [Sichern und wiederherstellen](#sichern-und-wiederherstellen) und [Sicherung abholen lassen](#sicherung-abholen-lassen) |
| `/api/restore/preview`, `/apply`, `/cancel` | `POST` mit Verwaltungsrecht: Sicherung hochladen und prüfen (Vorschau, schreibt nichts), übernehmen bzw. verwerfen |
| `/api/settings/notes` | Hinweise der Einstellungs-Migration; `POST /api/settings/notes/ack` markiert sie als gelesen |
| `/api/version/notice` | `POST {"action": "close"}` mit Verwaltungsrecht: Hinweis „Was ist neu“ nach einem Versionswechsel schließen (steht in `/api/status` unter `ui.version_change`), siehe [Von 1.12 auf 1.13](#von-112-auf-113) |
| `/api/auth` | `POST`: Dashboard-Passwort setzen oder entfernen |
| `/api/reload` | Stand des letzten Dienst-Neustarts; `POST` löst einen aus |
| `/api/devices` | Serielle/PPS-/PTP-Geräte, Netzwerkkarten, PTP-Voraussetzungen |
| `/api/hardware` | Hardware-Check (Empfänger, PPS, PTP, Plattform, Rechte, RTC, Matrix). Zwischengespeichert; `?refresh=1` prüft neu |
| `/api/gps/calibration?window=21600` | Kalibriervorschlag für das GPS über die letzten n Sekunden (`?seconds=` geht ebenso; ohne: letzte 24 h, `window=0`: ganzer Verlauf) |
| `/api/gps/autocal` | Automatische GPS-Kalibrierung: Modus, Entscheidung, letzte Änderungen; `POST /api/gps/autocal/rollback` nimmt die letzte zurück |
| `/api/logs?lines=500&q=&level=warn` | Container-Log (lokal, ungefiltert) |
| `/api/events?since=&kinds=&level=` | Ereignisprotokoll (Quellenwechsel, Fix verloren, PPS, Neustarts, Änderungen) |
| `/api/timeline`, `/api/timeline/markers?range=`, `/api/timeline/at?t=` | „Heute“-Zeitleiste (24 h in 5-Minuten-Abschnitten, Tagesbericht für gestern), Ereignismarker für Diagramme bzw. „So sah es um … aus“ – ohne Satellitenwinkel und Position; Leserecht |
| `/api/diagnostics/preview`, `/bundle` | Diagnosepaket: Vorschau bzw. `.tar.gz` – gefiltert, ohne Standort und Kennungen, wird nie hochgeladen |
| `/api/recording` | Aufzeichnung der Datenquellen; `POST {"seconds": 300}` startet, `{"action": "stop"}` stoppt |
| `/api/enforce/snippets`, `/api/enforce/check` | Zeitserver erzwingen: Anleitungen (DNS/Firewall) und Prüfung |
| `/api/clients/offsets` | Passiv gemessene Abweichung der Client-Uhren (mit eigenen Namen) |
| `/api/clients/troubleshoot?ip=` | Fehlersuche „Mein Gerät bekommt keine Zeit“: Prüfliste und genau ein Befund für eine IP-Adresse (rein lesend, keine Namensauflösung); Leserecht |
| `POST /api/clients/outputcheck` | Ausgabe vom Gerät prüfen: eingefügte Ausgabe von `w32tm`, `timedatectl`, `chronyc` oder `ntpq` (`{"text": …}`, höchstens 32 KB) → erkannter Typ und genau ein Befund; ändert und speichert nichts; Leserecht |
| `/api/clients/overview`, `/api/clients/detail?ip=&range=` | Netzüberblick bzw. Verlauf und Gerätedaten eines Clients; `POST /api/clients/meta` (Name, Notiz) und `/api/clients/probe` (Aktiv nachmessen) mit Verwaltungsrecht |
| `/api/notify/status` | Zustellstand je Benachrichtigungskanal (ohne Namen, Adressen, Tokens); `/api/notify` (mit Zustand des Zeitwächter-Pings, Adresse gekürzt), `POST /api/notify/channels`, `/channels/delete`, `/test` und `POST /api/notify/heartbeat/test` (Zeitwächter-Ping sofort senden, höchstens alle 10 s) und `POST /api/mqtt/test` (Verbindung zum MQTT-Broker testen, sendet nichts, höchstens alle 10 s) mit Verwaltungsrecht; `/api/notify` enthält `mqtt` (Broker ohne Zugangsdaten); `/api/status` enthält `heartbeat` ohne Adresse und `mqtt` ohne Broker |
| `/api/dns` | DNS für ntp-gui: Modus, Zustand des Weiterleiters, Server, resolv.conf, letzte erfolgreiche Auflösung |
| `/api/loops` | Erkannte Schleifen (Zeitquelle zeigt auf ntp-gui selbst) mit Ursache und Abhilfe |
| `/api/gps/quality`, `/api/gps/antenna` | Empfangsbewertung (24 h), Rolle und Fehlerschranke des GPS bzw. Antennen-Test; `POST /api/gps/antenna` und `POST /api/gps/bound` mit Verwaltungsrecht |
| `/api/gnss` | GNSS-Störungserkennung: Stufe, Befunde, Sperre; `POST` (sperren, freigeben, neu lernen) mit Verwaltungsrecht |
| `/api/holdover` | Holdover-Test: laufender Test und Ergebnisse; `POST` (starten, abbrechen) mit Verwaltungsrecht |
| `/api/clients/groups?by=group\|vlan\|software`, `/api/clients/quality`, `/api/clients/rules`, `/api/clients/pass?ip=` | Clients 3: Gruppen, Uhrgüte, Regeln, Gerätepass (`&share=1` = gefilterte Kopie); `POST /api/clients/groups`, `/groups/delete`, `/rules` mit Verwaltungsrecht |
| `/api/temperature`, `/api/leap` | Temperatur und Frequenz bzw. Schaltsekunden-Liste (Seite Uhrqualität) |
| `/api/clockquality/allan` | Allan-Abweichung der Systemuhr (Seite Uhrqualität, ab 1.5.4) |
| `/api/v1/time` | Serverzeit mit Zeitstempeln für die Vollbild-Uhr `/clock`, dazu `leap_next` (nächste angekündigte Schaltsekunde), `ptp_state` (`off`, `down`, `master`, `locked`, `acquiring`, `passive`, `fault`, `unknown`), `holdover` mit `holdover_seconds` sowie `signal` (`off`, `on_air`, `rec`) und `signal_rev` |
| `POST /api/v1/clock/signal` | On-Air/REC-Signal der Vollbild-Uhr setzen: `{"state": "on_air"\|"rec"\|"off", "ttl": Sekunden}` (`ttl` optional, 1–86400). Mit Anmeldung oder API-Schlüssel mit dem Recht `clock` (oder `admin`); andere Werte `400`, mehr als 10 Anfragen je Sekunde und Schlüssel `429` |
| `/api/v1/sources/report?days=7\|30` | Quellen-Zeugnis aus dem Verlauf (stündlich zwischengespeichert): je Quelle Erreichbarkeit, Anteil ausgewählt/kombiniert/Falseticker/zu unruhig, Versatz gegen den Median aller Netzquellen, Streuung (IQR), Lücken, Note 1–5, Pool-Gruppe; Leserecht (ein `summary`-Schlüssel bekommt `403`), siehe [Quellen-Zeugnis](#quellen-zeugnis) |
| `/api/v1/summary` | Kurzzustand für deine eigenen anderen Instanzen (Verbund): Gesamturteil, Zahl der Hinweise, Stratum, Offset, Fehlerschranke, Art der Referenz, GPS-Fix, Holdover, Version, Zeitstempel – ohne Adressen, Position, Satellitenwerte und Einstellungen; Recht `summary`, `read` oder `admin`, siehe [Kurzzustand für eigene Instanzen](#kurzzustand-für-eigene-instanzen) |
| `/api/v1/check` | Prüf-Endpunkt für Nagios, Icinga, Checkmk, Zabbix und Uptime Kuma: eine Zeile im Stil eines Nagios-Plugins (`OK`/`WARNING`/`CRITICAL`/`UNKNOWN – Kurztext \| offset=…s;warn;crit error_bound=… stratum=… hints=…`) oder mit `?format=json` ein Objekt mit `status` 0–3; dasselbe Gesamturteil wie die Ampel, ohne Adressen und Namen; Recht `check`, `read` oder `admin`, siehe [Prüf-Endpunkt fürs Monitoring](#prüf-endpunkt-fürs-monitoring) |
| `/api/update` | Zustand des Update-Hinweises (ohne Netzzugriff, wenn ausgeschaltet) |
| `/api/setup` | Willkommens-Assistent: Erststart oder Update, Prüfpunkte mit Abhilfe, Checkliste der Übersicht; `POST {"action": "done"\|"never"\|"close_hint"\|"close_checklist"\|"reset"}` mit Verwaltungsrecht (ändert keine Einstellungen) |
| `/api/apikeys` (Alias `/api/keys`) | API-Schlüssel auflisten, `POST` legt an, `/api/apikeys/revoke` widerruft (nur mit Benutzer/Passwort) |
| `/api/v1/instance` | Zufällige Instanz-Kennung; `POST /api/instance/rotate` erzeugt eine neue (nur mit Benutzer/Passwort) |
| `/api/web/proxies/trust` | `POST` mit Verwaltungsrecht: beobachteten Reverse Proxy als vertrauenswürdig eintragen (siehe [HTTPS fürs Dashboard](#https-fürs-dashboard)) |
| `/api/v1/…` | Versionierte, stabile API (Alias der Pfade oben); `GET /api/v1` beschreibt alle Endpunkte samt nötigem Recht, siehe [API & Automatisierung](#api--automatisierung) |
| `/metrics` | Prometheus (u. a. Offset, max. Fehler, Quellen, GPS, PTP, `ntpgui_service_*`, `ntpgui_hardware_capability`, `ntpgui_pps_live`, `ntpgui_nts_server_cert_days_left` und `…_warn_days`, Temperatur, Schaltsekunden-Liste, GPS-Fehlerschranke und Empfang, `ntpgui_gnss_stage`, `ntpgui_gps_locked`, `ntpgui_source_loops`, `ntpgui_holdover_test_running`, `ntpgui_auto_restart*`, `ntpgui_pi_undervoltage`, `ntpgui_pi_throttled`, Client-Güte und -Gruppen (`ntpgui_clients_quality`, `ntpgui_client_group_*`), Benachrichtigungen je Kanal-Art (`ntpgui_notify_*`), `ntpgui_backup_nightly_age_seconds`, `ntpgui_events_total`, `ntpgui_holdover_last_result`, `ntpgui_gps_autocal_*`, `ntpgui_heartbeat_*`, `ntpgui_mqtt_enabled`, `ntpgui_mqtt_connected` und `ntpgui_mqtt_last_publish_timestamp_seconds` (ohne Labels), `ntpgui_federation_peer_up` und `…_offset_seconds` (nur Pseudonym `p1` …), `ntpgui_own_device_up`, `…_offset_seconds` und `…_follows` (nur Pseudonym `d1` …), `ntpgui_ptp_gm_changes_total`, `ntpgui_info`) |
| `/clock` | Vollbild-Uhr (mit `CLOCK_PUBLIC=true` ohne Login) |
| `/healthz` | `200`, solange chronyd antwortet (ohne Login) |
| `/readyz` | Strenge Bereitschaft: `200` nur synchronisiert, mit ausgewählter Quelle und mit Fehlerschranke unter `READY_MAX_ERROR_MS`, sonst `503` (ohne Login, nur Wahrheitswerte) – siehe [Bereitschaft](#bereitschaft-readyz) |

### Bereitschaft (`/readyz`)

`/healthz` sagt nur „chronyd antwortet“ – auch ein Server ohne Zeitquelle ist damit gesund. Für
**keepalived**, Load-Balancer und Uptime-Monitore gibt es die strenge Variante `/readyz`:

| Antwort | Wann |
|---|---|
| `200 {"status": "ready", "chrony": true, "synchronised": true, "source_selected": true, "within_limit": true}` | chrony ist synchronisiert (kein Inselbetrieb), hat gerade eine Quelle ausgewählt (kein Holdover, kein Holdover-Test) und die Fehlerschranke (\|Offset\| + Root-Dispersion + halber Root-Delay) liegt unter der Grenze |
| `503 {"status": "not_ready", …, "error": "nicht bereit", "code": …}` | chronyd antwortet nicht (`code` `CHRONY_UNREACHABLE`), ist nicht synchronisiert, läuft im Inselbetrieb oder im Holdover, oder liegt über der Grenze (`UNAVAILABLE`) |

Die Grenze steht in **Einstellungen → Dashboard & Zugang → Bereitschaft (/readyz): Fehlergrenze**
bzw. in `READY_MAX_ERROR_MS` (Standard 100 ms; mit GPS und PPS z. B. `1`). `/readyz` ist wie
`/healthz` ohne Anmeldung, für jeden Host-Namen und auch bei `WEB_REQUIRE_AUTH=true` erreichbar,
fragt chronyd höchstens alle 2 s und enthält nur Wahrheitswerte – keine Zahlen, Quellen oder Grenze.
Beispiele für keepalived (`track_script`), Docker-Healthcheck und Uptime Kuma:
[docs/integrationen/bereitschaft.md](docs/integrationen/bereitschaft.md).

## API & Automatisierung

**`/api/v1`** ist die versionierte, stabile Schnittstelle für Skripte, Home Assistant & Co.:
Jeder Pfad oben ist dort ohne `/api` erreichbar (`/api/v1/status`, `/api/v1/history`,
`/api/v1/events` …). Innerhalb von 1.x ändern sich diese Pfade und ihre Felder nicht
inkompatibel. `GET /api/v1` liefert die Liste aller Endpunkte samt Methode, Beschreibung und
nötigem Recht. Die bisherigen `/api/…`-Pfade funktionieren weiter.

### Fehlercodes

Jede JSON-Fehlerantwort (Status ab 400, auch `503` von `/healthz` und `/readyz`) hat neben `error` (Klartext,
deutsch, kann sich ändern) ein Feld **`code`** – stabil, für Skripte. Nicht JSON sind die Anmeldeaufforderung
(`401` mit `text/plain` an Browser ohne API-Schlüssel) und Methoden, die der Server gar nicht kennt (`PUT`,
`DELETE`, `PATCH`, `OPTIONS`: `501` als HTML). Je nach Fall kommen `fields` (ungültige Einstellungen), `scope_required` oder `retry_after`
dazu. `GET /api/v1` listet alle Codes unter `errors.codes`; innerhalb von v1 kommen höchstens neue hinzu.

```json
{"error": "Anfrage abgelehnt (nur aus dem Dashboard heraus)", "code": "CSRF"}
```

| Code | Bedeutung |
|---|---|
| `VALIDATION` | Eingabe ungültig (400/422) |
| `PEER_INVALID` | Eintrag einer eigenen Instanz ungültig (422) |
| `NETGUARD_BLOCKED` | Ziel gesperrt: Link-local, Metadaten-Dienst, Loopback ohne `OUTBOUND_TARGETS=loopback` (422) |
| `AUTH` | Anmeldung fehlt/falsch, Schlüssel ungültig, bisheriges Passwort falsch (401/403) |
| `FORBIDDEN_SCOPE` | Schlüssel ohne das nötige Recht (403, mit `scope_required`) |
| `CSRF` | Anfrage nicht aus dem Dashboard: `X-NTP-GUI`, `Content-Type` oder `Origin` passen nicht (403) |
| `HOST_NOT_ALLOWED` | unbekannter Host-Name ohne Passwort (403) |
| `READONLY` | `WEB_READONLY=true` (403) |
| `NOT_FOUND`, `METHOD_NOT_ALLOWED`, `CONFLICT`, `TOO_LARGE`, `RATE_LIMITED` | 404, 405, 409, 413, 429 |
| `INTERNAL`, `NOT_IMPLEMENTED`, `UNAVAILABLE`, `AUTH_SETUP_REQUIRED`, `SETTINGS_UNREADABLE` | 500, 501, 503 |
| `CHRONY_TIMEOUT`, `CHRONY_UNREACHABLE`, `CHRONY_UNSUPPORTED`, `CHRONY_FAILED` | chronyd antwortet zu langsam, gar nicht, kennt den Befehl nicht, sonstiger Fehler – auch in `GET /api/v1/status` unter `chrony_error.code`, solange chronyd nicht antwortet |

Unbekannte Pfade unter `/api` antworten jetzt mit JSON (`NOT_FOUND`) statt mit Text.

### API-Schlüssel

Statt das Dashboard-Passwort in Skripte zu schreiben, legst du unter **Einstellungen →
Dashboard & Zugang → API-Schlüssel und Instanz** eigene Schlüssel an – je Anwendung einer, so kannst du jeden einzeln
widerrufen.

| Recht | Darf |
|---|---|
| **nur lesen** (`read`) | alle `GET`-Endpunkte, auch `/metrics` und das Diagnosepaket |
| **lesen und verwalten** (`admin`) | zusätzlich Änderungen per `POST` (Einstellungen, Neustart, Kalibrierung zurücknehmen, Aufzeichnung) |
| **nur On-Air-Signal der Uhr** (`clock`) | allein `POST /api/v1/clock/signal` – liest nichts und ändert sonst nichts (für Stream Deck, Bitfocus Companion) |
| **nur Kurzzustand (eigene Instanzen)** (`summary`) | allein `GET /api/v1/summary` – liest sonst nichts und ändert nichts (für den Verbund deiner eigenen Instanzen) |
| **nur Prüf-Endpunkt (Monitoring)** (`check`) | allein `GET /api/v1/check` – liest sonst nichts und ändert nichts (für Nagios, Icinga, Checkmk, Zabbix, Uptime Kuma) |
| **nur Sicherung abholen** (`backup`) | allein `GET /api/v1/backup` und `GET /api/v1/backup/list` – spielt nichts zurück, löscht nichts, liest sonst nichts (für NAS, restic, rclone, systemd-Timer) |
| nur mit Benutzer und Passwort | Passwort ändern, API-Schlüssel anlegen/widerrufen, Instanz-Kennung neu erzeugen |

Die letzte Zeile ist Absicht: Kein Schlüssel – auch kein `admin`-Schlüssel – kann das Passwort
ändern oder sich neue Schlüssel ausstellen. Wird einer entwendet, reicht Widerrufen.

Der Schlüssel hat die Form `ntpg_…` und wird **nur einmal** angezeigt; gespeichert wird nur
ein SHA-256-Hash. Ein langsames Verfahren wie PBKDF2 bringt bei 144 Bit Zufall nichts und
würde jede Anfrage mit einem erfundenen `ntpg_…` teuer machen; Schlüssel aus 1.3-Vorabversionen
(PBKDF2) werden beim nächsten Gebrauch umgestellt. Im Ereignisprotokoll steht nur die Kennung
eines Schlüssels, nie sein frei gewählter Name. Er geht als `Authorization: Bearer` mit und gilt immer mit seinem Recht –
auch wenn kein Dashboard-Passwort gesetzt ist; ein Lese-Schlüssel kann also nie schreiben.
Mit Schlüssel entfällt der CSRF-Header `X-NTP-GUI` (den Schlüssel schickt kein Browser von
sich aus mit), `POST` braucht weiter `Content-Type: application/json`.

```bash
TOKEN=ntpg_…   # aus Einstellungen → Dashboard & Zugang → API-Schlüssel

# Zustand lesen (Recht „nur lesen“)
curl -s -H "Authorization: Bearer $TOKEN" http://<host>:8080/api/v1/status

# Ereignisse der letzten Stunde, nur Warnungen und Schlimmeres
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://<host>:8080/api/v1/events?since=$(( $(date +%s) - 3600 ))&level=warn"

# Dienste neu starten (Recht „lesen und verwalten“)
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{}' http://<host>:8080/api/v1/reload

# On-Air-Signal der Vollbild-Uhr für eine Stunde setzen (Recht „nur On-Air-Signal der Uhr“)
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"state": "on_air", "ttl": 3600}' http://<host>:8080/api/v1/clock/signal
```

Ein falscher oder widerrufener Schlüssel ergibt `401`, ein zu schwaches Recht `403` mit
dem nötigen Recht in `scope_required`.

### Kurzzustand für eigene Instanzen

Betreibst du mehrere Instanzen, kann jede die anderen nach ihrem Kurzzustand fragen – du richtest
das selbst ein, Instanz zu Instanz (Pull). Es gibt keinen zentralen Dienst, keinen Server des
Projekts und keine automatische Suche nach anderen Instanzen. Auf der abgefragten Instanz legst
du dafür einen Schlüssel mit Recht **nur Kurzzustand (eigene Instanzen)** (`summary`) an.
Er liest ausschließlich `GET /api/v1/summary`; jeder andere Pfad antwortet mit `403`.

```bash
curl -s -H "Authorization: Bearer $TOKEN" http://<host>:8080/api/v1/summary
# {"schema_version": 1, "verdict": "good", "state": "good", "hints": 0, "stratum": 1,
#  "offset_s": 2e-07, "error_bound_s": 1.2e-06, "reference": "PPS", "gps_fix": true,
#  "holdover": false, "version": "1.16.1", "generated": 1790000000}
```

| Feld | Inhalt |
|---|---|
| `schema_version` | Form der Antwort (derzeit `1`) |
| `verdict` | Gesamturteil wie die Ampel im Dashboard: `good`, `warn`, `crit` |
| `state` | genauer: zusätzlich `syncing`, `island` (Inselbetrieb), `down` (chronyd antwortet nicht), `unknown` (Hinweise nicht ermittelbar – dann `verdict` mindestens `warn`, nie `good`) |
| `hints` | Zahl der Warnungen und Störungen; `null` = nicht ermittelbar |
| `stratum`, `offset_s`, `error_bound_s` | Stratum, Abweichung der Systemuhr und Fehlerschranke in Sekunden (auf 100 ns gerundet) |
| `reference` | Art der Referenz: `GPS`, `PPS`, `PTP`, `NTP`, `DCF77`, `REFCLOCK`, `LOCAL` – nie Namen oder Adressen der Quellen |
| `gps_fix`, `holdover` | `true`/`false`; `null` = GPS nicht genutzt bzw. unbekannt |
| `version`, `generated` | Version von ntp-gui und Zeitpunkt der Antwort (Unix-Zeit) |
| `title` | Titel des Dashboards – nur mit **Titel im Verbund zeigen** (`FEDERATION_TITLE`, Standard aus) und nur, wenn er nichts Ortsbezogenes enthält (Adressen, Koordinaten, Hostnamen, URLs, Straße mit Hausnummer) |

Nie enthalten: Client-Adressen, Position, Satellitenwerte, Einstellungen. Den Titel gibt die
Antwort standardmäßig nicht mit, weil er oft einen Raum oder Ort beschreibt. Lese-Schlüssel und
Anmeldung dürfen den Kurzzustand ebenfalls lesen.

### Prüf-Endpunkt fürs Monitoring

`GET /api/v1/check` beantwortet die Frage deines vorhandenen Monitorings – ist mit dem Zeitserver alles in
Ordnung? – im Stil eines Nagios-Plugins, ohne Agent und ohne zusätzliche Software. Dafür legst du einen
Schlüssel mit Recht **nur Prüf-Endpunkt (Monitoring)** (`check`) an; er liest ausschließlich diesen Endpunkt
(jeder andere Pfad, auch `/api/v1/summary`, antwortet mit `403`, und ein `summary`-Schlüssel darf umgekehrt den
Prüf-Endpunkt nicht). Lese- und Verwaltungsschlüssel und die Anmeldung dürfen ihn auch.

```bash
curl -s -H "Authorization: Bearer $TOKEN" http://<host>:8080/api/v1/check
# OK – synchron, Stratum 1, Referenz PPS | offset=-0.00000023s;-0.1:0.1;-1:1 error_bound=0.0000045s;0.1;1 stratum=1;;;0;16 hints=0;;;0
curl -s -H "Authorization: Bearer $TOKEN" "http://<host>:8080/api/v1/check?format=json"
# {"status": 0, "label": "OK", "text": "synchron, Stratum 1, Referenz PPS", "verdict": "good", ...}
```

Das Urteil ist dasselbe wie die Ampel der Übersicht und `verdict` im Kurzzustand: `good` → `OK` (0), `warn` →
`WARNING` (1), `crit` → `CRITICAL` (2); sind die Hinweise nicht ermittelbar (`state` `unknown`), meldet der
Endpunkt `UNKNOWN` (3). Die Schwellen in den Leistungsdaten folgen der **Bereitschaft (/readyz): Fehlergrenze**
(Warnung ab der Grenze, kritisch ab dem Zehnfachen). Der HTTP-Status ist immer `200`. Keine Adressen, keine
Namen von Quellen, keine Position. Vorlagen für Zabbix (HTTP-Agent-Item), Checkmk (aktiver Check), Icinga und
Nagios (`check_curl` bzw. ein kleines Prüfskript) und Uptime Kuma (Keyword bzw. Json Query):
[docs/integrationen/monitoring.md](docs/integrationen/monitoring.md).

### Sicherung abholen lassen

Dein NAS, restic, rclone oder ein systemd-Timer holt die Sicherung regelmäßig ab – ntp-gui schickt nichts von
sich aus hinaus. Dafür legst du einen Schlüssel mit Recht **nur Sicherung abholen** (`backup`) an. Er darf
ausschließlich `GET /api/v1/backup` (eine neue Sicherung als `.tar.gz`, mit `?name=` eine gespeicherte) und
`GET /api/v1/backup/list`; Zurückspielen, Einstellungen und alle anderen Seiten antworten mit `403`.

```bash
# Schlüssel aus einer Datei (chmod 600), nicht in der Kommandozeile
curl -fsS -H @/etc/ntp-gui/backup.header -o ntp-gui.tar.gz http://<host>:8080/api/v1/backup
```

Je Schlüssel geht höchstens eine Abholung pro Minute (sonst `429` mit `Retry-After`). Jede Abholung steht als Info
im Ereignisprotokoll – mit der Kennung des Schlüssels aus der Schlüsselliste, ohne Geheimnis, ohne Namen und ohne
Benachrichtigung. Das gilt auch für Schlüssel mit Recht „lesen und verwalten“: Auch sie holen je Schlüssel
höchstens eine Sicherung pro Minute ab, neue wie gespeicherte (`?name=`). Die Sicherung enthält **keine**
Passwörter, Kanal-Tokens, API-Schlüssel, NTS-Schlüssel oder die Position (alles, was ntp-gui als Geheimnis führt,
bleibt draußen), aber Einstellungen, Verlauf, Ereignisse und die Clients mit Adressen, Namen, Notizen und
Messreihen – sie ist trotzdem vertraulich. Verwende den Schlüssel nur über HTTPS (Reverse-Proxy) oder im eigenen
Netz. Rezepte für systemd-Timer, restic, rclone und Synology samt Prüfsumme und Rotation:
[docs/integrationen/sicherung-abholen.md](docs/integrationen/sicherung-abholen.md).

### Eigene Instanzen im Dashboard (System → Instanzen)

Statt mit `curl` geht es auch im Dashboard: Unter **System → Instanzen** trägst du deine anderen
Instanzen ein (höchstens 16) – Name, Adresse des Dashboards (z. B. `http://192.168.1.20:8080`),
den dort angelegten Schlüssel mit Recht `summary` und optional die Toleranz der Gegenmessung. Sollen sich zwei Server gegenseitig sehen, trägst
du es auf beiden Seiten ein. Jede Kachel zeigt Ampel, Urteil, Stratum, Abweichung, Fehlerschranke,
Zahl der Hinweise, Version, letzten Kontakt und einen Link auf das Dashboard der Gegenstelle.

- **Aus, bis du etwas einträgst:** Ohne Eintrag läuft kein Abfrage-Thread, es gibt keine DNS-Abfrage
  und keine Verbindung. Mit Eintrag fragt die Instanz jede Gegenstelle alle 60 s ab (gestaffelt,
  nacheinander; scheitert eine Gegenstelle dreimal hintereinander, fragt sie sie seltener ab, bis alle
  5 min – eine hängende Gegenstelle kann die Runde um bis zu 5 s verzögern):
  `GET <Adresse>/api/v1/summary`, nur mit dem Schlüssel im Kopf `Authorization` und dem User-Agent
  `ntp-gui` – über diese Instanz selbst geht nichts mit (Zweck „federation“ im Datenschutzfilter).
- **Ziele wie bei den Benachrichtigungen:** geprüft nach der Namensauflösung (`OUTBOUND_TARGETS`,
  Standard `lan`; Loopback nur mit `loopback`, Link-local und Metadaten-Dienste nie), keine
  Weiterleitungen, Frist 5 s, Antwort höchstens 64 KB. Über `http://` geht der Schlüssel nur an
  Adressen im eigenen Netz – bei IP-Adressen schon beim Speichern, bei Namen (z. B. `zeit.fritz.box`
  oder Tailscale-MagicDNS `pi.tail….ts.net`) bei jeder Abfrage nach der Namensauflösung. Für Server an
  anderen Orten am besten ein VPN wie **WireGuard** oder **Tailscale** (private Adressen, das Dashboard
  bleibt aus dem Internet heraus), sonst `https://`. Mit `OUTBOUND_TARGETS=public` (VPS-Vorlage) sind
  private und VPN-Adressen gesperrt, siehe [VPS](docs/integrationen/vps.md).
- **Sofortabfrage gedrosselt:** Nach dem Speichern fragt die Instanz bald ab, aber höchstens eine
  solche Sofortabfrage alle 10 s; sonst wartet der Eintrag auf den normalen Takt.
- **Strenge Prüfung der Antwort:** Weicht sie vom Schema oben ab oder ist sie zu groß, zeigt die
  Kachel „Gegenstelle liefert ungültige Daten“. Solange eine Gegenstelle noch nie richtig geantwortet
  hat, heißt es gröber „Gegenstelle antwortet nicht wie ntp-gui ab Version 1.14“ (auch bei HTTP 404
  oder anderen Status), damit ein frisch eingetragenes Ziel nicht verrät, welcher Dienst dort läuft.
  Bei einem Fehler zeigt die Kachel keine alten Werte, sondern den letzten Kontakt und den Grund; der
  Badge nennt die Art: „nicht erreichbar“, „Schlüssel abgelehnt“ oder „ungültige Antwort“. Texte der
  Gegenstelle erscheinen nur als Text.
- **Gegenmessung „Abweichung zu mir“:** Hat eine Gegenstelle gerade gültig geantwortet, stellt die
  Instanz im selben Takt eine NTP-Anfrage an Port 123 ihres Hosts (wie ein normaler NTP-Client) – genau an
  die Adresse, mit der die Abfrage eben verbunden war; der Name wird dafür nicht noch einmal aufgelöst – und
  zeigt auf der Kachel die Abweichung der Gegenstelle zu dieser Uhr, einen Verlauf über 24 h (nur im
  Arbeitsspeicher) und ein Toleranzband (Standard ± 1 ms, je Eintrag einstellbar). Gemessen wird nur
  im eigenen Netz (privat oder VPN; mit `OUTBOUND_TARGETS=loopback` auch der eigene Rechner) und nach
  derselben Zielprüfung – Gegenstellen mit öffentlicher Adresse (und 6to4-/NAT64-Adressen) werden nicht
  per NTP angefragt. Das Paket trägt keine Daten (Zweck „federation“ in `app/egress.py`). Der Verlauf
  bleibt bei Sprüngen der eigenen Uhr zusammenhängend.
  `chrony.conf` bleibt unberührt, die Gegenstelle wird keine Zeitquelle.
- **Ereignisse und Benachrichtigungen:** Neue Ereignisart „Eigene Instanzen“ (`peer`): nach zwei
  Fehlschlägen derselben Art in Folge „Eigene Instanz p1 nicht erreichbar“, „… lehnt den Schlüssel ab“
  oder „… antwortet nicht wie erwartet“ (kommt sie mit abgelehntem Schlüssel zurück, heißt das „wieder
  erreichbar, lehnt aber den Schlüssel ab“), dazu „Abweichung über Toleranz“ nach zwei Messungen
  hintereinander – eine Runde ohne Messwert unterbricht die Folge; eine Uhr, die Tage danebenliegt,
  zählt als Messwert, eine nicht synchrone Gegenstelle (Stratum 0) meldet sich als „Gegenmessung ohne
  gültige Zeit“. Jede Meldung endet mit genau einem „wieder …“ (in Benachrichtigungen als „behoben“
  mit Dauer). Titel, Benachrichtigungen und `/metrics`
  (`ntpgui_federation_peer_up{peer="p1"}`, `ntpgui_federation_peer_offset_seconds`) nennen nur das
  Pseudonym (`p1` … `p16`, steht auch auf der Kachel) – nie Name, Adresse oder IP.
- **Der Schlüssel bleibt geheim:** Er wird nach dem Speichern nie wieder angezeigt (nur „gesetzt“),
  steht nicht in `/api/settings`, nicht in der Sicherung (die eigenen Instanzen fehlen danach auf einem
  neuen Gerät – die Vorschau beim Wiederherstellen erinnert daran) und im
  Diagnosepaket nur als „gesetzt“. Änderst du Schema, Host oder Port der Adresse, musst du ihn neu
  eingeben.

API: `GET /api/v1/peers` (Recht `read`), `POST /api/v1/peers` und `POST /api/v1/peers/delete`
(Recht `admin`).

### Prometheus

Ist ein Dashboard-Passwort gesetzt, braucht auch `/metrics` eine Anmeldung. Gib Prometheus
dafür einen Schlüssel mit Recht **nur lesen**:

```yaml
scrape_configs:
  - job_name: ntp-gui
    metrics_path: /metrics
    authorization:
      type: Bearer
      credentials_file: /etc/prometheus/ntp-gui.token   # enthält nur ntpg_…
    static_configs:
      - targets: ["192.168.1.10:8080"]
```

### Grafana, Home Assistant & Co.

Fertig zum Importieren bzw. Abschreiben:

- **Grafana:** [`docs/grafana/ntp-gui.json`](docs/grafana/ntp-gui.json) – Variablen für
  Datenquelle und Instanz; Offset, max. Fehler, Frequenz, Stratum, Quellen, Clients, Anfragen,
  GPS, Temperatur, Schaltsekunden-Liste, NTS-Zertifikat, dazu Client-Güte und -Gruppen,
  Benachrichtigungen, nächtliche Sicherung, Ereignisse, Holdover-Test, GPS-Automatik und
  Zeitwächter-Ping. Anleitung und Metrik-Tabelle:
  [`docs/integrationen/grafana-prometheus.md`](docs/integrationen/grafana-prometheus.md).
- **Prometheus-Alarme:** [`docs/prometheus/alerts.yml`](docs/prometheus/alerts.yml) – nicht
  synchron, Abweichung zu groß, keine nutzbare Quelle, GPS ohne Fix, PPS weg, Dienst gestört,
  NTS-Zertifikat und Schaltsekunden-Liste laufen ab, neue Version, Zeitquelle zeigt auf ntp-gui
  selbst (Schleife), GNSS-Störung, Client-Uhren außer Toleranz, Client-Gruppe fragt nicht mehr,
  Benachrichtigungskanal stellt nicht zu, nächtliche Sicherung fehlt, kritisches Ereignis,
  Holdover-Test gescheitert, GPS-Automatik wartet, Zeitwächter-Ping scheitert.
- **Uhren im Haus (node_exporter, windows_exporter):** [`docs/prometheus/uhren-im-haus.yml`](docs/prometheus/uhren-im-haus.yml)
  (Alarmregeln: Linux nicht synchron, Abweichung, Fehlerschranke; Windows-Abweichung, ohne NTP-Quelle),
  [`docs/grafana/uhren-im-haus.json`](docs/grafana/uhren-im-haus.json) (Board mit Ereignissen von ntp-gui als
  Anmerkungen über Infinity), [`docs/grafana/ntp-gui-verbund.json`](docs/grafana/ntp-gui-verbund.json) (alle
  eigenen Instanzen auf einen Blick) und ein `file_sd`-Beispiel. Anleitung:
  [`docs/integrationen/uhren-im-haus.md`](docs/integrationen/uhren-im-haus.md).
- **Nagios, Icinga, Checkmk, Zabbix, Uptime Kuma (`/api/v1/check`):** [`docs/integrationen/monitoring.md`](docs/integrationen/monitoring.md).
- **Sicherung abholen lassen (NAS, restic, rclone, systemd-Timer):** [`docs/integrationen/sicherung-abholen.md`](docs/integrationen/sicherung-abholen.md).
- **Home Assistant:** [`docs/integrationen/home-assistant.md`](docs/integrationen/home-assistant.md)
  – REST- und Template-Sensoren, Binärsensoren, Automations-Beispiel.
- **Homepage und Glance:** [`docs/integrationen/homepage-glance.md`](docs/integrationen/homepage-glance.md).
- **Uptime Kuma:** [`docs/integrationen/uptime-kuma.md`](docs/integrationen/uptime-kuma.md).
- **keepalived, Docker-Healthcheck, Load-Balancer (`/readyz`):** [`docs/integrationen/bereitschaft.md`](docs/integrationen/bereitschaft.md).
- **Zeitwächter-Ping an Uptime Kuma oder Healthchecks:** [`docs/integrationen/zeitwaechter.md`](docs/integrationen/zeitwaechter.md).
- **MQTT an den eigenen Broker (Mosquitto, Home-Assistant-Discovery):** [`docs/integrationen/mqtt.md`](docs/integrationen/mqtt.md).
- **E-Mail über das eigene Mail-Relay (SMTPS/STARTTLS, Tageszusammenfassung):** [`docs/integrationen/e-mail.md`](docs/integrationen/e-mail.md).
- **Studiouhr als Browserquelle (OBS, vMix, CasparCG) und Pi-Kiosk:** [`docs/integrationen/studiouhr.md`](docs/integrationen/studiouhr.md).
- **Eigene Geräte regelmäßig prüfen (NTP-Server, Linux mit chrony, ohne Agent):** [`docs/integrationen/eigene-geraete.md`](docs/integrationen/eigene-geraete.md).
- **Clients einrichten (chrony, timesyncd, Windows, cloud-init, Ansible, DHCP):** [`docs/integrationen/clients-einrichten.md`](docs/integrationen/clients-einrichten.md).
- **Ausgabe vom Gerät prüfen (w32tm, timedatectl, chronyc, ntpq):** [`docs/integrationen/ausgabe-pruefen.md`](docs/integrationen/ausgabe-pruefen.md).

Der API-Schlüssel reist über HTTP im Klartext. Nutze `https://` über einen Reverse Proxy oder
ein vertrauenswürdiges Netz und gib jeder Integration einen eigenen Lese-Schlüssel.

### Instanz-Kennung

`/api/v1/instance` liefert eine zufällige Kennung (UUID), die beim ersten Start entsteht. Sie
enthält nichts über Hardware oder Standort und hilft künftigen, freiwilligen Diensten, Werte
derselben Instanz zuzuordnen. **Einstellungen → Dashboard & Zugang → API-Schlüssel und Instanz → Neu erzeugen** ersetzt sie jederzeit
(`POST /api/instance/rotate`, nur mit Passwort).

## Update-Hinweise

Meist musst du beim Update nichts von Hand umbauen. Was sich zwischen zwei Versionen am Verhalten
ändert, steht unten; lies den Abschnitt zu deiner Version vor dem Update.

- **Einstellungen tragen eine Schema-Version.** Beim ersten Start einer neuen Version bringt
  ntp-gui die gespeicherten Einstellungen einmalig auf den neuen Stand. Was dabei geändert
  wurde, steht als Karte **oben auf der Einstellungsseite** – mit Begründung; „Gelesen“
  blendet sie aus (`/api/settings/notes`). Beispiel 1.3: Ein gespeicherter Pfad für
  Zertifikat/Schlüssel des NTS-Servers außerhalb von `/config`, `/certs` oder
  `/etc/letsencrypt` (seit 1.2.0 nicht mehr erlaubt) wird entfernt, statt bei jedem Start als
  „ungültig“ gemeldet zu werden.
  Beispiel 1.3.1: Das Image basiert jetzt auf Debian 13 „trixie“; dort gibt es die Zeitzone
  `right/UTC` nicht mehr. Ein gespeichertes `LEAPSECTZ=right/UTC` wird entfernt, chrony liest
  die Schaltsekunden aus `/usr/share/zoneinfo/leap-seconds.list`. Steht `LEAPSECTZ` in deiner
  Compose-Datei, kannst du die Zeile löschen.
- **Sicherungen aus älteren Versionen** lassen sich importieren; sie durchlaufen dieselben
  Schritte. Eine Datei aus einer *neueren* Version bleibt unangetastet.
- **`/var/lib/chrony` muss beschreibbar sein.** Der Container bereitet das Verzeichnis beim Start
  vor (Besitzer und Rechte) und startet nicht, wenn es schreibgeschützt eingehängt ist. Ist nur
  `settings.json` nicht beschreibbar, gilt eine Migration nur im Speicher; die Hinweise erscheinen
  trotzdem.
- **Verlauf:** Ein vorhandenes `history.json.gz` (bis 1.2) wird beim ersten Start in
  `ntp-gui.db` übernommen und als `history.json.gz.migrated` aufbewahrt. Kann die Datenbank
  nicht geöffnet werden, arbeitet der Verlauf wie in 1.2 weiter.

### Von 1.15 auf 1.16

Nichts musst du umbauen; das Einstellungsschema ändert sich nicht. Alles Neue – eigene Geräte prüfen, E-Mail-Kanal,
Tageszusammenfassung, Prüf-Endpunkt, Sicherung abholen – bleibt aus, bis du es einrichtest. Am Verhalten ändert
sich Folgendes:

- **Sicherung per Schlüssel gedrosselt:** `GET /api/v1/backup` mit einem API-Schlüssel geht je Schlüssel höchstens
  einmal pro Minute, auch mit Recht „lesen und verwalten“ und auch für gespeicherte Sicherungen (`?name=`); sonst
  antwortet ntp-gui mit `429` und `Retry-After`. Jede Abholung per Schlüssel steht als Info im Ereignisprotokoll.
  Skripte, die mehrere Sicherungen nacheinander holen, warten dazwischen `Retry-After` ab. Für die Abholung
  genügt ab jetzt ein Schlüssel mit Recht **nur Sicherung abholen** (`backup`), siehe
  [Sicherung abholen lassen](#sicherung-abholen-lassen). Mit der Anmeldung im Dashboard ändert sich nichts.
- **Neue Ereignisart „Eigene Geräte“ (`device`):** Sie entsteht nur, wenn du unter Clients → Eigene Geräte
  die Prüfung einschaltest und Geräte einträgst. Benachrichtigungskanäle ohne Auswahl der Ereignisarten bekommen
  ihre Warnungen dann mit; wer das nicht möchte, schränkt die Arten des Kanals ein. Siehe
  [Eigene Geräte prüfen](#eigene-geräte-prüfen-ab-116).
- **Neue Schlüsselrechte `check` und `backup`:** Vorhandene Schlüssel behalten ihr Recht. Für dein Monitoring
  legst du am besten einen eigenen Schlüssel mit Recht `check` an, siehe
  [Prüf-Endpunkt fürs Monitoring](#prüf-endpunkt-fürs-monitoring).
- **E-Mail-Passwort nicht in der Sicherung:** Wie Kanal-Tokens steht das Passwort eines E-Mail-Kanals nie in
  einer Sicherung. Nach dem Einspielen trägst du es neu ein.
- **Zurück auf 1.15:** Beim ersten Start von 1.16 legt ntp-gui eine Sicherung
  `sicherungen/vor-update-1.15.0-<Zeit>/` an. Zurückspielen geht wie unter [Von 1.12 auf 1.13](#von-112-auf-113)
  beschrieben, nur mit diesem Ordner und dem Image `:1.15.0`.

### Von 1.14 auf 1.15

Nichts musst du umbauen; das Einstellungsschema ändert sich nicht. Neu sind `PTP_ALARM_NS` und die
MQTT-Einstellungen, beide standardmäßig aus. Am Verhalten ändert sich Folgendes:

- **PTP meldet Ereignisse:** Mit eingeschaltetem PTP schreibt ntp-gui Ereignisse der neuen Art **PTP**
  (Synchronverlust, Grandmaster-Wechsel, fremder Grandmaster). Benachrichtigungskanäle ohne Auswahl der
  Ereignisarten bekommen deren Warnungen ab sofort mit; wer das nicht möchte, schränkt die Arten des Kanals ein.
  Ohne PTP ändert sich nichts. Siehe [PTP-Ereignisse und Benachrichtigungen](#ptp-ereignisse-und-benachrichtigungen).
- **MQTT ist aus, bis du einen Broker einträgst:** Ohne Einstellung läuft kein Thread und geht keine Verbindung
  hinaus, siehe [MQTT an den eigenen Broker](#mqtt-an-den-eigenen-broker-opt-in). Das MQTT-Passwort steht nie in
  einer Sicherung: Nach dem Einspielen trägst du es neu ein.
- **Bericht und CSV-Export:** Die 5-Minuten-Verdichtung zählt ab 1.15 zusätzlich Offset-Klassen,
  GPS-Verfügbarkeit und Clients. Für Tage davor schätzt der Bericht diese Werte und sagt das dazu, siehe
  [Wochen- und Monatsbericht, CSV-Export](#wochen--und-monatsbericht-csv-export).
- **Update-Hinweis (nur wenn eingeschaltet):** ntp-gui fragt statt `releases/latest` einmal am Tag die
  Liste der letzten 20 Releases ab (`releases?per_page=20`, derselbe Host, weiterhin eine Anfrage). So
  sieht es, wie viele Versionen du überspringst, und sammelt die Achtung-Zeilen aller Versionen bis zur
  neuesten, siehe [Update-Hinweis (opt-in)](#update-hinweis-opt-in). Ab 1.15 übernimmt der Release-Workflow den
  Abschnitt „Achtung beim Update“ aus dem CHANGELOG in den Release-Text; die Release-Texte älterer Versionen
  enthalten solche Zeilen nicht, für Sprünge über sie bleiben die Links auf die Abschnitte „Von … auf …“.
- **Zurück auf 1.14:** Beim ersten Start von 1.15 legt ntp-gui eine Sicherung
  `sicherungen/vor-update-1.14.0-<Zeit>/` an. Zurückspielen geht wie unter [Von 1.12 auf 1.13](#von-112-auf-113)
  beschrieben, nur mit diesem Ordner und dem Image `:1.14.0`.

### Von 1.13 auf 1.14

Nichts musst du umbauen; das Einstellungsschema ändert sich nicht. Neu ist nur `FEDERATION_TITLE` (Standard
aus). Was neu ist, bleibt aus, bis du es einrichtest. Am Verhalten ändert sich Folgendes:

- **Eigene Instanzen im Verbund sind aus, bis du eine einträgst:** Ohne Eintrag unter System → Instanzen
  läuft keine Abfrage und es geht keine Verbindung hinaus. `GET /api/v1/summary` ist neu und wie jede andere
  API-Seite nur mit Anmeldung oder Schlüssel lesbar. Für die Gegenstelle legst du dort einen Schlüssel
  mit Recht `summary` an, siehe [Kurzzustand für eigene Instanzen](#kurzzustand-für-eigene-instanzen) und
  [Eigene Instanzen im Dashboard](#eigene-instanzen-im-dashboard-system--instanzen). Die Schlüssel der
  Gegenstellen stehen nie in einer Sicherung: Nach dem Einspielen trägst du sie neu ein.
- **`ntp-gui.log` hat ein Präfix:** Jede Zeile der Datei beginnt mit `@<Unix-Sekunden>`. Liest ein eigenes
  Skript die Datei direkt, muss es das Präfix abschneiden; `docker logs`, die Log-Seite und das Diagnosepaket
  bleiben ohne.
- **Fehlerantworten der API tragen einen Code:** Jede JSON-Fehlerantwort hat neben `error` das Feld `code`, siehe
  [Fehlercodes](#fehlercodes). Unbekannte Pfade unter `/api` antworten mit JSON (`NOT_FOUND`) statt mit Text.
  `/healthz` und `/readyz` liefern bei `503` zusätzlich `error` und `code`; Status, Wahrheitswerte und
  HTTP-Codes bleiben gleich, ein Healthcheck muss nicht angepasst werden.
- **Quellen-Zeugnis:** Die 5-Minuten-Verdichtung speichert ab 1.14 je Quelle Zähler. Ältere Punkte werden
  weiter ausgewertet; die erste Auswertung erscheint eine Stunde nach dem Start. Die Hinweise daraus sind nur
  Information und färben Ampel und Gesamturteil nicht.
- **Zurück auf 1.13:** Beim ersten Start von 1.14 legt ntp-gui wie seit 1.13 eine Sicherung
  `sicherungen/vor-update-1.13.0-<Zeit>/` an. Zurückspielen geht wie unter [Von 1.12 auf 1.13](#von-112-auf-113)
  beschrieben, nur mit diesem Ordner und dem Image `:1.13.0`.

### Von 1.12 auf 1.13

Nichts musst du umbauen; das Einstellungsschema ändert sich nicht. Am Verhalten ändert sich Folgendes:

- **Zustand im Browser-Tab ist standardmäßig an:** Symbol und Titel des Dashboard-Tabs zeigen den Zustand
  (Ampel, Zahl der Hinweise). Dafür fragt ein Tab im Hintergrund alle 30 s den Status ab; bisher fragte ein
  verborgener Tab gar nicht ab. Abschalten je Browser unter System → Einstellungen → Dashboard & Zugang,
  Schalter „Zustand im Browser-Tab“. Das Symbol entsteht im Browser, nichts geht nach außen.
- **NTS-Zertifikat: früher gewarnt, auch über die Kanäle:** Der Hinweis „läuft bald ab“ kommt 21 statt 14 Tage
  vorher (bei kurzlebigen Zertifikaten später). Neu meldet ein Ablaufwächter Stufen bei 30, 14, 7 und 1 Tag
  Restlaufzeit und den Ablauf als Ereignis „Zertifikat“ – diese gehen wie andere Warnungen an deine
  Benachrichtigungskanäle. Die Beispielregel `NtpGuiNtsCertExpiring` vergleicht jetzt mit der neuen Metrik
  `ntpgui_nts_server_cert_warn_days`; hast du sie kopiert, übernimm sie neu.
- **Nächtliche Sicherung meldet Fehlschläge:** Ereignis „Sicherung“ (Warnung, auch an die Kanäle) und ein
  Hinweis in der Übersicht; ein weiterer Hinweis erscheint, wenn die letzte nächtliche Sicherung älter als
  48 Stunden ist.
- **Sicherung vor einem Update ist standardmäßig an** (siehe unten); `BACKUP_BEFORE_UPDATE=false` schaltet sie
  ab.

Neu beim Update selbst:

- **Sicherung vor dem Update:** Beim ersten Start von 1.13 kopiert ntp-gui `settings.json` und
  `ntp-gui.db` vor jeder Umstellung nach `sicherungen/vor-update-1.12.1-<Zeit>/` (bei jedem weiteren
  Versionswechsel ebenso, die letzten 3 bleiben; siehe [Sichern und wiederherstellen](#sichern-und-wiederherstellen)).
  Die Version des letzten Laufs merkt sich ntp-gui ab jetzt in `versionswechsel.json` im Datenverzeichnis; beim
  ersten Update auf 1.13 nimmt es sie aus dem letzten Start-Ereignis im Protokoll. Das Protokoll behält
  Ereignisse 90 Tage: Lief 1.12 länger ohne Neustart des Containers, ist die Vorversion unbekannt – der
  Ordner heißt dann `vor-update-unbekannt-<Zeit>/` (der Inhalt ist derselbe), und der Hinweis nennt keine
  Vorversion. In den Befehlen unten setzt du dann diesen Namen ein.
- **Ereignis und Hinweis:** Im Ereignisprotokoll und als Marker in der Zeitleiste steht „Update von 1.12.1 auf
  1.13.0“. Es geht an keinen Benachrichtigungskanal und hat einen eigenen Betreff – es ist kein „Neue Version
  verfügbar“. Die Übersicht zeigt einmal den Hinweis „Was ist neu“; der Link „Wo steht, was neu ist“ führt
  in die Hilfe (Thema Update-Hinweis), die auf diesen Abschnitt der README und die Release-Notizen verweist –
  die Neuerungen selbst stehen hier, nicht im Dashboard. ✕ schließt den Hinweis für alle. Er fragt nirgends
  nach.
- **Zurück auf eine ältere Version:** Startest du (ab 1.13) eine ältere Version als die zuletzt gelaufene, warnt
  die Übersicht deutlich und nennt den Ordner mit dem Stand dieser Version vor dem Update. 1.12.x selbst kennt
  das noch nicht und warnt nicht. Zurückspielen, hier zurück auf 1.12.1 (der Stand von damals; spätere
  Änderungen fehlen danach):

  ```sh
  docker compose stop
  docker compose run --rm --no-deps --entrypoint sh ntp-gui -c 'cd /var/lib/chrony/ntp-gui \
    && cp sicherungen/vor-update-1.12.1-<Zeit>/settings.json . \
    && cp sicherungen/vor-update-1.12.1-<Zeit>/ntp-gui.db . \
    && rm -f ntp-gui.db-wal ntp-gui.db-shm'
  docker compose up -d
  ```

  Heißt der Ordner `vor-update-unbekannt-<Zeit>` (siehe oben), nimm diesen Namen.

  Vorher in der Compose-Datei das Image der älteren Version eintragen; Ordnernamen und Dienstnamen (`ntp-gui`)
  wie bei dir einsetzen. `versionswechsel.json` bleibt liegen und schadet 1.12.x nicht; beim nächsten Update
  erkennt 1.13 den Zwischenlauf am Start-Ereignis.

  Sicherungen vor einer Wiederherstellung und nächtliche Sicherungen, die 1.13 angelegt hat
  (`…-n<Nummer>.tar.gz`), bleiben in `sicherungen/` liegen. 1.12.x zeigt sie aber nicht unter „Gespeicherte
  Sicherungen“, liefert sie nicht aus und rotiert sie nicht; zurückspielen lassen sie sich dort nur über das
  Dateisystem. Nach dem nächsten Update auf 1.13 erscheinen sie wieder.

### Von 1.11 auf 1.12

Nichts musst du umbauen; das Einstellungsschema ändert sich nicht. Am Verhalten ändert sich Folgendes:

- **Automatische Neustarts von chronyd haben eine Tagesgrenze:** GPS-Kalibrierung und gemessene
  Fehlerschranke starten chronyd nicht mehr sofort neu, sondern sammeln ihre Änderungen zwei Minuten lang
  und nutzen höchstens 4 automatische Neustarts in 24 Stunden (eine größere Fehlerschranke bis zu 4
  weitere). Eine Änderung kann daher eine Weile warten; die GPS-Seite zeigt dann „wartet auf Neustart“ mit
  Uhrzeit. Was du selbst auslöst, wirkt wie bisher sofort (siehe [Dienste und
  Neustarts](#dienste-und-neustarts)).
- **Gespeicherter Zustand der Benachrichtigungen verfällt:** Der Zustand der Kanäle gilt 21 Stunden, der
  von Zeitwächter-Ping und Client-Alarmen 24 Stunden. Zustand aus 1.11 (ohne Zeitstempel) wird übernommen,
  aber verworfen, wenn die letzte Meldung darin mehr als 24 Stunden zurückliegt. Ein Problem, das schon
  vor dem Update bestand, kann deshalb nach dem Update einmal neu gemeldet werden. Dasselbe gilt für einen
  Kanal, dessen Art, Adresse oder Thema du änderst.
- **Prometheus und Grafana:** Neu sind `ntpgui_auto_restarts_24h`, `ntpgui_auto_restart_limit`,
  `ntpgui_auto_restart_pending` und `ntpgui_auto_restart_limited`, der Alarm `NtpGuiAutoRestartLimit`
  und das Panel „Automatische Neustarts“. Lade das Grafana-Dashboard (`docs/grafana/ntp-gui.json`) und
  die Alarmregeln (`docs/prometheus/alerts.yml`) neu, wenn du sie nutzen willst.

### Von 1.10 auf 1.11

Nichts musst du umbauen; das Einstellungsschema ändert sich nicht, und alles Neue (Zeitwächter-Ping,
Gruppennamen in `/metrics`) ist standardmäßig aus. Wer Prometheus und Grafana nutzt, merkt Folgendes:

- **`/metrics` ohne Satellitenzahlen:** `ntpgui_gps_satellites_used`, `ntpgui_gps_satellites_seen` und
  `ntpgui_gps_snr_avg_db` entfallen. `ntpgui_gps_hdop` steht nur noch als Stufe (1, 2, 5, 10, 20). Panels
  und Alarmregeln, die diese Metriken abfragen, bleiben leer; lade das Grafana-Dashboard
  (`docs/grafana/ntp-gui.json`) und die Alarmregeln (`docs/prometheus/alerts.yml`) neu. Das Panel
  „GPS-Satelliten“ heißt dort jetzt „GPS-Empfang“. Die Satellitenzahl bleibt im Dashboard und in
  `/api/v1/status` (siehe [Grafana und Prometheus](docs/integrationen/grafana-prometheus.md)).
- **Neue Datei im Datenverzeichnis:** Nach jedem Speichern liegt `settings.json.bak` neben
  `settings.json` (Rechte `0600`); eine beschädigte Datei bleibt als `settings.json.defekt-<Zeit>`
  erhalten. Sicherst du das Datenverzeichnis auf dem Host, kommen diese Dateien mit.
- **Neuer offener Endpunkt `/readyz`:** Wie `/healthz` ohne Anmeldung erreichbar, verrät aber nur
  Wahrheitswerte (siehe [Bereitschaft](#bereitschaft-readyz)). Ein Reverse-Proxy, der nur ausgewählte
  Pfade durchlässt, braucht ihn nur, wenn ein Load-Balancer davor ihn fragen soll.

### Von 1.9 auf 1.10

Nichts musst du umbauen; das Einstellungsschema ändert sich nicht. Auf der Studiouhr (`/clock`) fällt
dir vielleicht auf:

- Die Voreinstellungen `studio`, `tile` und `banner` setzen `fun=0`: keine Knöpfe Timer, Spiel und
  Nacht, keine Zusätze und keine Ostereier. Die Voreinstellung `night` dimmt jetzt von 22 bis 7 Uhr.
- Das Hinweisfeld zur möglichen Schaltsekunde am 30.6. und 31.12. über der Uhr gilt als Osterei und
  fehlt deshalb mit `fun=0` bzw. `eggs=0`, im Kiosk, mit `lock=1`, in OBS, auf E-Ink sowie in Kachel
  und Streifen. Die Ankündigung einer Schaltsekunde im Band bleibt.

### Von 1.8 auf 1.9

Diese Änderungen greifen ohne Hinweiskarte, weil sich das Einstellungsschema nicht ändert:

- **Ratelimit ab Werk:** Wer „Anfragen begrenzen“ (`ntp_ratelimit`, `NTP_RATELIMIT`) nie gesetzt
  hat, bekommt jetzt „schonend“ für NTP und den NTS-Schlüsselaustausch (bis 1.8: kein Ratelimit).
  Stehen viele Geräte hinter einer gemeinsamen Absenderadresse (Docker-Bridge, NAT), kann das
  bremsen – dann `NTP_RATELIMIT=aus` setzen oder im Dashboard „aus“ wählen.
- **`CLIENTLOGLIMIT`:** Standard 2 MiB statt 10 MB (etwa 16 000 Adressen). Brauchst du mehr,
  setz den alten Wert (`10000000`).
- **Benachrichtigungen an den eigenen Rechner** (Loopback, z. B. Apprise auf `127.0.0.1`) gehen
  erst mit `OUTBOUND_TARGETS=loopback`; bis dahin meldet das Log „Dieses Ziel ist gesperrt“.
- **Zugang aus der Umgebung:** `WEB_USER` ohne Passwort sperrt das Dashboard jetzt, statt es offen
  zu lassen. `WEB_PASSWORD` allein heißt Benutzer `admin` und gilt **vor** einem im Dashboard
  gesetzten Passwort; das Start-Log warnt, wenn dort eines gespeichert ist. Soll das
  Dashboard-Passwort weiter gelten, entferne `WEB_PASSWORD` aus der Compose-Datei.
- **Datenverzeichnis:** Beim ersten Start übergibt der Supervisor `/var/lib/chrony/ntp-gui` an den
  Benutzer `ntpgui` (UID/GID 990). Wichtig bei Bind-Mounts und Sicherungen auf dem Host
  (Rechte beim Zurückkopieren).
- **Eigene `cap_drop`-Listen:** Dashboard und DNS-Weiterleiter brauchen `SETUID` und `SETGID`, um
  root abzugeben, sonst laufen sie wie bisher als root (mit Warnung im Log). Die Vorlagen setzen
  beides; siehe [Was im Container unter welchem Benutzer läuft](#was-im-container-unter-welchem-benutzer-läuft).

### Update-Hinweis (opt-in)

Ausgeschaltet (Standard) fragt ntp-gui nirgends nach. Unter **Einstellungen → Dashboard & Zugang →
Update-Hinweis** oder mit `UPDATE_CHECK=true` fragt es einmal am Tag zu einer zufälligen
Uhrzeit `https://api.github.com/repos/mgc20/ntp-gui/releases?per_page=20` (eine Anfrage, die
letzten 20 Releases) und vergleicht die Versionen lokal. Ist eine neuere da, erscheint oben ein
Banner (pro Version ausblendbar) und in der Übersicht ein Hinweis mit Release-Titel und Link zu den
Release-Notizen – markiert mit **„Achtung beim Update“**, wenn der Release-Text einer Version
zwischen deiner und der neuesten `BREAKING` oder „Achtung“ enthält; diese Zeilen stehen samt
Versionsnummer im Hinweis. Gezählt wird nur, was im GitHub-Release-Text steht: Ab 1.15 schreibt der
Release-Workflow jeden Punkt des CHANGELOG-Abschnitts „Achtung beim Update“ als eigene Zeile „Achtung: …“
an den Anfang des Release-Texts. Die Release-Texte bis 1.14 enthalten keine solchen Zeilen – für diese
Versionen lies die Abschnitte unter [Update-Hinweise](#update-hinweise). Überspringst du Versionen (etwa 1.10 → 1.12.1), heißt es „Du
überspringst 2 Versionen“, mit Links auf die passenden Abschnitte unter
[Update-Hinweise](#update-hinweise). Vorabversionen, Entwürfe und fehlerhafte Einträge der Liste
werden übergangen; gelesen werden nur Versionsnummer, Titel, Datum, die beiden Markierungen
„Entwurf“/„Vorabversion“ und die markierten Zeilen des Release-Texts. ntp-gui lädt
nichts herunter und aktualisiert sich nicht selbst; dafür eignen sich Diun oder What's up
Docker (Watchtower ist archiviert).

Datenschutz, ehrlich gesagt: GitHub sieht dabei einmal am Tag deine öffentliche IP-Adresse
(grob ortbar) und dass dort vermutlich ntp-gui läuft. Die Anfrage ist fest verdrahtet:
User-Agent nur „ntp-gui“, ohne Version oder Kennung, keine Daten der Instanz, keine
Weiterleitungen, höchstens 20 s, Antwort höchstens 512 KiB. Zustand: `/api/v1/update`,
Metriken `ntpgui_update_available` und `ntpgui_update_check_last_success_timestamp_seconds`.

## Entwicklung

```bash
python3 -m unittest discover -s tests -v     # Parser, Einstellungen, Config, Kalibrierung, Hardware, NTS, Datenschutzfilter, API, Benachrichtigungen, DNS, Clients, Uhrqualität
docker build -t ntp-gui:test .
tests/container-test.sh ntp-gui:test         # Integrationstest gegen das gebaute Image
tests/ui/ci.sh                               # Browser-Rundgang wie in der CI (braucht Node mit Playwright)
```

Die CI führt außerdem im Job „Oberfläche“ den Browser-Rundgang aus `tests/ui/` und die Unittests
aus, die Playwright oder `ptp4l` brauchen; dort scheitern sie, statt übersprungen zu werden
(Einzelheiten in [tests/ui/README.md](tests/ui/README.md)). Was nur auf echter Hardware messbar ist
(CPU der Studiouhr im Kiosk, Ton auf der Sekunde, Dauer der Sicherung, Serverzeit der Übersicht),
steht im [Messblatt für den Raspberry Pi](docs/messblatt-pi.md).

Der Integrationstest (348 Prüfungen) startet echte Container und prüft das, was Unittests
nicht abdecken: Erkennung von fehlendem `CAP_SYS_TIME`, Healthcheck, alle Endpunkte,
Basic-Auth, gemountete Konfiguration, Verhalten ohne GPS-/PTP-Hardware, Neustart eines
abgestürzten gpsd, eine echte NTP-Abfrage über das Netz, Einstellungen speichern samt
Neustart der Dienste und Persistenz über eine Neuerstellung, CSRF-Schutz, `WEB_READONLY`,
den NTS-Server mit selbst signiertem Zertifikat samt Zertifikatswechsel wie bei Certbot, die
Log-Seite, das Diagnosepaket (gültiges Archiv mit `MANIFEST.txt`, ohne Koordinaten,
Satellitenwinkel, MAC, öffentliche IP und ohne Adresse oder Namen des Containers),
API-Schlüssel, den Schutz vor DNS-Rebinding (fremder Host-Name → 403, `WEB_ALLOWED_HOSTS`, mit
Login jeder Name), den DNS-Weiterleiter, Benachrichtigungen, Client-Verlauf und -Detail,
Schaltsekunden, Vollbild-Uhr, den abgeschalteten Update-Hinweis und die Exit-Codes beim Stoppen. Dieselbe Datei läuft in der CI gegen das gebaute Image.

Lokal ohne Container starten (setzt installiertes `chrony` voraus; als root, und der
System-chronyd sollte gestoppt sein). `CHRONY_CONF` auf einen Scratch-Pfad zeigen
lassen – der Entrypoint überschreibt die Datei, die dort liegt:

```bash
APP_DIR=$PWD/app CHRONY_CONF=/tmp/ntp-gui-chrony.conf NTP_PORT=10123 WEB_PORT=8080 \
  DISABLE_CLOCK_CONTROL=true bash docker/entrypoint.sh
```

Die Tests decken die Ausgabeformate von `chronyc`, `pmc` und `gpsd` ab – dort stecken die
Fallstricke: `reach` ist auch im CSV-Modus **oktal**, `activity` liefert eine einzige
CSV-Zeile, „nie gehört“ ist `4294967295` und `pmc` antwortet nur, wenn die **Domain**
übereinstimmt, und gpsd liefert die Satellitenliste nur in manchen Zyklen mit.

## Bekannte Einschränkungen

* Der Verlauf reicht standardmäßig 30 Tage zurück (`HISTORY_DAYS`). Für längere Zeiträume
  `/metrics` mit Prometheus abgreifen.
* Die passive Messung der Client-Uhren sieht echte Client-Adressen nur mit Host-Netzwerk,
  und Clients wie chrony oder NTS-Clients verschleiern ihre Uhrzeit absichtlich (nicht messbar).
* Nach dem Speichern starten chronyd, gpsd und ptp4l kurz neu, nach einer
  Zertifikatserneuerung beim NTS-Server nur chronyd; für einige Sekunden antwortet der
  NTP-Server dann nicht.
* `chronyc clients` zählt nur, solange das Client-Log Platz hat (`CLIENTLOGLIMIT`).
* Das Dashboard bringt kein TLS mit – für Zugriffe außerhalb des vertrauenswürdigen Netzes
  gehört ein Reverse Proxy davor ([HTTPS fürs Dashboard](#https-fürs-dashboard)).
* Die GNSS-Störungserkennung findet keinen Spoofer, der die Zeit langsamer als die
  Unsicherheit der Netzquellen verschiebt; ohne ≥ 2 NTS- bzw. ≥ 3 Netzquellen gibt es keine
  Zeitprüfung. Die Referenzposition wird nach einem Neustart neu gelernt.
* Englisch umfasst bisher Navigation, Kopfzeile, Statusband und Einstellungs-Abschnitte;
  alles andere ist noch deutsch.
* PTP braucht das Host-Netzwerk; über eine Docker-Bridge funktioniert es nicht.
* PTP hat keine Authentifizierung: Ein Gerät im selben Netzsegment kann sich als Grandmaster
  ausgeben. PTP gehört in ein vertrauenswürdiges Netz (siehe [PTP](#ptp)).
* `ts2phc` (PPS direkt in die PTP-Uhr der Netzwerkkarte) wird nicht unterstützt; der
  Grandmaster-Betrieb geht immer über die Systemuhr (chrony → phc2sys).
* Hotplug und `device_cgroup_rules` gibt es nur auf Linux-Hosts, nicht mit Docker Desktop.
* Ohne OUI-Liste im Image zeigt die Client-Detailseite keinen Hersteller (eigene Datei unter
  `/config/oui.txt` möglich).
* Ohne IPv6 im Docker-Netz meldet chronyd „Could not open … socket on [::]“ – harmlos,
  IPv4 funktioniert.

## Release

**Erst vorbereiten** – in einem eigenen PR („Release x.y.z vorbereiten“) auf main:

1. `VERSION` in `app/server.py` auf die neue Version setzen
   (`VERSION = os.environ.get("NTPGUI_VERSION", "1.6.0")` – nur die Zahl ändern, die Zeile liest
   auch `docker/entrypoint.sh`),
2. in `CHANGELOG.md` den Abschnitt `## [Unveröffentlicht]` in `## [1.6.0] – <Datum>` umbenennen
   und darüber einen neuen, leeren `## [Unveröffentlicht]` anlegen,
3. das Release-Badge oben in der README anheben.

Zwischen zwei Releases steht `VERSION` auf der zuletzt veröffentlichten Version.
`tests/test_release_version.py` hält das ein: `VERSION` muss gleich dem obersten
veröffentlichten Abschnitt im CHANGELOG sein; höher nur, solange unter `[Unveröffentlicht]`
schon Einträge stehen. Normale PRs, die nur `[Unveröffentlicht]` ergänzen, bleiben grün.

**Dann veröffentlichen** über GitHub Actions: im Repo unter **Actions → Release → Run workflow**
die Version eintragen (z. B. `1.2.0`) und starten. Der Workflow

1. lehnt Versionen ab, die kein SemVer sind oder deren Tag schon existiert, und bricht ab, wenn
   `VERSION` in `app/server.py` nicht genau diese Version ist oder `CHANGELOG.md` keinen
   Abschnitt `## [<version>]` hat (`.github/scripts/release_pruefen.py`) – so kann kein Image
   mit falscher Versionsnummer mehr erscheinen,
2. führt Unittests und den Integrationstest gegen das frisch gebaute Image aus,
3. baut das Image für `linux/amd64` und `linux/arm64` und pusht es nach
   `ghcr.io/<owner>/ntp-gui` mit den Tags `1.0.0`, `1.0` und `latest`,
4. erzeugt für beide Architekturen eine SBOM (SPDX, syft) und einen Schwachstellen-Bericht
   (Grype) aus dem hochgeladenen Digest und bricht bei einer **kritischen Lücke mit verfügbarer
   Korrektur** ab (Lücken ohne Korrektur stehen nur im Bericht),
5. legt einen Herkunftsnachweis (SLSA Build Provenance) in der Registry ab und prüft ihn –
   nur bei einem **öffentlichen** Repository; GitHub bietet das für private Repositories
   eines Nutzers nicht an, dann läuft der Release ohne Nachweis weiter,
6. setzt erst danach die Image-Tags, den Git-Tag `v1.0.0` und das GitHub-Release an – mit
   `ntp-gui-<version>-<arch>.spdx.json` und `ntp-gui-<version>-<arch>-vulnerabilities.txt`.

Alle Actions sind per Commit-SHA festgenagelt, das Basis-Image per Digest; Dependabot schlägt
Updates vor. Ein Release-Build läuft ohne Cache, zieht also immer aktuelle Debian-Pakete.

**Herkunft prüfen** (GitHub-CLI, sobald das Repository öffentlich ist):

```bash
gh attestation verify oci://ghcr.io/mgc20/ntp-gui:1.16.1 -R mgc20/ntp-gui
```

Scheitert ein Schritt, entsteht kein halber Release. Bei einem privaten Repository
ist auch das Image zunächst privat (`docker login ghcr.io` nötig); die Sichtbarkeit
lässt sich in den Package-Einstellungen auf GitHub ändern.

## Mitmachen

ntp-gui ist ein Community-Projekt. Was geplant ist, steht in der [Roadmap](ROADMAP.md);
wie du mithelfen kannst – auch ohne Programmieren, etwa mit einem Hardware-Bericht für die
Kompatibilitätsliste –, steht in [CONTRIBUTING.md](CONTRIBUTING.md).

## Lizenz

[MIT](LICENSE)
