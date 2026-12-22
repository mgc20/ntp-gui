# ntp-gui auf Homepage und Glance

Beide Startseiten zeigen Werte aus `/api/v1/status` mit einem „Custom API“-Widget. Du brauchst einen API-Schlüssel
mit dem Recht **nur lesen** (**System → Einstellungen → Dashboard & Zugang → API-Schlüssel**). Ohne
Dashboard-Passwort geht es ohne Schlüssel.

> **Der Schlüssel ist über `http://` im Netz mitlesbar.** Er zeigt Client-Adressen, Quellennamen und
> Einstellungen. Nimm darum [HTTPS](https.md) oder ein vertrauenswürdiges Netz, und je Programm einen eigenen
> Schlüssel. Speichere ihn als Umgebungsvariable oder Secret, nicht im Repository.

## Homepage (gethomepage.dev)

`services.yaml`:

```yaml
- Infrastruktur:
    - Zeitserver:
        icon: mdi-clock-check-outline
        href: http://zeitserver.lan:8080/
        description: chrony + GPS
        siteMonitor: http://zeitserver.lan:8080/healthz
        widget:
          type: customapi
          url: http://zeitserver.lan:8080/api/v1/status
          refreshInterval: 30000
          headers:
            Authorization: Bearer {{HOMEPAGE_VAR_NTPGUI_KEY}}
          mappings:
            - field:
                tracking: synchronised
              label: Synchron
              remap:
                - value: true
                  to: ja
                - any: true
                  to: NEIN
            - field:
                tracking: stratum
              label: Stratum
              format: number
            - field:
                tracking: system_time_offset
              label: Abweichung
              format: float
              scale: 1000000
              suffix: " µs"
            - field: client_count
              label: Clients
              format: number
```

Setz `HOMEPAGE_VAR_NTPGUI_KEY=ntpg_…` als Umgebungsvariable im Homepage-Container.

- Homepage zeigt höchstens vier Felder. Statt `client_count` passt z. B. `gps.satellites_used` oder
  `tracking.ref_name`.
- `siteMonitor` färbt die Kachel rot, wenn chrony nicht antwortet. Das geht ohne Anmeldung.

## Glance

`glance.yml`, Abschnitt `widgets`:

```yaml
- type: custom-api
  title: Zeitserver
  title-url: http://zeitserver.lan:8080/
  cache: 1m
  url: http://zeitserver.lan:8080/api/v1/status
  headers:
    Authorization: Bearer ${NTPGUI_KEY}
  template: |
    <div class="flex justify-between text-center">
      <div>
        {{ if .JSON.Bool "tracking.synchronised" }}
          <div class="color-positive size-h3">synchron</div>
        {{ else }}
          <div class="color-negative size-h3">NICHT synchron</div>
        {{ end }}
        <div class="size-h6">ZUSTAND</div>
      </div>
      <div>
        <div class="color-highlight size-h3">{{ .JSON.Int "tracking.stratum" }}</div>
        <div class="size-h6">STRATUM</div>
      </div>
      <div>
        <div class="color-highlight size-h3">{{ printf "%.6f" (.JSON.Float "tracking.system_time_offset") }} s</div>
        <div class="size-h6">ABWEICHUNG</div>
      </div>
      <div>
        <div class="color-highlight size-h3">{{ .JSON.Int "client_count" }}</div>
        <div class="size-h6">CLIENTS</div>
      </div>
    </div>
    <div class="size-h6 color-subdue margin-top-10">Referenz: {{ .JSON.String "tracking.ref_name" }}</div>
```

Setz `NTPGUI_KEY=ntpg_…` als Umgebungsvariable im Glance-Container.

## Homarr und andere

Jedes Widget, das JSON liest, geht genauso: `GET /api/v1/status` mit `Authorization: Bearer ntpg_…`.

| Feld | Bedeutung |
|---|---|
| `tracking.synchronised` | `true`, wenn die Uhr synchron ist |
| `tracking.stratum` | 1 = direkt an GPS oder PPS, 2 = eine Stufe dahinter |
| `tracking.system_time_offset` | Abweichung der Systemuhr in Sekunden |
| `tracking.ref_name` | aktuelle Quelle, z. B. `PPS` oder `ptbtime1.ptb.de` |
| `client_count` | bekannte NTP-Clients |
| `gps.satellites_used` | benutzte Satelliten (nur mit GPS) |
| `update.available` | `true`, wenn der Update-Hinweis eine neuere Version kennt |
| `insights` | Hinweise mit `level` (`info`, `warn`, `crit`) und `title` |

Für eine kleine Anzeige reicht `/api/v1/time` (`synchronised`, `accuracy`, `stratum`, `source_kind`).
