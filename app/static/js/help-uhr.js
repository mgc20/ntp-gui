// Erklärungen zur Seite „Uhrqualität“ (1.4): Temperatur, Schaltsekunden, Vollbild-Uhr.
// Wird in help.js in HELP übernommen; die Schlüssel stehen gesammelt in HELP_GROUP_UHR.
export const HELP_UHR = {
  uq_page: {
    title: "Uhrqualität",
    text: "Diese Seite zeigt, was die Uhr dieses Geräts **ohne** Hilfe von außen taugen würde und was sie "
      + "langfristig beeinflusst: die Temperatur des Quarzes, seine Stabilität (Allan-Abweichung), die Schaltsekunden-Liste und eine große Uhr "
      + "für den Wandmonitor. Nichts hier verändert die Zeit oder die Einstellungen von chrony – außer dem "
      + "**Holdover-Test**, den du selbst startest und der sich danach von allein zurückstellt.",
  },
  holdover: {
    title: "Holdover-Test",
    text: "**Holdover** heißt: Wie gut hält die Uhr die Zeit, wenn alle Zeitquellen weg sind (GPS gestört, Internet "
      + "aus)? Der Test misst das echt statt es zu schätzen: ntp-gui wählt GPS/PPS und – wenn angehakt – alle "
      + "Netzquellen per `chronyc selectopts … +noselect` ab. chrony stellt die Uhr dann nicht mehr nach, sie läuft "
      + "mit der zuletzt gelernten Frequenz frei. Die Netzquellen werden aber **weiter gemessen** – sie sind die "
      + "Messlatte, ohne die Zeit zu beeinflussen. Nach der eingestellten Dauer werden alle Quellen automatisch "
      + "wieder auswählbar, auch nach einem Neustart von ntp-gui (die Endzeit steht in der Datenbank). Jeder "
      + "Schritt steht im Ereignisprotokoll. Startet chronyd während des Tests neu (z. B. weil du Einstellungen "
      + "speicherst), ist der Schalter weg – der Test wird dann abgebrochen, weil das Ergebnis nicht mehr stimmt. "
      + "Die Einstellungsseite und die Knöpfe auf den GPS-Seiten fragen deshalb vorher nach. **Automatiken warten:** "
      + "Fehlerschranke und Kalibrierung des GPS, Gerätewechsel und ein erneuertes NTS-Zertifikat starten chronyd "
      + "während des Tests nicht neu – sie stehen als „zurückgestellt bis zum Ende des Holdover-Tests“ im Protokoll "
      + "und werden danach erneut geprüft. Ein erneuertes Zertifikat meldet sich dabei als Warnung: Bis zum Ende "
      + "bietet chronyd das bisherige an – brich den Test ab, wenn das neue sofort gelten soll. Startet gerade ein "
      + "Neustart der Zeitdienste, wartet der Start des Tests ein paar Sekunden. Dass während des Tests keine "
      + "Quelle ausgewählt ist, steht nur als Info im Protokoll („Holdover-Test“) und löst keine Benachrichtigung "
      + "aus – beim Test nur ohne GPS bleibt ein Ausfall der Netzquellen aber eine echte Warnung.",
  },
  holdover_hours: {
    title: "Dauer des Holdover-Tests",
    text: "1 bis 24 Stunden, Standard 2 h. Kurz zeigt die Gangabweichung des Quarzes, lang zeigt zusätzlich den "
      + "Einfluss der Temperatur (Tag/Nacht). Ein Raspberry Pi ohne Temperaturausgleich verliert typisch einige "
      + "Millisekunden pro Stunde – deshalb gibt es die Abbruchgrenze.",
  },
  holdover_limit: {
    title: "Abbruchgrenze",
    text: "Wird der gemessene Zeitfehler größer als diese Grenze (Standard **10 ms**), bricht der Test sofort ab und "
      + "alle Quellen sind wieder auswählbar. So bekommen deine Clients nie eine Zeit, die weiter danebenliegt. "
      + "Das Ergebnis lautet dann „Grenze nach … erreicht“ – auch das ist eine Aussage über die Uhr.",
  },
  holdover_network: {
    title: "Auch Netzquellen abschalten",
    text: "**An (Standard, echter Holdover):** GPS/PPS und alle Netzquellen werden abgewählt, die Uhr läuft frei. "
      + "**Aus:** Nur GPS/PPS werden abgewählt – chrony regelt dann über das Netz weiter. Das zeigt, wie gut die "
      + "Zeit ohne GPS ist (z. B. vor einer Antennen-Umrüstung), ist aber kein Freilauf. Die Netzquellen werden in "
      + "beiden Fällen gemessen.",
  },
  holdover_refs: {
    title: "Messreferenzen",
    text: "Erreichbare Netzquellen, gegen die der Zeitfehler gemessen wird. Ohne mindestens **zwei** startet der "
      + "Test nicht: Mit nur einer Quelle wäre nicht zu unterscheiden, ob die eigene Uhr oder die Quelle wandert. "
      + "Als Ergebnis zählt der Median aller Referenzen. Lässt sich die Quellenauswahl nicht abfragen, nennt der "
      + "Hinweis den Grund: Zeitüberschreitung, eine Abfrage, die dieses chronyd nicht kennt, eine leere Auswahl "
      + "trotz vorhandener Quellen, oder – nur wenn "
      + "auch die Kopfzeile das zeigt – „chronyd antwortet nicht“.",
  },
  holdover_progress: {
    title: "Laufender Holdover-Test",
    text: "Seit wann der Test läuft und wie lange noch. Während des Tests stellt chrony die Uhr nicht nach – "
      + "Clients bekommen eine etwas ungenauere Zeit; die Übersicht zeigt einen Hinweis. „Test abbrechen“ macht "
      + "alle Quellen sofort wieder auswählbar.",
  },
  holdover_deviation: {
    title: "Zeitfehler im Holdover",
    text: "Wie weit sich die eigene Uhr seit dem Start von den Messreferenzen entfernt hat: Median der Offsets aller "
      + "erreichbaren Netzquellen minus dem Wert beim Start. Das ist der Fehler, den die Uhr ohne Quelle aufgebaut "
      + "hat. Die Netzquellen selbst schwanken um einige Zehntel Millisekunden – kleinere Werte sind Rauschen.",
  },
  holdover_drift: {
    title: "Gangabweichung (ppm)",
    text: "Steigung des Zeitfehlers über die Zeit: 1 ppm = 3,6 ms pro Stunde. chrony hat die Frequenz vor dem Test "
      + "gelernt – die Gangabweichung zeigt, wie gut dieser Wert hält. Wandert sie mit der Temperatur, hilft später "
      + "der Temperaturausgleich.",
  },
  holdover_result: {
    title: "Ergebnis des Holdover-Tests",
    text: "„Die Uhr hält X ms in Y h“: der gemessene Zeitfehler am Ende des Tests. Er gilt für die Bedingungen in der "
      + "Zeit (Temperatur, Last) – ein zweiter Test zu einer anderen Tageszeit zeigt die Spanne. Gerechnet wird je "
      + "Netzquelle (jetzt gegen Start) und davon der Median – fällt eine aus, springt der Wert nicht. Ein Test nur "
      + "ohne GPS/PPS heißt „Ohne GPS/PPS: Abweichung …“, weil das Netz die Uhr weiter regelt (kein Freilauf). "
      + "„Ungültig“: chrony hat während des Tests eine neue Quelle aufgenommen, die sich nicht abwählen ließ. Gespeichert werden "
      + "die letzten 20 Ergebnisse, nur auf diesem Gerät.",
  },
  adev: {
    title: "Allan-Abweichung",
    text: "Die **Allan-Abweichung** σ(τ) beantwortet: Wie stark ändert sich der Gang des Quarzes von einem "
      + "Zeitabschnitt der Länge τ zum nächsten? Kleine Werte heißen: Die Uhr ist über diese Dauer berechenbar. "
      + "Grob übersetzt in Zeit: Liefe die Uhr frei (Holdover), sammelte sie in τ etwa **σ(τ) × τ** Zeitfehler – "
      + "1 ppb (= 0,001 ppm) über 1 Stunde sind rund 3,6 µs. Gerechnet wird aus der **Frequenz**, die chrony für "
      + "den Quarz gelernt hat (gespeichert in jedem Messpunkt), nicht aus dem Offset: Der Offset ist das, was "
      + "nach dem Nachregeln übrig bleibt, und zeigt die Regelung und die Quellen, nicht den Quarz. "
      + "**Einordnung um τ ≈ 1 h:** unter 1 ppb sehr ruhig (wie ein temperaturgeführter Quarz), 1–10 ppb typisch "
      + "für einen Pi-Quarz ohne Temperaturkontrolle in ruhiger Umgebung, 10–100 ppb typisch bei Temperatur- oder "
      + "Lastwechseln, darüber unruhig. **Grenzen:** Unter etwa 15 min ändert chrony die Frequenz nur bei jeder "
      + "Messung und glättet – dort zeigt die Kurve vor allem, wie chrony nachführt und wie unruhig die Quellen "
      + "sind (blasse Punkte). chronyc meldet die Frequenz auf 0,001 ppm genau; Werte unter 1 ppb sind nur über lange "
      + "Mittelung möglich und grob. Ein Neustart von chronyd oder ein Holdover-Test kann einen Sprung hinterlassen, "
      + "der einzelne Punkte anhebt. Gerechnet wird überlappend (alle Startpunkte), τ log-gestuft bis zu einem "
      + "Viertel der Messdauer; das Ergebnis wird 10 Minuten zwischengespeichert. Das Diagnosepaket enthält die "
      + "Kurve als reine Zahlen (Abschnitt Verlauf).",
  },
  adev_best: {
    title: "Bestwert",
    text: "Der kleinste Wert der Kurve ab etwa 15 min und bei welchem τ er liegt. Links davon überwiegt das "
      + "Messrauschen (die Mittelung hilft noch), rechts davon wandert der Quarz mit Temperatur und Last – Mitteln "
      + "über noch längere Zeit macht es dann nicht mehr besser.",
  },
  adev_hour: {
    title: "Über 1 Stunde",
    text: "Der Punkt, der τ = 1 h am nächsten liegt, und der Zeitfehler, den die Uhr in dieser Zeit frei laufend "
      + "etwa sammeln würde (Wert × τ). Danach richtet sich die Einordnung (Farbe und Satz unter den Kacheln).",
  },
  adev_day: {
    title: "Über 1 Tag",
    text: "Der Punkt um τ ≈ 1 Tag. Er braucht mindestens 4 Tage Verlauf und hat nur wenige unabhängige Paare – der "
      + "Bereich (68 %) ist entsprechend breit. Der Tag-/Nacht-Gang der Temperatur steckt hier drin.",
  },
  adev_basis: {
    title: "Datenbasis",
    text: "Wie lang der ausgewertete Verlauf ist, in welchem Raster gemittelt wurde (Messintervall, bei langem Verlauf "
      + "gröber, damit die Rechnung auf dem Pi kurz bleibt) und wie viel des Rasters belegt ist. Lücken (ntp-gui "
      + "aus, chronyd ohne Antwort) bleiben leer und zählen nicht.",
  },
  temp_freq: {
    title: "Temperatur und Frequenz",
    text: "Der Quarz, der die Systemuhr antreibt, schwingt je nach Temperatur etwas schneller oder langsamer – "
      + "typisch 0,05 bis 0,5 ppm pro Grad, und zwar nicht linear. chrony gleicht das mit GPS oder guten "
      + "NTP-Quellen laufend aus; man sieht es dann am **Frequenzfehler**, der im Tagesgang mit der Temperatur "
      + "mitwandert. Wichtig wird es, wenn die Referenz fehlt (GPS-Ausfall, Internet weg): Dann läuft die Uhr "
      + "mit dem zuletzt gelernten Wert weiter, und jede Temperaturänderung wird direkt zum Zeitfehler. "
      + "ntp-gui speichert deshalb zu jedem Messpunkt die Temperatur. Daraus ließe sich ein Vorschlag für "
      + "chronys Temperaturausgleich (`tempcomp`) berechnen – ntp-gui misst nur, es verstellt nichts.",
  },
  temp_sensor: {
    title: "Temperatursensor",
    text: "Woher die Temperatur kommt. „auto“ nimmt den Chip, der dem Quarz am nächsten ist: beim Raspberry Pi "
      + "`cpu-thermal` (der Quarz sitzt neben dem SoC), am PC `x86_pkg_temp`, `k10temp` oder `coretemp`. Besser "
      + "ist ein **DS18B20** am 1-Wire-Bus direkt am Quarz oder am GPS-Modul – der misst die Umgebung statt der "
      + "Rechenlast. Welche Sensoren es gibt, zeigt der **Hardware-Check**; auswählen lässt sich einer unter "
      + "System → Einstellungen → Dashboard & Zugang → Erweitert → „Temperatursensor“. In virtuellen Maschinen und unter Docker Desktop gibt es "
      + "meist keinen – dann steht hier „nicht verfügbar“.",
  },
  temp_now: {
    title: "Temperatur jetzt",
    text: "Der zuletzt gelesene Wert des gewählten Sensors in °C. Die CPU-Temperatur steigt mit der Last – "
      + "ein Sprung beim Kompilieren oder bei einem Backup ist normal und zeigt sich auch im Diagramm.",
  },
  temp_span: {
    title: "Temperaturspanne",
    text: "Kleinster und größter Wert im gewählten Zeitraum. Für einen belastbaren Zusammenhang braucht es "
      + "mindestens **4 K** Spanne – ein Gerät in einem klimatisierten Raum hat sie vielleicht nie; dann ist "
      + "Temperaturausgleich auch nicht nötig.",
  },
  temp_duration: {
    title: "Messdauer",
    text: "Wie lange Temperatur und Frequenz schon gemeinsam aufgezeichnet sind (im gewählten Zeitraum). Es "
      + "braucht **mindestens 1–3 Tage mit Tag-/Nacht-Wechsel**: Erst dann sieht man, ob die Frequenz der "
      + "Temperatur folgt oder nur zufällig schwankt. Ein Vorschlag für den Ausgleich (1.5) kommt frühestens "
      + "nach 3 Tagen und 4 K Spanne.",
  },
  temp_correlation: {
    title: "Zusammenhang (r)",
    text: "Korrelationskoeffizient nach Pearson zwischen Temperatur und Frequenz: **±1** = die Frequenz folgt der "
      + "Temperatur genau (Gerade), **0** = kein linearer Zusammenhang. Werte ab etwa |r| = 0,5 zeigen, dass die "
      + "Temperatur die Uhr spürbar beeinflusst. Ein negatives r ist genauso aussagekräftig wie ein positives – "
      + "es hängt nur vom Schliff des Quarzes ab. Kleine Werte bei großer Spanne heißen: Der Quarz ist gutmütig, "
      + "oder chronys Frequenz wird von etwas anderem bestimmt (Quellenwechsel, Netzlast).",
  },
  temp_scatter: {
    title: "Streudiagramm Temperatur ↔ Frequenz",
    text: "Jeder Punkt ist ein Messpunkt: rechts/links die Temperatur, oben/unten chronys Frequenzfehler in ppm. "
      + "Ältere Punkte sind blasser, der neueste ist hervorgehoben. Liegen die Punkte auf einer Linie oder einem "
      + "flachen Bogen, bestimmt die Temperatur die Gangabweichung – genau das, was ein Temperaturausgleich "
      + "wegrechnen könnte. Eine Wolke ohne Richtung heißt: wenig Einfluss, oder noch zu wenig Spanne. Mehrere "
      + "parallele Linien entstehen, wenn der Quarz altert oder chrony die Quelle gewechselt hat. Über jedem "
      + "Fenster wird gemittelt, einzelne Ausreißer (z. B. der Start von chrony) sind am Rand markiert.",
  },
  temp_history: {
    title: "Temperaturverlauf",
    text: "Die Temperatur über die Zeit. Ein deutlicher Tag-/Nacht-Gang ist für die Auswertung gut: Er liefert "
      + "die Spanne, aus der sich der Einfluss auf die Frequenz ablesen lässt. Darunter steht zum Vergleich der "
      + "Frequenzfehler im selben Zeitraum.",
  },
  temp_candidates: {
    title: "Temperatursensoren",
    text: "Alle Temperaturfühler, die der Container lesen kann: **thermal** (Kernel-Thermalzonen, z. B. "
      + "`cpu-thermal`), **hwmon** (Sensorchips am PC, z. B. `k10temp`) und **DS18B20** am 1-Wire-Bus "
      + "(Raspberry Pi: `dtoverlay=w1-gpio` in der config.txt). Die Kennung in der ersten Spalte trägst du in "
      + "den Einstellungen bei „Temperatursensor“ ein, wenn „auto“ den falschen wählt. Ein DS18B20 ohne Wert ist "
      + "meist falsch verkabelt (4,7-kΩ-Widerstand zwischen Daten und 3,3 V fehlt). Die Kennung eines DS18B20 "
      + "ist seine Seriennummer – das Diagnosepaket entfernt sie.",
  },
  leap_overview: {
    title: "Schaltsekunden",
    text: "UTC folgt der Erdrotation, Atomuhren (TAI) nicht. Weil sich die Erde unregelmäßig dreht, wird UTC ab "
      + "und zu um eine **Schaltsekunde** angepasst (23:59:60 am 30. Juni oder 31. Dezember). Ob eine kommt, "
      + "kündigt das IERS in Paris im **Bulletin C** rund sechs Monate vorher an; die Datei leap-seconds.list "
      + "fasst alle Ankündigungen zusammen. chrony liest sie, kündigt eine Schaltsekunde an seine Clients an und "
      + "fügt sie zum richtigen Zeitpunkt ein. Seit 2017 gab es keine mehr. Die Zahlen hier stammen aus der Datei, "
      + "die chrony wirklich liest. Ist die Einstellung „Schaltsekunden-Liste“ leer, steht hier „abgeschaltet“; "
      + "nutzt chrony eine „right/“-Zeitzone, ist die Liste nur zur Information und ihr Ablauf löst keinen Hinweis aus.",
  },
  leap_tai_utc: {
    title: "TAI − UTC",
    text: "So viele Sekunden geht die Atomzeit TAI der koordinierten Weltzeit UTC voraus – derzeit **37 s** "
      + "(10 s Startabstand 1972 plus 27 Schaltsekunden). GPS-Zeit liegt fest 19 s hinter TAI, also 18 s vor "
      + "UTC; PTP verteilt TAI und nennt den Abstand im Feld currentUtcOffset.",
  },
  leap_last: {
    title: "Letzte Schaltsekunde",
    text: "Datum, ab dem der aktuelle Abstand TAI−UTC gilt. Die Schaltsekunde selbst war die Sekunde davor: "
      + "für den Eintrag 1. Januar 2017 also 31.12.2016 23:59:60 UTC.",
  },
  leap_next: {
    title: "Angekündigte Schaltsekunde",
    text: "Steht in der Liste bereits eine künftige Schaltsekunde, nennt diese Zeile ihr Datum. chrony meldet "
      + "sie dann am Tag davor als „Schaltsekunde wird eingefügt“ und reicht das an die Clients weiter.",
  },
  leap_expiry: {
    title: "Liste gültig bis",
    text: "Das IERS sagt nur ein halbes Jahr voraus, ob eine Schaltsekunde kommt. Darum hat die Liste ein "
      + "Ablaufdatum, das mit jedem Bulletin C um sechs Monate wächst. ntp-gui lädt die Datei bewusst **nicht** "
      + "selbst aus dem Internet: Sie kommt mit dem Paket tzdata im Image. Läuft sie in weniger als **60 Tagen** "
      + "ab, erscheint ein Hinweis und ein Ereignis „Schaltsekunde“ – das Image ist zu alt, ein Update "
      + "(docker compose pull && docker compose up -d) bringt die neue Liste mit. Nach dem Ablauf weiß chrony "
      + "nicht mehr, ob eine Schaltsekunde ansteht.",
  },
  leap_hash: {
    title: "Prüfsumme",
    text: "Die Datei enthält in der Zeile „#h“ eine SHA-1-Prüfsumme über alle Daten (Aktualisierung, Ablauf und "
      + "jede Schaltsekunde). ntp-gui rechnet sie nach: „stimmt“ heißt, die Liste ist unverändert so, wie das "
      + "IERS sie veröffentlicht hat. „stimmt nicht“ deutet auf eine beschädigte oder von Hand bearbeitete Datei.",
  },
  leap_future: {
    title: "Schaltsekunden werden abgeschafft",
    text: "Die Generalkonferenz für Maß und Gewicht (CGPM) hat im November 2022 beschlossen (Resolution 4), "
      + "dass UT1 und UTC spätestens ab **2035** weiter auseinanderlaufen dürfen als bisher (0,9 s) – damit "
      + "fallen die Schaltsekunden praktisch weg. Bis dahin können noch welche kommen; die Erde dreht sich "
      + "derzeit sogar etwas schneller, eine erstmals **negative** Schaltsekunde gilt als möglich. Quelle: "
      + "bipm.org/en/cgpm-2022/resolution-4.",
  },
  clock_page: {
    title: "Vollbild-Uhr",
    text: "Unter **/clock** zeigt ntp-gui eine große Uhr für Wandmonitor, Tablet oder Werkstatt: Ortszeit, UTC, "
      + "Datum, Kalenderwoche und unten ein Band mit dem Zustand des Servers. Taste **F** schaltet Vollbild um; "
      + "Hell/Dunkel und **Rotlicht** (schont die Dunkeladaption der Augen) merkt sich der Browser. Der Bildschirm "
      + "bleibt an, wenn der Browser das erlaubt (Wake Lock – meist nur über HTTPS oder localhost). Kommt 10 s "
      + "keine Antwort vom Server, wird die Ampel grau; die Uhr läuft mit dem letzten Abgleich weiter. Dazu gibt es "
      + "vier weitere **Designs** (Bahnhofsuhr, Nixie, Klappzahlen, Wortuhr – auch per `?design=`), `?kiosk=1` ohne "
      + "Leiste und Mauszeiger, `?eink=1` schwarz auf weiß mit Anzeige nur zur vollen Minute und `?tz=` für eine "
      + "zweite Zeitzone. **Ton** piept nach einem Klick auf jeder vollen Sekunde oder zählt zum Uhrenstellen herunter; "
      + "**Mein Gerät** zeigt, wie falsch die Uhr deines Geräts geht – das bleibt im Browser. Unter der Uhr steht "
      + "immer, wie weit du ihr trauen kannst: **abgeglichen**, **frei laufend** (Server antwortet nicht), "
      + "**unsicher** (Fehlerschranke über `?maxerr=`, Standard 100 ms; die Sekunden werden ab 0,5 s grau) oder "
      + "**Gerätezeit, nicht abgeglichen**. Verstellt dein Gerät seine eigene Uhr, springt die Anzeige nicht mit. "
      + "`?lead=0…200` lässt die Anzeige so viele Millisekunden vorlaufen – für Fernseher, deren Bildverarbeitung "
      + "das Bild verzögert; einstellen kannst du das mit dem Ton auf der Sekunde. Die Uhr passt sich ihrer Fläche an "
      + "(Streifen, Banner, Spalte, Kachel; festlegen mit `?layout=`), dazu `?safe=` (Sicherheitsrand in %), `?scale=`, "
      + "`?show=`, `?bg=transparent` für OBS, `?shift=1` gegen Einbrennen, das Design **Studio** mit Sekundenkranz und "
      + "7-Segment-Ziffern, `?look=` für Themen und `?accent=` für eine Akzentfarbe (immer mit genug Kontrast). "
      + "**Countdown:** `?until=20:15` zählt bis zu dieser Uhrzeit in der Zeitzone des Servers (vorbei: bis morgen), "
      + "`?until=2026-12-31T23:59:59` bis zu einem Zeitpunkt – gerechnet auf der Serverzeit, daher zeigen alle Bildschirme "
      + "dasselbe. Danach zählt die Uhr hoch (`?after=up`, bei Uhrzeiten eine Stunde lang) oder bleibt auf 00:00 stehen "
      + "(`?after=stop`). `?warn=300,60,10` setzt die Farbstufen (gelb, rot, fett rot – immer mit Symbol und Text), "
      + "`?beep=10` piept in den letzten Sekunden (nach einer ersten Berührung oder Taste), `?label=` beschriftet ihn "
      + "(bis 24 Zeichen), `?cd=main` macht ihn zur Hauptanzeige. `?timer=25m` ist eine Eieruhr nur für dieses Gerät "
      + "(Leertaste startet und hält an, R setzt zurück); ohne Ziel startet die Leertaste eine Stoppuhr. Weitere Tasten: "
      + "F Vollbild, D Design, L Layout, U UTC groß, T Zehntel (im Design Timecode: Zehntel oder Frames), O On Air auf diesem Gerät, N Nachtmodus, + und − Größe, "
      + "A Uhrzeit ansagen, ? Übersicht; "
      + "`?lock=1` schaltet die Tasten ab und blendet Design, Ton und Anpassen aus. Vollbild, Hell/Dunkel, Rotlicht und "
      + "„Mein Gerät“ bleiben: Rotlicht und Hell/Dunkel gelten je Gerät und haben keinen Parameter. "
      + "**Eieruhr und Pomodoro:** Der Knopf Timer öffnet Eieruhr (Schnellwahl oder eigene Dauer wie 7:30), Pomodoro "
      + "(Arbeit und Pause im Wechsel, jede vierte Pause lang; Dauern mit `?pomo=50m&pause=10m`) und bis zu fünf eigene "
      + "Countdowns, die sich nur dieser Browser merkt. Am Countdown gibt es +1 min; ist die Zeit um, steht „Zeit ist um!“ "
      + "mit Rahmen da. „Ton am Ende“ piept erst nach deinem Klick und nur, solange die Seite offen ist; im Hintergrund-Tab "
      + "plant die Uhr die Töne voraus, schläft das Gerät oder beendet der Browser den Tab, bleibt er aus. Eingebaute Ziele: "
      + "`?goal=newyear`, `?goal=dst` (nächste Zeitumstellung), `?goal=unix` (Unixzeit 2 000 000 000), `?goal=ntp` "
      + "(NTP-Ära 2036), `?goal=y2038` (Jahr-2038-Problem, 19.01.2038 03:14:08 UTC). **Nachtmodus:** Knopf Nacht oder Taste N dimmt die Uhr, `?dim=22-6` nach Uhrzeit (Ortszeit des "
      + "Geräts), `?dimlevel=` Helligkeit in % (20 bis 80; gedimmt sinkt der Kontrast bewusst, bei „mehr Kontrast“ im "
      + "System bleiben mindestens 60 %), `?dimred=1` in Rot. Mit `?fun=0` (Voreinstellungen studio, tile, banner), im Kiosk, "
      + "mit `?lock=1`, in der Kachel und in einer OBS-Browserquelle fehlen diese Knöpfe; nichts davon geht an den Server. "
      + "**Binäruhr und Zusätze:** `?design=binary` zeigt die Zeit als Lämpchen (8-4-2-1 je Ziffer, mit `?bin=plain` als "
      + "Dualzahl je Stunde, Minute, Sekunde). Mit `?show=moon`, `nerd` oder `progress` (Standard aus, einzeln oder "
      + "zusammen) kommen unter die Uhr die Mondphase (rein rechnerisch, ±1 Tag; Klick: Ansicht Südhalbkugel, nur in "
      + "diesem Browser gemerkt), die Nerd-Zeile (Unixzeit, TAI mit TAI−UTC aus der Schaltsekunden-Liste des Servers, "
      + "GPS-Woche und -Sekunde, MJD, Tag im Jahr, ISO-Woche; auf hohen Bühnen auch Unixzeit hexadezimal und die "
      + "Uhrzeit römisch) und Fortschrittsbalken (Tag und Jahr, mit Eieruhr deren Balken; `?bars=day,week,month,year,timer` "
      + "wählt selbst). Tag im Jahr, ISO-Datum und Balken gelten für das angezeigte Datum (Ortszeit des Geräts, im Design "
      + "tc mit Zone des Servers deren Zone). Nennt `show` nur Zusätze, bleibt die Auswahl eines Profils. Nie mit "
      + "`?fun=0`, im Kiosk, in Kachel und Streifen. "
      + "**Spiel, Zeitzeichen, Ostereier:** Der Knopf Spiel öffnet „Tippe auf :00“ – tippe auf „Jetzt!“, wenn die Uhr "
      + "auf die volle Sekunde (oder Minute) springt; du siehst deine Abweichung in ms neben der Messgenauigkeit "
      + "(Abgleich, Serveruhr, Bild), den Bestwert merkt sich nur dieser Browser. Im Panel Ton spielt das Zeitzeichen "
      + "fünf kurze Töne und einen langen zur vollen Stunde (oder jede Minute) – nur nach deinem Klick, und es ist "
      + "keine Referenz, denn Browser-Audio und Lautsprecher verzögern den Ton. Im Hintergrund-Tab plant die Uhr bis "
      + "zur nächsten vollen Stunde bzw. Minute voraus; schläft das Gerät, bleibt es aus. Ostereier: 13:37, 12:34:56, Neujahr mit "
      + "Konfetti, Schaltsekunden-Tag, Tag der Zeitumstellung und der Konami-Code (↑ ↑ ↓ ↓ ← → ← → B A: Konfetti und "
      + "Binäruhr bis zum Neuladen). Konfetti nur per CSS, bei „weniger Bewegung“ nur der Text. `?eggs=0` schaltet die "
      + "Ostereier ab; mit `?fun=0` (studio, tile, banner), im Kiosk, mit `?lock=1`, in der Kachel und in OBS gibt es "
      + "weder Spiel noch Zeitzeichen noch Ostereier; im Streifen steht nur die Zeit. Eine **angekündigte** Schaltsekunde "
      + "ist kein Osterei, sondern eine Zeitinformation: Ihre Zeile steht auch mit `?fun=0`, `?eggs=0`, im Kiosk und im "
      + "Studio-Profil da, auch auf E-Ink – nur nicht in Kachel, Streifen und Banner (auch nicht mit Spielereien) und nicht "
      + "in einer OBS-Browserquelle, deren Bild auf Sendung geht. „23:59:60 wäre heute möglich“ bleibt ein Osterei. "
      + "**Timecode:** `?design=tc` zeigt die Tageszeit des Servers als `HH:MM:SS` mit Feinstelle, in der Zeitzone des "
      + "Servers. `?fps=24|25|30|50|60|29.97|59.94` wählt die Bildrate (Standard 25; 29,97 und 59,94 zählen Drop-Frame "
      + "mit `;`). Die Feinstelle zeigt Zehntel, Frames nur mit `?sub=frames` oder Taste T, `?sub=off` blendet sie aus. "
      + "Darüber steht immer „Anzeige-Timecode – nicht genlocked“: kein Hausreferenzsignal, der Monitor zeichnet in "
      + "seinem eigenen Takt, rechne mit ± 1 bis 2 Frames. Die Feinstelle wird grau, wenn die Fehlerschranke größer ist "
      + "als ein halbes Frame (bei Zehnteln 50 ms) oder der Browser seine Zeitgeber grob rundet, und verschwindet über "
      + "`?maxerr=`. E-Ink zeigt keine Feinstelle; wünscht dein System weniger Bewegung, bleiben es Zehntel. "
      + "**Weltzeit:** `?tz=` nimmt bis zu sechs Zeitzonen (mit Komma getrennt oder mehrfach), `?tzl=` Kurznamen in "
      + "derselben Reihenfolge (je bis 16 Zeichen: Buchstaben, Ziffern, Leerzeichen, Punkt, Bindestrich). Eine Zone "
      + "steht als zweite Zeitzone unter der Uhr, ab zwei gibt es eine Leiste mit Uhrzeit, Abweichung zur großen Zeit "
      + "(„+6 h“), Tageswechsel („+1 Tag“) und Tag oder Nacht als Symbol (6 bis 18 Uhr der Zone – einen Standort kennt "
      + "die Uhr nicht). `?layout=world` zeigt die Zonen als Raster. Die Abweichung stimmt auch an Umstellungstagen. "
      + "Was nicht passt, blendet die Uhr aus; im Streifen und in der Kachel fehlt die Leiste. Mit `?h12=1` stehen auch "
      + "die Zonen mit AM/PM. Für Bildwände nimm `?layout=world`: Die Leiste bleibt eine kleine Nebenzeile. "
      + "**Statuszeile:** Das Band nennt auch den Zustand von PTP und einen Holdover mit Dauer (die Serveruhr läuft "
      + "ohne Referenz weiter), immer als Symbol mit Text; `?show=` ohne `status` blendet das aus. In der Kachel "
      + "(`?layout=tile`) steht der Titel des Profils oben links, der Zustand als Symbol in der Ecke. "
      + "**Prüfbild:** `?test=sync` lässt eine Fläche genau zur vollen Sekunde zwischen hell und dunkel wechseln und "
      + "klickt auf Wunsch dazu – damit misst du `?lead=` ein (Pfeiltasten ändern den Vorlauf, Esc beendet). Es "
      + "startet nur mit dem Parameter in der Adresse, nie aus einem Profil, und nicht, wenn dein System weniger "
      + "Bewegung wünscht. Nicht ins Sendebild und nicht vor Publikum zeigen. "
      + "**On Air:** Taste O schaltet einen roten Rahmen mit „ON AIR“ nur auf diesem Gerät. Mit `?signal=1` zeigt "
      + "der Bildschirm das zentrale On-Air/REC-Signal aus dem Dashboard (Reiter „Anzeigen“) und fragt dafür jede "
      + "Sekunde ab.",
  },
  clock_signal: {
    title: "On-Air-Signal",
    text: "Ein roter Rahmen mit **ON AIR** oder **REC** auf der Vollbild-Uhr – immer mit Text und Symbol, ohne "
      + "Blinken. Gesetzt wird das Signal hier im Dashboard oder per `POST /api/v1/clock/signal` mit einem "
      + "API-Schlüssel, der nur das darf (Recht „nur On-Air-Signal der Uhr“) – so bindest du Stream Deck oder "
      + "Bildmischer über Bitfocus Companion an. Es zeigen nur Bildschirme, deren Link oder Profil `signal=1` "
      + "enthält; sie fragen dafür jede Sekunde ab statt alle 5 s. Auf Wunsch schaltet sich das Signal nach einer "
      + "Ablaufzeit selbst aus. **Ehrlich gesagt:** Das ist eine gespiegelte Anzeige mit bis zu etwa 1 s "
      + "Verzögerung, **kein Tally** am Bildmischer. Antwortet der Server nicht mehr, bleibt der letzte Zustand "
      + "stehen und wird als ungewiss markiert. Der Zustand steht nur im Arbeitsspeicher: Nach einem Neustart ist "
      + "er aus, in der Sicherung steht er nicht. Ohne Anmeldung („Vollbild-Uhr ohne Anmeldung“) ist nur der "
      + "Zustand lesbar, setzen kann ihn dort niemand. Die Taste **O** auf der Uhr schaltet ein „On Air“ nur auf "
      + "diesem einen Gerät; solange der Bildschirm das zentrale Signal zeigt, wirkt sie nicht.",
  },
  clock_sync: {
    title: "Wie genau ist die Anzeige?",
    text: "Die Uhr im Browser zeigt **Serverzeit**, nicht die oft ungenaue Uhr des Tablets. Dazu misst die Seite "
      + "wie NTP mit vier Zeitstempeln (Senden, Empfang am Server, Antwort vom Server, Empfang) fünfmal den "
      + "Versatz; die Messung mit der kürzesten Laufzeit (RTT) gewinnt, weil sie am wenigsten gewartet hat. "
      + "Schlimmstenfalls liegt sie um die halbe Laufzeit daneben – das ist das „± …“ hinter „Anzeige“. Im LAN "
      + "sind das wenige Millisekunden, über WLAN mit Stromsparmodus auch mal 50 ms. Dazu kommt die Genauigkeit "
      + "des Servers selbst („Server ± …“, aus chronys Root Delay und Root Dispersion). Alle 60 s wird neu "
      + "abgeglichen.",
  },
  clock_public: {
    title: "Vollbild-Uhr ohne Anmeldung",
    text: "Normalerweise ist /clock wie das Dashboard geschützt. Eingeschaltet ist die Uhr samt /api/v1/time "
      + "**ohne Passwort** erreichbar – praktisch für einen Wandmonitor, auf dem du kein Passwort hinterlegen "
      + "willst (und einen API-Schlüssel in der Adresse solltest du nie verwenden: der landet in Proxy- und "
      + "Browser-Logs). Sichtbar ist dann nur Uhrzeit, Ampel, Genauigkeit, die Art der Quelle (GPS, NTP …), die Zeitzone des Servers, die Uhr-Profile, der Zustand des On-Air-Signals und eine angekündigte Schaltsekunde – "
      + "keine Namen, Adressen oder Einstellungen. Es ist trotzdem die erste offene Seite neben /healthz: Lass "
      + "es aus, wenn das Dashboard aus dem Internet erreichbar ist. Wer sich anmeldet, sieht auf /api/v1/time "
      + "zusätzlich den Namen der Quelle. Die Uhr antwortet über **jeden Namen**, z. B. auch über einen eigenen "
      + "DNS-Namen wie uhr.example.org – die Namensprüfung gegen DNS-Rebinding entfällt hier, weil eine fremde "
      + "Webseite darüber nur erfahren könnte, was ohnehin öffentlich ist (Zeit, Ampel, Genauigkeit, Art der "
      + "Quelle). Den Namen der Quelle gibt es ohne Anmeldung nur, wenn kein Passwort gesetzt ist und der Aufruf "
      + "über einen erlaubten Namen kommt (IP-Adresse, lokale Namen, „Erlaubte Namen“ bzw. WEB_ALLOWED_HOSTS). Alle anderen Seiten und die übrige API bleiben geprüft.",
  },
};

export const HELP_GROUP_UHR = {
  id: "uhrqualitaet",
  title: "Uhrqualität",
  keys: ["uq_page", "temp_freq", "temp_sensor", "temp_now", "temp_span", "temp_duration", "temp_correlation",
    "temp_scatter", "temp_history", "temp_candidates", "leap_overview", "leap_tai_utc", "leap_last", "leap_next",
    "leap_expiry", "leap_hash", "leap_future", "clock_page", "clock_sync", "clock_public", "clock_signal", "holdover", "holdover_hours",
    "holdover_limit", "holdover_network", "holdover_refs", "holdover_progress", "holdover_deviation", "holdover_drift",
    "holdover_result", "adev", "adev_best", "adev_hour", "adev_day", "adev_basis"],
};
