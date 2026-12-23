# E-Mail über den eigenen Mailserver

ntp-gui verschickt Benachrichtigungen direkt als E-Mail. Du brauchst dafür nur einen Mailserver, den du nutzen
darfst: Postfix im Heimnetz, Mailcow oder das Postfach bei deinem Anbieter.

## Einrichten

**System → Benachrichtigungen → + Kanal**, Art **E-Mail**:

| Feld | Bedeutung |
|---|---|
| Mailserver | Name oder IP-Adresse, z. B. `mail.lan` oder `smtp.example.org` |
| Verschlüsselung | **SMTPS** (Port 465), **STARTTLS** (Port 587) oder **unverschlüsselt** (Port 25, nur im eigenen Netz) |
| Port | leer = Standard der gewählten Verschlüsselung |
| Eigene CA-Datei | nur bei eigener Zertifizierungsstelle: Dateiname im Datenverzeichnis, z. B. `mail-ca.pem` (höchstens 64 KiB) |
| Absender | eine Adresse ohne Namen, z. B. `zeitserver@example.org` |
| Empfänger | höchstens 5 Adressen, durch Komma getrennt |
| Benutzer / Passwort | optional, nur zusammen. Oft brauchst du ein App-Passwort |
| Tageszusammenfassung | Standard aus, siehe unten |

Schick danach eine **Testnachricht**. Filter, Wiederholungen und „behoben“ gelten wie bei allen Kanälen, siehe
[Benachrichtigungen](../handbuch/benachrichtigungen.md).

## Was in der Mail steht

Eine reine Text-Mail mit einem Betreff wie `[ntp-gui] Kritisch: GPS-Fix verloren`. Darin steht die Meldung und,
wenn `NOTIFY_DASHBOARD_URL` gesetzt ist, ein Link zur passenden Seite. Uhrzeiten im Text gelten in der Ortszeit des
Servers.

Der Datenschutzfilter entfernt Koordinaten, öffentliche IP-Adressen und eigene Hostnamen. Auch dem Mailserver
nennt ntp-gui den Namen dieses Rechners nicht. Abwesenheitsnotizen antworten nicht, die Mail ist als automatisch
gekennzeichnet.

## Tageszusammenfassung

Ab 6 Uhr (Ortszeit des Servers) kommt eine Mail mit den Ereignissen des Vortags. Oben steht die Anzahl je Stufe,
darunter stehen höchstens 40 Ereignisse. Stufe und Arten des Kanals gelten auch hier. An ruhigen Tagen steht dort
„Keine Ereignisse“. Die erste Mail kommt am Morgen nach dem Einschalten, ältere Tage werden nicht nachgeholt.

## Sicherheit

- ntp-gui prüft Zertifikat und Name immer. Das lässt sich nicht abschalten.
- **Unverschlüsselt geht nur im eigenen Netz.** Zeigt der Name ins Internet, wird nichts gesendet. Achtung: Mit
  Benutzer und Passwort läuft dann auch das Passwort im Klartext durchs Netz. Nimm besser STARTTLS oder SMTPS,
  sonst ein eigenes Konto nur für den Versand.
- Für Ziele gilt `OUTBOUND_TARGETS` wie bei allen Benachrichtigungen, siehe
  [Einstellungen](../handbuch/einstellungen.md).
- Das Passwort erscheint nie im Dashboard, in Sicherungen oder im Diagnosepaket. Änderst du Mailserver, Port oder
  Verschlüsselung, gibst du es neu ein.
- Absender, Empfänger und Benutzer stehen in der Sicherung. Spielst du sie auf einem neuen Gerät ein, ist der
  Kanal zuerst ausgeschaltet.

## Wenn etwas nicht klappt

- **„1 von 2 Empfängern abgelehnt“:** Die übrigen haben die Mail bekommen. ntp-gui wiederholt sie nicht.
- **Zeitüberschreitung:** Eine Mail darf höchstens 10 s dauern. Andere Kanäle laufen weiter.
- **Per API ändern:** Schick im Objekt `email` nur die Angaben, die sich ändern, z. B. `{"digest": true}`.
