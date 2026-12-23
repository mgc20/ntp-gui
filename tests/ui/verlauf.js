// Rundgang „Verlauf im Raster“ (1.15, Übersicht) – gestartet von verlauf.sh mit einem Testserver mit erfundenem
// Verlauf (seed_bericht.py), Zeitraum 24 h.
//
// Geprüft:
//  * bei 1440 px: Verläufe im 2-Spalten-Raster, kein Diagramm mit mehr als 40 % Leerraum daneben – so wie die
//    Seite kommt, nach dem Aufklappen aller Kurven und mit flacher Frequenz (eine Kurve als breite Zeile mit
//    Sparkline und Wert, drei Diagramme offen, das letzte breit),
//  * gekoppelter Cursor: Maus über Diagramm A setzt das Fadenkreuz in allen anderen Diagrammen und auf der
//    Zeitleiste „Heute“ auf denselben Zeitstempel (x-Position je Fläche ± 2 px aus ihrer eigenen Zeitachse);
//    Pfeiltasten in einem Diagramm und auf dem Band verschieben den Cursor überall; die Ansage (aria-live polite)
//    nennt die Werte aller Diagramme; Maus raus: Fadenkreuz überall weg,
//  * bei 390 px: eine Spalte, keine waagerechte Überbreite; Touch: Tippen zeigt das Fadenkreuz, es verschwindet
//    von selbst; eine Wischgeste über einem Diagramm scrollt die Seite und lässt nichts hängen,
//  * Druck (kein Fadenkreuz, kein Tooltip) und „mehr Kontrast“ (Fadenkreuz durchgezogen und kräftiger),
//  * kein Konsolen-/Seitenfehler, keine CSP-Verletzung; hell und dunkel.
// Aufruf: node tests/ui/verlauf.js <Basis>
const { chromium } = require("playwright");

const BASE = process.argv[2];
const SHOTS = process.env.TOUR_SHOTS || "";
const TOLERANCE = 2;   // px

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" }, body: JSON.stringify(body) };
  const response = await fetch(`${BASE}${path}`, options);
  return { status: response.status, text: await response.text() };
}

async function openPage(browser, width, theme, found, label, extra = {}, prepare = null) {
  const ctx = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 900 }, ...extra });
  const page = await ctx.newPage();
  if (prepare) await prepare(page);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("ntp-gui-theme", JSON.stringify(value));
      localStorage.setItem("ntp-gui-range", "86400");
    } catch { /* egal */ }
    document.addEventListener("securitypolicyviolation", (e) => {
      window.__csp = (window.__csp || []).concat(`${e.violatedDirective} ${e.blockedURI}`);
    });
  }, theme);
  await page.goto(`${BASE}/#/uhr/qualitaet`, { waitUntil: "load" });
  await page.waitForSelector(".charts-grid .chart-card", { timeout: 30000 });
  await page.waitForSelector(".timeline-track", { timeout: 30000 });
  await page.waitForFunction(() => document.querySelectorAll(".charts-grid svg.chart-svg[data-t0]").length >= 1, null, { timeout: 30000 });
  return { ctx, page, done: async () => {
    const result = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth, csp: window.__csp || [] }));
    if (result.overflow > 1) found.push(`${label}: waagerechte Überbreite ${result.overflow} px`);
    if (result.csp.length) found.push(`${label}: CSP ${result.csp.join(", ")}`);
    for (const error of errors) found.push(`${label}: ${error}`);
    await ctx.close();
  } };
}

// Leerraum neben jedem Diagramm: Breite des Rasters minus die Breite aller Karten derselben Zeile (samt Abständen).
async function layout(page) {
  return page.evaluate(() => {
    const grid = document.querySelector(".charts-grid");
    const g = grid.getBoundingClientRect();
    const gap = parseFloat(getComputedStyle(grid).columnGap) || 0;
    const cards = [...grid.children].map((n) => ({ n, r: n.getBoundingClientRect(), open: !n.classList.contains("is-collapsed"),
      title: n.querySelector("h2")?.textContent || "?" }));
    return cards.filter((c) => c.open).map((c) => {
      const row = cards.filter((o) => o.r.top < c.r.bottom - 1 && o.r.bottom > c.r.top + 1);
      const used = row.reduce((sum, o) => sum + o.r.width, 0) + gap * (row.length - 1);
      return { title: c.title, width: Math.round(c.r.width), free: Math.max(0, (g.width - used) / g.width) };
    }).concat(cards.filter((c) => !c.open).map((c) => ({ title: c.title, collapsed: true, width: Math.round(c.r.width),
      full: Math.abs(c.r.width - g.width) < 2, spark: Boolean(c.n.querySelector(".chart-line-spark svg")),
      value: c.n.querySelector(".chart-line-value b")?.textContent || null })));
  });
}

// Fadenkreuze aller Flächen: Zeitstempel und Abweichung der x-Position von der eigenen Zeitachse (px).
async function cursors(page) {
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  return page.evaluate(() => {
    const charts = [...document.querySelectorAll(".charts-grid svg.chart-svg[data-t0]")].map((svg) => {
      const line = svg.querySelector(".chart-cursor");
      const r = svg.getBoundingClientRect();
      const scale = r.width / Number(svg.dataset.viewWidth);
      const visible = line && line.getAttribute("visibility") === "visible";
      if (!visible) return { kind: "chart", visible: false };
      const t = Number(line.getAttribute("data-t"));
      const { t0, t1, plotLeft, plotWidth } = Object.fromEntries(Object.entries(svg.dataset).map(([k, v]) => [k, Number(v)]));
      const expected = r.left + (plotLeft + ((Math.max(t0, Math.min(t1, t)) - t0) / (t1 - t0)) * plotWidth) * scale;
      const actual = line.getBoundingClientRect().left + line.getBoundingClientRect().width / 2;
      return { kind: "chart", visible: true, t, dx: Math.abs(actual - expected),
        tooltip: !svg.parentElement.querySelector(":scope > .tooltip:not(.chart-event-tip)")?.hidden };
    });
    const track = document.querySelector(".timeline-track");
    const linked = track?.querySelector(".timeline-linked");
    let band = { kind: "band", visible: false };
    if (linked && !linked.hidden) {
      const r = track.getBoundingClientRect();
      const t = Number(linked.getAttribute("data-t"));
      const start = Number(track.dataset.start); const end = Number(track.dataset.end);
      const expected = r.left + ((t - start) / (end - start)) * r.width;
      const lr = linked.getBoundingClientRect();
      band = { kind: "band", visible: true, t, dx: Math.abs(lr.left + lr.width / 2 - expected) };
    }
    return { charts, band, live: document.getElementById("chart-cursor-live")?.textContent || "" };
  });
}

function sameEverywhere(state, label, found, { band = true } = {}) {
  const all = band ? [...state.charts, state.band] : state.charts;
  const hidden = all.filter((c) => !c.visible);
  if (hidden.length) { found.push(`${label}: ${hidden.length} Fläche(n) ohne Fadenkreuz`); return null; }
  const times = new Set(all.map((c) => c.t));
  if (times.size !== 1) found.push(`${label}: verschiedene Zeitstempel ${[...times].join(", ")}`);
  const off = all.filter((c) => !(c.dx <= TOLERANCE));
  if (off.length) found.push(`${label}: x-Position daneben ${off.map((c) => c.dx.toFixed(2)).join(", ")} px`);
  return all[0].t;
}

// Die Seite baut alle paar Sekunden neu: Lage eines Diagramms immer frisch abfragen (nach dem Einrollen).
async function boxOf(page, n, block = "center") {
  return page.evaluate(([i, where]) => {
    const svg = document.querySelectorAll(".charts-grid svg.chart-svg[data-t0]")[i];
    if (!svg) return null;
    svg.scrollIntoView({ block: where });
    const r = svg.getBoundingClientRect();
    return { x: r.left, y: r.top, width: r.width, height: r.height };
  }, [n, block]);
}

async function openAll(page) {
  for (let i = 0; i < 6; i += 1) {
    const toggle = page.locator(".charts-grid .chart-line-toggle >> text=Diagramm zeigen").first();
    if (!(await toggle.count())) break;
    await toggle.click();
    await page.waitForTimeout(400);
  }
  await page.waitForFunction(() => document.querySelectorAll(".charts-grid svg.chart-svg[data-t0]").length >= 3, null, { timeout: 15000 });
}

async function main() {
  const found = [];
  const lines = [];
  await api("/api/setup", { action: "done" });
  const browser = await chromium.launch();
  try {
    for (const theme of ["light", "dark"]) {
      // --- 1440 px: Raster und gekoppelter Cursor -------------------------------------------------------
      const label = `1440 ${theme}`;
      const view = await openPage(browser, 1440, theme, found, label);
      const { page } = view;
      await page.waitForTimeout(800);
      const first = await layout(page);
      for (const c of first) {
        if (c.collapsed && (!c.full || !c.spark)) found.push(`${label}: eingeklappte Kurve „${c.title}“ nicht als breite Sparkline-Zeile ${JSON.stringify(c)}`);
        if (!c.collapsed && c.free > 0.4) found.push(`${label}: „${c.title}“ mit ${Math.round(c.free * 100)} % Leerraum daneben`);
      }
      lines.push(`${label}: Raster ${first.map((c) => `${c.title}${c.collapsed ? ` (Zeile, Wert ${c.value})` : ` ${c.width} px`}`).join(", ")}`);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/verlauf_1440_${theme}.png`, fullPage: true });
      await openAll(page);
      const opened = await layout(page);
      for (const c of opened) if (!c.collapsed && c.free > 0.4) found.push(`${label} (alle offen): „${c.title}“ mit ${Math.round(c.free * 100)} % Leerraum daneben`);
      const columns = new Set(opened.filter((c) => !c.collapsed).map((c) => c.width)).size;
      lines.push(`${label} alle offen: ${opened.filter((c) => !c.collapsed).length} Diagramme, Breiten ${[...new Set(opened.map((c) => c.width))].join("/")} px`);
      if (!columns) found.push(`${label}: keine offenen Diagramme`);

      // Maus über Diagramm A (40 % der Zeichenfläche).
      const svgs = page.locator(".charts-grid svg.chart-svg[data-t0]");
      const count = await svgs.count();
      if (count < 3) found.push(`${label}: nur ${count} Diagramme`);
      const box = await boxOf(page, 0);
      await page.waitForTimeout(100);
      await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.5);
      let state = await cursors(page);
      const hovered = sameEverywhere(state, `${label} Maus`, found);
      const tips = state.charts.filter((c) => c.tooltip).length;
      if (tips !== 1) found.push(`${label} Maus: ${tips} Tooltips statt einem`);
      lines.push(`${label} Maus über A: ${state.charts.length} Diagramme + Band bei t=${hovered}, größte Abweichung ${Math.max(...[...state.charts, state.band].map((c) => c.dx || 0)).toFixed(2)} px`);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/verlauf_cursor_1440_${theme}.png`, fullPage: true });
      // Maus raus: überall weg.
      await page.mouse.move(box.x + box.width * 0.4, Math.max(2, box.y - 120));
      state = await cursors(page);
      if ([...state.charts, state.band].some((c) => c.visible)) found.push(`${label}: Fadenkreuz bleibt nach Verlassen stehen`);

      // Tastatur in Diagramm B: Pfeiltasten verschieben den Cursor überall.
      await svgs.nth(1).focus();
      await page.keyboard.press("End");
      state = await cursors(page);
      const atFocus = sameEverywhere(state, `${label} Fokus`, found, { band: false });
      for (let i = 0; i < 5; i += 1) await page.keyboard.press("ArrowLeft");
      state = await cursors(page);
      const afterKeys = sameEverywhere(state, `${label} Pfeiltasten`, found, { band: false });
      if (!(afterKeys < atFocus)) found.push(`${label}: Pfeiltaste hat den Cursor nicht verschoben (${atFocus} → ${afterKeys})`);
      await page.waitForTimeout(900);
      state = await cursors(page);
      const parts = state.live.split(";").length;
      if (parts < Math.min(3, count)) found.push(`${label}: Ansage nennt zu wenig Werte: ${JSON.stringify(state.live)}`);
      lines.push(`${label} Tastatur: ${atFocus} → ${afterKeys}, Ansage ${JSON.stringify(state.live)}`);

      // Fokus wandert vom Diagramm auf das Band „Heute“: Das Band übernimmt den Zeitpunkt, die nächste Pfeiltaste
      // geht von dort aus (5 Minuten früher), nicht von der alten Stelle im Band.
      await page.focus(".timeline-track");
      state = await cursors(page);
      const taken = sameEverywhere(state, `${label} Fokus aufs Band`, found);
      if (taken !== null && taken !== afterKeys) found.push(`${label}: Band hat den Zeitpunkt nicht übernommen (${afterKeys} → ${taken})`);
      await page.keyboard.press("ArrowLeft");
      state = await cursors(page);
      const stepped = sameEverywhere(state, `${label} Pfeil auf dem Band`, found);
      if (!(stepped < afterKeys && afterKeys - stepped <= 600)) found.push(`${label}: Pfeil auf dem Band springt von ${afterKeys} nach ${stepped}`);
      // Bild auf heißt auf dem Band wie im Diagramm „später“.
      await page.keyboard.press("PageUp");
      state = await cursors(page);
      const fromBand = sameEverywhere(state, `${label} Band`, found);
      if (!(fromBand > stepped)) found.push(`${label}: Bild auf auf dem Band geht nicht nach später (${stepped} → ${fromBand})`);
      lines.push(`${label} Band: übernommen t=${taken}, Pfeil ${stepped}, Bild auf ${fromBand}`);
      await page.keyboard.press("Escape");
      state = await cursors(page);
      if ([...state.charts, state.band].some((c) => c.visible)) found.push(`${label}: Esc auf dem Band blendet das Fadenkreuz nicht aus`);

      // Fokus in Diagramm A, Maus über B, die Seite baut neu (Fokus wiederhergestellt): Der Tooltip bleibt in B,
      // und springt die Maus danach mit einer schnellen Bewegung hinaus, ist das Fadenkreuz überall weg.
      await svgs.nth(0).focus();
      await page.keyboard.press("Escape");
      const boxB = await boxOf(page, 1);
      await page.mouse.move(boxB.x + boxB.width * 0.5, boxB.y + boxB.height * 0.5);
      await page.waitForTimeout(7000);
      state = await cursors(page);
      const tipIn = state.charts.map((c, n) => (c.tooltip ? n : -1)).filter((n) => n >= 0);
      if (!(tipIn.length === 1 && tipIn[0] === 1)) found.push(`${label}: nach dem Neuaufbau Tooltip in ${JSON.stringify(tipIn)} statt in B`);
      const focusKey = await page.evaluate(() => document.activeElement?.dataset?.focusKey || null);
      await page.mouse.move(boxB.x + boxB.width * 0.5, Math.max(2, boxB.y - 300), { steps: 1 });
      state = await cursors(page);
      const stuck = [...state.charts, state.band].some((c) => c.visible);
      if (stuck) found.push(`${label}: Fadenkreuz bleibt nach Neuaufbau mit Fokus in A stehen`);
      lines.push(`${label} Fokus A + Maus B + Neuaufbau: Tooltip in ${JSON.stringify(tipIn)}, Fokus ${focusKey}, danach ${stuck ? "stehen geblieben" : "weg"}`);

      // Druck: kein Fadenkreuz, kein Tooltip. Erst ein Fadenkreuz setzen.
      await svgs.nth(0).focus();
      await page.keyboard.press("ArrowLeft");
      await cursors(page);
      await page.emulateMedia({ media: "print" });
      const printed = await page.evaluate(() => [...document.querySelectorAll(".chart-cursor, .chart-marker, .timeline-linked")]
        .filter((n) => n.getClientRects().length && getComputedStyle(n).display !== "none").length);
      if (printed) found.push(`${label}: ${printed} Fadenkreuz-Teile im Druck sichtbar`);
      await page.emulateMedia({ media: "screen", contrast: "more" });
      const contrast = await page.evaluate(() => {
        const line = document.querySelector(".chart-cursor");
        const s = getComputedStyle(line);
        return { width: parseFloat(s.strokeWidth), dash: s.strokeDasharray };
      });
      if (!(contrast.width >= 1.5) || contrast.dash !== "none") found.push(`${label}: Fadenkreuz bei mehr Kontrast ${JSON.stringify(contrast)}`);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/verlauf_kontrast_1440_${theme}.png` });
      await page.emulateMedia({ media: "screen", contrast: "no-preference" });
      await view.done();

      // --- 1440 px mit flacher Frequenz: eine Kurve eingeklappt, drei offen – das letzte offene wird breit ---------
      const flatLabel = `1440 ${theme} flach`;
      const flatView = await openPage(browser, 1440, theme, found, flatLabel, {}, async (pg) => {
        await pg.route("**/api/history?*", async (route) => {
          const response = await route.fetch();
          const data = await response.json();
          for (const sample of data.samples || []) if (typeof sample.freq === "number") sample.freq = -3.151;
          // Der Testverlauf zählt gleichmäßig 60 Anfragen/min – je nach Tageszeit wäre auch diese Kurve flach.
          // Hier schwankt die Rate über Stunden (20 … 100/min), damit nur die Frequenz eingeklappt wird.
          let served = 0;
          let last = null;
          for (const sample of data.samples || []) {
            if (typeof sample.served !== "number" || typeof sample.t !== "number") continue;
            if (last !== null && sample.t > last) served += ((60 + 40 * Math.sin((2 * Math.PI * sample.t) / 21600)) / 60) * (sample.t - last);
            last = sample.t;
            sample.served = Math.round(served);
          }
          await route.fulfill({ response, json: data });
        });
      });
      await flatView.page.waitForTimeout(800);
      const flatLayout = await layout(flatView.page);
      const collapsed = flatLayout.filter((c) => c.collapsed);
      if (collapsed.length !== 1) found.push(`${flatLabel}: ${collapsed.length} eingeklappte Kurven statt einer`);
      for (const c of flatLayout) {
        if (c.collapsed && (!c.full || !c.spark || !c.value)) found.push(`${flatLabel}: „${c.title}“ nicht als breite Sparkline-Zeile mit Wert ${JSON.stringify(c)}`);
        if (!c.collapsed && c.free > 0.4) found.push(`${flatLabel}: „${c.title}“ mit ${Math.round(c.free * 100)} % Leerraum daneben`);
      }
      lines.push(`${flatLabel}: ${flatLayout.map((c) => `${c.title}${c.collapsed ? ` (Zeile, Wert ${c.value})` : ` ${c.width} px`}`).join(", ")}`);
      if (SHOTS) await flatView.page.screenshot({ path: `${SHOTS}/verlauf_flach_1440_${theme}.png`, fullPage: true });
      await flatView.done();

      // --- 390 px: eine Spalte, Touch, Scrollen --------------------------------------------------------
      const small = `390 ${theme}`;
      const mobile = await openPage(browser, 390, theme, found, small, { hasTouch: true, isMobile: true });
      const mp = mobile.page;
      await mp.waitForTimeout(800);
      const narrow = await layout(mp);
      const gridWidth = await mp.evaluate(() => document.querySelector(".charts-grid").getBoundingClientRect().width);
      for (const c of narrow) if (Math.abs(c.width - gridWidth) > 2) found.push(`${small}: „${c.title}“ nicht in voller Breite (${c.width} von ${gridWidth} px)`);
      if (SHOTS) await mp.screenshot({ path: `${SHOTS}/verlauf_390_${theme}.png`, fullPage: true });
      await openAll(mp);
      const tb = await boxOf(mp, 0);
      await mp.touchscreen.tap(tb.x + tb.width * 0.5, tb.y + tb.height * 0.5);
      let ms = await cursors(mp);
      sameEverywhere(ms, `${small} Tippen`, found);
      if (SHOTS) await mp.screenshot({ path: `${SHOTS}/verlauf_cursor_390_${theme}.png` });
      await mp.waitForTimeout(3200);
      ms = await cursors(mp);
      if ([...ms.charts, ms.band].some((c) => c.visible)) found.push(`${small}: Fadenkreuz bleibt nach dem Tippen hängen`);
      // Wischen über dem Diagramm (Finger nach unten, Seite scrollt nach oben): Seite scrollt, nichts bleibt hängen.
      const sb = await boxOf(mp, 0, "start");
      const before = await mp.evaluate(() => window.scrollY);
      const cdp = await mobile.ctx.newCDPSession(mp);
      const x = Math.round(sb.x + sb.width / 2);
      const y = Math.round(sb.y + Math.min(sb.height / 2, 60));
      await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
      for (let i = 1; i <= 10; i += 1) await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y + i * 30 }] });
      await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      await mp.waitForTimeout(400);
      const after = await mp.evaluate(() => window.scrollY);
      if (!(after < before - 50)) found.push(`${small}: Wischen über dem Diagramm scrollt nicht (${before} → ${after})`);
      ms = await cursors(mp);
      if ([...ms.charts, ms.band].some((c) => c.visible)) found.push(`${small}: Fadenkreuz bleibt nach dem Wischen hängen`);
      lines.push(`${small}: ${narrow.length} Karten in voller Breite, Wischen scrollt ${before} → ${after}`);
      await mobile.done();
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
  console.log("Rundgang „Verlauf im Raster“: alles in Ordnung");
}

main().catch((error) => { console.error(error); process.exit(2); });
