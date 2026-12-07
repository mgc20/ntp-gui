# E-Mail über das eigene Mail-Relay

Seit 1.16 kann ntp-gui Benachrichtigungen direkt als E-Mail verschicken – über einen Mailserver, den du
selbst betreibst oder nutzt (Postfix im Heimnetz, Mailcow, ein Router mit Mailversand, das Postfach bei
deinem Anbieter). Es braucht keinen Zusatz-Container und keine Software auf anderen Geräten.

## Einrichten

**System → Benachrichtigungen → + Kanal**, Art **E-Mail**:

| Feld | Bedeutung |
|---|---|
| Mailserver | Hostname oder IP-Adresse, z. B. `mail.lan` oder `smtp.example.org` |
| Verschlüsselung | **SMTPS** (Port 465, TLS ab Verbindungsbeginn), **STARTTLS** (Port 587) oder **unverschlüsselt** (Port 25, nur im eigenen Netz) |
| Port | leer = Standard der gewählten Verschlüsselung |
| Eigene CA-Datei | nur der Dateiname im Datenverzeichnis, z. B. `mail-ca.pem` – für ein Relay mit eigener CA |
| Absender | eine Adresse ohne Namen, z. B. `zeitserver@example.org` |
| Empfänger | höchstens 5 Adressen, durch Komma getrennt |
| Benutzer / Passwort | optional, gehören zusammen (`<passwort>` des Mailkontos oder ein App-Passwort) |
| Tageszusammenfassung | Standard aus; siehe unten |

Danach **Testnachricht senden**. Filter (Stufe, Arten), Entprellen, „behoben“ mit Dauer, Ratenlimit und
Wiederholungen gelten wie bei allen Kanälen.

## Was in der Mail steht

Eine reine Text-Mail (UTF-8) mit dem Betreff `[ntp-gui] Kritisch: GPS-Fix verloren` (bzw. `Behoben: …`,
`Test: …`), dem Text der Meldung und – falls `NOTIFY_DASHBOARD_URL` gesetzt ist – dem Link zur passenden
Seite. Titel und Text laufen durch denselben Datenschutzfilter wie alle Benachrichtigungen (keine
Koordinaten, keine öffentlichen IP-Adressen, keine eigenen Hostnamen). Kopfzeilen enthalten keine
Zeilenumbrüche oder Steuerzeichen; der Date-Kopf steht in UTC, die Uhrzeiten im Text wie bei den anderen
Kanälen in Ortszeit des Servers (daraus lässt sich die UTC-Abweichung ablesen, keine Position); die Begrüßung
am Mailserver (EHLO) und die Message-ID nennen nie den Namen dieses Rechners. Die Mail trägt `Auto-Submitted: auto-generated`, damit
Abwesenheitsnotizen nicht antworten.

## Tageszusammenfassung

Eingeschaltet kommt jeden Morgen ab 6 Uhr (Ortszeit des Servers) eine Mail mit den Ereignissen des Vortags,
nach Stufe und Arten des Kanals gefiltert: oben die Zahlen je Stufe (über den ganzen Tag), darunter die ersten
höchstens 40 Ereignisse des Tages mit Uhrzeit, Stufe, Art und Titel – jede Zeile einzeln durch den
Datenschutzfilter. Meldungen über die Benachrichtigungen selbst zählen nicht mit. Auch ein ruhiger Tag kommt als kurze
Mail („Keine Ereignisse“). Die erste Zusammenfassung kommt am Morgen nach dem Einschalten; alte Tage werden
nicht nachgeholt. Ging die Uhr des Servers zeitweise vor (falsche RTC, GPS-Wochenüberlauf), kommt nach der
Korrektur ab dem nächsten Morgen wieder die normale Zusammenfassung.

## Sicherheit

- Zertifikat und Hostname werden immer geprüft; abschalten lässt sich das nicht. Eine eigene CA wird nur
  als Datei im Datenverzeichnis angenommen (höchstens 64 KiB, kein Pfad).
- Unverschlüsselt nur an Adressen im eigenen Netz (private Adressen, Namen wie `mail.lan`). Entscheidend ist
  die Adresse nach der Namensauflösung: Zeigt der Name ins Internet, geht nichts hinaus.
  Mit Benutzer und Passwort geht bei „unverschlüsselt“ auch das Passwort im Klartext durchs eigene Netz
  (die Anmeldung ist nur Base64-kodiert) – oft ist das das Passwort des Postfachs. Wenn der Mailserver es
  anbietet, STARTTLS oder SMTPS wählen; sonst ein eigenes Konto nur für den Versand verwenden.
- Ziele werden nach der Namensauflösung wie alle Benachrichtigungen geprüft (`OUTBOUND_TARGETS`; link-local,
  Metadaten-Dienste und standardmäßig Loopback sind gesperrt).
- Gesamtfrist 10 s je Mail; ein hängender Mailserver hält weder andere Kanäle noch die Messung auf.
- Das Passwort wird nie angezeigt, steht nicht in Sicherungen und nicht im Diagnosepaket. Ändern sich
  Mailserver, Port oder Verschlüsselung, muss es neu eingegeben werden – ein gespeichertes Passwort geht nie
  an ein neues Ziel. Fehlermeldungen geben keine Antworttexte des Mailservers wieder.
- Lehnt der Mailserver nur einzelne Empfänger ab, steht im Kanalstatus bzw. beim Testknopf z. B.
  „1 von 2 Empfängern abgelehnt“ (ohne Adressen); die übrigen haben die Mail, sie wird nicht wiederholt.
  Hat der Mailserver die Mail angenommen, gilt sie als zugestellt, auch wenn die Abmeldung danach hängt.
- Das Passwort wird genau so gespeichert, wie es eingegeben wurde – auch mit Leerzeichen am Anfang oder Ende.
- Per API genügt zum Ändern einzelner Angaben ein Teil des Objekts `email` (z. B. nur `{"digest": true}`);
  die übrigen bleiben, wie gespeichert.
- Absender, Empfänger und Benutzer stehen in der Sicherung (ohne Passwort); der Kanal kommt nach dem
  Einspielen ausgeschaltet, wenn er hier noch nicht existiert.
