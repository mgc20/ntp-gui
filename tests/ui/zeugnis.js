// Rundgang „Quellen-Zeugnis“ (1.14, Zeitquellen-Seite) – gestartet von zeugnis.sh mit einem Testserver mit sieben
// Tagen erfundenem Verlauf (A, seed_zeugnis.py) und einem ohne Verlauf (B).
//
// Geprüft:
//  * A: Tabelle „Zeugnis“ mit Note je Quelle; 198.51.100.7 (um +5 ms verstellt) hat eine schlechte Note mit
//    „systematischer Versatz“ und einen Versatz um +5 ms; Pool-Mitglieder unter pool.example.org; Umschalter
//    7/30 Tage lädt das 30-Tage-Zeugnis; die Übersicht zeigt den Hinweis „… liegt systematisch daneben“,
//  * B: „Noch keine Daten. Die erste Bewertung kommt nach einer Stunde.“,
//  * ein Schlüssel mit Recht „summary“ bekommt 403 auf /api/v1/sources/report,
//  * kein Konsolen-/Seitenfehler, keine CSP-Verletzung, keine waagerechte Überbreite – bei 390 und 1440 px.
// Aufruf: node tests/ui/zeugnis.js <Basis A> <Basis B>
const { chromium } = require("playwright");

const [A, B] = [process.argv[2], process.argv[3]];
const SHOTS = process.env.TOUR_SHOTS || "";
const SHIFTED = "198.51.100.7";

async function api(base, path, body, headers = {}) {
  const options = body === undefined ? { headers } : {
    method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1", ...headers }, body: JSON.stringify(body) };
  const response = await fetch(`${base}${path}`, options);
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  return { status: response.status, data };
}

async function openPage(browser, base, route, width, found, label) {
  const ctx = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 900 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => {
    window.__csp = (window.__csp || []).concat(`${e.violatedDirective} ${e.blockedURI}`);
  }));
  await page.goto(`${base}/${route}`, { waitUntil: "load" });
  return { ctx, page, done: async () => {
    const result = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth, csp: window.__csp || [] }));
    if (result.overflow > 1) found.push(`${label}: waagerechte Überbreite ${result.overflow} px`);
    if (result.csp.length) found.push(`${label}: CSP ${result.csp.join(", ")}`);
    for (const error of errors) found.push(`${label}: ${error}`);
    await ctx.close();
  } };
}

async function waitReport(base) {
  // Das 7-Tage-Zeugnis rechnet der Server nach dem Start im Hintergrund; der Hinweis erscheint, sobald es da ist.
  for (let i = 0; i < 60; i++) {
    const res = await api(base, "/api/status");
    if ((res.data?.insights || []).some((item) => String(item.key || "").startsWith("report_offset:"))) return res.data;
    await new Promise((r) => setTimeout(r, 500));
  }
  return null;
}

async function main() {
  const found = [];
  const lines = [];
  const browser = await chromium.launch();
  try {
    for (const base of [A, B]) await api(base, "/api/setup", { action: "done" });
    const status = await waitReport(A);
    if (!status) found.push("Übersicht: kein Hinweis „systematisch daneben“ aus dem Zeugnis");
    else lines.push(`Hinweis: ${status.insights.find((i) => String(i.key).startsWith("report_offset:")).title}`);

    const report = (await api(A, "/api/v1/sources/report?days=7")).data || {};
    const shifted = (report.sources || []).find((s) => s.name === SHIFTED);
    if (!shifted || shifted.grade < 4 || !shifted.flags.includes("offset") || Math.abs(shifted.offset_median_s - 0.005) > 0.0005) {
      found.push(`API: ${SHIFTED} nicht markiert: ${JSON.stringify(shifted)}`);
    } else lines.push(`API: ${SHIFTED} Note ${shifted.grade}, Versatz ${shifted.offset_median_s} s, ${shifted.flags.join(", ")}`);
    if (!(report.groups || []).some((g) => g.name === "pool.example.org" && g.members.length === 2)) {
      found.push(`API: Pool-Gruppe fehlt: ${JSON.stringify(report.groups)}`);
    }
    const key = (await api(A, "/api/apikeys", { name: "Verbund", scope: "summary" })).data.token;
    const denied = await api(A, "/api/v1/sources/report", undefined, { Authorization: `Bearer ${key}` });
    if (denied.status !== 403) found.push(`summary-Schlüssel: ${denied.status} statt 403`);
    else lines.push("summary-Schlüssel: 403");
    const bad = await api(A, "/api/v1/sources/report?days=8");
    if (bad.status !== 400) found.push(`days=8: ${bad.status} statt 400`);

    for (const width of [1440, 390]) {
      const view = await openPage(browser, A, "#/quellen", width, found, `A ${width}`);
      const { page } = view;
      await page.waitForSelector(".report-table tbody tr.report-row", { timeout: 20000 });
      const row = await page.$eval(`.report-table tr.report-row[data-source="${SHIFTED}"]`, (tr) => tr.innerText);
      if (!/schwach|mangelhaft/.test(row) || !row.includes("dauerhafter Versatz") || !/\+[45][,.]\d+ ms/.test(row)) {
        found.push(`A ${width}: Zeile ${SHIFTED}: ${row.replace(/\s+/g, " ")}`);
      }
      const group = await page.$$eval(".report-table tr.report-group", (rows) => rows.map((r) => r.innerText));
      if (!group.some((text) => text.includes("pool.example.org"))) found.push(`A ${width}: keine Pool-Kopfzeile`);
      const card = await page.$(".report-table");
      const cardBox = card ? await card.evaluateHandle((t) => t.closest(".card")) : null;
      if (SHOTS) {
        await page.screenshot({ path: `${SHOTS}/zeugnis_${width}.png`, fullPage: true });
        if (cardBox) await cardBox.asElement().screenshot({ path: `${SHOTS}/zeugnis_karte_${width}.png` });
      }
      // Umschalter: 30 Tage
      await Promise.all([page.waitForResponse((r) => r.url().includes("/api/sources/report?days=30")),
        page.click('[data-focus-key="reportdays:2592000"]')]);
      await page.waitForFunction(() => /Verlauf für 2\d %/.test(document.querySelector(".report-note")?.textContent || ""), null,
        { timeout: 20000 }).catch(() => {});
      const note = await page.$eval(".report-note", (p) => p.textContent);
      if (!/Verlauf für 2\d %/.test(note)) found.push(`A ${width}: 30 Tage, Abdeckung unerwartet: ${note}`);
      if (SHOTS && width === 390) await page.screenshot({ path: `${SHOTS}/zeugnis_30_${width}.png`, fullPage: true });
      await view.done();

      const overview = await openPage(browser, A, "#/", width, found, `A Übersicht ${width}`);
      // Zeugnis-Hinweise sind „Info“ (färben die Ampel nicht) und stehen in der zugeklappten Zeile darunter.
      await overview.page.waitForSelector(".hint-summary", { timeout: 20000 }).catch(() => {});
      const pill = await overview.page.$eval(".hint-summary", (b) => b.getAttribute("aria-expanded")).catch(() => null);
      if (pill === "false") await overview.page.click(".hint-summary");
      await overview.page.waitForSelector("#hints-rest >> text=liegt systematisch daneben", { timeout: 20000 })
        .catch(() => found.push(`A ${width}: Hinweis nicht in der Übersicht`));
      const warnHint = await overview.page.$$eval('li.hint-row[data-level="warn"]', (rows) => rows.filter((r) =>
        /liegt systematisch daneben|widerspricht oft/.test(r.textContent)).length);
      if (warnHint) found.push(`A ${width}: Zeugnis-Hinweis als Warnung (${warnHint})`);
      if (SHOTS) await overview.page.screenshot({ path: `${SHOTS}/zeugnis_hinweis_${width}.png`, fullPage: false });
      await overview.done();

      const empty = await openPage(browser, B, "#/quellen", width, found, `B ${width}`);
      await empty.page.waitForSelector("text=Noch keine Daten. Die erste Bewertung kommt nach einer Stunde.", { timeout: 20000 })
        .catch(() => found.push(`B ${width}: Leerzustand fehlt`));
      if (SHOTS) await empty.page.screenshot({ path: `${SHOTS}/zeugnis_leer_${width}.png`, fullPage: true });
      await empty.done();
    }
  } finally {
    await browser.close();
  }
  for (const line of lines) console.log(line);
  if (found.length) {
    console.error(`${found.length} Befund(e):`);
    for (const item of found) console.error(`  - ${item}`);
    process.exit(1);
  }
  console.log("Rundgang „Quellen-Zeugnis“: alles in Ordnung");
}

main().catch((error) => { console.error(error); process.exit(2); });
