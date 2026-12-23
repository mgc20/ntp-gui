// Rundgang „Sicherung abholen lassen“ (1.16) – gestartet von abholen.sh mit einem echten Testserver.
//
// Geprüft:
//  * #/system/einstellungen?s=zugang&scope=backup wählt das Recht „nur Sicherung abholen“ vor; die Erklärung unter
//    der Auswahl nennt Download und Liste, HTTPS bzw. das eigene Netz und dass keine Passwörter enthalten sind,
//  * der angelegte Schlüssel steht mit Warn-Badge in der Liste,
//  * mit dem Schlüssel: Sicherung 200 (gzip), zweite Abholung 429 mit Retry-After, Liste 200, Status und
//    Einstellungen 403,
//  * ?scope=check wählt „nur Statusabfrage (Monitoring)“ vor und zeigt dessen Erklärung,
//  * kein Konsolen-/Seitenfehler, keine waagerechte Überbreite – bei 390 und 1440 px, hell und dunkel,
//  * im Dunkelmodus keine hellen Flächen im Schlüssel-Dialog und auf der Seite (dunkel.js).
// Aufruf: node tests/ui/abholen.js <Basis>
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel");

const BASE = process.argv[2];
const SHOTS = process.env.TOUR_SHOTS || "";

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

async function fetchWith(token, path) {
  const resp = await fetch(`${BASE}${path}`, { headers: { Authorization: `Bearer ${token}` } });
  const body = Buffer.from(await resp.arrayBuffer());
  return { status: resp.status, body, retry: resp.headers.get("retry-after"), type: resp.headers.get("content-type") };
}

async function main() {
  const found = [];
  const lines = [];
  const browser = await chromium.launch();
  try {
    await fetch(`${BASE}/api/setup`, { method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" },
      body: JSON.stringify({ action: "done" }) });
    let round = 0;
    for (const mode of MODES) {
      const { width, theme } = mode;
      const tag = `${width} ${theme}`;
      const sfx = theme === "light" ? "" : "_dunkel";
      round += 1;
      const errors = [];
      const ctx = await openContext(browser, mode);
      const page = await ctx.newPage();
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
      // Recht „check“: Vorwahl und Erklärung (der Monitoring-Schlüssel kommt aus derselben Karte).
      const cp = await ctx.newPage();
      cp.on("pageerror", (e) => errors.push(e.message));
      cp.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
      await cp.goto(`${BASE}/#/system/einstellungen?s=zugang&scope=check`, { waitUntil: "load" });
      await cp.waitForSelector("select[aria-label='Recht']", { timeout: 20000 });
      const checkPick = await cp.$eval("select[aria-label='Recht']", (s) => ({ value: s.value, text: s.selectedOptions[0].textContent }));
      if (checkPick.value !== "check" || checkPick.text !== "nur Statusabfrage (Monitoring)") found.push(`${tag}: Vorwahl check ${JSON.stringify(checkPick)}`);
      const checkNote = await cp.$eval("#apikey-scope-note", (n) => ({ hidden: n.hidden, text: n.textContent }));
      if (checkNote.hidden || !checkNote.text.includes("GET /api/v1/check")) found.push(`${tag}: Erklärung zu check ${JSON.stringify(checkNote)}`);
      await darkFindings(cp, mode, `${tag} check`, found, ".card:has(#apikey-scope-note)");
      if (SHOTS) await cp.locator(".card", { has: cp.locator("#apikey-scope-note") }).screenshot({ path: `${SHOTS}/abholen_check_${width}${sfx}.png` });
      await cp.close();

      await page.goto(`${BASE}/#/system/einstellungen?s=zugang&scope=backup`, { waitUntil: "load" });
      await page.waitForSelector("select[aria-label='Recht']", { timeout: 20000 });
      const chosen = await page.$eval("select[aria-label='Recht']", (s) => ({ value: s.value, text: s.selectedOptions[0].textContent }));
      if (chosen.value !== "backup" || chosen.text !== "nur Sicherung abholen") found.push(`${tag}: Vorwahl ${JSON.stringify(chosen)}`);
      const note = await page.$eval("#apikey-scope-note", (n) => ({ hidden: n.hidden, text: n.textContent }));
      if (note.hidden) found.push(`${tag}: Erklärung zum Recht fehlt`);
      for (const want of ["/api/v1/backup", "/api/v1/backup/list", "HTTPS", "eigenen Netz", "keine Passwörter", "Ereignisprotokoll"]) {
        if (!note.text.includes(want)) found.push(`${tag}: Erklärung ohne „${want}“`);
      }
      // Wechsel auf „nur lesen“ blendet die Erklärung aus, zurück blendet sie wieder ein.
      await page.selectOption("select[aria-label='Recht']", "read");
      if (!(await page.$eval("#apikey-scope-note", (n) => n.hidden))) found.push(`${tag}: Erklärung bei „nur lesen“ sichtbar`);
      await page.selectOption("select[aria-label='Recht']", "backup");

      await page.fill("input[aria-label='Name des Schlüssels']", `NAS ${round}`);
      const cardBox = page.locator(".card", { has: page.locator("#apikey-scope-note") });
      if (SHOTS) await cardBox.screenshot({ path: `${SHOTS}/abholen_dialog_${width}${sfx}.png` });
      await page.click("button:has-text('Schlüssel anlegen')");
      await page.waitForSelector(".apikey-new code", { timeout: 10000 });
      const token = (await page.textContent(".apikey-new code")).trim();
      if (!/^ntpg_[A-Za-z0-9_-]{32}$/.test(token)) found.push(`${tag}: Schlüssel nicht angezeigt`);
      const item = page.locator(".apikey", { hasText: `NAS ${round}` });
      await item.waitFor({ timeout: 10000 });
      const badgeTone = await item.locator(".badge").first().getAttribute("data-tone");
      const badgeText = await item.locator(".badge").first().textContent();
      if (badgeText.trim() !== "nur Sicherung abholen" || badgeTone !== "warn") found.push(`${tag}: Badge ${badgeText} ${badgeTone}`);
      if (SHOTS) await cardBox.screenshot({ path: `${SHOTS}/abholen_schluessel_${width}${sfx}.png` });

      const first = await fetchWith(token, "/api/v1/backup");
      if (first.status !== 200 || first.body[0] !== 0x1f || first.body[1] !== 0x8b) found.push(`${tag}: Abholung ${first.status} ${first.type}`);
      const second = await fetchWith(token, "/api/v1/backup");
      if (second.status !== 429 || !second.retry) found.push(`${tag}: zweite Abholung ${second.status} Retry-After ${second.retry}`);
      const list = await fetchWith(token, "/api/v1/backup/list");
      if (list.status !== 200) found.push(`${tag}: Liste ${list.status}`);
      for (const path of ["/api/v1/status", "/api/v1/settings", "/metrics"]) {
        const other = await fetchWith(token, path);
        if (other.status !== 403) found.push(`${tag}: ${path} ${other.status}`);
      }

      const over = await overflow(page);
      if (over > 1) found.push(`${tag}: waagerechte Überbreite ${over} px`);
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
    console.error(`Rundgang „Sicherung abholen“: ${found.length} Befund(e)`);
    for (const f of found) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log("Rundgang „Sicherung abholen“: ohne Befund");
}

main().catch((error) => { console.error(error); process.exit(2); });
