"""Übersicht mit verbundenen Diagrammen (1.18): Rechenteil app/static/js/daymodel.js und die Seite selbst.

Geprüft wird vor allem Ehrlichkeit: Lücken bleiben Lücken, Teilchen nur bei echter Messung, ein Zusammenhang nur, wenn
die Daten ihn zeigen – und dass die Fachwerte der Systemuhr nach dem Umzug auf „Uhr & Hardware“ stehen.
"""

import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_gui_bausteine import NodeTest, mod  # noqa: E402

JS = ROOT / "app" / "static" / "js"


class ModellTest(NodeTest):
    def js(self, body):
        return self.run_js(f"""
const m = await import({mod("daymodel.js")});
const day = (over = {{}}) => {{
  const n = 288; const none = () => Array(n).fill(null);
  return {{ day: {{ start: 1783000200, bucket: 300, count: n, measured: 288, sources: {{}},
    series: {{ offset: none(), freq: none(), temp: none(), snr: none(), fix: none(), rate: none(), ...over }} }} }};
}};
{body}
""")

    def test_zusammenhang_nur_wenn_die_daten_ihn_zeigen(self):
        out = self.js("""
const temp = Array.from({ length: 288 }, (_, i) => 45 + 5 * Math.sin(i / 46));
const noise = (i) => Math.sin(i * 12.9898) * 0.5;
const cut = (list, n) => list.map((v, i) => (i < n ? v : null));
const link = (series) => { const r = m.tempLink({ temp, ...series }); return [r.state, r.points.length]; };
console.log(JSON.stringify({
  clear: link({ freq: temp.map((t, i) => 1 + 0.02 * t + noise(i) * 0.02) }),
  slope: m.tempLink({ temp, freq: temp.map((t) => 1 - 0.02 * t) }).fit.slope,
  weak: link({ freq: temp.map((_, i) => 1 + noise(i)) }),
  few: link({ freq: cut(temp, 100) }),
  narrow: m.tempLink({ temp: temp.map((t) => 45 + (t - 45) / 10), freq: temp }).state,
  none: link({ temp: temp.map(() => null), freq: temp }),
}));""")
        self.assertEqual(out["clear"], ["clear", 288])
        self.assertAlmostEqual(out["slope"], -0.02, places=6)
        self.assertEqual(out["weak"][0], "weak")
        self.assertEqual(out["few"], ["few", 100])          # unter 12 h Messwerten
        self.assertEqual(out["narrow"], "few")              # unter 2 K Spanne
        self.assertEqual(out["none"], ["none", 0])

    def test_teilchen_nur_bei_messung_im_takt_der_abfrage(self):
        out = self.js("""
console.log(JSON.stringify({ flows: Object.fromEntries([..."*+-x~? "].map((s) => [s, m.sourceLine(s).flows])),
  gap: [m.flowGap(64), m.flowGap(1024), m.flowGap(null), m.flowGap(1)],
  parts: [m.flowParts(10000, 1600).length, m.flowParts(10000, null).length],
  range: m.flowParts(12345, 700).every((p) => p >= 0 && p <= 1) }));""")
        self.assertEqual(out["flows"], {"*": True, "+": True, "-": True, "x": False, "~": False, "?": False, " ": False})
        self.assertEqual(out["gap"], [1600, 25600, None, 260])
        self.assertEqual(out["parts"], [2, 0])
        self.assertTrue(out["range"])

    def test_jetzt_zeigt_nur_was_gerade_gemessen_wird(self):
        out = self.js(f"""
const v = await import({mod("dayview.js")});
const model = m.dayModel(day({{ offset: Array(288).fill(-6e-6), snr: Array(288).fill(29), fix: Array(288).fill(1) }}));
console.log(JSON.stringify([v.trackValue(model, "offset", null, {{ offset: null }}), v.trackValue(model, "offset", 287, {{ offset: null }}),
  v.trackValue(model, "offset", null, {{ offset: 0 }}), v.trackValue(model, "snr", null, {{ snr: null, fix: false }}),
  v.trackValue(model, "snr", null, {{ snr: null, fix: null }}), v.trackValue(model, "snr", 5, {{ snr: null, fix: false }}),
  v.trackValue(model, "freq", null, undefined)]));""")
        self.assertEqual(out, [{"value": None, "noFix": False}, {"value": -6e-6, "noFix": False}, {"value": 0, "noFix": False},
                               {"value": None, "noFix": True}, {"value": None, "noFix": False}, {"value": 29, "noFix": False},
                               {"value": None, "noFix": False}])

    def test_ohne_antwort_keine_fuehrende_quelle(self):
        out = self.js(f"""
const f = await import({mod("flow.js")});
const s = (name, state, mode, reach_percent) => ({{ name, state, mode, reach_percent, offset: 1e-6, poll: 6, reach: reach_percent ? 255 : 0 }});
console.log(JSON.stringify([f.flowSources([s("GPS", "*", "#", 0), s("192.0.2.1", "+", "^", 0)]), f.flowSources([s("GPS", "*", "#", 100)])]
  .map((list) => list.map((x) => [x.now, x.offset !== null, m.sourceLine(x.now).flows]))));""")
        self.assertEqual(out, [[["?", False, False], ["?", False, False]], [["*", True, True]]])

    def test_verstummt_wie_auf_der_geraeteseite(self):
        out = self.js("""
const now = 1783000200;
const quiet = (interval, ago) => m.flowDevices([], { clients: { "192.0.2.40": { interval, requests: 500, last_seen: now - ago } } }, now)[0].quiet;
console.log(JSON.stringify([quiet(64, 3000), quiet(64, 100), quiet(1024, 3000), quiet(1024, 3100)]));""")
        self.assertEqual(out, [True, False, False, True])

    def test_ring_sagt_zuerst_ob_die_zeit_stimmt(self):
        de = (JS.parent / "i18n" / "de.json").read_text(encoding="utf-8")
        out = self.js(f"""
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {de}, en: {{}} }}, "de");
const o = await import({mod("pages/overview.js")});
const ok = {{ chrony_running: true, tracking: {{ synchronised: true }}, sources: [{{ reach_percent: 100 }}] }};
const base = {{ tone: "warn", title: "Synchron – mit Hinweisen", text: "2 Punkte prüfen." }};
const v = (status, insight, b = base) => {{ const r = o.clockVerdict(status, insight, b); return [r.tone, r.title]; }};
const source = {{ key: "unreach:192.0.2.9", action: "sources", level: "warn", title: "192.0.2.9 antwortet nicht", text: "" }};
console.log(JSON.stringify([v(ok, [source]), v({{ ...ok, tracking: {{ synchronised: false }} }}, [source]), v({{ ...ok, chrony_running: false }}, [source]),
  v(ok, [{{ ...source, key: "no_clock_control" }}]), v(ok, [source], {{ ...base, tone: "crit" }}),
  v({{ ...ok, sources: [{{ reach_percent: 0 }}] }}, [source]), v(ok, [{{ ...source, key: "gps_falseticker" }}]), v(ok, [{{ ...source, key: "dns_loop" }}])]));""")
        self.assertEqual(out[0], ["good", "Die Serverzeit stimmt"])
        for other in out[1:3] + out[5:]:
            self.assertEqual(other[0], "warn")
        self.assertEqual(out[3], ["warn", "Synchron – mit Hinweisen"])
        self.assertEqual(out[4][0], "crit")

    def test_zeitleiste_mit_versetztem_beginn(self):
        out = self.js("""
const data = day();
const states = "c" + "g".repeat(286) + "w";
const model = m.dayModel(data, { start: data.day.start - 300, bucket: 300, states, markers: [{ t: data.day.start + 10, title: "x" }, { t: 5, title: "alt" }] });
console.log(JSON.stringify({ first: model.states[0], last: model.states.slice(-2), events: model.events.map((e) => e.slot),
  at: [model.at(data.day.start), model.at(data.day.start - 1), model.at(model.end)], bare: m.dayModel(data).states[0], bad: m.dayModel({}) }));""")
        self.assertEqual(out["first"], "g")
        self.assertEqual(out["last"], ["w", "n"])       # für den neuesten Abschnitt noch kein Zustand: keine Daten
        self.assertEqual(out["events"], [0])
        self.assertEqual(out["at"], [0, None, None])
        self.assertEqual(out["bare"], "n")
        self.assertIsNone(out["bad"])

    def test_streuung_gemeinsame_achse_und_ausreisser(self):
        out = self.js("""
const wave = (mid, width, n = 288) => Array.from({ length: 288 }, (_, i) => (i < n ? mid + width * Math.sin(i * 1.7) : null));
const model = { sources: { a: { offsets: wave(0, 1e-5) }, b: { offsets: wave(1e-4, 1e-4) }, c: { offsets: wave(0.4, 1e-3) }, d: { offsets: wave(0, 1e-5, 5) } } };
const { limit, rows } = m.spreads(model, ["a", "b", "c", "d"]);
const none = m.spreads(model, ["d"]);
console.log(JSON.stringify({ limit, peak: rows.map((r) => (r.curve ? Math.max(...r.curve) : null)), outside: rows.map((r) => r.outside),
  enough: rows.map((r) => r.enough), none: [none.limit, none.rows[0].curve] }));""")
        self.assertLess(out["limit"], 1e-3)
        self.assertEqual(out["outside"], [0, 0, 1, 0])
        self.assertEqual(out["enough"], [True, True, True, False])
        self.assertAlmostEqual(out["peak"][0], 1)          # schmal = hoch
        self.assertLess(out["peak"][1], 0.6)
        self.assertEqual(out["none"], [None, None])

    def test_geraete_auffaellige_zuerst_rest_gesammelt(self):
        out = self.js("""
const clients = Object.fromEntries(Array.from({ length: 9 }, (_, i) => [`192.0.2.${i + 1}`, { requests: 100 - i, interval: 64, last_seen: 990, measurable: true, ewma: i === 7 ? 2 : 0.001 }]));
clients["192.0.2.1"].last_seen = 1000 - 90000;
const list = m.flowDevices([{ address: "192.0.2.50", ntp_packets: 5000, ntp_interval: 6, ntp_last_rx: 3 }, { address: "192.0.2.51", ntp_packets: 0 }], { clients }, 1000);
console.log(JSON.stringify({ names: list.map((d) => d.name || `+${d.more}`), bad: list[0].bad, more: list.at(-1).interval,
  plain: m.flowDevices([{ address: "192.0.2.50", ntp_packets: 5, ntp_interval: 6, ntp_last_rx: 3 }], undefined, 1000).map((d) => [d.interval, d.quiet, d.offset]) }));""")
        self.assertEqual(out["names"], ["192.0.2.8", "192.0.2.50", "192.0.2.2", "192.0.2.3", "192.0.2.4", "+5"])
        self.assertTrue(out["bad"])
        self.assertIsNone(out["more"])
        self.assertEqual(out["plain"], [[64, False, None]])

    def test_skala_ohne_werte_und_mit_ausreisser(self):
        out = self.js("""
const s = m.scaleOf([...Array(500).fill(0).map((_, i) => i / 500), 1000, null]);
console.log(JSON.stringify({ none: m.scaleOf([null, null]), hi: s.hi, max: s.max, flat: m.scaleOf([5, 5], { minSpan: 2 }), runs: m.runsOf(6, (i) => i !== 2) }));""")
        self.assertIsNone(out["none"])
        self.assertLess(out["hi"], 2)
        self.assertEqual(out["max"], 1000)
        self.assertEqual((out["flat"]["lo"], out["flat"]["hi"]), (4, 6))
        self.assertEqual(out["runs"], [[0, 2], [3, 6]])


class AntwortenTest(NodeTest):
    """Zeilen unter dem Ring, Uhrzeitmarken und Sätze der Karten."""

    def js(self, body):
        de = (JS.parent / "i18n" / "de.json").read_text(encoding="utf-8")
        return self.run_js(f"""
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {de}, en: {{}} }}, "de");
const m = await import({mod("daymodel.js")}); const v = await import({mod("dayview.js")}); const u = await import({mod("util.js")});
{body}
""")

    def test_falsch_heisst_ueberall_dasselbe(self):
        out = self.js(f"""
const {{ deviceState }} = await import({mod("pages/clientstate.js")});
const now = 1783000200;
const entries = [0.06, -0.06, 0.49, 0.5, -1.6, 90000].map((ewma) => ({{ measurable: true, ewma, requests: 50, interval: 64, last_seen: now - 20 }}));
entries.push({{ measurable: true, ewma: 0.06, state: "falsche Uhr", requests: 50, interval: 64, last_seen: now - 20 }},
  {{ measurable: false, ewma: 3, requests: 50, interval: 64, last_seen: now - 20 }}, {{ measurable: true, ewma: 3, requests: 50, interval: 64, last_seen: now - 9000 }});
console.log(JSON.stringify(entries.map((entry) => [m.flowDevices([], {{ clients: {{ "192.0.2.9": entry }} }}, now)[0].bad,
  deviceState({{ entry, age: now - entry.last_seen }}) === "wrong"])));""")
        self.assertEqual([a for a, _ in out], [b for _, b in out])
        # 60 ms weichen etwas ab, falsch geht ein Gerät ab einer halben Sekunde; verstummt oder nicht messbar zählt nicht.
        self.assertEqual([a for a, _ in out], [False, False, False, True, True, True, True, False, False])

    def test_alter_wie_auf_der_geraeteseite(self):
        # Beide kennen das Gerät: Es gilt die Angabe von chrony, wie in der Liste der Geräte.
        out = self.js("""
const now = 1783000200; const entry = { measurable: true, ewma: 2, requests: 50, interval: 64, last_seen: now - 9000 };
console.log(JSON.stringify(m.deviceList([{ address: "192.0.2.9", ntp_packets: 60, ntp_interval: 6, ntp_last_rx: 12 }], { clients: { "192.0.2.9": entry } }, now)
  .map((d) => [d.age, d.state])));""")
        self.assertEqual(out, [[12, "wrong"]])

    def test_zeile_zu_falschen_geraeten(self):
        out = self.js("""
const now = 1783000200; const names = { "192.0.2.1": "kamera-hof" };
const row = (main, extra) => ({ id: `ip:${main}`, main, addresses: [main], name: names[main] || null, last_seen: now - 20, entry: null, chrony: null, check: null, ...extra });
const line = (...list) => v.wrongLine({ now, devices: list.map((ewma, i) => row(`192.0.2.${i + 1}`,
  { entry: { measurable: true, ewma, requests: 50, interval: 64, last_seen: now - 20 } })) });
// Dasselbe Gerät, nur regelmäßig geprüft: Beide Wege zählen, und bei beiden heißt plus „geht vor“.
const checked = (offset_s) => v.wrongLine({ now, devices: [row("192.0.2.1", { check: { state: "ok", kind: "ntp", tolerance_ms: 10, offset_s } })] });
console.log(JSON.stringify([line(), line(0.06, 0.001), line(1.62), line(-0.7, 0.002), line(2, -3, 0.001, 400), checked(1.62), checked(-0.7), checked(0.2), v.wrongLine(undefined)]));""")
        self.assertEqual(out[:2], [None, None])
        self.assertEqual(out[2], {"text": "1 Gerät geht falsch: kamera-hof, 1,6 s vor", "href": "#/clients/192.0.2.1", "all": False})
        self.assertEqual(out[3]["text"], "1 Gerät geht falsch: kamera-hof, 0,7 s nach")
        self.assertEqual(out[4], {"text": "3 Geräte gehen falsch", "href": "#/clients", "all": True})
        self.assertEqual((out[5], out[6]["text"]), (out[2], out[3]["text"]))
        self.assertEqual(out[7:], [None, None])
        # Dieselbe Richtung nennt die Hilfe: positiv = geht vor.
        self.assertIn("**Positiv**: Sie geht vor", (JS / "help-clients.js").read_text(encoding="utf-8"))

    def test_dieses_geraet(self):
        out = self.js(f"""
const c = await import({mod("clocksync.js")});
// Server 10 s nach dem Beginn der Zählung, 4 ms Laufzeit: Die Browseruhr steht um shift ms daneben.
const at = (shift, rtt = 4) => c.fromResponse(10000 + shift, {{ t1: (10000 + rtt / 2) / 1000, t2: (10000 + rtt / 2) / 1000 }}, 10000 + rtt + shift);
console.log(JSON.stringify([at(0), at(-300), at(300), at(-3200), at(3200), at(80, 100), at(500, 1400), null].map((x) => v.deviceLine(x))));""")
        fix = "Stell die Uhrzeit auf automatisch."
        unsure = "Dieses Gerät: gerade nicht genau messbar"
        self.assertEqual(out, ["Dieses Gerät: Uhr passt", "Dieses Gerät geht 0,3 s nach", "Dieses Gerät geht 0,3 s vor",
                               f"Dieses Gerät geht 3,2 s nach. {fix}", f"Dieses Gerät geht 3,2 s vor. {fix}", unsure, unsure, unsure])

    def test_dieses_geraet_laedt_die_werkstatt_nicht(self):
        for name in ("dayview.js", "daymodel.js", "flow.js", "pages/overview.js", "clocksync.js"):
            self.assertNotIn("clockkit.js", re.sub(r"//.*", "", (JS / name).read_text(encoding="utf-8")), name)

    def test_uhrzeitmarken_auch_bei_zeitumstellung(self):
        out = self.js("""
u.noteServerZone({ tz_name: "Europe/Berlin" });
const marks = (iso) => { const start = Date.parse(iso) / 1000; return m.hourMarks(start, start + 86400).map((x) => [x.hour, (x.t - start) / 3600, x.part]); };
const model = m.dayModel({ day: { start: Date.parse("2026-07-01T13:10:00Z") / 1000, bucket: 300, count: 288, series: {} } });
console.log(JSON.stringify({ normal: marks("2026-07-01T13:10:00Z"), spring: marks("2026-03-28T17:00:00Z"), autumn: marks("2026-10-24T16:00:00Z"),
  model: model.hours.map((x) => x.hour), zone: ((a) => m.hourMarks(a, a + 86400, { tz_name: "Asia/Kathmandu" }).map((x) => [x.hour, (x.t - a) / 3600]))(Date.parse("2026-01-10T00:00:00Z") / 1000) }));""")
        self.assertEqual([h for h, _, _ in out["normal"]], [18, 0, 6, 12])
        self.assertAlmostEqual(out["normal"][1][1], 8 + 50 / 60)            # 15:10 Uhr bis Mitternacht
        self.assertAlmostEqual(out["normal"][1][2], (8 + 50 / 60) / 24)
        self.assertEqual([x[:2] for x in out["spring"]], [[18, 0], [0, 6], [6, 11], [12, 17], [18, 23]])   # die Nacht hat nur 5 h
        self.assertEqual([x[:2] for x in out["autumn"]], [[18, 0], [0, 6], [6, 13], [12, 19]])           # und hier 7 h
        self.assertEqual(out["model"], [18, 0, 6, 12])
        self.assertEqual(out["zone"], [[6, 0.25], [12, 6.25], [18, 12.25], [0, 18.25]])

    def test_marken_mit_abstand_zum_rand_und_zu_jetzt(self):
        out = self.js("""
const marks = [0.05, 0.3, 0.55, 0.8].map((part, i) => ({ part, hour: [6, 12, 18, 0][i] }));
console.log(JSON.stringify([1000, 240, 150].map((w) => m.axisMarks(marks, w).map((x) => x.hour))));""")
        self.assertEqual(out, [[6, 12, 18, 0], [12, 18], [12]])

    def test_achse_der_streuung_rund_und_nie_enger(self):
        out = self.js("""
const list = [1e-9, 1.3e-9, 2e-6, 2.0001e-6, 4.9e-5, 5e-5, 7.1e-4, 9.99e-4, 1e-3, 0.03, 1, 6.5, 1234];
let ok = true; for (let i = 1; i < 4000; i += 1) { const x = 1.0137 ** i * 1e-10; const r = m.roundUp(x); if (!(r >= x && r <= 2.5 * x * (1 + 1e-9))) ok = false; }
const wave = (width) => Array.from({ length: 288 }, (_, i) => width * Math.sin(i * 1.7));
console.log(JSON.stringify({ list: list.map(m.roundUp), ok, limit: m.spreads({ sources: { a: { offsets: wave(3.3e-4) } } }, ["a"]).limit }));""")
        self.assertEqual(out["list"], [1e-9, 2e-9, 2e-6, 5e-6, 5e-5, 5e-5, 1e-3, 1e-3, 1e-3, 0.05, 1, 10, 2000])
        self.assertTrue(out["ok"])
        self.assertEqual(out["limit"], 5e-4)

    def test_ruhigste_quelle_erst_ab_dem_doppelten(self):
        out = self.js("""
const rank = (...list) => m.spreadRank(list.map((iqr, i) => ({ name: "abc"[i], iqr, enough: iqr !== null })));
console.log(JSON.stringify([rank(), rank(1), rank(1, null), rank(1, 1.99), rank(2, 5, 1), rank(1, 2), rank(0, 0), rank(0, 1)]));""")
        few, same = {"state": "few"}, {"state": "same"}
        self.assertEqual(out, [few, few, few, same, {"state": "clear", "calm": "c", "wild": "b"}, {"state": "clear", "calm": "a", "wild": "b"},
                               same, {"state": "clear", "calm": "a", "wild": "b"}])

    def test_temperatur_in_millisekunden_am_tag(self):
        out = self.js("console.log(JSON.stringify([0.018, -0.018, 0.0004].map(v.perDay)));")
        self.assertEqual(out, ["16 ms", "16 ms", "0,3 ms"])


class ZeitflussTest(NodeTest):
    def test_leitungen_enden_auf_dem_ringrand(self):
        out = self.run_js(f"""
const f = await import({mod("flow.js")});
const list = (n) => Array.from({{ length: n }}, (_, i) => ({{ name: `q${{i}}` }}));
console.log(JSON.stringify([[1117, 540, 242], [700, 410, 164], [390, 360]].map(([w, h, R]) => f.lines(w, h, list(7), list(1)).map((l) => {{
  const r = Math.hypot(l.x1 - w / 2, l.y1 - h / 2); const b = Math.hypot(l.bx - w / 2, l.by - h / 2);
  // Abstand vom Ringrand, Abweichung vom rechten Winkel, Länge des Strichmusters
  return [Math.abs(r - R) < 0.01, Math.abs((l.x1 - w / 2) * (l.by - h / 2) - (l.y1 - h / 2) * (l.bx - w / 2)) / (r * b) < 1e-6, b > r, l.dash.length];
}}))));""")
        self.assertEqual([len(x) for x in out], [8, 8, 0])
        for line in out[0] + out[1]:
            self.assertEqual(line, [True, True, True, 2])

    def test_ereigniszeichen_ueberdecken_einander_nicht(self):
        out = self.run_js(f"""
const f = await import({mod("flow.js")});
const minutes = Array.from({{ length: 288 }}, (_, i) => i * 5);
const events = [[0, "info"], [1, "crit"], [2, "warn"], [287, "warn"], [72, "info"], [144, "warn"], [150, "info"]].map(([slot, level]) => ({{ slot, level }}));
console.log(JSON.stringify([246, 100].map((r) => f.eventMarks({{ minutes, events }}, r))));""")
        for r, marks in zip((246, 100), out):
            self.assertEqual(sum(m["count"] for m in marks), 7)      # keines geht verloren
            self.assertEqual(marks[0]["level"], "crit")              # das schwerste gibt Stelle und Farbe vor
            for i, a in enumerate(marks):
                for b in marks[i + 1:]:
                    d = abs(a["minute"] - b["minute"])
                    self.assertGreater(min(d, 1440 - d) / 1440 * 2 * 3.1416 * r, 10, (a, b))

    def test_text_setzen_behaelt_den_textknoten(self):
        out = self.run_js(f"""
const m = await import({mod("motion.js")});
let writes = 0; const data = {{ nodeType: 3, data: "a" }};
const node = {{ childNodes: [data], firstChild: data, get textContent() {{ return data.data; }}, set textContent(v) {{ writes += 1; }} }};
m.put(node, "a"); m.put(node, "b");
console.log(JSON.stringify([data.data, writes]));""")
        self.assertEqual(out, ["b", 0])


class RingTest(NodeTest):
    def test_balken_je_halbe_stunde(self):
        out = self.run_js(f"""
const m = await import({mod("daymodel.js")});
const minutes = Array.from({{ length: 288 }}, (_, i) => (i * 5 + 610) % 1440);
const model = (id, values) => ({{ count: 288, minutes, series: {{ [id]: values }} }});
const off = minutes.map((_, i) => (i === 100 ? -5 : i >= 40 && i < 60 ? null : 1));
const a = m.ringBars(model("offset", off), "offset"); const t = m.ringBars(model("temp", minutes.map((_, i) => 40 + (i > 200 ? 4 : 0))), "temp", {{ minSpan: 2 }});
console.log(JSON.stringify({{ n: a.bars.length, sum: a.bars.reduce((s, b) => s + b.to - b.from, 0), lo: a.lo, hi: a.hi,
  peak: a.peak.slot <= 100 && a.peak.slot > 94, gaps: a.bars.filter((b) => b.value === null).length, temp: [t.lo, t.hi],
  none: m.ringBars(model("rate", minutes.map(() => null)), "rate") }}));""")
        self.assertEqual((out["n"], out["sum"]), (49, 288), "erster und letzter Balken teilen sich die angebrochene halbe Stunde")
        self.assertEqual((out["lo"], out["hi"], out["peak"], out["none"]), (0, 5, True, None))
        self.assertGreaterEqual(out["gaps"], 2)      # Lücken bleiben Lücken
        self.assertEqual(out["temp"], [39, 44])

    def test_kurzer_balken_laeuft_nicht_rundherum(self):
        out = self.run_js(f"""
const f = await import({mod("flow.js")}); const arcs = [];
const x = new Proxy({{}}, {{ get: (t, k) => t[k] ?? (k === "arc" ? (cx, cy, r, a, b) => arcs.push(b - a) : () => {{}}), set: (t, k, v) => {{ t[k] = v; return true; }} }});
const C = new Proxy({{}}, {{ get: (t, k) => String(k) }});
const minutes = Array.from({{ length: 288 }}, (_, i) => i * 5);
f.paintRing(x, 800, 500, C, {{ minutes, count: 288, states: minutes.map(() => "n"), events: [], series: {{ fix: [] }} }},
  {{ id: "rate", color: "dev", lo: 0, hi: 2, bars: [{{ from: 0, to: 1, value: 1 }}, {{ from: 1, to: 7, value: 2 }}] }});
console.log(JSON.stringify(arcs.slice(-2)));""")
        self.assertTrue(all(0 < a < 0.14 for a in out), out)


class SeiteTest(NodeTest):
    def test_ohne_container_abfragen_gelten_dieselben_regeln(self):
        css = (ROOT / "app" / "static" / "app.css").read_text(encoding="utf-8")
        modern = re.search(r"@container \(min-width: 640px\) \{[^\n]*\n(.*?)\n\}", css, re.S).group(1)
        old = re.search(r"@supports not \(container-type: inline-size\) \{[^\n]*\n(.*?)\n\}", css, re.S).group(1)
        self.assertEqual(old.replace(".flow-sides ", ""), modern)

    def test_hinweise_hoechstens_einer_offen(self):
        out = self.run_js(f"""
const ov = await import({mod("pages/overview.js")});
const items = ["warn", "ok", "crit", "info", "warn"].map((level, i) => ({{ key: `k${{i}}`, level, title: `T${{i}}`, text: "Text." }}));
const closed = ctx(); const open = ctx(); open.uiState.overviewHintsOpen = true;
console.log(JSON.stringify({{ closed: text(ov.hintsBlock(closed, items)), open: text(ov.hintsBlock(open, items)) }}));
""")
        self.assertIn("T2", out["closed"].split("pages.day.more_hints")[0])
        self.assertNotIn("Text.", out["closed"].split("anzeigen")[-1])
        for title in ("T0", "T1", "T3", "T4"):
            self.assertIn(title, out["open"])

    def test_fachwerte_stehen_auf_uhr_und_hardware(self):
        clock = (JS / "clockhistory.js").read_text(encoding="utf-8")
        for key in ("reference", "stratum", "system_offset", "rms_offset", "frequency", "skew", "root_delay", "root_dispersion", "leap",
                    "leap_expiry", "update_interval", "ref_time", "clock_control", "uncertainty", "served_rate"):
            self.assertIn(f'"{key}"', clock, key)
        self.assertIn("...clockHistory(ctx)", (JS / "pages" / "clockquality.js").read_text(encoding="utf-8"))
        self.assertRegex((JS / "routes.js").read_text(encoding="utf-8"), r'id: "clockquality"[^}]*history: true')

    def test_texte_kurz_und_in_beiden_sprachen(self):
        for lang in ("de", "en"):
            pages = json.loads((ROOT / "app" / "static" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["pages"]
            stack = [pages["flow"], pages["day"]]
            while stack:
                for value in stack.pop().values():
                    if isinstance(value, dict):
                        stack.append(value)
                    else:
                        self.assertLessEqual(len(re.sub(r"\{\w+\}", "x", value).split()), 25, value)


if __name__ == "__main__":
    unittest.main()
