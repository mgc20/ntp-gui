// Rundgang „Umzug auf ein neues Gerät“ (1.22) – gestartet von umzug.sh mit einem alten und vier neuen, echten Dashboards.
//
// Je Modus (390 und 1280 px, hell und dunkel) der ganze Weg mit einer eigenen Datei:
//  * altes Gerät: Einstellungen → Sichern → Umziehen, fehlendes und falsches Passwort, herunterladen, noch einmal speichern, Code-Hinweis,
//  * neues Gerät: 390 px über den Willkommens-Assistenten, 1280 px über „Sichern“; falsche Datei, normale Sicherung, abgebrochenes
//    Hochladen, kurzes und falsches Passwort, abgelaufener Upload, Vorschau, fehlender und falscher Code, übernehmen,
//  * NTS-Stelle: gleich, erst beim zweiten Mal (Karte auf der Übersicht), ohne Zertifikat; einmal geht die Antwort beim Übernehmen verloren,
//  * Übersicht: „Umzug fertig“, „Erledigt“; danach gelten Login, API-Schlüssel, Titel und Kanäle des alten Geräts,
//  * nach jedem Schritt: Überschrift hat den Fokus (oder das Feld mit dem Fehler), keine Überbreite, keine rohen Schlüssel, Tippflächen
//    ≥ 24 px, genau ein hervorgehobener Knopf, im Dunkelmodus keine hellen Flächen; Passwort und Code nie in Adresse oder localStorage.
// Aufruf: node tests/ui/umzug.js <Port> <Ordner von umzug.sh>
const fs = require("fs");
const path = require("path");
const zlib = require("zlib");
const { chromium } = require("playwright");
const { openContext, darkFindings } = require("./dunkel");

const PORT = Number(process.argv[2]);
const TMP = process.argv[3];
const SHOTS = process.env.TOUR_SHOTS || "";
const LOGIN = { username: "anna", password: "rundgang-".repeat(2) };
const OLD = `http://192.0.2.10:${PORT}`;
const MODES = [
  { width: 390, height: 844, theme: "light", way: "assistent", nts: "again" },
  { width: 1280, height: 900, theme: "light", way: "sichern", nts: "code" },
  { width: 390, height: 844, theme: "dark", way: "assistent", nts: "without" },
  { width: 1280, height: 900, theme: "dark", way: "sichern", nts: "lost" },
];
const found = [];
const lines = [];

const STATE = () => {
  const out = { over: document.documentElement.scrollWidth - document.documentElement.clientWidth, small: [], unnamed: [], clipped: [], primary: [] };
  const box = document.querySelector("#main .umzug");
  out.focus = document.activeElement ? document.activeElement.id || document.activeElement.tagName : "";
  if (!box) return { ...out, missing: true };
  for (const node of box.querySelectorAll("button, a, input:not([type=file]), summary")) {
    const r = node.getBoundingClientRect();
    if (!r.width) continue;
    if (!node.classList.contains("info") && !node.closest("label") && r.height < 23.5) out.small.push(node.textContent || node.id);
    const name = node.getAttribute("aria-label") || node.textContent.trim() || document.querySelector(`label[for="${node.id}"]`)?.textContent || node.closest("label")?.textContent;
    if (!name) out.unnamed.push(node.outerHTML.slice(0, 80));
    if (node.classList.contains("primary")) out.primary.push(node.textContent);
  }
  const edge = box.getBoundingClientRect().right + 1;
  for (const node of box.querySelectorAll("*")) if (node.getBoundingClientRect().right > edge) out.clipped.push(node.className || node.tagName);
  out.raw = box.textContent.match(/umzug\.[\w.]+|\{\w+\}|undefined|NaN|\*\*/g) || [];
  return out;
};

class Walk {
  constructor(mode, page, tag) { Object.assign(this, { mode, page, tag, shot: 0 }); }
  bad(text) { found.push(`${this.mode.width} ${this.mode.theme} ${this.tag}: ${text}`); }
  async has(text, where = "#main .umzug") {
    try { await this.page.waitForFunction(([sel, want]) => [...document.querySelectorAll(sel)].some((n) => n.textContent.includes(want)), [where, text], { timeout: 15000 }); return true; }
    catch { this.bad(`„${text}“ fehlt, stattdessen: ${(await this.page.textContent(where).catch(() => "nichts") || "").slice(0, 300)}`); return false; }
  }
  // Prüfen und fotografieren. focus: erwartete Kennung; primary: Zahl der hervorgehobenen Knöpfe
  async look(name, { focus = null, primary = 1 } = {}) {
    await this.page.waitForTimeout(150);
    const st = await this.page.evaluate(STATE);
    if (st.missing) { this.bad(`${name}: keine Karte`); return; }
    if (st.over > 0) this.bad(`${name}: ${st.over} px Überbreite`);
    for (const key of ["small", "unnamed", "raw", "clipped"]) if (st[key].length) this.bad(`${name}: ${key} ${[...new Set(st[key])].slice(0, 5).join(" | ")}`);
    if (focus && st.focus !== focus) this.bad(`${name}: Fokus auf ${st.focus} statt ${focus}`);
    if (st.primary.length !== primary) this.bad(`${name}: ${st.primary.length} hervorgehobene Knöpfe (${st.primary.join(", ")})`);
    await darkFindings(this.page, this.mode, `${this.tag} ${name}`, found, "#main .umzug");
    if (!SHOTS) return;
    this.shot += 1;
    await this.page.setViewportSize({ width: this.mode.width, height: await this.page.evaluate(() => document.documentElement.scrollHeight) });
    await this.page.waitForTimeout(100);
    const clip = await this.page.locator("#main .umzug").first().boundingBox();
    if (clip) await this.page.screenshot({ clip, path: `${SHOTS}/${this.tag}-${String(this.shot).padStart(2, "0")}-${name}_${this.mode.width}_${this.mode.theme}.png` });
    await this.page.setViewportSize({ width: this.mode.width, height: this.mode.height });
  }
  // Nichts Geheimes in Adresse oder Speicher
  async clean(secrets) {
    const kept = await this.page.evaluate(() => `${location.href} ${JSON.stringify({ ...localStorage })} ${JSON.stringify({ ...sessionStorage })}`);
    for (const secret of secrets) if (secret && kept.includes(secret)) this.bad("Geheimes in Adresse oder Speicher des Browsers");
  }
}

async function open(browser, mode, tag, credentials) {
  const ctx = await openContext(browser, mode, { httpCredentials: credentials, acceptDownloads: true });
  const page = await ctx.newPage();
  const walk = new Walk(mode, page, tag);
  const errors = [];
  // COOP übergeht Chrome bei http auf einer IP immer – genau dieser Fall ist hier gewollt.
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/status of 4\d\d|ERR_FAILED|ERR_CONNECTION|^The Cross-Origin-Opener-Policy header has been ignored/.test(m.text())) errors.push(m.text()); });
  return { ctx, page, walk, errors };
}

function codeFor(number) {
  const text = fs.readFileSync(path.join(TMP, "container-log"), "utf8");
  return new RegExp(`Umzugscode ${number}: ([A-Z0-9-]+)`).exec(text)?.[1] || "";
}

async function oldDevice(browser, mode, file) {
  const { ctx, page, walk, errors } = await open(browser, mode, "alt", LOGIN);
  await page.goto(`${OLD}/#/system/einstellungen?s=sichern`, { waitUntil: "load" });
  await page.click("#umzug-start", { timeout: 20000 });
  await walk.has("Passwort für die Datei");
  const password = await page.textContent(".umzug-password");
  if (!/^([A-HJ-NP-Z2-9]{5}-){3}[A-HJ-NP-Z2-9]{5}$/.test(password)) walk.bad(`Passwort hat eine andere Form: ${password}`);
  await walk.has("nicht verschlüsselt");
  await walk.look("passwort", { focus: "umzug-title" });
  await page.click("#umzug-load");
  await walk.has("mit dem du dich hier anmeldest");
  await page.fill("#umzug-current", "ganz-falsches-passwort");
  await page.keyboard.press("Enter");
  await walk.has("stimmt nicht");
  await walk.look("falsches-passwort", { focus: "umzug-current" });
  if (await page.textContent(".umzug-password") !== password) walk.bad("Nach einem Fehler steht ein anderes Passwort da");
  // Lässt sich das NTS-Zertifikat nicht einpacken, gibt es einen zweiten Weg – nur auf ausdrücklichen Wunsch.
  await page.route("**/api/move/export", (route) => route.fulfill({ status: 409, contentType: "application/json",
    body: JSON.stringify({ error: "Das NTS-Zertifikat ließ sich nicht einpacken.", code: "CONFLICT", reason: "nts" }) }), { times: 1 });
  await page.fill("#umzug-current", LOGIN.password);
  await page.keyboard.press("Enter");
  await walk.has("nimm die Datei ohne Zertifikat");
  await walk.look("ohne-nts", { focus: "umzug-load" });
  const wishes = [];
  await page.route("**/api/move/export", (route) => { wishes.push(route.request().postDataJSON().without_nts); return route.abort(); }, { times: 1 });
  await page.click('text="Ohne NTS-Zertifikat herunterladen"');
  await walk.has("Verbindung unterbrochen. Nichts wurde geändert.");
  if (wishes[0] !== true) walk.bad("Der Knopf „Ohne NTS-Zertifikat“ schickt den Wunsch nicht mit");
  await page.focus("#umzug-current");
  let [download] = await Promise.all([page.waitForEvent("download", { timeout: 30000 }), page.keyboard.press("Enter")]);
  await download.saveAs(file);
  if (!/^ntp-gui-umzug-\d{4}-\d\d-\d\d\.ntpumzug$/.test(download.suggestedFilename())) walk.bad(`Dateiname ${download.suggestedFilename()}`);
  await walk.has("Datei gespeichert");
  const number = /Umzugscode ([A-Z0-9]{4})/.exec(await page.textContent("#s-umzug"))?.[1];
  if (!number) walk.bad("Nummer des NTS-Codes fehlt");
  const code = codeFor(number);
  if ((await page.textContent("#main")).includes(code)) walk.bad("Der NTS-Code steht im Dashboard");
  [download] = await Promise.all([page.waitForEvent("download", { timeout: 10000 }), page.click('text="Noch einmal speichern"')]);
  if (fs.statSync(await download.path()).size !== fs.statSync(file).size) walk.bad("Zweites Speichern liefert eine andere Datei");
  // Eine andere Seite und zurück: Das Passwort steht noch da, bis man es bestätigt.
  await page.goto(`${OLD}/#/hilfe/umzug`);
  await walk.has("Umzugsdatei", "#main");
  await page.goBack();
  await walk.has(password);
  await walk.look("gespeichert");
  await walk.clean([password, password.replace(/-/g, ""), LOGIN.password]);
  await page.click('text="Passwort notiert, fertig"');
  await walk.has("Das hier ist das alte Gerät");
  if ((await page.textContent("#main")).includes(password)) walk.bad("Passwort steht nach „fertig“ noch da");
  await walk.look("start", { focus: "umzug-start" });
  if (errors.length) walk.bad(errors.slice(0, 3).join(" | "));
  await ctx.close();
  return { password, code, number };
}

async function choose(page, file) {
  const [chooser] = await Promise.all([page.waitForEvent("filechooser"), page.click("#umzug-choose")]);
  await chooser.setFiles(file);
}

async function newDevice(browser, mode, index, file, { password, code, number }) {
  const direct = `http://127.0.0.1:${PORT + index}`;
  const base = `http://192.0.2.${10 + index}:${PORT + index}`;
  const { ctx, page, walk, errors } = await open(browser, mode, "neu", LOGIN);
  if (mode.way === "assistent") {
    await page.goto(`${base}/`, { waitUntil: "load" });
    await walk.has("Willkommen");
    await walk.look("willkommen");
    // „Neu einrichten“ ist keine Sackgasse: In Schritt 1 steht der Umzug noch einmal.
    await page.click('text="Neu einrichten"');
    await walk.has("Schritt 1 von 5", "#main");
    await page.click('text="Von altem Gerät umziehen"');
  } else {
    await page.goto(`${base}/#/system/einstellungen?s=sichern`, { waitUntil: "load" });
    await walk.has("Setz zuerst ein Passwort");
    await walk.look("sichern-ohne-login");
    await page.click('text="Umzugsdatei einspielen …"');
  }
  await walk.has("Umzugsdatei wählen");
  await walk.look("datei");
  const other = path.join(TMP, "andere.txt");
  fs.writeFileSync(other, "Einkaufsliste");
  await choose(page, other);
  await walk.has("keine Umzugsdatei von ntp-gui");
  const backup = path.join(TMP, "sicherung.tar.gz");
  fs.writeFileSync(backup, zlib.gzipSync("erfunden"));
  await choose(page, backup);
  await walk.has("Das ist eine Sicherung, keine Umzugsdatei.");
  if (!await page.$('.umzug-form a:has-text("Sicherung einspielen")')) walk.bad("Kein Weg zur Sicherung");
  await walk.look("sicherung-gewaehlt", { focus: "umzug-choose" });

  await choose(page, file);
  await walk.has("Passwort der Datei");
  await walk.look("gewaehlt", { focus: "umzug-password" });
  await page.fill("#umzug-password", password.slice(0, 9));
  await page.keyboard.press("Enter");
  await walk.has("Es sind 20 Zeichen, hier stehen 8.");
  // Abbruch beim Hochladen: derselbe Knopf noch einmal, Datei und Passwort stehen noch da.
  await page.fill("#umzug-password", "AAAAA-AAAAA-AAAAA-AAAAA");
  await page.route("**/api/move/upload", (route) => route.abort(), { times: 1 });
  await page.keyboard.press("Enter");
  await walk.has("Verbindung unterbrochen. Nichts wurde geändert.");
  await walk.look("unterbrochen", { focus: "umzug-check" });
  let uploads = 0;
  page.on("request", (request) => { if (request.url().endsWith("/api/move/upload")) uploads += 1; });
  await page.click("#umzug-check");
  await walk.has("Das Passwort passt nicht");
  await walk.look("falsches-passwort", { focus: "umzug-password" });
  // Liegt die Datei nicht mehr auf dem Server, geht es ohne neue Auswahl weiter.
  await page.route("**/api/move/open", (route) => route.fulfill({ status: 409, contentType: "application/json",
    body: JSON.stringify({ error: "Abgelaufen. Wähl die Datei noch einmal.", code: "CONFLICT", reason: "expired" }) }), { times: 1 });
  await page.fill("#umzug-password", ` ${password.toLowerCase().replace(/-/g, " ")} `);
  await page.keyboard.press("Enter");
  await walk.has("Noch ist nichts geändert");
  if (uploads !== 2) walk.bad(`${uploads} statt 2 Mal hochgeladen (falsches Passwort lädt nicht neu, abgelaufen genau einmal)`);
  for (const text of ["Zeitserver Werkstatt", "Datei von heute", "3 Tage Verlauf", "2 Kanäle", "1 API-Schlüssel", "Login „anna“", "GPS war an", "EXTRA_CHRONY_CONF",
    "192.0.2.10", "GPS-Position", `Code Nummer ${number}`, "Code aus dem Log (20 Zeichen)", "nach dem Login deines alten Geräts"]) await walk.has(text);
  await page.click('.umzug summary:has-text("Was genau?")');
  await walk.has("ntfy.example.org");
  if ((await page.textContent("#main")).includes("werkstatt-uhr-4711")) walk.bad("Die Vorschau zeigt das geheime Thema");
  await walk.look("vorschau");
  await page.click("#umzug-apply");
  await walk.has("Gib den Code ein");
  await page.fill("#umzug-code", number);
  await page.click("#umzug-apply");
  await walk.has("Das ist nur die Nummer.");
  await page.fill("#umzug-code", "AAAAA-AAAAA-AAAAA-AAAAA");
  await page.click("#umzug-apply");
  await walk.has("Der Code passt nicht. Nichts wurde geändert.");
  await walk.look("falscher-code", { focus: "umzug-code" });

  if (mode.nts === "without") {
    await page.check("#umzug-without");
    await walk.has("brauchen dann die neue Zertifikatsdatei");
    await walk.look("ohne-zertifikat");
  } else await page.fill("#umzug-code", code);
  if (mode.nts === "lost") {
    await page.route("**/api/move/apply", async (route) => {
      await fetch(`${direct}/api/move/apply`, { method: "POST", headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" }, body: route.request().postData() });
      await route.abort();
    }, { times: 1 });
    await page.click("#umzug-apply");
    await walk.has("Vielleicht ist der Umzug trotzdem fertig.");
    await walk.look("keine-antwort", { focus: "umzug-title" });
    await page.route("**/api/move", (route) => route.abort());
    await page.click('text="Nachsehen"');
    await walk.has("Das Gerät antwortet noch nicht.", "body");
    await page.unroute("**/api/move");
    await page.click('text="Nachsehen"');
  } else {
    await page.click("#umzug-apply");
    await walk.has("Alles ist da");
    await walk.look("alles-da", { focus: "umzug-title" });
    await walk.clean([password, code]);
    await page.click('text="Weiter"');
  }

  await page.waitForSelector("#umzug-fertig", { timeout: 30000 }).catch(() => walk.bad("Karte „Umzug fertig“ fehlt"));
  await walk.has("Lösch die Umzugsdatei.");
  for (const text of ["Uhr", "docker compose down", "alte Adresse 192.0.2.10", "Test-Meldung", "Das fehlt noch", "GPS war an", "Lebenszeichen"]) await walk.has(text, "#umzug-fertig");
  if (await page.$("#setup-checklist")) walk.bad("Neben „Umzug fertig“ steht noch die Checkliste");
  if (mode.nts === "again") {
    await walk.has("nur das NTS-Zertifikat nicht");
    await walk.look("nts-fehlt");
    await page.fill("#umzug-code", "AAAAA-AAAAA-AAAAA-AAAAA");
    await page.keyboard.press("Enter");
    await walk.has("Der Code passt nicht.");
    // Die Übersicht zeichnet sich alle paar Sekunden neu: Eingabe und Fokus bleiben.
    await page.fill("#umzug-code", code.toLowerCase());
    await page.waitForTimeout(6000);
    if (await page.inputValue("#umzug-code") !== code.toLowerCase()) walk.bad("Neuzeichnen verwirft den Code");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => !document.getElementById("umzug-code"), null, { timeout: 20000 }).catch(() => walk.bad("„Noch einmal“ übernimmt das Zertifikat nicht"));
  } else if (await page.$("#umzug-code")) walk.bad("Karte verlangt einen Code, obwohl nichts offen ist");
  if (mode.nts === "without") await walk.has("neue Zertifikatsdatei", "#umzug-fertig");
  await walk.look("fertig");

  // Ab jetzt gilt alles vom alten Gerät.
  const key = fs.readFileSync(path.join(TMP, "api-schluessel"), "utf8").trim();
  const basic = `Basic ${Buffer.from(`${LOGIN.username}:${LOGIN.password}`).toString("base64")}`;
  const status = await fetch(`${direct}/api/status`, { headers: { Authorization: `Bearer ${key}` } });
  if (status.status !== 200) walk.bad(`Der alte API-Schlüssel gilt nicht (${status.status})`);
  else if ((await status.json()).system.title !== "Zeitserver Werkstatt") walk.bad("Titel nicht übernommen");
  if ((await fetch(`${direct}/api/status`)).status !== 401) walk.bad("Ohne Login offen");
  const channels = (await (await fetch(`${direct}/api/notify`, { headers: { Authorization: basic } })).json()).channels || [];
  if (channels.length !== 2) walk.bad(`${channels.length} statt 2 Kanäle`);
  await walk.clean([password, code]);
  await page.click('#umzug-fertig button:has-text("Erledigt")');
  await page.waitForFunction(() => !document.getElementById("umzug-fertig"), null, { timeout: 15000 }).catch(() => walk.bad("„Erledigt“ schließt die Karte nicht"));
  if (await page.evaluate(() => document.activeElement === document.body)) walk.bad("Fokus nach „Erledigt“ verloren");
  if (errors.length) walk.bad(errors.slice(0, 3).join(" | "));
  await ctx.close();
}

(async () => {
  const browser = await chromium.launch({ args: ["--host-resolver-rules=MAP 192.0.2.* 127.0.0.1"] });
  try {
    for (const [i, mode] of MODES.entries()) {
      const before = found.length;
      const file = path.join(TMP, `datei-${i}.ntpumzug`);
      try {
        const secret = await oldDevice(browser, mode, file);
        await newDevice(browser, mode, i + 1, file, secret);
      } catch (error) { found.push(`${mode.width} ${mode.theme}: ${String(error.message).slice(0, 600)}`); }
      lines.push(`${mode.width} ${mode.theme} ${mode.way} ${mode.nts}: ${found.length > before ? "Befund" : "ok"}`);
    }
  } finally { await browser.close(); }
  console.log(JSON.stringify({ found, lines }, null, 1));
  process.exitCode = found.length ? 1 : 0;
})();
