# PTP

PTP verteilt die Zeit im LAN auf Mikrosekunden oder besser. Das lohnt sich nur, wenn alles davon erfüllt ist. Sonst ist
NTP genauso gut.

| Voraussetzung | Warum |
|---|---|
| **GPS mit PPS** als Quelle | PTP ist nur so genau wie seine Quelle. Internet-NTP bleibt bei Millisekunden. |
| **Netzwerkkarte mit Hardware-Zeitstempeln** | etwa Intel i210/i211/i225/i226 oder Raspberry Pi 5/CM4. Karten in VMs haben keine. |
| **`network_mode: host`** | PTP braucht Multicast und die echte Netzwerkkarte. Über die Docker-Bridge geht es nicht. |
| **`NET_ADMIN`, `NET_RAW` und `/dev/ptp0`** | zum Einschalten der Zeitstempel und Lesen der PTP-Uhr |
| **Passender Switch** | Ein einfacher Switch kostet Mikrosekunden. Für Nanosekunden brauchst du PTP-fähige Switches oder ein direktes Kabel. |
| **Geräte mit PTP** | Linux (linuxptp), viele Audio- und Videogeräte. Windows nur eingeschränkt, macOS gar nicht. |

**Keine Authentifizierung.** Jedes Gerät im selben Netzsegment kann sich als besserer Taktgeber ausgeben. Teilnehmer mit
der Rolle „automatisch“ oder „Slave“ folgen ihm. Betreib PTP deshalb nur in einem vertrauenswürdigen Netz, etwa einem
eigenen VLAN. Gib einem Server mit GPS die Rolle **Grandmaster**, dann folgt er niemandem. Die anderen Teilnehmer schützt
das nicht.

```bash
ethtool -T eth0   # nötig: „hardware-transmit“, „hardware-receive“ und eine „PTP Hardware Clock“
docker compose -f docker-compose.ptp.yml up -d
```

Die Seite **PTP** prüft alle Voraussetzungen.

## Rollen: Wer stellt welche Uhr?

Ein Rechner mit PTP hat zwei Uhren: die Systemuhr und die PTP-Uhr (PHC) der Netzwerkkarte. `phc2sys` verbindet sie. An der
Systemuhr darf immer nur **ein** Programm drehen.

| Rolle | phc2sys | chronyd | Weg der Zeit |
|---|---|---|---|
| **Grandmaster** (`master`) | `-a -rr` | stellt die Uhr | GPS/NTP → chronyd → Systemuhr → phc2sys → PHC → PTP-Clients |
| **Slave** (`slave`, `auto`) | `-a -r` | läuft mit `-x` | PTP-Grandmaster → PHC → phc2sys → Systemuhr → chronyd → NTP-Clients |

`auto` behandelt ntp-gui wie einen Slave. Soll der Server GPS- oder NTP-Zeit per PTP verteilen, nimm `PTP_MODE=master` und
schalte `PHC2SYS_ENABLE` ein. Ohne phc2sys läuft die PTP-Uhr frei, das Dashboard warnt dann.

**Als Grandmaster** sagt ntp-gui den Teilnehmern laufend, wie gut die Zeit ist:

| Zustand | `clockClass` | `timeSource` |
|---|---|---|
| GPS + PPS stabil | 6 | GPS |
| GPS + PPS weg, chrony noch synchron | 7 (Freilauf), 900 s lang, danach 248 | – |
| GPS ohne PPS | 248 | GPS |
| nur Internet-NTP | 248 | NTP |
| nicht synchron | 248 | interner Oszillator |

**PTP → NTP:** Als Slave kann ntp-gui die PTP-Zeit an normale NTP-Clients weitergeben:

```yaml
environment:
  PTP_ENABLE: "true"
  PTP_INTERFACE: "eth0"
  PTP_MODE: "slave"
  PHC_REFCLOCK: "/dev/ptp0"
  PHC2SYS_ENABLE: "true"
```

## Einstellungen

| Variable | Standard | Bedeutung |
|---|---|---|
| `PTP_ENABLE` | `false` | PTP einschalten |
| `PTP_INTERFACE` | – | Netzwerkkarte, etwa `eth0` (Pflicht) |
| `PTP_MODE` | `auto` | Rolle: `auto`, `master` (Grandmaster) oder `slave` |
| `PTP_PROFILE` | `default` | [Profil](#profile): `default`, `aes67`, `st2059` oder `gptp` |
| `PTP_DOMAIN` | `0` | PTP-Domain |
| `PTP_TRANSPORT` | `UDPv4` | `UDPv4`, `UDPv6` oder `L2` |
| `PTP_TIME_STAMPING` | `hardware` | `hardware` oder `software` |
| `PTP_DELAY_MECHANISM` | `E2E` | Laufzeitmessung: `E2E`, `P2P` oder `Auto` |
| `PTP_PRIORITY1` / `PTP_PRIORITY2` | `128` | Vorrang bei der Wahl des Grandmasters, kleiner gewinnt |
| `PTP_CLOCK_CLASS` | `248` | Startwert der Uhrqualität. Als Grandmaster passt ntp-gui ihn an. |
| `PTP_LOG_SYNC_INTERVAL` | `-3` | Abstand der Sync-Nachrichten (2^n s, −3 = 8 je Sekunde) |
| `PTP_LOG_ANNOUNCE_INTERVAL` | `1` | Abstand der Announce-Nachrichten (2^n s) |
| `PTP_ANNOUNCE_RECEIPT_TIMEOUT` | `3` | Nach so vielen fehlenden Announces gilt der Grandmaster als weg |
| `PTP_LOG_MIN_DELAY_REQ_INTERVAL` | `-3` | Abstand der Laufzeitmessungen (2^n s) |
| `PTP_SUMMARY_INTERVAL` | `4` | Abstand der Kennzahlen im Log (2^n s) |
| `PTP_ALARM_NS` | `0` | Warnen, wenn der Offset zum Master mindestens 60 s über diesem Wert in ns liegt. `0` = aus. |
| `PHC2SYS_ENABLE` | `false` | Systemuhr und PTP-Uhr koppeln |
| `PHC2SYS_OPTIONS` | automatisch | Leer lassen: ntp-gui wählt nach der Rolle. Stellen eigene Optionen als Grandmaster die Systemuhr, warnt ntp-gui. |
| `PHC_REFCLOCK` | – | PTP-Uhr als Quelle für chrony, etwa `/dev/ptp0`. **Nicht mit `master`**: chrony bekäme seine eigene Zeit zurück. ntp-gui lässt die Zeile dann weg und warnt im Log. |
| `PHC_REFCLOCK_OPTIONS` | `poll 0 dpoll -2 offset 0 stratum 1` | chrony-Optionen dafür. Mit einem ungültigen Wert startet der Container nicht. |
| `EXTRA_PTP4L_CONF` | – | Weitere Zeilen für den Abschnitt `[global]` |
| `CUSTOM_PTP4L_CONF` | `/config/ptp4l.conf` | Pfad einer eigenen `ptp4l.conf`, sie ersetzt die erzeugte |

Für Experten, nur per Umgebung. Ungültige Werte ersetzt ntp-gui durch den Standard und warnt im Log.

| Variable | Standard | Bedeutung |
|---|---|---|
| `PTP_UTC_OFFSET` | `37` | TAI−UTC in Sekunden. Erst nach einer neuen Schaltsekunde ändern. |
| `PTP_HOLDOVER_SECONDS` | `900` | So lange meldet ein Grandmaster nach dem Ausfall von GPS + PPS noch `clockClass 7` (0–86400 s) |
| `PTP_TX_TIMESTAMP_TIMEOUT` | `10` | Wartezeit auf den Zeitstempel der Karte in ms (1–10000). Erhöhen bei „timed out while polling for tx timestamp“. |
| `PTP_UDS_ADDRESS` | `/var/run/ptp4l` | Socket von ptp4l, absoluter Pfad |

## Profile

| Profil | Wofür | Was es setzt |
|---|---|---|
| `default` | Labor, Linux-Clients (IEEE 1588) | nichts |
| `aes67` | Audio über IP: AES67, Ravenna, **Dante nur im AES67-Modus** | UDPv4, E2E, Sync 2^−3 s, Announce 2^1 s, Timeout 3, DSCP 46 |
| `st2059` | Broadcast: SMPTE ST 2059-2 | Domain 127, UDPv4, E2E, Sync 2^−3 s, Delay-Request 2^−3 s, Announce 2^−2 s, Timeout 3, Priority 128/128 |
| `gptp` | AVB/TSN, Automotive (IEEE 802.1AS) | Layer 2, P2P, Priorität 248, Announce 2^0 s und weitere Werte aus `gPTP.cfg` |

Ein Profil ändert nur Felder auf ihrem Standardwert. Was du selbst änderst, gewinnt. Brauchst du Domain 0 oder Announce 1
mit `st2059`, nimm deshalb `default` und trag die übrigen Werte selbst ein.

`st2059` folgt den Standardwerten des Profils, ist aber **keine SMPTE-Zertifizierung**. Die Metadaten-Nachrichten (SM-TLV)
sendet linuxptp nicht. DSCP 46 setzt du bei Bedarf mit `EXTRA_PTP4L_CONF="dscp_event 46\ndscp_general 46"`. Werte außerhalb
des Profils meldet die PTP-Seite, ptp4l läuft trotzdem.

## Ereignisse

ntp-gui meldet Ereignisse der Art **PTP** (`ptp`), auch über [Benachrichtigungen](benachrichtigungen.md):

- **Nicht mehr synchron:** Der Port ist mindestens 30 s weder `SLAVE` noch `MASTER`.
- **Neuer Grandmaster:** als Info mit einer Kennung wie `GM-3fa9c1`, nie mit der Clock-ID. Gewinnt ein fremder Takt, obwohl
  du die Rolle „Grandmaster“ gewählt hast, ist es eine Warnung.
- **Zweiter Grandmaster:** In der Rolle „Grandmaster“ folgt ntp-gui niemandem, andere Geräte vielleicht schon. Sendet noch
  jemand in derselben Domain, warnt ntp-gui: „Im Netz sendet noch ein PTP-Grandmaster (GM-3fa9c1). Geräte können ihm
  folgen.“ Nach 5 Minuten Ruhe gilt das als behoben. Das Kürzel steht auch unter **PTP im Detail**.
- **Offset zu groß:** nur mit `PTP_ALARM_NS`.
- **Port flattert:** Bei vier Wechseln in 10 Minuten kommt eine einzige Warnung.

**Grenze beim zweiten Grandmaster:** linuxptp zählt die Nachrichten aller Domains zusammen. Sendet nebenbei jemand in einer
anderen Domain, kann die Entwarnung später kommen. Ein Gerät, das nur in einer anderen Domain sendet, löst keine Warnung aus.
Ausnahme: War seit dem Start von ptp4l schon ein zweiter Grandmaster da, kann die Warnung zu ihm noch einmal kommen.

Nach einem Neustart von ptp4l bewertet ntp-gui 150 s lang nichts.
