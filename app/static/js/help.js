import { HELP_HARDWARE, HELP_GROUP_HARDWARE } from "./help-hardware.js";
import { HELP_CLIENTS, HELP_GROUP_CLIENTS } from "./help-clients.js";
import { HELP_AUTOCAL, HELP_GROUP_AUTOCAL } from "./help-autocal.js";
import { HELP_DIAGNOSE, HELP_GROUP_DIAGNOSE } from "./help-diagnose.js";
import { HELP_API, HELP_GROUP_API } from "./help-api.js";
import { HELP_NOTIFY, HELP_GROUP_NOTIFY } from "./help-notify.js";
import { HELP_DNS, HELP_GROUP_DNS } from "./help-dns.js";
import { HELP_UHR, HELP_GROUP_UHR } from "./help-uhr.js";
import { HELP_UPDATE, HELP_GROUP_UPDATE } from "./help-update.js";
import { HELP_GNSS, HELP_GROUP_GNSS } from "./help-gnss.js";
import { HELP_WEB, HELP_GROUP_WEB } from "./help-web.js";
import { HELP_BACKUP, HELP_GROUP_BACKUP } from "./help-backup.js";
import { HELP_UMZUG, HELP_GROUP_UMZUG } from "./help-umzug.js";
import { HELP_AUTOPILOT, HELP_GROUP_AUTOPILOT } from "./help-autopilot.js";
import { HELP_BETRIEB, HELP_GROUP_BETRIEB } from "./help-betrieb.js";
import { HELP_FEHLER, HELP_GROUP_FEHLER } from "./help-fehler.js";

// Alle Erklärungen an einer Stelle. Die ⓘ-Knöpfe im Dashboard und die
// Hilfeseite nutzen dieselben Texte. **fett** und `code` werden formatiert.

export const HELP = {
  // ---------------------------------------------------------------- Übersicht und Diagramme
  overview_verdict: {
    title: "Gesamtzustand",
    text: "**Grün**: Die Uhr des Servers stimmt. **Gelb**: noch nicht synchron, Inselbetrieb oder ein Hinweis zum "
      + "Prüfen. **Rot**: Der Zeitdienst antwortet nicht oder ist gestört. **Dieses Gerät** vergleicht die Uhr deines "
      + "Geräts mit dem Server, der Wert bleibt im Browser. Einzelwerte stehen unter **Uhr & Hardware → Uhrqualität**.",
  },
  overview_flow: {
    title: "Zeitfluss",
    text: "Links die Quellen, rechts die Geräte, in der Mitte die letzten 24 Stunden als Uhr. Außen der Zustand: grün "
      + "in Ordnung, breiter und farbig bei Problemen. Innen je halbe Stunde ein Balken, ältere blasser. Rauten sind Ereignisse. "
      + "Punkte fließen nur, wo wirklich gemessen oder gefragt wird, 40-mal schneller als in echt.",
  },
  overview_day: {
    title: "Ein Tag, alles im Zusammenhang",
    text: "Alle Kurven und der Ring zeigen denselben Zeitpunkt. Zieh den Regler, fahr über eine Kurve oder tippe auf "
      + "**Tag abspielen**. Lücken heißen: keine Messung. Gepunktete Striche sind Ereignisse, der "
      + "durchgehende ist Mitternacht. Eine gestrichelte Grundlinie beim GPS-Signal heißt: kein Fix.",
  },
  overview_spread: {
    title: "Streuung je Quelle",
    text: "Messwerte der letzten 24 Stunden. Je schmaler der Hügel, desto gleichmäßiger misst die Quelle. „±“ nennt die halbe Breite, in der die mittlere "
      + "Hälfte der Werte liegt. Liegt eine Quelle weit neben den anderen, steht statt des Hügels ein Pfeil mit dem Wert.",
  },
  overview_temp: {
    title: "Temperatur und Gang",
    text: "Jeder Punkt sind 5 Minuten: waagerecht die Temperatur, senkrecht der Gang in ppm. 0,01 ppm je Grad sind bei 10 Grad "
      + "Unterschied rund 9 ms am Tag. Einen Zusammenhang nennt ntp-gui erst ab 12 Stunden Messwerten, 2 Grad Unterschied "
      + "und einer Korrelation ab 0,7.",
  },
  overview_week: {
    title: "Anfragen je Stunde",
    text: "Jede Zeile ist ein Tag, jede Spalte eine Stunde in der Zeit des Servers. Je kräftiger das Feld, desto mehr "
      + "Anfragen je Minute. Gestrichelte Felder: keine Messung.",
  },
  overview_hints: {
    title: "Hinweise",
    text: "Zeigt, was gerade Aufmerksamkeit braucht. **Rot** ist eine Störung, **gelb** eine Warnung. Offen steht "
      + "nur der dringendste, „anzeigen“ öffnet alle weiteren. „Details“ zeigt die ganze Erklärung. Ist etwas erledigt, verschwindet der "
      + "Hinweis von selbst.",
  },
  overview_best_source: {
    title: "Ausgewählte Quelle",
    text: "Die Zeitquelle, der chrony gerade folgt (Zeichen `*`), mit ihrer letzten gemessenen Abweichung. "
      + "Quellen mit `+` werden mitgemittelt. Jeder Wechsel steht im Ereignisprotokoll.",
  },
  overview_restarts: {
    title: "Neustarts der Dienste",
    text: "„2× neu“ heißt: Der Dienst hat sich seit dem Containerstart zweimal beendet und wurde neu gestartet. "
      + "Nach dem Umstecken eines GPS-Empfängers ist das normal. Steigt die Zahl ständig, nennt das Log auf "
      + "der Seite „Diagnose“ den Grund.",
  },
  auto_restarts: {
    title: "Automatische Neustarts",
    text: "Ändert die GPS-Automatik einen Wert, muss chronyd neu starten. ntp-gui sammelt solche Änderungen zwei "
      + "Minuten und erlaubt **höchstens 4 Neustarts in 24 Stunden**. Nur ein größer werdender möglicher "
      + "GPS-Fehler darf bis zu 4 weitere auslösen. Während eines Freilauf-Tests wartet die Änderung. Ist "
      + "keiner deiner anderen Server bereit, wartet sie höchstens 30 Minuten. Was du selbst speicherst, wirkt sofort.",
  },
  overview_events: {
    title: "Letzte Ereignisse",
    text: "Die fünf neuesten Einträge aus dem Ereignisprotokoll, zum Beispiel Quellenwechsel, GPS-Ausfälle oder "
      + "Neustarts. Alle Ereignisse der letzten 90 Tage findest du auf der Seite „Diagnose“.",
  },
  timeline: {
    title: "Letzte 24 Stunden",
    text: "Jeder Abschnitt steht für 5 Minuten. **Grün**: synchron. **Gelb**: Abweichung ab 5 ms. **Rot**: ab 50 "
      + "ms oder chronyd antwortet nicht. **Blau**: Freilauf ohne Quelle. **Grau**: keine Daten. Die Symbole "
      + "darüber sind Ereignisse. Tippe auf das Band, um Quelle, Abweichung und Satellitenzahl zu diesem "
      + "Zeitpunkt zu sehen. Die Knöpfe darunter blenden Ereignisarten aus. Alles bleibt auf dem Server.",
  },
  daily_report: {
    title: "Tagesbericht",
    text: "Zeigt, wie gut der Server gestern lief, von 0 bis 24 Uhr. **Synchron**: Zeit mit Quelle und unter 50 "
      + "ms Abweichung. **Schlechtester Wert**: größte Abweichung. **Geräte**: höchste Zahl gleichzeitig "
      + "bekannter Clients. **GPS nutzbar**: Stunden mit Fix. Zeiten ohne Messwerte zählen nicht mit. Der "
      + "Bericht wird nirgendwohin geschickt.",
  },
  chart_markers: {
    title: "Ereignisse in Diagrammen",
    text: "Senkrechte Linien markieren Ereignisse: Quellenwechsel (⇄), GPS-Ausfall (◎), Neustart (↻), Spannung "
      + "am Raspberry Pi (π), PTP (P) und andere Warnungen (!). Zeige darauf oder tippe, um den Text zu lesen. "
      + "Eine Zahl steht für mehrere Ereignisse dicht beieinander. Welche Arten erscheinen, wählst du auf der "
      + "Übersicht unter der Zeitleiste.",
  },
  number_format: {
    title: "Zahlen und Einheiten",
    text: "**ms** sind Tausendstel, **µs** Millionstel und **ns** Milliardstel einer Sekunde. **ppm** heißt "
      + "„Teile pro Million“: Geht eine Uhr um 1 ppm falsch, sind das 86 ms pro Tag.",
  },
  chart_stats: {
    title: "Diagramme lesen",
    text: "Oben stehen der aktuelle Wert sowie Minimum, Maximum und Mittelwert (Ø). Der Verlauf speichert "
      + "Mittelwerte; „jetzt“ ist ein Rohwert und kann außerhalb liegen. Tippe ins Diagramm, um den genauen "
      + "Wert zu sehen. ▲ und ▼ markieren abgeschnittene Spitzen; sie zählen nicht mit. **Graue Streifen** "
      + "sind Zeiten ohne Messwerte. Gelbe und rote Flächen zeigen zu große Werte.",
  },
  // ---------------------------------------------------------------- Grundlagen
  ntp: {
    title: "NTP – Network Time Protocol",
    text: "Das Standardprotokoll, mit dem fast jedes Gerät seine Uhr stellt. Ein Client fragt einen Server nach "
      + "der Zeit und rechnet die Laufzeit der Pakete heraus. Üblich sind im LAN **0,1–1 ms** Genauigkeit, "
      + "über das Internet **1–50 ms**.",
  },
  services: {
    title: "Dienste im Container",
    text: "Im Container laufen **chronyd** (Zeitdienst) und das Dashboard, je nach Einstellung auch **gpsd**, "
      + "**ptp4l** und **phc2sys**. Fällt ein optionaler Dienst aus, startet er nach einer Pause neu; NTP "
      + "läuft weiter. Fällt chronyd oder das Dashboard aus, startet der ganze Container neu. „aus“ heißt: "
      + "nicht eingeschaltet.",
  },
  chronyd: {
    title: "Zeitdienst (chronyd)",
    text: "**chronyd** stellt die Uhr und verteilt die Zeit im LAN. Antwortet es nicht, startet es gerade neu "
      + "oder ist abgestürzt. Dann bekommen die Clients keine Zeit; das Container-Log nennt den Grund.",
  },
  reference: {
    title: "Referenz",
    text: "Die Quelle, nach der sich die Systemuhr gerade richtet. Bei einem Server steht hier seine IP-Adresse, "
      + "bei einer Referenzuhr ein Name wie `GPS` oder `PPS`. Ist das Feld leer oder steht dort `7F7F0101` "
      + "(LOCAL), läuft der Server im Inselbetrieb.",
  },
  ref_time: {
    title: "Referenzzeit",
    text: "Zeitpunkt der letzten Messung, mit der chrony die Uhr korrigiert hat. Normal sind wenige Sekunden bis "
      + "Minuten. Liegt sie Stunden zurück, kommt keine Quelle mehr durch; prüfe dann die Zeitquellen.",
  },
  stratum: {
    title: "Stratum",
    text: "Zahl der Schritte bis zu einer echten Referenzuhr. **0** ist die Referenz selbst, etwa GPS. **1** ist "
      + "ein Server direkt daran. Wer diesen fragt, hat Stratum 2. Kleiner ist meist besser, sagt aber nichts "
      + "Genaues über die Genauigkeit. **16** heißt: nicht synchronisiert.",
  },
  system_offset: {
    title: "Abweichung der Systemuhr",
    text: "So weit weicht die Uhr dieses Servers gerade von der gewählten Referenz ab. chrony gleicht das "
      + "langsam aus. **Negativ** heißt: Die Systemuhr geht vor. Unter 1 ms ist für ein Heimnetz sehr gut; mit "
      + "GPS und PPS sind es Mikrosekunden.",
  },
  rms_offset: {
    title: "RMS-Abweichung",
    text: "Langfristiger Mittelwert der Abweichung (quadratisches Mittel). Er zeigt, wie ruhig die Uhr läuft; "
      + "ein einzelner Ausreißer ändert ihn kaum.",
  },
  frequency: {
    title: "Frequenzfehler",
    text: "So viel geht der Quarz des Rechners von Natur aus falsch; chrony gleicht es laufend aus. 1 ppm sind "
      + "86 ms pro Tag, bis ±100 ppm ist normal. Wichtig ist ein stabiler Wert. Große Sprünge deuten auf "
      + "Temperaturschwankungen oder ein zweites Programm hin, das die Uhr stellt.",
  },
  skew: {
    title: "Skew",
    text: "Unsicherheit beim Frequenzfehler, in ppm. Kleiner ist besser. Nach dem Start ist der Wert hoch und "
      + "sinkt mit jeder Messung.",
  },
  root_delay: {
    title: "Root Delay",
    text: "Laufzeit der Pakete hin und zurück bis zur Referenzuhr, über alle Zwischenstationen. Über das "
      + "Internet sind 5–50 ms üblich, mit GPS fast null.",
  },
  root_dispersion: {
    title: "Root Dispersion",
    text: "Summe aller Messunsicherheiten bis zur Referenzuhr. Sie wächst, solange keine neue Messung kommt.",
  },
  uncertainty: {
    title: "Größter möglicher Fehler",
    text: "So weit kann die Uhr dieses Servers höchstens von der echten Zeit (UTC) abweichen. Berechnet aus "
      + "halber Root Delay plus Root Dispersion. Über das Internet sind es einige Millisekunden, mit GPS und "
      + "PPS Mikrosekunden.",
  },
  leap: {
    title: "Schaltsekunden-Status",
    text: "„Normal“ ist der Regelfall. „Schaltsekunde wird eingefügt“ oder „entfernt“ kündigt eine Schaltsekunde "
      + "zum Monatsende an. „Nicht synchron“ heißt: noch keine gültige Zeit. Die Clients bekommen diesen "
      + "Status mitgeteilt.",
  },
  leap_source: {
    title: "Quelle der Schaltsekunden",
    text: "chrony liest angekündigte Schaltsekunden aus der Datei **leap-seconds.list** und gibt sie an die "
      + "Clients weiter. Fehlt eine Ankündigung, können Uhren danach um eine Sekunde falsch gehen. Die Liste "
      + "kommt mit jedem Image-Update; eine eigene kannst du unter `/config` ablegen.",
  },
  update_interval: {
    title: "Aktualisierungsintervall",
    text: "Sekunden zwischen den letzten beiden Korrekturen der Uhr. Nach dem Start sind es wenige, später meist "
      + "64–1024. Ein großer Wert ist kein Fehler: Die Uhr läuft dann stabil.",
  },
  island: {
    title: "Inselbetrieb (local stratum)",
    text: "Ist keine Quelle erreichbar, verteilt der Server seine eigene Uhrzeit weiter, mit schlechtem Stratum "
      + "(Standard 10). So bleiben die Geräte im LAN untereinander gleich. **Vorsicht:** Die Zeit gilt als "
      + "gültig, kann aber langsam falsch werden. Stehen öffentliche Adressen unter „Erlaubte Netze“, ist der "
      + "Inselbetrieb deshalb standardmäßig **aus**. Kommt eine echte Quelle zurück, gilt wieder sie.",
  },
  local_orphan: {
    title: "Zwei Server als gegenseitiger Ersatz (Orphan)",
    text: "Nur für genau zwei Server. Für mehr nimm **Gemeinsame Zeit**. Beide tragen sich gegenseitig als Quelle "
      + "ein. Fallen alle echten Quellen aus, einigen sie sich auf **eine** Zeit. Nötig sind der Inselbetrieb und "
      + "auf beiden dasselbe Stratum dafür.",
  },
  shared_time: {
    title: "Gemeinsame Zeit",
    text: "Fallen alle Quellen aus, folgen deine Server dem mit dem kleinsten Platz. Geräte bekommen dann eine "
      + "gemeinsame, aber **ungeprüfte** Zeit. Nötig ist „Auch ohne Quelle Zeit ausliefern“. **Vorsicht:** Starten "
      + "alle Server ohne Internet und GPS neu, liefert keiner Zeit. Speichern startet chronyd neu; Platz 1 schweigt "
      + "danach während eines Ausfalls.",
  },
  minsources: {
    title: "Mindestzahl der Quellen",
    text: "chrony stellt die Uhr erst, wenn so viele Quellen dieselbe Zeit nennen. Mit 2 oder 3 kann eine "
      + "einzelne falsche Quelle die Uhr nicht verstellen. Es müssen aber auch so viele erreichbar sein.",
  },
  dhcp42: {
    title: "DHCP Option 42",
    text: "Teilt den Geräten im Netz diesen Zeitserver automatisch mit. Trage dazu im DHCP-Server, meist dem "
      + "Router, bei Option 42 „NTP-Server“ die Adresse dieses Servers ein. Geräte übernehmen sie beim "
      + "nächsten Verbinden. Windows ignoriert die Option und braucht eine Gruppenrichtlinie oder `w32tm`.",
  },

  setup: {
    title: "Einrichtung",
    text: "Führt dich in fünf Schritten durch Hardware, Zeitquellen, GPS, Adresse für die Clients und "
      + "Benachrichtigung. Jeder Schritt ist freiwillig; geändert wird nur, was du mit „Übernehmen“ "
      + "bestätigst. Du findest den Assistenten unter **Einstellungen → Einrichtung**. Ohne dein Zutun wird nichts "
      + "verschickt.",
  },

  // ------------------------------------------------------------ Quellenliste
  source_type: {
    title: "Typ der Quelle",
    text: "**server**: ein einzelner NTP-Server. **pool**: ein Name für mehrere Server, von denen chrony einige "
      + "nutzt. **peer**: ein gleichrangiger Server; beide gleichen sich ab. **refclock**: eine direkt "
      + "angeschlossene Uhr wie GPS, PPS oder die PTP-Uhr der Netzwerkkarte.",
  },
  poll: {
    title: "Abfrageintervall",
    text: "So oft fragt chrony diese Quelle. Läuft die Uhr stabil, werden die Abstände länger, bis zu 17 "
      + "Minuten. Das schont die Server. Referenzuhren liest es alle paar Sekunden.",
  },
  reach: {
    title: "Erreichbarkeit",
    text: "Anteil der **letzten acht** Anfragen, die beantwortet wurden. Einzelne Lücken sind unkritisch. Bei 0 "
      + "% antwortet die Quelle nicht: Prüfe den Namen (DNS), die Firewall (Port 123/udp) und den Server "
      + "selbst.",
  },
  last_rx: {
    title: "Letzter Empfang",
    text: "Zeit seit der letzten gültigen Antwort dieser Quelle. Normal ist etwa ein Abfrageintervall. Deutlich "
      + "mehr heißt: Es kommen keine Antworten mehr an.",
  },
  source_report: {
    title: "Quellen-Bewertung",
    text: "Zeigt, wie gut jede Quelle in den letzten 7 oder 30 Tagen war. Berechnet wird stündlich aus dem "
      + "gespeicherten Verlauf, ohne zusätzliche Abfragen; nichts geht hinaus. Es braucht mindestens eine "
      + "Stunde Verlauf. Auffälliges erscheint als Info in der Übersicht. ntp-gui ändert deine Quellen nicht. "
      + "Abrufbar auch unter `GET /api/v1/sources/report?days=7`.",
  },
  report_grade: {
    title: "Note der Quelle",
    text: "Von **1** (sehr gut) bis **5** (mangelhaft). Der schlechteste Einzelwert bestimmt die Note; darunter "
      + "steht der Grund. Note 5 gibt es zum Beispiel unter 50 % Erreichbarkeit oder über 10 ms Versatz. Bei "
      + "Referenzuhren wie GPS und PPS zählen Versatz und Streuung nicht mit.",
  },
  report_reach: {
    title: "Erreichbar im Zeitraum",
    text: "Anteil der Zeit, in der es Messwerte dieser Quelle gab. Gezählt wird vom ersten bis zum letzten "
      + "Auftreten der Quelle. Zeiten, in denen ntp-gui nicht lief, zählen nicht.",
  },
  report_used: {
    title: "Ausgewählt und kombiniert",
    text: "Anteil der Zeit, in der chrony die Quelle **ausgewählt** (`*`) oder mit anderen **kombiniert** (`+`) "
      + "hat. Der Rest war Reserve, unbrauchbar oder ohne Messung.",
  },
  report_bad: {
    title: "Falsch oder unruhig",
    text: "Anteil der Zeit, in der die Quelle unbrauchbar war. **Geht falsch** (`x`): Sie passte nicht zur "
      + "Mehrheit. **Zu unruhig** (`~`): Die Werte schwankten zu stark. Einzelne Minuten sind normal. Bleibt "
      + "der Anteil über Tage hoch, ersetze die Quelle.",
  },
  report_offset: {
    title: "Versatz zu den anderen",
    text: "Typische Abweichung vom Median der Netzquellen. Der Vergleich braucht mindestens **drei** Netzquellen "
      + "gleichzeitig, sonst steht **–** da. Über 1 ms ist auffällig. Ursache ist meist ein ungenauer Server "
      + "oder ein ungleicher Hin- und Rückweg, etwa bei Mobilfunk oder VPN.",
  },
  report_iqr: {
    title: "Streuung im Zeitraum",
    text: "So stark schwankt der Versatz der Quelle über die Zeit; die mittlere Hälfte aller Werte liegt in "
      + "diesem Bereich. Klein heißt: Sie läuft gleichmäßig. Kurze Schwankungen einzelner Pakete zeigt der "
      + "Wert „Jitter“.",
  },
  report_gaps: {
    title: "Lücken im Zeitraum",
    text: "So oft lieferte die Quelle mindestens 5 Minuten lang keine Messung; dahinter steht die längste Lücke. "
      + "Viele kurze Lücken deuten auf verlorene Pakete oder eine Begrenzung beim Anbieter hin, lange auf "
      + "einen Ausfall.",
  },
  source_offset: {
    title: "Offset der Quelle",
    text: "Unterschied zwischen dieser Quelle und der Systemuhr bei der letzten Messung. **Positiv** heißt: Die "
      + "Systemuhr geht vor. Ein unkalibriertes USB-GPS weicht typisch um einige Dutzend Millisekunden ab. "
      + "**–** heißt: kein Messwert; das Diagramm hat dann eine Lücke.",
  },
  jitter: {
    title: "Jitter (Streuung)",
    text: "So stark schwanken die Messwerte dieser Quelle. Kleiner ist besser. Üblich sind 0,1–5 ms bei "
      + "Internet-Servern, 1–5 ms bei USB-GPS und wenige Mikrosekunden mit PPS.",
  },
  interval: {
    title: "Vertrauensbereich",
    text: "In diesem Bereich liegt laut der Quelle die echte Zeit. chrony sucht die Überschneidung der meisten "
      + "Quellen. Wer außerhalb liegt, geht falsch und wird ignoriert. Ist der Bereich sehr breit, zählt die "
      + "Quelle nicht mit.",
  },
  samples: {
    title: "Messwerte",
    text: "Zahl der Messungen, mit denen chrony diese Quelle gerade beurteilt, und ihr Zeitraum. Mehr Werte "
      + "geben eine sicherere Schätzung.",
  },
  score: {
    title: "Bewertung",
    text: "So gut bewertet chrony die Quelle im Vergleich zu den anderen. Kleiner ist besser. Der Wert "
      + "verhindert ständiges Wechseln zwischen ähnlich guten Quellen.",
  },
  hostname_vs_ip: {
    title: "Name und Adresse",
    text: "chrony arbeitet mit IP-Adressen; der Name stammt aus deinen Einstellungen. Bei einem Pool steht jede "
      + "Zeile für einen anderen Server.",
  },

  // ---------------------------------------------------------- Auswahl-Zustände
  state_best: {
    title: "Ausgewählt (*)",
    text: "Die beste Quelle. Nach ihr richtet chrony die Uhr.",
  },
  state_combined: {
    title: "Kombiniert (+)",
    text: "Eine gute Quelle, die chrony zusammen mit der ausgewählten mittelt. Mehrere davon machen die Zeit "
      + "stabiler.",
  },
  state_not_combined: {
    title: "Nicht kombiniert (−)",
    text: "Die Quelle ist erreichbar, aber deutlich ungenauer als die besten. Sie bleibt Reserve; das ist kein "
      + "Fehler. Die Spalte „Grund“ nennt Details. Ab Platz 2 bei „Gemeinsame Zeit“ mittelt chrony nie, dann stehen "
      + "hier auch gute Quellen.",
  },
  state_falseticker: {
    title: "Geht falsch (x)",
    text: "Die Quelle widerspricht der Mehrheit; chrony ignoriert sie. Der Fachbegriff dafür ist „Falseticker“. "
      + "Bei einem USB-GPS fehlt meist nur die Kalibrierung. Bei einem Server warte kurz ab und ersetze ihn, "
      + "wenn es so bleibt.",
  },
  state_jittery: {
    title: "Zu unruhig (~)",
    text: "Die Messwerte schwanken zu stark, um die Quelle zu nutzen. Häufige Ursachen sind überlastete "
      + "Leitungen und WLAN.",
  },
  state_unreachable: {
    title: "Nicht erreichbar (?)",
    text: "Die Quelle hat zuletzt keine gültige Antwort geliefert. Prüfe: Lässt sich der Name auflösen? Ist Port "
      + "123/udp nach außen offen? Liefert eine angeschlossene Referenzuhr Daten?",
  },
  select_reason: {
    title: "Grund",
    text: "Warum chrony eine Quelle gerade nutzt oder nicht, direkt aus `chronyc selectdata`. Nur "
      + "**ausgewählte** (`*`) und **kombinierte** (`+`) Quellen fließen in die Zeit ein. Das ⓘ in jeder Zeile "
      + "erklärt den jeweiligen Grund.",
  },
  select_options: {
    title: "Optionen der Quelle",
    text: "**prefer**: erste Wahl, solange die Quelle plausibel ist. **noselect**: nur messen, nie nutzen. "
      + "**trust**: gilt immer als richtig, auch gegen die Mehrheit. **require**: Ohne diese Quelle wird die "
      + "Uhr nicht gestellt. „keine“ ist der Normalfall.",
  },
  server_reference: {
    title: "Referenz des Servers",
    text: "Woher dieser Server selbst seine Zeit hat. Eine IP-Adresse heißt: Er fragt einen anderen Zeitserver. "
      + "Ein Name wie `GPS`, `PPS` oder `DCF` heißt: Er hängt direkt an einer Referenzuhr. So erkennst du "
      + "Quellen mit derselben Herkunft.",
  },
  sel_noselect: {
    title: "Nur beobachten (N)",
    text: "Die Quelle wird gemessen und angezeigt, aber nie genutzt. Das stellt die Option `noselect` ein, etwa "
      + "zum Vergleichen oder Kalibrieren.",
  },
  sel_unsynchronised: {
    title: "Quelle nicht synchron (s)",
    text: "Die Quelle meldet, dass sie selbst keine gültige Zeit hat. Warte ab oder nimm eine andere.",
  },
  sel_missing_samples: {
    title: "Zu wenige Messwerte (M)",
    text: "Für eine Bewertung fehlen noch Messungen. Kurz nach dem Start ist das normal.",
  },
  sel_distance: {
    title: "Zu unsicher (d)",
    text: "Der größte mögliche Fehler der Quelle (Root Distance) liegt über dem erlaubten Wert `maxdistance`.",
  },
  sel_large_distance: {
    title: "Unsicherheit zu groß (D)",
    text: "Die Quelle ist plausibel, ihr möglicher Fehler ist aber viel größer als bei der besten. Darum nutzt "
      + "chrony sie nicht. Typisch ist das für ein GPS mit dem Standard-Delay von 0,2 s: chrony rechnet dann "
      + "mit bis zu 100 ms Fehler. Nach der Kalibrierung kannst du einen vorgeschlagenen kleineren Delay "
      + "übernehmen.",
  },
  sel_jittery: {
    title: "Zu unruhig (~)",
    text: "Die Messwerte der Quelle schwanken zu stark. Typisch ist das bei Mobilfunk oder WLAN; meist erholt es "
      + "sich von selbst.",
  },
  sel_waits_others: {
    title: "Wartet auf andere (w/W)",
    text: "chrony braucht erst Messwerte weiterer Quellen, zum Beispiel wegen der eingestellten Mindestzahl der "
      + "Quellen.",
  },
  sel_stale: {
    title: "Veraltet (S)",
    text: "Die letzte Messung ist zu alt und zählt nicht mehr.",
  },
  sel_orphan: {
    title: "Gegenseitiger Ersatz (O)",
    text: "Die Quelle ist ein Server im gegenseitigen Ersatz (Orphan) und wird gerade nicht gewählt. Den "
      + "gemeinsamen Takt gibt ein anderer Server vor.",
  },
  sel_not_trusted: {
    title: "Nicht vertrauenswürdig (T)",
    text: "Die Quelle passt nicht zu denen, die du mit `trust` markiert hast. chrony nutzt sie deshalb nicht.",
  },
  sel_not_preferred: {
    title: "Nicht bevorzugt (P)",
    text: "Eine andere Quelle ist mit `prefer` als erste Wahl markiert. Fällt sie aus, springt diese hier ein.",
  },
  sel_waits_update: {
    title: "Wartet auf Messung (U)",
    text: "Seit der letzten Auswahl kam keine neue Messung dieser Quelle.",
  },
  sel_falseticker: {
    title: "Geht falsch (x)",
    text: "Die Quelle widerspricht der Mehrheit und wird ignoriert. Bei einem USB-GPS fehlt fast immer der "
      + "passende Offset; dann hilft die Kalibrierung.",
  },
  sel_best: {
    title: "Ausgewählt (*)",
    text: "Die beste verfügbare Quelle. Nach ihr richtet sich die Systemuhr. Dieser Server hat ein Stratum mehr "
      + "als sie.",
  },
  sel_combined: {
    title: "Kombiniert (+)",
    text: "Fast so gut wie die ausgewählte Quelle und wird mit ihr gemittelt. Das macht die Zeit ruhiger.",
  },
  sel_not_combined: {
    title: "Nicht kombiniert (−)",
    text: "Plausibel, aber deutlich ungenauer als die besten. Die Quelle bleibt Reserve und springt ein, wenn "
      + "eine bessere ausfällt. Ab Platz 2 bei „Gemeinsame Zeit“ stehen hier auch gute Quellen.",
  },

  // ---------------------------------------------------------- NTP-Details
  peer_delay: {
    title: "Paketlaufzeit (Peer Delay)",
    text: "So lange braucht eine Anfrage zum Server und zurück. Sind Hin- und Rückweg ungleich lang, entsteht "
      + "ein Fehler von höchstens der halben Laufzeit.",
  },
  peer_dispersion: {
    title: "Peer Dispersion",
    text: "Geschätzter Messfehler dieser einzelnen Messung.",
  },
  response_time: {
    title: "Antwortzeit des Servers",
    text: "So lange hat der Server zum Antworten gebraucht. Die Zeit ist aus der Laufzeit schon herausgerechnet.",
  },
  precision: {
    title: "Präzision",
    text: "So fein löst die Uhr des Servers auf, angegeben als Zweierpotenz. −25 sind etwa 30 ns.",
  },
  jitter_asymmetry: {
    title: "Asymmetrie des Jitters",
    text: "Zeigt, ob Schwankungen eher auf dem Hinweg (−) oder Rückweg (+) entstehen. Werte nahe ±0,5 deuten auf "
      + "eine einseitig belastete Leitung hin, etwa einen ausgelasteten Upload.",
  },
  ntp_tests: {
    title: "NTP-Prüfungen",
    text: "chrony prüft jede Antwort mit zehn Tests. „10/10“ heißt: alles in Ordnung. Fällt ein Test durch, wird "
      + "die Antwort verworfen.",
  },
  interleaved: {
    title: "Interleaved-Modus",
    text: "Der Server liefert den genauen Sendezeitpunkt erst im nächsten Paket nach. Das hilft vor allem mit "
      + "Zeitstempeln der Netzwerkkarte.",
  },
  timestamping: {
    title: "Zeitstempel",
    text: "Wer den Sende- und Empfangszeitpunkt festhält: **Daemon** (das Programm, ungenau), **Kernel** "
      + "(Betriebssystem, üblich) oder **Hardware** (die Netzwerkkarte, am genauesten).",
  },
  packets: {
    title: "Pakete",
    text: "Gesendete Anfragen und empfangene Antworten. Davon sind einige gültig, und nur die guten nutzt chrony "
      + "für die Zeit.",
  },

  // ---------------------------------------------------------------- NTS
  nts: {
    title: "NTS – Network Time Security",
    text: "Schützt NTP davor, dass jemand unterwegs eine falsche Zeit unterschiebt. Client und Server tauschen "
      + "per TLS (TCP-Port **4460**) Schlüssel aus; danach ist jedes Paket prüfbar echt. Die Genauigkeit "
      + "bleibt gleich. Für deine Zeitquellen ist NTS sehr zu empfehlen, zum Beispiel mit `ptbtime1.ptb.de`, "
      + "`time.cloudflare.com` oder `nts.netnod.se`.",
  },
  nts_server: {
    title: "NTS für eigene Clients",
    text: "Dieser Server kann gesicherte Zeit auch selbst anbieten. Das braucht ein TLS-Zertifikat, dem die "
      + "Clients vertrauen, und Clients mit NTS, etwa chrony oder NTPsec. **Windows und macOS können kein "
      + "NTS.** Normales NTP läuft weiter. Im Heimnetz lohnt es sich selten.",
  },
  nts_authenticated: {
    title: "Authentifiziert",
    text: "**ja**: Die letzte Antwort war nachweislich echt. **nein** bei einer NTS-Quelle: Der "
      + "Schlüsselaustausch hat noch nicht geklappt. chrony nutzt die Quelle dann nicht und weicht auch nicht "
      + "auf ungeschütztes NTP aus.",
  },
  nts_server_files: {
    title: "Zertifikat und Schlüssel",
    text: "Der NTS-Server braucht ein TLS-Zertifikat und den passenden privaten Schlüssel als PEM-Dateien. Am "
      + "einfachsten liegen sie unter `/config`; der Container muss sie lesen können. Fehlt eine Datei, "
      + "startet chrony ohne NTS-Server; normales NTP läuft weiter. Die Clients müssen dem Zertifikat "
      + "vertrauen: Nimm ein öffentliches oder hinterlege deine eigene Zertifizierungsstelle auf den Geräten.",
  },
  nts_own_ca: {
    title: "Zertifikat für NTS",
    text: "ntp-gui kann eine eigene kleine Zertifizierungsstelle anlegen und damit das Zertifikat ausstellen. "
      + "Jedes Gerät braucht einmal deren Datei und vertraut dann diesem Server. Spiel sie nur in chrony ein, "
      + "nicht ins System oder in den Browser. Hast du schon ein Zertifikat vom Reverse Proxy, nimm das: "
      + "Dann brauchen die Geräte nichts.",
  },
  nts_cert_expiry: {
    title: "Gültigkeit des Zertifikats",
    text: "Ist das Zertifikat abgelaufen, bekommen die Clients keine gesicherte Zeit mehr. Die Übersicht warnt "
      + "ab 21 Tagen Restlaufzeit, bei kurzlebigen Zertifikaten später. Benachrichtigungen kommen bei 30, 14, "
      + "7 und 1 Tag sowie bei Ablauf, aber nur, wenn die Erneuerung überfällig ist. Ein erneuertes Zertifikat "
      + "übernimmt ntp-gui nach etwa einer Minute von selbst.",
  },
  nts_cert_chain: {
    title: "Zertifikatskette",
    text: "Zahl der Zertifikate in der Datei. Bei einer öffentlichen Zertifizierungsstelle gehört das "
      + "Zwischenzertifikat dazu, sonst lehnen viele Clients die Verbindung ab. Nimm bei Let's Encrypt deshalb "
      + "`fullchain.pem` statt `cert.pem`. Bei einer eigenen Zertifizierungsstelle ohne Zwischenstufe reicht "
      + "ein Zertifikat.",
  },
  nts_cert_subject: {
    title: "Name im Zertifikat",
    text: "Für diese Namen gilt das Zertifikat. Clients müssen den Server unter genau einem davon eintragen, zum "
      + "Beispiel `server ntp.example.org nts`. Mit der IP-Adresse oder einem anderen Namen schlägt die "
      + "Prüfung fehl.",
  },
  nts_server_name: {
    title: "Servername für Clients",
    text: "Unter diesem Namen erreichen die Clients den NTS-Server. Wichtig ist er hinter einem Reverse Proxy "
      + "oder einer Portweiterleitung. Er **muss im Zertifikat stehen**, sonst lehnen die Clients die "
      + "Verbindung ab. `*.example.com` deckt genau eine Ebene ab. Der Port steht nur dabei, wenn er nicht "
      + "4460 ist.",
  },
  nts_cert_issuer: {
    title: "Aussteller des Zertifikats",
    text: "Wer das Zertifikat unterschrieben hat. Bekannten Ausstellern wie Let's Encrypt vertrauen Clients "
      + "automatisch. Steht hier derselbe Name wie im Zertifikat, ist es **selbst signiert**. Dann musst du es "
      + "auf jedem Client als vertrauenswürdig hinterlegen, sonst schlägt NTS fehl.",
  },
  nts_ke_server: {
    title: "NTS-KE-Verbindungen",
    text: "So oft haben Clients seit dem Start von chrony einen Schlüssel geholt (TCP-Port 4460). Die Zahl "
      + "bleibt klein, weil sie selten einen neuen brauchen. **Abgelehnt** zählt verworfene Verbindungen, "
      + "meist wegen zu vieler gleichzeitig.",
  },
  nts_auth_packets: {
    title: "Gesicherte Anfragen",
    text: "Zahl der beantworteten NTP-Anfragen mit gültigem NTS-Nachweis. Steht hier 0, obwohl Clients NTS "
      + "nutzen sollen, scheitert dort der Schlüsselaustausch oder sie fragen ohne NTS.",
  },
  nts_cookies: {
    title: "NTS-Cookies",
    text: "Vorrat an Einmal-Kennungen für gesicherte Anfragen. Jede Anfrage verbraucht eine, jede Antwort bringt "
      + "eine neue. 8 ist voll. Bei 0 muss chrony den Schlüsselaustausch wiederholen.",
  },
  nts_ke: {
    title: "Schlüsselaustausch (NTS-KE)",
    text: "Zeitpunkt und Zahl der Versuche beim letzten Schlüsselaustausch. Schlägt er wiederholt fehl, ist "
      + "meist TCP-Port 4460 gesperrt. Oder die Uhr geht so falsch, dass das Zertifikat ungültig erscheint.",
  },
  nocerttimecheck: {
    title: "Zertifikatszeit beim Start",
    text: "Erlaubt beim ersten Abgleich Zertifikate, die nach der eigenen Uhr noch nicht oder nicht mehr gültig "
      + "sind. Das braucht ein Rechner ohne Echtzeituhr, etwa ein älterer Raspberry Pi: Er startet mit "
      + "falscher Zeit und würde sonst jedes Zertifikat ablehnen.",
  },

  // ---------------------------------------------------------------- GPS
  gps: {
    title: "GPS als Zeitquelle",
    text: "GPS-Satelliten senden die Zeit ihrer Atomuhren. Mit einem Empfänger bekommt dieser Server die Zeit "
      + "ohne Internet und wird zum **Stratum-1-Server**.",
  },
  gps_value: {
    title: "GPS mit und ohne PPS",
    text: "**Ohne PPS**, etwa USB-Empfänger wie der VK-162: nach der Kalibrierung etwa 1–10 ms genau. Der "
      + "Vorteil ist die Zeit ohne Internet und ohne fremde Server. Bei Mobilfunk oder Satelliteninternet ist "
      + "sie oft besser als NTP. **Mit PPS** (Sekundenimpuls über GPIO oder seriell): unter 1 µs genau. Das "
      + "brauchst du für genaues PTP.",
  },
  gps_offset: {
    title: "Offset für USB-GPS",
    text: "Ein USB-GPS meldet die Zeit verspätet, typisch um 20–150 ms. Die Verspätung ist je Empfänger ziemlich "
      + "konstant; der Offset gleicht sie aus. Ermittelt wird er durch Vergleich mit guten Zeitservern. Die "
      + "automatische Kalibrierung (Standard) erledigt das nach mindestens 6 Stunden Messung.",
  },
  gps_delay: {
    title: "Angenommene Unsicherheit (Delay)",
    text: "So ungenau schätzt chrony die GPS-Zeit ein; Standard sind **0,2 s**. Damit bleibt ein GPS Reserve, "
      + "solange gute Server erreichbar sind. Der Wert darf nie kleiner sein als die echte Streuung, sonst "
      + "folgt chrony einem ungenauen GPS. Ohne PPS bestimmt ntp-gui ihn standardmäßig selbst aus der Messung.",
  },
  gps_recalibrate: {
    title: "Wann neu kalibrieren?",
    text: "Nach einem Wechsel von Empfänger, USB-Anschluss, Firmware oder Baudrate. Im Modus „automatisch“ "
      + "(Standard) geschieht das meist von selbst. Meldet ntp-gui danach eine GNSS-Störung, drücke dort „Neu "
      + "lernen“. Im Modus „vorschlagen“ prüfe den neuen Vorschlag, sobald die Abweichung über etwa 2 ms liegt.",
  },
  fix: {
    title: "Fix",
    text: "**Kein Fix**: zu wenige Satelliten. **2D**: Position ohne Höhe, mindestens 3 Satelliten. **3D**: "
      + "volle Position, mindestens 4 Satelliten. Zuverlässige Zeit gibt es erst mit einem Fix.",
  },
  satellites: {
    title: "Satelliten",
    text: "**Genutzt**: Daraus berechnet der Empfänger Position und Zeit. **Sichtbar**: alle, die er empfängt. "
      + "6–12 genutzte sind gut. Bei wenigen braucht die Antenne freiere Sicht zum Himmel.",
  },
  dop: {
    title: "DOP",
    text: "Zeigt, wie günstig die Satelliten am Himmel verteilt sind. **Unter 2** ist sehr gut, 2–5 gut, über 10 "
      + "schlecht. HDOP gilt für die Lage, VDOP für die Höhe, PDOP für beides, TDOP für die Zeit.",
  },
  snr: {
    title: "Signalstärke (SNR)",
    text: "Abstand des Signals zum Rauschen in dB-Hz. **Über 35** ist stark, 25–35 brauchbar, darunter "
      + "schwach. Am meisten hilft ein besserer Platz für die Antenne: am Fenster, draußen, weg von Elektronik.",
  },
  skyplot: {
    title: "Himmelskarte",
    text: "Zeigt, wo die Satelliten stehen: Mitte ist direkt über dir, Rand der Horizont, oben Norden. "
      + "Ausgefüllte Punkte werden genutzt. Fehlt eine ganze Himmelsrichtung, verdeckt dort etwas die Sicht.",
  },
  gnss: {
    title: "Satellitensysteme",
    text: "GPS (USA), GLONASS (Russland), Galileo (EU) und BeiDou (China), dazu SBAS-Korrektursignale. Ältere "
      + "Empfänger wie der VK-162 nutzen ab Werk nur GPS. Mehrere Systeme gleichzeitig können neuere Module, "
      + "etwa ab u-blox M8.",
  },
  time_error: {
    title: "Zeitfehler des Empfängers",
    text: "Unsicherheit der Zeit, die der Empfänger selbst schätzt. Die Verspätung über USB ist darin nicht "
      + "enthalten; sie gleicht erst die Kalibrierung aus.",
  },
  pps: {
    title: "PPS – Pulse per Second",
    text: "Ein elektrischer Impuls genau zu Beginn jeder Sekunde. Das GPS sagt, **welche** Sekunde es ist, der "
      + "Impuls, **wann** sie beginnt. Am Raspberry Pi kommt er über einen GPIO-Pin "
      + "(`dtoverlay=pps-gpio,gpiopin=18`) und erscheint als `/dev/pps0`. USB-Empfänger wie der VK-162 haben "
      + "keinen PPS-Ausgang.",
  },
  cold_start: {
    title: "Kaltstart",
    text: "Ohne gespeicherte Satellitendaten dauert der erste Fix bis zu 15 Minuten. Danach reichen meist "
      + "Sekunden.",
  },
  gps_role: {
    title: "Rolle des GPS",
    text: "**Automatisch**: chrony nimmt die beste Quelle; ein GPS ohne PPS ist dann meist Reserve. "
      + "**Bevorzugen**: GPS ist erste Wahl, solange es plausibel ist. Sinnvoll bei schlechtem oder fehlendem "
      + "Internet. **Nur beobachten**: Das GPS wird nie genutzt, auch nicht bei einem Internetausfall.",
  },

  // ---------------------------------------------------------------- PTP
  ptp: {
    title: "PTP – Precision Time Protocol",
    text: "Ein Protokoll für Zeit im LAN mit **Nanosekunden**-Genauigkeit. Die Netzwerkkarte stempelt dabei "
      + "jedes Paket selbst. Gebraucht wird es in Industrie, Mobilfunk und bei Audio über IP; für normale PCs "
      + "reicht NTP. Dieser Server spricht nur PTPv2. Dante-Geräte müssen deshalb im AES67-Modus laufen.",
  },
  ptp_vs_ntp: {
    title: "PTP oder NTP?",
    text: "**NTP** kann jedes Gerät, auch über das Internet, auf etwa Millisekunden genau. **PTP** gibt es nur "
      + "im LAN und mit passender Hardware auf beiden Seiten, dafür auf Nanosekunden genau. Dieser Server kann "
      + "beides gleichzeitig.",
  },
  ptp_requirements: {
    title: "Was PTP braucht",
    text: "Eine **Netzwerkkarte mit Hardware-Zeitstempeln**, etwa Intel i210/i226 oder Raspberry Pi 5, CM4 und "
      + "CM5. **Virtuelle Karten können das nicht.** Prüfen mit `ethtool -T eth0`. Dazu `network_mode: host`, "
      + "`cap_add: [NET_ADMIN, NET_RAW]` und das Gerät `/dev/ptp0`. Als Grandmaster ist nur GPS mit PPS "
      + "sinnvoll, sonst verteilst du eine ungenaue Zeit. Switches mit PTP erhöhen die Genauigkeit.",
  },
  grandmaster: {
    title: "Grandmaster",
    text: "Die Uhr, nach der sich alle PTP-Geräte richten. Die Geräte wählen sie automatisch; mit GPS sollte es "
      + "dieser Server sein. **Vorsicht:** PTP hat hier **keine Authentifizierung**. Jedes Gerät im selben "
      + "Netz kann sich als bessere Uhr ausgeben. Nutze PTP nur in einem vertrauenswürdigen Netz. In der Rolle "
      + "**Grandmaster** folgt dieser Server keinem fremden Takt.",
  },
  port_state: {
    title: "Port-Zustand",
    text: "**MASTER**: gibt den Takt vor. **SLAVE**: folgt einem Master. **LISTENING**: sucht einen Master. "
      + "**UNCALIBRATED**: gleicht sich gerade an. **PASSIVE**: schweigt, weil es einen besseren Master gibt. "
      + "**FAULTY**: Fehler, meist fehlen Hardware-Zeitstempel. **INITIALIZING**: startet. **DISABLED**: aus.",
  },
  offset_from_master: {
    title: "Offset zum Master",
    text: "So weit weicht die PTP-Uhr dieses Geräts vom Grandmaster ab. Mit Hardware-Zeitstempeln sind wenige "
      + "Dutzend Nanosekunden normal.",
  },
  ptp_events: {
    title: "PTP-Ereignisse und Alarme",
    text: "ntp-gui meldet, wenn der PTP-Port mindestens 30 Sekunden nicht synchron ist oder der Grandmaster "
      + "wechselt. Gewinnt ein fremder, obwohl dieser Server es sein soll, gibt es eine Warnung. Den Alarm für "
      + "zu großen Offset schaltest du in den Einstellungen ein. Er kommt nach 60 Sekunden über der Schwelle. "
      + "Die Clock-ID steht nie in Meldungen, weil sie die MAC-Adresse enthält.",
  },
  mean_path_delay: {
    title: "Mittlere Laufzeit",
    text: "Laufzeit der Pakete zum Master in einer Richtung. Im LAN sind es wenige Mikrosekunden. PTP rechnet "
      + "sie heraus und nimmt gleich lange Hin- und Rückwege an.",
  },
  steps_removed: {
    title: "Steps Removed",
    text: "Zahl der PTP-Stationen bis zum Grandmaster. 0 heißt: Dieses Gerät ist der Grandmaster.",
  },
  clock_class: {
    title: "Clock Class",
    text: "Zeigt die Güte eines Takts. **6**: folgt einer Referenz wie GPS. **7**: hatte eine Referenz, läuft "
      + "gerade frei. **248**: keine Referenz bekannt. Kleinere Zahlen gewinnen die Wahl zum Grandmaster.",
  },
  clock_accuracy: {
    title: "Clock Accuracy",
    text: "Angegebene Genauigkeit als Code: 0x20 = 25 ns, 0x21 = 100 ns, 0x22 = 250 ns, 0x23 = 1 µs, 0xFE = "
      + "unbekannt.",
  },
  ptp_domain: {
    title: "Domain",
    text: "Trennt mehrere PTP-Netze im selben LAN. Alle Geräte einer Gruppe brauchen dieselbe Nummer; Standard "
      + "ist 0. Das Profil SMPTE ST 2059-2 macht aus 0 die 127. Brauchst du dort Domain 0, nimm das Profil "
      + "Standard mit eigenen Werten.",
  },
  ptp_transport: {
    title: "Transport",
    text: "So reisen die PTP-Pakete: über IPv4 (Standard), IPv6 oder direkt als Ethernet-Rahmen (L2). Alle "
      + "Geräte müssen dasselbe nutzen.",
  },
  ptp_profile: {
    title: "PTP-Profil",
    text: "Ein Satz passender Grundwerte; eigene Werte haben Vorrang. **Standard**: Linux und Messaufbauten. "
      + "**AES67**: Audio über IP, auch Ravenna und Dante im AES67-Modus. **SMPTE ST 2059-2**: Studiotechnik, "
      + "mit Domain 127, ohne SMPTE-Zertifizierung. **gPTP**: AVB und TSN; jeder Switch dazwischen muss "
      + "802.1AS können. Alle Geräte im Netz brauchen dasselbe Profil.",
  },
  ptp_st2059: {
    title: "SMPTE ST 2059-2 im Studio",
    text: "Für Studiogeräte nach ST 2110 oder ST 2059, die diesem Server folgen sollen. Alle brauchen dieselbe "
      + "Domain, üblich ist **127**. Die Netzwerkkarte muss in Hardware stempeln, und die Switches sollten PTP "
      + "unterstützen. Der Server sendet keine Profil-Metadaten (SM-TLV). Stelle Bildrate und Timecode-Bezug "
      + "deshalb am Gerät ein. Ob es klappt, zeigen Port-Zustand und Offset der Geräte.",
  },
  utc_offset: {
    title: "UTC-Offset",
    text: "PTP zählt in Atomzeit (TAI) ohne Schaltsekunden. Sie liegt derzeit 37 Sekunden vor UTC. Der Server "
      + "teilt diesen Wert mit, damit Clients umrechnen können.",
  },
  phc: {
    title: "PTP-Hardwareuhr (PHC)",
    text: "Eine eigene Uhr auf der Netzwerkkarte, zum Beispiel `/dev/ptp0`. phc2sys koppelt sie mit der "
      + "Systemuhr: Als Grandmaster folgt die Karte der Systemuhr, als Slave umgekehrt.",
  },
  phc2sys: {
    title: "phc2sys",
    text: "Koppelt Systemuhr und Uhr der Netzwerkkarte; einschalten mit `PHC2SYS_ENABLE=true`. **Als Grandmaster "
      + "ist es Pflicht**, sonst verteilt ptp4l eine falsche Zeit. **Als Slave** stellt es die Systemuhr nach "
      + "PTP. chrony verteilt die Zeit dann nur noch, damit nicht zwei Programme dieselbe Uhr stellen. Ohne "
      + "Hardware-Zeitstempel startet phc2sys nicht.",
  },
  ptp_servo: {
    title: "Servo-Zustand",
    text: "Zeigt, wie weit sich ptp4l angeglichen hat. **s0**: noch nicht geregelt, **s1**: Uhr einmal gestellt, "
      + "**s2**: läuft stabil. Normal ist s2.",
  },
  ptp_rms: {
    title: "RMS / Max",
    text: "Mittlere und größte Abweichung zum Master im letzten Messabschnitt. Das ist der wichtigste Wert für "
      + "die Genauigkeit eines Slaves.",
  },
  ptp_freq: {
    title: "Frequenzkorrektur",
    text: "So stark beschleunigt oder bremst ptp4l die Uhr der Netzwerkkarte, in ppb (Milliardstel). Wichtig ist "
      + "ein stabiler Wert, nicht ein kleiner.",
  },

  // ---------------------------------------------------------------- Clients
  client_address: {
    title: "Adresse des Clients",
    text: "Die IP-Adresse, von der die Anfragen kommen. Ohne `network_mode: host` sieht chrony oft nur die "
      + "Adresse des Docker-Gateways; dann erscheinen alle Geräte als eine Zeile. Nutze das Host-Netzwerk, um "
      + "jedes Gerät einzeln zu sehen.",
  },
  client_packets: {
    title: "Anfragen",
    text: "Zahl der NTP-Anfragen dieses Geräts, seit chrony läuft. Nach einem Neustart beginnt sie von vorn. Mit "
      + "* stammt der Wert aus der eigenen Messung von ntp-gui.",
  },
  client_dropped: {
    title: "Verworfen",
    text: "Anfragen, die der Server nicht beantwortet hat. Meist fragt das Gerät zu oft und wird gebremst.",
  },
  client_interval: {
    title: "Intervall",
    text: "So oft fragt das Gerät im Schnitt. Üblich sind 64 s bis 17 min. Sehr kurze Abstände deuten auf ein "
      + "falsch eingestelltes Gerät hin.",
  },
  client_last: {
    title: "Letzte Anfrage",
    text: "Wann das Gerät zuletzt gefragt hat. Mit * stammt der Wert aus der eigenen Messung von ntp-gui, weil "
      + "chrony seine Liste beim Neustart leert. „–“ heißt: keine Daten.",
  },
  served_rate: {
    title: "Beantwortete Anfragen",
    text: "So viele NTP-Anfragen beantwortet der Server pro Minute. Die Zahl ist ein Mittel über mindestens eine "
      + "Minute; die genaue Spanne steht darunter.",
  },
  clock_control: {
    title: "Uhrensteuerung",
    text: "Damit chrony die Uhr stellen darf, braucht der Container `cap_add: [SYS_TIME]`. Ohne dieses Recht "
      + "misst und verteilt chrony nur, korrigiert die Uhr aber nicht.",
  },
  setup_accuracy: {
    title: "Genauigkeit eines Aufbaus",
    text: "Typische Abweichung dieses Servers von UTC, sobald er eingelaufen ist. Bei Clients im LAN kommen per "
      + "NTP etwa **0,1–1 ms** dazu, per PTP mit Hardware-Zeitstempeln Mikrosekunden. Das sind Richtwerte; "
      + "Leitung, Last und Hardware verändern sie.",
  },
  settings_source: {
    title: "Herkunft einer Einstellung",
    text: "**Standard**: eingebauter Wert. **Umgebung**: aus der Compose-Datei. **Dashboard**: hier gespeichert, "
      + "hat Vorrang. „Zurücksetzen“ entfernt den Dashboard-Wert; dann gilt wieder Umgebung oder Standard.",
  },
  web_title: {
    title: "Titel des Dashboards",
    text: "Steht oben links und im Browser-Tab. Nützlich, wenn du mehrere Zeitserver hast, zum Beispiel "
      + "„Zeitserver Keller“.",
  },
  web_refresh: {
    title: "Aktualisierung",
    text: "So oft holt das Dashboard neue Werte, Standard **5 s**. Kürzer belastet kleine Geräte wie den "
      + "Raspberry Pi stärker. Auf die Genauigkeit der Zeit hat das keinen Einfluss.",
  },
  history_interval: {
    title: "Messintervall für Diagramme",
    text: "Abstand der gespeicherten Messpunkte, Standard **10 s**. Kürzer zeigt mehr Details, füllt aber die "
      + "Datenbank schneller. chrony misst davon unabhängig.",
  },
  allow_networks: {
    title: "Erlaubte Netze",
    text: "Nur Geräte aus diesen Netzen bekommen Zeit. Standard sind alle **privaten Netze**. Trage ein Netz pro "
      + "Zeile ein, zum Beispiel `192.168.1.0/24`. `all` erlaubt jedem den Zugriff: nur mit Firewall oder für "
      + "bewusst öffentliche Server. **Vorsicht:** Leitet Docker Anfragen weiter, sieht chrony oft nur das "
      + "private Docker-Gateway. Dann kommen alle durch, auch aus dem Internet. Abhilfe: `network_mode: host`.",
  },
  ratelimit: {
    title: "Anfragen begrenzen",
    text: "Bremst Adressen, die zu oft fragen: Von den überzähligen Anfragen beantwortet chrony nur jede vierte. "
      + "**schonend** (Standard): ab 4 Anfragen je Sekunde. Teilen sich Geräte eine Adresse, reicht das für "
      + "etwa 250 Geräte. **streng**: ab einer Anfrage alle 2 Sekunden, Standard bei öffentlichen Adressen. "
      + "**aus**: keine Grenze. Ist Port 4460 öffentlich, begrenze Verbindungen zusätzlich in der Firewall.",
  },
  gps_show_position: {
    title: "Position anzeigen",
    text: "Zeigt die GPS-Koordinaten im Dashboard und in der API, auf wenige Meter genau. Das verrät den "
      + "**Standort** dieses Servers und ist deshalb standardmäßig **aus**. Für die Zeit spielt es keine "
      + "Rolle. Das Diagnosepaket enthält nie Koordinaten.",
  },
  settings_export: {
    title: "Einstellungen exportieren",
    text: "Lädt die hier gespeicherten Werte als JSON-Datei herunter. Das Passwort ist nicht enthalten. Damit "
      + "überträgst du sie auf einen zweiten Server. Die Datei enthält Namen und Netze im Klartext; teile sie "
      + "nicht öffentlich. Nimm für Fehlerberichte das gefilterte **Diagnosepaket** auf der Seite „Diagnose“.",
  },
};

export const SELECT_STATE_HELP = {
  best: "sel_best", combined: "sel_combined", not_combined: "sel_not_combined",
  falseticker: "sel_falseticker", noselect: "sel_noselect", unsynchronised: "sel_unsynchronised",
  missing_samples: "sel_missing_samples", distance: "sel_distance", large_distance: "sel_large_distance",
  jittery: "sel_jittery", waits_others: "sel_waits_others", stale: "sel_stale", orphan: "sel_orphan",
  not_trusted: "sel_not_trusted", not_preferred: "sel_not_preferred", waits_update: "sel_waits_update",
};

// Kurzbezeichnungen für die Tabellen.
export const SELECT_STATE_SHORT = {
  best: "ausgewählt", combined: "kombiniert", not_combined: "nicht kombiniert",
  falseticker: "geht falsch (x)", noselect: "nur beobachten", unsynchronised: "Quelle nicht synchron",
  missing_samples: "zu wenige Messwerte", distance: "zu unsicher",
  large_distance: "Unsicherheit zu groß", jittery: "zu unruhig", waits_others: "wartet auf andere",
  stale: "veraltet", orphan: "gegenseitiger Ersatz", not_trusted: "nicht vertrauenswürdig",
  not_preferred: "andere Quelle bevorzugt", waits_update: "wartet auf Messung",
};

export const HELP_GROUPS = [
  { id: "uebersicht", title: "Übersicht und Diagramme", keys: ["overview_verdict", "overview_flow", "overview_day", "overview_spread", "overview_temp",
    "overview_week", "overview_hints", "overview_best_source",
    "overview_restarts", "auto_restarts", "overview_events", "timeline", "daily_report", "chart_stats", "chart_markers", "number_format"] },
  { id: "grundlagen", title: "Grundlagen", keys: ["ntp", "chronyd", "services", "stratum", "island", "minsources", "dhcp42", "setup", "clock_control", "local_orphan", "shared_time",
    "setup_accuracy"] },
  { id: "systemuhr", title: "Werte der Systemuhr", keys: ["reference", "system_offset", "uncertainty", "rms_offset", "frequency",
    "skew", "root_delay", "root_dispersion", "leap", "leap_source", "update_interval", "ref_time"] },
  { id: "zeitquellen", title: "Zeitquellen", keys: ["source_type", "hostname_vs_ip", "poll", "reach", "last_rx", "source_offset",
    "jitter", "interval", "samples", "score", "select_options", "server_reference", "source_report", "report_grade",
    "report_reach", "report_used", "report_bad", "report_offset", "report_iqr", "report_gaps"] },
  { id: "quellenauswahl", title: "Auswahl der Quellen", keys: ["select_reason", "state_best", "state_combined",
    "state_not_combined", "state_falseticker", "state_jittery", "state_unreachable", "sel_best", "sel_combined",
    "sel_not_combined", "sel_falseticker", "sel_jittery", "sel_large_distance",
    "sel_distance", "sel_not_preferred", "sel_noselect", "sel_missing_samples", "sel_waits_others",
    "sel_unsynchronised", "sel_stale", "sel_waits_update", "sel_not_trusted", "sel_orphan"] },
  { id: "ntp-details", title: "NTP-Details je Server", keys: ["peer_delay", "peer_dispersion", "response_time", "precision",
    "jitter_asymmetry", "ntp_tests", "interleaved", "timestamping", "packets"] },
  { id: "nts", title: "NTS", keys: ["nts", "nts_authenticated", "nts_ke", "nts_cookies", "nocerttimecheck", "nts_server",
    "nts_own_ca", "nts_server_files", "nts_server_name", "nts_cert_expiry", "nts_cert_chain", "nts_cert_subject", "nts_cert_issuer",
    "nts_ke_server", "nts_auth_packets"] },
  { id: "gps", title: "GPS", keys: ["gps", "gps_value", "gps_offset", "gps_delay", "gps_role", "gps_recalibrate", "pps",
    "fix", "satellites", "dop", "snr", "skyplot", "gnss", "time_error", "cold_start"] },
  HELP_GROUP_GNSS,
  HELP_GROUP_AUTOCAL,
  { id: "ptp", title: "PTP", keys: ["ptp", "ptp_vs_ntp", "ptp_requirements", "grandmaster", "port_state",
    "offset_from_master", "ptp_events", "mean_path_delay", "steps_removed", "clock_class", "clock_accuracy", "ptp_domain",
    "ptp_transport", "ptp_profile", "ptp_st2059", "utc_offset", "phc", "phc2sys", "ptp_servo", "ptp_rms", "ptp_freq"] },
  { id: "clients", title: "Clients", keys: ["client_address", "client_packets", "client_dropped", "client_interval", "client_last", "served_rate"] },
  HELP_GROUP_CLIENTS,
  { id: "einstellungen", title: "Einstellungen", keys: ["settings_source", "settings_export", "web_title", "web_refresh", "history_interval",
    "allow_networks", "ratelimit", "gps_show_position"] },
  HELP_GROUP_BACKUP,
  HELP_GROUP_UMZUG,
  HELP_GROUP_API,
  HELP_GROUP_NOTIFY,
  HELP_GROUP_AUTOPILOT,
  HELP_GROUP_BETRIEB,
  HELP_GROUP_DNS,
  HELP_GROUP_UHR,
  HELP_GROUP_UPDATE,
  HELP_GROUP_WEB,
  HELP_GROUP_DIAGNOSE,
  HELP_GROUP_FEHLER,
  HELP_GROUP_HARDWARE,
];

Object.assign(HELP, HELP_HARDWARE);
Object.assign(HELP, HELP_CLIENTS);
Object.assign(HELP, HELP_AUTOCAL);
Object.assign(HELP, HELP_DIAGNOSE);
Object.assign(HELP, HELP_API);
Object.assign(HELP, HELP_NOTIFY);
Object.assign(HELP, HELP_DNS);
Object.assign(HELP, HELP_UHR);
Object.assign(HELP, HELP_UPDATE);
Object.assign(HELP, HELP_GNSS);
Object.assign(HELP, HELP_WEB);
Object.assign(HELP, HELP_BACKUP);
Object.assign(HELP, HELP_UMZUG);
Object.assign(HELP, HELP_BETRIEB);
Object.assign(HELP, HELP_AUTOPILOT);
Object.assign(HELP, HELP_FEHLER);
