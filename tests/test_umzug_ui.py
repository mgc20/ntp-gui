"""Oberfläche des Umzugs (umzug.js) ohne Browser: Texte in beiden Sprachen, Passwort, Dateiart, Karte „Umzug fertig“, Suche.
Den ganzen Weg über echte Dashboards prüft tests/ui/umzug.sh."""

import json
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
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401
from test_ntscert_ui import catalog  # noqa: E402

import umzug  # noqa: E402
import umzugbox  # noqa: E402

REASONS = ["wrong", "secret", "backup", "foreign", "space", "incomplete", "busy", "code", "code_missing", "current_password",
           "newer", "newer_app", "invalid", "apply_unchanged", "apply_restored", "apply_channels", "apply_partial", "no_answer_yet"]


class CatalogTest(unittest.TestCase):
    def test_every_reason_in_both_languages(self):
        for lang in ("de", "en"):
            texts = catalog(lang)
            for key in [*REASONS, "network", "other"]:
                with self.subTest(lang=lang, key=key):
                    self.assertTrue(texts.get(f"umzug.error.{key}"))

    def test_used_keys_exist_and_none_is_left_over(self):
        texts = catalog("de")
        source = "".join((JS / "pages" / f"{name}.js").read_text(encoding="utf-8") for name in ("umzug", "setup", "settings"))
        used = set(re.findall(r'"(umzug\.[\w.]+\w)"', source))
        for key in used:
            with self.subTest(key=key):
                self.assertTrue(key in texts or f"{key}_other" in texts)
        for key in texts:
            if key.startswith("umzug.") and not key.startswith(("umzug.error.", "umzug.count.", "umzug.export.steps.", "umzug.note.", "umzug.value.")):
                with self.subTest(left_over=key):
                    self.assertIn(key, used)

    def test_every_note_of_the_server_in_both_languages(self):
        """Jeder feste Grund aus umzug.py hat einen Text mit genau den Angaben, die der Server mitschickt."""
        source = (ROOT / "app" / "umzug.py").read_text(encoding="utf-8")
        codes = set(re.findall(r'\bnote\("([a-z_]+)"', source)) | {"env_only", "env_missing"}
        self.assertGreater(len(codes), 20)
        sent = {"mqtt_ca": {"file"}, "mail_ca": {"file", "channel"}, "setting_lost": {"label"}, "settings_lost": {"count"},
                "address": {"address"}, "gps": {"device"}, "ptp": {"interface"}, "compose": {"label"}, "extra": {"name"},
                "env_only": {"name", "value", "here"}, "env_missing": {"name", "value"}, "history_days": {"days", "value"},
                "server_ip": {"address"}, "netgps": {"address"}, "place": {"what"}, "history": {"count"}, "lost": {"count"}}
        kinds = [f"lost_{row[0]}" for row in umzug._LISTS]
        for lang in ("de", "en"):
            texts = catalog(lang)
            for code in codes - {"settings"}:          # Hinweise der Einstellungen selbst: nur Servertext
                for key in kinds if code == "lost" else [code]:
                    found = [texts[k] for k in (f"umzug.note.{key}", f"umzug.note.{key}_one", f"umzug.note.{key}_other") if k in texts]
                    with self.subTest(lang=lang, key=key):
                        self.assertTrue(found)
                        for text in found:
                            self.assertEqual(set(re.findall(r"\{(\w+)\}", text)), sent.get(code, set()))

    def test_same_words_as_the_server(self):
        texts = catalog("de")
        for state, text in umzug.APPLY_TEXTS.items():
            self.assertEqual(texts[f"umzug.error.apply_{state}"], text)
        self.assertEqual(texts["umzug.error.invalid"], str(umzug._invalid()))
        for code in ("foreign", "backup", "secret", "wrong"):
            self.assertEqual(texts[f"umzug.error.{code}"], umzugbox.TEXTS[code])


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class LogicTest(unittest.TestCase):
    def run_js(self, body):
        from test_frontend_states import DOM
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dom.mjs").write_text(DOM, encoding="utf-8")
            script = Path(tmp) / "run.mjs"
            head = "".join(f'const {name} = await import({json.dumps((JS / path).as_uri())});\n' for name, path in (
                ("page", "pages/umzug.js"), ("setup", "pages/setup.js"), ("search", "globalsearch.js"),
                ("settings", "pages/settings.js"), ("i18n", "i18n.js")))
            head += f'i18n._setCatalogs({{ de: {(STATIC / "i18n" / "de.json").read_text(encoding="utf-8")} }});\n'
            script.write_text('import "./dom.mjs";\n' + head + body, encoding="utf-8")
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_password_has_the_form_the_server_wants(self):
        out = self.run_js("""
import { webcrypto } from "node:crypto";
const all = Array.from({ length: 200 }, () => page.newSecret(webcrypto));
console.log(JSON.stringify({ all, clean: page.cleanSecret(" abcde–fghjk lmnpq-rstuv "),
  every: page.newSecret({ getRandomValues: (a) => a.map((_, i) => 224 + i) }),
  problems: ["", "abc", "ABCDEFGHJKLMNPQRSTU0", "abcde-fghjk-lmnpq-rstuv"].map(page.secretProblem) }));
""")
        self.assertEqual(len(set(out["all"])), 200)
        for secret in out["all"]:
            self.assertEqual(umzugbox.grouped(umzugbox.clean_secret(secret)), secret)
        self.assertEqual(set("".join(out["all"])) - {"-"}, set(umzugbox.ALPHABET))
        self.assertEqual(out["clean"], "ABCDEFGHJKLMNPQRSTUV")
        self.assertIn("hier stehen 3", out["problems"][1])
        self.assertTrue(out["problems"][0] and out["problems"][2])
        self.assertIsNone(out["problems"][3])

    def test_file_is_recognised_before_the_upload(self):
        head = list(umzugbox._head(umzugbox.MOVE_MAGIC)[:12])
        out = self.run_js(f"console.log(JSON.stringify([{head}, [0x1f, 0x8b, 8], [80, 75], []].map(page.fileKind)));")
        self.assertEqual(out, [None, "backup", "foreign", "foreign"])

    def test_plain_http_is_named_except_on_the_own_machine(self):
        out = self.run_js("""
const at = (protocol, hostname) => page.openLine({ protocol, hostname });
console.log(JSON.stringify([at("http:", "192.0.2.10"), at("http:", "zeit.lan"), at("http:", "127.example.com"), at("https:", "zeit.lan"),
  at("http:", "localhost"), at("http:", "127.0.0.1"), at("http:", "[::1]")]));
""")
        self.assertEqual(out, [True, True, True, False, False, False, False])

    def test_address_step(self):
        out = self.run_js("""
const say = (address, host = "192.0.2.20", more = {}) => page.addressText({ address, ...more }, host);
console.log(JSON.stringify({ ip: say("192.0.2.10"), here: say("192.0.2.10", "192.0.2.10"), v6: say("2001:db8::1", "[2001:db8::1]"),
  name: say("zeit.lan"), tunnel: say("127.0.0.1"), empty: say(""), nts: say("192.0.2.10", "192.0.2.20", { keep_address: true }) }));
""")
        self.assertIn("`192.0.2.10`", out["ip"])
        self.assertIn("Oder", out["ip"])
        self.assertIn("gilt hier schon", out["here"])
        self.assertIn("gilt hier schon", out["v6"])
        for key in ("name", "tunnel", "empty"):
            self.assertNotIn("`", out[key])
        self.assertNotIn("Oder", out["nts"])

    def test_preview_counts_and_leaving(self):
        out = self.run_js("""
const steps = ["form", "preview", "upload", "check", "apply", "finished"];
console.log(JSON.stringify({ some: page.comesAlong({ counts: { devices: 1, days: 0.2, channels: 3, peers: 0 }, login: "anna" }),
  none: page.comesAlong({}), ask: steps.filter((step) => setup.leaveMessage({ umzug: { in: { step } } })) }));
""")
        self.assertEqual(out["some"], ["alle Einstellungen", "1 Gerät", "1 Tag Verlauf", "3 Kanäle für Meldungen", "Login „anna“"])
        self.assertEqual(out["none"], ["alle Einstellungen"])
        self.assertEqual(out["ask"], ["upload", "check", "apply"])

    def test_texts_follow_the_language_and_never_promise_too_much(self):
        english = (STATIC / "i18n" / "en.json").read_text(encoding="utf-8")
        out = self.run_js("""
const lost = { code: "NETWORK" };
const say = () => ({ newer: page.failText({ reason: "newer", values: { app: "1.23.0", version: "1.22.0" }, message: "Server" }),
  note: page.noteText({ code: "env_only", text: "Server", values: { name: "WEB_PORT", value: "8090", here: "8080" } }),
  lost: page.noteText({ code: "lost", text: "Server", values: { what: "channels", count: 2 } }),
  unknown: page.noteText({ code: "settings", text: "Text vom Server" }), upload: page.failText(lost), late: page.lateText(lost),
  number: page.codeProblem("ywud", "YWUD"), short: page.codeProblem("YWU", "YWUD") });
const de = say();
i18n._setCatalogs({ de: GERMAN, en: ENGLISH }, "en");
console.log(JSON.stringify({ de, en: say() }));
""".replace("ENGLISH", english).replace("GERMAN", (STATIC / "i18n" / "de.json").read_text(encoding="utf-8")))
        self.assertEqual(out["de"]["newer"], "Die Datei kommt aus 1.23.0, hier läuft 1.22.0. Aktualisiere zuerst dieses Gerät.")
        self.assertEqual(out["en"]["newer"], "The file comes from 1.23.0, this device runs 1.22.0. Update this device first.")
        self.assertEqual(out["de"]["note"], "WEB_PORT war 8090, hier 8080. Das änderst du nur in der Compose-Datei.")
        self.assertTrue(out["en"]["note"].startswith("WEB_PORT was 8090"))
        self.assertEqual((out["de"]["lost"], out["en"]["lost"]),
                         ("2 Kanäle passten nicht und fehlen.", "2 channels did not fit and are missing."))
        self.assertEqual(out["en"]["unknown"], "Text vom Server")
        self.assertIn("Nichts wurde geändert", out["de"]["upload"])
        self.assertNotIn("Nichts wurde geändert", out["de"]["late"])
        self.assertEqual(out["de"]["number"], "Das ist nur die Nummer. Der Code steht im Log dahinter.")
        self.assertIn("hier stehen 3", out["de"]["short"])

    def test_search_finds_the_move(self):
        out = self.run_js("""
const task = (text) => search.findAll([{ id: "tasks", entries: search.taskEntries() }], text)[0]?.hits[0]?.href;
console.log(JSON.stringify({ tasks: ["umzug", "auf neues gerät umziehen", "neue sd-karte", "umzugsdatei"].map(task),
  setting: settings.search(settings.searchIndex([], {}), "umziehen")[0]?.target }));
""")
        self.assertEqual(out["tasks"], ["#/system/einstellungen?s=sichern&f=umzug"] * 4)
        self.assertEqual(out["setting"], "s-umzug")


if __name__ == "__main__":
    unittest.main()
