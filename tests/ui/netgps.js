// Rundgang „GPS im Netz“ – gestartet von netgps.sh, je Zustand mit eigenem Testserver.
//
//  * ablauf: drei Schritte bis „Übernehmen“, mitzählen, rückgängig, entfernen – je Bild genau ein hervorgehobener Knopf,
//    auch bei „keine Antwort“; die Zeitquelle steht danach mit „nur beobachten“ in den Einstellungen,
//  * zustand: ein eingetragenes Gerät in allen Zuständen aus chronyd,
//  * schreibschutz: keine Knöpfe,
//  * überall: Tippflächen ab 44 px, keine Überbreite, kein roher Schlüssel, kein Konsolenfehler, Dunkelmodus (dunkel.js).
// Aufruf: node tests/ui/netgps.js <Basis> <Zustand> <Datei für fake_chronyc>
const fs = require("fs");
const { chromium } = require("playwright");
const { openContext, darkFindings } = require("./dunkel");

const [BASE, STATE, DEVICE] = process.argv.slice(2);
const SHOTS = process.env.TOUR_SHOTS || "";
const ADDRESS = "127.0.0.1";
const MODES = [390, 1280].flatMap((width) => ["light", "dark"].map((theme) => ({ width, height: width === 390 ? 844 : 900, theme })));
const STATES = {
  ok: ["Alles gut.", "Mitzählen lassen"], waiting: null, no_gps: ["nicht vom GPS"], lost: ["seit 6 min kein GPS mehr", "Seine Uhr läuft frei weiter"],
  unsynced: ["keine gültige Zeit"], no_answer: ["antwortet nicht"], off: ["weicht um 82", "höchstens 10 ms"], false: ["chrony verwirft das Gerät"],
};

async function open(browser, mode, errors) {
  const ctx = await openContext(browser, mode);
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(`${BASE}/#/gps?s=netgps`, { waitUntil: "load" });
  await page.waitForSelector("#netgps .netgps-buttons, #netgps .netgps-device, #netgps > .field-help", { timeout: 20000 });
  return { ctx, page };
}

const cardText = async (page) => (await page.textContent("#netgps")).replace(/ | /g, " ");

async function look(page, mode, name, found, { primary = 1, yes = [], no = [] } = {}) {
  const tag = `${STATE}/${name} ${mode.width} ${mode.theme}`;
  const text = await cardText(page);
  for (const want of yes) if (!text.includes(want)) found.push(`${tag}: „${want}“ fehlt`);
  for (const not of no) if (text.includes(not)) found.push(`${tag}: „${not}“ steht da`);
  if (/netgps\.[a-z]/.test(text)) found.push(`${tag}: roher Schlüssel im Text`);
  const buttons = await page.$$eval("#netgps .button.primary", (nodes) => nodes.map((n) => n.textContent));
  if (buttons.length !== primary) found.push(`${tag}: ${buttons.length} hervorgehobene Knöpfe (${buttons.join(", ")})`);
  const small = await page.$$eval("#netgps :is(.button, .copy, .autopilot-mode, .netgps-check, summary, .netgps-field input)", (nodes) => nodes
    .filter((n) => n.offsetParent && n.getBoundingClientRect().height < 43.5).map((n) => `${n.className || n.tagName} ${n.textContent.slice(0, 30)}`));
  found.push(...small.map((s) => `${tag}: Tippfläche zu niedrig: ${s}`));
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  if (over > 1) found.push(`${tag}: waagerechte Überbreite ${over} px`);
  await darkFindings(page, mode, tag, found);
  if (!SHOTS) return;
  // Ausschnitt statt Element: Die Karte wird beim Auffrischen neu gebaut, mitten im Bild wäre das Element weg.
  await page.setViewportSize({ width: mode.width, height: await page.evaluate(() => document.documentElement.scrollHeight + 100) });
  await page.waitForTimeout(150);
  const box = await page.evaluate(() => { const r = document.getElementById("netgps").getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height }; });
  await page.screenshot({ path: `${SHOTS}/netgps_${name}_${mode.width}${mode.theme === "dark" ? "_dunkel" : ""}.png`, clip: box });
  await page.setViewportSize({ width: mode.width, height: mode.height });
}

async function flow(browser, mode, found) {
  const errors = [];
  const { ctx, page } = await open(browser, mode, errors);
  const click = (text) => page.locator("#netgps .button", { hasText: text }).first().click();
  const see = (text) => page.waitForFunction((want) => document.getElementById("netgps")?.textContent.includes(want), text, { timeout: 15000 })
    .catch(() => found.push(`${STATE} ${mode.width} ${mode.theme}: „${text}“ kommt nicht`));
  const stored = () => page.evaluate(() => fetch("/api/settings").then((r) => r.json())
    .then((d) => d.fields.find((f) => f.key === "ntp_sources").value));
  await look(page, mode, "start", found, { yes: ["GPS-Gerät einrichten"], no: mode === MODES[0] ? ["rückgängig"] : [] });
  await click("GPS-Gerät einrichten");
  await look(page, mode, "1_ntpgui", found, { yes: ["Schritt 1 von 3", "Raspberry Pi mit ntp-gui", "Reicht auch ein längeres"] });
  await page.click("label[for='netgps-kind-other']");
  await look(page, mode, "1_anderes", found, { yes: ["noch nicht getestet"] });
  await page.click("label[for='netgps-kind-chrony']");
  await look(page, mode, "1_chrony_ohne_adresse", found, { yes: ["Trag die vollständige IP-Adresse dieses Servers ein"], no: ["Kopieren"] });
  for (const wrong of ["cafe", "999.1.1.1", "192.168.1", "8.8.8.8", "...", "::"]) {
    await page.fill("#netgps-server", wrong);
    if ((await cardText(page)).includes("Kopieren")) found.push(`${STATE}: Block trotz Serveradresse „${wrong}“`);
  }
  await page.fill("#netgps-server", "fd00::10");
  await see("allow fd00::10");
  await page.fill("#netgps-server", "192.168.1.10");
  await see("allow 192.168.1.10");
  if (await page.evaluate(() => document.activeElement?.id) !== "netgps-server") found.push(`${STATE}: Das Feld verliert beim Tippen den Fokus`);
  await look(page, mode, "1_chrony", found, { yes: ["refclock SHM 0", "Kopieren"], no: ["/dev/pps0", "<IP"] });
  await page.click("label[for='netgps-pps']");
  await see("/dev/pps0 lock GPS");
  await click("Weiter");
  await look(page, mode, "2_leer", found, { yes: ["Schritt 2 von 3", "Gib dem Gerät dort eine feste Adresse", "Kabel", "WLAN"] });
  await click("Gerät prüfen");
  await see("Trag zuerst die IP-Adresse");
  await page.fill("#netgps-address", "8.8.8.8");
  await page.press("#netgps-address", "Enter");
  await see("Diese Adresse ist hier nicht erlaubt.");
  await look(page, mode, "2_abgelehnt", found, { yes: ["Schritt 2 von 3", "Noch einmal prüfen"], no: ["Übernehmen und beobachten"] });
  await page.fill("#netgps-address", "192.168.1.300");
  await page.press("#netgps-address", "Enter");
  await see("Trag nur die IP-Adresse ein, zum Beispiel 192.168.1.30.");
  await page.fill("#netgps-address", ADDRESS);
  await click("Noch einmal prüfen");
  await see("Passt. Das Gerät liefert Zeit vom GPS.");
  await look(page, mode, "3_gut", found, { yes: ["Übernehmen und beobachten", "vom GPS", "nur beobachtet", "startet dabei kurz neu"] });
  await page.click("#netgps details > summary");
  await see("minpoll 2 maxpoll 4 xleave noselect");
  await click("Übernehmen und beobachten");
  fs.writeFileSync(DEVICE, `ok ${ADDRESS}\n`);
  await page.waitForSelector("#netgps .netgps-device", { timeout: 15000 });
  const entry = (await stored()).find((s) => s.host === ADDRESS);
  if (!entry?.noselect || entry.prefer || entry.nts) found.push(`${STATE}: falsche Zeitquelle ${JSON.stringify(entry)}`);
  await page.reload({ waitUntil: "load" });
  await see("Alles gut.");
  await look(page, mode, "beobachtet", found, { yes: ["nur beobachtet", "Mitzählen lassen", "Letzte Änderung rückgängig"] });
  await click("Mitzählen lassen");
  await see("Gerät mitzählen lassen?");
  await look(page, mode, "mitzaehlen", found, { yes: ["Ja, mitzählen lassen", "Abbrechen"] });
  await click("Ja, mitzählen lassen");
  await see("zählt mit");
  if ((await stored()).find((s) => s.host === ADDRESS)?.noselect !== false) found.push(`${STATE}: zählt nicht mit`);
  await look(page, mode, "zaehlt", found, { primary: 0, yes: ["Nur beobachten", "Entfernen"] });
  await click("Nur beobachten");
  await see("Gerät nur noch beobachten?");
  await look(page, mode, "beobachten", found, { yes: ["Ja, nur beobachten"] });
  await click("Abbrechen");
  await click("Letzte Änderung rückgängig");
  await see("nur beobachtet");
  if (await page.evaluate(() => document.activeElement === document.body)) found.push(`${STATE}: Der Fokus ist nach „Rückgängig“ weg`);
  await click("Entfernen");
  await see("Gerät entfernen?");
  await look(page, mode, "entfernen", found, { yes: ["Ja, entfernen"] });
  await click("Ja, entfernen");
  await see("GPS-Gerät einrichten");
  if ((await stored()).some((s) => s.host === ADDRESS)) found.push(`${STATE}: Zeitquelle steht nach dem Entfernen noch da`);
  fs.rmSync(DEVICE, { force: true });
  if (errors.length) found.push(`${STATE} ${mode.width} ${mode.theme}: Konsole: ${errors.join(" | ")}`);
  await ctx.close();
}

async function states(browser, mode, found) {
  const errors = [];
  for (const [state, yes] of Object.entries(STATES)) {
    if (!yes) continue;
    fs.writeFileSync(DEVICE, `${state} ${ADDRESS}\n`);
    await new Promise((resolve) => setTimeout(resolve, 2500));   // der Server merkt sich die Antwort von chronyc kurz
    const { ctx, page } = await open(browser, mode, errors);
    const primary = state === "ok" ? 1 : 0;
    await look(page, mode, `zustand_${state}`, found, { primary, yes, no: primary ? [] : ["Mitzählen lassen"] });
    await ctx.close();
  }
  if (errors.length) found.push(`${STATE} ${mode.width} ${mode.theme}: Konsole: ${errors.join(" | ")}`);
}

async function run() {
  const found = [];
  const browser = await chromium.launch();
  try {
    for (const mode of MODES) {
      if (STATE === "ablauf") await flow(browser, mode, found);
      if (STATE === "zustand") {
        if (mode === MODES[0]) {
          for (const body of [{ action: "apply", address: ADDRESS, kind: "ntpgui", link: "lan" }]) {
            const answer = await fetch(`${BASE}/api/netgps`, { method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" }, body: JSON.stringify(body) });
            if (!answer.ok) found.push(`zustand: ${await answer.text()}`);
          }
        }
        await states(browser, mode, found);
      }
      if (STATE === "schreibschutz") {
        const errors = [];
        const { ctx, page } = await open(browser, mode, errors);
        await look(page, mode, "schreibschutz", found, { primary: 0, yes: ["Nur Ansicht"], no: ["GPS-Gerät einrichten"] });
        if (errors.length) found.push(`${STATE}: Konsole: ${errors.join(" | ")}`);
        await ctx.close();
      }
    }
  } finally {
    await browser.close();
  }
  console.log(`${STATE}: ${found.length ? `${found.length} Befund(e)` : "geprüft"}`);
  for (const f of found) console.error(`  - ${f}`);
  if (found.length) process.exit(1);
}

run().catch((error) => { console.error(error); process.exit(2); });
