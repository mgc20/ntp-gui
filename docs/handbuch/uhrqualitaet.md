# Uhrqualität und Bericht

## Uhrqualität

**Uhr & Hardware → Uhrqualität** zeigt, was die Uhr deines Servers langfristig beeinflusst.

- **Kennzahlen, Verlauf und Details zur Systemuhr:** Abweichung, maximaler Fehler, Frequenz und Anfragen über 15 Minuten bis
  24 Stunden, dazu alle Werte aus `chronyc tracking`.
- **Temperatur und Frequenz:** Der Quarz läuft je nach Temperatur schneller oder langsamer. Nach 1 bis 3 Tagen siehst du den
  Zusammenhang. ntp-gui findet Sensoren selbst (Raspberry Pi, PC, DS18B20), wählen kannst du mit `TEMP_SENSOR`. In VMs gibt
  es meist keinen. ntp-gui zeigt die Werte nur und gleicht die Temperatur nicht aus.
- **Allan-Abweichung:** sagt, wie stabil der Quarz über 10 s bis 1 Tag läuft. Faustregel: Wert × Dauer = Zeitfehler ohne
  Quelle. 1 ppb sind in einer Stunde etwa 3,6 µs. Für den Wert über einen Tag braucht es 4 Tage Verlauf.
- **Schaltsekunden:** zeigt den Abstand TAI−UTC und wie lange die Liste im Image gilt. Unter 60 Tagen meldet ntp-gui „Image
  zu alt“. Dann hilft `docker compose pull && docker compose up -d`.

## Freilauf-Test

Der Test misst, wie weit deine Uhr ohne Zeitquelle wegläuft. chrony nutzt 1 bis 24 Stunden lang keine Quelle, misst die
Netzquellen aber weiter und vergleicht. Das Ergebnis lautet etwa „Die Uhr hält 3,6 ms in 2 h“.

**Achtung:** Währenddessen bekommen deine Clients eine ungenauere Zeit. Starte den Test am besten nachts. Er bricht ab, wenn
die Abweichung über 10 ms steigt oder chronyd neu startet. Danach sind alle Quellen von selbst wieder aktiv.

## Quellen-Bewertung

Auf der Seite **Quellen** steht unter der Tabelle, wie gut jede Quelle in den letzten 7 oder 30 Tagen war. Sie entsteht
aus dem Verlauf, höchstens stündlich neu, und nichts geht hinaus.

- **Erreichbar:** Anteil der Zeit mit Messung
- **Ausgewählt / kombiniert** (`*` / `+`) und **geht falsch / zu unruhig** (`x` / `~`) in Prozent
- **Versatz und Streuung** gegen die anderen Netzquellen. Dafür braucht es mindestens drei. Bei GPS und PPS zählen beide nicht
  zur Note.
- **Lücken:** Pausen ab 5 Minuten
- **Note** von 1 (sehr gut) bis 5 (mangelhaft) mit Grund

Auffällige Quellen erscheinen als Hinweis in der Übersicht. Die Ampel ändert das nicht, und ntp-gui stellt nichts um.

Per API: `GET /api/v1/sources/report?days=7` oder `days=30` (Leserecht).

## Bericht

**Diagnose → Bericht** fasst 1 bis 31 Tage zusammen: Zeit synchron, Anteil innerhalb 1 und 10 ms, größte Abweichung, P99,
Freilauf, Neustarts, GPS-Verfügbarkeit, Zahl der Clients, Ausfälle je Quelle und Ereignisse. Er reicht so weit zurück wie der
Verlauf, Standard sind 30 Tage. „Synchron“ heißt: Eine Quelle ist ausgewählt, und die Abweichung liegt unter 50 ms.

**Drucken / PDF** öffnet den Druckdialog. Eigene Adressen und Rechnernamen stehen nicht im Bericht. Per API:
`GET /api/v1/report?von=…&bis=…`.

## Jahreskalender

Unter dem Bericht zeigt ein Feld je Tag, wie gut die Zeit dieses Servers war. Der Kalender füllt sich mit der Zeit und behält
400 Tage, auch wenn der Verlauf nur 30 Tage reicht.

| Stufe | Bedeutung |
|---|---|
| gut | mindestens 99 % des Tages synchron |
| eingeschränkt | mindestens 90 % |
| schlecht | unter 90 % |
| keine Daten | weniger als die Hälfte des Tages erfasst |

- Ein Klick öffnet den Bericht des Tages. Ist der Verlauf dafür zu alt, bleiben die Tageswerte.
- Mit der Tastatur: Pfeiltasten wechseln den Tag, Enter öffnet ihn. **Als Tabelle zeigen** listet alle Werte.
- Auf schmalen Bildschirmen siehst du die letzten drei Monate.
- Ein Tag zählt nach Mitternacht in der Ortszeit des Servers. Solange die Uhr unplausibel ist, rechnet ntp-gui nichts.
- Gespeichert werden nur Datum und Zahlen, keine Quellen und keine Geräte.

Per API: `GET /api/v1/history/days` (Leserecht).

## CSV-Export

**CSV herunterladen** steht im Bericht. Per API:

```
GET /api/v1/history?format=csv&step=3600&von=2026-01-01&bis=2026-01-31
```

- **Spalten:** `t` (UTC, ISO 8601), `offset_s`, `freq_ppm`, `error_bound_s`, `source_kind`, `gps_fix_pct`, `ptp_offset_ns`.
  Position, Quellennamen und Client-Adressen fehlen.
- **`step`:** 300, 900, 3600, 21600 oder 86400 s. Statt `von` und `bis` geht `range=` in Sekunden, Standard 7 Tage.
- **Grenzen:** 92 Tage und 10 000 Zeilen.
- **Für ein deutsches Excel:** `sep=semicolon` liefert Semikolon und Dezimalkomma.
- Die Zeilen beginnen um Mitternacht in der Ortszeit des Servers. Unplausible Mittelwerte bleiben leer.
- Textzellen sind gegen Formeln geschützt: Vor `=`, `+`, `-` und `@` steht ein `'`.
