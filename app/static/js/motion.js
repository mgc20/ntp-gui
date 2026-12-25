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
//       f.print    true: für den Ausdruck zeichnen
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
//                       accent, onAccent, good, warn, crit, info, dev, hot, band; strong: true bei „mehr Kontrast“); gemerkt bis zum nächsten Themenwechsel.
//   offscreen(w, h, dpr, paint) → Canvas zum Vorberechnen: paint(x, w, h) einmal, dann f.x.drawImage(bild, 0, 0, f.w, f.h).
//                       Neu bauen, wenn sich Daten, Größe, dpr oder f.colors (neues Objekt) ändern.
//   layer()             → draw(f, keys, paint): dasselbe mit Gedächtnis – baut das Bild nur neu, wenn sich Größe, Auflösung, Farben
//                       oder ein Eintrag aus keys ändert, und zeichnet es auf f.x. Während des Aufbaus (grow) direkt.
//   put(node, text)     Text nur setzen, wenn er sich ändert: Sonst rechnet der Browser jedes Mal das Layout neu.
//                       Der Textknoten bleibt dabei stehen: Ein neuer weckte jedes Mal die Beobachter der Seite (app.js).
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
let painting = null;         // Szene, die gerade zeichnet
let printing = false;
let scrolled = 0;           // Stelle der Seite vor dem Drucken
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
    palette.strong = window.matchMedia?.("(prefers-contrast: more)")?.matches === true;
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
  painting?.images.add(canvas);
  return canvas;
}

/** Fläche sofort freigeben. iPads und iPhones begrenzen den Speicher aller Zeichenflächen und räumen alte erst spät weg. */
export function discard(canvas) {
  if (!canvas) return;
  for (const entry of scenes.values()) entry.images.delete(canvas);
  canvas.width = 0; canvas.height = 0;
}

export function layer() {
  let last = null;
  return (f, keys, paint) => {
    if (f.grow < 1) { paint(f.x, f.w, f.h); return; }
    const all = [f.w, f.h, f.dpr, f.colors, ...keys];
    if (!last?.image.width || last.all.some((v, i) => v !== all[i])) { discard(last?.image); last = { all, image: offscreen(f.w, f.h, f.dpr, paint) }; }
    f.x.drawImage(last.image, 0, 0, f.w, f.h);
  };
}

export function put(node, text) {
  if (node.textContent === text) return;
  const only = node.childNodes?.length === 1 ? node.firstChild : null;
  if (only?.nodeType === 3) only.data = text; else node.textContent = text;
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
    // Schon hier so anordnen wie auf Papier (app.css, [data-print]): Danach kann kein Diagramm mehr nachgezeichnet werden.
    scrolled = window.scrollY;
    root.dataset.print = "";
    root.dataset.theme = "light";
    palette = colors();
    if (theme === undefined) delete root.dataset.theme; else root.dataset.theme = theme;
    printing = true;
    const now = performance.now();
    for (const entry of scenes.values()) { entry.grown = true; guard(() => paint(entry, now), () => { entry.failed = true; }); }
  });
  window.addEventListener("afterprint", () => { printing = false; delete document.documentElement.dataset.print; window.scrollTo(0, scrolled); recolor(); });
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
  for (const entry of scenes.values()) if (wantsFrame(entry, now)) wait = Math.min(wait, entry.dirty ? 0 : entry.wall + 1000 / entry.fps - now);
  for (const entry of tickers) if (entry.visible) wait = Math.min(wait, entry.wall + 1000 / entry.fps - now);
  if (wait === Infinity) return;
  // Bis kurz vor das fällige Bild schlafen statt 60-mal je Sekunde nachzusehen: Jede angemeldete Bildanfrage kostet den
  // Browser einen ganzen Durchlauf samt Übergabe der Flächen, auch wenn nichts gezeichnet wird.
  if (wait > 20) nap = setTimeout(wake, wait - 3);
  else raf = requestAnimationFrame(frame);
}

// Fällig nach Bildzeit oder nach Uhr: Nach einer Pause liefert der Browser noch das angebrochene Bild mit älterer Zeit.
// early: Ist ohnehin etwas zu zeichnen, zieht mit, was bald fällig wäre – sonst liefen zwei Takte versetzt mit doppelt so
// vielen Bildern.
function due(entry, now, wall, early = false) {
  const every = 1000 / entry.fps;
  // 4 ms Spielraum, sonst fielen bei 30 von 60 Bildern je Sekunde immer wieder welche aus.
  return Math.max(now - entry.last, wall - entry.wall) >= (early ? every * 0.6 : every - 4);
}

function frame(now) {
  raf = 0;
  if (document.hidden) return;   // visibilitychange weckt wieder
  const wall = performance.now();
  const work = [...tickers].some((entry) => entry.visible && due(entry, now, wall))
    || [...scenes.values()].some((entry) => wantsFrame(entry, now) && (entry.dirty || due(entry, now, wall)));
  for (const entry of [...tickers]) {
    if (!entry.visible || !due(entry, now, wall, work)) continue;
    const dt = entry.last ? Math.max(0, Math.min(250, now - entry.last)) : 0;
    entry.last = now; entry.wall = wall;
    guard(() => entry.fn(now, dt), () => tickers.delete(entry));
  }
  for (const entry of [...scenes.values()]) {
    if (!wantsFrame(entry, now) || (!entry.dirty && !due(entry, now, wall, work))) continue;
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
  entry.fit?.();
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  entry.last = now;
  entry.wall = performance.now();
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
  painting = entry;
  try { entry.draw({ x, w, h, dpr, now: still ? 0 : now, age, grow: 1 - (1 - part) ** 3, still, print: printing, colors: colors() }); } finally { painting = null; }
}

export function scene(canvas, { draw, animate = false, fps = 60, fit = null }) {
  watch();
  let entry = scenes.get(canvas);
  if (entry) Object.assign(entry, { draw, animate, fps, fit });
  else {
    entry = { element: canvas, draw, animate, fps, fit, images: new Set(), dirty: true, failed: false, born: null, grown: false, last: 0, wall: 0, visible: !sight };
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
  const entry = scenes.get(canvas);
  scenes.delete(canvas);
  if (![...tickers].some((entry) => entry.element === canvas)) sight?.unobserve(canvas);
  sizes?.unobserve(canvas);
  if (!canvas.isConnected) for (const image of [...(entry?.images || []), canvas]) discard(image);
}

export function ticker(fn, { element = null, fps = 60 } = {}) {
  watch();
  const entry = { fn, element, fps, last: 0, wall: 0, visible: !(element && sight) };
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
