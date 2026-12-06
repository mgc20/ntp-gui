# Clients einrichten – der Konfigurator (ab 1.16)

Der Konfigurator auf der Seite **Clients → Konfigurator öffnen** (`#/clients/einrichten`) erzeugt fertige
Einstellungen für Geräte, die ntp-gui als Zeitserver nutzen sollen. ntp-gui baut dabei **nur Text**: Es verbindet
sich mit keinem Gerät, und auf den Geräten läuft keine zusätzliche Software. Eingespielt wird mit den Bordmitteln
der Geräte bzw. mit dem Werkzeug, das du ohnehin nutzt (Ansible, cloud-init, DHCP-Server). Befehle für Router und
Switches gibt es bewusst nicht.

## Eingaben

| Feld | Bedeutung |
|---|---|
| Diese Instanz | Adresse von ntp-gui aus Sicht der Geräte – vorbelegt mit der unter **Clients → Eigene Geräte** gespeicherten „Adresse dieser Instanz“, sonst mit der LAN-Adresse, die das Dashboard kennt. Eine Änderung hier gilt nur für diese Ausgabe; dauerhaft (auch für die Schnipsel der Clients-Seite und „Ausgabe prüfen“) änderst du sie unter „Eigene Geräte“ |
| Weitere eigene Instanzen | Instanzen aus **System → Instanzen** (Verbund) – der Rechnername aus ihrer Dashboard-Adresse |
| Weitere Server | frei eingetragene Namen oder IP-Adressen, mit Komma getrennt (zusammen höchstens 8) |
| Gemeinsame Adresse | optional: ein Name mit mehreren A/AAAA-Einträgen oder eine virtuelle IP (z. B. keepalived) |
| NTS | nur wählbar, wenn diese Instanz selbst NTS anbietet (System → Einstellungen → Quellen, Abschnitt NTS, mit Zertifikat) |
| Poll-Intervall | Zweierpotenz 4–10 (16 s … 1024 s) oder „Standard des Geräts“ |
| Notfall-Quelle | optional: gilt nur, wenn keine Instanz brauchbar ist (z. B. `pool.ntp.org`) |

Angenommen werden nur IPv4-/IPv6-Adressen und Hostnamen nach RFC 1123 (Buchstaben, Ziffern, Bindestrich, Punkt;
höchstens 253 Zeichen, Labels bis 63). Zeilenumbrüche, Steuerzeichen, Anführungszeichen, Leerzeichen, `;`, `$`,
Klammern und Zonenangaben (`%eth0`) werden abgelehnt – so kann ein Eintrag keine zusätzliche Zeile in eine
Konfigurationsdatei, keinen zusätzlichen Registry-Wert und keinen neuen YAML- oder JSON-Schlüssel erzeugen.

## Formate

### chrony

Datei `/etc/chrony/sources.d/ntp-gui.sources`, danach `sudo chronyc reload sources` – ohne Neustart.

```
# ntp-gui als Zeitquelle (Client-Konfigurator)
server 192.168.1.10 iburst minpoll 6 maxpoll 6 prefer
server zeit2.heim.lan iburst minpoll 6 maxpoll 6 prefer
pool pool.ntp.org iburst maxsources 2
```

- chrony liest das Verzeichnis nur mit `sourcedir /etc/chrony/sources.d` in `chrony.conf` (Debian und Ubuntu
  haben das schon; sonst ergänzen und chrony einmal neu starten).
- Mit Notfall-Quelle tragen die eigenen Server `prefer` – die Notfall-Quelle zählt nur, wenn keiner brauchbar ist.
- Mit NTS bekommt jede eigene Zeile `nts` (und `ntsport`, wenn der NTS-KE-Port nicht 4460 ist). Trag dann den
  Namen aus dem Zertifikat ein, nicht die IP. Ein selbst signiertes Zertifikat braucht auf dem Client
  `ntstrustedcerts`.
- Prüfen: `chronyc sources` (mit NTS zusätzlich `chronyc -N authdata`).

### systemd-timesyncd

Datei `/etc/systemd/timesyncd.conf.d/ntp-gui.conf`, danach `sudo systemctl restart systemd-timesyncd`.

```
[Time]
NTP=192.168.1.10 zeit2.heim.lan pool.ntp.org
PollIntervalMinSec=64
PollIntervalMaxSec=64
```

Die Notfall-Quelle (hier `pool.ntp.org`) steht als letzter Eintrag in `NTP=`: timesyncd fragt die Server der
Reihe nach und wechselt zum nächsten, wenn einer nicht antwortet. Einen festen Vorrang kennt timesyncd nicht.
`FallbackNTP=` nutzt timesyncd nur, wenn gar kein Server eingetragen ist – neben `NTP=` griffe es nie.
timesyncd kann kein NTS und fragt immer Port 123. Prüfen: `timedatectl timesync-status`.

### Windows (w32time)

Für Einzelrechner (Eingabeaufforderung als Administrator):

```
w32tm /config /manualpeerlist:"192.168.1.10,0x8 zeit2.heim.lan,0x8" /syncfromflags:manual /update
w32tm /resync /force
```

Flags: `0x8` Client-Modus, `0x1` eigenes Poll-Intervall (`SpecialPollInterval`), `0x2` nur als Ausweich (für die
Notfall-Quelle, mit eigenem Poll-Intervall also `0xb`). Die `.reg`-Datei (Download mit CRLF-Zeilenenden) setzt dieselben Werte unter
`HKLM\SYSTEM\CurrentControlSet\Services\W32Time`. Für viele Rechner im Active Directory per Gruppenrichtlinie:
`Computerkonfiguration\Administrative Vorlagen\System\Windows-Zeitdienst\Zeitanbieter`,
Richtlinien *„Windows-NTP-Client konfigurieren“* und *„Windows-NTP-Client aktivieren“*. Windows kann kein NTS.
Prüfen: `w32tm /query /status` und `w32tm /query /peers`.

### cloud-init

```yaml
#cloud-config
ntp:
  enabled: true
  ntp_client: chrony
  servers:
    - "192.168.1.10"
```

Der `ntp:`-Block kennt weder NTS noch Vorrang noch Poll-Intervall noch einen anderen Port als 123. Mit NTS schreibt der Konfigurator deshalb das
chrony-Drop-in per `write_files` und lädt die Quellen per `runcmd` neu. Prüfen: `cloud-init status --long` und
`chronyc sources`.

### Ansible

Ein Playbook mit einem Task (`ansible.builtin.copy` des chrony-Drop-ins) und dem Handler
`chronyc reload sources`. Prüfen: `ansible all -b -m ansible.builtin.command -a "chronyc sources"`.

### DHCP

DHCP verteilt nur **Adressen** – Namen fehlen hier, die Notfall-Quelle auch. Einen Port verteilt DHCP nicht: Die
Geräte fragen Port 123.

```
# dnsmasq / Pi-hole
dhcp-option=option:ntp-server,192.168.1.10
dhcp-option=option6:ntp-server,[fd00::10]

# ISC dhcpd (dhcpd.conf bzw. dhcpd6.conf)
option ntp-servers 192.168.1.10;
option dhcp6.sntp-servers fd00::10;
```

Kea bekommt die `option-data`-Liste als JSON für `Dhcp4` (`ntp-servers`, Option 42) bzw. `Dhcp6`
(`sntp-servers`, Option 31; neuere Kea-Versionen kennen auch Option 56 `ntp-server`). Die Liste in den vorhandenen
Abschnitt übernehmen, nicht die Datei ersetzen. Die Prüfzeilen folgen den erzeugten
Blöcken, je Befehl eine Zeile – nur die des genutzten DHCP-Servers ausführen:

```
dnsmasq --test
dhcpd -t -cf /etc/dhcp/dhcpd.conf
dhcpd -6 -t -cf /etc/dhcp/dhcpd6.conf
kea-dhcp4 -t /etc/kea/kea-dhcp4.conf
kea-dhcp6 -t /etc/kea/kea-dhcp6.conf
```

Lauscht ntp-gui nicht auf Port 123 (Einstellung `NTP_PORT`), weisen timesyncd, Windows, cloud-init (ohne NTS) und
DHCP darauf hin – diese Geräte fragen immer Port 123. chrony bekommt `port …`.

## Hat es geklappt?

Unter dem Konfigurator trägst du die Adresse des eingerichteten Geräts ein. ntp-gui erkennt es **passiv**: Sobald
das Gerät diesen Server fragt, steht es in der Client-Liste oder in der passiven Messung – ntp-gui sendet dafür
nichts. „Neu seit dem Öffnen dieser Seite“ zeigt Adressen, die erst danach zum ersten Mal fragen; verlässt du die
Seite und öffnest sie wieder, beginnt die Liste von vorn. Hinter NAT oder einem Proxy erscheint dessen
Adresse.

Genauer geht es mit der Sicht des Geräts selbst: Die Prüfzeile (z. B. `w32tm /query /status /verbose` oder
`chronyc -n sources`) ausführen und ihre Ausgabe unter **Clients → Ausgabe vom Gerät prüfen** einfügen – siehe
[ausgabe-pruefen.md](ausgabe-pruefen.md).

## API

`GET /api/v1/clients/config` (Recht `read`) – Parameter `servers` (mit Komma), `shared`, `fallback`, `nts` (1),
`poll` (4–10) und optional `format` (`chrony`, `timesyncd`, `windows`, `cloudinit`, `ansible`, `dhcp`).
Antwort: geprüfte Parameter, je Format Blöcke (Titel, Zielpfad, Dateiname, Text), Befehl zum Übernehmen,
Prüfzeile und Hinweise. Ungültige Eingaben: HTTP 400 mit Code `VALIDATION`. Der Endpunkt liest nur Einstellungen
und die Liste der Instanzen (ohne Schlüssel) und baut Text – keine Namensauflösung, keine Verbindung.

```bash
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://192.168.1.10:8080/api/v1/clients/config?servers=192.168.1.10&poll=6&format=chrony"
```
