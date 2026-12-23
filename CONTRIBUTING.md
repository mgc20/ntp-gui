# Mitmachen

Schön, dass du ntp-gui besser machen willst! Jeder Beitrag hilft, auch ohne Code.

## Ohne Programmieren

- **Hardware-Bericht:** Teile das Ergebnis von **Uhr & Hardware → Hardware** über das Issue-Formular
  „Hardware-Bericht“. So entsteht eine Liste, welche Geräte gut funktionieren. Bitte keine Koordinaten,
  Seriennummern oder öffentlichen IP-Adressen einfügen.
- **Fehler melden:** Nimm das Formular „Fehlerbericht“. Schreib Version, Hardware, Compose-Ausschnitt und was
  passiert ist. Am meisten hilft ein **Diagnosepaket** (**System → Diagnose**). Es enthält keinen Standort, keine
  Seriennummern und keine öffentlichen IP-Adressen. Sieh dir trotzdem die Vorschau an, bevor du es anhängst.
- **Sicherheitslücke:** Bitte vertraulich melden, siehe [SECURITY.md](SECURITY.md).
- **Texte verbessern:** Ist ein ⓘ unklar oder falsch? Ein Issue oder ein kleiner Pull Request reicht.
- **Übersetzen:** siehe [unten](#übersetzen).
- **Ideen:** Formular „Idee“. Geplantes steht in der [ROADMAP.md](ROADMAP.md).

## Mit Code

```bash
python3 -m unittest discover -s tests -v   # Unittests (ohne laufenden chronyd)
docker build -t ntp-gui:test .
tests/container-test.sh ntp-gui:test       # Integrationstest gegen das gebaute Image
tests/ui/ci.sh                             # Browser-Rundgang wie in der CI (Node mit Playwright)
```

Mehr zu Aufbau und lokalem Start: [Entwicklung](docs/handbuch/entwicklung.md). Was nur auf einem Raspberry Pi messbar
ist, trägst du in [docs/messblatt-pi.md](docs/messblatt-pi.md) ein.

- **Keine neuen Abhängigkeiten.** Das Dashboard nutzt nur die Python-Standardbibliothek und JavaScript ohne
  Build-Schritt.
- **Jeder Wert bekommt eine Erklärung:** ein ⓘ mit Eintrag in `help.js` oder einem `help-*.js`-Modul.
  `tests/test_help_coverage.py` prüft das.
- **Texte auf Deutsch, in der Du-Form:** kurz, konkret und ohne Fachwörter, die niemand kennt.
- **Sicherheit:** Prüfe jeden Wert für eine Konfigurationsdatei gegen eine Liste erlaubter Werte. Fremde Daten zeigst
  du nur mit `textContent` an, nie mit `innerHTML`.
- **Datenschutz:** Was den Server verlässt, darf keinen Standort verraten. Jeder Export läuft durch `app/egress.py`
  (`sanitize`, `sanitize_text`) und zuletzt durch `egress.check_no_leaks`. Findet die Prüfung etwas, wird nichts
  exportiert. Vor jedem Export gibt es eine Vorschau. Hochgeladen wird nie automatisch.
- **Tests:** Neue Funktionen bringen Tests mit, die CI muss grün sein.

**Nichts Privates ins Repository.** Der CI-Check „Datenschutz-Wächter“ sucht in Dateien, Commits und PR-Text nach
privaten Adressen und echten Koordinaten.

- Beispieladressen: `192.168.1.0/24`, `10.0.0.0/16`, `fd00::/16` oder RFC 5737/3849. Öffentliche Adressen nur von
  großen Anbietern (z. B. `8.8.8.8`, `2606:4700::`), nie deine eigene.
- Beispielorte: z. B. München Marienplatz. Die Liste steht im Skript.
- Git-Identität: nur mit noreply-Adresse.
- Lokal prüfen: `python3 .github/scripts/datenschutz_waechter.py --commits origin/main..HEAD`

Pull Requests bitte gegen `main`. Kleine Änderungen lassen sich am schnellsten prüfen.

## Übersetzen

**Deutsch ist die Referenz.** Fehlt ein Text in einer anderen Sprache, zeigt das Dashboard den deutschen. Ohne Wahl
ist es deutsch. Umschalten kannst du oben rechts mit „DE/EN“ oder unter **System → Einstellungen → Dashboard &
Zugang**. Die Wahl gilt nur für diesen Browser.

**Dateien:** `app/static/i18n/<sprache>.json`, z. B. `de.json` und `en.json`. Das Format ist verschachteltes JSON wie
bei **i18next v4** (in Weblate: „i18next JSON file v4“, Ausgangssprache `de`):

```json
{
  "nav": { "overview": "Übersicht" },
  "overview": {
    "facts": {
      "clients_one": "{n} Client",
      "clients_other": "{n} Clients"
    }
  }
}
```

- **Schlüssel** übersetzt du nicht, nur die Texte.
- **Platzhalter** wie `{n}` oder `{title}` müssen in jeder Sprache gleich sein.
- **Mehrzahl** steht in `_one` und `_other`, je nach Sprache auch `_few` usw. (`Intl.PluralRules`). Der Code übergibt
  die Anzahl als `count`.
- **Nur Text**, kein HTML.

**Im Code:** `import { t } from "./i18n.js"`, dann `t("nav.overview")` oder
`t("overview.facts.clients", { count, n: fmtNumber(count) })`. Feste Texte in `index.html` bekommen
`data-i18n="schlüssel"` (auch `data-i18n-title`, `data-i18n-aria-label`). Neue Texte legst du zuerst in `de.json` an,
dann möglichst auch in `en.json`.

**Prüfen:** `tests/test_i18n.py` meldet fehlende Schlüssel und abweichende Platzhalter. Fehlende englische Texte sind
kein Fehler. Die Liste zeigt:

```bash
python3 tests/test_i18n.py --report
```

## Verhalten

Freundlich, sachlich, hilfsbereit.
