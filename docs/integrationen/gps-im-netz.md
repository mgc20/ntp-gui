# GPS im Netz

Der Server steht im Keller, GPS-Empfang gibt es nur am Fenster? Dann steckst du den Empfänger an ein kleines Gerät am Fenster, etwa
einen Raspberry Pi. Es macht aus GPS Zeit und gibt sie per NTP weiter. ntp-gui trägt es als Zeitquelle ein.

Reicht auch ein längeres USB- oder Antennenkabel? Dann nimm das. Es ist einfacher und genauer.

## In drei Schritten

Öffne die Seite **GPS** und dort die Karte **GPS im Netz**. Sie ist auch da, wenn dieser Server kein eigenes GPS hat.

1. **Gerät wählen.** Die Karte zeigt, was am Gerät zu tun ist.
2. **Adresse prüfen.** Trag die IP-Adresse des Geräts ein und klick auf **Gerät prüfen**.
3. **Übernehmen.** Das Gerät wird zuerst nur beobachtet. Es stellt die Uhr noch nicht mit.

Hat dieser Server noch gar keine Zeit, etwa ohne Internet, geht das trotzdem. Er kann dann nur nicht sagen, welche Uhr stimmt.

Bleibt der Zustand ein paar Tage grün, klick auf **Mitzählen lassen**. **Nur beobachten**, **Entfernen** und **Letzte Änderung
rückgängig machen** gehen jederzeit. Bei jedem Schritt startet der Zeitdienst kurz neu.

Gib dem Gerät im Router eine **feste Adresse**. ntp-gui merkt sich die IP-Adresse, nicht den Namen.

Öffnest du ntp-gui über einen Namen, kennt es seine eigene Adresse im Netz oft nicht. Trag sie beim Prüfen mit ein. Nur dann fällt
auf, wenn das Gerät seine Zeit von diesem Server holt.

## Welches Gerät?

| Gerät | Aufwand | Hinweis |
|---|---|---|
| Raspberry Pi mit ntp-gui | ein Container | Empfohlen. Du siehst dort auch Satelliten und Empfang. Braucht ein 64-Bit-System. |
| Raspberry Pi mit chrony | ein Skript | Schlank, geht auch auf einem Pi Zero W mit 32 Bit und einem Zero 2 W. |
| Anderes Gerät mit NTP | je nach Gerät | Noch nicht getestet, auch nicht mit einem ESP32. Lass es ein paar Tage nur beobachten. |

Welche Empfänger sich eignen: [Welche Hardware?](../handbuch/hardware.md)

### Raspberry Pi mit ntp-gui

1. Starte ntp-gui auf dem Pi mit `docker-compose.pi-gps.yml`. Die Schritte davor stehen oben in der Datei.
   Heißt der Empfänger nicht `/dev/ttyACM0`, ändere dort die Zeile unter `devices:`.
2. Stell dort das GPS auf **bevorzugen** (`GPS_SELECT=prefer`). Sonst folgt der Pi ohne PPS meist seinen Internetquellen, und du
   bekommst Internetzeit über einen Umweg.
3. Ohne PPS: Lass den Pi ein paar Stunden [kalibrieren](../handbuch/gps.md#automatisch-kalibrieren).
4. Trag diesen Server dort **nie** als Zeitquelle ein.

Trägst du den Pi auch unter **Meine Server** ein, siehst du dort, ob er GPS-Empfang hat. Seine Position überträgt er dabei nicht.

### Raspberry Pi mit chrony

**Mit Skript, auch für den Pi Zero W und Zero 2 W:**

1. Schreib Raspberry Pi OS Lite mit dem Raspberry Pi Imager auf die Karte. Trag dort WLAN, Benutzer und SSH gleich mit ein.
2. Steck den Empfänger an. Am Zero brauchst du einen Micro-USB-OTG-Adapter, und zwar an der Buchse „USB“, nicht „PWR“.
3. Starte auf dem Pi:

   ```bash
   curl -fsSLO https://raw.githubusercontent.com/mgc20/ntp-gui/main/scripts/gps-geraet.sh && sudo bash gps-geraet.sh
   ```

Das Skript fragt nach der Adresse deines Servers und danach, wie der Empfänger angeschlossen ist. Ohne Nachfragen geht es mit Optionen:

| Aufbau | Option zu `--server 192.168.1.10` |
|---|---|
| USB-Empfänger | `--usb` |
| GPS-Modul auf den GPIO-Pins, mit PPS | `--gpio` |
| GPS-Modul auf den GPIO-Pins, ohne PPS | `--gpio --ohne-pps` |
| USB-Empfänger und eine PPS-Leitung an GPIO 18 | `--usb --pps` |
| PPS an einem anderen Pin | dazu `--pin 4` |
| Auch andere Geräte dürfen den Pi fragen | dazu `--netz 192.168.1.0/24` |

Für die GPIO-Pins braucht der Pi einmal einen Neustart, danach läuft alles von selbst weiter. Das Skript kümmert sich auch darum:

- **Kalibrieren ohne PPS:** Nach einer Stunde vergleicht sich der Pi mit deinem Server und gleicht die Verzögerung des Empfängers aus. Dein
  Server muss dafür die richtige Zeit haben und darf sie nicht von diesem Pi holen.
- **Neu einstecken:** Ziehst du den USB-Empfänger ab und wieder an, läuft er weiter.
- **WLAN:** Das Stromsparen wird ausgeschaltet, weil es die Zeit ungenau macht. Ein Zero ohne W hat kein WLAN.

Auf dem Pi liegt danach der Befehl `ntp-gui-gps`:

- `sudo ntp-gui-gps --status` zeigt Empfang und PPS.
- `sudo ntp-gui-gps --kalibrieren` misst sofort neu.
- `sudo ntp-gui-gps` mit anderen Optionen stellt um. Was du nicht angibst, bleibt.
- `sudo ntp-gui-gps --zurueck` stellt die alten Einstellungen wieder her.

**Von Hand:** Die Karte zeigt einen fertigen Block mit der Adresse dieses Servers. Er installiert gpsd und chrony, hebt die alte `chrony.conf` als
`chrony.conf.vorher` auf und startet beide neu. Danach nutzt der Pi nur noch GPS. Er antwortet nur diesem Server.

- **USB-Empfänger:** Heißt er nicht `/dev/ttyACM0`, ändere die Zeile `DEVICES`.
- **GPIO mit PPS:** Hak **hat PPS** an. Trag vorher in `/boot/firmware/config.txt` die Zeile `dtoverlay=pps-gpio,gpiopin=18` ein,
  schalte mit `raspi-config` die serielle Schnittstelle ein (ohne Anmeldekonsole) und starte den Pi neu. Für Pi 3 und 4
  gibt es unter [PPS nutzen](../handbuch/gps.md#pps-nutzen) einen Schritt mehr, sonst ist die Schnittstelle zu ungenau.
- **Ohne PPS kalibrieren:** Zeigt die Karte dauerhaft etwa 80 ms Abweichung, geht der Empfänger um so viel nach. Schreib auf dem Pi
  `offset 0.080` statt `offset 0.0` in die Zeile `refclock SHM 0` und starte chrony neu. Wird es doppelt so viel, nimm `-0.080`.

## Wie genau wird das?

| Aufbau | Abweichung |
|---|---|
| Pi mit PPS, Kabel | 0,01 bis 0,2 ms (Schätzung) |
| Pi mit PPS, WLAN | 1 bis 10 ms (Schätzung). Schalte am Pi das WLAN-Stromsparen aus. |
| Pi mit USB-Empfänger ohne PPS, kalibriert | bis etwa 10 ms (Schätzung) |
| Pi mit USB-Empfänger ohne PPS, nicht kalibriert | 20 bis 150 ms zu spät |

Diese Werte haben wir nicht mit echter Hardware an diesem Aufbau gemessen. Die Karte meldet „weicht ab“ ab 10 ms per Kabel und ab 50 ms
im WLAN.

## Was die Zustände bedeuten

| Anzeige | Was tun? |
|---|---|
| Alles gut | nichts |
| keine gültige Zeit | Antenne ans Fenster, ein paar Minuten warten |
| seit 6 min kein GPS mehr | Empfang prüfen. Die Uhr des Geräts läuft so lange frei weiter. |
| holt die Zeit aus dem Netz | Das Gerät nutzt gerade eine andere Quelle. GPS dort auf **bevorzugen** stellen. |
| antwortet nicht | Läuft es? Hat es noch dieselbe Adresse? Darf es diesem Server antworten (UDP 123)? |
| weicht ab | Empfänger ohne PPS am Gerät kalibrieren |
| geht anders als dieser Server | Dieser Server ist selbst noch nicht synchron. Ohne andere Quelle: Gerät mitzählen lassen. |
| chrony verwirft das Gerät | Es widerspricht den anderen Quellen. Am Gerät prüfen. |
| holt seine Zeit von diesem Server | Diesen Server dort aus den Zeitquellen nehmen |

## Gut zu wissen

- **Genug Quellen:** Hab mindestens zwei weitere Zeitquellen. Sonst fällt eine falsche Zeit nicht sicher auf.
- **Kein zweiter Zeuge:** Für Störungserkennung, Kalibrierung und Autopilot zählt das Gerät nicht. Ein Störsender trifft beide Empfänger.
- **Neben NTS:** Zählt das Gerät mit und nutzt eine andere Quelle NTS, setzt ntp-gui bei ihm `require`. Nur so gibt es auch dann Zeit,
  wenn das Internet beim Start fehlt. Der Preis: Fallen alle NTS-Quellen aus, folgt der Server dem Gerät ohne Schutz.
- **Kein Schutz im eigenen Netz:** Die Antworten des Geräts tragen keinen Schlüssel. Wer in deinem Netz ist, könnte sie fälschen.
- **Kein gpsd übers Netz:** ntp-gui holt sich fertige Zeit, nie Rohdaten vom Empfänger. Die kämen zu ungenau an, und mit ihnen ginge
  die Position im Klartext durchs Netz.
- **IP-Adresse behalten:** Ersetzt du sie unter **Zeitquellen** durch einen Namen, gilt das Gerät als gewöhnliche fremde Quelle.
- **Gemeinsame Optionen:** `nts`, `prefer`, `trust`, `require` und `noselect` aus dem Feld für alle Quellen gelten für das Gerät nicht.
- **Daten:** Hinweise, Meldungen und Ereignisse nennen die Adresse des Geräts nicht. In den Metriken heißt es `netgps`.
