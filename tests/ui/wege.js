// Rundgang „Kurze Wege“ – gestartet von wege.sh. Aufruf: node tests/ui/wege.js <Basis> <Basis mit Leserechten>
//
//  * ?f=: bekanntes Feld wird angesprungen und markiert (auch erweiterte Felder, auch beim zweiten Aufruf aus der Suche),
//    unbekannte und bösartige Werte bleiben folgenlos, späteres Neuzeichnen springt nicht noch einmal,
//  * Quellen: Quelle → ihre Zeile, Pool-Mitglied → Liste mit Hinweis, GPS → Reiter GPS; mit Leserechten kein Knopf,
//  * Kanal: „Nur anlegen“ sendet nichts, „Anlegen und Test senden“ genau eine Nachricht, ausgeschaltet keine; ein Fehler im
//    eingeklappten Teil klappt ihn auf; Bearbeiten verliert keinen Wert,
//  * Tippflächen bei 390 und 820 px mit Finger: mindestens 40 px, ohne Überlappung, kein waagrechtes Rollen.
const http = require("http");
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel.js");

const [BASE, READONLY] = process.argv.slice(2);
const SHOTS = process.env.TOUR_SHOTS || "";
const found = [];
const check = (ok, text) => { if (!ok) found.push(text); };
const EDITOR = "#notify-editor";
const LIST = "#/system/einstellungen?s=quellen&f=ntp_sources";

async function post(path, body) {
  const r = await fetch(`${BASE}${path}`, { method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`${path}: ${r.status} ${await r.text()}`);
}

const get = async (path) => (await fetch(`${BASE}${path}`)).json();

function listen(page, tag) {
  page.on("pageerror", (e) => found.push(`${tag}: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("status of 422")) found.push(`${tag}: Konsole ${m.text()}`); });
}

// Neu laden: Nur ein Wechsel des Hash wäre kein erstes Laden.
async function open(page, hash, base = BASE) {
  await page.goto("about:blank");
  await page.goto(`${base}/${hash}`, { waitUntil: "load" });
  await page.waitForSelector("#main .card", { timeout: 20000 });
  await page.waitForTimeout(700);
}

const hit = (page) => page.evaluate(() => {
  const node = document.querySelector("#main .is-hit");
  const r = node?.getBoundingClientRect();
  return node ? { id: node.id, seen: r.top >= 40 && r.top < innerHeight - 60, value: document.activeElement.value ?? "" } : null;
});

async function jumps(browser, mode) {
  const tag = `Sprung ${mode.width} ${mode.theme}`;
  const ctx = await openContext(browser, mode);
  const page = await ctx.newPage();
  listen(page, tag);
  for (const key of ["ntp_sources", "auth", "mqtt_enable", "heartbeat_url", "notify_dashboard_url", "backup", "gps_enable"]) {
    await open(page, `#/system/einstellungen?f=${key}`);
    const at = await hit(page);
    check(at && at.seen, `${tag}: ?f=${key} nicht markiert oder nicht im Bild: ${JSON.stringify(at)}`);
  }
  for (const bad of ["gibtsnicht", "__proto__", "%22%5D%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E", "%E0%A4%A"]) {
    await open(page, `#/system/einstellungen?s=quellen&f=${bad}`);
    check(!(await hit(page)), `${tag}: ?f=${bad} markiert etwas`);
    check(await page.$("#f-ntp_sources, #src-0"), `${tag}: ?f=${bad} zeigt den Reiter nicht`);
    check(!(await page.$("#main img")), `${tag}: ?f=${bad} baut ein Bild ein`);
  }
  // Einmal gesprungen: Ein Neuzeichnen holt die Seite nicht zurück; dieselbe Aufgabe noch einmal springt wieder.
  await open(page, LIST);
  await page.evaluate(() => { document.activeElement.blur(); window.dispatchEvent(new WheelEvent("wheel")); window.scrollTo(0, document.body.scrollHeight); });
  await page.waitForTimeout(200);
  const low = await page.evaluate(() => scrollY);
  await page.evaluate(() => { document.querySelector("#main .chip")?.click(); });
  await page.waitForTimeout(400);
  check(low > 200, `${tag}: Seite zu kurz für die Prüfung`);
  await page.evaluate(() => { document.querySelector("#main .chip")?.click(); document.activeElement.blur(); window.scrollTo(0, document.body.scrollHeight); });
  await page.waitForTimeout(300);
  check(!(await hit(page))?.seen, `${tag}: Neuzeichnen springt erneut`);
  await page.keyboard.press("/");
  await page.keyboard.type("quelle hinzufügen");
  await page.waitForTimeout(400);
  await page.keyboard.press("Enter");
  await page.waitForTimeout(700);
  check((await hit(page))?.seen, `${tag}: zweiter Aufruf derselben Aufgabe springt nicht`);
  await ctx.close();
}

async function sources(browser, mode) {
  const tag = `Quellen ${mode.width} ${mode.theme}`;
  const ctx = await openContext(browser, mode);
  const page = await ctx.newPage();
  listen(page, tag);
  const go = async (name) => {
    await open(page, "#/quellen");
    await page.locator(".src-row", { hasText: name }).first().click();
    await page.locator(".src-edit a").first().click();
    await page.waitForTimeout(900);
    return { hash: await page.evaluate(() => location.hash), hit: await hit(page), text: await page.textContent("#main") };
  };
  const one = await go("198.51.100.7");
  check(one.hit?.id === "src-1" && one.hit.seen && one.hit.value === "198.51.100.7", `${tag}: Zeile nicht markiert: ${JSON.stringify(one.hit)}`);
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/wege_quelle_${mode.width}_${mode.theme}.png` });
  check(!(await page.$(".save-bar:not([hidden]) .button.primary:not([disabled])")), `${tag}: Sprung ändert schon etwas`);
  const pool = await go("192.0.2.21");
  check(!pool.hit?.id.startsWith("src-") && pool.text.includes("Kommt aus einem Pool-Eintrag"), `${tag}: Pool-Mitglied: ${JSON.stringify(pool.hit)}`);
  check(!(await page.evaluate(() => document.activeElement.closest(".field-head"))), `${tag}: Fokus auf „zurücksetzen“ statt im Feld`);
  await open(page, "#/quellen");
  await page.locator(".src-row", { hasText: "192.0.2.21" }).first().click();
  const cut = await page.evaluate(() => { const n = document.querySelector(".src-edit"); return n.scrollWidth - n.clientWidth; });
  check(cut <= 1, `${tag}: Hinweis zum Pool ${cut} px abgeschnitten`);
  const gps = await go("GPS");
  check(gps.hash === "#/system/einstellungen?s=gps", `${tag}: GPS führt zu ${gps.hash}`);
  await open(page, "#/quellen");
  await page.click("#main a:text-is('Quellen bearbeiten')");
  await page.waitForTimeout(900);
  check((await hit(page))?.seen, `${tag}: „Quellen bearbeiten“ springt nicht`);
  await open(page, "#/quellen", READONLY);
  await page.locator(".src-row").first().click();
  check(!(await page.$(".src-edit")) && !(await page.$("#main a:text-is('Quellen bearbeiten')")), `${tag}: Knopf trotz Leserechten`);
  await open(page, "#/system/benachrichtigungen?neu=ntfy", READONLY);
  check(!(await page.$(EDITOR)) && !(await page.$("#main a:text-is('Einrichten')")), `${tag}: Formular trotz Leserechten`);
  // Angefangenes Formular: Dieselbe Aufgabe holt es ins Bild, ohne Eingaben zu verlieren.
  await open(page, "#/system/instanzen?neu");
  await page.locator("#peer-editor input").first().fill("Zweitserver");
  await page.evaluate(() => { document.activeElement.blur(); location.hash = "#/quellen"; });
  await page.waitForTimeout(400);
  await page.evaluate(() => { location.hash = "#/system/instanzen?neu"; });
  await page.waitForTimeout(700);
  check((await page.evaluate(() => document.activeElement.value)) === "Zweitserver", `${tag}: angefangener Server nicht im Fokus`);
  await ctx.close();
}

async function channels(browser, mode, inbox, target) {
  const tag = `Kanal ${mode.width} ${mode.theme}`;
  for (const channel of (await get("/api/notify")).channels) await post("/api/notify/channels/delete", { id: channel.id }).catch(() => {});
  const ctx = await openContext(browser, mode);
  const page = await ctx.newPage();
  listen(page, tag);
  const start = inbox.length;
  const fill = async (label, value) => page.fill(`${EDITOR} input[aria-label='${label}']`, value);
  const closed = () => page.waitForSelector(EDITOR, { state: "detached", timeout: 15000 });
  const more = () => page.evaluate((sel) => document.querySelector(`${sel} .notify-more`).open, EDITOR);
  const names = async () => (await get("/api/notify")).channels.map((c) => c.name);
  const before = await names();

  await open(page, "#/system/benachrichtigungen?neu=ntfy");
  check(!(await more()), `${tag}: „Mehr Einstellungen“ von Anfang an offen`);
  check((await page.textContent(`${EDITOR} .notify-more-now`)).includes("alle Arten, höchstens 30 je Stunde"), `${tag}: geltende Werte fehlen`);
  await darkFindings(page, mode, tag, found, EDITOR);
  await page.click(`${EDITOR} button:text-is('Thema würfeln')`);
  const topic = await page.inputValue(`${EDITOR} input[aria-label='Thema']`);
  check(/^[a-z2-9]{18}$/.test(topic), `${tag}: gewürfeltes Thema ${topic}`);
  await fill("Adresse", target);
  if (SHOTS) await page.locator(EDITOR).screenshot({ path: `${SHOTS}/wege_kanal_${mode.width}_${mode.theme}.png` });
  await page.click(`${EDITOR} button:text-is('Nur anlegen')`);
  await closed();
  await page.waitForTimeout(800);
  check(inbox.length === start, `${tag}: „Nur anlegen“ hat gesendet`);

  await page.click("button:text-is('+ Kanal')");
  await page.waitForSelector(EDITOR);
  await page.click(`${EDITOR} button:text-is('Thema würfeln')`);
  await fill("Adresse", target);
  // Fehler in einem eingeklappten Feld: Der Teil geht auf, die Eingaben bleiben, es wird nichts gesendet.
  await page.click(`${EDITOR} .notify-more summary`);
  await fill("Höchstens je Stunde", "0");
  await page.click(`${EDITOR} .notify-more summary`);
  await page.click(`${EDITOR} button:text-is('Anlegen und Test senden')`);
  await page.waitForSelector(`${EDITOR} .field-error[role=alert]`);
  check(await more(), `${tag}: Fehler klappt „Mehr Einstellungen“ nicht auf`);
  check((await page.inputValue(`${EDITOR} input[aria-label='Adresse']`)) === target, `${tag}: Adresse nach Fehler verloren`);
  check(inbox.length === start, `${tag}: trotz Fehler gesendet`);
  await fill("Höchstens je Stunde", "7");
  await fill("Pause für dieselbe Meldung in Minuten", "3");
  await page.dblclick(`${EDITOR} button:text-is('Anlegen und Test senden')`);
  await closed();
  await page.waitForSelector("text=Testnachricht zugestellt", { timeout: 15000 }).catch(() => found.push(`${tag}: kein „zugestellt“`));
  await page.waitForTimeout(800);
  check(inbox.length === start + 1, `${tag}: ${inbox.length - start} Testnachrichten statt einer`);
  const made = (await names()).filter((name) => !before.includes(name));
  check(made.length === 2 && new Set(made).size === 2, `${tag}: Namen ${made.join(", ")}`);
  const item = page.locator(".notify-channel", { has: page.getByText(made[1], { exact: true }) });
  const box = await item.boundingBox();
  check(box && box.y > 0 && box.y < mode.height, `${tag}: Karte des neuen Kanals nicht im Bild`);
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/wege_getestet_${mode.width}_${mode.theme}.png` });

  // Bearbeiten: Abweichendes ist gleich zu sehen, Speichern ohne Änderung verliert nichts.
  const saved = (list) => list.channels.map(({ id, name, type, url, min_level, kinds, debounce_min, rate_per_hour, resolved, enabled }) =>
    ({ id, name, type, url, min_level, kinds, debounce_min, rate_per_hour, resolved, enabled }));
  const old = saved(await get("/api/notify"));
  check(old.some((c) => c.rate_per_hour === 7 && c.debounce_min === 3), `${tag}: Werte aus „Mehr Einstellungen“ nicht gespeichert`);
  await item.locator("button:text-is('Bearbeiten')").click();
  await page.waitForSelector(EDITOR);
  check(await more(), `${tag}: Abweichendes beim Bearbeiten eingeklappt`);
  await page.click(`${EDITOR} button:text-is('Speichern')`);
  await closed();
  check(JSON.stringify(saved(await get("/api/notify"))) === JSON.stringify(old), `${tag}: Bearbeiten verändert Werte`);

  // Ausgeschaltet: kein Test, auch kein Knopf dafür.
  await page.click("button:text-is('+ Kanal')");
  await page.waitForSelector(EDITOR);
  await page.click(`${EDITOR} button:text-is('Thema würfeln')`);
  await fill("Adresse", target);
  await page.click(`${EDITOR} .notify-more summary`);
  await page.locator(`${EDITOR} .notify-more .switch`).last().click();
  check(!(await page.$(`${EDITOR} button:text-is('Anlegen und Test senden')`)), `${tag}: Testknopf bei ausgeschaltetem Kanal`);
  await page.click(`${EDITOR} button:text-is('Nur anlegen')`);
  await closed();
  await page.waitForTimeout(600);
  check(inbox.length === start + 1, `${tag}: ausgeschalteter Kanal hat gesendet`);
  await ctx.close();
}

// Wirksame Flächen: bei ⓘ zählt ::after, beim Haken die Zeile (label). Zeichen auf Zeitachsen und Links im Text zählen nicht.
const WANTED = ".range, .chip, .button, .copy, .icon-button, .name-edit, .info, .notify-inline, .cell-check, .switch, .setup-choice, "
  + ".action-link, .insight-action, .panel-link, summary";
const TIGHT = "td .info, th .info, .kv .info, .stat-label .info, .inline-field .info, .page-intro-text a ~ .info";   // Nachbarn zu nah: 34 px

function measure([wanted, tight]) {
  const boxes = [...document.querySelectorAll("#main :is(button, a[href], input, select, textarea, summary, label)")].filter((n) => {
    if (!n.checkVisibility() || !n.getBoundingClientRect().width) return false;
    if (n.tagName === "LABEL" && !n.querySelector("input")) return false;
    if (n.tagName === "INPUT" && n.closest("label")) return false;
    // Aus einer Liste mit eigener Rollfläche herausgerollt: nicht zu sehen, nicht zu treffen.
    const mid = (r) => (r.top + r.bottom) / 2;
    for (let up = n.parentElement; up && up !== document.body; up = up.parentElement) {
      const frame = up.getBoundingClientRect();
      if (getComputedStyle(up).overflowY !== "visible" && (mid(n.getBoundingClientRect()) < frame.top || mid(n.getBoundingClientRect()) > frame.bottom)) return false;
    }
    return !n.closest("svg") && !n.classList.contains("chart-event");
  }).map((n) => {
    const r = n.getBoundingClientRect();
    const after = n.classList.contains("info") ? getComputedStyle(n, "::after") : null;
    const side = (key) => (after ? parseFloat(after[key]) || 0 : 0);
    return { n, l: r.left + side("left"), t: r.top + side("top"), r: r.right - side("right"), b: r.bottom - side("bottom"),
      name: `${n.className || n.tagName}|${(n.getAttribute("aria-label") || n.textContent || "").trim().slice(0, 30)}` };
  });
  const out = [];
  for (const b of boxes) {
    if (!b.n.matches(wanted) || b.n.matches(tight)) continue;
    const narrow = b.n.matches(".info, .name-edit, .icon-button") && b.r - b.l < 30.5;
    if (b.b - b.t < 39.5 || narrow) out.push(`${b.name}: ${Math.round(b.r - b.l)} × ${Math.round(b.b - b.t)} px`);
  }
  boxes.forEach((a, i) => boxes.slice(i + 1).forEach((b) => {
    if (a.n.contains(b.n) || b.n.contains(a.n)) return;
    // Zwei Links desselben Satzes: Ihre Rahmen überlappen beim Umbruch, ihre Flächen nicht.
    if (a.n.tagName === "A" && b.n.tagName === "A" && a.n.parentElement === b.n.parentElement && getComputedStyle(a.n).display === "inline") return;
    if (Math.min(a.r, b.r) - Math.max(a.l, b.l) > 1 && Math.min(a.b, b.b) - Math.max(a.t, b.t) > 1) out.push(`${a.name} überlappt ${b.name}`);
  }));
  const wide = document.documentElement.scrollWidth - innerWidth;
  if (wide > 1) out.push(`${wide} px zu breit`);
  return [...new Set(out)].slice(0, 12);
}

async function touch(browser) {
  for (const width of [390, 820]) {
    const ctx = await browser.newContext({ viewport: { width, height: 844 }, hasTouch: true, isMobile: true });
    const page = await ctx.newPage();
    listen(page, `Finger ${width}`);
    for (const hash of ["#/", "#/quellen", "#/gps", "#/clients", "#/clients/192.0.2.10", "#/clients/einrichten/router", "#/clients/probleme", "#/system/instanzen",
      "#/system/benachrichtigungen?neu=ntfy", "#/system/benachrichtigungen?neu=email", "#/system/einstellungen?s=quellen", "#/system/einstellungen?s=lan",
      "#/system/einstellungen?s=gps", "#/system/einstellungen?s=zugang", "#/system/einstellungen?s=sichern", "#/system/diagnose", "#/uhr/qualitaet",
      "#/uhr/hardware", "#/uhr/ptp", "#/uhr/anzeigen", "#/system/einrichtung/quellen"]) {
      await open(page, hash);
      if (hash === "#/quellen") await page.locator(".src-row").nth(1).click();
      if (hash.includes("neu=")) await page.click(`${EDITOR} .notify-more summary`);
      for (const line of await page.evaluate(measure, [WANTED, TIGHT])) found.push(`Finger ${width} ${hash}: ${line}`);
    }
    await ctx.close();
  }
  // Mit der Maus gilt nichts davon.
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  await open(page, "#/quellen");
  const height = await page.evaluate(() => document.querySelector("#main .range").getBoundingClientRect().height);
  check(height < 39, `Maus: Zeitspanne ist ${height} px hoch`);
  await ctx.close();
}

async function main() {
  const inbox = [];
  const receiver = http.createServer((req, res) => {
    let body = "";
    req.on("data", (part) => { body += part; });
    req.on("end", () => { inbox.push({ url: req.url, body }); res.setHeader("Content-Type", "application/json"); res.end("{}"); });
  });
  await new Promise((resolve) => receiver.listen(0, "127.0.0.1", resolve));
  const target = `http://127.0.0.1:${receiver.address().port}`;
  const server = (type, host) => ({ type, host, nts: false, prefer: false, noselect: false, options: "" });
  await post("/api/setup", { action: "done" });
  await post("/api/settings", { changes: { ntp_sources: [server("server", "192.0.2.1"), server("server", "198.51.100.7"), server("pool", "pool.example.org")] } });
  const browser = await chromium.launch();
  try {
    for (const mode of MODES) {
      await jumps(browser, mode);
      await sources(browser, mode);
      await channels(browser, mode, inbox, target);
      console.log(`${mode.width} ${mode.theme} geprüft`);
    }
    await touch(browser);
  } finally {
    await browser.close();
    receiver.close();
  }
  if (found.length) {
    console.error(`Rundgang „Kurze Wege“: ${found.length} Befund(e)`);
    for (const f of found) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log("Rundgang „Kurze Wege“: ohne Befund");
}

main().catch((error) => { console.error(found.join("\n")); console.error(error); process.exit(2); });
