# Betrieb

## Dienste und Neustarts

Ein Supervisor im Container startet und überwacht alle Dienste:

- **chronyd und Dashboard:** Fällt einer aus, beendet sich der Container. `restart: unless-stopped` startet ihn neu.
- **gpsd, ptp4l, phc2sys:** Nur dieser Dienst startet neu, nach 5 s, 15 s, 60 s und dann alle 5 Minuten. NTP läuft weiter.
- **Gerät fehlt:** ntp-gui sucht es alle 30 Sekunden, wenn `/dev` eingehängt ist.

Die Übersicht zeigt den Zustand in der Karte **Dienste**.

**Automatische Neustarts:** Die GPS-Automatik ändert Werte, für die chronyd neu starten muss. ntp-gui sammelt Änderungen zwei
Minuten lang und startet höchstens 4-mal in 24 Stunden neu. Wird der max. Fehler größer, sind bis zu 4 weitere erlaubt. Während
eines Freilauf-Tests wartet es. Was du selbst auslöst, wirkt sofort und zählt nicht mit.

**Mit [anderen Servern](api.md#status-für-meine-server):** Ist gerade keiner davon bereit, wartet ein automatischer Neustart höchstens
30 Minuten und läuft dann trotzdem. Speicherst du selbst etwas, das die Zeitdienste neu startet, fragt das Dashboard vorher nach.
Verhindern kann ein anderer Server einen Neustart nie. Ohne Eintrag unter **Meine Server** bleibt alles wie oben.

## /readyz

`/healthz` sagt nur, ob chronyd antwortet. `/readyz` sagt, ob die Zeit auch stimmt. Das brauchen keepalived, Load-Balancer und
Uptime-Monitore.

| Antwort | Wann |
|---|---|
| `200` | synchron, eine Quelle ausgewählt und der größte mögliche Fehler unter der Grenze |
| `503` | chronyd antwortet nicht (`CHRONY_UNREACHABLE`), nicht synchron, Inselbetrieb (auch der eines Servers, dem dieser folgt), Freilauf oder über der Grenze (`UNAVAILABLE`) |

Die Grenze heißt **/readyz: größter erlaubter Fehler** (`READY_MAX_ERROR_MS`, Standard 100 ms, mit PPS etwa `1`). Beide Adressen
gehen ohne Anmeldung und nennen keine Messwerte. Beispiele: [Bereitschaft](../integrationen/bereitschaft.md).

## Benutzer und Rechte im Container

| Prozess | Benutzer | Rechte |
|---|---|---|
| Supervisor (`entrypoint.sh`) | root | startet die Dienste, erzeugt die Konfiguration |
| `chronyd` | `_chrony` | legt Rechte nach dem Start ab, behält `SYS_TIME` (und `NET_BIND_SERVICE` für den NTP-Port) |
| `gpsd` | `gpsd` | legt Rechte nach dem Öffnen des Geräts ab |
| `ptp4l`, `phc2sys` | root | brauchen `NET_ADMIN` und `SYS_TIME` |
| Dashboard | `ntpgui` | nur `NET_RAW` für die Client-Messung, `NET_BIND_SERVICE` bei Ports unter 1024 |
| DNS-Weiterleiter | `ntpgui` | nur `NET_BIND_SERVICE` für Port 53 |

Das Datenverzeichnis `/var/lib/chrony/ntp-gui` gehört `ntpgui` (UID/GID 990). Denk daran, wenn du Dateien vom Host
zurückkopierst. Das Dashboard führt keine Shell-Befehle aus und prüft jeden Wert, bevor er in eine Konfiguration kommt.

### Capabilities

Die Compose-Vorlagen entfernen alle Rechte und geben nur die nötigen zurück:

| Capability | Wofür |
|---|---|
| `SYS_TIME` | Uhr stellen. Ohne wird die Zeit nur verteilt. |
| `SETUID`, `SETGID` | root-Rechte abgeben. Ohne läuft das Dashboard als root, mit Warnung im Log. |
| `CHOWN`, `FOWNER`, `DAC_OVERRIDE` | Verzeichnisse vorbereiten. **Ohne `DAC_OVERRIDE` startet der Container nicht.** |
| `KILL` | Dienste neu starten. **Ohne wirken gespeicherte Änderungen nicht**, die Dienste laufen unverändert weiter. |
| `NET_BIND_SERVICE` | Port 123 (und 53) mit `network_mode: host` |
| `NET_RAW` | Uhren der Clients messen, PTP über Ethernet |
| `NET_ADMIN` | nur PTP |

**`read_only: true`** geht mit tmpfs für `/run`, `/tmp` und `/var/log` und einem Volume für `/var/lib/chrony`, siehe
[`docker-compose.vps.yml`](../../docker-compose.vps.yml). Für eigene DNS-Server brauchst du dann `dns: [127.0.0.1]`, siehe
[DNS für ntp-gui](erzwingen.md#dns-für-ntp-gui).

## Grenzen

- Beim Speichern antwortet der Zeitserver einige Sekunden nicht, wenn die Zeitdienste neu starten.
- Der Verlauf reicht 30 Tage zurück (`HISTORY_DAYS`). Für länger nimm Prometheus.
- PTP und echte Client-Adressen brauchen das Host-Netzwerk.
- `ts2phc` (PPS direkt in die Netzwerkkarte) unterstützt ntp-gui nicht.
- Hotplug geht nur auf Linux-Hosts.
- „Could not open … socket on [::]“ im Log ist harmlos: Dem Docker-Netz fehlt IPv6.
