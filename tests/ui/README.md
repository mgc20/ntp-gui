# UI-Rundgang (Playwright)

Werkzeug für Änderungen an der Oberfläche, **kein Teil der Unit-Testsuite**: `python3 -m unittest discover -s tests`
findet hier nichts (kein `test*.py`, kein Paket) und braucht weder Node noch Playwright. Eine Auswahl läuft in der
CI im Job „Oberfläche (Rundgang)“ (siehe [In der CI](#in-der-ci)).

Der Rundgang öffnet jede Route bei 1440 und 390 px, hell und dunkel, und meldet:

- Konsolen- und Seitenfehler sowie Verstöße gegen die Content-Security-Policy,
- verbotene Zahlmuster („1,000 ms“, Punkt als Dezimalzeichen vor s/ms, „12.345 ppb“),
- waagerechte Überbreite,
- ⓘ-Knöpfe, deren 24-px-Tippfläche nicht greift, und Bedienelemente, deren Rand ein ⓘ daneben
  überdeckt (`elementFromPoint` an den Innenrändern jedes Knopfs, Links und Eingabefelds),
- in den Einstellungen: sechs Reiter (je adressierbar per `?s=…`), Höhe jedes Reiters bei 1440 px unter
  2500 px ohne aufgeklappte Erweitert-Bereiche, Suche (`/` fokussiert sie, Treffer springen in den Reiter),
  „nur Geänderte“, Speicherleiste (bei 390 px über der unteren Leiste), Vorschau-Dialog mit Diff (kein loser
  Text, Diff rollt in seinem Kasten statt den Dialog zu verbreitern), die Nachfrage beim Verlassen mit
  ungespeicherten Änderungen, Tastaturfokus nach „Verwerfen“ und „zurücksetzen“, alte Sprungziele
  (`?s=dns`, `?s=api`) auch beim wiederholten Sprung und der Schalter „Nächtliche Sicherung“ im Reiter „Sichern“.

- zuerst der Willkommens-Assistent: Der Testaufbau startet mit leerem Datenverzeichnis (Erststart). Bei 390 und
  1440 px öffnet die Startseite den Assistenten von selbst; alle fünf Schritte per „Weiter“ (Tastatur), je Schritt
  Fokus auf der Überschrift, genau ein `aria-current="step"`, keine Überbreite, keine Tippfläche unter 24 px. Bei
  390 px danach „Später“ – Einstellungen und `setup_done` unverändert, kein zweites automatisches Öffnen; bei
  1440 px eine NTS-Vorlage per Tastatur mit Vorschau (Diff) und „Verwerfen“ (Fokus darf dabei nie auf `<body>`
  fallen), dann „Fertig“ – danach die Checkliste auf der Übersicht, die sich per Tastatur schließen lässt (Fokus
  danach auf dem Hauptinhalt). Einzeln stehende Links zählen bei der 24-px-Prüfung mit; im Schritt Clients wird
  keine Loopback-Adresse zum Kopieren angeboten. In `TOUR_WORDS_ONLY`/`TOUR_PAGES_ONLY` wird der Assistent nur per API abgeschlossen.
- die Hilfe (`helpChecks`, einzeln mit `TOUR_HELP_ONLY=1`) bei 390 und 1440 px: Inhaltsverzeichnis mit allen Themen,
  Unterseite per Klick, nächstes Thema, „Zurück“ und „Vor“ im Browser (Adresse und Ansicht), tiefer Link
  `#/hilfe/gps/pps` (auch nach einem Seitenwechsel erneut und per Zurück/Vor) und alter Link `#/hilfe?t=dhcp42`
  (Eintrag hervorgehoben und im Bild), Eintrag unter fremdem Thema (führt auf sein Thema), unbekannter Eintrag
  (Thema mit Hinweis), kaputte Kodierung und unbekanntes Thema (Inhaltsverzeichnis mit Hinweis),
  Suche über alle Themen mit Sprung auf den Treffer (Suche danach leer), „Mehr in der Hilfe“ aus einem ⓘ, Verweis
  unter `#/uhr/ptp`, keine Überbreite, Tippflächen der neuen Links ≥ 24 px,
- auf der Clients-Seite: bei 390 px Karten statt Tabelle ohne Überbreite, bei 1440 px die Tabelle, Name direkt in
  der Liste (✎ öffnet das Feld, Esc bricht ab, Enter speichert; der Name wird danach wieder entfernt). Die Geräte sind
  erfunden: `geraetedaten.js` beantwortet `/api/clients/devices` aus `devices_beispiel.json`,
- die Uhr-Werkstatt `/clock` (1.6, T6): jedes Design (digital, Bahnhofsuhr, Nixie, Klappzahlen, Wortuhr) mit fester
  Serverzeit (Browseruhr per `page.clock` 5 min daneben, `/api/v1/time` erfunden) zeigt bei 390 und 1440 px, normal und
  im Rotlicht-Modus, die richtige Uhrzeit (DOM: Ziffern, Wortuhr-Satz, Zeigerwinkel und Phase des Sekundenzeigers) samt
  Schaltsekunden-Banner am 30.6.; dazu Kiosk, E-Ink mit zweiter Zeitzone und unzulässige Parameter ohne Überbreite.
  Die Playwright-Uhr ist dabei angehalten (`install` + `pauseAt`, vorgerückt nur per `runFor`), weil die Anzeige seit
  der monotonen Zeitbasis mit `performance.now()` weiterläuft; der Mock antwortet mit der passenden Serverzeit,
- die Studiouhr A1 (`clockStudioChecks`) auf neun Flächen (360×640, 390×844, 768×1024, 1920×1080, 3840×2160,
  3840×1080, 1920×200, 480×270, 1080×1920) je in den Zuständen `ok`, `free`, `degraded` und `none`: `data-sync`,
  Zustand als Text mit Symbol, Uhrzeit, graue Sekunden, kein Ziffernumbruch, keine Überbreite; dazu ein Sprung der
  Geräteuhr um ±1 h (Anzeige unverändert), eine Taktlücke wie nach dem Standby (Neumessung) und `?lead=`,
- der Countdown der Studiouhr A5 (`clockCountdownChecks`, einzeln mit `TOUR_COUNTDOWN_ONLY=1`) auf denselben neun
  Flächen: Countdown unter der Uhr (gelb mit Symbol und Text), als Hauptanzeige in den letzten 10 s (fett rot) und
  Überzeit – gerechnet nach der gemockten Serverzeit samt Zeitzone des Servers, im Bild und ohne Umbruch; dazu
  `after=stop`, abweichende Zone des Servers, E-Ink, Timer (Leertaste, R), Stoppuhr mit Zehnteln (T), die Tasten D, L,
  U, +, ?, A, `lock=1` und die Ansage beim Unterschreiten von 1 min,
- die Spielereien der Studiouhr C1 (`clockTimerChecks`, einzeln mit `TOUR_TIMER_ONLY=1`): eine Eieruhr läuft auf den
  neun Flächen und fest als Streifen bzw. Kachel ab („Zeit ist um!“ als Text mit Rahmen, Überzeit, im Bild, ohne Umbruch
  und Scrollbalken), Merken bei gesperrtem Speicher (ehrliche Meldung), Timer und Nacht auf Handys im Querformat (Touch; bei 640×360, 740×360 und 844×390 bleibt die Leiste einzeilig
  wie in 1.9 und die Ziffern mindestens 20 % der Fensterhöhe), das Überlaufmenü „⋯“ (1.15) bei 640×100 und 240×135
  (festes Layout `normal`, in der Automatik wären es Streifen ohne Leiste), 600×320 und 1440×900: Leiste ohne Umbruch,
  „⋯“ nur in flachen Fenstern, Menü mit genau den ausgeblendeten Modi im Bild, Enter/Pfeil ab/Esc, `aria-expanded`,
  Fokus zurück auf „⋯“, Timer über das Menü, das Panel „Timer“ bei
  390 und 1440 px (Schnellwahl, „+1 min“, eigene Dauer, Pomodoro, eigener Countdown merken und entfernen, Tippflächen
  ≥ 24 px), der Phasenwechsel des Pomodoro, der Nachtmodus nach Uhrzeit und per Taste N, keine Knöpfe in den
  Voreinstellungen `studio`, `tile`, `banner`, mit `kiosk=1`, `lock=1`, `fun=0` und in OBS (`window.obsstudio`), dort
  auch kein N in der Kürzel-Übersicht, dazu
  ein Lauf in Echtzeit ohne Long Tasks und ohne Bildschleife,
- Binäruhr und Zusätze der Studiouhr C2 (`clockExtrasChecks`, einzeln mit `TOUR_EXTRAS_ONLY=1`): `?design=binary` (BCD
  und `bin=plain`) zeigt auf den neun Flächen die gemockte Serverzeit als Lämpchen; `?show=moon,nerd,progress` auf den
  neun Flächen im Bild (in Kachel, Streifen und auf Bühnen unter 360 px Höhe außer im Banner nie), Nerd-Zeile mit TAI und
  GPS aus `tai_utc` des Mocks bzw. „–“ ohne den Wert, Balken für Tag, Jahr und Eieruhr, Klick auf den Mond (Südhalbkugel,
  nur localStorage); im Banner 3840×1080 mit allen Zusätzen mindestens 24 px Abstand von Zeit und Zusätzen zum Rand;
  keine Zusätze in `studio`, `tile`, `banner`, mit `fun=0` und ohne `show`; im Ruhebetrieb keine
  Long Tasks und keine Bildschleife,
- Spiel, Zeitzeichen und Ostereier der Studiouhr C3 (`clockFunChecks`, einzeln mit `TOUR_FUN_ONLY=1`): Osterei 13:37 auf
  den neun Flächen (im Bild; in Kachel, Streifen und Fenstern bis 320 px Höhe nie, Streifen auch fest per
  `?layout=strip` und per Taste L bei 1920×1080), Design `tc` mit Zone des Servers (Ei zu deren 13:37 bei Gerät in
  UTC), Neujahr mit CSS-Konfetti (bei
  „weniger Bewegung“ nur Text), Konami-Code (Konfetti, Binäruhr nicht gemerkt, das abschließende A sagt nichts an); nie
  ein Ei oder Konfetti mit `eggs=0`, `fun=0`, in `studio`, `tile`, `banner`, mit `kiosk=1` (auch `p=nerd&kiosk=1`),
  `lock=1` und in OBS, auch nicht, wenn der Profil-Abruf ausfällt (`studio`, `tile`, `banner` und ein eigenes Profil
  mit 503: auch keine Knöpfe Timer, Spiel, Nacht), und nicht über dem Prüfbild `?test=sync` (13:37 und Neujahr); eine
  angekündigte Schaltsekunde (1.15) dagegen steht auch mit `fun=0`, `eggs=0`, `studio`, `kiosk=1` und `lock=1` da, nur
  nicht in `tile` und `banner`; Panel „Spiel“ bei 390, 768 und 1920 px (Tipp mit Maus und Enter, Ergebnis, Messgenauigkeit,
  Bestwert im localStorage, Tippflächen ≥ 24 px, gesperrter Speicher ehrlich; langer Druck von 700 ms mit Maus und
  Finger ergibt genau eine Wertung, ein Klick ohne Zeiger wie vom Screenreader genau eine), Zeitzeichen-Knöpfe im Panel
  Ton; dazu ein
  Lauf in Echtzeit ohne Long Tasks und ohne Bildschleife, Konfetti danach wieder weg,
- die „Heute“-Zeitleiste der Übersicht mit einem erfundenen Tag (Freilauf 03:00–04:30, drei Ereignisse) bei 390 und
  1440 px: genau drei Marker an der richtigen Stelle, Freilauf-Abschnitt im Band, Marker im Diagramm, Tagesbericht-Satz,
  Tippflächen ≥ 24 px; per Tastatur Band → Pos1 → Enter öffnet „So sah es um … aus“ (ohne Satellitenwinkel), Esc gibt den
  Fokus ans Band zurück, Tab erreicht den ersten Marker, Enter öffnet den Dialog; der Filter blendet eine Art aus,
- das Statusband der Übersicht (1.6.1) mit erfundenen Hinweisen (2 Warnungen, 3 Infos, 1 Erfolg) bei 390, 1440,
  2000 und 2560 px, hell und dunkel: Kennzahl-Kacheln < 220 px, Sparkline direkt unter der Notiz, keine leere Fläche > 150 px,
  keine Überbreite, je Hinweis höchstens eine sichtbare Textzeile, „3 Informationen · 1 in Ordnung“;
  ausgeklappte Infos als kompakte Zeilen wie die Warnungen (nicht höher), Aktionen höchstens 850 px hinter dem
  Textende (so viel wie bei 1440 px); dazu die Uhrqualität bei 2000 px ohne gestreckte Karte (≤ 80 px leer unter Vollbild-Uhr/Schaltsekunden),
- der ehrliche Zustand (1.13, `honestChecks`, einzeln mit `TOUR_HONEST_ONLY=1`) bei 390 und 1440 px: Die
  unerreichbare Quelle des erfundenen chronyc (203.0.113.9) zeigt bei Offset und Unsicherheit „–“, im Diagramm
  „Offset je Quelle“ endet ihre Linie mit dem Ausfall (erfundener Verlauf, ab der Hälfte „?“ mit Offset 0), ihre
  Endbeschriftung ist als veraltet markiert („bis hh:mm“) und der Tooltip nennt sie danach mit „–“; die
  Statuspille zeigt mit zwei erfundenen Warnungen kurz „2 Hinweise“ und lang „Synchron · 2 Hinweise“ (kein Stratum
  im Text, aria-label mit Hinweiszahl, bei beiden Breiten gleich); die Freilauf-Vorprüfung mit Zeitüberschreitung
  bei laufendem chronyd sagt nicht „chronyd antwortet nicht“. Mit `TOUR_SHOTS` Fotos von Zeitquellen,
  Uhrqualität und Kopfzeile,
- mehr Kontrast und Kontrastmodus (1.13, `contrastChecks`, einzeln mit `TOUR_CONTRAST_ONLY=1`, in der CI Variante
  `kontrast`) bei 390 und 1440 px, je mit emuliertem `prefers-contrast: more` (hell und dunkel) und mit
  `forced-colors: active`: acht Routen ohne Überbreite, Bedienelemente mit mindestens 24 px Tippfläche (ⓘ über
  `infoHitCheck`), unter „mehr Kontrast“ jede sichtbare Schrift mindestens 7:1 auf ihrer tatsächlichen Fläche
  (ausgenommen gesperrte Bedienelemente und Text auf Mustern). Auf der Übersicht ein erfundenes Band mit allen
  Zuständen: im Band und in der Legende synchron flach, Warnung, Fehler und Freilauf mit drei verschiedenen Mustern;
  in Graustufen (Filter am `body`, Bildpunkte der Abschnitte ausgewertet) ist synchron flach und jedes Muster von den
  anderen unterscheidbar, „keine Daten“ bleibt gestreift (auch im Kontrastmodus); der Tooltip zeigt Muster und
  Zustand als Wort und liegt an 51 Stellen des Bands ganz im Bildschirm, ohne Überbreite. Die Zustandschips
  (`stateBadge`, `contrastChips`) werden in Graustufen bei Bildschirmauflösung ausgewertet: synchron flach, die drei
  Muster paarweise unterscheidbar. Mit `TOUR_SHOTS` Fotos der Übersicht je Modus, das Graustufenbild der Zeitleiste
  (`kontrast-zeitleiste-grau-<modus>-<breite>.png`) und der Chips (`kontrast-chips-grau-<modus>-<breite>.png`),
- der Zustand im Browser-Tab (1.13, `tabStateChecks`, einzeln mit `TOUR_TABSTATE_ONLY=1`, in der CI in der Variante
  `seiten`) mit einem eigenen Testserver auf dem Port des Rundgangs + 1 (oder `TOUR_TABSTATE_PORT`), dessen
  erfundenes chronyc der Rundgang per Datei umschaltet: Die Zustände ok, warn, crit und „keine Verbindung“
  (Server gestoppt) ergeben vier verschiedene `href` von `link[rel=icon]` (data:-SVG) und den passenden Titel
  („(1) Übersicht · …“, „⚠ Keine Verbindung · …“, frühestens nach der Entprellfrist); eine einzelne gescheiterte
  Statusabfrage (Server kurz weg) ändert nichts; keine CSP-Verletzung; mit dem Schalter in Einstellungen →
  Dashboard aus bleiben das statische Symbol und der Titel ohne Zahl, auch nach dem Neuladen; ein verborgener Tab,
  dessen Schalter ein anderer Tab einschaltet, zeigt nicht den Zustand von vor dem Verbergen, sondern fragt sofort
  ab (Ausschalten: wieder statisch); `/clock` zeigt
  dieselbe Ampel nach ihrem Band, ohne Zahl im Titel. Mit `TOUR_SHOTS` eine nachgebaute Tab-Leiste mit den vier
  Zuständen (Headless-Chromium hat keine echte) und der Schalter bei 390 und 1440 px,
- die sichtbare Wortzahl je Seite (`words` in der Ausgabe: innerText des Inhalts bei 1440 px, hell, ohne
  geschlossene ⓘ-Popover und zugeklappte `<details>`).

## Dateien

- `fake_chronyc.py` – erfundenes `chronyc` mit leicht schwankenden Werten, nur Beispieladressen aus
  RFC 5737 (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24). `NTPGUI_FAKE_CHRONYC_STATE=<Datei>` schaltet den
  Zustand um: `ok` (alle Quellen erreichbar), `sync` (noch nicht synchron), `crit` (chronyd antwortet nicht),
  `warn` bzw. ohne Datei wie bisher (eine unerreichbare Quelle).
- `tour.js` – der Rundgang (Node, Playwright).
- `rundgang.sh` – startet den Server mit dem erfundenen `chronyc` in einem Temp-Verzeichnis auf
  127.0.0.1, führt `tour.js` aus und beendet den Server wieder. `TOUR_REQUIRE_PLAYWRIGHT=1` macht fehlendes
  Playwright zum Fehler (Rückgabecode 3), `TOUR_SERVER_LOG=<Datei>` hebt das Serverprotokoll auf.
- `umzug.sh`, `umzug.js`, `seed_umzug.py` – der ganze Umzug über echte Dashboards: ein altes Gerät, vier frische neue, je Breite
  und Thema eines. Nur den root-Teil der NTS-Stelle spielt `seed_umzug.py` nach.
- `ci.sh` – die Auswahl der CI: mehrere Varianten nacheinander, je mit eigenem Server.

## In der CI

Der Job `ui` in `.github/workflows/ci.yml` installiert Playwright in fester Version (`PLAYWRIGHT_VERSION`)
per `npm ci --ignore-scripts` aus `tests/ui/package.json` und `tests/ui/package-lock.json` (Versionen und
Prüfsummen festgelegt; beim Anheben beide Dateien mit `npm install --package-lock-only --ignore-scripts` in
`tests/ui` neu erzeugen), dazu Chromium (Headless-Shell) mit seinen Systempaketen und `linuxptp`. Danach:

1. die Unittests, die Node mit Playwright oder `ptp4l` brauchen (`test_darstellung_browser`,
   `test_live_eingaben`, `test_zwei_fenster`, `test_ptp_gm`) mit `NTPGUI_WERKZEUGE_PFLICHT=1`: Fehlt ein Werkzeug, scheitern sie,
   statt übersprungen zu werden;
2. `tests/ui/ci.sh` mit den Varianten `routen` (`TOUR_ROUTES_ONLY=1`: Assistent, Navigation, Einstellungen,
   Clients und alle Routen in beiden Themen und Breiten), `seiten`, `zeitleiste`, `kontrast`, `statusband`, `hilfe`,
   `korrekturen` (`TOUR_FIXES_ONLY=1`), `uhr` (`TOUR_CLOCK_BASIC_ONLY=1`: jedes Design mit fester Serverzeit,
   Rotlicht, Kiosk, E-Ink und unzulässige Parameter), `geraete` (eigener Rundgang `geraete.sh`, gut 3 min), `autopilot` (`autopilot.sh`),
   `ntszertifikat` (`ntszertifikat.sh`), `netgps` (`netgps.sh`, gut 4 min) und `umzug` (`umzug.sh`, belegt fünf Ports ab dem angegebenen). Jede Variante hat eine Höchstdauer (`TOUR_CI_LIMIT`,
   Standard 900 s): Danach endet sie mit Rückgabecode 124, ihr Testserver wird beendet und die nächste
   Variante startet. Die Schritte haben eigene Zeitgrenzen, der Job eine größere als ihre Summe. Der
   vollständige Rundgang dauert lokal etwa eine halbe Stunde.

Die Studiouhr-Prüfungen mit Läufen in Echtzeit (Long Tasks, Bildschleife) und die großen Flächenmatrizen
(der Rest von `TOUR_CLOCK_ONLY`, `TOUR_LAYOUT_ONLY`, `TOUR_COUNTDOWN_ONLY`, `TOUR_TIMER_ONLY`, `TOUR_EXTRAS_ONLY`, `TOUR_FUN_ONLY`, `TOUR_TC_ONLY`,
`TOUR_WORLD_ONLY`, `TOUR_STATUS_ONLY`, `TOUR_SIGNAL_ONLY`, `TOUR_LINK_ONLY`) laufen weiter nur lokal: Sie dauern
lange und hängen von der Rechenleistung des Runners ab.

Bei einem Fehlschlag oder Abbruch lädt der Job den Ausgabeordner als Artefakt `rundgang-befund` hoch (7 Tage): die
JSON-Ausgabe je Variante, Fehlerausgabe und Serverprotokoll, dazu Bildschirmfotos der Varianten `routen`,
`kontrast`, `statusband`, `hilfe`, `geraete`, `autopilot`, `ntszertifikat`, `netgps` und `umzug` (die übrigen Varianten machen keine Fotos). Alles stammt aus dem Testaufbau mit erfundenen
Werten und Beispieladressen.

Lokal mit denselben Parametern:

```sh
tests/ui/ci.sh 18300 /tmp/rundgang                    # alle Varianten der CI
TOUR_CI_VARIANTS="hilfe seiten" tests/ui/ci.sh 18301  # nur einzelne
```

Messungen, die nur auf echter Hardware gehen, stehen in [docs/messblatt-pi.md](../../docs/messblatt-pi.md).

## Starten

Voraussetzung: Node mit Playwright und Chromium (`npm install -g playwright@1.63.0 && npx playwright install chromium`;
dieselbe Version wie `PLAYWRIGHT_VERSION` in der CI).
Fehlt Playwright, beendet sich `rundgang.sh` ohne Fehler mit einem Hinweis.

```sh
tests/ui/rundgang.sh            # Port 18300 (der Containertest belegt 18080–18188)
tests/ui/rundgang.sh 18301      # anderer Port
TOUR_SHOTS=/tmp/fotos tests/ui/rundgang.sh   # zusätzlich Bildschirmfotos (helles Thema)
TOUR_NAV_ONLY=1 tests/ui/rundgang.sh          # nur die Navigationsprüfungen (Reiter, untere Leiste, „Mehr“, Speicherleiste)
TOUR_ROUTES_ONLY=1 tests/ui/rundgang.sh       # Assistent, Navigation, Einstellungen, Clients und alle Routen (CI-Variante „routen“)
TOUR_CLOCK_BASIC_ONLY=1 tests/ui/rundgang.sh  # nur die Designs der Uhr-Werkstatt, Kiosk, E-Ink, Allowlist (CI-Variante „uhr“)
TOUR_FIXES_ONLY=1 tests/ui/rundgang.sh        # nur die Korrekturen aus 1.9 (Umbruch und Tab-Fokus bei 390 px, kv-Zeilen bei 2000/2560 px)
TOUR_WORDS_ONLY=1 tests/ui/rundgang.sh        # nur die Wortzahl je Seite messen
TOUR_PAGES_ONLY=1 tests/ui/rundgang.sh        # nur Clients mit Messwert, Rohdaten der Ereignisse, ehrlicher Zustand und Zustand im Tab
TOUR_HONEST_ONLY=1 tests/ui/rundgang.sh       # nur ehrlicher Zustand: Quelle ohne Messung, Statuspille, Freilauf-Grund
TOUR_TABSTATE_ONLY=1 tests/ui/rundgang.sh     # nur Zustand im Browser-Tab: Favicon-Ampel, Titelzähler, Entprellung, Schalter, /clock
TOUR_TIMER_ONLY=1 tests/ui/rundgang.sh        # nur Studiouhr C1: Eieruhr, Pomodoro, eigene Countdowns, Nachtmodus, keine Knöpfe in Studio/Kachel/Kiosk/OBS
TOUR_EXTRAS_ONLY=1 tests/ui/rundgang.sh       # nur Studiouhr C2: Binäruhr, Mondphase, Nerd-Zeile, Fortschrittsbalken
TOUR_FUN_ONLY=1 tests/ui/rundgang.sh          # nur Studiouhr C3: Spiel „Tippe auf :00“, Zeitzeichen, Ostereier, Konfetti
TOUR_CLOCK_ONLY=1 tests/ui/rundgang.sh        # nur die Uhr-Werkstatt /clock (Designs, Kiosk, E-Ink, Ruhe zwischen den Minuten, Leiste bei offenem Panel)
TOUR_CONTRAST_ONLY=1 tests/ui/rundgang.sh     # nur mehr Kontrast und Kontrastmodus: Überbreite, Tippflächen, 7:1, Muster in Graustufen
TOUR_TIMELINE_ONLY=1 tests/ui/rundgang.sh     # nur „Heute“-Zeitleiste: Band, Marker, Tagesbericht, Tastatur (erfundener Tag)
TOUR_HERO_ONLY=1 tests/ui/rundgang.sh         # nur das Statusband der Übersicht (TOUR_HERO_SHOTS=<Ordner> für Fotos)
```

Läuft der Server schon (z. B. mit `NTPGUI_CHRONYC=tests/ui/fake_chronyc.py`), genügt:

```sh
node tests/ui/tour.js http://127.0.0.1:18300
```

Ausgabe ist JSON: `problems` listet die Routen mit Befund (leer = alles in Ordnung), `summary` eine
Zeile je Route. Rückgabecode 0 ohne Befund, 1 mit Befund, 2 bei einem Fehler im Rundgang selbst.

## Meine Server (verbund.sh)

`tests/ui/verbund.sh [Port A] [Port B] [Port der bösartigen Gegenstelle] [NTP-Port] [Port C]` (Standard 19800 bis 19804) startet zwei
Testserver mit erfundenem chronyc und `OUTBOUND_TARGETS=loopback`, legt auf beiden einen Schlüssel mit Recht `summary`
an und trägt sie gegenseitig unter **Meine Server** ein. `verbund.js` stellt dazu eine bösartige Gegenstelle
bereit (1 MB Antwort, HTML im Titel, falsches Schema) und prüft bei 390 und 1440 px: Kacheln mit Urteil binnen 60 s,
`169.254.169.254` und Link-local beim Speichern mit Klartextfehler abgelehnt, „Gegenstelle liefert ungültige Daten“,
Titel nur als Text (kein eingefügtes Element, kein Skript), Leerzustand mit Link auf „Schlüssel mit Recht summary
anlegen“, keine Konsolenfehler, CSP-Verletzungen oder Überbreite, kein Schlüssel in `/api/peers` und
`/api/settings`. Dazu „Alle Server“ mit echten Antworten, die Zeile in der Übersicht und die Vorwahl im Konfigurator. Mit drei
gestellten Servern bei 390 und 1440 px, hell und dunkel: Skizze, Skala, Sätze zum Ausfall und „Gemeinsame Zeit“ mit Vorschau,
Übernehmen und „Rückgängig“ nur per Tastatur. `verbund.bewegung.js` zählt jede Animation der Seite: genau eine je neuer
Messung und Server, keine beim ersten Laden, mit gleichen Daten, bei „weniger Bewegung“ und im verborgenen Tab; dort laufen
auch Abfrage und Zeitgeber nicht. Dazu das Vollbild `/clock?servers=1` in hell, dunkel, schmal und Englisch und die offene Uhr
eines dritten Servers mit Passwort. `TOUR_MOTION_ONLY=1` führt nur diesen Teil aus. `verbund.vergleich.js` vergleicht die
Einstellungen beider Server, übernimmt einen Wert, nimmt ihn zurück und prüft die Rückfrage ohne bereiten anderen Server und den
Schalter „NTS prüfen“ (allein mit `TOUR_COMPARE_ONLY=1`). `TOUR_SHOTS=<Ordner>` legt die Bildschirmfotos ab.

## Varianten von 1.16: hell und dunkel (dunkel.js)

Die Varianten `konfigurator`, `ausgabe`, `mail` und `abholen` laufen je bei 390 und 1440 px im hellen und im dunklen
Thema (`colorScheme` und gemerktes Thema); `geraete` prüft Dialog und Detailseite ebenso, dazu 820 px. Im Dunkelmodus meldet `dunkel.js` sichtbare Flächen mit hellem Hintergrund als Befund. Bildschirmfotos
der dunklen Durchläufe tragen die Endung `_dunkel`. Der vollständige Rundgang (`rundgang.sh`) besucht
`#/clients/einrichten` zudem in den Routen, bei mehr Kontrast und im Kontrastmodus und zählt dort die Wörter.

## Gerät verwalten (geraete.sh)

`tests/ui/geraete.sh [Port] [NTP-Port]` (Standard 20300 20301) startet einen Testserver mit erfundenem chronyc und
`OUTBOUND_TARGETS=loopback` sowie einen Test-NTP-Server (+3 ms, Referenz-ID 192.168.1.10, über
`NTPGUI_DEVICE_NTP_PORT`). `geraete.js` prüft in zwei Teilen (`TOUR_PART=1` oder `2` führt nur einen aus):

1. Dialog und Detailseite mit den Antworten aus `devices_beispiel.json` bei 390, 820 und 1440 px, hell und dunkel: Speichern
   nur der Änderung, abgelehnte Adresse am Feld, Verbinden, Trennen, Entfernen und Tastatur.
2. Die regelmäßige Prüfung mit dem echten Server: `169.254.169.254` und eine öffentliche Adresse abgelehnt, Zeilen für chrony,
   nach der zweiten Prüfung genau ein Ereignis „Eigenes Gerät d3 nicht erreichbar“ (`TOUR_EVENT_WAIT=0` überspringt das
   Warten von gut einer Minute), `/metrics` nur mit Kürzeln.

`TOUR_SHOTS=<Ordner>` legt die Bildschirmfotos ab.

## Zertifikat für NTS (ntszertifikat.sh)

`tests/ui/ntszertifikat.sh [Port]` (Standard 20410) öffnet **Einstellungen → Quellen → NTS** bei 390 und 1280 px, hell und dunkel.
`/api/nts/*` beantwortet `ntszertifikat.js` mit festen Antworten: jede Quelle, jeder Zustand, jeder Grund, http und https, Suche leer,
voll und gekürzt, schreibgeschützt und ohne Verwaltungsrecht. Dazu Anfragen und Rückfragen aller Knöpfe, Tastatur, Namen der Knöpfe
und die Hinweise im Konfigurator. `TOUR_SHOTS=<Ordner>` legt die Bildschirmfotos ab.

## Client-Konfigurator (konfigurator.sh)

`tests/ui/konfigurator.sh [Port]` (Standard 20310) startet einen Testserver mit erfundenem chronyc (Clients
192.0.2.10 und 192.0.2.20). `konfigurator.js` öffnet **Geräte → Gerät einrichten** (`#/clients/einrichten`),
prüft, dass „Dieser Server“ mit der gespeicherten „Adresse dieses Servers“ vorausgefüllt und angehakt ist
und nicht breiter als die übrigen Felder wird, füllt Server, Poll-Intervall und Notfall-Quelle, prüft je Format die Prüfzeile, lädt die `.reg`-Datei herunter
(Kopfzeile, CRLF), prüft die Ablehnung eingeschleuster Zeichen, die passive Erkennung „fragt diesen Server“, dass
NTS ohne aktiven NTS-Server nicht angeboten wird, und dass es bei 390 und 1440 px keine Konsolenfehler oder
Überbreite gibt. `TOUR_SHOTS=<Ordner>` legt die Bildschirmfotos ab.

## Autopilot (autopilot.sh)

`tests/ui/autopilot.sh [Port]` (Standard 20360) zeigt **Autopilot** in sechs Zuständen (leer, Vorschlag, geplant, wartet,
schreibgeschützt, Quelle aus der Umgebung), je mit eigenem Testserver und Daten aus `seed_autopilot.py`, bei 390 und 1280 px, hell
und dunkel. Danach klickt er: ablehnen, Stufe wechseln, rückgängig. `TOUR_SHOTS=<Ordner>` legt Bilder ab.

## GPS im Netz (netgps.sh)

`tests/ui/netgps.sh [Port]` (Standard 20380) startet einen Testserver mit `OUTBOUND_TARGETS=loopback` und daneben `tests/fake_ntp.py` als
GPS-Gerät. `netgps.js` geht auf der GPS-Seite die drei Schritte durch, lässt das Gerät mitzählen, nimmt es zurück und entfernt es. Danach
zeigt er alle Zustände (`NTPGUI_FAKE_CHRONYC_NETGPS`, siehe `fake_chronyc.py`) und die Karte im Schreibschutz, bei 390 und 1280 px, hell
und dunkel. In jedem Schritt darf nur ein Knopf hervorgehoben sein. `TOUR_SHOTS=<Ordner>` legt Bilder ab.

## E-Mail-Kanal (mail.sh)

`tests/ui/mail.sh [Port]` (Standard 20340) startet einen Testserver mit `OUTBOUND_TARGETS=loopback` und daneben den
kleinen Test-SMTP-Server aus `tests/_smtp_server.py` (nur 127.0.0.1). `mail.js` legt auf **Meldungen**
einen Kanal der Art „E-Mail“ an, prüft die Felder (Tageszusammenfassung standardmäßig aus),
die Ablehnung „unverschlüsselt an eine öffentliche Adresse“, schickt die Testnachricht und prüft, dass sie mit
dem Betreff „[ntp-gui] Test: …“ ankommt – ohne Konsolenfehler oder Überbreite bei 390 und 1440 px.
`TOUR_SHOTS=<Ordner>` legt die Bildschirmfotos des Kanal-Dialogs ab.

## Kurze Wege (wege.sh)

`tests/ui/wege.sh [Port]` (Standard 20440, belegt auch den Port darüber) startet einen Testserver mit Pool-Mitgliedern und
einen mit Leserechten. `wege.js` prüft den Sprung zu einem Feld (`?f=`, auch mit unbekannten und bösartigen Werten), die Wege
von einer Quelle zu ihrem Eintrag, das Anlegen eines ntfy-Kanals gegen einen eigenen Empfänger auf 127.0.0.1 (genau eine
Testnachricht, „Nur anlegen“ sendet nichts), die Geräteliste mit erfundenen Geräten (`geraetedaten.js`: zehn Namen der Reihe
nach mit Enter, Fehler am Feld, Fokus über den Seitentakt, „Stand von …“ bei Ausfall, Auswahl nur lange stiller Geräte, Stummschalten) und mit Finger bei 390 und 820 px alle Tippflächen (mindestens 40 px, keine
Überlappung). `TOUR_SHOTS=<Ordner>` legt Bildschirmfotos ab.

## Lebenszeichen empfangen (lebenszeichen.sh)

`tests/ui/lebenszeichen.sh [Port]` (Standard 20345) startet einen Testserver. `lebenszeichen.js` legt auf **Meldungen**
einen Eintrag an, prüft die Ablehnung ungültiger Werte, ruft die einmal gezeigte Adresse auf
(„gut“, mit `/fail` „meldet Fehler“), bearbeitet, erneuert und löscht den Eintrag und prüft, dass alte Adressen nicht
mehr gelten. Dazu Fokus, Überbreite, Dunkelmodus und Konsole bei 390 und 1440 px. `TOUR_SHOTS=<Ordner>` legt die
Bildschirmfotos ab.

## Sicherung abholen lassen (abholen.sh)

`tests/ui/abholen.sh [Port]` (Standard 20350) startet einen Testserver mit erfundenem chronyc. `abholen.js` öffnet
`#/system/einstellungen?s=zugang&scope=check` (Vorwahl und Erklärung „nur Prüf-Endpunkt“) und
`#/system/einstellungen?s=zugang&scope=backup`, prüft die Vorwahl „nur Sicherung abholen“ und die Erklärung darunter
(Download und Liste, nur über HTTPS oder im eigenen Netz, keine Passwörter in der Sicherung), legt den Schlüssel an
(Warn-Badge in der Liste) und holt damit die Sicherung ab: `200` mit gzip, zweite Abholung `429` mit `Retry-After`,
Liste `200`, Status, Einstellungen und `/metrics` `403` – ohne Konsolenfehler oder Überbreite bei 390 und 1440 px.
`TOUR_SHOTS=<Ordner>` legt die Bildschirmfotos des Schlüssel-Dialogs ab.

## Ausgabe vom Gerät prüfen (ausgabe.sh)

`tests/ui/ausgabe.sh [Port]` (Standard 20320) startet einen Testserver mit erfundenem chronyc und trägt
192.168.1.10 als Adresse dieses Servers ein. `ausgabe.js` folgt dem Verweis aus der Fehlersuche
(`#/clients/probleme?s=ausgabe`, Fokus im Feld), fügt Ausgaben aus `tests/fixtures/ausgaben` ein (w32tm englisch und
deutsch, `chronyc -n sources`) und prüft den Befund, die Klartext-Fehlermeldung bei Unsinn (eingefügtes HTML
bleibt Text), den Sprung in den Konfigurator mit dem Format Windows sowie Konsolenfehler und Überbreite bei 390 und
1440 px. `TOUR_SHOTS=<Ordner>` legt die Bildschirmfotos ab.

## Quellen-Bewertung (zeugnis.sh)

`tests/ui/zeugnis.sh [Port mit Verlauf] [Port ohne Verlauf]` (Standard 19930 19931) legt mit `seed_zeugnis.py` sieben
Tage erfundenen Verlauf an (eine Quelle um +5 ms verstellt, eine nachts unerreichbar, zwei Pool-Mitglieder; das
erfundene chronyc kennt sie mit `NTPGUI_FAKE_CHRONYC_POOL=1`) und startet dazu einen zweiten Testserver ohne Verlauf.
`zeugnis.js` prüft bei 390 und 1440 px: Zeile der verstellten Quelle mit schlechter Note, „systematischer Versatz“ und
etwa +5 ms, Pool-Kopfzeile, Umschalter auf 30 Tage, den Hinweis „… liegt systematisch daneben“ in der Übersicht, den
Leerzustand „Noch keine Daten, erste Auswertung nach 1 h.“, `403` für einen Schlüssel mit Recht `summary`, `400` für
`days=8`, keine Konsolenfehler, CSP-Verletzungen oder Überbreite. `TOUR_SHOTS=<Ordner>` legt die Bildschirmfotos ab.

## Wochen-/Monatsbericht (bericht.sh)

`tests/ui/bericht.sh [Port]` (Standard 19950) legt mit `seed_bericht.py` 35 Tage erfundenen Verlauf samt Ereignissen
an (Freilauf jeden fünften Tag, GPS ohne Fix jeden siebten, eine Netzquelle nachts aus). `bericht.js` prüft
`/api/v1/report`, den CSV-Export mit Komma und mit Semikolon (Kopfzeile, sieben Spalten je Zeile), `403` für einen
Schlüssel mit Recht `summary`, die Seite Diagnose → Bericht bei 1440 und 390 px, hell und dunkel (Vorgabe „30 Tage“,
Kennzahlen, Urteil in einem Satz, Diagramm, 30 Tage im Band, keine Adressen, keine Konsolenfehler, CSP-Verletzungen oder Überbreite),
den Jahreskalender (`/api/v1/history/days`, ein Feld je Tag, Pfeiltaste und Enter öffnen den Bericht des Tages, Tabelle)
und den Druck aus hellem und dunklem Thema: weißer Hintergrund, ohne Bedienelemente, Diagramme innerhalb der Breite einer
A4-Seite. `TOUR_SHOTS=<Ordner>` legt Bildschirmfotos und `bericht_<Thema>.pdf` (A4) ab.

## Verlauf im Raster (verlauf.sh)

`tests/ui/verlauf.sh [Port]` (Standard 20030) legt mit `seed_bericht.py` drei Tage erfundenen Verlauf an und öffnet die
Seite Uhrqualität mit dem Zeitraum 24 h. `verlauf.js` prüft bei 1440 px, hell und dunkel: kein Diagramm mit mehr als 40 %
Leerraum daneben (so wie die Seite kommt, nach dem Aufklappen aller Kurven und mit flacher Frequenz – eine Kurve als
breite Sparkline-Zeile mit Wert, das letzte der drei offenen Diagramme breit); Maus über Diagramm A setzt das
Fadenkreuz in allen Diagrammen und auf der Zeitleiste „Heute“ auf denselben Zeitstempel (x-Position je Fläche ± 2 px),
genau ein Tooltip, nach dem Verlassen überall weg; Pfeiltasten in einem Diagramm und auf dem Band verschieben den
Cursor überall, die Ansage (aria-live, polite) nennt die Werte aller Diagramme; im Druck kein Fadenkreuz, bei „mehr
Kontrast“ ein durchgezogenes, kräftigeres. Bei 390 px: alle Karten in voller Breite, keine Überbreite, Tippen zeigt
das Fadenkreuz und es verschwindet von selbst, Wischen über einem Diagramm scrollt die Seite und lässt nichts hängen.
`TOUR_SHOTS=<Ordner>` legt Bildschirmfotos ab.

## Übersicht mit verbundenen Diagrammen (uebersicht.sh)

`tests/ui/uebersicht.sh [Port]` (Standard 20140) legt mit `seed_uebersicht.py` sieben Tage erfundenen Verlauf an (mehrere
Quellen, GPS-Ausfall, Lücke, Neustart, Tagesgang von Temperatur und Anfragen). `uebersicht.js` prüft bei 1440 und 390 px,
hell und dunkel: höchstens ein Hinweis offen, Quellen und Geräte neben dem Ring, eine Zeitmarke für Ring, Kurven und
Zeitleiste, Fokus und Marke nach dem Neuaufbau der Seite, „Tag abspielen“, keine Konsolenfehler und keine Überbreite. Dazu
„weniger Bewegung“ (Standbild), die Ruhe außerhalb des Bildes und die Zeichenlast je Bild, auch mit vierfach gebremster
CPU. `SEED_DAYS=0.1` zeigt den Zustand kurz nach dem Start, `NTPGUI_SEED_LOOSE=1` eine Temperatur ohne Zusammenhang.
`TOUR_SHOTS=<Ordner>` legt Bildschirmfotos ab.

## Meldung (meldung.sh)

`tests/ui/meldung.sh [Port]` (Standard 19940) startet einen Testserver mit erfundenem chronyc und Zustandsdatei; seine
Ausgabe läuft wie im Container durch `logtee.py` (gestempelte Zeilen in `ntp-gui.log`). `meldung.js` prüft bei 1440 und
390 px: chronyd-Ausfall (Zustand „crit“) → Meldung `CHRONY_UNREACHABLE` auf Uhrqualität und Zeitquellen; Einstellungen
speichern, wobei die Anfrage unterwegs den Kopf `X-NTP-GUI` verliert → `403` mit Meldung `CSRF`; Meine Server mit
`169.254.169.254` → `NETGUARD_BLOCKED`. Je Meldung: Titel und Ursache, „Was tun?“ führt auf einen existierenden
Eintrag der Hilfe, „Details kopieren“ legt Code, Zeit und Endpunkt ohne IPv4-/IPv6-Muster und Namen in die
Zwischenablage, „Log dieser Minute“ zeigt den Filter-Chip „Um … (± 1 Minute)“ und die neutrale Zeile
`[web] Antwort CSRF (HTTP 403) …` – auch mit einer Browser-Uhr, die 10 Minuten vor- bzw. nachgeht. Ein abgewiesener
Speichern-Aufruf zeigt die Meldung `NETWORK` mit der Ursache aus i18n statt des Browsertexts. Dazu keine
Konsolenfehler, CSP-Verletzungen oder Überbreite. `TOUR_SHOTS=<Ordner>` legt die Bildschirmfotos ab.
