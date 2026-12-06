# Eigene Geräte regelmäßig prüfen – ohne Agent

Ab Version 1.16 prüft ntp-gui auf Wunsch die Geräte in deinem eigenen Netz: geht die Uhr des Routers, des NAS
oder des Raspberry Pi richtig, und holen sie ihre Zeit wirklich von ntp-gui? Dafür kommt **keine Software auf
die Geräte**. ntp-gui fragt nur das ab, was die Geräte ohnehin anbieten – eine NTP-Antwort oder die lesenden
Befehle von chrony. Es gibt keinen Dienst des Projekts dazwischen; alles läuft zwischen deiner Instanz und
deinen Geräten.

Du findest den Bereich auf der Seite **Clients → Eigene Geräte**.

## Einschalten

1. **Gerät eintragen:** Name (nur für dich), Adresse (IP oder Name im eigenen Netz) und Art.
2. **Adresse dieser Instanz** eintragen, wenn ntp-gui im Docker-Bridge-Netz läuft – also die LAN-Adresse des
   Hosts, unter der die Geräte ntp-gui erreichen. Mit `network_mode: host` erkennt ntp-gui die eigenen Adressen
   selbst; der Eintrag schadet aber nicht.
3. Schalter **Regelmäßig prüfen** einschalten.

Standard ist **aus**. Solange der Schalter aus ist oder kein Gerät eingetragen ist, läuft kein Prüf-Thread,
es gibt keine Namensauflösung und kein einziges Paket.

## Die zwei Arten

### NTP-Server

Für alles, was selbst NTP beantwortet: Router mit NTP-Server, NAS, ein zweiter Zeitserver, eine weitere
ntp-gui-Instanz. ntp-gui schickt eine NTP-Anfrage im Client-Modus – dieselbe wie „Aktiv nachmessen“ auf der
Detailseite eines Clients. Die Anfrage trägt keine Daten über deine Instanz (die Sendezeit ist eine Zufallszahl).

- Zeitlimit 2 s, je Gerät höchstens alle **64 s** (einstellbar, nicht seltener als einmal am Tag).
- Ergebnis: **Abweichung** zu ntp-gui (positiv: das Gerät geht vor), **Stratum**, **Referenz-ID**
  (bei Stratum 1 ein Kürzel wie `GPS`, sonst die Adresse der Quelle des Geräts) und Erreichbarkeit.

### Linux mit chrony

Für Linux-Rechner, deren Uhr chrony stellt (Raspberry Pi OS, Debian, Ubuntu, Fedora …). ntp-gui ruft

```
chronyc -h <IP des Geräts> -c -n tracking
chronyc -h <IP des Geräts> -c -n sources
```

auf – nur diese beiden lesenden Befehle, je Gerät höchstens alle **5 min**, mit Zeitlimit. chronyc bekommt immer
die geprüfte IP-Adresse, nie einen Namen.

Damit chronyd auf dem Gerät antwortet, braucht seine `chrony.conf` zwei Zeilen (die Kachel zeigt sie mit den
richtigen Adressen zum Kopieren):

```
# /etc/chrony/chrony.conf (bzw. /etc/chrony.conf) auf dem Gerät
bindcmdaddress <IP-des-Geräts>
cmdallow <IP-dieser-Instanz>
```

Danach `sudo systemctl restart chrony` (bzw. `chronyd`). Was das bedeutet:

- Das Gerät öffnet seinen Monitoring-Port **UDP 323** zusätzlich auf seiner LAN-Adresse – Standard ist nur
  `127.0.0.1`. `cmdallow` erlaubt Abfragen **nur von dieser einen Adresse**; alle anderen bekommen keine
  Auskunft.
- Aus dem Netz beantwortet chronyd ausschließlich **lesende** Abfragen (Zustand, Quellen, Statistik). Befehle,
  die etwas ändern, nimmt chronyd nur über den lokalen Unix-Socket an – auch mit `cmdallow` kann ntp-gui am
  Gerät nichts verstellen.
- Läuft auf dem Gerät eine Firewall, gib UDP 323 nur für die Adresse von ntp-gui frei, z. B. mit nftables:
  `nft add rule inet filter input ip saddr <IP-dieser-Instanz> udp dport 323 accept`.
- ntp-gui selbst bleibt dabei unverändert: Der eigene chronyd von ntp-gui hat weiter `cmdport 0` und lässt
  sich aus dem Netz gar nicht abfragen.

Die **Abweichung** ist hier der Wert, den chronyd auf dem Gerät selbst meldet (Abstand zur eigenen Quelle laut
`chronyc tracking`), nicht eine Messung von ntp-gui.

## Was die Kachel zeigt

- **Ampel:** grün in Ordnung; gelb Abweichung über der Toleranz, keine gültige Zeit (Stratum 0, nicht
  synchron) oder „folgt nicht ntp-gui“; rot nicht erreichbar.
- **Abweichung** mit Toleranzband (Standard **10 ms**, je Gerät einstellbar) und **Verlauf** über 24 Stunden
  oder 7 Tage. Gespeichert wird der Verlauf in der lokalen Datenbank, sieben Tage lang.
- **Folgt ntp-gui?** ntp-gui vergleicht die Referenz-ID (NTP) bzw. die ausgewählte Quelle (chrony) mit den
  eigenen Adressen: Netzwerkschnittstellen, „Adresse dieser Instanz“ und IP-Adressen der eigenen Instanzen im
  Verbund. Steht dort etwas anderes, erscheint **„folgt nicht ntp-gui“**. Für Geräte, die bewusst eine andere
  Quelle nutzen (etwa ein zweiter Zeitserver mit eigenem GPS), schalte „Soll ntp-gui folgen“ aus.
- Bei IPv6-Quellen enthält die Referenz-ID nur einen Hash der Adresse; ntp-gui vergleicht ihn mit dem Hash der
  eigenen IPv6-Adressen.

## Ereignisse und Benachrichtigungen

Neue Ereignisart **Eigene Geräte** (`device`). Gemeldet wird erst nach **zwei Prüfungen in Folge**, danach gibt
es genau ein „behoben“:

| Ereignis | Stufe | behoben |
|---|---|---|
| Eigenes Gerät d3 nicht erreichbar | Warnung | … wieder erreichbar – behoben |
| Eigenes Gerät d3: Abweichung über Toleranz (…) | Warnung | … wieder innerhalb der Toleranz – behoben |
| Eigenes Gerät d3 hat keine gültige Zeit | Warnung | … wieder innerhalb der Toleranz – behoben |
| Eigenes Gerät d3 folgt nicht ntp-gui (nur mit „Soll ntp-gui folgen“) | Warnung | … folgt wieder ntp-gui – behoben |

Titel, Benachrichtigungen und Metriken nennen nur das **Pseudonym** `d1` … `d64` (es steht auch auf der
Kachel), nie den Namen oder die Adresse des Geräts.

## Prometheus

```
ntpgui_own_device_up{device="d1"} 1
ntpgui_own_device_offset_seconds{device="d1"} 0.00042
ntpgui_own_device_follows{device="d1"} 1
```

Ohne eingetragenes Gerät fehlen die Zeilen.

## Grenzen und Schutz

- **Nur das eigene Netz:** private Adressen und VPN-Adressen (z. B. `192.168.0.0/16`, `10.0.0.0/8`,
  `fd00::/8`, Tailscale `100.64.0.0/10`). Öffentliche Adressen, Link-local (`169.254.0.0/16`, `fe80::/10`) und
  Metadaten-Dienste von Cloud-Anbietern lehnt ntp-gui ab. Den eigenen Rechner (Loopback) nur mit
  `OUTBOUND_TARGETS=loopback`; mit `OUTBOUND_TARGETS=public` (VPS) prüft ntp-gui gar keine Geräte.
- **Namen** werden bei jeder Prüfung mit Frist aufgelöst und die Adresse **danach** geprüft. Zeigt der Name nach
  draußen, geht nichts hinaus.
- **Gedrosselt:** höchstens 64 Geräte, höchstens eine Prüfung je Sekunde, NTP-Geräte höchstens alle 64 s,
  chrony-Geräte höchstens alle 5 min. Kein Netzscan, keine automatische Suche nach Geräten.
- **Antworten werden streng geprüft:** NTP nur im Server-Modus mit der eigenen Zufalls-Sendezeit, Stratum und
  Abweichung in festen Bereichen; die chronyc-Ausgabe höchstens 64 KiB und 64 Quellen, feste Felder.
- **Nur zur Anzeige:** Die Ergebnisse werden nie eine Zeitquelle für chrony; die `chrony.conf` von ntp-gui bleibt
  unverändert.
- **Daten:** Namen und Adressen stehen nur in der lokalen Datenbank und im Dashboard. Die Geräteliste ist **nicht**
  Teil der Sicherung (nach dem Umzug auf ein neues Gerät neu eintragen). Das Diagnosepaket enthält nur, ob die
  Prüfung an ist, die Anzahl, Pseudonym, Art und Zustand; Namen und Hostnamen der Geräte ersetzt sein Filter.

## API

| Methode | Pfad | Recht | Wirkung |
|---|---|---|---|
| GET | `/api/v1/owndevices?range=86400` | `read` | Geräte, Zustand, Verlauf (`range` 86400 oder 604800) |
| POST | `/api/v1/owndevices` | `admin` | Gerät eintragen (ohne `id`) oder ändern (mit `id`) |
| POST | `/api/v1/owndevices/delete` | `admin` | Gerät entfernen (`{"id": …}`) |
| POST | `/api/v1/owndevices/config` | `admin` | `{"enabled": true, "server_ip": "192.168.1.10"}` |

Ein Gerät per API eintragen: `POST /api/v1/owndevices` mit einem Schlüssel mit Recht `admin` im
`Authorization`-Kopf und dem JSON-Körper `{"name": "Router", "address": "192.168.1.1", "kind": "ntp"}`.
