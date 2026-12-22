# ntp-gui mit Uptime Kuma überwachen

Vier Wege, einzeln oder zusammen. Sie zeigen, ob der Container läuft, ob die Zeit stimmt und ob der NTP-Port
antwortet.

## 1. Läuft der Dienst? `/healthz`

| Feld | Wert |
|---|---|
| Monitor-Typ | **HTTP(s) – Keyword** |
| URL | `http://zeitserver.lan:8080/healthz` |
| Keyword | `"ok"` |
| Intervall | 60 s |
| Wiederholungen | 2 (ein kurzer Neustart löst dann keinen Alarm aus) |

Das geht ohne Anmeldung. Es sagt nur, dass Dashboard und chronyd laufen, nicht, ob die Zeit stimmt.

Das sagt `/readyz`, ebenfalls ohne Schlüssel: Monitor-Typ **HTTP(s)**, URL `http://zeitserver.lan:8080/readyz`.
Mehr in [bereitschaft.md](bereitschaft.md).

## 2. Stimmt die Zeit? Statusabfrage

Lege einen API-Schlüssel mit dem Recht **nur Statusabfrage (Monitoring)** an (**System → Einstellungen → Dashboard
& Zugang → API-Schlüssel**):

| Feld | Wert |
|---|---|
| Monitor-Typ | **HTTP(s) – Json Query** |
| URL | `http://zeitserver.lan:8080/api/v1/check?format=json` |
| Json Query | `status` |
| Erwarteter Wert | `0` |
| Header (unter „Headers“) | `{"Authorization": "Bearer ntpg_…"}` |
| Intervall | 60 s, Wiederholungen 5 (nach einem Neustart braucht chrony ein paar Minuten) |

Das entspricht der Ampel der Übersicht. Einzelheiten: [monitoring.md](monitoring.md).

Willst du die Genauigkeit überwachen, nimm `/api/v1/time` mit einem Schlüssel **nur lesen**. Json Query
`synchronised` oder `accuracy < 0.01` (Sekunden, braucht JSONata), erwarteter Wert `true`. Ist
„Vollbild-Uhr ohne Anmeldung“ an, geht das ohne Schlüssel.

Über `http://` ist der Schlüssel im Netz mitlesbar. Nimm einen eigenen Schlüssel nur für Uptime Kuma und möglichst
[HTTPS](https.md).

## 3. Antwortet UDP 123? NTP-Monitor

Eine falsche Portfreigabe oder Firewall bemerkst du nur mit einer echten NTP-Anfrage.

**Neuere Uptime-Kuma-Versionen (ab 2.5):** Monitor-Typ **NTP**, Host `zeitserver.lan`, Port `123`.

**Ältere Versionen:** Lege einen Monitor vom Typ **Push** an und lass einen anderen Linux-Rechner per Cron prüfen.
`ntpdig` steckt im Paket `ntpsec-ntpdate`:

```bash
# crontab -e   – jede Minute eine NTP-Anfrage, nur bei Antwort ein „up“ an Uptime Kuma
* * * * * ntpdig -t 3 zeitserver.lan >/dev/null 2>&1 && curl -fsS -m 10 "https://kuma.lan/api/push/DEIN_TOKEN?status=up&msg=NTP%20ok" >/dev/null
```

Bleibt der Push aus, meldet Uptime Kuma einen Ausfall.

## 4. ntp-gui meldet sich selbst: Lebenszeichen

Lege einen Monitor vom Typ **Push** an und trag seine Adresse unter **System → Einstellungen → Dashboard & Zugang →
Lebenszeichen: Adresse** ein. ntp-gui ruft sie jede Minute auf und meldet auch Störungen. Bleibt der Aufruf aus,
schlägt Uptime Kuma Alarm. Das klappt auch, wenn Uptime Kuma ntp-gui nicht erreicht. Mehr:
[zeitwaechter.md](zeitwaechter.md).

## Und die Benachrichtigungen von ntp-gui?

ntp-gui meldet Probleme auch selbst (**System → Benachrichtigungen**). Fällt aber der ganze Rechner aus, merkt das
nur ein Wächter von außen.
