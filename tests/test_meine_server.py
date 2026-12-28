"""„Meine Server“: Gesamtbild, Karte „Alle Server“, „Gemeinsame Zeit“ und Vorwahl im Konfigurator.

* peers.group_state: wer übernimmt bei einem Ausfall – 1, 2 und 3 Server, unbekannt, Plätze.
* peers.api_payload: veraltete Antwort, ältere Version, kaputte oder widersprüchliche Auskunft gelten als unbekannt.
* Das Gesamtbild steht nur in GET /api/peers, nicht in Metriken, MQTT, Bericht, Diagnose, Sicherung
  oder der Antwort an andere Server.
* Konfigurator: NTP-Adresse geht vor, vorgewählt wird nur, wessen NTP-Messung gelang.
* Bewegung (node): nur nach neuer Messung, höchstens einmal, nie bei „weniger Bewegung“ oder im verborgenen Tab; Pendel.
* Vollbild (/clock?servers=1): die offene Uhr liefert weder Daten noch Code; Zustand „unbekannt“ nach 30 s ohne Antwort.
* Oberfläche (node): Modell der Skizze, Skala mit fehlenden Werten, Sätze, Karten nur mit Eintrag.
"""

import json
import os
import shutil
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import test_frontend_states as front  # noqa: E402
import test_peers as base  # noqa: E402

import backup  # noqa: E402
import clientconf  # noqa: E402
import egress  # noqa: E402
import history  # noqa: E402
import peers  # noqa: E402
import report  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import sharedtime  # noqa: E402
import store  # noqa: E402
import summary  # noqa: E402

DE = (front.STATIC / "i18n" / "de.json").read_text(encoding="utf-8")


def member(sid, ready=True, own=True, place=None, reference="NTP"):
    return {"id": sid, "ready": ready, "own_source": own, "place": place, "reference": reference}


def outage(*members):
    return {item["id"]: (item["result"], item["by"]) for item in peers.group_state(list(members))["outage"]}


class OutageTest(unittest.TestCase):
    def test_ein_server(self):
        state = peers.group_state([member("self")])
        self.assertEqual((state["total"], state["ready"], state["unknown"]), (1, 1, 0))
        self.assertEqual(state["outage"], [{"id": "self", "result": "no", "by": []}])

    def test_zwei_server(self):
        self.assertEqual(outage(member("self"), member("a")), {"self": ("yes", ["a"]), "a": ("yes", ["self"])})
        self.assertEqual(outage(member("self"), member("a", ready=False, own=False)),
                         {"self": ("no", []), "a": ("yes", ["self"])})
        # Wer nur dem anderen folgt, ist nach dessen Ausfall kein Ersatz.
        self.assertEqual(outage(member("self"), member("a", own=False))["self"], ("no", []))
        # Eigene Quelle, aber nicht bereit (Fehler zu groß): kein Ersatz.
        self.assertEqual(outage(member("self"), member("a", ready=False, own=True))["self"], ("no", []))

    def test_unbekannt_geht_vor_freilauf(self):
        unknown = member("a", ready=None, own=None)
        self.assertEqual(outage(member("self"), unknown)["self"], ("unknown", []))
        self.assertEqual(outage(member("self"), unknown, member("b", own=False, place=1))["self"], ("unknown", []))
        self.assertEqual(outage(member("self"), unknown, member("b"))["self"], ("yes", ["b"]))
        # Bereit, aber ohne Aussage zur Quelle (ältere Version oder gerade neu gestartet)
        self.assertEqual(outage(member("self"), member("a", own=None))["self"], ("unknown", []))

    def test_drei_server_mit_plaetzen(self):
        servers = (member("self", place=1), member("a", own=False, place=3), member("b", own=False, place=2))
        self.assertEqual(outage(*servers), {"self": ("island", ["b"]), "a": ("yes", ["self"]), "b": ("yes", ["self"])})
        state = peers.group_state([member("self", ready=False, own=False, place=2), member("a", ready=None, own=None), member("b")])
        self.assertEqual((state["total"], state["ready"], state["unknown"]), (3, 1, 1))
        self.assertEqual(outage(member("self"), member("a"), member("b"))["a"], ("yes", ["self", "b"]))


class ApiTest(unittest.TestCase):
    """api_payload mit echtem Poller und gestellter Uhr, ohne Netz und Datenbank."""

    def setUp(self):
        self.now = 1000.0
        self.reply = {}
        self.ntp = {"offset_s": 0.0002, "rtt_s": 0.001, "stratum": 2}
        row = {"id": "a" * 10, "name": "Keller", "url": "http://192.168.1.20:8080", "key": base.KEY, "created": 1.0,
               "updated": 1.0, "tolerance_ms": None, "slot": 1, "ntp_address": ""}
        self.rows = [row]

        def fetch(_url, _key, peer=None):
            if isinstance(self.reply, Exception):
                raise self.reply
            peer["address"] = "192.168.1.20"
            return peers.parse_summary(json.dumps(self.reply).encode())

        def measure(_url, address=None):
            if isinstance(self.ntp, Exception):
                raise self.ntp
            return self.ntp

        self.poller = peers.Poller(load=lambda: self.rows, fetcher=fetch, clock=lambda: self.now, wall=lambda: 5000.0,
                                   measurer=measure, emit=lambda *a, **k: None)
        for patch in (mock.patch.object(peers, "POLLER", self.poller),
                      mock.patch.object(peers, "list_raw", lambda: self.rows)):
            patch.start()
            self.addCleanup(patch.stop)

    def told(self, **changes):
        self.reply = {"schema_version": 1, "verdict": "good", "state": "good", "stratum": 1, "reference": "GPS",
                      "holdover": False, "version": "1.17.0", "ready": True, "own_source": True, "place": 1, **changes}

    def group(self, poll=True):
        if poll:
            self.poller.poke("a" * 10)
            self.poller.tick()
        return peers.api_payload(lambda: {"ready": True, "own_source": True, "place": 2, "reference": "NTP"})["group"]

    def other(self, **changes):
        self.told(**changes)
        return self.group()["servers"][1]

    def test_gut(self):
        self.told()
        group = self.group()
        self.assertEqual((group["total"], group["ready"], group["unknown"]), (2, 2, 0))
        self.assertEqual(group["servers"][1], member("a" * 10, place=1, reference="GPS"))
        self.assertEqual(group["servers"][0]["id"], "self")

    def test_aeltere_version_ist_unbekannt(self):
        self.told()
        for key in ("ready", "own_source", "place"):
            self.reply.pop(key)
        group = self.group()
        self.assertEqual(group["unknown"], 1)
        self.assertEqual(group["servers"][1]["reference"], "GPS")   # die Art der Quelle nennt auch 1.16
        self.assertEqual(group["outage"][0]["result"], "unknown")

    def test_veraltet_nach_180_s(self):
        self.told()
        self.group()
        self.now += sharedtime.PARTNER_FRESH_SECONDS
        self.assertEqual(self.group(poll=False)["unknown"], 0)
        self.now += 1
        self.assertEqual(self.group(poll=False)["servers"][1], member("a" * 10, None, None, None, None))

    def test_noch_nie_gefragt(self):
        self.assertEqual(self.group(poll=False)["unknown"], 1)

    def test_keine_antwort_oder_kaputt(self):
        for broken in (peers.FetchError("Zeitüberschreitung"), {"ready": True}, {"ready": "ja"}):
            with self.subTest(broken=str(broken)):
                self.told()
                self.assertEqual(self.group()["unknown"], 0)
                self.reply = broken if isinstance(broken, Exception) else {**self.reply, **broken, "verdict": "x"}
                self.assertEqual(self.group()["unknown"], 1)

    def test_widerspruch_gilt_nicht_als_bereit(self):
        for claim in ({"state": "island"}, {"state": "down", "verdict": "crit"}, {"state": "syncing"}, {"holdover": True}):
            with self.subTest(claim=claim):
                self.assertIsNone(self.other(**claim)["ready"])
        self.ntp = peers.UnsyncedError("nicht synchron")
        self.assertIsNone(self.other()["ready"])
        self.ntp = peers.MeasureError("keine NTP-Antwort")   # UDP gesperrt sagt nichts über seine Uhr
        self.assertTrue(self.other()["ready"])

    def test_ohne_eintrag_und_ohne_eigenen_zustand(self):
        own = mock.Mock(side_effect=RuntimeError("chronyc"))
        self.assertIsNone(peers.api_payload(own)["group"]["servers"][0]["ready"])
        self.rows = []
        own.reset_mock()
        self.assertIsNone(peers.api_payload(own)["group"])
        own.assert_not_called()

    def test_nur_in_dieser_antwort(self):
        self.told()
        self.group()
        for other in (peers.metrics_info(), peers.diagnostics_info(), peers.partner_info()):
            self.assertNotIn("outage", json.dumps(other))
        self.assertNotIn("group", summary.FIELDS + summary.PEER_FIELDS)

    def test_nicht_in_mqtt_bericht_sicherung(self):
        tmp = tempfile.mkdtemp(prefix="ntpgui-gesamtbild-")
        self.addCleanup(shutil.rmtree, tmp, True)
        for patch in (mock.patch.object(settings, "DATA_DIR", tmp),
                      mock.patch.object(settings, "SETTINGS_FILE", os.path.join(tmp, "settings.json"))):
            patch.start()
            self.addCleanup(patch.stop)
        store.close_all()
        self.addCleanup(store.close_all)
        self.told()
        group = self.group()
        self.assertEqual(group["ready"], 2)     # es gibt etwas, das auslaufen könnte

        state = server.summary_payload()
        texts = {"MQTT": egress.mqtt_state(state).decode()}
        self.assertLessEqual(set(json.loads(texts["MQTT"])), set(summary.FIELDS))
        with self.assertRaises(egress.MqttRejected):
            egress.mqtt_state({**state, "group": group})

        hist = history.History(None, os.path.join(tmp, "history.json.gz"))
        for n in range(12):
            hist.add({"t": int(time.time()) - 60 * n, "offset": 1e-5, "stratum": 1})
        texts["Bericht"] = json.dumps(report.build(hist, None, None, time.time(), scrub=server.report_titles))

        settings.save({"web_title": "Zeit"})
        path = os.path.join(tmp, "sicherung.tar.gz")
        backup.create(path, "1.0.0")
        with tarfile.open(path, "r:gz") as archive:
            texts["Sicherung"] = b"".join(archive.extractfile(m).read() for m in archive.getmembers()
                                          if m.isfile()).decode("latin-1")
        self.assertIn("web_title", texts["Sicherung"])
        for where, text in texts.items():
            for word in ('"group"', "outage", "own_source", "Keller", "192.168.1.20", "a" * 10):
                with self.subTest(where=where, word=word):
                    self.assertNotIn(word, text)

    def test_konfigurator(self):
        self.told()
        self.group()
        entry = peers.client_entries()[0]
        self.assertNotIn(base.KEY, json.dumps(entry))
        self.assertEqual(entry["ntp"], "ok")
        self.rows[0]["ntp_address"] = "192.168.1.30"
        self.assertEqual(clientconf.peer_hosts(peers.client_entries()), [{"name": "Keller", "host": "192.168.1.30", "ntp": "ok"}])
        self.ntp = {"offset_s": 3600.0, "rtt_s": 0.001, "stratum": 2}
        self.group()
        self.assertEqual(peers.client_entries()[0]["ntp"], "off")
        self.ntp = peers.MeasureError("keine NTP-Antwort")
        self.group()
        self.assertEqual(peers.client_entries()[0]["ntp"], "none")
        self.ntp = {"offset_s": 0.0, "rtt_s": 0.001, "stratum": 2}
        self.group()
        self.now += sharedtime.PARTNER_FRESH_SECONDS + 1
        self.assertEqual(peers.client_entries()[0]["ntp"], "none")

    def test_adresse_fuer_gemeinsame_zeit(self):
        self.assertEqual(peers.api_payload()["peers"][0]["time_address"], "192.168.1.20")
        self.rows[0]["url"] = "https://zeit.example.org"
        self.assertIsNone(peers.api_payload()["peers"][0]["time_address"])
        self.rows[0]["ntp_address"] = "192.168.1.30"
        self.assertEqual(peers.api_payload()["peers"][0]["time_address"], "192.168.1.30")


class OwnStateTest(unittest.TestCase):
    def test_wie_in_der_antwort_an_andere(self):
        """Der eigene Zustand im Gesamtbild ist derselbe, den GET /api/v1/summary den anderen nennt."""
        tracking = {"synchronised": True, "stratum": 2, "root_delay": 0.01, "root_dispersion": 0.001, "system_time_offset": 0.0}
        cfg = {**{k: f["default"] for k, f in settings.FIELDS.items()}, "shared_time_place": 3}
        with mock.patch.object(server, "_clock_tracking", return_value=tracking), \
                mock.patch.object(server, "reference_state_now", return_value="own"), \
                mock.patch.object(server, "ready_holdover", return_value=False), \
                mock.patch.object(server, "current_insights", return_value=[]), \
                mock.patch.object(settings, "values", return_value=cfg):
            own, told = server.own_group_member(), server.peer_summary_payload(1.0)
        self.assertEqual(own, {"ready": True, "own_source": True, "place": 3, "nts_own_ca": False, "reference": "NTP"})
        self.assertEqual({k: told[k] for k in own}, own)


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class FrontendTest(unittest.TestCase):
    run_js = front.NodeTest.run_js

    HEAD = f"""
const i18n = await import({front.mod("i18n.js")});
const map = await import({front.mod("servermap.js")});
i18n._setCatalogs({{ de: {DE}, en: {{}} }}, "de");
const peer = (id, name, offset_s, extra = {{}}) => ({{ id, name, url: "http://192.168.1.20:8080", tolerance_ms: 1, history: [],
  time_address: "192.168.1.20", status: {{ state: "ok", summary: null, ntp: offset_s === null ? null : {{ error: null, offset_s }} }}, ...extra }});
const row = (id, ready = true, own_source = true, reference = "NTP", place = null) => ({{ id, ready, own_source, reference, place }});
const data = (peers, servers, outage = []) => ({{ peers, group: {{ total: servers.length, ready: servers.filter((s) => s.ready).length,
  unknown: servers.filter((s) => s.ready === null).length, outage, servers }} }});
"""

    def js(self, body):
        return self.run_js(self.HEAD + body)

    def test_modell_der_skizze(self):
        out = self.js("""
const servers = map.serverModel(data([peer("a", "A", 0), peer("b", "B", 0), peer("c", "C", null), peer("d", "D", 0)],
  [row("self", true, true, "PPS"), row("a", true, false), row("b", false, false), row("c", null, null, null), row("d", true, true, "GPS"),
   row("weg")]));
const { kinds, links } = map.linkModel(servers);
const svg = map.drawMap(servers);
console.log(JSON.stringify({ states: servers.map((s) => s.state), kinds, links: links.map((l) => [l.id, l.kind]),
  drawn: withAttr(svg, "data-link", "").filter((n) => n.attrs["data-link"]).map((n) => n.attrs["data-link"]), label: svg.attrs["aria-label"] }));
""")
        self.assertEqual(out["states"], ["ready", "ready", "waiting", "unknown", "ready"])
        self.assertEqual(out["kinds"], ["PPS", "mine", "GPS"])
        # Freilauf und unbekannt bekommen keine Linie.
        self.assertEqual(out["links"], [["self", "PPS"], ["a", "mine"], ["d", "GPS"]])
        self.assertEqual(out["drawn"], ["self", "a", "d"])
        self.assertTrue(out["label"])

    def test_langer_name_mit_emoji(self):
        out = self.js("""
const svg = map.drawMap(map.serverModel(data([peer("a", "1234567890123456😀😀 Uhr", 0)], [row("self"), row("a")])));
console.log(JSON.stringify({ text: text(svg) }));
""")
        self.assertIn("1234567890123456😀…", out["text"])

    def test_skala(self):
        out = self.js("""
const scale = (...offsets) => { const s = map.scaleModel(map.serverModel(data(offsets.map((o, i) => peer(`p${i}`, `P${i}`, o)),
  [row("self"), ...offsets.map((_, i) => row(`p${i}`))]))); return { range: s.range_s, rows: s.rows.map((r) => [r.pos, r.over, r.clipped]) }; };
const card = map.allServersCard(data([peer("a", "A", null), peer("b", "B", 0.0002)], [row("self"), row("a"), row("b")]));
console.log(JSON.stringify({ small: scale(0.0005), over: scale(0.004), far: scale(3600, -0.0005), none: scale(null),
  marks: withAttr(card, "cx", "").filter((n) => n.attrs.cx).map((n) => n.attrs["data-server"]), text: text(card) }));
""")
        self.assertAlmostEqual(out["small"]["range"], 0.00115)
        self.assertEqual(out["small"]["rows"][0], [0, False, False])
        self.assertFalse(out["small"]["rows"][1][1])
        self.assertAlmostEqual(out["over"]["rows"][1][0], 1 / 1.15)
        self.assertTrue(out["over"]["rows"][1][1])
        self.assertAlmostEqual(out["far"]["range"], 0.01)   # eine Uhr weit daneben macht die übrigen nicht unlesbar
        self.assertEqual(out["far"]["rows"][1], [1, True, True])
        self.assertAlmostEqual(out["far"]["rows"][2][0], -0.05)
        self.assertEqual(out["none"]["rows"][1], [None, False, False])
        self.assertEqual(out["marks"], ["self", "b"])   # ohne Messung keine Marke
        self.assertIn("nicht gemessen", out["text"])

    def test_texte(self):
        out = self.js("""
const servers = map.serverModel(data([peer("a", "Keller", 0), peer("b", "Büro", 0)], [row("self"), row("a"), row("b")]));
const say = (id, result, by = []) => map.outageText({ id, result, by }, servers);
const two = (offset) => text(map.allServersCard(data([peer("a", "<b>A</b>", offset)], [row("self"), row("a")])));
console.log(JSON.stringify({ say: [say("a", "yes", ["self"]), say("self", "yes", ["a", "b"]), say("a", "yes", ["self", "b", "a", "b"]),
  say("b", "island", ["a"]), say("b", "no"), say("self", "unknown")],
  two: two(0.004), near: two(0.0004),
  three: text(map.allServersCard(data([peer("a", "A", 0.004), peer("b", "B", 0)], [row("self"), row("a"), row("b", null, null, null)]))) }));
""")
        self.assertEqual(out["say"], [
            "Fällt Keller aus: dieser Server übernimmt.", "Fällt dieser Server aus: Keller und Büro übernehmen.",
            "Fällt Keller aus: 4 andere übernehmen.", "Fällt Büro aus: nur Freilaufzeit.", "Fällt Büro aus: keine geprüfte Zeit.",
            "Fällt dieser Server aus: unbekannt."])
        doubt = "Welche falsch geht, zeigt erst ein dritter Server"
        self.assertIn(doubt, out["two"])
        self.assertIn("2 von 2 bereit", out["two"])
        self.assertIn("<b>A</b>", out["two"])
        self.assertNotIn(doubt, out["near"])
        self.assertNotIn(doubt, out["three"])
        self.assertIn("2 von 3 bereit", out["three"])
        self.assertIn("1 unbekannt", out["three"])
        self.assertIn("Eine gemeinsame Internetleitung erkennt ntp-gui nicht.", out["three"])

    def test_ohne_eintrag_keine_karte(self):
        out = self.js(f"""
const page = await import({front.mod("pages/instances.js")});
const asked = [];
const empty = page.render(ctx({{ data: (key) => {{ asked.push(key); return {{ peers: [], group: null, limits: {{ peers: 16 }} }}; }} }}));
console.log(JSON.stringify({{ text: text(empty), asked: [...new Set(asked)], line: map.groupLine({{ peers: [], group: null }}),
  loading: map.groupLine(undefined), filled: text(map.groupLine(data([peer("a", "A", 0)], [row("self"), row("a", null)]))) }}));
""")
        self.assertNotIn("Alle Server", out["text"])
        self.assertNotIn("Gemeinsame Zeit", out["text"])
        self.assertEqual(out["asked"], ["peers"])
        self.assertIsNone(out["line"])
        self.assertIsNone(out["loading"])
        self.assertEqual(out["filled"], "Meine Server: 1 von 2 bereit, 1 unbekannt")

    MOTION = f"""
const mo = await import({front.mod("servermotion.js")});
const at = (last_ok, id = "a") => ({{ peers: [{{ id, status: {{ last_ok }} }}] }});
const src = (name, last_rx, state = "*") => ({{ sources: [{{ name: "x", last_rx: 1, state: "+" }}, {{ name, last_rx, state }}] }});
"""

    def test_neu_ist_nur_eine_neue_messung(self):
        out = self.js(self.MOTION + """
const m = mo.createMotion();
const peers = [at(null), at(null), at(100), at(100), at(160), at(150), at(null), at(220), { peers: [] }, at(280)].map((d) => m.peers(d).length);
const own = [src("GPS", 9), src("GPS", 14), src("GPS", 14), src("GPS", 2), src("GPS", 2), src("PPS", 1), src("PPS", 8), src("PPS", 0),
  src("PPS", null), src("PPS", 1), src("PPS", 0, "+"), {}].map((s) => m.own(s).length);
console.log(JSON.stringify({ peers, own }));
""")
        # Erster Stand ist nur der Vergleich; auch eine zurückgestellte Uhr (150) ist eine neue Antwort.
        self.assertEqual(out["peers"], [0, 0, 1, 0, 1, 1, 0, 1, 0, 0])
        # Nur ein kleineres LastRx derselben gewählten Quelle zählt.
        self.assertEqual(out["own"], [0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0])

    def test_puls_nur_wenn_bewegung_erlaubt(self):
        out = self.js(self.MOTION + """
globalThis.CSS = { escape: String };
const lights = [];
const link = (id) => ({ dataset: { link: id }, getAttribute: () => "M0,0", after: (n) => lights.push(n.attrs["data-pulse"]),
  parentNode: { querySelector: () => null } });
const root = { querySelectorAll: () => [link("self"), link("a"), link("b")] };
const run = (ids, lit) => { lights.length = 0; mo.pulse(root, ids, lit); return [...lights]; };
const res = { some: run(["a", "self"]), none: run([]) };
const lit = new Map();
run(["b"], lit);
res.redrawn = [run([], lit), lit.size === 1];
lit.set("b", performance.now() - 1300);
res.over = run([], lit);
document.hidden = true; res.hidden = run(["a"]); document.hidden = false;
window.matchMedia = () => ({ matches: true }); res.reduced = run(["a"]);
console.log(JSON.stringify(res));
""")
        self.assertEqual(out, {"some": ["self", "a"], "none": [], "redrawn": [["b"], True], "over": [], "hidden": [], "reduced": []})

    def test_pendel(self):
        out = self.js(self.MOTION + """
const moving = [];
Element.prototype.addEventListener = function (type) { if (type === "animationend") moving.push([this.attrs["data-pendulum"], this.from]); };
Object.defineProperty(Element.prototype, "style", { get() { const me = this; return { setProperty(_k, v) { me.from = v; } }; }, set() {} });
const S = (...offsets) => map.serverModel(data(offsets.map((o, i) => peer(`p${i}`, `P${i}`, o)), [row("self"), ...offsets.map((_, i) => row(`p${i}`))]));
const m = mo.createMotion();
const draw = (servers, fresh) => { moving.length = 0; const node = map.drawPendulums(servers, m, fresh); return { text: text(node), moving: [...moving],
  turn: withAttr(node, "transform", "rotate").map((n) => n.attrs.transform) }; };
const res = { first: draw(S(0.004, null), []), same: draw(S(0.004, null), []), next: draw(S(-0.004, null), ["p0", "p1"]) };
document.hidden = true; res.hidden = draw(S(0.004, null), ["p0"]); document.hidden = false;
window.matchMedia = () => ({ matches: true }); res.reduced = draw(S(-0.004, null), ["p0"]);
res.far = draw(S(3600), []);
console.log(JSON.stringify(res));
""")
        self.assertEqual(out["first"]["turn"], ["rotate(-34.78)", "rotate(0)"])   # geht vor: Ausschlag nach rechts
        self.assertIn("nicht gemessen, steht still", out["first"]["text"])
        self.assertIn("über der Toleranz", out["first"]["text"])
        self.assertIn("4,6 ms", out["first"]["text"])   # Maßstab steht am Rand
        self.assertEqual(out["next"]["moving"], [["p0", "-69.57deg"]])   # ohne Messung schwingt nichts
        for name in ("first", "same", "hidden", "reduced"):
            self.assertEqual(out[name]["moving"], [], name)
        self.assertEqual(out["far"]["turn"], ["rotate(-40)"])
        self.assertIn("außerhalb der Skala", out["far"]["text"])

    def test_vollbild(self):
        out = self.js(f"""
const wall = await import({front.mod("clockservers.js")});
const D = data([peer("a", "<b>A</b>", 0.004), peer("b", "B", null)], [row("self"), row("a"), row("b", null)]);
console.log(JSON.stringify({{ now: wall.wallModel(D), lost: wall.wallModel(D, true), none: wall.wallModel({{ peers: [], group: null }}),
  text: text(wall.wallList(wall.wallModel(D))) }}));
""")
        self.assertEqual([r["state"] for r in out["now"]["rows"]], ["bereit", "bereit", "unbekannt"])
        self.assertEqual([r["over"] for r in out["now"]["rows"]], [False, True, False])
        self.assertEqual(out["now"]["summary"], "2 von 3 bereit, 1 unbekannt")
        self.assertIn("<b>A</b>", out["text"])
        self.assertEqual({r["state"] for r in out["lost"]["rows"]}, {"unbekannt"})
        self.assertEqual({r["offset"] for r in out["lost"]["rows"][1:]}, {"nicht gemessen"})
        self.assertEqual(out["none"]["rows"], [])

    def test_offene_uhr_ohne_server(self):
        """Nur wer angemeldet ist, bekommt Code und Daten der Ansicht; Profile merken sich nur den Schalter."""
        for path in ("/api/peers", "/api/v1/peers", "/static/js/clockservers.js", "/static/js/servermap.js"):
            self.assertNotIn(path, server.CLOCK_PUBLIC_PATHS)
        clock = (front.STATIC / "js" / "clock.js").read_text(encoding="utf-8")
        body = clock[clock.index("async function renderServers("):]
        body = body[:body.index("\n}\n")]
        self.assertLess(body.index("state.status.public !== false"), body.index('import("./clockservers.js")'))
        self.assertNotIn("/api/peers", clock)
        tracking = {"synchronised": True, "stratum": 1}
        with mock.patch.object(server, "_clock_tracking", return_value=tracking), \
                mock.patch.object(peers, "list_raw", side_effect=AssertionError("nicht fragen")):
            for public in (True, False):
                self.assertFalse({"peers", "group", "servers"} & set(server.time_payload(1.0, public)))

    def test_gemeinsame_zeit(self):
        out = self.js(f"""
const st = await import({front.mod("pages/sharedtime.js")});
const schema = (place, servers) => ({{ fields: [{{ key: "shared_time_place", value: place }}, {{ key: "shared_time_servers", value: servers }},
  {{ key: "serve_unsynced", value: false }}] }});
const P = data([peer("a", "Keller", 0)], [row("self"), row("a", true, true, "GPS", 1)]);
const others = P.group.servers;
const show = (s, extra = {{}}) => {{ const c = ctx({{ data: () => s, ...extra }}); const card = st.sharedTimeCard(c, P);
  return {{ card: card ? text(card) : null, button: st.useButton(c, P.peers[0], P)?.textContent ?? null }}; }};
const ui = {{ sharedTime: {{ draft: {{ place: 2, servers: [] }}, base: {{ place: 0, servers: [] }} }} }};
const asks = st.leaveMessage(ui);
st.leave(ui);
console.log(JSON.stringify({{
  off: show(schema(0, [])), on: show(schema(2, ["192.168.1.20"])), readonly: show(schema(0, []), {{ readonly: true }}), old: show({{ fields: [] }}),
  first: st.withServer({{ place: 0, servers: [] }}, P.peers[0], others),
  taken: st.withServer({{ place: 1, servers: [] }}, P.peers[0], [...others, row("b", true, true, "NTP", 2)]),
  keep: st.withServer({{ place: 4, servers: ["192.168.1.21"] }}, P.peers[0], others),
  last: st.freePlace(6, others), asks, after: st.leaveMessage(ui) }}));
""")
        self.assertEqual(out["off"]["button"], "Als Zeitquelle nutzen")
        self.assertNotIn("Keller", out["off"]["card"])
        self.assertEqual(out["on"]["button"], "als Zeitquelle eingetragen")
        self.assertIn("Keller", out["on"]["card"])
        self.assertIn("„Auch ohne Quelle Zeit ausliefern“ ist aus", out["on"]["card"])
        self.assertIsNone(out["readonly"]["button"])
        self.assertEqual(out["old"], {"card": None, "button": None})
        self.assertEqual(out["first"], {"place": 2, "servers": ["192.168.1.20"]})
        self.assertEqual(out["taken"], {"place": 3, "servers": ["192.168.1.20"]})
        self.assertEqual(out["keep"], {"place": 4, "servers": ["192.168.1.21", "192.168.1.20"]})
        self.assertEqual(out["last"], 5)
        self.assertTrue(out["asks"])
        self.assertIsNone(out["after"])

    def test_vorwahl_im_konfigurator(self):
        out = self.run_js(f"""
const cc = await import({front.mod("pages/clientconf.js")});
const list = (n, ntp = "ok") => Array.from({{ length: n }}, (_, i) => ({{ host: `192.168.1.${{20 + i}}`, ntp }}));
const fresh = () => ({{ own: true, ownAddr: "192.168.1.10", peers: {{}}, extra: "", shared: "", poll: "", fallback: "" }});
const a = fresh();
const changed = cc.preselect(a, [...list(1), {{ host: "10.0.0.5", ntp: "none" }}, {{ host: "10.0.0.6", ntp: "off" }}], 8);
const again = cc.preselect(a, [...list(1), {{ host: "10.0.0.5", ntp: "none" }}], 8);
a.peers["192.168.1.20"] = false; a.peersTouched = true;
cc.preselect(a, [...list(1), {{ host: "10.0.0.5", ntp: "ok" }}], 8);
const gone = {{ ...fresh(), peers: {{ "10.0.0.9": true }}, peersTouched: true }};
cc.preselect(gone, list(1), 8);
const many = fresh();
cc.preselect(many, list(16), 8);
const late = {{ ...fresh(), own: false, ownAddr: "" }};
cc.preselect(late, list(16), 8);
Object.assign(late, {{ own: true, ownAddr: "192.168.1.10" }});
console.log(JSON.stringify({{ changed, again, after: a.peers, gone: cc.serverList(gone), many: cc.serverList(many).length,
  late: cc.serverList(late).length }}));
""")
        self.assertTrue(out["changed"])
        self.assertFalse(out["again"])
        self.assertEqual(out["after"], {"192.168.1.20": False})
        self.assertEqual(out["gone"], ["192.168.1.10"])   # entfernter Eintrag bleibt nicht unsichtbar in der Ausgabe
        self.assertEqual(out["many"], 8)
        self.assertEqual(out["late"], 8)   # die eigene Adresse kommt nach der Vorwahl und hat noch Platz


if __name__ == "__main__":
    unittest.main()
