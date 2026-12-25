// Rundgang „Wochen-/Monatsbericht“ (1.15, Diagnose → Bericht) – gestartet von bericht.sh mit einem Testserver mit
// 35 Tagen erfundenem Verlauf und Ereignissen (seed_bericht.py).
//
// Geprüft:
//  * API: /api/v1/report (Woche) mit Kennzahlen; CSV mit Komma und mit Semikolon (Kopfzeile, sieben Spalten je
//    Zeile); ein Schlüssel mit Recht „summary“ bekommt 403 auf Bericht und CSV,
//  * Seite bei 1440 und 390 px, hell und dunkel: Vorgabe „30 Tage“ per Klick, Kennzahlen, ein Satz als Urteil, Diagramm, Band
//    mit 30 Tagen, Tabellen; kein Konsolen-/Seitenfehler, keine CSP-Verletzung, keine waagerechte Überbreite,
//  * Druck (helles und dunkles Thema eingestellt): weißer Hintergrund, Bedienelemente weg, Diagramme innerhalb der Seitenbreite;
//    PDF auf A4 (TOUR_SHOTS/bericht_<Thema>.pdf),
//  * Datumsfelder im Thema gestaltet (wie die Auswahllisten), „CSV herunterladen“ speichert eine .csv-Datei, eine
//    Fehlerantwort erscheint als Meldung unter dem Knopf statt als Datei.
//  * Jahreskalender: ein Tabstopp, Pfeiltaste und Enter öffnen den Bericht des Tages, die Tabelle zeigt alle Tage, im
//    Druck ohne Bedienelemente und innerhalb der Seite; ein Schlüssel mit Recht „summary“ bekommt auch hier 403.
// Aufruf: node tests/ui/bericht.js <Basis>
const { chromium } = require("playwright");

const BASE = process.argv[2];
const SHOTS = process.env.TOUR_SHOTS || "";
const COLUMNS = "t,offset_s,freq_ppm,error_bound_s,source_kind,gps_fix_pct,ptp_offset_ns";

async function api(path, body, headers = {}) {
  const options = body === undefined ? { headers } : {
    method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1", ...headers }, body: JSON.stringify(body) };
  const response = await fetch(`${BASE}${path}`, options);
  const text = await response.text();
  let data = null;
  try { data = JSON.parse(text); } catch { data = null; }
  return { status: response.status, data, text, type: response.headers.get("content-type") || "" };
}

async function openPage(browser, route, width, theme, found, label, media = "screen") {
  const ctx = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 900 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.addInitScript((value) => {
    try { localStorage.setItem("ntp-gui-theme", JSON.stringify(value)); } catch { /* egal */ }
    document.addEventListener("securitypolicyviolation", (e) => {
      window.__csp = (window.__csp || []).concat(`${e.violatedDirective} ${e.blockedURI}`);
    });
  }, theme);
  await page.emulateMedia({ media });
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

function checkCsv(text, delimiter, label, found, lines) {
  const rows = text.trim().split("\r\n");
  if (rows[0] !== COLUMNS.split(",").join(delimiter)) found.push(`${label}: Kopfzeile ${rows[0]}`);
  const bad = rows.filter((r) => r.split(delimiter).length !== 7);
  if (bad.length) found.push(`${label}: ${bad.length} Zeilen ohne sieben Spalten`);
  if (rows.length < 24) found.push(`${label}: nur ${rows.length} Zeilen`);
  lines.push(`${label}: ${rows.length - 1} Zeilen, z. B. ${rows[Math.min(5, rows.length - 1)]}`);
}

async function calendar(page, label, year, found, lines) {
  const grid = await page.evaluate(() => {
    const cells = [...document.querySelectorAll(".kalender-cell")];
    const svg = document.querySelector(".kalender-grid");
    const box = svg?.getBoundingClientRect();
    return { cells: cells.length, stops: cells.filter((c) => c.getAttribute("tabindex") === "0").map((c) => c.dataset.day),
      range: svg?.dataset.range, right: box?.right, width: document.documentElement.clientWidth, height: box?.height,
      levels: [...new Set(cells.map((c) => c.dataset.level))],
      fills: [...document.querySelectorAll(".kalender-swatch .kalender-field")].map((n) => getComputedStyle(n).fill) };
  });
  if (grid.cells !== year.days.length || grid.stops.length !== 1 || grid.right > grid.width || !(grid.height > 40)
    || new Set(grid.fills).size !== 4 || !grid.levels.includes("good")) found.push(`${label}: Kalender ${JSON.stringify(grid)}`);
  await page.focus(`.kalender-cell[data-day="${grid.stops[0]}"]`);
  await page.keyboard.press("ArrowUp");
  const day = await page.evaluate(() => document.activeElement?.dataset?.day);
  await page.keyboard.press("Enter");
  await page.waitForFunction((d) => location.hash.endsWith(`von=${d}&bis=${d}`)
    && document.querySelector(".kalender-cell[aria-current]")?.dataset.day === d
    && document.querySelectorAll(".bericht-band-row").length === 1, day, { timeout: 30000 })
    .catch(() => found.push(`${label}: Enter öffnet den Bericht vom ${day} nicht`));
  await page.click(".kalender-details > summary");
  await page.waitForSelector(".kalender-table tbody tr", { timeout: 10000 }).catch(() => {});
  const rows = await page.locator(".kalender-table tbody tr").count();
  if (rows !== year.days.length) found.push(`${label}: Tabelle mit ${rows} Zeilen`);
  if (SHOTS) await page.locator(".kalender-card").screenshot({ path: `${SHOTS}/kalender_${label.replace(" ", "_")}.png` });
  lines.push(`${label}: Kalender ${grid.cells} Felder (${grid.range}), Bericht vom ${day} per Tastatur, Tabelle ${rows} Zeilen`);
}

async function main() {
  const found = [];
  const lines = [];
  await api("/api/setup", { action: "done" });
  const week = await api("/api/v1/report");
  if (week.status !== 200 || week.data?.days !== 7 || !(week.data.synced_pct > 90)) found.push(`API Woche: ${week.status} ${week.text.slice(0, 200)}`);
  else lines.push(`API Woche ${week.data.from}…${week.data.to}: synchron ${week.data.synced_pct.toFixed(2)} %, max ${week.data.max_offset_s} s`);
  const comma = await api("/api/v1/history?format=csv&step=3600&range=172800");
  if (!comma.type.startsWith("text/csv")) found.push(`CSV Komma: ${comma.status} ${comma.type}`);
  checkCsv(comma.text, ",", "CSV Komma", found, lines);
  const semi = await api("/api/v1/history?format=csv&step=3600&range=172800&sep=semicolon");
  checkCsv(semi.text, ";", "CSV Semikolon", found, lines);
  const key = (await api("/api/apikeys", { name: "Verbund", scope: "summary" })).data?.token;
  for (const path of ["/api/v1/report", "/api/v1/history?format=csv", "/api/v1/history/days"]) {
    const denied = await api(path, undefined, { Authorization: `Bearer ${key}` });
    if (denied.status !== 403) found.push(`summary-Schlüssel ${path}: ${denied.status} statt 403`);
  }
  lines.push("summary-Schlüssel: 403 auf Bericht, CSV und Tageswerte");
  // Die Tageswerte entstehen nach dem Start im Hintergrund, so weit der Verlauf reicht (30 Tage).
  let year = null;
  for (let i = 0; i < 60 && !year?.days?.length; i += 1) {
    if (i) await new Promise((resolve) => setTimeout(resolve, 500));
    year = (await api("/api/v1/history/days")).data;
  }
  if (!(year?.days?.length >= 29)) found.push(`Tageswerte: nur ${year?.days?.length}`);
  else lines.push(`Tageswerte: ${year.days.length} Tage ab ${year.first_day}, Bericht ab ${year.report_from}`);

  const browser = await chromium.launch();
  try {
    for (const width of [1440, 390]) {
      for (const theme of ["light", "dark"]) {
        const label = `${width} ${theme}`;
        const view = await openPage(browser, "#/system/bericht", width, theme, found, label);
        const { page } = view;
        await page.waitForSelector(".bericht-title", { timeout: 30000 });
        await page.click("button.range >> text=30 Tage");
        await page.waitForFunction(() => document.querySelectorAll(".bericht-band-row").length === 30, null, { timeout: 30000 })
          .catch(() => found.push(`${label}: Band hat keine 30 Tage`));
        const info = await page.evaluate(() => ({
          hash: location.hash, stats: document.querySelectorAll(".bericht-stats .stat").length,
          charts: document.querySelectorAll("svg.bericht-chart").length,
          rows: document.querySelectorAll(".bericht-daily tbody tr").length,
          sources: [...document.querySelectorAll(".bericht-section table tbody tr td.mono")].map((td) => td.textContent),
          events: document.querySelectorAll(".bericht-events tbody tr").length,
          text: document.querySelector(".bericht")?.innerText || "" }));
        if (!/von=\d{4}-\d{2}-\d{2}&bis=/.test(info.hash)) found.push(`${label}: Route ohne von/bis: ${info.hash}`);
        if (info.stats < 7 || info.charts !== 1 || info.rows !== 30 || info.events < 5) found.push(`${label}: ${JSON.stringify({ ...info, text: undefined })}`);
        if (/192\.0\.2\.|203\.0\.113\.|192\.168\./.test(info.text)) found.push(`${label}: Adresse im Bericht`);
        const said = await page.evaluate(() => ({ verdict: document.querySelector(".bericht-verdict")?.textContent || "",
          count: document.querySelector(".kalender-count")?.textContent || "",
          pct: [...document.querySelectorAll(".bericht-band-pct")].map((n) => n.textContent) }));
        if (!/^(An |Durchgehend|Fast )/.test(said.verdict) || !/aufgezeichnet: /.test(said.count) || said.pct.length !== 30) found.push(`${label}: Sätze ${JSON.stringify(said)}`);
        const fields = await page.evaluate(() => {
          const look = (n) => n && getComputedStyle(n).backgroundColor;
          return { date: look(document.querySelector('.bericht-dates input[type="date"]')),
            select: look(document.querySelector(".bericht-dates select")),
            scheme: getComputedStyle(document.documentElement).colorScheme };
        });
        if (fields.date !== fields.select || fields.scheme !== theme) found.push(`${label}: Datumsfeld ${JSON.stringify(fields)}`);
        if (width === 1440 && theme === "dark") {
          const [download] = await Promise.all([page.waitForEvent("download", { timeout: 30000 }),
            page.click("a.button >> text=CSV herunterladen")]);
          const name = download.suggestedFilename();
          if (!/^ntp-gui-verlauf-\d{8}-\d{8}-3600s\.csv$/.test(name)) found.push(`${label}: CSV-Datei ${name}`);
          else lines.push(`${label}: CSV-Knopf speichert ${name}`);
        }
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/bericht_${width}_${theme}.png`, fullPage: true });
        await calendar(page, label, year, found, lines);
        await view.done();
      }
    }
    // Fehlerantwort beim CSV-Export: Meldung auf der Seite, keine Datei (eigener Kontext – der Browser meldet die
    // 400 als Konsolenfehler, das ist hier gewollt).
    {
      const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
      const page = await ctx.newPage();
      let saved = 0;
      page.on("download", () => { saved += 1; });
      await page.route("**/api/v1/history?format=csv*", (route) => route.fulfill({ status: 400,
        contentType: "application/json", body: JSON.stringify({ error: "zu viele Zeilen (höchstens 10000) – wähle eine gröbere Stufe (step)", code: "VALIDATION" }) }));
      await page.goto(`${BASE}/#/system/bericht`, { waitUntil: "load" });
      await page.waitForSelector(".bericht-title", { timeout: 30000 });
      await page.click("a.button >> text=CSV herunterladen");
      const shown = await page.waitForSelector(".bericht-csv-status .notice", { timeout: 10000 })
        .then((n) => n.innerText()).catch(() => "");
      if (!/zu viele Zeilen/.test(shown) || saved) found.push(`CSV-Fehler: Meldung ${JSON.stringify(shown)}, Dateien ${saved}`);
      else lines.push("CSV-Fehler: Meldung unter dem Knopf, keine Datei");
      if (SHOTS) await page.locator(".bericht-csv").screenshot({ path: `${SHOTS}/bericht_csv_fehler.png` });
      await ctx.close();
    }
    // Druck: dunkles Thema eingestellt, Druckmedien, Breite der bedruckbaren A4-Fläche (186 mm ≈ 703 px).
    // Im Druck sind die Knöpfe ausgeblendet – der Zeitraum kommt über die Route (30 Tage bis gestern).
    const to = new Date(`${week.data.to}T00:00:00Z`);
    const from = new Date(to.getTime() - 29 * 86400000);
    const route = `#/system/bericht?von=${from.toISOString().slice(0, 10)}&bis=${week.data.to}`;
    for (const theme of ["light", "dark"]) {
      const view = await openPage(browser, route, 1440, theme, found, `Druck ${theme}`, "print");
      const { page } = view;
      await page.waitForSelector(".bericht-title", { timeout: 30000 });
      await page.waitForFunction(() => document.querySelectorAll(".bericht-band-row").length === 30, null, { timeout: 30000 });
      await page.setViewportSize({ width: 703, height: 1000 });
      const print = await page.evaluate(() => {
        const width = document.documentElement.clientWidth;
        const charts = [...document.querySelectorAll("svg.bericht-chart")].map((svg) => {
          const r = svg.getBoundingClientRect();
          return { left: r.left, right: r.right, height: r.height };
        });
        const visible = (sel) => [...document.querySelectorAll(sel)].some((n) => n.getClientRects().length > 0);
        const cal = document.querySelector(".kalender-grid")?.getBoundingClientRect();
        if (cal) charts.push({ left: cal.left, right: cal.right, height: cal.height });
        // Beschriftungen im Bild und Prozentwerte an den Streifen liegen ganz in ihrer Karte.
        const cut = [...document.querySelectorAll(".bericht-axis-text, .bericht-band-pct, .bericht-verdict")].filter((n) => {
          const box = n.getBoundingClientRect();
          const frame = (n.closest("svg") || n.closest(".card") || n.parentElement).getBoundingClientRect();
          return box.left < frame.left - 1 || box.right > frame.right + 1 || n.scrollWidth > n.clientWidth + 1 && n.clientWidth > 0;
        }).map((n) => n.textContent);
        return { width, cut, verdict: visible(".bericht-verdict"), calendar: Boolean(cal), charts, body: getComputedStyle(document.body).backgroundColor,
          surface: getComputedStyle(document.querySelector(".bericht .card")).backgroundColor,
          controls: visible(".no-print"), nav: visible(".topbar") || visible(".tabs") };
      });
      if (print.body !== "rgb(255, 255, 255)" || print.surface !== "rgb(255, 255, 255)") found.push(`Druck: nicht hell (${print.body}, ${print.surface})`);
      if (!print.calendar) found.push("Druck: Jahreskalender fehlt");
      if (print.controls || print.nav) found.push("Druck: Bedienelemente oder Navigation sichtbar");
      if (!print.verdict) found.push("Druck: Urteil fehlt");
      if (print.cut.length) found.push(`Druck: abgeschnitten ${print.cut.join(", ")}`);
      for (const c of print.charts) if (c.left < 0 || c.right > print.width + 0.5 || c.height < 80) found.push(`Druck: Diagramm abgeschnitten ${JSON.stringify(c)}`);
      lines.push(`Druck: ${JSON.stringify(print)}`);
      if (SHOTS) {
        await page.screenshot({ path: `${SHOTS}/bericht_druck_${theme}.png`, fullPage: true });
        await page.pdf({ path: `${SHOTS}/bericht_${theme}.pdf`, format: "A4", printBackground: true, margin: { top: "0", bottom: "0", left: "0", right: "0" },
          preferCSSPageSize: true });
      }
      await view.done();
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
  console.log("Rundgang „Bericht“: alles in Ordnung");
}

main().catch((error) => { console.error(error); process.exit(2); });
