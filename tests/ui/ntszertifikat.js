// Rundgang „Zertifikat für NTS“ (1.21) – gestartet von ntszertifikat.sh mit einem echten Testserver.
//
// /api/nts/* und das Feld nts_own_ca im Schema kommen aus festen Antworten, alles andere vom Server. https wird über
// einen erfundenen Namen nachgestellt, dessen Anfragen der Rundgang an den Testserver weitergibt.
// Geprüft bei 390 und 1280 px, hell und dunkel:
//  * jede Quelle, jeder Zustand, jeder Grund, jede Sperre: Satz als Text, keine rohen Schlüssel, keine Überbreite,
//  * http: Befehle statt Fingerabdruck, https: Fingerabdruck; „Neu ausstellen“ ohne Passwort-Anmeldung aus, mit Satz,
//  * Suche: noch nie, leer, voll mit jedem Grund, gekürzt, traefik, Zeitüberschreitung; „Dieses nutzen“ nur bei brauchbaren,
//  * schreibgeschützt und ohne Verwaltungsrecht: kein Knopf, ein Satz,
//  * Erzeugen, Auswählen, Suchen, Neu ausstellen, Ausschalten: Anfrage und Rückfrage, Abbrechen schickt nichts, Fehlergründe,
//  * Bedienung mit der Tastatur, Fokus bleibt nach dem Neuzeichnen, jeder Knopf hat einen Namen, Tippflächen ≥ 24 px,
//  * Konfigurator: Hinweise und Befehle über den Blöcken; ein Server ohne nts_own_ca zeigt keine Karte.
// Aufruf: node tests/ui/ntszertifikat.js <Basis>
const { chromium } = require("playwright");
const { openContext, darkFindings } = require("./dunkel");

const BASE = process.argv[2];
const SECURE = "https://zeit.example.com";
const SHOTS = process.env.TOUR_SHOTS || "";
const MODES = [];
for (const theme of ["light", "dark"]) for (const [width, height] of [[390, 844], [1280, 900]]) MODES.push({ width, height, theme });

const NOW = Math.floor(Date.now() / 1000);
const DAY = 86400;
const CA = { not_after: NOW + 3000 * DAY, fingerprint: Array(32).fill("AB").join(":") };
const own = (state, reason = null, extra = {}) => ({ enabled: true, source: "own", fixed: null, name: "zeit.example.com", state, reason,
  names: ["zeit.example.com"], not_after: NOW + 90 * DAY, renew_at: NOW + 60 * DAY, ca: CA, readonly: false, can_replace: true, ...extra });
const plain = (source, extra = {}) => ({ enabled: source !== "none", source, fixed: null, name: "zeit.example.com", state: null, reason: null,
  names: [], not_after: null, renew_at: null, ca: null, readonly: false, can_replace: true, ...extra });
const EMPTY = { scanned: null, truncated: false, traefik: false, items: [] };
const REASONS = { ok: "Passt", no_key: "Kein Schlüssel dabei", key_mismatch: "Schlüssel passt nicht dazu", key_encrypted: "Schlüssel hat ein Passwort",
  unreadable: "Nicht lesbar", expired: "Abgelaufen", chain_missing: "Zwischenzertifikat fehlt", name_mismatch: "Gilt nicht für den Namen zeit.example.com",
  outside: "Verweist auf einen Ordner, der nicht erlaubt ist", dangling: "Verweis ins Leere" };
const FULL = { scanned: NOW - 60, truncated: true, traefik: true, items: Object.keys(REASONS).map((reason, id) => ({ id,
  cert: `/certs/live/ein-ziemlich-langer-ordnername-fuer-den-umbruch-${id}/fullchain.pem`, key: `/certs/live/${id}/privkey.pem`,
  names: reason === "unreadable" ? [] : [`${reason.replace("_", "-")}.example.com`, "zeit.example.com"], issuer: "Beispiel CA", not_after: NOW + 50 * DAY,
  reason, usable: reason === "ok" || reason === "chain_missing" })) };
const GONE = "Die Erneuerung läuft nicht. Starte den Container neu und sieh ins Protokoll.";

// Name → Antwort, Satz, der dastehen muss, Ton.
const CASES = [
  ["off", own("off"), "Der NTS-Server ist aus.", "muted"],
  ["name_missing", own("name_missing", null, { ca: null, name: "" }), "Es fehlt noch der Name dieses Servers.", "warn"],
  ["waiting_clock", own("waiting_clock", null, { ca: null }), "Wartet, bis die Uhr gestellt ist.", "muted"],
  ["no_source", own("waiting_clock", "no_source", { ca: null }), "chrony hat keine Zeitquelle.", "warn"],
  ["creating", own("creating", null, { ca: null }), "Zertifikat wird erzeugt …", "muted"],
  ["ok", own("ok"), "wird ab", "good"],
  ["name_changed", own("name_changed", null, { names: ["alt.example.com"] }), "gilt noch für alt.example.com", "warn"],
  ["no_volume", own("error", "no_volume", { ca: null }), "Häng /var/lib/chrony als Volume ein.", "crit"],
  ["ca_untrusted", own("error", "ca_untrusted", { ca: null }), "nicht mehr geschützt", "crit"],
  ["ca_broken", own("error", "ca_broken", { ca: null }), "ist beschädigt", "crit"],
  ["ca_missing", own("error", "ca_missing", { ca: null }), "gespeicherte Stelle fehlt", "crit"],
  ["too_often", own("error", "too_often"), "Heute schon zweimal ausgestellt.", "crit"],
  ["stale", own("error", "stale"), GONE, "crit"],
  ["renew_overdue", own("error", "renew_overdue"), GONE, "crit"],
  ["clock_unsynced", own("error", "clock_unsynced"), "Versuch es später noch einmal.", "crit"],
  ["failed", own("error", "failed"), GONE, "crit"],
];

// Bild eines Elements. Das Fenster ist dabei so hoch wie die Seite, sonst liegt die Fußleiste des Handys darüber.
async function photo(page, mode, target, name) {
  if (!SHOTS) return;
  await page.setViewportSize({ width: mode.width, height: await page.evaluate(() => document.documentElement.scrollHeight) });
  await page.waitForTimeout(200);
  // Ausschnitt der Seite statt Bild des Elements: Die regelmäßige Aktualisierung tauscht das Element aus, während es wartet.
  let clip = null;
  for (let i = 0; i < 20 && !clip; i++) clip = await target.boundingBox({ timeout: 5000 }) || await page.waitForTimeout(100) || null;
  if (!clip) throw new Error(`${name}: nichts zu fotografieren`);
  await page.screenshot({ clip, path: `${SHOTS}/${name}_${mode.width}_${mode.theme}.png` });
  await page.setViewportSize({ width: mode.width, height: mode.height });
}

async function open(browser, mode, opts = {}) {
  const errors = [];
  const posts = [];
  const api = { cert: plain("none"), found: EMPTY, foundStatus: 200, answers: {}, ...opts };
  const ctx = await openContext(browser, mode, { ignoreHTTPSErrors: true });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/status of (4\d\d)/.test(m.text())) errors.push(m.text()); });
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  if (opts.secure) {
    await page.route(`${SECURE}/**`, async (route) => {
      const response = await route.fetch({ url: route.request().url().replace(SECURE, BASE), headers: {} }).catch(() => null);
      if (response) await route.fulfill({ response }).catch(() => {}); else await route.abort().catch(() => {});
    });
  }
  const origin = opts.secure ? SECURE : BASE;
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const response = await route.fetch({ url: `${BASE}/api/settings`, headers: {} });
    const schema = await response.json();
    if (!opts.oldServer) {
      schema.fields = schema.fields.filter((f) => f.key !== "nts_own_ca");
      schema.fields.push({ ...schema.fields.find((f) => f.key === "nts_server_enable"), key: "nts_own_ca", label: "Zertifikat selbst erzeugen",
        env: "NTS_OWN_CA", hint: "", more: "", value: false, default: false });
    }
    return json(route, schema);
  });
  await page.route("**/api/nts/**", async (route) => {
    const request = route.request();
    const where = new URL(request.url()).pathname.replace("/api/nts/", "");
    if (request.method() === "POST") {
      const body = request.postDataJSON();
      posts.push({ where, body });
      const answer = api.answers[body.action || where];
      if (answer) return json(route, answer[1], answer[0]);
      if (body.action === "scan" || where === "replace") return json(route, { requested: true }, 202);
      return json(route, { changed: ["nts_own_ca"], restart: [], reload_triggered: false, warnings: [] });
    }
    if (where === "found") return api.foundStatus === 200 ? json(route, api.found)
      : json(route, { error: "Recht fehlt", code: "FORBIDDEN_SCOPE" }, api.foundStatus);
    if (where === "certificate") return json(route, api.cert);
    return route.fulfill({ status: 200, contentType: "application/x-x509-ca-cert", body: "x" });
  });
  const go = async () => {
    await page.goto("about:blank");
    await page.goto(`${origin}/#/system/einstellungen?s=nts`, { waitUntil: "load" });
    await page.waitForSelector("#s-nts", { timeout: 20000 });
  };
  return { ctx, page, api, posts, errors, go, origin };
}

const LABEL = (page) => page.evaluate(() => {
  const out = { over: document.documentElement.scrollWidth - document.documentElement.clientWidth, small: [], unnamed: [], raw: [], clipped: [] };
  const box = document.querySelector(".ntscert");
  if (!box) return { ...out, missing: true };
  for (const node of box.querySelectorAll("button, a, input")) {
    if (node.hidden) continue;
    const r = node.getBoundingClientRect();
    if (!node.classList.contains("info") && r.height < 23.5) out.small.push(node.textContent || node.id);
    const name = node.getAttribute("aria-label") || node.textContent.trim() || document.querySelector(`label[for="${node.id}"]`)?.textContent;
    if (!name) out.unnamed.push(node.outerHTML.slice(0, 80));
  }
  const edge = box.getBoundingClientRect().right + 1;
  for (const node of box.querySelectorAll("*")) if (!node.closest("pre") && node.getBoundingClientRect().right > edge) out.clipped.push(node.className || node.tagName);
  out.raw = (box.textContent.match(/nts_cert\.[\w.]+|\{\w+\}|undefined|NaN|null/g) || []);
  return out;
});

async function main() {
  const found = [];
  const lines = [];
  const need = (ok, text) => { if (!ok) found.push(text); };
  const browser = await chromium.launch();
  try {
    await fetch(`${BASE}/api/setup`, { method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" },
      body: JSON.stringify({ action: "done" }) });
    for (const mode of MODES) {
      const tag = `${mode.width} ${mode.theme}`;
      const s = await open(browser, mode);
      const { page, api, posts } = s;
      const text = () => page.textContent(".ntscert");
      const button = (name) => page.locator(".ntscert button", { hasText: name });
      const shot = (name) => photo(page, mode, page.locator(".ntscert"), name);
      const show = async (cert, list = EMPTY) => {
        api.cert = cert; api.found = list;
        await s.go();
        await page.waitForSelector(".ntscert-ways, .ntscert > .ntscert-note", { timeout: 10000 });
      };
      const check = async (what) => {
        const state = await LABEL(page);
        need(!state.missing, `${tag} ${what}: Karte fehlt`);
        need(state.over <= 1, `${tag} ${what}: Überbreite ${state.over} px`);
        for (const key of ["small", "unnamed", "raw", "clipped"]) need(!state[key].length, `${tag} ${what}: ${key} ${state[key].slice(0, 4).join(" | ")}`);
        await darkFindings(page, mode, `${tag} ${what}`, found, ".ntscert");
      };

      for (const [name, cert, sentence, tone] of CASES) {
        await show(cert);
        const line = page.locator(".ntscert [data-state]");
        need((await line.textContent()).includes(sentence), `${tag} ${name}: Satz fehlt: ${await line.textContent()}`);
        need(await line.getAttribute("data-tone") === tone, `${tag} ${name}: Ton ${await line.getAttribute("data-tone")}`);
        need(await line.getAttribute("role") === "status", `${tag} ${name}: Zustand wird nicht vorgelesen`);
        need(await button("Nicht mehr selbst erzeugen").count() === 1, `${tag} ${name}: Ausschalten fehlt`);
        const replaceable = Boolean(cert.ca) || String(cert.reason).startsWith("ca_");
        need(await button("Neu ausstellen").count() === (replaceable ? 1 : 0), `${tag} ${name}: „Neu ausstellen“ falsch`);
        need(await page.locator(".ntscert a[download]").count() === (cert.ca ? 1 : 0), `${tag} ${name}: Download falsch`);
        need((await text()).includes("wenn die alte Datei dort weg ist") === (name === "name_changed"), `${tag} ${name}: Satz zur alten Datei`);
        await check(name);
        if (["ok", "name_changed", "no_volume"].includes(name)) await shot(name);
      }
      // http: Befehle, kein Fingerabdruck der Seite
      await show(own("ok"));
      let all = await text();
      need(all.includes("Diese Seite ist unverschlüsselt.") && all.includes("docker exec ntp-gui openssl x509 -noout -fingerprint -sha256 -in /run/ntp-gui/ntp-gui-ca.crt")
        && all.includes("Auf dem Gerät"), `${tag} http: Hinweis oder Befehle fehlen`);
      need(!all.includes(CA.fingerprint), `${tag} http: Fingerabdruck der Seite steht da`);
      need(await page.locator("#row-nts_own_ca").count() === 0, `${tag}: nts_own_ca steht zusätzlich als Feld da`);

      await show(own("ok", null, { ca: { ...CA, not_after: NOW + 100 * DAY } }));
      need((await text()).includes("Die Zertifizierungsstelle läuft am"), `${tag}: Ablauf der Stelle fehlt`);
      await show(own("ok", null, { can_replace: false }));
      need(await button("Neu ausstellen").isDisabled(), `${tag}: „Neu ausstellen“ ohne Passwort bedienbar`);
      need((await text()).includes("Setz zuerst ein Passwort."), `${tag}: Grund für „Neu ausstellen“ fehlt`);
      await check("ohne Passwort");

      // Quellen und Sperren
      await show(plain("none"));
      all = await text();
      need(all.includes("Ohne Host-Netzwerk muss in der Compose-Datei 4460:4460/tcp stehen."), `${tag}: Port-Satz fehlt`);
      need(all.includes("Läuft NTS über den Proxy, muss er Port 4460 unverändert durchreichen"), `${tag}: Proxy-Satz fehlt`);
      need(!all.includes("Nichts gefunden"), `${tag}: „nichts gefunden“ ohne Suche`);
      const boxes = await page.locator(".ntscert-way").evaluateAll((nodes) => nodes.map((n) => { const r = n.getBoundingClientRect(); return [r.left, r.top]; }));
      need(mode.width < 700 ? boxes[1][1] > boxes[0][1] && boxes[0][0] === boxes[1][0] : boxes[0][1] === boxes[1][1], `${tag}: Wege stehen falsch: ${boxes}`);
      await check("none");
      await shot("none");
      for (const [fixed, sentence] of [["env", "Zertifikat kommt aus NTS_SERVER_CERT."], ["config", "/config/nts.crt und geht vor."], [null, null]]) {
        await show(plain("files", { fixed, names: ["zeit.example.com"], not_after: NOW + 40 * DAY }));
        all = await text();
        need(all.includes("In Benutzung für zeit.example.com, gültig bis"), `${tag} files/${fixed}: Zertifikat nicht genannt`);
        need(await button("Zertifikat erzeugen").isDisabled() === Boolean(fixed), `${tag} files/${fixed}: „Zertifikat erzeugen“ falsch`);
        if (sentence) need(all.includes(sentence), `${tag} files/${fixed}: Grund fehlt`);
        await check(`files/${fixed}`);
      }
      await show(plain("custom"));
      need((await text()).includes("Du nutzt eine eigene chrony.conf."), `${tag} custom: Satz fehlt`);
      need(await page.locator(".ntscert button:not(.info)").count() === 0, `${tag} custom: Knöpfe`);

      // Suche
      await show(plain("none"), { ...EMPTY, scanned: NOW - 60 });
      need((await text()).includes("Nichts gefunden."), `${tag} Suche leer: Satz fehlt`);
      await check("Suche leer");
      await show(plain("none"), FULL);
      all = await text();
      for (const [reason, sentence] of Object.entries(REASONS)) {
        const item = page.locator(`.ntscert-item[data-reason="${reason}"]`);
        need((await item.textContent()).includes(sentence), `${tag} Fund ${reason}: Satz fehlt`);
        need(await item.locator("button").count() === (["ok", "chain_missing"].includes(reason) ? 1 : 0), `${tag} Fund ${reason}: Knopf falsch`);
      }
      need(all.includes("Die Liste ist nicht vollständig."), `${tag}: gekürzt nicht genannt`);
      need(all.includes("traefik-certs-dumper"), `${tag}: Traefik-Hinweis fehlt`);
      await check("Suche voll");
      await shot("suche");

      // Schreibgeschützt und ohne Verwaltungsrecht
      for (const [what, cert, status] of [["schreibgeschützt", { readonly: true, can_replace: false }, 200], ["ohne Recht", { can_replace: false }, 403]]) {
        api.foundStatus = status;
        for (const c of [own("ok", null, cert), plain("none", cert)]) {
          await show(c, FULL);
          await page.waitForFunction(() => document.querySelector(".ntscert")?.textContent.includes("Nur Ansicht."), null, { timeout: 5000 }).catch(() => {});
          need((await text()).split("Nur Ansicht.").length === 2, `${tag} ${what} ${c.source}: Satz „Nur Ansicht“`);
          const names = await page.locator(".ntscert button:not(.info):not(.copy), .ntscert input").allTextContents();
          need(!names.length, `${tag} ${what} ${c.source}: Bedienung vorhanden: ${names}`);
          await check(`${what} ${c.source}`);
        }
      }
      api.foundStatus = 200;

      // Erzeugen mit der Tastatur
      const dialog = page.locator("dialog.ntscert-dialog[open]");
      const last = () => JSON.stringify(posts[posts.length - 1]);
      await show(plain("none", { name: "" }));
      posts.length = 0;
      await button("Zertifikat erzeugen").focus();
      await page.keyboard.press("Enter");
      need((await page.locator(".ntscert [role=alert]").textContent()).includes("Trag zuerst einen Namen ein."), `${tag}: leerer Name nicht gemeldet`);
      need(!posts.length, `${tag}: leerer Name abgeschickt`);
      await page.fill("#f-ntscert-name", "zeit.example.com");
      api.answers.create = [409, { error: "belegt", code: "CONFLICT", reason: "source_fixed" }];
      await page.focus("#f-ntscert-name");
      await page.keyboard.press("Enter");
      await page.waitForSelector(".ntscert [role=alert]:has-text('Ein Zertifikat aus Dateien geht vor.')", { timeout: 5000 }).catch(() => need(false, `${tag}: source_fixed nicht übersetzt`));
      need(await page.inputValue("#f-ntscert-name") === "zeit.example.com", `${tag}: Name nach Fehler weg`);
      need(last() === JSON.stringify({ where: "certificate", body: { action: "create", name: "zeit.example.com" } }), `${tag}: Anfrage create: ${last()}`);
      api.answers.create = [429, { error: "zu viele", code: "RATE_LIMITED" }];
      await button("Zertifikat erzeugen").click();
      await page.waitForSelector(".ntscert [role=alert]:has-text('Zu viele Versuche.')", { timeout: 5000 }).catch(() => need(false, `${tag}: 429 nicht übersetzt`));
      delete api.answers.create;
      api.cert = own("creating", null, { ca: null });
      await button("Zertifikat erzeugen").focus();
      await page.keyboard.press("Enter");
      await page.waitForSelector(".ntscert [data-state=creating]", { timeout: 5000 });
      await page.waitForFunction(() => document.activeElement?.closest(".ntscert"), null, { timeout: 3000 }).catch(() => need(false, `${tag}: Fokus nach „Zertifikat erzeugen“ verloren`));
      api.cert = own("ok");
      await page.waitForSelector(".ntscert [data-state=ok]", { timeout: 6000 }).catch(() => need(false, `${tag}: Zustand aktualisiert sich nicht`));

      // Neu ausstellen: erst nach Rückfrage
      posts.length = 0;
      await button("Neu ausstellen").focus();
      await page.keyboard.press("Enter");
      await dialog.waitFor({ timeout: 5000 });
      need((await dialog.textContent()).includes("Lösch dort die alte Datei"), `${tag}: Rückfrage ohne Folgen`);
      need(await page.evaluate(() => document.activeElement?.textContent) === "Abbrechen", `${tag}: Rückfrage beginnt nicht bei „Abbrechen“`);
      if (SHOTS) await dialog.screenshot({ path: `${SHOTS}/rueckfrage_${mode.width}_${mode.theme}.png` });
      await darkFindings(page, mode, `${tag} Rückfrage`, found, "dialog.ntscert-dialog");
      await page.keyboard.press("Escape");
      await dialog.waitFor({ state: "hidden", timeout: 5000 });
      need(!posts.length, `${tag}: Abbrechen schickt trotzdem`);
      need(await page.evaluate(() => document.activeElement?.textContent) === "Neu ausstellen", `${tag}: Fokus nach Abbrechen verloren`);
      api.answers.replace = [403, { error: "nein", code: "FORBIDDEN", reason: "password_required" }];
      await button("Neu ausstellen").click();
      await dialog.locator("button", { hasText: "Neu ausstellen" }).click();
      await page.waitForSelector(".ntscert [role=alert]:has-text('Setz zuerst ein Passwort.')", { timeout: 5000 }).catch(() => need(false, `${tag}: password_required nicht übersetzt`));
      delete api.answers.replace;
      await button("Neu ausstellen").focus();
      await page.keyboard.press("Enter");
      await dialog.locator("button", { hasText: "Neu ausstellen" }).press("Enter");
      await page.waitForSelector(".ntscert:has-text('Zertifikat wird neu ausgestellt …')", { timeout: 5000 }).catch(() => need(false, `${tag}: Lauf nicht sichtbar`));
      need(last() === JSON.stringify({ where: "replace", body: { confirm: true } }), `${tag}: Anfrage replace: ${last()}`);
      api.cert = own("ok", null, { ca: { ...CA, fingerprint: Array(32).fill("CD").join(":") } });
      await page.waitForSelector(".ntscert:has-text('Neu ausgestellt.')", { timeout: 6000 }).catch(() => need(false, `${tag}: neues Zertifikat nicht gemeldet`));
      need(await page.evaluate(() => document.activeElement?.textContent) === "Neu ausstellen", `${tag}: Fokus nach „Neu ausstellen“ verloren`);
      need((await text()).includes("wenn die alte Datei dort weg ist"), `${tag}: Satz zur alten Datei nach „Neu ausstellen“ fehlt`);

      // Nicht mehr selbst erzeugen
      posts.length = 0;
      await button("Nicht mehr selbst erzeugen").click();
      await dialog.locator("button", { hasText: "Abbrechen" }).click();
      need(!posts.length, `${tag}: Ausschalten ohne Bestätigung`);
      await button("Nicht mehr selbst erzeugen").click();
      need((await dialog.textContent()).includes("bekommen dann über NTS keine Zeit mehr"), `${tag}: Rückfrage zum Ausschalten`);
      api.cert = plain("none");
      await dialog.locator("button", { hasText: "Nicht mehr selbst erzeugen" }).click();
      await page.waitForSelector(".ntscert:has-text('Die Stelle bleibt gespeichert.')", { timeout: 6000 }).catch(() => need(false, `${tag}: Ausschalten nicht gemeldet`));
      need(last() === JSON.stringify({ where: "certificate", body: { action: "off" } }), `${tag}: Anfrage off: ${last()}`);

      // Suchen und auswählen
      await show(plain("none"), EMPTY);
      await button("Zertifikate suchen").focus();
      await page.keyboard.press("Enter");
      await page.waitForSelector(".ntscert:has-text('Suche läuft …')", { timeout: 5000 }).catch(() => need(false, `${tag}: Suche nicht sichtbar`));
      need(last() === JSON.stringify({ where: "certificate", body: { action: "scan" } }), `${tag}: Anfrage scan: ${last()}`);
      api.found = { ...FULL, truncated: false };
      await page.waitForSelector(".ntscert-item", { timeout: 6000 }).catch(() => need(false, `${tag}: Fund erscheint nicht`));
      need((await text()).includes("10 Zertifikate gefunden"), `${tag}: Zahl der Funde fehlt`);
      need(await page.evaluate(() => document.activeElement?.textContent) === "Zertifikate suchen", `${tag}: Fokus nach der Suche verloren`);
      const use = page.locator('.ntscert-item[data-reason="ok"] button');
      need((await use.getAttribute("aria-label")).includes("ok.example.com"), `${tag}: „Dieses nutzen“ ohne Namen für den Vorleser`);
      api.answers.select = [409, { error: "alt", code: "CONFLICT", reason: "stale_scan" }];
      await use.click();
      await page.waitForSelector(".ntscert [role=alert]:has-text('Die Liste ist veraltet.')", { timeout: 5000 }).catch(() => need(false, `${tag}: stale_scan nicht übersetzt`));
      need(last() === JSON.stringify({ where: "certificate", body: { action: "select", id: 0, scanned: FULL.scanned } }), `${tag}: Anfrage select: ${last()}`);
      delete api.answers.select;
      api.cert = plain("files", { names: ["zeit.example.com"], not_after: NOW + 50 * DAY });
      await use.click();
      await page.waitForSelector(".ntscert:has-text('In Benutzung für zeit.example.com')", { timeout: 6000 }).catch(() => need(false, `${tag}: Auswahl nicht sichtbar`));
      if (s.errors.length) found.push(`${tag}: Konsole: ${s.errors.join(" | ")}`);
      await s.ctx.close();

      // https: Fingerabdruck statt Befehle
      const safe = await open(browser, mode, { secure: true, cert: own("ok") });
      await safe.go();
      await safe.page.waitForSelector(".ntscert-ca", { timeout: 10000 });
      const secureText = await safe.page.textContent(".ntscert");
      need(secureText.includes(CA.fingerprint) && !secureText.includes("unverschlüsselt"), `${tag} https: Fingerabdruck fehlt oder http-Hinweis steht da`);
      const secureState = await LABEL(safe.page);
      need(secureState.over <= 1 && !secureState.clipped.length, `${tag} https: Überbreite`);
      await photo(safe.page, mode, safe.page.locator(".ntscert"), "https");
      if (safe.errors.length) found.push(`${tag} https: Konsole: ${safe.errors.join(" | ")}`);
      await safe.ctx.close();

      // Konfigurator
      const conf = await open(browser, mode);
      await conf.page.route("**/api/clients/config?**", async (route) => {
        const response = await route.fetch({ url: route.request().url().replace("nts=1", "nts=") });
        const body = await response.json();
        body.nts = { ...body.nts, available: true, own_ca: true, name: "zeit.example.com" };
        await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
      });
      for (const [place, format, want] of [["linux", "chrony", true], ["windows", null, false]]) {
        await conf.page.goto("about:blank");
        await conf.page.goto(`${BASE}/#/clients/einrichten/${place}`, { waitUntil: "load" });
        await conf.page.waitForSelector(".clientconf-inputs", { timeout: 20000 });
        await conf.page.fill("input[aria-label='Adresse dieses Servers']", "zeit.example.com");
        await conf.page.check(".clientconf-own input[type='checkbox']");
        const box = conf.page.locator("label:has-text('Mit NTS') input, input[aria-label*='NTS']").first();
        if (!await box.isChecked()) await box.check();
        if (format) await conf.page.locator(".clientconf-formats button", { hasText: "chrony" }).click();
        await conf.page.waitForTimeout(900);
        const out = await conf.page.textContent(".clientconf-result");
        need(out.includes("Leg zuerst die Datei ab") === want, `${tag} Konfigurator ${place}: Satz zur Datei`);
        need(out.includes("docker exec ntp-gui openssl") === want, `${tag} Konfigurator ${place}: Befehle`);
        need(out.includes("Die Datei gilt nur für diesen Server.") === want, `${tag} Konfigurator ${place}: weitere Server`);
        if (!want) need(/kann kein NTS|kein NTS/.test(out), `${tag} Konfigurator ${place}: „kein NTS“ fehlt`);
        const over = await conf.page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        need(over <= 1, `${tag} Konfigurator ${place}: Überbreite ${over}`);
        await photo(conf.page, mode, conf.page.locator(".clientconf-result"), `konfigurator-${place}`);
      }
      if (conf.errors.length) found.push(`${tag} Konfigurator: Konsole: ${conf.errors.join(" | ")}`);
      await conf.ctx.close();
      lines.push(`${tag} geprüft`);
    }
    // Älterer Server ohne das Feld: keine Karte, keine Anfrage.
    const old = await open(browser, MODES[1], { oldServer: true });
    if (!(await (await fetch(`${BASE}/api/settings`)).json()).fields.some((f) => f.key === "nts_own_ca")) {
      let asked = false;
      old.page.on("request", (r) => { if (r.url().includes("/api/nts/")) asked = true; });
      await old.go();
      need(await old.page.locator(".ntscert").count() === 0 && !asked, "Server ohne nts_own_ca: Karte oder Anfrage");
    }
    await old.ctx.close();
  } finally {
    await browser.close();
  }
  for (const line of lines) console.log(line);
  if (found.length) {
    console.error(`Rundgang „Zertifikat für NTS“: ${found.length} Befund(e)`);
    for (const f of found) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log("Rundgang „Zertifikat für NTS“: ohne Befund");
}

main().catch((error) => { console.error(error); process.exit(2); });
