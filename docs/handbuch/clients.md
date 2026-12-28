# Clients

Die Seite **Geräte** zeigt, wer deinen Zeitserver fragt und wie genau die Uhren gehen. Für Geräte, die ihn nicht von
selbst nutzen, gibt es [Zeitserver erzwingen](erzwingen.md).

## Die Geräteliste

Jedes Gerät hat eine Zeile, egal ob es selbst fragt, regelmäßig geprüft wird oder beides. Auffällige stehen oben.

- **Zahlen oben:** Ein Klick filtert die Liste: *geht falsch*, *melden sich nicht*, *neu*, *ohne Namen*. Gesucht wird nach
  Name, Adresse und dem Kürzel einer Prüfung (`d3`).
- **Namen geben:** direkt in der Zeile. Im Filter *neu* oder *ohne Namen* geht es der Reihe nach: Enter speichert und
  springt zum nächsten Gerät, am Handy die Taste „Weiter“.
- **Rückfragen:** „Ist das Tablet?“ steht da, wenn ntp-gui ein bekanntes Gerät an einer neuen Adresse vermutet. „Ja“
  übernimmt Namen und Einstellungen, „Nein“ lässt die Geräte getrennt.
- **Auswählen:** mehrere Geräte auf einmal stummschalten oder entfernen. „Alle“ nimmt im Filter *melden sich nicht* nur
  Geräte, die seit über 30 Tagen still sind, und nie solche, die nur geprüft werden.
- **⋯ und ⚙:** alles zu einem Gerät und die Einstellungen der Liste.

| Zustand | Bedeutung |
|---|---|
| geht falsch | mindestens 0,5 s daneben |
| meldet sich nicht mehr | Das Gerät hat regelmäßig gefragt und schweigt jetzt. |
| antwortet nicht | Die regelmäßige Prüfung bekommt keine Antwort. Geht die Uhr laut den eigenen Anfragen des Geräts richtig, ist das nur ein Hinweis. |
| ohne gültige Zeit | Das geprüfte Gerät hat selbst keine Zeit. |
| Uhrzeit unbekannt | Das Gerät verrät seine Uhrzeit nicht. Kein Fehler. |

## Per DHCP verteilen (Option 42)

DHCP teilt den Geräten die Adresse des Zeitservers mit. Trag sie im DHCP-Server ein, hier mit `192.168.1.10`:

**ISC dhcpd** (`/etc/dhcp/dhcpd.conf`)
```
option ntp-servers 192.168.1.10;
```

**Kea DHCPv4** (`kea-dhcp4.conf`)
```json
"option-data": [
  { "name": "ntp-servers", "data": "192.168.1.10" }
]
```

**dnsmasq**
```
dhcp-option=42,192.168.1.10
```

**MikroTik RouterOS**
```
/ip dhcp-server network set [find] ntp-server=192.168.1.10
```

| System | Weg |
|---|---|
| OPNsense / pfSense | Services → DHCP Server → (Interface) → *NTP Server 1* |
| UniFi | Settings → Networks → (Netzwerk) → DHCP → *NTP Server* |
| Windows Server | Bereichsoptionen → *042 NTP-Server* |
| FRITZ!Box | Verteilt Option 42 nicht frei. Nutze Heimnetz → Netzwerk → Netzwerkeinstellungen → *Zeitserver*, falls vorhanden, sonst stell die Geräte einzeln ein. |

Für IPv6 gibt es Option 42 nicht. Dort verteilst du den Zeitserver über DHCPv6 Option 56 oder den Router Advertisement
Daemon.

## Geräte einzeln einrichten

**Geräte → Gerät einrichten** baut fertige Einstellungen zum Kopieren für chrony, systemd-timesyncd, Windows,
cloud-init, Ansible und DHCP, jeweils mit einem Befehl zum Prüfen. ntp-gui erzeugt nur Text und verbindet sich mit keinem
Gerät. „Hat es geklappt?“ zeigt danach, ob das Gerät schon fragt.

Hat dieser Server sein [NTS-Zertifikat selbst erzeugt](nts.md#zertifikat-selbst-erzeugen), braucht das Gerät dafür zusätzlich
dessen Datei. Der Konfigurator schreibt sie mit in die Zeilen für chrony, cloud-init und Ansible. Hast du das Dashboard über
`http://` geöffnet, vergleich vorher den Fingerabdruck; die Befehle stehen über den Zeilen. Details:
[Clients einrichten](../integrationen/clients-einrichten.md).

## Wie genau gehen die Uhren?

Jede NTP-Anfrage enthält die Uhrzeit des Geräts. ntp-gui vergleicht sie mit der eigenen und zeigt die Abweichung. Positiv
heißt: Die Uhr des Geräts geht vor. Die Laufzeit im Netz zählt mit, meist unter 1 ms. An die Geräte wird dafür nichts
gesendet.

| Zustand | Bedeutung |
|---|---|
| messbar | Das Gerät sendet seine echte Uhrzeit. Das tun Windows, systemd-timesyncd, ntpd und viele IoT-Geräte. |
| verschleiert | Es sendet absichtlich eine Zufallszahl, etwa chrony und NTS-Clients. Kein Fehler. |
| ohne Zeitstempel | Es sendet keine Uhrzeit. |
| Uhr > 1 Tag daneben | Die Uhr geht wirklich falsch, oft nach einem Batteriewechsel. |

Voraussetzungen:

- **`NET_RAW`:** bei Docker Standard. Mit `cap_drop: [ALL]` ergänze `cap_add: [NET_RAW]`, die Vorlagen tun das.
- **`network_mode: host`:** Hinter der Docker-Bridge erscheinen alle Geräte unter einer Adresse.

Die Werte bleiben auf diesem Server. Abschalten: `CLIENTMON=false` oder in den Einstellungen, ohne Neustart.

## Ein Gerät im Detail

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../screenshots/clients-detail-dark.png">
  <img alt="Detailseite eines Clients: Abweichung über die Zeit, Abstand der Anfragen, vermutete Software und Gerätedaten" src="../screenshots/clients-detail-light.png">
</picture>

Ein Klick auf ein Gerät zeigt den Verlauf seiner Uhr über 7 Tage, den Abstand der Anfragen, die vermutete Software und die
MAC-Adresse (nur im selben Netz).

- **Name und Notiz** vergibst du selbst. Benachrichtigungen nennen den Namen, sonst „Gerät ohne Namen“. Die LAN-Adresse
  steht dort nur mit `NOTIFY_LAN_ADDRESSES=true`. Ins Diagnosepaket kommt keins davon.
- **Hersteller:** nur mit einer OUI-Liste unter `/config/oui.txt`, etwa von https://standards-oui.ieee.org/oui/oui.txt.
- **Aktiv nachmessen** schickt eine NTP-Anfrage an das Gerät. Router und NAS antworten oft, die meisten anderen nicht.
  Das geht nur bei privaten Adressen (nicht `fe80::`) und höchstens alle 30 s.
- **Steckbrief:** eine Seite zum Drucken mit Empfehlung und passendem Befehl. Für Foren gibt es eine gefilterte Kopie
  ohne Adressen und Namen.
- **Regeln:** melden, wenn das Gerät nicht mehr fragt; eigene Alarm-Schwelle; stummschalten; erwartete Software.

## Überblick und Alarm

- **Bild neben der Liste:** Weiter außen heißt: Die Uhr geht falscher.
- **Uhrgüte:** Note von 0 bis 100 je Gerät. Ab 70 ist sie gut. Die Gangabweichung sagt in ppm, wie schnell die Uhr
  wegläuft.
- **Gruppen und Netze:** Fass Geräte nach Netz zusammen, etwa `IoT = 192.168.1.0/24`. Fragt aus einem Netz niemand, fehlt
  dort meist DHCP-Option 42 oder die Umleitung.
- **Mehr über dein Netz** unter der Liste: Gruppen, schlechteste Uhren und Anfragen pro Minute.
- **Alarm:** Mit `CLIENTS_ALARM_MS=1000` meldet ntp-gui ein Gerät, das zweimal in Folge mehr als eine Sekunde
  danebenliegt. Aufs Handy kommt das über einen [Benachrichtigungskanal](benachrichtigungen.md) für „Clients“.

## Mein Gerät bekommt keine Zeit

Gib unter **Geräte → Problem lösen** die IP-Adresse des Geräts ein oder tippe ein auffälliges Gerät an. ntp-gui nennt einen Befund mit dem
nächsten Schritt. Geprüft wird der Reihe nach:

1. Darf die Adresse fragen (erlaubte und ausgenommene Netze)?
2. Lauscht chronyd auf der passenden Adresse und dem richtigen Port?
3. Ist der Server synchron, oder darf er ohne Quelle Zeit ausliefern?
4. Verdeckt das Docker-Bridge-Netz die echten Adressen?
5. Sind Anfragen angekommen, oder ist das Gerät verstummt?
6. Hat das Ratelimit Anfragen verworfen?
7. Geht die Uhr des Geräts falsch?

Die Prüfung schickt nichts ins Netz.

**Kommst du an das Gerät heran?** Führ dort einen dieser Befehle aus und füg die Ausgabe unter **Geräte → Problem
lösen → Ausgabe vom Gerät prüfen** ein. ntp-gui sagt, ob das Gerät ihm folgt. Der Text wird weder gespeichert noch weitergegeben.

| System | Befehl |
|---|---|
| Windows | `w32tm /query /status /verbose` oder `w32tm /query /peers` |
| systemd | `timedatectl timesync-status` |
| chrony | `chronyc -n tracking` oder `chronyc -n sources` |
| ntpd | `ntpq -pn` |

Details: [Ausgabe vom Gerät prüfen](../integrationen/ausgabe-pruefen.md).

## Eigene Geräte regelmäßig prüfen

ntp-gui prüft auf Wunsch bis zu 64 Geräte wie Router, NAS oder andere Server, ohne Software auf dem Gerät. Schalte dazu
beim Gerät unter **Verwalten** die Zeile **Regelmäßig prüfen** ein. Fehlt es in der Liste: **Gerät hinzufügen**.

- **NTP-Server:** eine NTP-Anfrage, höchstens alle 64 s.
- **Linux mit chrony:** liest den Zustand von chronyd, höchstens alle 5 min. Die Seite des Geräts zeigt die zwei nötigen
  Zeilen für seine `chrony.conf`.

Die Seite des Geräts zeigt Ampel, Abweichung (Toleranz 10 ms) und ob es ntp-gui folgt. Trag dafür die **Adresse dieses
Servers** ein. Nach zwei schlechten Prüfungen in Folge kommt ein Ereignis. Standard ist **aus**, dann wird nichts
gesendet. Geprüft werden nur Adressen im eigenen Netz oder VPN. Details:
[Eigene Geräte](../integrationen/eigene-geraete.md).
