// Rundgang „Autopilot“ (1.21) – gestartet von autopilot.sh, je Zustand mit eigenem Testserver.
//
// Geprüft bei 390 und 1280 px, hell und dunkel:
//  * die erwarteten Karten, Sätze und Knöpfe je Zustand; „Umgebung“ und „Schreibschutz“ ohne „Übernehmen“,
//  * Knöpfe und Auswahlflächen mindestens 44 px hoch, Zustände stehen als Text da,
//  * keine waagerechte Überbreite, kein Konsolenfehler, im Dunkelmodus keine helle Fläche (dunkel.js),
//  * die Seite bleibt beim Auffrischen, wie sie ist (aufgeklappte Zeile),
//  * zuletzt mit Klicks: ablehnen, übernehmen, rückgängig, Stufe wechseln.
// Aufruf: node tests/ui/autopilot.js <Basis> <Zustand>
const { chromium } = require("playwright");
const { openContext, darkFindings } = require("./dunkel");

const [BASE, STATE] = process.argv.slice(2);
const SHOTS = process.env.TOUR_SHOTS || "";
const NAME = "schief.example.net";
const MODES = [390, 1280].flatMap((width) => ["light", "dark"].map((theme) => ({ width, height: width === 390 ? 844 : 900, theme })));

// Zustand → Texte, die dastehen müssen, und solche, die fehlen müssen.
const EXPECT = {
  leer: { yes: ["Gerade nichts zu tun.", "Noch nichts passiert.", "Läuft gerade", "Nächtliche Sicherung"], no: ["Übernehmen", "Rückgängig"] },
  vorschlag: { yes: ["Jede Nacht sichern?", `${NAME} nur noch beobachten?`, "87 % der Zeit", "3 andere sind sich einig", "Der Zeitdienst startet dabei kurz neu.",
    "ohne Zertifikat", "Zertifikat einrichten", "Übernehmen", "Nein, danke"], no: ["Geschieht", "Jetzt erledigen"] },
  geplant: { yes: ["Geschieht ", " von selbst", "Jetzt erledigen", `${NAME} nur noch beobachten?`, "Übernehmen"], no: [] },
  wartet: { yes: [`${NAME} wird nur noch beobachtet`, "Gespeichert, wartet auf den Neustart", "Rückgängig", "Nächtliche Sicherung eingeschaltet", "von selbst",
    "Mehr anzeigen"], no: ["Übernehmen"] },
  schreibschutz: { yes: ["Nur Ansicht: Der Autopilot ändert hier nichts.", "Jede Nacht sichern?"], no: ["Übernehmen", "Nein, danke", "Rückgängig", "Zertifikat einrichten"] },
  umgebung: { yes: ["Die Quelle steht in der Compose-Datei. Ändere sie dort.", "Nein, danke"], no: ["Übernehmen"] },
};

async function open(ctx, errors) {
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(`${BASE}/#/system/autopilot`, { waitUntil: "load" });
  await page.waitForSelector(".autopilot-modes", { timeout: 20000 });
  return page;
}

async function look(browser, mode, found) {
  const tag = `${STATE} ${mode.width} ${mode.theme}`;
  const errors = [];
  const ctx = await openContext(browser, mode);
  const page = await open(ctx, errors);
  const text = (await page.textContent("#main")).replace(/\u00a0|\u202f/g, " ");
  for (const want of EXPECT[STATE].yes) if (!text.includes(want)) found.push(`${tag}: „${want}“ fehlt`);
  for (const not of EXPECT[STATE].no) if (text.includes(not)) found.push(`${tag}: „${not}“ steht da`);
  if (/autopilot\.[a-z]/.test(text)) found.push(`${tag}: roher Schlüssel im Text`);
  const checked = await page.$$eval(".autopilot-modes input", (nodes) => nodes.map((n) => [n.value, n.checked, n.disabled]));
  const wanted = STATE === "geplant" || STATE === "wartet" ? "auto" : "suggest";
  if (checked.filter(([, on]) => on).map(([v]) => v).join() !== wanted) found.push(`${tag}: falsche Stufe gewählt ${JSON.stringify(checked)}`);
  if (checked.every(([, , off]) => off) !== (STATE === "schreibschutz")) found.push(`${tag}: Stufe wählbar falsch`);
  const small = await page.$$eval(".autopilot :is(.button, .autopilot-mode, .autopilot-undo, summary)", (nodes) => nodes
    .filter((n) => n.offsetParent && n.getBoundingClientRect().height < 44).map((n) => `${n.className || n.tagName} ${n.textContent.slice(0, 30)}`));
  found.push(...small.map((s) => `${tag}: Tippfläche zu niedrig: ${s}`));
  const columns = await page.$$eval(".autopilot-mode", (nodes) => new Set(nodes.map((n) => Math.round(n.getBoundingClientRect().left))).size);
  if (columns !== (mode.width >= 700 ? 3 : 1)) found.push(`${tag}: Stufen in ${columns} Spalten`);
  const row = page.locator(".autopilot-list > li > details > summary").first();
  await row.click();
  await page.waitForTimeout(6500);       // mindestens eine Auffrischung
  if (!(await page.locator(".autopilot-list > li > details").first().getAttribute("open") !== null)) found.push(`${tag}: Zeile klappt beim Auffrischen zu`);
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  if (over > 1) found.push(`${tag}: waagerechte Überbreite ${over} px`);
  await darkFindings(page, mode, tag, found);
  if (SHOTS) {
    // Ganze Seite im Fenster statt fullPage: Sonst stehen Kopf- und Fußleiste mitten im Bild.
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.setViewportSize({ width: mode.width, height: await page.evaluate(() => document.documentElement.scrollHeight) });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${SHOTS}/autopilot_${STATE}_${mode.width}${mode.theme === "dark" ? "_dunkel" : ""}.png` });
  }
  if (errors.length) found.push(`${tag}: Konsole: ${errors.join(" | ")}`);
  await ctx.close();
}

async function clicks(browser, found) {
  const errors = [];
  const ctx = await openContext(browser, MODES[0]);
  const page = await open(ctx, errors);
  const tag = `${STATE} Klicks`;
  const main = () => page.textContent("#main");
  const wait = (text) => page.waitForFunction((want) => document.getElementById("main").textContent.includes(want), text, { timeout: 15000 })
    .catch(() => found.push(`${tag}: „${text}“ kommt nicht`));
  if (STATE === "vorschlag") {
    const card = page.locator(".autopilot-proposal", { hasText: "nur noch beobachten?" });
    await card.locator("button:has-text('Nein, danke')").click();
    await page.waitForSelector("text=Kommt frühestens in 3 Monaten wieder.", { timeout: 10000 }).catch(() => found.push(`${tag}: keine Meldung`));
    await wait("Abgelehnt");
    await page.goto(`${BASE}/#/`, { waitUntil: "load" });
    await page.waitForSelector("a[href='#/system/autopilot']:has-text('vom Autopiloten')", { state: "attached", timeout: 15000 })
      .catch(() => found.push(`${tag}: Zeile auf der Übersicht fehlt`));
    await page.goto(`${BASE}/#/system/autopilot`, { waitUntil: "load" });
    await page.click("label[for='autopilot-off']");
    await wait("Der Autopilot ist aus.");
  }
  if (STATE === "wartet") {
    await page.locator(".autopilot-log li", { hasText: "Nächtliche Sicherung eingeschaltet" }).locator("button").click();
    await wait("Rückgängig gemacht");
    const settings = await page.evaluate(() => fetch("/api/settings").then((r) => r.json()));
    const field = settings.fields.find((f) => f.key === "backup_nightly");
    if (field.value !== false || field.source !== "default") found.push(`${tag}: Sicherung nicht zurückgesetzt (${field.source})`);
    if (!(await main()).includes(NAME)) found.push(`${tag}: der andere Schritt ist mit verschwunden`);
  }
  if (errors.length) found.push(`${tag}: Konsole: ${errors.join(" | ")}`);
  await ctx.close();
}

async function run() {
  const found = [];
  const browser = await chromium.launch();
  try {
    for (const mode of MODES) await look(browser, mode, found);
    await clicks(browser, found);
  } finally {
    await browser.close();
  }
  console.log(`${STATE}: ${found.length ? `${found.length} Befund(e)` : "geprüft"}`);
  for (const f of found) console.error(`  - ${f}`);
  if (found.length) process.exit(1);
}

run().catch((error) => { console.error(error); process.exit(2); });
