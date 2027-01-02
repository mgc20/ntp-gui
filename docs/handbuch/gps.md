# GPS

Mit einem GPS-Empfänger läuft dein Zeitserver auch ohne Internet. `gpsd` liest den Empfänger, chrony nutzt ihn als
Referenzuhr (Stratum 1).

## Anschließen

Am einfachsten ist ein **VK-162** (u-blox 7, etwa 15 €). Er meldet sich als `/dev/ttyACM0` und braucht keinen Treiber. Module mit PPS
und passende Geräte stehen unter [Welche Hardware?](hardware.md).
Stell ihn ans Fenster oder nach draußen, ohne Himmelssicht gibt es keinen Fix.

```bash
dmesg | grep -i -E "ttyACM|ttyUSB|u-blox"   # welches Gerät ist es?
docker compose -f docker-compose.gps.yml up -d
```

Für den Raspberry Pi gibt es [`docker-compose.pi-gps.yml`](../../docker-compose.pi-gps.yml). Die Vorbereitungen stehen oben
in der Datei. Ohne Compose:

```bash
docker run -d --name ntp-gui \
  -p 123:123/udp -p 8080:8080 \
  --cap-add SYS_TIME \
  --device /dev/ttyACM0 \
  -e GPS_ENABLE=true -e GPS_DEVICE=/dev/ttyACM0 \
  -e ALLOW_NETWORKS=192.168.0.0/16 \
  ghcr.io/mgc20/ntp-gui:latest
```

Das Gerät muss per `--device` oder `devices:` in den Container. Steckst du es erst später ein, nimm den
[Hotplug-Block](einrichtung.md#geräte-später-einstecken-hotplug). Alle Variablen stehen unter
[Einstellungen](einstellungen.md#gps).

## Wie genau wird das?

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../graphics/accuracy-dark.svg">
  <img alt="Typische Genauigkeit: Internet-NTP 1–50 ms, USB-GPS 1–10 ms, GPS mit PPS 0,1–1 µs, PTP mit Hardware-Zeitstempeln 20 ns–1 µs" src="../graphics/accuracy-light.svg">
</picture>

**Ohne PPS ist ein USB-GPS nicht genauer als NTP über eine gute Festnetzleitung.** Die Zeit kommt als Textzeile über USB
und schwankt um einige Millisekunden. Es lohnt sich trotzdem:

- Die Zeit stimmt auch ohne Internet.
- Über Mobilfunk oder Satellit ist es besser als Internet-NTP.
- Es ist eine unabhängige Kontrolle deiner Netzquellen.

Mikrosekunden erreichst du nur mit einem **PPS-Signal**. chrony stellt damit die Systemuhr, `phc2sys` überträgt sie für PTP
auf die Netzwerkkarte. PPS direkt in die Netzwerkkarte (`ts2phc`) unterstützt ntp-gui nicht.

## GPS ohne PPS

ntp-gui nutzt ein GPS ohne PPS als **Rückfallebene**: chrony nimmt die Netzquellen, solange sie genauer sind. Fallen sie
aus oder werden sie schlecht, übernimmt das GPS von selbst.

Dafür misst ntp-gui 6 Stunden lang, wie stark das GPS gegenüber den Netzquellen streut. Daraus setzt es den **max.
Fehler**. Bis dahin gelten ± 100 ms. Größer wird der Wert höchstens stündlich, kleiner in der Regel frühestens nach 12
Stunden. So startet chronyd nicht ständig neu.

- Mit `GPS_BOUND_MODE=manual` gelten deine Werte für `GPS_DELAY` und `GPS_PRECISION`.
- „Mindestens übereinstimmende Quellen“ (`NTP_MINSOURCES`) muss auf 1 stehen. Sonst greift die Rückfallebene nicht.
- „Nur beobachten“ (`GPS_SELECT=noselect`) heißt: chrony nutzt das GPS **nie**, auch nicht bei einem Internetausfall.

### Warum steht das GPS auf „nicht kombiniert“?

Ein USB-GPS kommt immer um denselben Betrag zu spät, typisch 20–150 ms. Solange der **Offset** das nicht ausgleicht, nutzt
chrony die anderen Quellen. Warten allein hilft nicht, der Wert muss eingetragen werden. Das übernimmt die automatische
Kalibrierung. „Unsicherheit zu groß“ ist danach normal, solange deine Netzquellen genauer sind.

Steht das GPS auf **geht falsch (x)**, passt der Offset nicht, aber der angenommene Fehler ist schon klein. Dann erst
kalibrieren.

## Automatisch kalibrieren

ntp-gui vergleicht das GPS laufend mit deinen Netzquellen und stellt den Offset nach (`GPS_AUTOCAL`):

| Modus | Was passiert |
|---|---|
| `auto` (Standard) | ntp-gui ändert den Offset selbst und schreibt es ins Ereignisprotokoll |
| `suggest` | Die GPS-Seite zeigt einen Vorschlag, du übernimmst ihn |
| `off` | nichts |

So läuft es bei einer neuen Installation: Etwa 6 Stunden wird nur gemessen. Dann korrigiert ntp-gui den Versatz in einem
Schritt. Danach folgt es nur noch kleinen Änderungen. Die GPS-Seite zeigt die **Phase** und den nächsten Schritt.

Damit keine falsche Zeit hineingerät, gelten feste Regeln:

- **Messdauer:** mindestens 6 Stunden (`GPS_AUTOCAL_MIN_HOURS`). Jede Änderung des Offsets startet die Messung neu.
- **Vergleich:** mindestens zwei genutzte Netzquellen oder eine mit NTS. Ohne Netzquelle passiert nichts.
- **Schwelle:** Abweichungen unter 1 ms oder im Messrauschen zählen nicht.
- **Ein großer Schritt** geht nur ohne PPS und nur als Rückfallebene: ab 10 ms Versatz, gemessen über 6 Stunden gegen zwei
  NTS-Quellen oder über 12 Stunden gegen drei andere Netzquellen.
- **Sonst kleine Schritte:** höchstens 5 ms (`GPS_AUTOCAL_MAX_STEP_MS`) je 24 Stunden.
- **Bei einer GNSS-Störung** ändert sich nichts.
- **Im Zweifel nur ein Vorschlag:** bei über 25 ms Streuung oder über 0,5 s Versatz. Prüf dann Gerät und Leitung.

Jede Änderung startet chronyd kurz neu. **Rückgängig** stellt den vorigen Offset wieder her. Danach wartet die Automatik
24 Stunden und macht nur noch kleine Schritte. Hast du den Offset inzwischen selbst geändert, geht es nicht. Mit
`WEB_READONLY=true` ändert auch die Automatik nichts.

**Empfänger oder Antenne gewechselt?** Stellst du in den Einstellungen einen anderen Empfänger ein, beginnt die Messung von
selbst neu. Sonst drück bei den GNSS-Störungen **Neu lernen**.

## Von Hand kalibrieren

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../screenshots/gps-calibration-dark.png">
  <img alt="GPS-Kalibrierassistent: gemessene Verspätung, vorgeschlagener Offset und Delay, Diagramm der Differenz GPS minus Netzwerk" src="../screenshots/gps-calibration-light.png">
</picture>

Lass GPS und Netzquellen einige Stunden zusammen laufen, ein vorläufiger Wert kommt nach 30 Minuten. Klick dann auf
**Vorschlag übernehmen**. chrony startet neu, und die Differenz pendelt um 0. Neu nötig ist das nur nach einem Wechsel von
Empfänger, USB-Port, Baudrate oder Firmware.

Ohne Dashboard: Lies den Offset mit `chronyc sourcestats` in der Zeile `GPS` ab und setz `GPS_OFFSET`.

## PPS nutzen

Empfänger mit PPS-Ausgang (GPS-HAT, Modul am GPIO, Adapter mit DCD-Leitung) liefern einen Impuls genau zur Sekunde. Der
VK-162 hat keinen.

**GPS-HAT am Raspberry Pi vorbereiten:**

1. **Serielle Konsole abschalten.** `sudo raspi-config` → *Interface Options* → *Serial Port* → Login-Shell: **Nein**,
   serielle Hardware: **Ja**. Sonst schreibt das System auf die GPS-Leitung.
2. **UART und PPS-Pin** in `/boot/firmware/config.txt` einschalten:
   ```
   enable_uart=1
   dtoverlay=pps-gpio,gpiopin=18
   ```
3. **Nur Pi 3/4:** Leg den guten UART auf die Header-Pins. Ergänze `dtoverlay=disable-bt` in `config.txt` und führ
   `sudo systemctl disable hciuart` aus. Bluetooth ist dann aus. Beim Pi 5 entfällt das.
4. Neu starten.

Prüf mit `ls -l /dev/serial0`, worauf der Link zeigt. Beim Pi 5 muss dort `ttyAMA0` stehen. Steht dort `ttyAMA10`, fehlt
`enable_uart=1`. Dann in der Compose-Datei:

```yaml
devices:
  - /dev/serial0:/dev/serial0
  - /dev/pps0:/dev/pps0
environment:
  GPS_ENABLE: "true"
  GPS_DEVICE: "/dev/serial0"
  GPS_PPS_DEVICE: "/dev/pps0"
```

Mit dem Hotplug-Block brauchst du die Regel `c 204:* rwm` für `ttyAMA0`, für `ttyS0` zusätzlich `c 4:* rwm`.

chrony hat dann zwei Quellen: `GPS` sagt, welche Sekunde es ist, `PPS` liefert den genauen Moment. Ob Impulse ankommen,
zeigt die Seite **Hardware**.

## Empfang

Die GPS-Seite bewertet den Empfang der letzten 24 Stunden mit Ampel und Grund. Wechselt der Fix ständig, fasst sie das als
„unstet“ zusammen, statt jeden Wechsel zu melden. Eine Warnung kommt erst, wenn das GPS gebraucht wird und der Fix 10
Minuten fehlt.

Der **Antennen-Test** misst 5 Minuten. Stell den Empfänger um, miss noch einmal und vergleich. Tipps:

- Eine USB-2-Verlängerung ans Fenster bringt oft am meisten.
- USB-3-Buchsen, -Kabel und SSDs stören den Empfang.
- Wärmeschutzglas und Metalldächer dämpfen stark.

## Störungen erkennen

ntp-gui erkennt, ob GPS gestört (**Jamming**) oder gefälscht (**Spoofing**) wird. Das geht mit jedem Empfänger, auf ihn
wird nichts geschrieben.

| Anzeichen | Stärke |
|---|---|
| Fast alle Satelliten werden in einer Minute um 6 dB oder mehr schwächer | schwach |
| Alle Satelliten sind fast gleich stark | schwach |
| chrony hält das GPS für falsch | schwach, nach 5 min gegen zwei NTS-Quellen stark |
| GPS-Zeit weicht von mindestens zwei NTS-Quellen ab (ersatzweise drei anderen) | stark |
| Position springt um mehr als 100 m | stark |

Ein schwaches Anzeichen ist ein **Hinweis**, zwei zugleich sind eine **Warnung**, ein starkes ist eine **Störung**.
Benachrichtigt wird ab `GNSS_NOTIFY`, Standard ist „Störung“. Bei schwachem Empfang prüft ntp-gui Positionssprünge strenger,
damit es keinen Fehlalarm gibt.

Liegt das GPS seit dem Start gleichmäßig daneben, etwa mit +51 ms, ist meist nur der Offset falsch. Dann bleibt es beim
Hinweis „Offset kalibrieren“.

**Datenschutz:** Die Position verlässt das Gerät nie. Du siehst nur die Abweichung in Metern.

### Automatisch sperren

`GNSS_GUARD=lock` nimmt GPS und PPS bei einer Störung aus der Auswahl. Das geschieht nur, wenn mindestens zwei andere
Netzquellen bleiben. Nach 30 Minuten ohne Befund gibt ntp-gui das GPS wieder frei. Nach drei Freigaben in Folge musst du es
selbst tun. Sperren und Freigeben geht auch von Hand auf der GPS-Seite. Eine Sperre von Hand bleibt nach einem Neustart.

**Neu lernen** drückst du nach einem Umzug oder mit neuem Empfänger. Achtung: Was dann empfangen wird, gilt als normal. Klär
einen laufenden Befund also zuerst.

**Grenzen:** Verschiebt jemand die Zeit nur um wenige Millisekunden, bleibt das unbemerkt. Ohne genug Netzquellen gibt es
keine Zeitprüfung.

## Wenn das GPS nicht anspringt

| Symptom | Ursache |
|---|---|
| „gpsd antwortet nicht“ | Gerät nicht durchgereicht oder falscher Pfad |
| „kein Fix“ | Keine Himmelssicht. Ein Kaltstart dauert bis zu 15 Minuten. |
| Fix vorhanden, aber `#? GPS` in `chronyc sources` | gpsd nutzt ein anderes Segment, probier `GPS_SHM_UNIT=2` |
| PPS-Zeile fehlt in der `chrony.conf` | `GPS_PPS_DEVICE` gibt es im Container nicht. ntp-gui lässt die Zeile weg, sonst startet chronyd nicht. |
| Offset konstant 20 bis 150 ms | Normal bei USB, siehe [Automatisch kalibrieren](#automatisch-kalibrieren) |
| Quelle „geht falsch (x)“ | Offset falsch, angenommener Fehler schon klein. Erst kalibrieren. |

Zum Testen mit einem simulierten Empfänger (gpsd 3.25): Über UDP liefert er auch Zeit. Über TCP nur, wenn der Sender beim Start von gpsd
schon läuft, und nur bis zum ersten Abbruch. Über ein PTY kommen Position und Satelliten, aber keine Zeit.

## GPS an einem anderen Gerät

Steckt der Empfänger an einem anderen Gerät im Haus, richtest du es auf der GPS-Seite unter **GPS im Netz** ein: Gerät wählen, Adresse
prüfen, übernehmen. Es wird zuerst nur beobachtet. Mehr steht in [GPS im Netz](../integrationen/gps-im-netz.md).
