"""1.13: Zustand im Browser-Tab – Favicon-Ampel und Zähler im Fenstertitel (app/static/js/tabstate.js).

  * Symbol je Zustand (good, warn, crit, offline): vier verschiedene data:-SVGs, unterscheidbar auch ohne Farbe
    (Punkt, Dreieck, Punkt mit Ausrufezeichen, durchgestrichener Ring), ohne Verweise nach außen.
  * Titel: „(2) Übersicht · ntp-gui“, ohne Verbindung „⚠ Keine Verbindung · …“.
  * Steuerung: Symbol nur bei Änderung neu setzen; eine einzelne gescheiterte Abfrage ändert nichts (Entprellung),
    erst zwei Fehlschläge und 10 s ohne Antwort; Schalter aus → statisches Symbol und alter Titel; Vollbild-Uhr ohne Zahl.
  * Einbindung: app.js, clock.js, Einstellungen → Dashboard (nur localStorage), Sprachschlüssel de/en, CSP erlaubt
    data: für Bilder, erfundenes chronyc des Rundgangs mit umschaltbarem Zustand.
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
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
JS = STATIC / "js"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _support import skip_unless_tool  # noqa: E402

MOD = json.dumps((JS / "tabstate.js").resolve().as_uri())


def run_node(body: str):
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "run.mjs"
        script.write_text(f"import * as ts from {MOD};\n{body}", encoding="utf-8")
        result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


# Steuerung mit erfundener Uhr: protokolliert jeden Aufruf von setIcon/setTitle.
HARNESS = """
const log = { icons: [], titles: [] };
let clock = 0;
let on = true;
const make = (extra = {}) => ts.createTabState({ enabled: () => on, staticHref: "STATIC",
  setIcon: (h) => log.icons.push(h), setTitle: (t) => log.titles.push(t), now: () => clock,
  offlineText: () => "Keine Verbindung", ...extra });
const tone = (href) => ["good", "warn", "crit", "offline"].find((t) => ts.faviconHref(t) === href) || href;
"""


@skip_unless_tool(bool(shutil.which("node")), "node fehlt")
class SymbolTest(unittest.TestCase):
    def test_vier_verschiedene_symbole_ohne_verweise(self):
        got = run_node("console.log(JSON.stringify(Object.fromEntries(ts.TONES.map((t) => [t, ts.faviconHref(t)]))));")
        self.assertEqual(set(got), {"good", "warn", "crit", "offline"})
        self.assertEqual(len(set(got.values())), 4)
        for tone, href in got.items():
            self.assertTrue(href.startswith("data:image/svg+xml,"), tone)
            svg = unquote(href.split(",", 1)[1])
            self.assertTrue(svg.startswith("<svg xmlns='http://www.w3.org/2000/svg'"), tone)
            # Nichts, was der Browser nachladen könnte.
            rest = svg.replace("xmlns='http://www.w3.org/2000/svg'", "")
            for bad in ("http", "href", "url(", "<image", "<script", "<foreignObject"):
                self.assertNotIn(bad, rest, (tone, bad))

    def test_form_nicht_nur_farbe(self):
        got = run_node("console.log(JSON.stringify(Object.fromEntries(ts.TONES.map((t) => [t, ts.faviconSvg(t)]))));")
        shapes = {}
        for tone, svg in got.items():
            # Farben entfernen: Die Zeichen müssen sich auch dann unterscheiden.
            shapes[tone] = re.sub(r"#[0-9a-fA-F]{6}", "#", svg)
        self.assertEqual(len(set(shapes.values())), 4)
        self.assertIn("<path d='M17.5 11L23.5 22.5H11.5z'", got["warn"])      # Dreieck
        self.assertIn("M17 13.3v4.4", got["crit"])                            # Ausrufezeichen
        self.assertIn("M13.1 20.9l7.8-7.8", got["offline"])                     # Strich durch den Ring
        self.assertIsNone(run_node("console.log(JSON.stringify(ts.faviconHref('kaputt')));"))

    def test_titel(self):
        got = run_node("""console.log(JSON.stringify([
          ts.tabTitle("Übersicht · ntp-gui", { tone: "warn", count: 2 }),
          ts.tabTitle("Übersicht · ntp-gui", { tone: "good", count: 0 }),
          ts.tabTitle("Übersicht · ntp-gui", { tone: "offline", count: 3, offlineText: "Keine Verbindung" }),
          ts.tabTitle("Overview · ntp-gui", { tone: "offline", offlineText: "No connection" }),
          ts.tabTitle("X", { tone: "crit", count: NaN }),
          ts.tabTitle("X", { tone: "crit", count: -1 }),
          ts.tabTitle("X", { tone: "crit", count: 2.7 }),
        ]));""")
        self.assertEqual(got, ["(2) Übersicht · ntp-gui", "Übersicht · ntp-gui",
                               "⚠ Keine Verbindung · Übersicht · ntp-gui", "⚠ No connection · Overview · ntp-gui",
                               "X", "X", "(2) X"])

    def test_schalter_standard_an(self):
        got = run_node("console.log(JSON.stringify([ts.enabledFrom(undefined), ts.enabledFrom(null), ts.enabledFrom(true),"
                       " ts.enabledFrom(false), ts.enabledFrom('false'), ts.STORAGE_KEY]));")
        self.assertEqual(got, [True, True, True, False, True, "ntp-gui-tab-state"])


@skip_unless_tool(bool(shutil.which("node")), "node fehlt")
class SteuerungTest(unittest.TestCase):
    def test_zustaende_und_nur_bei_aenderung(self):
        got = run_node(HARNESS + """
const s = make();
s.base("Übersicht · ntp-gui");
s.ok("good", 0); s.ok("good", 0); s.ok("good", 0);
s.ok("warn", 2); s.ok("warn", 2);
s.ok("crit", 1);
s.ok("crit", 1);
console.log(JSON.stringify({ icons: log.icons.map(tone), titles: log.titles }));
""")
        self.assertEqual(got["icons"], ["STATIC", "good", "warn", "crit"])
        self.assertEqual(got["titles"], ["Übersicht · ntp-gui", "(2) Übersicht · ntp-gui", "(1) Übersicht · ntp-gui"])

    def test_kurzer_abbruch_aendert_nichts(self):
        got = run_node(HARNESS + """
const s = make();
s.base("Übersicht · ntp-gui");
s.ok("warn", 2);
const before = { icons: log.icons.length, titles: log.titles.length };
clock += 5000; s.fail();            // eine verlorene Abfrage
clock += 10000; s.ok("warn", 2);    // nächste klappt wieder
clock += 25000; s.fail();           // lange Pause, aber nur ein Fehlschlag seit der letzten Antwort
const mid = { icons: log.icons.length, titles: log.titles.length, tone: s.state.tone };
s.ok("warn", 2);
clock += 3000; s.fail(); clock += 3000; s.fail(); clock += 3000; s.fail();   // drei schnelle Fehlschläge < 10 s
const quick = s.state.tone;
console.log(JSON.stringify({ before, mid, quick, after: { icons: log.icons.length, titles: log.titles.length } }));
""")
        self.assertEqual(got["before"], {"icons": got["mid"]["icons"], "titles": got["mid"]["titles"]})
        self.assertEqual(got["mid"]["tone"], "warn")
        self.assertEqual(got["quick"], "warn")
        self.assertEqual(got["after"], got["before"])

    def test_offline_nach_entprellung_und_zurueck(self):
        got = run_node(HARNESS + """
const s = make();
s.base("Übersicht · ntp-gui");
s.ok("good", 0);
clock += 5000; s.fail();
const first = s.state.tone;
clock += 10000; s.fail();
const second = s.state;
clock += 20000; s.fail();
const icons = log.icons.length;
clock += 1000; s.ok("good", 0);
console.log(JSON.stringify({ first, second, repeat: icons, back: s.state, icons: log.icons.map(tone), titles: log.titles,
  limits: [ts.OFFLINE_AFTER_MS, ts.OFFLINE_AFTER_FAILURES] }));
""")
        self.assertEqual(got["limits"], [10000, 2])
        self.assertEqual(got["first"], "good")
        self.assertEqual(got["second"]["tone"], "offline")
        self.assertEqual(got["second"]["title"], "⚠ Keine Verbindung · Übersicht · ntp-gui")
        self.assertEqual(got["repeat"], 3)  # weitere Fehlschläge setzen das Symbol nicht erneut
        self.assertEqual(got["icons"], ["STATIC", "good", "offline", "good"])
        self.assertEqual(got["back"]["title"], "Übersicht · ntp-gui")

    def test_ohne_verbindung_ab_start(self):
        got = run_node(HARNESS + """
const s = make();
s.base("Übersicht · ntp-gui");
clock += 1000; s.fail();
clock += 12000; s.fail();
console.log(JSON.stringify(s.state));
""")
        self.assertEqual(got["tone"], "offline")
        self.assertTrue(got["title"].startswith("⚠ Keine Verbindung"))

    def test_schalter_aus_statisch(self):
        got = run_node(HARNESS + """
const s = make();
s.base("Übersicht · ntp-gui");
s.ok("crit", 3);
on = false; s.apply();
const off = s.state;
s.ok("warn", 2); s.base("Zeitquellen · ntp-gui");
clock += 5000; s.fail(); clock += 20000; s.fail();
const offline = s.state;
on = true; s.apply();
console.log(JSON.stringify({ off, offline, on: s.state, icons: log.icons.map(tone) }));
""")
        self.assertEqual(got["off"]["href"], "STATIC")
        self.assertEqual(got["off"]["title"], "Übersicht · ntp-gui")
        self.assertEqual(got["offline"]["href"], "STATIC")
        self.assertEqual(got["offline"]["title"], "Zeitquellen · ntp-gui")
        self.assertEqual(got["on"]["tone"], "offline")
        self.assertEqual(got["icons"], ["STATIC", "crit", "STATIC", "offline"])

    def test_uhr_ohne_zahl_und_ohne_titel(self):
        got = run_node(HARNESS + """
const titles = [];
const s = ts.createTabState({ staticHref: "STATIC", setIcon: (h) => log.icons.push(h), counter: false, now: () => clock });
s.base("Uhr · ntp-gui"); s.ok("crit", 5); s.offline();
const t = ts.createTabState({ setIcon: () => {}, setTitle: (x) => titles.push(x), counter: false });
t.base("Uhr"); t.ok("warn", 4);
console.log(JSON.stringify({ icons: log.icons.map(tone), titles }));
""")
        self.assertEqual(got["icons"], ["STATIC", "crit", "offline"])
        self.assertEqual(got["titles"], ["Uhr"])

    def test_geraeteuhr_sprung_verschiebt_frist_nicht(self):
        # Standarduhr ist performance.now: Date.now springt zurück bzw. vor, die monotone Uhr läuft gleichmäßig.
        got = run_node("""
let mono = 1000, wall = 1_800_000_000_000;
Object.defineProperty(globalThis, "performance", { value: { now: () => mono }, configurable: true });
Date.now = () => wall;
const run = (jump) => {
  const s = ts.createTabState({ setIcon: () => {} });
  s.ok("good", 0);
  wall += jump;
  const seen = [];
  for (let i = 0; i < 6; i += 1) { mono += 3000; wall += 3000; s.fail(); seen.push(s.state.tone); }
  return seen;
};
console.log(JSON.stringify({ back: run(-3600000), ahead: run(3600000),
  plain: ts.createTabState({ now: () => 7 }) && ts.monotonicNow() }));
""")
        # 3 s, 6 s, 9 s: noch gut; ab 12 s (≥ 10 s und ≥ 2 Fehlschläge) offline – unabhängig vom Sprung.
        want = ["good", "good", "good", "offline", "offline", "offline"]
        self.assertEqual(got["back"], want)
        self.assertEqual(got["ahead"], want)
        self.assertGreater(got["plain"], 0)

    def test_vergessen_zeigt_statisch_bis_zur_naechsten_antwort(self):
        got = run_node(HARNESS + """
const s = make();
s.base("Übersicht · ntp-gui");
s.ok("warn", 1);
on = false; s.apply(); s.forget();
on = true; s.apply();
const fresh = s.state;
clock += 5000; s.fail();
const oneFail = s.state.href;
s.ok("crit", 2);
console.log(JSON.stringify({ fresh, oneFail, crit: s.state, icons: log.icons.map(tone) }));
""")
        self.assertEqual(got["fresh"]["href"], "STATIC")
        self.assertEqual(got["fresh"]["title"], "Übersicht · ntp-gui")
        self.assertEqual(got["oneFail"], "STATIC")
        self.assertEqual(got["crit"]["title"], "(2) Übersicht · ntp-gui")
        self.assertEqual(got["icons"], ["STATIC", "warn", "STATIC", "crit"])


class EinbindungTest(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_app_setzt_titel_nur_ueber_tabstate(self):
        app = self.read("app/static/js/app.js")
        self.assertIn('from "./tabstate.js"', app)
        self.assertNotRegex(app, r"document\.title\s*=\s*`")
        self.assertIn("tabState.base(", app)
        self.assertIn("tabState.ok(header.tone, header.count)", app)
        self.assertIn("tabState.fail()", app)
        # Schalter in einem anderen Tab umgelegt: verborgener Tab fragt sofort ab bzw. hört auf.
        block = app[app.index("function tabStateChanged()"):]
        block = block[:block.index("\n}\n")]
        self.assertIn("if (tabStateOn()) refresh();", block)
        self.assertIn("else clearTimeout(state.timer);", block)
        self.assertIn('window.addEventListener(TAB_STATE_EVENT, tabStateChanged);', app)
        self.assertRegex(app, r'addEventListener\("storage",[^\n]*tabStateChanged\(\)')
        hidden = app[app.index("function scheduleHidden()"):]
        self.assertIn("else tabState.forget();", hidden[:hidden.index("\n}\n")])
        self.assertIn("link[rel~='icon']", app)

    def test_uhr_ohne_zaehler(self):
        clock = self.read("app/static/js/clock.js")
        self.assertIn('from "./tabstate.js"', clock)
        self.assertRegex(clock, r"createTabState\(\{[^}]*counter: false")
        block = clock[clock.index("const tabState = createTabState({"):]
        block = block[:block.index("});")]
        self.assertNotIn("setTitle", block)

    def test_einstellung_nur_im_browser(self):
        settings = self.read("app/static/js/pages/settings.js")
        self.assertIn('id: "f-ui-tabstate"', settings)
        self.assertIn("storageSet(TAB_STATE_KEY, input.checked)", settings)
        self.assertIn('section.key === "web" ? tabStateRow()', settings)
        self.assertIn('target: "row-ui-tabstate"', settings)
        # Kein Feld im Server-Schema: die Einstellung verlässt den Browser nicht.
        self.assertNotIn("tab_state", self.read("app/settings.py"))

    def test_sprachschluessel(self):
        for lang in ("de", "en"):
            data = json.loads(self.read(f"app/static/i18n/{lang}.json"))
            self.assertTrue(data["app"]["tab_offline"])
            for key in ("label", "on", "off", "note", "note_more"):
                self.assertTrue(data["settings"]["tabstate"][key], (lang, key))
        de = json.loads(self.read("app/static/i18n/de.json"))
        self.assertEqual(de["app"]["tab_offline"], "Keine Verbindung")
        self.assertEqual(de["settings"]["tabstate"]["label"], "Zustand im Browser-Tab")

    def test_csp_erlaubt_data_bilder(self):
        server = self.read("app/server.py")
        self.assertRegex(server, r"img-src 'self' data:")
        for page in ("index.html", "clock.html"):
            html = (STATIC / page).read_text(encoding="utf-8")
            self.assertRegex(html, r'<link rel="icon" href="data:image/svg\+xml,')


class ErfundenesChronycTest(unittest.TestCase):
    FAKE = ROOT / "tests" / "ui" / "fake_chronyc.py"

    def run_fake(self, state, *args):
        env = dict(os.environ)
        env.pop("NTPGUI_FAKE_CHRONYC_STATE", None)
        with tempfile.TemporaryDirectory() as tmp:
            if state is not None:
                path = Path(tmp) / "state"
                path.write_text(state, encoding="utf-8")
                env["NTPGUI_FAKE_CHRONYC_STATE"] = str(path)
            return subprocess.run([sys.executable, str(self.FAKE), "-c", *args], capture_output=True, text=True,
                                  env=env, timeout=30)

    def test_zustaende(self):
        default = self.run_fake(None, "sources")
        self.assertEqual(default.returncode, 0)
        self.assertIn("203.0.113.9", default.stdout)
        self.assertIn("203.0.113.9", self.run_fake("warn", "sources").stdout)
        self.assertIn("203.0.113.9", self.run_fake("unsinn", "sources").stdout)
        ok = self.run_fake("ok\n", "sources")
        self.assertEqual(ok.returncode, 0)
        self.assertNotIn("203.0.113.9", ok.stdout)
        self.assertIn("192.0.2.1", ok.stdout)
        crit = self.run_fake("crit", "tracking")
        self.assertNotEqual(crit.returncode, 0)
        self.assertEqual(crit.stdout, "")


if __name__ == "__main__":
    unittest.main()
