"""Kurze, einheitliche Texte: Längen und feste Namen.

  * ⓘ-Erklärungen (help*.js): höchstens 60 Wörter.
  * Einstellungen (settings.FIELDS): Hilfetext höchstens 40, Kurztext (hint) höchstens 20, Beschriftung höchstens
    5 Wörter (ein Zusatz in Klammern zählt bei der Beschriftung nicht).
  * Jede Sache hat genau einen Namen: Die früheren Namen aus ALTE_NAMEN stehen in keinem sichtbaren Text unter app/.

Kein Node nötig: Kommentare und Docstrings zählen nicht als sichtbarer Text.
"""

import ast
import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
STATIC = APP / "static"
JS = STATIC / "js"
sys.path.insert(0, str(APP))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401

import settings  # noqa: E402

HELP_WORDS = 60
FIELD_HELP_WORDS = 40
FIELD_HINT_WORDS = 20
LABEL_WORDS = 5

STRING = r'"(?:[^"\\\n]|\\.)*"'
ENTRY = re.compile(r"^  ([a-z][a-z0-9_]*): \{\s*title:\s*(" + STRING + r"),\s*text:\s*(" + STRING
                   + r"(?:\s*\+\s*" + STRING + r")*),?\s*\},?$", re.M)
ENTRY_START = re.compile(r"^  [a-z][a-z0-9_]*: \{\s*title:", re.M)

# Früherer Name → heutiger Name.
ALTE_NAMEN = {
    r"\bZeitwächter": "Lebenszeichen",
    r"\bZeugnis": "Quellen-Bewertung",
    r"\bVerbunds?\b": "Meine Server",
    r"\b(?:[Ee]igenen? )?Instanzen\b": "Meine Server",
    r"\bKurzzustand": "Status für meine Server",
    r"\bGerätep[aä]ss": "Steckbrief",
    r"\b(?:GPS-)?Fehlerschranke": "größter möglicher Fehler (Max. Fehler)",
    r"\bFalseticker": "geht falsch (x)",
    r"\bHoldover": "Freilauf",
    r"\bOrphan-Modus": "Zwei Server als gegenseitiger Ersatz (Orphan)",
    r"\bRückfall auf (?:den )?System-DNS": "System-DNS als Ersatz",
    r"\bBereitschaft \(/readyz\)": "/readyz: größter erlaubter Fehler",
    r"\bPrüf-Endpunkt": "Statusabfrage fürs Monitoring",
    r"\bInterfaces?\b": "Netzwerkkarte",
}
# Dasselbe für den englischen Katalog.
ALTE_NAMEN_EN = {
    r"\bwatchdog ping": "heartbeat",
    r"\breport card": "source rating",
    r"\bown instances\b": "my servers",
    r"^Instances$": "my servers",
    r"\bfederation\b": "my servers",
    r"\bshort status\b": "status for my servers",
    r"\bdevice pass(?:port)?\b": "device profile",
    r"\berror bound": "max. error",
    r"\bcheck endpoint": "monitoring check",
}
# Stellen, an denen das Wort bleiben muss: Datei (relativ zu app/) → [(genauer Ausschnitt, Grund)].
AUSNAHMEN = {
    "static/js/help.js": [("Der Fachbegriff dafür ist „Falseticker“.",
                           "chrony nennt es so – damit die Suche in der Hilfe den Eintrag findet")],
}


def words(text: str) -> int:
    """Zahl der Wörter; einzelne Zeichen wie „–“ oder „+“ zählen nicht."""
    return sum(1 for part in text.split() if re.search(r"\w", part))


def help_entries() -> dict[str, tuple[str, str, str]]:
    """Schlüssel → (Datei, Titel, Text) aus allen help*.js-Dateien mit Erklärungen."""
    out = {}
    for path in [JS / "help.js", *sorted(JS.glob("help-*.js"))]:
        source = path.read_text(encoding="utf-8")
        found = ENTRY.findall(source)
        if len(found) != len(ENTRY_START.findall(source)):
            raise AssertionError(f"{path.name}: nicht jeder Eintrag ließ sich lesen "
                                 f"({len(found)} von {len(ENTRY_START.findall(source))})")
        for key, title, text in found:
            if key in out:
                raise AssertionError(f"{key} steht in {out[key][0]} und {path.name}")
            out[key] = (path.name, json.loads(title), "".join(json.loads(s) for s in re.findall(STRING, text)))
    return out


def python_texts(path: Path):
    """(Zeile, Text) je String im Code, ohne Docstrings und Kommentare."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node.lineno, node.value


def code_lines(path: Path):
    """(Zeile, Code) einer JS- oder HTML-Datei ohne Kommentare."""
    source = path.read_text(encoding="utf-8")
    source = re.sub(r"(?ms)^[ \t]*/\*.*?\*/|<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), source)
    for number, line in enumerate(source.splitlines(), 1):
        if not line.lstrip().startswith("//"):
            yield number, re.sub(r"(?<=[\s;,{}()])//\s.*$", "", line)


def catalog_texts(path: Path):
    def walk(node, prefix):
        for key, value in node.items():
            if isinstance(value, dict):
                yield from walk(value, f"{prefix}{key}.")
            else:
                yield f"{prefix}{key}", value
    yield from walk(json.loads(path.read_text(encoding="utf-8")), "")


def visible_texts():
    """(Datei relativ zu app/, Stelle, Text) für alles, was jemand zu sehen bekommt."""
    for path in sorted(APP.rglob("*.py")):
        for where, text in python_texts(path):
            yield str(path.relative_to(APP)), where, text
    for path in sorted([*STATIC.rglob("*.js"), *STATIC.rglob("*.html")]):
        for where, text in code_lines(path):
            yield str(path.relative_to(APP)), where, text
    for path in sorted((STATIC / "i18n").glob("*.json")):
        for where, text in catalog_texts(path):
            yield str(path.relative_to(APP)), where, text


def old_names(rel: str, text: str) -> list[str]:
    for snippet, _reason in AUSNAHMEN.get(rel, []):
        text = text.replace(snippet, "")
    english = rel.endswith("/en.json")
    names = ALTE_NAMEN_EN if english else ALTE_NAMEN
    flags = re.I if english else 0
    return [f"„{m.group(0)}“ → {new}" for pattern, new in names.items() for m in [re.search(pattern, text, flags)] if m]


class HilfeLaengeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries = help_entries()

    def test_alle_eintraege_gelesen(self):
        self.assertGreater(len(self.entries), 300)
        for key in ("stratum", "err_auth", "backup_restore", "ui_language"):
            self.assertIn(key, self.entries)

    def test_hilfetexte_kurz(self):
        long = sorted(f"{name}: {key} ({words(text)} Wörter)" for key, (name, _title, text) in self.entries.items()
                      if words(text) > HELP_WORDS)
        self.assertEqual(long, [], f"ⓘ-Erklärungen mit mehr als {HELP_WORDS} Wörtern")


class EinstellungenLaengeTest(unittest.TestCase):
    def check(self, part: str, limit: int, clean=lambda text: text):
        long = [f"{key}.{part} ({words(clean(field.get(part) or ''))} Wörter)" for key, field in settings.FIELDS.items()
                if words(clean(field.get(part) or "")) > limit]
        self.assertEqual(long, [], f"{part}: mehr als {limit} Wörter")

    def test_hilfe(self):
        self.check("help", FIELD_HELP_WORDS)

    def test_kurztext(self):
        self.check("hint", FIELD_HINT_WORDS)

    def test_beschriftung(self):
        self.check("label", LABEL_WORDS, lambda text: re.sub(r"\([^)]*\)", " ", text))


class NamenTest(unittest.TestCase):
    def test_keine_frueheren_namen(self):
        found = [f"{rel}:{where} {hit}" for rel, where, text in visible_texts() for hit in old_names(rel, text)]
        self.assertEqual(found, [], "Frühere Namen in sichtbaren Texten")

    def test_ausnahmen_werden_noch_gebraucht(self):
        for rel, items in AUSNAHMEN.items():
            texts = "\n".join(text for name, _where, text in visible_texts() if name == rel)
            for snippet, reason in items:
                with self.subTest(file=rel, snippet=snippet):
                    self.assertTrue(reason)
                    self.assertIn(snippet, texts)

    def test_pruefung_erkennt_fruehere_namen(self):
        for text in ("Zeitwächter-Ping", "das Zeugnis der Quellen", "Eigene Instanzen", "im Verbund", "Gerätepass",
                     "GPS-Fehlerschranke", "Holdover-Test", "Prüf-Endpunkt", "alle Interfaces"):
            with self.subTest(text=text):
                self.assertTrue(old_names("x.py", text))
        for text in ("Verbunden", "holdover", "Orphan", "Rückfallebene", "Freilauf-Test"):
            with self.subTest(text=text):
                self.assertEqual(old_names("x.py", text), [])


if __name__ == "__main__":
    unittest.main()
