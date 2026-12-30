// Erklärungen zu „GPS ohne PPS und schwacher Empfang“ (1.5): Empfangsbewertung, Rolle des GPS
// mit größtem möglichem Fehler, Antennen-Test und Praxistipps. Wird in help.js in HELP übernommen; die
// Schlüssel stehen gesammelt in HELP_GROUP_GNSS, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_GNSS = {
  gpsq_assessment: {
    title: "Empfang der letzten 24 h",
    text: "Bewertet den GPS-Empfang der letzten 24 Stunden. **Grün**: stabil. **Gelb**: lückenhaft, als "
      + "Rückfallebene in Ordnung. **Rot**: zu schwach für eine verlässliche Zeitquelle. Der Satz darunter "
      + "nennt den Grund. Helfen kann meist nur ein besserer Platz für die Antenne.",
  },
  gpsq_fix_share: {
    title: "Fix-Anteil",
    text: "Anteil der Zeit, in der der Empfänger eine Position hatte (Fix). Ohne Fix liefert GPS keine "
      + "verlässliche Zeit. **Ab 98 %** ist gut, **unter 80 %** zu lückenhaft. In Klammern steht der Anteil "
      + "mit 3D-Fix, also mit mindestens 4 Satelliten.",
  },
  gpsq_changes: {
    title: "Fix-Wechsel je Stunde",
    text: "So oft kam oder ging der Fix. **Unter 0,5 je Stunde** ist ruhig, **über 4 je Stunde** ist der Empfang "
      + "unstet. Das ist typisch für einen USB-Empfänger hinter einer Fensterscheibe.",
  },
  gpsq_cn0: {
    title: "Signal der vier stärksten (C/N0)",
    text: "Median der Signalstärke der vier stärksten Satelliten in dB-Hz. So viele braucht der Empfänger "
      + "mindestens für einen 3D-Fix. **Ab 30** ist gut, draußen sind 40–48 üblich. **Unter 22** ist kaum "
      + "nutzbar.",
  },
  gpsq_used: {
    title: "Genutzte Satelliten (Median)",
    text: "So viele Satelliten nutzt der Empfänger im Median, solange er einen Fix hat. **Ab 6** gibt es "
      + "Reserve, **unter 4** keinen 3D-Fix. Neuere Empfänger nutzen auch Galileo und BeiDou und finden "
      + "deutlich mehr.",
  },
  gpsq_unstet: {
    title: "Fix: stetig oder unstet",
    text: "**Unstet**: Der Fix wechselt mindestens **sechsmal in 30 Minuten**. chrony nutzt dann meist die "
      + "Netzquellen, das ist richtig so. Statt vieler Einzelmeldungen kommt eine Zusammenfassung. Eine "
      + "**Warnung** gibt es nur, wenn das GPS gebraucht wird und der Fix **10 Minuten am Stück** fehlt.",
  },
  gpsq_basis: {
    title: "Datenbasis",
    text: "Messzeit und Zahl der Messpunkte hinter der Bewertung. Ein Ergebnis gibt es ab 30 Minuten, "
      + "aussagekräftig ist es nach einem ganzen Tag. Lücken über 5 Minuten zählen in der Regel nicht.",
  },
  gpsq_tips: {
    title: "Tipps für besseren Empfang",
    text: "**Ans Fenster**: Eine USB-2-Verlängerung von 2–3 m bringt oft am meisten. **Weg von USB 3**: Solche "
      + "Ports, Kabel und SSDs stören den GPS-Empfang. **Glas beachten**: Wärmeschutzglas und Metalldächer "
      + "schlucken viel Signal. Am besten ist freie Sicht zum Himmel, in Mitteleuropa nach Süden. Der "
      + "Antennen-Test zeigt, ob ein neuer Platz hilft.",
  },
  gpsq_role: {
    title: "Rolle des GPS",
    text: "**Rückfallebene** (Standard ohne PPS): chrony nutzt die Netzquellen, solange sie genauer sind. Fallen "
      + "sie aus, übernimmt das GPS von selbst. **Referenz**: mit PPS oder mit „bevorzugen“ in den "
      + "Einstellungen. **Nur beobachten**: Das GPS wird gemessen, aber nie genutzt, auch nicht bei einem "
      + "Internetausfall.",
  },
  gpsq_bound: {
    title: "Max. Fehler",
    text: "So weit darf die GPS-Zeit höchstens danebenliegen. chrony vergleicht den Wert mit den Netzquellen und "
      + "nimmt die genauere Quelle. Ist er zu klein, gewinnt das GPS zu Unrecht. Ist er zu groß, wird es nur "
      + "bei einem Netzausfall genutzt.",
  },
  gpsq_bound_mode: {
    title: "Woher der max. Fehler stammt",
    text: "**Gemessen**: aus dem Vergleich mit deinen Netzquellen über 6 Stunden, mindestens ± 10 ms. "
      + "**Vorsichtiger Standard**: ± 100 ms, bis genug gemessen ist. **Von Hand**: aus deinen "
      + "Einstellungen. **Mit PPS** bestimmt der Sekundenimpuls die Genauigkeit. Ändern: **"
      + "Einstellungen → GPS → Max. Fehler ohne PPS**.",
  },
  gpsq_spread: {
    title: "Gemessene Streuung",
    text: "So weit weicht das GPS von den Netzquellen ab, stündlich gemessen. 95 % der Messungen liegen "
      + "darunter. Danach passt ntp-gui den max. Fehler an: größer höchstens stündlich, kleiner in der Regel "
      + "frühestens nach 12 h. Dafür startet chronyd kurz neu. „Wartet auf Neustart“ heißt: Bis dahin gilt "
      + "der alte Wert.",
  },
  gpsq_bound_check: {
    title: "Letzte Prüfung",
    text: "Zeigt, wann die Streuung zuletzt geprüft wurde und was daraus folgte. „Auf Standard zurücksetzen“ "
      + "setzt den max. Fehler auf ± 100 ms. Kleiner wird er danach frühestens nach 12 Stunden. Feste Werte "
      + "bekommst du mit „Max. Fehler ohne PPS: von Hand“.",
  },
  gpsq_antenna: {
    title: "Antennen-Test",
    text: "Misst 5 Minuten lang Fix-Anteil, Signalstärke und Satelliten. Stell den Empfänger danach um und miss "
      + "noch einmal, die Tabelle vergleicht beide Plätze. Miss zu ähnlichen Uhrzeiten, denn die Satelliten "
      + "wandern. Position und Satellitenwinkel werden nicht gespeichert, und nichts davon kommt ins "
      + "Diagnosepaket.",
  },
  gpsq_antenna_label: {
    title: "Name der Messung",
    text: "Zum Beispiel „Fensterbank“ oder „Schrank, USB 3“. Möglich sind höchstens 40 Zeichen: Buchstaben, "
      + "Ziffern, Leerzeichen und .,:;+()/#'-",
  },
  gpsq_antenna_compare: {
    title: "Vergleich zweier Messungen",
    text: "„B − A“ zeigt, wie viel besser (+) oder schlechter (−) die zweite Messung ist. Als Unterschied "
      + "zählen 3 dB-Hz Signal, 5 Prozentpunkte Fix oder 2 genutzte Satelliten. Sind die Abstände kleiner, "
      + "steht dort „kaum Unterschied“.",
  },
  gpsq_antenna_list: {
    title: "Gespeicherte Messungen",
    text: "Die letzten 20 Messungen, die neueste oben. „Abgebrochen“ heißt: vor Ablauf der 5 Minuten gestoppt, "
      + "die Werte sind also ungenauer.",
  },
  gpsq_tracked: {
    title: "Empfangene Satelliten",
    text: "Satelliten mit messbarem Signal. Schwache oder gerade erst gefundene nutzt der Empfänger noch nicht, "
      + "darum sind es mehr als „genutzt“.",
  },
  gpsq_strong: {
    title: "Starke Satelliten",
    text: "Satelliten mit mindestens 30 dB-Hz. Für einen stabilen Fix sollten es vier oder mehr sein.",
  },
  netgps: {
    title: "GPS im Netz",
    text: "Ein anderes Gerät hat den GPS-Empfänger und gibt die Zeit übers Netz weiter. Es wird zuerst **nur beobachtet**, "
      + "**mitzählen** lässt du es selbst. Für die GPS-Störungserkennung zählt es nicht: Ein Störsender trifft beide "
      + "Empfänger. Gib dem Gerät im Router eine feste Adresse. Mehr: `docs/integrationen/gps-im-netz.md`.",
  },
  gnss_guard: {
    title: "Störungserkennung (Jamming/Spoofing)",
    text: "Erkennt, ob jemand GPS stört (**Jamming**) oder mit falschen Signalen täuscht (**Spoofing**). ntp-gui "
      + "prüft Signalstärke, Zeit, Position und das Urteil von chrony. Das geht mit jedem Empfänger und "
      + "ändert nichts an ihm. **Grenze**: Verschiebt eine Fälschung die Zeit nur um wenige Millisekunden, "
      + "bleibt sie unbemerkt.",
  },
  gnss_stage: {
    title: "Hinweis, Warnung oder Störung",
    text: "**Hinweis**: ein schwaches Anzeichen, oft harmlos, etwa Schnee auf der Antenne. **Warnung**: zwei "
      + "schwache Anzeichen zugleich. **Störung**: ein starkes Anzeichen, also falsche Zeit oder ein "
      + "Positionssprung. Im Protokoll steht alles. Eine Benachrichtigung kommt standardmäßig nur bei "
      + "„Störung“.",
  },
  gnss_cn0_drop: {
    title: "Plötzlicher Signaleinbruch",
    text: "Die meisten Satelliten werden innerhalb einer Minute um **6 dB oder mehr** schwächer. Das passt zu "
      + "einem Störsender oder etwas, das die Antenne verdeckt. Langsamer Abfall, etwa durch Schnee, zählt "
      + "nicht. Allein ist das nur ein „Hinweis“ und sperrt das GPS nicht.",
  },
  gnss_uniform: {
    title: "Auffällig gleiche Signale",
    text: "Echte Satelliten sind verschieden stark. Kommen mindestens 6 fast gleich stark an, stammen sie "
      + "womöglich aus einem einzigen Sender. Allein ist das nur ein „Hinweis“. Die Signale dürfen dafür "
      + "höchstens 3 dB auseinanderliegen.",
  },
  gnss_falseticker: {
    title: "Urteil von chrony",
    text: "chrony markiert das GPS als **geht falsch (x)**, wenn es den übrigen Quellen widerspricht. Das ist "
      + "zuerst ein „Hinweis“. Hält es **5 Minuten** an und widersprechen zwei **NTS-Quellen**, wird daraus "
      + "eine „Störung“. Direkt nach dem Einrichten liegt es ohne PPS meist am Offset. Dann hilft **GPS "
      + "kalibrieren**.",
  },
  gnss_time: {
    title: "GPS-Zeit gegen die Netzquellen",
    text: "Vergleicht die GPS-Zeit mit mindestens zwei NTS-Quellen, ersatzweise mit drei normalen. Weicht sie "
      + "stärker ab als gewohnt, gilt das als „Störung“. Die Schwelle liegt je nach Streuung bei 20 bis 100 "
      + "ms. Mit „automatisch sperren“ wird das GPS dann gesperrt. Den gewohnten Abstand lernt ntp-gui "
      + "selbst.",
  },
  gnss_position: {
    title: "Positionssprung",
    text: "Ein Zeitserver steht still. Springt die Position um **mehr als 100 m**, deutet das auf Spoofing hin. "
      + "Es zählen nur gute Messungen: 3D-Fix, mindestens 5 Satelliten, Sprung mindestens 50 s lang. Bei "
      + "schwachem Empfang ist die Prüfung strenger. **Datenschutz**: Die gelernte Position wird nie "
      + "gespeichert oder exportiert, du siehst nur die Abweichung in Metern.",
  },
  gnss_mode: {
    title: "Verhalten bei Störung",
    text: "**Nur melden** (Standard): Eintrag im Protokoll, bei „Störung“ auch eine Benachrichtigung. "
      + "**Automatisch sperren**: Bei „Störung“ nutzt chrony GPS und PPS vorerst nicht. Das geschieht nur, "
      + "wenn mindestens zwei andere Netzquellen bleiben. Beobachte erst eine Weile, bevor du es "
      + "einschaltest.",
  },
  gnss_lock: {
    title: "GPS-Sperre",
    text: "chrony misst das GPS weiter, stellt die Uhr aber nicht danach. Eine **automatische** Sperre endet "
      + "nach 30 Minuten ohne Befund. Nach drei Freigaben in Folge bleibt die vierte, bis du sie aufhebst. "
      + "Eine Sperre **von Hand** bleibt auch nach einem Neustart. Ohne andere Quelle läuft die Uhr dann "
      + "frei.",
  },
  gnss_freerun: {
    title: "GPS gesperrt, Uhr läuft frei",
    text: "Das GPS ist gesperrt, und es gibt keine andere nutzbare Quelle. Die Uhr läuft weiter, wird aber "
      + "ungenauer, beim Raspberry Pi typisch einige Millisekunden pro Stunde. Nach **6 Stunden** kommt eine "
      + "Störungsmeldung. Ist die Störung vorbei, heb die Sperre auf. Sonst prüf Internet, Firewall und DNS.",
  },
  gnss_moved: {
    title: "Empfänger umgezogen → Position neu lernen",
    text: "Hast du Empfänger oder Antenne an einen anderen Platz gestellt, drück „Neu lernen“. Sonst hält die "
      + "Erkennung den Umzug für Spoofing. Nach einigen Minuten mit gutem 3D-Fix kennt sie die neue "
      + "Position. Kannst du dir eine Meldung nicht erklären, such erst die Ursache.",
  },
  gnss_lock_reason: {
    title: "Grund der Sperre",
    text: "Der Befund, der die automatische Sperre ausgelöst hat, oder „von Hand“.",
  },
  gnss_relearn: {
    title: "Neu lernen",
    text: "Vergisst die gelernte Position und den gewohnten Zeitabstand zum Netz. Nötig nach einem Umzug oder "
      + "mit neuem Empfänger. Danach lernt ntp-gui einige Minuten lang neu, auch die automatische "
      + "Kalibrierung beginnt von vorn. Achtung: Was jetzt empfangen wird, gilt danach als normal. Klär "
      + "einen laufenden Befund also zuerst.",
  },
};

export const HELP_GROUP_GNSS = {
  id: "gps-empfang",
  title: "GPS ohne PPS, Empfang und Störungen",
  keys: ["gpsq_assessment", "gpsq_fix_share", "gpsq_changes", "gpsq_cn0", "gpsq_used", "gpsq_unstet",
    "gpsq_basis", "gpsq_tips", "gpsq_role", "gpsq_bound", "gpsq_bound_mode", "gpsq_spread", "gpsq_bound_check",
    "gpsq_antenna", "gpsq_antenna_label", "gpsq_antenna_compare", "gpsq_antenna_list", "gpsq_tracked", "gpsq_strong",
    "gnss_guard", "gnss_stage", "gnss_cn0_drop", "gnss_uniform", "gnss_falseticker", "gnss_time", "gnss_position",
    "gnss_mode", "gnss_lock", "gnss_freerun", "gnss_lock_reason", "gnss_relearn", "gnss_moved", "netgps"],
};
