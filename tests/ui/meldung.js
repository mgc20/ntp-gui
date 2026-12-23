// Rundgang „Meldung“ (1.14) – gestartet von meldung.sh mit einem Testserver (erfundenes chronyc, Zustandsdatei,
// Ausgabe durch logtee.py).
//
// Geprüft bei 1440 und 390 px:
//  * chronyd-Ausfall (Zustand „crit“): Uhrqualität und Zeitquellen zeigen eine Meldung mit Code CHRONY_UNREACHABLE,
//    Titel und Ursache; „Was tun?“ führt auf einen existierenden Eintrag der Hilfe (#h-<schlüssel>),
//  * 403: Einstellungen speichern, die Anfrage verliert unterwegs den Kopf X-NTP-GUI (wie bei einem fehlerhaften
//    Proxy) → Meldung mit Code CSRF; Instanzen: Adresse 169.254.169.254 → Meldung NETGUARD_BLOCKED,
//  * „Details kopieren“: Code, Zeit und Endpunkt in der Zwischenablage, ohne IPv4-/IPv6-Muster und ohne Rechnernamen,
//  * „Log dieser Minute“: Log auf der Seite „Diagnose“ mit Filter-Chip „Um … (± 1 Minute)“ und der Zeile
//    „[web] Antwort CSRF (HTTP 403) …“ (4xx neutral, nicht rot) – auch mit einer Browser-Uhr 10 min vor (1440) bzw.
//    nach (390): Zeit und Link folgen der Serveruhr,
//  * Netzfehler beim Speichern (Verbindung abgewiesen): Ursache aus i18n statt des Browsertexts „Failed to fetch“,
//  * kein Konsolen-/Seitenfehler (außer den provozierten Antworten), keine CSP-Verletzung, keine Überbreite.
// Aufruf: node tests/ui/meldung.js <Basis> <Zustandsdatei>
const fs = require("fs");
const { chromium } = require("playwright");

const [BASE, STATE] = [process.argv[2], process.argv[3]];
const SHOTS = process.env.TOUR_SHOTS || "";
const IPV4 = /\b(?:\d{1,3}\.){3}\d{1,3}\b/;
const IPV6 = /(?:[0-9a-f]{1,4}:){2,7}[0-9a-f]{0,4}|(?:[0-9a-f]{0,4}:)*::(?:[0-9a-f]{0,4}:?)*[0-9a-f]/i;

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" }, body: JSON.stringify(body) };
  const response = await fetch(`${BASE}${path}`, options);
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  return { status: response.status, data };
}

async function waitFor(check, tries = 60) {
  for (let i = 0; i < tries; i++) {
    const value = await check();
    if (value) return value;
    await new Promise((r) => setTimeout(r, 500));
  }
  return null;
}

// Die Seiten zeichnen im Takt neu (Status alle paar Sekunden): Eine Aktion, die gerade ein abgehängtes Element
// trifft, wird wiederholt.
async function retry(fn, tries = 6) {
  for (let i = 1; ; i++) {
    try { return await fn(); } catch (error) {
      if (i >= tries || !/not attached|detached|not stable/i.test(String(error.message))) throw error;
      await new Promise((r) => setTimeout(r, 200));
    }
  }
}

// Erwartete Fehler (die provozierten Antworten) zählen nicht als Konsolenfehler.
const EXPECTED = /status of (403|422)|Failed to load resource|ERR_CONNECTION_REFUSED/;

async function openPage(browser, route, width, found, label, { clockOffsetMs = 0 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 900 } });
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE });
  const page = await ctx.newPage();
  if (clockOffsetMs) {
    // Uhr des Betrachter-PCs verstellt: Date.now() und new Date() laufen um clockOffsetMs daneben.
    await page.addInitScript((offset) => {
      const RealDate = Date;
      class ShiftedDate extends RealDate {
        constructor(...args) { if (args.length) super(...args); else super(RealDate.now() + offset); }
        static now() { return RealDate.now() + offset; }
      }
      window.Date = ShiftedDate;
    }, clockOffsetMs);
  }
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && !EXPECTED.test(m.text())) errors.push(m.text()); });
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => {
    window.__csp = (window.__csp || []).concat(`${e.violatedDirective} ${e.blockedURI}`);
  }));
  await page.goto(`${BASE}/${route}`, { waitUntil: "load" });
  return { ctx, page, done: async () => {
    const result = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth, csp: window.__csp || [] }));
    if (result.overflow > 1) found.push(`${label}: waagerechte Überbreite ${result.overflow} px`);
    if (result.csp.length) found.push(`${label}: CSP ${result.csp.join(", ")}`);
    for (const error of errors) found.push(`${label}: ${error}`);
    await ctx.close();
  } };
}

// Eine Meldung prüfen: Titel, Ursache, „Was tun?“ (existierender Hilfe-Anker), kopierte Details, Log-Link.
async function checkNotice(page, selector, code, label, found, lines, { shot, helpCheck = true } = {}) {
  // Locator statt Element: Die Seite zeichnet im Takt neu, ein festgehaltenes Element wäre dann abgehängt.
  const notice = page.locator(`${selector} .notice[data-code="${code}"]`).first();
  if (!(await notice.waitFor({ timeout: 20000 }).then(() => true).catch(() => false))) {
    found.push(`${label}: keine Meldung ${code}`);
    return null;
  }
  await retry(() => notice.scrollIntoViewIfNeeded());
  const info = await retry(() => notice.evaluate((n) => ({
    title: n.querySelector(".notice-title")?.textContent || "",
    cause: n.querySelector(".notice-cause")?.textContent || "",
    help: n.querySelector(".notice-help")?.getAttribute("href") || "",
    log: n.querySelector(".notice-log")?.getAttribute("href") || "",
    copy: n.querySelector(".notice-copy")?.textContent || "",
  })));
  if (!info.title.trim() || !info.cause.trim()) found.push(`${label}: Titel/Ursache leer: ${JSON.stringify(info)}`);
  if (!/^#\/hilfe\/fehlermeldungen\/err_[a-z_]+$/.test(info.help)) found.push(`${label}: „Was tun?“ ${info.help}`);
  if (!/^#\/system\/diagnose\?minute=\d{10}$/.test(info.log)) found.push(`${label}: Log-Link ${info.log}`);
  if (info.copy !== "Details kopieren") found.push(`${label}: Knopf „Details kopieren“ fehlt`);
  if (shot && SHOTS) await retry(() => notice.screenshot({ path: `${SHOTS}/${shot}.png` }));
  await page.evaluate(() => navigator.clipboard.writeText(""));
  await retry(() => notice.locator(".notice-copy").click());
  const copied = await waitFor(() => page.evaluate(() => navigator.clipboard.readText()), 20);
  if (!copied) found.push(`${label}: nichts kopiert`);
  else {
    if (!copied.includes(`Code: ${code}`) || !/Zeit: \d{4}-\d\d-\d\d \d\dh\d\d UTC/.test(copied) || !copied.includes("Endpunkt: ")) {
      found.push(`${label}: Details unvollständig: ${copied}`);
    }
    if (IPV4.test(copied) || IPV6.test(copied)) found.push(`${label}: Adresse in den Details: ${copied}`);
    if (/169\.254|example|fritz/.test(copied)) found.push(`${label}: Name/Adresse in den Details: ${copied}`);
    lines.push(`${label}: ${info.title} – ${copied.split("\n").slice(1, 5).join(" · ")}`);
  }
  if (helpCheck) {
    const key = info.help.split("/").pop();
    const helpPage = await page.context().newPage();
    await helpPage.goto(`${BASE}/${info.help}`, { waitUntil: "load" });
    const entry = await helpPage.waitForSelector(`#h-${key}.is-focus`, { timeout: 10000 }).catch(() => null);
    if (!entry) found.push(`${label}: Hilfe-Anker #h-${key} fehlt`);
    await helpPage.close();
  }
  return info;
}

async function main() {
  const found = [];
  const lines = [];
  const browser = await chromium.launch();
  try {
    await api("/api/setup", { action: "done" });
    // chronyd-Ausfall
    fs.writeFileSync(STATE, "crit\n");
    const down = await waitFor(async () => {
      const s = (await api("/api/status")).data;
      return s && s.chrony_running === false && s.chrony_error ? s : null;
    });
    if (!down) found.push("Status: chrony_running bleibt true");
    else lines.push(`Status: chrony_error ${JSON.stringify(down.chrony_error)}`);

    for (const width of [1440, 390]) {
      const uq = await openPage(browser, "#/uhr/qualitaet", width, found, `Uhrqualität ${width}`);
      await checkNotice(uq.page, "main", "CHRONY_UNREACHABLE", `Uhrqualität ${width}`, found, lines,
        { shot: `meldung_chrony_${width}` });
      if (SHOTS) await uq.page.screenshot({ path: `${SHOTS}/meldung_uhrqualitaet_${width}.png`, fullPage: false });
      await uq.done();
      const src = await openPage(browser, "#/quellen", width, found, `Zeitquellen ${width}`);
      await checkNotice(src.page, "main", "CHRONY_UNREACHABLE", `Zeitquellen ${width}`, found, lines, { helpCheck: false });
      const text = await src.page.evaluate(() => document.querySelector("main")?.innerText || "");
      if (text.includes("Keine Zeitquellen konfiguriert")) found.push(`Zeitquellen ${width}: „Keine Zeitquellen konfiguriert“ trotz Ausfall`);
      if (SHOTS) await src.page.screenshot({ path: `${SHOTS}/meldung_quellen_${width}.png`, fullPage: false });
      await src.done();
    }
    fs.writeFileSync(STATE, "ok\n");
    await waitFor(async () => (await api("/api/status")).data?.chrony_running === true);

    for (const width of [1440, 390]) {
      // 403: Einstellungen speichern ohne den Kopf X-NTP-GUI (ein Proxy, der ihn verliert).
      // Browser-Uhr absichtlich 10 min daneben: „Log dieser Minute“ muss trotzdem die Zeile finden.
      const st = await openPage(browser, "#/system/einstellungen?s=zugang", width, found, `Einstellungen ${width}`,
        { clockOffsetMs: width === 1440 ? 600000 : -600000 });
      const { page } = st;
      await page.route("**/api/settings", async (route) => {
        if (route.request().method() !== "POST") return route.continue();
        const headers = { ...route.request().headers() };
        delete headers["x-ntp-gui"];
        return route.continue({ headers });
      });
      const input = page.locator("#row-web_title input").first();
      await input.waitFor({ timeout: 20000 });
      await page.waitForTimeout(1000);   // Einstellungen und Geräte nachgeladen – danach zeichnet die Seite nicht mehr neu
      await input.fill(`Rundgang ${width}`);
      await page.click(".save-bar .button.primary");
      const info = await checkNotice(page, ".settings-save-notice", "CSRF", `Einstellungen ${width}`, found, lines,
        { shot: `meldung_403_${width}` });
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/meldung_einstellungen_${width}.png`, fullPage: false });
      // Log dieser Minute
      if (info) {
        // Ungespeicherte Änderung: Die Rückfrage beim Verlassen bestätigen.
        page.once("dialog", (dialog) => dialog.accept());
        await page.click(".settings-save-notice .notice-log");
        await page.waitForSelector(".diag-minute", { timeout: 20000 }).catch(() => found.push(`Log ${width}: kein Filter-Chip`));
        const chip = await page.evaluate(() => document.querySelector(".diag-minute")?.textContent || "");
        if (!/^Um .*\d\d:\d\d \(± 1 Minute\)/.test(chip) || /\d\d:\d\d:\d\d/.test(chip)) found.push(`Log ${width}: Chip „${chip}“`);
        const hit = await page.waitForFunction(() => [...document.querySelectorAll(".diag-log-line")]
          .some((n) => /\[web\] Antwort CSRF \(HTTP 403\) bei POST \/api\/settings/.test(n.textContent)
            && n.dataset.level === "info"), null, { timeout: 20000 })
          .catch(() => null);
        if (!hit) found.push(`Log ${width}: Zeile „[web] Antwort CSRF …“ (neutral) fehlt`);
        const logText = await page.evaluate(() => [...document.querySelectorAll(".diag-log-text")].map((n) => n.textContent).join("\n"));
        if (/^@\d+ /m.test(logText)) found.push(`Log ${width}: Stempel sichtbar`);
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/meldung_log_${width}.png`, fullPage: false });
      }
      await st.done();

      // Netzfehler: Die Verbindung wird abgewiesen – Ursache aus i18n, nicht der Browsertext.
      const net = await openPage(browser, "#/system/einstellungen?s=zugang", width, found, `Netzfehler ${width}`);
      await net.page.route("**/api/settings", (route) => (route.request().method() === "POST"
        ? route.abort("connectionrefused") : route.continue()));
      const netInput = net.page.locator("#row-web_title input").first();
      await netInput.waitFor({ timeout: 20000 });
      await net.page.waitForTimeout(1000);
      await netInput.fill(`Netz ${width}`);
      await net.page.click(".save-bar .button.primary");
      const netNotice = net.page.locator('.settings-save-notice .notice[data-code="NETWORK"]').first();
      if (!(await netNotice.waitFor({ timeout: 20000 }).then(() => true).catch(() => false))) {
        found.push(`Netzfehler ${width}: keine Meldung NETWORK`);
      } else {
        const cause = await retry(() => netNotice.evaluate((n) => n.querySelector(".notice-cause")?.textContent || ""));
        if (/failed to fetch/i.test(cause) || !cause.includes("keine Verbindung zum Server")) {
          found.push(`Netzfehler ${width}: Ursache „${cause}“`);
        }
        lines.push(`Netzfehler ${width}: ${cause.replace(/\s*ⓘ\s*$/, "")}`);
        if (SHOTS) await retry(() => netNotice.screenshot({ path: `${SHOTS}/meldung_netz_${width}.png` }));
      }
      net.page.once("dialog", (dialog) => dialog.accept());
      await net.done();

      // Instanzen: gesperrtes Ziel
      const inst = await openPage(browser, "#/system/instanzen", width, found, `Instanzen ${width}`);
      await inst.page.click("text=+ Server");
      await inst.page.fill('#peer-editor input[type="text"] >> nth=0', "Metadaten");
      await inst.page.fill('#peer-editor input[inputmode="url"]', "http://169.254.169.254");
      await inst.page.fill('#peer-editor input[type="password"]', `ntpg_${"a".repeat(32)}`);
      await inst.page.click("#peer-editor .button.primary");
      await checkNotice(inst.page, "#peer-editor", "NETGUARD_BLOCKED", `Instanzen ${width}`, found, lines,
        { shot: `meldung_instanzen_${width}` });
      await inst.done();
    }
  } finally {
    try { fs.writeFileSync(STATE, "ok\n"); } catch { /* egal */ }
    await browser.close();
  }
  for (const line of lines) console.log(line);
  if (found.length) {
    console.error(`${found.length} Befund(e):`);
    for (const item of found) console.error(`  - ${item}`);
    process.exit(1);
  }
  console.log("Rundgang „Meldung“: alles in Ordnung");
}

main().catch((error) => { console.error(error); process.exit(2); });
