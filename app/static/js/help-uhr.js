// Erklärungen zur Seite „Uhrqualität“ (1.4): Temperatur, Schaltsekunden, Vollbild-Uhr.
// Wird in help.js in HELP übernommen; die Schlüssel stehen gesammelt in HELP_GROUP_UHR.
export const HELP_UHR = {
  uq_page: {
    title: "Uhrqualität",
    text: "Zeigt, wie gut die Uhr dieses Geräts **ohne** Zeitquelle läuft und was sie beeinflusst, etwa die "
      + "Temperatur. Die Seite misst nur. Einzige Ausnahme ist der **Freilauf-Test**, den du selbst startest.",
  },
  holdover: {
    title: "Freilauf-Test",
    text: "Misst, wie gut die Uhr ohne Zeitquellen die Zeit hält. Solange stellt chrony sie nicht nach, "
      + "vergleicht aber weiter mit den Netzquellen. Danach gelten alle Quellen automatisch wieder, auch "
      + "nach einem Neustart von ntp-gui. Startet chronyd währenddessen neu, etwa nach geänderten "
      + "Einstellungen, bricht der Test ab.",
  },
  holdover_hours: {
    title: "Dauer des Freilauf-Tests",
    text: "1 bis 24 Stunden, Standard 2 h. Ein langer Test zeigt auch den Einfluss der Temperatur von Tag und "
      + "Nacht. Ein Raspberry Pi verliert typisch einige Millisekunden pro Stunde.",
  },
  holdover_limit: {
    title: "Abbruchgrenze",
    text: "Wird der Zeitfehler größer als dieser Wert (Standard **10 ms**), endet der Test sofort. Alle Quellen "
      + "gelten dann wieder. So bekommen deine Clients keine zu ungenaue Zeit.",
  },
  holdover_network: {
    title: "Auch Netzquellen abschalten",
    text: "**An** (Standard): Die Uhr läuft ganz ohne Quelle, das ist der echte Freilauf. **Aus**: Nur GPS und "
      + "PPS fallen weg, chrony stellt die Uhr weiter nach dem Netz. So siehst du, wie gut die Zeit ohne GPS "
      + "ist.",
  },
  holdover_refs: {
    title: "Messreferenzen",
    text: "Netzquellen, mit denen die Uhr verglichen wird. Nötig sind mindestens **zwei**. Mit nur einer wäre "
      + "unklar, ob die Uhr oder die Quelle abweicht. Fehlen sie, nennt der Hinweis den Grund.",
  },
  holdover_progress: {
    title: "Laufender Freilauf-Test",
    text: "Zeigt, wie lange der Test schon läuft und wie lange noch. Solange ist die Zeit für die Clients etwas "
      + "ungenauer. „Test abbrechen“ schaltet alle Quellen sofort wieder frei.",
  },
  holdover_deviation: {
    title: "Zeitfehler im Freilauf",
    text: "So weit hat sich die Uhr seit dem Start des Tests von den Netzquellen entfernt (Median). Werte unter "
      + "einigen Zehntel Millisekunden sind Messrauschen.",
  },
  holdover_drift: {
    title: "Gangabweichung (ppm)",
    text: "So schnell läuft die Uhr im Freilauf weg. 1 ppm sind 3,6 ms pro Stunde. Der Wert ändert sich mit der "
      + "Temperatur.",
  },
  holdover_result: {
    title: "Ergebnis des Freilauf-Tests",
    text: "„Die Uhr hält X ms in Y h“ ist der Zeitfehler am Ende. Er gilt für Temperatur und Last während des "
      + "Tests. „Ohne GPS/PPS“ heißt: Das Netz hat die Uhr weiter gestellt. „Ungültig“: chrony hat eine neue "
      + "Quelle genutzt. Gespeichert werden die letzten 20 Ergebnisse.",
  },
  adev: {
    title: "Allan-Abweichung",
    text: "Zeigt, wie gleichmäßig der Quarz über verschieden lange Zeiträume läuft. Kleinere Werte sind besser. "
      + "Bei einer Stunde ist unter 1 ppb sehr ruhig, 1–100 ppb typisch, darüber unruhig. 1 ppb ergibt im "
      + "Freilauf etwa 3,6 µs Fehler pro Stunde. Blasse Punkte unter 15 min zeigen vor allem, wie chrony "
      + "nachstellt.",
  },
  adev_best: {
    title: "Bestwert",
    text: "Der kleinste Wert der Kurve ab etwa 15 min. Bei dieser Zeitspanne läuft der Quarz am gleichmäßigsten. "
      + "Darüber stören Temperatur und Last.",
  },
  adev_hour: {
    title: "Über 1 Stunde",
    text: "Allan-Abweichung bei etwa 1 Stunde. Dahinter steht der Zeitfehler, den die Uhr in dieser Zeit im "
      + "Freilauf ungefähr sammelt. Danach richtet sich die Bewertung unter den Kacheln.",
  },
  adev_day: {
    title: "Über 1 Tag",
    text: "Allan-Abweichung bei etwa 1 Tag, mit Tag und Nacht. Der Wert braucht mindestens 4 Tage Verlauf und "
      + "ist noch recht unsicher. Der Bereich (68 %) zeigt, wie sehr.",
  },
  adev_basis: {
    title: "Datenbasis",
    text: "Länge des ausgewerteten Verlaufs (höchstens 30 Tage), Abstand der Messwerte und Anteil ohne Lücken. "
      + "Lücken zählen nicht mit.",
  },
  temp_freq: {
    title: "Temperatur und Frequenz",
    text: "Der Quarz der Systemuhr schwingt je nach Temperatur schneller oder langsamer, typisch 0,05 bis 0,5 "
      + "ppm pro Grad. Mit Zeitquelle gleicht chrony das aus. Ohne Quelle wird daraus ein Zeitfehler. "
      + "ntp-gui misst den Zusammenhang nur und verstellt nichts.",
  },
  temp_sensor: {
    title: "Temperatursensor",
    text: "Quelle der Temperatur. „auto“ wählt den Fühler, der dem Quarz am nächsten ist, meist den der CPU. "
      + "Genauer ist ein **DS18B20** direkt am Quarz. Auswählen unter **System → Einstellungen → Dashboard & "
      + "Zugang → Erweitert**. In VMs gibt es meist keinen, dann steht hier „nicht verfügbar“.",
  },
  temp_now: {
    title: "Temperatur jetzt",
    text: "Letzter Wert des Sensors in °C. Die CPU-Temperatur steigt mit der Last, Sprünge sind also normal.",
  },
  temp_span: {
    title: "Temperaturspanne",
    text: "Kleinster und größter Wert im Zeitraum. Erst ab **4 °C** Unterschied lässt sich der Einfluss auf die "
      + "Uhr verlässlich ablesen. Bleibt die Temperatur gleich, stört sie die Uhr auch kaum.",
  },
  temp_duration: {
    title: "Messdauer",
    text: "So lange werden Temperatur und Frequenz schon zusammen aufgezeichnet. Aussagekräftig ist das nach "
      + "etwa **3 Tagen** mit Tag und Nacht.",
  },
  temp_correlation: {
    title: "Zusammenhang (r)",
    text: "Zeigt, wie eng Frequenz und Temperatur zusammenhängen. **0** heißt gar nicht, **±1** ganz genau. Ab "
      + "etwa 0,5 beeinflusst die Temperatur die Uhr spürbar. Das Vorzeichen spielt dabei keine Rolle.",
  },
  temp_scatter: {
    title: "Streudiagramm Temperatur ↔ Frequenz",
    text: "Jeder Punkt zeigt Temperatur (waagerecht) und Frequenzfehler in ppm (senkrecht). Liegen die Punkte "
      + "auf einer Linie, bestimmt die Temperatur den Gang der Uhr. Eine Wolke heißt: wenig Einfluss oder "
      + "noch zu wenig Daten. Ältere Punkte sind blasser.",
  },
  temp_history: {
    title: "Temperaturverlauf",
    text: "Temperatur über die Zeit, darunter zum Vergleich der Frequenzfehler. Schwankt beides im gleichen "
      + "Takt, beeinflusst die Temperatur die Uhr.",
  },
  temp_candidates: {
    title: "Temperatursensoren",
    text: "Alle Fühler, die der Container lesen kann. Wählt „auto“ den falschen, trag die Kennung aus der ersten "
      + "Spalte in den Einstellungen ein. Ein DS18B20 ohne Wert ist meist falsch verkabelt: Oft fehlt der "
      + "Widerstand (4,7 kΩ) zwischen Daten und 3,3 V.",
  },
  leap_overview: {
    title: "Schaltsekunden",
    text: "Selten wird UTC um eine Sekunde angepasst, weil die Erde ungleichmäßig rotiert. Seit 2017 gab es das "
      + "nicht mehr. Das IERS kündigt es rund sechs Monate vorher an. chrony liest die Ankündigungen aus "
      + "einer Liste und gibt sie an die Clients weiter. Die Zahlen hier stammen aus dieser Liste.",
  },
  leap_tai_utc: {
    title: "TAI − UTC",
    text: "So viel geht die Atomzeit TAI der Weltzeit UTC voraus, derzeit **37 s**. Die GPS-Zeit liegt 19 s "
      + "hinter TAI. PTP verteilt normalerweise TAI und nennt den Abstand dazu.",
  },
  leap_last: {
    title: "Letzte Schaltsekunde",
    text: "Ab diesem Datum gilt der heutige Abstand zwischen TAI und UTC. Die Schaltsekunde selbst lag direkt "
      + "davor, zuletzt am 31.12.2016 um 23:59:60 UTC.",
  },
  leap_next: {
    title: "Angekündigte Schaltsekunde",
    text: "Datum der nächsten Schaltsekunde, falls schon eine in der Liste steht. chrony kündigt sie den Clients "
      + "rechtzeitig an, du musst nichts tun.",
  },
  leap_expiry: {
    title: "Liste gültig bis",
    text: "Danach weiß chrony nicht mehr, ob eine Schaltsekunde kommt. Die Liste steckt im Image, ntp-gui lädt "
      + "sie nicht selbst nach. Unter **60 Tagen** Restzeit kommt ein Hinweis. Dann hilft `docker compose "
      + "pull && docker compose up -d`.",
  },
  leap_hash: {
    title: "Prüfsumme",
    text: "Zeigt, ob die Liste unverändert ist. „stimmt nicht“ deutet auf eine beschädigte oder von Hand "
      + "geänderte Datei hin.",
  },
  leap_future: {
    title: "Schaltsekunden werden abgeschafft",
    text: "Bis spätestens **2035** soll die bisherige Regel enden, danach sind praktisch keine Schaltsekunden "
      + "mehr nötig. Das wurde 2022 international beschlossen. Bis dahin sind noch welche möglich, erstmals "
      + "auch eine **negative**. Quelle: bipm.org/en/cgpm-2022/resolution-4.",
  },
  clock_page: {
    title: "Vollbild-Uhr",
    text: "Unter **/clock** zeigt ntp-gui eine große Uhr für Wandmonitor, Tablet oder OBS, abgeglichen mit dem "
      + "Server. Design, Größe und Inhalt stellst du unter **Uhr & Hardware → Anzeigen** oder auf der Uhr "
      + "mit **Anpassen** ein. Den Link kannst du kopieren. Alle Parameter: docs/integrationen/studiouhr.md.",
  },
  clock_servers: {
    title: "Vollbild-Uhr: Meine Server",
    text: "`?servers=1` zeigt unter der Uhr jeden deiner Server mit Zustand und Abweichung, etwa für den Wandmonitor. Dafür "
      + "muss der Browser angemeldet sein. Die Uhr ohne Anmeldung zeigt nie Namen, Anzahl oder Zustand. Kommt 30 s "
      + "keine Antwort, steht dort „unbekannt“.",
  },
  clock_trust: {
    title: "Vollbild-Uhr: Zustand der Anzeige",
    text: "**abgeglichen**: Die Zeit stimmt. **frei laufend**: Der Server antwortet nicht, die Uhr läuft weiter. "
      + "**unsicher**: Der mögliche Fehler liegt über `?maxerr=` (Standard 100 ms). **Gerätezeit**: noch "
      + "nicht abgeglichen. Das Band nennt auch PTP und Freilauf. `?show=` ohne `status` blendet es aus.",
  },
  clock_look: {
    title: "Vollbild-Uhr: Aussehen und Betrieb",
    text: "`?design=` wählt das Design, `?layout=` die Anordnung, etwa `?layout=strip` (Streifen) oder "
      + "`?layout=tile` (Kachel). `?kiosk=1` blendet Leiste und Mauszeiger aus. `?eink=1` ändert die Anzeige "
      + "nur jede Minute. `?bg=transparent` ist für OBS. `?shift=1` schützt vor Einbrennen. `?lock=1` sperrt "
      + "Tasten und Anpassen; Vollbild, Hell/Dunkel und Rotlicht bleiben.",
  },
  clock_keys: {
    title: "Vollbild-Uhr: Tasten",
    text: "F Vollbild, D Design, L Layout, U UTC groß, T Zehntel, O On Air, N Nachtmodus, + und − Größe, A "
      + "Uhrzeit ansagen. Die Leertaste startet und stoppt Timer oder Stoppuhr, R setzt zurück. Taste ? zeigt "
      + "die Übersicht.",
  },
  clock_countdown: {
    title: "Vollbild-Uhr: Countdown",
    text: "`?until=20:15` zählt bis zu dieser Uhrzeit in der Zeitzone des Servers. Auch ein Zeitpunkt wie "
      + "`?until=2026-12-31T23:59:59` geht. `?label=` beschriftet ihn, `?cd=main` zeigt ihn groß, `?beep=10` "
      + "piept am Ende. `?goal=newyear` und `?goal=y2038` sind eingebaute Ziele. Alle Bildschirme zeigen "
      + "dasselbe.",
  },
  clock_timer: {
    title: "Vollbild-Uhr: Timer",
    text: "Der Knopf **Timer** öffnet Eieruhr, Pomodoro und eigene Countdowns. Per Link gehen `?timer=25m` und "
      + "`?pomo=50m&pause=10m`. Alles läuft nur in diesem Browser. Als Wecker taugt es nicht: Der Ton kommt "
      + "nur nach deinem Klick und bei offener Seite. Er klappt auch im Hintergrund-Tab, aber nicht, wenn "
      + "das Gerät schläft.",
  },
  clock_night: {
    title: "Vollbild-Uhr: Nachtmodus",
    text: "Dimmt die Uhr mit dem Knopf **Nacht** oder Taste N. `?dim=22-6` dimmt automatisch von 22 bis 6 Uhr, "
      + "nach der Ortszeit des Geräts. `?dimlevel=` setzt die Helligkeit (20 bis 80 %, Standard 40), "
      + "`?dimred=1` macht die Uhr rot. Das On-Air-Signal bleibt hell.",
  },
  clock_world: {
    title: "Vollbild-Uhr: Weltzeit",
    text: "`?tz=` zeigt bis zu sechs Zeitzonen, mit Komma getrennt. `?tzl=` gibt ihnen Kurznamen (je "
      + "höchstens 16 Zeichen). Dabei stehen der Unterschied zur großen Zeit und der Tageswechsel "
      + "(„+1 Tag“). Tag heißt 6 bis 18 Uhr, einen Standort kennt die Uhr nicht. Für Bildwände nimm "
      + "`?layout=world`. `?h12=1` zeigt AM/PM.",
  },
  clock_timecode: {
    title: "Vollbild-Uhr: Timecode",
    text: "`?design=tc` zeigt die Serverzeit als Timecode. `?fps=24|25|30|50|60|29.97|59.94` wählt die Bildrate "
      + "(Standard 25), `?sub=frames` zeigt Frames statt Zehntel. Oben steht "
      + "„Anzeige-Timecode – nicht genlocked“: Rechne mit 1 bis 2 Frames Abweichung. Grau "
      + "heißt: Der mögliche Fehler ist größer als ein halbes Frame.",
  },
  clock_test: {
    title: "Vollbild-Uhr: Bildverzögerung ausgleichen",
    text: "Fernseher zeigen das Bild oft verspätet. `?lead=0…200` lässt die Uhr so viele Millisekunden "
      + "vorlaufen. `?test=sync` hilft beim Einstellen: Eine Fläche wechselt jede Sekunde zwischen hell und "
      + "dunkel, die Pfeiltasten ändern den Vorlauf. Nicht ins Sendebild und nicht vor Publikum zeigen. Das "
      + "Prüfbild startet nie aus einem Profil und nicht, wenn dein System weniger Bewegung wünscht.",
  },
  clock_extras: {
    title: "Vollbild-Uhr: Extras",
    text: "`?design=binary` zeigt eine Binäruhr. `?show=moon`, `nerd` und `progress` blenden Mondphase, "
      + "technische Zeitangaben und Fortschrittsbalken ein. Der Knopf **Spiel** öffnet "
      + "„Tippe auf :00“. `?fun=0` blendet diese Zusätze und die Knöpfe Spiel, Timer und Nacht "
      + "aus. Im Kiosk und in der Kachel fehlen sie immer, in OBS die Knöpfe.",
  },
  clock_fun: {
    title: "Vollbild-Uhr: Zeitzeichen und Ostereier",
    text: "Das **Zeitzeichen** im Panel Ton spielt Töne zur vollen Stunde wie im Radio. Es ist "
      + "keine Referenz, weil Lautsprecher verzögern. Überraschungen gibt es etwa um 13:37, an Neujahr "
      + "mit Konfetti und mit dem Konami-Code. `?eggs=0` schaltet sie ab. Eine angekündigte Schaltsekunde "
      + "steht trotzdem da.",
  },
  clock_signal: {
    title: "On-Air-Signal",
    text: "Ein roter Rahmen mit **ON AIR** oder **REC** auf allen Uhren mit `signal=1` im Link oder Profil. "
      + "Schalte es hier oder per `POST /api/v1/clock/signal`, etwa vom Stream Deck. Die Anzeige kommt bis "
      + "zu 1 s verspätet, sie ist **kein Tally**. Nach einem Neustart ist das Signal aus. Taste **O** "
      + "schaltet nur dieses Gerät.",
  },
  clock_sync: {
    title: "Wie genau ist die Anzeige?",
    text: "Die Uhr zeigt die Zeit des Servers, nicht die des Geräts. Alle 60 s gleicht sie sich neu ab. „Anzeige "
      + "± …“ ist der größte mögliche Fehler. Er enthält die halbe Laufzeit im Netz und die Genauigkeit des "
      + "Servers. Im LAN sind das wenige Millisekunden, über WLAN manchmal 50 ms.",
  },
  clock_public: {
    title: "Vollbild-Uhr ohne Anmeldung",
    text: "Öffnet /clock und /api/v1/time **ohne Passwort**, praktisch für Wandmonitore. Sichtbar sind Uhrzeit, "
      + "Ampel, Genauigkeit, Art der Quelle, Zeitzone, Uhr-Profile und On-Air-Signal. Einstellungen und "
      + "Clients bleiben geschützt. Lass es aus, wenn das Dashboard aus dem Internet erreichbar ist. Schreib "
      + "nie einen API-Schlüssel in die Adresse, er landet in Logs.",
  },
};

export const HELP_GROUP_UHR = {
  id: "uhrqualitaet",
  title: "Uhrqualität",
  keys: ["uq_page", "temp_freq", "temp_sensor", "temp_now", "temp_span", "temp_duration", "temp_correlation",
    "temp_scatter", "temp_history", "temp_candidates", "leap_overview", "leap_tai_utc", "leap_last", "leap_next",
    "leap_expiry", "leap_hash", "leap_future", "clock_page", "clock_servers", "clock_trust", "clock_look",
    "clock_keys", "clock_countdown", "clock_timer", "clock_night", "clock_world", "clock_timecode", "clock_test",
    "clock_extras", "clock_fun", "clock_sync", "clock_public", "clock_signal", "holdover", "holdover_hours",
    "holdover_limit", "holdover_network", "holdover_refs", "holdover_progress", "holdover_deviation", "holdover_drift",
    "holdover_result", "adev", "adev_best", "adev_hour", "adev_day", "adev_basis"],
};
