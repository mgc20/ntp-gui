# Roadmap

Hier steht, was in ntp-gui schon fertig ist und was noch kommt. Was sich genau geändert hat, steht im
[CHANGELOG](CHANGELOG.md). Vorschläge und Hilfe sind willkommen, siehe [CONTRIBUTING.md](CONTRIBUTING.md).

★ Nutzen (★★★ hoch) · ◆ Aufwand (◆◆◆ groß) · 🔒 betrifft Datenschutz

## Grundsätze

- **Läuft lokal, ohne Cloud.** Alles, was Daten nach außen schickt, ist freiwillig und standardmäßig aus.
- **Kein Standort, keine Kennung.** Geteilte Daten laufen durch einen Datenschutzfilter: keine Koordinaten, keine
  Satellitenwinkel, keine Seriennummern, keine MAC- oder öffentlichen IP-Adressen. Vor jedem Export siehst du eine
  Vorschau.
- **Nur ausgehende Verbindungen.** Für keinen Dienst musst du einen Port öffnen.
- **Jeder Wert wird erklärt.** Neue Anzeigen bekommen immer ein ⓘ.

## Fertig ✅

| Version | Schwerpunkt |
|---|---|
| 1.2 | Hardware-Check, NTS hinter dem Reverse Proxy, PTP-Grandmaster mit GPS, All-in-one-Vorlage |
| 1.3 | Diagnosepaket, Ereignisprotokoll, API-Schlüssel, Zeitserver erzwingen, Uhren der Clients messen, GPS kalibriert sich selbst, neue Übersicht, Debian 13 |
| 1.4 | Benachrichtigungen, eigene DNS-Server, Detailseite je Client, Schaltsekunden, Vollbild-Uhr, Update-Hinweis |
| 1.5 | GPS bei schwachem Empfang, GNSS-Störungen, Schleifen erkennen, Regeln und Gruppen für Clients, Steckbrief, Freilauf-Test, Allan-Abweichung, Gerüst für Englisch |
| 1.6 | Sicherung und Wiederherstellung, neue Oberfläche, Assistent, Zeitleiste, Pi-Zustand |
| 1.7–1.8 | Studiouhr: Designs, Countdown, Profile, Timecode, Weltzeit, Prüfbild, On-Air-Signal |
| 1.9 | mehr Sicherheit, Betrieb als öffentlicher Zeitserver |
| 1.10 | Timer, Nachtmodus und Extras der Uhr |
| 1.11 | Lebenszeichen, `/readyz`, Fehlersuche für Geräte, PTP-Profil für Broadcast, mehr Metriken |
| 1.12 | weniger automatische Neustarts |
| 1.13 | Sicherung vor jedem Update, Warnung vor ablaufendem NTS-Zertifikat |
| 1.14 | Meine Server, Quellen-Bewertung, Fehlermeldungen mit Code |
| 1.15 | MQTT mit Home-Assistant-Discovery, Bericht, CSV-Export, PTP-Meldungen |
| 1.16 | Eigene Geräte, Clients einrichten, E-Mail, Statusabfrage fürs Monitoring, Sicherung abholen lassen |
| 1.17 | Meine Server mit gemeinsamer Zeit, Vollbild und Vergleich der Einstellungen, Lebenszeichen empfangen, Jahreskalender, Handbuch, kürzere Texte |
| 1.18 | neue Oberfläche: Zeitfluss, „Tag abspielen“, Seitenleiste, Suche über alles, mehr Werte in Home Assistant |
| 1.19 | falsche Geräte auf einen Blick, Warnung bei vollem oder nur lesbarem Datenträger, besser lesbarer Ring |
| 1.20 | Geräteverwaltung: Der Name folgt dem Gerät, auch bei neuer Adresse |
| 1.21 | Autopilot, Zertifikat für NTS per Knopf |
| 1.22 | Umzug auf ein neues Gerät, GPS im Netz |

Pläne und Begründungen von damals: [Konzept-Dokumente](docs/konzept/README.md).

## Als Nächstes

| Thema | Nutzen | Aufwand |
|---|---|---|
| Hardware- und Empfangsbericht mit der Community teilen, über GitHub und mit Vorschau 🔒 | ★★★ | ◆◆ |
| u-blox-Empfänger auslesen (Firmware, Störungsanzeige, Fähigkeiten) | ★★ | ◆◆ |
| Vorhersage für den Freilauf und „Was bringt mein GPS?“ | ★★ | ◆ |
| Übersetzen im Browser mit Weblate | ★★ | ◆ |
| Startwerte für GPS-Empfänger aus der Hardware-Liste | ★★ | ◆ |
| Vom Internet aus prüfen, ob der Zeitserver erreichbar ist 🔒 | ★★ | ◆◆ |
| Satelliten-Spuren und Abschattungskarte, nur lokal 🔒 | ★★ | ◆◆ |

## Später

| Thema | Nutzen | Aufwand |
|---|---|---|
| Einstellungen als Datei (TOML) | ★ | ◆ |
| Temperaturausgleich, erst mit einem Sensor nahe am Quarz | ★ (★★ ohne GPS) | ◆◆ |
| u-blox-Empfänger einstellen (experimentell) | ★ | ◆◆ |
| PTP mit PPS direkt an der Netzwerkkarte (`ts2phc`), experimentell | ★★ | ◆◆◆ |
| Funkuhr-Empfänger (DCF77), nur bei Nachfrage | ★ | ◆◆ |

## Dienste für alle

Diese Dienste bekommen ein eigenes Repository und bleiben freiwillig. Zuerst kommen Zeit-Check und Server-Test
([Plan](docs/konzept/version-1.5.md#46-erster-konkreter-schritt-zeit-check-website--server-test-auf-dem-vps-des-maintainers)).

| Dienst | Nutzen | Aufwand |
|---|---|---|
| **Zeit-Check:** Website, die zeigt, wie falsch dein Gerät geht, ohne Tracking | ★★ | ◆ |
| **Server-Test:** prüft Erreichbarkeit, Stratum, NTS und Zertifikat eines Zeitservers | ★★★ | ◆◆ |
| **Öffentliche NTP- und NTS-Server** der Community im NTP Pool | ★★★ | ◆ |
| **Hardware-Liste:** Welcher Empfänger und welche Netzwerkkarte funktionieren? 🔒 | ★★★ | ◆ |
| **Statusseite** öffentlicher Zeitserver (PTB, Cloudflare, Netnod, Pool) | ★★ | ◆ |
| **Wächter:** freiwillige Überwachung mit Alarm 🔒 | ★★ | ◆◆ |
| **Schwarm:** GNSS-Störungen und falsche Zeitquellen gemeinsam erkennen 🔒 | ★★★ | ◆◆◆ |
