# Zeitserver erzwingen

Viele Geräte ignorieren den Zeitserver aus DHCP und fragen fest eingebaute Namen wie `time.windows.com`. Ohne Internet
gehen sie dann falsch. Unter **Geräte → Gerät einrichten → Gerät ignoriert den Router** gibt es
fertige Anleitungen mit der Adresse deines Servers und eine Prüfung.

| Weg | Wie | Erreicht nicht |
|---|---|---|
| **DNS-Umschreibung** | Dein DNS-Server nennt für `time.windows.com` und andere die Adresse von ntp-gui | Geräte mit fester IP-Adresse oder eigenem DNS |
| **Firewall-Umleitung** (DNAT) | Der Router leitet alle NTP-Pakete (UDP 123) ins Internet zu ntp-gui um | – |

Am gründlichsten sind beide zusammen. Anleitungen gibt es für AdGuard Home, Pi-hole, dnsmasq und Unbound sowie für
OPNsense/pfSense, MikroTik, OpenWrt, nftables und UniFi. Eigene Namen, etwa den Server einer Kamera, ergänzt du unter
**Einstellungen → LAN-Server → Erweitert → Weitere Namen für „Zeitserver erzwingen“**.

## Darauf musst du achten

- **Nimm ntp-gui selbst aus.** Sonst fragt es am Ende sich selbst und hat keine echte Quelle mehr. In der Firewall ist
  das eine Ausnahme für seine Adresse. Beim DNS bekommt ntp-gui einen anderen DNS-Server oder eine Ausnahme (AdGuard:
  `client=~<IP>`).
- **Gerät und ntp-gui im selben Netz (Hairpin):** ntp-gui antwortet am Router vorbei, und das Gerät verwirft die Antwort.
  Die Anleitungen enthalten dafür eine Masquerade-Regel. ntp-gui sieht dann nur den Router. Sauberer ist ein eigenes VLAN
  für ntp-gui.
- **DNS-Umleitung per Firewall (Port 53, optional):** Nimm ntp-gui **und** deinen DNS-Server davon aus. Sonst fragt der
  DNS-Server sich selbst.
- **IPv6:** Beantworte AAAA-Anfragen leer, sonst weichen Geräte darüber aus.
- **NTS-Namen nie umschreiben.** NTS prüft das Zertifikat. Nach einer Umleitung bekommt das Gerät **gar keine** Zeit mehr.
  Deshalb fehlen `time.cloudflare.com`, `nts.netnod.se`, `ptbtime1–4.ptb.de`, `nts.time.nl` und `ntp.zeitgitter.net` in
  der Liste. Als Quellen für ntp-gui sind sie gerade deshalb gut.
- **Fernseher von Samsung und LG** holen die Zeit per HTTPS. Eine Umleitung stört dort nur.
- **Anderer NTP-Port als 123:** Dann hilft nur die Firewall-Umleitung.

## Prüfen

Der Knopf **Prüfen** fragt die bekannten Namen und zwei öffentliche Server ab. Du siehst je Name, ob die Umschreibung
wirkt, ob sie nur teilweise wirkt (meist fehlt die AAAA-Sperre) oder ob eine **Schleife** besteht. Gesendet werden nur
normale NTP- und DNS-Anfragen, nur auf deinen Klick und höchstens alle 30 s. Ob ein **Gerät** umgeleitet wird, zeigt nur
der Selbsttest auf dem Gerät selbst.

## DNS für ntp-gui

Schreibt dein DNS-Server Zeitserver-Namen um, gib ntp-gui eigene DNS-Server. Das geht unter **Einstellungen → Quellen →
DNS für ntp-gui** oder per Umgebung:

```yaml
environment:
  DNS_MODE: dot
  DNS_DOT: "dns.quad9.net one.one.one.one"
```

| Variable | Standard | Bedeutung |
|---|---|---|
| `DNS_MODE` | `system` | `system` (DNS des Containers), `servers` (feste IP-Adressen), `dot` (DNS-over-TLS) oder `doh` (DNS-over-HTTPS) |
| `DNS_SERVERS` | – | Für `servers`: IP-Adressen, optional mit `:port` |
| `DNS_DOT` | – | Für `dot`: Servernamen, optional mit `:port` (Standard 853) |
| `DNS_DOH` | – | Für `doh`: `https://`-Adressen, etwa `https://dns.quad9.net/dns-query` |
| `DNS_PIN` | – | Feste Adressen für DoT/DoH, etwa `dns.quad9.net=9.9.9.9` |
| `DNS_FALLBACK` | `true` | System-DNS als Ersatz, wenn keiner deiner Server antwortet |

- **Nimm zwei Server verschiedener Betreiber.** Ohne DNS gibt es für NTS-Quellen keinen neuen Schlüssel.
- DoT und DoH sind verschlüsselt. Eine Umleitung von Port 53 trifft sie nicht.
- ntp-gui startet dafür einen kleinen Weiterleiter auf `127.0.0.1` und trägt ihn in `/etc/resolv.conf` ein. Beim
  Zurückschalten und Beenden stellt es das Original wieder her.
- Es prüft jeden Server 20 s nach dem Start und dann alle 15 min. Ausfall und Rückkehr stehen im Ereignisprotokoll.
- **Mit `read_only: true`** setz beim Dienst `dns: [127.0.0.1]`. Dann fehlt der System-DNS, und du brauchst `DNS_PIN` oder
  den Modus `servers`.
- Link-local- und Metadaten-Adressen lehnt ntp-gui als DNS-Server ab. Mit `OUTBOUND_TARGETS=public` gehen nur öffentliche.

## Schleifen erkennen

Fehlt die Ausnahme für ntp-gui, zeigt eine Zeitquelle auf ntp-gui selbst. Das erkennt ntp-gui laufend und meldet es als
kritischen Hinweis und Ereignis, mit der vermutlichen Ursache. An der Zeit ändert die Erkennung nichts.

- **Ursache DNS:** Trag eigene Server unter „DNS für ntp-gui“ ein. Oder leg in AdGuard eine Ausnahme an:
  `@@||pool.ntp.org^$dnsrewrite,client=<IP-von-ntp-gui>`.
- **Ursache Firewall:** Nimm die Adresse von ntp-gui in der Umleitungsregel aus, oder stell ntp-gui in ein eigenes VLAN.
