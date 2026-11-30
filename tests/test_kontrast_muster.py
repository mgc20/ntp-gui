"""Barrierefreiheit 1.13: mehr Kontrast und Zustände nicht nur über Farbe.

  * prefers-contrast: more: Schrift-Tokens mindestens 7:1 auf allen Flächen in beiden Themen, keine
    Soft-Flächen, Linienstärke der Diagramme über --chart-line-width (charts.js lineWidth).
  * Muster: synchron flach, Warnung schraffiert, Fehler kariert, Holdover gepunktet – im Band „Heute“, in
    Legende und Tooltip, auf den Zustandschips und am Punkt der Statuspille; forced-colors behält sie.
  * Tooltip des Bands nennt den Zustand als Wort, der Chip im Dialog trägt sein Muster (data-state).
"""

import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_darstellung_t1 import CSS, THEMES, media_block, over, ratio, resolve, rules  # noqa: E402
from test_frontend_states import JS, NodeTest, mod  # noqa: E402

MORE = media_block("prefers-contrast: more")
SURFACES = ("--bg", "--surface", "--surface-2", "--surface-3")
TEXT_TOKENS = ("--ink", "--ink-2", "--ink-muted", "--good-ink", "--warn-ink", "--crit-ink", "--info-ink", "--accent")


def base_tokens(theme: str) -> dict:
    match = re.search(r':root\[data-theme="%s"\]\s*\{(.*?)\n\}' % theme, CSS, re.S)
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", match.group(1)))


def more_tokens(theme: str) -> dict:
    """Grund-Tokens des Themas, überschrieben mit denen aus @media (prefers-contrast: more)."""
    match = re.search(r':root\[data-theme="%s"\]\s*\{(.*?)\}' % theme, MORE, re.S)
    tokens = dict(base_tokens(theme))
    tokens.update(re.findall(r"(--[\w-]+):\s*([^;]+);", match.group(1)))
    return tokens


def body_of(selector: str, text: str = CSS) -> str:
    """Alle Deklarationen der Regeln, deren Selektorliste genau diesen Selektor enthält."""
    out = []
    for selectors, body in rules(text):
        if selector in [s.strip() for s in selectors.split(",")]:
            out.append(body)
    return "\n".join(out)


class MehrKontrastTest(unittest.TestCase):
    def test_block_vorhanden_und_beide_themen(self):
        self.assertTrue(MORE.strip(), "kein @media (prefers-contrast: more)")
        for theme in THEMES:
            self.assertRegex(MORE, r':root\[data-theme="%s"\]' % theme)

    def test_schrift_mindestens_7_zu_1(self):
        for theme in THEMES:
            tokens = more_tokens(theme)
            for token in TEXT_TOKENS:
                for surface in SURFACES:
                    with self.subTest(theme=theme, token=token, surface=surface):
                        fg, bg = resolve(f"var({token})", tokens), resolve(f"var({surface})", tokens)
                        self.assertGreaterEqual(ratio(fg, bg), 7.0, f"{theme}: {token} auf {surface}")

    def test_keine_soft_flaechen(self):
        for theme in THEMES:
            tokens = more_tokens(theme)
            for tone in ("good", "warn", "crit", "info", "accent"):
                with self.subTest(theme=theme, tone=tone):
                    self.assertEqual(tokens[f"--{tone}-soft"].strip(), "transparent")
        # Ohne Tönung tragen die Chips einen Rand in ihrer Schriftfarbe.
        self.assertIn("border-color: currentColor", body_of('.badge[data-tone="warn"]', MORE))

    def test_staerkere_raender(self):
        for theme in THEMES:
            base, more = base_tokens(theme), more_tokens(theme)
            surface = resolve(more["--surface"], more)
            with self.subTest(theme=theme):
                self.assertGreater(ratio(resolve(more["--border"], more), surface),
                                   ratio(resolve(base["--border"], base), surface) + 1)
                self.assertGreaterEqual(ratio(resolve(more["--border"], more), surface), 3.0)

    def test_schrift_auf_statusflaechen_bleibt_lesbar(self):
        """Primärknopf, Zähler und Symbole auf gefüllten Statuspunkten unter „mehr Kontrast“ ≥ 7:1."""
        for theme in THEMES:
            tokens = more_tokens(theme)
            on = resolve("var(--on-status)", tokens)
            for fill in ("--good", "--warn", "--crit", "--info", "--accent", "--ink-muted"):
                with self.subTest(theme=theme, fill=fill):
                    self.assertGreaterEqual(ratio(on, resolve(f"var({fill})", tokens)), 7.0)

    def test_tooltip_ohne_durchscheinen(self):
        body = body_of(".tooltip", MORE)
        self.assertIn("background: var(--surface)", body)
        self.assertIn("backdrop-filter: none", body)

    def test_tippflaechen_der_linkknoepfe(self):
        self.assertIn("min-height: 24px", body_of("button.link"))
        self.assertIn("min-height: 24px", body_of("details.enforce-names summary"))

    def test_linienstaerke_als_variable(self):
        self.assertRegex(body_of(":root", MORE), r"--chart-line-width:\s*2\s*;")
        self.assertNotRegex(re.sub(r"@media[^{]*\{.*", "", CSS, flags=re.S), r"--chart-line-width:\s*\d")


class MusterTest(unittest.TestCase):
    PATTERN = {"warn": "--pat-warn", "crit": "--pat-crit", "holdover": "--pat-hold"}

    def test_muster_definiert_und_verschieden(self):
        root = body_of(":root")
        found = dict(re.findall(r"(--pat-\w+):\s*([^;]+);", root))
        self.assertEqual(set(found), {"--pat-warn", "--pat-crit", "--pat-hold"})
        self.assertIn("linear-gradient", found["--pat-warn"])      # schraffiert
        self.assertIn("conic-gradient", found["--pat-crit"])       # kariert
        self.assertIn("radial-gradient", found["--pat-hold"])      # gepunktet
        for theme in THEMES:
            self.assertIn("--pattern-ink", base_tokens(theme))

    def test_band_legende_chips_und_pille(self):
        for state, var in self.PATTERN.items():
            for selector in (f'.timeline-seg[data-state="{state}"]', f'.timeline-swatch[data-state="{state}"]'):
                with self.subTest(selector=selector):
                    self.assertIn(f"background-image: var({var})", body_of(selector))
        chips = {"warn": '.badge[data-tone="warn"]::before', "crit": '.badge[data-tone="crit"]::before',
                 "holdover": '.badge[data-state="holdover"]::before'}
        for state, selector in chips.items():
            with self.subTest(selector=selector):
                self.assertIn(f"background-image: var({self.PATTERN[state]})", body_of(selector))
        for state in ("warn", "crit"):
            with self.subTest(pill=state):
                self.assertIn(f"background-image: var({self.PATTERN[state]})", body_of(f'.pill[data-state="{state}"] .dot'))

    def test_synchron_flach_keine_daten_wie_bisher(self):
        for selector in ('.timeline-seg[data-state="good"]', '.badge[data-tone="good"]::before'):
            with self.subTest(selector=selector):
                body = body_of(selector)
                self.assertTrue(body)
                self.assertNotIn("gradient", body)
                self.assertNotIn("background-image", body)
        self.assertIn("background: transparent", body_of('.timeline-seg[data-state="none"]'))
        self.assertIn("repeating-linear-gradient(135deg, var(--surface-2)", body_of('.timeline-swatch[data-state="none"]'))

    def test_forced_colors_behaelt_muster(self):
        block = media_block("forced-colors: active")
        for selector in (".timeline-seg", ".timeline-swatch", ".badge::before", ".pill .dot"):
            with self.subTest(selector=selector):
                self.assertTrue(any(selector in [s.strip() for s in sel.split(",")] and "forced-color-adjust: none" in body
                                    for sel, body in rules(block)), selector)

    def test_muster_hebt_sich_ab(self):
        """Musterstriche heben sich von jeder Zustandsfarbe ab (sonst wären sie in Graustufen unsichtbar)."""
        for theme in THEMES:
            for tokens in (base_tokens(theme), more_tokens(theme)):
                ink = resolve(tokens["--pattern-ink"], tokens)
                for fill in ("--warn", "--crit", "--info"):
                    with self.subTest(theme=theme, fill=fill):
                        ground = resolve(f"var({fill})", tokens)
                        self.assertGreaterEqual(ratio(over(ink, ground), ground), 2.0)


class LinienUndTooltipTest(NodeTest):
    def test_line_width_liest_css_variable(self):
        out = self.run_js(f"""
globalThis.getComputedStyle = () => ({{ getPropertyValue: (n) => n === "--chart-line-width" ? globalThis.W : "" }});
const ch = await import({mod("charts.js")});
const res = {{}};
for (const w of ["", " 2", "3", "x"]) {{ globalThis.W = w; res[w] = [ch.lineWidth(1.5), ch.lineWidth(1.6), ch.lineWidth(2)]; }}
globalThis.getComputedStyle = undefined;
res.noDom = ch.lineWidth(1.6);
console.log(JSON.stringify(res));
""")
        self.assertEqual(out[""], [1.5, 1.6, 2])
        self.assertEqual(out[" 2"], [2, 2, 2])
        self.assertEqual(out["3"], [3, 3, 3])
        self.assertEqual(out["x"], [1.5, 1.6, 2])
        self.assertEqual(out["noDom"], 1.6)

    def test_tooltip_mit_muster_und_zustandswort(self):
        out = self.run_js(f"""
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(json.loads((JS.parent / "i18n" / "de.json").read_text(encoding="utf-8")))}, en: {{}} }}, "de");
const tl = await import({mod("timeline.js")});
const res = {{}};
for (const code of ["g", "w", "c", "h", "n", "?"]) {{
  const nodes = tl.tipContent("03:00", "03:05", code);
  const box = document.createElement("div");
  box.append(...nodes);
  res[code] = {{ swatch: nodes[0].attrs["data-state"], cls: nodes[0].attrs.class, text: box.textContent, word: nodes[2].textContent }};
}}
const chips = ["holdover", "warn", "g", "unbekannt"].map((s) => {{ const b = tl.stateBadge(s);
  return [b.attrs["data-state"], b.attrs["data-tone"], b.textContent]; }});
console.log(JSON.stringify({{ res, chips }}));
""")
        res = out["res"]
        want = {"g": ("good", "synchron"), "w": ("warn", "Warnung"), "c": ("crit", "Fehler"), "h": ("holdover", "Holdover"),
                "n": ("none", None), "?": ("none", None)}
        for code, (state, word) in want.items():
            with self.subTest(code=code):
                self.assertEqual(res[code]["swatch"], state)
                self.assertEqual(res[code]["cls"], "timeline-swatch")
                self.assertIn("03:00–03:05: ", res[code]["text"])
                self.assertNotIn("pages.timeline", res[code]["word"])
                if word:
                    self.assertIn(word, res[code]["word"])
        self.assertEqual(res["n"]["word"], res["?"]["word"])
        self.assertEqual(out["chips"][0][:2], ["holdover", "info"])
        self.assertEqual(out["chips"][1][:2], ["warn", "warn"])
        self.assertEqual(out["chips"][2][:2], ["good", "good"])
        self.assertEqual(out["chips"][3][:2], ["none", "muted"])
        self.assertNotIn("pages.timeline", out["chips"][3][2])


if __name__ == "__main__":
    unittest.main()
