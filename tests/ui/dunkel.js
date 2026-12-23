// Gemeinsame Hilfen der 1.16-Rundgänge (konfigurator, ausgabe, geraete, mail, abholen) für den Dunkelmodus.
//
// MODES: jede Variante läuft hell und dunkel, jeweils bei 390 und 1440 px.
// openContext(): Browser-Kontext mit colorScheme und gemerktem Thema (ntp-gui-theme), damit die Seite wirklich
//   dunkel zeichnet – nicht nur das System.
// brightSurfaces(page, selector): sichtbare Flächen in <selector>, deren Hintergrund im Dunkelmodus hell ist
//   (relative Leuchtdichte über 0,45, nicht durchsichtig – die Akzentfarbe zählt nicht). Ein Rückschritt
//   (vergessene Variable, festes Weiß) fällt so im Rundgang auf. Liefert höchstens acht Beschreibungen.
const MODES = [
  { width: 390, height: 844, theme: "light" },
  { width: 1440, height: 900, theme: "light" },
  { width: 390, height: 844, theme: "dark" },
  { width: 1440, height: 900, theme: "dark" },
];

async function openContext(browser, mode, extra = {}) {
  const ctx = await browser.newContext({ viewport: { width: mode.width, height: mode.height }, colorScheme: mode.theme, ...extra });
  await ctx.addInitScript((t) => { try { localStorage.setItem("ntp-gui-theme", JSON.stringify(t)); } catch (e) { /* egal */ } }, mode.theme);
  return ctx;
}

async function brightSurfaces(page, selector = "#main") {
  return page.evaluate((sel) => {
    const out = [];
    // Helle Akzent- und Statusfarben (Knöpfe, Punkte) sind gewollt; sie tragen dunkle Schrift.
    const probe = document.body.appendChild(document.createElement("i"));
    const wanted = new Set(["--accent", "--good", "--warn", "--crit", "--info", "--dev", "--hot"].map((name) => {
      probe.style.backgroundColor = `var(${name})`;
      return getComputedStyle(probe).backgroundColor;
    }));
    probe.remove();
    const bright = (color) => {
      const m = color.match(/[\d.]+/g);
      if (!m || m.length < 3) return false;
      const [r, g, b, a = 1] = m.map(Number);
      // Relative Leuchtdichte (WCAG): Weiß und helle Grautöne liegen weit über 0,45.
      const lin = (c) => { const v = c / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
      return a > 0.5 && 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b) > 0.45;
    };
    for (const root of document.querySelectorAll(sel)) {
      for (const node of [root, ...root.querySelectorAll("*")]) {
        const r = node.getBoundingClientRect();
        if (r.width < 8 || r.height < 8) continue;
        const bg = getComputedStyle(node).backgroundColor;
        if (!bright(bg) || wanted.has(bg)) continue;
        const name = `${node.tagName.toLowerCase()}${node.className && typeof node.className === "string" ? "." + node.className.trim().split(/\s+/).join(".") : ""}`;
        out.push(`${name} (${bg})`);
        if (out.length >= 8) return out;
      }
    }
    return out;
  }, selector);
}

// Läuft im Dunkelmodus: helle Flächen als Befund melden.
async function darkFindings(page, mode, tag, found, selector = "#main") {
  if (mode.theme !== "dark") return;
  const scheme = await page.evaluate(() => document.documentElement.dataset.theme || getComputedStyle(document.documentElement).colorScheme);
  if (!/dark/.test(scheme)) found.push(`${tag}: Seite nicht im Dunkelmodus (${scheme})`);
  const light = await brightSurfaces(page, selector);
  if (light.length) found.push(`${tag}: helle Flächen im Dunkelmodus: ${light.join(" | ")}`);
}

module.exports = { MODES, openContext, brightSurfaces, darkFindings };
