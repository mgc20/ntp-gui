# Messblatt: Abnahmen auf dem Raspberry Pi 4

Einige Zusagen lassen sich nur auf echter Hardware prüfen. Die CI misst sie nicht, der Rundgang
(`tests/ui/`) auch nicht: Er läuft auf einem schnellen Rechner mit erfundenem `chronyc`. Dieses
Blatt beschreibt, wie du die fünf Werte auf einem Pi 4 misst und wo du sie einträgst.

Trag nur Werte ein, die du selbst gemessen hast. Ein leeres Feld heißt „noch nicht gemessen“. Bei
„bestanden?“ schreibst du **ja** oder **nein**. Eine Schätzung oder ein Wert von einem anderen Gerät
gehört nicht in die Tabelle.

| Zusage | Grenze | Abschnitt |
|---|---|---|
| Studiouhr im Chromium-Kiosk, Design Studio | < 10 % CPU | [1](#1-studiouhr-im-chromium-kiosk-cpu) |
| Studiouhr im Chromium-Kiosk, Design Digital | < 3 % CPU | [1](#1-studiouhr-im-chromium-kiosk-cpu) |
| Ton auf der Sekunde im Chromium-Kiosk | ±5 ms um die volle Sekunde (ohne Laufzeit des Lautsprechers) | [2](#2-ton-auf-der-sekunde) |
| Sicherung mit 30 Tagen Verlauf | < 10 s, andere Anfragen laufen weiter | [3](#3-sicherung-mit-30-tagen-verlauf) |
| Übersicht | < 500 ms Serverzeit | [4](#4-übersicht-serverzeit) |
| Sicherung vor einem Update, 30 Tage Verlauf | < 2 s zusätzlich beim Start | [5](#5-startverzögerung-durch-die-sicherung-vor-einem-update) |
| Quellen-Zeugnis über 30 Tage | < 300 ms ohne, < 20 ms mit Zwischenspeicher | [6](#6-quellen-zeugnis-über-30-tage) |

## Angaben zum Aufbau

Einmal je Messreihe ausfüllen. Alle Befehle laufen auf dem Pi, wenn nicht anders angegeben.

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
| Temperatur vor der Messung | `cat /sys/class/thermal/thermal_zone0/temp` (Milligrad) | |
| Drosselung | `vcgencmd get_throttled` (0x0 = keine) | |
| Läuft ntp-gui auf demselben Pi? | – | |

### Schlüssel bereitlegen

Ist ein Passwort gesetzt, brauchen die Abrufe in den Abschnitten 3 und 4 und die Versionsabfrage einen
API-Schlüssel. Leg ihn in den Einstellungen unter **API-Schlüssel** an – für Abschnitt 3 mit dem Recht
„nur Sicherung abholen“, sonst genügt „nur lesen“ – und widerruf ihn nach der Messung. Den Schlüssel nur
in die Shell geben, nicht in dieses Blatt. Er landet in einer Datei, die nur du lesen kannst, und nicht
in der Befehlszeile von `curl` (die sehen andere Konten mit `ps`):

```sh
read -rs KEY   # Schlüssel ntpg_… einfügen, Enter (ohne Passwort: einfach Enter)
H=$(umask 077; mktemp)
[ -n "$KEY" ] && printf 'header = "Authorization: Bearer %s"\n' "$KEY" > "$H"
unset KEY
AUTH=(-K "$H")
BASE=http://127.0.0.1:8080
```

Nach der Messung: `rm -f "$H"; unset H AUTH` und den Schlüssel widerrufen.

Vor jeder CPU-Messung: Pi mindestens 10 min laufen lassen, keine anderen Fenster offen, kein
Update im Hintergrund (`pgrep -a apt; pgrep -a unattended`).

## 1. Studiouhr im Chromium-Kiosk (CPU)

**Grenze:** Design Studio < 10 %, Design Digital < 3 %. Gemeint ist die Summe aller
Chromium-Prozesse in Prozent **eines** Kerns (wie `top` sie zeigt), gemittelt über 60 s,
1080p-Bildschirm, Ruhebetrieb (keine Bedienung, kein Countdown, kein Prüfbild).

Kiosk starten (je Design einmal, vorher alle Chromium-Fenster schließen):

```sh
# Design Studio (Profil studio: kiosk=1, fun=0)
chromium --kiosk --noerrdialogs --disable-session-crashed-bubble --disable-infobars \
  --check-for-update-interval=31536000 "http://zeitserver.lan:8080/clock?p=studio" &

# Design Digital
chromium --kiosk --noerrdialogs --disable-session-crashed-bubble --disable-infobars \
  --check-for-update-interval=31536000 "http://zeitserver.lan:8080/clock?design=digital&kiosk=1" &
```

Heißt das Programm bei dir `chromium-browser`, nimm diesen Namen. Ersetze `zeitserver.lan:8080`
durch die Adresse deines Servers.

Nach dem Start 2 min warten, dann per SSH auf dem Pi messen (der Kiosk bleibt ungestört):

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

Jeder Prozess wird einzeln gelesen; endet oder startet einer während der 60 s, ist der Lauf
**ungültig** und wird wiederholt (kein Wert eintragen). Läuft gar kein Chromium, ebenfalls.

Dreimal hintereinander messen. Zur Gegenprobe: `top -b -d 60 -n 2 | grep -i chrom` (zweiter Block).

| Design | Lauf 1 | Lauf 2 | Lauf 3 | Mittel | Grenze | bestanden? |
|---|---|---|---|---|---|---|
| Studio (`?p=studio`) | | | | | < 10 % | |
| Digital (`?design=digital&kiosk=1`) | | | | | < 3 % | |

Bemerkungen (z. B. Bildschirm, Hardwarebeschleunigung laut `chrome://gpu`):

## 2. Ton auf der Sekunde

**Grenze:** Der Klick beginnt innerhalb von ±5 ms um die volle Sekunde. Die Laufzeit des
Lautsprechers (Bluetooth, HDMI-Fernseher) zählt nicht mit; miss deshalb über Kopfhörer- bzw.
Analogausgang oder zieh eine bekannte Laufzeit ab.

Du brauchst eine Bezugssekunde, die nicht vom Browser kommt. Am einfachsten ist die PPS-LED des
GPS-Empfängers am Zeitserver (sie blinkt zur vollen Sekunde) oder ein Funkuhr-/GPS-Sekundenton.

1. Chromium wie in Abschnitt 1 mit `--kiosk` starten, aber mit
   `http://zeitserver.lan:8080/clock?design=studio&look=studio&fun=0` – also **ohne** `kiosk=1` bzw.
   das Profil `studio`. Mit `kiosk=1` blendet die Uhr Kopfzeile und Panels aus, und für den Ton gibt
   es kein Tastenkürzel; dort lässt sich der Sekundenton nicht einschalten. Einmal tippen bzw.
   klicken, in der Kopfzeile **Ton** öffnen und **Sekundenpiep** einschalten (Browser spielen Ton erst
   nach einer Bedienung). Maus bzw. Finger danach wegnehmen, bis die Kopfzeile verschwindet.

   Soll die Uhr dabei genau wie im Betrieb mit `kiosk=1` laufen, nimm das Prüfbild:
   `http://zeitserver.lan:8080/clock?p=studio&test=sync` und dort **Ton-Klick** (siehe
   [Studiouhr](integrationen/studiouhr.md)). Der Klick wird gleich geplant wie der Sekundenton und
   fällt auf die wahre Sekunde, unabhängig vom Vorlauf der Fläche. Notier, welchen Weg du genommen hast.
2. Prüfen, dass die Uhr synchron ist: Zustandszeile ohne „frei“ bzw. „ungewiss“.
3. Mit einem Handy oder einer Kamera bei mindestens 120 Bildern/s (Zeitlupe) die PPS-LED aufnehmen
   und den Ton gleichzeitig aufzeichnen. Lautsprecher dicht an das Mikrofon, damit die Schalllaufzeit
   (≈ 3 ms je Meter) klein bleibt; den Abstand notieren.
4. Am Rechner Tonspur und Bild Bild für Bild ansehen (z. B. Audacity für den Ton, ein Videoprogramm
   mit Einzelbildschritt für die LED) und je Sekunde den Abstand zwischen Aufleuchten der LED und
   Beginn des Klicks bestimmen. Bei 120 Bildern/s ist die Auflösung etwa 8 ms; für die Grenze von
   ±5 ms also 240 Bilder/s nehmen oder über viele Sekunden mitteln.
5. Mindestens 20 Sekunden auswerten.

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

**Grenze:** Eine neue Sicherung mit 30 Tagen Verlauf ist nach weniger als 10 s fertig
heruntergeladen. Andere Anfragen laufen währenddessen weiter.

Voraussetzung: Der Server läuft seit mindestens 30 Tagen mit `HISTORY_DAYS` ≥ 30 (Standard 30), und
im Dashboard zeigt **Verlauf → 30 Tage** Daten über den ganzen Zeitraum. Größe der Datenbank:

```sh
docker exec ntp-gui ls -l /var/lib/chrony/ntp-gui/ntp-gui.db
```

Ist ein Passwort gesetzt, braucht die Sicherung einen API-Schlüssel mit dem Recht „nur Sicherung
abholen“ ([Schlüssel bereitlegen](#schlüssel-bereitlegen)); „lesen und verwalten“ geht auch, ist aber mehr als
nötig.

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

Zählt nur, wenn die Sicherung mit **HTTP 200** und mehr als 0 Bytes endet. Eine Absage (401/403:
Schlüssel fehlt oder hat zu wenig Rechte, 429: eine andere Sicherung läuft noch oder mit diesem Schlüssel
wurde in der letzten Minute schon abgeholt) kommt sofort und ist kein Messwert – Ursache beheben, die in
`Retry-After` genannte Zeit abwarten (sie steht auch im Text der Absage) und den Lauf wiederholen.

Dreimal messen, zwischen den Läufen mindestens 1 min Pause: Je Schlüssel geht höchstens eine Abholung pro
Minute, auch mit Recht „lesen und verwalten“; eine frühere Anfrage bekommt `429`.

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

**Grenze:** Die Anfragen, die die Übersicht beim Öffnen stellt, beantwortet der Server zusammen in
weniger als 500 ms. Gemessen wird die Zeit bis zum ersten Byte (`time_starttransfer`) direkt auf dem
Pi über 127.0.0.1, also ohne Netz und ohne Browser. Bedingung wie in Abschnitt 3: 30 Tage Verlauf
vorhanden.

Ist ein Passwort gesetzt, brauchst du einen API-Schlüssel mit dem Recht „nur lesen“
([Schlüssel bereitlegen](#schlüssel-bereitlegen)). Jeder Abruf muss mit HTTP 200 antworten; sonst
bricht die Schleife ab und die Messung ist **ungültig** (eine Absage mit 401/403 kommt sofort und sähe
sonst wie eine sehr schnelle Antwort aus).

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

Die Liste entspricht den Abrufen der Übersicht in `app/static/js/app.js`, `pages/overview.js` und
`timeline.js` (Verlauf mit dem Standardzeitraum 1 h). Ändert sich das Frontend, die Liste anpassen.
Die Summe ist strenger als die Wirklichkeit, weil der Browser die Abrufe gleichzeitig stellt.

| Feld | Eintrag |
|---|---|
| Summe, Median der 10 Läufe (ms) | |
| Summe, größter Wert (ms) | |
| langsamster Einzelabruf und sein Pfad | |
| Grenze | Median der Summe < 500 ms |
| bestanden? | |

## 5. Startverzögerung durch die Sicherung vor einem Update

**Grenze:** Beim ersten Start einer anderen Version kopiert ntp-gui `settings.json` und `ntp-gui.db`
nach `sicherungen/vor-update-…` (seit 1.13). Mit 30 Tagen Verlauf verzögert das den Start um weniger
als 2 s. Bedingung wie in Abschnitt 3: 30 Tage Verlauf vorhanden.

Die Dauer der Kopie steht im Container-Log. Einen Versionswechsel stellst du nach, indem du die zuletzt
gelaufene Version in `versionswechsel.json` zurücksetzt und den Container neu startest. Das legt eine
weitere Sicherung und ein Ereignis „Update von 1.12.1 auf …“ an; den Hinweis in der Übersicht schließt du
danach mit ✕.

```sh
docker exec ntp-gui ls -l /var/lib/chrony/ntp-gui/ntp-gui.db
docker exec ntp-gui sed -i 's/"last_version": "[^"]*"/"last_version": "1.12.1"/' \
  /var/lib/chrony/ntp-gui/versionswechsel.json
docker restart ntp-gui
sleep 30
docker logs ntp-gui 2>&1 | grep 'Versionswechsel' | tail -1   # „… gesichert in … (0.8 s)“
```

Dreimal messen. Zwischen den Läufen jeweils `sed` und `docker restart` wiederholen.

| Feld | Lauf 1 | Lauf 2 | Lauf 3 |
|---|---|---|---|
| Größe von `ntp-gui.db` | | | |
| Dauer der Kopie laut Log (s) | | | |

| Grenze | bestanden? |
|---|---|
| jede Kopie < 2 s | |

Zum Vergleich (kein Pi-Wert, gehört nicht in die Tabelle): `tests/test_versionswechsel.py` misst mit
`NTPGUI_STARTZEIT_MESSEN=1` den Start von `server.py` mit einer erzeugten Datenbank (30 Tage Verlauf im
10-s-Takt, 259 200 Messpunkte, 73 MiB). Auf dem Entwicklungsrechner (4 Kerne, SSD) war der Start mit
Versionswechsel 0,13 s langsamer als ohne (0,43 s statt 0,30 s), die Kopie selbst dauerte 0,2 s. Eine
Datenbank mit 396 MiB kopierte er in rund 1 s.

## 6. Quellen-Zeugnis über 30 Tage

**Grenze:** `GET /api/v1/sources/report?days=30` antwortet ohne Zwischenspeicher in weniger als 300 ms und
mit Zwischenspeicher in weniger als 20 ms. Gemessen wird die Zeit bis zum ersten Byte (`time_starttransfer`)
direkt auf dem Pi über 127.0.0.1. Bedingung wie in Abschnitt 3: 30 Tage Verlauf vorhanden. Schlüssel mit dem
Recht „nur lesen“ ([Schlüssel bereitlegen](#schlüssel-bereitlegen)).

Das Zeugnis wird je Zeitraum eine Stunde zwischengespeichert; nach dem Start rechnet ntp-gui nur das
7-Tage-Zeugnis im Hintergrund vor. Der erste Abruf mit `days=30` nach einem Neustart läuft deshalb ohne
Zwischenspeicher, der zweite mit. Das Feld `cached` in der Antwort zeigt, welcher Fall vorlag – ein Lauf, bei
dem der erste Abruf `"cached": true` meldet, ist **ungültig**.

```sh
docker restart ntp-gui; sleep 60   # Dashboard und Verlauf sind wieder da
for n in 1 2; do
  curl -s -o report.json "${AUTH[@]}" -w "HTTP %{http_code}, %{time_starttransfer} s, " \
    "$BASE/api/v1/sources/report?days=30"
  grep -o '"cached": *[a-z]*' report.json
done
rm -f report.json
```

Dreimal messen, vor jedem Lauf neu starten.

| Feld | Lauf 1 | Lauf 2 | Lauf 3 |
|---|---|---|---|
| ohne Zwischenspeicher, `"cached": false` (ms) | | | |
| mit Zwischenspeicher, `"cached": true` (ms) | | | |

| Grenze | bestanden? |
|---|---|
| ohne < 300 ms, mit < 20 ms, jeweils HTTP 200 | |

Zum Vergleich (kein Pi-Wert, gehört nicht in die Tabelle): Auf dem Entwicklungsrechner (4 Kerne, SSD) brauchte
`sourcereport.build` für 30 Tage Verlauf im 10-s-Takt mit sechs Quellen (8640 Fenster in der 5-Minuten-
Verdichtung) 0,18–0,27 s ohne und unter 1 ms mit Zwischenspeicher; `tests/test_quellen_zeugnis.py`
(`PerformanceTest`) misst denselben Aufbau mit großzügiger Grenze.

## Ablage

Ein ausgefülltes Blatt gehört zu genau einem Release. Halte darin keine Adressen, Gerätenamen,
Seriennummern oder Standorte fest, und keine Schlüssel. Fotos und Videos aus Abschnitt 2 bleiben
bei dir.
