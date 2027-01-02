# Zeitserver auf einem VPS

So läuft ntp-gui auf einem Server im Internet: NTP für alle, das Dashboard nur über HTTPS mit Anmeldung. Grundlage
ist die Vorlage [`docker-compose.vps.yml`](../../docker-compose.vps.yml).

**Was die Vorlage anders macht:**

| Punkt | Wert | Warum |
|---|---|---|
| Netzwerk | `network_mode: host` | chrony sieht die echten Absender und kann sie einzeln bremsen. |
| NTP | `ALLOW_NETWORKS: "all"`, `NTP_RATELIMIT: "streng"`, `SERVE_UNSYNCED: "false"` | Offen für alle, aber gebremst. Ohne Zeitquelle antwortet der Server nicht als gültig. |
| Dashboard | `WEB_BIND: "127.0.0.1"`, `WEB_REQUIRE_AUTH: "true"`, Passwort als Docker-Secret | Nur über Reverse Proxy oder SSH-Tunnel erreichbar. |
| Proxy | `TRUSTED_PROXIES: "127.0.0.1/32,::1/128"` | Nur der Proxy auf diesem Rechner darf die Browser-Adresse melden. |
| Client-Messung | `CLIENTMON: "false"`, kein `NET_RAW` | Fremde Uhren werden nicht beobachtet. |
| Härtung | `read_only`, `cap_drop: [ALL]`, `no-new-privileges`, Grenzen für Speicher, CPU und Log | Weniger Rechte, weniger Schaden bei einem Fehler. |

## Am schnellsten: mit Skript

```sh
curl -fsSLO https://raw.githubusercontent.com/mgc20/ntp-gui/main/scripts/install.sh && sudo bash install.sh --vps
```

Das Skript installiert Docker, nimmt diese Vorlage, würfelt ein Passwort und sagt dir am Ende, wie du das Dashboard über SSH öffnest. An der
Firewall ändert es nichts, das ist Schritt 1. HTTPS (Schritt 3) brauchst du nur, wenn du das Dashboard ohne SSH erreichen willst.

Findet das Skript eine öffentliche IPv4-Adresse, fragt es auch ohne `--vps` nach. Bei manchen Anbietern hat der Server selbst nur eine
private Adresse. Gib `--vps` deshalb immer mit an.

## 1. Firewall

Öffne nur diese Ports:

| Port | wofür |
|---|---|
| `22/tcp` | SSH, möglichst nur von deinen Adressen |
| `123/udp` | NTP |
| `80/tcp`, `443/tcp` | Caddy (nicht nötig mit Cloudflare Tunnel) |
| `4460/tcp` | nur mit NTS-Server |

`8080` bleibt zu. Beispiel mit `ufw`:

```sh
sudo ufw default deny incoming
sudo ufw allow 22/tcp
sudo ufw allow 123/udp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
# nur mit NTS-Server:
# sudo ufw allow 4460/tcp
sudo ufw enable
```

Das NTP-Ratelimit begrenzt keine TCP-Verbindungen. Begrenze sie für `443` und `4460` in der Firewall, z. B. mit
nftables. 16 gleichzeitige Verbindungen je Adresse reichen:

```nft
table inet ntpgui_limits {
  set conn4 { type ipv4_addr; size 65535; flags dynamic; }
  set conn6 { type ipv6_addr; size 65535; flags dynamic; }
  chain input {
    type filter hook input priority filter - 1; policy accept;
    tcp dport { 443, 4460 } ct state new add @conn4 { ip saddr ct count over 16 } drop
    tcp dport { 443, 4460 } ct state new add @conn6 { ip6 saddr ct count over 16 } drop
  }
}
```

Speichern kannst du das als `/etc/nftables.d/ntpgui-limits.nft` und mit `sudo nft -f …` laden.

## 2. Passwort anlegen und starten

Im Ordner mit der Vorlage:

```sh
umask 077
openssl rand -base64 18 > web_password.txt
docker compose -f docker-compose.vps.yml up -d
docker compose -f docker-compose.vps.yml logs -f
```

Der Benutzer heißt `admin` (`WEB_USER`). Ohne gültiges Passwort bleibt das Dashboard gesperrt, NTP läuft trotzdem.
Als ungültig gelten Passwörter unter 12 Zeichen, bekannte Beispiele und der Benutzername. Den Grund nennt das Log.

**Passwort ändern:** Du musst den Inhalt derselben Datei überschreiben:

```sh
openssl rand -base64 18 > web_password.txt
```

Nach etwa 30 Sekunden gilt das neue Passwort. Im Log steht „Passwortdatei geändert“.

**Achtung:** Ersetzt du die Datei (`mv`, `sed -i`, viele Editoren, Ansible), **bleibt das alte Passwort gültig**.
Dann hilft `docker compose -f docker-compose.vps.yml up -d --force-recreate`.

Ein erster Blick ohne Proxy geht per SSH-Tunnel:

```sh
ssh -L 8080:127.0.0.1:8080 du@dein-vps
# dann im Browser: http://127.0.0.1:8080
```

**Version festhalten:** Trag statt `:latest` besser `ghcr.io/mgc20/ntp-gui:1.22` ein. Dann kommen nur
Fehlerbehebungen für 1.22.

**DNS für ntp-gui:** Willst du im Dashboard eigene DNS-Server, DoT oder DoH nutzen, ergänze in der Vorlage
`dns: [127.0.0.1]`.

## 3. HTTPS mit Caddy und Let's Encrypt

Du brauchst einen DNS-Namen, der auf den VPS zeigt, z. B. `zeit.example.com`. Caddy holt und erneuert das Zertifikat
selbst.

`~/caddy/Caddyfile`:

```caddyfile
{
	admin off
}

zeit.example.com {
	reverse_proxy 127.0.0.1:8080
	header Strict-Transport-Security "max-age=31536000"
}
```

`~/caddy/docker-compose.yml`:

```yaml
services:
  caddy:
    image: caddy:2.10.2
    container_name: caddy
    restart: unless-stopped
    network_mode: host            # erreicht ntp-gui unter 127.0.0.1:8080
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    cap_add:
      - NET_BIND_SERVICE          # Ports 80 und 443
    read_only: true
    tmpfs:
      - /tmp
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - ./data:/data              # Zertifikate (auch für NTS, siehe unten)
      - ./config:/config
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"
```

```sh
cd ~/caddy && docker compose up -d
```

Das Dashboard steht jetzt unter `https://zeit.example.com`. Mehr zu Reverse Proxys: [https.md](https.md).

## 4. Alternative: Cloudflare Tunnel mit Access

Damit bleiben die Ports 80 und 443 zu. **Cloudflare Access** verlangt eine Anmeldung, bevor eine Anfrage beim VPS
ankommt.

1. Lege unter **Zero Trust → Networks → Tunnels** einen Tunnel an und starte `cloudflared` auf dem VPS mit dem
   angezeigten Token.
2. Trag als Hostnamen z. B. `zeit.example.com` ein, als Dienst `http://127.0.0.1:8080`.
3. Lege unter **Access → Applications** eine Anwendung für diesen Namen an. Lass per Regel nur dich zu.

Behalte `WEB_REQUIRE_AUTH` und das Passwort trotzdem bei.

**Grenze:** NTP (UDP 123) und NTS (TCP 4460) gehen nicht durch Cloudflare. Diese Ports bleiben offen, und die
Adresse des Servers ist öffentlich. Ein Zertifikat für NTS brauchst du dann von certbot mit DNS-Challenge.

## 5. NTS-Server mit dem Zertifikat von Caddy

Das Zertifikat passt, wenn die Clients denselben Namen nutzen. In `docker-compose.vps.yml`:

```yaml
    volumes:
      - chrony-data:/var/lib/chrony
      - ~/caddy/data/caddy/certificates/acme-v02.api.letsencrypt.org-directory/zeit.example.com:/certs:ro
    environment:
      NTS_SERVER: "true"
      NTS_SERVER_NAME: "zeit.example.com"
      NTS_SERVER_CERT: "/certs/zeit.example.com.crt"
      NTS_SERVER_KEY: "/certs/zeit.example.com.key"
```

Öffne `4460/tcp` in der Firewall und starte neu: `docker compose -f docker-compose.vps.yml up -d`. Ein erneuertes
Zertifikat übernimmt ntp-gui binnen einer Minute. Name und Restlaufzeit zeigt die Seite **Quellen**. Test von
außen:

```sh
chronyd -Q -t 3 "server zeit.example.com iburst nts maxsamples 1"
```

## 6. Updates

- **ntp-gui:** Lies den [CHANGELOG](../../CHANGELOG.md), dann
  `docker compose -f docker-compose.vps.yml pull && docker compose -f docker-compose.vps.yml up -d`.
- **Herkunft prüfen (optional):** `gh attestation verify oci://ghcr.io/mgc20/ntp-gui:1.22 --owner mgc20`.
- **Host:** Spiel Sicherheitsupdates automatisch ein (Debian/Ubuntu: `unattended-upgrades`). Halte Docker und Caddy
  aktuell.
- **Update-Hinweis:** Standard ist aus. Du schaltest ihn unter **Einstellungen → Dashboard & Zugang** ein.

## 7. Überwachen

- **Lebenszeichen:** Ein Wächter auf einem anderen Rechner merkt, wenn der VPS ausfällt. Trag seine Adresse mit
  `https://` ein, siehe [zeitwaechter.md](zeitwaechter.md).
- **Meine Server:** Am einfachsten fragen deine anderen Server den VPS ab. Lege auf dem VPS einen Schlüssel mit dem
  Recht **nur Status für meine Server** (`summary`) an. Trag auf den anderen unter **Meine Server**
  `https://zeit.example.org` ein.
- **Umgekehrt:** Soll der VPS die anderen abfragen, erlaubt die Vorlage nur öffentliche `https://`-Adressen
  (`OUTBOUND_TARGETS: "public"`). Für Server im VPN setz `OUTBOUND_TARGETS: "lan"`. **Achtung:** Damit sind private
  Ziele auch für Benachrichtigungen, Lebenszeichen und DNS erlaubt.
- Die Messung „Abweichung zu diesem Server“ gibt es nur zu Servern im eigenen Netz oder VPN.

## 8. Sicherung

- **Im Dashboard:** **Einstellungen → Sichern → Sicherung herunterladen**. Gegen den Verlust des VPS hilft
  nur eine Kopie an einem anderen Ort ([abholen lassen](sicherung-abholen.md)).
- **Zusätzlich aufheben:** `web_password.txt`, `~/caddy/Caddyfile` und deine Änderungen an
  `docker-compose.vps.yml`.
- Die Sicherung enthält Client-Adressen und Servernamen. Bewahr sie privat auf. Passwort und Schlüssel sind nicht
  darin.

## Grenzen

- **Dashboard ohne Proxy direkt im Internet:** nicht vorgesehen.
- **Große Überlastungsangriffe:** Dagegen hilft nur der Anbieter des VPS.
- **Genauigkeit:** Manche Anbieter lassen die Uhr nicht stellen. Dann verteilt ntp-gui nur die Zeit der virtuellen
  Maschine. Das steht als Hinweis im Log.
