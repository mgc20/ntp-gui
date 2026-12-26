"""T2 GUI-Erneuerung, Teil „Seiten entschlacken“ (docs/konzept/version-1.6.md, T2 Punkt 5).

  * Quellenfarben fest je Quelle: Hash des Namens → Platz in der Palette, unabhängig von der
    Reihenfolge; GPS/PPS immer in derselben Signalfarbe; jede Farbe mit mindestens 3:1 Kontrast
    zum Diagrammhintergrund in beiden Themen.
  * Linien-Endbeschriftungen nur mit Kurznamen (Hostname ohne Domain, IP unverändert).
  * Clients: Spalten ohne einen einzigen Messwert fallen weg; auf dem Handy Karten statt Tabelle;
    Name direkt in der Liste (✎), schreibgeschützt ohne ✎.
  * Zeitquellen: „Grund“ nur, wenn er etwas anderes sagt als „Zustand“.
  * Eine Erklärzeile: splitExplain teilt lange Texte, ohne etwas zu verlieren.
  * F16: Der Phasentext der automatischen Kalibrierung steht nur einmal da.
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
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_frontend_states import DOM  # noqa: E402 – dieselbe DOM-Attrappe


def mod(path: str) -> str:
    return json.dumps((JS / path).resolve().as_uri())


def luminance(color: str) -> float:
    value = color.lstrip("#")
    channels = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class NodeTest(unittest.TestCase):
    def run_js(self, body: str, mobile: bool = False):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dom.mjs").write_text(DOM, encoding="utf-8")
            script = Path(tmp) / "run.mjs"
            prelude = 'import { text, withAttr, ctx } from "./dom.mjs";\n'
            prelude += "globalThis.getComputedStyle = () => ({ getPropertyValue: () => \"\" });\n"
            if mobile:
                prelude += "window.matchMedia = (q) => ({ matches: /max-width: 640px/.test(q) });\n"
            script.write_text(prelude + body, encoding="utf-8")
            env = {**os.environ, "TZ": "UTC"}
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])


class FarbenTest(NodeTest):
    def colors(self):
        return self.run_js(f"""
const ch = await import({mod("charts.js")});
const names = ["192.0.2.1", "198.51.100.7", "203.0.113.9", "uhr1.example.net", "time.example.org", "2001:db8::5"];
const out = {{ palette: ch.SERIES_PALETTE, signal: ch.SIGNAL_COLOR, bg: ch.CHART_BACKGROUND }};
const pick = (list, theme) => {{ const slots = ch.assignSlots(list);
  return Object.fromEntries(list.map((n) => [n, ch.colorFor(n, slots, theme).color])); }};
out.a = pick(names, "light");
out.b = pick([...names].reverse(), "light");
out.again = pick(names, "light");
out.alone = Object.fromEntries(names.map((n) => [n, ch.colorFor(n, null, "dark").color]));
out.gps = ["GPS", "gps", "PPS", "NMEA", "SHM0", "PHC0"].map((n) => [n, ch.colorFor(n, null, "light"), ch.colorFor(n, null, "dark")]);
out.distinct = new Set(names.map((n) => {{ const c = ch.colorFor(n, ch.assignSlots(names), "light"); return `${{c.color}}|${{c.dash}}`; }})).size;
out.hash = [ch.hashName("192.0.2.1"), ch.hashName("192.0.2.1"), ch.hashName("192.0.2.2")];
console.log(JSON.stringify(out));
""")

    def test_stabil_und_unabhaengig_von_der_reihenfolge(self):
        out = self.colors()
        self.assertEqual(out["a"], out["b"])
        self.assertEqual(out["a"], out["again"])
        self.assertEqual(out["hash"][0], out["hash"][1])
        self.assertNotEqual(out["hash"][0], out["hash"][2])
        # Innerhalb eines Diagramms unterscheidbar: Farbe und Strichelung zusammen sind eindeutig.
        self.assertEqual(out["distinct"], 6)
        # Ohne Menge (einzelne Quelle): trotzdem immer dieselbe Farbe aus der Palette.
        for color in out["alone"].values():
            self.assertIn(color, out["palette"]["dark"])

    def test_farbe_haengt_nicht_an_den_nachbarn(self):
        # ptbtime3.ptb.de und time.google.com landen per Hash auf demselben Platz. Die Farbe einer Quelle
        # darf trotzdem nicht davon abhängen, welche anderen Quellen im selben Diagramm stehen.
        out = self.run_js(f"""
const ch = await import({mod("charts.js")});
const pick = (name, list) => ch.colorFor(name, ch.assignSlots(list), "light");
const a = "ptbtime3.ptb.de", b = "time.google.com";
console.log(JSON.stringify({{ same: ch.hashName(a) % 8 === ch.hashName(b) % 8,
  alone: [pick(a, [a]), pick(b, [b])], both: [pick(a, [a, b]), pick(b, [a, b])],
  hash: [ch.colorFor(a, null, "light"), ch.colorFor(b, null, "light")],
  more: ["192.0.2.1", "192.0.2.2", "192.0.2.3", "uhr1.example.net"].map((n) =>
    ch.colorFor(n, ch.assignSlots(["192.0.2.1", "192.0.2.2", "192.0.2.3", "uhr1.example.net", a, b]), "dark").color),
  moreAlone: ["192.0.2.1", "192.0.2.2", "192.0.2.3", "uhr1.example.net"].map((n) => ch.colorFor(n, null, "dark").color) }}));
""")
        self.assertTrue(out["same"], "Testvoraussetzung: beide Namen auf demselben Platz")
        for i in range(2):
            self.assertEqual(out["alone"][i]["color"], out["both"][i]["color"])
            self.assertEqual(out["alone"][i]["color"], out["hash"][i]["color"])
        self.assertEqual(out["more"], out["moreAlone"])
        # Gleiche Farbe im selben Diagramm → eine der beiden gestrichelt.
        self.assertNotEqual(out["both"][0]["dash"], out["both"][1]["dash"])
        self.assertFalse(out["alone"][0]["dashed"])
        self.assertFalse(out["alone"][1]["dashed"])

    def test_gps_und_pps_in_fester_signalfarbe(self):
        out = self.colors()
        for name, light, dark in out["gps"]:
            with self.subTest(name=name):
                self.assertEqual(light["color"], out["signal"]["light"])
                self.assertEqual(dark["color"], out["signal"]["dark"])
                self.assertTrue(light["signal"])
        for theme in ("light", "dark"):
            self.assertNotIn(out["signal"][theme], out["palette"][theme])
        self.assertFalse(dict((n, l) for n, l, _ in out["gps"])["GPS"]["dashed"])
        self.assertTrue(dict((n, l) for n, l, _ in out["gps"])["PPS"]["dashed"])

    def test_kontrast_gegen_diagrammhintergrund(self):
        out = self.colors()
        css = (STATIC / "app.css").read_text(encoding="utf-8")
        for theme in ("light", "dark"):
            block = re.search(r':root\[data-theme="%s"\]\s*\{(.*?)\}' % theme, css, re.S).group(1)
            surface = re.search(r"--surface:\s*(#[0-9a-fA-F]{6})", block).group(1).lower()
            self.assertEqual(out["bg"][theme], surface, f"{theme}: CHART_BACKGROUND passt nicht zu --surface")
            for color in [*out["palette"][theme], out["signal"][theme]]:
                with self.subTest(theme=theme, color=color):
                    self.assertGreaterEqual(contrast(color, surface), 3.0)


class KurznamenTest(NodeTest):
    def test_kurznamen(self):
        out = self.run_js(f"""
const ch = await import({mod("charts.js")});
const one = ["uhr1.example.net", "time.example.org", "ntp1.example.com.", "192.0.2.1", "2001:db8::5",
  "GPS", "Abstand der Anfragen und mehr", "rechner"].map((n) => [n, ch.shortName(n)]);
const many = Object.fromEntries(ch.shortNames(["a.example.net", "a.example.org", "198.51.100.7"]));
console.log(JSON.stringify({{ one: Object.fromEntries(one), many }}));
""")
        one = out["one"]
        self.assertEqual(one["uhr1.example.net"], "uhr1")
        self.assertEqual(one["time.example.org"], "example")
        self.assertEqual(one["ntp1.example.com."], "example")
        self.assertEqual(one["192.0.2.1"], "192.0.2.1")
        self.assertEqual(one["2001:db8::5"], "2001:db8::5")
        self.assertEqual(one["GPS"], "GPS")
        self.assertEqual(one["rechner"], "rechner")
        self.assertLessEqual(len(one["Abstand der Anfragen und mehr"]), 14)
        self.assertTrue(one["Abstand der Anfragen und mehr"].endswith("…"))
        many = out["many"]
        self.assertNotEqual(many["a.example.net"], many["a.example.org"])
        self.assertEqual(many["198.51.100.7"], "198.51.100.7")

    def test_kurznamen_bleiben_eindeutig(self):
        groups = [
            ["abcdefghijklmnopqrstuvwxyz-1.example.org", "abcdefghijklmnopqrstuvwxyz-2.example.org"],
            ["abcdefghijklmnopqrstuvwxyz.eins.example.org", "abcdefghijklmnopqrstuvwxyz.zwei.example.org",
             "abcdefghijklmnopqrstuvwxyz.drei.example.org"],
            ["sehr-lange-gleiche-bezeichnung-a", "sehr-lange-gleiche-bezeichnung-b"],
            ["x1.a.org", "y1.a.org"],
        ]
        out = self.run_js(f"""
const ch = await import({mod("charts.js")});
console.log(JSON.stringify({json.dumps(groups)}.map((g) => Object.fromEntries(ch.shortNames(g)))));
""")
        for group, short in zip(groups, out):
            with self.subTest(group=group):
                values = [short[n] for n in group]
                self.assertEqual(len(set(values)), len(values), values)
                for v in values:
                    self.assertLessEqual(len(v), 22)
        self.assertTrue(out[0][groups[0][0]].endswith("-1"), out[0])
        self.assertEqual(out[3], {"x1.a.org": "x1", "y1.a.org": "y1"})


class KurzeWegeTest(NodeTest):
    """Sprung zu einem Feld, von der Quelle zu ihrem Eintrag, Vorgaben eines neuen Kanals."""

    def run_js(self, body: str, mobile: bool = False):
        de = (STATIC / "i18n" / "de.json").read_text(encoding="utf-8")
        return super().run_js(f'(await import({mod("i18n.js")}))._setCatalogs({{ de: {de}, en: {{}} }}, "de");\n{body}', mobile)

    def test_nur_bekannte_felder_und_eindeutige_eintraege(self):
        out = self.run_js(f"""
const s = await import({mod("pages/settings.js")});
const q = await import({mod("pages/sources.js")});
const index = s.searchIndex([{{ key: "ntp_sources", label: "Zeitquellen", section: "ntp", advanced: false }}], {{}});
const field = (query) => s.fieldFromQuery(query, index)?.key ?? null;
const items = [{{ type: "server", host: "192.0.2.1" }}, {{ type: "server", host: "NTP.example.org" }}, {{ type: "pool", host: "pool.example.org" }},
  {{ type: "server", host: "203.0.113.9" }}, {{ type: "server", host: "203.0.113.9" }}, {{ type: "server", host: "2001:db8::1" }}];
const at = (host) => s.sourceIndex(items, host);
const members = [{{ mode: "^", name: "192.0.2.21", hostname: "pool.example.org" }}, {{ mode: "^", name: "192.0.2.22", hostname: "pool.example.org" }}];
console.log(JSON.stringify({{
  fields: [field("s=quellen&f=ntp_sources"), field("f=gibtsnicht"), field("f=__proto__"), field("f=%22%5D%3Cimg%20src%3Dx%3E"), field("s=quellen"), field("")],
  rows: [at("192.0.2.1"), at("ntp.example.org"), at("pool.example.org"), at("203.0.113.9"), at("2001:db8::1"), at('"]<b>'), at("")],
  net: q.sourceSettings({{ mode: "^", name: "192.0.2.1", hostname: "a&f=b" }}),
  pool: q.sourceSettings(members[0], members).note,
  clocks: ["GPS", "PPS", "PHC0"].map((name) => q.sourceSettings({{ mode: "#", name }}).href),
}}));
""")
        self.assertEqual(out["fields"], ["ntp_sources", None, None, None, None, None])
        self.assertEqual(out["rows"], [0, 1, -1, -1, 5, -1, -1])
        self.assertEqual(out["net"]["href"], "#/system/einstellungen?s=quellen&f=ntp_sources&q=a%26f%3Db")
        self.assertIsNone(out["net"]["note"])
        self.assertEqual(out["pool"], "Kommt aus einem Pool-Eintrag oder einem Servernamen.")
        self.assertEqual(out["clocks"], ["#/system/einstellungen?s=gps"] * 2 + ["#/system/einstellungen?s=ptp"])

    def test_neuer_kanal_vorgaben_und_thema(self):
        out = self.run_js(f"""
const n = await import({mod("pages/notify.js")});
const cfg = {{ defaults: {{ min_level: "warn", debounce_min: 15, rate_per_hour: 30 }}, kinds: [], channels: [{{ name: "Handy (ntfy)" }}, {{ name: "Handy (ntfy) 2" }}] }};
const base = n.blankDraft(cfg);
const topics = Array.from({{ length: 50 }}, () => n.randomTopic());
console.log(JSON.stringify({{ name: base.name, mail: n.blankDraft(cfg, "email").name, sum: n.moreSummary(base, cfg), same: n.differsFromDefaults(base, cfg),
  other: [{{ kinds: ["gps"] }}, {{ debounce_min: 0 }}, {{ rate_per_hour: 5 }}, {{ resolved: false }}, {{ enabled: false }}].map((x) => n.differsFromDefaults({{ ...base, ...x }}, cfg)),
  off: n.moreSummary({{ ...base, debounce_min: 0, resolved: false, enabled: false }}, cfg),
  topics: topics.every((x) => /^[a-km-np-z2-9]{{18}}$/.test(x)), unique: new Set(topics).size }}));
""")
        self.assertEqual((out["name"], out["mail"]), ("Handy (ntfy) 3", "E-Mail"))
        self.assertEqual(out["sum"], "Handy (ntfy) 3, alle Arten, höchstens 30 je Stunde, Pause 15 min")
        self.assertEqual(out["off"], "Handy (ntfy) 3, alle Arten, höchstens 30 je Stunde, ohne Pause, ohne „Behoben“, ausgeschaltet")
        self.assertEqual((out["same"], out["other"]), (False, [True] * 5))
        self.assertEqual((out["topics"], out["unique"]), (True, 50))   # 18 Zeichen aus 32 = 90 Bit


def devices_answer(clients=(), offsets=None, names=None, now=1783000000):
    """Antwort von GET /api/clients/devices aus der Client-Liste von chronyd und der passiven Messung."""
    clients, offsets, names = {c["address"]: c for c in clients}, offsets or {}, names or {}
    rows = []
    for address in dict.fromkeys([*clients, *offsets]):
        entry, chrony = offsets.get(address), clients.get(address)
        last = now - chrony["ntp_last_rx"] if chrony else entry.get("last_seen")
        rows.append({"id": f"ip:{address}", "rev": now, "name": names.get(address), "main": address, "addresses": [address],
                     "group": None, "mute": False, "auto": False, "first_seen": None, "last_seen": last, "new": False, "chatty": False,
                     "entry": entry, "chrony": chrony, "alarms": [], "check": None, "suggestion": None})
    return {"now": now, "running": True, "reason": None, "learning": False, "groups": [], "devices": rows,
            "checks": {"enabled": False, "server_ip": None, "count": 0, "max": 64, "error": None}}


class ClientsTest(NodeTest):
    STATUS = {"system": {"time": 1783000000}, "serverstats": {},
              "clients": [{"address": "192.0.2.10", "ntp_packets": 50, "ntp_dropped": 0, "ntp_interval": 6, "ntp_last_rx": 3},
                          {"address": "192.0.2.11", "ntp_packets": 9, "ntp_dropped": 0, "ntp_interval": 6, "ntp_last_rx": 8}]}

    OFFSETS = {"192.0.2.10": {"measurable": True, "ewma": 0.0012, "min": 0.001, "max": 0.0014, "count": 12, "state": "ok"},
               "192.0.2.12": {"measurable": False, "state": "verschleiert", "requests": 4, "last_seen": 1783000000}}

    def render(self, mobile=False, readonly=False, scores=None, offsets=None, every=True):
        data = {"clientdevices": devices_answer(self.STATUS["clients"], offsets, {"192.0.2.10": "NAS im Keller"}),
                "clientquality": {"scores": scores or {}, "worst": [], "rated": 0}}
        return self.run_js(f"""
const clients = await import({mod("pages/clients.js")});
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {(JS.parent / "i18n" / "de.json").read_text(encoding="utf-8")}, en: {{}} }}, "de");
const D = {json.dumps(data)};
const status = {json.dumps(self.STATUS)};
const nodes = clients.render(ctx({{ status, readonly: {json.dumps(readonly)}, uiState: {{ clientAll: {json.dumps(every)} }},
  data: (k) => D[k] }}));
const heads = withAttr(nodes, "class", "num").filter((n) => n.tagName === "TH").map((n) => n.textContent.trim());
const allTh = [];
let nested = 0;
const walk = (n, inCell) => {{ if (!n) return; if (n.tagName === "TH") allTh.push(n.textContent.trim());
  if (inCell && (n.tagName === "TD" || n.tagName === "TH")) nested += 1;
  for (const c of n.childNodes || []) walk(c, inCell || ["TD", "TH", "DD", "DT"].includes(n.tagName)); }};
[].concat(nodes).forEach((n) => walk(n, false));
const list = withAttr(nodes, "class", "card").find((n) => /client-list/.test(n.attrs.class)) || null;
const infos = list ? withAttr(list, "class", "info").filter((n) => n.attrs.class === "info").map((n) => n.attrs["aria-label"]) : [];
console.log(JSON.stringify({{ th: allTh, nested, infos, cards: withAttr(nodes, "class", "client-card").filter((n) => n.tagName === "LI").length,
  tables: withAttr(nodes, "class", "clients-table").length, edit: withAttr(nodes, "class", "name-edit").length,
  text: text(nodes) }}));
""", mobile=mobile)

    def test_spalten_ohne_messwert_fallen_weg(self):
        out = self.render()
        heads = " ".join(out["th"])
        for kept in ("Anfragen", "Verworfen", "Intervall", "Zuletzt"):
            self.assertIn(kept, heads)
        # Keine eigene Messung, keine Uhrgüte → diese Spalten haben keinen Wert und fehlen.
        for gone in ("Uhr geht falsch um", "messbar", "Güte"):
            self.assertNotIn(gone, heads)
        out = self.render(scores={"192.0.2.10": {"score": 80, "tone": "good"}})
        self.assertIn("Güte", " ".join(out["th"]))

    def test_kurze_ansicht_zeigt_zustand_abweichung_zuletzt(self):
        heads = " ".join(self.render(offsets=self.OFFSETS, every=False)["th"])
        for kept in ("Zustand", "Uhr geht falsch um", "Zuletzt"):
            self.assertIn(kept, heads)
        for gone in ("Verworfen", "Intervall", "Güte"):
            self.assertNotIn(gone, heads)

    def test_visible_columns_rein(self):
        out = self.run_js(f"""
const list = await import({mod("pages/clientlist.js")});
const row = (chrony) => ({{ device: {{ main: "192.0.2.10", entry: null, check: null, chrony }}, state: "unknown", offset: null, age: null }});
console.log(JSON.stringify(list.visibleColumns(list.clientColumns(), [row({{ ntp_packets: 3, ntp_interval: 127 }}), row(null)]).map((c) => c.key)));
""")
        self.assertEqual(out, ["status", "packets"])   # 127 heißt bei chrony „Abstand unbekannt“

    def test_handy_karten_statt_tabelle(self):
        out = self.render(mobile=True)
        self.assertEqual(out["cards"], 2)
        self.assertEqual(out["tables"], 0)
        desk = self.render(mobile=False)
        self.assertEqual(desk["cards"], 0)
        self.assertEqual(desk["tables"], 1)

    def test_messwert_spalten_ohne_verschachtelte_zellen(self):
        for mobile in (False, True):
            with self.subTest(mobile=mobile):
                out = self.render(mobile=mobile, offsets=self.OFFSETS)
                self.assertIn("+1,2 ms", out["text"])
                self.assertIn("messbar", out["text"])
                self.assertEqual(out["nested"], 0)

    def test_karten_haben_dieselben_erklaerungen_wie_die_tabelle(self):
        desk = self.render(offsets=self.OFFSETS)
        phone = self.render(mobile=True, offsets=self.OFFSETS)
        self.assertGreater(len(desk["infos"]), 5)
        self.assertEqual(sorted(phone["infos"]), sorted(desk["infos"]))
        # 192.0.2.12 kennt nur die eigene Messung → „*“; die Erklärung dazu steht auf dem Handy sichtbar da.
        self.assertIn("4*", phone["text"])
        self.assertIn("* von ntp-gui gemessen", phone["text"])
        self.assertNotIn("* von ntp-gui gemessen", self.render(mobile=True)["text"])

    def test_name_bearbeiten_nur_mit_schreibrecht(self):
        self.assertEqual(self.render()["edit"], 2)
        self.assertIn("NAS im Keller", self.render()["text"])
        self.assertEqual(self.render(readonly=True)["edit"], 0)


class GrundTest(NodeTest):
    def table_heads(self, sources):
        return self.run_js(f"""
const src = await import({mod("pages/sources.js")});
const status = {{ system: {{ time: 1783000000 }}, sources: {json.dumps(sources)} }};
const nodes = src.render(ctx({{ status }}));
const th = [];
const walk = (n) => {{ if (!n) return; if (n.tagName === "TH") th.push(n.textContent.trim()); for (const c of n.childNodes || []) walk(c); }};
[].concat(nodes).forEach(walk);
console.log(JSON.stringify({{ th, differs: {json.dumps(sources)}.map((s) => src.reasonDiffers(s)) }}));
""")

    def test_grund_nur_wenn_anders_als_zustand(self):
        same = [{"name": "192.0.2.1", "state": "*", "select_state": "best", "mode": "^"},
                {"name": "198.51.100.7", "state": "+", "select_state": "combined", "mode": "^"}]
        out = self.table_heads(same)
        self.assertEqual(out["differs"], [False, False])
        self.assertFalse([h for h in out["th"] if h.startswith("Grund")])
        other = same + [{"name": "203.0.113.9", "state": "-", "select_state": "large_distance", "mode": "^"}]
        out = self.table_heads(other)
        self.assertEqual(out["differs"], [False, False, True])
        self.assertTrue([h for h in out["th"] if h.startswith("Grund")])


class EhrlicherZustandTest(NodeTest):
    """1.13: Eine Quelle ohne Messung (Reach 0, „?“/„x“ ohne Messreihe) zeigt „–“ statt „0 s“/„± 0 s“;
    Verlaufspunkte ohne Messung fallen aus dem Diagramm „Offset je Quelle“."""

    SOURCES = [
        {"name": "192.0.2.1", "state": "*", "mode": "^", "reach": 255, "offset": 0.00012, "error": 0.0001,
         "std_dev": 0.00005, "samples": 10, "last_rx": 20},
        {"name": "203.0.113.9", "state": "?", "mode": "^", "reach": 0, "offset": 0.0, "error": 0.0,
         "std_dev": None, "samples": None, "last_rx": 0, "interval_low": 0.0, "interval_high": 0.0},
        {"name": "198.51.100.7", "state": "x", "mode": "^", "reach": 255, "offset": 0.0, "error": 0.0,
         "samples": None, "last_rx": 0},
    ]

    def render_sources(self):
        history = [{"t": 1783000000 + 10 * i, "sources": {
            "192.0.2.1": {"o": 0.0001, "s": "*", "k": "^"},
            "203.0.113.9": {"o": 0.0002, "s": "+", "k": "^"} if i < 5 else {"o": 0.0, "s": "?", "k": "^"},
        }} for i in range(10)]
        return self.run_js(f"""
const src = await import({mod("pages/sources.js")});
const status = {{ system: {{ time: 1783000100 }}, sources: {json.dumps(self.SOURCES)} }};
const c = ctx({{ status, history: {json.dumps(history)} }});
c.uiState.expandedSources = new Set(["203.0.113.9"]);
const nodes = src.render(c);
const cells = {{}};
const rows = [];
const walk = (n) => {{ if (!n) return;
  if (n.tagName === "TR" && n.attrs["data-source"]) rows.push(n);
  for (const ch of n.childNodes || []) walk(ch); }};
[].concat(nodes).forEach(walk);
for (const row of rows) {{
  const tds = row.childNodes.filter((x) => x.tagName === "TD");
  cells[row.attrs["data-source"]] = {{ offset: tds.find((x) => x.attrs["data-col"] === "offset").textContent,
    uncertainty: tds.find((x) => x.attrs["data-col"] === "uncertainty").textContent }};
}}
const detail = text(nodes);
console.log(JSON.stringify({{ cells,
  measured: {json.dumps(self.SOURCES)}.map((s) => src.hasMeasurement(s)),
  history: [src.historyOffset({{ o: 0.0, s: "?" }}), src.historyOffset({{ o: 0.0, s: "x" }}), src.historyOffset({{ o: 0.001, s: "x" }}),
    src.historyOffset({{ o: 0.0, s: "*" }}), src.historyOffset(null),
    src.historyOffset({{ o: 0.002, s: "?" }}), src.historyOffset({{ o: 0.002, s: "?", n: 1 }}),
    src.historyOffset({{ o: null, s: "*" }})],
  detail }}));
""")

    def test_unerreichbare_quelle_zeigt_strich(self):
        out = self.render_sources()
        self.assertEqual(out["measured"], [True, False, False])
        self.assertEqual(out["cells"]["203.0.113.9"], {"offset": "–", "uncertainty": "–"})
        self.assertEqual(out["cells"]["198.51.100.7"], {"offset": "–", "uncertainty": "–"})
        self.assertNotEqual(out["cells"]["192.0.2.1"]["offset"], "–")
        self.assertTrue(out["cells"]["192.0.2.1"]["uncertainty"].startswith("± "))
        # Detailzeile der unerreichbaren Quelle: kein „0 s … 0 s“ und kein „vor 0 s“.
        self.assertNotIn("0 s … 0 s", out["detail"])
        self.assertNotIn("vor 0 s", out["detail"])

    def test_verlaufspunkte_ohne_messung_fallen_weg(self):
        out = self.render_sources()
        self.assertEqual(out["history"], [None, None, 0.001, 0.0, None, 0.002, None, None])

    def render_gps(self, source):
        return self.run_js(f"""
const gps = await import({mod("pages/gps.js")});
const status = {{ system: {{ time: 1783000100 }}, config: {{ gps_refid: "GPS", gps_select: "auto" }},
  gps: {{ enabled: true, running: true, has_fix: true, mode_label: "3D", satellites_used: 8, satellites_seen: 12 }},
  sources: [{json.dumps(source)}] }};
const nodes = gps.render(ctx({{ status, history: [] }}));
const all = text(nodes);
const after = (label) => {{ const m = all.match(new RegExp(label + "i([^A-ZÄÖÜ]*)")); return m ? m[1] : null; }};
console.log(JSON.stringify({{ all, offset: after("Offset der letzten Messung"), jitter: after("Jitter") }}));
""")

    def test_gps_ohne_messung_wie_zeitquellen(self):
        none = {"name": "GPS", "state": "?", "mode": "#", "reach": 0, "offset": 0.0, "error": 0.0,
                "std_dev": 0.0, "samples": 0, "last_rx": 0}
        out = self.render_gps(none)
        self.assertIn("keine Daten", out["all"])
        self.assertIn("Offset –", out["all"])                 # Kachel „In chrony“
        self.assertNotRegex(out["all"], r"Offset [+−-]?0 ns")
        self.assertEqual(out["offset"], "–", out)
        self.assertEqual(out["jitter"], "–", out)
        live = dict(none, state="*", reach=255, samples=8, offset=2.5e-7, std_dev=1e-7)
        out = self.render_gps(live)
        self.assertNotIn("Offset –", out["all"])
        self.assertNotEqual(out["offset"], "–", out)
        self.assertNotEqual(out["jitter"], "–", out)

    def test_legende_offset_je_quelle_nennt_fehlende_messung(self):
        source = (JS / "pages" / "sources.js").read_text(encoding="utf-8")
        self.assertIn('emptyLabel: tr("pages.sources.no_measurement")', source)
        for lang in ("de", "en"):
            catalog = json.loads((STATIC / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertTrue(catalog["pages"]["sources"]["no_measurement"])

    def test_diagramm_luecke_je_serie(self):
        charts = (JS / "charts.js").read_text(encoding="utf-8")
        self.assertIn("const own = findGaps(", charts)
        self.assertIn("inGap(own, prev[0], p[0])", charts)
        self.assertIn('"data-series": series.id', charts)


class HoldoverGrundTest(NodeTest):
    """1.13: Der Text der Holdover-Vorprüfung richtet sich nach der Fehlerklasse; „chronyd antwortet nicht“
    nur, wenn auch der globale Zustand chronyd als nicht erreichbar führt."""

    def test_text_je_klasse(self):
        de = json.loads((STATIC / "i18n" / "de.json").read_text(encoding="utf-8"))
        out = self.run_js(f"""
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(de)} }});
const cq = await import({mod("pages/clockquality.js")});
const up = {{ chrony_running: true }};
const down = {{ chrony_running: false }};
const res = {{}};
for (const cause of ["timeout", "unsupported", "unreachable", "no_sources", "empty_select", "failed"]) {{
  const check = {{ ok: false, cause, reason: "x", sources: 4 }};
  res[cause] = {{ up: cq.holdoverReason(check, up), upCause: cq.holdoverCause(check, up), down: cq.holdoverReason(check, down) }};
}}
res.legacy = cq.holdoverCause({{ ok: false, reason: "chronyd antwortet nicht." }}, up);
res.ok = cq.holdoverCause({{ ok: true }}, up);
console.log(JSON.stringify(res));
""")
        for cause in ("timeout", "unsupported", "no_sources", "empty_select", "failed"):
            with self.subTest(cause=cause):
                self.assertEqual(out[cause]["upCause"], cause)
                self.assertNotIn("antwortet nicht", out[cause]["up"])
                self.assertIn("antwortet nicht", out[cause]["down"])
        self.assertEqual(out["unreachable"]["upCause"], "failed")      # globaler Zustand: chronyd läuft
        self.assertNotIn("antwortet nicht", out["unreachable"]["up"])
        self.assertIn("nicht rechtzeitig", out["timeout"]["up"])
        self.assertIn("4.3", out["unsupported"]["up"])
        self.assertIn("4", out["empty_select"]["up"])
        self.assertNotIn("keine Zeitquellen", out["empty_select"]["up"])
        self.assertEqual(out["legacy"], "failed")
        self.assertIsNone(out["ok"])


class ErklaerzeileTest(NodeTest):
    def test_split_verliert_nichts(self):
        texts = [
            "Kurz und gut.",
            "Für Geräte, die den Zeitserver aus DHCP ignorieren und fest eingebaute Namen fragen. Wähle dein System – "
            "die Anleitung ist mit der Adresse dieses Servers ausgefüllt, sobald sie bekannt ist.",
            "Die FRITZ!Box verteilt Option 42 nicht frei, z. B. dort Geräte direkt einstellen oder einen anderen "
            "DHCP-Server nutzen. Für Geräte mit fest eingebautem Server hilft **Zeitserver erzwingen** weiter unten.",
        ]
        out = self.run_js(f"""
const ui = await import({mod("ui.js")});
console.log(JSON.stringify({json.dumps(texts)}.map((t) => ui.splitExplain(t))));
""")
        self.assertEqual(out[0], {"first": "Kurz und gut.", "rest": ""})
        for original, part in zip(texts[1:], out[1:]):
            self.assertLessEqual(len(part["first"]), 140)
            self.assertTrue(part["rest"])
            self.assertEqual(re.sub(r"\W", "", (part["first"] + part["rest"]).lower()), re.sub(r"\W", "", original.lower()))
        self.assertNotRegex(out[2]["first"], r"z\.$")
        self.assertEqual(out[2]["first"].count("**") % 2, 0)

    def test_karte_mit_langem_untertitel(self):
        out = self.run_js(f"""
const ui = await import({mod("ui.js")});
const long = "Erster Satz der Erklärung bleibt sichtbar. " + "Der Rest wandert ins ⓘ und bleibt dort vollständig lesbar. ".repeat(4);
const node = ui.card("Titel", {{ help: "ntp", sub: long }});
console.log(JSON.stringify({{ text: text(node), info: withAttr(node, "class", "info").filter((n) => n.attrs.class === "info").length }}));
""")
        self.assertIn("Erster Satz der Erklärung bleibt sichtbar.", out["text"])
        self.assertLessEqual(out["text"].count("Der Rest wandert"), 1)
        self.assertLess(len(out["text"]), 160)
        self.assertEqual(out["info"], 1)

    def test_kartenuntertitel_enden_mit_ganzem_satz(self):
        # Sichtbar bleibt bei jedem Karten-Untertitel ein ganzer Satz, kein am Gedankenstrich
        # abgeschnittener Halbsatz („… Fällt dieser Server ganz aus …“).
        subs = {}

        def walk(node, path):
            for key, value in node.items():
                here = f"{path}.{key}" if path else key
                if isinstance(value, dict):
                    walk(value, here)
                elif key == "sub" and isinstance(value, str):
                    subs[f"{lang}:{here}"] = value

        for lang in ("de", "en"):
            walk(json.loads((STATIC / "i18n" / f"{lang}.json").read_text(encoding="utf-8")), "")
        self.assertIn("de:pages.heartbeat.sub", subs)
        out = self.run_js(f"""
const ui = await import({mod("ui.js")});
const subs = {json.dumps(subs, ensure_ascii=False)};
console.log(JSON.stringify(Object.fromEntries(Object.entries(subs).map(([k, t]) => [k, ui.splitExplain(t).first]))));
""")
        cut = {k: v for k, v in out.items() if v.endswith(" …")}
        self.assertEqual(cut, {})
        self.assertTrue(out["de:pages.heartbeat.sub"].endswith("So erfährst du auch von einem Stromausfall."))
        self.assertTrue(out["en:pages.heartbeat.sub"].endswith("This way you also learn about a power failure."))


class KalibrierungF16Test(NodeTest):
    def test_phasentext_nur_einmal(self):
        phase = "Misst die Abweichung GPS ↔ Netz seit 08.11. 10:00 – ein Vorschlag frühestens am 08.11. 16:00."
        auto = {"plan": phase + " So arbeitet sie: messen → korrigieren.",
                "phase": {"label": "misst", "text": phase}, "decision": {"reason": phase}}
        held = {"plan": "Gesperrt wegen GNSS-Störung – hier entscheidest du.", "phase": {"label": "gesperrt", "text": "x"},
                "decision": {"reason": "Störung", "guard_hold": True}}
        out = self.run_js(f"""
const gps = await import({mod("pages/gps.js")});
console.log(JSON.stringify([gps.autocalTexts({json.dumps(auto)}), gps.autocalTexts({json.dumps(held)}),
  gps.autocalTexts({{ plan: null, phase: {{ text: "A" }}, decision: {{ reason: "A" }} }})]));
""")
        self.assertIsNone(out[0]["phaseText"])
        self.assertIsNone(out[0]["reason"])
        self.assertTrue(out[0]["plan"].startswith("Misst"))
        self.assertTrue(out[1]["held"])
        self.assertFalse(out[1]["holdCallout"])
        self.assertEqual(out[2]["phaseText"], "A")
        self.assertIsNone(out[2]["reason"])


class QuelltextTest(unittest.TestCase):
    def test_keine_inline_styles_in_neuen_bausteinen(self):
        for path in (JS / "pages" / "clients.js", JS / "charts.js", JS / "ui.js"):
            source = path.read_text(encoding="utf-8")
            with self.subTest(file=path.name):
                self.assertNotRegex(source, r"setAttribute\(\s*[\"']style[\"']")
                self.assertNotIn("innerHTML", source)

    def test_diagnose_nutzt_range_picker_und_ptp_chart_card(self):
        self.assertIn("rangePicker(", (JS / "pages" / "diagnose.js").read_text(encoding="utf-8"))
        self.assertIn("chartCard(", (JS / "pages" / "ptp.js").read_text(encoding="utf-8"))
        self.assertIn("chartCard(", (JS / "pages" / "clientdetail.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
