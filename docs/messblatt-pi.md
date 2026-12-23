# Messblatt: Messungen auf dem Raspberry Pi 4

Manche Zusagen lassen sich nur auf echter Hardware prüfen. Dieses Blatt zeigt, wie du sie auf einem Pi 4 misst.

Trag nur Werte ein, die du selbst gemessen hast, keine Schätzungen. Ein leeres Feld heißt „noch nicht gemessen“.

| Zusage | Grenze | Abschnitt |
|---|---|---|
| Studiouhr im Chromium-Kiosk, Design Studio | < 10 % CPU | [1](#1-studiouhr-im-chromium-kiosk-cpu) |
| Studiouhr im Chromium-Kiosk, Design Digital | < 3 % CPU | [1](#1-studiouhr-im-chromium-kiosk-cpu) |
| Ton auf der Sekunde im Chromium-Kiosk | ±5 ms (ohne Laufzeit des Lautsprechers) | [2](#2-ton-auf-der-sekunde) |
| Sicherung mit 30 Tagen Verlauf | < 10 s, andere Anfragen laufen weiter | [3](#3-sicherung-mit-30-tagen-verlauf) |
| Übersicht | < 500 ms Serverzeit | [4](#4-übersicht-serverzeit) |
| Sicherung vor einem Update, 30 Tage Verlauf | < 2 s zusätzlich beim Start | [5](#5-startverzögerung-durch-die-sicherung-vor-einem-update) |
| Quellen-Bewertung über 30 Tage | < 300 ms ohne, < 20 ms mit Zwischenspeicher | [6](#6-quellen-bewertung-über-30-tage) |

## Angaben zum Aufbau

Einmal je Messreihe ausfüllen. Die Befehle laufen auf dem Pi.

| Feld | Befehl | Eintrag |
|---|---|---|
| Datum der Messung | – | |
| ntp-gui-Version | `curl -s "${AUTH[@]}" http://127.0.0.1:8080/api/v1/status \| grep -o '"version": *"[^"]*"'` (vorher [Schlüssel bereitlegen](#schlüssel-bereitlegen)) | |
| Modell | `tr -d '\0' < /proc/device-tree/model` | |
| Arbeitsspeicher | `free -h \| awk '/^Mem/ {print $2}'` | |
| Betriebssystem | `. /etc/os-release && echo "$PRETTY_NAME"` | |
| Kernel | `uname -r` | |
| Chromium-Version | `chromium --version \|\| chromium-browser --version` | |
| Grafik (Wayland/X11) | `echo "$XDG_SESSION_TYPE"` | |
| Auflösung des Bildschirms | `wlr-randr \|\| xrandr --current \| head -3` | |
| Kühlung / Gehäuse | – | |
| Temperatur vor der Messung | `cat /sys/class/thermal/thermal_zone0/temp` (Tausendstel Grad) | |
| Drosselung | `vcgencmd get_throttled` (0x0 = keine) | |
| Läuft ntp-gui auf demselben Pi? | – | |

### Schlüssel bereitlegen

Mit Passwort brauchst du einen API-Schlüssel: für Abschnitt 3 mit dem Recht „nur Sicherung abholen“, sonst „nur
lesen“. Er landet in einer Datei, die nur du lesen kannst:

```sh
read -rs KEY   # Schlüssel ntpg_… einfügen, Enter (ohne Passwort: einfach Enter)
H=$(umask 077; mktemp)
[ -n "$KEY" ] && printf 'header = "Authorization: Bearer %s"\n' "$KEY" > "$H"
unset KEY
AUTH=(-K "$H")
BASE=http://127.0.0.1:8080
```

Danach: `rm -f "$H"; unset H AUTH`. Widerruf den Schlüssel im Dashboard.

Lass den Pi vor jeder CPU-Messung 10 min laufen, ohne andere Fenster und ohne laufendes Update
(`pgrep -a apt; pgrep -a unattended`).

## 1. Studiouhr im Chromium-Kiosk (CPU)

**Grenze:** Design Studio < 10 %, Design Digital < 3 %. Gemeint sind alle Chromium-Prozesse zusammen, in Prozent
**eines** Kerns, im Mittel über 60 s auf einem 1080p-Bildschirm.

Schließ alle Chromium-Fenster und starte je Design einmal den Kiosk. Ersetze `zeitserver.lan:8080` durch deine
Adresse. Manchmal heißt das Programm `chromium-browser`.

```sh
# Design Studio (Profil studio: kiosk=1, fun=0)
chromium --kiosk --noerrdialogs --disable-session-crashed-bubble --disable-infobars \
  --check-for-update-interval=31536000 "http://zeitserver.lan:8080/clock?p=studio" &

# Design Digital
chromium --kiosk --noerrdialogs --disable-session-crashed-bubble --disable-infobars \
  --check-for-update-interval=31536000 "http://zeitserver.lan:8080/clock?design=digital&kiosk=1" &
```

Warte 2 min. Miss dann per SSH auf dem Pi:

```sh
# CPU-Zeit aller Chromium-Prozesse über 60 s, in Prozent eines Kerns
snap() { for p in $(pgrep -f 'chrom(e|ium)'); do
  awk -v p="$p" '{ sub(/^[0-9]+ \([^)]*\) /, ""); print p, $12 + $13 }' "/proc/$p/stat" 2>/dev/null
done; }
snap > cpu-a.txt; sleep 60; snap > cpu-b.txt
awk -v hz="$(getconf CLK_TCK)" '
  NR == FNR { a[$1] = $2; na++; next }
  { nb++ } ($1 in a) { d += $2 - a[$1]; n++ }
  END { if (n == 0 || n != na || n != nb) print "ungültig: Chromium-Prozesse haben sich geändert oder fehlen"
        else printf "%.1f %% (%d Prozesse)\n", d * 100 / (60 * hz), n }' cpu-a.txt cpu-b.txt
```

Steht dort **ungültig**, haben sich die Prozesse geändert. Wiederhole den Lauf und trag nichts ein. Miss dreimal.
Gegenprobe: `top -b -d 60 -n 2 | grep -i chrom` (zweiter Block).

| Design | Lauf 1 | Lauf 2 | Lauf 3 | Mittel | Grenze | bestanden? |
|---|---|---|---|---|---|---|
| Studio (`?p=studio`) | | | | | < 10 % | |
| Digital (`?design=digital&kiosk=1`) | | | | | < 3 % | |

Bemerkungen (z. B. Bildschirm, Hardwarebeschleunigung laut `chrome://gpu`):

## 2. Ton auf der Sekunde

**Grenze:** Der Klick beginnt höchstens 5 ms vor oder nach der vollen Sekunde. Die Laufzeit des Lautsprechers zählt
nicht. Nimm darum den Kopfhörerausgang.

Zum Vergleich brauchst du eine Sekunde, die nicht vom Browser kommt, z. B. die PPS-LED des GPS-Empfängers.

1. Starte Chromium wie in Abschnitt 1, aber mit
   `http://zeitserver.lan:8080/clock?design=studio&look=studio&fun=0`. Mit `kiosk=1` fehlt der Ton-Knopf. Tippe
   einmal, öffne in der Kopfzeile **Ton** und schalte **Sekundenpiep** ein.

   Soll die Uhr mit `kiosk=1` laufen, nimm das Prüfbild:
   `http://zeitserver.lan:8080/clock?p=studio&test=sync`, dort **Ton-Klick**
   (siehe [Studiouhr](integrationen/studiouhr.md)). Der Klick kommt gleich genau.
2. Prüfe, dass die Uhr synchron ist.
3. Filme die LED mit mindestens 120 Bildern/s und nimm dabei den Ton auf. Halte den Lautsprecher dicht ans Mikrofon
   (Schall braucht etwa 3 ms je Meter).
4. Bestimme am Rechner je Sekunde den Abstand zwischen LED und Klick, z. B. mit Audacity und einem Videoprogramm. Bei
   120 Bildern/s sind nur etwa 8 ms genau ablesbar. Nimm 240 Bilder/s oder mittle über viele Sekunden.
5. Werte mindestens 20 Sekunden aus.

| Feld | Eintrag |
|---|---|
| Weg (Sekundenpiep ohne `kiosk=1` / Prüfbild mit Ton-Klick) | |
| Bezug (PPS-LED, Funkuhr, …) | |
| Aufnahmegerät, Bilder/s | |
| Abstand Lautsprecher–Mikrofon (m) | |
| Ausgang (Klinke, HDMI, USB) | |
| Ausgewertete Sekunden | |
| Mittelwert Klick minus Bezug (ms) | |
| kleinster / größter Wert (ms) | |
| Grenze | ±5 ms |
| bestanden? | |

## 3. Sicherung mit 30 Tagen Verlauf

**Grenze:** Die Sicherung ist in weniger als 10 s heruntergeladen. Andere Anfragen laufen dabei weiter.

Der Server muss seit 30 Tagen laufen (`HISTORY_DAYS` ≥ 30, Standard 30). Größe der Datenbank:

```sh
docker exec ntp-gui ls -l /var/lib/chrony/ntp-gui/ntp-gui.db
```

Mit Passwort brauchst du einen Schlüssel mit dem Recht „nur Sicherung abholen“
([Schlüssel bereitlegen](#schlüssel-bereitlegen)).

```sh
# Gegenprobe im Hintergrund: jede Sekunde /healthz, Status und Antwortzeit in Sekunden
( for i in $(seq 1 30); do curl -s -o /dev/null -w '%{http_code} %{time_total}\n' "$BASE/healthz"; sleep 1; done ) > healthz.txt &

# Sicherung messen (Datei wird verworfen; sie enthält Client-Adressen, nicht weitergeben)
curl -s -o /dev/null "${AUTH[@]}" \
  -w 'HTTP %{http_code}, %{size_download} Bytes, %{time_total} s\n' "$BASE/api/v1/backup"

wait
grep -vc '^200 ' healthz.txt               # muss 0 sein: jede /healthz-Antwort mit HTTP 200
sort -k2 -n healthz.txt | tail -1          # langsamste /healthz-Antwort währenddessen
```

Gültig ist nur eine Antwort mit **HTTP 200** und mehr als 0 Bytes. Bei 401 oder 403 fehlt dem Schlüssel das Recht.
Bei 429 warte die Zeit aus `Retry-After` ab und wiederhole den Lauf.

Miss dreimal, mit mindestens 1 min Pause: Je Schlüssel geht höchstens eine Abholung pro
Minute.

| Feld | Lauf 1 | Lauf 2 | Lauf 3 |
|---|---|---|---|
| Größe von `ntp-gui.db` | | | |
| HTTP-Status der Sicherung | | | |
| Größe der Sicherung (Bytes) | | | |
| Dauer der Sicherung (s) | | | |
| langsamste `/healthz`-Antwort währenddessen (s) | | | |

| Grenze | bestanden? |
|---|---|
| jede Sicherung HTTP 200 mit Größe > 0 und < 10 s, `/healthz` immer HTTP 200 und < 1 s | |

## 4. Übersicht (Serverzeit)

**Grenze:** Alle Anfragen, die die Übersicht beim Öffnen stellt, dauern zusammen weniger als 500 ms. Gemessen wird
auf dem Pi selbst bis zum ersten Byte, mit 30 Tagen Verlauf.

Mit Passwort brauchst du einen Schlüssel „nur lesen“ ([Schlüssel bereitlegen](#schlüssel-bereitlegen)). Antwortet
ein Abruf nicht mit HTTP 200, bricht die Messung ab und ist **ungültig**.

```sh
PATHS="status history?range=3600&points=600 timeline timeline/markers?range=2678400 clients/offsets events?limit=5 setup"
for run in 1 2 3 4 5 6 7 8 9 10; do
  sum=0; max=0
  for p in $PATHS; do
    r=$(curl -s -o /dev/null "${AUTH[@]}" -w '%{http_code} %{time_starttransfer}' "$BASE/api/v1/$p")
    code=${r%% *}; s=${r#* }
    if [ "$code" != 200 ]; then echo "ungültig: HTTP $code für $p – Messung abgebrochen"; break 2; fi
    sum=$(awk -v a="$sum" -v b="$s" 'BEGIN { print a + b }')
    max=$(awk -v a="$max" -v b="$s" 'BEGIN { print (b > a) ? b : a }')
  done
  echo "Lauf $run: Summe ${sum} s, langsamste ${max} s"
  sleep 5
done
```

Die Liste entspricht den Abrufen in `app/static/js/app.js`, `pages/overview.js` und `timeline.js`. Ändert sich die
Oberfläche, pass sie an.

| Feld | Eintrag |
|---|---|
| Summe, Median der 10 Läufe (ms) | |
| Summe, größter Wert (ms) | |
| langsamster Einzelabruf und sein Pfad | |
| Grenze | Median der Summe < 500 ms |
| bestanden? | |

## 5. Startverzögerung durch die Sicherung vor einem Update

**Grenze:** Beim ersten Start einer neuen Version sichert ntp-gui Einstellungen und Datenbank nach
`sicherungen/vor-update-…`. Mit 30 Tagen Verlauf dauert das weniger als 2 s.

So stellst du einen Versionswechsel nach. Dabei entstehen eine weitere Sicherung und ein Ereignis. Den Hinweis in
der Übersicht schließt du danach mit ✕.

```sh
docker exec ntp-gui ls -l /var/lib/chrony/ntp-gui/ntp-gui.db
docker exec ntp-gui sed -i 's/"last_version": "[^"]*"/"last_version": "1.12.1"/' \
  /var/lib/chrony/ntp-gui/versionswechsel.json
docker restart ntp-gui
sleep 30
docker logs ntp-gui 2>&1 | grep 'Versionswechsel' | tail -1   # „… gesichert in … (0.8 s)“
```

Miss dreimal. Wiederhole dazwischen `sed` und `docker restart`.

| Feld | Lauf 1 | Lauf 2 | Lauf 3 |
|---|---|---|---|
| Größe von `ntp-gui.db` | | | |
| Dauer der Kopie laut Log (s) | | | |

| Grenze | bestanden? |
|---|---|
| jede Kopie < 2 s | |

Zum Vergleich, kein Pi-Wert: Auf einem Rechner mit 4 Kernen und SSD dauerte die Kopie von 73 MiB (30 Tage) 0,2 s
und von 396 MiB rund 1 s (`tests/test_versionswechsel.py` mit `NTPGUI_STARTZEIT_MESSEN=1`).

## 6. Quellen-Bewertung über 30 Tage

**Grenze:** `GET /api/v1/sources/report?days=30` antwortet in weniger als 300 ms, aus dem Zwischenspeicher in
weniger als 20 ms. Gemessen wird auf dem Pi selbst bis zum ersten Byte, mit 30 Tagen Verlauf und einem Schlüssel
„nur lesen“ ([Schlüssel bereitlegen](#schlüssel-bereitlegen)).

ntp-gui merkt sich das Ergebnis eine Stunde. Der erste Abruf nach einem Neustart rechnet neu, der zweite nicht. Das
Feld `cached` zeigt es. Meldet schon der erste Abruf `"cached": true`, ist der Lauf **ungültig**.

```sh
docker restart ntp-gui; sleep 60   # Dashboard und Verlauf sind wieder da
for n in 1 2; do
  curl -s -o report.json "${AUTH[@]}" -w "HTTP %{http_code}, %{time_starttransfer} s, " \
    "$BASE/api/v1/sources/report?days=30"
  grep -o '"cached": *[a-z]*' report.json
done
rm -f report.json
```

Miss dreimal, jeweils mit Neustart davor.

| Feld | Lauf 1 | Lauf 2 | Lauf 3 |
|---|---|---|---|
| ohne Zwischenspeicher, `"cached": false` (ms) | | | |
| mit Zwischenspeicher, `"cached": true` (ms) | | | |

| Grenze | bestanden? |
|---|---|
| ohne < 300 ms, mit < 20 ms, jeweils HTTP 200 | |

Zum Vergleich, kein Pi-Wert: Auf einem Rechner mit 4 Kernen und SSD waren es 0,18–0,27 s und unter 1 ms
(`PerformanceTest` in `tests/test_quellen_zeugnis.py`).

## Ablage

Ein ausgefülltes Blatt gehört zu genau einem Release. Schreib keine Adressen, Gerätenamen, Seriennummern, Standorte
oder Schlüssel hinein. Fotos und Videos aus Abschnitt 2 bleiben bei dir.
