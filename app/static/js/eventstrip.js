// Zeitleiste der Ereignisse (Seite Diagnose): je Art eine Spur, alle auf derselben Zeitachse. So fällt auf, was zusammen
// passiert ist, z. B. GPS weg und gleich danach ein Quellenwechsel. Die Liste darunter bleibt der vollständige Text.
import { t as tr } from "./i18n.js";
import { el, svgEl, fmtZoned, serverZone, isNum } from "./util.js";

const MAX_LANES = 7;
const RANK = { crit: 2, warn: 1 };

/**
 * Spuren aus Ereignissen: [{ kind, marks: [{ x (0 … 1), level, index }] }], die mit den schwersten und meisten Ereignissen
 * zuerst; was nicht mehr passt, landet gemeinsam in der Spur null („weitere“). index zeigt auf events.
 */
export function eventLanes(events, since, until) {
  const lanes = new Map();
  events.forEach((event, index) => {
    if (!isNum(event.t) || event.t < since || event.t > until + 60) return;
    const kind = event.kind || "other";
    if (!lanes.has(kind)) lanes.set(kind, []);
    lanes.get(kind).push({ x: Math.min(1, (event.t - since) / Math.max(1, until - since)), level: event.level || "info", index });
  });
  const weight = (marks) => Math.max(...marks.map((m) => RANK[m.level] || 0)) * 1000 + marks.length;
  const sorted = [...lanes].map(([kind, marks]) => ({ kind, marks })).sort((a, b) => weight(b.marks) - weight(a.marks));
  if (sorted.length <= MAX_LANES) return sorted;
  const rest = sorted.slice(MAX_LANES - 1).flatMap((lane) => lane.marks);
  return [...sorted.slice(0, MAX_LANES - 1), { kind: null, marks: rest }];
}

// Form je Stufe, nicht nur Farbe: Kreis = Info, Dreieck = Warnung, Quadrat = kritisch.
function mark(level) {
  const shape = level === "crit" ? svgEl("rect", { x: 2, y: 2, width: 10, height: 10, rx: 2 })
    : level === "warn" ? svgEl("path", { d: "M7 1.5l6 11H1z" }) : svgEl("circle", { cx: 7, cy: 7, r: 4 });
  const svg = svgEl("svg", { viewBox: "0 0 14 14", width: 14, height: 14, class: "strip-mark", "data-level": level, "aria-hidden": "true" });
  svg.append(shape);
  return svg;
}

/**
 * opts: { since, until, kinds, levels, sys, full, open(index) → Zeile der Liste }. full: false = die Liste ist gekürzt,
 * links fehlen ältere Ereignisse.
 */
export function eventStrip(events, { since, until, kinds, levels, sys, full, open }) {
  // Nur die neuesten geladen: Die Achse beginnt dort, wo die Daten beginnen, statt eine ruhige Zeit vorzutäuschen.
  const from = full ? since : Math.max(since, Math.min(...events.map((e) => e.t || until)));
  const lanes = eventLanes(events, from, until);
  if (!lanes.length) return null;
  const zone = serverZone(sys) ? sys : null;
  const long = until - from > 2 * 86400;
  const stamp = (t, both) => fmtZoned(t, zone, both || !long ? { ...(both ? { day: "2-digit", month: "2-digit" } : {}), hour: "2-digit", minute: "2-digit" }
    : { day: "2-digit", month: "2-digit" });
  const line = el("span", { class: "strip-cursor", hidden: true });
  const tip = el("div", { class: "strip-tip", "aria-hidden": "true", text: tr("pages.diagnose.strip.hint") });
  const plots = lanes.map((lane) => {
    const plot = el("div", { class: "strip-plot" });
    for (const m of [...lane.marks].sort((a, b) => (RANK[a.level] || 0) - (RANK[b.level] || 0))) {
      const node = mark(m.level);
      node.style.left = `${m.x * 100}%`;
      plot.append(node);
    }
    return plot;
  });
  const area = el("div", { class: "strip-lanes" }, lanes.map((lane, i) => el("div", { class: "strip-lane" },
    el("span", { class: "strip-name", text: lane.kind ? kinds[lane.kind] || lane.kind : tr("pages.diagnose.strip.more") }), plots[i])), line);
  let near = null;
  const pick = (event) => {
    const box = plots[0].getBoundingClientRect();
    const x = (event.clientX - box.left) / box.width;
    let row = 0;
    plots.forEach((plot, i) => { if (event.clientY >= plot.getBoundingClientRect().top) row = i; });
    // In der Spur unter dem Zeiger das nächste Zeichen.
    near = lanes[row].marks.reduce((best, m) => (!best || Math.abs(m.x - x) < Math.abs(best.x - x) ? m : best), null);
    if (!near) return;
    const hit = events[near.index];
    line.hidden = false;
    line.style.left = `${box.left - area.getBoundingClientRect().left + near.x * box.width}px`;
    tip.textContent = `${stamp(hit.t, true)} · ${levels[hit.level] || levels.info} · ${hit.display_title || hit.title || ""}`;
  };
  area.addEventListener("pointermove", pick);
  area.addEventListener("pointerleave", (event) => { if (event.pointerType === "mouse") line.hidden = true; });
  area.addEventListener("click", (event) => {
    pick(event);
    const target = near && open(near.index);
    if (!target) return;
    // Nur die Liste rollen, nicht die Seite.
    const list = target.parentElement;
    list.scrollTop += target.getBoundingClientRect().top - list.getBoundingClientRect().top;
    for (const other of list.querySelectorAll(".is-picked")) other.classList.remove("is-picked");
    target.classList.add("is-picked");
  });
  const ticks = [0, 1 / 3, 2 / 3, 1];
  const axis = el("div", { class: "strip-axis" }, ticks.map((part) => el("span", { text: stamp(from + part * (until - from)) })));
  return el("div", { class: "strip", role: "group", "aria-label": tr("pages.diagnose.strip.label", { count: events.length }) },
    area, axis, tip, full ? null : el("p", { class: "field-help", text: tr("pages.diagnose.strip.cut", { count: events.length }) }));
}
