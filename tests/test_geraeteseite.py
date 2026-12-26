"""Geräteseite (1.18): drei Bereiche mit eigener Adresse, Zustand je Gerät, „Auffällige zuerst“, Bild mit echten Anfragen."""

import json
import os
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import clientinfo  # noqa: E402
import test_seiten  # noqa: E402 – Grundgerüst ohne eigene Tests

JS = test_seiten.JS
mod = test_seiten.mod


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class GeraeteseiteTest(test_seiten.NodeTest):
    def page(self, body: str):
        de = json.loads((JS.parent / "i18n" / "de.json").read_text(encoding="utf-8"))
        return self.run_js(f"""
const clients = await import({mod("pages/clients.js")});
const st = await import({mod("pages/clientstate.js")});
const radar = await import({mod("pages/clientradar.js")});
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(de)}, en: {{}} }}, "de");
{body}
""")

    def test_zustand(self):
        out = self.page("""
const s = (entry, client, age, chatty) => st.deviceState({ entry, client, age, chatty });
const m = (ewma, extra = {}) => ({ measurable: true, ewma, requests: 9, interval: 64, state: "ok", ...extra });
console.log(JSON.stringify({ ok: s(m(0.0003), null, 10), off: s(m(-0.02), null, 10), wrong: s(m(2.4), null, 10),
  day: s(m(0.001, { state: "falsche Uhr" }), null, 10), chatty: s(m(0.0003), null, 3, true),
  quiet: s(m(2.4), null, 193), still: s(m(2.4), null, 191), old: s({ requests: 5 }, null, 90000),
  once: s({ requests: 1 }, null, 90000), chrony: s(undefined, { ntp_packets: 50, ntp_interval: 6 }, 3),
  chronyQuiet: s(undefined, { ntp_packets: 50, ntp_interval: 6 }, 400), noInterval: s(undefined, { ntp_packets: 50, ntp_interval: 127 }, 400),
  noAge: s(undefined, { ntp_packets: 50 }, null) }));
""")
        self.assertEqual(out, {"ok": "ok", "off": "off", "wrong": "wrong", "day": "wrong", "chatty": "chatty",
                               "quiet": "silent", "still": "wrong", "old": "silent", "once": "unknown",
                               "chrony": "unknown", "chronyQuiet": "silent", "noInterval": "unknown", "noAge": "unknown"})

    def test_verstummt_wie_im_server(self):
        source = (JS / "pages" / "clientstate.js").read_text(encoding="utf-8")
        for name in ("SILENT_FACTOR", "SILENT_MAX", "SILENT_MIN"):
            self.assertIn(f"const {name} = {int(getattr(clientinfo, name))};", source)

    def test_auffaellige_zuerst(self):
        out = self.page("""
const d = (id, state, offset, age) => ({ id, name: id, state, offset, age });
console.log(JSON.stringify([d("ok-alt", "ok", 0, 5), d("ok-neu", "ok", 0, 90), d("still", "silent", null, 999), d("etwas", "off", 0.02, 1),
  d("falsch", "wrong", 2, 50), d("ganz-falsch", "wrong", -90, 60)].sort(st.byNotice).map((x) => x.id)));
""")
        self.assertEqual(out, ["ganz-falsch", "falsch", "still", "etwas", "ok-alt", "ok-neu"])   # sonst nach Name, nicht nach „zuletzt“

    def test_bild_nur_echte_anfragen_und_feste_plaetze(self):
        out = self.page("""
const asked = new Map();
const dev = (a, b) => [{ address: "a", age: a }, { address: "b", age: b }, { address: "c", age: null }];
const first = radar.newRequests(asked, dev(10, 20), 1000);
const same = radar.newRequests(asked, dev(15, 25), 1005);
const next = radar.newRequests(asked, dev(2, 31), 1010);
const at = radar.layout([{ address: "b", offset: 1 }, { address: "a", offset: null }]);
const again = radar.layout([{ address: "a", offset: null }, { address: "b", offset: 1 }]);
console.log(JSON.stringify({ first, same, next, order: at.map((d) => d.address), stable: at[0].angle === again[0].angle,
  r: [0, 0.0001, -0.001, 1, 10, 9999, null].map((v) => Math.round(radar.radius(v) * 1000)) }));
""")
        self.assertEqual((out["first"], out["same"], out["next"]), ([], [], ["a"]))
        self.assertEqual(out["order"], ["a", "b"])
        self.assertTrue(out["stable"])
        r = out["r"]
        self.assertEqual(r[0], r[1])
        self.assertTrue(r[1] < r[2] < r[3] < r[4] == r[5] < r[6], r)

    def test_schilder_und_skala_haben_platz(self):
        out = self.page("""
const many = radar.layout(Array.from({ length: 200 }, (_, i) => ({ address: `192.0.2.${i}`, offset: 0.001 })));
const hits = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
const p = [300, 200], dot = [290, 190, 310, 210], right = [310, 190, 400, 210];
const free = radar.labelPlace(p, 60, 420, 420, [dot]), left = radar.labelPlace(p, 60, 420, 420, [dot, right]);
console.log(JSON.stringify({ top: Math.min(...many.map((d) => Math.abs(Math.atan2(Math.sin(d.angle + Math.PI / 2), Math.cos(d.angle + Math.PI / 2))))),
  free: free[0] > 300, foreign: radar.labelPlace(p, 60, 420, 420, [dot], [[free[2] + 2, p[1]]])[0] < 300, clash: hits(free, dot) || hits(left, dot) || hits(left, right), none: radar.labelPlace(p, 60, 420, 420, [[0, 0, 420, 420]]),
  edge: radar.labelPlace([415, 200], 60, 420, 420, [])[2] <= 420 }));
""")
        self.assertGreater(out["top"], 0.5, "oben bleibt Platz für die Ringskala")
        self.assertEqual((out["free"], out["clash"], out["none"], out["edge"]), (True, False, None, True))
        self.assertTrue(out["foreign"], "das Schild steht näher an einem fremden Punkt")

    def test_auffaellige_bekommen_ihren_namen(self):
        """Handy (326 × 300) mit 9 Geräten, 40 Geräte mit 5 falschen: Der größte Fehler trägt seinen Namen im Bild."""
        out = self.page("""
const R = 134;
const spots = (n, wrong) => radar.layout(Array.from({ length: n }, (_, i) => ({ address: `192.0.2.${10 + i}`,
  name: i === 0 ? "Kamera Einfahrt" : `Gerät mit langem Namen ${i}`, state: i < wrong ? "wrong" : "ok", offset: i < wrong ? 2.4 + i : 0.0002 })))
  .map((d) => ({ d, p: [163 + Math.cos(d.angle) * d.r * R, 150 + Math.sin(d.angle) * d.r * R] }));
const plan = (s, o = {}) => radar.labelPlan(s, { w: 326, h: 300, measure: (text) => text.length * 6.6, ...o });
const show = (p) => p.names.map((n) => n.text);
const hits = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
const nine = spots(9, 1), forty = spots(40, 5), crowded = plan(forty);
const boxes = crowded.names.map((n) => n.box);
// Rundherum belegt: Nur weiter weg ist noch Platz, mit Linie zum Punkt.
const far = radar.labelFar([200, 150], 60, 420, 420, [[120, 130, 280, 170]]);
console.log(JSON.stringify({ nine: show(plan(nine)), hot: show(plan(nine, { hot: "192.0.2.13" })), wide: show(plan(nine, { w: 700 })).length,
  forty: crowded.names.map((n) => n.d.address), clash: boxes.some((a, i) => boxes.some((b, k) => k > i && hits(a, b))),
  inside: boxes.every((b) => b[0] >= 0 && b[1] >= 0 && b[2] <= 326 && b[3] <= 300),
  foreign: far.box[0] === radar.labelFar([200, 150], 60, 420, 420, [[120, 130, 280, 170]], [], [[far.box[2] + 9, far.box[1]]]).box[0],
  far: [far.line.slice(0, 2), hits(far.box, [120, 130, 280, 170])], none: radar.labelFar([200, 150], 60, 420, 420, [[0, 0, 420, 420]]) }));
""")
        self.assertEqual(out["nine"], ["Kamera Einfahrt"], "schmal nur die Auffälligen")
        self.assertEqual(len(out["hot"]), 2)
        self.assertEqual(out["hot"][0], "Kamera Einfahrt")
        self.assertGreater(out["wide"], 1)
        self.assertEqual(out["forty"][0], "192.0.2.14", "größte Abweichung zuerst")
        self.assertEqual((out["clash"], out["inside"], out["none"]), (False, True, None))
        self.assertEqual(out["far"], [[200, 150], False])
        self.assertFalse(out["foreign"], "das Schild klebt an einem fremden Punkt")

    def test_fazit(self):
        out = self.page("""
const d = (name, state, offset = null) => ({ address: "192.0.2.1", name, state, offset });
const ok = (n) => Array.from({ length: n }, (_, i) => d(`g${i}`, "ok", 0.0001));
const say = (...list) => radar.radarVerdict(list.flat());
console.log(JSON.stringify({ none: say(ok(9)), one: say(ok(6), d("Kamera Einfahrt", "wrong", 2.4), d("a", "unknown"), d("b", "off", 0.02)),
  slow: say(ok(1), d("NAS", "wrong", -1.13)), two: say(ok(3), d("NAS", "wrong", -1.1), d("Kamera", "wrong", 2.4)),
  five: say(ok(4), [1, 90, -30, 2, 3].map((v) => d(`w${v}`, "wrong", v))), three: say(ok(4), [1, 90, -30].map((v) => d(`w${v}`, "wrong", v))),
  days: say(ok(2), d("Alt", "wrong", -864000)), unknown: say(ok(7), d("a", "unknown"), d("b", "unknown")), blind: say(d("a", "unknown"), d("b", "unknown")),
  silent: say(ok(2), d("Drucker", "silent", 0.0001)), nobody: say(d("a", "off", 0.02), d("b", "off", 0.02)), single: say(ok(1)),
  chatty: say(ok(2), d("Oft", "chatty", 0.0001)), chattyOff: say(ok(2), d("Oft", "chatty", 0.02)), chattyBlind: say(ok(2), d("Oft", "chatty")) }));
""")
        self.assertEqual(out, {
            "none": "Alle 9 laufen richtig.", "one": "Kamera Einfahrt geht 2,4 s vor. 6 von 9 laufen richtig.",
            "slow": "NAS geht 1,1 s nach. 1 von 2 läuft richtig.",
            "two": "Kamera geht 2,4 s vor, NAS 1,1 s nach. 3 von 5 laufen richtig.",
            "five": "w90 geht 90 s vor, w-30 30 s nach, und 3 weitere gehen falsch. 4 von 9 laufen richtig.",
            "three": "w90 geht 90 s vor, w-30 30 s nach, und ein weiteres geht falsch. 4 von 7 laufen richtig.",
            "days": "Alt geht 10 d nach. 2 von 3 laufen richtig.",
            "unknown": "7 von 9 laufen richtig. Bei 2 ist die Uhrzeit unbekannt.",
            "blind": "Bei keinem Gerät ist die Uhrzeit bekannt.",
            "silent": "Drucker meldet sich nicht mehr. 2 von 3 laufen richtig.",
            "nobody": "Keins von 2 läuft richtig.", "single": "Das Gerät läuft richtig.",
            "chatty": "Alle 3 laufen richtig.", "chattyOff": "2 von 3 laufen richtig.",
            "chattyBlind": "2 von 3 laufen richtig. Bei einem ist die Uhrzeit unbekannt."})

    def test_handy_liste_vor_bild(self):
        source = (JS / "pages" / "clientlist.js").read_text(encoding="utf-8")
        self.assertIn("listCard, radarCard(ctx", source)

    def test_drei_bereiche(self):
        seen = [{"address": "192.0.2.10", "ntp_packets": 50, "ntp_interval": 6, "ntp_last_rx": 3},
                {"address": "192.0.2.11", "ntp_packets": 9, "ntp_interval": 6, "ntp_last_rx": 9000}]
        out = self.page(f"const D = {json.dumps(test_seiten.devices_answer(seen))};" + """
const status = { system: { time: 1783000000, addresses: ["192.168.1.10"] }, serverstats: {}, clients: [] };
const show = (subpath, uiState = {}) => { const n = clients.render(ctx({ status, subpath, uiState, data: (key) => (key === "clientdevices" ? D : undefined) }));
  return { text: text(n), at: withAttr(n, "aria-current", "page").map((x) => x.textContent), rows: withAttr(n, "data-address", "192").map((x) => x.attrs["data-address"]) }; };
console.log(JSON.stringify({ list: show(""), silent: show("", { clientShow: "silent" }), problems: show("probleme"), setup: show("einrichten"),
  force: show("einrichten/umleiten"), mac: show("einrichten/mac"), odd: show("einrichten/gibtsnicht") }));
""")
        self.assertEqual(out["list"]["at"], ["Alle Geräte"])
        self.assertEqual(out["list"]["rows"], ["192.0.2.11", "192.0.2.10"])
        self.assertEqual(out["silent"]["rows"], ["192.0.2.11"])
        self.assertEqual(out["problems"]["at"], ["Problem lösen"])
        for want in ("Auffällige Geräte", "192.0.2.11", "Mein Gerät bekommt keine Zeit", "Ausgabe vom Gerät prüfen"):
            self.assertIn(want, out["problems"]["text"])
        self.assertNotIn("192.0.2.10", out["problems"]["text"])
        self.assertEqual(out["setup"]["at"], ["Gerät einrichten"])
        self.assertIn("Wo möchtest du die Zeit eintragen?", out["setup"]["text"])
        self.assertEqual(out["odd"]["text"], out["setup"]["text"])
        self.assertIn("Zeitserver erzwingen", out["force"]["text"])
        self.assertIn("systemsetup -setnetworktimeserver 192.168.1.10", out["mac"]["text"])

    def test_alte_adressen_fuehren_zum_bereich(self):
        out = self.run_js(f"""
const r = await import({mod("routes.js")});
console.log(JSON.stringify(["#/clients?s=fehlersuche", "#/clients?s=ausgabe", "#/clients?s=eigene-geraete", "#/clients/probleme?s=ausgabe"]
  .map((h) => r.resolve(h).redirect || null)));
""")
        self.assertEqual(out, ["#/clients/probleme?s=fehlersuche", "#/clients/probleme?s=ausgabe", None, None])

    def test_satelliten_kuerzel_und_fazit(self):
        out = self.page(f"""
const charts = await import({mod("charts.js")});
const gps = await import({mod("pages/gps.js")});
const code = (system, svid) => charts.satCode({{ system, svid, prn: 77 }});
const sat = (prn, used, snr, extra = {{}}) => ({{ system: "GPS", prn, svid: prn, used, snr, elevation: 50, azimuth: prn * 40, ...extra }});
const list = [...[44, 40, 38, 36, 30, 28, 26, 25, 24].map((v, i) => sat(i + 1, true, v)), ...[20, 40, null, 12].map((v, i) => sat(i + 20, false, v))];
const say = (o) => gps.skyVerdict({{ running: true, has_fix: true, satellites_used: 9, satellites_seen: 13, satellites: list, ...o }});
const sky = document.createElement("div"), bars = document.createElement("div");
const near = [sat(1, false, 45, {{ azimuth: 10 }}), sat(2, true, 30, {{ azimuth: 11 }}), {{ ...sat(3, true, 41.5), system: "Galileo", svid: null, prn: 303 }}];
charts.skyPlot(sky, near); charts.snrBars(bars, near);
console.log(JSON.stringify({{ codes: ["GPS", "Galileo", "GLONASS", "BeiDou", "SBAS", "QZSS", "NavIC"].map((s) => code(s, 12)),
  back: [code("?", 5), code("GPS", null), code("GPS", undefined), code("GLONASS", 255), code("GPS", 0), code("IMES", 3), code("constructor", 3)],
  fix: say({{}}), weak: say({{ satellites: list.map((s) => ({{ ...s, snr: 20 }})) }}), bare: say({{ satellites: [] }}),
  nofix: say({{ has_fix: false }}), dark: say({{ has_fix: false, satellites: [], satellites_seen: 0 }}), off: say({{ running: false }}),
  lone: say({{ has_fix: false, satellites: [sat(1, false, 30)] }}),
  dots: withAttr(sky, "class", "sky-dot").length, names: withAttr(sky, "class", "sky-prn").map(text), bars: text(bars) }}));
""")
        self.assertEqual(out["codes"], ["G12", "E12", "R12", "C12", "S12", "J12", "I12"])
        self.assertEqual(out["back"], [None] * 7)
        self.assertEqual(out["fix"], "9 von 13 Satelliten genutzt, 4 davon mit gutem Signal.")
        self.assertEqual(out["weak"], "9 von 13 Satelliten genutzt, keiner davon mit gutem Signal.")
        self.assertEqual(out["bare"], "9 von 13 Satelliten genutzt.")
        self.assertEqual(out["nofix"], "Noch kein Fix. 12 Satelliten empfangen, 5 davon mit gutem Signal.")
        self.assertEqual(out["dark"], "Noch kein Fix. Der Empfänger hört keinen Satelliten.")
        self.assertEqual(out["off"], "Vom Empfänger kommen gerade keine Daten.")
        self.assertEqual(out["lone"], "Noch kein Fix. Nur ein Satellit empfangen, ohne gutes Signal.", "30 dB-Hz sind brauchbar, nicht schwach")
        self.assertEqual(out["dots"], 3, "verdeckte Punkte bleiben")
        self.assertEqual(sorted(out["names"]), ["303", "G2"], "genutzter Satellit behält sein Kürzel, ohne svid die Nummer")
        for word in ("dB-Hz", "gut", "brauchbar", "schwach", "G1", "303"):
            self.assertIn(word, out["bars"])

    def test_svid_in_keinem_export(self):
        import egress
        state = {"enabled": True, "mode": 3, "has_fix": True, "satellites_used": 1, "satellites_seen": 1,
                 "satellites": [{"prn": 5, "system": "GPS", "svid": 5, "elevation": 62, "azimuth": 288, "snr": 45, "used": True}]}
        self.assertNotIn("svid", json.dumps([egress.sanitize({"gps": state}, purpose)[0] for purpose in ("diagnostics", "recording")]))
        for name in ("report.py", "history.py", "daystats.py", "backup.py", "opsmetrics.py", "mqtt.py", "diagnostics.py", "notify.py"):
            self.assertNotIn("svid", (JS.parents[1] / name).read_text(encoding="utf-8"), name)




@unittest.skipUnless(shutil.which("node"), "node fehlt")
class GeraetedialogTest(test_seiten.NodeTest):
    """Dialog „Gerät verwalten“ (pages/devicedialog.js): was gesendet wird, was die Rückfragen sagen; dazu Kopf und Karten der Einzelansicht."""

    def dialog(self, body: str):
        de = json.loads((JS.parent / "i18n" / "de.json").read_text(encoding="utf-8"))
        sample = json.loads((JS.parents[2] / "tests" / "ui" / "devices_beispiel.json").read_text(encoding="utf-8"))
        return self.run_js(f"""
const d = await import({mod("pages/devicedialog.js")});
const detail = await import({mod("pages/clientdetail.js")});
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(de)}, en: {{}} }}, "de");
const sample = {json.dumps(sample)};
const nas = sample.details["d:3f9a1c07be"];
const base = d.draftOf(nas, sample.devices.checks);
const send = (change, from = base) => d.changes(from, {{ ...from, ...change }}).body;
{body}
""")

    def test_nur_geaenderte_felder(self):
        out = self.dialog("""
const fresh = d.draftOf(null, { enabled: true, server_ip: "192.0.2.2" });
console.log(JSON.stringify({ none: d.changes(base, { ...base }).any, spaces: d.changes(base, { ...base, name: " NAS Keller " }).any, name: send({ name: "Neu" }), note: send({ note: "" }),
  mute: send({ mute: true }), rule: send({ offset_ms: "250,5" }), clear: send({ silent_h: "", offset_min: "" }), off: send({ checked: false }),
  tolerance: send({ tolerance_ms: "" }), kind: send({ kind: "chrony", interval_s: "" }), hidden: send({ checked: false, address: "192.0.2.9", server_ip: "192.0.2.8" }),
  bad: d.changes(base, { ...base, silent_h: "viel" }), add: send({ checked: true, name: "Router", address: "nas.lan" }, fresh),
  wake: send({ checked: true, enabled: true, address: "nas.lan" }, d.draftOf(null, { enabled: false })) }));
""")
        self.assertEqual(out, {
            "none": False, "spaces": False, "name": {"name": "Neu"}, "note": {"note": ""}, "mute": {"mute": True}, "rule": {"rule": {"offset_ms": 250.5}},
            "clear": {"rule": {"silent_h": None, "offset_min": 0}}, "off": {"check": None}, "tolerance": {"check": {"tolerance_ms": None}},
            "kind": {"check": {"kind": "chrony"}}, "hidden": {"check": None}, "bad": {"body": {}, "bad": ["silent_h"], "any": True},
            "add": {"name": "Router", "check": {"address": "nas.lan", "kind": "ntp"}},
            "wake": {"check": {"address": "nas.lan", "kind": "ntp"}, "checks_enabled": True}})

    def test_getipptes_ueberlebt_neu_laden(self):
        out = self.dialog("""
const typed = { ...base, name: "Getippt" };
const next = { ...base, name: "Vom Server", note: "Neu vom Server" };
const kept = d.rebase(base, typed, next);
console.log(JSON.stringify({ name: kept.name, note: kept.note, sent: d.changes(next, kept).body }));
""")
        self.assertEqual(out, {"name": "Getippt", "note": "Neu vom Server", "sent": {"name": "Getippt"}})

    def test_zusammenfassungen(self):
        out = self.dialog("""
console.log(JSON.stringify([d.limitsText(base), d.checkText(base), d.limitsText({ silent_h: "", offset_ms: "" }), d.checkText({ kind: "chrony", interval_s: "", tolerance_ms: "2,5" })]));
""")
        self.assertEqual(out, ["nach 6 h Stille, ab 500 ms", "alle 64 s, Meldung ab 10 ms", "keine", "alle 5 min, Meldung ab 2,5 ms"])

    def test_verbinden_zeigt_was_verloren_geht(self):
        out = self.dialog("""
const tablet = sample.details["d:77aa00bb11"];
const station = sample.details["own:1f2e3d4c5b"];
const pick = (p) => ({ first: p.first.device.id, second: p.second.device.id, both: p.both, lost: p.lost, two: p.twoChecks, addresses: p.addresses });
console.log(JSON.stringify([pick(d.joinPlan(nas, tablet)), pick(d.joinPlan(station, tablet))]));
""")
        self.assertEqual((out[0]["first"], out[0]["both"], out[0]["two"]), ("d:3f9a1c07be", ["name"], False))
        self.assertEqual(out[0]["lost"], [{"key": "name", "value": "Tablet"}])
        self.assertIn("2001:db8::20", out[0]["addresses"])
        # Eine reine Prüfung geht im fragenden Gerät auf, nie umgekehrt.
        self.assertEqual((out[1]["first"], out[1]["second"]), ("d:77aa00bb11", "own:1f2e3d4c5b"))

    def test_verbinden_grenzen_gelten_einzeln(self):
        """Stille, Abweichung und erwartete Software gelten beim Verbinden je für sich, die Vorschau sagt dasselbe."""
        out = self.dialog("""
const options = [{ key: "chrony", label: "chrony" }, { key: "ntpd", label: "ntpd" }];
const make = (id, name, rule) => ({ device: { id, name, addresses: [], check: null }, note: "", rule, expect_options: options });
const pick = (p) => ({ rule: p.result.rule, expect: p.result.expect, lost: p.lost });
const quiet = make("d:1", "A", { silent_h: 6, offset_ms: null, offset_min: 0, expect: "" });
const far = make("ip:192.0.2.9", "", { silent_h: null, offset_ms: 500, offset_min: 5, expect: "chrony" });
const all = make("d:2", "", { silent_h: 3, offset_ms: 500, offset_min: 0, expect: "ntpd" });
console.log(JSON.stringify([pick(d.joinPlan(quiet, far)), pick(d.joinPlan(all, far))]));
""")
        self.assertEqual(out[0], {"rule": "nach 6 h Stille, ab 500 ms für 5 min", "expect": "chrony", "lost": []})
        self.assertEqual(out[1], {"rule": "nach 3 h Stille, ab 500 ms", "expect": "ntpd",
                                  "lost": [{"key": "rule", "value": "ab 500 ms für 5 min"}, {"key": "expect", "value": "chrony"}]})

    def test_abstand_geht_bei_neuer_art_mit(self):
        """chrony mit 300 s auf NTP umgestellt und 300 eingetragen: ohne den Wert nähme der Server 64 s."""
        out = self.dialog("""
const chrony = { ...base, kind: "chrony", interval_s: "300" };
console.log(JSON.stringify([send({ kind: "ntp" }, chrony), send({ kind: "ntp", interval_s: "" }, chrony),
  d.changes(chrony, { ...chrony, kind: "ntp", interval_s: "oft" }).bad]));
""")
        self.assertEqual(out, [{"check": {"kind": "ntp", "interval_s": 300}}, {"check": {"kind": "ntp"}}, ["interval_s"]])

    def test_rueckfrage_beim_entfernen(self):
        out = self.dialog("""
const now = sample.devices.now;
const old = sample.devices.devices.slice(0, 7).map((x, i) => ({ ...x, last_seen: now - (i < 4 ? 3600 : 30 * 86400), entry: null, check: null }));
console.log(JSON.stringify([d.removeQuestion(old.slice(0, 1), now), d.removeQuestion(old, now)]));
""")
        self.assertEqual((out[0]["title"], out[0]["names"], out[0]["recent"]), ("NAS Keller entfernen?", [], ""))
        self.assertEqual((out[1]["title"], len(out[1]["names"]), out[1]["more"]), ("7 Geräte entfernen?", 5, "und 2 weitere"))
        self.assertEqual(out[1]["names"][0], "NAS Keller, zuletzt vor 1 h")
        self.assertEqual(out[1]["recent"], "4 davon waren in den letzten 7 Tagen da.")

    def test_einzelansicht(self):
        """Kopf und Karten je Gerät, auch ohne Adresse oder ohne Anfragen; die Notiz bleibt Text."""
        out = self.dialog("""
const seen = [];
const page = (id, change = {}, how = {}) => { seen.length = 0;
  const ctx = { status: {}, readonly: false, uiState: {}, data: (key, url) => { seen.push(url); return { ...sample.details[id], ...change }; }, dataError: () => null, invalidate() {}, rerender() {}, expire() {} };
  const nodes = detail.renderDetail(ctx, how.ip, { id: how.id ?? (how.ip ? null : id) }).flat(Infinity).filter(Boolean);
  return { text: nodes.map((n) => n.textContent).join(" "), url: seen[0], bold: nodes.some((n) => n.querySelector?.("b")) }; };
console.log(JSON.stringify({ nas: page("d:3f9a1c07be", { note: "<b>links</b>" }), mute: page("d:a4b5c6d7e8"), former: page("ip:192.0.2.35"), gone: page("d:5c20e4d19f"),
  own: page("own:3b4c5d6e7f"), path: page("own:3b4c5d6e7f", {}, { ip: "geraet/own:3b4c5d6e7f" }).url, byIp: page("d:3f9a1c07be", {}, { ip: "192.0.2.20" }).url }));
""")
        self.assertIn("Verwalten", out["nas"]["text"])
        self.assertIn("<b>links</b>", out["nas"]["text"])
        self.assertRegex(out["nas"]["text"], r"In Meldungen\s*i?\s*d3")
        self.assertIn("Stumm:", out["mute"]["text"])
        self.assertIn("Geprüft wird noch 192.0.2.35", out["mute"]["text"])
        self.assertIn("Gehörte bis", out["former"]["text"])
        self.assertIn("gerade keine Adresse", out["gone"]["text"])
        self.assertIn("Regelmäßige Prüfung", out["own"]["text"])
        self.assertNotIn("Abstand der Anfragen", out["own"]["text"])
        self.assertTrue(out["path"].startswith("/api/clients/detail?id=own%3A3b4c5d6e7f&"))
        self.assertTrue(out["byIp"].startswith("/api/clients/detail?ip=192.0.2.20&"))
