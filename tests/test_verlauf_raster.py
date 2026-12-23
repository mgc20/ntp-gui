"""Übersicht 1.15: Verläufe im Raster und gekoppelter Cursor.

  * createCursorBus (charts.js): Zeichnen gebündelt im nächsten Bild, Auslöser zeigt den Tooltip, Mitläufer nicht,
    abgehängte Flächen werden nach einer Frist abgemeldet, die Ansage wartet und nennt die Werte aller Teilnehmer,
    Ausblenden nur durch den Auslöser, Maus weg räumt nur einen Maus-Cursor ab, ein wiederhergestellter Fokus holt
    einen ausgeblendeten Cursor nicht zurück.
  * arrangeCharts (clockhistory.js): Das letzte von ungerade vielen offenen Diagrammen wird breit.
  * chartCard (ui.js): eingeklappte, flache Kurve als Zeile mit Sparkline und aktuellem Wert.
  * CSS, Zeitleiste und Texte: Raster ab etwa 1100 px, Druck ohne Fadenkreuz, „mehr Kontrast“ mit kräftigem
    Fadenkreuz, das Band nimmt am Bus teil, Hinweistext in de und en.
Der Browser-Rundgang dazu: tests/ui/verlauf.sh.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
JS = STATIC / "js"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_frontend_states import DOM  # noqa: E402 – dieselbe DOM-Attrappe


def mod(path: str) -> str:
    return json.dumps((JS / path).resolve().as_uri())


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class NodeTest(unittest.TestCase):
    def run_js(self, body: str):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dom.mjs").write_text(DOM, encoding="utf-8")
            script = Path(tmp) / "run.mjs"
            prelude = 'import { text, withAttr, ctx } from "./dom.mjs";\n'
            prelude += "globalThis.getComputedStyle = () => ({ getPropertyValue: () => \"\" });\n"
            script.write_text(prelude + body, encoding="utf-8")
            env = {**os.environ, "TZ": "UTC"}
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])


BUS = f"""
const ch = await import({mod("charts.js")});
let clock = 0;
const frames = [];
const timers = new Map();
let timerId = 0;
const spoken = [];
const bus = ch.createCursorBus({{
  schedule: (fn) => frames.push(fn), now: () => clock,
  wait: (fn, ms) => {{ timerId += 1; timers.set(timerId, {{ fn, at: clock + ms }}); return timerId; }},
  cancel: (id) => timers.delete(id), speak: (text) => spoken.push(text),
}});
const frame = () => {{ const list = frames.splice(0); for (const fn of list) fn(); return list.length; }};
const advance = (ms) => {{ clock += ms; for (const [id, t] of [...timers]) if (t.at <= clock) {{ timers.delete(id); t.fn(); }} }};
const log = [];
const member = (id, value, node = {{ isConnected: true }}) => {{
  bus.link({{ node, id, stamp: (t) => `T${{t}}`, update: (t, own) => {{ log.push([id, t, own]); return t === null ? null : [`${{id}} ${{value}}`]; }} }});
  return node;
}};
"""


class CursorBusTest(NodeTest):
    def test_buendelt_im_naechsten_bild_und_nur_der_ausloeser_zeigt_den_tooltip(self):
        out = self.run_js(BUS + """
member("a", 1); member("b", 2); member("band", 3);
bus.set(100, "a"); bus.set(160, "a");
const before = log.length;
const scheduled = frames.length;
frame();
console.log(JSON.stringify({ before, scheduled, log, time: bus.time(), origin: bus.origin() }));
""")
        self.assertEqual(out["before"], 0)          # nichts sofort, erst im nächsten Bild
        self.assertEqual(out["scheduled"], 1)       # zwei set → ein Bild
        self.assertEqual(out["log"], [["a", 160, True], ["b", 160, False], ["band", 160, False]])
        self.assertEqual(out["time"], 160)
        self.assertEqual(out["origin"], "a")

    def test_ansage_wartet_und_nennt_alle_werte(self):
        out = self.run_js(BUS + """
member("a", "+1 µs"); member("b", "± 3 ms");
bus.set(100, "a", true); frame(); advance(200);
bus.set(110, "a", true); frame();
const early = spoken.length;
advance(ch.CURSOR_ANNOUNCE_MS);
const once = [...spoken];
// Ohne announce (Maus): keine Ansage.
bus.set(120, "a"); frame(); advance(2000);
console.log(JSON.stringify({ early, once, after: spoken.length }));
""")
        self.assertEqual(out["early"], 0)
        self.assertEqual(out["once"], ["T110: a +1 µs; b ± 3 ms"])   # nur die letzte Stellung, Zeit vom Auslöser
        self.assertEqual(out["after"], 1)

    def test_ausblenden_nur_durch_den_ausloeser(self):
        out = self.run_js(BUS + """
member("a", 1); member("b", 2);
bus.set(100, "a"); frame();
bus.clear("b"); frame();
const kept = bus.time();
bus.clear("a"); frame();
console.log(JSON.stringify({ kept, time: bus.time(), last: log.slice(-2) }));
""")
        self.assertEqual(out["kept"], 100)
        self.assertIsNone(out["time"])
        self.assertEqual(out["last"], [["a", None, False], ["b", None, False]])

    def test_maus_weg_raeumt_nur_einen_maus_cursor_ab(self):
        out = self.run_js(BUS + """
member("a", 1);
bus.set(100, "a", true, false); frame();
bus.pointerAway();
const keyboard = bus.time();
bus.set(110, "a", false, true); frame();
bus.pointerAway();
console.log(JSON.stringify({ keyboard, mouse: bus.time() }));
""")
        self.assertEqual(out["keyboard"], 100)      # Tastatur-Cursor bleibt
        self.assertIsNone(out["mouse"])

    def test_abgehaengte_flaechen_werden_abgemeldet(self):
        out = self.run_js(BUS + """
const old = member("alt", 1);
member("neu", 2);
const fresh = { isConnected: false };
member("frisch", 3, fresh);
old.isConnected = false;
clock = 3000;
member("spaet", 4, { isConnected: false });
bus.set(100, "neu"); frame();
const size = bus.size();
const seen = log.map((e) => e[0]);
console.log(JSON.stringify({ size, seen }));
""")
        # „alt“ und „frisch“ sind älter als 2 s und nicht eingehängt → weg; „spaet“ ist eben gebaut → bleibt.
        self.assertEqual(out["seen"], ["neu"])
        self.assertEqual(out["size"], 2)

    def test_neue_flaeche_zeichnet_den_stehenden_zeitpunkt_mit(self):
        out = self.run_js(BUS + """
member("a", 1);
bus.set(100, "a"); frame();
member("b", 2);
const n = frame();
console.log(JSON.stringify({ n, last: log.slice(-1) }));
""")
        self.assertEqual(out["n"], 1)
        self.assertEqual(out["last"], [["b", 100, False]])

    def test_wiederhergestellter_fokus_holt_ausgeblendeten_cursor_nicht_zurueck(self):
        out = self.run_js(BUS + """
member("a", 1);
const fresh = bus.wantsFocusCursor({ relatedTarget: null }, true);
bus.set(100, "a"); frame(); bus.clear("a"); frame();
const restored = bus.wantsFocusCursor({ relatedTarget: null }, true);
const tab = bus.wantsFocusCursor({ relatedTarget: {} }, true);
const later = bus.wantsFocusCursor({ relatedTarget: null }, false);
bus.set(120, "a");
const showing = bus.wantsFocusCursor({ relatedTarget: {} }, false);
bus.reset();
console.log(JSON.stringify({ fresh, restored, tab, later, showing, afterReset: bus.wantsFocusCursor({}, true), size: bus.size() }));
""")
        self.assertTrue(out["fresh"])
        self.assertFalse(out["restored"])
        self.assertTrue(out["tab"])
        self.assertTrue(out["later"])
        self.assertFalse(out["showing"])            # steht schon einer, zeigt der Fokus keinen zweiten
        self.assertTrue(out["afterReset"])
        self.assertEqual(out["size"], 0)

    def test_wiederhergestellter_fokus_uebernimmt_keinen_maus_cursor(self):
        out = self.run_js(BUS + """
member("a", 1); member("b", 2);
// Fokus liegt in a, die Maus steht über b; nach dem Neuaufbau stellt app.js den Fokus in a wieder her.
bus.set(100, "b", false, true); frame();
const restored = bus.takeFocus("a", { relatedTarget: null }, true);
const originAfterRestore = bus.origin();
// Die Maus verlässt die Fläche, ohne über dem neuen b noch eine Bewegung auszulösen.
bus.pointerAway(); frame();
const afterLeave = bus.time();
// Echter Fokuswechsel (Tab, relatedTarget gesetzt): a übernimmt, und Maus weg räumt nicht mehr ab.
bus.set(120, "b", false, true);
const tab = bus.takeFocus("a", { relatedTarget: {} }, true);
bus.pointerAway();
const kept = bus.time();
const own = bus.takeFocus("a", { relatedTarget: {} }, false);
console.log(JSON.stringify({ restored, originAfterRestore, afterLeave, tab, origin: bus.origin(), kept, own,
  tooltip: log.filter((e) => e[2]).map((e) => e[0]) }));
""")
        self.assertFalse(out["restored"])
        self.assertEqual(out["originAfterRestore"], "b")
        self.assertIsNone(out["afterLeave"])        # überall weg, nichts bleibt hängen
        self.assertTrue(out["tab"])
        self.assertEqual(out["origin"], "a")
        self.assertEqual(out["kept"], 120)
        self.assertFalse(out["own"])                # hat ihn schon
        self.assertEqual(out["tooltip"], ["b"])     # der Tooltip sprang nie nach a, solange die Maus über b stand

    def test_viele_neuaufbauten_ohne_cursor_halten_nichts_fest(self):
        out = self.run_js(BUS + """
// Eine Stunde Neuaufbau alle 5 s mit fünf Flächen, niemand benutzt den Cursor.
const ids = ["a", "b", "c", "d", "band"];
let current = [];
for (let n = 0; n < 720; n += 1) {
  clock += 5000;
  for (const node of current) node.isConnected = false;
  current = ids.map((id) => member(id, 1, { isConnected: false }));
  for (const node of current) node.isConnected = true;
}
const size = bus.size();
// Auch schneller als die Frist (mehrmals je Sekunde): dieselbe id ersetzt den abgehängten Vorgänger.
for (let n = 0; n < 200; n += 1) {
  clock += 100;
  for (const node of current) node.isConnected = false;
  current = ids.map((id) => member(id, 1, { isConnected: false }));
  for (const node of current) node.isConnected = true;
}
console.log(JSON.stringify({ size, fast: bus.size() }));
""")
        self.assertLessEqual(out["size"], 10)
        self.assertLessEqual(out["fast"], 10)

    def test_ansage_ohne_wert_kommt_aus_dem_katalog(self):
        out = self.run_js(BUS + """
bus.link({ node: { isConnected: true }, id: "leer", update: () => [] });
bus.set(100, "leer", true); frame(); advance(ch.CURSOR_ANNOUNCE_MS);
console.log(JSON.stringify({ spoken }));
""")
        self.assertEqual(len(out["spoken"]), 1)
        self.assertNotIn("kein Wert", out["spoken"][0])
        self.assertIn("cursor_none", out["spoken"][0])   # in Node ohne Katalog steht der Schlüssel da

    def test_set_ohne_zahl_wird_ignoriert(self):
        out = self.run_js(BUS + """
member("a", 1);
bus.set(null, "a"); bus.set(NaN, "a"); bus.set("12", "a");
console.log(JSON.stringify({ frames: frames.length, time: bus.time() }));
""")
        self.assertEqual(out["frames"], 0)
        self.assertIsNone(out["time"])


class ServerzeitTest(NodeTest):
    def test_achsen_in_der_zeitzone_des_servers(self):
        """Browser in UTC, Server in Berlin bzw. mit festem Abstand: Ticks auf runden Ortszeiten des Servers, auch
        über die Umstellung (23 und 25 Stunden) und bei halben Stunden."""
        out = self.run_js(f"""
const ch = await import({mod("charts.js")});
const util = await import({mod("util.js")});
const at = (text) => Date.parse(text) / 1000;
const ticks = (from, to, max) => ch.timeTicks(at(from), at(to), max).ticks.map((t) => ch.fmtStamp(t, 90000));
const iso = (from, to, max) => ch.timeTicks(at(from), at(to), max).ticks.map((t) => new Date(t * 1000).toISOString().slice(11, 16));
const out = {{ before: ticks("2026-07-01T00:30:00Z", "2026-07-02T00:30:00Z", 4) }};
util.noteServerZone({{ tz_name: "Europe/Berlin", utc_offset: 7200 }});
Object.assign(out, {{
  day: ticks("2026-07-01T00:30:00Z", "2026-07-02T00:30:00Z", 4),
  days: iso("2026-10-23T06:00:00Z", "2026-10-27T06:00:00Z", 5),
  spring: ticks("2026-03-28T23:30:00Z", "2026-03-29T05:30:00Z", 6),
  autumn: iso("2026-10-24T21:30:00Z", "2026-10-25T04:30:00Z", 7),
  offsets: [at("2026-01-01T00:00:00Z"), at("2026-07-01T00:00:00Z") + 0.5].map((t) => util.zoneOffset(t)),
}});
util.noteServerZone({{ tz_name: "Asia/Kolkata" }});
out.half = iso("2026-07-01T00:00:00Z", "2026-07-01T03:00:00Z", 3);
util.noteServerZone({{ utc_offset: -3600 }});
out.fixed = iso("2026-07-01T00:30:00Z", "2026-07-02T00:30:00Z", 4);
util.noteServerZone(null);
console.log(JSON.stringify(out));
""")
        self.assertEqual(out["before"], ["01.07. 06:00", "01.07. 12:00", "01.07. 18:00", "02.07. 00:00"])
        self.assertEqual(out["day"], ["01.07. 06:00", "01.07. 12:00", "01.07. 18:00", "02.07. 00:00"])
        self.assertEqual(out["days"], ["22:00", "22:00", "23:00", "23:00"])
        self.assertEqual(out["spring"], [f"29.03. {h}:00" for h in ("01", "03", "04", "05", "06", "07")])
        self.assertEqual(out["autumn"], ["22:00", "23:00", "00:00", "02:00", "03:00", "04:00"])
        self.assertEqual(out["offsets"], [3600, 7200])
        self.assertEqual(out["half"], ["00:30", "01:30", "02:30"])
        self.assertEqual(out["fixed"], ["01:00", "07:00", "13:00", "19:00"])


class RasterTest(NodeTest):
    def test_letztes_von_ungerade_vielen_offenen_diagrammen_wird_breit(self):
        out = self.run_js(f"""
const ov = await import({mod("clockhistory.js")});
const card = (collapsed) => {{
  const classes = new Set(collapsed ? ["is-collapsed"] : []);
  return {{ classList: {{ contains: (c) => classes.has(c), toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)) }}, classes }};
}};
const run = (pattern) => {{
  const nodes = pattern.map(card);
  const attrs = {{}};
  const grid = {{ childNodes: nodes, setAttribute: (k, v) => {{ attrs[k] = v; }} }};
  const open = ov.arrangeCharts(grid);
  return {{ open, attr: attrs["data-open"], wide: nodes.map((n) => n.classes.has("chart-odd-last")) }};
}};
console.log(JSON.stringify({{
  four: run([false, false, false, false]),
  three: run([false, true, false, false]),
  one: run([true, false, true, true]),
  none: run([true, true]),
}}));
""")
        self.assertEqual(out["four"], {"open": 4, "attr": "4", "wide": [False] * 4})
        self.assertEqual(out["three"], {"open": 3, "attr": "3", "wide": [False, False, False, True]})
        self.assertEqual(out["one"], {"open": 1, "attr": "1", "wide": [False, True, False, False]})
        self.assertEqual(out["none"]["open"], 0)

    def test_flache_kurve_als_zeile_mit_sparkline_und_wert(self):
        out = self.run_js(f"""
const ui = await import({mod("ui.js")});
const ch = await import({mod("charts.js")});
const c = ctx();
c.afterRender = (fn) => fn();
const pts = (fn) => Array.from({{ length: 30 }}, (_, i) => [1783000000 + i * 60, fn(i)]);
let sparks = 0;
const spark = () => {{ sparks += 1; return ch.sparkline(pts(() => 2), {{}}); }};
const make = (title, points, extra = {{}}) => ui.chartCard(c, {{ title, key: title, series: [{{ points }}],
  format: (v) => `${{v.toFixed(3)}} ppm`, draw: () => {{}}, spark, current: 2.5, ...extra }});
const flat = make("Frequenzfehler", pts(() => 2));
const flatNoValue = make("Ohne Wert", pts(() => 2), {{ current: undefined }});
const moving = make("Bewegt", pts((i) => Math.sin(i)));
const empty = make("Leer", []);
console.log(JSON.stringify({{ flat: text(flat), sparkRow: withAttr(flat, "class", "chart-line-spark").length,
  value: withAttr(flat, "class", "chart-line-value").map((n) => n.textContent),
  noValue: withAttr(flatNoValue, "class", "chart-line-value").length,
  movingSpark: withAttr(moving, "class", "chart-line-spark").length, emptySpark: withAttr(empty, "class", "chart-line-spark").length,
  sparks }}));
""")
        self.assertIn("stabil um 2.000 ppm", out["flat"])
        self.assertEqual(out["sparkRow"], 1)
        # Ohne geladenen Katalog steht in Node der Schlüssel da; im Browser „jetzt“ (de.json).
        self.assertEqual(len(out["value"]), 1)
        self.assertTrue(out["value"][0].endswith("2.500 ppm"), out["value"])
        self.assertEqual(out["noValue"], 0)
        self.assertEqual(out["movingSpark"], 0)
        self.assertEqual(out["emptySpark"], 0)
        self.assertEqual(out["sparks"], 2)          # nur für die beiden flachen Karten gebaut


class QuelltextTest(unittest.TestCase):
    def test_css_raster_druck_und_kontrast(self):
        css = (STATIC / "app.css").read_text(encoding="utf-8")
        self.assertIn("@media (max-width: 1099.98px) { .charts-grid { grid-template-columns: 1fr; } }", css)
        self.assertIn(".charts-grid > .chart-card.chart-odd-last { grid-column: 1 / -1; }", css)
        self.assertIn('.charts-grid[data-open="3"] { grid-template-columns: repeat(3, minmax(0, 1fr)); }', css)
        self.assertIn(".chart-cursor, .chart-marker, .chart-wrap > .tooltip, .timeline-linked, .timeline-tip { display: none !important; }", css)
        contrast = css[css.index("@media (prefers-contrast: more)"):]
        contrast = contrast[:contrast.index("\n}\n")]
        self.assertIn(".chart-cursor { stroke: var(--ink); stroke-width: 1.5; stroke-dasharray: none; }", contrast)

    def test_band_und_uebersicht_nehmen_teil(self):
        timeline = (JS / "timeline.js").read_text(encoding="utf-8")
        self.assertIn("linkCursor({ node: track", timeline)
        self.assertIn('track.setAttribute("data-cursor-link", "")', timeline)
        clock = (JS / "clockhistory.js").read_text(encoding="utf-8")
        self.assertIn("cursorLabel: title", clock)
        self.assertIn("arrangeCharts(charts);", clock)
        day = (JS / "dayview.js").read_text(encoding="utf-8")
        self.assertIn("linkCursor({ node: flow.node", day)
        self.assertEqual(day.count('"data-cursor-link": ""'), 2)
        charts = (JS / "charts.js").read_text(encoding="utf-8")
        self.assertIn("linkCursor({ node: svg, id: cursorId", charts)
        self.assertIn('svg.setAttribute("data-cursor-link", "")', charts)
        # Kein Zoom per Ziehen in diesem Schritt; Touch-Scrollen bleibt erlaubt.
        self.assertNotIn("zoom", charts.lower())
        css = (STATIC / "app.css").read_text(encoding="utf-8")
        self.assertIn("touch-action: pan-y", css)

    def test_texte_in_beiden_sprachen(self):
        for lang in ("de", "en"):
            data = json.loads((STATIC / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertTrue(data["pages"]["charts"]["now"])
            self.assertIn("Esc", data["pages"]["charts"]["cursor_hint"])
            self.assertTrue(data["pages"]["charts"]["cursor_none"])
            self.assertIn("Esc", data["pages"]["timeline"]["band_hint"])

    def test_bild_auf_heisst_ueberall_spaeter_und_esc_auf_dem_band(self):
        charts = (JS / "charts.js").read_text(encoding="utf-8")
        timeline = (JS / "timeline.js").read_text(encoding="utf-8")
        self.assertIn("PageUp: at + jump, PageDown: at - jump", charts)
        self.assertIn("PageUp: i + 12, PageDown: i - 12", timeline)
        self.assertIn('event.key === "Escape") cursorBus.clear();', timeline)
        # Das Band übernimmt beim Fokus einen stehenden Zeitpunkt aus den Diagrammen.
        self.assertIn("cursorBus.takeFocus(cursorId, event, restoring)", timeline)
        self.assertIn("cursorBus.takeFocus(cursorId, event, restoring)", charts)
        self.assertNotIn('"kein Wert"', charts)


if __name__ == "__main__":
    unittest.main()
