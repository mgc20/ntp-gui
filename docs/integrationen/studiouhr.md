# Vollbild-Uhr in Studio und Kiosk

Die Vollbild-Uhr unter `/clock` läuft in jedem Browser: als Browserquelle in OBS, vMix oder CasparCG und als
Wanduhr am Raspberry Pi. Alle Bildschirme gleichen sich mit dem Server ab und zeigen dieselbe Zeit.

Den Link stellst du am einfachsten unter **Uhr & Hardware → Anzeigen** zusammen, mit Vorschau und Profilen. Designs
und Alltag beschreibt das [Handbuch zur Uhr](../handbuch/uhr.md).

## Anmeldung

Browserquellen haben meist kein Passwortfeld. Du hast zwei Wege:

- **Uhr ohne Anmeldung:** Schalte sie unter **Uhr & Hardware → Anzeigen** ein (oder mit `CLOCK_PUBLIC=true`).
  Standard ist aus. Jeder im Netz sieht dann Uhrzeit, Ampel, Genauigkeit, Art der Quelle, Zustand von PTP und
  Freilauf, die Zeitzone, das On-Air-Signal und die Profile mit ihren Titeln. Namen, Adressen und alle anderen
  Seiten bleiben geschützt. **Schalte sie nicht ein, wenn das Dashboard aus dem Internet erreichbar ist.**
- **Einmal anmelden:** Öffne die Seite in OBS oder vMix über „Interagieren“ und melde dich an. Das Programm merkt
  es sich.

In einen Rahmen (iframe) auf einer fremden Seite lässt sich die Uhr absichtlich nicht einbetten.

## Gute Grundeinstellung

```
http://zeitserver.lan:8080/clock?layout=tile&bg=transparent&design=digital&face=seg&lock=1
```

| Parameter | Wirkung |
|---|---|
| `layout=tile` | Kachel: nur die Zeit, so groß wie möglich |
| `bg=transparent` | durchsichtiger Hintergrund für OBS und vMix, `bg=black` für Schwarz |
| `safe=5` | Rand in Prozent, in der Kachel Standard 5 |
| `lock=1` | sperrt Tastenkürzel, Design, Ton und Anpassen. Vollbild, Hell/Dunkel, Rotlicht und „Mein Gerät“ bleiben |
| `lead=40` | zeigt die Zeit 40 ms früher an, wenn der Bildschirm verzögert |
| `p=regie` | lädt ein gespeichertes Profil. Parameter in der Adresse gehen vor |
| `fun=0` | keine Extras: Timer, Nacht, Spiel, Zeitzeichen, Mondphase, Nerd-Zeile, Fortschrittsbalken, Ostereier |
| `eggs=0` | keine Ostereier und kein Konfetti. Auch die Schaltsekunden-Zeile über der Uhr fehlt, die Ankündigung im Band bleibt |

`fun=0` gilt von selbst in den Profilen `studio`, `tile` und `banner`, im Kiosk, mit `lock=1` und in OBS.

Eingebaute Profile: `studio`, `tile`, `banner`, `kitchen`, `workshop`, `night` und `nerd`, z. B. `/clock?p=tile`.

Die Kachel zeigt neben der Zeit:

- oben links den **Titel des Profils**
- oben rechts den **Zustand**: ✓ abgeglichen, ○ läuft frei, ! unsicher, – nicht abgeglichen. Ein „H“ im
  gestrichelten Kreis heißt: Die Serveruhr ist im Freilauf
- einen **Countdown** (`until=20:15`) unter der Zeit, mit `cd=main` als Hauptanzeige

## Statuszeile: Quelle, PTP und Freilauf

| Anzeige | Bedeutung |
|---|---|
| „synchron · GPS + PPS“ | Ampel und Art der Quelle |
| „PTP eingerastet“ | der Server folgt einem PTP-Grandmaster |
| „PTP Grandmaster“ | der Server ist selbst Grandmaster |
| „PTP sucht“, „PTP passiv“ | noch kein Abgleich, oder ein anderer Port ist aktiv |
| „PTP gestört“, „PTP antwortet nicht“ | Fehler am Port, oder der PTP-Dienst läuft nicht |
| „Freilauf seit 12 min“ | die Serveruhr hat keine Quelle und läuft allein weiter |
| „Server ± 0,4 ms · Abgleich ± 2 ms“ | Genauigkeit der Serveruhr und dieser Anzeige |

`show=` wählt die sichtbaren Teile. Ohne `status` in der Liste, z. B. `show=time,seconds,date`, fehlt die Zeile.

## Prüfbild: Bildverzögerung einmessen

Fernseher zeigen das Bild oft 20 bis 150 ms zu spät. Mit `lead=` (0 bis 200 ms) gleichst du das aus. Den Wert misst
du mit dem Prüfbild: Eine Fläche wechselt jede Sekunde zwischen hell und dunkel, dazu kommt ein Klick.

```
http://zeitserver.lan:8080/clock?test=sync
```

1. Öffne die Adresse auf dem Bildschirm und schalte **Ton-Klick** ein. Nutzt der Bildschirm ein Profil, häng
   `test=sync` an: `/clock?p=regie&test=sync`. Hast du die Uhr mit **Anpassen** eingerichtet, reicht
   `/clock?test=sync`, dann gilt der gemerkte Stand.
2. Siehst du den Wechsel nach dem Klick, erhöhe den Vorlauf mit **→** oder **↑** (je 10 ms). Sonst senke ihn mit
   **←** oder **↓**, bis beides zusammenfällt.
3. **Esc** beendet das Prüfbild und schreibt den Wert als `lead=` in die Adresse. Übernimm ihn in deinen Link oder
   dein Profil, auch `lead=0`. Sonst gilt wieder der alte Vorlauf. Hast du nur **Anpassen** genutzt, merkt sich die
   Uhr den Wert selbst.

Wichtig:

- **Nicht ins Sendebild und nicht vor Publikum zeigen:** Die Fläche blitzt jede Sekunde.
- Das Prüfbild startet nur mit `test=sync` in der Adresse, nie aus einem Profil.
- Wünscht dein System weniger Bewegung (`prefers-reduced-motion`), startet es nicht. Auf E-Ink auch nicht.
- Andere Tastenkürzel ruhen so lange. Es bleiben **F** (Vollbild), **?** (Hilfe), die Pfeiltasten und **Esc**.
- Mit `lock=1` änderst du den Vorlauf nur über `lead=` im Link.
- Nimm keinen Bluetooth-Lautsprecher. Er verzögert den Klick um 100 bis 300 ms.

## Timecode-Anzeige

```
http://zeitserver.lan:8080/clock?design=tc&fps=25&layout=tile&bg=black
```

| Parameter | Wirkung |
|---|---|
| `design=tc` | Tageszeit des Servers als `HH:MM:SS` mit Feinstelle |
| `fps=24\|25\|30\|50\|60\|29.97\|59.94` | Bildrate, Standard 25. 29.97 und 59.94 zählen Drop-Frame (`;` vor den Frames) |
| `sub=tenths\|frames\|off` | Feinstelle: Zehntel (Standard), Frames oder keine |
| `maxerr=100` | über diesem Fehler (ms) verschwindet die Feinstelle |

Über der Zeit steht immer „Anzeige-Timecode – nicht genlocked“: Der Monitor zeichnet in seinem eigenen Takt. Rechne
mit ± 1 bis 2 Frames. Die Feinstelle wird grau, wenn der mögliche Fehler größer ist als ein halbes Frame (bei
Zehnteln 50 ms). Mit Drop-Frame bleibt die Anzeige kurz vor Mitternacht 86,4 ms auf dem letzten Frame stehen.

**Für Schnitt, Aufzeichnung und Synchronisation taugt das nicht.** Dafür brauchst du echten Timecode aus einem LTC-
oder VITC-Generator.

## Weltzeit

```
http://zeitserver.lan:8080/clock?layout=world&tz=Europe/London,America/New_York,Asia/Tokyo&tzl=LON,NYC,TYO&kiosk=1
```

| Parameter | Wirkung |
|---|---|
| `tz=Europe/London,Asia/Tokyo` | bis zu sechs Zeitzonen, mit Komma getrennt |
| `tzl=LON,TYO` | Kurznamen in derselben Reihenfolge, je bis 16 Zeichen. Leer = Ortsname |
| `layout=world` | Zeitzonen groß im Raster. Gut für Bildwände und große Abstände |

- Zu jeder Zone stehen Uhrzeit, Abstand zur großen Zeit („+6 h“), Tageswechsel („+1 Tag“) und Tag oder Nacht. Tag
  heißt 6 bis 18 Uhr. Einen Standort kennt die Uhr nicht.
- Ohne `layout=world` stehen mehrere Zonen klein unter der Uhr. In Kachel und Streifen fehlen sie.
- Was nicht passt, zeigt die Uhr als Zahl, z. B. „+2“.
- Ist ein Name falsch oder doppelt, gilt die ganze Liste nicht.
- Mit `h12=1` stehen auch die Zonen mit AM/PM.
- Stehen in der Adresse andere Zonen als im Profil, gelten die Kurznamen des Profils nicht.

## On Air und REC

Ein roter Rahmen und ein Balken zeigen „ON AIR“ oder „REC“. Nichts blinkt.

```
http://zeitserver.lan:8080/clock?p=studio&signal=1
```

| Parameter | Wirkung |
|---|---|
| `signal=1` | dieser Bildschirm zeigt das zentrale Signal und fragt es jede Sekunde ab. Es bleibt auch im Nachtmodus rot |

So schaltest du es:

- **Dashboard:** **Uhr & Hardware → Anzeigen → On-Air-Signal**, auf Wunsch mit Ablaufzeit.
- **API:** `POST /api/v1/clock/signal`, z. B. vom Stream Deck.
- **Taste O:** „On Air“ nur auf diesem einen Gerät. Mit `lock=1` ist sie aus. Zeigt der Bildschirm das zentrale
  Signal, wirkt sie nicht.

**Grenze:** Das Signal kommt bis zu 1 s später an und ist **kein Tally** vom Bildmischer. Antwortet der Server 10 s
nicht, bleibt der letzte Zustand stehen. Der Rahmen ist dann gestrichelt, und im Balken steht „Stand unklar, Server
antwortet nicht“. Nach einem Neustart des Servers ist das Signal aus.

### Signal per API setzen

Lege unter **System → Einstellungen → Dashboard & Zugang → API-Schlüssel** einen Schlüssel mit dem Recht
**nur On-Air-Signal der Uhr** an. Er kann nichts anderes lesen oder ändern.

```bash
TOKEN=ntpg_…   # Platzhalter: dein Schlüssel mit dem Recht „nur On-Air-Signal der Uhr“

# ON AIR, bleibt bis zum Ausschalten
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"state": "on_air"}' http://zeitserver.lan:8080/api/v1/clock/signal

# REC, schaltet sich nach zwei Stunden selbst aus
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"state": "rec", "ttl": 7200}' http://zeitserver.lan:8080/api/v1/clock/signal

# Aus
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"state": "off"}' http://zeitserver.lan:8080/api/v1/clock/signal
```

| Feld | Werte |
|---|---|
| `state` | `on_air`, `rec` oder `off` |
| `ttl` | optional: 1 bis 86400 Sekunden, danach schaltet sich das Signal aus |

Die Antwort nennt `signal`, `signal_rev` und `expires_in`. `signal` und `signal_rev` stehen auch in `/api/v1/time`.
`signal_rev` ändert sich bei jedem Schalten.

| Antwort | Bedeutung |
|---|---|
| `200` | gesetzt |
| `400` | Wert, Feld oder `ttl` ungültig |
| `401` | Schlüssel fehlt oder ist ungültig |
| `403` | Dem Schlüssel fehlt das Recht `clock` (oder `admin`), oder `WEB_READONLY` ist gesetzt |
| `429` | mehr als 10 Anfragen je Sekunde. Versuch es nach 1 s noch einmal |

Jeder Wechsel steht im Ereignisprotokoll, mit der Kennung des Schlüssels. Bei vielen Wechseln kurz hintereinander
fasst ntp-gui sie zusammen.

## OBS Studio

1. **Quellen → + → Browser**.
2. **URL:** dein Link, z. B. `http://zeitserver.lan:8080/clock?p=tile&bg=transparent`.
3. **Breite und Höhe:** so groß wie im Bild, z. B. 480 × 270 für eine Kachel oder 1920 × 200 für ein Banner.
4. „Benutzerdefiniertes CSS“ leer lassen.
5. „Quelle herunterfahren, wenn nicht sichtbar“ ausschalten. Sonst gleicht sich die Uhr nach jedem Szenenwechsel neu
   ab.

In OBS fehlen Knöpfe und Panels von selbst. Einen Timer (`timer=5m`) startest du über „Interagieren“ mit der
Leertaste.

## vMix

1. **Add Input → Web Browser**.
2. **URL:** dein Link, **Width/Height** wie bei OBS.
3. Für einen durchsichtigen Hintergrund gehört `bg=transparent` in den Link.

## CasparCG

```
PLAY 1-20 [HTML] "http://zeitserver.lan:8080/clock?p=tile&bg=transparent"
```

Die Größe ist die des Kanals. Für eine kleine Uhr nimm `layout=tile` und verkleinere mit `MIXER 1-20 FILL`. Ältere
Versionen zeigen die Uhr etwas einfacher an, aber lesbar.

## Bitfocus Companion (Stream Deck, Bildmischer)

**Zustand anzeigen:**

1. Lege unter **Connections → Add connection** eine Verbindung **Generic: HTTP Requests** an. **Base URL** ist die
   Adresse des Zeitservers, z. B. `http://zeitserver.lan:8080`.
2. Trag einen API-Schlüssel **nur lesen** als Kopfzeile ein: `Authorization: Bearer ntpg_…`. Mit „Uhr ohne
   Anmeldung“ geht es ohne. Schreib den Schlüssel nie in die Adresse.
3. Lege eine Aktion **GET** auf `/api/v1/time` an und speichere die Antwort als JSON in einer Variable („JSON
   Response Data Variable“). Alle 5 s reicht.

| Feld | Werte | Idee für die Taste |
|---|---|---|
| `synchronised` | `true`, `false` | grün oder rot |
| `level` | `good`, `warn`, `crit` | Ampelfarbe |
| `source_kind` | `GPS`, `GPS + PPS`, `PTP`, `NTP` … | Beschriftung |
| `ptp_state` | `off`, `down`, `master`, `locked`, `acquiring`, `passive`, `fault`, `unknown` | Warnfarbe bei `fault` und `down` |
| `holdover` | `true`, `false`, `null` (unbekannt) | Warnfarbe im Freilauf |
| `holdover_seconds` | Sekunden oder `null` | Dauer des Freilaufs |
| `accuracy` | Sekunden | Genauigkeit der Serveruhr |
| `signal` | `off`, `on_air`, `rec` | rot bei On Air |

Ausdruck in Companion: `jsonpath($(custom:zeit), '$.ptp_state')`.

### On Air per Taste schalten

Nimm dafür eine **zweite Verbindung** mit eigenem Schlüssel **nur On-Air-Signal der Uhr**. Lege eine Taste mit der
Aktion **POST** an:

- **URI:** `/api/v1/clock/signal`
- **Body:** `{"state": "on_air"}`, zum Ausschalten `{"state": "off"}`, für Aufnahme `{"state": "rec"}`
- **Header:** `{"Authorization": "Bearer ntpg_…", "Content-Type": "application/json"}`

Soll der Bildmischer schalten, löst du die Aktion in Companion mit einem Trigger aus. ntp-gui selbst spricht kein
ATEM-, TSL- oder GPIO-Protokoll. Die Namen der Felder hängen von der Companion-Version ab.

## Raspberry Pi als Wanduhr (Chromium-Kiosk)

```
chromium-browser --kiosk --noerrdialogs --disable-session-crashed-bubble \
  --disable-infobars --check-for-update-interval=31536000 \
  "http://zeitserver.lan:8080/clock?p=studio"
```

- `kiosk=1` blendet Kopfzeile und Mauszeiger aus. Im Profil `studio` ist das schon gesetzt.
- `shift=1` oder `shift=2` schützt vor Einbrennen: Das Bild wandert alle 2 min um wenige Pixel.
- Fällt der Server aus, läuft die Uhr weiter und zeigt das unten an.

## Viele Bildschirme zentral umstellen

1. Stell die Uhr unter **Uhr & Hardware → Anzeigen** zusammen.
2. Klick auf **Als Profil speichern**, z. B. als `regie`.
3. Ruf auf allen Bildschirmen `/clock?p=regie` auf.

Änderst du das Profil, zeigen alle Bildschirme es nach spätestens 5 s. Profile sind in der Sicherung enthalten.
