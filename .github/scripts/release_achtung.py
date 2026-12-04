#!/usr/bin/env python3
"""Abschnitt „### Achtung beim Update“ einer Version aus CHANGELOG.md für den GitHub-Release-Text.

Aufruf (im Release-Workflow, Schritt „GitHub-Release anlegen“):

    python3 .github/scripts/release_achtung.py 1.15.0

Gibt Markdown auf stdout aus – oder nichts, wenn die Version keinen solchen Abschnitt hat. Jeder Punkt
des Abschnitts wird zu genau einer Zeile, die mit „Achtung:“ beginnt. Der Update-Hinweis (app/updatecheck.py,
attention_notes) liest im Release-Text nur Zeilen mit „Achtung“, „BREAKING“ oder „⚠“; über mehrere Zeilen
umbrochene Punkte kämen dort sonst nur als Überschrift an. Die Überschrift selbst enthält das Wort nicht,
damit sie nicht als eigene, inhaltsleere Achtung-Zeile zählt. Steht der Abschnitt im Release-Text, liest der
Update-Hinweis nur ihn (bis zur nächsten „## “-Überschrift) – die automatisch erzeugten Release-Notizen darunter
zählen nicht.

Nur Standardbibliothek; wird auch von tests/test_release_version.py benutzt.
"""

import argparse
import re
import sys
from pathlib import Path

SECTION_RE = re.compile(r"^## \[([^\]]+)\]", re.M)
ATTENTION_RE = re.compile(r"^### Achtung beim Update\b.*$", re.M)
HEADING = "## Vor dem Update lesen"
INTRO = "Bei dieser Version musst du vor oder nach dem Update etwas selbst tun oder prüfen:"


def version_body(text: str, version: str) -> str | None:
    """Text des Abschnitts „## [version]“ bis zum nächsten „## [“ (ohne Überschrift), sonst None."""
    matches = list(SECTION_RE.finditer(text))
    for index, match in enumerate(matches):
        if match.group(1) == version:
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            return text[match.end():end]
    return None


def attention_items(text: str, version: str) -> list[str]:
    """Punkte unter „### Achtung beim Update“ der Version, je Punkt eine Zeile (Folgezeilen angehängt)."""
    body = version_body(text, version)
    if body is None:
        return []
    match = ATTENTION_RE.search(body)
    if not match:
        return []
    rest = body[match.end():]
    end = re.search(r"^#{1,3} ", rest, re.M)
    rest = rest[:end.start()] if end else rest
    items: list[str] = []
    for line in rest.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if line.startswith(("- ", "* ")):
            items.append(stripped[2:].strip())
        elif items:
            items[-1] += " " + stripped
        else:
            items.append(stripped)
    return [re.sub(r"\s+", " ", item) for item in items if item]


def render(items: list[str]) -> str:
    if not items:
        return ""
    lines = [HEADING, "", INTRO, ""]
    lines += [f"- Achtung: {item}" for item in items]
    return "\n".join(lines) + "\n\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    text = (args.root / "CHANGELOG.md").read_text(encoding="utf-8")
    sys.stdout.write(render(attention_items(text, args.version)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
