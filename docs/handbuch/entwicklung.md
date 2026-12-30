# Entwicklung

Regeln für Beiträge stehen in [CONTRIBUTING.md](../../CONTRIBUTING.md).

## Tests

```bash
python3 -m unittest discover -s tests -v
docker build -t ntp-gui:test .
tests/container-test.sh ntp-gui:test         # Integrationstest gegen das gebaute Image
tests/ui/ci.sh                               # Browser-Rundgang (braucht Node mit Playwright)
tests/lab/sharedtime/run.sh ntp-gui:test     # „Gemeinsame Zeit“ mit bis zu drei Containern, etwa 25 Minuten
sudo tests/lab/netgps/driver.py              # „GPS im Netz“ mit echtem chronyd, etwa eine Minute
```

Die CI führt die ersten drei aus. Dort scheitern Tests, denen Playwright oder `ptp4l` fehlt, statt übersprungen zu werden. Mehr zum
Rundgang steht in [tests/ui/README.md](../../tests/ui/README.md). Was nur auf echter Hardware messbar ist, gehört ins
[Messblatt für den Raspberry Pi](../messblatt-pi.md).

## Ohne Container starten

Du brauchst `chrony` und root. Stopp vorher den chronyd deines Systems. **Achtung:** Die Datei in `CHRONY_CONF` wird
überschrieben, nimm deshalb einen Pfad unter `/tmp`.

```bash
APP_DIR=$PWD/app CHRONY_CONF=/tmp/ntp-gui-chrony.conf NTP_PORT=10123 WEB_PORT=8080 \
  DISABLE_CLOCK_CONTROL=true bash docker/entrypoint.sh
```

Fallstricke beim Auswerten:

- `reach` ist bei `chronyc` auch im CSV-Modus **oktal**.
- `chronyc activity` liefert eine einzige CSV-Zeile.
- „Nie gehört“ steht als `4294967295` da.
- `pmc` antwortet nur, wenn die Domain stimmt.
- gpsd schickt die Satellitenliste nur in manchen Zyklen mit.

Aufzeichnungen echter Hardware spielst du mit `NTPGUI_REPLAY` ab, siehe [Diagnose](diagnose.md#aufzeichnung-für-entwickler).

## Release

**Vorbereiten** in einem eigenen PR („Release x.y.z vorbereiten“):

1. Setz `VERSION` in `app/server.py` auf die neue Version. Ändere nur die Zahl.
2. Benenne in `CHANGELOG.md` `## [Unveröffentlicht]` in `## [x.y.z] – <Datum>` um. Leg darüber einen leeren neuen Abschnitt an.
3. Heb das Release-Badge in der README an.

`tests/test_release_version.py` prüft, dass `VERSION` zum CHANGELOG passt.

**Veröffentlichen** unter **Actions → Release → Run workflow** mit der Version. Der Workflow

1. prüft Version, Tag und CHANGELOG (`.github/scripts/release_pruefen.py`),
2. führt Unittests und Integrationstest aus,
3. baut das Image für `linux/amd64` und `linux/arm64`,
4. erstellt SBOM und Schwachstellen-Bericht und bricht bei einer kritischen Lücke mit verfügbarer Korrektur ab,
5. legt bei einem öffentlichen Repository einen Herkunftsnachweis an,
6. setzt erst dann Image-Tags, Git-Tag und GitHub-Release.

Scheitert ein Schritt, erscheint nichts Halbes. Punkte unter „Achtung beim Update“ im CHANGELOG übernimmt der Workflow als Zeilen
„Achtung: …“ in den Release-Text. Der [Update-Hinweis](../../README.md#update-hinweis-opt-in) zeigt sie an.

**Herkunft prüfen:**

```bash
gh attestation verify oci://ghcr.io/mgc20/ntp-gui:1.22.0 -R mgc20/ntp-gui
```
