// Jahreskalender (Diagnose → Bericht): ein Feld je Tag, sieben Zeilen (Montag bis Sonntag), eine Spalte je Woche.
// Zeichnet nur, was GET /api/history/days (daystats.payload) liefert, und lädt selbst nichts.
//
// Vier Stufen, je mit Farbe und Symbol: gut, eingeschränkt, schlecht, keine Daten. Tage vor der ersten Aufzeichnung
// sind leere Rahmen ohne Bedienung. Breit ein Jahr, schmal drei Monate; die Tabelle darunter hat immer das ganze Jahr.
// Bedienung: Das Raster ist ein Tabstopp. Pfeile gehen einen Tag bzw. eine Woche, Bild auf/ab vier Wochen,
// Pos1/Ende zum ersten bzw. letzten Tag, Enter oder Leertaste wählen den Tag wie ein Klick.
import { el, svgEl, fmtNumber, fmtSeconds, fmtZoned, isNum } from "./util.js";
import { emptyState, stackTable } from "./ui.js";
import { t } from "./i18n.js";

export const LEVELS = ["good", "limited", "bad", "none"];
export const NARROW_MAX = 720;   // px Fensterbreite – darunter wären die Felder eines Jahres zu klein
const GOOD_PCT = 99;
const LIMITED_PCT = 90;
const COVERAGE_PCT = 50;
const DAY_MS = 86400000;
const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;
// Symbole in einem Feld von 10 × 10 Einheiten: Haken, Ausrufezeichen, Kreuz, Strich
const SYMBOLS = { good: "M2.7 5.3L4.4 7L7.4 3.4", limited: "M5 2.3V5.7M5 7.6V7.7", bad: "M3 3L7 7M7 3L3 7", none: "M3.2 5H6.8" };
const TOP = 16;
const LEFT = 28;

const tr = (name, params) => t(`pages.report.calendar.${name}`, params);

// --- Tage (Kalendertage als UTC-Mitternacht, damit keine Zeitumstellung stört) ----------------------------------
function toMs(day) {
  const ms = typeof day === "string" && DAY_RE.test(day) ? Date.parse(`${day}T00:00:00Z`) : NaN;
  return !Number.isNaN(ms) && toDay(ms) === day ? ms : NaN;
}

function toDay(ms) {
  return new Date(ms).toISOString().slice(0, 10);
}

/** Tag um delta Tage verschoben. */
export function shiftDay(day, delta) {
  return toDay(toMs(day) + delta * DAY_MS);
}

/** Wochentag, Montag = 0. */
function weekday(day) {
  return (new Date(toMs(day)).getUTCDay() + 6) % 7;
}

/** Montag der Woche, in der today vor einem Jahr (schmal: vor drei Monaten) lag. */
export function rangeStart(today, narrow = false) {
  const now = new Date(toMs(today));
  const month = now.getUTCMonth() - (narrow ? 3 : 12);
  // Der 31. Mai vor drei Monaten ist der letzte Februartag, nicht der 3. März.
  const last = new Date(Date.UTC(now.getUTCFullYear(), month + 1, 0)).getUTCDate();
  const day = toDay(Date.UTC(now.getUTCFullYear(), month, Math.min(now.getUTCDate(), last)));
  return shiftDay(day, -weekday(day));
}

/** Stufe eines Tages (Zeile aus days oder undefined). */
export function dayLevel(row) {
  if (!row || !isNum(row.coverage_pct) || row.coverage_pct < COVERAGE_PCT || !isNum(row.synced_pct)) return "none";
  return row.synced_pct >= GOOD_PCT ? "good" : row.synced_pct >= LIMITED_PCT ? "limited" : "bad";
}

/**
 * Tage für die Anzeige: {start, first, last, days: [{day, level, row}]} oder null ohne verwertbare Daten.
 * start: Montag der ersten Spalte, first: erster Tag mit Aufzeichnung darin, last: gestern. Lücken sind „none“.
 */
export function calendarDays(data, narrow = false) {
  const today = data?.today;
  if (Number.isNaN(toMs(today))) return null;
  const last = shiftDay(today, -1);
  const rows = new Map((Array.isArray(data.days) ? data.days : [])
    .filter((row) => row && !Number.isNaN(toMs(row.day)) && row.day <= last).map((row) => [row.day, row]));
  if (!rows.size) return null;
  const start = rangeStart(today, narrow);
  const oldest = [...rows.keys()].reduce((a, b) => (a < b ? a : b));
  const first = oldest > start ? oldest : start;
  const days = [];
  for (let day = first; day <= last; day = shiftDay(day, 1)) days.push({ day, level: dayLevel(rows.get(day)), row: rows.get(day) });
  return { start, first, last, days };
}

/** Zahl der aufgezeichneten Tage je Stufe. Tage ganz ohne Aufzeichnung zählen nicht mit. */
export function countLevels(days) {
  const out = { total: 0, good: 0, limited: 0, bad: 0, none: 0 };
  for (const { level, row } of days) {
    if (!row || !(row.coverage_pct > 0)) continue;
    out.total += 1;
    out[level] += 1;
  }
  return out;
}

/** „23 Tage aufgezeichnet: 22 gut, 1 ohne genug Daten.“ für die gezeigten Tage, leer ohne Aufzeichnung. */
export function countText(days) {
  const count = countLevels(days);
  if (!count.total) return "";
  const parts = LEVELS.filter((level) => count[level]).map((level) => `${fmtNumber(count[level], 0)} ${tr(`count.${level}`)}`);
  return `${tr("recorded", { count: count.total })}: ${parts.join(", ")}.`;
}

/** Zieltag einer Taste, null bei Tasten ohne Bedeutung. Pfeile bleiben am Rand stehen. */
export function moveDay(day, key, first, last) {
  if (key === "Home") return first;
  if (key === "End") return last;
  const delta = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: -7, ArrowRight: 7, PageUp: -28, PageDown: 28 }[key];
  if (!delta) return null;
  const target = shiftDay(day, delta);
  if (target >= first && target <= last) return target;
  if (!key.startsWith("Page")) return day;
  return target < first ? first : last;
}

// --- Texte ----------------------------------------------------------------------------------------------------
function dateText(day, options) {
  return fmtZoned(toMs(day) / 1000, 0, options, null, "toLocaleDateString");
}

function longDay(day) {
  return dateText(day, { weekday: "short", day: "numeric", month: "long", year: "numeric" });
}

/** Anteil in Prozent, im Kalender und im übrigen Bericht gleich gerundet. */
export function fmtPct(value) {
  if (!isNum(value)) return "–";
  const digits = value >= GOOD_PCT ? 2 : 1;
  const scale = 10 ** digits;
  const rounded = Math.round(value * scale) / scale;
  // An den Stufen abrunden: 98,99 % ist noch nicht „99 %“ (Stufe „gut“) und 99,999 % nicht „100 %“.
  const shown = [LIMITED_PCT, GOOD_PCT, 100].some((limit) => value < limit && rounded >= limit)
    ? Math.floor(value * scale + 1e-6) / scale : rounded;
  // Geschütztes Leerzeichen: „100 %“ bricht nie zwischen Zahl und Zeichen um.
  return `${fmtNumber(shown, digits)}\u00a0%`;
}

/** Ein Tag als Satz – für Vorlesen, Tooltip und die Zeile unter dem Raster. */
export function dayText({ day, level, row }) {
  const values = { day: longDay(day), level: tr(`level.${level}`) };
  if (level !== "none") {
    return tr("day", { ...values, synced: fmtPct(row.synced_pct), holdover: fmtPct(row.holdover_pct),
      coverage: fmtPct(row.coverage_pct), max: fmtSeconds(row.max_offset_s) });
  }
  return row && isNum(row.coverage_pct) && row.coverage_pct < COVERAGE_PCT
    ? tr("day_partial", { ...values, coverage: fmtPct(row.coverage_pct) }) : tr("day_none", values);
}

// --- Raster ----------------------------------------------------------------------------------------------------
function cellShape(level) {
  return [svgEl("rect", { width: 10, height: 10, rx: 1.5, class: "kalender-field" }),
    svgEl("path", { d: SYMBOLS[level], class: "kalender-symbol" })];
}

function svgText(attrs, text) {
  const node = svgEl("text", attrs);
  node.textContent = text;
  return node;
}

function legend() {
  return el("ul", { class: "kalender-legend", "aria-label": tr("legend_label") }, LEVELS.map((level) => {
    const swatch = svgEl("svg", { class: "kalender-swatch", viewBox: "0 0 10 10", "data-level": level, "aria-hidden": "true" });
    swatch.append(...cellShape(level));
    return el("li", {}, swatch, el("span", { text: tr(`legend.${level}`) }));
  }));
}

function grid(view, narrow, current) {
  const size = narrow ? 18 : 11;
  const step = narrow ? 21 : 13;
  const index = (day) => Math.round((toMs(day) - toMs(view.start)) / DAY_MS);
  const weeks = Math.floor(index(view.last) / 7) + 1;
  const x = (day) => LEFT + Math.floor(index(day) / 7) * step;
  const y = (row) => TOP + row * step;
  const svg = svgEl("svg", { class: "kalender-grid", "data-range": narrow ? "quarter" : "year", role: "grid",
    viewBox: `0 0 ${LEFT + weeks * step} ${TOP + 7 * step}`, "aria-label": tr("grid_label"), "aria-describedby": "kalender-hint",
    "aria-readonly": "true", "aria-colcount": weeks + 1 });

  // Monatsnamen über der Woche mit dem Monatsersten; am linken Rand nur, wenn bis zum nächsten Platz ist.
  const months = svgEl("g", { "aria-hidden": "true" });
  const starts = [view.start];
  for (let day = shiftDay(view.start, 1); day <= view.last; day = shiftDay(day, 1)) if (day.endsWith("-01")) starts.push(day);
  if (starts.length > 1 && x(starts[1]) - x(starts[0]) < 30) starts.shift();
  for (const day of starts) {
    if (x(day) + 22 > LEFT + weeks * step) continue;   // ragte rechts hinaus
    months.append(svgText({ x: x(day), y: 11, class: "kalender-axis" }, dateText(day, { month: "short" })));
  }
  svg.append(months);

  const cells = new Map();
  const rows = [0, 1, 2, 3, 4, 5, 6].map((i) => {
    const row = svgEl("g", { role: "row" });
    const day = shiftDay(view.start, i);
    // Beschriftet ist jede zweite Zeile, vorgelesen werden alle.
    row.append(svgText({ x: 0, y: y(i) + size * 0.8, class: "kalender-axis", role: "rowheader", "aria-colindex": 1,
      "aria-label": dateText(day, { weekday: "long" }) }, i % 2 ? "" : dateText(day, { weekday: "short" })));
    svg.append(row);
    return row;
  });
  for (let day = view.start; day < view.first; day = shiftDay(day, 1)) {
    rows[weekday(day)].append(svgEl("rect", { x: x(day) + 0.5, y: y(weekday(day)) + 0.5, width: size - 1, height: size - 1, rx: 1.5,
      class: "kalender-before", "aria-hidden": "true" }));
  }
  for (const item of view.days) {
    const { day, level } = item;
    const label = dayText(item);
    const cell = svgEl("g", { class: "kalender-cell", role: "gridcell", tabindex: -1, "data-day": day, "data-level": level,
      "data-focus-key": `kalender-${day}`, "aria-label": label, "aria-colindex": Math.floor(index(day) / 7) + 2,
      "aria-current": day === current ? "date" : null, transform: `translate(${x(day)} ${y(weekday(day))}) scale(${size / 10})` });
    const title = svgEl("title");
    title.textContent = label;
    cell.append(title, ...cellShape(level));
    rows[weekday(day)].append(cell);
    cells.set(day, cell);
  }
  return { svg, cells };
}

// --- Tabelle ----------------------------------------------------------------------------------------------------
function dayTable(days) {
  const head = [[t("pages.report.col.day")], [tr("col_level")], [t("pages.report.col.synced"), 1], [t("pages.report.col.holdover"), 1],
    [t("pages.report.col.coverage"), 1], [t("pages.report.col.max"), 1]];
  const rows = days.slice().reverse().map(({ day, level, row }) => el("tr", {},
    el("td", { text: dateText(day, { day: "2-digit", month: "2-digit", year: "numeric" }) }),
    el("td", { text: tr(`level.${level}`) }),
    el("td", { class: "num", text: fmtPct(row?.synced_pct) }),
    el("td", { class: "num", text: fmtPct(row?.holdover_pct) }),
    el("td", { class: "num", text: fmtPct(row?.coverage_pct) }),
    el("td", { class: "num", text: fmtSeconds(row?.max_offset_s) })));
  return el("div", { class: "table-scroll kalender-table", tabindex: "0", role: "region", "aria-label": t("pages.report.daily_title") },
    stackTable(el("table", { class: "bericht-table" },
      el("thead", {}, el("tr", {}, head.map(([text, num]) => el("th", { scope: "col", class: num ? "num" : null, text })))),
      el("tbody", {}, rows))));
}

function tableBox(data, state) {
  const box = el("details", { class: "kalender-details no-print" }, el("summary", { text: tr("table_show") }));
  let filled = false;
  // Bis zu 370 Zeilen: erst bauen, wenn jemand sie öffnet.
  const fill = () => { if (!filled) { filled = true; box.append(dayTable(calendarDays(data).days)); } };
  box.addEventListener("toggle", () => { state.calendarTable = box.open; if (box.open) fill(); });
  if (state.calendarTable) { box.open = true; fill(); }
  return box;
}

/**
 * Jahreskalender als Knoten (Inhalt einer Karte).
 * data: Antwort von /api/history/days. opts:
 *   onDay(day)      Klick, Enter oder Leertaste auf einem Tag, dessen Bericht es noch gibt
 *   hasReport(day)  gibt es den Bericht dieses Tages noch? Sonst bleiben nur die Tageswerte. Standard: ja
 *   narrow          drei Monate statt ein Jahr. Standard: nach der Fensterbreite
 *   current         Tag, dessen Bericht gerade offen ist (markiert)
 *   state           Objekt, das Neuzeichnen überlebt (ctx.uiState): Tag des Tabstopps, Tabelle offen
 */
export function calendarView(data, opts = {}) {
  const narrow = opts.narrow ?? (typeof window !== "undefined" && window.innerWidth <= NARROW_MAX);
  const state = opts.state || {};
  const view = calendarDays(data, narrow);
  if (!view || !view.days.length) return el("div", { class: "kalender" }, emptyState(tr("empty")));
  const items = new Map(view.days.map((item) => [item.day, item]));
  const { svg, cells } = grid(view, narrow, opts.current);
  const detail = el("p", { class: "kalender-detail no-print", "aria-hidden": "true" });
  const status = el("p", { class: "kalender-status no-print", role: "status" });

  let active = [state.calendarDay, opts.current].find((day) => items.has(day)) || view.last;
  const show = (day) => { detail.textContent = dayText(items.get(day)); };
  const setActive = (day) => {
    if (day !== active) status.textContent = "";   // der Hinweis galt dem vorigen Tag
    cells.get(active).setAttribute("tabindex", "-1");
    active = day;
    state.calendarDay = day;
    cells.get(day).setAttribute("tabindex", "0");
    show(day);
  };
  cells.get(active).setAttribute("tabindex", "0");
  show(active);

  const choose = (day) => {
    setActive(day);
    const { row } = items.get(day);
    if (row && opts.onDay && (!opts.hasReport || opts.hasReport(day))) {
      status.textContent = "";
      opts.onDay(day);
    } else status.textContent = tr(row ? "only_values" : "no_values", { day: longDay(day) });
  };
  const dayOf = (event) => event.target?.closest?.("[data-day]")?.getAttribute("data-day");
  // Am Rahmen statt am SVG: Mit einem focusin-Empfänger macht Chromium das SVG selbst zum Tabstopp.
  const board = el("div", { class: "kalender-board" }, svg);
  board.addEventListener("click", (event) => { const day = dayOf(event); if (day) choose(day); });
  board.addEventListener("focusin", (event) => { const day = dayOf(event); if (day) setActive(day); });
  board.addEventListener("pointerover", (event) => { const day = dayOf(event); if (day) show(day); });
  board.addEventListener("pointerleave", () => show(active));
  board.addEventListener("keydown", (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;   // z. B. Alt+Pfeil: zurück im Browser
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(active); return; }
    const target = moveDay(active, event.key, view.first, view.last);
    if (target === null) return;
    event.preventDefault();
    setActive(target);
    cells.get(target).focus();
  });

  const counted = countText(view.days);
  return el("div", { class: "kalender" }, board, counted ? el("p", { class: "kalender-count", text: counted }) : null, detail, status, legend(),
    el("p", { class: "field-help no-print", id: "kalender-hint", text: tr("hint") }), tableBox(data, state));
}
