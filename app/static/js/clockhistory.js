// Werte und Verläufe der Systemuhr: Kennzahlen mit Mini-Verlauf, vier Diagramme mit wählbarem Zeitraum und alles, was
// chrony über die eigene Uhr meldet. Gezeigt auf „Uhr & Hardware → Uhrqualität“ (pages/clockquality.js); die Übersicht
// nutzt nur die Hilfsfunktionen zur Anfragenrate.
import { el, fmtSeconds, fmtNumber, fmtFixed, fmtRate, fmtDuration, fmtPpm, fmtDate, isNum, sourceLabel, serverZone } from "./util.js";
import { card, statCard, statGroup, kv, badge, rangeButtons, chartCard } from "./ui.js";
import { lineChart, sparkline, stepDecimals } from "./charts.js";
import { t as tr } from "./i18n.js";
import { timelineCard } from "./timeline.js";

function offsetTone(offset) {
  if (!isNum(offset)) return "muted";
  const abs = Math.abs(offset);
  return abs < 0.005 ? "good" : abs < 0.05 ? "warn" : "crit";
}

export function requestRate(samples) {
  const out = [];
  for (let i = 1; i < samples.length; i += 1) {
    const a = samples[i - 1];
    const b = samples[i];
    if (!isNum(a.served) || !isNum(b.served) || b.t <= a.t) continue;
    const delta = b.served - a.served;
    out.push([b.t, delta >= 0 ? (delta / (b.t - a.t)) * 60 : null]);
  }
  return out;
}

// „Anfragen/min jetzt“: Mittel über das letzte Zeitfenster (Standard 60 s) statt nur über das letzte
// Messintervall – bei 10 s Abstand sprang ein Gerät, das alle 20 s fragt, sonst zwischen 6 und 0/min.
// Nach einem Zählerrücksprung (Neustart von chronyd) zählt nur die Zeit danach. Liegen die Punkte
// weiter auseinander als das Fenster (lange Zeiträume), gilt das letzte Intervall. Kein Wert: null.
// recentRateInfo liefert zusätzlich, über wie viele Sekunden gemittelt wurde (für eine ehrliche Notiz).
export function recentRateInfo(samples, window = 60) {
  const pts = (samples || []).filter((s) => s && isNum(s.t) && isNum(s.served));
  if (pts.length < 2) return { rate: null, seconds: null };
  const b = pts[pts.length - 1];
  let a = null;
  for (let i = pts.length - 2; i >= 0; i -= 1) {
    const p = pts[i];
    if (p.served > pts[i + 1].served || p.t >= pts[i + 1].t) break; // Zählerrücksprung oder Zeit rückwärts
    if (a && b.t - p.t > window) break;
    a = p;
    if (b.t - p.t >= window) break;
  }
  return a && b.t > a.t ? { rate: ((b.served - a.served) / (b.t - a.t)) * 60, seconds: b.t - a.t } : { rate: null, seconds: null };
}

export function recentRate(samples, window = 60) {
  return recentRateInfo(samples, window).rate;
}

// Notiz zur Rate: „Mittel der letzten 60 s“, „Mittel der letzten 2,4 min“ – das tatsächliche Fenster.
export function rateWindowText(seconds) {
  if (!isNum(seconds) || seconds <= 0) return "noch zu wenige Messpunkte";
  if (seconds < 90) return `Mittel der letzten ${fmtNumber(Math.round(seconds), 0, { group: false })} s`;
  if (seconds < 5400) {
    const min = seconds / 60;
    return `Mittel der letzten ${fmtNumber(min, 1)} min`;
  }
  return `Mittel der letzten ${fmtNumber(seconds / 3600, 1)} h`;
}

// Inselbetrieb: die eigene Uhr – oder ein Server, der selbst keine Quelle hat (chronyd hält sich dann für synchron).
export const isIsland = (t) => Boolean(t.local_reference) || t.reference_state === "island";

const LEAP = {
  normal: ["Normal", "good"], "insert second": ["Schaltsekunde wird eingefügt", "info"],
  "delete second": ["Schaltsekunde wird entfernt", "info"], "not synchronised": ["Nicht synchron", "warn"],
};

function ppm(value) {
  return fmtPpm(value, { digits: 3 });
}

// Alles, was „chronyc tracking“ über die Systemuhr weiß – jede Zeile mit ⓘ.
export function trackingDetails(status, ref) {
  const t = status.tracking || {};
  const system = status.system || {};
  const refName = ref ? sourceLabel(ref) : (t.ref_name || "");
  const refText = t.local_reference ? "keine – Inselbetrieb (LOCAL)"
    : [refName, t.ref_id && t.ref_id !== refName ? `ID ${t.ref_id}` : ""].filter(Boolean).join(" · ") || "–";
  const leap = LEAP[(t.leap_status || "").toLowerCase()];
  const refAge = isNum(t.ref_time) && t.ref_time > 0 ? Date.now() / 1000 - t.ref_time : null;
  const control = system.clock_control;
  return el("div", { class: "grid-2" }, kv([
    ["Referenz", refText, "reference"],
    ["Stratum", t.stratum ?? "–", "stratum"],
    ["Abweichung jetzt", fmtSeconds(t.system_time_offset, 3, true), "system_offset"],
    ["RMS-Mittel", fmtSeconds(t.rms_offset), "rms_offset"],
    ["Frequenzfehler", ppm(t.frequency_ppm), "frequency"],
    ["Skew (Unsicherheit der Frequenz)", ppm(t.skew_ppm), "skew"],
  ]), kv([
    ["Root Delay", fmtSeconds(t.root_delay), "root_delay"],
    ["Root Dispersion", fmtSeconds(t.root_dispersion), "root_dispersion"],
    ["Schaltsekunden-Status", leap ? badge(leap[0], leap[1]) : (t.leap_status || "–"), "leap"],
    ["Aktualisierungsintervall", isNum(t.update_interval) ? fmtDuration(t.update_interval) : "–", "update_interval"],
    ["Referenzzeit", refAge === null ? "–"
      : `${fmtDate(t.ref_time, { time: "medium", zone: serverZone(status.system) ? status.system : null })} (vor ${fmtDuration(refAge)})`, "ref_time"],
    ["Schaltsekunden-Liste", leapText(status.leap), "leap_expiry"],
    ["Uhrensteuerung", control === true ? badge("aktiv, chrony stellt die Uhr", "good")
      : control === false ? badge("aus (-x), nur messen und verteilen", "warn") : "unbekannt", "clock_control"],
  ]));
}

// Schaltsekunden-Liste in einer Zeile: Tage bis zum Ablauf, nur wenn chrony die Datei liest.
function leapText(leap) {
  if (!leap || leap.source === "tz") return leap && leap.source === "tz" ? "über Zeitzone (leapsectz)" : "–";
  if (leap.reason === "disabled") return badge("abgeschaltet", "warn");
  if (!leap.available) return badge("fehlt", "warn");
  if (leap.reason === "hash") return badge("Prüfsumme falsch", "warn");
  if (leap.expired || (isNum(leap.days_left) && leap.days_left < 0)) return badge("abgelaufen", "warn");
  const tone = leap.level === "warn" ? "warn" : "good";
  return badge(`noch ${leap.days_left} Tage`, tone, leap.expires_date ? `gilt bis ${leap.expires_date}` : null);
}

const OFFSET_BANDS = [
  { from: 0.005, to: 0.05, tone: "warn", label: "> 5 ms" }, { from: -0.05, to: -0.005, tone: "warn", label: "< −5 ms" },
  { from: 0.05, tone: "crit", label: "> 50 ms" }, { to: -0.05, tone: "crit", label: "< −50 ms" },
];

const TONE_WORD_KEY = { warn: "overview.kpi.tone_warn", crit: "overview.kpi.tone_crit" };

/** Kennzahlen, Verläufe und Einzelwerte der Systemuhr als Liste von Karten. */
export function clockHistory(ctx) {
  const { status, history } = ctx;
  const t = status.tracking || {};
  const ref = (status.sources || []).find((s) => s.state === "*");
  const rootDistance = isNum(t.root_delay) && isNum(t.root_dispersion) ? t.root_delay / 2 + t.root_dispersion : null;
  const rate = requestRate(history);
  const lastRate = recentRate(history);
  const clientCount = status.client_count ?? 0;
  // x-Achse aller Verläufe: gewählter Zeitraum bis jetzt (Serverzeit).
  const span = { range: ctx.range, end: isNum(status.system?.time) ? status.system.time : Date.now() / 1000 };
  const series = (key) => history.map((s) => [s.t, isNum(s[key]) ? s[key] : null]);
  const distance = history.map((s) => [s.t, isNum(s.root_delay) && isNum(s.root_dispersion) && s.stratum > 0 && s.stratum < 16
    ? s.root_delay / 2 + s.root_dispersion : null]);
  const offsets = series("offset");
  const freq = series("freq");
  const offTone = offsetTone(t.system_time_offset);
  const kpis = statGroup([
    statCard({ label: tr("overview.kpi.offset"), help: "system_offset", value: fmtSeconds(t.system_time_offset, 3, true), tone: offTone,
      note: TONE_WORD_KEY[offTone] ? el("span", {}, badge(tr(TONE_WORD_KEY[offTone]), offTone), ` RMS ${fmtSeconds(t.rms_offset)}`) : `RMS ${fmtSeconds(t.rms_offset)}`,
      spark: sparkline(offsets, { zero: true, ...span }) }),
    statCard({ label: tr("overview.kpi.max_error"), help: "uncertainty", value: rootDistance === null ? "–" : `± ${fmtSeconds(rootDistance)}`,
      tone: "muted", note: tr("overview.kpi.max_error_note"), spark: sparkline(distance, { min: 0, ...span }) }),
    statCard({ label: tr("overview.kpi.frequency"), help: "frequency", value: fmtNumber(t.frequency_ppm, 3, { group: false }), unit: "ppm",
      tone: "muted", note: `Skew ${fmtPpm(t.skew_ppm, { digits: 3 })}`, spark: sparkline(freq, span) }),
    statCard({ label: tr("overview.kpi.requests"), help: "served_rate", value: fmtRate(lastRate), unit: "/min",
      tone: "muted", note: tr("overview.kpi.requests_note", { count: clientCount, n: fmtNumber(clientCount) }),
      spark: sparkline(rate, { min: 0, ...span }) }),
  ], { title: "Uhrqualität", help: "uq_page", class: "clock-kpis" });
  const charts = el("div", { class: "charts-grid" });
  const chartCards = [
    ["Abweichung der Systemuhr", "system_offset", "Negativ heißt: Die Systemuhr geht vor.",
      { series: [{ id: "offset", label: "Abweichung", color: "var(--accent)", points: offsets }], current: t.system_time_offset,
        format: (x) => fmtSeconds(x, 3, true), axisFormat: axisSeconds, bands: OFFSET_BANDS,
        ariaLabel: "Verlauf der Abweichung der Systemuhr" }],
    ["Maximaler Fehler zu UTC", "uncertainty", "So weit kann die Uhr höchstens von UTC abweichen.",
      { series: [{ id: "dist", label: "± max.", color: "var(--accent)", points: distance }], current: rootDistance,
        format: (x) => `± ${fmtSeconds(x)}`, axisFormat: axisSeconds, min: 0, zeroLine: false,
        ariaLabel: "Verlauf des maximalen Fehlers zu UTC" }],
    ["Frequenzfehler", "frequency", "Wie schnell der Quarz ungeregelt laufen würde.",
      { series: [{ id: "freq", label: "ppm", color: "var(--accent)", points: freq }], current: t.frequency_ppm,
        format: (x) => fmtPpm(x, { digits: 3 }), axisFormat: (x, step) => `${fmtFixed(x, stepDecimals(step))} ppm`, zeroLine: false,
        ariaLabel: "Verlauf des Frequenzfehlers" }],
    ["Beantwortete Anfragen", "served_rate", "NTP-Anfragen aus dem LAN pro Minute.",
      { series: [{ id: "rate", label: "pro Minute", color: "var(--accent)", points: rate }], current: lastRate ?? undefined,
        nowLabel: "zuletzt", format: (x) => `${fmtRate(x)}/min`, axisFormat: (x, step) => fmtNumber(x, stepDecimals(step)), min: 0,
        emptyText: "Noch keine Anfragen gemessen", ariaLabel: "Verlauf der beantworteten Anfragen pro Minute" }],
  ];
  // Flache oder leere Verläufe klappen zu einer Zeile zusammen („stabil um ± 420 µs – Diagramm zeigen“).
  // Die Abweichung schwankt um 0 – „flach“ heißt dort: Spannweite unter 1 µs.
  const flat = { offset: { flatAbs: 1e-6 }, dist: { flatRel: 0.02 }, freq: { flatAbs: 0.005 }, rate: { flatRel: 0.05 } };
  const zone = serverZone(status.system) ? status.system : null;
  for (const [title, help, sub, opts] of chartCards) {
    const id = opts.series[0].id;
    charts.append(chartCard(ctx, { title, help, sub, key: `overview-${id}`, series: opts.series, format: opts.format, zone,
      current: opts.current,
      spark: () => sparkline(opts.series[0].points, { ...span, zero: opts.zeroLine !== false, min: opts.min }),
      ...flat[id], draw: (host) => lineChart(host, { height: 200, key: `overview-${id}`, cursorLabel: title, ...span, ...opts }) }));
  }
  arrangeCharts(charts);
  return [
    kpis,
    el("div", { class: "toolbar section-head", id: "verlauf" },
      el("h2", { class: "section-title", text: "Verlauf" }),
      el("span", { class: "toolbar-label", text: "Zeitraum" }), rangeButtons(ctx.range, ctx.setRange)),
    charts,
    // Dieselbe Zeitleiste wie auf der Übersicht: Ihr Band und die Verläufe zeigen gemeinsam einen Zeitpunkt.
    timelineCard(ctx),
    status.chrony_running ? card("Details zur Systemuhr", { help: "reference", id: "systemuhr",
      sub: "Was chrony über die eigene Uhr meldet (`chronyc tracking`). Das ⓘ erklärt jeden Wert." },
    trackingDetails(status, ref)) : null,
  ].filter(Boolean);
}

/**
 * Raster der Verläufe (1.15): Eingeklappte Kurven stehen als volle Zeile. Bleibt von den offenen Diagrammen eines
 * übrig (ungerade Anzahl im 2-Spalten-Raster), wird das letzte breit – kein Diagramm mit leerer Hälfte daneben.
 * data-open sagt dem 4-Spalten-Raster großer Monitore, wie es die offenen Diagramme verteilt (app.css).
 */
export function arrangeCharts(grid) {
  const open = [...grid.childNodes].filter((node) => node.classList && !node.classList.contains("is-collapsed"));
  grid.setAttribute("data-open", String(open.length));
  open.forEach((node, i) => node.classList.toggle("chart-odd-last", open.length % 2 === 1 && i === open.length - 1));
  return open.length;
}

// Achsenbeschriftung: Einheit aus dem ganzen Achsenbereich (`extent`), damit eine
// Achse nicht mitten drin von ns auf µs springt; Nachkommastellen aus der
// Schrittweite, damit sich benachbarte Gitterlinien nie gleich beschriften.
export function axisSeconds(value, step, extent) {
  const abs = Math.max(isNum(extent) ? extent : Math.abs(value), step);
  let unit = "s"; let scale = 1;
  if (abs < 1e-6) { unit = "ns"; scale = 1e9; } else if (abs < 1e-3) { unit = "µs"; scale = 1e6; } else if (abs < 1) { unit = "ms"; scale = 1e3; }
  const scaled = step * scale;
  const decimals = scaled >= 1 ? 0 : Math.min(3, Math.ceil(-Math.log10(scaled) - 1e-9));
  return `${value === 0 ? "0" : fmtFixed(value * scale, decimals)} ${unit}`;
}


