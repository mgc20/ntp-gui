// Teil des Rundgangs verbund.js: „Einstellungen vergleichen“ mit zwei echten Servern, Rückfrage vor einem Neustart und
// der Schalter „NTS prüfen“ im Editor – hell, dunkel, 390 und 1440 px, bedient mit der Tastatur.
const { MODES, openContext, darkFindings } = require("./dunkel.js");

const KEY = "ntp_minsources";   // startet die Zeitdienste neu
const VALUE = 3;

async function compareTour(browser, { a, b, api, pageChecks, shots }, found, lines) {
  const peers = (await api(a, "/api/peers")).data.peers;
  const peer = peers.find((p) => p.name === "Keller (B)");
  const own = async (base) => (await api(base, "/api/settings")).data.fields.find((f) => f.key === KEY);
  await api(b, "/api/settings", { changes: { [KEY]: VALUE } });
  const readKey = (await api(b, "/api/apikeys", { name: "Vergleich", scope: "read" })).data.token;
  let first = true;
  for (const mode of MODES) {
    const tag = `Vergleich ${mode.width} ${mode.theme}`;
    const ctx = await openContext(browser, mode);
    const page = await ctx.newPage();
    const errors = [];
    const asked = [];
    let allow = false;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    page.on("dialog", (d) => { asked.push(d.message()); return allow ? d.accept() : d.dismiss(); });
    await page.route("**/api/status", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), restart_alone: true } });
    });
    await page.goto(`${a}/#/system/instanzen`, { waitUntil: "load" });
    const press = async (selector) => { await page.waitForSelector(`${selector}:not([disabled])`, { timeout: 15000 }); await page.focus(selector); await page.keyboard.press("Enter"); };
    const button = `[data-focus-key="peer-compare:${peer.id}"]`;
    const text = () => page.textContent("#peer-compare");
    try {
      if (first) {   // der Schlüssel aus dem Rundgang darf nur den Status lesen
        await press(button);
        await page.waitForSelector("#peer-compare .field-error", { timeout: 15000 });
        if (!(await text()).includes("nur lesen")) found.push(`${tag}: Hinweis auf das Recht fehlt: ${await text()}`);
        if (shots) await (await page.$("#peer-compare")).screenshot({ path: `${shots}/vergleich_ohne_recht.png` });
        await api(a, "/api/peers", { id: peer.id, name: peer.name, url: peer.url, key: readKey });
        first = false;
      }
      await page.waitForTimeout(5200);   // höchstens alle 5 s
      await press(button);
      await page.waitForSelector(`#peer-compare-${KEY}`, { timeout: 15000 });
      const row = await page.textContent(`#peer-compare-${KEY}`);
      if (!/quellen.*1.*3/i.test(row)) found.push(`${tag}: Zeile ${row}`);
      if (await page.$("#peer-compare img")) found.push(`${tag}: fremdes Element`);
      await press(`[data-focus-key="compare-preview:${KEY}"]`);
      await page.waitForSelector("#peer-compare .setup-preview", { timeout: 10000 });
      await pageChecks(page, found, tag);
      await darkFindings(page, mode, tag, found);
      if (shots) await (await page.$("#peer-compare")).screenshot({ path: `${shots}/vergleich_${mode.width}_${mode.theme}.png` });

      // Ohne bereiten anderen Server fragt das Dashboard nach; „Abbrechen“ ändert nichts.
      await press(`[data-focus-key="compare-apply:${KEY}"]`);
      await page.waitForTimeout(300);
      if (asked.length !== 1 || !asked[0].includes("kein anderer Server meldet sich als bereit")) found.push(`${tag}: Rückfrage ${JSON.stringify(asked)}`);
      if ((await own(a)).value !== 1) found.push(`${tag}: trotz „Abbrechen“ gespeichert`);
      allow = true;
      await press(`[data-focus-key="compare-apply:${KEY}"]`);
      await page.waitForSelector(`[data-focus-key="compare-undo:${KEY}"]`, { timeout: 15000 });
      if ((await own(a)).value !== VALUE) found.push(`${tag}: nicht übernommen`);
      const focus = await page.evaluate(() => document.activeElement?.id || document.activeElement?.dataset.focusKey);
      if (!String(focus).includes(KEY)) found.push(`${tag}: Fokus nach dem Übernehmen auf ${focus}`);
      await press(`[data-focus-key="compare-undo:${KEY}"]`);
      await page.waitForSelector(`[data-focus-key="compare-apply:${KEY}"]`, { timeout: 15000 });
      const back = await own(a);
      if (back.value !== 1 || back.source !== "default") found.push(`${tag}: Rückgängig ${JSON.stringify([back.value, back.source])}`);
      if ((await own(b)).value !== VALUE) found.push(`${tag}: der andere Server wurde geändert`);

      // Editor: Der Name im Zertifikat erscheint erst mit dem Schalter.
      await page.click(`.peer-tile[data-peer="${peer.id}"] .button-row .button:text-is("Bearbeiten")`);
      const name = 'input[aria-label="Name im Zertifikat (falls anders)"]';
      if (await page.isVisible(name)) found.push(`${tag}: Name im Zertifikat ohne Schalter sichtbar`);
      await page.focus('input[aria-label="NTS prüfen"]');
      await page.keyboard.press("Space");
      if (!await page.isVisible(name)) found.push(`${tag}: Name im Zertifikat fehlt`);
      await page.click('#peer-editor .button.primary');
      await page.waitForSelector("#peer-editor .notice", { timeout: 10000 });
      if (!(await page.textContent("#peer-editor .notice")).includes("Name im Zertifikat")) found.push(`${tag}: Fehlertext im Editor fehlt`);
      await page.fill(name, "zeit.example.org");
      await pageChecks(page, found, `${tag} Editor`);
      await darkFindings(page, mode, `${tag} Editor`, found);
      if (shots) await (await page.$("#peer-editor")).screenshot({ path: `${shots}/nts_editor_${mode.width}_${mode.theme}.png` });
      await page.click('#peer-editor .button.primary');
      await page.waitForFunction((id) => document.querySelector(`[data-peer="${id}"]`)?.textContent.includes("NTS"), peer.id, { timeout: 15000 });
      if (shots) await (await page.$(`[data-peer="${peer.id}"]`)).screenshot({ path: `${shots}/nts_kachel_${mode.width}_${mode.theme}.png` });
      await api(a, "/api/peers", { id: peer.id, name: peer.name, url: peer.url, nts_check: false, nts_name: "" });
    } catch (error) { found.push(`${tag}: ${error.message.split("\n")[0]}`); }
    const real = errors.filter((e) => !/status of 422/.test(e));   // die gewollte Ablehnung im Editor
    if (real.length) found.push(`${tag}: Fehler ${real.join(" | ")}`);
    await ctx.close();
  }
  await api(b, "/api/settings", { changes: {}, defaults: [KEY] });
  const listed = JSON.stringify((await api(a, "/api/peers")).data) + JSON.stringify((await api(a, "/api/events?limit=200")).data);
  if (listed.includes(readKey)) found.push("Vergleich: Schlüssel in einer Antwort");
  lines.push("Einstellungen vergleichen, Rückfrage und NTS-Schalter: hell, dunkel, 390 und 1440 px bedient");
}

module.exports = { compareTour };
