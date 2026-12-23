// „So einig sind sich deine Quellen“ (Seite Quellen): Vertrauensbereich jeder Quelle auf einer gemeinsamen Achse.
//
// chrony vergleicht genau diese Bereiche: Wo sich die meisten überschneiden, liegt die echte Zeit. Eine Quelle ohne
// Messung steht ohne Balken da. Getrennt in Modell (ohne DOM) und Zeichnung:
//   agreementModel(entries) → { rows, overlap, scale, ticks }
//     entries: [{ name, low, high, offset, used }] in Sekunden; low/high/offset null = keine Messung.
//     used: chrony hält die Quelle für glaubwürdig (ausgewählt, kombiniert, in Reserve) – nur diese bilden den
//     gemeinsamen Bereich.
//   agreementView(model, labels, memory) → Knoten; memory (ctx.uiState) merkt sich die letzten Plätze, damit die Balken
//     nach einer neuen Messung hinübergleiten, statt zu springen.
// Die Achse ist um 0 gerade und nach außen gestaucht (asinh), sonst wären 1 µs und 20 ms nicht zugleich zu sehen.
import { el, isNum, fmtSeconds } from "./util.js";
import { isStill } from "./motion.js";

const GLIDE_MS = 1000;
const EDGE = 1.12;   // etwas Luft neben dem breitesten Bereich

/** Platz eines Werts auf der Achse in Prozent (0 … 100, Mitte = 0 s). */
export function place(value, scale) {
  const x = Math.asinh(value / scale.unit) / Math.asinh(scale.range / scale.unit);
  return 50 + 50 * Math.max(-1, Math.min(1, x));
}

export function agreementModel(entries) {
  const rows = entries.map((entry) => ({ ...entry, measured: isNum(entry.low) && isNum(entry.high) && entry.high >= entry.low }));
  const shown = rows.filter((row) => row.measured);
  if (!shown.length) return { rows, overlap: null, scale: null, ticks: [], trusted: 0 };
  const range = Math.max(1e-9, ...shown.flatMap((row) => [Math.abs(row.low), Math.abs(row.high), Math.abs(row.offset || 0)])) * EDGE;
  const smallest = Math.min(...shown.map((row) => (row.high - row.low) / 2).filter((half) => half > 0), range);
  const scale = { range, unit: Math.max(smallest, range / 1e4) };
  const trusted = shown.filter((row) => row.used);
  const low = Math.max(...trusted.map((row) => row.low));
  const high = Math.min(...trusted.map((row) => row.high));
  // Runde Zehnerwerte mit genug Abstand; 0 steht immer da.
  const ticks = [0];
  let last = 0;
  for (let exp = Math.floor(Math.log10(scale.unit)); 10 ** exp < range; exp += 1) {
    const at = place(10 ** exp, scale) - 50;
    if (at - last >= 17 && at <= 46) { ticks.push(10 ** exp, -(10 ** exp)); last = at; }
  }
  return { rows, scale, ticks: ticks.sort((a, b) => a - b), trusted: trusted.length,
    overlap: trusted.length > 1 && low <= high ? { low, high } : null };
}

function glide(node, key, left, width, memory) {
  node.style.left = `${left}%`;
  node.style.width = `${width}%`;
  const now = performance.now();
  let spot = memory.get(key);
  if (!spot || Math.abs(spot.left - left) + Math.abs(spot.width - width) > 0.05) {
    // Beim ersten Mal wächst der Balken aus seiner Mitte, danach gleitet er vom vorigen Platz.
    const from = spot ? { left: `${spot.left}%`, width: `${spot.width}%` } : { left: `${left + width / 2}%`, width: "0%", opacity: 0 };
    spot = { left, width, from, start: now };
    memory.set(key, spot);
  }
  // Ein Neuzeichnen mittendrin baut die Knoten neu: Die Bewegung läuft an derselben Stelle weiter.
  if (isStill() || !node.animate || now - spot.start >= GLIDE_MS) return;
  node.animate([spot.from, {}], { duration: GLIDE_MS, easing: "cubic-bezier(.2,.8,.2,1)" }).currentTime = now - spot.start;
}

/** Balken bis zur nächsten Abfrage: poll = Abstand in s, since = Sekunden seit der letzten Antwort. */
function pollBar(poll, since) {
  if (!isNum(poll) || !isNum(since) || poll <= 0 || since > poll * 1.5) return null;
  const fill = el("i", {});
  fill.style.animationDuration = `${poll}s`;
  fill.style.animationDelay = `${-Math.min(since, poll)}s`;
  return el("span", { class: "agree-poll", "aria-hidden": "true" }, fill);
}

/**
 * rows des Modells brauchen dazu: label (Text), state (Knoten, z. B. Badge), tone, poll, since, open() (Klick auf den Namen).
 * labels: { list, clock, none, open(label), value(row), summary }.
 */
export function agreementView(model, labels, memory) {
  const { scale, overlap } = model;
  const band = (first) => {
    if (!overlap) return null;
    const left = place(overlap.low, scale);
    const node = el("span", { class: `agree-band${first ? " is-first" : ""}` });
    const width = Math.max(0.4, place(overlap.high, scale) - left);
    node.style.left = `${left}%`;
    node.style.width = `${width}%`;
    return node;
  };
  const rows = model.rows.map((row, index) => {
    const track = el("span", { class: "agree-track", "aria-hidden": "true" }, band(index === 0), el("span", { class: "agree-zero" }));
    if (row.measured) {
      const left = place(row.low, scale);
      const bar = el("span", { class: "agree-bar", "data-tone": row.tone });
      glide(bar, row.name, left, Math.max(0.6, place(row.high, scale) - left), memory);
      track.append(bar);
      if (isNum(row.offset)) {
        const dot = el("span", { class: "agree-dot", "data-tone": row.tone });
        glide(dot, `${row.name}|dot`, place(row.offset, scale), 0, memory);
        track.append(dot);
      }
    } else track.append(el("span", { class: "agree-none", text: labels.none }));
    return el("li", { class: "agree-row", "data-source": row.name },
      el("div", { class: "agree-head" },
        el("button", { type: "button", class: "agree-name", text: row.label, "aria-label": labels.open(row.label), onclick: row.open }),
        row.state, pollBar(row.poll, row.since)),
      track,
      el("span", { class: "agree-value", text: labels.value(row) }));
  });
  const axis = scale ? el("div", { class: "agree-axis", "aria-hidden": "true" }, model.ticks.map((value) => {
    const node = el("span", { text: value === 0 ? labels.clock : fmtSeconds(value, 1, true) });
    node.style.left = `${place(value, scale)}%`;
    return node;
  })) : null;
  return el("div", { class: "agree" }, el("ul", { class: "agree-list", "aria-label": labels.list }, rows), axis,
    el("p", { class: "agree-summary", text: labels.summary }));
}
