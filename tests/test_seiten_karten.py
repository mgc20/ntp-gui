"""Seiten Quellen, Diagnose und Meldungen: Vertrauensbereiche auf einer Achse (agreement.js), Zeitleiste der Ereignisse
(eventstrip.js), Übersicht der Meldewege (notify.js) und Tabellen, die am Handy zu Karten werden (ui.stackTable)."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
JS = STATIC / "js"


def mod(path: str) -> str:
    return json.dumps((JS / path).resolve().as_uri())


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class ModellTest(unittest.TestCase):
    def run_node(self, body: str):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "run.mjs"
            script.write_text(body, encoding="utf-8")
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_gemeinsamer_bereich_nur_aus_glaubwuerdigen_quellen(self):
        out = self.run_node(f"""
const {{ agreementModel, place }} = await import({mod("agreement.js")});
const s = (name, low, high, used = true) => ({{ name, low, high, offset: low === null ? null : (low + high) / 2, used }});
const all = agreementModel([s("gps", -1e-6, 3e-6), s("a", -0.01, 0.002), s("falsch", 0.03, 0.04, false), s("weg", null, null)]);
const x = all.rows.filter((r) => r.measured).map((r) => [place(r.low, all.scale), place(r.high, all.scale)]);
const apart = agreementModel([s("a", 0, 1), s("b", 2, 3)]);
const single = agreementModel([s("a", 0, 1), s("b", 2, 3, false)]);
const none = agreementModel([s("weg", null, null)]);
console.log(JSON.stringify({{ overlap: all.overlap, trusted: all.trusted, measured: all.rows.map((r) => r.measured), x,
  zero: place(0, all.scale), ticks: all.ticks, apart: apart.overlap, single: [single.overlap, single.trusted], none: [none.scale, none.overlap] }}));
""")
        self.assertEqual(out["overlap"], {"low": -1e-6, "high": 3e-6})
        self.assertEqual(out["trusted"], 2, "eine Quelle, die falsch geht, zählt nicht mit")
        self.assertEqual(out["measured"], [True, True, True, False])
        self.assertEqual(out["zero"], 50)
        for low, high in out["x"]:
            self.assertTrue(0 <= low < high <= 100)
        self.assertGreater(out["x"][0][1] - out["x"][0][0], 3, "auch der schmalste Balken bleibt sichtbar")
        self.assertIn(0, out["ticks"])
        self.assertEqual(sorted(-t for t in out["ticks"]), out["ticks"], "Achse gerade um 0")
        self.assertIsNone(out["apart"])
        self.assertEqual(out["single"], [None, 1], "eine Quelle allein ergibt keine Übereinstimmung")
        self.assertEqual(out["none"], [None, None])

    def test_ereignisse_in_spuren(self):
        out = self.run_node(f"""
const {{ eventLanes }} = await import({mod("eventstrip.js")});
const e = (t, kind, level = "info") => ({{ t, kind, level }});
const few = eventLanes([e(100, "gps"), e(150, "source", "crit"), e(200, "gps"), e(10, "gps"), {{ kind: "gps" }}], 100, 200);
const many = eventLanes(Array.from({{ length: 12 }}, (_, i) => e(100 + i, `k${{i}}`)), 100, 200);
console.log(JSON.stringify({{ few, many: many.map((l) => [l.kind, l.marks.length]) }}));
""")
        self.assertEqual([lane["kind"] for lane in out["few"]], ["source", "gps"], "das Schwerste steht oben")
        self.assertEqual([m["x"] for m in out["few"][1]["marks"]], [0, 1], "nur Ereignisse im Zeitraum")
        self.assertEqual(out["few"][0]["marks"][0]["index"], 1)
        self.assertEqual(len(out["many"]), 7)
        self.assertEqual(out["many"][-1], [None, 6], "der Rest teilt sich eine Spur, nichts fehlt")

    def test_meldewege(self):
        out = self.run_node(f"""
globalThis.document = {{ addEventListener() {{}} }};
globalThis.window = {{ addEventListener() {{}} }};
const {{ notifyWays }} = await import({mod("pages/notify.js")});
const tones = (cfg, pings) => notifyWays(cfg, pings).map((w) => w.tone);
console.log(JSON.stringify({{
  empty: tones({{}}, {{ pings: [] }}),
  good: tones({{ channels: [{{ enabled: true, status: {{ state: "ok" }} }}], heartbeat: {{ enabled: true }}, mqtt: {{ enabled: true, connected: true }} }},
    {{ pings: [{{ state: "ok" }}] }}),
  bad: tones({{ channels: [{{ enabled: true, status: {{ state: "error" }} }}], heartbeat: {{ enabled: true, error: "x" }}, mqtt: {{ enabled: true, error: "x" }} }},
    {{ pings: [{{ state: "late" }}] }}),
  off: tones({{ channels: [{{ enabled: false, status: {{ state: "error" }} }}] }}, undefined),
}}));
""")
        self.assertEqual(out, {"empty": ["muted"] * 4, "good": ["good"] * 4, "bad": ["crit", "crit", "warn", "crit"], "off": ["muted"] * 4})


class HandyTest(unittest.TestCase):
    CSS = (STATIC / "app.css").read_text(encoding="utf-8")

    def test_tabellen_werden_zu_karten(self):
        for page in ("pages/sources.js", "pages/help.js", "pages/report.js", "pages/ptp.js", "pages/hardware.js", "calendar.js"):
            with self.subTest(page=page):
                self.assertIn("stackTable(", (JS / page).read_text(encoding="utf-8"))
        self.assertIn("content: attr(data-label)", self.CSS)

    def test_zustand_der_quelle_steht_am_handy_in_der_ersten_zeile(self):
        rule = re.search(r'\.src-cards \.src-row td\[data-col="state"\] \{([^}]+)\}', self.CSS).group(1)
        self.assertIn("grid-row: 1", rule)
        self.assertIn('"data-col": "state"', (JS / "pages" / "sources.js").read_text(encoding="utf-8"))

    def test_tablet_behaelt_den_zustand_im_bild(self):
        block = self.CSS[self.CSS.index("(min-width: 641px) and (max-width: 1239.98px)"):]
        self.assertRegex(block[:400], r'data-col="type"\], \[data-col="stratum"\], \[data-col="poll"\]\) \{ display: none')
        self.assertIn(".report-table tbody tr { display: grid", block)

    def test_saetze_unter_der_bewertung_enden_mit_punkt(self):
        for lang in ("de", "en"):
            report = json.loads((STATIC / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["pages"]["sources"]["report"]
            self.assertTrue(report["stand"].endswith("."), lang)

    def test_ruhig_bei_weniger_bewegung(self):
        self.assertRegex(self.CSS, r"prefers-reduced-motion: reduce\) \{\s*\.agree-poll, \.sky-beam \{ animation: none; \}")


if __name__ == "__main__":
    unittest.main()
