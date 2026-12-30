# Einstellungen

Fast alles stellst du im Dashboard unter **Einstellungen** ein. Umgebungsvariablen setzen nur die Startwerte:
Was du im Dashboard speicherst, hat Vorrang. Ausnahme sind Benutzer und Passwort, dort gewinnt die Umgebung.

## Speichern

- **Suche:** Das Feld oben findet jede Einstellung, auch über den Namen der Variable. „nur Geänderte“ zeigt, was vom
  Standard abweicht.
- **Vorschau:** zeigt vor dem Speichern, welche Zeilen sich in `chrony.conf` und `ptp4l.conf` ändern.
- **Neustart:** Die Speicherleiste sagt, ob die Zeitdienste neu starten. Das dauert wenige Sekunden.
- **Prüfung:** Würde chronyd die neue Konfiguration ablehnen, speichert ntp-gui sie nicht und nennt den Grund.
- **Zurücksetzen:** stellt den Standard ein, auch gegen einen Wert aus der Compose-Datei. Wirkt mit „Speichern“.
- **Nur Einstellungen übertragen** (Reiter Sichern) exportiert die Werte als JSON, ohne Passwort.

Die Werte liegen in `/var/lib/chrony/ntp-gui/settings.json`. `/var/lib/chrony` muss deshalb auf einem **Volume** liegen
und beschreibbar sein. Sonst sind sie nach dem Neuerstellen des Containers weg.

Eine eigene `/config/chrony.conf` oder `/config/ptp4l.conf` ersetzt die erzeugte Datei ganz. ntp-gui ignoriert dann alle
NTP- bzw. PTP-Einstellungen.

### Ungültige Werte

Ist eine gespeicherte Einstellung beim Start ungültig, startet ntp-gui ohne diesen Wert und meldet das. Ausgenommen sind
Schutzeinstellungen: Bind-Adresse, erlaubte und ausgenommene Netze, Ratelimit. Lehnt chronyd eine davon ab, startet der
Container nicht.

### Schutzmodus: `settings.json` nicht lesbar

Ist die Datei beschädigt, macht ntp-gui nicht still mit Standardwerten weiter. Sonst wäre auch dein Passwort weg.

- Das Dashboard antwortet mit 503 „Einstellungen nicht lesbar“, auch für API und `/metrics`. `/healthz` geht weiter. Mit
  `WEB_USER`/`WEB_PASSWORD` aus der Umgebung kommst du hinein, Speichern bleibt gesperrt.
- Der Zeitserver antwortet nur Netzen aus `ALLOW_NETWORKS` und begrenzt Anfragen „streng“. Ohne die Variable antwortet
  er niemandem.

So stellst du den letzten funktionierenden Stand wieder her:

```sh
docker compose exec -u ntpgui ntp-gui cp /var/lib/chrony/ntp-gui/settings.json.bak /var/lib/chrony/ntp-gui/settings.json
docker compose restart
```

Das Dashboard entsperrt sich sofort, der Zeitserver nach dem Neustart. Die beschädigte Datei bleibt als
`settings.json.defekt-<Zeit>` liegen, wenn du sie im Dashboard ersetzt; höchstens drei davon.

**Vorsicht:** Löschst du `settings.json`, beginnt alles mit Standardwerten, auch ohne Passwort. Setz vorher
`WEB_USER`/`WEB_PASSWORD` oder `WEB_REQUIRE_AUTH=true`.

## Zeitquellen und Zeitserver

| Variable | Standard | Bedeutung |
|---|---|---|
| `NTP_POOLS` | `pool.ntp.org` | Pools, mit Komma getrennt |
| `NTP_SERVERS` | – | Einzelne Server |
| `NTP_NTS_SERVERS` | – | Server mit NTS, etwa `ptbtime1.ptb.de` |
| `NTP_PEERS` | – | Gleichberechtigte Zeitserver, etwa ein zweiter ntp-gui |
| `NTP_MINSOURCES` | `1` | So viele Quellen müssen übereinstimmen, bevor die Uhr gestellt wird |
| `NTP_SERVER_OPTIONS` | `iburst` | chrony-Optionen für alle Quellen |
| `NTP_POOL_MAXSOURCES` | `4` | Server je Pool |
| `ALLOW_NETWORKS` | alle privaten Netze | Wer die Zeit abfragen darf. Bei öffentlichen Adressen gelten [strengere Standards](#öffentlich-erreichbarer-zeitserver). |
| `DENY_NETWORKS` | – | Ausgenommene Netze |
| `SERVE_UNSYNCED` | `true`, öffentlich `false` | Auch ohne Quelle Zeit ausliefern (Inselbetrieb). **Achtung:** Clients halten die frei laufende Uhr dann für gültig. |
| `LOCAL_STRATUM` | `10` | Stratum im Inselbetrieb |
| `LOCAL_ORPHAN` | `false` | Nur für genau zwei Server, sonst nimm [Gemeinsame Zeit](#gemeinsame-zeit): Ohne Internet einigen sie sich auf **eine** Zeit. Beide müssen sich als Quelle haben, `SERVE_UNSYNCED` muss an sein. |
| `NTP_RATELIMIT` | `schonend`, öffentlich `streng` | Anfragen begrenzen: `aus`, `schonend` oder `streng` |
| `NTP_PORT` | `123` | NTP-Port |
| `BIND_ADDRESS` | – | Nur auf dieser Adresse lauschen |
| `NTP_HW_TIMESTAMP` | `false` | Hardware-Zeitstempel für NTP |
| `NTP_HW_TIMESTAMP_INTERFACE` | `*` | Netzwerkkarte dafür, `*` = alle geeigneten |
| `CLIENTLOGLIMIT` | `2097152` | Speicher in Bytes für die Client-Liste, reicht für etwa 16 000 Adressen. Ist er voll, fallen die ältesten heraus. |
| `MAKESTEP` | `1.0 3` | Uhr springen lassen: ab 1 s Abweichung, bei den ersten 3 Messungen |
| `MAXUPDATESKEW` | `100.0` | `maxupdateskew` von chrony in ppm |
| `LEAPSECLIST` | `/usr/share/zoneinfo/leap-seconds.list` | Liste der Schaltsekunden. Eine eigene geht unter `/config/`, leer schaltet die Ankündigung ab. |
| `LEAPSECTZ` | – | Alte Alternative über eine Zeitzone. `right/UTC` gibt es im Image nicht mehr. |
| `DISABLE_CLOCK_CONTROL` | `auto` | `true`: Uhr nie stellen. Sonst stellt chronyd sie, wenn `SYS_TIME` vorhanden ist. |
| `CHRONY_LOG` | – | chrony-Protokolle unter `/var/log/chrony`, etwa `measurements statistics tracking` |
| `EXTRA_CHRONY_CONF` | – | Weitere Zeilen für `chrony.conf`, mit `\n` getrennt. Wird nicht geprüft. |
| `CUSTOM_CHRONY_CONF` | `/config/chrony.conf` | Pfad einer eigenen `chrony.conf` |
| `NTS_OWN_CA` | `false` | [NTS](nts.md)-Zertifikat selbst ausstellen und erneuern. Eigene Dateien gehen vor. Braucht `/var/lib/chrony` als Volume. |

NTS-Variablen (`NTS_…`) stehen unter [NTS](nts.md#einstellungen), DNS-Variablen (`DNS_…`) unter
[Zeitserver erzwingen](erzwingen.md#dns-für-ntp-gui).

### Gemeinsame Zeit

Für zwei bis fünf eigene Server. Fallen Internet und GPS überall aus, folgen sie einer festen Reihenfolge und behalten
dieselbe Zeit. Geräte bekommen dann eine gemeinsame, aber **ungeprüfte** Zeit. Ab Werk ist das aus.

1. Trag die Server unter **Meine Server** gegenseitig ein, siehe [Status für meine Server](api.md#status-für-meine-server).
   Alle brauchen mindestens Version 1.17.
2. Stell auf dem Server mit der besten Quelle in der Karte **Gemeinsame Zeit** Platz 1 ein und klick auf **Übernehmen**.
3. Warte eine Minute. Klick auf dem nächsten Server bei Server 1 auf **Als Zeitquelle nutzen**. Die Karte schlägt Platz 2 vor.
   Prüf die Vorschau und klick auf **Übernehmen**.
4. Der dritte bekommt Platz 3 und nutzt Server 1 und 2. So geht es bis Platz 5 weiter.

**Rückgängig** stellt den vorigen Stand wieder her. Dieselben Werte stehen unter **Einstellungen → LAN-Server** (Erweitert)
als **Platz bei gemeinsamer Zeit** und **Server mit kleinerem Platz**.

ntp-gui prüft beim Speichern, ob die eingetragenen Server antworten und zusammenpassen. Passt später etwas nicht mehr, erscheint der
Hinweis „Reihenfolge der Server prüfen“. Geändert wird dann nichts von selbst.

- **Starten alle Server ohne Internet und GPS neu, liefert keiner Zeit.** Freilaufzeit gibt es erst, wenn die Uhr seit dem Start von
  chronyd einmal gestellt war. So kann ein neu gestarteter Server mit falscher Uhr nicht die Führung übernehmen.
- Speichern startet chronyd neu. Platz 1 schweigt danach während eines Ausfalls. Ändere die Plätze also nicht mitten in einem Ausfall.
- Gib jedem Server mindestens drei eigene Netzquellen. Läuft ein Server mit kleinerem Platz frei, folgen die anderen dann weiter ihren
  eigenen Quellen. Hat er GPS mit PPS oder PTP, dürfen sie ihm folgen.
- **Grenze:** Das gilt nur, solange der größte mögliche Fehler der eigenen Quellen unter etwa ± 80 ms liegt, bei Stratum 3 unter ± 70 ms.
  Darüber, etwa per Satellit oder schlechtem Mobilfunk, folgt chrony dem frei laufenden Server. ntp-gui zeigt dann Inselbetrieb, und
  `/readyz` meldet `503`.
- Ab Platz 2 schreibt ntp-gui dafür `stratumweight 0.01` und `combinelimit 0`. chrony folgt dann nur der besten Quelle und mittelt nicht
  mehr. Die übrigen stehen auf „nicht kombiniert“, das ist normal. Ein GPS ohne PPS gilt mit mindestens ± 60 ms, damit gute Netzquellen
  vorn bleiben.
- **Auch ohne Quelle Zeit ausliefern** muss an sein. Das Stratum im Freilauf ist 10 für Platz 1 bis 14 für Platz 5, `LOCAL_STRATUM` gilt
  dann nicht.
- Nicht zusammen mit `LOCAL_ORPHAN`. Eine Umgebungsvariable gibt es für die Plätze nicht.
- Liegt ein Dashboard hinter einem Reverse Proxy, trag beim Eintrag unter „Meine Server“ die **NTP-Adresse** ein.
- Geprüft ist das Verhalten mit Containern auf einem Rechner. Wie weit wirklich auseinanderlaufende Uhren sich angleichen, ist damit
  nicht gemessen.

### Öffentlich erreichbarer Zeitserver

Ab Werk antwortet ntp-gui nur privaten Netzen. Für einen Server im Internet öffnest du `ALLOW_NETWORKS` bewusst. Nimm
dafür die Vorlage [`docker-compose.vps.yml`](../../docker-compose.vps.yml) und die [VPS-Anleitung](../integrationen/vps.md).

Stehen öffentliche Adressen in `ALLOW_NETWORKS` (`all`, `0.0.0.0/0`, ein Provider-Netz), gelten andere Standards:

- **Ratelimit „streng“:** je Adresse im Mittel eine Anfrage alle 2 s und ein NTS-Schlüsselaustausch alle 8 s. Darüber
  antwortet chrony nur noch auf jede vierte Anfrage. Sonst gilt „schonend“: gebremst wird erst über 4 Anfragen je Sekunde.
- **Kein Inselbetrieb:** Fallen die Quellen aus, weichen Clients auf andere Server aus.
- Die Übersicht und das Log melden „Zeitserver für alle Adressen offen“ und was noch fehlt.

**Viele Geräte hinter einer Adresse** (NAT, Docker-Gateway) teilen sich das Ratelimit. „schonend“ reicht im
Dauerbetrieb für etwa 250 Geräte. Starten viele gleichzeitig neu, etwa nach einem Stromausfall, bremst chrony kurz. Dann
hilft `network_mode: host` oder „aus“.

**Docker-Gateway statt echter Adressen:** Im Bridge-Netz sieht chrony oft nur das Gateway, etwa `172.17.0.1`. Diese
Adresse gilt als privat, damit kommen auch Anfragen aus dem Internet durch. Abhilfe: `network_mode: host`, oder im
Docker-Daemon `"userland-proxy": false` und IPv6 über ip6tables.

**NTS (TCP 4460):** Das Ratelimit begrenzt nicht die gleichzeitigen Verbindungen. Begrenze sie in der Firewall oder im
Reverse Proxy, ein Beispiel steht in der [VPS-Anleitung](../integrationen/vps.md#1-firewall).

## GPS

| Variable | Standard | Bedeutung |
|---|---|---|
| `GPS_ENABLE` | `false` | GPS verwenden |
| `GPS_DEVICE` | `/dev/ttyACM0` | Gerätepfad |
| `GPS_SPEED` | – | Feste Baudrate, nur für serielle Empfänger |
| `GPS_OFFSET` | `0.0` | Korrektur der festen Verspätung in Sekunden |
| `GPS_AUTOCAL` | `auto` | [Automatische Kalibrierung](gps.md#automatisch-kalibrieren): `auto`, `suggest` oder `off` |
| `GPS_AUTOCAL_MAX_STEP_MS` | `5.0` | Größter Kalibrierschritt in ms (0,1–50) |
| `GPS_AUTOCAL_MIN_HOURS` | `6.0` | Mindest-Messdauer in Stunden (0,5–168) |
| `GPS_BOUND_MODE` | `measured` | [Max. Fehler ohne PPS](gps.md#gps-ohne-pps): `measured` (gemessen) oder `manual` |
| `GPS_DELAY` / `GPS_PRECISION` | `0.2` / `1e-1` | Angenommene Unsicherheit und Auflösung in Sekunden. Ohne PPS nur mit `manual`. |
| `GPS_SELECT` | `auto` | Rolle: `auto`, `prefer` (bevorzugen) oder `noselect` (nur beobachten) |
| `GPS_PPS_DEVICE` | – | PPS-Gerät, etwa `/dev/pps0` |
| `GPS_PPS_POLL` | `3` | Abfrageintervall des PPS (2^n s) |
| `GPS_PPS_OPTIONS` | – | Weitere chrony-Optionen für PPS |
| `GPS_PPS_SHM` | `false` | PPS über gpsd statt direkt (Segment `GPS_PPS_SHM_UNIT`, Standard `1`) |
| `GPS_POLL` / `GPS_FILTER` | `3` / `3` | Abfrageintervall (2^n s) und Medianfilter |
| `GPS_REFID` | `GPS` | Name in der Quellenliste |
| `GPS_REFCLOCK_OPTIONS` | – | Weitere chrony-Optionen für GPS |
| `GPS_SHM_UNIT` | `0` | Speichersegment zwischen gpsd und chrony |
| `GPS_OPTIONS` | – | Weitere Argumente für gpsd, etwa `-b` für nur lesen |
| `GPS_WAIT_SECONDS` | `10` | So lange beim Start auf das Gerät warten |
| `GPS_SHOW_POSITION` | `false` | Koordinaten im Dashboard anzeigen |
| `GPSD_HOST` / `GPSD_PORT` | `127.0.0.1` / `2947` | Wo das Dashboard gpsd abfragt. Dient nur der Anzeige, Zeit kommt so nicht an. Von einem anderen Rechner käme die Position im Klartext durchs Netz. Dafür gibt es [GPS im Netz](../integrationen/gps-im-netz.md). |
| `GNSS_GUARD` | `report` | [Störungserkennung](gps.md#störungen-erkennen): `off`, `report` (melden) oder `lock` (automatisch sperren) |
| `GNSS_NOTIFY` | `stoerung` | Benachrichtigen ab: `stoerung`, `warnung` oder `hinweis` |

PTP-Variablen (`PTP_…`, `PHC…`) stehen unter [PTP](ptp.md#einstellungen).

## Clients

| Variable | Standard | Bedeutung |
|---|---|---|
| `CLIENTMON` | `true` | [Uhren der Clients beobachten](clients.md#wie-genau-gehen-die-uhren) |
| `CLIENTS_ALARM_MS` | `0` | Alarm ab dieser Abweichung in ms, `0` = aus |
| `CLIENTS_RDNS` | `false` | Client-Namen per DNS nachschlagen. Nur private Adressen, nur über private DNS-Server. |
| `CLIENTS_NEW_DEVICE_ALARM` | `false` | Neue Geräte melden, nach 24 h Lernzeit, höchstens 5 je Stunde |
| `ENFORCE_HOSTNAMES` | – | Weitere Namen für [Zeitserver erzwingen](erzwingen.md), höchstens 50 |

## Dashboard

| Variable | Standard | Bedeutung |
|---|---|---|
| `WEB_PORT` / `WEB_BIND` | `8080` / `0.0.0.0` | Port und Adresse. `::` nimmt IPv4 und IPv6 an. Mit einer einzelnen anderen Adresse schlägt der Docker-Healthcheck fehl, er fragt `127.0.0.1`. |
| `WEB_TITLE` | `NTP / PTP Time Server` | Titel |
| `WEB_USER` / `WEB_PASSWORD` | – | [Anmeldung](zugang.md). Nur Passwort gesetzt: Benutzer ist `admin`. Nur Benutzer gesetzt: Dashboard gesperrt. |
| `WEB_PASSWORD_FILE` | – | Passwort aus einer Datei, etwa einem Docker Secret. Vorrang vor `WEB_PASSWORD`, siehe [Zugang](zugang.md#passwort-aus-einer-datei). |
| `WEB_REQUIRE_AUTH` | `false` | `true`: Ohne Passwort bleibt das Dashboard gesperrt. Pflicht im Internet. |
| `WEB_ALLOWED_HOSTS` | – | Weitere [erlaubte Namen](zugang.md#erlaubte-namen) ohne Passwort. `*` schaltet den Schutz ab. |
| `TRUSTED_PROXIES` | – | Adressen deiner Reverse Proxys, siehe [HTTPS](zugang.md#https) |
| `WEB_READONLY` | `false` | Alle Änderungen sperren, auch die der automatischen Kalibrierung |
| `WEB_MAX_CONNECTIONS` | `200` | Höchstzahl offener Verbindungen, mindestens 8. Eine Adresse bekommt höchstens ein Achtel davon, aber mindestens 8. Ein `pids-limit` des Containers muss deutlich über diesem Wert + 64 liegen. |
| `WEB_REFRESH_SECONDS` | `5` | Aktualisierung im Browser |
| `WEB_ACCESS_LOG` | `false` | Zugriffe protokollieren |
| `CLOCK_PUBLIC` | `false` | [Vollbild-Uhr ohne Anmeldung](uhr.md#ohne-anmeldung). Nicht einschalten, wenn das Dashboard aus dem Internet erreichbar ist. |
| `HISTORY_INTERVAL` | `10` | Messintervall in Sekunden |
| `HISTORY_DAYS` | `30` | Tage im Verlauf (1–3650). Geschrieben wird alle 5 Minuten, das schont SD-Karten. |
| `HISTORY_SIZE` | – | Feste Obergrenze an Messpunkten, etwa `8640` |
| `TEMP_SENSOR` | `auto` | Temperatursensor: `auto`, `off` oder eine Kennung von der Seite Uhrqualität |
| `NOTIFY_DASHBOARD_URL` | – | Adresse des Dashboards für Links in Benachrichtigungen |
| `NOTIFY_LAN_ADDRESSES` | `false` | LAN-Adressen in Nachrichten nennen |
| `OUTBOUND_TARGETS` | `lan` | Erlaubte Ziele für alles, was ntp-gui sendet: `lan` (Internet und eigenes Netz), `loopback` (zusätzlich der eigene Rechner) oder `public` (nur Internet, für einen VPS). Link-local- und Metadaten-Adressen sind immer gesperrt. |
| `FEDERATION_TITLE` | `false` | Titel im [Status für meine Server](api.md#status-für-meine-server) und bei MQTT mitsenden |
| `METRICS_GROUP_NAMES` | `false` | Namen der Client-Gruppen in `/metrics`. Standard ist nur die Kennung, denn Namen verraten oft Räume oder Orte. |
| `READY_MAX_ERROR_MS` | `100` | [`/readyz`](betrieb.md#readyz): größter erlaubter Fehler in ms |
| `BACKUP_BEFORE_UPDATE` | `true` | [Sicherung vor einem Update](sichern.md#vor-einem-update) |
| `UPDATE_CHECK` | `false` | [Update-Hinweis](../../README.md#update-hinweis-opt-in): einmal am Tag GitHub fragen |
| `AUTOPILOT_MODE` | `suggest` | [Autopilot](betrieb.md#autopilot): `off`, `suggest` oder `auto` |
| `NTPGUI_LOGTEE` | `1` | `0` schaltet die Log-Kopie für die Seite Diagnose ab |

Lebenszeichen, MQTT, Benachrichtigungskanäle, Uhr-Profile und die nächtliche Sicherung gibt es nur im Dashboard. Nur per
Umgebung gehen Port, Bind-Adresse, Zugang, `WEB_READONLY`, `WEB_REQUIRE_AUTH`, `WEB_ALLOWED_HOSTS`, `WEB_ACCESS_LOG`,
`WEB_MAX_CONNECTIONS`, `OUTBOUND_TARGETS`, `HISTORY_DAYS`, `HISTORY_SIZE`, `BACKUP_BEFORE_UPDATE`,
`DISABLE_CLOCK_CONTROL`, `CLIENTLOGLIMIT`, `MAXUPDATESKEW`, `CHRONY_LOG`, die Variablen mit `EXTRA_`, `CUSTOM_`, `GPSD_`
und `NTPGUI_`, dazu `GPS_OPTIONS`, `GPS_SHM_UNIT`, `GPS_PPS_SHM_UNIT`, `GPS_WAIT_SECONDS` und die Expertenwerte für PTP.

Der Healthcheck liest `WEB_PORT` selbst. Bei einem anderen Port musst du ihn nicht anpassen.
