# Ausgabe vom Gerät prüfen (ab 1.16)

Ob ein Gerät wirklich ntp-gui folgt, weiß am besten das Gerät selbst. Statt Software auf dem Gerät zu
installieren, führst du dort einen Befehl aus, den das System ohnehin mitbringt, und fügst die Ausgabe auf der
Clients-Seite in die Karte **Ausgabe vom Gerät prüfen** ein (`#/clients?s=ausgabe`). ntp-gui erkennt den Befehl
und nennt **genau einen Befund** mit dem nächsten Schritt.

## Unterstützte Befehle

| System | Befehl | Was die Prüfung daraus liest |
|---|---|---|
| Windows | `w32tm /query /status /verbose` | Quelle und Quell-IP (ReferenceId), Leap Indicator, letzte Synchronisierung, Phasendifferenz, letzter Fehler |
| Windows | `w32tm /query /status` | wie oben, ohne Abweichung; das Datum der letzten Synchronisierung hat keine Zeitzone |
| Windows | `w32tm /query /peers` | eingetragene Server, Zustand (Active/Pending bzw. Aktiv/Ausstehend), Stratum |
| systemd | `timedatectl timesync-status` | Server (Adresse und Name), Stratum, Offset, Paketzähler, Leap |
| systemd | `timedatectl status` | NTP-Dienst an/aus/nicht vorhanden, Uhr synchronisiert, RTC in Ortszeit |
| chrony | `chronyc -n tracking` | Referenz, Stratum, Systemzeit-Abweichung, Zeitpunkt der letzten Aktualisierung |
| chrony | `chronyc -n sources` | alle Quellen mit Zustand (`*` gewählt, `?` nicht erreichbar, `x` verworfen …) |
| ntpd/ntpsec | `ntpq -pn` | alle Quellen mit Auswahlzeichen, Reach und Offset |

Windows-Ausgaben werden auf Englisch und Deutsch erkannt, auch mit Windows-Zeilenenden und mit der kopierten
Eingabeaufforderung davor. Bei chrony und ntpq geht es auch ohne `-n` (dann mit Namen statt Adressen).

## Befunde

Einige Beispiele:

| Befund | Bedeutung | Nächster Schritt |
|---|---|---|
| folgt ntp-gui, Abweichung +0,3 ms | Das Gerät hat diese Instanz gewählt | nichts |
| fragt time.windows.com statt ntp-gui | Das Gerät nutzt einen anderen Server | Zeitserver eintragen, siehe [Clients einrichten](clients-einrichten.md) |
| Quelle: Local CMOS Clock – Windows synchronisiert nicht | Windows nimmt die eigene Hardware-Uhr | Zeitserver eintragen, `w32tm /resync /force` |
| Windows-Zeitdienst läuft nicht | Fehler 0x80070426 | `net start w32time` |
| letzte Synchronisierung vor 9 Tagen | Gerät fragt ntp-gui, übernimmt aber nichts | `w32tm /resync /force`, sonst Fehlersuche |
| ntp-gui eingetragen, aber nicht erreichbar | Reach 0 bzw. Pending/Stratum 0 | Fehlersuche „Mein Gerät bekommt keine Zeit“ (Firewall, erlaubte Netze) |
| NTP aus | `timedatectl` meldet den NTP-Dienst als inaktiv | `sudo timedatectl set-ntp true` |
| NTP an und synchronisiert | Uhr wird gestellt, der Server ist aus dieser Ausgabe nicht erkennbar | `timedatectl timesync-status` oder `chronyc -n sources` einfügen |
| Gerätezeit liegt in der Zukunft | Die letzte Synchronisierung (Windows) liegt mehr als einen Tag nach der Uhrzeit dieser Instanz | `w32tm /resync /force`, mit `/verbose` die Abweichung prüfen |
| eigene Referenzuhr, keine Netzquelle | chrony bzw. ntpd folgt einer eigenen GPS-/PPS-Uhr (z. B. `PPS`, `#* PPS0`, `127.127.22.0`) | nichts, wenn gewollt; sonst Zeitserver eintragen |
| fragt fritz.box statt ntp-gui | Das Gerät fragt den eigenen Router, keinen öffentlichen Server | Zeitserver eintragen |

Der Befund verlinkt auf **Clients einrichten** mit dem passenden Format (Windows, systemd-timesyncd, chrony) und
bei Problemen auf die Fehlersuche.

## Woran ntp-gui sich selbst erkennt

Verglichen wird ohne Namensauflösung mit:

- den Adressen der Netzwerkschnittstellen dieser Instanz,
- der unter **Eigene Geräte** eingetragenen Adresse dieser Instanz,
- dem Rechnernamen, dem NTS-Namen und dem Namen in der Adresszeile des Browsers,
- den Adressen und Namen der eigenen Instanzen im Verbund.

Fragt das Gerät einen Kurznamen (`zeit`), passt er zum vollständigen Namen dieser Instanz (`zeit.home.arpa`).
Umgekehrt passt ein vollständiger Name nur, wenn auch die Domäne zu einem eigenen Namen gehört: Heißt der
Rechner `time` oder `ntp`, gilt `time.windows.com` deshalb nicht als ntp-gui. Bekannte öffentliche Zeitdienste
und der eigene Router (`fritz.box`) sind nie ntp-gui.

Läuft ntp-gui im Bridge-Netz, kennt der Container die Adresse des Docker-Hosts nicht – trage sie unter
**Eigene Geräte** als Adresse dieser Instanz ein (dort nur IP-Adressen). Fragt das Gerät einen weiteren Namen aus
deinem eigenen DNS, der auf ntp-gui zeigt, hilft die Adresse in der Ausgabe: `w32tm /query /status` nennt die
Quell-IP (ReferenceId bzw. Referenz-ID), `chronyc tracking` die Refid, `timedatectl timesync-status`,
`chronyc -n sources` und `ntpq -pn` die Adresse. Passt sie, gilt die Quelle als ntp-gui. Zeigt die Ausgabe nur den
Namen (`w32tm /query /peers`), öffne das Dashboard über diesen Namen – der Name in der Adresszeile gilt als Name
dieser Instanz.

## Datenschutz und Sicherheit

- Der Text bleibt bei der Prüfung: Er wird nicht gespeichert, nicht protokolliert, nicht ausgeführt und nicht
  weitergegeben. Auch das Dashboard hält ihn nur im Speicher der offenen Seite.
- Höchstens 32 KB; leerer Text, Binärdaten und unbekannte Ausgaben werden mit einem eigenen Fehlercode abgelehnt.
- Die Auswertung liest Zeile für Zeile mit festen, einfachen Mustern; überlange Zeilen werden übersprungen.
- Im Befund stehen nur die nötigen Werte (Quelle, Stratum, Abweichung, Alter) – keine Zeitzone, kein
  Rechnername des Geräts.

## API

`POST /api/v1/clients/outputcheck` mit `{"text": "<Ausgabe>"}` – Recht `read`. Aus dem Dashboard gilt die
übliche Prüfung gegen fremde Seiten (Kopf `X-NTP-GUI`, Origin). Der Endpunkt ändert nichts und ist deshalb auch
bei `WEB_READONLY=true` erreichbar; Schlüssel mit Recht `summary` oder `clock` bekommen 403.

`TOKEN` ist ein API-Schlüssel mit Recht `read` (System → Einstellungen → Dashboard & Zugang).

```bash
w32tm /query /status /verbose > status.txt   # in cmd.exe auf dem Windows-Rechner, Datei danach kopieren
python3 -c 'import json,sys; print(json.dumps({"text": sys.stdin.read()}))' < status.txt \
  | curl -s -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      --data-binary @- http://192.168.1.10:8080/api/v1/clients/outputcheck
```

Antwort: `type`, `type_label`, `generator` (Format für Clients einrichten oder `null`), `level` (`ok`, `warn`,
`crit`, `info`), `title`, `text`, `next`, `follows` (`true`, `false` oder `null`, wenn die Ausgabe es nicht zeigt),
`facts` und `own_known`. Fehler: `OUTPUT_EMPTY`, `OUTPUT_BINARY`, `OUTPUT_UNKNOWN`, `VALIDATION` (400) und
`TOO_LARGE` (413).
