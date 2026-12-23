// Rundgang „Clients einrichten – Konfigurator“ (1.16) – gestartet von konfigurator.sh mit einem echten Testserver.
//
// Geprüft:
//  * Clients-Seite verlinkt den Konfigurator; #/clients/einrichten zeigt Eingaben, Formate und die chrony-Ausgabe,
//  * weitere Server und Poll-Intervall landen in der Ausgabe (minpoll 6), jedes Format hat eine Prüfzeile,
//  * NTS wird ohne aktiven NTS-Server nicht angeboten,
//  * „Dieser Server“ ist mit der unter „Eigene Geräte“ gespeicherten Adresse vorausgefüllt und angehakt; das Feld
//    endet nicht rechts von den übrigen Eingabefeldern,
//  * Windows: Download der .reg-Datei mit Kopfzeile und CRLF,
//  * eingeschleuste Zeichen (Anführungszeichen, Semikolon) werden mit Klartextfehler abgelehnt,
//  * „Hat es geklappt?“ erkennt den bekannten Client 192.0.2.10 passiv,
//  * kein Konsolen-/Seitenfehler, keine waagerechte Überbreite – bei 390 und 1440 px, hell und dunkel,
//  * im Dunkelmodus keine hellen Flächen auf der Seite (dunkel.js).
// Aufruf: node tests/ui/konfigurator.js <Basis>
const fs = require("fs");
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel");

const BASE = process.argv[2];
const SHOTS = process.env.TOUR_SHOTS || "";
const DOWNLOADS = process.env.TOUR_DOWNLOADS || require("os").tmpdir();
const FORMATS = [["chrony", "chronyc sources"], ["systemd-timesyncd", "timedatectl timesync-status"],
  ["Windows", "w32tm /query /status"], ["cloud-init", "cloud-init status"], ["Ansible", "chronyc sources"],
  ["DHCP", "dnsmasq --test"]];

// Format → Antwort auf „Wo möchtest du die Zeit eintragen?“
const PLACE = { chrony: "Linux", "systemd-timesyncd": "Linux", Windows: "Windows", "cloud-init": "Viele Rechner",
  Ansible: "Viele Rechner", DHCP: "Router" };

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

async function output(page) {
  await page.waitForTimeout(900);
  return page.textContent(".clientconf-result");
}

async function main() {
  const found = [];
  const lines = [];
  const browser = await chromium.launch();
  try {
    await fetch(`${BASE}/api/setup`, { method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" },
      body: JSON.stringify({ action: "done" }) });
    const conf = await fetch(`${BASE}/api/owndevices/config`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" }, body: JSON.stringify({ server_ip: "192.168.1.10" }) });
    if (!conf.ok) found.push(`Adresse dieser Instanz nicht gespeichert: HTTP ${conf.status}`);
    for (const mode of MODES) {
      const { width, theme } = mode;
      const tag = `${width} ${theme}`;
      const shot = (name) => (theme === "light" ? name : `${name}_dunkel`);
      const errors = [];
      const ctx = await openContext(browser, mode, { acceptDownloads: true });
      const page = await ctx.newPage();
      page.on("pageerror", (e) => errors.push(e.message));
      // Die absichtlich ungültige Eingabe (400) meldet der Browser selbst als Ladefehler – kein Befund.
      page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("status of 400")) errors.push(m.text()); });
      await page.goto(`${BASE}/#/clients`, { waitUntil: "load" });
      await page.click(".area-tab:has-text('Gerät einrichten')", { timeout: 20000 });
      await page.click(".place-tile:has-text('Linux')", { timeout: 20000 });
      await page.waitForSelector(".clientconf-inputs", { timeout: 20000 });
      const all = await page.textContent("main");
      if (!all.includes("Hat es geklappt?")) found.push(`${tag}: Bereich „Hat es geklappt?“ fehlt`);
      if (!all.includes("NTS ist auf diesem Server aus")) found.push(`${tag}: NTS-Hinweis fehlt`);
      if (await page.$("text=Mit NTS")) found.push(`${tag}: NTS angeboten, obwohl nicht aktiv`);

      await page.waitForFunction(() => document.querySelector("input[aria-label='Adresse dieses Servers']")?.value, null,
        { timeout: 10000 }).catch(() => {});
      const own = await page.evaluate(() => {
        const box = document.querySelector(".clientconf-own input[type='checkbox']");
        const input = document.querySelector("input[aria-label='Adresse dieses Servers']");
        const other = document.querySelector(".clientconf-servers .clientconf-field input");
        return { value: input.value, checked: box.checked, right: input.getBoundingClientRect().right,
          otherRight: other.getBoundingClientRect().right, source: document.querySelector(".clientconf-own-source")?.textContent || "" };
      });
      if (own.value !== "192.168.1.10" || !own.checked) found.push(`${tag}: gespeicherte Adresse nicht übernommen ${JSON.stringify(own)}`);
      if (!own.source.includes("Eigene Geräte")) found.push(`${tag}: Herkunft der Adresse fehlt`);
      if (own.right > own.otherRight + 1) found.push(`${tag}: Feld „Dieser Server“ breiter als die übrigen (${own.right} > ${own.otherRight})`);
      await page.fill("input[aria-label='Adresse dieses Servers']", "192.168.1.10");
      await page.check(".clientconf-own input[type='checkbox']");
      await page.fill("input[placeholder^='z. B. zeit2']", "zeit2.heim.lan, 192.168.1.11");
      await page.selectOption("select[aria-label='Abfrageintervall']", "6");
      await page.fill("input[placeholder='z. B. pool.ntp.org']", "pool.ntp.org");
      let text = await output(page);
      for (const want of ["server 192.168.1.10 iburst minpoll 6 maxpoll 6 prefer", "server zeit2.heim.lan",
        "pool pool.ntp.org iburst maxsources 2", "/etc/chrony/sources.d/ntp-gui.sources", "chronyc reload sources"]) {
        if (!text.includes(want)) found.push(`${tag}: chrony ohne „${want}“`);
      }
      if (width === 1440 && SHOTS) {
        await page.screenshot({ path: `${SHOTS}/${shot("konfigurator_1440")}.png`, fullPage: true });
      }
      for (const [label, check] of FORMATS) {
        await page.click(`.place-chip:has-text('${PLACE[label]}')`);
        await page.waitForSelector(`.place-chip[aria-current]:has-text('${PLACE[label]}')`, { timeout: 10000 });
        const pick = page.locator(`.clientconf-formats button:has-text('${label}')`);
        if (await pick.count()) await pick.click();
        text = await output(page);
        if (!text.includes(check)) found.push(`${tag}: ${label} ohne Prüfzeile „${check}“`);
        if (label === "Windows" && width === 390 && SHOTS) {
          await page.screenshot({ path: `${SHOTS}/${shot("konfigurator_windows_390")}.png`, fullPage: true });
        }
        if (label === "Windows") {
          const [download] = await Promise.all([
            page.waitForEvent("download"),
            page.click(".clientconf-output .snippet:has-text('Registry-Datei') button:has-text('Herunterladen')"),
          ]);
          const target = `${DOWNLOADS}/dl-${width}-${theme}.reg`;
          await download.saveAs(target);
          const reg = fs.readFileSync(target, "latin1");
          if (download.suggestedFilename() !== "ntp-gui.reg") found.push(`${tag}: Dateiname ${download.suggestedFilename()}`);
          if (!reg.startsWith("Windows Registry Editor Version 5.00\r\n")) found.push(`${tag}: .reg ohne Kopfzeile/CRLF`);
          if (/[^\r]\n/.test(reg)) found.push(`${tag}: .reg mit LF ohne CR`);
          if (!reg.includes('"NtpServer"="192.168.1.10,0x9')) found.push(`${tag}: .reg ohne NtpServer`);
        }
        if (label === "DHCP" && !text.includes("dhcp-option=option:ntp-server,192.168.1.10,192.168.1.11")) {
          found.push(`${tag}: DHCP ohne Option 42`);
        }
      }
      if (width === 390 && SHOTS) await page.screenshot({ path: `${SHOTS}/${shot("konfigurator_dhcp_390")}.png`, fullPage: true });

      // Eingeschleuste Zeichen: Klartextfehler statt Ausgabe.
      await page.fill("input[placeholder^='z. B. zeit2']", 'zeit2.heim.lan"; reboot');
      text = await output(page);
      if (!text.includes("Eingabe ungültig") || text.includes("reboot\n")) found.push(`${tag}: Injection nicht abgelehnt: ${text.slice(0, 160)}`);
      if (width === 390 && SHOTS) await page.locator(".clientconf-result").screenshot({ path: `${SHOTS}/${shot("konfigurator_fehler_390")}.png` });
      await page.fill("input[placeholder^='z. B. zeit2']", "zeit2.heim.lan");
      text = await output(page);
      if (text.includes("Eingabe ungültig")) found.push(`${tag}: Fehler bleibt nach Korrektur stehen`);

      // Passiv: der bekannte Client fragt schon.
      await page.fill("input[aria-label='Adresse des eingerichteten Geräts']", "192.0.2.10");
      const seen = await page.textContent(".clientconf-seen");
      if (!seen.includes("fragt diesen Server")) found.push(`${tag}: passiv nicht erkannt: ${seen}`);
      await page.fill("input[aria-label='Adresse des eingerichteten Geräts']", "192.0.2.99");
      const unseen = await page.textContent(".clientconf-seen");
      if (!unseen.includes("noch keine Anfrage")) found.push(`${tag}: unbekanntes Gerät: ${unseen}`);

      const over = await overflow(page);
      if (over > 1) found.push(`${tag}: waagerechte Überbreite ${over} px`);
      if (width === 390 && SHOTS) await page.screenshot({ path: `${SHOTS}/${shot("konfigurator_390")}.png`, fullPage: true });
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
    console.error(`Rundgang „Konfigurator“: ${found.length} Befund(e)`);
    for (const f of found) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log("Rundgang „Konfigurator“: ohne Befund");
}

main().catch((error) => { console.error(error); process.exit(2); });
