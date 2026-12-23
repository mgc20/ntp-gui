#!/bin/bash
# Abnahme-Labor „Gemeinsame Zeit“ – braucht Docker, ein gebautes Image und python3. Dauer etwa 25 Minuten.
#
#   docker build -t ntp-gui:lab .
#   tests/lab/sharedtime/run.sh ntp-gui:lab           # alle neun Punkte
#   tests/lab/sharedtime/run.sh ntp-gui:lab 7 8       # nur einzelne Punkte (1 bis 6 gehören zusammen)
#   LAB_B_EXTRA='stratumweight 0.001\ncombinelimit 3' tests/lab/sharedtime/run.sh ntp-gui:lab 9
#                                                     # Gegenprobe mit den Standardwerten von chrony: muss scheitern
#
# Aufbau: eine Zeitquelle (chronyd, 10.0.77.5) und bis zu drei echte ntp-gui-Container mit Platz 1 bis 3. Eintrag,
# Schlüssel und Plätze laufen über die API, chrony.conf schreibt confgen. Punkte:
#   1 Quelle weg · 2 Platz 1 weg · 3 Platz 1 zurück ohne Quelle (bleibt stumm) · 4 alle neu ohne Quelle · 5 Quelle zurück
#   6 doppelter Platz (Hinweis) · 7 zwei Container im Bridge-Netz mit veröffentlichten Ports
#   8 Neustart ohne Quelle direkt nach dem Betrieb: alte Messwerte schalten die Freilaufzeit nicht frei
#   9 Platz 2 mit drei guten eigenen Quellen (± 18 ms): folgt Platz 1 mit GPS, aber nicht, wenn Platz 1 frei läuft
# Je Punkt: gelieferte Zeit und Stratum, Referenz, kein Kreis, /readyz, kein Schleifen-Alarm.
#
# Gerafft (sonst dauerte jeder Punkt Stunden): maxclockerror 50000 über EXTRA_CHRONY_CONF und Abfrage im Sekundentakt.
# Nicht prüfbar: wirklich auseinanderlaufende Uhren – alle Container teilen sich die Uhr des Rechners (chronyd -x).
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
exec python3 "$HERE/driver.py" "$@"
