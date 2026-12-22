# Diagnose

**System → Diagnose** zeigt Log, Ereignisse und das Diagnosepaket. Eine Shell im Container brauchst du nicht.

## Log

Du siehst die letzten Zeilen des Containers und filterst nach Text, Warnungen oder Fehlern. Das Log bleibt auf dem Server und
ist nicht gefiltert. Die Datei liegt unter `/run/ntp-gui/ntp-gui.log` und wird ab 2 MB gewechselt. `NTPGUI_LOGTEE=0` schaltet sie
ab, `docker logs` geht immer.

**Fehlermeldungen** im Dashboard nennen Ursache und **Was tun?**. **Log dieser Minute** springt zur passenden Stelle. **Details
kopieren** enthält nur Code, Status, Zeit, Pfad und Seite, keine Adressen. Du kannst das gefahrlos weitergeben. Die Codes stehen
unter [API](api.md#fehlercodes).

## Ereignisprotokoll

Hier steht, was passiert ist: Neustarts, geänderte Einstellungen (nur die Namen), Quellenwechsel, GPS und PPS weg oder wieder da,
Kalibrierung, Zertifikate. Kurzes Flackern zählt nicht. Ereignisse bleiben 90 Tage, höchstens 50 000.

## Diagnosepaket

Ein Klick erzeugt ein `.tar.gz` für einen Fehlerbericht: Version, Hinweise, Konfiguration, Zustand von chrony, GPS und PTP,
Hardware-Check, Ereignisse der letzten 7 Tage und die letzten 2000 Log-Zeilen. Client-Liste und Aufzeichnung kommen nur mit, wenn
du sie ankreuzt.

**Vorschau** zeigt vorher genau, was im Paket steht und was entfernt wurde. **Hochgeladen wird nichts.** Ob du das Paket teilst,
entscheidest du.

### Was der Datenschutzfilter entfernt

Alles, was den Server verlässt, läuft durch einen Filter (`app/egress.py`). Aus dem Paket soll niemand deinen Standort ablesen oder
dein Gerät wiedererkennen.

| Entfernt oder ersetzt | Warum |
|---|---|
| Koordinaten und Höhe | verraten den Standort |
| Geschwindigkeit, Kurs, Winkel und Nummern der Satelliten | daraus lässt sich der Standort berechnen. Übrig bleiben Summen je System. |
| Laufzeiten zu Servern, auf 10 ms gerundet | viele genaue Werte erlauben eine grobe Ortung |
| Seriennummern, MAC-Adressen, PTP-Clock-IDs, lange Kennungen | machen ein Gerät wiedererkennbar |
| Öffentliche IP-Adressen → `<öffentliche-IP>` | verraten Stadt oder Provider |
| Private Adressen → `client-07` | dasselbe Gerät bleibt erkennbar, aber nicht welches |
| Rechnernamen, Domains, E-Mail-Adressen, Zertifikatsangaben, Zugangsdaten | führen zu dir |
| Titel des Dashboards, Namen der Uhr-Profile, Zeitzone | grenzen den Ort ein |

Lesbar bleiben bekannte öffentliche Zeitserver, private Netzbereiche und Gerätenamen wie `ttyACM0`.

Danach suchen zwei unabhängige Prüfungen nach Resten. Beanstandete Log-Zeilen ersetzt ntp-gui durch
`[Zeile entfernt – Datenschutz]`. Bleibt etwas übrig, wird **gar nichts** exportiert. Im Paket listet `MANIFEST.txt` auf, was
entfernt wurde.

## Aufzeichnung für Entwickler

Manche Fehler zeigen sich nur mit deiner Hardware. **Diagnose → Aufzeichnung** speichert 1 bis 60 Minuten lang, was `chronyc`,
`pmc`, `ethtool` und gpsd melden (höchstens 20 MB, die letzten drei bleiben bis zum Neustart). Ins Diagnosepaket kommt sie nur
gefiltert.

So spielst du eine Aufzeichnung ab:

```bash
NTPGUI_REPLAY=/pfad/recording.jsonl NTPGUI_REPLAY_SPEED=10 …   # Dashboard zeigt die aufgezeichneten Daten
python3 app/providers.py replay-info /pfad/recording.jsonl      # Inhalt einer Aufzeichnung
```
