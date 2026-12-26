// Rundgang „Kurze Wege“ – gestartet von wege.sh. Aufruf: node tests/ui/wege.js <Basis> <Basis mit Leserechten>
//
//  * ?f=: bekanntes Feld wird angesprungen und markiert (auch erweiterte Felder, auch beim zweiten Aufruf aus der Suche),
//    unbekannte und bösartige Werte bleiben folgenlos, späteres Neuzeichnen springt nicht noch einmal,
//  * Quellen: Quelle → ihre Zeile, Pool-Mitglied → Liste mit Hinweis, GPS → Reiter GPS; mit Leserechten kein Knopf,
//  * Kanal: „Nur anlegen“ sendet nichts, „Anlegen und Test senden“ genau eine Nachricht, ausgeschaltet keine; ein Fehler im
//    eingeklappten Teil klappt ihn auf; Bearbeiten verliert keinen Wert,
//  * Geräteliste: Namen der Reihe nach mit Enter, Fehler am Feld, „Alle“ nur für lange stille Geräte,
//  * Tippflächen bei 390 und 820 px mit Finger: mindestens 40 px, ohne Überlappung, kein waagrechtes Rollen.
const http = require("http");
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel.js");
const { fakeDevices } = require("./geraetedaten.js");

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
  page.on("console", (m) => { if (m.type() === "error" && !/status of (422|409|503)/.test(m.text())) found.push(`${tag}: Konsole ${m.text()}`); });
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
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/wege_kanal_${mode.width}_${mode.theme}.png`, fullPage: true });   // der Seitentakt tauscht das Formular aus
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
    await fakeDevices(ctx);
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

// Geräteliste: Filter, Namen der Reihe nach mit Enter, Auswahl. Erfundene Geräte (geraetedaten.js).
async function deviceList(browser, mode) {
  const ctx = await browser.newContext({ viewport: { width: mode.width, height: mode.width < 600 ? 844 : 900 }, colorScheme: mode.theme, hasTouch: mode.width < 600 });
  const day = 86400;
  // Zehn namenlose Geräte in einer Reihe, dazu zwei seit Langem stille und ein nur geprüftes.
  const fake = await fakeDevices(ctx, (data) => {
    const [first] = data.devices;
    const row = (i, more) => ({ ...first, id: `ip:198.51.100.${i}`, name: null, main: `198.51.100.${i}`, addresses: [`198.51.100.${i}`], group: null, chrony: null, check: null, ...more });
    const old = (days) => ({ name: `Alt ${days}`, last_seen: data.now - days * day, entry: { ...first.entry, last_seen: data.now - days * day } });
    data.devices = [...Array.from({ length: 10 }, (_, i) => row(i + 1, {})), row(21, old(40)), row(22, old(50)), row(23, old(3)),
      { ...row(24, { name: "Nur geprüft", entry: null, last_seen: null }), id: "own:0000000024", check: { ...first.check, state: "error", offset_s: null, last_ok: data.now - 90 * day } }];
  });
  await ctx.route("**/api/clients/detail*", (route) => {
    const device = fake.data.devices.find((row) => row.id === new URL(route.request().url()).searchParams.get("id"));
    return route.fulfill({ json: { mac: { vendor: "Beispielwerk" }, rdns: null, address: device?.main, name: device?.name || "", note: "", device, address_list: [], check_detail: null } });
  });
  const page = await ctx.newPage();
  const tag = `Geräteliste ${mode.width} ${mode.theme}`;
  listen(page, tag);
  const rows = () => page.locator("#main .client-row").count();
  const focusKey = () => page.evaluate(() => document.activeElement.dataset?.focusKey || document.activeElement.tagName);
  const pressed = (key) => page.locator(`[data-focus-key="client-show:${key}"]`);
  await open(page, "#/clients");
  await page.waitForSelector("#main .client-row");
  check(await rows() === 14, `${tag}: ${await rows()} statt 14 Zeilen`);

  // Zwei Klicks und zehnmal Enter: Alle zehn haben einen Namen, die Reihenfolge bleibt stehen, der Fokus springt weiter.
  await pressed("unnamed").click();
  await page.locator(".name-give").first().click();
  await page.waitForFunction(() => document.activeElement.classList.contains("name-input"));
  const order = await page.$$eval("#main .client-row", (list) => list.map((n) => n.dataset.address));
  for (let i = 1; i <= 10; i += 1) {
    if (i === 5) await page.waitForTimeout(6500);   // über einen Seitentakt hinweg
    const at = await page.evaluate(() => [...document.querySelectorAll("#main .name-input")].indexOf(document.activeElement));
    check(at === i - 1, `${tag}: Fokus in Feld ${at} statt ${i - 1}`);
    await page.keyboard.type(`Gerät ${i}`);
    await page.keyboard.press("Enter");
  }
  await page.waitForFunction(() => /Alle Geräte haben einen Namen/.test(document.querySelector(".client-bar")?.textContent), null, { timeout: 5000 })
    .catch(() => found.push(`${tag}: Reihe nicht fertig: ${fake.posts.length} gespeichert`));
  check(JSON.stringify(order) === JSON.stringify(await page.$$eval("#main .client-row", (list) => list.map((n) => n.dataset.address))), `${tag}: Reihenfolge sprang`);
  check(JSON.stringify(fake.posts.map((p) => p.name)) === JSON.stringify(Array.from({ length: 10 }, (_, i) => `Gerät ${i + 1}`)), `${tag}: gespeichert ${JSON.stringify(fake.posts)}`);
  await page.keyboard.press("Enter");   // „Fertig“ hat den Fokus
  await page.waitForFunction(() => !document.querySelector(".client-bar"));

  // Ein Fehler bleibt am Feld stehen, der getippte Name auch.
  await pressed("all").click();
  await page.locator(".name-edit").first().click();
  await page.locator(".name-input").fill("Doppelt");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => /gibt es schon/.test(document.querySelector("#main .inline-error")?.textContent));
  check(await page.locator(".name-input").inputValue() === "Doppelt", `${tag}: getippter Name nach Fehler weg`);
  // Ein Feld: Speichern und ✕ stehen daneben, nicht darunter.
  const line = await page.evaluate(() => [...document.querySelector("#main .name-edit-box").children].map((n) => { const r = n.getBoundingClientRect(); return r.top + r.height / 2; }));
  check(Math.max(...line) - Math.min(...line) < 8, `${tag}: Namensfeld und Knöpfe nicht in einer Zeile ${line}`);
  // Neben das Feld getippt: Der Seitentakt holt den Fokus nicht zurück. Im Feld bleibt er mitsamt Cursor.
  await page.locator(".name-input").fill("Halbfertig");
  await page.keyboard.press("ArrowLeft");
  await page.waitForTimeout(6500);
  check(await page.evaluate(() => { const n = document.activeElement; return n.classList.contains("name-input") && n.value === "Halbfertig" && n.selectionStart === 9; }), `${tag}: Takt nimmt dem Namensfeld Fokus oder Cursor`);
  await page.evaluate(() => document.activeElement.blur());
  await page.waitForTimeout(6500);
  check(await focusKey() === "BODY" && await page.locator(".name-input").inputValue() === "Halbfertig", `${tag}: Takt holt den Fokus zurück: ${await focusKey()}`);
  // Mit dem neuen Namen wandert die Zeile: Sie bleibt im Bild und behält den Fokus.
  await page.locator(".name-input").fill("Zz Werkbank");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => !document.querySelector("#main .name-input"));
  await page.waitForTimeout(300);
  check(await page.evaluate(() => { const r = document.activeElement.getBoundingClientRect(); return document.activeElement.matches(".name-edit") && r.top >= 0 && r.bottom <= innerHeight
    && document.activeElement.closest(".client-row").textContent.includes("Zz Werkbank"); }), `${tag}: umbenannte Zeile nicht im Bild, Fokus ${await focusKey()}`);

  // Fällt die Abfrage aus, bleibt die Liste stehen und sagt, von wann sie ist.
  fake.down = true;
  await page.waitForSelector(".client-outdated", { timeout: 25000 }).catch(() => found.push(`${tag}: kein Hinweis „Stand von“`));
  check(await rows() === 14 && /^Stand von .*\d\d:\d\d/.test(await page.textContent(".client-outdated").catch(() => "")), `${tag}: Liste oder Hinweis bei Ausfall`);
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/wege_stand_${mode.width}_${mode.theme}.png` });
  fake.down = false;
  await page.waitForFunction(() => !document.querySelector(".client-outdated"), null, { timeout: 25000 }).catch(() => found.push(`${tag}: Hinweis „Stand von“ bleibt`));

  // „Alle“ nimmt beim Filter „melden sich nicht“ nur, was seit über 30 Tagen still ist, nie nur geprüfte Geräte.
  await pressed("silent").click();
  check(await rows() === 4, `${tag}: ${await rows()} statt 4 stille`);
  await page.click('[data-focus-key="client-select:start"]');
  await page.click('[data-focus-key="client-select:all"]');
  const bar = await page.textContent(".client-bar");
  check(/2 ausgewählt/.test(bar) && /Nur, was seit 30 Tagen still ist/.test(bar), `${tag}: Auswahl ${bar}`);
  // Tippen irgendwo in die Zeile wählt ab, die Auswahl übersteht einen Seitentakt.
  await page.locator("#main .client-row.is-picked").first().click({ position: { x: mode.width < 600 ? 200 : 300, y: 12 } });
  await page.waitForTimeout(6500);
  check(/1 ausgewählt/.test(await page.textContent(".client-bar")), `${tag}: Auswahl nach dem Takt ${await page.textContent(".client-bar")}`);
  await page.click('[data-focus-key="client-select:mute"]');
  await page.waitForFunction(() => /Nicht mehr stumm/.test(document.querySelector(".client-bar")?.textContent));
  check(fake.posts.at(-1).action === "mute" && fake.posts.at(-1).items.length === 1, `${tag}: stumm ${JSON.stringify(fake.posts.at(-1))}`);
  // Die Meldung steht über der Leiste und fängt keinen Tipper ab.
  const clash = await page.evaluate(async () => { const { toast } = await import(new URL("static/js/ui.js", location.href.split("#")[0]).href); toast("Gespeichert.");
    const n = [...document.querySelectorAll(".toast")].at(-1); const r = n.getBoundingClientRect();
    return r.bottom > document.querySelector(".client-bar").getBoundingClientRect().top || getComputedStyle(n).pointerEvents !== "none"; });
  check(!clash, `${tag}: Meldung verdeckt die Leiste`);
  await page.focus(".client-pick");
  await page.keyboard.press("Escape");
  check(await page.locator(".client-bar").count() === 0 && await focusKey() === "client-select:start", `${tag}: Esc beendet die Auswahl nicht, Fokus ${await focusKey()}`);

  // Rückfrage mit der Tastatur: Die Knöpfe verschwinden, der Fokus bleibt in der Zeile.
  await pressed("all").click();
  const [asked, taken] = fake.data.devices;
  asked.suggestion = { kind: "move", device: "d:77aa00bb11", name: "Tablet" };
  await page.waitForSelector(".client-ask", { timeout: 25000 });
  await page.focus(".client-ask button");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => !document.querySelector(".client-ask"));
  check(fake.posts.at(-1).action === "confirm" && await focusKey() === `client-more:${asked.id}`, `${tag}: nach „Ja“ Fokus ${await focusKey()}`);

  // Beim Tippen übernimmt ein anderes Gerät die Adresse: erst die Meldung, gespeichert wird nur nach nochmaligem Enter im Feld.
  Object.assign(taken, { name: null, rev: 5 });
  await page.waitForFunction((id) => document.querySelector(`[data-focus-key="name-edit:${id}"]`)?.classList.contains("name-give"), taken.id, { timeout: 25000 });
  await pressed("unnamed").click();
  await page.locator(".name-give").first().click();
  await page.keyboard.type("Heizung");
  taken.rev = 9;
  const before = fake.posts.length;
  await page.click('[data-focus-key="client-series-end"]');
  await page.waitForFunction(() => /anderes Gerät/.test(document.querySelector("#main .inline-error")?.textContent));
  await page.click('[data-focus-key="client-series-end"]');
  await page.waitForTimeout(400);
  check(fake.posts.length === before + 1, `${tag}: Name geht von selbst an das andere Gerät`);
  await page.locator(".name-input").press("Enter");
  await page.waitForFunction(() => document.querySelector("#main .is-saved"), null, { timeout: 5000 }).catch(() => found.push(`${tag}: Name bleibt abgelehnt`));
  await page.click('[data-focus-key="client-series-end"]');
  await page.waitForFunction(() => !document.querySelector(".client-bar"), null, { timeout: 5000 }).catch(() => found.push(`${tag}: „Fertig“ schließt nicht`));
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  check(wide <= 0, `${tag}: ${wide} px zu breit`);

  // Über ⋯ entfernt: Der Fokus geht zur nächsten Zeile. Mehrere entfernt: „0 ausgewählt“ ohne alten Zusatz, am Handy steht der Anfang der Liste im Bild.
  await pressed("all").click();
  const more = await page.$$eval("#main .client-more", (list) => list.map((n) => n.dataset.focusKey));
  await page.focus(`[data-focus-key="${more[1]}"]`);
  await page.keyboard.press("Enter");
  await page.click('[data-focus-key="device-remove"]');
  await page.click('[data-focus-key="device-remove-yes"]');
  await page.waitForFunction(() => !document.querySelector("dialog[open]"));
  await page.waitForTimeout(700);
  check(await focusKey() === more[2], `${tag}: nach dem Entfernen Fokus ${await focusKey()} statt ${more[2]}`);
  await pressed("silent").click();
  await page.click('[data-focus-key="client-select:start"]');
  await page.click('[data-focus-key="client-select:all"]');
  await page.evaluate(() => scrollTo(0, 1e6));
  await page.click('[data-focus-key="client-select:remove"]');
  await page.click("dialog[open] .device-danger");
  await page.waitForFunction(() => /0 ausgewählt/.test(document.querySelector(".client-bar")?.textContent), null, { timeout: 5000 }).catch(() => found.push(`${tag}: Entfernen beendet die Auswahl nicht`));
  await page.waitForTimeout(500);
  check(!/seit 30 Tagen/.test(await page.textContent(".client-bar")), `${tag}: alter Zusatz an „0 ausgewählt“`);
  if (mode.width < 600) check(await page.evaluate(() => { const top = document.querySelector("#main .client-list").getBoundingClientRect().top; return top > -5 && top < innerHeight / 2; }), `${tag}: nach dem Entfernen nicht am Anfang der Liste (${await page.evaluate(() => [document.querySelector("#main .client-list").getBoundingClientRect().top, scrollY, document.documentElement.scrollHeight, innerHeight].map(Math.round).join(" "))})`);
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
      await deviceList(browser, mode);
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
