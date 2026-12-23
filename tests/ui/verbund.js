// Rundgang „Eigene Instanzen“ (1.14, Meine Server) – gestartet von verbund.sh mit zwei echten Testservern
// (OUTBOUND_TARGETS=loopback) und einer bösartigen Gegenstelle, die dieses Skript selbst bereitstellt.
//
// Geprüft:
//  * Leerzustand (Prinzip erklärt, Link „Schlüssel für meine Server anlegen“) bei 390 px,
//  * gesperrte Ziele (169.254.169.254, link-local) werden beim Speichern mit Klartextfehler abgelehnt,
//  * A und B tragen sich gegenseitig mit echtem summary-Schlüssel ein: Kachel mit Urteil binnen 60 s,
//  * bösartige Gegenstelle: 1 MB Antwort und falsches Schema → vor dem ersten Erfolg der grobe Text
//    „Gegenstelle antwortet nicht wie ntp-gui …“ mit Badge „ungültige Antwort“; HTML im Titel
//    erscheint als Text, kein Element wird eingefügt, kein Skript läuft,
//  * Gegenmessung (Test-NTP-Server mit +5 ms aus verbund.sh): Kachel B zeigt „Abweichung zu mir“ mit „über
//    Toleranz“, Pseudonym und – ab der zweiten Messung – Sparkline mit Toleranzband; auf A steht danach genau ein
//    Ereignis „Abweichung über Toleranz“ (Art peer) nur mit Pseudonym; /metrics nennt nur Pseudonyme,
//  * „Alle Server“: ohne Eintrag keine Karte, mit echten Servern Zahl der bereiten, Sätze zum Ausfall und Skala; die
//    bösartigen Gegenstellen zählen als unbekannt; Zeile in der Übersicht; Vorwahl im Konfigurator,
//  * „Gemeinsame Zeit“: Ablehnung des Servers erscheint in der Karte; mit drei gestellten Servern Vorschau,
//    Übernehmen und „Rückgängig“ nur mit der Tastatur – hell, dunkel, 390 und 1440 px,
//  * Skizze und Pendel bewegen sich nur nach einer neuen Messung; Vollbild /clock?servers=1 (verbund.bewegung.js),
//  * Einstellungen vergleichen, Rückfrage vor einem Neustart, Schalter „NTS prüfen“ (verbund.vergleich.js),
//  * kein Konsolen-/Seitenfehler, keine CSP-Verletzung, keine waagerechte Überbreite – bei 390 und 1440 px.
// Aufruf: node tests/ui/verbund.js <Basis A> <Basis B> <Port der bösartigen Gegenstelle> <Basis C>
// TOUR_MOTION_ONLY=1: nur Bewegung und Vollbild. TOUR_COMPARE_ONLY=1: nur Vergleich und NTS-Schalter.
const http = require("http");
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel.js");
const { motionTour, wallTour } = require("./verbund.bewegung.js");
const { compareTour } = require("./verbund.vergleich.js");

const [A, B, FAKE_PORT] = [process.argv[2], process.argv[3], Number(process.argv[4] || 19802)];
const C = process.argv[5];   // mit Passwort und CLOCK_PUBLIC
const AUTH = { username: process.env.TOUR_C_USER || "", password: process.env.TOUR_C_PASSWORD || "" };
const SHOTS = process.env.TOUR_SHOTS || "";
const INVALID = "Gegenstelle antwortet nicht wie ntp-gui";
const INVALID_BADGE = "ungültige Antwort";
const EVIL_TITLE = "<img src=x onerror=\"window.__pwned=1\"><b>fett</b>";
const DUMMY_KEY = `ntpg_${"Z".repeat(8)}${"y".repeat(24)}`;
const GOOD = { schema_version: 1, verdict: "warn", state: "syncing", hints: 2, stratum: 3, offset_s: 0.00012,
  error_bound_s: 0.004, reference: "NTP", gps_fix: null, holdover: null, version: "1.14.0", generated: 1790000000 };

function fakePeer() {
  return http.createServer((req, res) => {
    let body;
    if (req.url.startsWith("/gross/")) body = `{"schema_version":1,"pad":"${"x".repeat(1024 * 1024)}"}`;
    else if (req.url.startsWith("/html/")) body = JSON.stringify({ ...GOOD, title: EVIL_TITLE });
    else if (req.url.startsWith("/schema/")) body = JSON.stringify({ status: "ok", verdict: "<script>alert(1)</script>" });
    else { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(body);
  }).listen(FAKE_PORT, "127.0.0.1");
}

async function api(base, path, body, headers = {}) {
  const options = body === undefined ? { headers } : {
    method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1", ...headers }, body: JSON.stringify(body) };
  const response = await fetch(`${base}${path}`, options);
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  return { status: response.status, data };
}

// Bewegung und Vollbild. C bekommt dafür einen Eintrag, dessen Name auf der offenen Uhr nie auftauchen darf.
async function motionAndWall(browser, keyB, found, lines) {
  const basic = { Authorization: `Basic ${Buffer.from(`${AUTH.username}:${AUTH.password}`).toString("base64")}` };
  const res = await api(C, "/api/peers", { name: "Geheimer Keller", url: B, key: keyB }, basic);
  if (res.status !== 200) found.push(`Eintrag auf C: ${res.status} ${JSON.stringify(res.data)}`);
  const data = staged((await api(B, "/api/peers")).data);
  const status = (await api(B, "/api/status")).data;
  await motionTour(browser, B, data, status, found, lines);
  await wallTour(browser, { base: B, guarded: C, auth: AUTH, staged: data, status, shots: SHOTS }, found, lines);
}

async function pageChecks(page, found, label) {
  const result = await page.evaluate(() => ({
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    pwned: Boolean(window.__pwned),
    injected: document.querySelectorAll(".peer-grid img, .peer-grid b, .peer-grid script").length,
  }));
  if (result.overflow > 1) found.push(`${label}: waagerechte Überbreite ${result.overflow} px`);
  if (result.pwned) found.push(`${label}: Skript aus dem Titel lief`);
  if (result.injected) found.push(`${label}: ${result.injected} Element(e) aus der Antwort im DOM`);
}

// Drei gestellte Server für Aussehen und Bedienung: einer weicht ab, einer ist unbekannt und hat einen langen Namen.
function staged(real) {
  const base = real.peers[0];
  const make = (id, name, time_address, offset_s) => ({ ...base, id, name, alias: "p1", time_address, ntp_address: "", history: [],
    status: { ...base.status, ntp: offset_s === null ? null : { t: 1790000000, error: null, offset_s, rtt_s: 0.001, stratum: 1 } } });
  const row = (id, ready, own_source, reference, place) => ({ id, ready, own_source, reference, place });
  return { ...real, peers: [make("aaaaaaaaaa", "Keller", "192.168.1.20", 0.0042),
    make("bbbbbbbbbb", "Ein Server mit einem ziemlich langen Namen im Dachgeschoss", "192.168.1.21", null)],
  group: { total: 3, ready: 2, unknown: 1, servers: [row("self", true, true, "NTP", null), row("aaaaaaaaaa", true, true, "PPS", 1),
    row("bbbbbbbbbb", null, null, null, null)],
  outage: [{ id: "self", result: "yes", by: ["aaaaaaaaaa"] }, { id: "aaaaaaaaaa", result: "yes", by: ["self"] },
    { id: "bbbbbbbbbb", result: "yes", by: ["self", "aaaaaaaaaa"] }] } };
}

const json = (route, body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

// Während des Speicherns eine andere Zahl wählen: Sie darf nicht als Entwurf erscheinen und dann verschwinden.
async function busyEdit(page) {
  await page.evaluate(() => {
    const select = document.getElementById("shared-time-place");
    select.value = "5";
    select.dispatchEvent(new Event("change"));
    window.__busyPlace = document.getElementById("shared-time-place").value;
  });
}

async function sharedTimeTour(browser, found, lines) {
  const real = (await api(B, "/api/peers")).data;
  const schema = (await api(B, "/api/settings")).data;
  for (const mode of MODES) {
    const tag = `Alle Server ${mode.width} ${mode.theme}`;
    const ctx = await openContext(browser, mode);
    const page = await ctx.newPage();
    const errors = [];
    const posts = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    let stored = { shared_time_place: 0, shared_time_servers: [] };
    await page.route("**/api/peers", (route) => json(route, staged(real)));
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() === "POST") {
        const { changes } = route.request().postDataJSON();
        posts.push(changes);
        if (posts.length === 1) await busyEdit(page);
        stored = { ...stored, ...changes };
        return json(route, { changed: Object.keys(changes), restart: true, reload_triggered: false, reload_note: "gespeichert" });
      }
      return json(route, { ...schema, fields: schema.fields.map((f) => (f.key in stored ? { ...f, value: stored[f.key] } : f)) });
    });
    await page.route("**/api/settings/preview", (route) => json(route, { files: [{ name: "chrony.conf", status: "changed",
      diff: ["@@ -1 +1,2 @@", " pool pool.example.org iburst", "+server 192.168.1.20 iburst"] }], notes: ["Beispielhinweis"] }));
    await page.goto(`${B}/#/system/instanzen`, { waitUntil: "load" });
    await page.waitForSelector("#shared-time select", { timeout: 15000 });
    const seen = await page.evaluate(() => {
      const box = document.getElementById("all-servers");
      const width = (sel) => document.querySelector(sel)?.getBoundingClientRect().width || 0;
      return { count: box.querySelector(".server-count").textContent, links: [...box.querySelectorAll("[data-link]")].map((n) => n.dataset.link),
        marks: box.querySelectorAll(".track-mark").length, outage: [...box.querySelectorAll(".server-outage li")].map((n) => n.textContent),
        text: box.textContent, map: width(".server-map"), pendulums: [...box.querySelectorAll(".pendulums figcaption")].map((n) => n.textContent),
        pendulumFont: Number.parseFloat(getComputedStyle(box.querySelector(".pendulum-label")).fontSize) * width(".pendulum") / 200, font: Number.parseFloat(getComputedStyle(box.querySelector(".map-name")).fontSize)
          * width(".server-map") / 360, moving: document.getAnimations().length };
    });
    if (!/2 von 3 bereit.*1 unbekannt/.test(seen.count)) found.push(`${tag}: Zahl ${seen.count}`);
    if (seen.links.join() !== "self,aaaaaaaaaa" || seen.marks !== 2) found.push(`${tag}: Linien ${seen.links}, Marken ${seen.marks}`);
    if (seen.outage[0] !== "Fällt dieser Server aus: Keller übernimmt." || seen.outage.length !== 3) found.push(`${tag}: ${JSON.stringify(seen.outage)}`);
    if (!seen.text.includes("nicht gemessen") || !seen.text.includes("über der Toleranz")) found.push(`${tag}: Skala ohne Text`);
    if (seen.font < 11) found.push(`${tag}: Schrift der Skizze nur ${seen.font.toFixed(1)} px`);
    if (!/^Keller.*4,2.*über der Toleranz/.test(seen.pendulums[0]) || !/nicht gemessen, steht still$/.test(seen.pendulums[1])) found.push(`${tag}: Pendel ${JSON.stringify(seen.pendulums)}`);
    if (seen.pendulumFont < 11) found.push(`${tag}: Schrift der Pendel nur ${seen.pendulumFont.toFixed(1)} px`);
    if (seen.moving) found.push(`${tag}: ${seen.moving} Animation(en)`);
    await pageChecks(page, found, tag);
    await darkFindings(page, mode, tag, found);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/alle_server_${mode.width}_${mode.theme}.png`, fullPage: true });

    // Nur mit der Tastatur: Server wählen, Vorschau, Übernehmen, Rückgängig.
    const press = async (selector) => { await page.focus(selector); await page.keyboard.press("Enter"); };
    await press('[data-focus-key="shared-use:aaaaaaaaaa"]');
    const draft = await page.evaluate(() => ({ focus: document.activeElement?.id, place: document.getElementById("shared-time-place").value,
      list: document.querySelector(".shared-servers")?.textContent }));
    if (draft.focus !== "shared-time-place" || draft.place !== "2" || !/Keller.*192\.168\.1\.20/.test(draft.list || "")) found.push(`${tag}: Entwurf ${JSON.stringify(draft)}`);
    await press('[data-focus-key="shared-preview"]');
    await page.waitForSelector("#shared-time .setup-preview", { timeout: 5000 });
    if (!(await page.textContent("#shared-time .setup-preview")).includes("Beispielhinweis")) found.push(`${tag}: Vorschau ohne Hinweis`);
    await pageChecks(page, found, `${tag} Vorschau`);
    await darkFindings(page, mode, `${tag} Vorschau`, found);
    if (SHOTS) await (await page.$("#shared-time")).screenshot({ path: `${SHOTS}/gemeinsame_zeit_${mode.width}_${mode.theme}.png` });
    await press('[data-focus-key="shared-apply"]');
    await page.waitForSelector(".shared-undo", { timeout: 5000 });
    await page.waitForFunction(() => document.getElementById("shared-time-place")?.value === "2", null, { timeout: 5000 });
    const focused = (key) => page.waitForFunction((k) => document.activeElement?.dataset.focusKey === k, key, { timeout: 5000 })
      .catch(async () => found.push(`${tag}: Fokus nicht auf ${key}`));
    await focused("shared-undo");
    const busyPlace = await page.evaluate(() => window.__busyPlace);
    if (busyPlace !== "2") found.push(`${tag}: Änderung während des Speicherns angenommen (${busyPlace})`);
    await press('[data-focus-key="shared-undo"]');
    await page.waitForFunction(() => document.getElementById("shared-time-place")?.value === "0" && !document.querySelector(".shared-undo"), null, { timeout: 5000 });
    await focused("shared-time-place");
    if (JSON.stringify(posts) !== JSON.stringify([{ shared_time_place: 2, shared_time_servers: ["192.168.1.20"] },
      { shared_time_place: 0, shared_time_servers: [] }])) found.push(`${tag}: gesendet ${JSON.stringify(posts)}`);
    if (errors.length) found.push(`${tag}: Fehler ${errors.join(" | ")}`);
    await ctx.close();
  }
  lines.push("Alle Server und Gemeinsame Zeit: hell, dunkel, 390 und 1440 px bedient");
}

// Echte Antworten: Zahl der bereiten Server, Übersicht, Vorwahl im Konfigurator, Ablehnung der Reihenfolge.
async function realServers(browser, found, lines) {
  const group = (await api(A, "/api/peers")).data.group;
  lines.push(`Gesamtbild auf A: ${group.ready} von ${group.total} bereit, ${group.unknown} unbekannt`);
  if (group.total !== 5 || group.ready !== 2 || group.unknown !== 3) found.push(`Gesamtbild auf A: ${JSON.stringify(group)}`);
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.goto(`${A}/#/system/instanzen`, { waitUntil: "load" });
  await page.waitForSelector("#all-servers", { timeout: 15000 });
  const text = await page.textContent("#all-servers");
  if (!text.includes("2 von 5 bereit") || !text.includes("Fällt dieser Server aus: Keller (B) übernimmt.")) found.push(`„Alle Server“ auf A: ${text}`);
  await page.goto(`${A}/#/`, { waitUntil: "load" });
  try {
    await page.waitForFunction(() => document.querySelector(".server-line")?.textContent === "Meine Server: 2 von 5 bereit, 3 unbekannt", null, { timeout: 15000 });
  } catch { found.push("Übersicht ohne Zeile „Meine Server“"); }
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/uebersicht_meine_server.png` });
  // Auf B steht nur A – mit gelungener NTP-Messung also vorgewählt.
  await page.goto(`${B}/#/clients/einrichten/linux`, { waitUntil: "load" });
  try {
    await page.waitForFunction(() => document.querySelector(".clientconf-peers input")?.checked
      && document.querySelector(".clientconf-peers").textContent.includes("NTP geprüft")
      && document.querySelector(".clientconf-output")?.textContent.includes("server 127.0.0.1 iburst"), null, { timeout: 15000 });
    await page.click(".clientconf-peers input");
    await page.waitForFunction(() => !document.querySelector(".clientconf-output")?.textContent.includes("server 127.0.0.1 iburst"), null, { timeout: 10000 });
  } catch { found.push("Konfigurator auf B: Vorwahl oder Abwahl fehlt"); }
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/konfigurator_vorwahl.png`, fullPage: true });
  // Loopback ist keine erlaubte Partneradresse: Der Server lehnt ab, die Karte zeigt den Grund.
  await page.goto(`${B}/#/system/instanzen`, { waitUntil: "load" });
  await page.click('[data-focus-key^="shared-use:"]');
  await page.click('[data-focus-key="shared-apply"]');
  try {
    await page.waitForFunction(() => document.querySelector("#shared-time .notice")?.textContent.includes("liegt nicht im eigenen Netz"), null, { timeout: 10000 });
  } catch { found.push(`Ablehnung fehlt: ${await page.textContent("#shared-time")}`); }
  await page.close();
}

async function main() {
  const found = [];
  const lines = [];
  const server = fakePeer();
  const browser = await chromium.launch();
  try {
    for (const base of [A, B]) await api(base, "/api/setup", { action: "done" });

    // Leerzustand auf B (noch nichts eingetragen).
    {
      const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
      const page = await ctx.newPage();
      await page.goto(`${B}/#/system/instanzen`, { waitUntil: "load" });
      await page.waitForSelector(".peer-empty", { timeout: 15000 });
      const link = await page.$eval(".peer-empty a", (a) => ({ href: a.getAttribute("href"), text: a.textContent }));
      if (link.href !== "#/system/einstellungen?s=api&scope=summary" || !link.text.includes("Schlüssel für meine Server")) found.push(`Leerzustand: Link ${JSON.stringify(link)}`);
      if (await page.$("#all-servers, #shared-time")) found.push("Leerzustand: Karte ohne Eintrag");
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/instanzen_leer_390.png`, fullPage: true });
      await pageChecks(page, found, "leer 390");
      // Dem Link folgen: Im Schlüssel-Dialog steht „summary“ schon ausgewählt, samt Erklärung.
      await page.click(".peer-empty a");
      await page.waitForSelector('select[aria-label="Recht"]', { timeout: 15000 });
      const picked = await page.$eval('select[aria-label="Recht"]', (s) => ({ value: s.value,
        note: !document.getElementById("apikey-scope-note")?.hidden }));
      if (picked.value !== "summary" || !picked.note) found.push(`Link → Schlüssel-Dialog: ${JSON.stringify(picked)}`);
      if (SHOTS) {
        const box = await page.$eval('select[aria-label="Recht"]', (s) => s.closest(".card") ? true : false);
        const cardEl = box ? await page.$('select[aria-label="Recht"] >> xpath=ancestor::section[contains(@class,"card")][1]') : null;
        if (cardEl) await cardEl.screenshot({ path: `${SHOTS}/instanzen_leer_schluessel_390.png` });
      }
      await ctx.close();
    }

    // Gesperrte Ziele: Klartextfehler, nichts gespeichert.
    for (const url of ["http://169.254.169.254", "http://[fe80::1]:8080"]) {
      const res = await api(A, "/api/peers", { name: "Metadaten", url, key: DUMMY_KEY });
      if (res.status !== 422 || !String(res.data && res.data.error).includes("gesperrt")) found.push(`${url}: ${res.status} ${JSON.stringify(res.data)}`);
      else lines.push(`${url} abgelehnt: ${res.data.error}`);
    }

    // Schlüssel mit Recht summary auf beiden Seiten, gegenseitig eintragen.
    const keyA = (await api(A, "/api/apikeys", { name: "Instanz B", scope: "summary" })).data.token;
    const keyB = (await api(B, "/api/apikeys", { name: "Instanz A", scope: "summary" })).data.token;
    const started = Date.now();
    for (const [base, name, url, key] of [[A, "Keller (B)", B, keyB], [B, "Büro (A)", A, keyA]]) {
      const res = await api(base, "/api/peers", { name, url, key });
      if (res.status !== 200) found.push(`${name} eintragen: ${res.status} ${JSON.stringify(res.data)}`);
    }
    if (process.env.TOUR_MOTION_ONLY === "1") {
      await motionAndWall(browser, keyB, found, lines);
      console.log(JSON.stringify({ problems: found, lines }, null, 1));
      process.exitCode = found.length ? 1 : 0;
      return;
    }
    const compare = () => compareTour(browser, { a: A, b: B, api, pageChecks, shots: SHOTS }, found, lines);
    if (process.env.TOUR_COMPARE_ONLY === "1") {
      await compare();
      console.log(JSON.stringify({ problems: found, lines }, null, 1));
      process.exitCode = found.length ? 1 : 0;
      return;
    }
    const fake = `http://127.0.0.1:${FAKE_PORT}`;
    for (const [name, path] of [["Riesig", "gross"], ["HTML-Titel", "html"], ["Falsches Schema", "schema"]]) {
      const res = await api(A, "/api/peers", { name, url: `${fake}/${path}`, key: DUMMY_KEY });
      if (res.status !== 200) found.push(`${name} eintragen: ${res.status} ${JSON.stringify(res.data)}`);
    }

    for (const width of [1440, 390]) {
      const ctx = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 900 } });
      const page = await ctx.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
      await page.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) => {
        window.__csp = (window.__csp || []).concat(`${e.violatedDirective} ${e.blockedURI}`);
      }));
      await page.goto(`${A}/#/system/instanzen`, { waitUntil: "load" });
      // Kachel von B mit Urteil (kein „wird abgefragt“) – höchstens 60 s nach dem Eintragen.
      const left = Math.max(5000, 60000 - (Date.now() - started));
      try {
        await page.waitForFunction(() => {
          const tiles = [...document.querySelectorAll(".peer-tile")];
          const b = tiles.find((n) => n.querySelector(".peer-name")?.textContent === "Keller (B)");
          return b && ["good", "warn", "crit"].includes(b.dataset.tone) && tiles.every((n) => n.dataset.tone !== "muted");
        }, null, { timeout: left, polling: 500 });
      } catch { found.push(`${width}: Kacheln nicht binnen 60 s mit Urteil`); }
      lines.push(`${width}: Kacheln nach ${Math.round((Date.now() - started) / 1000)} s`);
      const tiles = await page.$$eval(".peer-tile", (nodes) => nodes.map((n) => ({
        name: n.querySelector(".peer-name")?.textContent, tone: n.dataset.tone, text: n.textContent,
        title: n.querySelector(".peer-title")?.textContent || null })));
      const by = Object.fromEntries(tiles.map((tile) => [tile.name, tile]));
      if (!by["Keller (B)"] || !/Zustand.*(in Ordnung|Warnung|Störung)/.test(by["Keller (B)"].text)) found.push(`${width}: Kachel B ohne Urteil`);
      for (const name of ["Riesig", "Falsches Schema"]) {
        if (!by[name] || !by[name].text.includes(INVALID) || !by[name].text.includes(INVALID_BADGE) || by[name].tone !== "crit") found.push(`${width}: ${name} ohne „${INVALID}“`);
        if (by[name] && /Urteil/.test(by[name].text)) found.push(`${width}: ${name} zeigt Werte neben dem Fehler`);
      }
      if (!by["HTML-Titel"] || by["HTML-Titel"].title !== EVIL_TITLE) found.push(`${width}: HTML-Titel nicht als Text: ${JSON.stringify(by["HTML-Titel"])}`);
      await pageChecks(page, found, String(width));
      const csp = await page.evaluate(() => window.__csp || []);
      if (csp.length) found.push(`${width}: CSP ${csp.join(", ")}`);
      if (errors.length) found.push(`${width}: Fehler ${errors.join(" | ")}`);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/instanzen_${width}.png`, fullPage: true });
      // Gegenseitig: B sieht A.
      if (width === 1440) {
        const other = await ctx.newPage();
        await other.goto(`${B}/#/system/instanzen`, { waitUntil: "load" });
        try {
          await other.waitForFunction(() => [...document.querySelectorAll(".peer-tile")]
            .some((n) => ["good", "warn", "crit"].includes(n.dataset.tone)), null, { timeout: 30000, polling: 500 });
        } catch { found.push("B zeigt A nicht mit Urteil"); }
        if (SHOTS) await other.screenshot({ path: `${SHOTS}/instanzen_b_${width}.png`, fullPage: true });
      }
      await ctx.close();
    }

    // Gegenmessung: zweite Messung abwarten (Takt 60 s) – Sparkline, Badge „über Toleranz“, ein Ereignis.
    for (const width of [1440, 390]) {
      const ctx = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 900 } });
      const page = await ctx.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
      await page.goto(`${A}/#/system/instanzen`, { waitUntil: "load" });
      const left = Math.max(10000, 150000 - (Date.now() - started));
      try {
        await page.waitForFunction(() => {
          const b = [...document.querySelectorAll(".peer-tile")].find((n) => n.querySelector(".peer-name")?.textContent === "Keller (B)");
          return b && b.querySelector(".peer-offset[data-over='1']") && b.querySelector(".peer-spark svg path[stroke]")
            && b.querySelector(".peer-spark .spark-band");
        }, null, { timeout: left, polling: 1000 });
      } catch { found.push(`${width}: Gegenmessung ohne Verlauf/„über Toleranz“`); }
      const info = await page.evaluate(() => {
        const b = [...document.querySelectorAll(".peer-tile")].find((n) => n.querySelector(".peer-name")?.textContent === "Keller (B)");
        return b ? { offset: b.querySelector(".peer-offset")?.textContent || "", alias: b.querySelector(".peer-alias")?.textContent || "" } : null;
      });
      if (!info || !/\+\s?[45][,.]\d+\s?ms/.test(info.offset) || !info.offset.includes("über der Toleranz")) found.push(`${width}: Abweichung zu mir: ${JSON.stringify(info)}`);
      if (!info || !/^p\d+$/.test(info.alias)) found.push(`${width}: Pseudonym fehlt: ${JSON.stringify(info)}`);
      lines.push(`${width}: Gegenmessung ${JSON.stringify(info)} nach ${Math.round((Date.now() - started) / 1000)} s`);
      await pageChecks(page, found, `Gegenmessung ${width}`);
      if (errors.length) found.push(`Gegenmessung ${width}: Fehler ${errors.join(" | ")}`);
      if (SHOTS) {
        await page.screenshot({ path: `${SHOTS}/instanzen_gegenmessung_${width}.png`, fullPage: true });
        const tile = await page.$(".peer-tile[data-peer] .peer-offset[data-over='1']");
        if (tile) await tile.screenshot({ path: `${SHOTS}/instanzen_gegenmessung_kachel_${width}.png` });
      }
      await ctx.close();
    }
    {
      const evs = ((await api(A, "/api/events?kinds=peer&limit=50")).data || {}).events || [];
      const offsetEvents = evs.filter((e) => /Abweichung über Toleranz/.test(e.title));
      if (offsetEvents.length !== 1) found.push(`Ereignisse „Abweichung über Toleranz“ auf A: ${JSON.stringify(evs.map((e) => e.title))}`);
      for (const e of evs) if (/Keller|127\.0\.0\.1/.test(JSON.stringify(e))) found.push(`Ereignis nennt Name/Adresse: ${e.title}`);
      lines.push(`Ereignisse auf A: ${JSON.stringify(evs.map((e) => e.title))}`);
      const metrics = await (await fetch(`${A}/metrics`)).text();
      const fed = metrics.split("\n").filter((l) => l.includes("federation") && !l.startsWith("#"));
      if (!fed.some((l) => /^ntpgui_federation_peer_up\{peer="p\d+"\} 1$/.test(l))) found.push(`/metrics ohne peer_up: ${fed.join(" | ")}`);
      for (const l of fed) if (!/^ntpgui_federation_peer_(up|offset_seconds)\{peer="p\d+"\} /.test(l)) found.push(`/metrics-Zeile mit mehr als Pseudonym: ${l}`);
      lines.push(`/metrics: ${fed.join(" | ")}`);
    }

    await realServers(browser, found, lines);
    await sharedTimeTour(browser, found, lines);
    await motionAndWall(browser, keyB, found, lines);
    await compare();

    // Weder die API noch die Seite nennen einen Schlüssel.
    const listed = JSON.stringify((await api(A, "/api/peers")).data);
    if (listed.includes(keyB) || listed.includes(DUMMY_KEY)) found.push("/api/peers enthält einen Schlüssel");
    const settingsText = JSON.stringify((await api(A, "/api/settings")).data);
    if (settingsText.includes(keyB)) found.push("/api/settings enthält den Schlüssel");
  } finally {
    await browser.close();
    server.close();
  }
  console.log(JSON.stringify({ problems: found, lines }, null, 1));
  process.exit(found.length ? 1 : 0);
}

main().catch((error) => { console.error(error); process.exit(2); });
