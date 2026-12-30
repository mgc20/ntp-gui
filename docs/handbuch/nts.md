# NTS

NTP ist nicht gegen Fälschung geschützt. **NTS** holt per TLS (TCP-Port 4460) einen Schlüssel und sichert danach jedes
NTP-Paket ab. Die Genauigkeit bleibt gleich.

## NTS nutzen

Setz bei einer Quelle unter **Einstellungen → Quellen** den Haken **NTS** oder nimm eine Vorlage. Per Umgebung:

```yaml
environment:
  NTP_NTS_SERVERS: "ptbtime1.ptb.de,ptbtime2.ptb.de,nts.netnod.se,time.cloudflare.com"
```

Weitere öffentliche Server: `ptbtime3.ptb.de`, `ntp.zeitgitter.net`, `nts.time.nl`. Ob die Antworten geschützt sind, zeigt
die Seite **Quellen**.

Für TLS muss die Uhr ungefähr stimmen. Ein Raspberry Pi ohne Echtzeituhr startet aber mit falscher Zeit. Deshalb prüft
ntp-gui die Gültigkeitszeit des Zertifikats beim allerersten Abgleich nicht (`NTS_NOCERTTIMECHECK=true`).

## NTS-Server für das LAN

ntp-gui kann NTS auch anbieten. Das nützt Clients mit chrony ab 4.0 oder NTPsec, die dem Zertifikat vertrauen. Windows,
macOS und die meisten Geräte bleiben bei normalem NTP.

Unter **Einstellungen → Quellen → NTS** gibt es dafür zwei Wege. Ohne Host-Netzwerk gib in der Compose-Datei zuerst Port
`4460:4460/tcp` frei.

### Zertifikat selbst erzeugen

Für dein eigenes Netz: Trag den Namen ein, unter dem die Geräte diesen Server erreichen, und wähl **Zertifikat erzeugen**.
ntp-gui legt eine eigene kleine Zertifizierungsstelle an, stellt das Zertifikat aus und erneuert es von selbst.

- **Volume nötig:** `/var/lib/chrony` muss ein Volume sein. Sonst wäre die Stelle beim nächsten Update weg, und ntp-gui erzeugt
  nichts.
- **Uhr:** Ausgestellt wird erst, wenn die Uhr gestellt ist.
- **Name im DNS:** Dein DNS, etwa der Router, muss den Namen kennen. Ein Eintrag nur in `/etc/hosts` des Geräts reicht nicht.
- **Geräte:** Jedes Gerät braucht einmal die Datei `ntp-gui-ca.crt`. **Geräte → Gerät einrichten** baut die passenden Zeilen für
  chrony, cloud-init und Ansible. Spiel die Datei nur in chrony ein, nicht ins System oder in den Browser.
- **Vorrang:** Ein Zertifikat aus `NTS_SERVER_CERT` oder `/config/nts.crt` geht vor. Nimm es heraus, um eines zu erzeugen.

**Fingerabdruck prüfen:** Öffnest du das Dashboard über `http://`, kann jemand im Netz die Datei unterwegs austauschen. Hol den
Fingerabdruck auf dem Server selbst und vergleich ihn mit der Datei auf dem Gerät:

```bash
# auf dem Server; heißt dein Container anders, etwa ntp-gui-gps, nimm dessen Namen
docker exec ntp-gui openssl x509 -noout -fingerprint -sha256 -in /run/ntp-gui/ntp-gui-ca.crt
# auf dem Gerät
openssl x509 -noout -fingerprint -sha256 -in /etc/chrony/ntp-gui-ca.crt
```

**Neu ausstellen** ersetzt die Zertifizierungsstelle, etwa nach einem Diebstahl oder bei neuem Namen. Es geht nur, wenn das
Dashboard mit Benutzer und Passwort geschützt ist. Alle Geräte brauchen danach die neue Datei. **Lösch dort die alte Datei:** Solange
sie da ist, vertraut das Gerät auch der alten Stelle. Eine Sperrliste gibt es bei NTS nicht.

**Mehrere eigene Server:** Jeder Server hat seine eigene Stelle, jedes Gerät braucht also die Datei von jedem. ntp-gui selbst kann
einen anderen Server mit eigener Stelle nicht als NTS-Quelle nutzen, und **Meine Server** zeigt dort „eigene Stelle, von hier
nicht prüfbar“.

**Neues Gerät:** Beim [Umziehen](sichern.md#umziehen) kommt die Zertifizierungsstelle mit, deine Geräte brauchen keine neue Datei. Der Code
dafür steht nur im Container-Log des alten Geräts.

**Sicherung und ältere Version:** siehe [Sichern](sichern.md#eigene-nts-zertifizierungsstelle).

### Vorhandenes Zertifikat nutzen

**Zertifikate suchen** sieht in `/config`, `/certs` und `/etc/letsencrypt` nach und zeigt, welches passt. Häng den **ganzen** Ordner
schreibgeschützt ein, denn oft sind die Dateien nur Verweise. ntp-gui ändert daran nichts. Der Proxy wird nur gebraucht, wenn die
Geräte NTS über ihn erreichen, siehe [NTS hinter einem Reverse Proxy](#nts-hinter-einem-reverse-proxy).

> **Ohne Passwort** sieht jeder in deinem Netz, der das Dashboard öffnet, die gefundenen Zertifikatsnamen und Pfade.

Von Hand geht es so:

1. Häng Zertifikat (mit ganzer Kette, `fullchain`) und Schlüssel ein: nach `/config/nts.crt` und `/config/nts.key`, unter
   `/certs` oder `/etc/letsencrypt`. **Andere Pfade lehnt ntp-gui aus Sicherheitsgründen ab.**
2. Setz `NTS_SERVER=true` und öffne Port `4460/tcp`.
3. Setz `NTS_SERVER_NAME` auf den Namen, unter dem die Clients den Server erreichen. Ohne Reverse Proxy muss er im
   Zertifikat stehen.

ntp-gui prüft das Paar und legt Kopien für chronyd an. Passt es nicht zusammen, bleiben die letzten gültigen Kopien aktiv.
Gibt es keine, bleibt der NTS-Server aus. NTP läuft weiter.

**Erneuerung:** ntp-gui bemerkt ein neues Zertifikat binnen einer Minute und startet nur chronyd neu.

**Ablauf:** Die Übersicht warnt 21 Tage vorher. Ereignisse und Benachrichtigungen kommen bei 30, 14, 7 und 1 Tag und beim
Ablauf, bei kurzlebigen Zertifikaten entsprechend später.

**Anderer Server:** Hast du mehrere ntp-gui, können sie sich gegenseitig prüfen, siehe
[NTS gegenseitig prüfen](api.md#nts-gegenseitig-prüfen).

**„Zwischenzertifikat fehlt“:** Trag `fullchain.pem` statt `cert.pem` ein.

### Einstellungen

| Variable | Standard | Bedeutung |
|---|---|---|
| `NTS_NOCERTTIMECHECK` | `true` | Zertifikatszeit beim Start nicht prüfen |
| `NTS_OWN_CA` | `false` | Zertifikat selbst ausstellen und erneuern. Braucht `NTS_SERVER=true`, `NTS_SERVER_NAME` und `/var/lib/chrony` als Volume. Eigene Dateien gehen vor. |
| `NTS_SERVER` | `false` | NTS-Server für das LAN anbieten |
| `NTS_SERVER_CERT` / `NTS_SERVER_KEY` | `/config/nts.crt` / `/config/nts.key` | Zertifikat und privater Schlüssel (PEM) |
| `NTS_SERVER_NAME` | – | Öffentlicher Name, unter dem die Clients ntp-gui per UDP 123 erreichen |
| `NTS_SERVER_PORT` | `4460` | TCP-Port für den Schlüsselaustausch. Nur ändern, wenn ein Proxy 4460 belegt. |

## NTS hinter einem Reverse Proxy

Läuft bei dir schon ein Reverse Proxy mit Let's Encrypt, kann ntp-gui dessen Zertifikat mitnutzen. Zwei Dinge sind anders
als bei einer Webseite:

- **Der Proxy darf TLS nicht entschlüsseln.** Client und chronyd leiten ihre Schlüssel aus der TLS-Verbindung ab. Der
  Proxy muss TCP deshalb unverändert durchreichen (Stream- oder TCP-Modus). chronyd braucht das Zertifikat selbst.
- **UDP 123 geht direkt an ntp-gui**, nicht über den Proxy.

Daraus folgen zwei Namen. Laufen Proxy und ntp-gui auf demselben Host, ist es derselbe:

- Der Name für den **Proxy** (TCP 4460) muss im **Zertifikat** stehen.
- `NTS_SERVER_NAME` muss auf den **Host von ntp-gui** zeigen (UDP 123).

Hinter dem Proxy sieht chronyd nur dessen Adresse. Sie muss in `ALLOW_NETWORKS` liegen, bei privaten Netzen ist das schon so.

Üblicher Aufbau auf einem Host: Der Proxy belegt 4460, chronyd lauscht auf 4461.

```
Client ──TCP 4460 (TLS, NTS-KE)──▶ Reverse Proxy ──TCP 4461, unverändert──▶ chronyd (ntp-gui)
Client ──UDP 123 (NTP mit NTS)────────────────────────────────────────────▶ chronyd (ntp-gui)
```

```yaml
volumes:
  - /opt/npm/letsencrypt:/certs:ro            # Zertifikatsordner des Proxys
environment:
  NTS_SERVER: "true"
  NTS_SERVER_CERT: "/certs/live/npm-1/fullchain.pem"
  NTS_SERVER_KEY: "/certs/live/npm-1/privkey.pem"
  NTS_SERVER_NAME: "zeit.example.com"
  NTS_SERVER_PORT: "4461"
```

In der [All-in-one-Datei](../../docker-compose.all-in-one.yml) heißt der Block „[OPTION NTS-Server hinter Reverse Proxy]“.

Läuft der Proxy in Docker mit Bridge-Netz, muss er `4460:4460/tcp` veröffentlichen. Läuft ntp-gui im Bridge-Netz,
veröffentliche dort `4461:4461/tcp`.

### Nginx Proxy Manager

1. Leg unter **SSL Certificates** ein Zertifikat für `zeit.example.com` an, im LAN per DNS-Challenge.
2. Finde den Ordner heraus. Diese Schleife zeigt die Namen je Zertifikat:
   ```bash
   for d in /opt/npm/letsencrypt/live/npm-*/; do
     echo "$d: $(openssl x509 -noout -ext subjectAltName -in "$d/cert.pem" | tail -1)"
   done
   ```
3. Häng den **ganzen** Ordner `letsencrypt` nach `/certs` ein. Die Dateien unter `live/` sind nur Verweise.
4. **Streams → Add Stream:** Incoming Port `4460`, Forward Host = IP des Hosts, Forward Port `4461`, TCP an, UDP aus.
   Wähle **kein** SSL-Zertifikat, sonst entschlüsselt der Proxy.
5. Veröffentliche im Compose von NPM den Port `4460:4460`.

### Zoraxy

1. Leg das Zertifikat für `zeit.example.com` an. Zoraxy speichert es als `.pem` und `.key` in `conf/certs`.
2. Häng diesen Ordner nach `/certs` ein. Setz `NTS_SERVER_CERT=/certs/zeit.example.com.pem` und
   `NTS_SERVER_KEY=/certs/zeit.example.com.key`.
3. **Stream Proxy:** Listening Port `4460`, Proxy Target `<host-ip>:4461`, nur TCP.

### Traefik

Traefik speichert Zertifikate in `acme.json`. ntp-gui braucht PEM-Dateien, etwa von certbot oder
[traefik-certs-dumper](https://github.com/ldez/traefik-certs-dumper).

```yaml
# statische Konfiguration
entryPoints:
  nts:
    address: ":4460"

# dynamische Konfiguration (File-Provider)
tcp:
  routers:
    nts:
      entryPoints: [nts]
      rule: "HostSNI(`zeit.example.com`)"
      service: ntp-gui-nts
      tls:
        passthrough: true
  services:
    ntp-gui-nts:
      loadBalancer:
        servers:
          - address: "192.168.1.10:4461"
```

### nginx (stream)

```nginx
stream {
    map $ssl_preread_server_name $nts_backend {
        zeit.example.com  192.168.1.10:4461;
        default           "";    # anderer Name: Verbindung wird abgewiesen
    }
    server {
        listen 4460;
        ssl_preread on;          # liest nur den Namen, entschlüsselt nichts
        proxy_pass $nts_backend;
    }
}
```

Mit certbot häng `/etc/letsencrypt` schreibgeschützt ein. Trag `/etc/letsencrypt/live/zeit.example.com/fullchain.pem` und
`privkey.pem` ein.

### HAProxy

```
frontend nts
    bind :4460
    mode tcp
    tcp-request inspect-delay 5s
    tcp-request content accept if { req_ssl_hello_type 1 }
    use_backend ntp_gui_nts if { req_ssl_sni -i zeit.example.com }

backend ntp_gui_nts
    mode tcp
    server ntpgui 192.168.1.10:4461 check
```

## Clients einrichten und prüfen

```
# chrony.conf auf dem Client
server zeit.example.com iburst nts
# nur wenn der Proxy außen nicht auf 4460 lauscht:
# server zeit.example.com iburst nts ntsport 4461
```

```bash
# Kommt das richtige Zertifikat an?
openssl s_client -connect zeit.example.com:4460 -servername zeit.example.com -alpn ntske/1 </dev/null \
  | openssl x509 -noout -subject -issuer -dates
# Auf dem Client: Mode „NTS“, KeyID und Cookies > 0
chronyc -N authdata
```
