"""Dashboard im echten Browser: gleichzeitige Änderungen, Störungen und Zeiten.

Der HTTP-Handler der App läuft lokal; einzelne Antworten werden im Browser verzögert, abgebrochen oder ersetzt.

  * Speichern aus zwei Fenstern: Uhr-Profile und Zeitquellen des anderen Fensters bleiben erhalten; wurde derselbe
    Eintrag geändert, wird nichts überschrieben.
  * Eingaben während des Speicherns und während nachgeladener Daten bleiben stehen, Doppelklicks legen nichts doppelt an.
  * Nach einer gescheiterten Abfrage fragt die Seite von selbst weiter.
  * Diagnose: Serverzeit statt Browseruhr, nur die jüngste Antwort zählt, abgewählte Teile landen nicht im Paket.
  * Zeiten ohne eigene Zone stehen in der Zeitzone des Servers.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "app" / "static" / "js"
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, skip_tool, skip_unless_tool, stop_http_server  # noqa: E402
from test_darstellung_browser import _playwright_ready  # noqa: E402

RAHMEN = r"""
const { chromium } = require("playwright");
const base = process.argv[2];
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
(async () => {
  const browser = await chromium.launch();
  const open = async (hash, opts = {}) => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, ...opts.context });
    const page = await context.newPage();
    page.on("dialog", (dialog) => dialog.accept());
    if (opts.before) await opts.before(page);
    await page.goto(`${base}/#${hash}`);
    if (opts.wait) await page.waitForSelector(opts.wait, { timeout: 60000 });
    return page;
  };
  const get = async (path) => (await fetch(base + path)).json();
  const post = async (path, body) => {
    const r = await fetch(base + path, { method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error(`${path}: ${r.status} ${await r.text()}`);
    return r.json();
  };
  const setting = async (key) => (await get("/api/settings")).fields.find((f) => f.key === key).value;
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  const seen = (page, text) => page.waitForFunction((t) => document.body.textContent.includes(t), text, { timeout: 15000 });
  try {
    const out = await (async () => { /*SZENE*/ })();
    console.log(JSON.stringify(out));
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e.stack || String(e)); process.exit(2); });
"""


@skip_unless_tool(_playwright_ready(), "Node mit Playwright nicht vorhanden")
class BrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import onboarding  # noqa: PLC0415 – erst hier, damit der Skip ohne App-Import auskommt
        import server  # noqa: PLC0415

        os.makedirs(os.environ["NTPGUI_DATA_DIR"], exist_ok=True)
        onboarding.action("never")   # sonst öffnet der erste Aufruf den Assistenten
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        import store  # noqa: PLC0415

        stop_http_server(cls.httpd)
        store.close_all()

    def szene(self, body: str):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "szene.cjs"
            script.write_text(RAHMEN.replace("/*SZENE*/", body), encoding="utf-8")
            url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
            result = subprocess.run(["node", str(script), url], capture_output=True, text=True, timeout=120)
        if result.returncode == 2 and "Executable doesn't exist" in result.stderr:
            skip_tool(self, "Playwright-Browser nicht installiert")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])


class SpeichernTest(BrowserTest):
    def test_profile_des_anderen_fensters_bleiben(self):
        out = self.szene(r"""
await post("/api/settings", { changes: { clock_profiles: {} } });
const page = await open("/uhr/anzeigen", { wait: "#displays-save" });
const save = async (name, title) => { await page.fill("#displays-name", name); await page.fill("#displays-title", title);
  await page.click("#displays-save"); };
await post("/api/settings", { changes: { clock_profiles: { regie: { title: "Regie", params: {} } } } });
await save("foyer", "Foyer");
await seen(page, "Profil „foyer“ gespeichert");
const both = Object.keys(await setting("clock_profiles")).sort();
// Dasselbe Profil anderswo geändert: erst melden, erst beim zweiten Mal überschreiben.
await page.waitForFunction(() => document.querySelectorAll(".link-profile").length === 2);
const profiles = await setting("clock_profiles");
await post("/api/settings", { changes: { clock_profiles: { ...profiles, foyer: { title: "Eingang", params: {} } } } });
await save("foyer", "Halle");
await seen(page, "wurde inzwischen anderswo geändert");
const kept = (await setting("clock_profiles")).foyer.title;
await page.waitForFunction(() => [...document.querySelectorAll(".link-profile")].some((n) => n.textContent.includes("Eingang")));
await save("foyer", "Halle");
await page.waitForFunction(() => [...document.querySelectorAll(".link-profile")].some((n) => n.textContent.includes("Halle")));
return { both, kept, end: await setting("clock_profiles") };
""")
        self.assertEqual(out["both"], ["foyer", "regie"])
        self.assertEqual(out["kept"], "Eingang")
        self.assertEqual({k: v["title"] for k, v in out["end"].items()}, {"foyer": "Halle", "regie": "Regie"})

    def test_quellen_des_anderen_fensters_bleiben(self):
        out = self.szene(r"""
const source = (type, host, more = {}) => ({ type, host, nts: false, prefer: false, noselect: false, options: "", ...more });
const pool = source("pool", "pool.ntp.org");
await post("/api/settings", { changes: { ntp_sources: [pool] } });
// Einrichtung: Vorlage übernehmen
let page = await open("/system/einrichtung/quellen", { wait: ".setup-presets .chip" });
await page.click(".setup-presets .chip >> nth=0");
await post("/api/settings", { changes: { ntp_sources: [pool, source("server", "zeit.example.org")] } });
await page.click(".setup-apply .button.primary");
await seen(page, "Diese Änderungen bleiben.");
await page.waitForFunction(() => !document.querySelector(".setup-apply"));
const setup = (await setting("ntp_sources")).map((s) => s.host);
await page.context().close();
// Einstellungen: eine Zeile ändern, während anderswo eine dazukommt
await post("/api/settings", { changes: { ntp_sources: [pool] } });
page = await open("/system/einstellungen?s=quellen", { wait: ".src-editor-row" });
const prefer = page.locator('.src-editor-row input[aria-label="bevorzugen"]').first();
await prefer.check({ force: true });
await post("/api/settings", { changes: { ntp_sources: [pool, source("server", "zeit.example.org")] } });
await page.click(".save-bar .button.primary");
await page.waitForFunction(() => document.querySelectorAll(".src-editor-row").length === 2);
const merged = (await setting("ntp_sources")).map((s) => [s.host, s.prefer]);
// Dieselbe Quelle auf beiden Seiten geändert
await page.locator('.src-editor-row input[aria-label="bevorzugen"]').first().uncheck({ force: true });
await post("/api/settings", { changes: { ntp_sources: [{ ...pool, prefer: true, options: "maxpoll 8" }, source("server", "zeit.example.org"), source("server", "zeit2.example.org")] } });
await page.click(".save-bar .button.primary");
await page.waitForSelector(".settings-save-notice");
await page.waitForFunction(() => document.querySelectorAll(".src-editor-row").length === 3);
const clash = await setting("ntp_sources");
return { setup, merged, notice: await page.textContent(".settings-save-notice"), clash: clash.map((s) => [s.host, s.prefer]),
  rows: await page.locator(".src-editor-row").count(), bar: await page.isVisible(".save-bar") };
""")
        self.assertIn("zeit.example.org", out["setup"])
        self.assertIn("ptbtime1.ptb.de", out["setup"])
        self.assertEqual(out["merged"], [["pool.ntp.org", True], ["zeit.example.org", False]])
        self.assertIn("anderswo geändert", out["notice"])
        self.assertEqual(out["clash"], [["pool.ntp.org", True], ["zeit.example.org", False], ["zeit2.example.org", False]])
        self.assertEqual(out["rows"], 3, "der Entwurf enthält auch die Quelle aus dem anderen Fenster")
        self.assertTrue(out["bar"])

    def test_weitertippen_waehrend_des_speicherns(self):
        out = self.szene(r"""
const page = await open("/system/einstellungen?s=web", { wait: "#f-web_title" });
await page.route("**/api/settings", async (route) => { if (route.request().method() === "POST") await sleep(1500); await route.continue(); });
await page.fill("#f-web_title", "Titel A");
await page.click(".save-bar .button.primary");
await sleep(500);
await page.fill("#f-web_title", "Titel AB");
await page.fill("#f-web_refresh_seconds", "9");
await seen(page, "Gespeichert");
await sleep(1500);
const first = { title: await page.inputValue("#f-web_title"), refresh: await page.inputValue("#f-web_refresh_seconds"),
  bar: await page.isVisible(".save-bar"), saved: await setting("web_title") };
await page.click(".save-bar .button.primary");
await page.waitForFunction(() => document.querySelector(".save-bar").hidden, null, { timeout: 10000 });
return { first, end: [await setting("web_title"), await setting("web_refresh_seconds")] };
""")
        self.assertEqual(out["first"], {"title": "Titel AB", "refresh": "9", "bar": True, "saved": "Titel A"})
        self.assertEqual(out["end"], ["Titel AB", 9])

    def test_kaestchen_hin_und_zurueck_ist_keine_aenderung(self):
        out = self.szene(r"""
const page = await open("/system/einstellungen?s=quellen", { wait: ".src-editor-row" });
const box = page.locator('.src-editor-row input[type="checkbox"]').first();
const was = await box.isChecked();
await box.setChecked(!was, { force: true });
const changed = await page.isVisible(".save-bar");
await box.setChecked(was, { force: true });
return { changed, back: await page.isVisible(".save-bar") };
""")
        self.assertEqual(out, {"changed": True, "back": False})

    def test_eigenes_speichern_ist_kein_konflikt(self):
        out = self.szene(r"""
await post("/api/settings", { changes: { web_refresh_seconds: 5 } });
const page = await open("/system/einstellungen?s=web", { wait: "#f-web_refresh_seconds" });
await page.route("**/api/settings", async (route) => { if (route.request().method() === "POST") await sleep(800); await route.continue(); });
const saved = async (value) => { for (let i = 0; i < 60 && (await setting("web_refresh_seconds")) !== value; i += 1) await sleep(100);
  return setting("web_refresh_seconds"); };
await page.fill("#f-web_refresh_seconds", "9");
await page.click(".save-bar .button.primary");
await sleep(200);
await page.click("#f-web_refresh_seconds");   // das Feld behält den Fokus, neu gezeichnet wird erst danach
await seen(page, "Gespeichert");
await sleep(1500);
await page.fill("#f-web_refresh_seconds", "12");
await page.click(".save-bar .button.primary");
const second = await saved(12);
// Während des Speicherns auf den alten Wert zurückgestellt: bleibt eine Änderung
await page.waitForFunction(() => document.querySelector(".save-bar").hidden);
await page.fill("#f-web_refresh_seconds", "15");
await page.click(".save-bar .button.primary");
await sleep(200);
await page.fill("#f-web_refresh_seconds", "12");
await saved(15);
await page.waitForFunction(() => !document.querySelector(".save-bar").hidden);
await sleep(1000);
await page.click(".save-bar .button.primary");
return { second, back: await saved(12), notice: await page.locator(".settings-save-notice").count() };
""")
        self.assertEqual(out, {"second": 12, "back": 12, "notice": 0})

    def test_klick_waehrend_des_speicherns_zaehlt(self):
        out = self.szene(r"""
await post("/api/settings", { changes: { web_refresh_seconds: 5 } });
const page = await open("/system/einstellungen?s=web", { wait: "#f-web_refresh_seconds" });
let slow = false;
await page.route("**/api/settings", async (route) => { if (slow && route.request().method() === "GET") await sleep(2000); await route.continue(); });
slow = true;
await page.fill("#f-web_refresh_seconds", "9");
await page.click(".save-bar .button.primary");
await sleep(700);
await page.fill("#f-web_refresh_seconds", "12");
await page.click(".save-bar .button.primary");
for (let i = 0; i < 80 && (await setting("web_refresh_seconds")) !== 12; i += 1) await sleep(100);
return await setting("web_refresh_seconds");
""")
        self.assertEqual(out, 12)

    def test_nachlesen_nach_dem_speichern_wird_nachgeholt(self):
        out = self.szene(r"""
await post("/api/settings", { changes: { web_title: "Alt" } });
const page = await open("/system/einstellungen?s=web", { wait: "#f-web_title" });
let fail = false;
await page.route("**/api/settings", async (route) => {
  if (route.request().method() === "POST") { await route.continue(); fail = true; return; }
  if (fail) { fail = false; return route.abort(); }
  return route.continue();
});
await page.fill("#f-web_title", "Neu ");
await page.click(".save-bar .button.primary");
await seen(page, "Gespeichert");
await page.waitForFunction(() => document.querySelector("#f-web_title").value === "Neu", null, { timeout: 15000 });
await page.fill("#f-web_title", "Neuer");
await page.click(".save-bar .button.primary");
for (let i = 0; i < 50 && (await setting("web_title")) !== "Neuer"; i += 1) await sleep(100);
return { title: await setting("web_title"), notice: await page.locator(".settings-save-notice").count() };
""")
        self.assertEqual(out, {"title": "Neuer", "notice": 0})

    def test_zurueckgestelltes_feld_ist_kein_entwurf(self):
        out = self.szene(r"""
await post("/api/settings", { changes: { web_refresh_seconds: 5 } });
const page = await open("/system/einstellungen?s=web", { wait: "#f-web_refresh_seconds" });
await page.fill("#f-web_refresh_seconds", "7");
await page.fill("#f-web_refresh_seconds", "5");
await page.fill("#f-web_title", "Zeitserver München");
await page.click(".save-bar .button.primary");
await page.waitForFunction(() => document.querySelector(".save-bar").hidden);
await post("/api/settings", { changes: { web_refresh_seconds: 20 } });
await page.evaluate(() => { location.hash = "#/hilfe"; });
await sleep(300);
await page.evaluate(() => { location.hash = "#/system/einstellungen?s=web"; });
await page.waitForSelector("#f-web_refresh_seconds");
await sleep(1500);
return { shown: await page.inputValue("#f-web_refresh_seconds"), bar: await page.isVisible(".save-bar") };
""")
        self.assertEqual(out, {"shown": "20", "bar": False})

    def test_ueberholte_antwort_bleibt_nicht_stehen(self):
        out = self.szene(r"""
const visit = async (page) => {
  await page.evaluate(() => { location.hash = "#/hilfe"; });
  await sleep(300);
  await page.evaluate(() => { location.hash = "#/system/einstellungen?s=web"; });
  await page.waitForSelector("#f-web_title");
};
// Die erste Antwort nach dem Zurückkehren wird sofort gelesen, kommt aber erst drei Sekunden später an.
const start = async () => {
  await post("/api/settings", { changes: { web_title: "Start" } });
  const page = await open("/system/einstellungen?s=web", { wait: "#f-web_title" });
  const slow = { held: false, done: false };
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() !== "GET" || slow.held) return route.continue();
    slow.held = true;
    const answer = await route.fetch();
    await sleep(3000);
    await route.fulfill({ response: answer });
    slow.done = true;
  });
  await visit(page);
  while (!slow.held) await sleep(20);
  await sleep(300);
  return { page, slow };
};
const end = async ({ page, slow }) => {
  while (!slow.done) await sleep(50);
  await sleep(1500);
  const title = await page.inputValue("#f-web_title");
  await page.context().close();
  return title;
};
const own = await start();
await own.page.fill("#f-web_title", "Neu");
await own.page.click(".save-bar .button.primary");
await seen(own.page, "Gespeichert");
const saved = await end(own);
const other = await start();
await post("/api/settings", { changes: { web_title: "Anderswo" } });
await visit(other.page);
return { saved, other: await end(other) };
""")
        self.assertEqual(out, {"saved": "Neu", "other": "Anderswo"})

    def test_profil_gleich_noch_einmal_speichern(self):
        out = self.szene(r"""
await post("/api/settings", { changes: { clock_profiles: {} } });
const page = await open("/uhr/anzeigen", { wait: "#displays-save" });
await page.route("**/api/status", async (route) => { await sleep(1000); await route.continue(); });
const title = async () => (await setting("clock_profiles")).foyer?.title;
const save = async (text) => {
  await page.fill("#displays-name", "foyer");
  await page.fill("#displays-title", text);
  await page.focus("#displays-load");   // hält das Neuzeichnen zurück
  await page.evaluate(() => document.querySelector("#displays-save").click());
  for (let i = 0; i < 30 && (await title()) !== text; i += 1) await sleep(100);
  await sleep(300);
  return title();
};
const list = [await save("A"), await save("B"), await save("C")];
return { list, warned: (await page.textContent("body")).includes("anderswo geändert") };
""")
        self.assertEqual(out, {"list": ["A", "B", "C"], "warned": False})

    def test_doppelklick_legt_nichts_doppelt_an(self):
        out = self.szene(r"""
const slow = async (route) => { if (route.request().method() === "POST") await sleep(400); await route.continue(); };
let page = await open("/system/einstellungen?s=api", { wait: '[aria-label="Name des Schlüssels"]' });
await page.route("**/api/apikeys", slow);
await page.fill('[aria-label="Name des Schlüssels"]', "doppelt");
await page.dblclick('button:text-is("Schlüssel anlegen")');
await page.waitForSelector(".apikey-new");
await sleep(800);
const keys = (await get("/api/apikeys")).keys.filter((k) => k.name === "doppelt").length;
const again = await page.isEnabled('button:text-is("Schlüssel anlegen")');
await page.context().close();
page = await open("/system/benachrichtigungen", { wait: 'button:text-is("+ Kanal")' });
await page.route("**/api/notify/channels", slow);
await page.click('button:text-is("+ Kanal")');
await page.click('#notify-editor .notify-more summary');
await page.fill('#notify-editor input[aria-label="Name"]', "doppelt");
await page.fill('#notify-editor input[aria-label="Adresse"]', "http://192.168.1.9");
await page.fill('#notify-editor input[aria-label="Thema"]', "zeitserver");
await page.dblclick('button:text-is("Nur anlegen")');
await page.waitForSelector("#notify-editor", { state: "detached" });
await sleep(800);
return { keys, again, channels: (await get("/api/notify")).channels.filter((c) => c.name === "doppelt").length };
""")
        self.assertEqual(out, {"keys": 1, "again": True, "channels": 1})

    def test_passwort_bleibt_bei_nachgeladenen_daten(self):
        out = self.szene(r"""
let late = false;
const page = await open("/system/einstellungen?s=auth", { wait: '[aria-label="Passwort"]', before: (p) =>
  p.route("**/api/devices", async (route) => { await sleep(2500); late = true; await route.continue(); }) });
await page.fill('[aria-label="Passwort"]', "nur-ein-beispiel");
await page.fill('[aria-label="Name des Schlüssels"]', "Haus");
while (!late) await sleep(50);
await sleep(700);
const kept = [await page.inputValue('[aria-label="Passwort"]'), await page.inputValue('[aria-label="Name des Schlüssels"]')];
const stored = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }).includes("nur-ein-beispiel"));
await page.evaluate(() => { location.hash = "#/hilfe"; });
await sleep(300);
await page.evaluate(() => { location.hash = "#/system/einstellungen?s=auth"; });
await page.waitForSelector('[aria-label="Passwort"]');
return { kept, stored, after: await page.inputValue('[aria-label="Passwort"]') };
""")
        self.assertEqual(out, {"kept": ["nur-ein-beispiel", "Haus"], "stored": False, "after": ""})


class StoerungTest(BrowserTest):
    def test_seiten_fragen_nach_einem_fehler_weiter(self):
        out = self.szene(r"""
const run = async (hash, path, error, good) => {
  let count = 0;
  const page = await open(hash, { before: (p) => p.route(`**${path}`, (route) => { count += 1; return count === 1 ? route.abort() : route.continue(); }) });
  await seen(page, error);
  await page.waitForSelector(good, { timeout: 12000 });
  await page.context().close();
  return count;
};
return [await run("/system/einstellungen", "/api/settings", "Neuer Versuch läuft", ".settings-tabs"),
  await run("/system/benachrichtigungen", "/api/notify", "Konnte die Kanäle nicht laden", 'button:text-is("+ Kanal")'),
  await run("/system/instanzen", "/api/peers", "NETWORK", ".peer-empty")];
""")
        self.assertEqual(out, [2, 2, 2])

    def test_gescheiterte_hintergrundabfrage_behaelt_den_stand(self):
        out = self.szene(r"""
let fail = false, failed = 0;
const page = await open("/system/instanzen", { wait: ".peer-empty", before: (p) => p.route("**/api/peers", (route) => {
  if (fail) { failed += 1; return route.abort(); } return route.continue(); }) });
fail = true;
for (let i = 0; i < 200 && !failed; i += 1) await sleep(100);
await sleep(500);
return { failed: failed > 0, still: await page.locator(".peer-empty").count(), error: await page.locator(".notice").count() };
""")
        self.assertEqual(out, {"failed": True, "still": 1, "error": 0})


class DiagnoseTest(BrowserTest):
    def test_aufzeichnung_nach_stoerung_wieder_startbar(self):
        out = self.szene(r"""
let count = 0;
const page = await open("/system/diagnose", { wait: 'button:text-is("Aufzeichnung starten")', before: (p) =>
  p.route("**/api/recording", (route) => { count += 1; return count === 1 ? route.abort() : json(route, { active: false }); }) });
await seen(page, "Zustand nicht abrufbar");
const button = page.locator('button:text-is("Aufzeichnung starten")');
const during = await button.isEnabled();
await seen(page, "keine Aufzeichnung");
return { during, after: await button.isEnabled() };
""")
        self.assertEqual(out, {"during": True, "after": True})

    def test_paket_enthaelt_nichts_abgewaehltes(self):
        out = self.szene(r"""
const urls = [];
const page = await open("/system/diagnose", { wait: 'button:text-is("Herunterladen")', before: async (p) => {
  await p.route("**/api/diagnostics/preview?*", async (route) => { urls.push(route.request().url()); await sleep(1500);
    await json(route, { ok: true, reuse: "r1", sections: [], content: {}, removed: {} }); });
  await p.route("**/api/diagnostics/bundle?*", (route) => { urls.push(route.request().url()); return route.fulfill({ status: 200, body: "x" }); });
} });
const box = page.locator(".diag-options input").first();
await box.check({ force: true });
await page.click('button:text-is("Herunterladen")');
await sleep(300);
const locked = await box.isDisabled();
// Seite verlassen, zurückkommen und dort abwählen
await page.evaluate(() => { location.hash = "#/hilfe"; });
await sleep(200);
await page.evaluate(() => { location.hash = "#/system/diagnose"; });
await page.waitForSelector(".diag-options input", { state: "attached" });
await box.uncheck({ force: true });
await seen(page, "Nicht gespeichert: Die Auswahl hat sich");
await sleep(300);
const bundles = urls.filter((u) => u.includes("/bundle")).length;
await page.click('button:text-is("Herunterladen")');
await seen(page, "Diagnosepaket gespeichert");
return { locked, bundles, last: urls.at(-1).includes("clients=0"), free: await box.isEnabled() };
""")
        self.assertEqual(out, {"locked": True, "bundles": 0, "last": True, "free": True})

    def test_ereignisse_nach_serveruhr(self):
        out = self.szene(r"""
let since = null;
const page = await open("/system/diagnose", { before: async (p) => {
  await p.addInitScript(() => { const now = Date.now.bind(Date); Date.now = () => now() + 2 * 86400e3; });
  await p.route("**/api/events?*", (route) => { since = Number(new URL(route.request().url()).searchParams.get("since")); return json(route, { events: [] }); });
}, wait: ".diag-event-filters" });
while (since === null) await sleep(50);
return Math.round(Date.now() / 1000 - since);
""")
        self.assertAlmostEqual(out, 86400, delta=30)

    def test_nur_die_juengste_antwort_zaehlt(self):
        out = self.szene(r"""
const event = (title) => ({ events: [{ t: Math.floor(Date.now() / 1000), level: "info", kind: "service", title }] });
const asked = [];
const page = await open("/system/diagnose", { wait: ".diag-event-filters", before: async (p) => {
  await p.route("**/api/events?*", async (route) => {
    const range = Date.now() / 1000 - Number(new URL(route.request().url()).searchParams.get("since"));
    if (range > 20 * 86400) { await sleep(1500); await json(route, event("dreissig Tage")); } else await json(route, event("ein Tag"));
  });
  await p.route("**/api/logs?*", async (route) => {
    const q = new URL(route.request().url()).searchParams.get("q") || "";
    asked.push(q);
    if (q === "chr") await sleep(1500);
    await json(route, { lines: [{ n: 1, level: "info", text: `Treffer <${q}>` }], total: 1 });
  });
} });
await seen(page, "ein Tag");
await page.locator('label:has-text("automatisch aktualisieren") input').uncheck({ force: true });
await page.click('button:text-is("30 Tage")');
await page.click('button:text-is("24 h")');
await page.fill('[aria-label="Log filtern"]', "chr");
await sleep(600);
await page.fill('[aria-label="Log filtern"]', "chrony");
await sleep(2500);
return { events: await page.textContent(".diag-events"), log: await page.textContent(".diag-log"), asked: asked.filter(Boolean) };
""")
        self.assertIn("ein Tag", out["events"])
        self.assertNotIn("dreissig Tage", out["events"])
        self.assertIn("Treffer <chrony>", out["log"])
        self.assertEqual(out["asked"], ["chr", "chrony"])


class ZeitzoneTest(BrowserTest):
    def test_zeiten_ohne_zone_folgen_dem_server(self):
        out = self.szene(r"""
const page = await open("/system/instanzen", { context: { timezoneId: "America/New_York" }, before: async (p) => {
  await p.route("**/api/status", async (route) => { const r = await route.fetch(); const body = await r.json();
    Object.assign(body.system, { tz_name: "Europe/Berlin", utc_offset: 7200 }); await json(route, body); });
  await p.route("**/api/peers", (route) => json(route, { limits: {}, peers: [{ id: "a", name: "Zweiter", url: "http://192.168.1.9:8080",
    alias: "p1", status: { state: "error", error: "aus", last_ok: 1783000000 } }] }));
}, wait: ".peer-tile" });
return { tile: await page.textContent(".peer-tile"), fmt: await page.evaluate(async () => {
  const util = await import("/static/js/util.js");
  return [util.fmtDate(1783000000), util.fmtTime(1783000000, false), util.fmtDate(1783000000, { utc: true }), util.fmtDate("2026-11-08")];
}) };
""")
        self.assertIn("15:46:40", out["tile"])   # Browser in New York: 09:46:40
        self.assertEqual(out["fmt"], ["02.07.26, 15:46", "15:46", "02.07.26, 13:46", "08.11.26"])


del BrowserTest   # nur Grundlage, enthält selbst keine Tests

if __name__ == "__main__":
    unittest.main()
