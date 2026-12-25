// Tagesbild der Übersicht, Rechenteil ohne DOM (in Node getestet, tests/test_uebersicht.py): Zeitachse in 288 Abschnitten
// zu 5 Minuten, Werte zu einem Zeitpunkt, Skalen, Streuung und Zusammenhang. Daten: GET /api/overview/day (dayview.py)
// und /api/timeline. Fehlende Werte sind null und bleiben es – nichts wird aufgefüllt.
import { isNum, zoneOffset } from "./util.js";
import { deviceState } from "./pages/clientstate.js";

export const USED = "*+";
/** So viel schneller als in echt laufen die Teilchen: Bei 64 s Abfrageabstand kommt alle 1,6 s eines. */
export const FLOW_SPEEDUP = 40;
export const FLOW_TRAVEL_MS = 3200;

/** Antworten der API zu einem Modell mit gemeinsamer Zeitachse; null ohne brauchbare Daten. */
export function dayModel(payload, timeline = null) {
  const day = payload?.day;
  if (!day || !isNum(day.start) || !day.series) return null;
  const { start, bucket, count } = day;
  const mid = (i) => start + (i + 0.5) * bucket;
  const at = (t) => { const i = Math.floor((t - start) / bucket); return i >= 0 && i < count ? i : null; };
  // Zustand je Abschnitt aus der Zeitleiste: Deren Antwort kann einen Abschnitt älter oder neuer sein.
  const states = Array.from({ length: count }, (_, i) => {
    const n = timeline?.states ? Math.floor((mid(i) - timeline.start) / timeline.bucket) : -1;
    return timeline?.states?.[n] || "n";
  });
  const events = (Array.isArray(timeline?.markers) ? timeline.markers : []).filter((e) => at(e.t) !== null)
    .map((e) => ({ ...e, slot: at(e.t) }));
  return { start, bucket, count, end: start + count * bucket, mid, at, states, events, series: day.series,
    sources: day.sources || {}, measured: day.measured || 0, week: payload.week || null,
    // Minute des Tages in Ortszeit des Servers, auch an Tagen mit Zeitumstellung.
    minutes: Array.from({ length: count }, (_, i) => minuteOfDay(start + i * bucket)),
    hours: hourMarks(start, start + count * bucket) };
}

export function minuteOfDay(t) {
  return (((t + zoneOffset(t)) % 86400 + 86400) % 86400) / 60;
}

/**
 * Marken für 0, 6, 12 und 18 Uhr Ortszeit des Servers zwischen start und end: [{ t, hour, part }], part = Lage 0 … 1.
 * Jede Viertelstunde wird mit ihrem eigenen Abstand zu UTC geprüft (alle Zeitzonen gehen darin auf): So sitzen die
 * Marken auch an Tagen mit Zeitumstellung richtig.
 */
export function hourMarks(start, end, zone = null) {
  const out = [];
  for (let t = Math.ceil(start / 900) * 900; t < end; t += 900) {
    const local = ((t + zoneOffset(t, zone)) % 86400 + 86400) % 86400;
    if (local % 21600 === 0) out.push({ t, hour: local / 3600, part: (t - start) / (end - start) });
  }
  return out;
}

/** Marken, die auf eine Achse von width px passen: eine Textbreite Abstand zum Rand und zum Wort „jetzt“ (now px) am rechten Ende. */
export function axisMarks(marks, width, text = 38, now = 28) {
  const fits = marks.filter((m) => m.part * width >= text && (1 - m.part) * width >= text + now);
  return width / 4 < text + 6 ? fits.filter((m) => m.hour % 12 === 0) : fits;
}

const usable = (values) => (values || []).filter(isNum);

export function quantile(sorted, q) {
  if (!sorted.length) return null;
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  return sorted[lo] + (sorted[Math.min(sorted.length - 1, lo + 1)] - sorted[lo]) * (pos - lo);
}

/**
 * Wertebereich einer Spur: 1.–99. Perzentil (einzelne Ausreißer drücken den Rest nicht platt, gezeichnet werden sie am
 * Rand), mindestens minSpan breit; zero: beginnt bei 0. null ohne Werte.
 */
export function scaleOf(values, { minSpan = 0, zero = false } = {}) {
  const sorted = usable(values).sort((a, b) => a - b);
  if (!sorted.length) return null;
  let lo = zero ? 0 : quantile(sorted, 0.01);
  let hi = quantile(sorted, 0.99);
  const missing = Math.max(minSpan, Math.abs(hi) * 1e-6, 1e-15) - (hi - lo);
  if (missing > 0) { hi += zero ? missing : missing / 2; lo -= zero ? 0 : missing / 2; }
  return { lo, hi, min: sorted[0], max: sorted[sorted.length - 1] };
}

/**
 * Balken im Ring: ein Messwert je halbe Stunde. Mittelwert, bei der Abweichung der größte Betrag. Abweichung und Anfragen
 * beginnen bei 0, sonst liegt der innere Rand etwas unter dem kleinsten Wert. Rückgabe: { bars: [{ from, to, value }],
 * lo, hi, peak: { value, slot } }; from/to sind Abschnitte. null ohne Werte.
 */
export function ringBars(model, id, { minSpan = 0, zero = false } = {}) {
  const abs = id === "offset";
  const values = (model?.series[id] || []).map((v) => (!isNum(v) ? null : abs ? Math.abs(v) : v));
  const bars = [];
  let half = null;
  for (let i = 0; i < model.count; i += 1) {
    const now = Math.floor(model.minutes[i] / 30);
    if (now !== half) { bars.push({ from: i, to: i + 1 }); half = now; } else bars[bars.length - 1].to = i + 1;
  }
  let peak = null;
  for (const bar of bars) {
    const found = usable(values.slice(bar.from, bar.to));
    bar.value = !found.length ? null : abs ? Math.max(...found) : found.reduce((a, b) => a + b, 0) / found.length;
    if (bar.value !== null && (!peak || bar.value > peak.value)) peak = { value: bar.value, slot: bar.from };
  }
  if (!peak) return null;
  const low = Math.min(...bars.filter((b) => b.value !== null).map((b) => b.value));
  const span = Math.max(minSpan, peak.value - low, 1e-15);
  const lo = zero || abs ? 0 : Math.min(low - span * 0.25, peak.value - span);
  return { bars, lo, hi: Math.max(peak.value, lo + Math.max(minSpan, 1e-15)), peak };
}

/** Zusammenhängende Abschnitte, in denen test(i) wahr ist: [[von, bis[]. */
export function runsOf(count, test) {
  const out = [];
  for (let i = 0; i < count; i += 1) {
    if (!test(i)) continue;
    if (out.length && out[out.length - 1][1] === i) out[out.length - 1][1] = i + 1;
    else out.push([i, i + 1]);
  }
  return out;
}

/** Antwortet die Quelle? Eine Regel für Zeitfluss, Satz und Kachel, auch für Referenzuhren: chrony lässt einer verstummten
 * Quelle den alten Zustand. */
export const answers = (source) => (source?.reach_percent ?? 0) > 0;

/** Quellen zum Zeitpunkt i: { lead, reachable, total, known } – lead = Name der ausgewählten Quelle oder null. */
export function sourcesAt(model, i) {
  let lead = null; let reachable = 0; let total = 0;
  for (const [name, source] of Object.entries(model.sources)) {
    const state = source.states[i] || " ";
    if (state === " ") continue;
    total += 1;
    if (state !== "?") reachable += 1;
    if (state === "*") lead = name;
  }
  return { lead, reachable, total, known: total > 0 };
}

/** Pearson-Korrelation und Steigung über Paare [x, y]; null unter 3 Punkten oder ohne Streuung. */
export function correlate(pairs) {
  const n = pairs.length;
  if (n < 3) return null;
  let mx = 0; let my = 0;
  for (const [x, y] of pairs) { mx += x / n; my += y / n; }
  let sxx = 0; let syy = 0; let sxy = 0;
  for (const [x, y] of pairs) { sxx += (x - mx) ** 2; syy += (y - my) ** 2; sxy += (x - mx) * (y - my); }
  if (!(sxx > 0) || !(syy > 0)) return null;
  return { n, r: sxy / Math.sqrt(sxx * syy), slope: sxy / sxx, at: my, mx };
}

export const TEMP_NEEDS = { points: 144, span: 2, r: 0.7 };

/**
 * Temperatur und Gang der letzten 24 h. state: „none“ (kein Sensor), „few“ (zu wenig Daten), „clear“ (klarer
 * Zusammenhang) oder „weak“. „clear“ nur ab 12 h gemeinsamer Messwerte, 2 K Spanne und |r| ≥ 0,7.
 */
export function tempLink(series) {
  const temp = series?.temp || [];
  const points = temp.map((x, i) => ({ i, x, y: series.freq?.[i] })).filter((p) => isNum(p.x) && isNum(p.y));
  if (!usable(temp).length) return { state: "none", points: [] };
  if (points.length < 12) return { state: "few", points };
  const xs = points.map((p) => p.x);
  const span = Math.max(...xs) - Math.min(...xs);
  const fit = correlate(points.map((p) => [p.x, p.y]));
  const enough = points.length >= TEMP_NEEDS.points && span >= TEMP_NEEDS.span;
  return { state: !enough ? "few" : fit && Math.abs(fit.r) >= TEMP_NEEDS.r ? "clear" : "weak", points, span, fit };
}

export const SPREAD_MIN = 12;   // Abschnitte mit Messung (1 h), ab denen eine Streuung etwas sagt

/** Nächste runde Zahl 1, 2 oder 5 mal Zehnerpotenz, nie kleiner als value (> 0). */
export function roundUp(value) {
  const power = Math.floor(Math.log10(value));
  for (const digit of [1, 2, 5, 10, 20]) { const n = Number(`${digit}e${power}`); if (n >= value) return n; }
  return value;
}

/**
 * Ruhigste und unruhigste Quelle: { state: „few“ } unter zwei auswertbaren, „same“ unter dem Doppelten, sonst
 * { state: „clear“, calm, wild } mit den Namen. rows wie aus spreads().
 */
export function spreadRank(rows) {
  const list = rows.filter((r) => r.enough).sort((a, b) => a.iqr - b.iqr);
  if (list.length < 2) return { state: "few" };
  const calm = list[0]; const wild = list[list.length - 1];
  return wild.iqr > 0 && wild.iqr >= 2 * calm.iqr ? { state: "clear", calm: calm.name, wild: wild.name } : { state: "same" };
}

/** Gangänderung in ms am Tag bei 10 Grad Unterschied; slope in ppm je Grad (1 ppm = 86,4 ms am Tag). */
export const tenDegrees = (slope) => Math.abs(slope) * 10 * 86.4;

/**
 * Streuung je Quelle (24 h, 5-Minuten-Mittel): [{ name, median, iqr, n, curve, outside }] auf gemeinsamer Achse ±limit.
 * curve: Dichte 0 … 1 an `steps` Stellen, gemeinsam skaliert (schmal = hoch). Die Achse passt für die Mehrheit; eine
 * Quelle, deren Mitte darüber hinausliegt, bekommt keine Kurve, sondern outside −1 oder 1.
 */
export function spreads(model, names, steps = 160) {
  const rows = names.map((name) => {
    const sorted = usable(model.sources[name]?.offsets).sort((a, b) => a - b);
    const enough = sorted.length >= SPREAD_MIN;
    return { name, sorted, n: sorted.length, enough, median: enough ? quantile(sorted, 0.5) : null,
      iqr: enough ? quantile(sorted, 0.75) - quantile(sorted, 0.25) : null,
      reach: enough ? Math.max(Math.abs(quantile(sorted, 0.05)), Math.abs(quantile(sorted, 0.95))) : null };
  });
  const reaches = rows.filter((r) => r.enough).map((r) => r.reach).sort((a, b) => a - b);
  if (!reaches.length) return { limit: null, rows: rows.map(({ sorted, ...r }) => ({ ...r, curve: null, outside: 0 })) };
  // Von der mittleren Quelle aus nach oben, solange kein Sprung um mehr als das 8-Fache kommt.
  let widest = reaches[Math.floor(reaches.length / 2)];
  for (const reach of reaches) if (reach > widest && reach <= 8 * widest) widest = reach;
  const limit = roundUp(Math.max(1e-9, 1.3 * widest));
  let peak = 0;
  for (const row of rows) {
    row.outside = row.enough && Math.abs(row.median) > limit ? Math.sign(row.median) : 0;
    row.curve = row.enough && !row.outside ? density(row.sorted, row.iqr, limit, steps) : null;
    if (row.curve) peak = Math.max(peak, ...row.curve);
  }
  for (const row of rows) {
    // Wurzel statt linear: Eine sehr ruhige Quelle (GPS mit PPS) ließe die anderen sonst als flache Linie stehen.
    if (row.curve) row.curve = row.curve.map((v) => (peak > 0 ? Math.sqrt(v / peak) : 0));
    delete row.sorted;
  }
  return { limit, rows };
}

function density(sorted, iqr, limit, steps) {
  const width = Math.max(0.9 * (iqr / 1.34) * sorted.length ** -0.2, limit / 45);
  const out = new Array(steps).fill(0);
  for (const value of sorted) {
    for (let k = 0; k < steps; k += 1) {
      const z = ((k / (steps - 1)) * 2 * limit - limit - value) / width;
      if (z > -4 && z < 4) out[k] += Math.exp(-z * z / 2) / width;
    }
  }
  return out;
}

/** Wochenmuster: größter Wert { row, hour, value } und Zahl der Stunden mit Wert. */
export function weekPeak(week) {
  let best = null; let count = 0;
  (week?.days || []).forEach((day, row) => day.hours.forEach((value, hour) => {
    if (!isNum(value)) return;
    count += 1;
    if (!best || value > best.value) best = { row, hour, value };
  }));
  return { best, count };
}

/** Stunde des Wochenmusters zu einem Zeitpunkt: { row, hour } (row −1, wenn der Tag nicht dabei ist). */
export function weekCell(week, t) {
  const local = new Date((t + zoneOffset(t)) * 1000);
  return { row: (week?.days || []).findIndex((d) => d.date === local.toISOString().slice(0, 10)), hour: local.getUTCHours() };
}

/** Abstand zweier Teilchen in ms aus dem echten Abfrageabstand (s); null ohne Abstand: dann fließt nichts. */
export function flowGap(interval) {
  return isNum(interval) && interval > 0 ? Math.max(260, (interval * 1000) / FLOW_SPEEDUP) : null;
}

/** Fortschritt 0 … 1 aller Teilchen, die zum Zeitpunkt now unterwegs sind. offset (ms) versetzt die Leitungen. */
export function flowParts(now, gap, offset = 0) {
  if (!gap) return [];
  const t = now + offset;
  const out = [];
  for (let k = Math.floor(t / gap); k * gap > t - FLOW_TRAVEL_MS; k -= 1) out.push((t - k * gap) / FLOW_TRAVEL_MS);
  return out;
}

/** Leitung einer Quelle: Zustand → { tone, width, flows, state }. „flows“ nur bei Messung und verwendbarer Uhr. */
export function sourceLine(state) {
  if (state === "*") return { tone: "accent", width: 7, flows: true, state: "lead" };
  if (state === "+") return { tone: "accent", width: 4.5, flows: true, state: "used" };
  if (state === "-") return { tone: "muted", width: 2.5, flows: true, state: "ready" };
  if (state === "x" || state === "~") return { tone: "warn", width: 2.5, flows: false, state: state === "x" ? "wrong" : "rough" };
  if (state === "?") return { tone: "crit", width: 2, flows: false, dash: true, state: "gone" };
  return { tone: "border", width: 1.5, flows: false, dash: true, state: "unknown" };
}

/** Alle Geräte mit Zustand wie auf der Geräteseite (deviceState). clients: Liste von chrony, monitor: /api/clients/offsets. */
export function deviceList(clients, monitor, now) {
  const list = new Map();
  const chrony = new Map((clients || []).map((c) => [c?.address, c]));
  for (const c of clients || []) {
    if (!c?.address || !(c.ntp_packets > 0)) continue;
    list.set(c.address, { address: c.address, requests: c.ntp_packets, interval: isNum(c.ntp_interval) ? 2 ** c.ntp_interval : null, offset: null });
  }
  for (const [address, entry] of Object.entries(monitor?.clients || {})) {
    if (!entry || !(entry.requests > 0)) continue;
    const known = list.get(address) || { address, requests: 0, interval: null };
    list.set(address, { ...known, requests: Math.max(known.requests, entry.requests), interval: entry.interval ?? known.interval,
      offset: entry.measurable && isNum(entry.ewma) ? entry.ewma : null });
  }
  return [...list.values()].map((d) => {
    const entry = monitor?.clients?.[d.address]; const client = chrony.get(d.address);
    const age = isNum(client?.ntp_last_rx) ? client.ntp_last_rx : isNum(entry?.last_seen) ? Math.max(0, now - entry.last_seen) : null;
    const state = deviceState({ entry, client, age });
    return { ...d, age, name: monitor?.names?.[d.address] || d.address, state, quiet: state === "silent", bad: state === "wrong" };
  });
}

/**
 * Geräte für die rechte Seite: höchstens `max` Plätze, Auffällige zuerst, dann nach Zahl der Anfragen; der Rest steht
 * als { more } am Ende.
 */
export function flowDevices(clients, monitor, now, max = 6) {
  const all = deviceList(clients, monitor, now);
  all.sort((a, b) => Number(b.bad) - Number(a.bad) || Number(a.quiet) - Number(b.quiet) || b.requests - a.requests
    || a.address.localeCompare(b.address, "en", { numeric: true }));
  if (all.length <= max) return all;
  const rest = all.slice(max - 1);
  return [...all.slice(0, max - 1), { more: rest.length, bad: rest.some((d) => d.bad), quiet: rest.every((d) => d.quiet), interval: null }];
}
