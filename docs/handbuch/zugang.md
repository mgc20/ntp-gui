# Zugang

## Passwort

Ab Werk läuft das Dashboard ohne Passwort. Dann kann **jedes Gerät im Netz** alles ändern und sogar ein eigenes Passwort
setzen. Vergib deshalb eins unter **Einstellungen → Dashboard & Zugang**.

Könnten Fremde den Port 8080 erreichen, etwa auf einem VPS, ist ein Passwort Pflicht:

```yaml
    environment:
      WEB_REQUIRE_AUTH: "true"
      WEB_USER: "admin"
      WEB_PASSWORD_FILE: /run/secrets/ntp_gui_password   # oder WEB_PASSWORD: "…"
    secrets: [ntp_gui_password]
secrets:
  ntp_gui_password:
    file: ./ntp-gui-passwort.txt
```

- Mit `WEB_REQUIRE_AUTH=true` bleibt das Dashboard ohne Passwort gesperrt (`503`). Nur `/healthz` und `/readyz` antworten.
- [Empfangene Lebenszeichen](../integrationen/lebenszeichen-empfangen.md) unter `/ping/<token>` brauchen keine Anmeldung. Solange
  das Dashboard gesperrt ist, gelten sie nicht.
- Ein Passwort unter 12 Zeichen, ein Beispielwert wie `bitte-aendern` oder eines gleich dem Benutzernamen gilt als schwach.
  Mit `WEB_REQUIRE_AUTH=true` zählt es als nicht gesetzt.
- Nur `WEB_USER` ohne Passwort sperrt das Dashboard. Nur `WEB_PASSWORD` heißt: Benutzer `admin`.
- Das Passwort aus der Umgebung gilt vor dem aus dem Dashboard.
- Zum Ändern oder Entfernen brauchst du das bisherige Passwort.

### Passwort aus einer Datei

`WEB_PASSWORD_FILE` liest das Passwort aus einer Datei, etwa einem Docker Secret, und hat Vorrang vor `WEB_PASSWORD`. Ist die
Datei leer oder nicht lesbar, bleibt das Dashboard gesperrt.

Zum Ändern **überschreib** die Datei (`… > datei`). Das neue Passwort gilt nach etwa 30 s. Ersetzt du sie stattdessen (`mv`,
`sed -i`, viele Editoren), sieht der Container weiter die alte. Dann hilft `docker compose up -d --force-recreate`.

### Schutz gegen Raten

- Nach 5 Fehlversuchen muss eine Adresse warten: erst 2 s, dann immer länger, höchstens 15 min. Der Server antwortet solange
  mit `429`.
- Bei über 30 Fehlversuchen je Minute aus vielen Quellen bremst ntp-gui alle neuen Anmeldungen für 1 min. Ausgenommen sind
  Adressen, von denen in den letzten 30 Tagen eine Anmeldung gelang.
- Fehlversuche stehen mit Adresse im Container-Log (`[web] Anmeldung fehlgeschlagen von …`), passend für fail2ban.
- **Hinter einem Reverse Proxy** zählt die echte Adresse nur, wenn er in `TRUSTED_PROXIES` steht.

Ein Angreifer mit vielen Adressen kann die Bremse dauerhaft auslösen. Stell das Dashboard auf einem VPS deshalb nicht offen ins
Internet, sondern schütz es am Proxy, per VPN oder mit fail2ban.

### Abmelden

Der Knopf steht unten auf der Seite. Der Browser vergisst dann das Passwort. Klappt das nicht, schließ alle Fenster. Glaubst
du, dass jemand das Passwort kennt, ändere es.

**API-Schlüssel aus der Zeit ohne Passwort** sind mit „ohne Passwort angelegt“ markiert. Widerrufe alle, die du nicht kennst.

## HTTPS

ntp-gui spricht nur HTTP. **Ohne HTTPS gehen Passwort und API-Schlüssel lesbar durchs Netz.** Verschlüsseln übernimmt ein
Reverse Proxy, am einfachsten Caddy auf demselben Rechner:

1. Setz bei ntp-gui `WEB_BIND=127.0.0.1` und `TRUSTED_PROXIES=127.0.0.1/32,::1/128`.
2. Leg Caddy nach dem [fertigen Beispiel](../integrationen/https.md#variante-a-caddy-als-eigener-stack-fertiges-beispiel) an.
3. Trag Caddys Root-Zertifikat auf deinen Geräten ein, damit der Browser nicht warnt.

Nginx Proxy Manager, Zoraxy und Traefik gehen auch, siehe [HTTPS](../integrationen/https.md). Läuft der Proxy auf einem anderen
Gerät, bleibt die Strecke vom Proxy zu ntp-gui unverschlüsselt.

**`TRUSTED_PROXIES`** nennt die Adressen deiner Proxys. Nur ihnen glaubt ntp-gui die echte Client-Adresse und die Angabe
„HTTPS“. Steht ein Proxy noch nicht darin, bietet die Übersicht **Als vertrauenswürdigen Proxy eintragen** an.

**Der HTTPS-Hinweis** in der Übersicht nennt, wer ungeschützt zugegriffen hat und warum. Er verschwindet eine Stunde nach dem
letzten Zugriff dieser Art, spätestens nach 24 Stunden. Meldet dein Proxy nicht, ob HTTPS benutzt wurde, steht dort, welcher
Kopf fehlt.

## Erlaubte Namen

Ohne Passwort könnte eine fremde Webseite über deinen Browser das Dashboard lesen (**DNS-Rebinding**). Deshalb antwortet ntp-gui
ohne Passwort nur unter diesen Namen:

- IP-Adressen, `localhost` und Namen ohne Punkt wie `raspberrypi`
- lokale Endungen: `*.local`, `*.lan`, `*.home.arpa`, `*.internal`, `*.home`, `*.corp`, `*.localdomain`, `*.intranet`,
  `*.private`, `*.speedport.ip`
- der NTS-Name (`NTS_SERVER_NAME`)
- Namen unter **Einstellungen → Dashboard & Zugang → Erlaubte Namen** und in `WEB_ALLOWED_HOSTS`

Andere Namen bekommen `403`. **`*.fritz.box` musst du selbst eintragen**, denn `.box` ist eine öffentliche Endung. Mit Passwort
oder API-Schlüssel gilt jeder Name.

Schreib einen Namen pro Zeile. `*.example.org` erlaubt alle Unternamen. Nicht erlaubt sind Ports, ganze Endungen wie `*.com` und
Platzhalter bei DynDNS-Anbietern wie `*.duckdns.org`. Bist du ausgesperrt, öffne das Dashboard über die IP-Adresse.
`WEB_ALLOWED_HOSTS=*` schaltet den Schutz ganz ab.

Die [Vollbild-Uhr ohne Anmeldung](uhr.md#ohne-anmeldung) antwortet unter jedem Namen.
