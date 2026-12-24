// Zeitfluss der Übersicht: Quellen → 24-Stunden-Ring mit Uhr → Geräte. Zwei Zeichenflächen übereinander (motion.js):
//   unten  Ring und Leitungen. Der Ring ist vorberechnet (offscreen) und wird nur bei neuen Daten, neuer Größe oder
//          neuem Thema gebaut; gezeichnet wird diese Fläche nur, wenn sich etwas ändert oder die Zeitmarke wandert.
//   oben   Teilchen, Sekundenbogen und Puls – das Einzige, was in jedem Bild neu entsteht.
// Teilchen gibt es nur auf Leitungen mit Messung (sourceLine) bzw. bei Geräten, die wirklich fragen; ihr Abstand ist der
// echte Abfrageabstand, FLOW_SPEEDUP-mal schneller. Ohne Verbindung zum Server steht alles still. Beim Blick zurück stehen die Geräte still: Für sie gibt es keinen Verlauf.
import { el, isNum, sourceLabel, fmtSeconds, serverTime } from "./util.js";
import { scene, offscreen, discard, put, isStill, isStale } from "./motion.js";
import { t as tr } from "./i18n.js";
import { answers, sourceLine, flowGap, flowParts, runsOf, scaleOf } from "./daymodel.js";
import { clientHref, fmtOffset } from "./pages/clientdetail.js";
import { hasMeasurement } from "./pages/sources.js";

// Ab SIDES stehen Quellen und Geräte links und rechts, ab WIDE mit breiteren Knoten (wie app.css, @container).
const SIDES = 640;
// Vor iPadOS 16 gibt es kein @container: Dann setzt fit() die Klasse .flow-sides, und es bleibt bei den schmaleren Knoten.
const QUERIES = globalThis.CSS?.supports?.("container-type: inline-size") ?? true;
const WIDE = QUERIES ? 860 : Infinity;
const nodeWidth = (w) => (w >= WIDE ? 172 : 142);   // Breite der Knoten plus Abstand (px)
export const MAX_NODES = 7;
const TAU = Math.PI * 2;
// Rund um den Ring, vom Rand R aus: Ereigniszeichen und weiter außen die Stunden. So berühren sie sich nie (h / 2 − 28 im Radius).
const EVENT = 10;
const LABEL = 21;
const MARK = 5;        // halbe Breite eines Ereigniszeichens
const angle = (minute) => (minute / 1440) * TAU - Math.PI / 2;
const slow = () => (globalThis.navigator?.hardwareConcurrency || 8) <= 4;

function radius(w, h) {
  return Math.max(60, Math.min(h / 2 - 28, w / 2 - (w >= WIDE ? nodeWidth(w) + 60 : w >= SIDES ? nodeWidth(w) + 44 : LABEL + 10), 246));
}

/** Zeichnung des Rings (ohne Zeitmarke): fünf Spuren, von außen Zustand, GPS, Anfragen, Temperatur, Abweichung. */
export function paintRing(x, w, h, C, model) {
  const cx = w / 2; const cy = h / 2; const R = radius(w, h);
  const step = TAU / 288;
  const arc = (i, j, r, width, color, alpha = 1) => {
    x.globalAlpha = alpha; x.strokeStyle = color; x.lineWidth = width;
    x.beginPath(); x.arc(cx, cy, r, angle(model.minutes[i]), angle(model.minutes[i]) + (j - i) * step - 0.004); x.stroke();
  };
  // Läufe nicht über die Zeitumstellung hinweg: Dort springt die Ortszeit.
  const jump = (i) => i > 0 && Math.abs(((model.minutes[i] - model.minutes[i - 1] + 1440) % 1440) - 5) > 1;
  const runs = (test) => runsOf(model.count, test).flatMap(([from, to]) => {
    const cuts = [from];
    for (let i = from + 1; i < to; i += 1) if (jump(i)) cuts.push(i);
    return cuts.map((c, n) => [c, cuts[n + 1] ?? to]);
  });
  const { snr, fix, rate, temp, offset } = model.series;

  // Gerüst: feine Kreise und Stunden, damit auch ein fast leerer Ring lesbar ist.
  x.strokeStyle = C.border;
  for (const r of [R - 1, R - 11, R * 0.7, R * 0.56]) { x.globalAlpha = 0.55; x.lineWidth = 1; x.beginPath(); x.arc(cx, cy, r, 0, TAU); x.stroke(); }
  for (let hour = 0; hour < 24; hour += 1) {
    const a = angle(hour * 60); const long = hour % 6 === 0;
    x.globalAlpha = long ? 0.9 : 0.5; x.lineWidth = long ? 1.6 : 1; x.beginPath();
    x.moveTo(cx + Math.cos(a) * (R + 3), cy + Math.sin(a) * (R + 3));
    x.lineTo(cx + Math.cos(a) * (R + (long ? 9 : 6)), cy + Math.sin(a) * (R + (long ? 9 : 6))); x.stroke();
  }

  // Zustand: dünn, wenn alles stimmt, dicker bei Abweichungen – nicht nur an der Farbe zu erkennen.
  for (const code of "gwch") {
    const color = { g: C.good, w: C.warn, c: C.crit, h: C.info }[code];
    for (const [i, j] of runs((n) => model.states[n] === code)) arc(i, j, R - 1, code === "g" ? 2 : 6, color, code === "g" && !C.strong ? 0.55 : 1);
  }
  if (fix.some(isNum)) {
    const s = scaleOf(snr, { minSpan: 8 });
    for (let i = 0; i < model.count; i += 1) {
      if (fix[i] === 1) arc(i, i + 1, R - 12, 9, C.accent, s && isNum(snr[i]) ? 0.45 + 0.55 * clamp((snr[i] - s.lo) / (s.hi - s.lo)) : 0.45);
    }
    for (const [i, j] of runs((n) => fix[n] === 0)) arc(i, j, R - 12, 2.5, C.warn);
  }
  const r = scaleOf(rate, { zero: true, minSpan: 1 });
  if (r) {
    const base = R * 0.71; const room = R - 22 - base;
    x.strokeStyle = C.dev; x.lineWidth = Math.max(1.4, R * 0.0105); x.lineCap = "round";
    for (let i = 0; i < model.count; i += 1) {
      if (!isNum(rate[i])) continue;
      const a = angle(model.minutes[i] + 2.5); const r1 = base + Math.max(1, clamp(rate[i] / r.hi) * room);
      x.globalAlpha = 0.45 + 0.45 * clamp(rate[i] / r.hi);
      x.beginPath(); x.moveTo(cx + Math.cos(a) * base, cy + Math.sin(a) * base); x.lineTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1); x.stroke();
    }
    x.lineCap = "butt";
  }
  const heat = scaleOf(temp, { minSpan: 2 });
  if (heat) for (let i = 0; i < model.count; i += 1) if (isNum(temp[i])) arc(i, i + 1, R * 0.66, 5, C.hot, 0.14 + 0.86 * clamp((temp[i] - heat.lo) / (heat.hi - heat.lo)));
  const dev = scaleOf(offset.map((v) => (isNum(v) ? Math.abs(v) : null)), { zero: true });
  if (dev) {
    x.strokeStyle = C.ink; x.lineWidth = 1.7; x.lineJoin = "round"; x.globalAlpha = 0.95;
    for (const [i, j] of runs((n) => isNum(offset[n]))) {
      x.beginPath();
      for (let n = i; n < j; n += 1) {
        const a = angle(model.minutes[n] + 2.5); const at = R * (0.56 + 0.058 * Math.max(-1.15, Math.min(1.15, offset[n] / dev.hi)));
        if (n === i) x.moveTo(cx + Math.cos(a) * at, cy + Math.sin(a) * at); else x.lineTo(cx + Math.cos(a) * at, cy + Math.sin(a) * at);
      }
      x.stroke();
    }
  }
  // Ereignisse: kleine Rauten am Rand, mit Saum gegen die Leitungen darunter.
  x.globalAlpha = 1; x.lineWidth = 3; x.lineJoin = "miter"; x.strokeStyle = C.bg;
  for (const event of eventMarks(model, R + EVENT)) {
    const a = angle(event.minute); const px = cx + Math.cos(a) * (R + EVENT); const py = cy + Math.sin(a) * (R + EVENT);
    x.fillStyle = event.level === "crit" ? C.crit : event.level === "warn" ? C.warn : C.ink2;
    x.beginPath(); x.moveTo(px, py - MARK); x.lineTo(px + MARK, py); x.lineTo(px, py + MARK); x.lineTo(px - MARK, py); x.closePath(); x.stroke(); x.fill();
  }
  x.globalAlpha = 1;
}

/**
 * Zeichen am Ring: Ereignisse, die sich dort überdecken würden, teilen sich eines – an der Stelle und in der Farbe des
 * schwersten. Einzeln stehen sie in der Tageskarte und in der Zeitleiste. Rückgabe: [{ minute, level, count }].
 */
export function eventMarks(model, r) {
  const need = ((2 * MARK + 2) / (TAU * r)) * 1440;   // Mindestabstand in Minuten
  const weight = (e) => (e.level === "crit" ? 2 : e.level === "warn" ? 1 : 0);
  const apart = (a, b) => { const d = Math.abs(a - b) % 1440; return Math.min(d, 1440 - d); };
  const marks = [];
  const list = model.events.map((e) => ({ minute: model.minutes[e.slot] + 2.5, level: e.level }));
  for (const event of list.sort((a, b) => weight(b) - weight(a))) {
    const near = marks.find((m) => apart(m.minute, event.minute) < need);
    if (near) near.count += 1; else marks.push({ ...event, count: 1 });
  }
  return marks;
}

const clamp = (v) => Math.max(0, Math.min(1, v));

/** Leitungen beider Seiten mit Geometrie für eine Fläche. Schmal: keine. */
export function lines(w, h, sources, devices) {
  if (w < SIDES) return [];
  const cx = w / 2; const cy = h / 2; const R = radius(w, h);
  const side = (list, left) => list.map((node, i) => {
    const y = ((i + 0.5) / list.length) * h;
    const tilt = ((cy - y) / h) * 1.5;
    const a = left ? Math.PI + tilt : -tilt;
    const x0 = left ? nodeWidth(w) - 12 : w - nodeWidth(w) + 12;
    // Senkrecht auf den Ringrand: Der zweite Stützpunkt liegt in Verlängerung des Radius.
    const x1 = cx + Math.cos(a) * R; const y1 = cy + Math.sin(a) * R; const reach = Math.abs(x1 - x0) * 0.5;
    const line = { node, left, i, x0, y0: y, x1, y1, ax: (x0 + x1) / 2, bx: x1 + Math.cos(a) * reach, by: y1 + Math.sin(a) * reach };
    return { ...line, dash: dashes(line) };
  });
  return [...side(sources, true), ...side(devices, false)];
}

function along(line, t) {
  const u = 1 - t; const a = u * u * u; const b = 3 * u * u * t; const c = 3 * u * t * t; const d = t * t * t;
  return [a * line.x0 + b * line.ax + c * line.bx + d * line.x1, (a + b) * line.y0 + c * line.by + d * line.y1];
}

// Strichmuster (etwa 4 an, 7 aus), das mit einem Strich beginnt und mit einem Strich am Ring endet.
function dashes(line) {
  let length = 0; let [px, py] = [line.x0, line.y0];
  for (let k = 1; k <= 24; k += 1) { const [x, y] = along(line, k / 24); length += Math.hypot(x - px, y - py); px = x; py = y; }
  const unit = length / (Math.max(1, Math.round((length - 4) / 11)) * 11 + 4);
  return [4 * unit, 7 * unit];
}

/** Zeitfluss anlegen. Rückgabe: { node, update(state), mark(i) }; state: siehe dayview.js. */
export function createFlow({ onSelect }) {
  const base = el("canvas", { class: "flow-canvas", role: "img" });
  const top = el("canvas", { class: "flow-canvas flow-canvas-top", "aria-hidden": "true" });
  const left = el("ul", { class: "flow-nodes flow-left", "aria-label": tr("pages.flow.from") });
  const right = el("ul", { class: "flow-nodes flow-right", "aria-label": tr("pages.flow.to") });
  const hm = el("div", { class: "flow-time" });
  const sec = el("div", { class: "flow-seconds" });
  const say = el("div", { class: "flow-verdict" });
  const legend = el("ul", { class: "flow-legend", "aria-label": tr("pages.flow.legend") });
  const facts = el("div", { class: "flow-facts" });
  const values = el("dl", { class: "flow-values" });
  const stage = el("div", { class: "flow-stage" }, base, top, left, right, el("div", { class: "flow-center" }, hm, sec, say));
  const node = el("section", { class: "flow", "aria-label": tr("pages.flow.title") },
    el("div", { class: "flow-cols", "aria-hidden": "true" }, el("span", { text: tr("pages.flow.from") }), el("span", { text: tr("pages.flow.to") })),
    stage, values, facts, legend);

  let state = { model: null, sources: [], devices: [], index: null, selected: null, tone: "muted", verdict: "" };
  let ring = null;   // vorberechneter Ring und wofür er gilt
  let drawBase = null; let drawTop = null;

  const lineOf = (line) => {
    if (!line.left) {
      const d = line.node;
      const quiet = d.quiet || state.index !== null;
      return { tone: d.bad ? "warn" : quiet ? "border" : "dev", width: d.more ? 2.5 : Math.min(7, 1.5 + 5.5 * Math.sqrt(d.share || 0)), flows: !quiet };
    }
    return sourceLine(sourceState(line.node));
  };
  const sourceState = (source) => (state.index === null ? source.now
    : state.model?.sources[source.name]?.states[state.index] || " ");
  const dimmed = (line) => line.left && state.selected && state.selected !== line.node.name;

  const fit = () => node.classList.toggle("flow-sides", node.clientWidth >= SIDES);

  function paintBase(f) {
    const { x, w, h, colors: C, grow } = f;
    const cx = w / 2; const cy = h / 2; const R = radius(w, h);
    for (const line of geometry(w, h)) {
      const look = lineOf(line); const dim = dimmed(line);
      x.strokeStyle = C[look.tone]; x.setLineDash(look.dash ? line.dash : []);
      for (const [width, alpha] of look.flows ? [[look.width + 6, 0.08], [look.width, C.strong ? 0.5 : 0.34]] : [[look.width, C.strong ? 1 : 0.6]]) {
        x.lineWidth = width; x.globalAlpha = alpha * (dim ? 0.3 : 1) * grow;
        x.beginPath(); x.moveTo(line.x0, line.y0); x.bezierCurveTo(line.ax, line.y0, line.bx, line.by, line.x1, line.y1); x.stroke();
      }
    }
    x.setLineDash([]); x.globalAlpha = 1;
    const { model } = state;
    if (!model) {
      x.strokeStyle = C.border; x.lineWidth = 9; x.beginPath(); x.arc(cx, cy, R - 12, 0, TAU); x.stroke();
      return;
    }
    if (!ring?.image.width || ring.model !== model || ring.w !== w || ring.h !== h || ring.dpr !== f.dpr || ring.colors !== C) {
      discard(ring?.image);
      ring = { model, w, h, dpr: f.dpr, colors: C, image: offscreen(w, h, f.dpr, (o) => paintRing(o, w, h, C, model)) };
    }
    const from = angle(model.minutes[0]);
    if (grow < 1) {   // Aufbau: vom ältesten Wert im Uhrzeigersinn bis jetzt
      x.save(); x.beginPath(); x.moveTo(cx, cy); x.arc(cx, cy, R + 24, from, from + TAU * grow); x.closePath(); x.clip();
      x.drawImage(ring.image, 0, 0, w, h); x.restore();
    } else x.drawImage(ring.image, 0, 0, w, h);
    // Zeitmarke mit Schweif
    const i = state.index ?? model.count - 1;
    const a = grow < 1 && state.index === null ? from + TAU * grow : angle(model.minutes[i] + 2.5);
    if (!f.print && typeof x.createConicGradient === "function") {   // auf Papier käme der Schweif deckend an
      const sweep = x.createConicGradient(a - 0.7, cx, cy);
      sweep.addColorStop(0, "transparent"); sweep.addColorStop(0.7 / TAU, C.accent); sweep.addColorStop(0.7 / TAU + 0.0001, "transparent");
      x.globalAlpha = 0.2; x.fillStyle = sweep; x.beginPath(); x.arc(cx, cy, R + 2, a - 0.7, a); x.arc(cx, cy, R * 0.5, a, a - 0.7, true); x.closePath(); x.fill();
    }
    x.globalAlpha = 1; x.strokeStyle = C.ink; x.lineWidth = 3; x.lineCap = "round"; x.beginPath();
    x.moveTo(cx + Math.cos(a) * R * 0.5, cy + Math.sin(a) * R * 0.5); x.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R); x.stroke();
    x.lineCap = "butt"; x.fillStyle = C.ink; x.beginPath(); x.arc(cx + Math.cos(a) * R, cy + Math.sin(a) * R, 5.5, 0, TAU); x.fill();
    if (w >= 330) {
      x.font = `500 12px ${getComputedStyle(node).fontFamily}`; x.textAlign = "center"; x.textBaseline = "middle"; x.lineWidth = 4; x.lineJoin = "round";
      for (const hour of [0, 6, 12, 18]) {
        const t = angle(hour * 60); const px = cx + Math.cos(t) * (R + LABEL + 3);   // seitlich braucht „18“ mehr Platz
        // Eine Leitung genau auf 6 oder 18 Uhr: Die Zahl steht darunter.
        const crossed = hour % 12 && geometry(w, h).some((line) => line.left === (hour === 18) && Math.abs(line.y1 - cy) < 12);
        const py = cy + Math.sin(t) * (R + LABEL) + (crossed ? 16 : 0);
        x.strokeStyle = C.bg; x.strokeText(String(hour), px, py); x.fillStyle = C.muted; x.fillText(String(hour), px, py);
      }
    }
  }

  function paintTop(f) {
    const { x, w, h, now, colors: C, still } = f;
    if (still || isStale()) return;   // ohne Verbindung weiß niemand, ob noch gemessen oder gefragt wird
    const cx = w / 2; const cy = h / 2; const R = radius(w, h);
    for (const line of geometry(w, h)) {
      const look = lineOf(line);
      if (!look.flows) continue;
      const gap = flowGap(line.node.interval);
      x.fillStyle = C[look.tone]; const size = line.left ? 3.1 : 2.6; const dim = dimmed(line);
      for (const p of flowParts(now, gap, line.i * 470)) {
        const [px, py] = along(line, line.left ? p : 1 - p);
        x.globalAlpha = Math.min(1, Math.sin(p * Math.PI) * 2.2) * (dim ? 0.15 : 1);
        x.beginPath(); x.arc(px, py, size, 0, TAU); x.fill();
      }
    }
    if (state.index !== null) return;
    // Im Takt der Serverzeit: Sekundenbogen und ein Puls je Sekunde.
    const time = serverTime(); const part = time % 1; const second = ((time % 60) / 60) * TAU;
    x.strokeStyle = C[state.tone] || C.accent; x.lineWidth = 2;
    x.globalAlpha = 0.9; x.beginPath(); x.arc(cx, cy, R * 0.485, -Math.PI / 2, second - Math.PI / 2); x.stroke();
    if (state.tone !== "muted") { x.globalAlpha = (1 - part) * 0.4; x.beginPath(); x.arc(cx, cy, R * (0.485 + part * 0.515), 0, TAU); x.stroke(); }
  }
  // Geometrie der Leitungen je Größe und Liste nur einmal rechnen.
  let geo = null;
  const geometry = (w, h) => {
    if (!geo || geo.w !== w || geo.h !== h || geo.sources !== state.sources || geo.devices !== state.devices) {
      geo = { w, h, sources: state.sources, devices: state.devices, lines: lines(w, h, state.sources, state.devices) };
    }
    return geo.lines;
  };

  // Knoten: nur neu gebaut, wenn sich die Liste ändert. Zeitmarke und Abspielen (bis 20-mal je Sekunde) tauschen Texte –
  // Fokus und Zeiger bleiben so auf dem Knopf.
  let views = []; let built = "";
  function build() {
    const key = JSON.stringify([state.sources.map((s) => [s.name, s.label, s.more]), state.devices.map((d) => [d.address, d.name, d.more])]);
    if (key === built) return;
    built = key; views = [];
    left.dataset.rows = String(state.sources.length); right.dataset.rows = String(Math.max(1, state.devices.length));   // app.css: Platz für zweizeilige Namen
    const row = (item, i, list, node) => { const li = el("li", {}, node); li.style.top = `${((i + 0.5) / list.length) * 100}%`; return li; };
    const link = (href, id, name, value, shown = name) => el("a", { class: "flow-node", href, title: name, "data-focus-key": `flow:${id}` }, el("span", { class: "flow-name", text: shown }), value);
    const value = () => el("span", { class: "flow-value" });
    left.replaceChildren(...state.sources.map((s, i, list) => {
      const text = value();
      if (s.more) { text.textContent = tr("pages.flow.all_sources"); return row(s, i, list, link("#/quellen", "sources", tr("pages.flow.more_sources", { count: s.more }), text)); }
      const word = el("span", { class: "sr-only" });
      const button = el("button", { type: "button", class: "flow-node", "data-focus-key": `flow-source:${s.name}`, onclick: () => onSelect(s.name) },
        el("span", { class: "flow-name", text: s.label }), text, word);
      views.push({ left: true, name: s.name, node: button, text, word });
      return row(s, i, list, button);
    }));
    const devices = state.devices.length ? state.devices : [{ none: true }];
    right.replaceChildren(...devices.map((d, i, list) => {
      const text = value();
      if (d.none) return row(d, i, list, link("#/clients", "devices", tr("pages.flow.no_devices"), text));
      const node = d.more ? link("#/clients", "devices", tr("pages.flow.more_devices", { count: d.more }), text) : link(clientHref(d.address), d.address, d.name, text, shorten(d.name));
      views.push({ left: false, name: d.more ? "" : d.address, more: d.more, node, text });
      return row(d, i, list, node);
    }));
  }
  function nodes() {
    build();
    for (const view of views) {
      if (view.left) {
        const s = state.sources.find((x) => x.name === view.name && !x.more);
        const look = sourceLine(sourceState(s));
        const offset = state.index === null ? s.offset : state.model?.sources[s.name]?.offsets[state.index];
        const word = tr(`pages.flow.source.${look.state}`);
        view.node.setAttribute("data-tone", look.tone);
        view.node.setAttribute("aria-pressed", state.selected === s.name ? "true" : "false");
        view.node.title = `${s.label}: ${word}`;
        put(view.text, look.flows && isNum(offset) ? fmtSeconds(offset, 2, true) : word);
        put(view.word, `, ${word}`);
      } else {
        const d = state.devices.find((x) => (view.more ? x.more : x.address === view.name));
        const value = view.more ? tr("pages.flow.all_devices") : isNum(d.offset) ? fmtOffset(d.offset) : tr(d.quiet ? "pages.flow.quiet" : "pages.flow.asks");
        view.node.setAttribute("data-tone", d.bad ? "warn" : "dev");
        put(view.text, d.bad ? `! ${value}` : value);
      }
    }
  }

  function tick() {
    if (state.index !== null) return;
    const [h, m, s] = state.clock(serverTime()).split(":");
    put(hm, `${h}:${m}`);
    put(sec, s ?? "");
  }
  // Uhr im Takt der vollen Sekunde, unabhängig von der Zeichenschleife (die ruht bei „weniger Bewegung“).
  let timer = null;
  function beat() {
    clearTimeout(timer);
    if (!node.isConnected) { timer = null; return; }
    tick();
    timer = setTimeout(beat, 1000 - ((serverTime() * 1000) % 1000) + 15);
  }

  return {
    node, facts, legend, values,
    update(next) {
      state = { ...state, ...next };
      base.setAttribute("aria-label", state.summary || tr("pages.flow.title"));
      nodes(); center();
      drawBase = scene(base, { animate: false, draw: paintBase, fit: QUERIES ? null : fit });
      drawTop = scene(top, { animate: !isStill(), fps: slow() ? 30 : 60, draw: paintTop });
    },
    mark(index, texts) {
      state = { ...state, index, ...texts };
      nodes(); center();
      drawBase?.invalidate();
    },
    pick(name) { state = { ...state, selected: name }; nodes(); drawBase?.invalidate(); },
    start: beat,
  };

  function center() {
    node.dataset.tone = state.tone;
    if (state.index === null) tick();
    else { put(hm, state.clock(state.model.start + state.index * state.model.bucket).slice(0, 5)); put(sec, state.day || ""); }
    // Lange Titel (Rechnernamen) kürzen; vollständig stehen sie im Hinweis darüber und in der Beschreibung des Rings.
    put(say, state.verdict.length > 46 ? `${state.verdict.slice(0, 44).trimEnd()}…` : state.verdict);
  }
}

// Gerätenamen unterscheiden sich oft erst am Ende („arbeitszimmer-drucker“, „arbeitszimmer-kamera“): in der Mitte kürzen.
const shorten = (name) => (name.length > 26 ? `${name.slice(0, 12)}…${name.slice(-12)}` : name);

/** Quellen für die linke Seite: höchstens MAX_NODES, genutzte zuerst behalten, Reihenfolge wie in chrony. */
export function flowSources(sources) {
  const list = (sources || []).map((s) => ({ name: s.name, label: sourceLabel(s), now: answers(s) ? s.state || "?" : "?",
    offset: answers(s) && hasMeasurement(s) ? s.offset : null, interval: isNum(s.poll) ? 2 ** s.poll : null }));
  if (list.length <= MAX_NODES) return list;
  const keep = new Set([...list].sort((a, b) => rank(a) - rank(b)).slice(0, MAX_NODES - 1));
  return [...list.filter((s) => keep.has(s)), { name: "", more: list.length - keep.size, now: " ", interval: null }];
}
const rank = (s) => { const i = "*+-~x?".indexOf(s.now); return i < 0 ? 9 : i; };
