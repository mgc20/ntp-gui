// Die Geräteliste (#/clients): eine Zeile je Gerät, egal ob es fragt, regelmäßig geprüft wird oder beides. Zahlen als Filter,
// Suche, Namen einzeln oder der Reihe nach, Auswahl für mehrere und Rückfragen („Ist das Tablet?“) direkt in der Zeile.
// Alles Weitere zu einem Gerät steht im Dialog (devicedialog.js).
//
// Die Seite wird alle paar Sekunden neu gebaut. Was offen ist (Feld, Reihe, Auswahl), liegt darum in ctx.uiState. Solange
// etwas offen ist, bleibt die Reihenfolge stehen, damit nichts unter dem Finger wegrutscht.
import { t as tr } from "../i18n.js";
import { el, apiGet, apiPost, fmtDate, fmtNumber, fmtLogInterval, isNum, storageGet, storageSet } from "../util.js";
import { card, infoButton, badge, toast, loadingOr, isPopoverOpen } from "../ui.js";
import { agoText, useDevices, refreshDevices, deviceView, deviceHref, DEVICES_KEY, DEVICES_URL } from "../devicemodel.js";
import { fmtOffset, fmtInterval, offsetTone, STATE_TONE } from "./clientdetail.js";
import { STATES, byNotice, hasQuestion, isQuiet } from "./clientstate.js";
import { radarCard, highlight } from "./clientradar.js";
import { openDevice, openNewDevice, openListSettings, confirmRemove } from "./devicedialog.js";
import { icon } from "../icons.js";

const COLUMNS_KEY = "ntp-gui-client-columns";
const MOBILE_QUERY = "(max-width: 640px)";
const MONTH = 30 * 86400;
const MAX_ITEMS = 200;       // so viele Geräte nimmt POST /api/clients/devices auf einmal

export function isMobile() {
  try { return Boolean(window.matchMedia && window.matchMedia(MOBILE_QUERY).matches); } catch (error) { return false; }
}

// --- Zeilen ------------------------------------------------------------------------------
/** Was Liste, Bild und „Problem lösen“ über ein Gerät wissen. address: Schlüssel im Bild (ohne eigene Adresse die Kennung). */
export function deviceRows(answer) {
  return (answer?.devices || []).map((device) => {
    const view = deviceView(device, answer.now);
    return { device, now: answer.now, id: device.id, address: device.id.startsWith("own:") ? device.id : device.main || device.id, name: view.label, href: deviceHref(device),
      state: view.state, extras: view.extras, offset: view.offset, offsetFrom: view.offsetFrom, age: view.age,
      offsetText: view.offset === null ? "" : fmtOffset(view.offset, 1),
      lastText: view.age === null ? "" : agoText(view.age) };
  }).sort(byNotice);
}

/** Die Zahlen oben sind zugleich die Filter. */
export const SHOW = {
  all: () => true,
  wrong: (row) => row.state === "wrong",
  silent: (row) => isQuiet(row.state),
  new: (row) => Boolean(row.device.new),
  unnamed: (row) => !row.device.name,
};
const SERIES = ["new", "unnamed"];   // in diesen Filtern geht „Namen geben“ der Reihe nach

// Nach dem Benennen heißt „ip:…“ oft „d:…“: Ein Gerät gilt auch unter seinen Adressen als dasselbe.
const idsOf = (device) => [device.id, ...(device.addresses || []).map((ip) => `ip:${ip}`)];
const holds = (ids, device) => idsOf(device).some((id) => ids.has(id));

function matching(ui, rows) {
  const keep = ui.clientSeries?.keep;
  const show = keep ? (row) => holds(keep, row.device) : SHOW[ui.clientShow] || SHOW.all;
  const needle = (ui.clientFilter || "").trim().toLowerCase();
  const text = ({ device, name }) => [name, ...(device.addresses || []), device.check?.address, device.check?.alias].filter(Boolean).join(" ").toLowerCase();
  // Das Gerät mit dem offenen Namensfeld bleibt stehen, auch wenn sich sein Zustand beim Tippen ändert.
  const open = ui.nameEdit && new Set([ui.nameEdit.id]);
  return rows.filter((row) => (show(row) || open && holds(open, row.device)) && (!ui.clientGroup || row.device.group === ui.clientGroup) && (!needle || text(row).includes(needle)));
}

/** Reihenfolge einfrieren, solange ein Feld offen oder die Auswahl an ist. Neue Geräte kommen dann ans Ende. */
function arrange(ui, rows) {
  if (!ui.nameEdit && !ui.clientSeries && !ui.clientSelect) { ui.clientOrder = null; return rows; }
  if (!ui.clientOrder) ui.clientOrder = new Map(rows.map((row, i) => [row.id, i]));
  const place = (row) => { for (const id of idsOf(row.device)) if (ui.clientOrder.has(id)) return ui.clientOrder.get(id); return 1e9; };
  return [...rows].sort((a, b) => place(a) - place(b));
}

/** Schließt offene Felder und die Auswahl; getippte Namen einer Reihe werden noch gespeichert. */
export function closeList(ui) {
  if (ui.clientSeries) for (const item of new Set(ui.clientSeries.items.values())) saveItem(ui.clientSeries.ctx, item);
  ui.clientSeries = ui.nameEdit = ui.clientSelect = null;
}

// --- Spalten -----------------------------------------------------------------------------
const knownPower = (power) => isNum(power) && power < 64;   // 127 heißt bei chrony „noch unbekannt“
const MEASURABLE = { ok: "yes", "falsche Uhr": "yes", verschleiert: "hidden", "ohne Zeitstempel": "none" };
const dash = () => el("span", { class: "muted", text: "–" });

// * heißt: Diesen Wert kennt nur ntp-gui, chrony nicht. Ohne Adresse gibt es bei chrony nichts nachzusehen.
const hasStar = (row, key) => Boolean(row.device.main) && !isNum(row.device.chrony?.[key]);

/** Weicht um … ab? Ein alter Messwert sagt über ein verstummtes Gerät nichts mehr. */
const currentOffset = (row) => row.offset !== null && !(row.state === "silent" && row.offsetFrom === "passive");

/** Spalten der Liste (ohne „Gerät“). has(row): gibt es einen Messwert? main: steht auch in der kurzen Ansicht. */
export function clientColumns({ scores = {} } = {}) {
  const chrony = (row) => row.device.chrony || {};
  const entry = (row) => row.device.entry || {};
  const label = (key) => tr(`pages.clients.column.${key}`);
  const star = (row, key) => (hasStar(row, key) ? tr("pages.clients.star") : null);
  return [
    { key: "status", label: label("state"), help: "client_state", main: true, has: () => true, cell: stateCell },
    { key: "offset", label: label("offset"), help: "client_offset", num: true, main: true,
      has: currentOffset, cell: offsetCell },
    { key: "last", label: label("last"), help: "client_last", num: true, main: true,
      has: (row) => row.age !== null || isNum(row.device.check?.last_ok), cell: lastCell,
      title: (row) => (row.age === null ? null : star(row, "ntp_last_rx")) },
    { key: "packets", label: label("packets"), help: "client_packets", num: true,
      has: (row) => isNum(chrony(row).ntp_packets) || isNum(entry(row).requests),
      cell: (row) => (isNum(chrony(row).ntp_packets) ? fmtNumber(chrony(row).ntp_packets)
        : isNum(entry(row).requests) ? `${fmtNumber(entry(row).requests)}*` : "–"),
      title: (row) => (isNum(entry(row).requests) ? star(row, "ntp_packets") : null) },
    { key: "dropped", label: label("dropped"), help: "client_dropped", num: true,
      has: (row) => isNum(chrony(row).ntp_dropped), cell: (row) => fmtNumber(chrony(row).ntp_dropped) },
    { key: "interval", label: label("interval"), help: "client_interval", num: true,
      has: (row) => knownPower(chrony(row).ntp_interval), cell: (row) => (knownPower(chrony(row).ntp_interval) ? fmtLogInterval(chrony(row).ntp_interval) : "–") },
    { key: "state", label: label("measurable"), help: "client_measurable", has: (row) => Boolean(entry(row).state),
      cell: (row) => (entry(row).state ? badge(MEASURABLE[entry(row).state] ? tr(`pages.clients.measurable.${MEASURABLE[entry(row).state]}`) : "–", STATE_TONE[entry(row).state] || "muted", entry(row).state_text) : dash()) },
    { key: "score", label: label("score"), help: "client_score", num: true, has: (row) => isNum(scores[row.device.main]?.score),
      cell: (row) => scoreCell(scores[row.device.main]) },
  ];
}

/** Nur Spalten, in denen mindestens eine Zeile einen Messwert hat. */
export function visibleColumns(columns, rows) {
  return columns.filter((col) => rows.some((row) => col.has(row)));
}

/** Kurze Ansicht: die Hauptspalten. Ohne eine einzige messbare Uhr rückt „Anfragen“ nach. */
export function shortColumns(columns) {
  const main = columns.filter((col) => col.main);
  return main.some((col) => col.key === "offset") ? main : columns.filter((col) => col.main || col.key === "packets");
}

export function stateMark(state) {
  return el("span", { class: "state-mark", "data-shape": STATES[state].shape, "data-tone": STATES[state].tone, "aria-hidden": "true" });
}

/** „fragt sehr oft, alle 2 s“; sonst das Wort zum Zustand. */
function stateText(row) {
  const { entry, chrony } = row.device;
  const power = isNum(entry?.poll) ? entry.poll : chrony?.ntp_interval;
  const every = isNum(entry?.interval) ? entry.interval : isNum(power) && power >= 0 && power < 3 ? 2 ** power : null;
  return row.state === "chatty" && every !== null ? tr("pages.clients.state_every", { interval: fmtInterval(every) }) : tr(`pages.clients.state.${row.state}`);
}

const extrasText = (row) => row.extras.filter((key) => !key.endsWith(".new")).map((key) => tr(key)).join(" · ");

function stateCell(row) {
  const extras = extrasText(row);
  return el("span", { class: "client-state" },
    el("span", { class: "state-cell", title: row.state === "unknown" ? row.device.entry?.state_text || null : null },
      stateMark(row.state), el("span", { text: stateText(row) })),
    extras ? el("span", { class: "client-sub", text: extras }) : null);
}

function offsetCell(row) {
  if (!currentOffset(row)) return dash();
  const { entry } = row.device;
  const range = row.offsetFrom === "passive" && isNum(entry.min) && isNum(entry.max)
    ? `${fmtOffset(entry.min)} … ${fmtOffset(entry.max)} · ${tr("pages.clients.measurements", { count: entry.count })}` : null;
  // Die Farbe folgt dem Zustand: Bei geprüften Geräten gilt deren Toleranz.
  const tone = ["ok", "off", "wrong"].includes(row.state) ? STATES[row.state].tone : offsetTone(row.offset);
  return el("span", { class: "client-value" },
    el("span", { class: "offset-value", "data-tone": tone, title: range, text: row.offsetText }),
    row.offsetFrom === "chrony" ? el("span", { class: "client-sub", text: tr("pages.clients.by_device") }) : null);
}

function lastCell(row) {
  if (row.age !== null) return `${row.lastText}${hasStar(row, "ntp_last_rx") ? "*" : ""}`;
  const { check } = row.device;
  if (!isNum(check?.last_ok)) return "–";
  return el("span", { class: "client-value" }, el("span", { text: agoText(row.now - check.last_ok) }),
    el("span", { class: "client-sub", text: tr("pages.clients.checked_last") }));
}

function scoreCell(q) {
  return q && isNum(q.score) ? el("span", { class: "score-value", "data-tone": q.tone || "muted", title: q.grade || null, text: String(q.score) }) : dash();
}

// --- Namen ---------------------------------------------------------------------------------
// Beide Wege speichern über POST /api/clients/devices (nur der Name). Die Antwort ist die neue Zeile; ihre Kennung gilt.
async function postName(ctx, item) {
  const { device } = await apiPost("/api/clients/devices", { action: "update", items: [{ id: item.id, rev: item.rev }], name: item.value.trim() });
  const list = ctx.uiState.clientAnswer?.devices;
  const at = list ? list.findIndex((d) => d.id === item.id) : -1;
  if (at >= 0) list[at] = device;
  for (const key of ["clientoffsets", "clientoverview", "clientgroups", `clientdetail:${device.main}`, `clientdetail:${device.id}`]) ctx.invalidate(key);
  item.id = device.id;
  item.rev = device.rev;
  return device;
}

// Fragt an der Adresse inzwischen ein anderes Gerät, lehnt der Server ab. Der Text bleibt stehen, die Zeile wird neu geholt.
// Erst wer im Feld selbst noch einmal speichert (asked), meint das Gerät, das jetzt dort steht; nie von selbst.
function nameFailed(ctx, item, error) {
  item.error = tr("pages.clients.name_failed", { message: error.message });
  if (error.code !== "DEVICE_CHANGED") return;
  item.renew = item.asked = true;
  refreshDevices(ctx);
}

/** false: Dort steht jetzt ein Gerät mit eigenem Namen. Den darf ein offenes Feld nie überschreiben, es geht zu. */
function renewed(item, device) {
  if (!item.renew || (item.id === device.id && item.rev === device.rev)) return true;
  if ((device.name || "") !== item.saved) { toast(`${item.value.trim()}: ${item.error}`, "crit"); return false; }
  Object.assign(item, { id: device.id, rev: device.rev, renew: false });
  return true;
}

function dropItem(ui, item) {
  if (ui.nameEdit === item) ui.nameEdit = null;
  for (const [id, other] of ui.clientSeries?.items || []) if (other === item) ui.clientSeries.items.delete(id);
}

const newItem = (row) => ({ id: row.id, rev: row.device.rev, value: row.device.name || "", saved: row.device.name || "", error: "", busy: false, ip: row.device.main });

/** Woran erkenne ich das Gerät? Adresse, Hersteller und DNS-Name, soweit bekannt. */
async function identify(ctx, ip, node) {
  const hints = ctx.uiState.clientHints || (ctx.uiState.clientHints = new Map());
  if (!ip) return;
  if (!hints.has(ip)) {
    try {
      const detail = await apiGet(`/api/clients/detail?ip=${encodeURIComponent(ip)}`);
      hints.set(ip, [detail.mac?.vendor, detail.rdns].filter(Boolean).join(" · "));
    } catch (error) { return; }   // ohne Auskunft bleibt die Adresse stehen
  }
  if (hints.get(ip)) node.textContent = `${ip} · ${hints.get(ip)}`;
}

function nameInput(item, key, label) {
  return el("input", { type: "text", class: "name-input", maxlength: "64", value: item.value, autocomplete: "off", enterkeyhint: "next",
    placeholder: tr("pages.clients.name_placeholder"), "data-focus-key": `name-input:${key}`,
    "aria-label": tr("pages.clients.name_input", { address: label }), "aria-invalid": item.error ? "true" : null, "aria-describedby": `name-note:${key}` });
}

const addressOf = (row) => row.device.main || row.device.check?.address || "";

/** Ein Name allein: Feld mit „Speichern“ und ✕. */
function singleEditor(ctx, row) {
  const ui = ctx.uiState;
  const edit = ui.nameEdit;
  const field = nameInput(edit, "one", addressOf(row) || row.name);
  field.disabled = edit.busy;
  const hint = el("span", { class: "client-sub", text: addressOf(row) });
  const close = () => { ui.nameEdit = null; ui.nameFocus = `name-edit:${edit.id}`; ctx.rerender(); };
  const save = async () => {
    if (edit.busy) return;
    edit.busy = true;
    edit.error = "";
    ctx.rerender();
    try {
      const device = await postName(ctx, edit);
      if (ui.nameEdit === edit) { ui.nameEdit = null; ui.nameFocus = `name-edit:${device.id}`; ui.nameShow = true; }
      toast(tr(device.name ? "pages.clients.name_saved" : "pages.clients.name_removed"));
      refreshDevices(ctx);
    } catch (error) {
      edit.busy = false;
      edit.focus = true;
      nameFailed(ctx, edit, error);
      ctx.rerender();
    }
  };
  const remember = () => { edit.value = field.value; edit.selection = [field.selectionStart, field.selectionEnd]; };
  for (const type of ["input", "keyup", "click"]) field.addEventListener(type, remember);
  field.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Enter") { event.preventDefault(); remember(); save(); }
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
  });
  ctx.afterRender(() => {
    if (!field.isConnected || edit.busy) return;
    // Nur beim Öffnen und nach einem Fehler. Sonst hält focus.js den Fokus; wer neben das Feld tippt, bleibt draußen.
    if (edit.focus) {
      field.focus();
      try { field.setSelectionRange(...(edit.selection || [field.value.length, field.value.length])); } catch (error) { /* Feldtyp ohne Auswahl */ }
      edit.focus = false;
    }
    identify(ctx, edit.ip, hint);
  });
  return el("div", { class: "name-cell is-editing" },
    el("div", { class: "name-edit-box is-single" }, field,
      // In der Tabelle ist neben dem Feld nur Platz für ein Zeichen.
      el("button", { type: "button", class: "button primary", "data-focus-key": "name-save", text: isMobile() ? tr("pages.clients.save") : "✓", title: tr("pages.clients.save"),
        "aria-label": tr("pages.clients.save"), disabled: edit.busy || null, onclick: save }),
      el("button", { type: "button", class: "icon-button", "aria-label": tr("pages.clients.cancel"), title: tr("pages.clients.cancel"), text: "✕", onclick: close })),
    hint,
    el("span", { class: "inline-error", id: "name-note:one", role: "alert", text: edit.error }));
}

// Der Reihe nach: Jede sichtbare namenlose Zeile zeigt schon ihr Feld, damit der Fokus im selben Tastendruck weiterspringt
// (sonst klappt am Handy die Tastatur zu). Gespeichert wird im Hintergrund, geändert wird dabei nur die eigene Zeile.
function openSeries(ctx, rows, first) {
  const ui = ctx.uiState;
  const shown = matching(ui, rows);
  ui.nameEdit = null;
  ui.clientSeries = { ctx, items: new Map(), keep: new Set(shown.map((row) => row.id)), focus: first.id };
  ctx.rerender();
}

/** Jede namenlose Zeile der Reihe bekommt ein Feld. Steht dort noch eine Rückfrage („Ist das Tablet?“), geht die vor. */
function fillSeries(ctx, rows) {
  const { clientSeries: series } = ctx.uiState;
  const open = rows.filter((row) => !row.device.name && holds(series.keep, row.device));
  for (const row of open) if (!asks(ctx, row) && !seriesItem(ctx.uiState, row.device)) series.items.set(row.id, newItem(row));
  series.asking = open.filter((row) => asks(ctx, row)).length;
}

const seriesItem = (ui, device) => { for (const id of idsOf(device)) if (ui.clientSeries?.items.has(id)) return ui.clientSeries.items.get(id); return null; };

function showItem(ui, item) {
  const { nodes } = item;
  if (nodes) {
    const done = Boolean(item.saved) && item.value.trim() === item.saved && !item.error;
    nodes.box.classList.toggle("is-saved", done);
    nodes.note.classList.toggle("inline-error", Boolean(item.error));
    nodes.note.textContent = item.error || (done ? tr("pages.clients.name_saved") : "");
    if (item.error) nodes.field.setAttribute("aria-invalid", "true"); else nodes.field.removeAttribute("aria-invalid");
  }
  if (ui.clientSeries?.count) ui.clientSeries.count.textContent = seriesText(ui.clientSeries);
}

function seriesText(series) {
  const items = [...new Set(series.items.values())];
  const done = items.filter((item) => item.saved).length;
  return done === items.length && !series.asking ? tr("pages.clients.series.all") : tr("pages.clients.series.count", { n: done, total: items.length + (series.asking || 0) });
}

function saveItem(ctx, item) {
  const ui = ctx.uiState;
  if (item.busy || item.asked || !item.value.trim() || item.value.trim() === item.saved) return item.busy || null;
  const sent = item.value.trim();
  item.error = "";
  item.busy = postName(ctx, item).then(() => { item.saved = sent; }, (error) => {
    nameFailed(ctx, item, error);
    // Ist die Reihe schon zu, steht die Zeile nicht mehr da: dann als Meldung.
    if (!item.nodes?.field.isConnected) toast(`${sent}: ${item.error}`, "crit");
  }).then(() => {
    item.busy = null;
    ui.clientSeries?.items.set(item.id, item);
    showItem(ui, item);
    if (!item.error && item.value.trim() !== item.saved) return saveItem(ctx, item);   // inzwischen weitergetippt
    return null;
  });
  return item.busy;
}

async function closeSeries(ctx) {
  const ui = ctx.uiState;
  const items = [...new Set(ui.clientSeries.items.values())];
  await Promise.all(items.map((item) => saveItem(ctx, item)));
  const failed = items.find((item) => item.error);
  if (failed && ui.clientSeries) { failed.nodes?.field.focus(); return; }
  ui.clientSeries = null;
  ui.nameFocus = `client-show:${ui.clientShow || "all"}`;
  refreshDevices(ctx);
}

function seriesEditor(ctx, row, item) {
  const ui = ctx.uiState;
  const field = nameInput(item, row.id, addressOf(row));
  const hint = el("span", { class: "client-sub", text: [addressOf(row), row.lastText].filter(Boolean).join(" · ") });
  const note = el("span", { class: "name-note", id: `name-note:${row.id}`, role: "status" });
  const next = () => {
    item.asked = false;
    const fields = [...document.querySelectorAll("#main .client-list .name-input")];
    const after = fields.slice(fields.indexOf(field) + 1).find((other) => !other.closest(".is-saved"));
    if (after) after.focus();
    else { saveItem(ctx, item); document.querySelector('[data-focus-key="client-series-end"]')?.focus(); }
  };
  field.addEventListener("input", () => { item.value = field.value; item.error = ""; item.asked = false; showItem(ui, item); });
  field.addEventListener("focus", () => identify(ctx, item.ip, hint));
  field.addEventListener("blur", () => { if (ui.clientSeries) saveItem(ctx, item); });
  field.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Enter") { event.preventDefault(); next(); }
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); item.value = item.saved; closeSeries(ctx); }
  });
  const box = el("div", { class: "name-cell is-editing" },
    el("div", { class: "name-edit-box" }, field,
      // Der Fokus bleibt beim Tippen im Feld, sonst ginge am Handy die Tastatur zu.
      el("button", { type: "button", class: "button name-next", text: tr("pages.clients.series.next"), tabindex: "-1",
        onmousedown: (event) => event.preventDefault(), onclick: next })),
    el("div", { class: "name-hints" }, hint, note));
  item.nodes = { field, box, note };
  showItem(ui, item);
  if (ui.clientSeries.focus === row.id) {
    ctx.afterRender(() => { field.focus(); ui.clientSeries.focus = null; });
  }
  return box;
}

function seriesBar(ctx) {
  const { clientSeries: series } = ctx.uiState;
  series.count = el("span", { role: "status", text: seriesText(series) });
  return el("div", { class: "save-bar client-bar" },
    el("span", { class: "client-bar-text" }, series.count, el("span", { class: "client-sub client-keys", text: tr("pages.clients.series.keys") })),
    el("div", { class: "save-actions" }, el("button", { type: "button", class: "button primary", "data-focus-key": "client-series-end",
      text: tr("pages.clients.done"), onclick: () => closeSeries(ctx) })));
}

// --- Rückfragen in der Zeile ---------------------------------------------------------------
async function answer(ctx, row, action) {
  const ui = ctx.uiState;
  if (ui.clientAsk) return;
  ui.clientAsk = row.id;
  ctx.rerender();
  try {
    const { device } = await apiPost("/api/clients/devices", { action, items: [{ id: row.id, rev: row.device.rev }], device: row.device.suggestion.device });
    ui.nameFocus = `client-more:${device?.id || row.id}`;   // die Knöpfe verschwinden, die Tastatur bleibt in der Zeile
  } catch (error) {
    toast(error.message, "crit");
  }
  ui.clientAsk = null;
  refreshDevices(ctx);
}

function question(ctx, row) {
  const { kind, name } = row.device.suggestion;
  const busy = ctx.uiState.clientAsk ? true : null;
  const text = tr(`pages.clients.ask.${kind}`, { name });
  const button = (action, label, cls) => el("button", { type: "button", class: `button ${cls}`, disabled: busy, text: tr(`pages.clients.ask.${label}`, { name }),
    "aria-label": `${tr(`pages.clients.ask.${label}`, { name })}: ${text}`, "data-focus-key": `client-ask:${row.id}:${action}`, onclick: () => answer(ctx, row, action) });
  const changed = kind === "changed";
  return el("div", { class: "client-ask" }, el("span", { text }),
    el("span", { class: "client-ask-buttons" }, button("confirm", changed ? "same" : "yes", "client-yes"), button("reject", changed ? "other" : "no", "")));
}

const asks = (ctx, row) => !ctx.readonly && hasQuestion(row.device);

// --- Zeile -----------------------------------------------------------------------------------
function nameCell(ctx, row, rows) {
  const ui = ctx.uiState;
  const { device } = row;
  const item = seriesItem(ui, device);
  const open = item || (ui.nameEdit && holds(new Set([ui.nameEdit.id]), device) ? ui.nameEdit : null);
  if (open && !renewed(open, device)) dropItem(ui, open);
  else if (open) return item ? seriesEditor(ctx, row, item) : singleEditor(ctx, row);
  const calm = Boolean(ui.clientSelect || ui.clientSeries);
  const address = addressOf(row);
  const more = (device.addresses || []).length - 1;
  const text = [device.name ? el("strong", { text: device.name }) : el("strong", { class: "mono", text: address }),
    device.name ? el("span", { class: address ? "mono client-sub" : "client-sub", text: address || tr("pages.clients.no_address") }) : null,
    device.new ? el("span", { class: "client-new", text: tr("pages.clients.extra.new") }) : null];
  const give = !device.name && !asks(ctx, row);
  const edit = () => {
    if (give && SERIES.includes(ui.clientShow)) { openSeries(ctx, rows, row); return; }
    ui.nameEdit = { ...newItem(row), focus: true };
    ctx.rerender();
  };
  const label = tr(device.name ? "pages.clients.name_change" : "pages.clients.name_add");
  const props = { type: "button", "data-focus-key": `name-edit:${row.id}`, "aria-label": `${label}: ${row.name}`, onclick: edit };
  return el("div", { class: give && !calm && !ctx.readonly ? "name-cell is-nameless" : "name-cell" },
    calm ? el("span", { class: "client-link" }, text) : el("a", { href: row.href, class: "client-link" }, text),
    more > 0 ? el("span", { class: "client-sub", title: device.addresses.join("\n"), text: tr("pages.clients.more_addresses", { count: more }) }) : null,
    calm || ctx.readonly ? null : give ? el("button", { ...props, class: "name-edit name-give", text: label })
      : el("button", { ...props, class: "name-edit", title: label }, el("span", { "aria-hidden": "true", text: "✎" })));
}

/** Das Gerät mit dem Fokus ist weg: weiter bei der nächsten Zeile. */
function afterRemoved(ctx, row) {
  const keys = [...document.querySelectorAll("#main .client-more")].map((node) => node.dataset.focusKey);
  const at = keys.indexOf(`client-more:${row.id}`);
  ctx.uiState.nameFocus = keys[at + 1] || keys[at - 1] || "device-add";
  ctx.rerender();
}

function moreButton(ctx, row) {
  const { clientSelect, clientSeries, nameEdit } = ctx.uiState;
  if (clientSelect || clientSeries || nameEdit && holds(new Set([nameEdit.id]), row.device)) return null;
  return el("button", { type: "button", class: "client-more", "data-focus-key": `client-more:${row.id}`, title: tr("pages.clients.manage"),
    "aria-label": tr("pages.clients.manage_name", { name: row.name }), onclick: () => openDevice(ctx, row.id, { onRemoved: () => afterRemoved(ctx, row) }) }, icon("more", 20));
}

function pickBox(ctx, row) {
  const { clientSelect: select } = ctx.uiState;
  return select ? el("input", { type: "checkbox", class: "client-pick", checked: holds(select.ids, row.device) || null,
    "data-focus-key": `client-pick:${row.id}`, "aria-label": tr("pages.clients.select.one", { name: row.name }) }) : null;
}

/** Klick irgendwo in die Zeile: öffnet das Gerät, beim Auswählen setzt er das Häkchen. */
function rowClick(ctx, row, shown, event) {
  const ui = ctx.uiState;
  if (ui.clientSelect) { pick(ctx, row, shown, event.shiftKey); return; }
  if (event.target.closest("a, button, input, label, .is-editing") || String(window.getSelection?.() || "")) return;
  window.location.hash = row.href.slice(1);
}

function rowProps(ctx, row, shown) {
  const hot = ctx.uiState.clientRadar?.hot === row.address;
  const over = (address) => (event) => { if (event.pointerType !== "touch") highlight(ctx, address); };
  return { class: `client-row${ctx.uiState.clientSelect && holds(ctx.uiState.clientSelect.ids, row.device) ? " is-picked" : ""}${hot ? " is-hot" : ""}`,
    "data-address": row.address, "data-state": row.state, onpointerenter: over(row.address), onpointerleave: over(null),
    onclick: (event) => rowClick(ctx, row, shown, event) };
}

function tableRow(ctx, row, rows, shown, columns) {
  const box = pickBox(ctx, row);
  return el("tr", rowProps(ctx, row, shown),
    box ? el("td", { class: "client-pick-cell" }, box) : null,
    el("td", { class: "client-name" }, nameCell(ctx, row, rows), asks(ctx, row) && !ctx.uiState.clientSelect ? question(ctx, row) : null),
    columns.map((col) => el("td", { class: col.num ? "num" : null, title: col.title ? col.title(row) : null }, col.cell(row))),
    el("td", { class: "client-more-cell" }, moreButton(ctx, row)));
}

function cardRow(ctx, row, rows, shown, columns) {
  const props = rowProps(ctx, row, shown);
  const facts = [currentOffset(row) ? offsetCell(row) : null, lastCell(row)].filter((part) => part && part !== "–");
  const rest = columns.filter((col) => !col.main && col.has(row));
  return el("li", { ...props, class: `client-card ${props.class}` },
    el("div", { class: "client-card-head" }, pickBox(ctx, row), nameCell(ctx, row, rows), moreButton(ctx, row)),
    el("div", { class: "client-card-line" }, el("span", { class: "state-cell" }, stateMark(row.state), el("span", { text: stateText(row) })),
      facts.map((part) => el("span", { class: "client-fact" }, part))),
    extrasText(row) ? el("p", { class: "client-sub", text: extrasText(row) }) : null,
    asks(ctx, row) && !ctx.uiState.clientSelect ? question(ctx, row) : null,
    rest.length ? el("dl", { class: "client-card-facts" }, rest.map((col) => el("div", { class: "client-card-fact" },
      el("dt", { text: col.label }), el("dd", { class: col.num ? "num" : null, title: col.title ? col.title(row) : null }, col.cell(row))))) : null);
}

// --- Mehrere auf einmal ------------------------------------------------------------------------
function pick(ctx, row, shown, range) {
  const { clientSelect: select } = ctx.uiState;
  const on = !holds(select.ids, row.device);
  const at = shown.indexOf(row);
  const from = range ? shown.findIndex((other) => other.id === select.last) : -1;
  const span = from < 0 ? [row] : shown.slice(Math.min(at, from), Math.max(at, from) + 1);
  for (const one of span) {
    for (const id of idsOf(one.device)) select.ids.delete(id);
    if (on && select.ids.size < MAX_ITEMS) select.ids.add(one.id);
  }
  Object.assign(select, { last: row.id, note: on && select.ids.size >= MAX_ITEMS ? tr("pages.clients.select.max", { n: MAX_ITEMS }) : "" });
  ctx.rerender();
}

/** Darf „Alle“ dieses Gerät beim Filter „melden sich nicht“ mitnehmen? Nur, was seit über 30 Tagen still ist: weder gefragt
 * noch auf eine Prüfung geantwortet. Nur geprüfte Geräte nie. */
export function longSilent(row) {
  const { device } = row;
  return !device.id.startsWith("own:") && isNum(row.age) && row.age > MONTH && !(isNum(device.check?.last_ok) && row.now - device.check.last_ok <= MONTH);
}

function pickAll(ctx, shown) {
  const ui = ctx.uiState;
  const { clientSelect: select } = ui;
  const quiet = ui.clientShow === "silent";
  const wanted = (quiet ? shown.filter(longSilent) : shown).filter((row) => !holds(select.ids, row.device));
  if (!wanted.length && select.ids.size) Object.assign(select, { ids: new Set(), note: "" });
  else {
    for (const row of wanted.slice(0, MAX_ITEMS - select.ids.size)) select.ids.add(row.id);
    select.note = quiet ? tr("pages.clients.select.long_silent")
      : select.ids.size >= MAX_ITEMS ? tr("pages.clients.select.max", { n: MAX_ITEMS }) : "";
  }
  ctx.rerender();
}

function endSelect(ctx) {
  Object.assign(ctx.uiState, { clientSelect: null, nameFocus: "client-select:start" });
  ctx.rerender();
}

function selectBar(ctx, rows, shown) {
  const ui = ctx.uiState;
  const { clientSelect: select } = ui;
  const picked = rows.filter((row) => holds(select.ids, row.device));
  const hidden = picked.filter((row) => !shown.includes(row)).length;
  const act = async (run) => {
    select.busy = true;
    ctx.rerender();
    try { await run(); } catch (error) { toast(error.message, "crit"); }
    select.busy = false;
    if (document.activeElement === document.body) ui.nameFocus = "client-select:end";
    refreshDevices(ctx);
  };
  const mute = (on) => act(async () => {
    const { updated } = await apiPost("/api/clients/devices", { action: "mute", mute: on, items: picked.map(({ device: { id, rev } }) => ({ id, rev })) });
    toast(tr(on ? "pages.clients.select.muted" : "pages.clients.select.unmuted", { count: updated }));
  });
  const remove = () => act(async () => {
    if (!await confirmRemove(ctx, picked.map((row) => row.device))) return;   // meldet das Ergebnis selbst
    select.ids = new Set();
    select.note = "";
    ui.listTop = isMobile();
  });
  const button = (key, label, run, cls = "", need = true) => el("button", { type: "button", class: `button ${cls}`, text: label,
    disabled: select.busy || (need && !picked.length) || null, "data-focus-key": `client-select:${key}`, onclick: run });
  const all = picked.length && !shown.some((row) => !holds(select.ids, row.device) && (ui.clientShow !== "silent" || longSilent(row)));
  return el("div", { class: "save-bar client-bar", role: "group", "aria-label": tr("pages.clients.select.start") },
    el("span", { class: "client-bar-text", role: "status" },
      el("strong", { text: tr("pages.clients.select.count", { count: picked.length }) }),
      hidden || select.note ? el("span", { class: "client-sub", text: hidden ? tr("pages.clients.select.hidden", { count: hidden }) : select.note }) : null),
    el("div", { class: "save-actions" },
      button("all", all ? tr("pages.clients.select.none") : tr("pages.clients.select.all"), () => pickAll(ctx, shown), "", false),
      picked.some((row) => !row.device.mute) || !picked.length ? button("mute", tr("pages.clients.select.mute"), () => mute(true)) : null,
      picked.some((row) => row.device.mute) ? button("unmute", tr("pages.clients.select.unmute"), () => mute(false)) : null,
      button("remove", tr("pages.clients.select.remove"), remove, "danger"),
      button("end", tr("pages.clients.done"), () => endSelect(ctx), "primary", false)));
}

// --- Kopf: Zahlen, Suche, Gruppe ------------------------------------------------------------------
function choose(ctx, key) {
  const ui = ctx.uiState;
  if (ui.clientSeries) closeSeries(ctx);
  ui.nameEdit = null;
  ui.clientShow = key;
  if (ui.clientSelect) ui.clientSelect.note = "";
  ctx.rerender();
}

/** Große Zahl oben: Ein Klick filtert die Liste. Am Handy dieselben Filter als kurze Knöpfe. */
function heroFigure(ctx, key, count, mobile) {
  const active = (ctx.uiState.clientShow || "all") === key;
  const one = count === 1 ? "one" : "other";
  const shape = key === "wrong" ? "wrong" : key === "silent" ? "silent" : null;
  return el("button", { type: "button", class: mobile ? "client-chip" : "hero-figure", "data-tone": count && shape ? STATES[shape].tone : null,
    "aria-pressed": active ? "true" : "false", disabled: (shape && !count && !active) || null, "data-focus-key": `client-show:${key}`,
    onclick: () => choose(ctx, active ? "all" : key) },
  mobile ? [shape && count ? stateMark(shape) : null, el("span", { text: tr(`pages.clients.chip.${key}_${one}`, { n: fmtNumber(count) }) })]
    : [el("span", { class: "hero-number", text: fmtNumber(count) }), el("span", { class: "hero-label", text: tr(`pages.clients.hero.${key}_${one}`) })]);
}

const count = (rows, key) => rows.filter(SHOW[key]).length;

function groupSelect(ctx, groups, openGroups) {
  const ui = ctx.uiState;
  if (ui.clientGroup && !groups.some((group) => group.id === ui.clientGroup)) ui.clientGroup = null;
  if (!groups.length) return null;
  const select = el("select", { "aria-label": tr("pages.clients.group.label"), "data-focus-key": "client-group", onchange: () => {
    if (select.value === "manage") { select.value = String(ui.clientGroup || ""); select.blur(); openGroups(); return; }
    ui.clientGroup = Number(select.value) || null;
    ctx.rerender();
  } },
  el("option", { value: "", text: tr("pages.clients.group.all") }),
  groups.map((group) => el("option", { value: String(group.id), selected: ui.clientGroup === group.id || null, text: group.name })),
  el("option", { value: "manage", text: tr("pages.clients.group.manage") }));
  return select;
}

function foundLine(ctx, shown, total) {
  const ui = ctx.uiState;
  const filtered = !ui.clientSeries && ((ui.clientShow && ui.clientShow !== "all") || ui.clientGroup || (ui.clientFilter || "").trim());
  if (!filtered) return [];
  return [el("span", { role: "status", text: shown.length ? tr("pages.clients.found.some", { n: fmtNumber(shown.length), total: fmtNumber(total) }) : tr("pages.clients.found.none") }),
    el("button", { type: "button", class: "link", "data-focus-key": "client-reset", text: tr("pages.clients.found.reset"),
      onclick: () => { Object.assign(ui, { clientShow: "all", clientGroup: null, clientFilter: "" }); ctx.rerender(); } })];
}

// --- Seite -------------------------------------------------------------------------------------------
/** Die Liste lässt sich gerade nicht neu laden: Von wann ist, was hier steht? */
function outdatedLine(ctx, data) {
  return ctx.isOutdated?.(DEVICES_KEY) ? el("p", { class: "clientmon-note client-outdated", role: "status",
    text: tr("pages.clients.outdated", { time: fmtDate(data.now, { time: "medium" }) }) }) : null;
}

function statusLines(data) {
  return [
    data.checks?.error ? el("p", { class: "clientmon-note", role: "status", text: tr("pages.clients.checks_failed", { message: data.checks.error }) }) : null,
    !data.running ? el("p", { class: "clientmon-note" }, el("span", { text: tr("pages.clients.measure_off") }),
      el("span", { text: data.reason || tr("pages.clients.no_reason") }), " ", infoButton("clientmon_status"))
      : data.reason ? el("p", { class: "clientmon-note" }, el("span", { text: data.reason }), " ", infoButton("clientmon_status")) : null,
  ];
}

function emptyList(ctx) {
  return el("section", { class: "card client-empty" },
    el("h2", { text: tr("pages.clients.empty.title") }),
    el("p", { class: "card-sub", text: tr("pages.clients.empty.text") }),
    el("div", { class: "button-row" },
      el("a", { class: "button primary", href: "#/clients/einrichten", text: tr("pages.clients.area.setup") }),
      el("a", { class: "button", href: "#/clients/probleme", text: tr("pages.clients.area.problems") }),
      ctx.readonly ? null : el("button", { type: "button", class: "button", text: tr("pages.clients.empty.check"), onclick: () => openNewDevice(ctx) })));
}

/** Liste mit Bild. scores: Uhrgüte je Adresse, openGroups: führt zu den Gruppen weiter unten. */
export function deviceList(ctx, { scores = {}, openGroups = () => {} } = {}) {
  const ui = ctx.uiState;
  const data = useDevices(ctx);
  if (!Array.isArray(data?.devices)) return [card(tr("pages.clients.list.title"), {}, loadingOr(ctx, DEVICES_KEY, DEVICES_URL, tr("pages.clients.list.title")))];
  ui.clientAnswer = data;
  if (!data.devices.length) return [emptyList(ctx), outdatedLine(ctx, data), ...statusLines(data)];
  if (ctx.readonly) closeList(ui);
  if (ui.nameFocus) {
    const want = ui.nameFocus;
    ui.nameFocus = null;
    const show = ui.nameShow;
    ui.nameShow = false;
    const find = () => document.querySelector(`[data-focus-key="${CSS.escape(want)}"]`);
    ctx.afterRender(() => {
      find()?.focus({ preventScroll: true });
      // Die Zeile ist mit dem neuen Namen gewandert. Erst nach dem Zeichnen, das stellt die alte Stelle wieder her.
      if (show) queueMicrotask(() => find()?.scrollIntoView?.({ block: "nearest" }));
    });
  }
  // Mehrere entfernt: Die Liste ist jetzt kürzer, am Handy stünde man sonst weit darunter.
  if (ui.listTop) {
    ui.listTop = false;
    ctx.afterRender(() => queueMicrotask(() => document.querySelector("#main .client-list")?.scrollIntoView?.({ block: "start" })));
  }

  const mobile = isMobile();
  const sorted = deviceRows(data);
  const rows = arrange(ui, sorted);
  if (ui.nameEdit && !rows.some((row) => holds(new Set([ui.nameEdit.id]), row.device))) ui.nameEdit = null;
  if (ui.clientAll === undefined) ui.clientAll = storageGet(COLUMNS_KEY, false) === true;
  // Spalten ohne einen einzigen Messwert fallen weg (z. B. „Güte“, solange keine Uhr bewertbar ist).
  const filled = visibleColumns(clientColumns({ scores }), rows);
  const brief = shortColumns(filled);
  const columns = ui.clientAll ? filled : brief;
  if (ui.clientSeries) fillSeries(ctx, rows);
  let shown = matching(ui, rows);
  const body = () => shown.map((row) => (mobile ? cardRow : tableRow)(ctx, row, rows, shown, columns));

  const input = el("input", { type: "search", placeholder: tr("pages.clients.hero.search_hint"), "aria-label": tr("pages.clients.hero.search"),
    value: ui.clientFilter || "", "data-focus-key": "client-filter" });
  const found = el("p", { class: "client-found" }, foundLine(ctx, shown, rows.length));
  const list = mobile ? el("ul", { class: "client-cards", "aria-label": tr("pages.clients.cards_label") }, body()) : el("tbody", {}, body());
  // Nur die Zeilen tauschen: Ein Neuaufbau der Seite nähme dem Feld den Fokus.
  input.addEventListener("input", () => {
    ui.clientFilter = input.value;
    shown = matching(ui, rows);
    list.replaceChildren(...body());
    found.replaceChildren(...foundLine(ctx, shown, rows.length));
    ui.clientRepaint?.(shown);
  });
  const keys = ["all", "wrong", "silent", "new", "unnamed"].filter((key) => !SERIES.includes(key) || count(rows, key) || ui.clientShow === key);
  const hero = el("div", { class: mobile ? "client-hero is-brief" : "client-hero" },
    el("div", { class: "client-figures", role: "group", "aria-label": tr("pages.clients.hero.label") }, keys.map((key) => heroFigure(ctx, key, count(rows, key), mobile))),
    el("div", { class: "client-search" }, input, groupSelect(ctx, data.groups || [], openGroups)));

  const info = (col) => infoButton(col.help, col.label);
  const heads = [el("span", { class: "client-head-cell" }, `${tr("pages.clients.column.device")} `, infoButton("client_address")),
    ...columns.map((col) => el("span", { class: "client-head-cell" }, `${col.label} `, info(col)))];
  const starred = columns.some((col) => col.title && rows.some((row) => col.title(row)));
  const table = mobile ? list : el("div", { class: "table-scroll" }, el("table", { class: `clients-table${ui.clientSelect ? " is-selecting" : ""}` },
    el("thead", {}, el("tr", {},
      ui.clientSelect ? el("th", { class: "client-pick-cell", "aria-label": tr("pages.clients.select.start") }) : null,
      heads.map((head, i) => el("th", { class: i && columns[i - 1].num ? "num" : null }, head)),
      el("th", { class: "client-more-cell", "aria-label": tr("pages.clients.manage") }))),
    list));
  const calm = Boolean(ui.clientSelect || ui.clientSeries);
  const tool = (key, name, sign, run) => el("button", { type: "button", class: "icon-button", "data-focus-key": key, "aria-label": name, title: name, onclick: run }, sign);
  const actions = calm ? null : el("div", { class: "client-tools" },
    ctx.readonly ? null : el("button", { type: "button", class: "button", "data-focus-key": "client-select:start", text: tr("pages.clients.select.start"),
      onclick: () => { ui.nameEdit = null; ui.clientSelect = { ids: new Set(), note: "", last: null, busy: false };
        if (shown.length) ui.nameFocus = `client-pick:${shown[0].id}`;
        ctx.rerender(); } }),
    ctx.readonly ? null : mobile ? tool("device-add", tr("pages.clients.list.add"), "+", () => openNewDevice(ctx))
      : el("button", { type: "button", class: "button", "data-focus-key": "device-add", text: tr("pages.clients.list.add"), onclick: () => openNewDevice(ctx) }),
    tool("client-settings", tr("pages.clients.list.settings"), icon("settings", 18), () => openListSettings(ctx)));
  const toggle = filled.length > brief.length && !calm ? el("button", { type: "button", class: "link", "data-focus-key": "client-columns",
    "aria-pressed": ui.clientAll ? "true" : "false", text: tr(ui.clientAll ? "pages.clients.hero.few_columns" : "pages.clients.hero.all_columns"),
    onclick: () => { ui.clientAll = !ui.clientAll; storageSet(COLUMNS_KEY, ui.clientAll); ctx.rerender(); } }) : null;

  const listCard = card(tr("pages.clients.list.title"), { class: "client-list", actions,
    badge: infoButton(null, tr("pages.clients.list.title"), { title: tr("pages.clients.list.title"), text: tr("pages.clients.list.help") }) },
  outdatedLine(ctx, data), ...statusLines(data).slice(0, 1), found, table,
  el("div", { class: "client-foot" },
    // Nur für das ⓘ im Titel: Es sammelt die Erklärungen der Spalten ein (gatherInfos).
    mobile ? el("p", { hidden: true }, heads) : null,
    starred ? el("p", { class: "field-help", text: tr("pages.clients.star") }) : null, toggle),
  ...statusLines(data).slice(1));
  const endByKey = (event) => {
    if (event.key !== "Escape" || !ui.clientSelect || ui.clientSelect.busy || isPopoverOpen() || event.defaultPrevented) return;
    event.preventDefault();
    endSelect(ctx);
  };
  const slot = el("div", { class: "client-bar-slot", onkeydown: endByKey }, ui.clientSeries ? seriesBar(ctx) : ui.clientSelect ? selectBar(ctx, rows, shown) : null);
  // Die Suche ändert, was „Alle“ meint: Leiste mitziehen.
  ui.clientRepaint = ui.clientSelect ? (now) => slot.replaceChildren(selectBar(ctx, rows, now)) : null;
  // Die Liste steht immer zuerst; ab 1240 px rückt das Bild rechts daneben (app.css).
  return [hero, el("div", { class: `client-stage${ui.clientAll ? " is-wide" : ""}`, onkeydown: endByKey }, listCard, radarCard(ctx, sorted, data.now)),
    slot.childNodes.length ? slot : null];
}
