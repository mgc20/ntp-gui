# Ausgabe vom Gerät prüfen

Ob ein Gerät ntp-gui folgt, weiß das Gerät selbst am besten. Führ dort einen der Befehle unten aus und füg die
Ausgabe unter **Geräte → Problem lösen** bei **Ausgabe vom Gerät prüfen** ein (`#/clients/probleme?s=ausgabe`). ntp-gui nennt dir
einen Befund und den nächsten Schritt.

## Unterstützte Befehle

| System | Befehl |
|---|---|
| Windows | `w32tm /query /status /verbose` (am genauesten), `w32tm /query /status` oder `w32tm /query /peers` |
| systemd | `timedatectl timesync-status` oder `timedatectl status` |
| chrony | `chronyc -n tracking` oder `chronyc -n sources` |
| ntpd/ntpsec | `ntpq -pn` |

Windows-Ausgaben gehen auf Deutsch und Englisch.

## Befunde

| Befund | Bedeutung | Nächster Schritt |
|---|---|---|
| folgt ntp-gui, Abweichung +0,3 ms | alles richtig | nichts |
| fragt time.windows.com statt ntp-gui | Das Gerät nutzt einen anderen Server, manchmal den Router | Zeitserver eintragen, siehe [Clients einrichten](clients-einrichten.md) |
| Quelle: Local CMOS Clock | Windows nutzt nur seine eigene Uhr | Zeitserver eintragen, `w32tm /resync /force` |
| Windows-Zeitdienst läuft nicht | Fehler 0x80070426 | `net start w32time` |
| letzte Synchronisierung vor 9 Tagen | Das Gerät fragt ntp-gui, übernimmt aber nichts | `w32tm /resync /force`, sonst Fehlersuche |
| ntp-gui eingetragen, aber nicht erreichbar | keine Antwort | Firewall und erlaubte Netze prüfen |
| NTP aus | Die Zeitabfrage ist abgeschaltet | `sudo timedatectl set-ntp true` |
| NTP an und synchronisiert | Der Server ist in dieser Ausgabe nicht zu sehen | `timedatectl timesync-status` oder `chronyc -n sources` einfügen |
| Gerätezeit liegt in der Zukunft | Die Uhr des Geräts geht mehr als einen Tag vor | `w32tm /resync /force` |
| eigene Referenzuhr, keine Netzquelle | Das Gerät folgt einer eigenen GPS- oder PPS-Uhr | nichts, wenn gewollt |

## Woran ntp-gui sich selbst erkennt

ntp-gui vergleicht die Ausgabe mit seinen eigenen Adressen und Namen, mit der **Adresse dieses Servers** unter
**Geräte → Eigene Geräte** und mit deinen anderen Servern. Namen löst es dabei nicht auf.

Steht dort „folgt nicht ntp-gui“, obwohl das Gerät richtig eingestellt ist?

- **ntp-gui im Docker-Bridge-Netz:** Trag die Adresse des Rechners unter **Eigene Geräte → Adresse dieses Servers**
  ein. Der Container kennt sie sonst nicht.
- **Eigener DNS-Name:** Nimm einen Befehl, der die IP-Adresse zeigt, z. B. `w32tm /query /status`. Oder öffne das
  Dashboard über genau diesen Namen.

## Datenschutz

- Der Text wird nur geprüft. ntp-gui speichert, protokolliert und verschickt ihn nicht.
- Im Befund stehen nur Quelle, Stratum, Abweichung und Alter.
- Der Text darf höchstens 32 KB groß sein.

## API

`POST /api/v1/clients/outputcheck` mit `{"text": "<Ausgabe>"}` (Recht `read`). Das geht auch mit
`WEB_READONLY=true`, denn es ändert nichts.

```bash
w32tm /query /status /verbose > status.txt   # in cmd.exe auf dem Windows-Rechner, Datei danach kopieren
python3 -c 'import json,sys; print(json.dumps({"text": sys.stdin.read()}))' < status.txt \
  | curl -s -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      --data-binary @- http://192.168.1.10:8080/api/v1/clients/outputcheck
```

Die Antwort enthält `type`, `type_label`, `generator` (passendes Format für Clients einrichten oder `null`), `level`
(`ok`, `warn`, `crit`, `info`), `title`, `text`, `next`, `follows` (`true`, `false`, `null` = unbekannt), `facts`
und `own_known`. Fehler: `OUTPUT_EMPTY`, `OUTPUT_BINARY`, `OUTPUT_UNKNOWN`, `VALIDATION` (400) und `TOO_LARGE`
(413).
