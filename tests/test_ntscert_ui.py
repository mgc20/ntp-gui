"""Oberfläche „Zertifikat für NTS“ (ntscert.js) ohne Browser: Jeder Zustand und jeder Grund der API hat einen eigenen Satz in
beiden Sprachen, die Suche der Einstellungen findet den Block, der Konfigurator nennt die Datei nur, wo sie hilft.
Aussehen und Bedienung prüft tests/ui/ntszertifikat.sh."""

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

import settings  # noqa: E402

STATES = ["off", "name_missing", "waiting_clock", "creating", "ok", "name_changed"]
ERRORS = ["no_volume", "ca_untrusted", "ca_broken", "ca_missing", "too_often", "stale", "renew_overdue", "clock_unsynced", "failed"]
FOUND = ["ok", "no_key", "key_mismatch", "key_encrypted", "unreadable", "expired", "chain_missing", "name_mismatch", "outside", "dangling"]
FAILS = ["name_missing", "source_fixed", "config_locked", "stale_scan", "password_required"]


def flat(node, prefix=""):
    for key, value in node.items():
        if isinstance(value, dict):
            yield from flat(value, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}", value


def catalog(lang):
    return dict(flat(json.loads((STATIC / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))))


class CatalogTest(unittest.TestCase):
    def test_every_state_and_reason_in_both_languages(self):
        want = [f"nts_cert.state.{s}" for s in [*STATES, "waiting_no_source", "fixed_env", "fixed_config", "fixed_locked", "custom"]]
        want += [f"nts_cert.error.{r}" for r in ERRORS] + [f"nts_cert.reason.{r}" for r in FOUND] + [f"nts_cert.fail.{r}" for r in FAILS]
        for lang in ("de", "en"):
            texts = catalog(lang)
            for key in want:
                with self.subTest(lang=lang, key=key):
                    self.assertTrue(texts.get(key))

    def test_used_keys_exist_and_no_key_is_left_over(self):
        texts = catalog("de")
        source = "".join((JS / "pages" / name).read_text(encoding="utf-8") for name in ("ntscert.js", "settings.js"))
        used = set(re.findall(r'"(nts_cert\.[\w.]+)"', source))
        for key in used:
            with self.subTest(key=key):
                self.assertTrue(key in texts or f"{key}_other" in texts)
        for key in texts:
            if key.startswith("nts_cert.") and not key.startswith(("nts_cert.error.", "nts_cert.reason.", "nts_cert.fail.")):
                with self.subTest(left_over=key):
                    self.assertIn(re.sub(r"_(one|other)$", "", key), used)

    def test_handbook_lists_every_nts_variable(self):
        text = (ROOT / "docs" / "handbuch" / "nts.md").read_text(encoding="utf-8")
        for key in ("nts_own_ca", "nts_server_enable", "nts_server_cert", "nts_server_key", "nts_server_name", "nts_server_port"):
            name = settings.FIELDS[key]["env"]
            name = name if isinstance(name, str) else name[0]
            with self.subTest(name=name):
                self.assertRegex(text, rf"(?m)^\| .*`{name}`.*\|")

    def test_handbook_lists_every_reason(self):
        text = (ROOT / "docs" / "handbuch" / "api.md").read_text(encoding="utf-8")
        for reason in FAILS:
            with self.subTest(reason=reason):
                self.assertIn(f"`{reason}`", text)

    def test_compose_files_name_the_port(self):
        for name in ("docker-compose.yml", "docker-compose.gps.yml"):
            with self.subTest(file=name):
                self.assertIn('      # - "4460:4460/tcp"  # nur mit NTS-Server\n', (ROOT / name).read_text(encoding="utf-8"))


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class LogicTest(unittest.TestCase):
    def run_js(self, body):
        from test_frontend_states import DOM
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dom.mjs").write_text(DOM, encoding="utf-8")
            script = Path(tmp) / "run.mjs"
            head = "".join(f'const {name} = await import({json.dumps((JS / path).as_uri())});\n' for name, path in (
                ("page", "pages/ntscert.js"), ("conf", "pages/clientconf.js"), ("settings", "pages/settings.js"),
                ("i18n", "i18n.js"), ("help", "help.js"), ("inst", "pages/instances.js")))
            head += f'i18n._setCatalogs({{ de: {(STATIC / "i18n" / "de.json").read_text(encoding="utf-8")} }});\n'
            script.write_text('import "./dom.mjs";\n' + head + body, encoding="utf-8")
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_tones_and_reasons(self):
        out = self.run_js(f"""
const own = (state, reason = null) => page.stateLine({{ source: "own", state, reason, names: ["alt.example.com"], not_after: 1, renew_at: 1 }});
console.log(JSON.stringify({{
  tones: Object.fromEntries({json.dumps(STATES)}.map((s) => [s, own(s).tone])),
  noSource: own("waiting_clock", "no_source").tone,
  errors: {json.dumps(ERRORS + ["ganz_neu"])}.map((r) => own("error", r).tone),
  others: ["files", "none", "custom"].map((source) => page.stateLine({{ source, state: null }})),
  fixed: [page.fixedText({{ fixed: null }}) === null, page.fixedText({{ fixed: "env" }}) !== page.fixedText({{ fixed: "config" }}), page.fixedText({{ fixed: "locked" }})?.includes("chmod 755")],
  fails: {json.dumps(FAILS)}.map((reason) => page.failText({{ reason, message: "vom Server" }})),
  peer: inst.ntsState({{ problem: "own_ca" }}),
  unknown: page.failText({{ reason: "ganz_neu", message: "vom Server" }}),
}}));
""")
        self.assertEqual(out["tones"], {"off": "muted", "name_missing": "warn", "waiting_clock": "muted", "creating": "muted",
                                        "ok": "good", "name_changed": "warn"})
        self.assertEqual(out["noSource"], "warn")
        self.assertEqual(set(out["errors"]), {"crit"})
        self.assertEqual(out["others"], [None, None, None])
        self.assertEqual(out["fixed"], [True, True, True])
        self.assertNotIn("vom Server", out["fails"])
        self.assertEqual(out["unknown"], "vom Server")
        self.assertEqual(out["peer"], {"tone": "muted", "text": "eigene Stelle, von hier nicht prüfbar"})

    def test_configurator_notes(self):
        out = self.run_js("""
const e = (id, notes = []) => ({ id, notes });
console.log(JSON.stringify({
  chrony: conf.ownCaNotes(e("chrony"), true), secure: conf.ownCaNotes(e("ansible"), false),
  said: conf.ownCaNotes(e("cloudinit", ["Ergänze nocerttimecheck 1."]), true),
  dhcp: conf.ownCaNotes(e("dhcp"), true), windows: conf.ownCaNotes(e("windows", ["Windows kann kein NTS."]), true) }));
""")
        self.assertEqual(out["chrony"], {"above": ["nts_ca"], "check": True, "below": ["nts_multi", "nts_no_rtc"]})
        self.assertFalse(out["secure"]["check"])
        self.assertEqual(out["said"]["below"], ["nts_multi"])
        self.assertEqual(out["dhcp"], {"above": ["nts_plain"], "check": False, "below": []})
        self.assertEqual(out["windows"]["above"], [])

    def test_search_leads_to_the_block(self):
        fields = [f for f in settings.public_schema()["fields"] if f["key"] != "nts_own_ca"]
        field = {**next(f for f in fields if f["key"] == "nts_server_enable"), "key": "nts_own_ca", "label": "Zertifikat selbst erzeugen",
                 "env": "NTS_OWN_CA"}
        out = self.run_js(f"""
const target = (fields, q) => settings.search(settings.searchIndex(fields, help.HELP), q).filter((e) => e.id === "nts_own_ca").map((e) => e.target);
const all = {json.dumps([*fields, field])};
console.log(JSON.stringify({{ hits: ["NTS_OWN_CA", "zertifizierungsstelle", "selbst erzeugen", "reverse proxy"].map((q) => target(all, q)),
  old: target(all.filter((f) => f.key !== "nts_own_ca"), "zertifizierungsstelle") }}));
""")
        self.assertEqual(out["hits"], [["s-nts-zertifikat"]] * 4)
        self.assertEqual(out["old"], [])


if __name__ == "__main__":
    unittest.main()
