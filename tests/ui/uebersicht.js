// Rundgang „Übersicht mit verbundenen Diagrammen“, gestartet von uebersicht.sh. Aufruf: node uebersicht.js <Adresse>
const path = require("path");
const { chromium } = require("playwright");

const base = process.argv[2];
const shots = process.env.TOUR_SHOTS;
let failed = 0;
const check = (name, ok, detail = "") => { if (!ok) failed += 1; console.log(`${ok ? "ok  " : "FEHL"} ${name}${ok ? "" : ` ${JSON.stringify(detail)}`}`); };

// Acht erfundene Geräte (RFC 5737), eines geht 1,6 s falsch.
const DEVICES = [["192.0.2.31", "wohnzimmer-tv", 940, 64, 0.0021], ["192.0.2.32", "nas", 2100, 64, 0.0004], ["192.0.2.33", "drucker", 120, 1024, -0.012],
  ["192.0.2.34", "kamera-hof", 800, 64, 1.62], ["192.0.2.35", "laptop", 300, 256, 0.0011], ["192.0.2.36", "tablet", 210, 256, 0.003],
  ["192.0.2.37", "heizung", 95, 1024, -0.004], ["192.0.2.38", "steckdose", 40, 1024, 0.02]];

// Antwort von GET /api/clients/devices mit den Uhren aus clock(Gerät, Nummer).
const devicesAnswer = (clock) => { const now = Date.now() / 1000; return { now, running: true, reason: null, learning: false, groups: [{ id: 1, name: "Leer", network: "198.51.100.0/24" }],
  checks: { enabled: false, server_ip: null, count: 0, max: 64, error: null },
  devices: DEVICES.map((device, i) => { const [ip, name, requests, interval] = device; return { id: `ip:${ip}`, rev: 0, name, main: ip, addresses: [ip], group: null, mute: false,
    auto: false, first_seen: now - 9000, last_seen: now - 20, new: false, chatty: false, chrony: null, check: null, alarms: [], suggestion: null,
    entry: { state: "ok", measurable: true, ewma: clock(device, i), requests, interval, last_seen: now - 20 } }; }) }; };

async function open(browser, options) {
  const context = await browser.newContext(options);
  const page = await context.newPage();
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.route("**/api/clients/offsets*", (route) => route.fulfill({ json: { available: true, running: true,
    names: Object.fromEntries(DEVICES.map(([ip, name]) => [ip, name])),
    clients: Object.fromEntries(DEVICES.map(([ip, , requests, interval, ewma]) => [ip, { state: "ok", measurable: true, ewma, requests, interval, last_seen: Date.now() / 1000 - 20 }])) } }));
  await page.route("**/api/clients/devices", (route) => route.fulfill({ json: devicesAnswer((device) => device[4]) }));
  await page.goto(`${base}/#/`);
  await page.waitForSelector(".day-canvas");
  await page.waitForTimeout(2600);
  return { context, page, errors };
}

const values = (page) => page.$$eval(".day-value", (list) => list.map((n) => n.textContent));
const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

(async () => {
  const browser = await chromium.launch();
  for (const scheme of ["dark", "light"]) {
    for (const width of [1440, 390]) {
      const { context, page, errors } = await open(browser, { viewport: { width, height: width > 600 ? 900 : 844 }, colorScheme: scheme, deviceScaleFactor: 1, hasTouch: width < 600 });
      const tag = `${width} ${scheme}`;
      check(`${tag}: kein Überlauf`, (await overflow(page)) <= 0, await overflow(page));
      check(`${tag}: höchstens ein Hinweis offen`, (await page.$$(".hero-hints li.hint-row")).length <= 1);
      // Unter dem Ring: was falsch geht und ob die Uhr dieses Geräts stimmt.
      const rows = await page.evaluate(() => { const box = (q) => document.querySelector(q).getBoundingClientRect(); const wrong = document.querySelector(".flow-wrong");
        return { wrong: wrong.textContent, href: wrong.getAttribute("href"), device: document.querySelector(".flow-device").textContent,
          gap: box(".flow-wrong").top - box(".flow-stage").bottom, order: box(".flow-device").top - box(".flow-wrong").bottom, facts: box(".flow-facts").top - box(".flow-device").bottom,
          height: box(".flow-wrong").height, end: box(".flow-device").bottom - window.innerHeight }; });
      check(`${tag}: falsches Gerät und dieses Gerät unter dem Ring`, rows.wrong === "1 Gerät geht falsch: kamera-hof, 1,6 s vor" && rows.href === "#/clients/192.0.2.34"
        && rows.device === "Dieses Gerät: Uhr passt" && rows.gap >= 0 && rows.gap < 20 && rows.order >= 0 && rows.facts >= 0 && rows.height >= 44 && rows.end <= 0, rows);
      const axis = await page.evaluate(() => ["day-axis", "timeline-axis"].map((name) => { const list = [...document.querySelectorAll(`.${name} span`)];
        const boxes = list.map((n) => n.getBoundingClientRect()); const host = document.querySelector(`.${name}`).getBoundingClientRect();
        return { texts: list.map((n) => n.textContent), free: boxes.every((b, i) => b.left >= host.left - 1 && b.right <= host.right + 1 && (!i || b.left > boxes[i - 1].right + 2)) }; }));
      const plain = axis[1].texts.slice(0, -1);
      check(`${tag}: Uhrzeitmarken bei 0, 6, 12, 18 Uhr`, axis[1].free && plain.length >= 2 && plain.every((x) => /^(00|06|12|18):00$/.test(x)) && axis[1].texts.at(-1) === "jetzt", axis);
      if (shots) {   // einmal durchs Bild: Diagramme zeichnen erst, wenn sie sichtbar werden
        for (let y = 0; y < await page.evaluate(() => document.body.scrollHeight); y += 700) { await page.evaluate((top) => window.scrollTo(0, top), y); await page.waitForTimeout(1700); }
        await page.waitForTimeout(1600);
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.screenshot({ path: path.join(shots, `uebersicht-${width}-${scheme}.png`), fullPage: true });
      }
      if (width > 600) {
        const state = await page.evaluate(() => ({ sources: document.querySelectorAll(".flow-left button").length, devices: document.querySelectorAll(".flow-right li").length,
          warn: [...document.querySelectorAll(".flow-right [data-tone=warn] .flow-name")].map((n) => n.textContent) }));
        check(`${tag}: Quellen und Geräte neben dem Ring`, state.sources === 4 && state.devices === 6 && state.warn[0] === "kamera-hof", state);
        // Zeitmarke mit dem Regler: Ring, Werte, Zeitleiste und Karten zeigen denselben Zeitpunkt.
        const live = await values(page);
        await page.$eval(".day-range", (n) => { n.value = "192"; n.dispatchEvent(new Event("input", { bubbles: true })); });
        await page.waitForTimeout(200);
        const past = await page.evaluate(() => ({ clock: document.querySelector(".flow-time").textContent, say: document.querySelector(".day-sentence").textContent,
          verdict: document.querySelector(".flow-verdict").textContent, band: !document.querySelector(".timeline-linked").hidden,
          flow: document.querySelector(".flow-left button[data-tone=crit] .flow-name")?.textContent }));
        check(`${tag}: Zeitmarke gilt überall (GPS-Ausfall)`, past.band && past.say.startsWith(past.clock) && /192\.0\.2\.1 führt/.test(past.say) && past.flow === "GPS", past);
        check(`${tag}: Werte wechseln mit`, JSON.stringify(live) !== JSON.stringify(await values(page)));
        if (shots) await page.screenshot({ path: path.join(shots, `uebersicht-${width}-${scheme}-marke.png`) });
        // Neuaufbau der Seite (alle paar Sekunden) lässt Marke, Fokus und Zeichenfläche stehen.
        await page.focus(".day-range");
        await page.$eval(".day-canvas", (n) => { n.probe = 1; });
        await page.waitForTimeout(6000);
        const kept = await page.evaluate(() => [document.querySelector(".day-canvas").probe, document.activeElement.className, document.querySelector(".day-range").value]);
        check(`${tag}: Neuaufbau behält Zeitmarke und Fokus`, kept[0] === 1 && kept[1] === "day-range" && Number(kept[2]) >= 190, kept);
        await page.keyboard.press("End");
        await page.waitForTimeout(200);
        check(`${tag}: Ende = jetzt`, (await page.$eval(".day-range", (n) => n.getAttribute("aria-valuetext"))) === "jetzt");
        await page.click(".flow-left button >> nth=1");
        check(`${tag}: Quelle hervorgehoben`, (await page.getAttribute(".flow-left button >> nth=1", "aria-pressed")) === "true");
        await page.click(".flow-left button >> nth=1");
        // Messwert im Ring wählen: anderes Bild, anderer Satz, die Wahl übersteht den Neuaufbau.
        const ringShot = () => page.evaluate(() => [document.querySelector(".flow-canvas").toDataURL().length, document.querySelector(".flow-scale").textContent]);
        const first = await ringShot();
        await page.click('.flow-pick[data-track="rate"]');
        await page.waitForTimeout(6000);
        const second = await ringShot();
        const pressed = await page.$$eval('.flow-pick[aria-pressed="true"]', (list) => list.map((n) => n.dataset.track));
        check(`${tag}: Messwert im Ring gewählt`, first[0] !== second[0] && first[1] !== second[1] && pressed.join() === "rate", [first, second, pressed]);
        const chosen = () => page.getAttribute('.flow-pick[data-track="rate"]', "aria-pressed");
        await page.click("#lang-toggle"); await page.waitForTimeout(800);
        const english = [await page.textContent(".flow-scale"), await chosen()];
        await page.click("#lang-toggle"); await page.waitForTimeout(800);
        check(`${tag}: Auswahl übersteht den Sprachwechsel`, english[0] !== second[1] && english[1] === "true" && (await chosen()) === "true", english);
      }
      // Abspielen: rund 14 s für den Tag, Anhalten lässt die Zeitmarke stehen, der nächste Klick spielt dort weiter.
      await page.click(".day-play");
      await page.waitForTimeout(3000);
      const at = Number(await page.$eval(".day-range", (n) => n.value));
      check(`${tag}: Tag läuft`, at > 30 && at < 90, at);
      if (shots && width > 600) await page.locator(".day-figures").screenshot({ path: path.join(shots, `karten-${scheme}.png`) });
      await page.click(".day-play");
      await page.waitForTimeout(200);
      check(`${tag}: Anhalten`, (await page.$eval(".day-play", (n) => n.getAttribute("aria-pressed"))) === "false");
      const value = () => page.$eval(".day-range", (n) => Number(n.value));
      const held = await value();
      await page.mouse.move(2, 2);
      await page.waitForTimeout(900);
      check(`${tag}: Marke bleibt nach Anhalten stehen`, held >= at && held < 120 && (await value()) === held, [at, held, await value()]);
      await page.click(".day-play");
      await page.waitForTimeout(600);
      await page.click(".day-play");
      await page.waitForTimeout(200);
      const on = await value();
      check(`${tag}: spielt an der Stelle weiter`, on > held && on < held + 60, [held, on]);
      await page.click(".day-back");
      await page.waitForTimeout(200);
      check(`${tag}: zurück zu jetzt`, (await value()) === 287 && !(await page.isVisible(".day-back")), await value());
      check(`${tag}: keine Fehler`, errors.length === 0, errors);
      await context.close();
    }
  }
  // Zeichenlast: Kosten je Bild und Bilder je Sekunde im Ruhezustand, dazu 4-fach gebremste CPU (etwa ein Raspberry Pi).
  for (const slow of [1, 4]) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
    const page = await context.newPage();
    await page.addInitScript(() => {
      window.load = { on: false, frames: 0, ms: 0, long: 0, images: 0 };
      const raf = window.requestAnimationFrame.bind(window);
      window.requestAnimationFrame = (fn) => raf((t) => {
        const from = performance.now(); fn(t); const took = performance.now() - from;
        if (window.load.on) { window.load.frames += 1; window.load.ms += took; window.load.long = Math.max(window.load.long, took); }
      });
      const draw = CanvasRenderingContext2D.prototype.drawImage;
      CanvasRenderingContext2D.prototype.drawImage = function drawImage(...args) { if (window.load.on) window.load.images += 1; return draw.apply(this, args); };
    });
    const cdp = await context.newCDPSession(page);
    await page.goto(`${base}/#/`);
    await page.waitForSelector(".day-canvas");
    await page.waitForTimeout(3000);
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: slow });
    const measure = async (name, ms) => {
      await page.evaluate(() => { Object.assign(window.load, { on: true, frames: 0, ms: 0, long: 0, images: 0 }); });
      await page.waitForTimeout(ms);
      const got = await page.evaluate(() => { window.load.on = false; return window.load; });
      const mean = got.ms / Math.max(1, got.frames);
      console.log(`last CPU ÷ ${slow}, ${name}: ${mean.toFixed(2)} ms je Bild, längstes ${got.long.toFixed(1)} ms, ${(got.frames / ms * 1000).toFixed(0)} Bilder/s, ${got.images} Ringbilder in ${ms / 1000} s`);
      return mean;
    };
    check(`Zeichenlast Ruhe (÷ ${slow})`, (await measure("Ruhe", 4000)) < 6 * slow);
    await page.click(".day-play");
    check(`Zeichenlast Abspielen (÷ ${slow})`, (await measure("Abspielen", 4000)) < 10 * slow);
    await page.click(".day-play");
    if (slow === 1) {
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      await page.waitForTimeout(500);
      await page.evaluate(() => { Object.assign(window.load, { on: true, frames: 0 }); });
      await page.waitForTimeout(2000);
      const frames = await page.evaluate(() => window.load.frames);
      check("Außerhalb des Bildes ruht die Schleife", frames < 20, frames);
    }
    await context.close();
  }
  // Schmale Fläche mit vielen Knoten: kein gekürzter Sammelknoten, die Schleife fragt nur nach Bildern, die sie zeichnet.
  {
    const { context, page } = await open(browser, { viewport: { width: 1024, height: 900 } });
    const cut = await page.$$eval(".flow-node span:not(.sr-only)", (list) => list.filter((n) => n.scrollWidth > n.clientWidth + 1).map((n) => n.textContent));
    check("1024: Knoten ungekürzt", cut.length === 0, cut);
    // Druck: Diagramme in der Größe des Papiers, danach wieder wie zuvor.
    const before = await page.evaluate(() => { window.scrollTo(0, 300); window.dispatchEvent(new Event("beforeprint")); const n = document.querySelector(".flow-canvas"); return [n.width, n.clientWidth]; });
    // Auf A4 (12 mm Rand: 703 px) haben die Karten dieselbe Größe wie beim Zeichnen, sonst wären Schrift und Punkte verzerrt.
    const sizes = () => page.$$eval(".flow-canvas:not(.flow-canvas-top), .day-canvas, .figure-canvas", (list) => list.map((n) => [n.className, n.clientWidth, n.clientHeight]));
    const drawn = await sizes();
    await page.emulateMedia({ media: "print" });
    await page.setViewportSize({ width: 703, height: 1000 });
    const paper = await sizes();
    check("Druck: Spalte „von … bis“ steht auch auf A4 da", await page.$$eval(".day-span", (list) => list.length > 0 && list.every((n) => n.getClientRects().length > 0
      && n.getBoundingClientRect().left + n.scrollWidth <= document.querySelector(".day-canvas").getBoundingClientRect().left)));
    check("Druck: Diagramme unverzerrt", drawn.length === 5 && drawn.every(([, w, h], i) => Math.abs(paper[i][1] / w - 1) < 0.03 && paper[i][2] === h), [drawn, paper]);
    await page.emulateMedia({ media: null });
    await page.setViewportSize({ width: 1024, height: 900 });
    const after = await page.evaluate(() => { window.scrollTo(0, 0); window.dispatchEvent(new Event("afterprint")); return [document.documentElement.hasAttribute("data-print"), window.scrollY]; });
    check("Druck: Ring in Papierbreite", before[0] === 700 && before[1] === 700, before);
    check("Druck: danach wie zuvor", after[0] === false && after[1] === 300, after);
    await context.close();
  }
  // Schmale Ereigniskarte (vier Karten nebeneinander): Der Text bleibt ganz lesbar.
  {
    const { context, page } = await open(browser, { viewport: { width: 1440, height: 900 } });
    const cut = await page.evaluate(() => { const list = document.querySelector(".event-list"); list.style.width = "234px";
      return [...list.querySelectorAll(".event-title")].filter((n) => n.scrollWidth > n.clientWidth + 1 || n.clientWidth < 200).map((n) => n.textContent); });
    check("Ereignisse in schmaler Karte lesbar", cut.length === 0, cut);
    await context.close();
  }
  // Uhr dieses Geräts: Server 3 s voraus. Fünf Proben beim Öffnen, im verborgenen Tab keine, danach alle 5 Minuten; sonst keine neue Anfrage.
  {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    const seen = [];
    page.on("request", (r) => seen.push(new URL(r.url()).pathname));
    const probes = () => seen.filter((x) => x === "/api/v1/time").length;
    await page.addInitScript(() => {
      window.skip = 0; window.away = false;
      const now = performance.now.bind(performance); performance.now = () => now() + window.skip;
      const date = Date.now.bind(Date); Date.now = () => date() + window.skip;   // die Zeit vergeht für beide Uhren
      Object.defineProperty(document, "hidden", { get: () => window.away });
    });
    let shift = 3000;
    await page.route("**/api/v1/time", async (route) => { const t = Date.now() / 1000 + shift / 1000; await route.fulfill({ json: { t1: t, t2: t } }); });
    await page.goto(`${base}/#/`);
    await page.waitForFunction(() => /geht/.test(document.querySelector(".flow-device")?.textContent));
    const text = await page.textContent(".flow-device");
    check("Dieses Gerät: 3 s nach, mit Rat", text === "Dieses Gerät geht 3 s nach. Stell die Uhrzeit auf automatisch.", text);
    await page.waitForTimeout(6000);
    check("Fünf Zeitproben beim Öffnen", probes() === 5, probes());
    const known = ["/api/status", "/api/history", "/api/v1/time", "/api/overview/day", "/api/timeline", "/api/timeline/markers", "/api/clients/offsets", "/api/clients/devices", "/api/peers", "/api/events", "/api/setup", "/api/instance"];
    const extra = [...new Set(seen)].filter((x) => x.startsWith("/api/") && !known.includes(x));
    console.log(`Anfragen der Übersicht: ${[...new Set(seen)].filter((x) => x.startsWith("/api/")).join(", ")}`);
    check("Keine weiteren Endpunkte", extra.length === 0, extra);
    const flip = (away, skip) => page.evaluate(([a, b]) => { window.away = a; window.skip += b; document.dispatchEvent(new Event("visibilitychange")); }, [away, skip]);
    shift = 301000;   // 301 s sind vergangen, das Gerät stimmt wieder
    await flip(true, 301000);
    await page.waitForTimeout(6000);
    check("Verborgener Tab: keine Zeitproben", probes() === 5, probes());
    await flip(false, 0);
    await page.waitForTimeout(6000);
    const later = await page.textContent(".flow-device");
    check("Nach 5 Minuten neue Messung", probes() === 10 && later === "Dieses Gerät: Uhr passt", [probes(), later]);
    await context.close();
  }
  // Mehrere falsche Geräte: Die Zeile öffnet die passende Liste, „Geräte“ in den Fakten alle.
  {
    const { context, page } = await open(browser, { viewport: { width: 390, height: 844 } });
    await page.unroute("**/api/clients/devices");
    await page.route("**/api/clients/devices", (route) => route.fulfill({ json: devicesAnswer((device, i) => (i < 3 ? 2 + i : 0.06)) }));
    await page.reload();
    await page.waitForFunction(() => document.querySelector(".flow-wrong")?.textContent === "3 Geräte gehen falsch", null, { timeout: 15000 });
    // Eine alte Suche oder Gruppe der Geräteseite darf die gemeinten Geräte nicht verstecken.
    const search = async () => {
      await page.goto(`${base}/#/clients`);
      await page.fill('[data-focus-key="client-filter"]', "gibt es nicht");
      await page.selectOption('[data-focus-key="client-group"]', "1");
      await page.goto(`${base}/#/`);
      await page.waitForSelector(".flow-wrong:not([hidden])");
    };
    await search();
    await page.click(".flow-wrong");
    await page.waitForSelector('[data-focus-key="client-show:wrong"]');
    const list = await page.evaluate(() => [document.querySelector('[data-focus-key="client-show:wrong"]').getAttribute("aria-pressed"), document.querySelectorAll(".client-card").length]);
    check("Zeile öffnet die Liste der falschen Geräte", list[0] === "true" && list[1] === 3, list);
    await search();
    await page.click(".fact a");
    await page.waitForSelector('[data-focus-key="client-show:all"]');
    check("„Geräte“ öffnet alle", (await page.getAttribute('[data-focus-key="client-show:all"]', "aria-pressed")) === "true"
      && (await page.inputValue('[data-focus-key="client-filter"]')) === "" && (await page.$$(".client-card")).length > 3);
    await context.close();
  }
  // Startkontrolle (boot.js): Fehlt eine Datei, steht der Grund da statt einer leeren Seite.
  {
    const page = await browser.newPage();
    await page.route("**/js/flow.js", (request) => request.fulfill({ contentType: "text/javascript", body: "export const a = ;" }));
    await page.goto(base);
    const text = await page.textContent("#boot-error", { timeout: 10000 }).catch(() => "");
    check("Startfehler wird erklärt", /flow\.js:1/.test(text) && /Neu laden/.test(text), text);
    await page.close();
  }
  const still = await open(browser, { viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  const top = await still.page.$eval(".flow-canvas-top", (n) => [...n.getContext("2d").getImageData(0, 0, n.width, n.height).data].some(Boolean));
  const ring = await still.page.$eval(".flow-canvas", (n) => [...n.getContext("2d").getImageData(0, 0, n.width, n.height).data].some(Boolean));
  check("Weniger Bewegung: Standbild ohne Teilchen, Ring steht", !top && ring, [top, ring]);
  check("Weniger Bewegung: keine Fehler", still.errors.length === 0, still.errors);
  await still.page.goto(`${base}/#/uhr/qualitaet`);
  await still.page.waitForSelector("#systemuhr");
  check("Einzelwerte der Systemuhr auf Uhr & Hardware", (await still.page.$$(".clock-kpis .stat")).length === 4 && (await still.page.$$(".charts-grid > *")).length === 4);
  if (shots) await still.page.screenshot({ path: path.join(shots, "uhr-1440.png"), fullPage: true });
  await browser.close();
  console.log(failed ? `${failed} Prüfungen fehlgeschlagen` : "Alle Prüfungen bestanden");
  process.exit(failed ? 1 : 0);
})().catch((error) => { console.error(error); process.exit(1); });
