# API

`/api/v1` ist die stabile Schnittstelle für Skripte. Innerhalb von 1.x fallen keine Pfade und Felder weg. `GET /api/v1` listet
Endpunkte mit Methode, Beschreibung und nötigem Recht. Die älteren Pfade unter `/api/…` gehen weiter.

## API-Schlüssel

Leg unter **Einstellungen → Dashboard & Zugang → API-Schlüssel** je Anwendung einen eigenen Schlüssel an. So kannst du ihn
einzeln widerrufen.

| Recht | Darf |
|---|---|
| **nur lesen** (`read`) | alle `GET`-Endpunkte, auch `/metrics` und das Diagnosepaket, aber keine Sicherung |
| **lesen und verwalten** (`admin`) | zusätzlich alles ändern und Sicherungen abholen |
| **nur On-Air-Signal der Uhr** (`clock`) | nur `POST /api/v1/clock/signal` |
| **nur Status für meine Server** (`summary`) | nur `GET /api/v1/summary` |
| **nur Statusabfrage (Monitoring)** (`check`) | nur `GET /api/v1/check` |
| **nur Sicherung abholen** (`backup`) | nur `GET /api/v1/backup` und `GET /api/v1/backup/list` |

Passwort ändern, Schlüssel verwalten und die Server-Kennung erneuern geht nur mit Benutzer und Passwort, nie mit einem Schlüssel.

Der Schlüssel (`ntpg_…`) wird **nur einmal** angezeigt, gespeichert ist nur sein Hash. Über `http://` geht er lesbar durchs Netz.
Nimm also [HTTPS](zugang.md#https) oder ein Netz, dem du vertraust.

```bash
TOKEN=ntpg_…

# Zustand lesen
curl -s -H "Authorization: Bearer $TOKEN" http://<host>:8080/api/v1/status

# Warnungen der letzten Stunde
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://<host>:8080/api/v1/events?since=$(( $(date +%s) - 3600 ))&level=warn"

# Zeitdienste neu starten (Recht „lesen und verwalten“)
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{}' http://<host>:8080/api/v1/reload

# „ON AIR“ für eine Stunde (Recht „nur On-Air-Signal der Uhr“)
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"state": "on_air", "ttl": 3600}' http://<host>:8080/api/v1/clock/signal
```

`POST` braucht immer `Content-Type: application/json`. Ohne API-Schlüssel ist zusätzlich der Kopf `X-NTP-GUI` nötig.

## Endpunkte

Alle Pfade gehen auch unter `/api/v1/…`. Ändern braucht `admin`, Lesen `read`, wenn nichts anderes dabeisteht.

**Zustand und Verlauf**

| Pfad | Inhalt |
|---|---|
| `/api/status` | gesamter Zustand mit Hinweisen |
| `/api/history?range=3600&points=600` | Verlauf, auch als [CSV](uhrqualitaet.md#csv-export) |
| `/api/report?von=…&bis=…` | [Bericht](uhrqualitaet.md#bericht) |
| `/api/history/days` | Werte je Tag für den [Jahreskalender](uhrqualitaet.md#jahreskalender) |
| `/api/timeline`, `/api/timeline/markers`, `/api/timeline/at?t=` | „Heute“-Zeitleiste, Ereignisse für Diagramme, Zustand zu einem Zeitpunkt |
| `/api/overview/day` | Diagramme der Übersicht: 24 h in 5-Minuten-Schritten, Anfragen je Stunde und Tag |
| `/api/events?since=&kinds=&level=` | Ereignisprotokoll |
| `/api/logs?lines=500&q=&level=warn` | Container-Log, mit `minute=<Unix-Zeit>` nur um diese Minute |
| `/api/v1/sources/report?days=7` | [Quellen-Bewertung](uhrqualitaet.md#quellen-bewertung), auch `days=30` |
| `/api/temperature`, `/api/leap`, `/api/clockquality/allan` | Temperatur, Schaltsekunden, Allan-Abweichung |
| `/api/holdover` | Freilauf-Test. `POST` startet oder bricht ab. |
| `/api/loops` | erkannte Schleifen |
| `/api/netgps` | [GPS im Netz](../integrationen/gps-im-netz.md): Geräte, Zustand, Hinweise. `POST {"action": "check", "address": …, "kind": "ntpgui", "link": "lan"}`, auch `"apply"`, `"count"`, `"observe"`, `"remove"` und `"undo"`. Geht es nicht, kommt 409 mit `reason`. |
| `/api/autopilot` | [Autopilot](betrieb.md#autopilot): Stufe, Bestand, Vorschläge, Protokoll. `POST {"action": "apply", "id": …}`, auch `"dismiss"` oder `"undo"`. |

**GPS, Hardware und DNS**

| Pfad | Inhalt |
|---|---|
| `/api/gps/calibration?window=21600` | Vorschlag aus den letzten Sekunden, `window=0` = ganzer Verlauf |
| `/api/gps/autocal` | automatische Kalibrierung. `POST /api/gps/autocal/rollback` macht die letzte rückgängig. |
| `/api/gps/quality`, `/api/gps/antenna` | Empfang und Antennen-Test. `POST /api/gps/antenna`, `POST /api/gps/bound` |
| `/api/gnss` | Störungserkennung. `POST {"action": "lock"}` oder `"unlock"` sperrt oder gibt frei. |
| `/api/hardware`, `/api/devices` | Hardware-Check (`?refresh=1` prüft neu) und gefundene Geräte |
| `/api/dns` | DNS für ntp-gui |

**Clients**

| Pfad | Inhalt |
|---|---|
| `/api/clients/overview`, `/api/clients/offsets`, `/api/clients/detail?ip=&range=` | Netzüberblick, Abweichungen, ein Gerät |
| `/api/clients/devices` | Geräteliste: jedes Gerät einmal, mit Adressen, Messwert, Alarmen, Prüfung und Vorschlag. `detail` nimmt statt `ip=` auch `id=` daraus |
| `POST /api/clients/devices` | [Geräte ändern](#geräte-ändern) |
| `/api/clients/groups?by=group`, `/quality`, `/rules`, `/pass?ip=` | Gruppen (auch `vlan`, `software`), Uhrgüte, Regeln, Steckbrief (`&share=1` = gefiltert) |
| `/api/clients/troubleshoot?ip=` | „Mein Gerät bekommt keine Zeit“ |
| `POST /api/clients/outputcheck` | [Ausgabe vom Gerät prüfen](../integrationen/ausgabe-pruefen.md#api), Recht `read` |
| `/api/v1/clients/config` | [Konfigurator](../integrationen/clients-einrichten.md#api) |
| `POST /api/clients/meta`, `/probe`, `/groups`, `/groups/delete`, `/rules` | Name und Notiz, aktiv nachmessen, Gruppen, Regeln |
| `/api/v1/owndevices` | [Eigene Geräte](../integrationen/eigene-geraete.md#api) |
| `/api/enforce/snippets`, `/api/enforce/check` | Zeitserver erzwingen: Anleitungen und Prüfung |

**NTS-Zertifikat**

| Pfad | Inhalt |
|---|---|
| `/api/nts/certificate` | Herkunft, Zustand, Namen und Ablauf, nie ein Schlüssel. `POST` nimmt `action`: `create` (mit `name`), `select` (mit `id` und `scanned` aus `found`), `off` oder `scan`. |
| `/api/nts/ca.crt` | Zertifikat der eigenen Stelle für deine Geräte |
| `/api/nts/found` | Ergebnis der Suche nach vorhandenen Zertifikaten, Recht `admin` |
| `POST /api/nts/replace` | `{"confirm": true}` stellt alles neu aus. Nur mit Benutzer und Passwort, einmal je Minute. |

Lehnt ntp-gui ab, steht der Grund in `reason`: `name_missing`, `source_fixed`, `config_locked`, `stale_scan` oder
`password_required`.

**Einstellungen und Betrieb**

| Pfad | Inhalt |
|---|---|
| `/api/settings` | Einstellungen, `POST` speichert. Dazu `/preview`, `/reset`, `/import`, `/export` und `/notes`. |
| `/api/config` | erzeugte `chrony.conf` und `ptp4l.conf` |
| `/api/reload` | letzter Neustart der Zeitdienste, `POST` löst einen aus |
| `/api/backup`, `/api/backup/list` | [Sicherung](sichern.md), Recht `backup` oder `admin` |
| `POST /api/restore/preview`, `/apply`, `/cancel` | Wiederherstellen |
| `/api/move` | Umzug auf ein neues Gerät, nur mit Benutzer und Passwort. `POST` auf `/export` lädt die verschlüsselte Datei, `/upload`, `/open` und `/apply` spielen sie ein. Dazu `/nts`, `/cancel` und `/close`. Mit `"without_nts": true` bleibt beim Export das NTS-Zertifikat weg. |
| `/api/diagnostics/preview`, `/bundle` | Diagnosepaket |
| `/api/recording` | Aufzeichnung: `POST {"seconds": 300}` startet, `{"action": "stop"}` stoppt |
| `/api/notify/status` | Zustellung je Kanal, ohne Namen und Adressen |
| `/api/notify` | Kanäle (`admin`). `POST` auf `/channels`, `/channels/delete`, `/test`, `/heartbeat/test`; MQTT testet `POST /api/mqtt/test`. |
| `/api/v1/peers` | Meine Server, `group` ist das Gesamtbild. `POST` trägt ein, `POST /api/v1/peers/delete` entfernt, `POST /api/v1/peers/compare` [vergleicht Einstellungen](#einstellungen-vergleichen). |
| `/api/v1/pings` | [Lebenszeichen empfangen](../integrationen/lebenszeichen-empfangen.md#api). `POST` legt an und ändert. Dazu `/token` und `/delete`. |
| `/api/update` | Update-Hinweis. `POST /api/version/notice` schließt den Hinweis „Was ist neu“ |
| `/api/setup` | Willkommens-Assistent |
| `POST /api/web/proxies/trust` | beobachteten Reverse Proxy eintragen |
| `/api/v1/instance` | zufällige Kennung dieses Servers, nicht aus der Hardware gebildet. **Neu erzeugen** in den Einstellungen ersetzt sie. |
| `/api/auth`, `/api/apikeys`, `/api/apikeys/revoke`, `/api/instance/rotate` | nur mit Benutzer und Passwort |

**Mit eigenem oder ohne Recht**

| Pfad | Inhalt |
|---|---|
| `/api/v1/summary` | [Status für meine Server](#status-für-meine-server) |
| `/api/v1/check` | [Statusabfrage fürs Monitoring](#statusabfrage-fürs-monitoring) |
| `POST /api/v1/clock/signal` | [On-Air-Signal](uhr.md#on-air-signal): `state` ist `on_air`, `rec` oder `off`; `ttl` 1–86400 s |
| `/api/v1/time`, `/api/v1/clock/profile?p=name` | Zeit und Profile für `/clock`, mit `CLOCK_PUBLIC=true` ohne Anmeldung |
| `/ping/<token>`, `/ping/<token>/fail` | [Lebenszeichen](../integrationen/lebenszeichen-empfangen.md#aufrufe) annehmen. Ohne Anmeldung, sonst `404`. |
| `/healthz` | `200`, solange chronyd antwortet. Ohne Anmeldung. |
| `/readyz` | `200` nur, wenn die Zeit stimmt, siehe [/readyz](betrieb.md#readyz). Ohne Anmeldung. |
| `/metrics` | [Prometheus](#prometheus) |

## Geräte ändern

`GET /api/clients/devices` nennt je Gerät eine Kennung (`id`): `d:…` für ein Gerät mit Name oder Regel, `ip:…` für eine Adresse
ohne Namen, `own:…` für ein Gerät, das ntp-gui nur prüft. Nach dem Speichern kann aus `ip:…` ein `d:…` werden, es gilt die `id`
der Antwort. MAC-Adressen stehen nirgends.

`POST /api/clients/devices` nimmt `action` und höchstens 200 `items`, alles oder nichts:

```json
{"action": "update", "items": [{"id": "ip:192.0.2.44", "rev": 1766990000}], "name": "Tablet", "rule": {"silent_h": 6}}
```

| `action` | Wirkung |
|---|---|
| `update` | nur die mitgeschickten Felder: `name`, `note`, `mute`, `auto`, `rule`, `check`, `checks_enabled`, `server_ip`. Ohne `items` ein neues geprüftes Gerät, mit `name` und `check.address` |
| `mute` | `mute`: `true` oder `false` |
| `remove` | Gerät samt Verlauf entfernen |
| `join` | zwei Geräte zusammenlegen. Was das erste hat, gilt. Haben beide Angaben, brauchst du `confirm: true` |
| `split` | `address` abtrennen oder mit `check: true` die Prüfung |
| `confirm`, `reject` | Vorschlag annehmen oder ablehnen, `device` aus dem Vorschlag |

Bei `ip:…` gehört `rev` aus der Liste dazu. Fragt dort inzwischen ein anderes Gerät, kommt `409 DEVICE_CHANGED`. Beim Zusammenlegen
gibt es außerdem `JOIN_CONFLICT` (mit `fields`) und `CHECK_BOTH`, wenn beide geprüft werden.

## Fehlercodes

Jede Fehlerantwort in JSON hat neben dem Text `error` einen festen `code`. Werte in Skripten nur den Code aus, der Text kann sich
ändern. Ausnahmen ohne JSON sind die Anmeldung im Browser (`401`) und unbekannte Methoden wie `PUT` (`501`).

```json
{"error": "Anfrage abgelehnt (nur aus dem Dashboard heraus)", "code": "CSRF"}
```

| Code | Bedeutung |
|---|---|
| `VALIDATION` | Eingabe ungültig (400/422) |
| `PEER_INVALID` | Eintrag unter „Meine Server“ ungültig (422) |
| `PING_INVALID` | Lebenszeichen ungültig oder schon 16 Einträge (422) |
| `NETGUARD_BLOCKED` | Ziel gesperrt, siehe `OUTBOUND_TARGETS` (422) |
| `AUTH` | Anmeldung fehlt, Schlüssel ungültig oder widerrufen, bisheriges Passwort falsch (401/403) |
| `FORBIDDEN_SCOPE` | dem Schlüssel fehlt das Recht in `scope_required` (403) |
| `CSRF` | Anfrage nicht aus dem Dashboard: `X-NTP-GUI`, `Content-Type` oder `Origin` passt nicht (403) |
| `HOST_NOT_ALLOWED` | [Name nicht erlaubt](zugang.md#erlaubte-namen) (403) |
| `READONLY` | `WEB_READONLY=true` (403) |
| `NOT_FOUND`, `METHOD_NOT_ALLOWED`, `CONFLICT`, `TOO_LARGE`, `RATE_LIMITED` | 404, 405, 409, 413, 429 |
| `DEVICE_CHANGED`, `JOIN_CONFLICT`, `CHECK_BOTH` | [Geräte ändern](#geräte-ändern) (409) |
| `INTERNAL`, `NOT_IMPLEMENTED`, `UNAVAILABLE`, `AUTH_SETUP_REQUIRED`, `SETTINGS_UNREADABLE` | 500, 501, 503 |
| `CHRONY_TIMEOUT`, `CHRONY_UNREACHABLE`, `CHRONY_UNSUPPORTED`, `CHRONY_FAILED` | chronyd zu langsam, nicht erreichbar, kennt den Befehl nicht, anderer Fehler |

## Status für meine Server

Betreibst du mehrere ntp-gui, zeigt **Meine Server** alle auf einer Seite. So richtest du es ein:

1. Leg auf dem **anderen** Server einen Schlüssel mit Recht **nur Status für meine Server** (`summary`) an.
2. Trag hier Name, Adresse des Dashboards (etwa `http://192.168.1.20:8080`) und Schlüssel ein. Höchstens 16 Server sind möglich.
3. Sollen sich beide sehen, mach dasselbe umgekehrt.

Alle 60 s fragt ntp-gui dann jeden Server ab und misst im eigenen Netz per NTP die **Abweichung zu diesem Server** (Toleranz ±
1 ms, einstellbar). Ein eingetragener Server wird dadurch **keine** Zeitquelle. Das macht erst
[Gemeinsame Zeit](einstellungen.md#gemeinsame-zeit). Nach zwei Fehlschlägen in Folge kommt ein Ereignis
wie „Mein Server p1 nicht erreichbar“. Namen und Adressen stehen dort nie.

Die Karte **Alle Server** fasst zusammen (`group` in `GET /api/v1/peers`):

- **Bereit** ist ein Server, der das selbst meldet. **Unbekannt** ist er ohne gültige Antwort, nach 180 s oder mit einer Version vor 1.17.
  Widerspricht sich seine Auskunft, etwa bereit und Inselbetrieb, gilt er auch als unbekannt.
- **Fällt ein Server aus**, übernimmt nur einer, der bereit ist und eine eigene Quelle hat. Sonst bleibt Freilaufzeit, falls ein Server
  einen Platz bei [Gemeinsame Zeit](einstellungen.md#gemeinsame-zeit) hat und **Auch ohne Quelle Zeit ausliefern** dort an ist.
  Steht einer deiner Server als normale Zeitquelle unter **Quellen**, zählt er dort als eigene Quelle. Die Aussage zum Ausfall
  kann dann zu gut sein.
- Umschalten müssen deine Geräte selbst. Trag dort alle Server ein. Eine gemeinsame Internetleitung erkennt ntp-gui nicht.
- **Abstand der Uhren** zeigt alle Abweichungen in einem Maßstab, dieser Server steht bei 0. Bei nur zwei Servern bleibt offen, welche
  Uhr falsch geht.
- **Pendel** zeigt dieselben Abstände stark vergrößert, der Maßstab steht dabei. Ohne Messung steht es still.
- **Bewegung** gibt es nur nach einer neuen Messung: Die Linie leuchtet einmal auf, das Pendel schwingt einmal ein. Im verborgenen
  Tab und bei „weniger Bewegung“ steht alles.
- **Vollbild** öffnet die Uhr mit allen Servern für den Wandmonitor, siehe [Vollbild-Uhr](uhr.md#meine-server-auf-dem-wandmonitor).
- Das Gesamtbild steht nur hier und auf der Vollbild-Uhr für Angemeldete, nie in Metriken, MQTT, Bericht, Diagnose oder Sicherung.

Im Einzelnen gilt:

- Ohne Eintrag läuft nichts. Es gibt keinen zentralen Dienst und keine Suche nach Servern.
- Über `http://` geht der Schlüssel nur an Adressen im eigenen Netz. Für andere Orte nimm ein VPN wie WireGuard oder `https://`.
- Mit `OUTBOUND_TARGETS=public` sind private und VPN-Adressen gesperrt.
- Liegt das andere Dashboard hinter einem Reverse Proxy, trag die **NTP-Adresse** des Servers ein. Sonst misst ntp-gui die Uhr des
  Proxys. Erlaubt ist eine feste IP-Adresse im eigenen Netz oder VPN.
- Die Schlüssel stehen nie in der Sicherung. Trag sie auf einem neuen Gerät neu ein.

Die Antwort selbst:

```bash
curl -s -H "Authorization: Bearer $TOKEN" http://<host>:8080/api/v1/summary
# {"schema_version": 1, "verdict": "good", "state": "good", "hints": 0, "stratum": 1,
#  "offset_s": 2e-07, "error_bound_s": 1.2e-06, "reference": "PPS", "gps_fix": true,
#  "holdover": false, "version": "1.21.0", "generated": 1790000000,
#  "ready": true, "own_source": true, "place": null,
#  "nts_own_ca": false}
```

| Feld | Inhalt |
|---|---|
| `schema_version` | Form der Antwort, derzeit `1` |
| `verdict` | Ampel: `good`, `warn`, `crit` |
| `state` | genauer: auch `syncing`, `island` (Inselbetrieb), `down` (chronyd antwortet nicht), `unknown` (nicht ermittelbar) |
| `hints` | Zahl der Warnungen und Störungen, `null` = unbekannt |
| `stratum`, `offset_s`, `error_bound_s` | Stratum, Abweichung und größter möglicher Fehler in Sekunden |
| `reference` | `GPS`, `PPS`, `PTP`, `NTP`, `DCF77`, `REFCLOCK` oder `LOCAL`, nie ein Name |
| `gps_fix`, `holdover` | GPS-Fix und Freilauf, `null` = nicht genutzt oder unbekannt |
| `ready` | bereit wie [`/readyz`](betrieb.md#readyz) |
| `own_source` | Zeit aus einer eigenen Quelle, nicht von einem deiner anderen Server, `null` = unbekannt |
| `place` | Platz bei gemeinsamer Zeit, `1` bis `5`, `null` = keiner |
| `nts_own_ca` | NTS mit [selbst ausgestelltem Zertifikat](nts.md) |
| `version`, `generated` | Version und Zeitpunkt (Unix-Zeit) |
| `title` | Titel des Dashboards, nur mit **Titel im Status mitsenden** (`FEDERATION_TITLE`, Standard aus) und nur ohne Ortsangabe |

Adressen, Position und Einstellungen stehen nie darin.

### Einstellungen vergleichen

**Einstellungen vergleichen** in der Kachel liest einmal `GET /api/v1/settings` des anderen Servers und zeigt, was dort anders ist. Das
passiert nur auf Klick und nur mit Verwaltungsrecht. Der hinterlegte Schlüssel braucht dafür das Recht **nur lesen** (`read`). Er
sieht dann mehr als den Status, etwa Geräte im Netz. Nimm ihn nur, wenn du den Vergleich brauchst.

- Verglichen werden nur Werte ohne Bezug zu Gerät und Netz: Server je Pool, Mindestzahl der Quellen, Rolle und Automatik des GPS,
  Störungserkennung, Alarmschwellen, Aktualisierung, Messintervall und die Grenze für `/readyz`.
- Nie verglichen werden Quellen und andere Adressen, Geräte, Netzwerkkarten, Zugang, Position, eigene Namen, Benachrichtigungen und
  **Gemeinsame Zeit**.
- **Übernehmen** ändert nur diesen Server, einen Wert nach dem anderen. Vorschau, Prüfung und **Rückgängig** sind dabei.
- ntp-gui speichert und protokolliert die Werte des anderen Servers nicht.

`POST /api/v1/peers/compare` mit `{"id": "…"}` liefert `rows` mit `key`, `own`, `other` und `state`: `same`, `differs`, `missing` (dort
unbekannt) oder `invalid`. Bei `ok: false` steht der Grund in `error`: `scope` (dem Schlüssel fehlt `read`), `key` (abgelehnt),
`data` (keine brauchbare Antwort) oder `net` (nicht erreichbar). Häufiger als alle 5 s kommt `429`.

### NTS gegenseitig prüfen

Bieten deine Server [NTS](nts.md#nts-server-für-das-lan) an, schalte beim Eintrag **NTS prüfen** ein. Standard ist aus. ntp-gui
holt dann höchstens stündlich einen NTS-Schlüssel wie ein Client und prüft Ablauf, Name und Kette des Zertifikats.

- Geprüft wird die **NTP-Adresse** oder die Adresse, unter der das Dashboard zuletzt antwortete, immer auf Port 4460 und nur im eigenen
  Netz oder VPN.
- Der Name im Zertifikat muss zum Namen des Dashboards passen. Heißt er anders oder steht dort nur eine IP-Adresse, trag ihn ein.
- Die Prüfung läuft nur, wenn das andere Dashboard antwortet und die eigene Uhr stimmt.
- Vertraut wird den üblichen Zertifizierungsstellen. Ein selbst ausgestelltes Zertifikat meldet ntp-gui als Problem.
- Je Vorfall kommt ein Ereignis wie „Mein Server p1: NTS-Zertifikat ist abgelaufen“. Den Ablauf meldet es 30 Tage vorher, bei
  kurzlebigen Zertifikaten später.

## Statusabfrage fürs Monitoring

`GET /api/v1/check` sagt Nagios, Icinga, Checkmk, Zabbix oder Uptime Kuma in einer Zeile, ob alles in Ordnung ist. Leg dafür einen
Schlüssel mit Recht **nur Statusabfrage (Monitoring)** (`check`) an.

```bash
curl -s -H "Authorization: Bearer $TOKEN" http://<host>:8080/api/v1/check
# OK – synchron, Stratum 1, Referenz PPS | offset=-0.00000023s;-0.1:0.1;-1:1 error_bound=0.0000045s;0.1;1 stratum=1;;;0;16 hints=0;;;0
curl -s -H "Authorization: Bearer $TOKEN" "http://<host>:8080/api/v1/check?format=json"
# {"status": 0, "label": "OK", "text": "synchron, Stratum 1, Referenz PPS", "verdict": "good", ...}
```

`OK` (0), `WARNING` (1) und `CRITICAL` (2) entsprechen der Ampel, `UNKNOWN` (3) heißt nicht ermittelbar. Der HTTP-Status ist immer
`200`. Die Warnschwelle ist `READY_MAX_ERROR_MS`, kritisch ist das Zehnfache. Vorlagen:
[docs/integrationen/monitoring.md](../integrationen/monitoring.md).

## Prometheus

`/metrics` braucht mit Passwort einen Schlüssel mit Recht **nur lesen**:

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

Die wichtigsten Metriken, das [Grafana-Dashboard](../grafana/ntp-gui.json) und die [Alarmregeln](../prometheus/alerts.yml) beschreibt
[Grafana und Prometheus](../integrationen/grafana-prometheus.md).
