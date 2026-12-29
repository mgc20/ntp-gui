"""Fundament der Oberfläche: Schriften vom eigenen Server, gemeinsame Zeichenschleife (motion.js), globale Suche
(globalsearch.js) und die Regel „höchstens ein ⓘ je Karte“ (ui.js gatherInfos)."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import settings  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
JS = STATIC / "js"


def mod(path: str) -> str:
    return json.dumps((JS / path).resolve().as_uri())


def run_node(body: str):
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "run.mjs"
        script.write_text(body, encoding="utf-8")
        result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


class SchriftenTest(unittest.TestCase):
    CSS = (STATIC / "app.css").read_text(encoding="utf-8")

    def test_nur_eigene_dateien_mit_lizenz(self):
        urls = re.findall(r"url\(\"?([^)\"]+)\"?\)", self.CSS)
        self.assertEqual(len(urls), 4)
        for url in urls:
            with self.subTest(url=url):
                self.assertTrue(url.startswith("/static/fonts/"))
                data = (STATIC / url.removeprefix("/static/")).read_bytes()
                self.assertEqual(data[:4], b"wOF2")
        for name in ("OFL-Inter.txt", "OFL-SpaceGrotesk.txt"):
            self.assertIn("SIL Open Font License, Version 1.1", (STATIC / "fonts" / name).read_text(encoding="utf-8"))
        for path in (STATIC / "index.html", STATIC / "app.css"):
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"fonts\.(googleapis|gstatic)|@import")

    def test_vollbild_uhr_laedt_keine_schrift(self):
        """/clock ist auf Wunsch ohne Anmeldung lesbar – die Schriften gehören nicht zu den freigegebenen Pfaden."""
        rule = re.search(r"body\.clock-page \{ font-family: ([^}]+)\}", self.CSS).group(1)
        self.assertNotIn("Inter", rule)
        self.assertNotIn("Grotesk", rule)

    def test_auslieferung(self):
        server = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        self.assertIn('".woff2": "font/woff2"', server)

    def test_farbrollen_in_beiden_themen(self):
        for theme in ("dark", "light"):
            block = re.search(r':root\[data-theme="%s"\] \{(.*?)\n\}' % theme, self.CSS, re.S).group(1)
            for token in ("--side", "--dev", "--hot", "--band"):
                self.assertRegex(block, token + r": #[0-9a-f]{6}", f"{theme} {token}")


class StartkontrolleTest(unittest.TestCase):
    """boot.js muss auch dort laufen, wo app.js nicht einmal gelesen werden kann."""
    BOOT = (ROOT / "app" / "static" / "js" / "boot.js").read_text(encoding="utf-8")

    def test_laeuft_vor_dem_dashboard_und_ohne_neue_syntax(self):
        page = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertLess(page.index('<script src="/static/js/boot.js">'), page.index('src="/static/js/app.js"'))
        code = re.sub(r'//[^\n]*|"[^"\n]*"', "", self.BOOT)
        self.assertNotRegex(code, r"=>|`|\b(?:let|const|class|import|export|await|async)\b|\?\.|\?\?")
        self.assertNotRegex(code, r"innerHTML|fetch|XMLHttpRequest|sendBeacon")

    def test_app_meldet_den_start(self):
        app = (ROOT / "app" / "static" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertLess(app.index("\nrender();\n"), app.index("dataset.started"))
        self.assertIn('"data-started"', self.BOOT)


MOTION_ENV = """
let now = 1000, nextFrame = null, asked = 0;
const on = {}, observers = [];
globalThis.performance = { now: () => now };
globalThis.requestAnimationFrame = (fn) => { nextFrame = fn; asked += 1; return asked; };
const media = { matches: REDUCED, addEventListener(type, fn) { on.motion = fn; } };
globalThis.window = { devicePixelRatio: 3, matchMedia: (q) => (/motion/.test(q) ? media : { matches: false, addEventListener() {} }),
  addEventListener(type, fn) { on[type] = fn; } };
globalThis.document = { hidden: false, documentElement: {}, addEventListener(type, fn) { on[type] = fn; } };
globalThis.getComputedStyle = () => ({ getPropertyValue: (n) => ` ${n}` });
globalThis.MutationObserver = class { constructor(fn) { on.theme = fn; } observe() {} };
globalThis.IntersectionObserver = class { constructor(fn) { this.fn = fn; this.seen = new Set(); observers.push(this); }
  observe(n) { this.seen.add(n); } unobserve(n) { this.seen.delete(n); } };
const show = (node, yes) => observers[0].fn([{ target: node, isIntersecting: yes }]);
const step = (ms = 16) => { now += ms; const fn = nextFrame; nextFrame = null; if (fn) fn(now); return Boolean(fn); };
const canvas = () => { const x = { setTransform() {}, clearRect() {} }; return { clientWidth: 100, clientHeight: 50, width: 0, height: 0,
  isConnected: true, getContext: () => x }; };
const m = await import(MODULE);
"""


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class MotionTest(unittest.TestCase):
    def run_motion(self, body: str, reduced: bool = False):
        env = MOTION_ENV.replace("REDUCED", "true" if reduced else "false").replace("MODULE", mod("motion.js"))
        return run_node(env + body)

    def test_statisch_zeichnet_nur_bei_aenderung(self):
        out = self.run_motion("""
const a = canvas(); let draws = 0, last = null;
const s = m.scene(a, { draw: (f) => { draws += 1; last = { grow: f.grow, w: f.w, dpr: f.dpr, ink: f.colors.ink }; } });
const hiddenIdle = nextFrame === null;
show(a, true); let frames = 0; while (step() && frames < 500) frames += 1;
const built = draws; const idle = nextFrame === null;
s.invalidate(); step();
const after = draws - built;
on.theme(); step();
console.log(JSON.stringify({ hiddenIdle, idle, built, after, theme: draws - built - after, last, px: [a.width, a.height] }));
""")
        self.assertTrue(out["hiddenIdle"], "außerhalb des Bildes läuft keine Schleife")
        self.assertTrue(out["idle"], "nach dem Aufbau ruht die Schleife")
        self.assertEqual((out["after"], out["theme"]), (1, 1))
        self.assertEqual(out["last"], {"grow": 1, "w": 100, "dpr": 2, "ink": "--ink"})
        self.assertEqual(out["px"], [200, 100], "Auflösung höchstens 2-fach")

    def test_eine_schleife_pause_und_abmelden(self):
        out = self.run_motion("""
const a = canvas(), b = canvas(); const n = { a: 0, b: 0 };
m.scene(a, { animate: true, draw: () => { n.a += 1; } });
m.scene(b, { animate: true, fps: 30, draw: () => { n.b += 1; } });
show(a, true); show(b, true); asked = 0;
for (let i = 0; i < 60; i += 1) step(1000 / 60);
const both = { ...n, asked };
document.hidden = true; step(); const paused = !step(); document.hidden = false; on.visibilitychange(); const back = nextFrame !== null;
show(a, false); const before = n.a; for (let i = 0; i < 10; i += 1) step(); const offscreen = n.a - before;
b.isConnected = false; m.releaseDetached(); step(); const done = nextFrame === null;
console.log(JSON.stringify({ both, paused, back, offscreen, done, watched: [...observers[0].seen].length }));
""")
        self.assertEqual(out["both"]["a"], 60)
        self.assertLessEqual(out["both"]["asked"], 61, "eine Anforderung je Bild, nicht je Diagramm")
        self.assertAlmostEqual(out["both"]["b"], 30, delta=2)
        self.assertTrue(out["paused"] and out["back"] and out["done"])
        self.assertEqual((out["offscreen"], out["watched"]), (0, 1))

    def test_alte_zeichenflaechen_werden_freigegeben(self):
        out = self.run_motion("""
const made = []; const x = { setTransform() {}, clearRect() {}, scale() {}, drawImage() {} };
document.createElement = () => { const c = { width: 0, height: 0, getContext: () => x }; made.push(c); return c; };
const a = canvas(); const cache = m.layer(); let model = 1; const widths = () => made.map((c) => c.width);
const s = m.scene(a, { draw: (f) => cache({ ...f, x }, [model], () => {}) });
show(a, true); let n = 0; while (step() && n < 500) n += 1;
s.invalidate(); step(); const same = widths();
model = 2; s.invalidate(); step(); const renewed = widths();
a.isConnected = false; m.releaseDetached(); const gone = [...widths(), a.width];
a.isConnected = true; m.scene(a, { draw: (f) => cache({ ...f, grow: 1, x }, [model], () => {}) }); show(a, true); step(); const again = widths();
console.log(JSON.stringify({ same, renewed, gone, again }));
""")
        self.assertEqual(out["same"], [200])
        self.assertEqual(out["renewed"], [0, 200])
        self.assertEqual(out["gone"], [0, 0, 0])
        self.assertEqual(out["again"], [0, 0, 200], "nach der Rückkehr neu gebaut")

    def test_ein_bild_je_sekunde_ruht_dazwischen(self):
        out = self.run_motion("""
let nap = null, delay = 0;
globalThis.setTimeout = (fn, ms) => { nap = fn; delay = ms; return 1; }; globalThis.clearTimeout = () => { nap = null; };
const a = canvas(); let draws = 0;
const s = m.scene(a, { animate: true, fps: 30, draw: () => { draws += 1; } });
show(a, true); for (let i = 0; i < 120; i += 1) step(1000 / 60);
s.fps(1); draws = 0; asked = 0;
const until = now + 10000;
while (now < until) { if (nextFrame) step(1000 / 60); else if (nap) { now += delay; const fn = nap; nap = null; fn(); } else break; }
const slow = { draws, asked };
s.fps(30); draws = 0; for (let i = 0; i < 60; i += 1) { if (nextFrame) step(1000 / 60); else if (nap) { now += delay; const fn = nap; nap = null; fn(); } }
console.log(JSON.stringify({ slow, fast: draws }));
""")
        self.assertAlmostEqual(out["slow"]["draws"], 10, delta=1)
        self.assertLessEqual(out["slow"]["asked"], 40, "zwischen zwei Bildern läuft keine Schleife")
        self.assertGreater(out["fast"], 20)

    def test_ohne_verbindung_keine_teilchen(self):
        for name in ("flow.js", "pages/clientradar.js"):
            self.assertIn("isStale()", (JS / name).read_text(encoding="utf-8"))
        self.assertIn("is-stale", (JS / "app.js").read_text(encoding="utf-8"))

    def test_weniger_bewegung_ist_ein_standbild(self):
        out = self.run_motion("""
const a = canvas(); const seen = [];
m.scene(a, { animate: true, draw: (f) => seen.push([f.still, f.now, f.grow]) });
show(a, true); for (let i = 0; i < 20; i += 1) step();
console.log(JSON.stringify({ seen, idle: nextFrame === null }));
""", reduced=True)
        self.assertEqual(out, {"seen": [[True, 0, 1]], "idle": True})

    def test_fehler_haelt_die_anderen_nicht_an(self):
        out = self.run_motion("""
console.error = () => {};
const a = canvas(), b = canvas(); const n = { a: 0, b: 0 };
const s = m.scene(a, { animate: true, draw: () => { n.a += 1; throw new Error("x"); } });
m.scene(b, { animate: true, draw: () => { n.b += 1; } });
show(a, true); show(b, true); for (let i = 0; i < 10; i += 1) step();
const first = { ...n }; s.invalidate(); step();
let ticks = 0; const t = m.ticker(() => { ticks += 1; }); for (let i = 0; i < 5; i += 1) step(); t.stop(); step();
console.log(JSON.stringify({ first, again: n.a, ticks }));
""")
        self.assertEqual(out, {"first": {"a": 1, "b": 10}, "again": 2, "ticks": 5})


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class SucheTest(unittest.TestCase):
    def test_bereiche_und_reihenfolge(self):
        de = (STATIC / "i18n" / "de.json").read_text(encoding="utf-8")
        out = run_node(f"""
globalThis.document = {{ addEventListener() {{}}, createElement: () => ({{}}) }};
globalThis.window = {{ addEventListener() {{}}, location: {{ hash: "" }} }};
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {de}, en: {{}} }}, "de");
const g = await import({mod("globalsearch.js")});
const r = await import({mod("routes.js")});
const devices = g.deviceEntries({{ clients: [{{ address: "192.0.2.10" }}, {{ address: "2001:db8::1" }}], devices: [
  {{ id: "d:0000000001", name: "<b>Küche</b>", main: "192.0.2.20", addresses: ["192.0.2.20", "2001:db8::20"], check: {{ alias: "d3", address: "192.0.2.20" }} }},
  {{ id: "own:0000000002", name: "Router", main: null, addresses: [], check: {{ alias: "d1", address: "nas.lan" }} }},
  {{ id: "d:0000000003", name: "Fernseher", main: null, addresses: [], check: null }},
  {{ id: "ip:192.0.2.10", name: "", main: "192.0.2.10", addresses: ["192.0.2.10"], check: null }}] }});
const fields = [{{ key: "local_orphan", label: "Inselbetrieb", section: "lan", advanced: true, help: "orphan" }}];
const groups = [{{ id: "pages", entries: g.pageEntries() }}, {{ id: "devices", entries: devices }},
  {{ id: "settings", entries: g.settingEntries(fields) }}, {{ id: "help", entries: g.helpEntries() }}];
const find = (q) => Object.fromEntries(g.findAll(groups, q).map((x) => [x.id, x.hits.map((h) => h.title)]));
const all = groups.flatMap((x) => x.entries);
console.log(JSON.stringify({{ devices: devices.map((d) => [d.title, d.where, d.href]), kueche: find("KUCHE"), alias: find("d3").devices, v6: find("2001:db8::20").devices, net: find("nas.lan").devices, old: find("zeitquellen").pages,
  mail: find("benachrichtigungen").pages, field: find("orphan").settings, pps: find("pps").help, empty: g.findAll(groups, "  "),
  max: Math.max(...g.findAll(groups, "e").map((x) => x.hits.length)), limit: g.PER_GROUP,
  bad: all.filter((x) => !x.title || (x.href.startsWith("#") && r.resolve(x.href).redirect)).map((x) => x.href) }}));
""")
        self.assertEqual(out["devices"], [["<b>Küche</b>", "192.0.2.20", "#/clients/192.0.2.20"],
                                          ["Router", "nas.lan", "#/clients/geraet/own%3A0000000002"],
                                          ["Fernseher", "", "#/clients/geraet/d%3A0000000003"],
                                          ["192.0.2.10", "", "#/clients/192.0.2.10"],
                                          ["2001:db8::1", "", "#/clients/2001%3Adb8%3A%3A1"]])
        self.assertEqual(out["kueche"]["devices"], ["<b>Küche</b>"])
        self.assertEqual((out["alias"], out["v6"], out["net"]), (["<b>Küche</b>"], ["<b>Küche</b>"], ["Router"]))   # Kürzel und alle Adressen
        self.assertEqual(out["old"][0], "Quellen")          # frühere Namen führen zum Ziel
        self.assertEqual(out["mail"][0], "Meldungen")
        self.assertEqual(out["field"], ["Inselbetrieb"])
        self.assertTrue(out["pps"][0].lower().startswith("pps"))
        self.assertEqual((out["empty"], out["bad"]), ([], []))
        self.assertLessEqual(out["max"], out["limit"])

    def test_wortanfang_zaehlt_mehr_und_nichts_geht_verloren(self):
        fields = json.dumps(settings.public_schema()["fields"], ensure_ascii=False)
        out = run_node(f"""
globalThis.document = {{ addEventListener() {{}}, createElement: () => ({{}}) }};
globalThis.window = {{ addEventListener() {{}}, location: {{ hash: "" }} }};
const g = await import({mod("globalsearch.js")});
const groups = [{{ id: "settings", entries: g.settingEntries({fields}) }}];
const find = (q, open) => g.findAll(groups, q, open)[0];
const names = (r) => r.hits.map((h) => h.title);
const all = find("passwort", new Set(["settings"]));
console.log(JSON.stringify({{ password: names(find("passwort")), nts: names(find("nts")), total: all.total, open: all.hits.length, limit: g.PER_GROUP }}));
""")
        self.assertIn("Zugang zum Dashboard", out["password"])
        self.assertIn("NTS", out["nts"][0])
        self.assertFalse([name for name in out["nts"] if "Client" in name and "NTS" not in name], out["nts"])
        self.assertGreater(out["total"], out["limit"])
        self.assertEqual(out["open"], out["total"])

    def test_aufgaben_mit_alltagsworten(self):
        """„Was möchtest du tun?“: Alltagsworte treffen zuerst die passende Aufgabe, jedes Ziel gibt es wirklich."""
        de = (STATIC / "i18n" / "de.json").read_text(encoding="utf-8")
        fields = json.dumps(settings.public_schema()["fields"], ensure_ascii=False)
        queries = {
            "quelle hinzufügen": "source", "server löschen": "source", "fritzbox": "router", "fritz!box": "router", "dhcp": "router",
            "handy benachrichtigung": "phone", "gerät geht falsch": "wrong", "ich möchte eine neue Quelle hinzufügen": "source",
            "gerät bekommt keine zeit": "no_time", "email bei problemen": "email", "zweiten server verbinden": "peer",
            "backup": "backup", "passwort setzen": "password", "gps einschalten": "gps", "gps am raspberry pi": "netgps", "home assistant": "homeassistant",
            "gerät einrichten": "device",
            "fritz-box": "router", "home-assistant": "homeassistant", "zweiter server": "peer", "datensicherung": "backup",
            "pc geht nach": "wrong", "mein gerät hat keine zeit": "no_time"}
        out = run_node(f"""
globalThis.document = {{ addEventListener() {{}}, createElement: () => ({{}}) }};
globalThis.window = {{ addEventListener() {{}}, location: {{ hash: "" }} }};
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {de}, en: {{}} }}, "de");
const g = await import({mod("globalsearch.js")});
const r = await import({mod("routes.js")});
const s = await import({mod("pages/settings.js")});
const fields = {fields};
const index = s.searchIndex(fields, (await import({mod("help.js")})).HELP);
const devices = g.deviceEntries({{ devices: [{{ id: "ip:192.0.2.34", name: "Sicherungsserver", main: "192.0.2.34" }}] }});
const groups = [{{ id: "tasks", entries: g.taskEntries() }}, {{ id: "pages", entries: g.pageEntries() }}, {{ id: "devices", entries: devices }},
  {{ id: "settings", entries: g.settingEntries(fields) }}, {{ id: "help", entries: g.helpEntries() }}];
const first = (q) => {{ const x = g.findAll(groups, q)[0]; return x && [x.id, x.hits[0].href]; }};
const href = Object.fromEntries(g.TASKS.map((x) => [x.key, x.href]));
const queries = {json.dumps(queries, ensure_ascii=False)};
console.log(JSON.stringify({{
  wrong: Object.entries(queries).filter(([q, key]) => {{ const f = first(q); return !f || f[0] !== "tasks" || f[1] !== href[key]; }}).map(([q]) => [q, first(q)]),
  device: first("sicherungss"), gps: first("gps"), filler: g.findAll(groups, "eine neue").filter((x) => x.id === "tasks").length,
  strict: g.findAll(groups, "bitte orphan").length, start: g.taskEntries(true).length, count: g.TASKS.length,
  names: g.taskEntries().filter((x) => x.title.includes(".")).map((x) => x.title),
  badHref: g.TASKS.filter((x) => r.resolve(x.href).redirect).map((x) => x.href),
  badField: g.TASKS.filter((x) => /[?&]f=/.test(x.href) && !s.fieldFromQuery(x.href.split("?")[1], index)).map((x) => x.href),
}}));
""")
        self.assertEqual(out["wrong"], [])
        self.assertEqual(out["device"], ["devices", "#/clients/192.0.2.34"])
        self.assertEqual(out["gps"][0], "pages")
        self.assertEqual((out["filler"], out["strict"]), (0, 0))   # nur Füllwörter: keine Aufgabe; anderswo zählt jedes Wort
        self.assertEqual((out["start"], out["count"]), (4, 13))
        self.assertEqual((out["names"], out["badHref"], out["badField"]), ([], [], []))

    def test_geraetename_steht_vor_seite_mit_stichwort(self):
        """Enter öffnet den ersten Treffer: Der Anfang eines Gerätenamens zählt mehr als ein Stichwort einer Seite."""
        de = (STATIC / "i18n" / "de.json").read_text(encoding="utf-8")
        out = run_node(f"""
globalThis.document = {{ addEventListener() {{}}, createElement: () => ({{}}) }};
globalThis.window = {{ addEventListener() {{}}, location: {{ hash: "" }} }};
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {de}, en: {{}} }}, "de");
const g = await import({mod("globalsearch.js")});
const groups = [{{ id: "pages", entries: g.pageEntries() }}, {{ id: "devices", entries: g.deviceEntries({{ devices: ["kamera-hof", "gps-maus", "Altkamera"]
  .map((name, i) => ({{ id: `d:000000000${{i}}`, name, main: `192.0.2.${{34 + i}}` }})) }}) }}];
const ids = (q, list = groups) => g.findAll(list, q).map((x) => x.id);
console.log(JSON.stringify([ids("kamera"), ids("gps"), ids("kamera", [groups[0], {{ id: "devices", entries: groups[1].entries.slice(2) }}]), ids("hof")]));
""")
        self.assertEqual(out[0], ["devices", "pages"])
        self.assertEqual(out[1][0], "pages")   # die Seite heißt genau so
        self.assertEqual(out[2][0], "pages")   # nur mitten im Namen
        self.assertEqual(out[3][0], "devices")

    def test_kein_html_aus_daten(self):
        source = (JS / "globalsearch.js").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"innerHTML|insertAdjacentHTML")


if __name__ == "__main__":
    unittest.main()
