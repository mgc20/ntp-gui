// Bewegung und Zeichenflächen: EINE Zeichenschleife für alle Canvas-Diagramme (Raspberry Pi und Tablets schonen).
//
//   scene(canvas, { draw, animate, fps }) → { invalidate(), animate(an), fps(n), destroy() }
//     Meldet eine Zeichenfläche an. draw(f) zeichnet ein Bild; die Fläche ist geleert und skaliert, gerechnet wird in
//     CSS-Pixeln:
//       f.x        CanvasRenderingContext2D
//       f.w, f.h   Breite und Höhe in CSS-Pixeln (aus dem CSS des Canvas, Auflösung höchstens 2-fach)
//       f.now      laufende Zeit in ms für Bewegung (Teilchen, Puls); 0 bei „weniger Bewegung“
//       f.age      ms seit dem ersten sichtbaren Bild; Infinity bei „weniger Bewegung“
//       f.grow     0 … 1, weich auslaufender Aufbau über 1,5 s; 1 bei „weniger Bewegung“
//       f.still    true: Standbild zeichnen (keine Teilchen, kein Puls)
//       f.dpr      Auflösung der Fläche, für offscreen()
//       f.colors   Farben des Themas, siehe colors()
//     animate: false (Standard) = statisch: neu gezeichnet nur nach invalidate(), bei neuer Größe, Themenwechsel und
//       bis der Aufbau (grow) fertig ist. true = jedes Bild, solange die Fläche sichtbar ist. fps begrenzt (Standard 60),
//       auch unter 1 Bild je Sekunde; bis zum nächsten fälligen Bild schläft die Schleife.
//     Derselbe Canvas noch einmal: übernimmt die neuen Optionen und zeichnet neu. Eine Seite darf scene() also bei
//     jedem render() aufrufen. Den Canvas dabei behalten (z. B. in ctx.uiState), sonst beginnt der Aufbau von vorn.
//     Verschwindet der Canvas mit seiner Seite, räumt app.js auf (releaseDetached); destroy() geht jederzeit.
//
//   ticker(fn, { element, fps }) → { stop() }
//     Ruft fn(now, dt) in derselben Schleife auf, für Bewegung ohne Canvas („Tag abspielen“). Mit element nur, solange
//     es sichtbar ist. Läuft auch bei „weniger Bewegung“: Wer hier etwas abspielt, hat ausdrücklich darum gebeten.
//
//   colors()            Farben des aktuellen Themas als Objekt (bg, surface, surface2, surface3, border, ink, ink2, muted,
//                       accent, onAccent, good, warn, crit, info, dev, hot, band); gemerkt bis zum nächsten Themenwechsel.
//   offscreen(w, h, dpr, paint) → Canvas zum Vorberechnen: paint(x, w, h) einmal, dann f.x.drawImage(bild, 0, 0, f.w, f.h).
//                       Neu bauen, wenn sich Daten, Größe, dpr oder f.colors (neues Objekt) ändern.
//   isStill()           „weniger Bewegung“ im System eingestellt?
//   isStale()           Verbindung zum Server weg (app.js setzt body.is-stale)? Dann keine Teilchen, kein Puls.
//
// Die Schleife ruht (kein requestAnimationFrame) ohne sichtbare Arbeit und bei verstecktem Tab.

export const MAX_DPR = 2;
const GROW_MS = 1500;
const TOKENS = { bg: "--bg", surface: "--surface", surface2: "--surface-2", surface3: "--surface-3", border: "--border",
  ink: "--ink", ink2: "--ink-2", muted: "--ink-muted", accent: "--accent", onAccent: "--on-status", good: "--good",
  warn: "--warn", crit: "--crit", info: "--info", dev: "--dev", hot: "--hot", band: "--band" };

const scenes = new Map();   // Canvas → Szene
const tickers = new Set();
let raf = 0;
let nap = null;             // Wecker bis zum nächsten fälligen Bild
let watching = false;
let sight = null;           // IntersectionObserver
let sizes = null;           // ResizeObserver
let palette = null;
let printing = false;
const calm = globalThis.window?.matchMedia?.("(prefers-reduced-motion: reduce)") || { matches: false };

export function isStill() {
  return calm.matches === true;
}

export function isStale() {
  return document.body?.classList?.contains("is-stale") === true;
}

export function colors() {
  if (!palette) {
    const style = getComputedStyle(document.documentElement);
    palette = Object.fromEntries(Object.entries(TOKENS).map(([name, token]) => [name, style.getPropertyValue(token).trim()]));
  }
  return palette;
}

export function offscreen(w, h, dpr, paint) {
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(w * dpr));
  canvas.height = Math.max(1, Math.round(h * dpr));
  const x = canvas.getContext("2d");
  x.scale(dpr, dpr);
  paint(x, w, h);
  return canvas;
}

// Neu zeichnen; auch ein Diagramm, das zuletzt an einem Fehler scheiterte, bekommt wieder eine Chance.
function renew(entry) {
  entry.dirty = true;
  entry.failed = false;
}

function redrawAll() {
  for (const entry of scenes.values()) renew(entry);
  wake();
}

function watch() {
  if (watching) return;
  watching = true;
  document.addEventListener("visibilitychange", wake);
  calm.addEventListener?.("change", redrawAll);
  const recolor = () => { if (printing) return; palette = null; redrawAll(); };
  window.matchMedia?.("(prefers-contrast: more)")?.addEventListener?.("change", recolor);
  if (typeof MutationObserver === "function") {
    new MutationObserver(recolor).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }
  // Druck: Auch Diagramme, die noch nie im Bild waren, stehen fertig auf dem Papier – in den Farben des hellen Themas
  // (app.css, @media print), sonst wären helle Linien auf weißem Papier unsichtbar.
  window.addEventListener("beforeprint", () => {
    const root = document.documentElement;
    const theme = root.dataset.theme;
    palette = null;
    root.dataset.theme = "light";
    palette = colors();
    if (theme === undefined) delete root.dataset.theme; else root.dataset.theme = theme;
    printing = true;
    const now = performance.now();
    for (const entry of scenes.values()) { entry.grown = true; guard(() => paint(entry, now), () => { entry.failed = true; }); }
  });
  window.addEventListener("afterprint", () => { printing = false; recolor(); });
  // Anderer Bildschirm oder Zoom: gleiche CSS-Größe, andere Auflösung.
  window.addEventListener("resize", redrawAll);
  // Ohne IntersectionObserver (sehr alte Browser) gilt alles als sichtbar.
  if (typeof IntersectionObserver === "function") {
    sight = new IntersectionObserver((list) => {
      for (const item of list) {
        for (const entry of [scenes.get(item.target), ...tickers]) {
          if (entry?.element === item.target) entry.visible = item.isIntersecting;
        }
      }
      wake();
    }, { rootMargin: "80px" });
  }
  if (typeof ResizeObserver === "function") {
    sizes = new ResizeObserver((list) => {
      for (const item of list) { const entry = scenes.get(item.target); if (entry) renew(entry); }
      wake();
    });
  }
}

// Fertig ist der Aufbau erst mit dem letzten Bild: Rollt die Fläche mittendrin aus dem Blick, geht er danach zu Ende.
const growing = (entry) => !isStill() && entry.born !== null && !entry.grown;
const wantsFrame = (entry, now) => entry.visible && !entry.failed
  && (entry.dirty || (!isStill() && entry.animate) || growing(entry));

function wake() {
  clearTimeout(nap);
  if (raf || document.hidden) return;
  const now = performance.now();
  let wait = Infinity;
  for (const entry of scenes.values()) if (wantsFrame(entry, now)) wait = Math.min(wait, entry.dirty ? 0 : entry.last + 1000 / entry.fps - now);
  for (const entry of tickers) if (entry.visible) wait = Math.min(wait, entry.last + 1000 / entry.fps - now);
  if (wait === Infinity) return;
  // Langsame Diagramme (1 Bild je Sekunde): schlafen statt 60-mal je Sekunde nachzusehen.
  if (wait > 50) nap = setTimeout(wake, wait - 20);
  else raf = requestAnimationFrame(frame);
}

function due(entry, now) {
  // Halbes Bild Spielraum, sonst fielen bei 30 von 60 Bildern je Sekunde immer wieder welche aus.
  return now - entry.last >= 1000 / entry.fps - 4;
}

function frame(now) {
  raf = 0;
  if (document.hidden) return;   // visibilitychange weckt wieder
  for (const entry of [...tickers]) {
    if (!entry.visible || !due(entry, now)) continue;
    const dt = entry.last ? Math.min(250, now - entry.last) : 0;
    entry.last = now;
    guard(() => entry.fn(now, dt), () => tickers.delete(entry));
  }
  for (const entry of [...scenes.values()]) {
    if (!wantsFrame(entry, now) || (!entry.dirty && !due(entry, now))) continue;
    guard(() => paint(entry, now), () => { entry.failed = true; });
  }
  wake();
}

// Ein Fehler in einem Diagramm darf die anderen nicht anhalten – und nicht 60-mal je Sekunde wiederkommen.
function guard(run, off) {
  try { run(); } catch (error) { console.error(error); off(); }
}

function paint(entry, now) {
  const { element: canvas } = entry;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  entry.last = now;
  entry.dirty = false;
  if (!w || !h) return;   // zugeklappt: ResizeObserver meldet sich beim Aufklappen
  const dpr = Math.min(MAX_DPR, window.devicePixelRatio || 1);
  const width = Math.round(w * dpr);
  const height = Math.round(h * dpr);
  if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
  const x = canvas.getContext("2d");
  x.setTransform(dpr, 0, 0, dpr, 0, 0);
  x.globalAlpha = 1;
  x.clearRect(0, 0, w, h);
  if (entry.born === null) entry.born = now;
  const still = isStill();
  const age = still ? Infinity : now - entry.born;
  const part = entry.grown ? 1 : Math.min(1, age / GROW_MS);
  if (part >= 1) entry.grown = true;
  entry.draw({ x, w, h, dpr, now: still ? 0 : now, age, grow: 1 - (1 - part) ** 3, still, colors: colors() });
}

export function scene(canvas, { draw, animate = false, fps = 60 }) {
  watch();
  let entry = scenes.get(canvas);
  if (entry) Object.assign(entry, { draw, animate, fps });
  else {
    entry = { element: canvas, draw, animate, fps, dirty: true, failed: false, born: null, grown: false, last: 0, visible: !sight };
    scenes.set(canvas, entry);
    sight?.observe(canvas);
    sizes?.observe(canvas);
  }
  renew(entry);
  wake();
  return {
    invalidate() { renew(entry); wake(); },
    animate(on) { entry.animate = Boolean(on); renew(entry); wake(); },
    fps(n) { if (entry.fps !== n) { entry.fps = n; wake(); } },
    destroy() { if (scenes.get(canvas) === entry) release(canvas); },
  };
}

function release(canvas) {
  scenes.delete(canvas);
  if (![...tickers].some((entry) => entry.element === canvas)) sight?.unobserve(canvas);
  sizes?.unobserve(canvas);
}

export function ticker(fn, { element = null, fps = 60 } = {}) {
  watch();
  const entry = { fn, element, fps, last: 0, visible: !(element && sight) };
  tickers.add(entry);
  // Schon beobachtet (Canvas einer Szene): Ein neuer Auftrag meldet den Stand sofort noch einmal.
  if (element && sight) { sight.unobserve(element); sight.observe(element); }
  wake();
  return {
    stop() {
      tickers.delete(entry);
      if (element && !scenes.has(element) && ![...tickers].some((other) => other.element === element)) sight?.unobserve(element);
    },
  };
}

/** Szenen und Taktgeber abmelden, deren Element nicht mehr in der Seite steht (app.js nach einem Seitenwechsel). */
export function releaseDetached() {
  for (const canvas of [...scenes.keys()]) if (!canvas.isConnected) release(canvas);
  for (const entry of [...tickers]) if (entry.element && !entry.element.isConnected) { tickers.delete(entry); sight?.unobserve(entry.element); }
}
