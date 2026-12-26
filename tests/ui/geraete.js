// Rundgang „Gerät verwalten“ – gestartet von geraete.sh mit einem echten Testserver (OUTBOUND_TARGETS=loopback, erfundenes
// chronyc) und einem Test-NTP-Server (+3 ms, Referenz-ID 192.168.1.10).
//
// Teil 1, Oberfläche mit den Beispielantworten aus devices_beispiel.json (Liste, Einzelansicht und Speichern kommen aus page.route):
//  * Dialog und Detailseite bei 390, 820 und 1440 px, hell und dunkel: keine Überbreite, keine hellen Flächen im Dunkeln,
//    Tippflächen im Dialog mindestens 40 px, kein Konsolenfehler,
//  * Speichern sendet nur das geänderte Feld; gesperrte Adresse: Grund am Feld, die Eingaben bleiben,
//  * die Zeilen für chrony bleiben offen, wenn sich die Seite aktualisiert,
//  * Rückfrage bei Ungespeichertem, Verbinden mit Vorschau, Trennen, Entfernen, Vorschlag, veralteter Stand,
//  * neues Gerät, Einstellungen der Liste, Entfernen mehrerer; schreibgeschützt alles lesbar,
//  * Tastatur: Der Fokus bleibt im Dialog und kehrt auf den Knopf zurück.
// Teil 2, echter Server:
//  * gesperrte Ziele (169.254.169.254, öffentliche Adresse) werden mit Grund abgelehnt, auch im Dialog,
//  * NTP-Server, Linux mit chrony und ein unerreichbares Gerät (127.0.0.2, nichts lauscht): Zustand, Abweichung, „folgt ntp-gui“,
//    Zeilen mit bindcmdaddress/cmdallow; zwei Prüfungen auf einer Adresse haben je eine eigene Seite,
//  * nach der zweiten Prüfung (64 s) genau ein Ereignis „nicht erreichbar“ (Art device) nur mit Kürzel,
//  * /metrics nennt nur Kürzel, keine Namen; nach dem Ausschalten keine alten Werte.
// Aufruf: node tests/ui/geraete.js <Basis>. TOUR_PART=1 oder 2 läuft nur einen Teil.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const { MODES, openContext, darkFindings } = require("./dunkel");

const BASE = process.argv[2];
const SHOTS = process.env.TOUR_SHOTS || "";
const PART = process.env.TOUR_PART || "";
const WAIT_EVENT = process.env.TOUR_EVENT_WAIT !== "0";
const NAMES = ["Router Flur", "Pi Werkstatt", "Kamera-NVR"];
const WIDTHS = [...MODES, { width: 820, height: 1180, theme: "light" }, { width: 820, height: 1180, theme: "dark" }];
const DIALOG = "dialog.device-dialog[open]";

async function api(url, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" }, body: JSON.stringify(body) };
  const response = await fetch(`${BASE}${url}`, options);
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  return { status: response.status, data };
}

const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

async function waitFor(fn, seconds) {
  const end = Date.now() + seconds * 1000;
  for (;;) {
    const value = await fn();
    if (value || Date.now() > end) return value;
    await new Promise((r) => setTimeout(r, 1000));
  }
}

// --- Teil 1 ------------------------------------------------------------------------------------------------
/** Beispielantworten mit Zeiten, die zur Uhr dieses Rechners passen. */
function example() {
  const raw = JSON.parse(fs.readFileSync(path.join(__dirname, "devices_beispiel.json"), "utf8"));
  const delta = Math.round(Date.now() / 1000 - raw.devices.now);
  const move = (value) => (Array.isArray(value) ? value.map(move)
    : value && typeof value === "object" ? Object.fromEntries(Object.entries(value).map(([k, v]) => [k, move(v)]))
      : typeof value === "number" && value > 1.7e9 ? value + delta : value);
  const data = move(raw);
  // Geräte ohne eigene Einzelansicht in der Datei: aus der Zeile und einer leeren Vorlage.
  for (const device of data.devices.devices) {
    if (data.details[device.id]) continue;
    const plain = data.details[device.id.startsWith("own:") ? "own:3b4c5d6e7f" : "ip:192.0.2.44"];
    data.details[device.id] = { ...plain, address: device.main, name: device.name_from === "device" ? device.name : "", device, former: null,
      address_list: [], check_detail: device.check ? { ...plain.check_detail, ...device.check, kind_label: "NTP-Server", snippet: null, snippet_shell: null,
        status: { ...device.check, stratum: null, refid: null }, history: [] } : null };
  }
  return data;
}

/** Antworten statt des Servers. posts: jede geschriebene Anfrage; fail(body): Fehlerantwort erzwingen. */
async function mock(page, data, { readonly = false } = {}) {
  const state = { posts: [], fail: null };
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  const same = (device, id) => device.id === id || (id.startsWith("own:") && device.check?.id === id.slice(4));
  const row = (id) => data.devices.devices.find((device) => same(device, id));
  if (readonly) {
    await page.route("**/api/status", async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      body.ui = { ...body.ui, readonly: true };
      await json(route, body);
    });
  }
  await page.route("**/api/clients/detail?*", (route) => {
    const query = new URL(route.request().url()).searchParams;
    const id = query.get("id");
    const found = Object.values(data.details).find((detail) => (id ? same(detail.device, id) : detail.address === query.get("ip")));
    return found ? json(route, found) : json(route, { error: "Dieses Gerät gibt es nicht (mehr)", code: "NOT_FOUND" }, 404);
  });
  await page.route("**/api/clients/devices", (route) => {
    if (route.request().method() === "GET") return json(route, data.devices);
    const body = route.request().postDataJSON();
    state.posts.push(body);
    const failure = state.fail?.(body);
    if (failure) return json(route, failure.body, failure.status);
    if (body.action === "remove") return json(route, { removed: body.items.length });
    if (body.action === "mute") return json(route, { updated: body.items.length });
    return json(route, { device: row(body.device || body.items[0]?.id || "") || data.devices.devices[0] });
  });
  await page.route("**/api/owndevices/config", (route) => { state.posts.push(route.request().postDataJSON()); return json(route, { ok: true }); });
  return state;
}

/** Eine Funktion des Dialogs direkt aufrufen, so wie die Liste es tut. */
async function call(page, name, ...args) {
  await page.evaluate(async ([fn, rest]) => {
    const module = await import("/static/js/pages/devicedialog.js");
    const list = await (await fetch("/api/clients/devices")).json();
    const ctx = { status: {}, readonly: false, uiState: {}, data: () => list, expire() {}, rerender() {} };
    const values = rest.map((value) => (value === "$devices" ? list.devices : value));
    window.lastCall = Promise.resolve(module[fn](ctx, ...values)).then((value) => { window.lastResult = value; });
  }, [name, args]);
  await page.waitForSelector(DIALOG);
  await page.waitForTimeout(250);
}

const key = (name) => `${DIALOG} [data-focus-key="device-${name}"]`;
const closed = (page) => page.waitForSelector(DIALOG, { state: "detached", timeout: 5000 });
const active = (page) => page.evaluate(() => document.activeElement?.dataset?.focusKey || document.activeElement?.tagName);

async function openPage(page, hash) {
  await page.goto("about:blank");   // sonst bliebe die vorige Seite stehen, bis die neue geladen ist
  await page.goto(`${BASE}/${hash}`, { waitUntil: "load" });
  await page.waitForSelector("[data-focus-key='device-manage']", { timeout: 20000 });
}
async function manage(page) {
  await page.click("[data-focus-key='device-manage']");
  await page.waitForSelector(key("name"));
}
const fold = (page, name) => page.click(key(`${name}-fold`));

/** Bedienbares im Dialog, das kleiner als 40 px ist, abgeschnitten wird oder nichts heißt. */
function dialogFindings(page) {
  return page.evaluate((sel) => {
    const dialog = document.querySelector(sel);
    const box = dialog.getBoundingClientRect();
    const out = [];
    const body = dialog.querySelector(".device-dialog-body");
    if (body.scrollWidth > body.clientWidth + 1) out.push(`Inhalt ${body.scrollWidth - body.clientWidth} px zu breit`);
    if (box.left < -1 || box.right > innerWidth + 1 || box.top < -1 || box.bottom > innerHeight + 1) out.push(`Dialog außerhalb: ${JSON.stringify(box)}`);
    for (const node of dialog.querySelectorAll("button, input, select, textarea, summary")) {
      const target = node.type === "checkbox" ? node.closest("label") : node;
      const r = target.getBoundingClientRect();
      if (!r.width) continue;
      const name = node.getAttribute("aria-label") || node.textContent.trim();
      if (!name) out.push(`${node.tagName} ohne Namen`);
      if (r.height < 39.5 && node.className !== "copy") out.push(`${name}: ${Math.round(r.height)} px hoch`);
      if (r.right > box.right + 1 || r.left < box.left - 1) out.push(`${name}: ragt hinaus`);
    }
    return out;
  }, DIALOG);
}

async function looks(browser, data, found, lines) {
  for (const mode of WIDTHS) {
    const tag = `${mode.width} ${mode.theme === "dark" ? "dunkel" : "hell"}`;
    const ctx = await openContext(browser, mode, { hasTouch: mode.width < 1000 });
    const page = await ctx.newPage();
    const errors = watch(page);
    await mock(page, data);
    const shot = (name, full = false) => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}_${mode.width}_${mode.theme}.png`, fullPage: full }) : null);
    const check = async (name) => { for (const text of await dialogFindings(page)) found.push(`${tag} ${name}: ${text}`); await darkFindings(page, mode, `${tag} ${name}`, found, DIALOG); await shot(name); };
    await openPage(page, "#/clients/192.0.2.20");
    await page.waitForTimeout(500);
    await darkFindings(page, mode, `${tag} Detailseite`, found);
    if (await overflow(page) > 1) found.push(`${tag} Detailseite: Überbreite ${await overflow(page)} px`);
    await shot("detail_nas", true);
    await manage(page);
    const first = await active(page);
    if (first !== (mode.width <= 640 ? "H2" : "device-name")) found.push(`${tag}: Fokus beim Öffnen auf ${first}`);
    await check("dialog");
    await fold(page, "limits");
    await fold(page, "check");
    await page.waitForTimeout(100);
    await check("dialog_offen");
    await page.evaluate((sel) => { const b = document.querySelector(sel); b.scrollTop = b.scrollHeight; }, `${DIALOG} .device-dialog-body`);
    await check("dialog_unten");
    await page.click(key("remove"));
    await check("dialog_entfernen");
    await page.click(key("remove-no"));
    await page.click(key("join"));
    await check("verbinden");
    await page.fill(key("join-search"), "Wetter");
    await page.click(`${DIALOG} .device-pick`);
    await page.waitForSelector(`${DIALOG} .device-after`);
    await check("verbinden_vorschau");
    await page.keyboard.press("Escape");
    await page.keyboard.press("Escape");
    await page.click(key("cancel"));
    await closed(page);
    for (const [name, hash] of [["detail_pruefung", "#/clients/geraet/own%3A3b4c5d6e7f"], ["detail_umgezogen", "#/clients/192.0.2.36"], ["detail_frueher", "#/clients/192.0.2.35"],
      ["detail_ohne_adresse", "#/clients/geraet/d%3A5c20e4d19f"], ["detail_vorschlag", "#/clients/192.0.2.44"]]) {
      await openPage(page, hash);
      await page.waitForTimeout(300);
      if (await overflow(page) > 1) found.push(`${tag} ${name}: Überbreite ${await overflow(page)} px`);
      await darkFindings(page, mode, `${tag} ${name}`, found);
      await shot(name, true);
    }
    await call(page, "openNewDevice");
    await check("neu");
    await page.keyboard.press("Escape");
    await call(page, "openListSettings", { focus: "server_ip" });
    if (await active(page) !== "device-server_ip") found.push(`${tag}: Einstellungen der Liste ohne Fokus auf der Adresse`);
    await check("einstellungen");
    await page.keyboard.press("Escape");
    await call(page, "confirmRemove", "$devices");
    await check("mehrere_entfernen");
    await page.keyboard.press("Escape");
    await page.waitForTimeout(100);
    if (await page.evaluate(() => window.lastResult) !== false) found.push(`${tag}: Abbrechen meldet nicht false`);
    if (errors.length) found.push(`${tag}: ${errors.join(" | ")}`);
    lines.push(`${tag} geprüft`);
    await ctx.close();
  }
}

function watch(page) {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  // Absichtlich abgelehnte Eingaben meldet der Browser selbst als Ladefehler – kein Befund.
  page.on("console", (m) => { if (m.type() === "error" && !/status of (404|409|422)/.test(m.text())) errors.push(m.text()); });
  return errors;
}

async function behaviour(browser, data, found, lines) {
  const ctx = await openContext(browser, { width: 1440, height: 900, theme: "light" });
  const page = await ctx.newPage();
  const errors = watch(page);
  const server = await mock(page, data);
  const text = () => page.textContent(DIALOG);
  const last = () => JSON.stringify(server.posts[server.posts.length - 1]);
  const expect = (name, got, want) => { if (got !== want) found.push(`${name}: ${got} statt ${want}`); };
  const nas = '"items":[{"id":"d:3f9a1c07be","rev":0}]';
  await openPage(page, "#/clients/192.0.2.20");

  // Nur das geänderte Feld geht an den Server; der Fokus kehrt auf den Knopf zurück.
  await page.focus("[data-focus-key='device-manage']");
  await page.keyboard.press("Enter");
  await page.waitForSelector(key("name"));
  expect("Speichern ohne Änderung", await page.isVisible(key("save")), false);
  expect("Fuß ohne Änderung", await page.textContent(key("cancel")), "Schließen");
  const pale = await page.evaluate((sel) => { const n = document.querySelector(sel); const s = getComputedStyle(n, "::placeholder");
    const probe = document.body.appendChild(document.createElement("i")); probe.className = "muted"; const muted = getComputedStyle(probe).color; probe.remove();
    return s.color === muted && s.opacity === "1"; }, key("name"));
  expect("Platzhalter so kräftig wie Nebentext", pale, true);
  await page.fill(key("name"), "NAS Dachboden");
  expect("Fuß mit Änderung", await page.textContent(key("cancel")), "Abbrechen");
  await page.keyboard.press("Enter");
  await closed(page);
  expect("Name", last(), `{"action":"update",${nas},"name":"NAS Dachboden"}`);
  await page.waitForTimeout(300);
  expect("Fokus nach dem Speichern", await active(page), "device-manage");
  await manage(page);
  await page.click(`${DIALOG} .switch >> nth=0`);
  if (!(await text()).includes("Stumm: Es steht nur im Protokoll")) found.push("Stumm ohne Erklärung");
  await page.click(key("save"));
  await closed(page);
  expect("Stumm", last(), `{"action":"update",${nas},"mute":true}`);
  await manage(page);
  if (!/Eigene Grenzennach 6 h Stille, ab 500 ms/.test(await text()) || !/Prüfung anpassenalle 64 s, Meldung ab 10 ms/.test(await text())) found.push(`Zusammenfassungen: ${(await text()).slice(0, 400)}`);
  await fold(page, "limits");
  await page.fill(key("silent_h"), "2,5");
  await page.fill(key("offset_ms"), "");
  expect("Leere Abweichung", await page.getAttribute(key("offset_ms"), "placeholder"), "allgemeine Grenze");
  await page.click(key("save"));
  await closed(page);
  expect("Grenzen", last(), `{"action":"update",${nas},"rule":{"silent_h":2.5,"offset_ms":null}}`);

  // Gesperrte Adresse: Grund am Feld, die Eingaben bleiben; danach geht es ohne Neubeginn weiter.
  await manage(page);
  await page.fill(key("note"), "Neue Notiz");
  await fold(page, "check");
  await page.fill(key("address"), "169.254.169.254");
  server.fail = (body) => (body.check?.address === "169.254.169.254" ? { status: 422, body: { error: "Adresse: gesperrt (Link-Local)", code: "NETGUARD_BLOCKED", field: "check.address" } } : null);
  await page.click(key("save"));
  await page.waitForSelector(`${DIALOG} .device-field.has-error`);
  if (!(await page.textContent(`${DIALOG} .has-error .field-error`)).includes("gesperrt")) found.push("Grund der Ablehnung fehlt am Feld");
  expect("Fokus nach der Ablehnung", await active(page), "device-address");
  expect("Notiz bleibt", await page.inputValue(key("note")), "Neue Notiz");
  expect("Adresse bleibt", await page.inputValue(key("address")), "169.254.169.254");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/dialog_abgelehnt.png` });
  await page.fill(key("address"), "192.0.2.25");
  await page.click(key("save"));
  await closed(page);
  expect("Prüfadresse", last(), `{"action":"update",${nas},"note":"Neue Notiz","check":{"address":"192.0.2.25"}}`);
  server.fail = null;

  // Ungespeichertes: Esc fragt, „Weiter bearbeiten“ behält, „Verwerfen“ schließt ohne Anfrage.
  await manage(page);
  await page.fill(key("name"), "Anders");
  const before = server.posts.length;
  await page.keyboard.press("Escape");
  if (!(await text()).includes("Änderungen verwerfen?")) found.push("Esc fragt nicht nach");
  expect("Fokus der Rückfrage", await active(page), "device-ask-no");
  await page.keyboard.press("Enter");
  expect("Eingabe nach „Weiter bearbeiten“", await page.inputValue(key("name")), "Anders");
  await page.mouse.click(5, 5);
  await page.click(key("ask-yes"));
  await closed(page);
  expect("Verwerfen sendet nichts", server.posts.length, before);

  // Tab läuft im Dialog im Kreis, die Seite darunter zeichnet weiter. Der Dialog selbst rollt nie, nur sein Inneres.
  await manage(page);
  await fold(page, "limits");
  await fold(page, "check");
  for (let i = 0; i < 40; i += 1) {
    await page.keyboard.press(i < 30 ? "Tab" : "Shift+Tab");
    const off = await page.$eval(DIALOG, (d) => d.scrollTop);
    if (off) { found.push(`Dialog rutscht um ${off} px nach ${i + 1} × Tab`); break; }
    if (!await page.evaluate((sel) => document.activeElement.closest(sel) !== null, DIALOG)) { found.push(`Fokus verlässt den Dialog nach ${i + 1} × Tab`); break; }
  }
  await page.fill(key("name"), "Tippe wei");
  await page.waitForTimeout(6500);
  expect("Fokus nach einer Aktualisierung", await active(page), "device-name");
  expect("Text nach einer Aktualisierung", await page.inputValue(key("name")), "Tippe wei");
  await page.keyboard.press("Escape");
  await page.click(key("ask-yes"));
  await closed(page);

  // Prüfung ausschalten: sagt vorher, was gelöscht wird.
  await manage(page);
  await page.click(`${DIALOG} .switch >> nth=1`);
  if (!(await text()).includes("Kürzel d3 und Prüfverlauf gelöscht")) found.push("Ausschalten der Prüfung ohne Warnung");
  await page.click(key("save"));
  await closed(page);
  expect("Prüfung aus", last(), `{"action":"update",${nas},"check":null}`);

  // Trennen und Verbinden. Die geprüfte Adresse steht nur einmal da; beim Verbinden kommen Einträge ohne Namen zuerst.
  await manage(page);
  expect("Zeile der geprüften Adresse", (await page.$$eval(`${DIALOG} .device-addresses li`, (list) => list.map((n) => n.textContent)))
    .filter((line) => line.startsWith("192.0.2.20")).join("|"), "192.0.2.20wird geprüftTrennenPrüfung trennen");
  await page.click(`${DIALOG} [data-focus-key="device-split-2001:db8::20"]`);
  if (!(await text()).includes("Die Adresse steht danach ohne Namen in der Liste.")) found.push("Trennen ohne Hinweis");
  await page.click(key("ask-yes"));
  await page.waitForSelector(`${DIALOG} .device-message`);
  expect("Trennen", last(), `{"action":"split",${nas},"address":"2001:db8::20"}`);
  await page.click(key("join"));
  expect("Erster Vorschlag ohne Namen", /^[\d.]+/.test(await page.textContent(`${DIALOG} .device-pick`)), true);
  await page.fill(key("join-search"), "d1");
  await page.click(`${DIALOG} .device-pick`);
  await page.waitForSelector(`${DIALOG} .device-after`);
  if (!(await text()).includes("Beide werden geprüft") || await page.$(key("join-do"))) found.push("Zwei Prüfungen lassen sich verbinden");
  await page.click(key("join-back"));
  await page.fill(key("join-search"), "Tablet");
  await page.click(`${DIALOG} .device-pick`);
  await page.waitForSelector(`${DIALOG} .device-after`);
  if (!(await text()).includes("Name: Tablet")) found.push("Vorschau nennt nicht, was verloren geht");
  if (/wie üblich/.test(await text())) found.push("Vorschau nennt den Normalfall bei Nachrichten");
  await page.click(key("join-do"));
  await page.waitForSelector(`${DIALOG} .device-message`);
  expect("Verbinden", last(), '{"action":"join","items":[{"id":"d:3f9a1c07be","rev":0},{"id":"d:77aa00bb11","rev":0}],"confirm":true}');
  await page.click(key("cancel"));
  await closed(page);

  // Umgezogen: Prüfadresse auf Knopfdruck umstellen, neue Adressen wieder übernehmen.
  await openPage(page, "#/clients/192.0.2.36");
  await page.click("#device-check button:has-text('Umstellen')");
  await page.waitForSelector(key("address-use"));
  await page.click(key("address-use"));
  await page.click(key("save"));
  await closed(page);
  expect("Umstellen", last(), '{"action":"update","items":[{"id":"d:a4b5c6d7e8","rev":0}],"check":{"address":"192.0.2.36"}}');
  await openPage(page, "#/clients/192.0.2.60");
  if (!(await page.textContent(".client-head")).includes("Alarm offen")) found.push("Hinweis „Alarm offen“ fehlt");
  await manage(page);
  await page.click(key("auto"));
  await page.click(key("save"));
  await closed(page);
  expect("Adressen wieder übernehmen", last(), '{"action":"update","items":[{"id":"d:b7c8d9eaf0","rev":0}],"auto":true}');

  // Vorschlag auf der Seite; Adresse ohne Namen schickt ihren Stand (rev) mit; veralteter Stand lädt neu und behält den Text.
  await openPage(page, "#/clients/192.0.2.44");
  const rev = data.details["ip:192.0.2.44"].device.rev;
  if (!(await page.textContent(".device-suggestion")).includes("Ist das Tablet?")) found.push("Vorschlag fehlt auf der Seite");
  await page.click("[data-focus-key='device-suggest-no']");
  await page.waitForTimeout(300);
  expect("Vorschlag abgelehnt", last(), `{"action":"reject","items":[{"id":"ip:192.0.2.44","rev":${rev}}],"device":"d:77aa00bb11"}`);
  server.fail = () => ({ status: 409, body: { error: "Hier fragt inzwischen ein anderes Gerät.", code: "DEVICE_CHANGED" } });
  await manage(page);
  await page.fill(key("name"), "Neues Tablet");
  await page.click(key("save"));
  await page.waitForSelector(`${DIALOG} .device-message`);
  server.fail = null;
  await page.click(`${DIALOG} .device-message button`);
  await page.waitForTimeout(300);
  expect("Text nach „Neu laden“", await page.inputValue(key("name")), "Neues Tablet");
  await page.click(key("save"));
  await closed(page);
  expect("Neuer Name", last(), `{"action":"update","items":[{"id":"ip:192.0.2.44","rev":${rev}}],"name":"Neues Tablet"}`);

  // Seite gewechselt: Ohne Ungespeichertes geht der Dialog mit, auch mitten im Verbinden oder vor dem Entfernen.
  for (const part of ["join", "remove"]) {
    await openPage(page, "#/clients/192.0.2.20");
    await manage(page);
    await page.click(key(part));
    await page.evaluate(() => { location.hash = "#/clients/192.0.2.21"; });
    await closed(page).catch(() => found.push(`Seitenwechsel: Dialog bleibt offen (${part})`));
  }
  await openPage(page, "#/clients/192.0.2.20");
  await manage(page);
  await page.fill(key("name"), "Noch nicht fertig");
  await page.evaluate(() => { location.hash = "#/clients/192.0.2.21"; });
  await page.waitForTimeout(300);
  if (!(await page.$(DIALOG)) || !(await text()).includes("Änderungen verwerfen?")) found.push("Seitenwechsel verwirft Ungespeichertes");
  else { await page.click(key("ask-yes")); await closed(page); }

  // Verbinden, und beim anderen Gerät fragt inzwischen jemand anderes: „Neu laden“ holt auch dessen Stand.
  const other = data.details["ip:192.0.2.44"].device;
  const oldRev = other.rev;
  server.fail = (body) => (body.action === "join" && body.items[1].rev !== oldRev + 5 ? { status: 409, body: { error: "Hier fragt inzwischen ein anderes Gerät.", code: "DEVICE_CHANGED" } } : null);
  await openPage(page, "#/clients/192.0.2.20");
  await manage(page);
  await page.click(key("join"));
  await page.fill(key("join-search"), "192.0.2.44");
  await page.click(`${DIALOG} .device-pick`);
  await page.click(key("join-do"));
  await page.waitForSelector(`${DIALOG} .device-message button`);
  other.rev = oldRev + 5;
  await page.click(`${DIALOG} .device-message button`);
  await page.waitForTimeout(300);
  await page.click(key("join-do"));
  await page.waitForTimeout(300);
  if (!(await text()).includes("Verbunden")) found.push("Verbinden nach „Neu laden“ wieder abgelehnt");
  other.rev = oldRev;
  server.fail = null;

  // Verknüpfte Prüfung, Seite noch unter der alten Kennung offen: nach dem Speichern der neue Stand, nach dem Entfernen die Liste.
  await openPage(page, "#/clients/geraet/own%3A0a1b2c3d4e");
  await manage(page);
  await page.fill(key("name"), "NAS Speicher");
  data.details["d:3f9a1c07be"].name = "NAS Speicher";
  await page.click(key("save"));
  await closed(page);
  await page.waitForTimeout(700);
  expect("Seite unter der alten Kennung", await page.textContent(".client-title"), "NAS Speicher");
  data.details["d:3f9a1c07be"].name = "NAS Keller";
  await manage(page);
  await page.click(key("remove"));
  await page.click(key("remove-yes"));
  await closed(page);
  await page.waitForTimeout(300);
  expect("Seite nach dem Entfernen unter der alten Kennung", await page.evaluate(() => location.hash), "#/clients");

  // Erwartete Software speichert nur diese Angabe.
  await openPage(page, "#/clients/192.0.2.20");
  await page.selectOption("[data-focus-key='device-expect']", "chrony");
  await page.click("[data-focus-key='device-expect-save']");
  await page.waitForTimeout(300);
  expect("Erwartete Software", last(), `{"action":"update",${nas},"rule":{"expect":"chrony"}}`);

  // Nur geprüft, mit chrony: Die Zeilen zum Kopieren bleiben offen, während die Seite sich aktualisiert.
  await openPage(page, "#/clients/geraet/own%3A3b4c5d6e7f");
  await page.click("#device-check .device-snippet summary");
  await page.waitForTimeout(6500);
  expect("Anleitung auf der Seite offen", await page.$eval("#device-check .device-snippet", (d) => d.open), true);
  await manage(page);
  if (await page.$(key("note")) || await page.$(key("limits-fold"))) found.push("Nur geprüftes Gerät mit Notiz oder Grenzen");
  if (/Gerade keine|ausschalten\?/.test(await text()) || await page.$(key("check-stop"))) found.push("Nur geprüftes Gerät mit Adressteil oder zweitem Entfernen");
  await fold(page, "check");
  await fold(page, "snippet");
  await page.waitForTimeout(6500);
  const snippet = await page.textContent(`${DIALOG} .device-snippet`);
  expect("Anleitung im Dialog offen", await page.$eval(`${DIALOG} .device-snippet`, (d) => d.open), true);
  if (!snippet.includes("cmdallow 192.0.2.2") || !snippet.includes("systemctl restart chrony")) found.push(`Anleitung: ${snippet.slice(0, 200)}`);
  await page.click(`${DIALOG} .device-snippet .copy >> nth=0`);
  await page.waitForTimeout(100);
  if (!/Kopiert|Markiert/.test(await page.textContent(`${DIALOG} .device-snippet .copy >> nth=0`))) found.push("Kopieren ohne Rückmeldung");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/dialog_chrony.png` });
  // Entfernen führt zurück zur Liste.
  await page.click(key("remove"));
  expect("Fokus vor dem Entfernen", await active(page), "device-remove-no");
  await page.click(key("remove-yes"));
  await closed(page);
  expect("Entfernen", last(), '{"action":"remove","items":[{"id":"own:3b4c5d6e7f","rev":0}]}');
  await page.waitForTimeout(300);
  expect("Seite nach dem Entfernen", await page.evaluate(() => location.hash), "#/clients");

  // Neues Gerät, Hauptschalter aus: Es steht dabei, was das Speichern bewirkt.
  data.devices.checks = { ...data.devices.checks, enabled: false, server_ip: "" };
  await call(page, "openNewDevice");
  await page.keyboard.press("Escape");
  await closed(page).catch(() => found.push("Neues Gerät ohne Eingabe: Esc fragt nach"));
  await call(page, "openNewDevice");
  await page.fill(key("name"), "R");
  await page.keyboard.press("Escape");
  if (!(await page.$(key("ask-no")))) found.push("Neues Gerät mit Eingabe: Esc fragt nicht nach");
  else await page.click(key("ask-no"));
  await page.fill(key("name"), "");
  if (!(await text()).includes("Speichern schaltet sie ein. Dann werden auch 6 andere Geräte wieder geprüft.")) found.push(`Hauptschalter: ${(await text()).slice(0, 500)}`);
  await page.click(key("save"));
  if (!(await text()).includes("Gib dem Gerät einen Namen.")) found.push("Leerer Name ohne Hinweis");
  await page.fill(key("name"), "Router Flur");
  await page.fill(key("address"), "nas.lan");
  await page.keyboard.press("Enter");
  await closed(page);
  expect("Neues Gerät", last(), '{"action":"update","items":[],"name":"Router Flur","check":{"address":"nas.lan","kind":"ntp"},"checks_enabled":true}');
  await call(page, "openListSettings");
  await page.fill(key("server_ip"), "192.0.2.3");
  await page.keyboard.press("Enter");
  await closed(page);
  expect("Einstellungen der Liste", last(), '{"server_ip":"192.0.2.3"}');
  await call(page, "confirmRemove", "$devices");
  if (!/15 Geräte entfernen\?.*und 10 weitere.*davon waren in den letzten 7 Tagen da/s.test(await text())) found.push(`Rückfrage für mehrere: ${await text()}`);
  await page.click(`${DIALOG} .device-danger`);
  await closed(page);
  expect("Mehrere entfernt", await page.evaluate(async () => { await window.lastCall; return window.lastResult; }), true);
  if (errors.length) found.push(`Verhalten: ${errors.join(" | ")}`);
  await ctx.close();

  // Schreibgeschützt: alles lesbar, nichts änderbar.
  const locked = await openContext(browser, { width: 1440, height: 900, theme: "light" });
  const view = await locked.newPage();
  await mock(view, data, { readonly: true });
  await openPage(view, "#/clients/192.0.2.20");
  await manage(view);
  await fold(view, "limits");
  const state = await view.evaluate((sel) => { const d = document.querySelector(sel); return { free: [...d.querySelectorAll("input, select, textarea")].filter((n) => !n.disabled).length,
    text: d.textContent, name: d.querySelector("[data-focus-key='device-name']").value, buttons: [...d.querySelectorAll("button")].map((b) => b.textContent).join(",") }; }, DIALOG);
  if (state.free || !state.text.includes("Änderungen sind gesperrt.") || state.name !== "NAS Keller" || state.buttons !== "✕,Schließen") found.push(`Schreibgeschützt: ${JSON.stringify(state)}`);
  if (SHOTS) await view.screenshot({ path: `${SHOTS}/dialog_gesperrt.png` });
  for (const focus of ["remove", "join", "check_off"]) {
    await view.reload();
    await view.waitForSelector("[data-focus-key='device-manage']");
    await view.evaluate(async (what) => {
      const module = await import("/static/js/pages/devicedialog.js");
      module.openDevice({ status: {}, readonly: true, uiState: {}, data: () => undefined, expire() {}, rerender() {} }, "d:3f9a1c07be", { focus: what });
    }, focus);
    await view.waitForSelector(key("name")).catch(() => {});
    const foot = await view.textContent(`${DIALOG} .device-dialog-foot`);
    if (foot !== "Schließen" || !(await view.$(key("name"))) || !(await view.isChecked(key("check")))) found.push(`Schreibgeschützt mit Ziel ${focus}: ${foot}`);
  }
  await locked.close();

  // Browser ohne <dialog> (Safari 15.0 bis 15.3): Der Dialog geht trotzdem auf, speichert und schließt.
  const old = await openContext(browser, { width: 390, height: 844, theme: "light" });
  await old.addInitScript(() => { for (const name of ["showModal", "show", "close", "open"]) delete HTMLDialogElement.prototype[name]; });
  const plain = await old.newPage();
  const plainErrors = watch(plain);
  const plainServer = await mock(plain, data);
  await openPage(plain, "#/clients/192.0.2.20");
  await plain.click("[data-focus-key='device-manage']");
  if (await plain.waitForSelector(key("name"), { timeout: 5000 }).catch(() => null)) {
    for (const finding of await dialogFindings(plain)) found.push(`Ohne <dialog>: ${finding}`);
    if (SHOTS) await plain.screenshot({ path: `${SHOTS}/dialog_ohne_dialogelement.png` });
    await plain.fill(key("name"), "NAS Dachboden");
    await plain.mouse.click(5, 5);
    await plain.click(key("ask-no"));
    await plain.click(key("save"));
    await closed(plain);
    expect("Ohne <dialog>: Name", JSON.stringify(plainServer.posts), `[{"action":"update",${nas},"name":"NAS Dachboden"}]`);
    await plain.waitForTimeout(300);
    expect("Ohne <dialog>: Fokus danach", await active(plain), "device-manage");
    if (await plain.$(".device-cover")) found.push("Ohne <dialog>: Fläche bleibt liegen");
  } else found.push("Ohne <dialog>: Verwalten öffnet nichts");
  if (plainErrors.length) found.push(`Ohne <dialog>: ${plainErrors.join(" | ")}`);
  await old.close();
  lines.push("Speichern, Rückfragen, Verbinden, Trennen, Entfernen und Tastatur geprüft");
}

// --- Teil 2 ------------------------------------------------------------------------------------------------
async function real(browser, found, lines) {
  const pub = await api("/api/owndevices", { name: "x", address: "93.184.216.34" });
  if (pub.status !== 422) found.push(`öffentliche Adresse angenommen (${pub.status})`);
  const blocked = await api("/api/clients/devices", { action: "update", items: [], name: "Metadaten", check: { address: "169.254.169.254" } });
  if (blocked.status !== 422 || !String(blocked.data?.error).includes("gesperrt")) found.push(`gesperrtes Ziel: ${blocked.status} ${JSON.stringify(blocked.data)}`);

  // Einschalten, Adresse dieses Servers, drei Geräte; zwei davon auf derselben Adresse.
  await api("/api/owndevices/config", { enabled: true, server_ip: "192.168.1.10" });
  for (const [name, address, kind] of [[NAMES[0], "127.0.0.1", "ntp"], [NAMES[1], "127.0.0.1", "chrony"], [NAMES[2], "127.0.0.2", "ntp"]]) {
    const res = await api("/api/clients/devices", { action: "update", items: [], name, check: { address, kind } });
    if (res.status !== 200) found.push(`${name}: HTTP ${res.status} ${JSON.stringify(res.data)}`);
  }
  const ready = await waitFor(async () => {
    const data = (await api("/api/owndevices")).data || {};
    const states = (data.devices || []).map((d) => (d.status || {}).state);
    return states.length === 3 && states.every((s) => s === "ok" || s === "error") ? data : null;
  }, 40);
  if (!ready) { found.push("Geräte nach 40 s nicht alle geprüft"); return; }
  const [router, pi, cam] = ready.devices;
  if (router.status.state !== "ok" || router.status.follows !== true || Math.abs(router.status.offset_s - 0.003) > 0.002) found.push(`NTP-Gerät: ${JSON.stringify(router.status)}`);
  if (pi.status.state !== "ok" || pi.status.follows !== true || !String(pi.snippet).includes("cmdallow 192.168.1.10")) found.push(`chrony-Gerät: ${JSON.stringify(pi.status)}`);
  if (cam.status.state !== "error") found.push(`unerreichbares Gerät: ${JSON.stringify(cam.status)}`);
  lines.push(`Geräte geprüft: ${ready.devices.map((d) => `${d.alias} ${d.status.state}`).join(", ")}`);

  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await ctx.newPage();
  const errors = watch(page);
  const card = () => page.textContent("#device-check");
  for (const [dev, name, want] of [[router, NAMES[0], ["in Ordnung", "folgt ntp-gui", "d1"]], [pi, NAMES[1], ["in Ordnung", "folgt ntp-gui", "d2"]], [cam, NAMES[2], ["nicht erreichbar", "d3"]]]) {
    await openPage(page, `#/clients/geraet/own%3A${dev.id}`);
    const text = `${await page.textContent(".client-head")} ${await card()}`;
    for (const word of [name, ...want]) if (!text.includes(word)) found.push(`Seite von ${name}: „${word}“ fehlt`);
    if (await overflow(page) > 1) found.push(`Seite von ${name}: Überbreite`);
  }
  // Im Dialog abgelehnt, Eingaben bleiben, danach geht eine gültige Änderung nur mit diesem Feld durch.
  await openPage(page, `#/clients/geraet/own%3A${router.id}`);
  await manage(page);
  await fold(page, "check");
  await page.fill(key("address"), "169.254.169.254");
  await page.click(key("save"));
  await page.waitForSelector(`${DIALOG} .field-error`, { timeout: 10000 });
  if (!(await page.textContent(`${DIALOG} .field-error`)).includes("gesperrt")) found.push("Dialog: gesperrte Adresse ohne Grund");
  if (await page.inputValue(key("address")) !== "169.254.169.254") found.push("Dialog: Eingabe nach der Ablehnung weg");
  await page.fill(key("address"), "127.0.0.1");
  await page.fill(key("tolerance_ms"), "25");
  await page.click(key("save"));
  await closed(page);
  const after = (await api("/api/owndevices")).data.devices.find((d) => d.id === router.id);
  if (after.tolerance_ms !== 25 || after.name !== NAMES[0] || after.address !== "127.0.0.1") found.push(`nach dem Speichern: ${JSON.stringify(after)}`);
  // chrony.conf-Block nur mit Kommentaren und Direktiven; Neustart und Test stehen getrennt darunter.
  await openPage(page, `#/clients/geraet/own%3A${pi.id}`);
  await page.click("#device-check .device-snippet summary");
  const snippet = await page.textContent("#device-check .device-snippet pre");
  if (!snippet.includes("bindcmdaddress 127.0.0.1") || !snippet.includes("cmdallow 192.168.1.10")) found.push(`Zeilen: ${snippet}`);
  const bad = snippet.split("\n").filter((l) => l.trim() && !l.trim().startsWith("#") && !/^(bindcmdaddress|cmdallow) /.test(l.trim()));
  if (bad.length) found.push(`chrony.conf-Block mit fremden Zeilen: ${bad.join(" | ")}`);
  if (!(await page.textContent("#device-check .device-snippet-shell pre")).includes("systemctl restart chrony")) found.push("Befehle fürs Terminal fehlen");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/echt_chrony_390.png`, fullPage: true });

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

  // Ausschalten: keine alten Werte mehr – /metrics ohne Zeilen, die Karte sagt „Prüfung aus“.
  await api("/api/owndevices/config", { enabled: false });
  const left = (await (await fetch(`${BASE}/metrics`)).text()).split("\n").filter((l) => l.startsWith("ntpgui_own_device"));
  if (left.length) found.push(`/metrics nach dem Ausschalten: ${left.join(" | ")}`);
  await openPage(page, `#/clients/geraet/own%3A${router.id}`);
  const off = await card();
  if (!off.includes("Prüfung aus") || off.includes("folgt ntp-gui")) found.push("Karte nach dem Ausschalten nicht „Prüfung aus“");
  if (errors.length) found.push(`Konsole: ${errors.join(" | ")}`);
  await ctx.close();
}

async function main() {
  const found = [];
  const lines = [];
  const browser = await chromium.launch();
  try {
    await api("/api/setup", { action: "done" });
    if (PART !== "2") {
      await looks(browser, example(), found, lines);
      await behaviour(browser, example(), found, lines);
    }
    if (PART !== "1") await real(browser, found, lines);
  } finally {
    await browser.close();
  }
  for (const line of lines) console.log(line);
  if (found.length) {
    console.error(`Rundgang „Gerät verwalten“: ${found.length} Befund(e)`);
    for (const f of found) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log("Rundgang „Gerät verwalten“: ohne Befund");
}

main().catch((error) => { console.error(error); process.exit(2); });
