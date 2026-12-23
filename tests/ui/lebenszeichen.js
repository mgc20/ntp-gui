// Rundgang „Lebenszeichen empfangen“ – gestartet von lebenszeichen.sh mit einem echten Testserver.
//
// Geprüft bei 390 und 1440 px, hell und dunkel:
//  * „+ Lebenszeichen“ öffnet das Formular mit 1 Tag und 30 Minuten, der Fokus steht im Namen,
//  * ungültige Werte lehnt der Server mit Klartext ab, die Eingaben bleiben,
//  * nach dem Anlegen steht die Adresse einmal da und hat den Fokus; ein Aufruf macht den Eintrag „gut“, /fail „meldet Fehler“,
//  * nach „Ich habe sie gespeichert“ steht die Adresse nirgends mehr, „Neue Adresse erzeugen“ macht die alte ungültig,
//  * eine markierte Adresse bleibt beim Nachladen markiert,
//  * Bearbeiten und Löschen, keine Überbreite, keine hellen Flächen im Dunkelmodus, kein Konsolenfehler.
// Aufruf: node tests/ui/lebenszeichen.js <Basis>
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel");

const BASE = process.argv[2];
const SHOTS = process.env.TOUR_SHOTS || "";
const NAME = "Sicherung mit einem ziemlich langen Namen im Keller";

async function main() {
  const found = [];
  const lines = [];
  const browser = await chromium.launch();
  try {
    await fetch(`${BASE}/api/setup`, { method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" },
      body: JSON.stringify({ action: "done" }) });
    for (const mode of MODES) {
      const { width, theme } = mode;
      const tag = `${width} ${theme}`;
      const sfx = theme === "light" ? "" : "_dunkel";
      const errors = [];
      const ctx = await openContext(browser, mode);
      const page = await ctx.newPage();
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("dialog", (d) => d.accept());
      // Die absichtlich ungültige Eingabe (422) meldet der Browser selbst als Ladefehler – kein Befund.
      page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("status of 422")) errors.push(m.text()); });
      const check = (ok, text) => { if (!ok) found.push(`${tag}: ${text}`); };
      const shot = async (name) => { if (SHOTS) await page.locator("#pings").screenshot({ path: `${SHOTS}/lebenszeichen_${name}_${width}${sfx}.png` }); };
      const overflow = async (where) => {
        const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        check(over <= 1, `${where}: waagerechte Überbreite ${over} px`);
      };
      const badge = (text) => page.waitForSelector(`#pings .peer-tile .badge:has-text('${text}')`, { timeout: 25000 });

      await page.goto(`${BASE}/#/system/benachrichtigungen`, { waitUntil: "load" });
      await page.click("#pings button:has-text('+ Lebenszeichen')", { timeout: 20000 });
      await page.waitForSelector("#ping-editor", { timeout: 10000 });
      const inputs = page.locator("#ping-editor input");
      check(await inputs.nth(0).evaluate((n) => n === document.activeElement), "Fokus nicht im Namen");
      check(await inputs.nth(1).inputValue() === "1" && await inputs.nth(2).inputValue() === "30", "falsche Vorgaben");
      await inputs.nth(0).fill(NAME);
      await inputs.nth(1).fill("99");
      await page.click("#ping-editor button.primary");
      await page.waitForSelector("#ping-editor .notice-copy", { timeout: 10000 });
      check(await inputs.nth(0).inputValue() === NAME && await inputs.nth(1).inputValue() === "99", "Eingaben nach Fehler verloren");
      await overflow("Editor");
      await darkFindings(page, mode, `${tag} Editor`, found, "#ping-editor");
      if (SHOTS) await page.locator("#ping-editor").screenshot({ path: `${SHOTS}/lebenszeichen_editor_${width}${sfx}.png` });

      await inputs.nth(1).fill("5");
      await page.click("#ping-editor button.primary");
      await page.waitForSelector("#ping-address", { timeout: 10000 });
      check(await page.evaluate(() => document.activeElement?.id === "ping-address"), "Fokus nicht auf der Adresse");
      const first = (await page.textContent("#ping-address code")).trim();
      check(first.startsWith(`${BASE}/ping/`), `unerwartete Adresse ${first}`);
      await badge("wartet");
      check((await fetch(first)).status === 200, "Adresse gilt nicht");
      await badge("gut");
      await overflow("Karte");
      await darkFindings(page, mode, `${tag} Karte`, found, "#pings");
      await shot("adresse");
      if (!lines.length) {   // einmal reicht: Die Seite lädt alle 15 s nach
        const marked = () => page.evaluate(() => String(window.getSelection()));
        await page.evaluate(() => window.getSelection().selectAllChildren(document.querySelector("#ping-address code")));
        await page.waitForTimeout(17000);
        check((await marked()).trim() === first, "Markierung der Adresse geht beim Nachladen verloren");
        await page.evaluate(() => window.getSelection().removeAllRanges());
      }
      check((await fetch(`${first}/fail`, { method: "POST", body: "x" })).status === 200, "/fail gilt nicht");
      await badge("meldet Fehler");

      await page.click("#ping-address button:has-text('Ich habe sie gespeichert')");
      await page.waitForSelector("#ping-address", { state: "detached", timeout: 10000 });
      check(!(await page.content()).includes(first.split("/ping/")[1]), "Adresse steht nach „Ich habe sie gespeichert“ noch auf der Seite");
      await shot("fehler");

      await page.click("#pings .peer-tile button:has-text('Bearbeiten')");
      await page.locator("#ping-editor input").nth(0).fill("Keller");
      await page.click("#ping-editor button.primary");
      await page.waitForSelector("#ping-editor", { state: "detached", timeout: 10000 });
      await page.waitForSelector("#pings .peer-name:text-is('Keller')", { timeout: 10000 });

      await page.click("#pings .peer-tile button:has-text('Neue Adresse erzeugen')");
      await page.waitForSelector("#ping-address", { timeout: 10000 });
      const second = (await page.textContent("#ping-address code")).trim();
      check(second !== first && (await fetch(first)).status === 404, "alte Adresse gilt noch");
      check((await fetch(second)).status === 200, "neue Adresse gilt nicht");

      await page.click("#pings .peer-tile button:has-text('Löschen')");
      await page.waitForSelector("#pings .peer-tile", { state: "detached", timeout: 10000 });
      check(!await page.$("#ping-address"), "Adresse bleibt nach dem Löschen stehen");
      check((await fetch(second)).status === 404, "gelöschte Adresse gilt noch");
      await shot("leer");
      await overflow("Seite");
      await darkFindings(page, mode, tag, found);
      if (errors.length) found.push(`${tag}: Konsole: ${errors.join(" | ")}`);
      lines.push(`${tag} geprüft`);
      await ctx.close();
    }
  } finally {
    await browser.close();
  }
  for (const line of lines) console.log(line);
  if (found.length) {
    console.error(`Rundgang „Lebenszeichen empfangen“: ${found.length} Befund(e)`);
    for (const f of found) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log("Rundgang „Lebenszeichen empfangen“: ohne Befund");
}

main().catch((error) => { console.error(error); process.exit(2); });
