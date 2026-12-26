"""Geräteverwaltung (1.20): Beispielantworten in tests/ui/devices_beispiel.json und die gemeinsamen Funktionen der Oberfläche.

Datei: devices = GET /api/clients/devices, devices_off = dasselbe mit ausgeschalteter Prüfung,
details = {Kennung: GET /api/clients/detail?id=<Kennung>}. Alle Zeiten beziehen sich auf devices.now.
"""

import ipaddress
import json
import re
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_seiten  # noqa: E402 – Grundgerüst ohne eigene Tests

mod = test_seiten.mod
FILE = Path(__file__).resolve().parent / "ui" / "devices_beispiel.json"
RAW = FILE.read_text(encoding="utf-8")
DATA = json.loads(RAW)
DOC_NETS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")]


class BeispielTest(unittest.TestCase):
    def test_jede_art_kommt_vor(self):
        rows = DATA["devices"]["devices"] + DATA["devices_off"]["devices"]
        self.assertEqual({r["check"]["state"] for r in rows if r["check"]}, {"pending", "ok", "error", "unsynced", "stale", "off"})
        self.assertEqual({r["suggestion"]["kind"] for r in rows if r["suggestion"]}, {"move", "changed", "same_address"})
        self.assertIn("v6", {(d["device"]["suggestion"] or {}).get("kind") for d in DATA["details"].values()})
        self.assertTrue(any(d["former"] for d in DATA["details"].values()))

    def test_kennungen_und_verweise(self):
        for answer in (DATA["devices"], DATA["devices_off"]):
            ids = [r["id"] for r in answer["devices"]]
            self.assertEqual(len(ids), len(set(ids)))
            for row in answer["devices"]:
                self.assertRegex(row["id"], r"^((d|own):[0-9a-f]{10}|ip:[0-9a-f.:]+)$")
                if row["suggestion"]:
                    self.assertIn(row["suggestion"]["device"], ids)
        for key, detail in DATA["details"].items():
            self.assertEqual(detail["device"]["id"], key)
            self.assertEqual(detail["address"], detail["device"]["main"])

    def test_nur_beispieladressen_und_keine_mac(self):
        self.assertIsNone(re.search(r"\b[0-9a-f]{2}(:[0-9a-f]{2}){5}\b", RAW, re.I))
        for text in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|2001:[0-9a-f:]+", RAW):
            if text != "127.0.0.1":
                self.assertTrue(any(ipaddress.ip_address(text) in net for net in DOC_NETS), text)


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class OberflaecheTest(test_seiten.NodeTest):
    def test_gemeinsame_funktionen(self):
        out = self.run_js(f"""
import {{ readFileSync }} from "node:fs";
const model = await import({mod("devicemodel.js")});
const dialog = await import({mod("pages/devicedialog.js")});
const {{ renderDetail }} = await import({mod("pages/clientdetail.js")});
const {{ STATES }} = await import({mod("pages/clientstate.js")});
const D = JSON.parse(readFileSync({json.dumps(str(FILE))}, "utf8"));
const urls = [];
const c = ctx({{ data: (key, url) => {{ urls.push(url); return key === "clientdevices" ? D.devices : D.details[decodeURIComponent(url.match(/id=([^&]*)/)?.[1] || "")]; }} }});
const views = model.useDevices(c).devices.map((d) => ({{ id: d.id, href: model.deviceHref(d), ...model.deviceView(d, D.devices.now) }}));
console.log(JSON.stringify({{ views, states: Object.keys(STATES), loading: model.useDevices(ctx()) === undefined,
  pages: Object.keys(D.details).map((id) => text(renderDetail(c, undefined, {{ id }})).length > 0), urls,
  dialog: ["openDevice", "openNewDevice", "openListSettings", "confirmRemove"].map((n) => typeof dialog[n]) }}));
""")
        self.assertTrue(out["loading"])
        self.assertTrue(all(out["pages"]))
        self.assertEqual(out["dialog"], ["function"] * 4)
        self.assertIn("/api/clients/devices", out["urls"])
        self.assertTrue(any(u.startswith("/api/clients/detail?id=d%3A3f9a1c07be&") for u in out["urls"]))
        views = {v["id"]: v for v in out["views"]}
        for view in views.values():
            self.assertIn(view["state"], out["states"])
            self.assertIn(view["offsetFrom"], ("check", "passive", "chrony", None))
            self.assertIsInstance(view["extras"], list)
            self.assertTrue(view["label"])
        self.assertEqual(views["d:3f9a1c07be"]["href"], "#/clients/192.0.2.20")
        self.assertEqual(views["own:3b4c5d6e7f"]["href"], "#/clients/geraet/own%3A3b4c5d6e7f")
        self.assertEqual((views["d:90b1c2d3e4"]["state"], views["d:90b1c2d3e4"]["label"]), ("wrong", "Kamera Hof"))
