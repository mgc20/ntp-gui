# Clients einrichten: der Konfigurator

Der Konfigurator (**Clients → Konfigurator öffnen**, `#/clients/einrichten`) schreibt fertige Einstellungen für
Geräte, die ihre Zeit von ntp-gui holen sollen. Er erzeugt **nur Text** und verbindet sich mit keinem Gerät. Du
spielst die Einstellungen selbst ein.

## Eingaben

| Feld | Bedeutung |
|---|---|
| Dieser Server | Adresse, unter der die Geräte ntp-gui erreichen. Eine Änderung gilt nur für diese Ausgabe. Dauerhaft änderst du sie unter **Clients → Eigene Geräte → Adresse dieses Servers** |
| Meine anderen Server | aus **System → Meine Server**. Vorgewählt ist, wessen letzte NTP-Messung gelang. Hat der Eintrag eine NTP-Adresse, steht diese da |
| Weitere Server | Namen oder IP-Adressen, mit Komma getrennt. Zusammen höchstens 8 |
| Gemeinsame Adresse | optional: ein Name für mehrere Server oder eine virtuelle IP |
| NTS | nur wählbar, wenn dieser Server NTS anbietet. Wirkt nur mit chrony |
| Abfrageintervall | 16 bis 1024 s oder Standard des Geräts |
| Ersatzquelle | optional: gilt nur, wenn kein eigener Server brauchbar ist, z. B. `pool.ntp.org` |

Erlaubt sind nur IP-Adressen und gültige Hostnamen. Sonderzeichen lehnt ntp-gui ab, damit nichts Fremdes in deine
Konfigurationsdateien gelangt.

## Formate

### chrony

Datei `/etc/chrony/sources.d/ntp-gui.sources`, danach `sudo chronyc reload sources`:

```
# ntp-gui als Zeitquelle (Client-Konfigurator)
server 192.168.1.10 iburst minpoll 6 maxpoll 6 prefer
server zeit2.heim.lan iburst minpoll 6 maxpoll 6 prefer
pool pool.ntp.org iburst maxsources 2
```

- In `chrony.conf` muss `sourcedir /etc/chrony/sources.d` stehen. Debian und Ubuntu haben das schon. Sonst ergänze
  die Zeile und starte chrony einmal neu.
- Mit Ersatzquelle bekommen deine Server `prefer`.
- Mit NTS trägst du den Namen aus dem Zertifikat ein, nicht die IP. Ein selbst signiertes Zertifikat braucht auf dem
  Client `ntstrustedcerts`.
- Prüfen: `chronyc sources`, mit NTS auch `chronyc -N authdata`.

### systemd-timesyncd

Datei `/etc/systemd/timesyncd.conf.d/ntp-gui.conf`, danach `sudo systemctl restart systemd-timesyncd`:

```
[Time]
NTP=192.168.1.10 zeit2.heim.lan pool.ntp.org
PollIntervalMinSec=64
PollIntervalMaxSec=64
```

Die Ersatzquelle steht als letzte in `NTP=`. timesyncd wechselt zum nächsten Server, wenn einer nicht antwortet.
`FallbackNTP=` hilft hier nicht: Es gilt nur, wenn gar kein Server eingetragen ist. timesyncd kann kein NTS.
Prüfen: `timedatectl timesync-status`.

### Windows (w32time)

Eingabeaufforderung als Administrator:

```
w32tm /config /manualpeerlist:"192.168.1.10,0x8 zeit2.heim.lan,0x8" /syncfromflags:manual /update
w32tm /resync /force
```

Die Zahl hinter dem Server steuert das Verhalten: `0x8` normal, `0x1` eigenes Abfrageintervall, `0x2` nur als
Ersatz. Zusammengezählt ergibt das z. B. `0xb`. Alternativ lädst du eine `.reg`-Datei mit denselben Werten herunter.

Im Active Directory geht es per Gruppenrichtlinie:
`Computerkonfiguration\Administrative Vorlagen\System\Windows-Zeitdienst\Zeitanbieter`, Richtlinien
*„Windows-NTP-Client konfigurieren“* und *„Windows-NTP-Client aktivieren“*. Windows kann kein NTS. Prüfen:
`w32tm /query /status` und `w32tm /query /peers`.

### cloud-init

```yaml
#cloud-config
ntp:
  enabled: true
  ntp_client: chrony
  servers:
    - "192.168.1.10"
```

Der `ntp:`-Block kennt weder NTS noch Vorrang oder Abfrageintervall. Mit NTS schreibt der Konfigurator darum die
chrony-Datei per `write_files`. Prüfen: `cloud-init status --long` und `chronyc sources`.

### Ansible

Ein Playbook kopiert die chrony-Datei und lädt die Quellen neu. Prüfen:
`ansible all -b -m ansible.builtin.command -a "chronyc sources"`.

### DHCP

DHCP verteilt nur **Adressen**. Namen und Ersatzquelle fehlen hier.

```
# dnsmasq / Pi-hole
dhcp-option=option:ntp-server,192.168.1.10
dhcp-option=option6:ntp-server,[fd00::10]

# ISC dhcpd (dhcpd.conf bzw. dhcpd6.conf)
option ntp-servers 192.168.1.10;
option dhcp6.sntp-servers fd00::10;
```

Für Kea gibt es eine `option-data`-Liste als JSON: `Dhcp4` mit `ntp-servers` (Option 42), `Dhcp6` mit `sntp-servers`
(Option 31). Übernimm sie in den vorhandenen Abschnitt und ersetze nicht die ganze Datei. Führ nur die Prüfzeile
deines DHCP-Servers aus:

```
dnsmasq --test
dhcpd -t -cf /etc/dhcp/dhcpd.conf
dhcpd -6 -t -cf /etc/dhcp/dhcpd6.conf
kea-dhcp4 -t /etc/kea/kea-dhcp4.conf
kea-dhcp6 -t /etc/kea/kea-dhcp6.conf
```

**Anderer Port:** Hat ntp-gui nicht Port 123 (`NTP_PORT`), klappt das nur mit chrony. Alle anderen Geräte fragen
immer Port 123.

## Hat es geklappt?

Trag unter dem Konfigurator die Adresse des Geräts ein. Sobald es diesen Server fragt, erscheint es dort. ntp-gui
sendet dafür nichts. Hinter NAT oder einem Proxy siehst du dessen Adresse.

Genauer geht es mit der Ausgabe vom Gerät selbst: [Ausgabe prüfen](ausgabe-pruefen.md).

## API

`GET /api/v1/clients/config` (Recht `read`) liefert dieselben Texte. Parameter: `servers` (mit Komma), `shared`,
`fallback`, `nts` (1), `poll` (4 bis 10, als Zweierpotenz in Sekunden) und `format` (`chrony`, `timesyncd`,
`windows`, `cloudinit`, `ansible`, `dhcp`). Ungültige Eingaben ergeben `400` mit `VALIDATION`.

```bash
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://192.168.1.10:8080/api/v1/clients/config?servers=192.168.1.10&poll=6&format=chrony"
```
