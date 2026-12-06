# ntp-gui mit Uptime Kuma überwachen

Drei Monitore, von einfach bis gründlich, und als vierter Weg der Push von ntp-gui selbst. Zusammen merkst du, ob der Container läuft, ob chrony
synchron ist und ob der NTP-Port im Netz wirklich antwortet.

## 1. HTTP-Monitor mit Stichwort auf `/healthz`

`/healthz` braucht keine Anmeldung und antwortet mit `200 {"status": "ok", "chrony": true}`,
solange chronyd Auskunft gibt – sonst mit `503` und `"degraded"`.

| Feld | Wert |
|---|---|
| Monitor-Typ | **HTTP(s) – Keyword** |
| URL | `http://zeitserver.lan:8080/healthz` |
| Keyword | `"ok"` |
| Intervall | 60 s |
| Wiederholungen | 2 (ein kurzer Neustart der Zeitdienste löst dann keinen Alarm aus) |

Das ist derselbe Check, den Docker als Healthcheck nutzt. Er sagt: Dashboard und chronyd
leben. Er sagt **nicht**, ob die Zeit stimmt.

Ob die Zeit stimmt, sagt ohne Schlüssel `/readyz`: `200` nur, wenn chrony synchronisiert ist, eine Quelle
ausgewählt hat und die Fehlerschranke unter der eingestellten Grenze liegt, sonst `503` – Monitor-Typ **HTTP(s)**,
URL `http://zeitserver.lan:8080/readyz`. Mehr dazu in [bereitschaft.md](bereitschaft.md).

## 2. JSON-Abfrage: ist die Zeit synchron?

`/api/v1/time` ist klein und meldet `synchronised`. Mit einem Lese-Schlüssel
(**Einstellungen → Dashboard & Zugang → API-Schlüssel**, Recht **nur lesen**):

| Feld | Wert |
|---|---|
| Monitor-Typ | **HTTP(s) – Json Query** |
| URL | `http://zeitserver.lan:8080/api/v1/time` |
| Json Query | `synchronised` |
| Erwarteter Wert | `true` |
| Header (unter „Headers“) | `{"Authorization": "Bearer ntpg_…"}` |
| Intervall | 60 s, Wiederholungen 5 (nach einem Neustart braucht chrony ein paar Minuten) |

Der Schlüssel geht bei jedem Prüfintervall über die Leitung – über `http://` im Klartext. Nimm
darum einen eigenen Lese-Schlüssel nur für Uptime Kuma (einzeln widerrufbar) und frag entweder
per `https://` über einen Reverse-Proxy (Caddy, Traefik, nginx) oder nur innerhalb eines
vertrauenswürdigen Netzsegments ab. Oft reicht zusätzlich Monitor 3 unten – der braucht gar keinen Schlüssel.

Ist „Vollbild-Uhr ohne Anmeldung“ eingeschaltet, geht `/api/v1/time` auch ohne Schlüssel.
Wer zusätzlich die Genauigkeit überwachen will: Json Query `accuracy < 0.01` (Sekunden),
erwarteter Wert `true` – sofern deine Uptime-Kuma-Version Ausdrücke (JSONata) auswertet.

Statt eines Lese-Schlüssels genügt für Uptime Kuma auch ein Schlüssel mit dem engen Recht **nur Prüf-Endpunkt
(Monitoring)** und der Endpunkt `/api/v1/check` – Json Query `status`, erwarteter Wert `0`, URL
`http://zeitserver.lan:8080/api/v1/check?format=json`. Er meldet dasselbe Gesamturteil wie die Ampel der Übersicht
und darf sonst nichts lesen; Einzelheiten in [monitoring.md](monitoring.md).

## 3. NTP-Monitor: antwortet UDP 123?

Die beiden HTTP-Monitore prüfen das Dashboard, nicht den NTP-Dienst selbst. Eine falsche
Portfreigabe, eine Firewall oder ein belegter Port 123 fallen nur auf, wenn wirklich eine
NTP-Anfrage gestellt wird.

**Mit NTP-Monitor (neuere Uptime-Kuma-Versionen, laut Projekt ab 2.5):** Monitor-Typ **NTP**,
Host `zeitserver.lan`, Port `123`. Uptime Kuma stellt dann eine echte NTP-Anfrage.

**Ohne NTP-Monitor – Push von einem anderen Rechner:** Monitor-Typ **Push** anlegen, die
Push-URL kopieren und auf einem Linux-Rechner im LAN per Cron prüfen lassen (Paket
`ntpsec-ntpdate` bringt `ntpdig` mit):

```bash
# crontab -e   – jede Minute eine NTP-Anfrage, nur bei Antwort ein „up“ an Uptime Kuma
* * * * * ntpdig -t 3 zeitserver.lan >/dev/null 2>&1 && curl -fsS -m 10 "https://kuma.lan/api/push/DEIN_TOKEN?status=up&msg=NTP%20ok" >/dev/null
```

Bleibt der Push aus, meldet Uptime Kuma den Monitor nach dem eingestellten Intervall als
ausgefallen.

## 4. Push von ntp-gui selbst: der Zeitwächter-Ping

Statt Uptime Kuma fragen zu lassen, kann sich ntp-gui auch selbst melden: Monitor-Typ **Push**
anlegen, die Push-URL unter **System → Einstellungen → Dashboard & Zugang → Zeitwächter-Ping (Adresse)**
eintragen. ntp-gui ruft sie jede Minute auf – mit `status=up`, solange alles gut ist, und mit
`status=down`, sobald die Übersicht einen kritischen Hinweis zeigt. Bleibt der Aufruf ganz aus
(Rechner, Container oder Strom weg), meldet Uptime Kuma den Monitor nach dem Heartbeat Interval
als ausgefallen. Das klappt auch, wenn Uptime Kuma ntp-gui nicht erreichen kann (anderes Netz,
Firewall). Einzelheiten, Healthchecks und Datenschutz:
[zeitwaechter.md](zeitwaechter.md).

## Und von innen?

ntp-gui kann Probleme auch selbst melden (Seite **Benachrichtigungen**: ntfy, Gotify, Webhook,
Apprise). Uptime Kuma ergänzt das von außen: Ist der ganze Rechner weg, kann ntp-gui nichts
mehr senden – Uptime Kuma merkt es trotzdem (Monitore 1 bis 3 oder der Zeitwächter-Ping).
