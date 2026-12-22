# Eigene Geräte regelmäßig prüfen

ntp-gui prüft auf Wunsch, ob die Uhren von Router, NAS oder Raspberry Pi richtig gehen und ob sie ihre Zeit von
ntp-gui holen. Auf den Geräten installierst du nichts. Du findest das unter **Clients → Eigene Geräte**.

## Einschalten

1. **Gerät eintragen:** Name, Adresse und Art.
2. **Adresse dieses Servers** eintragen: die LAN-Adresse, unter der die Geräte ntp-gui erreichen. Ohne sie kann
   ntp-gui im Docker-Bridge-Netz nicht erkennen, ob ein Gerät ihm folgt.
3. **Regelmäßig prüfen** einschalten.

Standard ist **aus**. Ohne Schalter oder ohne Gerät sendet ntp-gui nichts.

## Die zwei Arten

### NTP-Server

Für Geräte, die selbst Zeit liefern: Router, NAS oder ein weiterer Zeitserver. ntp-gui stellt eine NTP-Anfrage,
höchstens alle **64 s**. Du siehst:

- **Abweichung** zu ntp-gui (positiv: das Gerät geht vor)
- **Stratum** und **Zeitquelle** des Geräts
- ob es antwortet

### Linux mit chrony

Für Linux-Rechner mit chrony. ntp-gui ruft höchstens alle **5 min** nur diese beiden lesenden Befehle auf:

```
chronyc -h <IP des Geräts> -c -n tracking
chronyc -h <IP des Geräts> -c -n sources
```

Damit chrony auf dem Gerät antwortet, braucht seine `chrony.conf` zwei Zeilen. Die Kachel zeigt sie mit den
richtigen Adressen zum Kopieren:

```
# /etc/chrony/chrony.conf (bzw. /etc/chrony.conf) auf dem Gerät
bindcmdaddress <IP-des-Geräts>
cmdallow <IP-dieser-Instanz>
```

Danach im Terminal des Geräts, nicht in der `chrony.conf`:

```
sudo systemctl restart chrony   # bzw. chronyd
```

Was das bewirkt:

- chrony antwortet auf **UDP 323** im LAN, aber **nur der Adresse von ntp-gui**. Ändern kann ntp-gui dort nichts,
  aus dem Netz geht nur Lesen.
- **Achtung:** `bindcmdaddress` ersetzt die bisherige IPv4-Adresse `127.0.0.1`. Programme auf dem Gerät, die chrony
  dort abfragen (`chronyc` ohne root, chrony_exporter, Telegraf), stellst du auf `::1` um. Oder du nimmst die
  LAN-Adresse und gibst sie zusätzlich mit `cmdallow` frei.
- Mit Firewall gibst du UDP 323 nur für ntp-gui frei, z. B. mit nftables:
  `nft add rule inet filter input ip saddr <IP-dieser-Instanz> udp dport 323 accept`.

Die **Abweichung** meldet hier chrony auf dem Gerät selbst. ntp-gui misst sie nicht.

## Was die Kachel zeigt

- **Ampel:** grün in Ordnung. Gelb: Abweichung über der Toleranz, keine gültige Zeit oder „folgt nicht ntp-gui“.
  Rot: nicht erreichbar.
- **Abweichung** mit Toleranz (Standard **10 ms**, je Gerät einstellbar) und Verlauf über 24 Stunden oder 7 Tage.
- **Folgt ntp-gui?** Auch deine anderen Server zählen. Für Geräte mit eigener Quelle, z. B. GPS, schalte „Soll
  ntp-gui folgen“ aus.
- **veraltet:** Das letzte Ergebnis ist älter als drei Intervalle (mindestens 15 min).

## Ereignisse und Benachrichtigungen

Gemeldet wird nach **zwei Prüfungen in Folge**. Klappt es wieder, folgt eine Entwarnung mit „behoben“. Alle Meldungen
haben die Stufe Warnung und die Art **Eigene Geräte** (`device`):

- Eigenes Gerät d3 nicht erreichbar
- Eigenes Gerät d3: Abweichung über Toleranz (…)
- Eigenes Gerät d3 hat keine gültige Zeit
- Eigenes Gerät d3 folgt nicht ntp-gui

Meldungen und Metriken nennen nur das Kürzel `d1` bis `d64` von der Kachel, nie Name oder Adresse.

## Prometheus

```
ntpgui_own_device_up{device="d1"} 1
ntpgui_own_device_offset_seconds{device="d1"} 0.00042
ntpgui_own_device_follows{device="d1"} 1
```

Ist die Prüfung aus oder ein Ergebnis veraltet, fehlen die Zeilen.

## Grenzen und Schutz

- **Nur das eigene Netz:** private Adressen und VPN (auch Tailscale `100.64.0.0/10`). Öffentliche Adressen lehnt
  ntp-gui ab, den eigenen Rechner erlaubt nur `OUTBOUND_TARGETS=loopback`. Mit `OUTBOUND_TARGETS=public` prüft
  ntp-gui keine Geräte.
- **Gebremst:** höchstens 64 Geräte und eine Prüfung je Sekunde. ntp-gui sucht nicht selbst nach Geräten.
- **Nur zur Anzeige:** Die Ergebnisse werden nie zur Zeitquelle.
- **Daten:** Namen und Adressen bleiben in der lokalen Datenbank. Die Geräteliste ist **nicht in der Sicherung**.
  Nach einem Umzug trägst du sie neu ein. Im Diagnosepaket stehen nur Kürzel, Art und Zustand.

## API

| Methode | Pfad | Recht | Wirkung |
|---|---|---|---|
| GET | `/api/v1/owndevices?range=86400` | `read` | Geräte, Zustand, Verlauf (`range` 86400 oder 604800) |
| POST | `/api/v1/owndevices` | `admin` | Gerät eintragen (ohne `id`) oder ändern (mit `id`) |
| POST | `/api/v1/owndevices/delete` | `admin` | Gerät entfernen (`{"id": …}`) |
| POST | `/api/v1/owndevices/config` | `admin` | `{"enabled": true, "server_ip": "192.168.1.10"}` |

Beispiel zum Eintragen: `{"name": "Router", "address": "192.168.1.1", "kind": "ntp"}`.
