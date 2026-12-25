// Rundgang „E-Mail-Kanal“ (1.16) – gestartet von mail.sh mit einem echten Testserver und einem Test-SMTP-Server.
//
// Geprüft:
//  * „+ Kanal“ → Art „E-Mail“ zeigt Mailserver, Verschlüsselung, Port, Absender, Empfänger, Benutzer, Passwort und
//    Tageszusammenfassung (aus); die Felder für Adresse/Thema der HTTP-Kanäle fehlen,
//  * unverschlüsselt an eine öffentliche Adresse wird mit Klartextfehler abgelehnt,
//  * gültiger Kanal wird angelegt, die Testnachricht kommt beim Test-SMTP-Server an (Betreff „[ntp-gui] Test: …“),
//  * kein Konsolen-/Seitenfehler, keine waagerechte Überbreite – bei 390 und 1440 px, hell und dunkel,
//  * im Dunkelmodus keine hellen Flächen im Editor und in der Kanalliste (dunkel.js).
// Aufruf: node tests/ui/mail.js <Basis> <SMTP-Port>
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel");

const BASE = process.argv[2];
const SMTP_PORT = process.argv[3];
const SHOTS = process.env.TOUR_SHOTS || "";
const MAILS = process.env.TOUR_MAILS || "";

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

function mails() {
  if (!MAILS) return [];
  return fs.readdirSync(MAILS).filter((f) => f.endsWith(".eml")).sort().map((f) => fs.readFileSync(path.join(MAILS, f), "utf8"));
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
      // Die absichtlich ungültige Eingabe (422) meldet der Browser selbst als Ladefehler – kein Befund.
      page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("status of 422")) errors.push(m.text()); });
      await page.goto(`${BASE}/#/system/benachrichtigungen`, { waitUntil: "load" });
      await page.waitForSelector("button:has-text('+ Kanal')", { timeout: 20000 });
      await page.click("button:has-text('+ Kanal')");
      await page.waitForSelector("#notify-editor", { timeout: 10000 });
      await page.selectOption("#notify-editor select[aria-label='Art']", "email");
      await page.waitForSelector("#notify-editor input[aria-label='Mailserver']", { timeout: 10000 });
      const editor = await page.textContent("#notify-editor");
      for (const want of ["Verschlüsselung", "Absender", "Empfänger", "Benutzer (optional)", "Passwort", "Tageszusammenfassung"]) {
        if (!editor.includes(want)) found.push(`${tag}: Feld „${want}“ fehlt`);
      }
      if (await page.$("#notify-editor input[aria-label='Adresse']")) found.push(`${tag}: HTTP-Adressfeld bei E-Mail`);
      const digest = await page.$("#notify-editor input[aria-label='Tageszusammenfassung']");
      if (!digest || await digest.isChecked()) found.push(`${tag}: Tageszusammenfassung nicht standardmäßig aus`);

      await page.click("#notify-editor .notify-more summary");
      await page.fill("#notify-editor input[aria-label='Name']", `Mail ${round}`);
      await page.selectOption("#notify-editor select[aria-label='Verschlüsselung']", "plain");
      await page.fill("#notify-editor input[aria-label='Mailserver']", "8.8.8.8");
      await page.fill("#notify-editor input[aria-label='Absender']", "zeitserver@example.org");
      await page.fill("#notify-editor textarea[aria-label='Empfänger']", "admin@example.org");
      await darkFindings(page, mode, `${tag} Editor`, found, "#notify-editor");
      if (SHOTS) await page.locator("#notify-editor").screenshot({ path: `${SHOTS}/mail_dialog_${width}${sfx}.png` });
      await page.click("#notify-editor button:has-text('Nur anlegen')");
      await page.waitForSelector("#notify-editor .field-error[role='alert']", { timeout: 10000 });
      const refused = await page.textContent("#notify-editor .field-error[role='alert']");
      if (!refused.includes("eigenen Netz")) found.push(`${tag}: Klartext an öffentliche Adresse nicht abgelehnt: ${refused}`);
      if (SHOTS && width === 390) await page.locator("#notify-editor").screenshot({ path: `${SHOTS}/mail_fehler_390${sfx}.png` });

      await page.fill("#notify-editor input[aria-label='Mailserver']", "127.0.0.1");
      await page.fill("#notify-editor input[aria-label='Port']", SMTP_PORT);
      await page.click("#notify-editor button:has-text('Nur anlegen')");
      await page.waitForSelector("#notify-editor", { state: "detached", timeout: 10000 });
      const before = mails().length;
      const item = page.locator(".notify-channel", { has: page.getByText(`Mail ${round}`, { exact: true }) });
      await item.locator("button:has-text('Testnachricht senden')").click();
      await page.waitForSelector("text=Testnachricht zugestellt", { timeout: 15000 }).catch(() => found.push(`${tag}: kein „zugestellt“`));
      let after = mails();
      for (let i = 0; i < 30 && after.length <= before; i += 1) {
        await page.waitForTimeout(100);
        after = mails();
      }
      if (after.length !== before + 1) found.push(`${tag}: ${after.length - before} Mail(s) angekommen statt 1`);
      else if (!after[after.length - 1].includes("Subject: [ntp-gui] Test: Testnachricht von ntp-gui")) found.push(`${tag}: Betreff falsch`);
      const card = await item.textContent();
      if (!card.includes("admin@example.org")) found.push(`${tag}: Empfänger fehlt in der Liste`);
      if (SHOTS) await item.screenshot({ path: `${SHOTS}/mail_kanal_${width}${sfx}.png` });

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
    console.error(`Rundgang „E-Mail-Kanal“: ${found.length} Befund(e)`);
    for (const f of found) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log("Rundgang „E-Mail-Kanal“: ohne Befund");
}

main().catch((error) => { console.error(error); process.exit(2); });
