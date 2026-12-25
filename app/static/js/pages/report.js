// Diagnose → Bericht (1.15): Wochen- und Monatsbericht als Druckseite plus CSV-Export des Verlaufs.
//
// Route #/system/bericht?von=JJJJ-MM-TT&bis=JJJJ-MM-TT (Tage in Ortszeit des Servers; ohne Angabe die letzten
// 7 ganzen Tage). Daten: GET /api/report (report.py, aus der 5-Minuten-Verdichtung, Recht „read“). Kennzahlen,
// ein SVG-Diagramm (|Offset| je Stunde), Zustandsband mit Anteil synchron je Tag, Tageswerte, Quellen (nur
// Kategorie bzw. öffentliche Zeitdienste), Holdover-Abschnitte und Ereignisse. „Drucken“ ruft window.print() –
// das Druck-CSS (app.css) erzwingt hell und A4, Bedienelemente (.no-print) fallen weg.
// Darunter der Jahreskalender (calendar.js, Tageswerte aus GET /api/history/days), auch ohne Bericht.
// CSV: Link auf /api/v1/history?format=csv mit Stufe und Trennzeichen (Komma/Punkt oder Semikolon/Komma).
import { el, svgEl, fmtSeconds, fmtNumber, fmtDuration, fmtDate, fmtZoned, serverZone, isNum, apiFailure } from "../util.js";
import { card, statCard, emptyState, loadingOr, notice, infoButton, stackTable } from "../ui.js";
import { calendarView, dayLevel, fmtPct as pct } from "../calendar.js";
import { bandRuns, legend } from "../timeline.js";
import { t } from "../i18n.js";

export const live = false; // Eingaben (Datum, Stufe) bleiben stehen; der Bericht ändert sich nicht im Sekundentakt

const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;
export const CSV_STEPS = [300, 900, 3600, 21600, 86400];
const STATE_NAMES = { g: "good", w: "warn", c: "crit", h: "holdover", n: "none" };

/** von/bis aus dem Abfrageteil der Route (nur gültige Tage JJJJ-MM-TT). */
export function parseQuery(query) {
  const params = new URLSearchParams(query || "");
  const von = params.get("von") || "";
  const bis = params.get("bis") || "";
  return DAY_RE.test(von) && DAY_RE.test(bis) ? { von, bis } : { von: "", bis: "" };
}

function isoDay(date) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}`;
}

/**
 * Vorgaben wie report.preset im Server: week = letzte 7 ganze Tage, month = letzte 30, last_month = Vormonat.
 * today: heutiger Tag des Servers als „JJJJ-MM-TT“.
 */
export function presetRange(name, today) {
  const base = new Date(`${today}T00:00:00Z`);
  const shift = (days) => { const d = new Date(base); d.setUTCDate(d.getUTCDate() + days); return isoDay(d); };
  if (name === "month") return { von: shift(-30), bis: shift(-1) };
  if (name === "last_month") {
    const first = new Date(Date.UTC(base.getUTCFullYear(), base.getUTCMonth() - 1, 1));
    const last = new Date(Date.UTC(base.getUTCFullYear(), base.getUTCMonth(), 0));
    return { von: isoDay(first), bis: isoDay(last) };
  }
  return { von: shift(-7), bis: shift(-1) };
}

/** Heutiger Tag in der Zeitzone des Servers. */
function serverToday(ctx) {
  const sys = ctx.status?.system || {};
  const now = isNum(sys.time) ? sys.time : Date.now() / 1000;
  const zone = serverZone(sys) ? sys : null;
  return fmtZoned(now, zone, { year: "numeric", month: "2-digit", day: "2-digit" }, "sv-SE", "toLocaleDateString");
}

export function reportUrl(range) {
  return range.von ? `/api/report?von=${range.von}&bis=${range.bis}` : "/api/report";
}

/** Link des CSV-Exports (v1-Pfad, stabile Schnittstelle). */
export function csvHref(range, step, sep) {
  const params = new URLSearchParams({ format: "csv", step: String(step) });
  if (range.von) { params.set("von", range.von); params.set("bis", range.bis); }
  if (sep === "semicolon") params.set("sep", "semicolon");
  return `/api/v1/history?${params.toString()}`;
}

/** Dateiname aus Content-Disposition (nur einfache Zeichen), sonst ein fester Name. */
export function csvFilename(header) {
  const match = String(header || "").match(/filename="([A-Za-z0-9][A-Za-z0-9._-]*)"/);
  return match ? match[1] : "ntp-gui-verlauf.csv";
}

/**
 * CSV holen und nur bei 200 als Datei speichern. Bei einer Fehlerantwort (zu viele Zeilen, Sitzung abgelaufen,
 * zurückgehaltener Export) zeigt slot die Meldung statt einer Datei mit dem Fehlertext.
 */
export async function downloadCsv(href, slot, button) {
  button.setAttribute("aria-busy", "true");
  slot.replaceChildren();
  try {
    let response;
    try {
      response = await fetch(href, { cache: "no-store", headers: { Accept: "text/csv" } });
    } catch (error) {
      throw apiFailure(String(error?.message || error), { path: href });
    }
    if (!response.ok) {
      let data = null;
      try { data = await response.json(); } catch (error) { /* kein JSON */ }
      throw apiFailure(data?.error || `HTTP ${response.status}`, { status: response.status, data, path: href,
        date: response.headers.get("Date") });
    }
    const url = URL.createObjectURL(await response.blob());
    const save = el("a", { href: url, download: csvFilename(response.headers.get("Content-Disposition")), hidden: true });
    document.body.append(save);
    save.click();
    save.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (error) {
    slot.replaceChildren(notice(error, { title: t("pages.report.csv_failed"), compact: true }));
  } finally {
    button.removeAttribute("aria-busy");
  }
}

function toneFor(value, good, warn) {
  if (!isNum(value)) return "muted";
  return value >= good ? "good" : value >= warn ? "warn" : "crit";
}

function dayLabel(day) {
  return fmtDate(day, { date: "short" });
}

function zoneOf(ctx) {
  return serverZone(ctx.status?.system) ? ctx.status.system : null;
}

// --- Diagramme (SVG, skaliert mit der Breite – im Druck nichts abgeschnitten) ------------------------------
// Breite der Zeichenfläche: so breit wie der Platz (Handy 340, höchstens 720 – entspricht der bedruckbaren Breite
// von A4, damit die Schrift im Druck nicht schrumpft). Höhe fest.
const W_MAX = 720;
const W_MIN = 340;
const H = 200;
let W = W_MAX;

/** Breite der Diagramme für die aktuelle Fensterbreite. */
export function chartWidth(viewport) {
  const width = Number(viewport);
  return width > 0 ? Math.round(Math.max(W_MIN, Math.min(W_MAX, width - 80))) : W_MAX;
}
const PAD = { left: 52, right: 12, top: 10, bottom: 26 };
const LOG_MIN = -7;   // 100 ns
const LOG_MAX = 0;    // 1 s
const r1 = (v) => Math.round(v * 10) / 10;   // SVG-Koordinaten auf 0,1 Einheiten

/** y-Position eines |Offset| auf der logarithmischen Achse (100 ns … 1 s). */
export function logY(value, height = H) {
  const inner = height - PAD.top - PAD.bottom;
  const v = Math.log10(Math.max(10 ** LOG_MIN, Math.min(10 ** LOG_MAX, Math.abs(value))));
  return PAD.top + inner * (1 - (v - LOG_MIN) / (LOG_MAX - LOG_MIN));
}

function svgRoot(label) {
  return svgEl("svg", { class: "bericht-chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label,
    preserveAspectRatio: "xMidYMid meet" });
}

function axisText(x, y, text, anchor = "end") {
  const node = svgEl("text", { x, y, "text-anchor": anchor, class: "bericht-axis-text" });
  node.textContent = text;
  return node;
}

/** Rechtes Ende eines Texts der Breite width zwischen from und to, der die wenigsten x-Werte überdeckt; sonst rechts. */
export function freeSpot(peaks, from, to, width) {
  let best = to;
  let least = Infinity;
  for (let end = to; end - width >= from; end -= 8) {
    const covered = peaks.filter((x) => x > end - width - 4 && x < end + 4).length;
    if (covered < least) { best = end; least = covered; }
  }
  return best;
}

/** |Offset| je Stunde (Maximum) auf logarithmischer Achse mit benannten Linien bei 1 ms und 10 ms. */
export function offsetChart(data) {
  const points = (data.hourly || []).filter((p) => Array.isArray(p) && isNum(p[0]));
  const svg = svgRoot(t("pages.report.chart_offset_label"));
  const x0 = PAD.left;
  const x1 = W - PAD.right;
  const t0 = data.start;
  const t1 = Math.max(data.end, t0 + 3600);
  const X = (t) => x0 + ((t - t0) / (t1 - t0)) * (x1 - x0);
  for (let e = LOG_MIN; e <= LOG_MAX; e += 1) {
    const y = logY(10 ** e);
    svg.append(svgEl("line", { x1: x0, x2: x1, y1: y, y2: y, class: "bericht-grid" }));
    svg.append(axisText(x0 - 6, y + 4, fmtSeconds(10 ** e, 0)));
  }
  for (const limit of data.thresholds?.within || []) {
    const y = logY(limit);
    svg.append(svgEl("line", { x1: x0, x2: x1, y1: y, y2: y, class: "bericht-limit" }));
  }
  const days = data.band || [];
  const every = Math.max(1, Math.ceil(days.length / Math.floor(W / 90)));
  days.forEach((day, i) => {
    const x = X(day.start);
    svg.append(svgEl("line", { x1: x, x2: x, y1: PAD.top, y2: H - PAD.bottom, class: "bericht-grid" }));
    if (i % every === 0) svg.append(axisText(Math.min(x + 2, W - 36), H - 8, fmtDate(day.day, { date: "day" }), "start"));
  });
  let path = "";
  let open = false;
  for (const [time, value] of points) {
    if (!isNum(value)) { open = false; continue; }
    const cmd = open ? "L" : "M";
    path += `${cmd}${r1(X(time))},${r1(logY(value))}`;
    open = true;
  }
  if (path) svg.append(svgEl("path", { d: path, class: "bericht-line" }));
  // Was die beiden Linien bedeuten: über der Linie und dort, wo die Schrift am wenigsten von der Kurve verdeckt.
  for (const [limit, key] of [[0.001, "limit_1ms"], [0.01, "limit_10ms"]]) {
    if (!(data.thresholds?.within || []).includes(limit)) continue;
    const label = t(`pages.report.${key}`);
    const peaks = points.filter((p) => isNum(p[1]) && Math.abs(p[1]) > limit * 0.8).map((p) => X(p[0]));
    const text = axisText(freeSpot(peaks, x0 + 4, x1 - 4, label.length * 6.5), logY(limit) - 5, label);
    text.setAttribute("class", "bericht-axis-text bericht-limit-text");
    svg.append(text);
  }
  if (!points.some((p) => isNum(p[1]))) svg.append(axisText((x0 + x1) / 2, H / 2, t("pages.report.no_data"), "middle"));
  return svg;
}

// --- Zustandsband je Tag ------------------------------------------------------------------------------------
function dayBand(day, synced) {
  const states = String(day.states || "");
  const count = Math.max(1, states.length);
  const track = el("div", { class: "bericht-band-track", role: "img",
    "aria-label": t("pages.report.band_day_label", { day: dayLabel(day.day) }) });
  for (const run of bandRuns(states)) {
    if (run.code === "n") continue;
    const seg = el("span", { class: "timeline-seg", "data-state": STATE_NAMES[run.code] || "none" });
    seg.style.left = `${(run.from / count) * 100}%`;
    seg.style.width = `${((run.to - run.from) / count) * 100}%`;
    track.append(seg);
  }
  return el("div", { class: "bericht-band-row" },
    el("span", { class: "bericht-band-day", text: fmtDate(day.day, { date: "day" }) }), track,
    el("span", { class: "bericht-band-pct", text: pct(synced) }));
}

function bandCard(data) {
  // Ein Tag mit zu wenig Aufzeichnung bekommt keinen Wert: „100 %“ neben einem fast leeren Streifen führt in die Irre.
  const synced = new Map((data.days_detail || []).map((day) => [day.day, dayLevel(day) === "none" ? null : day.synced_pct]));
  const hours = el("div", { class: "bericht-band-hours", "aria-hidden": "true" },
    el("span"), el("div", { class: "bericht-band-scale" },
      ...[0, 6, 12, 18, 24].map((h) => el("span", { text: `${h}` }))));
  return card(t("pages.report.band_title"), { help: "report_figures", class: "bericht-section", sub: t("pages.report.band_sub") },
    el("div", { class: "bericht-band" }, hours, ...(data.band || []).map((day) => dayBand(day, synced.get(day.day)))), legend());
}

// --- Tabellen -------------------------------------------------------------------------------------------------
function table(head, rows, cls) {
  const node = el("table", { class: `bericht-table ${cls || ""}` },
    el("thead", {}, el("tr", {}, head.map(([text, num]) => el("th", { class: num ? "num" : null, text })))),
    el("tbody", {}, rows));
  // Zwei Spalten passen auch am Handy nebeneinander.
  return el("div", { class: "table-scroll" }, head.length > 2 ? stackTable(node) : node);
}

function dailyTable(data) {
  const rows = (data.days_detail || []).map((d) => el("tr", {},
    el("td", { text: dayLabel(d.day) }),
    el("td", { class: "num", text: pct(d.synced_pct) }),
    el("td", { class: "num", text: pct(d.within_1ms_pct) }),
    el("td", { class: "num", text: fmtSeconds(d.max_offset_s) }),
    el("td", { class: "num", text: isNum(d.holdover_s) && d.holdover_s > 0 ? fmtDuration(d.holdover_s) : "–" }),
    el("td", { class: "num", text: data.gps_used ? pct(d.gps_pct) : "–" }),
    el("td", { class: "num", text: pct(d.coverage_pct) })));
  return card(t("pages.report.daily_title"), { class: "bericht-section bericht-break" },
    table([[t("pages.report.col.day")], [t("pages.report.col.synced"), 1], [t("pages.report.col.within_1ms"), 1],
      [t("pages.report.col.max"), 1], [t("pages.report.col.holdover"), 1], [t("pages.report.col.gps"), 1],
      [t("pages.report.col.coverage"), 1]], rows, "bericht-daily"));
}

function sourcesTable(data) {
  const list = data.sources || [];
  if (!list.length) return card(t("pages.report.sources_title"), { class: "bericht-section" }, emptyState(t("pages.report.sources_empty")));
  const rows = list.map((s) => el("tr", {},
    el("td", { class: "mono", text: s.label }),
    el("td", { class: "num", text: pct(s.available_pct) }),
    el("td", { class: "num", text: fmtNumber(s.outages, 0) }),
    el("td", { class: "num", text: s.longest_s ? fmtDuration(s.longest_s) : "–" }),
    el("td", { class: "num", text: s.down_s ? fmtDuration(s.down_s) : "–" })));
  return card(t("pages.report.sources_title"), { help: "report_figures", class: "bericht-section", sub: t("pages.report.sources_sub") },
    table([[t("pages.report.col.source")], [t("pages.report.col.available"), 1], [t("pages.report.col.outages"), 1],
      [t("pages.report.col.longest"), 1], [t("pages.report.col.down"), 1]], rows));
}

function holdoverCard(data, zone) {
  const list = data.holdover_periods || [];
  const when = (unix) => fmtDate(unix, { date: "short", time: "short", zone });
  const body = list.length
    ? el("ul", { class: "bericht-list" }, list.map((p) => el("li", {},
      el("span", { class: "mono", text: `${when(p.from)} – ${fmtZoned(p.to, zone, { hour: "2-digit", minute: "2-digit" }, null, "toLocaleTimeString")}` }),
      " ", el("span", { class: "muted", text: `(${fmtDuration(p.to - p.from)})` }))))
    : emptyState(t("pages.report.holdover_none"));
  const more = data.holdover_count > list.length
    ? el("p", { class: "field-help", text: t("pages.report.holdover_more", { shown: list.length, total: data.holdover_count }) }) : null;
  return card(t("pages.report.holdover_title"), { class: "bericht-section" }, body, more);
}

function eventsCard(data, zone) {
  const list = data.events || [];
  // Zeit und Art in einer Spalte (untereinander) – so bleibt auf dem Handy Platz für den Titel.
  const body = list.length ? table([[t("pages.report.col.time")], [t("pages.report.col.event")]],
    list.slice().reverse().map((e) => el("tr", { "data-level": e.level },
      el("td", { class: "bericht-nowrap" },
        el("span", { class: "mono", text: fmtDate(e.t, { date: "short", time: "short", zone }) }),
        el("span", { class: "bericht-event-kind", text: t(`pages.timeline.group.${e.group}`) })),
      el("td", { text: e.title || t("pages.report.title_filtered") }))), "bericht-events")
    : emptyState(t("pages.report.events_none"));
  const more = data.events_truncated
    ? el("p", { class: "field-help", text: t("pages.report.events_more", { shown: list.length, total: data.events_total }) }) : null;
  return card(t("pages.report.events_title"), { class: `bericht-section${list.length ? " bericht-break" : ""}` }, body, more);
}

// --- Kennzahlen -----------------------------------------------------------------------------------------------
function figures(data) {
  const clients = data.clients || {};
  return el("div", { class: "stat-row bericht-stats" },
    statCard({ label: t("pages.report.fig.synced"), value: pct(data.synced_pct), tone: toneFor(data.synced_pct, 99, 95),
      help: "report_figures", note: t("pages.report.fig.synced_note") }),
    statCard({ label: t("pages.report.fig.within"), help: "report_figures", value: pct(data.within_1ms_pct), tone: toneFor(data.within_1ms_pct, 99, 95),
      note: t("pages.report.fig.within_note", { pct: pct(data.within_10ms_pct) }) }),
    statCard({ label: t("pages.report.fig.max"), help: "report_figures", value: fmtSeconds(data.max_offset_s),
      note: t("pages.report.fig.p99_note", { value: fmtSeconds(data.p99_offset_s) }) }),
    statCard({ label: t("pages.report.fig.holdover"), help: "report_figures", value: isNum(data.holdover_s) ? fmtDuration(data.holdover_s) : "–",
      tone: data.holdover_s > 0 ? "info" : "muted", note: t("pages.report.fig.holdover_note", { count: data.holdover_count || 0 }) }),
    statCard({ label: t("pages.report.fig.restarts"), help: "report_figures", value: fmtNumber(data.restarts ?? null, 0) }),
    statCard({ label: t("pages.report.fig.gps"), help: "report_figures", value: data.gps_used ? pct(data.gps_pct) : "–",
      tone: data.gps_used ? toneFor(data.gps_pct, 99, 90) : "muted",
      note: data.gps_used ? t("pages.report.fig.gps_note") : t("pages.report.fig.gps_off") }),
    statCard({ label: t("pages.report.fig.clients"), help: "report_figures", value: isNum(clients.max) ? fmtNumber(clients.max, 0) : "–",
      note: isNum(clients.mean) ? t("pages.report.fig.clients_note", { mean: fmtNumber(clients.mean, 1) }) : null }));
}

// --- Bedienung ------------------------------------------------------------------------------------------------
function go(range) {
  window.location.hash = `#/system/bericht?von=${range.von}&bis=${range.bis}`;
}

function controls(ctx, range, shown) {
  const ui = ctx.uiState;
  const today = serverToday(ctx);
  const von = el("input", { type: "date", value: range.von || shown?.from || "", max: today, "aria-label": t("pages.report.from") });
  const bis = el("input", { type: "date", value: range.bis || shown?.to || "", max: today, "aria-label": t("pages.report.to") });
  const presets = ["week", "month", "last_month"].map((name) => {
    const target = presetRange(name, today);
    const active = Boolean(shown) && target.von === shown.from && target.bis === shown.to;
    return el("button", { type: "button", class: `range${active ? " is-active" : ""}`, "aria-pressed": active ? "true" : "false",
      text: t(`pages.report.preset.${name}`), onclick: () => go(target) });
  });
  const apply = () => {
    if (DAY_RE.test(von.value) && DAY_RE.test(bis.value)) go({ von: von.value, bis: bis.value });
  };
  const step = el("select", { "aria-label": t("pages.report.csv_step") },
    CSV_STEPS.map((s) => el("option", { value: String(s), text: t(`pages.report.step.${s}`) })));
  step.value = String(ui.reportStep || 3600);
  const sep = el("select", { "aria-label": t("pages.report.csv_sep") },
    ["comma", "semicolon"].map((s) => el("option", { value: s, text: t(`pages.report.sep.${s}`) })));
  sep.value = ui.reportSep || "comma";
  const csvRange = range.von ? range : shown ? { von: shown.from, bis: shown.to } : range;
  const link = el("a", { class: "button", href: csvHref(csvRange, step.value, sep.value), text: t("pages.report.csv_download") });
  const csvStatus = el("div", { class: "bericht-csv-status", "aria-live": "polite" });
  link.addEventListener("click", (event) => {
    event.preventDefault();
    if (link.getAttribute("aria-busy") !== "true") downloadCsv(link.href, csvStatus, link);
  });
  const update = () => { ui.reportStep = Number(step.value); ui.reportSep = sep.value; link.href = csvHref(csvRange, step.value, sep.value); };
  step.addEventListener("change", update);
  sep.addEventListener("change", update);
  return card(t("pages.report.title"), { help: "report", class: "explain no-print", sub: t("pages.report.sub") },
    el("div", { class: "bericht-controls" },
      el("div", { class: "range-group", role: "group", "aria-label": t("pages.report.presets") }, presets),
      el("div", { class: "bericht-dates" },
        el("label", {}, el("span", { text: t("pages.report.from") }), von),
        el("label", {}, el("span", { text: t("pages.report.to") }), bis),
        el("button", { type: "button", class: "button", text: t("pages.report.show"), onclick: apply }),
        el("button", { type: "button", class: "button primary", text: t("pages.report.print"), disabled: shown ? null : true,
          onclick: () => window.print() }))),
    el("div", { class: "bericht-csv" },
      el("h3", {}, el("span", { text: t("pages.report.csv_title") }), " ", infoButton("report_csv", t("pages.report.csv_title"))),
      el("div", { class: "bericht-dates" },
        el("label", {}, el("span", { text: t("pages.report.csv_step") }), step),
        el("label", {}, el("span", { text: t("pages.report.csv_sep") }), sep),
        link),
      el("p", { class: "field-help", text: t("pages.report.csv_note") }),
      csvStatus));
}

/**
 * Der Bericht in einem Satz. Tage zählen wie im Jahreskalender: ab 99 % synchron gut, unter der Hälfte an Aufzeichnung
 * kein Urteil. Nennt weder Namen noch Adressen oder Orte.
 */
export function verdictText(data) {
  const say = (key, params) => t(`pages.report.verdict.${key}`, params);
  const days = data.days_detail || [];
  const judged = days.filter((day) => dayLevel(day) !== "none");
  if (!data.samples || !judged.length || !(data.coverage_pct >= 50)) return say("too_little");
  const bad = judged.filter((day) => dayLevel(day) !== "good");
  const out = [];
  if (bad.length) {
    const worst = bad.reduce((a, b) => (b.synced_pct < a.synced_pct ? b : a));
    const params = { count: bad.length, days: days.length, day: fmtDate(worst.day, { date: "day" }), pct: pct(worst.synced_pct) };
    out.push(say(days.length === 1 ? "single_bad" : "bad", params));
  } else {
    const always = judged.every((day) => day.synced_pct >= 100);
    out.push(isNum(data.max_offset_s) ? say(always ? "good" : "nearly", { max: fmtSeconds(data.max_offset_s) })
      : say(always ? "good_plain" : "nearly_plain"));
  }
  if (judged.length < days.length) out.push(say("gaps", { count: days.length - judged.length }));
  return out.join(" ");
}

function header(data, zone) {
  return el("header", { class: "bericht-head" },
    el("p", { class: "bericht-kind", text: t("pages.report.kind") }),
    el("h2", { class: "bericht-title", text: t("pages.report.period", { from: fmtDate(data.from, { date: "long" }), to: fmtDate(data.to, { date: "long" }) }) }),
    el("p", { class: "bericht-verdict", text: verdictText(data) }),
    el("p", { class: "bericht-meta", text: t("pages.report.meta", { days: data.days, coverage: pct(data.coverage_pct),
      time: fmtDate(data.generated, { date: "short", time: "short", zone }) }) }),
    data.estimated ? el("p", { class: "bericht-meta", text: t("pages.report.estimated") }) : null);
}

// --- Jahreskalender ---------------------------------------------------------------------------------------------
const DAYS_URL = "/api/history/days";
const FILL_FIRST_MS = 5000;     // dann doppelt so lange, höchstens so oft wie der Server selbst nachsieht
const FILL_MAX_MS = 600_000;
const fill = { timer: null, wait: FILL_FIRST_MS };

// Nach dem ersten Start rechnet der Server die früheren Tage erst im Hintergrund aus. Bis dahin ist der Kalender leer,
// obwohl der Verlauf schon ältere Tage kennt: nach kurzer Zeit erneut fragen, solange die Karte zu sehen ist.
function refill(ctx, data) {
  if (data.days?.length || !data.report_from || data.report_from >= data.today) { fill.wait = FILL_FIRST_MS; return; }
  if (fill.timer) return;
  fill.timer = setTimeout(() => {
    fill.timer = null;
    if (!document.querySelector(".kalender-card")) { fill.wait = FILL_FIRST_MS; return; }
    if (document.hidden) { refill(ctx, data); return; }
    fill.wait = Math.min(fill.wait * 2, FILL_MAX_MS);
    ctx.expire("history-days");
    ctx.data("history-days", DAYS_URL, 600);
  }, fill.wait);
}

function calendarCard(ctx, range) {
  const data = ctx.data("history-days", DAYS_URL, 600);
  if (data) refill(ctx, data);
  const body = data
    ? calendarView(data, { state: ctx.uiState, current: range.von && range.von === range.bis ? range.von : null,
      hasReport: (day) => Boolean(data.report_from) && day >= data.report_from, onDay: (day) => go({ von: day, bis: day }) })
    : loadingOr(ctx, "history-days", DAYS_URL, t("pages.report.calendar.title"));
  return card(t("pages.report.calendar.title"), { help: "report_calendar", class: "bericht-section kalender-card",
    sub: t("pages.report.calendar.sub") }, body);
}

export function render(ctx) {
  const range = parseQuery((window.location.hash.split("?")[1]) || "");
  const url = reportUrl(range);
  const data = ctx.data("report", url, 300);
  const failed = data === undefined ? ctx.dataError?.("report", url) : null;
  const out = [];
  if (data === undefined && !failed) {
    out.push(controls(ctx, range, null));
    out.push(card(t("pages.report.title"), {}, emptyState(t("pages.report.loading"))));
    return out;
  }
  if (failed || !data) {
    out.push(controls(ctx, range, null));
    out.push(notice(failed ? { endpoint: "/api/report", method: "GET", ...failed } : { code: "UNEXPECTED_RESPONSE", endpoint: "/api/report" },
      { title: t("pages.report.load_failed") }));
    out.push(calendarCard(ctx, range));
    return out;
  }
  const zone = zoneOf(ctx);
  W = chartWidth(typeof window !== "undefined" ? window.innerWidth : W_MAX);
  out.push(controls(ctx, range, data));
  const body = [header(data, zone)];
  if (!data.samples) {
    body.push(card(t("pages.report.title"), {}, emptyState(t("pages.report.empty"))));
  } else {
    body.push(card(t("pages.report.figures_title"), { help: "report_figures", class: "bericht-section" }, figures(data)));
    body.push(card(t("pages.report.chart_offset"), { class: "bericht-section", sub: t("pages.report.chart_offset_sub") },
      el("div", { class: "bericht-chart-wrap" }, offsetChart(data))));
    body.push(bandCard(data));
    body.push(dailyTable(data));
    body.push(sourcesTable(data));
    body.push(holdoverCard(data, zone));
    body.push(eventsCard(data, zone));
  }
  out.push(el("article", { class: "bericht", "aria-label": t("pages.report.kind") }, body));
  out.push(calendarCard(ctx, range));
  return out;
}
