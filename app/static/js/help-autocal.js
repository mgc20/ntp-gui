// Erklärungen zur automatischen GPS-Kalibrierung (Karte „GPS kalibrieren“ auf der GPS-Seite).
// Wird in help.js in HELP übernommen; die Schlüssel stehen gesammelt in
// HELP_GROUP_AUTOCAL, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_AUTOCAL = {
  autocal_mode: {
    title: "Automatische Kalibrierung",
    text: "Gleicht die feste Verspätung eines USB-GPS aus, gemessen an deinen Netzwerkquellen. **Automatisch** "
      + "(Standard): ntp-gui misst mindestens 6 Stunden, korrigiert den Offset und folgt danach nur kleinen "
      + "Änderungen. Jede Änderung lässt sich zurücknehmen; während einer GNSS-Störung ändert sich nichts. "
      + "**Vorschlagen**: Du übernimmst den Wert selbst. **Aus**: Nur der Assistent für die Kalibrierung von "
      + "Hand bleibt.",
  },
  autocal_phase: {
    title: "Phase",
    text: "**misst**: sammelt Messwerte. **korrigiert bei nächster Prüfung**: ändert den Offset bald. "
      + "**kalibriert**: alles gut, nur kleine Abweichungen werden nachgeführt. **gesperrt wegen "
      + "GNSS-Störung**: Hast du Empfänger oder Antenne gewechselt, drücke bei den GNSS-Störungen „Neu "
      + "lernen“; prüfe sonst die Antenne. **wartet**: zum Beispiel fehlt eine Vergleichsquelle. **bitte "
      + "prüfen**: Messung zu ungewöhnlich für die Automatik.",
  },
  autocal_decision: {
    title: "Aktuelle Entscheidung",
    text: "Sagt, was die Kalibrierung als Nächstes tut und **warum**. Sie braucht genug Messzeit, verlässliche "
      + "Vergleichsquellen und eine deutliche Abweichung. Sonst ändert sie nichts. Geprüft wird einmal pro "
      + "Stunde.",
  },
  autocal_bias: {
    title: "Gemessene Abweichung",
    text: "So weit liegt das GPS neben den genutzten Netzwerkquellen (Median). Gemessen wird seit der letzten "
      + "Offset-Änderung, nach 15 Minuten Wartezeit. Positiv heißt: Das GPS kommt zu spät, der Offset muss "
      + "größer werden.",
  },
  autocal_threshold: {
    title: "Schwelle",
    text: "Kleinere Abweichungen ignoriert die Automatik, weil sie Messrauschen sein können. Die Schwelle "
      + "beträgt mindestens **1 ms** und steigt, wenn die Messwerte stark schwanken. Soll eine Korrektur die "
      + "letzte rückgängig machen, gilt eine Woche lang die doppelte Schwelle.",
  },
  autocal_reference: {
    title: "Vergleichsquellen",
    text: "An diesen Quellen wird das GPS gemessen. Nötig sind mindestens **zwei** genutzte Netzwerkquellen oder "
      + "eine mit **NTS**. Eine einzelne ungesicherte Quelle könnte selbst falsch gehen. Ohne Netzwerkquelle "
      + "ändert die Automatik nichts.",
  },
  autocal_window: {
    title: "Messung zählt seit",
    text: "Ab diesem Zeitpunkt zählen die Messwerte. Jede Änderung des Offsets startet die Messung neu. Danach "
      + "wartet sie etwa 15 Minuten; der Zeitpunkt liegt dann in der Zukunft („zählt ab“).",
  },
  autocal_next: {
    title: "Nächster Schritt",
    text: "Frühester Zeitpunkt, zu dem die Automatik wieder etwas ändern kann. Ob sie es tut, hängt von der "
      + "Messung ab. Ist das GPS kalibriert oder gesperrt, bleibt das Feld leer.",
  },
  autocal_step: {
    title: "Größter Schritt",
    text: "So weit darf eine automatische Änderung den Offset höchstens verschieben; größere Abweichungen "
      + "brauchen mehrere Tage. **Ausnahme ohne PPS:** Ab 10 ms Versatz und bei verlässlicher Messung "
      + "korrigiert ntp-gui alles auf einmal, solange das GPS nur Reserve ist. Bei einer GNSS-Störung ändert "
      + "die Automatik nichts, damit sie keine gefälschte Zeit übernimmt.",
  },
  autocal_changes: {
    title: "Letzte automatische Änderungen",
    text: "Alle automatischen Änderungen und Rücknahmen mit altem Offset, neuem Offset und Grund. Quellen oder "
      + "Orte werden dabei nicht gespeichert. Die Einträge stehen auch im Ereignisprotokoll.",
  },
  autocal_rollback: {
    title: "Rückgängig",
    text: "Stellt den Offset von vor der letzten automatischen Änderung wieder her; chrony startet dafür kurz "
      + "neu. Danach wartet die Automatik mindestens 24 Stunden und korrigiert nur noch in kleinen Schritten. "
      + "Soll sie nichts mehr ändern, wähle den Modus „vorschlagen“. Hast du den Offset seitdem selbst "
      + "geändert, geht Rückgängig nicht.",
  },
};

export const HELP_GROUP_AUTOCAL = {
  id: "gps-kalibrierung",
  title: "Automatische GPS-Kalibrierung",
  keys: ["autocal_mode", "autocal_phase", "autocal_decision", "autocal_bias", "autocal_threshold", "autocal_reference",
    "autocal_window", "autocal_next", "autocal_step", "autocal_changes", "autocal_rollback"],
};
