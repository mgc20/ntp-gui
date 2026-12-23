# Bereitschaft prüfen mit `/readyz`

`/readyz` sagt, ob dieser Server **jetzt Zeit verteilen soll**. Das brauchst du für eine virtuelle IP mit
keepalived, einen Load-Balancer oder einen Uptime-Monitor. `/healthz` ist weniger streng: Es meldet nur, ob chronyd
antwortet.

## Was `/readyz` meldet

| Status | Inhalt | Bedeutung |
|---|---|---|
| `200` | `{"status": "ready", "chrony": true, "synchronised": true, "source_selected": true, "within_limit": true}` | alle vier Bedingungen erfüllt |
| `503` | `{"status": "not_ready", "chrony": …, "synchronised": …, "source_selected": …, "within_limit": …, "error": "nicht bereit", "code": …}` | mindestens eine fehlt. `code` ist `CHRONY_UNREACHABLE`, wenn chronyd nicht antwortet, sonst `UNAVAILABLE` |

- **chrony**: chronyd antwortet.
- **synchronised**: Der Server ist synchron und nicht im Inselbetrieb.
- **source_selected**: chrony folgt gerade einer Quelle. Im Freilauf, auch beim Freilauf-Test, meldet `/readyz`
  deshalb `503`. Das kann ein Messintervall dauern (Standard 10 s). `503` kommt auch, wenn der Server einem anderen
  folgt, der selbst keine Quelle hat, zum Beispiel mit dem Schalter „Zwei Server als gegenseitiger Ersatz (Orphan)“.
- **within_limit**: Der größte mögliche Fehler liegt unter der Grenze.

Die Grenze stellst du unter **System → Einstellungen → Dashboard & Zugang → /readyz: größter erlaubter Fehler**
(Erweitert) oder mit `READY_MAX_ERROR_MS` ein: 0,001 bis 10000 ms, Standard `100`.

| Zeitquelle | sinnvolle Grenze |
|---|---|
| NTP aus dem Internet | `100` (Standard) oder `50` |
| Stratum-1-Server im eigenen Netz | `10` |
| GPS mit PPS | `1` |

`/readyz` und `/healthz` sind immer **ohne Anmeldung** erreichbar, auch mit `WEB_REQUIRE_AUTH=true`. Die Antwort
enthält nur Ja/Nein-Werte, keine Messwerte und keine Quellen. Soll das auf einem [Server im Internet](vps.md)
niemand sehen, gib den Pfad im Reverse Proxy nicht frei.

## keepalived (`track_script`)

Zwei Zeitserver teilen sich eine virtuelle Adresse. keepalived läuft auf dem **Host**, nicht im
ntp-gui-Container. Auf beiden Servern:

```conf
# /etc/keepalived/keepalived.conf
global_defs {
    enable_script_security
    script_user nobody
}

vrrp_script ntp_ready {
    script "/usr/bin/curl -fsS -o /dev/null --max-time 3 http://127.0.0.1:8080/readyz"
    interval 10        # alle 10 s prüfen
    timeout 5
    fall 3             # erst nach 3 Fehlschlägen (30 s) als „nicht bereit“ werten
    rise 2             # nach 2 Erfolgen wieder bereit
}

vrrp_instance NTP {
    state BACKUP
    interface eth0
    virtual_router_id 123
    priority 150       # zweiter Server: 100
    advert_int 1
    virtual_ipaddress {
        192.168.1.123/24
    }
    track_script {
        ntp_ready
    }
}
```

Bei `503` endet `curl -f` mit einem Fehler. keepalived gibt die virtuelle Adresse dann an den anderen Server ab.
Ohne `curl` geht `wget -q -O /dev/null -T 3 http://127.0.0.1:8080/readyz`.

- Für NTS über die virtuelle Adresse brauchen **beide** Server ein Zertifikat auf deren Namen.
- Nach einem Neustart braucht chrony einige Minuten. So lange bleibt die Adresse beim anderen Server.

## Docker-Healthcheck

Der eingebaute Healthcheck nutzt `/healthz`. Lass das am besten so: Ein Container ohne Zeitquelle ist nicht kaputt,
und ein Neustart hilft ihm nicht. Soll er trotzdem als `unhealthy` gelten, solange er nicht synchron ist, trag das
in deine Compose-Datei ein:

```yaml
    healthcheck:
      test: ["CMD", "python3", "-c", "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('WEB_PORT','8080')+'/readyz',timeout=4)"]
      interval: 30s
      timeout: 5s
      start_period: 10m   # chrony braucht nach dem Start einige Minuten
      retries: 3
```

## Uptime Kuma und andere Monitore

| Feld | Wert |
|---|---|
| Monitor-Typ | **HTTP(s)** |
| URL | `http://zeitserver.lan:8080/readyz` |
| Akzeptierte Statuscodes | `200-299` (Standard) |
| Intervall | 60 s |
| Wiederholungen | 3 |

Ein API-Schlüssel ist nicht nötig. Als Stichwort taugt `"ready"` mit Anführungszeichen. Andere Werkzeuge prüfen
genauso, z. B. Nagios mit `check_http -u /readyz -e 200` oder HAProxy mit `option httpchk GET /readyz`.
