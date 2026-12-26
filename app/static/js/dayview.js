// Verbundene Diagramme der Übersicht: Zeitfluss (flow.js), Karte „Ein Tag, alles im Zusammenhang“ und drei Karten zu
// Streuung, Temperatur und Wochenmuster. Alle folgen EINER Zeitmarke, dem gekoppelten Cursor der Diagramme (cursorBus):
// Zeiger, Schieberegler, „Tag abspielen“ und das Band der Zeitleiste setzen sie, jede Fläche zeigt dann denselben
// Zeitpunkt. Ohne Zeitmarke gilt „jetzt“ mit den Werten aus dem Status.
//
// app.js baut die Seite alle paar Sekunden neu. Die Knoten hier bleiben dabei bestehen (ctx.uiState.dayView) und werden
// nur aktualisiert – sonst begänne jede Bewegung von vorn und der Schieberegler verlöre den Griff.
import { el, isNum, fmtNumber, fmtRate, fmtSeconds, fmtPpm, fmtZoned, sourceLabel, serverTime, zoneOffset } from "./util.js";
import { card, errorState, infoButton } from "./ui.js";
import { cursorBus, linkCursor } from "./charts.js";
import { scene, ticker, offscreen, discard, layer, put } from "./motion.js";
import { t as tr, language } from "./i18n.js";
import { icon } from "./icons.js";
import { createFlow, flowSources } from "./flow.js";
import { best, fromResponse, deviceDrift } from "./clocksync.js";
import { useDevices, deviceView, deviceHref } from "./devicemodel.js";
import { answers, dayModel, scaleOf, runsOf, sourcesAt, tempLink, tenDegrees, spreads, spreadRank, ringBars, weekPeak, weekCell,
  flowDevices, axisMarks, quantile } from "./daymodel.js";

export const DAY_URL = "/api/overview/day";
const PLAY_MS = 14000;
const TRAIL = 14;
const SPREAD_ROW = 52;
const SPREAD_AXIS = 20;   // Platz für die Beschriftung der Achse

const pad = (n) => String(n).padStart(2, "0");
/** Uhrzeit „HH:MM:SS“ in Ortszeit des Servers. */
export function clockText(t) {
  const s = Math.floor(((t + zoneOffset(t)) % 86400 + 86400) % 86400);
  return `${pad(Math.floor(s / 3600))}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`;
}
const hhmm = (t) => clockText(t).slice(0, 5);
const celsius = (v) => `${fmtNumber(v, 1, { fixed: true })} °C`;

/** Spuren der Tageskarte; gezeigt wird nur, wozu es Messwerte gibt. */
const TRACKS = [
  { id: "offset", color: "ink", minSpan: 1e-7, format: (v) => fmtSeconds(v, 2, true), zero: true },
  { id: "snr", color: "accent", minSpan: 6, format: (v) => `${fmtNumber(v, 0)} dB-Hz`, fill: true },
  { id: "rate", color: "dev", from0: true, minSpan: 1, format: (v) => `${fmtRate(v)}/min`, bars: true },
  { id: "temp", color: "hot", minSpan: 2, format: celsius, fill: true },
  { id: "freq", color: "ink2", minSpan: 0.01, format: (v) => fmtPpm(v, { digits: 3 }) },
];

export function tracksOf(model) {
  return TRACKS.filter((track) => model.series[track.id]?.some(isNum) || (track.id === "snr" && model.series.fix.some(isNum)))
    .map((track) => ({ ...track, scale: scaleOf(model.series[track.id], { minSpan: track.minSpan, zero: track.from0 }) }));
}

/**
 * Wert einer Spur zur Zeitmarke. „Jetzt“ (index null) gilt nur der Wert aus dem Status: Fehlt er, bleibt die Stelle leer,
 * statt still den letzten 5-Minuten-Abschnitt zu zeigen. Rückgabe: { value, noFix }.
 */
export function trackValue(model, id, index, now) {
  const value = index === null ? now?.[id] : model.series[id][index];
  const fix = index === null ? now?.fix : model.series.fix[index];
  return { value: isNum(value) ? value : null, noFix: id === "snr" && (fix === 0 || fix === false) };
}

/** Satz zur Zeitmarke: Uhrzeit, führende Quelle, erreichbare Quellen, Ereignis in diesen Minuten. */
export function sentence(model, i, names = {}) {
  const at = sourcesAt(model, i);
  const parts = [at.lead ? tr("pages.day.lead", { source: names[at.lead] || at.lead }) : tr(at.known ? "pages.day.no_lead" : "pages.day.no_data")];
  if (at.known) parts.push(tr("pages.day.reachable", { count: at.reachable, total: at.total }));
  const event = model.events.find((e) => e.slot === i) || model.events.find((e) => Math.abs(e.slot - i) === 1);
  return `${tr("pages.day.at", { time: hhmm(model.start + i * model.bucket) })} ${parts.join(", ")}.${event ? ` ${tr("pages.day.event", { title: event.title })}` : ""}`;
}

/** Was der Tag zusammen zeigt: Abweichung mit und ohne GPS-Fix, nur bei je einer halben Stunde Messwerten; sonst null. */
export function gpsEffect(model) {
  const size = { 0: [], 1: [] };
  model.series.fix.forEach((fix, i) => { const v = model.series.offset[i]; if (isNum(fix) && isNum(v)) size[fix].push(Math.abs(v)); });
  if (size[0].length < 6 || size[1].length < 6) return null;
  const mid = (list) => quantile(list.sort((a, b) => a - b), 0.5);
  return { hours: (size[0].length * model.bucket) / 3600, without: mid(size[0]), with: mid(size[1]) };
}

/** Abstand einer Uhr in Alltagsgenauigkeit: „0,3 s“, „1,6 s“, „5 min 20 s“. */
const gapText = (seconds) => (seconds < 1 ? `${fmtNumber(seconds, 1)} s` : fmtSeconds(seconds, 1));

/** Zeile zu Geräten, die falsch gehen: { text, href, all }; null ohne. Positiv = geht vor. answer: GET /api/clients/devices.
 * Gezählt wird wie im Filter „geht falsch“ der Geräteseite, also auch regelmäßig geprüfte Geräte. */
export function wrongLine(answer) {
  const list = (answer?.devices || []).map((device) => ({ device, ...deviceView(device, answer.now) })).filter((d) => d.state === "wrong");
  if (!list.length) return null;
  if (list.length > 1) return { text: tr("pages.flow.wrong.many", { count: fmtNumber(list.length) }), href: "#/clients", all: true };
  const [d] = list;
  return { text: tr(`pages.flow.wrong.${d.offset > 0 ? "ahead" : "behind"}`, { name: d.label, value: gapText(Math.abs(d.offset)) }),
    href: deviceHref(d.device), all: false };
}

/** Satz zur Uhr des Geräts, auf dem die Seite läuft. sync: beste Messung aus clocksync.js (positiv = geht nach) oder null. */
export function deviceLine(sync) {
  const drift = sync ? deviceDrift(sync.offset, sync.accuracy) : null;
  if (!drift || drift.dir === "uncertain") return tr("pages.flow.device.unsure");
  if (drift.tone === "good") return tr("pages.flow.device.ok");
  const text = tr(`pages.flow.device.${drift.dir}`, { value: gapText(drift.abs / 1000) });
  return drift.tone === "crit" ? `${text}. ${tr("pages.flow.device.fix")}` : text;
}

const PROBES = 5;
const PROBE_GAP_MS = 250;
const PROBE_EVERY_MS = 300_000;
const PROBE_TIMEOUT_MS = 4000;

async function probe() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
  // Datum aus Date.now(), Dauer aus performance.now() (feiner als 1 ms), wie clock.js.
  const wall = Date.now(); const from = performance.now();
  try {
    const response = await fetch("/api/v1/time", { cache: "no-store", credentials: "same-origin", signal: controller.signal, headers: { Accept: "application/json" } });
    const took = performance.now() - from;
    return response.ok ? fromResponse(wall, await response.json(), wall + took) : null;
  } catch { return null; } finally { clearTimeout(timer); }
}

/**
 * Uhr dieses Geräts gegen den Server: fünf Proben beim Öffnen, danach alle 5 Minuten. Angestoßen wird das vom Neuaufbau
 * der Seite, der bei verborgenem Tab ruht. Der Wert bleibt hier im Speicher.
 */
function createDevice() {
  const node = el("p", { class: "flow-device" });
  let last = null; let shift = 0; let busy = false; let wanted = false;
  const visible = () => wanted && node.isConnected && !document.hidden;
  // Uhr gestellt oder Gerät aus dem Schlaf geholt: Der alte Wert gilt nicht mehr.
  const due = () => last === null || performance.now() - last >= PROBE_EVERY_MS || Math.abs(Date.now() - performance.now() - shift) > 500;
  async function run() {
    if (busy || !visible() || !due()) return;
    busy = true; last = performance.now(); shift = Date.now() - last;
    const list = [];
    for (let i = 0; i < PROBES && visible(); i += 1) {
      if (i) await new Promise((resolve) => { setTimeout(resolve, PROBE_GAP_MS); });
      if (visible()) list.push(await probe());
    }
    busy = false;
    if (list.length < PROBES) { last = null; return; }   // Seite verlassen: beim nächsten Mal von vorn
    put(node, deviceLine(best(list)));
  }
  return { node, run, want(on) { wanted = on; node.hidden = !on; } };
}

const empty = (name, text) => el("div", { class: "empty-figure" }, icon(name, 30), el("p", { text }));

function setBox(host, node) {
  if (host.firstChild !== node || host.childNodes.length !== 1) host.replaceChildren(node);
}

// --- Karte „Ein Tag“ ------------------------------------------------------------------------------------------
function createDayCard(view) {
  const text = el("p", { class: "day-sentence" });
  const effect = el("p", { class: "day-effect" });
  const values = el("ul", { class: "day-values" });
  const canvas = el("canvas", { class: "day-canvas", role: "img", "data-cursor-link": "" });
  const axis = el("div", { class: "day-axis", "aria-hidden": "true" });
  const range = el("input", { type: "range", class: "day-range", min: "0", step: "1", "data-focus-key": "day-range",
    "aria-label": tr("pages.day.range"), "data-cursor-link": "" });
  const button = el("button", { type: "button", class: "button day-play", "data-focus-key": "day-play", "aria-pressed": "false" });
  const table = el("details", { class: "day-table" });
  const grid = el("div", { class: "day-grid" }, values, el("div", { class: "day-plot" }, canvas, range, axis));
  const legend = el("p", { class: "day-legend" });
  const body = el("div", { class: "day-body" });
  const content = el("div", {}, grid, legend, effect, table);
  const back = el("button", { type: "button", class: "link day-back", "data-focus-key": "day-back", hidden: true, text: tr("pages.day.back") });
  const node = card(tr("pages.day.title"), { help: "overview_day", id: "tag", class: "day-card", actions: button }, el("div", { class: "day-say" }, text, back), body);
  let held = null;   // festgehaltener Zeitpunkt (angehalten, Regler): Die Maus darüber verschiebt ihn nur vorübergehend.
  let rows = []; let tracks = []; let image = null; let draw = null; let tableFor = null; let playing = null;

  const showPlay = () => {
    button.replaceChildren(icon(playing ? "pause" : "play", 18), el("span", { text: tr(playing ? "pages.day.stop" : "pages.day.play") }));
    button.setAttribute("aria-pressed", playing ? "true" : "false");
  };
  const stop = (clear = true) => {
    if (!playing) return;
    playing.stop(); playing = null; showPlay();
    if (clear) cursorBus.clear("day-play");
    else {
      held = view.index === null || !view.model ? null : view.model.mid(view.index);
      back.hidden = held === null;
    }
  };
  const toNow = () => { stop(false); held = null; cursorBus.clear(); };
  const play = () => {
    const { model } = view;
    if (!model) return;
    let at = -1; let part = view.index !== null && view.index < model.count - 6 ? view.index / model.count : 0;
    playing = ticker((_now, dt) => {
      if (!node.isConnected || view.model === null) { stop(); return; }
      part += dt / PLAY_MS;
      if (part >= 1) { stop(); return; }
      const i = Math.floor(part * view.model.count);
      if (i !== at) { at = i; cursorBus.set(view.model.mid(i), "day-play"); }
    }, { fps: 30 });
    showPlay();
  };
  // Anhalten lässt die Zeitmarke stehen; der nächste Klick spielt von dort weiter.
  button.addEventListener("click", () => (playing ? stop(false) : play()));
  back.addEventListener("click", () => { toNow(); range.focus({ preventScroll: true }); });
  showPlay();

  range.addEventListener("input", () => {
    stop(false);
    const i = Number(range.value);
    if (i >= view.model.count - 1) toNow(); else { held = view.model.mid(i); cursorBus.set(held, "day"); }
  });
  const pick = (event) => {
    const box = canvas.getBoundingClientRect();
    if (!view.model || !box.width || (playing && event.type === "pointermove")) return;
    stop(false);
    const i = Math.max(0, Math.min(view.model.count - 1, Math.floor(((event.clientX - box.left) / box.width) * view.model.count)));
    if (event.type === "pointerdown") held = view.model.mid(i);   // Klick oder Tippen hält den Zeitpunkt fest
    cursorBus.set(view.model.mid(i), "day", false, event.pointerType === "mouse");
  };
  canvas.addEventListener("pointermove", pick);
  canvas.addEventListener("pointerdown", pick);
  canvas.addEventListener("pointerleave", (event) => {
    if (event.pointerType !== "mouse" || playing) return;
    if (held === null) cursorBus.clear("day"); else cursorBus.set(held, "day-hold");
  });

  function paint(f) {
    const { x, w, h, colors: C } = f; const { model } = view;
    if (!model || !tracks.length) return;
    placeAxis(model, w);
    const X = (i) => (i / model.count) * w;
    // Schmal fehlt die Spalte „von … bis“: Dann steht der höchste Wert in jeder Kurve. Auf Papier bleibt sie (app.css).
    const font = !f.print && narrow() ? getComputedStyle(canvas).fontFamily : null;
    if (!image?.node.width || image.model !== model || image.w !== w || image.h !== h || image.dpr !== f.dpr || image.colors !== C || image.font !== font) {
      discard(image?.node);
      image = { model, w, h, dpr: f.dpr, colors: C, font, node: offscreen(w, h, f.dpr, (o) => paintTracks(o, w, h, C, model, tracks, font)) };
    }
    const shown = w * f.grow;
    x.save(); x.beginPath(); x.rect(0, 0, shown, h); x.clip(); x.drawImage(image.node, 0, 0, w, h); x.restore();
    const i = view.index ?? model.count - 1; const px = Math.min(shown, X(i + 0.5));
    if (view.index !== null) { x.fillStyle = C.band; x.fillRect(Math.max(0, px - 26), 0, 26, h); }
    x.fillStyle = C.ink; x.fillRect(px - 1, 0, 2, h);
    tracks.forEach((track, n) => {
      const { value, noFix } = trackValue(model, track.id, view.index, view.now);
      if (value === null || noFix || !track.scale) return;
      const y = trackY(track, n, h / tracks.length, value, font ? HEAD : undefined); const dot = Math.max(7, Math.min(w - 7, px));   // am Rand ganz sichtbar
      x.fillStyle = C.surface; x.beginPath(); x.arc(dot, y, 7, 0, 7); x.fill();
      x.fillStyle = C[track.color]; x.beginPath(); x.arc(dot, y, 4.5, 0, 7); x.fill();
    });
  }

  // Uhrzeiten unter der Karte; welche passen, hängt von der Breite ab.
  let placed = null;
  function placeAxis(model, w) {
    if (placed?.model === model && placed.w === w) return;
    placed = { model, w };
    axis.replaceChildren(...axisMarks(model.hours, w).map((mark) => {
      const label = el("span", { text: hhmm(mark.t) }); label.style.left = `${mark.part * 100}%`; return label;
    }), el("span", { class: "day-now", text: tr("pages.timeline.now") }));
  }

  return {
    node, stop,
    playing: () => Boolean(playing),
    update(error) {
      const { model } = view;
      const enough = model && model.measured >= 3;
      button.hidden = !enough;
      text.hidden = !enough;
      if (!enough) {
        stop();
        setBox(body, error ? errorState(error, tr("pages.day.what")) : empty("overview", tr(model ? "pages.day.few" : "pages.day.loading")));
        return;
      }
      setBox(body, content);
      tracks = tracksOf(model);
      node.style.setProperty("--tracks", String(tracks.length));
      rows = tracks.map((track) => {
        const now = el("span", { class: "day-value" });
        const s = track.scale;
        return { track, now, li: el("li", { "data-track": track.id }, el("span", { class: "day-label", text: tr(`pages.day.track.${track.id}`) }), now,
          s ? el("span", { class: "day-span", text: tr("pages.day.span", { from: track.format(s.min), to: track.format(s.max) }) }) : null) };
      });
      values.replaceChildren(...rows.map((r) => r.li));
      range.max = String(model.count - 1);
      legend.textContent = [tr("pages.day.legend.event"), model.series.fix.includes(0) ? tr("pages.day.legend.no_fix") : null].filter(Boolean).join(" · ");
      const e = gpsEffect(model);
      effect.hidden = !e;
      if (e) effect.textContent = tr("pages.day.gps_effect", { hours: fmtNumber(e.hours, 1), without: fmtSeconds(e.without), with: fmtSeconds(e.with) });
      if (tableFor !== model) { tableFor = model; fillTable(table, model, tracks, view.names); }
      canvas.setAttribute("aria-label", tr("pages.day.canvas", { list: tracks.map((track) => tr(`pages.day.track.${track.id}`)).join(", ") }));
      draw = scene(canvas, { draw: paint });
    },
    mark() {
      const { model } = view;
      if (!model || !rows.length) return;
      const i = view.index ?? model.count - 1;
      for (const { track, now } of rows) {
        const { value, noFix } = trackValue(model, track.id, view.index, view.now);
        put(now, noFix ? tr("pages.day.no_fix") : value === null ? "–" : track.format(value));
      }
      if (view.index === null) held = null;
      back.hidden = held === null || Boolean(playing);
      put(text, view.index === null ? view.live : sentence(model, i, view.names));
      range.value = String(i);
      range.setAttribute("aria-valuetext", view.index === null ? tr("pages.timeline.now") : text.textContent);
      draw?.invalidate();
    },
  };
}

const HEAD = 24;   // Platz über der Kurve für den höchsten Wert (px)
const narrow = () => globalThis.window?.matchMedia?.("(max-width: 760px)")?.matches === true;

function trackY(track, n, height, v, head = 11) {
  const { lo, hi } = track.scale;
  const part = Math.max(-0.06, Math.min(1.06, (v - lo) / (hi - lo)));
  return n * height + height - 9 - part * (height - 9 - head);
}

// Höchster Wert über seiner Stelle in der Kurve; der Hintergrund hält Ereignisstriche fern.
function paintPeak(x, w, C, model, track, top, font) {
  const text = track.format(track.scale.max); const at = model.series[track.id].indexOf(track.scale.max);
  x.font = `600 11.5px ${font}`; x.textAlign = "left"; x.textBaseline = "middle";
  const wide = x.measureText(text).width + 8;
  const left = Math.max(0, Math.min(w - wide - 4, ((at + 0.5) / model.count) * w - wide / 2));
  x.fillStyle = C.surface; x.fillRect(left, top + 3, wide, 15);
  x.fillStyle = C.ink2; x.fillText(text, left + 4, top + 11);
}

/** font: Schrift für den höchsten Wert je Kurve, null = ohne. */
function paintTracks(x, w, h, C, model, tracks, font) {
  const Y = (track, n, height, v) => trackY(track, n, height, v, font ? HEAD : undefined);
  const height = h / tracks.length; const X = (i) => ((i + 0.5) / model.count) * w;
  for (const [i, j] of runsOf(model.count, (n) => "wc".includes(model.states[n]))) {
    x.globalAlpha = 0.1; x.fillStyle = model.states[i] === "c" ? C.crit : C.warn; x.fillRect((i / model.count) * w, 0, ((j - i) / model.count) * w, h);
  }
  x.globalAlpha = 1; x.strokeStyle = C.border; x.lineWidth = 1;   // Mitternacht
  for (const { hour, part } of model.hours) if (hour === 0) { x.beginPath(); x.moveTo(part * w, 0); x.lineTo(part * w, h); x.stroke(); }
  x.setLineDash([2, 5]); x.lineWidth = 1.2;
  for (const event of model.events) {
    x.strokeStyle = event.level === "warn" ? C.warn : event.level === "crit" ? C.crit : C.muted;
    x.beginPath(); x.moveTo(X(event.slot), 0); x.lineTo(X(event.slot), h); x.stroke();
  }
  x.setLineDash([]);
  tracks.forEach((track, n) => {
    const values = model.series[track.id]; const floor = (n + 1) * height - 8;
    x.strokeStyle = C.border; x.lineWidth = 1; x.globalAlpha = 0.6;
    x.beginPath(); x.moveTo(0, (n + 1) * height - 0.5); x.lineTo(w, (n + 1) * height - 0.5); x.stroke(); x.globalAlpha = 1;
    if (track.id === "snr") {   // Fix verloren: gestrichelte Grundlinie statt eines erfundenen Werts
      x.strokeStyle = C.warn; x.lineWidth = 2.5; x.setLineDash([5, 4]);
      for (const [i, j] of runsOf(model.count, (k) => model.series.fix[k] === 0)) { x.beginPath(); x.moveTo((i / model.count) * w, floor); x.lineTo((j / model.count) * w, floor); x.stroke(); }
      x.setLineDash([]);
    }
    if (!track.scale) return;
    if (track.zero && track.scale.lo < 0 && track.scale.hi > 0) {
      x.strokeStyle = C.border; x.setLineDash([3, 4]); x.beginPath(); x.moveTo(0, Y(track, n, height, 0)); x.lineTo(w, Y(track, n, height, 0)); x.stroke(); x.setLineDash([]);
    }
    if (track.bars) {
      x.fillStyle = C[track.color]; x.globalAlpha = 0.75; const step = w / model.count;
      values.forEach((v, i) => { if (isNum(v)) { const y = Y(track, n, height, v); x.fillRect(i * step, y, Math.max(1, step - 0.7), Math.max(1, floor - y)); } });
      x.globalAlpha = 1;
      return;
    }
    x.strokeStyle = C[track.color]; x.fillStyle = C[track.color]; x.lineWidth = 2; x.lineJoin = "round"; x.lineCap = "round";
    for (const [i, j] of runsOf(model.count, (k) => isNum(values[k]))) {
      const line = () => { for (let k = i; k < j; k += 1) { const y = Y(track, n, height, values[k]); if (k === i) x.moveTo(X(k), y); else x.lineTo(X(k), y); } };
      x.beginPath(); line();
      if (j - i === 1) x.lineTo(X(i) + 0.1, Y(track, n, height, values[i]));
      x.stroke();
      if (track.fill && j - i > 1) { x.lineTo(X(j - 1), floor); x.lineTo(X(i), floor); x.closePath(); x.globalAlpha = 0.13; x.fill(); x.globalAlpha = 1; }
    }
  });
  if (font) tracks.forEach((track, n) => { if (track.scale) paintPeak(x, w, C, model, track, n * height, font); });
}

// Dieselben Werte als Tabelle, stundenweise (Mittel der Abschnitte).
function fillTable(host, model, tracks, names) {
  const step = 12;
  const lines = [];
  for (let i = 0; i < model.count; i += step) {
    const mean = (id) => { const list = model.series[id].slice(i, i + step).filter(isNum); return list.length ? list.reduce((a, b) => a + b, 0) / list.length : null; };
    const leads = new Map();
    for (let k = i; k < i + step; k += 1) { const { lead } = sourcesAt(model, k); if (lead) leads.set(lead, (leads.get(lead) || 0) + 1); }
    const lead = [...leads].sort((a, b) => b[1] - a[1])[0]?.[0];
    lines.push(el("tr", {}, el("th", { scope: "row", text: hhmm(model.start + i * model.bucket) }),
      el("td", { text: lead ? names[lead] || lead : "–" }),
      tracks.map((track) => { const v = mean(track.id); return el("td", { text: isNum(v) ? track.format(v) : "–" }); })));
  }
  host.replaceChildren(el("summary", { text: tr("pages.day.table"), "data-focus-key": "day-table" }), el("div", { class: "table-wrap" }, el("table", {},
    el("thead", {}, el("tr", {}, [tr("pages.day.hour"), tr("pages.day.source"), ...tracks.map((track) => tr(`pages.day.track.${track.id}`))]
      .map((label) => el("th", { scope: "col", text: label })))), el("tbody", {}, lines))));
}

// --- Drei Karten ----------------------------------------------------------------------------------------------
function figureCard(help, id) {
  const title = card("", { help, id, class: "day-figure" });
  const head = title.querySelector?.("h2");
  const line = el("p", { class: "figure-line" }); const box = el("div", { class: "figure-box" }); const note = el("p", { class: "figure-note" });
  title.append(line, box, note);
  return { node: title, line, box, note, name(text) { if (head) head.textContent = text; } };
}

function createSpread(view, onSelect) {
  const frame = figureCard("overview_spread", "streuung");
  const canvas = el("canvas", { class: "figure-canvas spread-canvas", role: "img" });
  let data = null; let from = null; let draw = null; const still = layer();
  canvas.addEventListener("click", (event) => {
    const row = data?.rows[Math.floor((event.clientY - canvas.getBoundingClientRect().top) / SPREAD_ROW)];
    if (row) onSelect(row.name);
  });
  const gone = (name) => view.sources.find((s) => s.name === name)?.now === "?";
  // Kurven und Beschriftung liegen fest; mit der Zeitmarke wandert nur der Punkt je Quelle.
  const paint = (f) => {
    const { x, w, colors: C } = f; const mid = w / 2; const half = w / 2 - 4;
    still(f, [data, view.sources, view.selected], (o) => paintRows(o, w, C, f.grow));
    data.rows.forEach((row, n) => {
      const at = view.index === null ? view.sources.find((s) => s.name === row.name)?.offset : view.model.sources[row.name]?.offsets[view.index];
      if (!isNum(at) || row.outside || !row.enough) return;
      const base = (n + 1) * SPREAD_ROW - 5; const px = mid + Math.max(-1, Math.min(1, at / data.limit)) * half;
      x.globalAlpha = view.selected && view.selected !== row.name ? 0.35 : 1;
      x.fillStyle = C.surface; x.beginPath(); x.arc(px, base, 6, 0, 7); x.fill(); x.fillStyle = C.ink; x.beginPath(); x.arc(px, base, 4, 0, 7); x.fill();
    });
    x.globalAlpha = 1;
  };
  const paintRows = (x, w, C, grow) => {
    const font = getComputedStyle(canvas).fontFamily; const mid = w / 2; const half = w / 2 - 4;
    x.strokeStyle = C.border; x.lineWidth = 1; x.setLineDash([3, 4]); x.beginPath(); x.moveTo(mid, 14); x.lineTo(mid, data.rows.length * SPREAD_ROW); x.stroke(); x.setLineDash([]);
    data.rows.forEach((row, n) => {
      const base = (n + 1) * SPREAD_ROW - 5; const chosen = view.selected === row.name; const dim = view.selected && !chosen;
      const state = view.sources.find((s) => s.name === row.name)?.now || "?";
      const color = "*+".includes(state) ? C.accent : C.dev; const curve = dim || state === "?" ? 0.35 : 1;
      x.globalAlpha = dim ? 0.35 : 1;
      x.strokeStyle = C.border; x.lineWidth = 1; x.beginPath(); x.moveTo(4, base); x.lineTo(w - 4, base); x.stroke();
      if (row.curve) {
        x.globalAlpha = curve;
        const tall = (SPREAD_ROW - 24) * grow;
        x.beginPath(); row.curve.forEach((v, k) => { const px = mid - half + (k / (row.curve.length - 1)) * 2 * half; if (k) x.lineTo(px, base - v * tall); else x.moveTo(px, base - v * tall); });
        x.strokeStyle = color; x.lineWidth = chosen ? 2.6 : 1.8; x.stroke();
        x.lineTo(mid + half, base); x.lineTo(mid - half, base); x.closePath(); x.fillStyle = color; x.globalAlpha *= 0.22; x.fill();
      }
      x.globalAlpha = dim ? 0.35 : 1;
      x.font = `600 13px ${font}`; x.textBaseline = "alphabetic"; x.fillStyle = state === "?" ? C.muted : C.ink; x.textAlign = "left";
      const value = state === "?" ? tr("pages.flow.source.gone") : !row.enough ? tr("pages.day.spread.few") : `± ${fmtSeconds(row.iqr / 2, 2)}`;
      x.font = `500 12.5px ${font}`; const room = w - x.measureText(value).width - 20;
      x.font = `600 13px ${font}`; x.fillText(fitText(x, view.names[row.name] || row.name, room), 4, base - SPREAD_ROW + 18);
      x.font = `500 12.5px ${font}`; x.fillStyle = state === "?" ? C.muted : C.ink2; x.textAlign = "right"; x.fillText(value, w - 4, base - SPREAD_ROW + 18);
      if (row.outside) {   // Mitte liegt außerhalb der Achse: Pfeil und Wert statt einer Kurve
        x.textAlign = row.outside > 0 ? "right" : "left"; x.fillStyle = C.warn;
        x.fillText(row.outside > 0 ? `${fmtSeconds(row.median, 2, true)} →` : `← ${fmtSeconds(row.median, 2, true)}`, row.outside > 0 ? w - 4 : 4, base - 8);
      }
    });
    x.globalAlpha = 1; x.font = `500 12px ${font}`; x.fillStyle = C.muted;
    const foot = data.rows.length * SPREAD_ROW + SPREAD_AXIS - 5;
    for (const [value, px, align] of [[-data.limit, 4, "left"], [0, mid, "center"], [data.limit, w - 4, "right"]]) {
      x.textAlign = align; x.fillText(value ? fmtSeconds(value, 1, true) : "0", px, foot);
    }
  };
  const say = () => {
    // Wer gerade nicht antwortet, wird nicht beurteilt.
    const rank = spreadRank(data.rows.filter((r) => !gone(r.name)));
    return rank.state === "few" ? tr("pages.day.spread.sub")
      : tr(`pages.day.spread.${rank.state}`, { calm: view.names[rank.calm] || rank.calm, wild: view.names[rank.wild] || rank.wild });
  };
  return { node: frame.node,
    update() {
      const { model } = view;
      frame.name(tr("pages.day.spread.title")); frame.line.textContent = tr("pages.day.spread.sub");
      if (!model) { setBox(frame.box, empty("sources", tr("pages.day.loading"))); frame.note.textContent = ""; return; }
      if (from !== model || !data) { from = model; data = spreads(model, view.sources.filter((s) => !s.more && model.sources[s.name]).map((s) => s.name)); }
      if (!data.limit) { setBox(frame.box, empty("sources", tr("pages.day.spread.empty"))); frame.note.textContent = ""; return; }
      canvas.style.height = `${data.rows.length * SPREAD_ROW + SPREAD_AXIS}px`;
      frame.line.textContent = say();
      setBox(frame.box, canvas);
      canvas.setAttribute("aria-label", `${tr("pages.day.spread.title")}. ${data.rows.map((r) => (gone(r.name)
        ? `${view.names[r.name] || r.name}: ${tr("pages.flow.source.gone")}.` : r.enough
        ? tr("pages.day.spread.row", { name: view.names[r.name] || r.name, middle: fmtSeconds(r.median, 2, true), spread: fmtSeconds(r.iqr / 2, 2) })
        : `${view.names[r.name] || r.name}: ${tr("pages.day.spread.few")}`)).join(" ")}`);
      draw = scene(canvas, { draw: paint });
    },
    mark() {
      if (!view.model || !data?.limit) return;
      put(frame.note, tr("pages.day.spread.dot", { time: view.index === null ? tr("pages.timeline.now") : tr("pages.day.clock", { time: hhmm(view.model.mid(view.index)) }) }));
      draw?.invalidate();
    } };
}

// Abgerundetes Rechteck; ältere Tablets kennen roundRect nicht.
function box(x, left, top, w, h, r) {
  if (typeof x.roundRect === "function") x.roundRect(left, top, w, h, r); else x.rect(left, top, w, h);
}

function fitText(x, text, room) {
  let out = text;
  while (out.length > 4 && x.measureText(out).width > room) out = `${out.slice(0, -2).trimEnd()}…`;
  return out;
}

/** „16 ms“: so viel ändert sich der Gang am Tag bei 10 Grad Unterschied. */
export function perDay(slope) {
  const ms = tenDegrees(slope);
  return `${fmtNumber(ms, ms < 1 ? 1 : 0)} ms`;
}

function createTemp(view) {
  const frame = figureCard("overview_temp", "waerme");
  const canvas = el("canvas", { class: "figure-canvas temp-canvas", role: "img" });
  let link = null; let from = null; let draw = null; let sx = null; let sy = null; const still = layer();
  const paint = (f) => {
    const { x: top, w, h, colors: C, grow } = f; const L = 6; const T = 20; const W = w - 12; const H = h - 60;
    const X = (v) => L + 8 + Math.max(-0.02, Math.min(1.02, (v - sx.lo) / (sx.hi - sx.lo))) * (W - 16);
    const Y = (v) => T + H - 8 - Math.max(-0.02, Math.min(1.02, (v - sy.lo) / (sy.hi - sy.lo))) * (H - 16);
    still(f, [link], (x) => {   // Punkte, Gerade und Beschriftung liegen fest
      x.strokeStyle = C.border; x.lineWidth = 1; x.globalAlpha = 0.6;
      for (let k = 0; k <= 4; k += 1) { x.beginPath(); x.moveTo(L, T + (H * k) / 4); x.lineTo(L + W, T + (H * k) / 4); x.stroke(); }
      const n = Math.ceil(link.points.length * grow); x.fillStyle = C.hot;
      for (let k = 0; k < n; k += 1) { x.globalAlpha = 0.34; x.beginPath(); x.arc(X(link.points[k].x), Y(link.points[k].y), 3.2, 0, 7); x.fill(); }
      x.globalAlpha = 1;
      if (link.state === "clear") {
        const { slope, at, mx } = link.fit; x.strokeStyle = C.ink2; x.lineWidth = 1.8; x.setLineDash([6, 5]); x.beginPath();
        for (const [k, v] of [sx.lo, sx.hi].entries()) { const y = Y(at + slope * (v - mx)); if (k) x.lineTo(X(v), y); else x.moveTo(X(v), y); }
        x.stroke(); x.setLineDash([]);
      }
      const font = getComputedStyle(canvas).fontFamily;
      x.font = `500 12px ${font}`; x.fillStyle = C.muted; x.textBaseline = "alphabetic"; x.textAlign = "left"; x.fillText(celsius(sx.lo), L, h - 6);
      x.textAlign = "right"; x.fillText(celsius(sx.hi), L + W, h - 6);
      // Frequenz über und unter der Fläche, damit kein Messpunkt die Beschriftung verdeckt.
      x.textAlign = "left"; x.fillText(fmtPpm(sy.hi, { digits: 3 }), L, T - 7); x.fillText(fmtPpm(sy.lo, { digits: 3 }), L, T + H + 15);
    });
    const x = top;
    // Weg der letzten 70 Minuten bis zur Zeitmarke
    const until = view.index ?? view.model.count - 1; const trail = link.points.filter((p) => p.i <= until && p.i > until - TRAIL);
    x.strokeStyle = C.ink; x.lineWidth = 2; x.lineCap = "round";
    for (let k = 1; k < trail.length; k += 1) {
      if (trail[k].i - trail[k - 1].i > 1) continue;
      x.globalAlpha = 0.12 + 0.7 * (1 - (until - trail[k].i) / TRAIL); x.beginPath(); x.moveTo(X(trail[k - 1].x), Y(trail[k - 1].y)); x.lineTo(X(trail[k].x), Y(trail[k].y)); x.stroke();
    }
    x.globalAlpha = 1;
    // „Jetzt“ zählt nur ein aktuelles Wertepaar, sonst endet der Weg ohne Punkt.
    const last = view.index === null ? { x: view.now.temp, y: view.now.freq } : trail.find((p) => p.i === until);
    if (isNum(last?.x) && isNum(last?.y)) { x.fillStyle = C.surface; x.beginPath(); x.arc(X(last.x), Y(last.y), 8, 0, 7); x.fill(); x.fillStyle = C.ink; x.beginPath(); x.arc(X(last.x), Y(last.y), 5.5, 0, 7); x.fill(); }
  };
  return { node: frame.node,
    update() {
      const { model } = view;
      if (model && from !== model) {
        from = model; link = tempLink(model.series);
        sx = scaleOf(link.points.map((p) => p.x), { minSpan: 1 }); sy = scaleOf(link.points.map((p) => p.y), { minSpan: 0.004 });
      }
      frame.name(tr(model && link.state === "clear" ? "pages.day.temp.title_clear" : "pages.day.temp.title"));
      if (!model || !link.points.length) {
        frame.line.textContent = ""; frame.note.textContent = "";
        setBox(frame.box, empty("hardware", tr(!model ? "pages.day.loading" : link.state === "none" ? "pages.day.temp.none" : "pages.day.temp.empty"))); return;
      }
      frame.line.textContent = link.state === "clear" ? tr("pages.day.temp.clear", { value: perDay(link.fit.slope) }) : tr(`pages.day.temp.${link.state}`);
      frame.note.textContent = [link.state === "clear" ? tr("pages.day.temp.line") : null, tr("pages.day.temp.trail")].filter(Boolean).join(" ");
      setBox(frame.box, canvas);
      canvas.setAttribute("aria-label", tr("pages.day.temp.label", { from: celsius(sx.min), to: celsius(sx.max), low: fmtPpm(sy.min, { digits: 3 }), high: fmtPpm(sy.max, { digits: 3 }) }));
      draw = scene(canvas, { draw: paint });
    },
    mark() { if (link?.points.length) draw?.invalidate(); } };
}

function createHeat(view) {
  const frame = figureCard("overview_week", "wochenmuster");
  const canvas = el("canvas", { class: "figure-canvas heat-canvas", role: "img" });
  let peak = null; let week = null; let draw = null; let hover = null; let marked = ""; const still = layer();
  const G = { left: 30, top: 6, bottom: 48 };
  const shade = (part) => 0.12 + 0.88 * part;   // Deckkraft: 0 = nichts, 1 = höchster Wert
  const name = (row, style) => fmtZoned(Date.parse(`${week.days[row].date}T12:00:00Z`) / 1000, null, { weekday: style }, null, "toLocaleDateString");
  const paint = (f) => {
    const { x, w, h, colors: C } = f;
    const cw = (w - G.left) / 24; const ch = (h - G.top - G.bottom) / week.days.length; const gap = cw > 14 ? 3 : 1.5;
    const mark = view.index === null ? weekCell(week, view.model.end - 1) : weekCell(week, view.model.mid(view.index));
    x.fillStyle = C.band; x.beginPath(); box(x, G.left + mark.hour * cw - 1, G.top - 3, cw - gap + 2, h - G.top - G.bottom + 5, 5); x.fill();
    still(f, [week], (o) => paintCells(o, w, h, C, f.grow, cw, ch, gap));   // darüber nur noch der Rahmen
    const at = hover || mark;
    if (at.row >= 0) { x.strokeStyle = C.ink; x.lineWidth = 2; x.beginPath(); box(x, G.left + at.hour * cw, G.top + at.row * ch, cw - gap, ch - gap, 4); x.stroke(); }
  };
  const paintCells = (x, w, h, C, grow, cw, ch, gap) => {
    const font = getComputedStyle(canvas).fontFamily;
    week.days.forEach((day, row) => {
      day.hours.forEach((value, hour) => {
        const wave = Math.max(0, Math.min(1, grow * 2.2 - (row + hour) / 25)); const px = G.left + hour * cw; const py = G.top + row * ch;
        const bw = cw - gap; const bh = ch - gap;
        x.beginPath(); box(x, px + (bw * (1 - wave)) / 2, py + (bh * (1 - wave)) / 2, bw * wave, bh * wave, Math.min(4, bw / 3));
        if (isNum(value)) { x.globalAlpha = shade(peak.best.value > 0 ? value / peak.best.value : 0); x.fillStyle = C.dev; x.fill(); }
        else { x.globalAlpha = 0.7; x.strokeStyle = C.border; x.lineWidth = 1; x.setLineDash([2, 2]); x.stroke(); x.setLineDash([]); }
        x.globalAlpha = 1;
      });
      x.font = `500 12px ${font}`; x.fillStyle = C.muted; x.textAlign = "left"; x.textBaseline = "middle"; x.fillText(name(row, "short").slice(0, 3), 0, G.top + row * ch + (ch - gap) / 2);
    });
    x.textBaseline = "alphabetic";
    for (const hour of [0, 6, 12, 18]) x.fillText(String(hour), G.left + hour * cw, h - G.bottom + 17);
    // Farbskala, dazu das gestrichelte Kästchen, wenn es solche gibt.
    const y = h - 5; let px = G.left; const most = `${fmtRate(peak.best.value)}/min`;
    x.fillText("0", px, y); px += x.measureText("0").width + 6;
    x.fillStyle = C.dev;
    for (let k = 0; k < 24; k += 1) { x.globalAlpha = shade(k / 23); x.fillRect(px + k * 3, y - 10, 3, 11); }
    x.globalAlpha = 1; x.fillStyle = C.muted; px += 78;
    x.fillText(most, px, y); px += x.measureText(most).width + 18;
    if (week.days.some((day) => day.hours.some((v) => !isNum(v)))) {
      x.strokeStyle = C.muted; x.lineWidth = 1; x.setLineDash([2, 2]); x.beginPath(); box(x, px + 0.5, y - 10.5, 14, 12, 3); x.stroke(); x.setLineDash([]);
      x.fillText(tr("pages.day.no_data"), px + 21, y);
    }
  };
  const cellText = () => {
    const cell = hover || (view.index === null ? null : weekCell(week, view.model.mid(view.index)));
    if (!cell || !week.days[cell.row]) return tr("pages.day.week.peak", { day: name(peak.best.row, "long"), hour: peak.best.hour, value: fmtRate(peak.best.value) });
    const value = week.days[cell.row].hours[cell.hour];
    return isNum(value) ? tr("pages.day.week.cell", { day: name(cell.row, "long"), hour: cell.hour, value: fmtRate(value) })
      : tr("pages.day.week.cell_none", { day: name(cell.row, "long"), hour: cell.hour });
  };
  const point = (event) => {
    const box = canvas.getBoundingClientRect();
    if (!week || !box.width) return;
    const hour = Math.floor((event.clientX - box.left - G.left) / ((box.width - G.left) / 24));
    const row = Math.floor((event.clientY - box.top - G.top) / ((box.height - G.top - G.bottom) / week.days.length));
    hover = hour >= 0 && hour < 24 && row >= 0 && row < week.days.length ? { row, hour } : null;
    frame.note.textContent = cellText(); draw?.invalidate();
  };
  canvas.addEventListener("pointermove", point); canvas.addEventListener("pointerdown", point);
  canvas.addEventListener("pointerleave", () => { hover = null; if (week) { frame.note.textContent = cellText(); draw?.invalidate(); } });
  return { node: frame.node,
    update() {
      const { model } = view;
      frame.name(tr("pages.day.week.title")); frame.line.textContent = tr("pages.day.week.sub");
      week = model?.week || null; peak = weekPeak(week);
      if (!peak.best) { week = null; setBox(frame.box, empty("clients", tr(model ? "pages.day.week.empty" : "pages.day.loading"))); frame.note.textContent = ""; return; }
      setBox(frame.box, canvas);
      canvas.setAttribute("aria-label", `${tr("pages.day.week.title")}. ${tr("pages.day.week.peak", { day: name(peak.best.row, "long"), hour: peak.best.hour, value: fmtRate(peak.best.value) })}`);
      marked = "";
      draw = scene(canvas, { draw: paint });
    },
    // Beim Abspielen gilt eine Zelle zwölf Schritte lang: nur beim Wechsel neu zeichnen.
    mark() {
      if (!week) { marked = ""; return; }
      const cell = weekCell(week, view.index === null ? view.model.end - 1 : view.model.mid(view.index));
      const key = `${cell.row}:${cell.hour}:${view.index === null}`;
      if (key === marked) return;
      marked = key; put(frame.note, cellText()); draw?.invalidate();
    } };
}

// --- Zusammenspiel --------------------------------------------------------------------------------------------
function createView() {
  const view = { model: null, index: null, selected: null, sources: [], names: {}, now: {}, live: "", lang: language() };
  let flow = null; let parts = []; let linked = null; let inputs = [null, null];
  let shown = { tone: "muted", title: "" };
  // Auswahl unter dem Ring. Die Knöpfe bleiben stehen (Fokus), nur Werte und Zustand wechseln.
  let buttons = null;
  const choose = (id) => { view.track = id; showTracks(); };
  function showTracks() {
    const { model } = view;
    // Auch ohne Verlauf (gerade gestartet) steht der aktuelle Wert da.
    const known = (id) => model?.series[id]?.some(isNum) || false;
    const tracks = TRACKS.filter((x) => x.id !== "freq" && (known(x.id) || isNum(view.now[x.id])));
    const track = tracks.find((x) => x.id === view.track) || tracks[0] || null;
    if (!buttons || [...buttons.keys()].join() !== tracks.map((x) => x.id).join()) {
      buttons = new Map(tracks.map((x) => {
        const value = el("span", { class: "flow-pick-value" });
        const button = el("button", { type: "button", class: "flow-pick", "data-track": x.id, "data-focus-key": `flow-track:${x.id}`, onclick: () => choose(x.id) },
          el("span", { class: "flow-pick-name", text: tr(`pages.day.track.${x.id}`) }), value);
        return [x.id, { button, value, track: x }];
      }));
      flow.picks.replaceChildren(...[...buttons.values()].map((x) => x.button));
      flow.scale.replaceChildren(flow.scaleText, " ", infoButton("overview_flow", tr("pages.flow.title")));
    }
    for (const [id, { button }] of buttons) button.setAttribute("aria-pressed", id === track?.id ? "true" : "false");
    if (made.model !== model || made.id !== track?.id) {
      const bars = model && track && ringBars(model, track.id, { minSpan: track.minSpan, zero: track.from0 });
      made = { model, id: track?.id, bars: bars && { ...bars, id: track.id, color: track.color } };
      if (bars) {
        const plain = track.id === "offset" ? (v) => fmtSeconds(v, 2) : track.format;
        put(flow.scaleText, [tr(`pages.flow.scale.${track.id}`, { value: plain(bars.peak.value), time: hhmm(model.start + bars.peak.slot * model.bucket) }),
          track.id === "snr" && model.series.fix.includes(0) ? tr("pages.flow.scale.no_fix") : null].filter(Boolean).join(" "));
      } else put(flow.scaleText, tr(model ? "pages.day.few" : "pages.day.loading"));
      flow.track(made.bars);
    }
    showValues();
  }
  function showValues() {
    for (const [id, { value, track }] of buttons) {
      const { value: v, noFix } = trackValue(view.model, id, view.model ? view.index : null, view.now);
      put(value, noFix ? tr("pages.day.no_fix") : v === null ? "–" : track.format(v));
    }
  }
  let made = { id: null };   // wofür Balken und Satz gelten
  const refresh = () => {
    showValues();
    const past = view.index !== null && view.model;
    const at = past ? sourcesAt(view.model, view.index) : null;
    flow.mark(view.index, past ? { tone: { g: "good", w: "warn", c: "crit", h: "info" }[view.model.states[view.index]] || "muted",
      verdict: at.lead ? tr("pages.day.lead", { source: view.names[at.lead] || at.lead }) : tr(at.known ? "pages.day.no_lead" : "pages.day.no_data"),
      day: tr(new Date((view.model.mid(view.index) + zoneOffset(view.model.mid(view.index))) * 1000).getUTCDate()
        === new Date((serverTime() + zoneOffset(serverTime())) * 1000).getUTCDate() ? "pages.flow.today" : "pages.flow.yesterday") }
      : { tone: shown.tone, verdict: shown.title });
    for (const part of parts) part.mark();
  };
  const select = (name) => { view.selected = view.selected === name ? null : name; flow.pick(view.selected); for (const part of parts) part.mark(); };
  flow = createFlow({ onSelect: select });
  const day = createDayCard(view);
  parts = [day, createSpread(view, select), createTemp(view), createHeat(view)];
  view.root = flow.node;
  const device = createDevice();
  const wrong = el("a", { class: "flow-wrong", href: "#/clients", "data-focus-key": "flow-wrong", hidden: true });
  let showWrong = false;
  let ui = null;
  wrong.addEventListener("click", () => { if (showWrong) Object.assign(ui, { clientShow: "wrong", clientGroup: null, clientFilter: "" }); });
  flow.notes.append(wrong, device.node);
  const figures = el("div", { class: "day-figures" }, parts.slice(1).map((part) => part.node));

  view.update = (ctx, { verdict, facts, now, synced = false, afterFlow = [] }) => {
    if (!flow.node.isConnected) { day.stop(); view.index = null; }   // zurück auf der Seite: neu anfangen
    const { status } = ctx;
    view.nodes = [flow.node, ...afterFlow, day.node, figures];
    const payload = ctx.data("overview-day", DAY_URL, 30);
    const timeline = ctx.data("timeline", "/api/timeline", 60);
    const monitor = status.clientmon || ctx.data("clientoffsets", "/api/clients/offsets", 15);   // wie die Geräteseite
    if (inputs[0] !== payload || inputs[1] !== timeline || !view.model) { inputs = [payload, timeline]; view.model = dayModel(payload, timeline); }
    const { model } = view;
    view.names = Object.fromEntries((status.sources || []).map((s) => [s.name, sourceLabel(s)]));
    view.sources = flowSources(status.chrony_running ? status.sources : []);
    if (view.selected && !view.sources.some((s) => s.name === view.selected)) view.selected = null;
    view.now = now;
    const lead = view.sources.find((s) => s.now === "*");
    const all = status.chrony_running ? status.sources || [] : [];
    view.live = `${tr("pages.day.now")} ${[lead ? tr("pages.day.lead", { source: lead.label }) : tr("pages.day.no_lead"),
      all.length ? tr("pages.day.reachable", { count: all.filter(answers).length, total: all.length }) : null].filter(Boolean).join(", ")}.`;
    shown = verdict;
    const devices = flowDevices(status.clients, monitor, serverTime());
    const most = Math.max(1, ...devices.map((d) => d.requests || 0));
    for (const d of devices) d.share = (d.requests || 0) / most;
    const line = wrongLine(useDevices(ctx));
    ui = ctx.uiState; showWrong = Boolean(line?.all); wrong.hidden = !line;
    if (line) { put(wrong, line.text); wrong.setAttribute("href", line.href); }
    device.want(synced);
    flow.facts.replaceChildren(...facts.filter(Boolean));
    showTracks();
    const used = view.sources.filter((s) => "*+".includes(s.now)).map((s) => s.label);
    flow.update({ model, sources: view.sources, devices, index: view.index, selected: view.selected, clock: clockText, tone: verdict.tone, verdict: verdict.title,
      summary: tr("pages.flow.summary", { state: verdict.title, used: used.join(", ") || "–", count: fmtNumber(status.client_count ?? devices.length) }) });
    const error = payload ? null : ctx.dataError?.("overview-day", DAY_URL);
    for (const part of parts) part.update(error);
    // Gekoppelter Cursor: Beim Seitenwechsel leert app.js die Anmeldungen, darum bei jedem Aufbau neu.
    linked?.();
    linked = linkCursor({ node: flow.node, id: "day-view", stamp: hhmm, update: (t) => {
      const i = t === null || !view.model ? null : view.model.at(t);
      if (day.playing() && t !== null && cursorBus.origin() !== "day-play") day.stop(false);
      if (i !== view.index) { view.index = i; refresh(); }
      return null;
    } });
    const t = cursorBus.time();
    view.index = t === null || !model ? null : model.at(t);
    refresh();
    ctx.afterRender(() => { flow.start(); device.run(); });
  };
  return view;
}

/** Verbundene Diagramme der Übersicht. now: aktuelle Werte { offset, snr, fix, rate, temp, freq } aus dem Status, null = keiner.
 * afterFlow: Knoten, die zwischen Zeitfluss und Tageskarte stehen. */
export function dayView(ctx, input) {
  const ui = ctx.uiState;
  if (!ui.dayView || ui.dayView.lang !== language()) {
    const track = ui.dayView?.track;
    ui.dayView = createView();
    ui.dayView.track = track;   // Die Auswahl im Ring übersteht den Sprachwechsel.
  }
  ui.dayView.update(ctx, input);
  return ui.dayView.nodes;
}
