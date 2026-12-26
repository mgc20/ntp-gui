"""T2 GUI-Erneuerung, erster Teil: Bausteine in ui.js und Zahlen in util.js (docs/konzept/version-1.6.md).

  * Zahlenformate (fmtNumber, fmtSeconds, fmtDuration, fmtPpm, fmtDate) im echten JS-Interpreter:
    passende Einheit, keine Nullen am Ende („± 1 ms“ statt „± 1,000 ms“), Komma im Deutschen,
    Punkt im Englischen, ISO-Zeiten formatiert.
  * Akzeptanzkriterium „kein Text \\d,000 und kein \\d.\\d+ (s|ms) in deutscher Sprache“: über viele
    Größenordnungen und an gerenderten Seiten mit Testdaten.
  * Bausteine: statCard, kvRow, rangePicker, emptyState/errorState, chartCard, infoButton.
  * Lint-Regeln per grep: kein toFixed und keine eigenen toLocale*-Aufrufe in den Seiten, feste
    Nachkommastellen (fmtFixed) nur in Achsenbeschriftungen.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
JS = STATIC / "js"
PAGES = sorted((JS / "pages").glob("*.js"))
CSS = re.sub(r"/\*.*?\*/", "", (STATIC / "app.css").read_text(encoding="utf-8"), flags=re.S)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from test_frontend_states import DOM  # noqa: E402 – dieselbe DOM-Attrappe wie die T1-Tests

# Im Deutschen verboten: „1,000 ms“ (liest sich als tausend) und Punkt als Dezimalzeichen vor s/ms.
FORBIDDEN_DE = re.compile(r"\d,000(?:\s|$)|\d\.\d+ (?:s|ms)\b")
# Strenger für Werte mit Einheit: keine Null am Ende der Nachkommastellen (deutsches Komma).
TRAILING_ZERO = re.compile(r"\d,\d*0 ?(?:ns|µs|ms|s|ppm|ppb|min|h|°C|K)\b")


def mod(path: str) -> str:
    return json.dumps((JS / path).resolve().as_uri())


def code_lines(path: Path):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.lstrip()
        if not stripped.startswith("//") and not stripped.startswith("*"):
            yield number, line


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class NodeTest(unittest.TestCase):
    def run_js(self, body: str, tz: str = "Europe/Berlin"):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dom.mjs").write_text(DOM, encoding="utf-8")
            script = Path(tmp) / "run.mjs"
            script.write_text('import { text, withAttr, ctx } from "./dom.mjs";\n' + body, encoding="utf-8")
            env = {**os.environ, "TZ": tz}
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])


class ZahlenTest(NodeTest):
    def fmt(self, calls: dict, lang: str = "de"):
        body = f"""
const util = await import({mod("util.js")});
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {{}}, en: {{}} }}, {json.dumps(lang)});
const {{ fmtNumber, fmtFixed, fmtSeconds, fmtDuration, fmtPpm, fmtDate, fmtIsoUtc, fmtRate, fmtNs, fmtLogInterval }} = util;
const calls = {json.dumps(calls)};
const out = {{}};
for (const expr of Object.keys(calls)) out[expr] = eval(expr);
console.log(JSON.stringify(out));
"""
        return self.run_js(body)

    def test_fmt_seconds_einheit_und_keine_nullen(self):
        cases = {
            "fmtSeconds(0.001)": "1 ms",
            "fmtSeconds(0.014)": "14 ms",
            "`± ${fmtSeconds(0.001)}`": "± 1 ms",
            "fmtSeconds(0.00042)": "420 µs",
            "fmtSeconds(0.0000004)": "400 ns",
            "fmtSeconds(0.000005)": "5 µs",
            "fmtSeconds(0.0008)": "800 µs",
            "fmtSeconds(0.0012345)": "1,235 ms",
            "fmtSeconds(0.1234)": "123,4 ms",
            "fmtSeconds(1.5)": "1,5 s",
            "fmtSeconds(2)": "2 s",
            "fmtSeconds(0)": "0 s",
            "fmtSeconds(0.0042, 3, true)": "+4,2 ms",
            "fmtSeconds(-0.0042, 3, true)": "−4,2 ms",
            "fmtSeconds(null)": "–",
            "fmtNs(1500)": "+1,5 µs",
        }
        out = self.fmt(cases)
        for expr, expected in cases.items():
            with self.subTest(expr=expr):
                self.assertEqual(out[expr], expected)

    def test_fmt_duration(self):
        cases = {
            "fmtDuration(0.0005)": "500 µs",
            "fmtDuration(0.02)": "20 ms",
            "fmtDuration(42)": "42 s",
            "fmtDuration(600)": "10 min",
            "fmtDuration(3600)": "1 h",
            "fmtDuration(5400)": "1 h 30 min",
            "fmtDuration(86400)": "1 d",
            "fmtDuration(93784)": "1 d 2 h",
            "fmtDuration(-5)": "0 s",
            "fmtDuration(undefined)": "–",
            "fmtLogInterval(-2)": "0,25 s",
            "fmtLogInterval(6)": "1 min",
        }
        out = self.fmt(cases)
        for expr, expected in cases.items():
            with self.subTest(expr=expr):
                self.assertEqual(out[expr], expected)

    def test_fmt_ppm_und_number(self):
        cases = {
            "fmtPpm(-12.345)": "−12,3 ppm",
            "fmtPpm(1.5)": "1,5 ppm",
            "fmtPpm(0.1234)": "0,123 ppm",
            "fmtPpm(150.4)": "150 ppm",
            "fmtPpm(2, { digits: 3 })": "2 ppm",
            "fmtPpm(0.5, { signed: true })": "+0,5 ppm",
            "fmtPpm(-3.25, { signed: true, digits: 1 })": "−3,3 ppm",
            "fmtPpm(NaN)": "–",
            "fmtNumber(1234.5, 2)": "1.234,5",
            "fmtNumber(6, 1)": "6",
            "fmtNumber(-0.0001, 2)": "0",
            "fmtNumber(12.3456, 0, { sig: 2 })": "12",
            "fmtNumber(5, 0, { signed: true })": "+5",
            "fmtFixed(1, 3)": "1,000",
            "fmtRate(6)": "6",
            "fmtRate(4.25)": "4,3",
        }
        out = self.fmt(cases)
        for expr, expected in cases.items():
            with self.subTest(expr=expr):
                self.assertEqual(out[expr], expected)

    def test_fmt_date_iso_und_unix(self):
        cases = {
            "fmtDate(1783000000)": "02.07.26, 15:46",
            "fmtDate(1783000000, { time: 'medium' })": "02.07.26, 15:46:40",
            "fmtDate(1783000000, { date: 'numeric' })": "02.07.2026, 15:46",
            "fmtDate(1783000000, { date: 'day' })": "02.07., 15:46",
            "fmtDate(1783000000, { time: false })": "02.07.26",
            "fmtDate(1783000000, { utc: true })": "02.07.26, 13:46",
            "fmtDate(1783000000, { zone: 3600 })": "02.07.26, 14:46",
            "fmtDate('2026-11-08', { date: 'long' })": "8. November 2026",
            "fmtDate('2026-11-08T12:34:56Z', { time: 'medium', utc: true })": "08.11.26, 12:34:56",
            "fmtDate(new Date(1783000000000))": "02.07.26, 15:46",
            "fmtDate('kaputt')": "–",
            "fmtDate(null, { empty: 'nie' })": "nie",
            "fmtIsoUtc('2026-11-08T12:34:56.000Z')": "08.11.26, 12:34:56 UTC",
        }
        out = self.fmt(cases)
        for expr, expected in cases.items():
            with self.subTest(expr=expr):
                self.assertEqual(out[expr], expected)

    def test_englisch_mit_punkt(self):
        cases = {
            "fmtSeconds(0.0015)": "1.5 ms",
            "fmtNumber(1234.5, 1)": "1,234.5",
            "fmtPpm(-0.25)": "−0.25 ppm",
            "fmtDate('2026-11-08', { date: 'long' })": "8 November 2026",
        }
        out = self.fmt(cases, lang="en")
        for expr, expected in cases.items():
            with self.subTest(expr=expr):
                self.assertEqual(out[expr], expected)

    def test_kein_tausend_ms_ueber_alle_groessenordnungen(self):
        """Akzeptanzkriterium: kein „\\d,000 “ und kein „\\d.\\d+ (s|ms)“ im Deutschen – für jede Größe."""
        out = self.run_js(f"""
const util = await import({mod("util.js")});
const values = [];
for (let e = -10; e <= 6; e += 1) for (const m of [1, 1.0004, 1.5, 2, 2.5, 3.33333, 5, 9.9996, 10, 12.5]) {{
  values.push(m * 10 ** e, -m * 10 ** e);
}}
const out = [];
for (const v of values) {{
  out.push(util.fmtSeconds(v), util.fmtSeconds(v, 3, true), `± ${{util.fmtSeconds(Math.abs(v))}}`, util.fmtDuration(Math.abs(v)),
    util.fmtPpm(v), util.fmtPpm(v, {{ digits: 3 }}), util.fmtRate(Math.abs(v)), util.fmtNs(v * 1e9));
}}
console.log(JSON.stringify(out));
""")
        bad = [text for text in out if FORBIDDEN_DE.search(text) or TRAILING_ZERO.search(text)]
        self.assertEqual(bad, [])


# Testdaten für gerenderte Seiten: Werte, die früher „1,000 ms“, „14,000 ms“ oder „6,0“ ergaben.
STATUS = """{
  system: { time: 1783000000, tz_name: "Europe/Berlin", utc_offset: 7200, refresh_seconds: 5 },
  chrony_running: true,
  tracking: { system_time_offset: 0.001, rms_offset: 0.014, root_delay: 0.002, root_dispersion: 0.0005,
    frequency_ppm: -12.5, skew_ppm: 0.05, residual_freq_ppm: 0.001, update_interval: 64, ref_time: 1782999990,
    leap_status: "Normal", stratum: 2, ref_name: "ptbtime1.ptb.de", ref_id: "C0A80001" },
  sources: [
    { name: "192.0.2.1", hostname: "ptbtime1.ptb.de", state: "*", select_state: "best", mode: "server", stratum: 1, poll: 6,
      reach: 255, last_rx: 12, offset: 0.001, error: 0.014, jitter: 0.0005, interval: 0.002 },
    { name: "GPS", hostname: "GPS", state: "+", select_state: "combined", mode: "refclock", stratum: 0, poll: 4,
      reach: 255, last_rx: 3, offset: -0.00042, error: 0.001, jitter: 0.0001, interval: 0.001 },
  ],
  serverstats: { ntp_packets_received: 1200 }, clients: [], insights: [], services: {},
  gps: { enabled: false }, ptp: { enabled: false },
}"""

HISTORY = """(() => {
  const out = [];
  for (let i = 0; i < 60; i += 1) out.push({ t: 1783000000 - (59 - i) * 60, offset: 0.001 * Math.sin(i / 5),
    root_delay: 0.00064, root_dispersion: 0.0001, stratum: 2,
    freq: -12.5, served: 1000 + i * 6, sources: { "192.0.2.1": { o: 0.001 }, GPS: { o: -0.00042 } } });
  return out;
})()"""


class SeitenTest(NodeTest):
    def test_gerenderte_seiten_ohne_tausend_ms(self):
        out = self.run_js(f"""
globalThis.getComputedStyle = () => ({{ getPropertyValue: () => "" }});
const status = {STATUS};
const history = {HISTORY};
const pages = {{ overview: await import({mod("pages/overview.js")}), clock: await import({mod("pages/clockquality.js")}), sources: await import({mod("pages/sources.js")}),
  muster: await import({mod("pages/muster.js")}) }};
const res = {{}};
for (const [name, page] of Object.entries(pages)) res[name] = text(page.render(ctx({{ status, history }})));
console.log(JSON.stringify(res));
""")
        for name, page_text in out.items():
            with self.subTest(page=name):
                self.assertTrue(page_text)
                self.assertIsNone(FORBIDDEN_DE.search(page_text), FORBIDDEN_DE.search(page_text))
                self.assertIsNone(TRAILING_ZERO.search(page_text), TRAILING_ZERO.search(page_text))
        self.assertIn("± 1 ms", out["muster"].replace("± ", "± "))
        self.assertIn("1 ms", out["overview"])          # Abweichung 0,001 s
        self.assertIn("1 ms", out["clock"])
        self.assertIn("14 ms", out["clock"])            # RMS
        # Konstanter maximaler Fehler: eine Zeile statt eines leeren Diagramms.
        self.assertIn("stabil um ± 420 µs", out["clock"])


class BausteinTest(NodeTest):
    def test_stat_card_kv_row_info(self):
        out = self.run_js(f"""
const ui = await import({mod("ui.js")});
const card = ui.statCard({{ label: "Abweichung", value: "1 ms", help: "system_offset", tone: "good" }});
const row = ui.kvRow("Root Delay", "2 ms", "root_delay");
const button = ui.infoButton("system_offset", "Abweichung");
console.log(JSON.stringify({{
  card: text(card), tone: card.getAttribute("data-tone"), cardInfo: withAttr(card, "class", "info").filter((n) => n.attrs.class === "info").length,
  row: text(row), rowInfo: withAttr(row, "class", "info").filter((n) => n.attrs.class === "info").length,
  glyph: withAttr(button, "class", "info-glyph").length, label: button.getAttribute("aria-label"),
  unknown: ui.infoButton("gibt_es_nicht"), alias: ui.info === ui.infoButton && ui.tile === ui.statCard && ui.emptyNote === ui.emptyState,
}}));
""")
        self.assertIn("Abweichung", out["card"])
        self.assertIn("1 ms", out["card"])
        self.assertEqual(out["tone"], "good")
        self.assertEqual(out["cardInfo"], 1)
        self.assertEqual(out["rowInfo"], 1)
        self.assertIn("2 ms", out["row"])
        self.assertEqual(out["glyph"], 1)
        self.assertEqual(out["label"], "Erklärung: Abweichung")
        self.assertIsNone(out["unknown"])
        self.assertTrue(out["alias"])

    def test_range_picker_minuten_bis_tage(self):
        out = self.run_js(f"""
const ui = await import({mod("ui.js")});
const picker = ui.rangePicker({{ value: 3600, onChange() {{}}, options: [900, 3600, 86400, 7 * 86400, 30 * 86400, [86400 * 2, "2 T."]] }});
const buttons = picker.childNodes;
console.log(JSON.stringify({{ labels: buttons.map((b) => b.textContent), pressed: buttons.map((b) => b.getAttribute("aria-pressed")),
  role: picker.getAttribute("role"), live: ui.rangeButtons(900, () => {{}}).childNodes.map((b) => b.textContent) }}));
""")
        self.assertEqual(out["labels"], ["15 min", "1 h", "24 h", "7 Tage", "30 Tage", "2 T."])
        self.assertEqual(out["pressed"], ["false", "true", "false", "false", "false", "false"])
        self.assertEqual(out["role"], "group")
        self.assertEqual(out["live"], ["15 min", "1 h", "6 h", "24 h"])

    def test_empty_und_error_state(self):
        out = self.run_js(f"""
const ui = await import({mod("ui.js")});
const failing = {{ dataError: () => ({{ status: 500, message: "HTTP 500" }}) }};
console.log(JSON.stringify({{
  empty: text(ui.emptyState("Noch **nichts** da")),
  error: text(ui.errorState({{ status: 404 }}, "die Daten")),
  errorClass: ui.errorState({{ message: "weg" }}, "x").getAttribute("class"),
  loading: text(ui.loadingOr({{}}, "k", "/u", "die Liste")),
  failed: text(ui.loadingOr(failing, "k", "/u", "die Liste")),
}}));
""")
        self.assertEqual(out["empty"], "Noch nichts da")
        self.assertEqual(out["error"], "Konnte die Daten nicht laden (HTTP 404). Neuer Versuch läuft.")
        self.assertIn("is-error", out["errorClass"])
        self.assertEqual(out["loading"], "Lade die Liste …")
        self.assertEqual(out["failed"], "Konnte die Liste nicht laden (HTTP 500). Neuer Versuch läuft.")

    def test_chart_card_klappt_flach_und_leer_zusammen(self):
        out = self.run_js(f"""
const ui = await import({mod("ui.js")});
const util = await import({mod("util.js")});
const drawn = [];
const c = ctx();
c.afterRender = (fn) => fn();
const pts = (fn) => Array.from({{ length: 30 }}, (_, i) => [1783000000 + i * 60, fn(i)]);
const make = (title, points, extra = {{}}) => ui.chartCard(c, {{ title, help: "uncertainty", key: title, series: [{{ points }}],
  format: (v) => `± ${{util.fmtSeconds(v)}}`, zone: 7200, draw: () => drawn.push(title), ...extra }});
const flat = make("Maximaler Fehler", pts((i) => 0.00042 + (i % 2) * 4e-8));
const empty = make("Satelliten im Verlauf", [], {{ since: 1783000000 - 1800 }});
const none = make("Leer ohne Beginn", []);
const moving = make("Bewegt", pts((i) => 0.0004 * Math.sin(i)));
const never = make("Nie flach", pts(() => 1), {{ flat: false }});
// Aufklappen: Knopf merkt sich den Schlüssel, danach steht das Diagramm da.
c.uiState.chartOpen.add("Maximaler Fehler");
const opened = make("Maximaler Fehler", pts(() => 0.00042));
console.log(JSON.stringify({{ flat: text(flat), flatShape: flat.getAttribute("data-shape"), empty: text(empty), none: text(none),
  moving: moving.getAttribute("data-shape"), drawn, opened: text(opened), never: never.getAttribute("data-shape"),
  flatClass: flat.getAttribute("class"), help: withAttr(flat, "class", "info").filter((n) => n.attrs.class === "info").length }}));
""")
        self.assertIn("Maximaler Fehler", out["flat"])
        self.assertIn("stabil um ± 420 µs", out["flat"])
        self.assertIn("Diagramm zeigen", out["flat"])
        self.assertEqual(out["flatShape"], "flat")
        self.assertIn("is-collapsed", out["flatClass"])
        self.assertEqual(out["help"], 1)
        self.assertIn("Satelliten im Verlauf", out["empty"])
        self.assertIn("sammelt seit 15:16", out["empty"])   # 30 min vor 15:46 (UTC+2)
        self.assertIn("noch keine Messwerte", out["none"])
        self.assertIsNone(out["moving"])          # normale Karte, kein data-shape
        self.assertIsNone(out["never"])
        self.assertEqual(out["drawn"], ["Bewegt", "Nie flach", "Maximaler Fehler"])
        self.assertIn("Einklappen", out["opened"])


class NachbesserungTest(NodeTest):
    """Prüfbefunde zu T2a: Pendeln um 0, Lücken, Leerzustand mit Datum, Vorzeichen, Gruppierung."""

    def card_text(self, body: str):
        return self.run_js(f"""
const ui = await import({mod("ui.js")});
const util = await import({mod("util.js")});
const c = ctx();
c.afterRender = () => {{}};
const T0 = 1783000000;
const card = (opts) => ui.chartCard(c, {{ title: "Karte", key: opts.title || "Karte", draw: () => {{}}, ...opts }});
const out = {{}};
{body}
console.log(JSON.stringify(out));
""")

    def test_pendeln_um_null_zeigt_betrag_statt_mittel(self):
        out = self.card_text("""
const pts = Array.from({ length: 30 }, (_, i) => [T0 - 1740 + i * 60, i % 2 ? -3.9e-7 : 4e-7]);
const node = card({ title: "Abweichung", series: [{ points: pts }], flatAbs: 1e-6, format: (x) => util.fmtSeconds(x, 3, true) });
out.text = text(node);
out.shape = node.getAttribute("data-shape");
// Kleiner Mittelwert gegenüber der Spannweite (ohne Vorzeichenwechsel) gilt ebenso als Pendeln.
const pos = Array.from({ length: 30 }, (_, i) => [T0 - 1740 + i * 60, i % 2 ? 1e-9 : 6e-7]);
out.pos = text(card({ title: "Positiv", series: [{ points: pos }], flatAbs: 1e-6, format: (x) => `± ${util.fmtSeconds(x)}` }));
""")
        self.assertEqual(out["shape"], "flat")
        self.assertIn("stabil innerhalb ± 400 ns", out["text"])
        self.assertNotIn("stabil um", out["text"])
        self.assertIn("stabil innerhalb ± 600 ns", out["pos"])

    def test_flach_nur_ohne_luecken(self):
        out = self.card_text("""
const gap = [[T0 - 86400, 0.00042], ...Array.from({ length: 500 }, (_, i) => [T0 - 86000 + i * 170, null]), [T0, 0.00042]];
out.gap = ui.seriesShape([{ points: gap }]).kind;
out.gapText = text(card({ title: "Lücke", series: [{ points: gap }], format: (v) => `± ${util.fmtSeconds(v)}` }));
// Lücke mitten in sonst dichten Daten (2 h von 24 h, Abstand 60 s).
const mid = Array.from({ length: 1441 }, (_, i) => [T0 - 86400 + i * 60, i > 600 && i < 720 ? null : 0.00042]);
out.mid = ui.seriesShape([{ points: mid }]).kind;
// Zu wenige gültige Punkte: nicht flach.
out.few = ui.seriesShape([{ points: [[T0 - 120, 1], [T0 - 60, 1], [T0, 1]] }]).kind;
// Dicht und gleichmäßig: flach.
const dense = Array.from({ length: 30 }, (_, i) => [T0 - 1740 + i * 60, 0.00042]);
out.dense = ui.seriesShape([{ points: dense }]).kind;
""")
        self.assertNotEqual(out["gap"], "flat")
        self.assertNotIn("stabil", out["gapText"])
        self.assertNotEqual(out["mid"], "flat")
        self.assertNotEqual(out["few"], "flat")
        self.assertEqual(out["dense"], "flat")

    def test_leerzustand_mit_datum_und_keine_messwerte(self):
        out = self.card_text("""
const nulls = Array.from({ length: 300 }, (_, i) => [T0 - 82800 + i * 276, null]);
out.old = text(card({ title: "Satelliten", series: [{ points: nulls }], since: T0 - 82800, zone: 7200 }));
out.oldNoData = text(card({ title: "Alt", series: [{ points: [] }], since: T0 - 82800, zone: 7200 }));
out.recent = text(card({ title: "Neu", series: [{ points: [] }], since: T0 - 1800, zone: 7200 }));
out.recentNulls = text(card({ title: "Neu leer", series: [{ points: [[T0 - 1800, null], [T0, null]] }], zone: 7200 }));
// Anderer Kalendertag, aber unter 12 h: auch mit Datum (T0 = 02.07. 15:46 in UTC+2, jetzt 03.07. 01:46).
out.yesterday = text(card({ title: "Gestern", series: [{ points: [] }], since: T0, now: T0 + 36000, zone: 7200 }));
""")
        self.assertIn("keine Messwerte seit 01.07.", out["old"])
        self.assertNotIn("sammelt", out["old"])
        self.assertIn("sammelt seit 01.07.", out["oldNoData"])
        self.assertRegex(out["recent"], r"sammelt seit \d\d:\d\d$")
        self.assertRegex(out["recentNulls"], r"keine Messwerte seit \d\d:\d\d$")
        self.assertIn("sammelt seit 02.07.", out["yesterday"])

    def test_vorzeichen_einheitlich(self):
        out = self.run_js(f"""
const util = await import({mod("util.js")});
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {{}}, en: {{}} }}, "de");
const {{ fmtSeconds, fmtNs, fmtPpm, fmtNumber }} = util;
console.log(JSON.stringify({{
  tiny: fmtSeconds(4e-12, 3, true), ns: fmtNs(0.004), neg: fmtSeconds(-0.0042, 3, true), negPlain: fmtSeconds(-0.0042),
  pos: fmtSeconds(0.0042, 3, true), ppm: fmtPpm(-12.345), ppmSigned: fmtPpm(-0.5, {{ signed: true }}), num: fmtNumber(-5),
  fixed: util.fmtFixed(-1.5, 2) }}));
""")
        self.assertEqual(out["tiny"], "0 ns")
        self.assertEqual(out["ns"], "0 ns")
        self.assertEqual(out["neg"], "−4,2 ms")
        self.assertEqual(out["negPlain"], "−4,2 ms")
        self.assertEqual(out["pos"], "+4,2 ms")
        self.assertEqual(out["ppm"], "−12,3 ppm")
        self.assertEqual(out["ppmSigned"], "−0,5 ppm")
        self.assertEqual(out["num"], "−5")
        self.assertEqual(out["fixed"], "−1,50")
        # Kein ASCII-Minus mehr in Werten: einheitlich U+2212.
        self.assertFalse(any(v.startswith("-") for v in out.values()))

    def test_werte_mit_einheit_ohne_tausendergruppe(self):
        out = self.run_js(f"""
const util = await import({mod("util.js")});
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {{}}, en: {{}} }}, "de");
console.log(JSON.stringify({{ ppm: util.fmtPpm(1234.5), ppmEn: (i18n._setCatalogs({{ de: {{}}, en: {{}} }}, "en"), util.fmtPpm(-1234.5)),
  plain: (i18n._setCatalogs({{ de: {{}}, en: {{}} }}, "de"), util.fmtNumber(12345)) }}));
""")
        self.assertEqual(out["ppm"], "1235 ppm")
        self.assertEqual(out["ppmEn"], "−1235 ppm")
        self.assertEqual(out["plain"], "12.345")   # ohne Einheit bleibt die Gruppierung


# Muster für Adressen in kopierten Details (1.14): IPv4 und IPv6 (auch verkürzt mit „::“).
IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
IPV6_RE = re.compile(r"(?i)(?:[0-9a-f]{1,4}:){2,7}[0-9a-f]{0,4}|(?:[0-9a-f]{0,4}:)*::(?:[0-9a-f]{0,4}:?)*[0-9a-f]")
I18N_DE = json.loads((STATIC / "i18n" / "de.json").read_text(encoding="utf-8"))
I18N_EN = json.loads((STATIC / "i18n" / "en.json").read_text(encoding="utf-8"))


class MeldungTest(NodeTest):
    """Baustein „Meldung“ (ui.js notice, 1.14): Titel, Ursache in einer Zeile, „Was tun?“, Details, Log-Link."""

    def js(self, body: str):
        return self.run_js(f"""
const ui = await import({mod("ui.js")});
const util = await import({mod("util.js")});
const helpnav = await import({mod("helpnav.js")});
const help = await import({mod("help.js")});
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(I18N_DE)}, en: {{}} }}, "de");
""" + body)

    def test_meldung_aufbau(self):
        out = self.js("""
const error = util.apiFailure("Anfrage abgelehnt (nur aus dem Dashboard heraus)", { status: 403,
  data: { code: "CSRF" }, method: "POST", path: "/api/settings?x=1" });
error.time = Date.UTC(2026, 11, 2, 9, 41, 37);
const node = ui.notice(error);
const links = withAttr(node, "href", "#");
console.log(JSON.stringify({
  code: node.getAttribute("data-code"), tone: node.getAttribute("data-tone"), role: node.getAttribute("role"),
  text: text(node), endpoint: error.endpoint, method: error.method,
  links: links.map((n) => [n.attrs.class, n.attrs.href, n.textContent]),
  buttons: withAttr(node, "class", "button notice-copy").map((n) => n.textContent),
  details: ui.noticeDetails(error, "#/system/einstellungen?s=zugang"),
}));
""")
        self.assertEqual(out["code"], "CSRF")
        self.assertEqual(out["tone"], "crit")
        self.assertEqual(out["role"], "alert")
        self.assertIn("Anfrage abgelehnt", out["text"])
        self.assertIn("CSRF", out["text"])
        self.assertEqual((out["method"], out["endpoint"]), ("POST", "/api/settings"))
        links = {cls: (href, label) for cls, href, label in out["links"]}
        self.assertEqual(links["notice-help"], ("#/hilfe/fehlermeldungen/err_csrf", "Was tun?"))
        minute = (1796204497 // 60) * 60
        self.assertEqual(links["notice-log"], (f"#/system/diagnose?minute={minute}", "Log dieser Minute"))
        self.assertEqual(out["buttons"], ["Details kopieren"])
        self.assertEqual(out["details"].splitlines(), [
            "ntp-gui · Meldung", "Code: CSRF", "HTTP: 403", "Zeit: 2026-12-02 09h41 UTC",
            "Endpunkt: POST /api/settings", "Seite: #/system/einstellungen"])

    def test_ursache_eine_zeile_rest_im_info(self):
        out = self.js("""
const long = "Adresse: Dieses Ziel ist gesperrt (Link-local). " + "Für eine zweite Instanz auf demselben Rechner ".repeat(4) + "OUTBOUND_TARGETS=loopback setzen.";
const node = ui.notice({ code: "NETGUARD_BLOCKED", status: 422, message: long, endpoint: "/api/peers", method: "POST", time: 0 });
const cause = withAttr(node, "class", "notice-cause")[0];
const plain = (n) => (n.attrs && n.attrs.class === "info") ? ""
  : (n.childNodes && n.childNodes.length ? n.childNodes.map(plain).join("") : n.textContent);
const first = plain(cause).trim();
const tail = withAttr(cause, "class", "explain-tail")[0];
const tailInfo = tail ? withAttr(tail, "class", "info").filter((n) => n.attrs.class === "info").length : 0;
console.log(JSON.stringify({ tone: node.getAttribute("data-tone"), first, tail: tail ? tail.textContent : null, tailInfo,
  info: withAttr(cause, "class", "info").filter((n) => n.attrs.class === "info").length }));
""")
        # Letztes Wort und ⓘ in einem Span ohne Umbruch: Das ⓘ steht bei 390 px nie allein in einer Zeile.
        self.assertTrue(out["tail"].startswith("(Link-local). "), out["tail"])
        self.assertEqual(out["tailInfo"], 1)
        self.assertEqual(out["tone"], "warn")
        self.assertLessEqual(len(out["first"]), 140)
        self.assertEqual(out["first"], "Adresse: Dieses Ziel ist gesperrt (Link-local).")
        self.assertEqual(out["info"], 1)

    def test_details_ohne_adressen_und_namen(self):
        out = self.js("""
const cases = [
  { code: "NOT_FOUND", status: 404, method: "GET", endpoint: "/api/clients/192.168.1.23", time: 1796204497000 },
  { code: "VALIDATION", status: 422, method: "POST", endpoint: "/api/clients/fd00::1:23/meta", time: 1796204497000 },
  { code: "NETWORK", status: 0, method: "GET", endpoint: "/api/clients/zeit.fritz.box", time: 1796204497000 },
];
const pages = ["#/clients/192.168.1.23", "#/clients/2001:db8::7", "#/clients/nas.example.org?q=10.0.0.1"];
console.log(JSON.stringify({
  details: cases.flatMap((c) => pages.map((p) => ui.noticeDetails(c, p))),
  scrub: ui.scrubDetails("an 10.1.2.3 und fe80::1%eth0 bzw. 2001:db8:0:0:0:0:0:1, Name nas.example.org, mail a@b.example"),
  safe: [ui.safePath("/api/clients/192.168.1.23?x=1"), ui.safePath("/api/peers"), ui.safePath("")],
}));
""")
        for text in out["details"]:
            with self.subTest(text=text):
                self.assertIsNone(IPV4_RE.search(text), text)
                self.assertIsNone(IPV6_RE.search(text), text)
                for word in ("fritz", "example", "nas"):
                    self.assertNotIn(word, text)
                self.assertIn("Endpunkt:", text)
                self.assertRegex(text, r"Zeit: 2026-12-02 \d\dh\d\d UTC")
        self.assertNotIn("10.1.2.3", out["scrub"])
        self.assertNotIn("fe80", out["scrub"])
        self.assertNotIn("2001:db8", out["scrub"])
        self.assertNotIn("nas.example.org", out["scrub"])
        self.assertNotIn("a@b", out["scrub"])
        self.assertEqual(out["safe"], ["/api/clients/…", "/api/peers", "/"])

    def test_fehlercode_aus_status_und_art(self):
        out = self.js("""
console.log(JSON.stringify({
  given: util.errorCode({ code: "PEER_INVALID", status: 422 }),
  bogus: util.errorCode({ code: "<script>", status: 403 }),
  status: [400, 401, 403, 404, 409, 422, 429, 500, 502, 503].map((s) => util.errorCode({ status: s })),
  timeout: util.errorCode({ status: 0, timeout: true }), network: util.errorCode({ status: 0 }),
  unexpected: util.errorCode({ status: 200, unexpected: true }),
}));
""")
        self.assertEqual(out["given"], "PEER_INVALID")
        self.assertEqual(out["bogus"], "FORBIDDEN")
        self.assertEqual(out["status"], ["VALIDATION", "AUTH", "FORBIDDEN", "NOT_FOUND", "CONFLICT", "VALIDATION",
                                         "RATE_LIMITED", "INTERNAL", "INTERNAL", "UNAVAILABLE"])
        self.assertEqual((out["timeout"], out["network"], out["unexpected"]), ("TIMEOUT", "NETWORK", "UNEXPECTED_RESPONSE"))

    def test_api_post_liefert_fehlerobjekt_mit_code(self):
        out = self.js("""
const answers = [
  { ok: false, status: 403, body: JSON.stringify({ error: "Einstellungen sind gesperrt (WEB_READONLY)", code: "READONLY" }) },
  { ok: false, status: 422, body: JSON.stringify({ error: "Name fehlt", fields: { name: "fehlt" } }) },
  { ok: false, status: 502, body: "<html>Proxy</html>" },
];
globalThis.fetch = async () => { const a = answers.shift(); return { ok: a.ok, status: a.status, text: async () => a.body }; };
const res = [];
for (const call of [() => util.apiPost("/api/settings", {}), () => util.apiPost("/api/peers", {}), () => util.apiGet("/api/peers?x=1")]) {
  try { await call(); res.push(null); } catch (e) { res.push({ code: e.code, status: e.status, endpoint: e.endpoint, method: e.method, time: typeof e.time, fields: e.fields || null }); }
}
globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
try { await util.apiGet("/api/status"); } catch (e) { res.push({ code: e.code, endpoint: e.endpoint, method: e.method }); }
console.log(JSON.stringify(res));
""")
        self.assertEqual(out[0], {"code": "READONLY", "status": 403, "endpoint": "/api/settings", "method": "POST",
                                  "time": "number", "fields": {}})
        self.assertEqual(out[1]["code"], "VALIDATION")
        self.assertEqual(out[1]["fields"], {"name": "fehlt"})
        self.assertEqual((out[2]["code"], out[2]["endpoint"], out[2]["method"]), ("INTERNAL", "/api/peers", "GET"))
        self.assertEqual(out[3], {"code": "NETWORK", "endpoint": "/api/status", "method": "GET"})

    def test_netzfehler_nennt_die_ursache_aus_i18n(self):
        """Browsertexte („Failed to fetch“) und Platzhalter („HTTP 503“ ohne JSON) sind keine Ursache – dann der
        Satz zum Code; der Text einer JSON-Fehlerantwort bleibt die Ursache."""
        out = self.js("""
const plain = (n) => (n.attrs && n.attrs.class === "info") ? ""
  : (n.childNodes && n.childNodes.length ? n.childNodes.map(plain).join("") : n.textContent);
const cause = (node) => plain(withAttr(node, "class", "notice-cause")[0]).trim();
const res = {};
globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
try { await util.apiPost("/api/settings", {}); } catch (e) { res.network = { code: e.code, cause: cause(ui.notice(e)) }; }
try { await util.apiUpload("/api/restore/preview", new Uint8Array(1)); } catch (e) {
  res.upload = { code: e.code, method: e.method, endpoint: e.endpoint, time: typeof e.time, cause: cause(ui.notice(e)) }; }
globalThis.fetch = async () => ({ ok: false, status: 503, text: async () => "<html>Proxy</html>", headers: { get: () => null } });
try { await util.apiGet("/api/leap"); } catch (e) { res.proxy = { code: e.code, cause: cause(ui.notice(e)) }; }
globalThis.fetch = async () => ({ ok: false, status: 409, text: async () => JSON.stringify({ error: "chronyd antwortet nicht.", code: "CHRONY_UNREACHABLE" }), headers: { get: () => null } });
try { await util.apiPost("/api/holdover", {}); } catch (e) { res.server = { code: e.code, cause: cause(ui.notice(e)) }; }
console.log(JSON.stringify(res));
""")
        network = I18N_DE["notice"]["codes"]["network"]["cause"]
        self.assertEqual(out["network"], {"code": "NETWORK", "cause": network})
        self.assertEqual(out["upload"], {"code": "NETWORK", "method": "POST", "endpoint": "/api/restore/preview",
                                         "time": "number", "cause": network})
        self.assertEqual(out["proxy"], {"code": "UNAVAILABLE", "cause": I18N_DE["notice"]["codes"]["unavailable"]["cause"]})
        self.assertEqual(out["server"], {"code": "CHRONY_UNREACHABLE", "cause": "chronyd antwortet nicht."})

    def test_fehlerzeit_in_serverzeit(self):
        """Browser-Uhr 10 min daneben: Zeit der Meldung und „Log dieser Minute“ folgen der Serveruhr (zuletzt
        gemerkt), ohne gemerkte Serveruhr dem Date-Kopf der Antwort."""
        out = self.js("""
const res = {};
const real = Date.now();
globalThis.fetch = async () => ({ ok: false, status: 500, text: async () => JSON.stringify({ error: "x", code: "INTERNAL" }),
  headers: { get: (h) => (h === "Date" ? new Date(real - 600000).toUTCString() : null) } });
try { await util.apiGet("/api/status"); } catch (e) { res.header = Math.round((real - 600000 - e.time) / 1000); }
util.noteServerClock(util.serverClock(real / 1000 + 600, real));
try { await util.apiGet("/api/status"); } catch (e) { res.clock = Math.round((e.time - real) / 1000); }
globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
try { await util.apiPost("/api/settings", {}); } catch (e) { res.network = Math.round((e.time - real) / 1000); }
const down = ui.chronyFailure({ chrony_running: false }, {});
res.chrony = Math.round((down.time - real) / 1000);
console.log(JSON.stringify(res));
""")
        self.assertLessEqual(abs(out["header"]), 1)
        for key in ("clock", "network", "chrony"):
            with self.subTest(key=key):
                self.assertLessEqual(abs(out[key] - 600), 2)

    def test_details_nie_mit_freiem_text(self):
        """„Details kopieren“ besteht nur aus festen Feldern – error.message (freier Text des Servers) landet nie
        darin, auch nicht ein Rechnername ohne Punkt."""
        out = self.js("""
const e = { code: "PEER_INVALID", status: 422, method: "POST", endpoint: "/api/peers", time: 1796204497000,
  message: "Instanz wohnzimmer-pi unter 52.4,13.3 JO62 ntpg_geheim nicht erreichbar", serverMessage: true };
console.log(JSON.stringify({ details: ui.noticeDetails(e, "#/system/instanzen") }));
""")
        for word in ("wohnzimmer", "52.4", "JO62", "ntpg_", "erreichbar"):
            self.assertNotIn(word, out["details"])
        self.assertEqual([line.split(":")[0] for line in out["details"].splitlines()[1:]],
                         ["Code", "HTTP", "Zeit", "Endpunkt", "Seite"])

    def test_chronyd_ausfall_als_meldung(self):
        out = self.js("""
const ui0 = {};
const down = ui.chronyFailure({ chrony_running: false, chrony_error: { code: "CHRONY_TIMEOUT" } }, ui0);
const again = ui.chronyFailure({ chrony_running: false, chrony_error: { code: "CHRONY_TIMEOUT" } }, ui0);
const node = ui.notice(down);
const fallback = ui.chronyFailure({ chrony_running: false }, {});
const up = ui.chronyFailure({ chrony_running: true }, ui0);
console.log(JSON.stringify({ code: down.code, same: down.time === again.time, text: text(node),
  help: withAttr(node, "class", "notice-help")[0].attrs.href, fallback: fallback.code, up, reset: ui0.chronyDownAt }));
""")
        self.assertEqual(out["code"], "CHRONY_TIMEOUT")
        self.assertTrue(out["same"])
        self.assertIn("chronyd antwortet zu langsam", out["text"])
        self.assertIn("nicht rechtzeitig geantwortet", out["text"])
        self.assertEqual(out["help"], "#/hilfe/fehlermeldungen/err_chrony_timeout")
        self.assertEqual(out["fallback"], "CHRONY_UNREACHABLE")
        self.assertIsNone(out["up"])
        self.assertIsNone(out["reset"])

    def test_jeder_code_hat_titel_und_hilfe_anker(self):
        """Alle Codes des Servers (apiv1.ERROR_CODES) und der Seite: Titel und Ursache in de und en, „Was tun?“
        zeigt auf einen existierenden Eintrag im Thema „Fehlermeldungen“."""
        sys.path.insert(0, str(ROOT / "app"))
        import apiv1
        codes = sorted(set(apiv1.ERROR_CODES) | {"TIMEOUT", "NETWORK", "UNEXPECTED_RESPONSE"})
        out = self.js(f"""
const codes = {json.dumps(codes)};
console.log(JSON.stringify({{
  hrefs: Object.fromEntries(codes.map((c) => [c, helpnav.helpHref(ui.noticeHelp(c))])),
  table: Object.keys(ui.NOTICE_HELP), unknown: helpnav.helpHref(ui.noticeHelp("GIBT_ES_NICHT")),
  keys: helpnav.TOPICS.find((t) => t.id === "fehlermeldungen")?.keys || [],
}}));
""")
        self.assertEqual(sorted(out["table"]), codes)
        for code in codes:
            with self.subTest(code=code):
                self.assertTrue(out["hrefs"][code].startswith("#/hilfe/fehlermeldungen/err_"), out["hrefs"][code])
                self.assertIn(out["hrefs"][code].rsplit("/", 1)[1], out["keys"])
                for catalog in (I18N_DE, I18N_EN):
                    entry = catalog["notice"]["codes"].get(code.lower())
                    self.assertTrue(entry and entry["title"] and entry["cause"], code)
        self.assertEqual(out["unknown"], "#/hilfe/fehlermeldungen/err_codes")
        self.assertEqual(set(I18N_DE["notice"]["codes"]), set(I18N_EN["notice"]["codes"]))

    def test_laden_fehlgeschlagen_als_meldung(self):
        out = self.js("""
const failing = { dataError: () => ({ status: 500, message: "Interner Fehler – Einzelheiten stehen im Log.", code: "INTERNAL", time: 0 }) };
const node = ui.loadingNotice(failing, "k", "/api/leap", "Schaltsekunden-Daten");
console.log(JSON.stringify({ code: node.getAttribute("data-code"), text: text(node), loading: text(ui.loadingNotice({}, "k", "/u", "die Liste")) }));
""")
        self.assertEqual(out["code"], "INTERNAL")
        self.assertIn("Schaltsekunden-Daten nicht geladen", out["text"])
        self.assertIn("Einzelheiten stehen im Log", out["text"])
        self.assertEqual(out["loading"], "Lade die Liste …")

    def test_seiten_nutzen_die_meldung(self):
        """Umgestellt sind Uhrqualität, Zeitquellen, Einstellungen (Speichern) und Instanzen."""
        for page, needles in (("clockquality.js", ("chronyFailure(", "notice(down)", "loadingNotice(")),
                              ("sources.js", ("chronyFailure(", "notice(down)", "loadingNotice(")),
                              ("settings.js", ("st.saveError = error", "notice(st.saveError")),
                              ("instances.js", ("notice(ui.peerErrors", "notice(ui.peerNotice", "notice(error")),
                              # Holdover-Test (Uhrqualität): Fehler der Aktion als Meldung, nicht als Einblendung.
                              ("gnss.js", ('const NOTICE_KEYS = new Set(["holdover"])', "failures[key] = error",
                                           "notice(failed"))):
            source = (JS / "pages" / page).read_text(encoding="utf-8")
            for needle in needles:
                with self.subTest(page=page, needle=needle):
                    self.assertIn(needle, source)
        instances = (JS / "pages" / "instances.js").read_text(encoding="utf-8")
        self.assertNotIn('toast(error.message, "crit")', instances)

    def test_diagnose_minute_aus_dem_link(self):
        out = self.js(f"""
const diag = await import({mod("pages/diagnose.js")});
console.log(JSON.stringify([diag.minuteFromQuery("minute=1796204497"), diag.minuteFromQuery("minute=abc"),
  diag.minuteFromQuery(""), diag.minuteFromQuery("minute=1e9")]));
""")
        self.assertEqual(out, [1796204460, None, None, None])

    def test_diagnose_minute_nur_aus_dem_link(self):
        """Gleicher Link zweimal (nach ✕) filtert wieder; ohne ?minute kein Filter; außerhalb 2000–3000 kein Chip."""
        out = self.js(f"""
const diag = await import({mod("pages/diagnose.js")});
const st = {{}};
const res = [];
res.push([diag.minuteState(st, "minute=1796204497"), st.logMinute]);
res.push([diag.minuteState(st, "minute=1796204497"), st.logMinute]);   // Neuzeichnen: bleibt, kein neues Rollen
st.logMinute = null;                                                     // Chip ✕
res.push([diag.minuteState(st, "minute=1796204497"), st.logMinute]);   // derselbe Link noch einmal
res.push([diag.minuteState(st, ""), st.logMinute]);                     // normal über die Navigation
res.push([diag.minuteFromQuery("minute=99999999999"), diag.minuteFromQuery("minute=900000000"),
  diag.minuteFromQuery("minute=946684800")]);
console.log(JSON.stringify(res));
""")
        self.assertEqual(out, [[True, 1796204460], [False, 1796204460], [True, 1796204460], [False, None],
                               [None, None, 946684800]])
        for catalog in (I18N_DE, I18N_EN):
            self.assertIn("1", catalog["pages"]["diagnose"]["minute_filter"])   # Fenster ± 1 Minute genannt


class LintTest(unittest.TestCase):
    def test_kein_tofixed_in_seiten(self):
        found = [f"{p.name}:{n}" for p in PAGES for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
                 if "toFixed" in line]
        self.assertEqual(found, [], "Zahlen auf Seiten über fmt* aus util.js – toFixed ist verboten")

    def test_keine_eigenen_locale_formate_in_seiten(self):
        """Datum und Zahl laufen über fmtDate/fmtNumber (gewählte Sprache) statt toLocale*("de-DE")."""
        pattern = re.compile(r"\.toLocale(?:Date|Time)?String\(|\"de-DE\"|new Intl\.")
        found = [f"{p.name}:{n}" for p in PAGES for n, line in code_lines(p) if pattern.search(line)]
        self.assertEqual(found, [])

    def test_feste_nachkommastellen_nur_an_achsen(self):
        """fmtFixed (mit Nullen am Ende) nur in Achsenbeschriftungen, sonst fmtNumber/fmtSeconds/fmtPpm."""
        found = []
        for path in PAGES:
            function = None
            for number, line in code_lines(path):
                match = re.match(r"(?:export\s+)?function\s+(\w+)", line)
                if match:
                    function = match.group(1)
                if "fmtFixed(" in line and not re.search(r"axis", line, re.I) and not re.search(r"axis", function or "", re.I):
                    found.append(f"{path.name}:{number}")
        self.assertEqual(found, [])

    def test_keine_lokalen_doppel_der_fmt_helfer(self):
        """fmtPpm und fmtDate gibt es nur in util.js – Seiten bauen keine eigenen daneben."""
        found = [f"{p.name}:{n}" for p in PAGES for n, line in code_lines(p)
                 if re.search(r"(?:function|const)\s+(?:fmtPpm|fmtDate|fmtDuration|fmtNumber|fmtSeconds)\b", line)]
        self.assertEqual(found, [])

    def test_info_button_tippflaeche_und_blass(self):
        rules = dict((sel.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS))
        info = rules[".info"]
        self.assertRegex(info, r"width:\s*14px")
        self.assertRegex(info, r"height:\s*14px")
        self.assertRegex(info, r"background:\s*transparent")
        after = rules[".info::after"]
        inset = int(re.search(r"inset:\s*-(\d+)px", after).group(1))
        self.assertGreaterEqual(14 + 2 * inset, 24, "Tippfläche des ⓘ mindestens 24 px (WCAG 2.2, 2.5.8)")
        self.assertLessEqual(14 + 2 * inset, 24, "größer als 24 px überdeckt Nachbarn (Klick auf deren Rand öffnet das ⓘ)")
        hover = next(body for sel, body in rules.items() if ".info:hover" in sel)
        self.assertIn(".info:focus-visible", next(sel for sel in rules if ".info:hover" in sel))
        self.assertIn("background", hover)

    def test_einheiten_ohne_tausendergruppe_in_seiten(self):
        """„12.345 ppb“ läse sich wie 12 ppb: Zahlen direkt vor ppm/ppb/ns/µs/ms/s mit group: false."""
        pattern = re.compile(r"fmtNumber\((?:[^()]|\([^()]*\))*\)\}\s?(?:ppm|ppb|ns|µs|ms|s)\b")
        found = []
        for path in PAGES:
            for number, line in code_lines(path):
                for match in pattern.finditer(line):
                    if "group: false" not in match.group(0):
                        found.append(f"{path.name}:{number}")
        self.assertEqual(found, [])

    def test_musterseite_nur_mit_dev(self):
        # Seit T2 „Navigation“ steht die Routentabelle in routes.js; die Navigation baut nur aus NAV.
        app = (JS / "app.js").read_text(encoding="utf-8")
        routes = (JS / "routes.js").read_text(encoding="utf-8")
        self.assertRegex(routes, r'id: "muster".*dev: true')
        self.assertIn('get("dev") === "1"', app)
        self.assertIn("(!p.dev || dev)", routes)
        self.assertIn("resolve(window.location.hash, devMode())", app)
        nav = routes[routes.index("export const NAV"):routes.index("export const PAGES")]
        self.assertNotIn("muster", nav)

    def test_musterseite_zeigt_die_meldung(self):
        """Die Musterseite zeigt alle Bausteine – auch die Meldung (1.14), einmal voll und einmal kompakt."""
        muster = (JS / "pages" / "muster.js").read_text(encoding="utf-8")
        self.assertRegex(muster, r"import \{[^}]*\bnotice\b[^}]*\} from \"\.\./ui\.js\"")
        self.assertIn('notice({ code: "CHRONY_TIMEOUT"', muster)
        self.assertIn("{ compact: true }", muster)

    def test_keine_inline_styles(self):
        """Strenge CSP (style-src 'self'): keine style-Attribute im HTML und kein setAttribute("style")."""
        for path in [*PAGES, JS / "ui.js", JS / "util.js"]:
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=path.name):
                self.assertNotRegex(text, r"setAttribute\(\s*[\"']style[\"']")
                self.assertNotIn("innerHTML", text)


if __name__ == "__main__":
    unittest.main()
