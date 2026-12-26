"""Geräteliste (#/clients): eine Aussage je Gerät aus Anfragen und regelmäßiger Prüfung, Filter, Benennen, Auswahl."""

import json
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_seiten  # noqa: E402 – Grundgerüst ohne eigene Tests

JS, mod = test_seiten.JS, test_seiten.mod
DATA = json.loads((Path(__file__).resolve().parent / "ui" / "devices_beispiel.json").read_text(encoding="utf-8"))["devices"]


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class ZustandTest(test_seiten.NodeTest):
    def views(self, cases: str):
        return self.run_js(f"""
const {{ deviceView }} = await import({mod("devicemodel.js")});
const now = 1783000000;
const seen = (ewma, ago = 20, extra = {{}}) => ({{ measurable: ewma !== null, ewma, requests: 50, interval: 64, last_seen: now - ago, ...extra }});
const check = (offset_s, extra = {{}}) => ({{ state: "ok", kind: "ntp", tolerance_ms: 10, offset_s, ...extra }});
const view = (parts) => {{ const v = deviceView({{ id: "ip:192.0.2.1", main: "192.0.2.1", addresses: [], entry: null, chrony: null, check: null,
  last_seen: parts.entry?.last_seen ?? null, ...parts }}, now); return [v.state, v.offset, v.offsetFrom, v.extras.map((k) => k.split(".").pop())]; }};
const C = {cases};
console.log(JSON.stringify(Object.fromEntries(Object.entries(C).map(([k, parts]) => [k, view(parts)]))));
""")

    def test_auffaelliger_befund_gewinnt_und_bringt_seinen_wert_mit(self):
        out = self.views("""{ both: { entry: seen(0.002), check: check(0.003) }, checkWrong: { entry: seen(0.002), check: check(-1.5) },
  seenWrong: { entry: seen(1.5), check: check(0.003) }, only: { check: check(0.6) }, off: { check: check(0.02) } }""")
        self.assertEqual(out["both"], ["ok", 0.003, "check", ["checked"]])
        self.assertEqual(out["checkWrong"][:3], ["wrong", -1.5, "check"])
        self.assertEqual(out["seenWrong"][:3], ["wrong", 1.5, "passive"])
        self.assertEqual([out["only"][0], out["off"][0]], ["wrong", "off"])

    def test_pruefung_ohne_antwort(self):
        """Viele Geräte antworten nie auf eine Prüfung: kein Problem, solange ihre Uhr nachweislich richtig geht."""
        out = self.views("""{ fine: { entry: seen(0.002), check: check(null, { state: "error" }) }, alone: { check: check(null, { state: "error" }) },
  unsynced: { check: check(null, { state: "unsynced" }) }, pending: { check: check(null, { state: "pending" }) },
  off: { entry: seen(0.002), check: check(null, { state: "off" }) }, stale: { check: check(0.9, { state: "stale" }) } }""")
        self.assertEqual(out["fine"], ["ok", 0.002, "passive", ["check_ignored"]])
        self.assertEqual(out["alone"], ["noreply", None, None, []])
        self.assertEqual(out["unsynced"][0], "unsynced")
        self.assertEqual(out["pending"], ["unknown", None, None, ["check_pending"]])
        self.assertEqual(out["off"], ["ok", 0.002, "passive", ["check_off"]])
        # Ein veralteter Wert steht nie als aktueller da.
        self.assertEqual(out["stale"], ["unknown", None, None, ["check_stale"]])

    def test_toleranz_still_und_hinweise(self):
        out = self.views("""{ tolerant: { entry: seen(0.02), check: check(0.02, { tolerance_ms: 50 }) }, silent: { entry: seen(0.002, 5000), check: check(0.002) },
  gone: { last_seen: now - 90000 }, follows: { check: check(0.001, { expect_follow: true, follows: false }) },
  chrony: { check: check(0.001, { kind: "chrony" }) }, notes: { entry: seen(0.001), new: true, mute: true } }""")
        self.assertEqual(out["tolerant"][0], "ok")
        self.assertEqual((out["silent"][0], out["silent"][3]), ("silent", ["check_answers"]))
        self.assertEqual(out["gone"][0], "silent")
        self.assertIn("not_following", out["follows"][3])
        self.assertEqual(out["chrony"][2], "chrony")
        self.assertEqual(out["notes"][3], ["new", "muted"])

    def test_geraet_fragt_nur_noch_ueber_seine_andere_adresse(self):
        """Hauptadresse ist die IPv4, gefragt wird seit Wochen über IPv6: kein stilles Gerät, und der alte Messwert gilt nicht mehr."""
        out = self.views("""{ moved: { entry: seen(0.8, 40 * 86400), last_seen: now - 20 }, gone: { entry: seen(0.8, 40 * 86400), last_seen: now - 35 * 86400 },
  chrony: { chrony: { ntp_packets: 90, ntp_interval: 6, ntp_last_rx: 40 * 86400 }, last_seen: now - 20 } }""")
        self.assertEqual(out["moved"], ["unknown", None, None, []])
        self.assertEqual(out["chrony"][0], "unknown")
        self.assertEqual(out["gone"][0], "silent")

    def test_wer_oft_fragt_meldet_sich(self):
        out = self.views("""{ fine: { chatty: true, entry: seen(0.002), check: check(null, { state: "error" }) },
  blind: { chatty: true, entry: seen(null), check: check(null, { state: "error" }) } }""")
        self.assertEqual(out["fine"], ["chatty", 0.002, "passive", ["check_ignored"]])
        self.assertEqual(out["blind"][0], "noreply")

    def test_jeder_schluessel_hat_einen_text(self):
        source = (JS / "devicemodel.js").read_text(encoding="utf-8")
        states = (JS / "pages" / "clientstate.js").read_text(encoding="utf-8")
        for lang in ("de", "en"):
            texts = json.loads((JS.parent / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["pages"]["clients"]
            for key in ("new", "check_ignored", "check_pending", "check_off", "check_stale", "check_answers", "checked", "not_following", "muted"):
                self.assertIn(key, source)
                self.assertTrue(texts["extra"][key], f"{lang} {key}")
            for state in texts["state"]:
                self.assertIn(f"  {state}: {{ rank", states)


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class ListeTest(test_seiten.NodeTest):
    def page(self, body: str, mobile=False):
        de = json.loads((JS.parent / "i18n" / "de.json").read_text(encoding="utf-8"))
        return self.run_js(f"""
const clients = await import({mod("pages/clients.js")});
const list = await import({mod("pages/clientlist.js")});
const i18n = await import({mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(de)}, en: {{}} }}, "de");
const D = {json.dumps(DATA)};
const show = (uiState = {{}}, more = {{}}) => {{ const n = clients.render(ctx({{ uiState, data: (k) => (k === "clientdevices" ? D : undefined), ...more }}));
  const all = (key, value) => withAttr(n, key, value).length;
  return {{ text: text(n), rows: withAttr(n, "data-address", "").filter((x) => x.attrs["data-address"]).length, all, live: clients.live }}; }};
{body}
""", mobile=mobile)

    def test_zahl_und_gefilterte_liste_stimmen_ueberein(self):
        for mobile in (False, True):
            with self.subTest(mobile=mobile):
                out = self.page("""
const rows = list.deviceRows(D);
console.log(JSON.stringify(Object.keys(list.SHOW).map((key) => [key, rows.filter(list.SHOW[key]).length, show({ clientShow: key }).rows])));
""", mobile=mobile)
                for key, count, shown in out:
                    self.assertEqual(count, shown, key)
                counts = {key: count for key, count, _ in out}
                self.assertEqual(counts["all"], len(DATA["devices"]))
                self.assertEqual(counts["unnamed"], sum(1 for d in DATA["devices"] if not d["name"]))
                self.assertGreater(min(counts.values()), 0)

    def test_schreibgeschuetzt_bleibt_nur_ansehen(self):
        out = self.page("""
const open = show(), locked = show({}, { readonly: true });
const n = (s) => [s.all("class", "name-edit"), s.all("class", "client-ask"), s.all("data-focus-key", "client-select"), s.all("data-focus-key", "device-add"),
  s.all("data-focus-key", "client-more:"), s.all("data-focus-key", "client-settings")];
console.log(JSON.stringify({ open: n(open), locked: n(locked) }));
""")
        self.assertTrue(all(out["open"]), out)
        self.assertEqual(out["locked"][:4], [0, 0, 0, 0])
        self.assertEqual(out["locked"][4:], [len(DATA["devices"]), 1])

    def test_benennen_der_reihe_nach_haelt_den_takt_an(self):
        out = self.page("""
const D0 = D.devices.filter((d) => !d.name);
const series = () => ({ clientShow: "unnamed", clientSeries: { items: new Map(), keep: new Set(D0.map((d) => d.id)), focus: null } });
const open = show(series());
const fields = open.all("class", "name-input"), live = open.live;
const after = show().live;
console.log(JSON.stringify({ fields, live, after, asks: D0.filter((d) => d.suggestion).length, unnamed: D0.length, text: open.text }));
""")
        self.assertEqual(out["fields"], out["unnamed"] - out["asks"])
        self.assertEqual((out["live"], out["after"]), (False, True))
        self.assertIn(f"0 von {out['unnamed']} benannt", out["text"])   # auch die Zeile mit Rückfrage zählt
        self.assertIn("Ist das Tablet?", out["text"])

    def test_alle_nimmt_nur_lange_stille_mit(self):
        out = self.page("""
const day = 86400, now = 1783000000;
const row = (id, days, okDays) => ({ now, age: days === null ? null : days * day, device: { id, check: okDays === undefined ? null : { last_ok: now - okDays * day } } });
console.log(JSON.stringify([row("d:1", 31), row("d:2", 29), row("d:3", 31, 1), row("d:4", 31, 40), row("own:5", null, 90), row("own:6", 99)].map(list.longSilent)));
""")
        self.assertEqual(out, [True, False, False, True, False, False])

    def test_offenes_feld_bleibt_stehen_wenn_der_zustand_wechselt(self):
        out = self.page("""
const nas = D.devices.find((d) => d.name === "NAS Keller");
const ui = { clientShow: "wrong", nameEdit: { id: nas.id, rev: 0, value: "NAS im Kel", saved: "NAS Keller", error: "", busy: false } };
console.log(JSON.stringify({ fields: show(ui).all("class", "name-input"), rows: show(ui).rows, wrong: show({ clientShow: "wrong" }).rows, kept: Boolean(ui.nameEdit) }));
""")
        self.assertEqual((out["fields"], out["kept"]), (1, True))
        self.assertEqual(out["rows"], out["wrong"] + 1)

    def test_seite_verlassen_speichert_die_reihe(self):
        """Zurück-Geste: Das Feld verliert den Fokus nicht vorher, der getippte Name ginge sonst verloren."""
        out = self.page("""
const sent = [];
globalThis.fetch = async (url, options) => { sent.push([url, JSON.parse(options.body)]); const answer = { device: { id: "d:1", rev: 0, name: "Heizung", main: null } };
  return { ok: true, status: 200, headers: { get: () => "application/json" }, text: async () => JSON.stringify(answer), json: async () => answer }; };
const item = { id: "ip:192.0.2.61", rev: 5, value: "Heizung", saved: "", error: "", busy: null };
const ui = { clientSeries: { items: new Map([[item.id, item]]), keep: new Set(), focus: null } };
ui.clientSeries.ctx = ctx({ uiState: ui, invalidate: () => {} });
clients.left(ui);
await new Promise((done) => setTimeout(done, 20));
console.log(JSON.stringify({ sent, open: ui.clientSeries }));
""")
        self.assertEqual([body["name"] for _, body in out["sent"]], ["Heizung"])
        self.assertIsNone(out["open"])

    def test_leer_laden_und_messung_aus(self):
        out = self.page("""
D.devices = []; const empty = show().text;
D.devices = [{ id: "own:1", rev: 0, name: "Labor", main: null, addresses: [], entry: null, chrony: null, suggestion: null, check: { state: "pending", address: "labor.example" } }];
Object.assign(D, { running: false, reason: "Port belegt" }); D.checks.error = "Datei beschädigt";
const off = show();
console.log(JSON.stringify({ empty, off: off.text, rows: off.rows, load: text(clients.render(ctx({ data: () => undefined }))) }));
""")
        self.assertIn("Gerät prüfen lassen", out["empty"])
        self.assertIn("Messung nicht verfügbar: Port belegt", out["off"])
        self.assertIn("Datei beschädigt", out["off"])
        self.assertEqual(out["rows"], 1)
        self.assertIn("Lade Geräte", out["load"])

    def test_liste_auf_englisch(self):
        out = self.page("""
i18n._setCatalogs({ de: %s, en: %s }, "en");
D.running = false; D.reason = null;
console.log(JSON.stringify(show({ clientAll: true }).text));
""" % tuple((JS.parent / "i18n" / f"{lang}.json").read_text(encoding="utf-8") for lang in ("de", "en")))
        for word in ("Device ", "State ", "Clock is off by", "Last seen", "Measurement not available: reason unknown."):
            self.assertIn(word, out)
        for word in ("Zustand", "Zuletzt", "gemessen", "Messung", "messbar", "pages."):
            self.assertNotIn(word, out)

    def test_reihenfolge_ruhig_und_rueckfragen_oben(self):
        out = self.page("""
const st = await import("%s");
const r = (name, state, age, more = {}) => ({ name, address: name, state, age, offset: null, ...more });
const ask = { device: { suggestion: { kind: "move" } } };
const order = (age) => [r("Pi 10", "ok", age), r("Pi 9", "ok", 50 - age), r("Alt", "silent", 9e5), r("Neulich", "silent", 5e4), r("Frage", "ok", 3, ask), r("Falsch", "wrong", 3)]
  .sort(st.byNotice).map((x) => x.name);
console.log(JSON.stringify([order(1), order(49)]));
""" % (JS / "pages" / "clientstate.js").as_uri())
        self.assertEqual(out[0], ["Falsch", "Frage", "Neulich", "Alt", "Pi 9", "Pi 10"])
        self.assertEqual(out[0], out[1])

    def test_werte_kurz_und_nie_veraltet(self):
        out = self.page("""
const make = (extra) => ({ id: "d:1", rev: 0, name: "Uhr", main: "192.0.2.9", addresses: ["192.0.2.9"], chrony: null, check: null, suggestion: null, ...extra });
const entry = (ewma, ago) => ({ measurable: true, ewma, requests: 9, count: 5, min: ewma, max: ewma, interval: 64, state: "ok", last_seen: D.now - ago });
const one = (extra) => { D.devices = [make(extra)]; return show().text; };
console.log(JSON.stringify([one({ entry: entry(63.891, 0.2) }), one({ entry: entry(-0.006488, 20) }), one({ entry: entry(0.009049, 63 * 86400) }),
  one({ main: null, addresses: [], entry: null, last_seen: D.now - 90000 })]));
""")
        self.assertIn("+63,9 s", out[0])
        self.assertIn("gerade eben", out[0])
        self.assertIn("−6,5 ms", out[1])
        self.assertIn("* von ntp-gui gemessen", out[1])
        self.assertNotIn("9 ms", out[2])
        self.assertNotIn("* von ntp-gui gemessen", out[3])   # ohne Adresse gibt es bei chrony nichts nachzusehen

    def test_nur_gepruefte_geraete_haben_ihre_eigene_adresse(self):
        """Zwei Zeilen können dieselbe Adresse nennen („Dasselbe Gerät wie …?“); Bild und Link müssen sie unterscheiden."""
        out = self.page("console.log(JSON.stringify(list.deviceRows(D).map((r) => [r.address, r.href])));")
        self.assertEqual(len(out), len({a for a, _ in out}))
        self.assertEqual(len(out), len({h for _, h in out}))


if __name__ == "__main__":
    unittest.main()
