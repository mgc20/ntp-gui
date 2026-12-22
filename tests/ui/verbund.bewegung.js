// Teil des Rundgangs verbund.js: Bewegung auf „Meine Server“ und die Vollbild-Uhr mit ?servers=1.
//
//  * motionTour: gestellte Antworten von /api/peers und /api/status. Gezählt wird jedes animationstart der Seite, dazu die
//    laufenden Animationen und Zeitgeber. Ohne neue Messung, bei „weniger Bewegung“ und im verborgenen Tab: null.
//  * wallTour: Vollbild in hell, dunkel, schmal und Englisch, mit 17 Servern, bei ausbleibender Antwort und auf der offenen Uhr
//    (dritter Testserver mit Passwort und CLOCK_PUBLIC): keine Abfrage, kein Name, keine Zahl.
const { MODES, openContext, darkFindings } = require("./dunkel.js");

const json = (route, body) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
const PEER_CYCLE_MS = 10_000;

// Zählt Animationen und die laufenden Zeitgeber des 10-s-Takts; macht document.hidden steuerbar.
function instrument(cycle) {
  window.__moves = [];
  // data-begun: Wird die Karte mitten im Puls neu gezeichnet, läuft derselbe weiter und zählt nicht doppelt.
  const pulses = new Set();
  document.addEventListener("animationstart", (event) => {
    const { pulse, pendulum, begun } = event.target.dataset;
    if (pulse && pulses.has(`${pulse}@${begun}`)) return;
    pulses.add(`${pulse}@${begun}`);
    window.__moves.push(`${event.animationName}:${pulse || pendulum || ""}`);
  }, true);
  window.__cycles = new Set();
  for (const [begin, end] of [["setInterval", "clearInterval"], ["setTimeout", "clearTimeout"]]) {
    const [real, stop] = [window[begin].bind(window), window[end].bind(window)];
    window[begin] = (fn, ms, ...rest) => {
      const id = real((...args) => { if (begin === "setTimeout") window.__cycles.delete(id); fn(...args); }, ms, ...rest);
      if (ms === cycle) window.__cycles.add(id);
      return id;
    };
    window[end] = (id) => { window.__cycles.delete(id); stop(id); };
  }
  window.__hide = (hidden) => {
    Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => (hidden ? "hidden" : "visible") });
    document.dispatchEvent(new Event("visibilitychange"));
  };
}

// Gestellte Antworten, die das Skript Schritt für Schritt ändert.
function stage(staged, status) {
  const world = { peers: staged, last_ok: 1790000000, offset: 0.0042, rx: 9, asked: 0 };
  world.answer = () => {
    const body = JSON.parse(JSON.stringify(world.peers));
    body.peers[0].status.last_ok = world.last_ok;
    if (body.peers[0].status.ntp) Object.assign(body.peers[0].status.ntp, { t: world.last_ok, offset_s: world.offset });
    return body;
  };
  world.route = async (page) => {
    await page.route("**/api/peers", (route) => { world.asked += 1; return json(route, world.answer()); });
    await page.route("**/api/status", (route) => json(route, { ...status, sources: [{ ...status.sources.find((s) => s.state === "*"), last_rx: world.rx }] }));
  };
  return world;
}

const moves = (page) => page.evaluate(() => window.__moves.splice(0));
const running = (page) => page.evaluate(() => document.getAnimations().length);

// Beide Abfragen sofort auslösen (wie beim Zurückkehren in den Tab) und abwarten.
async function reload(page, world) {
  const before = world.asked;
  await page.evaluate(() => window.__hide(false));
  for (let i = 0; i < 50 && world.asked === before; i += 1) await page.waitForTimeout(100);
  await page.waitForTimeout(500);
}

async function motionTour(browser, base, staged, status, found, lines) {
  for (const calm of [false, true]) {
    const tag = calm ? "Bewegung (weniger Bewegung)" : "Bewegung";
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: calm ? "reduce" : "no-preference" });
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript(instrument, PEER_CYCLE_MS);
    const world = stage(staged, status);
    await world.route(page);
    const expect = async (step, want) => {
      const got = (await moves(page)).sort();
      if (JSON.stringify(got) !== JSON.stringify(calm ? [] : want)) found.push(`${tag}, ${step}: ${JSON.stringify(got)} statt ${JSON.stringify(want)}`);
      lines.push(`${tag}, ${step}: ${got.join(", ") || "keine Animation"}`);
    };
    await page.goto(`${base}/#/system/instanzen`, { waitUntil: "load" });
    await page.waitForSelector("#all-servers .pendulum", { timeout: 15000 });
    await page.waitForTimeout(1500);
    await expect("erstes Laden", []);
    for (let i = 0; i < 2; i += 1) await reload(page, world);
    world.rx = 14;   // dieselbe Messung, nur älter
    await reload(page, world);
    await expect("gleiche Daten", []);
    if (await running(page)) found.push(`${tag}: Animation ohne neue Daten`);

    world.last_ok += 60; world.offset = -0.0031;
    await reload(page, world);
    await expect("neue Antwort", ["map-pulse:aaaaaaaaaa", "pendulum-settle:aaaaaaaaaa"]);
    const turned = await page.$eval("[data-pendulum]", (n) => n.parentNode.getAttribute("transform"));
    if (!/^rotate\(\d/.test(turned)) found.push(`${tag}: Pendel nicht nach links (${turned})`);
    await page.waitForTimeout(3000);
    if (await running(page) || await page.$(".map-pulse, .is-moving")) found.push(`${tag}: Animation endet nicht`);

    world.rx = 2;
    await reload(page, world);
    await expect("neue Messung der eigenen Quelle", ["map-pulse:self"]);
    await page.waitForTimeout(1500);

    // Mitten in der Bewegung verborgen: sofort still. Danach keine Abfrage und kein Takt, auch nicht mit neuen Daten.
    world.last_ok += 60;
    await reload(page, world);
    await moves(page);
    await page.evaluate(() => window.__hide(true));
    if (await running(page)) found.push(`${tag}: Animation im verborgenen Tab`);
    const cycles = await page.evaluate(() => window.__cycles.size);
    if (cycles) found.push(`${tag}: ${cycles} Zeitgeber im verborgenen Tab`);
    world.last_ok += 60; world.rx = 1;
    const asked = world.asked;
    await page.waitForTimeout(PEER_CYCLE_MS + 2000);
    if (world.asked !== asked) found.push(`${tag}: Abfrage im verborgenen Tab`);
    await expect("verborgener Tab, 12 s", []);
    await reload(page, world);
    await expect("wieder sichtbar", ["map-pulse:aaaaaaaaaa", "map-pulse:self", "pendulum-settle:aaaaaaaaaa"]);
    if (errors.length) found.push(`${tag}: Fehler ${errors.join(" | ")}`);
    await ctx.close();
  }
}

function crowd(staged) {
  const many = JSON.parse(JSON.stringify(staged));
  for (let i = many.peers.length; i < 16; i += 1) {
    const id = `c${String(i).padStart(9, "0")}`;
    many.peers.push({ ...many.peers[0], id, name: `Server ${i}` });
    many.group.servers.push({ ...many.group.servers[1], id });
  }
  many.group.total = 17; many.group.ready = 16;
  return many;
}

async function wallTour(browser, { base, guarded, auth, staged, status, shots }, found, lines) {
  const variants = [...MODES.map((mode) => ({ mode, lang: "de" })), { mode: MODES[1], lang: "en" },
    { mode: { width: 1280, height: 720, theme: "dark" }, lang: "de", data: crowd(staged), name: "17 Server" },
    { mode: { width: 1920, height: 1080, theme: "dark" }, lang: "de", query: "&kiosk=1&design=bahnhof", name: "Kiosk" }];
  for (const { mode, lang, data = staged, query = "", name = "" } of variants) {
    const tag = `Vollbild ${mode.width} ${mode.theme} ${lang} ${name}`.trim();
    const ctx = await openContext(browser, mode);
    await ctx.addInitScript(([theme, code]) => { try { localStorage.setItem("ntp-gui-clock-theme", theme); localStorage.setItem("ntp-gui-lang", code); } catch (e) { /* egal */ } }, [mode.theme, lang]);
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    const world = stage(data, status);
    await world.route(page);
    await page.goto(`${base}/clock?servers=1${query}`, { waitUntil: "load" });
    await page.waitForSelector(".clock-servers-list li", { timeout: 15000 });
    await page.waitForTimeout(800);
    const seen = await page.evaluate(() => {
      const box = document.getElementById("servers");
      const rect = (n) => n.getBoundingClientRect();
      return { rows: box.querySelectorAll("li").length, text: box.textContent, overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        time: rect(document.querySelector(".clock-main")).height, face: rect(document.getElementById("face").hidden ? document.getElementById("local-time") : document.getElementById("face")).height,
        overlap: rect(document.getElementById("clock-stage")).bottom - rect(box).top, below: rect(document.getElementById("band")).bottom - innerHeight,
        font: Math.min(...[...box.querySelectorAll("li span")].map((n) => parseFloat(getComputedStyle(n).fontSize))) };
    });
    if (seen.rows !== data.group.total) found.push(`${tag}: ${seen.rows} Zeilen`);
    for (const word of lang === "en" ? ["My servers", "ready", "not measured", "above tolerance", "This server"] : ["Meine Server", "Keller", "nicht gemessen", "über der Toleranz", "+4,2"]) {
      if (!seen.text.includes(word)) found.push(`${tag}: „${word}“ fehlt: ${seen.text}`);
    }
    if (seen.overflow > 1) found.push(`${tag}: Überbreite ${seen.overflow} px`);
    if (seen.overlap > 1) found.push(`${tag}: Uhr überdeckt die Server (${seen.overlap} px)`);
    if (seen.face < 30) found.push(`${tag}: Uhr nur ${seen.face} px hoch`);
    if (mode.width > 400 && seen.below > 1) found.push(`${tag}: ${seen.below} px unter dem Bildschirmrand`);
    if (seen.font < 11) found.push(`${tag}: Schrift nur ${seen.font} px`);
    await darkFindings(page, mode, tag, found, "#servers");
    if (shots) await page.screenshot({ path: `${shots}/vollbild_${mode.width}_${mode.theme}_${lang}${name ? `_${name.replace(/\W/g, "")}` : ""}.png`, fullPage: mode.width < 400 });
    if (errors.length) found.push(`${tag}: Fehler ${errors.join(" | ")}`);
    await ctx.close();
  }

  // Keine Antwort: nach 30 s ist alles unbekannt statt stehen gebliebenem „bereit“.
  {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    await stage(staged, status).route(page);
    await page.goto(`${base}/clock?servers=1`, { waitUntil: "load" });
    await page.waitForSelector(".clock-servers-list li", { timeout: 15000 });
    await page.route("**/api/peers", (route) => route.abort());
    try {
      await page.waitForFunction(() => document.getElementById("servers-count").textContent.includes("unbekannt")
        && !/bereit/.test(document.getElementById("servers-list").textContent), null, { timeout: 50000 });
      lines.push("Vollbild ohne Antwort: nach 30 s unbekannt");
    } catch { found.push(`Vollbild ohne Antwort: ${await page.textContent("#servers")}`); }
    await page.close();
  }

  // Offene Uhr mit Passwort am Dashboard: nur der Hinweis. Angemeldet: der Server steht da.
  for (const signedIn of [false, true]) {
    const tag = signedIn ? "Uhr angemeldet" : "offene Uhr";
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, ...(signedIn ? { httpCredentials: auth } : {}) });
    const page = await ctx.newPage();
    const asked = [];
    const bodies = [];
    page.on("request", (r) => asked.push(new URL(r.url()).pathname));
    page.on("response", (r) => { if (/^\/(api|clock)/.test(new URL(r.url()).pathname)) bodies.push(r.text().catch(() => "")); });
    if (signedIn) await page.goto(`${guarded}/`, { waitUntil: "load" });   // wie im Hinweis: zuerst das Dashboard
    await page.goto(`${guarded}/clock?servers=1`, { waitUntil: "load" });
    await page.waitForFunction((want) => (want ? document.querySelectorAll("#servers li").length === 2 : document.getElementById("servers-count").textContent), signedIn, { timeout: 15000 })
      .catch(() => found.push(`${tag}: nichts gezeigt`));
    await page.waitForTimeout(6000);   // mindestens eine weitere Abfrage der Zeit
    const text = await page.textContent("#servers");
    if (signedIn) {
      if (!text.includes("Geheimer Keller")) found.push(`${tag}: ${text}`);
    } else {
      if (!text.includes("Nur für Angemeldete") || /\d|bereit|Keller/.test(text)) found.push(`${tag}: ${text}`);
      if (asked.some((p) => /peers|clockservers|servermap|api\/status/.test(p))) found.push(`${tag}: fragt ${asked.join(" ")}`);
      if ((await Promise.all(bodies)).some((b) => b.includes("Keller"))) found.push(`${tag}: Antwort nennt einen Server`);
      if (shots) await page.screenshot({ path: `${shots}/vollbild_offen.png` });
    }
    lines.push(`${tag}: ${text.replace(/\s+/g, " ").trim()}`);
    await ctx.close();
  }
}

module.exports = { motionTour, wallTour };
