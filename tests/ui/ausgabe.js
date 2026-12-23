// Rundgang „Ausgabe vom Gerät prüfen“ (1.16) – gestartet von ausgabe.sh mit einem echten Testserver.
//
// Geprüft:
//  * die Fehlersuche verlinkt die Karte, #/clients/probleme?s=ausgabe springt hin,
//  * w32tm englisch → „fragt time.windows.com statt ntp-gui“, w32tm deutsch → „Local CMOS Clock“,
//  * chronyc -n sources mit der eingetragenen Adresse dieser Instanz → „folgt ntp-gui“,
//  * Unsinn → Klartextfehler, kein Befund; der Text wird nur als Text gezeigt (kein eingeschleustes Element),
//  * „Einstellungen für Windows erzeugen“ öffnet den Konfigurator mit dem Format Windows,
//  * kein Konsolen-/Seitenfehler, keine waagerechte Überbreite – bei 390 und 1440 px, hell und dunkel,
//  * im Dunkelmodus keine hellen Flächen auf der Seite (dunkel.js).
// Aufruf: node tests/ui/ausgabe.js <Basis>
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel");

const BASE = process.argv[2];
const SHOTS = process.env.TOUR_SHOTS || "";
const FIX = process.env.TOUR_FIXTURES || path.join(__dirname, "..", "fixtures", "ausgaben");
const OWN = "192.168.1.10";
const fixture = (name) => fs.readFileSync(path.join(FIX, name), "utf8").replaceAll("192.0.2.10", OWN);
const HEADERS = { "Content-Type": "application/json", "X-NTP-GUI": "1" };

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

async function checkText(page, text) {
  await page.fill("#ausgabe-pruefen textarea", text);
  await page.click("#ausgabe-pruefen button[type='submit']");
  await page.waitForFunction(() => {
    const card = document.getElementById("ausgabe-pruefen");
    return card && (card.querySelector(".oc-result") || card.querySelector(".field-error"))
      && !card.querySelector("button[type='submit'][disabled]");
  }, null, { timeout: 15000 });
  return page.textContent("#ausgabe-pruefen");
}

async function main() {
  const found = [];
  const lines = [];
  const browser = await chromium.launch();
  try {
    await fetch(`${BASE}/api/setup`, { method: "POST", headers: HEADERS, body: JSON.stringify({ action: "done" }) });
    const conf = await fetch(`${BASE}/api/owndevices/config`, { method: "POST", headers: HEADERS,
      body: JSON.stringify({ server_ip: OWN }) });
    if (!conf.ok) found.push(`Adresse dieser Instanz nicht gesetzt: HTTP ${conf.status}`);
    for (const mode of MODES) {
      const { width, theme } = mode;
      const tag = `${width} ${theme}`;
      const sfx = theme === "light" ? "" : "_dunkel";
      const errors = [];
      const ctx = await openContext(browser, mode);
      const page = await ctx.newPage();
      page.on("pageerror", (e) => errors.push(e.message));
      // Der absichtlich unbekannte Text (400) meldet der Browser selbst als Ladefehler – kein Befund.
      page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("status of 400")) errors.push(m.text()); });
      await page.goto(`${BASE}/#/clients/probleme`, { waitUntil: "load" });
      await page.waitForSelector("#fehlersuche .ts-output a", { timeout: 20000 });
      await page.click("#fehlersuche .ts-output a");
      await page.waitForSelector("#ausgabe-pruefen textarea", { timeout: 20000 });
      await page.waitForTimeout(400);
      const focused = await page.evaluate(() => document.activeElement?.tagName);
      if (focused !== "TEXTAREA") found.push(`${tag}: Sprung fokussiert nicht das Feld (${focused})`);
      const intro = await page.textContent("#ausgabe-pruefen");
      for (const cmd of ["w32tm /query /status /verbose", "timedatectl timesync-status", "chronyc -n sources", "ntpq -pn"]) {
        if (!intro.includes(cmd)) found.push(`${tag}: Befehl ${cmd} fehlt`);
      }

      let text = await checkText(page, fixture("w32tm_status_en.txt"));
      if (!text.includes("fragt time.windows.com statt ntp-gui")) found.push(`${tag}: w32tm englisch: ${text.slice(0, 200)}`);
      if (!text.includes("Windows: w32tm /query /status")) found.push(`${tag}: Typ fehlt`);
      if (SHOTS) {
        await page.locator("#ausgabe-pruefen").screenshot({ path: `${SHOTS}/ausgabe_w32tm_${width}${sfx}.png` });
      }
      text = await checkText(page, fixture("w32tm_status_de.txt"));
      if (!text.includes("Quelle: Local CMOS Clock – Windows synchronisiert nicht")) found.push(`${tag}: w32tm deutsch: ${text.slice(0, 200)}`);
      text = await checkText(page, fixture("chronyc_sources_ours.txt"));
      if (!text.includes("folgt ntp-gui, Abweichung +0,3 ms")) found.push(`${tag}: chronyc: ${text.slice(0, 300)}`);
      if (SHOTS) {
        await page.locator("#ausgabe-pruefen").screenshot({ path: `${SHOTS}/ausgabe_chrony_${width}${sfx}.png` });
      }
      text = await checkText(page, "<img src=x onerror=alert(1)>\nHallo");
      if (!text.includes("kenne ich nicht")) found.push(`${tag}: Unsinn ohne Fehler: ${text.slice(0, 200)}`);
      if (await page.$("#ausgabe-pruefen .oc-result")) found.push(`${tag}: Befund trotz Fehler`);
      if (await page.$("#ausgabe-pruefen img")) found.push(`${tag}: eingeschleustes Element`);
      if (SHOTS && width === 390) {
        // Bildschirm statt Element: die untere Leiste verdeckt sonst die Meldung unter dem Feld.
        await page.evaluate(() => document.querySelector("#ausgabe-pruefen .field-error")?.scrollIntoView({ block: "center" }));
        await page.screenshot({ path: `${SHOTS}/ausgabe_fehler_390${sfx}.png` });
      }

      const over = await overflow(page);
      if (over > 1) found.push(`${tag}: waagerechte Überbreite ${over} px`);
      await darkFindings(page, mode, tag, found);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/ausgabe_seite_${width}${sfx}.png`, fullPage: true });

      // Sprung in den Konfigurator mit passendem Format.
      await checkText(page, fixture("w32tm_peers_en.txt"));
      await page.click("#ausgabe-pruefen a:has-text('Einstellungen für Windows erzeugen')");
      await page.waitForSelector(".clientconf-output[data-format]", { timeout: 20000 });
      const pressed = await page.textContent(".place-chip[aria-current]");
      if (pressed !== "Windows") found.push(`${tag}: Konfigurator mit Format ${pressed}`);
      if (errors.length) found.push(`${tag}: Konsole: ${errors.join(" | ")}`);
      lines.push(`${tag} geprüft`);
      await ctx.close();
    }
  } finally {
    await browser.close();
  }
  for (const line of lines) console.log(line);
  if (found.length) {
    console.error(`Rundgang „Ausgabe prüfen“: ${found.length} Befund(e)`);
    for (const f of found) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log("Rundgang „Ausgabe prüfen“: ohne Befund");
}

main().catch((error) => { console.error(error); process.exit(2); });
