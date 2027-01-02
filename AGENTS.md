# Hinweise für KI-Assistenten (`AGENTS.md`)

Diese Datei gilt für alle KI-Assistenten in diesem Repository (ChatGPT/Codex, Claude Code u. a.).
Claude Code bindet sie über `CLAUDE.md` (`@AGENTS.md`) ein.

## Grundprinzipien (nicht brechen)

- **Keine neuen Laufzeit-Abhängigkeiten:** Backend nur Python-Standardbibliothek (`python3`), Frontend nur Vanilla-JavaScript ohne Build-Schritt.
- **Sicherheit im Frontend & Backend:**
  - Fremde Daten im Frontend ausschließlich über `textContent` ausgeben — niemals `innerHTML`, `outerHTML`, `document.write`, `eval` oder `new Function`.
  - Konfigurationswerte immer gegen eine Allowlist prüfen. Kein `shell=True`, `pickle` oder unsicheres `yaml.load`.
- **Datenschutz & Egress:**
  - Alles, was den Server verlässt, muss durch `app/egress.py` (`sanitize`, `sanitize_text`, zuletzt `check_no_leaks`). Keine automatischen Uploads; vor jedem Export gibt es eine Vorschau.
  - **Nichts Privates ins Repository:** Nur erlaubte Beispielnetze/RFC-5737/3849-Bereiche und bekannte Beispielorte (siehe `.github/scripts/datenschutz_waechter.py`).
  - Keine Herkunftsangaben zu echten Nutzerdaten in Code, Tests, Doku, Commit-Nachrichten oder PR-Texten.
  - Git-Identität nur mit `noreply`-E-Mail-Adresse.
- **Texte, Sprache & Hilfe:**
  - **Deutsch (Du-Form)** ist die Referenz. Kurz, konkret, ohne unnötigen Jargon.
  - Neue Texte zuerst in `app/static/i18n/de.json`, möglichst direkt auch in `en.json` pflegen (gleiche Schlüssel und Platzhalter, Mehrzahl über `_one`/`_other`, nur Klartext ohne HTML).
  - Jeder angezeigte Wert braucht eine Erklärung (`ⓘ`) in `app/static/js/help.js` oder einem `help-*.js`-Modul.

## Architektur-Überblick & große Module

- `app/server.py` (sehr groß, ~5.300 LOC): HTTP-Server, API-Routing, `VERSION` (Zeile 129). Änderungen gezielt und minimal halten.
- `app/egress.py` (~3.500 LOC): zentrale Datenschutz-Filterung für Exporte.
- `app/backup.py` (~3.300 LOC), `app/settings.py` (~2.800 LOC): Sicherung/Umzug bzw. Einstellungsschema.
- `app/static/js/clock.js` (~3.600 LOC): Vollbild-/Studiouhr.
- Bei größeren neuen Features keine Logik unnötig weiter in die Monolith-Dateien packen, sondern in ein eigenes kleines Modul auslagern.

## Typische Fallstricke

- `chronyc`: `reach` ist auch im CSV-Modus **oktal**.
- `chronyc activity` liefert genau eine CSV-Zeile.
- „Nie gehört“ erscheint als `4294967295`.
- `pmc` antwortet nur bei passender PTP-Domain.
- `gpsd` liefert die Satellitenliste nicht in jedem Zyklus.
- `scripts/gps-geraet.sh` schreibt dieselbe `chrony.conf` wie der Block in `app/netgps.py`, `tests/test_skripte.py` vergleicht beide. Nutzer laden die Skripte direkt von `main`.
- `tests/` setzt Python 3.13 in der CI ein; Docker-Image basiert auf `debian:trixie-slim` (Digest-gepinnt für Dependabot).
- Tests zu `SECURITY.md` prüfen exakte Formulierungen (z. B. `ptp4l`, `SYS_TIME` + `NET_BIND_SERVICE` in `tests/test_container_haertung.py` und `tests/test_gesamtpruefung_19.py`).

## Pflichtprüfungen vor PR / Abschluss

```bash
python3 -m unittest discover -s tests -v
for f in docker/entrypoint.sh scripts/*.sh; do bash -n "$f"; done
python3 tests/test_i18n.py --report
python3 .github/scripts/datenschutz_waechter.py --commits origin/main..HEAD
```

Bei Container- oder UI-Änderungen zusätzlich:

```bash
docker build -t ntp-gui:test .
tests/container-test.sh ntp-gui:test
tests/ui/ci.sh
```

## Release-Checkliste

Im eigenen PR („Release x.y.z vorbereiten“):

1. `VERSION` in `app/server.py` anpassen (nur die Zahl).
2. In `CHANGELOG.md` `## [Unveröffentlicht]` umbenennen und neuen leeren Abschnitt darüber anlegen.
3. Release-Badge in `README.md` anheben.
4. `SECURITY.md` („Unterstützte Versionen“), `ROADMAP.md` („Fertig“) und `README.md` („Update-Hinweise“) nachtragen. `tests/test_release_version.py` prüft `VERSION` gegen `CHANGELOG.md`, `tests/test_updatecheck.py` prüft, dass Update-Hinweise und Roadmap jede Version kennen. Der Update-Hinweis im Dashboard verlinkt auf diese Abschnitte.
5. Versionsangaben in `docker-compose*.yml`, `docs/` und `tests/test_webtransport.py` mitziehen.

Veröffentlicht wird ausschließlich über **Actions → Release → Run workflow** (Multi-Arch, SBOM, Schwachstellen-Gate, Herkunftsnachweis).

## Zusammenarbeit zwischen KI-Assistenten (Übergabe)

- **Pull Requests gegen `main`**, kleine fokussierte Änderungen, keine direkten Pushes auf `main`.
- Wenn sich Architektur, Workflows, Testbefehle oder offene Baustellen ändern, diese `AGENTS.md` im selben PR aktualisieren, damit ChatGPT/Codex und Claude Code auf demselben Stand bleiben.
- Merge-/Cleanup-Branches regelmäßig aufräumen (nicht benötigte `claude/...`-Branches löschen).

## Offene Review-Hinweise (Stand 1.22.0)

- GitHub-Repository-`description` und `topics` sind noch leer.
- Das Label `dependencies` fehlt im Repository, `dependabot.yml` verlangt es.
- `release.yml` nutzt neue Hauptversionen der Actions und lief damit noch nicht. Beim nächsten Release alle drei Jobs beobachten.
- Optional: rein entwicklungsseitiges Linting/Type-Checking (`ruff`/`mypy`) in CI ergänzen, ohne Laufzeit-Abhängigkeiten einzuführen.
- Langfristig die größten Module (`app/server.py`, `app/egress.py`, `app/backup.py`, `app/settings.py`, `app/static/js/clock.js`) bei Gelegenheit weiter modularisieren.
