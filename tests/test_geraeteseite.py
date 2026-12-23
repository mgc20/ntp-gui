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
const d = (id, state, offset, age) => ({ id, state, offset, age });
console.log(JSON.stringify([d("ok-alt", "ok", 0, 90), d("ok-neu", "ok", 0, 5), d("still", "silent", null, 999), d("etwas", "off", 0.02, 1),
  d("falsch", "wrong", 2, 50), d("ganz-falsch", "wrong", -90, 60)].sort(st.byNotice).map((x) => x.id)));
""")
        self.assertEqual(out, ["ganz-falsch", "falsch", "still", "etwas", "ok-neu", "ok-alt"])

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
  free: free[0] > 300, clash: hits(free, dot) || hits(left, dot) || hits(left, right), none: radar.labelPlace(p, 60, 420, 420, [[0, 0, 420, 420]]),
  edge: radar.labelPlace([415, 200], 60, 420, 420, [])[2] <= 420 }));
""")
        self.assertGreater(out["top"], 0.5, "oben bleibt Platz für die Ringskala")
        self.assertEqual((out["free"], out["clash"], out["none"], out["edge"]), (True, False, None, True))

    def test_handy_liste_vor_bild(self):
        source = (JS / "pages" / "clients.js").read_text(encoding="utf-8")
        self.assertIn("mobile ? [list, radar] : [radar, list]", source)

    def test_drei_bereiche(self):
        out = self.page("""
const status = { system: { time: 1783000000, addresses: ["192.168.1.10"] }, serverstats: {},
  clients: [{ address: "192.0.2.10", ntp_packets: 50, ntp_interval: 6, ntp_last_rx: 3 }, { address: "192.0.2.11", ntp_packets: 9, ntp_interval: 6, ntp_last_rx: 9000 }] };
const show = (subpath, uiState = {}) => { const n = clients.render(ctx({ status, subpath, uiState }));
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


if __name__ == "__main__":
    unittest.main()
