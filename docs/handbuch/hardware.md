# Welche Hardware?

Kurz: Für die meisten reicht ntp-gui ohne GPS. Willst du unabhängig vom Internet sein, genügt ein USB-Empfänger. Willst du
Mikrosekunden, brauchst du einen Empfänger mit **PPS** an einem Raspberry Pi, per Kabel im Netz.

Was hier steht, kommt aus Datenblättern und Anleitungen der Hersteller. Selbst gemessen haben wir keins der PPS-Module. Preise sind grob
und ändern sich.

## Was brauche ich?

| Ziel | Aufbau | Genauigkeit am Server |
|---|---|---|
| Zeit fürs Heimnetz | beliebiger Rechner oder VM, kein GPS | 1–50 ms |
| Auch ohne Internet | dazu ein USB-GPS, etwa VK-162 | 1–10 ms |
| Sehr genau | Raspberry Pi 4 oder 5 mit GPS-Modul und PPS, Kabel | etwa 0,1–1 µs |
| PTP für Audio, Video, Messtechnik | wie oben, dazu eine Netzwerkkarte mit Hardware-Zeitstempeln | siehe [PTP](ptp.md) |

Die Geräte im Netz bekommen davon weniger ab: Per Kabel sind meist deutlich unter 1 ms möglich, im WLAN einige Millisekunden.

## GPS-Empfänger

### Ohne PPS, per USB

| Empfänger | Gut zu wissen |
|---|---|
| VK-162 und andere mit u-blox 7 oder 8 | einstecken, fertig. Heißt `/dev/ttyACM0`. Etwa 15 €. |

Ein USB-Empfänger ohne PPS wird nicht genauer, wenn er mehr kostet.

### Mit PPS, auf den GPIO-Pins eines Raspberry Pi

| Modul | PPS-Pin | Option für `gps-geraet.sh` | Gut zu wissen |
|---|---|---|---|
| [Uputronics GPS/RTC Board](https://thepihut.com/products/raspberry-pi-gps-hat) | GPIO 18 | `--gpio` | **Unsere Empfehlung.** u-blox M8, steckt direkt auf dem Pi, mit Batterie-Uhr. Etwa 55 €, die Antenne kostet extra. |
| [Waveshare NEO-M8T Timing HAT](https://www.waveshare.com/wiki/NEO-M8T_GNSS_TIMING_HAT) | GPIO 18 | `--gpio` | Für Zeit gebaut: Nach dem Einmessen reicht ein Satellit. Lohnt sich bei schlechter Sicht. |
| [Adafruit Ultimate GPS HAT](https://learn.adafruit.com/adafruit-ultimate-gps-hat-for-raspberry-pi/pinouts) | GPIO 4 | `--gpio --pin 4` | Antenne schon drauf, kleine Platine zum Löten. |
| Modul mit Kabeln, etwa [SparkFun NEO-M9N](https://learn.sparkfun.com/tutorials/sparkfun-gps-neo-m9n-hookup-guide/hardware-overview) | frei wählbar | `--gpio --pin …` | Günstig und flexibel, du verkabelst selbst: TX an GPIO 15, RX an GPIO 14, PPS an einen freien Pin, GND. |

**Darauf achten:**

- **Der PPS-Pin muss herausgeführt sein.** Manche billigen Module haben nur eine blinkende LED.
- **Höchstens 3,3 V** an den GPIO-Pins. Ein Modul mit 5-V-Ausgang beschädigt den Pi.
- **Über USB kommt kein PPS**, auch wenn das Modul einen PPS-Pin hat. Du kannst die Daten per USB nehmen und nur die PPS-Leitung an den Pi
  legen: `--usb --pps`.
- **Fälschungen:** Bei sehr billigen „u-blox“-Modulen steckt oft ein anderer Chip. Die Zeit stimmt meist trotzdem.

Es gibt auch USB-Empfänger mit PPS über die Steuerleitung, etwa Navisys GR-701W. Sie schaffen ungefähr 1 ms und lohnen sich kaum.

### Antenne

- Freie Sicht zum Himmel zählt mehr als das teuerste Modul. Außen oder am Dachfenster ist gut, hinter beschichtetem Glas oft schlecht.
- Aktive Antennen mit 3 bis 5 m Kabel sind der Normalfall. Prüf den Stecker: meist SMA oder u.FL.
- Draußen gehört ein Blitzschutz dazu.

## Gerät für den Empfänger

| Gerät | Geeignet für |
|---|---|
| Raspberry Pi 4 | ntp-gui mit GPS und PPS. Bewährt, echtes Gigabit-Netz. |
| Raspberry Pi 5 | wie der Pi 4, dazu Hardware-Zeitstempel für PTP |
| Raspberry Pi 3 | reicht als GPS-Gerät |
| Raspberry Pi Zero W und Zero 2 W | [GPS im Netz](../integrationen/gps-im-netz.md) ohne Kabel. Das WLAN kostet Genauigkeit, PPS bringt dort wenig. Für volle Genauigkeit nimm ein Modell mit Netzwerkbuchse. |
| PC oder Server mit Debian/Ubuntu | USB-GPS, auch als GPS-Gerät. GPIO-Pins fehlen. |
| VM | ntp-gui selbst und durchgereichtes USB-GPS. Kein PPS. |
| ESP32 | noch nicht getestet |

## Mehrere Server

- Nimm **getrennte Geräte**. Zwei VMs auf demselben Rechner fallen zusammen aus.
- Gut passt zum Beispiel eine VM und ein Raspberry Pi mit GPS, an verschiedenen Steckdosen und Switches.
- Die Reihenfolge bei einem Ausfall regelt [Gemeinsame Zeit](einstellungen.md#gemeinsame-zeit).
