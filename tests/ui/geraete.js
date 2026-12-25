// Rundgang „Eigene Geräte“ (1.16, Clients → Eigene Geräte) – gestartet von geraete.sh mit einem echten Testserver
// (OUTBOUND_TARGETS=loopback, erfundenes chronyc) und einem Test-NTP-Server (+3 ms, Referenz-ID 192.168.1.10).
//
// Geprüft:
//  * Leerzustand mit Schalter „Regelmäßig prüfen“ (aus) bei 390 px,
//  * gesperrte Ziele (169.254.169.254, öffentliche Adresse) werden beim Speichern mit Klartextfehler abgelehnt,
//  * NTP-Server, Linux mit chrony und ein unerreichbares Gerät (127.0.0.2, nichts lauscht): binnen 30 s Ampel grün
//    mit Abweichung und „folgt ntp-gui“ bzw. rot „nicht erreichbar“; die chrony-Kachel zeigt das Snippet mit
//    bindcmdaddress/cmdallow,
//  * nach der zweiten Prüfung (64 s) genau ein Ereignis „nicht erreichbar“ (Art device) nur mit Pseudonym,
//  * /metrics nennt nur Pseudonyme, keine Namen,
//  * kein Konsolen-/Seitenfehler, keine waagerechte Überbreite – bei 390 und 1440 px; dieselbe Karte mit Kacheln,
//    Snippet und Editor auch im Dunkelmodus ohne helle Flächen (dunkel.js).
// Aufruf: node tests/ui/geraete.js <Basis>
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel");

const BASE = process.argv[2];
const SHOTS = process.env.TOUR_SHOTS || "";
const WAIT_EVENT = process.env.TOUR_EVENT_WAIT !== "0";
const NAMES = ["Router Flur", "Pi Werkstatt", "Kamera-NVR"];

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" }, body: JSON.stringify(body) };
  const response = await fetch(`${BASE}${path}`, options);
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  return { status: response.status, data };
}

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

async function waitFor(fn, seconds) {
  const end = Date.now() + seconds * 1000;
  for (;;) {
    const value = await fn();
    if (value || Date.now() > end) return value;
    await new Promise((r) => setTimeout(r, 1000));
  }
}

async function shot(page, name) {
  if (!SHOTS) return;
  await page.locator("#eigene-geraete").screenshot({ path: `${SHOTS}/${name}_karte.png` });
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

async function main() {
  const found = [];
  const lines = [];
  const browser = await chromium.launch();
  try {
    await api("/api/setup", { action: "done" });
    const errors = [];
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    // Die absichtlich abgelehnte Eingabe (422) meldet der Browser selbst als Ladefehler – kein Befund.
    page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("status of 422")) errors.push(m.text()); });
    await page.goto(`${BASE}/#/clients`, { waitUntil: "load" });
    await page.waitForSelector("#eigene-geraete", { timeout: 20000 });
    const empty = await page.textContent("#eigene-geraete");
    // Über der Erklärung zum Bild der Geräte steht, wie viele richtig laufen.
    const verdict = await page.textContent(".radar-card .chart-verdict");
    if (!/ (läuft|laufen) richtig\.|unbekannt|bekannt\.|meldet|melden|geht/.test(verdict)) found.push(`Fazit zum Bild der Geräte: ${verdict}`);
    lines.push(`Fazit zum Bild: ${verdict}`);
    if (!empty.includes("Regelmäßig prüfen") || !empty.includes("Es wird nichts gesendet")) found.push("Leerzustand ohne Erklärung");
    await page.locator("#eigene-geraete").scrollIntoViewIfNeeded();
    if (SHOTS) await page.locator("#eigene-geraete").screenshot({ path: `${SHOTS}/geraete_leer_390.png` });

    // Gesperrtes Ziel über das Formular: Klartextfehler, nichts gespeichert.
    await page.click("#eigene-geraete button:has-text('Gerät eintragen')");
    await page.fill("#device-editor input[aria-label='Name']", "Metadaten");
    await page.fill("#device-editor input[aria-label='Adresse']", "169.254.169.254");
    await page.click("#device-editor button:has-text('Eintragen')");
    await page.waitForSelector("#device-editor .notice", { timeout: 10000 });
    const blocked = await page.textContent("#device-editor .notice");
    if (!blocked.includes("gesperrt")) found.push(`gesperrtes Ziel: ${blocked.slice(0, 120)}`);
    await page.click("#device-editor button:has-text('Abbrechen')");
    const pub = await api("/api/owndevices", { name: "x", address: "93.184.216.34" });
    if (pub.status !== 422) found.push(`öffentliche Adresse angenommen (${pub.status})`);

    // Einschalten, Adresse dieser Instanz, drei Geräte.
    await api("/api/owndevices/config", { enabled: true, server_ip: "192.168.1.10" });
    for (const [name, address, kind] of [[NAMES[0], "127.0.0.1", "ntp"], [NAMES[1], "127.0.0.1", "chrony"], [NAMES[2], "127.0.0.2", "ntp"]]) {
      const res = await api("/api/owndevices", { name, address, kind });
      if (res.status !== 200) found.push(`${name}: HTTP ${res.status} ${JSON.stringify(res.data)}`);
    }
    const ready = await waitFor(async () => {
      const data = (await api("/api/owndevices")).data || {};
      const states = (data.devices || []).map((d) => (d.status || {}).state);
      return states.length === 3 && states.every((s) => s === "ok" || s === "error") ? data : null;
    }, 40);
    if (!ready) found.push("Geräte nach 40 s nicht alle geprüft");
    else {
      const [router, pi, cam] = ready.devices;
      if (router.status.state !== "ok" || router.status.follows !== true || Math.abs(router.status.offset_s - 0.003) > 0.002) {
        found.push(`NTP-Gerät: ${JSON.stringify(router.status)}`);
      }
      if (pi.status.state !== "ok" || pi.status.follows !== true || !String(pi.snippet).includes("cmdallow 192.168.1.10")) {
        found.push(`chrony-Gerät: ${JSON.stringify(pi.status)}`);
      }
      if (cam.status.state !== "error") found.push(`unerreichbares Gerät: ${JSON.stringify(cam.status)}`);
      lines.push(`Geräte geprüft: ${ready.devices.map((d) => `${d.alias} ${d.status.state}`).join(", ")}`);
    }

    for (const [width, height] of [[390, 844], [1440, 900]]) {
      await page.setViewportSize({ width, height });
      await page.reload({ waitUntil: "load" });
      await page.waitForSelector("#eigene-geraete .device-tile", { timeout: 20000 });
      await page.waitForTimeout(800);
      const tiles = await page.$$eval("#eigene-geraete .device-tile", (els) => els.map((e) => e.dataset.tone));
      if (tiles.join(",") !== "good,good,crit") found.push(`${width}: Ampeln ${tiles.join(",")}`);
      const text = await page.textContent("#eigene-geraete");
      for (const want of ["folgt ntp-gui", "nicht erreichbar", "d1", "d2", "d3"]) {
        if (!text.includes(want)) found.push(`${width}: „${want}“ fehlt`);
      }
      await page.click("#eigene-geraete .device-snippet summary");   // bleibt danach offen (ui.deviceSnippetOpen)
      const snippet = await page.textContent("#eigene-geraete .device-snippet pre");
      if (!snippet.includes("bindcmdaddress 127.0.0.1") || !snippet.includes("cmdallow 192.168.1.10")) found.push(`${width}: Snippet ${snippet}`);
      // Der Block „chrony.conf“ enthält nur Kommentare und Direktiven; Neustart und Test stehen getrennt darunter.
      const bad = snippet.split("\n").filter((l) => l.trim() && !l.trim().startsWith("#") && !/^(bindcmdaddress|cmdallow) /.test(l.trim()));
      if (bad.length) found.push(`${width}: chrony.conf-Block mit fremden Zeilen: ${bad.join(" | ")}`);
      const shell = await page.textContent("#eigene-geraete .device-snippet-shell pre").catch(() => "");
      if (!shell.includes("systemctl restart chrony")) found.push(`${width}: Shell-Block fehlt`);
      // Snippet bleibt nach einer Aktualisierung der Seite offen.
      await page.waitForTimeout(7000);
      const stillOpen = await page.$eval("#eigene-geraete .device-snippet", (d) => d.open);
      if (!stillOpen) found.push(`${width}: Snippet nach einer Aktualisierung wieder zu`);
      const over = await overflow(page);
      if (over > 1) found.push(`${width}: waagerechte Überbreite ${over} px`);
      await page.locator("#eigene-geraete").scrollIntoViewIfNeeded();
      await shot(page, `geraete_${width}`);
    }

    // Dunkelmodus: Kacheln (grün/rot), offenes Snippet und Editor ohne helle Flächen, ohne Überbreite.
    for (const mode of MODES.filter((m) => m.theme === "dark")) {
      const tag = `${mode.width} dunkel`;
      const dctx = await openContext(browser, mode);
      const dark = await dctx.newPage();
      dark.on("pageerror", (e) => errors.push(`${tag}: ${e.message}`));
      dark.on("console", (m) => { if (m.type() === "error") errors.push(`${tag}: ${m.text()}`); });
      await dark.goto(`${BASE}/#/clients`, { waitUntil: "load" });
      await dark.waitForSelector("#eigene-geraete .device-tile", { timeout: 20000 });
      await dark.waitForTimeout(800);
      const tones = await dark.$$eval("#eigene-geraete .device-tile", (els) => els.map((e) => e.dataset.tone));
      if (tones.join(",") !== "good,good,crit") found.push(`${tag}: Ampeln ${tones.join(",")}`);
      const snippetOpen = await dark.$eval("#eigene-geraete .device-snippet", (d) => d.open).catch(() => false);
      if (!snippetOpen) await dark.click("#eigene-geraete .device-snippet summary");
      await darkFindings(dark, mode, tag, found);
      await dark.click("#eigene-geraete button:has-text('Gerät eintragen')");
      await dark.waitForSelector("#device-editor", { timeout: 10000 });
      await darkFindings(dark, mode, `${tag} Editor`, found, "#device-editor");
      if (SHOTS) {
        await dark.locator("#eigene-geraete").scrollIntoViewIfNeeded();
        await dark.screenshot({ path: `${SHOTS}/geraete_${mode.width}_dunkel.png`, fullPage: true });
      }
      await dark.click("#device-editor button:has-text('Abbrechen')");
      const over = await overflow(dark);
      if (over > 1) found.push(`${tag}: waagerechte Überbreite ${over} px`);
      lines.push(`${tag} geprüft`);
      await dctx.close();
    }

    if (WAIT_EVENT) {
      const evs = await waitFor(async () => {
        const list = ((await api("/api/events?kinds=device&limit=50")).data || {}).events || [];
        return list.some((e) => e.title.includes("nicht erreichbar")) ? list : null;
      }, 100);
      if (!evs) found.push("kein Ereignis „nicht erreichbar“ nach 100 s");
      else {
        const down = evs.filter((e) => e.title.includes("nicht erreichbar"));
        if (down.length !== 1 || down[0].title !== "Eigenes Gerät d3 nicht erreichbar") found.push(`Ereignisse: ${JSON.stringify(down)}`);
        for (const e of evs) for (const name of NAMES) if (JSON.stringify(e).includes(name)) found.push(`Ereignis nennt ${name}`);
        lines.push(`Ereignis: ${down.map((e) => e.title).join("; ")}`);
      }
    }
    const metrics = await (await fetch(`${BASE}/metrics`)).text();
    const own = metrics.split("\n").filter((l) => l.startsWith("ntpgui_own_device"));
    if (own.length < 3) found.push(`/metrics: ${own.length} Zeilen eigene Geräte`);
    for (const name of NAMES) if (metrics.includes(name)) found.push(`/metrics nennt ${name}`);
    if (own.some((l) => l.includes("127.0.0"))) found.push("/metrics nennt eine Adresse");
    lines.push(`/metrics: ${own.slice(0, 3).join(" | ")}`);

    // Ausschalten: keine alten Werte mehr – /metrics ohne Zeilen, keine grüne Ampel.
    await api("/api/owndevices/config", { enabled: false });
    const offMetrics = (await (await fetch(`${BASE}/metrics`)).text()).split("\n").filter((l) => l.startsWith("ntpgui_own_device"));
    if (offMetrics.length) found.push(`/metrics nach dem Ausschalten: ${offMetrics.join(" | ")}`);
    await page.reload({ waitUntil: "load" });
    await page.waitForSelector("#eigene-geraete .device-tile", { timeout: 20000 });
    await page.waitForTimeout(800);
    const offTones = await page.$$eval("#eigene-geraete .device-tile", (els) => els.map((e) => e.dataset.tone));
    if (offTones.some((tone) => tone !== "muted")) found.push(`Ampeln nach dem Ausschalten: ${offTones.join(",")}`);
    const offText = await page.textContent("#eigene-geraete");
    if (!offText.includes("Prüfung aus") || offText.includes("folgt ntp-gui")) found.push("Kacheln nach dem Ausschalten nicht „Prüfung aus“");
    if (SHOTS) await page.locator("#eigene-geraete").screenshot({ path: `${SHOTS}/geraete_aus_1440_karte.png` });
    if (errors.length) found.push(`Konsole: ${errors.join(" | ")}`);
    await ctx.close();
  } finally {
    await browser.close();
  }
  for (const line of lines) console.log(line);
  if (found.length) {
    console.error(`Rundgang „Eigene Geräte“: ${found.length} Befund(e)`);
    for (const f of found) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log("Rundgang „Eigene Geräte“: ohne Befund");
}

main().catch((error) => { console.error(error); process.exit(2); });
