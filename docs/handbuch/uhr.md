# Vollbild-Uhr

`http://<server>:8080/clock` zeigt eine große Uhr für Wandmonitor, Tablet oder Studio. Sie gleicht sich mit dem Server ab, die
Uhr des Geräts ist egal. Unten steht immer, wie genau die Anzeige ist.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../screenshots/clock-dark.png">
  <img alt="Vollbild-Uhr: große Ortszeit, UTC, Datum, Kalenderwoche und Statusband" src="../screenshots/clock-light.png">
</picture>

Den Link baust du am einfachsten unter **Uhr & Hardware → Anzeigen** zusammen, oder auf der Uhr mit **Anpassen**. Unbekannte
Werte ignoriert die Uhr. OBS, vMix, CasparCG, Stream Deck und Pi-Kiosk: [Studiouhr](../integrationen/studiouhr.md).

## Aussehen

| Parameter | Wirkung |
|---|---|
| `?design=` | `digital`, `studio`, `bahnhof`, `nixie`, `flip`, `wort`, `binary` oder `tc` |
| `?layout=` | `auto`, `normal`, `banner`, `column`, `strip`, `tile` oder `world`. `?layout=tile` blendet auch Leiste und Band aus. |
| `?look=` | `studio`, `contrast`, `warm`, `terminal`, `paper` oder `pastel` |
| `?accent=` | Akzentfarbe, Name oder `ff8800` |
| `?bg=` | `black` oder `transparent` (für OBS) |
| `?scale=50…200` | Größe in % |
| `?safe=0…10` | Sicherheitsrand in % |
| `?weight=` | `thin`, `regular` oder `bold` |
| `?face=`, `?colon=blink`, `?lz=0` | Ziffern im Design Digital (`seg`, `mono`, `sans`), blinkender Doppelpunkt, ohne führende Null |
| `?color=`, `?sub=`, `?seconds=` | Design Studio: Farbe (`amber`, `red`, `green`, `cyan`, `white`, `ice`), Zeile darunter (`utc`, `tz2`, `date`, `off`), Sekunden (`ring`, `digits`, `both`) |
| `?bin=plain` | Binäruhr mit ganzen Dualzahlen statt BCD |
| `?date=` | `long`, `short`, `iso` oder `off` |
| `?h12=1` | 12-Stunden-Anzeige |
| `?show=` | Nur diese Elemente: `time`, `seconds`, `date`, `weekday`, `week`, `utc`, `tz`, `status`, `countdown`, dazu `moon`, `nerd`, `progress`. Ohne `status` fehlen auch PTP und Freilauf. |
| `?shift=1` oder `2` | Bild wandert alle 2 min gegen Einbrennen |
| `?kiosk=1` | ohne Leiste und Mauszeiger |
| `?eink=1` | schwarz auf weiß, ändert sich nur jede Minute |

## Bedienung

**Tasten:** F Vollbild, D Design, L Layout, U UTC groß, T Zehntel (Timecode: Zehntel oder Frames), O On Air nur auf diesem
Gerät, N Nachtmodus, Leertaste und R für Timer oder Stoppuhr, + und − Größe, A Uhrzeit ansagen, ? Übersicht.

`?lock=1` sperrt die Tasten und blendet Design, Ton und Anpassen aus. Vollbild, Hell/Dunkel, Rotlicht und „Mein Gerät“
bleiben.

**Ton** piept auf jeder Sekunde, zählt zum Uhrenstellen herunter oder gibt das Zeitzeichen. **Mein Gerät** zeigt, wie falsch
die Uhr deines Handys oder PCs geht. Das Ergebnis bleibt im Browser.

## Countdown und Timer

| Parameter | Wirkung |
|---|---|
| `?until=20:15` | bis zu dieser Uhrzeit in der Zeitzone des Servers. Ein Datum geht auch: `2026-12-31T23:59:59`. |
| `?timer=25m` | Timer nur für dieses Gerät, Start mit Leertaste. Auch `90s` oder `1h30m` gehen. |
| `?goal=` | eingebaute Ziele: `newyear`, `dst` (Zeitumstellung), `unix`, `ntp`. `?goal=y2038` zählt bis zum Jahr-2038-Problem. |
| `?pomo=50m&pause=10m` | Pomodoro: wechselt selbst zwischen Arbeit und Pause |
| `?after=` | danach hochzählen (`up`) oder stehen bleiben (`stop`) |
| `?warn=300,60,10` | Farbstufen in Sekunden vor dem Ziel |
| `?beep=10` | piept in den letzten Sekunden. Der Browser braucht vorher einen Tipp auf die Seite. |
| `?label=` | Beschriftung, bis 24 Zeichen |
| `?cd=main` | Countdown groß statt der Uhrzeit |

Der Knopf **Timer** öffnet Eieruhr, Pomodoro und bis zu fünf eigene Countdowns. Jede vierte Pomodoro-Pause ist lang: dreimal
so lang, höchstens 30 Minuten, aber nie kürzer als die normale Pause.

Der Ton am Ende kommt nur, solange die Seite offen ist, auch im Hintergrund-Tab. Schläft das Gerät, bleibt er aus. Als Wecker
taugt er nicht. Timer und Countdowns bleiben im Browser.

## Nachtmodus

Der Knopf **Nacht** dimmt die Uhr. Nach Zeitplan geht es mit `?dim=22-6` (volle Stunden in der Ortszeit des Geräts).
`?dimlevel=20…80` setzt die Helligkeit in % (Standard 40), `?dimred=1` macht die Uhr rot. Gedimmt sinkt der Kontrast auf
etwa 2,6:1. Wünscht dein System mehr Kontrast, bleibt die Uhr mindestens 60 % hell. Das On-Air-Signal wird nie gedimmt.

## Weltzeit

`?tz=` nimmt bis zu sechs Zeitzonen, `?tzl=` ihre Kurznamen (je bis 16 Zeichen):

```
/clock?layout=world&tz=Europe/London,America/New_York,Asia/Tokyo&tzl=LON,NYC,TYO
```

Zu jeder Zone siehst du Uhrzeit, Abstand („+6 h“), Tageswechsel („+1 Tag“) und Tag oder Nacht. Tag heißt 6 bis 18 Uhr, denn
einen Standort kennt die Uhr nicht. `?layout=world` füllt die Fläche mit den Zonen, gut für Bildwände. Ohne steht nur eine
Leiste unter der Uhr. Zonen ohne Platz zählt sie als „+2“. Ist ein Name unbekannt oder doppelt, gilt die ganze Liste nicht.
Mit `?h12=1` stehen auch die Zonen mit AM/PM da.

## Timecode

`?design=tc` zeigt die Zeit des Servers als `HH:MM:SS` mit Zehnteln oder Frames.

- `?fps=24|25|30|50|60|29.97|59.94` wählt die Bildrate (Standard 25). 29.97 und 59.94 zählen Drop-Frame.
- `?sub=tenths|frames|off` wählt Zehntel, Frames oder keins von beiden.

Darüber steht immer „Anzeige-Timecode – nicht genlocked“: Der Monitor zeichnet in seinem eigenen Takt, rechne mit ± 1 bis 2
Frames. Ist die Anzeige unsicherer als ein halbes Frame (bei Zehnteln 50 ms), wird der letzte Teil grau, über `?maxerr=`
verschwindet er. Echten Timecode liefert nur ein LTC- oder VITC-Generator.

## Genauigkeit und Prüfbild

Die Uhr nennt ihren Zustand: abgeglichen, frei laufend (Server antwortet nicht), unsicher (über `?maxerr=`, Standard 100 ms)
oder nicht abgeglichen. Das Band zeigt dazu die Art der Quelle, den Zustand von PTP und einen **Freilauf** mit Dauer.

Fernseher zeigen das Bild oft 20 bis 150 ms zu spät. `?lead=40` lässt die Anzeige so viele Millisekunden vorlaufen (0–200).
Den Wert misst du mit `?test=sync`: Eine Fläche wechselt genau zur vollen Sekunde, dazu klickt es. Verstell den Vorlauf mit
den Pfeiltasten, bis beides zusammenfällt. Esc beendet und schreibt `lead=` in die Adresse.

**Achtung:** Das Prüfbild flackert einmal je Sekunde. Nicht ins Sendebild und nicht vor Publikum zeigen. Es startet nie aus
einem Profil und nicht, wenn dein System weniger Bewegung wünscht.

## Profile

Unter **Anzeigen** speicherst du bis zu 20 Profile und rufst sie mit `/clock?p=regie` auf. Speicherst du ein Profil neu, laden
alle Bildschirme es beim nächsten Abgleich. Parameter in der Adresse gehen vor. Fest eingebaut sind `studio`, `tile`,
`banner`, `kitchen`, `workshop`, `night` und `nerd`. `studio`, `tile` und `banner` zeigen keine Extras und keine Knöpfe für
Timer, Spiel und Nacht. `night` dimmt von 22 bis 7 Uhr.

## On-Air-Signal

Ein roter Rahmen mit „ON AIR“ oder „REC“. Du schaltest ihn unter **Anzeigen → On-Air-Signal** oder per
`POST /api/v1/clock/signal` mit einem Schlüssel, der nur das Recht `clock` hat. Nur Bildschirme mit `signal=1` zeigen es, mit
bis zu 1 s Verzögerung. Es ist kein Tally. Nach einem Neustart des Servers ist das Signal aus.

## Meine Server auf dem Wandmonitor

`/clock?servers=1` zeigt unter der Uhr jeden Server aus [Meine Server](api.md#status-für-meine-server) mit Zustand und
Abweichung. Den Knopf **Vollbild** findest du dort auf der Karte **Alle Server**. Mit `?servers=1&kiosk=1` fehlen Leiste und Mauszeiger.

- Der Browser muss angemeldet sein. Ist die Uhr ohne Anmeldung an, öffne nach jedem Start des Browsers zuerst das Dashboard. Die Uhr [ohne Anmeldung](#ohne-anmeldung) zeigt nie Namen, Anzahl oder Zustand deiner Server.
- Die Anzeige fragt alle 10 s. Kommt 30 s keine Antwort, steht überall „unbekannt“.
- In Kachel und Streifen fehlt sie, dort ist kein Platz.

## Extras

- **Mondphase, Nerd-Zeile, Fortschrittsbalken** schaltest du mit `?show=moon,nerd,progress` ein. Die Nerd-Zeile nennt Unixzeit,
  TAI, GPS-Woche und MJD. `?bars=day,week,month,year,timer` wählt die Balken.
- **Spiel „Tippe auf :00“:** Tippe genau auf der vollen Sekunde. Der Bestwert bleibt in deinem Browser.
- **Zeitzeichen** wie im Radio, zur vollen Stunde oder jede Minute. Es ist keine Referenz: Browser und Lautsprecher verzögern
  den Ton, Bluetooth oft um über 100 ms.
- **Ostereier:** um 13:37, zu Neujahr mit Konfetti und mit dem Konami-Code. `?eggs=0` schaltet sie ab.

`?fun=0` schaltet alle Extras ab, auch Timer, Nacht und Spiel. Ebenso fehlen sie im Kiosk, mit `?lock=1`, in der Kachel und in
OBS. Im Layout Streifen steht nur die Zeit. Eine **angekündigte Schaltsekunde** zeigt die Uhr trotzdem an, außer in Kachel,
Streifen, Banner und OBS.

## Ohne Anmeldung

Mit `CLOCK_PUBLIC=true` (**Anzeigen → Uhr ohne Anmeldung**) brauchen `/clock` und `/api/v1/time` kein Passwort und
antworten über jeden Namen.

Sichtbar sind dann Uhrzeit, Zustand, Genauigkeit, Art der Quelle, PTP, Freilauf, Zeitzone des Servers, On-Air-Signal, eine
angekündigte Schaltsekunde sowie Titel und Anzeigewerte der Profile. **Nicht** sichtbar sind Namen, Adressen,
Einstellungen und deine anderen Server.

**Nicht einschalten, wenn das Dashboard aus dem Internet erreichbar ist.**

Für eigene Programme liefert `/api/v1/time` auch `ptp_state`: `off`, `down`, `master`, `locked`, `acquiring`, `passive`,
`fault` oder `unknown`.
