# HTTPS fürs Dashboard

ntp-gui spricht selbst nur HTTP. HTTPS bekommst du über einen Reverse Proxy, z. B. Caddy, Nginx Proxy Manager,
Zoraxy oder Traefik.

**Wann brauchst du das?** Sobald du ein Passwort oder API-Schlüssel nutzt. Über HTTP gehen sie im Klartext durchs
Netz, und jedes Gerät auf dem Weg kann mitlesen. Die Übersicht warnt dann mit „Dashboard über unverschlüsseltes
HTTP mit Anmeldung“. Ohne Passwort und Schlüssel ist HTTPS nicht nötig.

## Was für alle Proxys gilt

| Einstellung | Warum |
|---|---|
| **Host-Kopf unverändert weitergeben** | Sonst lehnt ntp-gui jede Änderung ab („Anfrage abgelehnt“). Caddy, NPM, Zoraxy und Traefik machen das von selbst. Bei reinem nginx brauchst du `proxy_set_header Host $host;`. |
| **`WEB_BIND=127.0.0.1`** | Wenn der Proxy auf demselben Rechner läuft. Dann geht es nur noch über HTTPS. Läuft er auf einem anderen Gerät, öffne Port 8080 per Firewall nur für den Proxy. |
| **`TRUSTED_PROXIES`** = Adresse des Proxys | Nur dann glaubt ntp-gui, was der Proxy über Browser-Adresse und HTTPS meldet. Trag nur den Proxy ein (`/32` oder `/128`), **nie ein ganzes Netz**. Sonst kann jedes Gerät eine falsche Adresse vortäuschen. Standard: leer. |
| **Erlaubte Namen** oder **`WEB_ALLOWED_HOSTS`** | Nur ohne Passwort nötig, wenn der Name nicht auf `.lan`, `.local`, `.home.arpa` oder `.internal` endet, z. B. `zeit.example.com`. Das schützt vor DNS-Rebinding. |

Proxys und Namen stellst du auch im Dashboard ein: **System → Einstellungen → Dashboard & Zugang**, dort
**Vertrauenswürdige Proxys** und **Erlaubte Namen**. Erkennt ntp-gui einen Proxy, der noch fehlt, bietet die
Übersicht einen Knopf zum Eintragen an.

## Variante A: Caddy als eigener Stack (fertiges Beispiel)

Caddy läuft neben ntp-gui, in einem eigenen Ordner mit eigener Compose-Datei.

1. Setz **bei ntp-gui** diese zwei Zeilen. In `docker-compose.all-in-one.yml` ist es der Block
   **[OPTION Reverse Proxy auf diesem Rechner]**, sonst gehören sie unter `environment:`. Danach
   `docker compose up -d`.

   ```yaml
         WEB_BIND: "127.0.0.1"                    # Dashboard nur noch über den Proxy
         TRUSTED_PROXIES: "127.0.0.1/32,::1/128"  # nur Caddy auf diesem Rechner glauben
   ```

2. Lege **Caddy** an, z. B. als `~/caddy/docker-compose.yml`. Ersetze `zeitserver.lan` durch deinen Namen (als
   DNS-Eintrag in Router, AdGuard oder Pi-hole) oder die feste IP-Adresse. Starte mit `docker compose up -d`.

<!-- compose-caddy: tests/container-test.sh prüft dieses Beispiel als eigenständige Compose-Datei -->
```yaml
# ~/caddy/docker-compose.yml – eigener Stack neben ntp-gui
services:
  caddy:
    image: caddy:2.10.2
    container_name: ntp-gui-caddy
    restart: unless-stopped
    network_mode: host          # erreicht ntp-gui unter 127.0.0.1:8080
    command: ["caddy", "reverse-proxy", "--from", "https://zeitserver.lan", "--to", "127.0.0.1:8080", "--internal-certs"]
    volumes:
      - caddy-data:/data        # Zertifikate und Caddys eigene Zertifizierungsstelle

volumes:
  caddy-data:
```

Danach öffnest du `https://zeitserver.lan`.

- Nutzt ntp-gui einen anderen Port (`WEB_PORT`), pass `127.0.0.1:8080` an.
- Caddy belegt die Ports 443 und 80. Ist 80 schon belegt, z. B. durch Pi-hole, häng `"--disable-redirects"` an die
  Liste.

### Zertifikat im LAN: `--internal-certs` (Standard im Beispiel)

Caddy stellt sein Zertifikat selbst aus. Das geht ohne Internet und auch für eine IP-Adresse
(`--from https://192.168.1.10`). Browser warnen, bis du das Root-Zertifikat auf jedem Gerät einmal einträgst. Hol es
im Ordner des Caddy-Stacks:

```sh
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
openssl x509 -in caddy-root.crt -noout -subject -fingerprint -sha256   # Fingerabdruck notieren
```

| Gerät | Eintragen |
|---|---|
| Windows | Doppelklick → „Zertifikat installieren“ → Lokaler Computer → „Vertrauenswürdige Stammzertifizierungsstellen“ |
| macOS | Doppelklick → Schlüsselbund „System“ → Zertifikat öffnen → „Vertrauen: Immer vertrauen“ |
| Linux (Debian/Ubuntu) | `sudo cp caddy-root.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates`; Firefox: Einstellungen → Zertifikate → Importieren |
| iOS/iPadOS | Datei öffnen → Profil installieren → Einstellungen → Allgemein → Info → Zertifikatsvertrauenseinstellungen → einschalten |
| Android | Einstellungen → Sicherheit → Verschlüsselung & Anmeldedaten → Zertifikat installieren → CA-Zertifikat |

Vergleiche den Fingerabdruck auf dem Gerät mit dem notierten.

**Achtung:** Lösch das Volume `caddy-data` nicht, sonst musst du alle Geräte neu einrichten. Gib es auch nicht
weiter: Mit dem Schlüssel darin lassen sich für deine Geräte beliebige Seiten fälschen.

### Öffentliches Zertifikat: Let's Encrypt

Führen die Ports 80 und 443 eines öffentlichen Namens zu diesem Rechner, lass `"--internal-certs"` weg. Für ein
Dashboard im LAN ist das selten sinnvoll, es gehört nicht ins Internet.

**Ohne offene Ports (DNS-Challenge):** Du brauchst ein Caddy-Image mit dem Modul deines DNS-Anbieters (z. B.
`caddy-dns/cloudflare`, gebaut mit `xcaddy`) und eine Caddyfile:

```caddyfile
zeit.example.com {
	tls {
		dns cloudflare {env.CF_API_TOKEN}
	}
	reverse_proxy 127.0.0.1:8080
}
```

Entferne im Compose-Dienst `command:`, häng die Datei mit `- ./Caddyfile:/etc/caddy/Caddyfile:ro` ein und setz
`CF_API_TOKEN`. Der Token braucht nur das Recht „DNS bearbeiten“ für diese Zone. Im LAN muss der Name auf den
Rechner zeigen.

**Mehrere Namen**, z. B. Name und IP-Adresse, trennst du mit Komma:

```caddyfile
zeitserver.lan, 192.168.1.10 {
	tls internal
	reverse_proxy 127.0.0.1:8080
}
```

### ntp-gui im Bridge-Netzwerk

1. Lege ein gemeinsames Netz an: `docker network create proxy`. Gib ein `--subnet` an, damit Caddy eine feste
   Adresse bekommen kann.
2. Trag es in beiden Compose-Dateien unter `networks:` als `external: true` ein.
3. Ersetze bei Caddy `network_mode: host` durch `ports: ["443:443", "80:80"]`, gib ihm eine `ipv4_address` und nimm
   `--to ntp-gui:8080`.
4. Lass `WEB_BIND` auf `0.0.0.0`, aber gib Port 8080 nicht nach außen frei. `TRUSTED_PROXIES` ist die Adresse von
   Caddy als `/32`.

## Variante B: vorhandener Proxy

> **Der Weg vom Proxy zu ntp-gui ist unverschlüsselt.** Läuft der Proxy auf einem anderen Gerät, gehen Passwort und
> Schlüssel auf diesem Stück im Klartext durchs LAN. Betreib den Proxy am besten auf demselben Rechner
> (`WEB_BIND=127.0.0.1`). Sonst leg die Strecke in ein abgetrenntes, vertrauenswürdiges Netz. ntp-gui weist mit
> „Strecke Proxy → ntp-gui ist unverschlüsselt“ darauf hin.

### Nginx Proxy Manager (NPM)

1. **Proxy Hosts → Add Proxy Host:** Domain `zeitserver.lan`, Scheme `http`, Adresse des ntp-gui-Rechners, Port
   `8080`.
2. **SSL:** Wähle ein Zertifikat oder „Request a new SSL Certificate“ (für LAN-Namen per DNS-Challenge). Schalte
   „Force SSL“ ein.
3. Setz in ntp-gui `TRUSTED_PROXIES` auf die Adresse von NPM, z. B. `192.168.1.2/32`.

- Eigene `location`-Blöcke unter „Advanced“ brauchen `proxy_set_header Host $host;`.
- Läuft NPM auf demselben Rechner in einem Docker-Netz, gilt dessen Adresse, z. B. `172.18.0.2/32`. Gib dem
  Container eine feste Adresse. Welche ntp-gui sieht, zeigt das Log mit `WEB_ACCESS_LOG=true`.

### Zoraxy

1. **HTTP Proxy → Neuer Proxy-Eintrag:** Matching Keyword = dein Name, Target = `ntp-gui-host:8080`,
   „Proxy Target require TLS“ **aus**.
2. Wähle das Zertifikat unter **TLS / SSL certificates** und schalte TLS für den Eingang ein.
3. Setz `TRUSTED_PROXIES` auf die Adresse des Zoraxy-Rechners.

### Traefik

Datei-Konfiguration (dynamic config) für ntp-gui im Host-Netzwerk:

```yaml
http:
  routers:
    ntp-gui:
      rule: "Host(`zeitserver.lan`)"
      entryPoints: [websecure]
      service: ntp-gui
      tls: {}            # oder certResolver: le
  services:
    ntp-gui:
      loadBalancer:
        servers:
          - url: "http://192.168.1.10:8080"
```

`TRUSTED_PROXIES` ist die Adresse des Traefik-Rechners. Setz `forwardedHeaders.trustedIPs` am Entrypoint nicht, sonst
reicht Traefik fremde Angaben weiter.

### nginx, HAProxy, Apache

Der Proxy muss melden, ob der Browser HTTPS nutzt:

- **nginx:** `proxy_set_header Host $host;`, `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` und
  `proxy_set_header X-Forwarded-Proto $scheme;`
- **HAProxy:** `http-request set-header X-Forwarded-Proto https if { ssl_fc }`
- **Apache:** nur im `<VirtualHost *:443>` `RequestHeader set X-Forwarded-Proto "expr=%{REQUEST_SCHEME}"`

**Setz den Wert nie fest auf `https`.** Sonst gilt auch ein Zugriff über HTTP als geschützt.

## Prüfen

1. `https://zeitserver.lan` öffnet das Dashboard.
2. `http://<host>:8080` antwortet mit `WEB_BIND=127.0.0.1` nicht mehr.
3. Mit `WEB_ACCESS_LOG=true` nennt das Log die Adresse deines Rechners, nicht die des Proxys.

Der Hinweis „Dashboard über unverschlüsseltes HTTP“ verschwindet eine Stunde nach dem letzten HTTP-Zugriff, wenn
danach alles über HTTPS kam, sonst nach 24 Stunden.

## Wenn der Hinweis bleibt

Der Hinweis nennt, wer unverschlüsselt kam und warum:

| Text im Hinweis | Was hilft |
|---|---|
| „direkt per HTTP“ | Dieses Gerät ruft `http://<host>:8080` selbst auf, z. B. Lesezeichen, Home Assistant, Uptime Kuma oder ein Skript. Stell es auf die HTTPS-Adresse um. |
| „über den eingetragenen Proxy …, aber der Browser sprach mit ihm nur HTTP“ | Schalte beim Proxy die Umleitung auf HTTPS ein („Force SSL“). |
| „über …, das Proxy-Köpfe schickt, aber nicht in TRUSTED_PROXIES steht“ | Trag die Adresse ein, wenn es dein Proxy ist. |
| „direkt per HTTP (eingetragener Proxy, aber ohne jeden Proxy-Kopf)“ | Der Proxy meldet Adresse und HTTPS nicht, oder ein Programm auf dem Proxy-Gerät ruft ntp-gui direkt auf. |
| „Eingetragener Proxy meldet nicht, ob HTTPS benutzt wurde“ | Ergänze `X-Forwarded-Proto`, siehe [nginx, HAProxy, Apache](#nginx-haproxy-apache). |

**„Anmeldung fehlgeschlagen von unklarer Adresse (…)“ im Log:** `X-Real-IP` und `X-Forwarded-For` widersprechen sich,
z. B. weil der Proxy einen Kopf des Browsers durchreicht. ntp-gui glaubt dann keinem von beiden. Lass den Proxy
beide selbst setzen.

Die Adressen in diesen Hinweisen stehen nur in der Übersicht. Sie gehen nicht in Benachrichtigungen oder das
Diagnosepaket.
