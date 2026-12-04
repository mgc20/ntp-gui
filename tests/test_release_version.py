"""Release mit richtiger Version (Befund 1.5.5: Image v1.5.5 meldete sich als 1.5.4).

* VERSION in app/server.py passt zum CHANGELOG: gleich dem obersten veröffentlichten Abschnitt,
  höher nur, wenn unter [Unveröffentlicht] schon etwas steht (Release-Vorbereitung). So blockiert
  der Test keinen normalen PR, fällt aber auf, sobald ein Release ohne angehobene VERSION
  vorbereitet wird.
* Der Release-Workflow bricht ab, wenn VERSION nicht gleich inputs.version ist oder der CHANGELOG
  keinen Abschnitt „## [<version>]“ hat (.github/scripts/release_pruefen.py).
* Der Release-Text bekommt den Abschnitt „### Achtung beim Update“ der Version als Zeilen mit „Achtung:“
  (.github/scripts/release_achtung.py) – genau die liest der Update-Hinweis (app/updatecheck.py).
"""

import importlib.util
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "release_pruefen.py"
ACHTUNG = ROOT / ".github" / "scripts" / "release_achtung.py"
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
ENTRYPOINT = ROOT / "docker" / "entrypoint.sh"


def load_script():
    spec = importlib.util.spec_from_file_location("release_pruefen", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def semver(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def make_repo(base: Path, version: str, changelog: str) -> Path:
    (base / "app").mkdir()
    (base / "app" / "server.py").write_text(
        'import os\nVERSION = os.environ.get("NTPGUI_VERSION", "%s")\n' % version, encoding="utf-8")
    (base / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return base


CHANGELOG = """# Changelog

## [Unveröffentlicht]

### Behoben
- etwas

## [2.1.0] – 2026-01-02

### Behoben
- etwas anderes

## [2.0.0] – 2026-01-01
"""


class VersionMatchesChangelogTest(unittest.TestCase):
    def test_server_version_consistent_with_changelog(self):
        mod = load_script()
        version = mod.server_version(ROOT)
        unreleased, released = mod.changelog_state((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertTrue(released, "CHANGELOG ohne veröffentlichten Abschnitt")
        top = released[0]
        if unreleased:
            self.assertGreaterEqual(
                semver(version), semver(top),
                f"VERSION {version} in app/server.py ist älter als der oberste Abschnitt [{top}] im CHANGELOG")
        else:
            self.assertEqual(
                version, top,
                f"VERSION {version} in app/server.py passt nicht zum obersten Abschnitt [{top}] im CHANGELOG "
                "(höher nur, wenn unter [Unveröffentlicht] schon Einträge stehen)")

    def test_changelog_state_parsing(self):
        mod = load_script()
        self.assertEqual(mod.changelog_state(CHANGELOG), (True, ["2.1.0", "2.0.0"]))
        empty = CHANGELOG.replace("### Behoben\n- etwas\n\n## [2.1.0]", "## [2.1.0]", 1)
        self.assertEqual(mod.changelog_state(empty), (False, ["2.1.0", "2.0.0"]))

    def test_entrypoint_sed_still_matches_server_line(self):
        # entrypoint.sh liest die Version per sed aus server.py – die Zeile muss genau diese Form haben.
        line = next(l for l in (ROOT / "app" / "server.py").read_text(encoding="utf-8").splitlines()
                    if l.startswith("VERSION = "))
        self.assertRegex(line, r'^VERSION = os\.environ\.get\("NTPGUI_VERSION", "\d+\.\d+\.\d+"\)$')
        self.assertIn('s/^VERSION = os\\.environ\\.get("NTPGUI_VERSION", "\\([^"]*\\)").*/\\1/p',
                      ENTRYPOINT.read_text(encoding="utf-8"))


class ReleaseCheckScriptTest(unittest.TestCase):
    def run_check(self, version: str, server: str, changelog: str = CHANGELOG):
        with tempfile.TemporaryDirectory() as tmp:
            make_repo(Path(tmp), server, changelog)
            return subprocess.run([sys.executable, "-I", str(SCRIPT), version, "--root", tmp],
                                  capture_output=True, text=True, timeout=30)

    def test_ok_when_version_and_section_match(self):
        result = self.run_check("2.1.0", "2.1.0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_fails_when_server_version_not_raised(self):
        # genau der Fall 1.5.5: Release-Version eingetragen, server.py noch auf der alten
        result = self.run_check("2.1.0", "2.0.0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("::error::", result.stdout)
        self.assertIn("2.0.0", result.stdout)

    def test_fails_without_changelog_section(self):
        result = self.run_check("2.2.0", "2.2.0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("## [2.2.0]", result.stdout)

    def test_unreleased_heading_does_not_count(self):
        result = self.run_check("2.2.0", "2.2.0", CHANGELOG.replace("[Unveröffentlicht]", "[2.2.0-rc]"))
        self.assertNotEqual(result.returncode, 0)

    def test_fails_on_non_semver(self):
        result = self.run_check("2.1", "2.1")
        self.assertNotEqual(result.returncode, 0)


class ReleaseWorkflowUsesCheckTest(unittest.TestCase):
    def test_version_step_runs_check_before_build(self):
        text = RELEASE.read_text(encoding="utf-8")
        build = text.split("\n  build:\n", 1)[1].split("\n  attest:\n", 1)[0]
        step = re.search(r"- name: Version prüfen\n(.*?)(?=\n      - )", build, re.S)
        self.assertIsNotNone(step, "Schritt „Version prüfen“ fehlt")
        self.assertIn('python3 .github/scripts/release_pruefen.py "$VERSION"', step.group(1))
        self.assertLess(build.index("Version prüfen"), build.index("build-push-action"))


def load_achtung():
    spec = importlib.util.spec_from_file_location("release_achtung", ACHTUNG)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ACHTUNG_LOG = """# Changelog

## [Unveröffentlicht]

## [2.1.0] – 2026-12-10

### Achtung beim Update
- **Umgebungsvariable umbenannt:** `FOO_BAR` heißt jetzt
  `FOO_BAZ`, siehe [README](https://example.invalid/readme).
- Port 9000 statt 8000.

### Hinzugefügt
- Etwas Neues.

## [2.0.0] – 2026-12-01

### Hinzugefügt
- Nichts zu beachten.

## [1.9.0] – 2026-11-01

### Achtung beim Update (Breaking Change)
- Pfade eingeschränkt.
"""


class ReleaseAttentionTest(unittest.TestCase):
    def setUp(self):
        self.mod = load_achtung()
        sys.path.insert(0, str(ROOT / "app"))
        sys.path.insert(0, str(ROOT / "tests"))
        import _isolation  # noqa: F401 – vor dem App-Import
        import updatecheck
        self.updatecheck = updatecheck

    def test_punkte_werden_je_eine_zeile(self):
        items = self.mod.attention_items(ACHTUNG_LOG, "2.1.0")
        self.assertEqual(items, ["**Umgebungsvariable umbenannt:** `FOO_BAR` heißt jetzt `FOO_BAZ`, siehe "
                                 "[README](https://example.invalid/readme).", "Port 9000 statt 8000."])
        self.assertEqual(self.mod.attention_items(ACHTUNG_LOG, "1.9.0"), ["Pfade eingeschränkt."])

    def test_ohne_abschnitt_nichts(self):
        self.assertEqual(self.mod.attention_items(ACHTUNG_LOG, "2.0.0"), [])
        self.assertEqual(self.mod.attention_items(ACHTUNG_LOG, "3.0.0"), [])
        self.assertEqual(self.mod.render([]), "")

    def test_update_hinweis_liest_die_zeilen(self):
        text = self.mod.render(self.mod.attention_items(ACHTUNG_LOG, "2.1.0")) + "## Container-Image\n"
        notes = self.updatecheck.attention_notes(text)
        self.assertEqual(notes, ["Achtung: Umgebungsvariable umbenannt: FOO_BAR heißt jetzt FOO_BAZ, siehe README.",
                                 "Achtung: Port 9000 statt 8000."], "Überschrift zählt nicht als eigene Zeile")

    def test_ueberschrift_passt_zum_update_hinweis(self):
        """Der Update-Hinweis erkennt die Überschrift des Abschnitts und liest dann nur ihn."""
        text = (self.mod.render(self.mod.attention_items(ACHTUNG_LOG, "2.1.0")) + "## Container-Image\n\n"
                "## What's Changed\n* Achtung-Zeilen neu sortiert by x in #3\n")
        self.assertRegex(self.mod.HEADING, self.updatecheck._ATTENTION_HEADING_RE)
        self.assertEqual(len(self.updatecheck.attention_notes(text)), 2)

    def test_echter_changelog(self):
        """Jede Version mit „### Achtung beim Update“ im CHANGELOG ergibt mindestens eine Achtung-Zeile."""
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        versions = [v for v in re.findall(r"^## \[(\d+\.\d+\.\d+)\]", text, re.M)
                    if "### Achtung beim Update" in (self.mod.version_body(text, v) or "")]
        self.assertTrue(versions)
        for version in versions:
            notes = self.updatecheck.attention_notes(self.mod.render(self.mod.attention_items(text, version)))
            self.assertTrue(notes, version)
            self.assertTrue(all(n.startswith("Achtung: ") for n in notes), version)

    def test_kommandozeile(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "CHANGELOG.md").write_text(ACHTUNG_LOG, encoding="utf-8")
            out = subprocess.run([sys.executable, str(ACHTUNG), "2.1.0", "--root", tmp], capture_output=True,
                                 text=True, check=True).stdout
            empty = subprocess.run([sys.executable, str(ACHTUNG), "2.0.0", "--root", tmp], capture_output=True,
                                   text=True, check=True).stdout
        self.assertTrue(out.startswith("## Vor dem Update lesen\n"))
        self.assertIn("\n- Achtung: Port 9000 statt 8000.\n", out)
        self.assertEqual(empty, "")

    def test_workflow_setzt_abschnitt_in_den_release_text(self):
        text = RELEASE.read_text(encoding="utf-8")
        publish = text.split("\n  publish:\n", 1)[1]
        step = publish[publish.index("- name: GitHub-Release anlegen"):]
        self.assertIn('python3 .github/scripts/release_achtung.py "$VERSION" > release-achtung.md', step)
        self.assertLess(step.index("cat release-achtung.md"), step.index('echo "## Container-Image"'))
        self.assertLess(step.index("cat release-achtung.md"), step.index("} > release-notes.md"))
        self.assertIn("uses: actions/checkout@", publish[:publish.index("- name: GitHub-Release anlegen")])


if __name__ == "__main__":
    unittest.main()
