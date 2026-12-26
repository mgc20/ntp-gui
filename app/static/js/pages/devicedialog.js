// Dialog „Gerät verwalten“: Name, Notiz, Nachrichten, Grenzen, Prüfung, Adressen und Entfernen an einer Stelle, mit
// einem Speichern (POST /api/clients/devices, action "update", nur die geänderten Felder).
//
// Der Dialog hängt an document.body und nicht in #main: Die Seite darunter baut sich alle paar Sekunden neu, Eingaben und
// aufgeklappte Teile bleiben davon unberührt. Beim Öffnen wird alles gemerkt (base), getippt wird in eine Kopie (draft);
// paint() baut den Inhalt aus der Kopie. ⓘ und Toast lägen hinter dem offenen Dialog, darum stehen Erklärungen und Fehler
// als Text darin. Alles vom Server landet nur per textContent im DOM.
import { el, apiGet, apiPost, copyText, errorCode, fmtDate, fmtDuration, fmtNumber, isNum, selectContents, serverTime } from "../util.js";
import { toast } from "../ui.js";
import { t } from "../i18n.js";
import { everyText } from "./owndevices.js";
import { captureFocus, restoreFocus } from "../focus.js";
import { agoText, useDevices, refreshDevices, deviceView, deviceHref } from "../devicemodel.js";

const API = "/api/clients/devices";
const LIST = "#/clients";
const NAMES_MAX = 5;
const PICK_MAX = 30;
const WEEK = 7 * 86400;
const KINDS = { ntp: { label: "NTP", every: 64 }, chrony: { label: "chrony", every: 300 } };
const TOLERANCE_MS = 10;

// --- Rechnen (ohne DOM, in Node getestet) ------------------------------------------------------------
const show = (value) => (isNum(value) ? fmtNumber(value, 3, { group: false }) : "");

/** Zahl aus einem Feld: leer → null, „2,5“ und „2.5“ → 2.5, sonst undefined. */
export function readNumber(text) {
  const value = String(text ?? "").trim().replace(",", ".");
  if (!value) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : undefined;
}

/** Felder des Dialogs als flaches Objekt. detail: Antwort von /api/clients/detail (null = neues Gerät), checks: aus /api/clients/devices. */
export function draftOf(detail, checks = {}) {
  const device = detail?.device || {};
  const rule = detail?.rule || {};
  const check = device.check || null;
  return {
    name: device.name || "", note: detail?.note || "", mute: Boolean(device.mute), auto: device.auto !== false,
    silent_h: show(rule.silent_h), offset_ms: show(rule.offset_ms), offset_min: rule.offset_min ? show(rule.offset_min) : "",
    checked: Boolean(check), address: check ? check.address : device.main || "", kind: check?.kind || "ntp",
    interval_s: show(check?.interval_s), tolerance_ms: show(check?.tolerance_ms), expect_follow: check ? check.expect_follow !== false : true,
    enabled: Boolean(checks?.enabled), server_ip: checks?.server_ip || "",
  };
}

/** Nur was sich geändert hat, in der Form von POST action "update". bad: Felder, in denen keine Zahl steht. */
export function changes(base, draft) {
  const body = {};
  const bad = [];
  const number = (key, target, empty = null) => {
    if (draft[key].trim() === base[key]) return;
    const value = readNumber(draft[key]);
    if (value === undefined) bad.push(key);
    else target[key] = value === null ? empty : value;
  };
  if (draft.name.trim() !== base.name) body.name = draft.name.trim();
  if (draft.note.trim() !== base.note.trim()) body.note = draft.note.trim();
  if (draft.mute !== base.mute) body.mute = draft.mute;
  if (draft.auto !== base.auto) body.auto = draft.auto;
  const rule = {};
  number("silent_h", rule);
  number("offset_ms", rule);
  number("offset_min", rule, 0);
  if (Object.keys(rule).length) body.rule = rule;
  if (!draft.checked && base.checked) body.check = null;
  if (draft.checked) {
    const check = {};
    if (!base.checked || draft.address.trim() !== base.address) check.address = draft.address.trim();
    if (!base.checked || draft.kind !== base.kind) check.kind = draft.kind;
    // Neue Art: Leer gelassen nimmt der Server den üblichen Abstand dieser Art. Ein eingetragener geht immer mit, auch wenn
    // er dem bisherigen gleicht, sonst gälte still der übliche.
    if (!check.kind) number("interval_s", check);
    else if (draft.interval_s.trim()) {
      const value = readNumber(draft.interval_s);
      if (value === undefined) bad.push("interval_s"); else check.interval_s = value;
    }
    number("tolerance_ms", check);
    if (draft.expect_follow !== base.expect_follow) check.expect_follow = draft.expect_follow;
    if (Object.keys(check).length) body.check = check;
    if (draft.server_ip.trim() !== base.server_ip) body.server_ip = draft.server_ip.trim();
  }
  if (draft.enabled && !base.enabled) body.checks_enabled = true;
  return { body, bad, any: bad.length > 0 || Object.keys(body).length > 0 };
}

/** Getippte, noch nicht gespeicherte Werte auf einen neu geladenen Stand übertragen. */
export function rebase(base, draft, fresh) {
  return Object.fromEntries(Object.keys(fresh).map((key) => [key, draft[key] === base[key] ? fresh[key] : draft[key]]));
}

/** „nach 6 h Stille, ab 500 ms“ oder „keine“. */
export function limitsText({ silent_h: silent, offset_ms: offset }) {
  const hours = readNumber(silent);
  const ms = readNumber(offset);
  const parts = [isNum(hours) ? t("pages.device.limits.silent", { time: fmtDuration(hours * 3600) }) : null,
    isNum(ms) ? t("pages.device.limits.offset", { value: fmtNumber(ms, 3) }) : null].filter(Boolean);
  return parts.join(", ") || t("pages.device.limits.none");
}

/** „alle 64 s, Meldung ab 10 ms“. */
export function checkText({ kind, interval_s: interval, tolerance_ms: tolerance }) {
  return t("pages.device.check.summary", { time: everyText(readNumber(interval) ?? (KINDS[kind] || KINDS.ntp).every),
    value: fmtNumber(readNumber(tolerance) ?? TOLERANCE_MS, 3) });
}

// Grenzen mit Mindestdauer, als Liste: Beim Verbinden gilt jede für sich (wie clientdev._merge).
const silentText = (rule) => (rule?.silent_h ? t("pages.device.limits.silent", { time: fmtDuration(rule.silent_h * 3600) }) : "");
const offsetText = (rule) => (!rule?.offset_ms ? "" : rule.offset_min
  ? t("pages.device.limits.offset_for", { value: fmtNumber(rule.offset_ms, 3), time: fmtDuration(rule.offset_min * 60) })
  : t("pages.device.limits.offset", { value: fmtNumber(rule.offset_ms, 3) }));
const expectText = (d) => (d.expect_options || []).find((o) => o.key === d.rule?.expect)?.label || d.rule?.expect || "";

/**
 * Was nach dem Verbinden gilt und was verloren geht. a: geöffnetes Gerät, b: das andere (Antworten von /api/clients/detail).
 * Eine reine Prüfung („own:“) kommt immer an zweiter Stelle: Name, Notiz und Grenzen hängen am fragenden Gerät.
 */
export function joinPlan(a, b) {
  const [first, second] = a.device.id.startsWith("own:") && !b.device.id.startsWith("own:") ? [b, a] : [a, b];
  const values = (d) => ({ name: d.device.name || "", note: d.note || "", silent: silentText(d.rule), offset: offsetText(d.rule), expect: expectText(d) });
  const one = values(first);
  const two = values(second);
  // Stille und Abweichung stehen in einer Zeile „Grenzen“.
  const rows = (from) => [["name", from.name], ["note", from.note], ["rule", [from.silent, from.offset].filter(Boolean).join(", ")], ["expect", from.expect]];
  const pick = (choose) => Object.fromEntries(Object.keys(one).map((key) => [key, choose(one[key], two[key])]));
  const both = pick((x, y) => (x && y ? y : ""));
  return {
    first, second, both: rows(both).filter(([, value]) => value).map(([key]) => key),
    result: Object.fromEntries(rows(pick((x, y) => x || y))),
    lost: rows(pick((x, y) => (x && y && x !== y ? y : ""))).filter(([, value]) => value).map(([key, value]) => ({ key, value })),
    addresses: [...new Set([...(first.device.addresses || []), ...(second.device.addresses || [])])],
    mute: Boolean(first.device.mute && second.device.mute),
    check: first.device.check || second.device.check || null,
    twoChecks: Boolean(first.device.check && second.device.check),
  };
}

const lastSign = (device) => Math.max(...[device.last_seen, device.entry?.last_seen, device.check?.last_ok].filter(isNum), -Infinity);
const labelOf = (device, now) => deviceView(device, now).label;

/** Rückfrage vor dem Entfernen: { title, text, names, more, recent }. */
export function removeQuestion(devices, now) {
  if (devices.length === 1) {
    return { title: t("pages.device.remove.one", { name: labelOf(devices[0], now) }), text: t("pages.device.remove.text"), names: [], more: "", recent: "" };
  }
  const names = devices.slice(0, NAMES_MAX).map((device) => {
    const seen = lastSign(device);
    const name = labelOf(device, now);
    return Number.isFinite(seen) ? now - seen < 5 ? `${name}, ${agoText(0)}` : t("pages.device.remove.name_seen", { name, time: fmtDuration(now - seen) }) : name;
  });
  const recent = devices.filter((device) => now - lastSign(device) < WEEK).length;
  return { title: t("pages.device.remove.many", { count: devices.length }), text: t("pages.device.remove.text_all"), names,
    more: devices.length > NAMES_MAX ? t("pages.device.remove.more", { count: devices.length - NAMES_MAX }) : "",
    recent: recent ? t("pages.device.remove.recent", { count: recent }) : "" };
}

// --- Gemeinsames ---------------------------------------------------------------------------------------
const isPhone = () => window.matchMedia?.("(max-width: 640px)")?.matches === true;
const itemOf = ({ id, rev }) => ({ id, rev: rev || 0 });

/** Text eines Fehlers: der des Servers, sonst die Ursache zum Code (nie der Browsertext eines Netzfehlers). */
function errorText(error) {
  if (error?.serverMessage !== false && error?.message) return error.message;
  const key = `notice.codes.${errorCode(error).toLowerCase()}.cause`;
  const known = t(key);
  return known === key ? t("notice.cause") : known;
}

/** Alles, worunter die Seite eines Geräts offen sein kann. Auch eine verknüpfte Prüfung behält ihre Adresse „own:…“. */
const pageNames = (device) => [device.id, device.main, ...(device.addresses || []), device.check?.id ? `own:${device.check.id}` : null].filter(Boolean);

/** Alles, was ein Gerät zeigt, beim nächsten Zeichnen neu holen. */
function changed(ctx, ...devices) {
  const keys = ["clientoffsets", "clientoverview", "clientgroups", "clientquality", "owndevices:86400", "owndevices:604800"];
  for (const device of devices.filter(Boolean)) {
    for (const name of pageNames(device)) keys.push(`clientdetail:${name}`);
  }
  for (const key of keys) ctx.expire?.(key);
  refreshDevices(ctx);
}

function isPageOf(device) {
  let hash = window.location.hash;
  try { hash = decodeURIComponent(hash); } catch (error) { /* bleibt, wie er ist */ }
  return pageNames(device).some((name) => hash === `#/clients/${name}` || hash === `#/clients/geraet/${name}`);
}

async function removeDevices(ctx, devices) {
  const result = await apiPost(API, { action: "remove", items: devices.map(itemOf) });
  // Seine Detailseite gibt es nicht mehr: zurück zur Liste.
  if (devices.some(isPageOf)) window.location.hash = LIST;
  changed(ctx, ...devices);
  return isNum(result?.removed) ? result.removed : devices.length;
}

const removedText = (count) => t("pages.device.remove.done", { count });

function button(label, onclick, { primary = false, key = null, disabled = false, danger = false } = {}) {
  return el("button", { type: "button", class: `button${primary ? " primary" : ""}${danger ? " device-danger" : ""}`, text: label, onclick,
    disabled: disabled || null, "data-focus-key": key });
}

/**
 * Rahmen eines Dialogs: Titel, Inhalt, Fußzeile. mayClose(leaving) entscheidet, ob Esc, ✕ und ein Klick daneben schließen
 * dürfen; leaving: Die Seite darunter hat gewechselt.
 * Der Fokus bleibt im Dialog; zurück zum auslösenden Knopf bringt ihn ui.js.
 */
let current = null;
function frame({ cls = "", mayClose = () => true, onSubmit = () => {}, onClosed = () => {} }) {
  current?.finish();
  const title = el("h2", { id: "device-dialog-title", tabindex: "-1", autofocus: true });
  const sub = el("p", { class: "device-dialog-sub" });
  const body = el("div", { class: "device-dialog-body" });
  const foot = el("div", { class: "device-dialog-foot" });
  const form = el("form", { class: "device-dialog-form", novalidate: true },
    el("div", { class: "device-dialog-head" }, el("div", {}, title, sub),
      el("button", { type: "button", class: "icon-button", "aria-label": t("pages.device.close"), text: "✕", onclick: () => ask() })),
    body, foot);
  const dialog = el("dialog", { class: `device-dialog ${cls}`.trim(), "aria-labelledby": "device-dialog-title" }, form);
  const finish = () => { if (dialog.hasAttribute("open")) dialog.close(); };
  const ask = (leaving = false) => { if (mayClose(leaving)) finish(); };
  form.addEventListener("submit", (event) => { event.preventDefault(); onSubmit(); });
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); ask(); });
  // Nur ein Klick, der daneben beginnt: Wer im Feld markiert und außerhalb loslässt, will nicht schließen.
  let outside = false;
  dialog.addEventListener("pointerdown", (event) => { outside = event.target === dialog; });
  dialog.addEventListener("click", (event) => { if (outside && event.target === dialog) ask(); });
  dialog.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); ask(); return; }
    if (event.key !== "Tab") return;
    const stops = [...dialog.querySelectorAll("a[href], button, input, select, textarea, summary")].filter((n) => !n.disabled && n.getClientRects().length);
    const edge = event.shiftKey ? stops[0] : stops[stops.length - 1];
    if (document.activeElement !== edge && !(event.shiftKey && document.activeElement === title)) return;
    event.preventDefault();
    (event.shiftKey ? stops[stops.length - 1] : stops[0])?.focus();
  });
  // Seite gewechselt (Zurück im Browser): Ohne Ungespeichertes geht der Dialog mit.
  const onHash = () => ask(true);
  window.addEventListener("hashchange", onHash);
  dialog.addEventListener("close", () => {
    window.removeEventListener("hashchange", onHash);
    if (current?.dialog === dialog) current = null;
    dialog.remove();
    onClosed();
    const active = document.activeElement;
    if (!active || active === document.body) document.getElementById("main")?.focus({ preventScroll: true });
  });
  if (typeof dialog.showModal === "function") {
    document.body.append(dialog);
    dialog.showModal();
  } else {
    // Safari 15.0 bis 15.3 kennt keine Dialoge: ein Kasten über einer Fläche, die die Seite darunter sperrt.
    const cover = el("div", { class: "device-cover", onclick: () => ask() });
    dialog.classList.add("is-plain");
    dialog.setAttribute("open", "");
    dialog.close = () => { dialog.removeAttribute("open"); cover.remove(); dialog.dispatchEvent(new Event("close")); };
    document.body.append(cover, dialog);
  }
  title.focus({ preventScroll: true });
  current = { dialog, finish };
  return { dialog, title, sub, body, foot, finish };
}

// Kopieren im Dialog: Der Umweg von copyText über ein Textfeld auf der Seite geht hier nicht, die Seite ist gesperrt.
async function copyFrom(pre) {
  if (navigator.clipboard && window.isSecureContext && await copyText(pre.textContent)) return true;
  if (!selectContents(pre)) return false;
  try { return document.execCommand("copy"); } catch (error) { return false; }
}

function codeBlock(title, code, note = "") {
  const pre = el("pre", { class: "code", text: code });
  const copy = el("button", { type: "button", class: "copy", text: t("pages.device.copy"), onclick: async () => {
    const done = await copyFrom(pre);
    copy.textContent = t(done ? "pages.device.copied" : "pages.device.copy_marked");
    setTimeout(() => { copy.textContent = t("pages.device.copy"); }, 2500);
  } });
  return el("div", { class: "snippet" }, el("div", { class: "snippet-head" }, el("strong", { text: title }), copy),
    note ? el("p", { class: "field-help", text: note }) : null, pre);
}

/** Adresse, unter der der Browser diesen Server gerade erreicht – nur als Beispiel im leeren Feld. */
function serverHint(ctx) {
  const host = window.location?.hostname || "";
  const lan = /^\d+(\.\d+){3}$/;
  if (lan.test(host) && !host.startsWith("127.")) return host;
  return (ctx.status?.system?.addresses || []).find((a) => lan.test(a) && !a.startsWith("127.")) || "192.168.1.10";
}

/** „Ist das Tablet?“ mit Ja und Nein. onAnswer(action): "confirm" oder "reject". null ohne Vorschlag. */
export function suggestionNote(device, onAnswer, { disabled = false } = {}) {
  const hint = device?.suggestion;
  if (!hint) return null;
  const name = hint.name || t("pages.device.unnamed");
  const kind = ["move", "changed", "same_address", "v6"].includes(hint.kind) ? hint.kind : "move";
  return el("div", { class: "device-suggestion" }, el("span", { text: t(`pages.device.suggest.${kind}`, { name }) }),
    el("div", { class: "button-row" },
      button(kind === "changed" ? t("pages.device.suggest.still", { name }) : t("pages.device.yes"), () => onAnswer("confirm"),
        { disabled, key: "device-suggest-yes" }),
      button(kind === "changed" ? t("pages.device.suggest.other") : t("pages.device.no"), () => onAnswer("reject"),
        { disabled, key: "device-suggest-no" })));
}

/** Antwort auf einen Vorschlag speichern. → das Gerät danach. */
export async function answerSuggestion(ctx, device, action) {
  const result = await apiPost(API, { action, items: [itemOf(device)], device: device.suggestion.device });
  changed(ctx, device, result.device, { id: device.suggestion.device });
  return result.device;
}

// --- Der Dialog -----------------------------------------------------------------------------------------
/**
 * Gerät verwalten. id: Kennung aus /api/clients/devices ("d:…", "ip:…", "own:…"). focus: Feld, das den Fokus bekommt –
 * "name", "note", "mute", "limits", "check", "address", "server_ip", "snippet", "join" oder "remove"; "check_off" schaltet die Prüfung schon aus.
 * onRemoved: nach dem Entfernen, der Dialog ist dann zu.
 */
export function openDevice(ctx, id, { focus = null, onRemoved = () => {} } = {}) {
  edit(ctx, id, focus, onRemoved);
}

/** Gerät hinzufügen, das regelmäßig geprüft wird. */
export function openNewDevice(ctx) {
  edit(ctx, null, null);
}

function edit(ctx, id, focus, onRemoved = () => {}) {
  const fresh = id === null;
  const readonly = Boolean(ctx.readonly);
  const known = fresh ? null : useDevices(ctx)?.devices?.find((device) => device.id === id);
  let detail = null;
  let list = null;            // Antwort von /api/clients/devices
  let base = null;
  let draft = null;
  let blank = null;           // neues Gerät: die Vorgaben
  let failed = null;          // { text, field, reload }
  let note = "";              // „Verbunden“ usw.
  let question = null;        // Rückfrage in der Fußzeile: { title, text, lines, yes, no, run, danger }
  let join = null;            // { needle, other, busy } solange „Verbinden“ offen ist
  let busy = false;
  const open = new Set();     // aufgeklappte Teile
  let saveButton = null;
  let closeButton = null;
  let summaries = {};

  const ui = frame({
    mayClose(leaving) {
      if (busy) return false;
      if (leaving && !dirty()) return true;
      if (question) { question = null; paintFoot(); return false; }
      if (join) { closeJoin(); return false; }
      if (!dirty()) return true;
      question = { title: t("pages.device.discard"), yes: t("pages.device.discard_yes"), no: t("pages.device.discard_no"), run: () => ui.finish() };
      paintFoot(true);
      return false;
    },
    onSubmit: () => { if (!question && !join) save(); },
  });
  const device = () => detail?.device || known || null;
  const now = () => list?.now ?? serverTime();
  // Ungespeichertes. Beim neuen Gerät zählt nur, was jemand eingetragen hat, nicht die Vorgaben.
  const dirty = () => Boolean(draft) && !readonly && (fresh ? Object.keys(draft).some((key) => draft[key] !== blank[key]) : changes(base, draft).any);
  const own = () => String(device()?.id || "").startsWith("own:");
  const locked = () => readonly || busy;
  const set = (key, value, redraw = false) => {
    draft[key] = value;
    if (failed?.field === key) failed = null;
    note = "";
    if (redraw) paint(); else sync();
  };

  // --- Laden ---
  const load = async (want, { keep = false } = {}) => {
    const [answer, all] = await Promise.all([fresh ? null : apiGet(`/api/clients/detail?id=${encodeURIComponent(want)}`), apiGet(API)]);
    if (!fresh && !answer.device) throw new Error(t("pages.device.load_failed"));
    detail = answer;
    list = all;
    const next = draftOf(detail, list.checks);
    if (fresh) next.checked = false;
    draft = keep && draft ? rebase(base, draft, next) : { ...next };
    base = next;
    if (fresh) { draft.checked = true; draft.enabled = true; blank = { ...draft }; }
  };

  const start = async () => {
    try {
      await load(id);
      if (!ui.dialog.isConnected) return;
      if (focus === "check_off" && !readonly && base.checked && !own()) draft.checked = false;
      if (["check", "check_off", "address", "server_ip"].includes(focus) && base.checked) open.add("check");
      if (focus === "snippet") open.add("check").add("snippet");
      if (focus === "limits") open.add("limits");
      if (focus === "remove" && !readonly) askRemove(false);
      if (focus === "join" && !readonly) join = { needle: "", other: null };
      paint();
      const target = { check_off: "check", join: "join-search", remove: "remove-no", snippet: "snippet-fold" }[focus] || focus || (isPhone() ? null : "name");
      // Am Handy bleibt der Fokus auf dem Titel, sonst klappt sofort die Tastatur auf.
      const node = target && ui.dialog.querySelector(`[data-focus-key="device-${target}"]`);
      if (node && ui.dialog.contains(document.activeElement)) { node.focus({ preventScroll: true }); node.scrollIntoView?.({ block: "nearest" }); }
    } catch (error) {
      failed = { text: errorText(error) };
      paint();
    }
  };

  // Eine Aktion mit eigener Anfrage (Verbinden, Trennen, Vorschlag). Danach steht das Gerät mit neuem Stand im Dialog.
  const act = async (send, done) => {
    busy = true;
    failed = null;
    paint();
    const before = device();
    const other = join?.other?.device;
    try {
      const after = await send();
      changed(ctx, before, other, after);
      follow(before, after);
      question = null;
      join = null;
      note = done;
      await load(after?.id || before.id);
    } catch (error) {
      question = null;
      failed = { text: errorText(error), reload: error.code === "DEVICE_CHANGED" };
      if (join && error.code === "JOIN_CONFLICT") join.force = true;
    }
    busy = false;
    if (ui.dialog.isConnected) paint();
  };
  // Eine Adresse ohne Gerät heißt nach dem Speichern anders: Die Detailseite über die Kennung zieht mit.
  const follow = (before, after) => {
    if (after?.id && after.id !== before?.id && window.location.hash === `#/clients/geraet/${encodeURIComponent(before.id)}`) {
      window.location.hash = deviceHref(after);
    }
  };
  // Verbinden, Trennen und Vorschläge wirken sofort. Mit Ungespeichertem im Dialog wäre unklar, für welches Gerät es gilt.
  const settled = () => {
    if (!changes(base, draft).any) return true;
    failed = { text: t("pages.device.save_first") };
    paint();
    return false;
  };

  // --- Speichern ---
  async function save() {
    if (locked() || !draft) return;
    const { body, bad, any } = changes(base, draft);
    if (bad.length) { fail({ text: t("pages.device.no_number"), field: bad[0] }); return; }
    if (fresh || own()) {
      if (!draft.name.trim()) { fail({ text: t("pages.device.need_name"), field: "name" }); return; }
    }
    if (draft.checked && !draft.address.trim()) { fail({ text: t("pages.device.need_address"), field: "address" }); return; }
    if (!any) { ui.finish(); return; }
    busy = true;
    failed = null;
    paint();
    const before = device();
    try {
      const result = await apiPost(API, { action: "update", items: fresh ? [] : [itemOf(before)], ...body });
      changed(ctx, before, result.device);
      if (before) follow(before, result.device);
      const starts = body.check && (!base.checked || body.check.address || body.check.kind);
      const text = t(starts && draft.enabled ? "pages.device.saved_check" : "pages.device.saved");
      // chrony braucht noch zwei Zeilen auf dem Gerät: Der Dialog bleibt offen und zeigt sie.
      if (body.check?.kind === "chrony" && !fresh) {
        await load(result.device.id);
        busy = false;
        open.add("check").add("snippet");
        note = text;
        paint();
        ui.dialog.querySelector(".device-snippet")?.scrollIntoView?.({ block: "nearest" });
        return;
      }
      ui.finish();
      toast(text);
      if (body.check?.kind === "chrony") openDevice(ctx, result.device.id, { focus: "snippet" });
    } catch (error) {
      busy = false;
      const field = String(error.field || "").split(".").pop();
      fail({ text: errorText(error), field: field in draft ? field : null, reload: error.code === "DEVICE_CHANGED" });
    }
  }
  // Fehler am Feld zeigen, den Teil dazu aufklappen und hinspringen. Die Eingaben bleiben.
  function fail(what) {
    failed = what;
    if (["silent_h", "offset_ms", "offset_min"].includes(what.field)) open.add("limits");
    if (["address", "kind", "interval_s", "tolerance_ms", "expect_follow", "server_ip"].includes(what.field)) open.add("check");
    paint();
    if (!what.field) return;
    const node = ui.dialog.querySelector(`[data-focus-key="device-${what.field}"]`);
    node?.focus({ preventScroll: true });
    node?.closest(".device-field")?.scrollIntoView?.({ block: "nearest" });
  }

  // --- Bausteine ---
  const field = (key, label, { hint = "", input = {}, extra = null, tag = "input" } = {}) => {
    const wrong = failed?.field === key;
    const node = el(tag, { ...(tag === "input" ? { type: "text", autocomplete: "off" } : {}), "aria-label": label, disabled: locked() || null,
      "data-focus-key": `device-${key}`, "aria-invalid": wrong ? "true" : null, "aria-describedby": wrong ? "device-dialog-error" : null, ...input });
    node.value = draft[key];
    node.addEventListener("input", () => set(key, node.value));
    return el("div", { class: `device-field${wrong ? " has-error" : ""}` }, el("span", { class: "device-label", "aria-hidden": "true", text: label }), node,
      extra, wrong ? el("p", { class: "field-error", id: "device-dialog-error", role: "alert", text: failed.text }) : null,
      hint ? el("p", { class: "field-help", text: hint }) : null);
  };
  const number = (key, label, options = {}) => field(key, label, { ...options, input: { inputmode: "decimal", maxlength: "12", ...options.input } });
  const toggle = (key, label, { on, change, disabled = false, hint = "" }) => {
    const input = el("input", { type: "checkbox", role: "switch", checked: on || null, disabled: locked() || disabled || null, "aria-label": label,
      "data-focus-key": `device-${key}` });
    input.addEventListener("change", () => change(input.checked));
    return el("div", { class: "device-toggle" }, el("label", { class: "switch" }, el("span", { class: "device-label", text: label }), input,
      el("span", { class: "switch-track", "aria-hidden": "true" })), hint ? el("p", { class: "field-help", text: hint }) : null);
  };
  const fold = (key, label, summary, ...content) => {
    summaries[key] = summary ? el("span", { class: "device-fold-now", text: summary() }) : null;
    if (summary) summaries[key].refresh = summary;
    const node = el("details", { class: "explain-more device-fold", open: open.has(key) || null },
      el("summary", { "data-focus-key": `device-${key}-fold` }, el("span", { text: label }), summaries[key]), el("div", { class: "device-fold-body" }, ...content));
    node.addEventListener("toggle", () => { if (node.open) open.add(key); else open.delete(key); });
    return node;
  };
  const line = (text) => el("p", { class: "field-help", text });

  // --- Prüfung ---
  function checkFields() {
    const check = device()?.check;
    const every = (KINDS[draft.kind] || KINDS.ntp).every;
    const main = device()?.main;
    const kind = el("select", { "aria-label": t("pages.device.check.kind"), disabled: locked() || null, "data-focus-key": "device-kind" },
      Object.keys(KINDS).map((key) => el("option", { value: key, text: t(`pages.device.check.kind_${key}`) })));
    kind.value = draft.kind;
    kind.addEventListener("change", () => {
      // Der Abstand gehört zur Art: Den bisherigen nicht mitnehmen, sonst lehnt der Server ihn ab.
      draft.interval_s = kind.value === base.kind ? base.interval_s : "";
      if (kind.value === "chrony") open.add("snippet");
      set("kind", kind.value, true);
    });
    const address = field("address", t("pages.device.check.address"), { input: { maxlength: "253", placeholder: "192.168.1.20" },
      hint: fresh ? t("pages.device.check.address_hint") : "",
      extra: check && !check.current && main && draft.address !== main
        ? button(t("pages.device.check.use", { address: main }), () => set("address", main, true), { disabled: locked(), key: "device-address-use" }) : null });
    const over = el("div", { class: "device-field" }, el("span", { class: "device-label", "aria-hidden": "true", text: t("pages.device.check.kind") }), kind,
      line(t(`pages.device.check.kind_${draft.kind}_hint`)));
    const fine = [
      number("interval_s", t("pages.device.check.interval"), { input: { placeholder: String(every) }, hint: t("pages.device.check.interval_hint", { min: every }) }),
      number("tolerance_ms", t("pages.device.check.tolerance"), { input: { placeholder: String(TOLERANCE_MS) } }),
      toggle("expect_follow", t("pages.device.check.follow"), { on: draft.expect_follow, change: (value) => set("expect_follow", value),
        hint: t("pages.device.check.follow_hint") }),
      base.server_ip ? null : field("server_ip", t("pages.device.server_ip"), { input: { maxlength: "45", placeholder: serverHint(ctx) },
        hint: t("pages.device.server_ip_hint") }),
    ];
    const lines = detail?.check_detail;
    const snippet = draft.kind !== "chrony" ? null
      : base.kind === "chrony" && base.checked && lines?.snippet ? fold("snippet", t("pages.owndevices.snippet_title"), null, line(t("pages.owndevices.snippet_note")),
        codeBlock("chrony.conf", lines.snippet),
        lines.snippet_shell ? codeBlock(t("pages.owndevices.snippet_shell_title"), lines.snippet_shell, t("pages.owndevices.snippet_shell_note")) : null)
        : line(t("pages.device.check.snippet_later"));
    snippet?.classList?.add("device-snippet");
    return { address, over, fine, snippet };
  }

  function checkSection() {
    const checks = list.checks || {};
    const check = device()?.check;
    const full = !base.checked && isNum(checks.count) && isNum(checks.max) && checks.count >= checks.max;
    const others = Math.max(0, (checks.count || 0) - (base.checked ? 1 : 0));
    const parts = draft.checked ? checkFields() : null;
    // Hauptschalter aus: nie still einschalten, sondern sagen, was das Speichern bewirkt.
    const wake = !draft.checked || base.enabled || readonly ? null : draft.enabled
      ? el("p", { class: "device-remark", "data-tone": "warn", text: [t("pages.device.check.master_on"), others ? t("pages.device.check.master_others", { count: others }) : ""].filter(Boolean).join(" ") })
      : el("div", { class: "device-remark", "data-tone": "warn" }, el("span", { text: t("pages.device.check.master_off") }),
        button(t("pages.device.check.master_do"), () => set("enabled", true, true), { disabled: locked(), key: "device-master" }));
    const never = !readonly && draft.checked && check?.state === "error" && !check.last_ok;
    return el("section", { class: "device-part" },
      fresh ? null : toggle("check", t("pages.device.check.title"), { on: draft.checked, disabled: full || (own() && base.checked),
        hint: full ? t("pages.device.check.full", { max: checks.max }) : !draft.checked ? (base.checked ? t("pages.device.check.off_warn", { alias: check?.alias || "" }) : t("pages.device.check.off"))
          : own() ? t("pages.device.check.only") : t(draft.kind === "chrony" ? "pages.device.check.on_chrony" : "pages.device.check.on",
            { time: everyText(readNumber(draft.interval_s) || (KINDS[draft.kind] || KINDS.ntp).every) }),
        change: (value) => { draft.enabled = value && !base.checked ? true : base.enabled; set("checked", value, true); } }),
      checks.error ? el("p", { class: "field-error", text: checks.error }) : null,
      fresh && full ? el("p", { class: "field-error", text: t("pages.device.check.full", { max: checks.max }) }) : null,
      wake,
      never ? el("div", { class: "device-remark", "data-tone": "warn" }, el("span", { text: t(own() ? "pages.device.check.never_own" : "pages.device.check.never") }),
        own() ? null : button(t("pages.device.check.stop"), () => { draft.enabled = base.enabled; set("checked", false, true); }, { disabled: locked(), key: "device-check-stop" })) : null,
      !parts ? null : fresh
        ? [parts.address, parts.over, parts.snippet, fold("check", t("pages.device.check.adjust"), () => checkText(draft), ...parts.fine)]
        : fold("check", t("pages.device.check.adjust"), () => checkText(draft), parts.address, parts.over, parts.snippet, ...parts.fine),
      draft.checked && check?.alias ? line(t("pages.device.check.alias", { alias: check.alias })) : null);
  }

  // --- Adressen ---
  function addressSection() {
    const item = device();
    // Nur geprüft: Seine Adresse steht bei der Prüfung, es bleibt das Verbinden.
    const alone = own();
    const listed = detail.address_list || [];
    const live = listed.filter((entry) => entry.until === null);
    const rows = live.length ? live.map((entry) => entry.ip) : item.addresses || [];
    const past = listed.filter((entry) => entry.until !== null).sort((a, b) => b.until - a.until);
    const checkOnly = item.id.startsWith("d:") && item.check ? item.check : null;
    const split = (label, body, text) => button(t(body.check ? "pages.device.split.check_button" : "pages.device.split.button"), () => {
      if (!settled()) return;
      question = { title: t("pages.device.split.title", { what: label }), text, yes: t("pages.device.split.button"), no: t("pages.device.cancel"),
        run: () => act(async () => (await apiPost(API, { action: "split", items: [itemOf(item)], ...body })).device, t("pages.device.split.done")) };
      paintFoot(true);
    }, { disabled: locked(), key: `device-split-${label}` });
    const row = (label, text, action) => el("li", {}, el("span", { class: "device-address-name" }, el("span", { class: "mono", text: label }),
      text ? el("span", { class: "field-help", text }) : null), action);
    const parting = (ip) => (rows.length > 1 && !readonly ? split(ip, { address: ip }, t("pages.device.split.text")) : null);
    const checkParting = () => (readonly ? null : split(t("pages.device.split.check"), { check: true }, t("pages.device.split.check_text")));
    const checkedHere = checkOnly && rows.includes(checkOnly.address);
    return el("section", { class: "device-part" }, alone ? null : el("h3", { text: t("pages.device.addresses.title") }),
      alone ? null : rows.length || checkOnly || past.length ? el("ul", { class: "device-addresses" },
        rows.map((ip) => (checkedHere && ip === checkOnly.address ? row(ip, t("pages.device.addresses.checked"), el("span", { class: "device-address-tools" }, parting(ip), checkParting()))
          : row(ip, "", parting(ip)))),
        checkOnly && !checkedHere ? row(checkOnly.address, t("pages.device.addresses.checked"), checkParting()) : null,
        past.map((entry) => row(entry.ip, t("pages.device.addresses.until", { time: fmtDate(entry.until) }), null)))
        : line(t("pages.device.addresses.none")),
      draft.auto ? (base.auto ? null : line(t("pages.device.addresses.auto_later")))
        : el("div", { class: "device-remark" }, el("span", { text: t("pages.device.addresses.auto_off") }),
          readonly ? null : button(t("pages.device.addresses.auto_on"), () => set("auto", true, true), { disabled: locked(), key: "device-auto" })),
      readonly ? null : el("div", { class: "button-row" }, button(t("pages.device.join.button"), () => {
        if (!settled()) return;
        join = { needle: "", other: null };
        failed = null;
        paint();
        ui.dialog.querySelector("[data-focus-key='device-join-search']")?.focus();
      }, { disabled: locked(), key: "device-join" })));
  }

  // --- Verbinden ---
  function closeJoin() {
    if (join.other) join = { needle: join.needle, other: null };
    else join = null;
    failed = null;
    paint();
    ui.dialog.querySelector(join ? "[data-focus-key='device-join-search']" : "[data-focus-key='device-join']")?.focus();
  }
  async function pick(other) {
    busy = true;
    failed = null;
    paint();
    try { join.other = await apiGet(`/api/clients/detail?id=${encodeURIComponent(other.id)}`); }
    catch (error) { failed = { text: errorText(error) }; }
    busy = false;
    paint();
    ui.dialog.querySelector("[data-focus-key='device-join-do'], [data-focus-key='device-join-back']")?.focus();
  }
  function joinRows() {
    const self = device();
    const words = join.needle.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const hinted = (other) => self.suggestion?.device === other.id || other.suggestion?.device === self.id;
    const found = list.devices.filter((other) => other.id !== self.id)
      .map((other) => ({ other, label: labelOf(other, list.now), hint: hinted(other),
        text: [other.name, ...(other.addresses || []), other.check?.address, other.check?.alias].join(" ").toLowerCase() }))
      .filter((row) => words.every((word) => row.text.includes(word)))
      // Der doppelte Eintrag eines benannten Geräts hat meist noch keinen Namen.
      .sort((a, b) => Number(b.hint) - Number(a.hint)
        || (Number(Boolean(a.other.name)) - Number(Boolean(b.other.name))) * (self.name ? 1 : -1) || a.label.localeCompare(b.label, undefined, { numeric: true }));
    return [found.slice(0, PICK_MAX).map(({ other, label, hint }) => el("li", {}, el("button", { type: "button", class: "device-pick", disabled: locked() || null,
      "data-focus-key": `device-pick:${other.id}`, onclick: () => pick(other) },
    el("span", { class: "device-pick-name" }, el("strong", { text: label }), hint ? el("span", { class: "badge", "data-tone": "info", text: t("pages.device.join.hint") }) : null),
    el("span", { class: "field-help", text: [other.name ? other.main || other.check?.address : "", t(`pages.clients.state.${deviceView(other, list.now).state}`)].filter(Boolean).join(" · ") })))),
    found.length ? found.length > PICK_MAX ? line(t("pages.device.join.more", { count: found.length - PICK_MAX })) : null : line(t("pages.device.join.nothing"))];
  }
  function joinView() {
    if (join.other) return joinPreview();
    const host = el("ul", { class: "device-picks" });
    const more = el("div", { role: "status" });
    const fill = () => { const [rows, text] = joinRows(); host.replaceChildren(...rows); more.replaceChildren(...[text].filter(Boolean)); };
    const search = el("input", { type: "search", "aria-label": t("pages.device.join.search"), placeholder: t("pages.device.join.search"), autocomplete: "off",
      "data-focus-key": "device-join-search" });
    search.value = join.needle;
    search.addEventListener("input", () => { join.needle = search.value; fill(); });
    fill();
    return [el("p", { class: "device-lead", text: t("pages.device.join.lead") }), search, host, more];
  }
  const keyText = (key) => t(key === "expect" ? "pages.device.expect.label" : `pages.device.join.key.${key}`);
  function joinPreview() {
    const plan = joinPlan(detail, join.other);
    const a = labelOf(device(), list.now);
    const b = labelOf(join.other.device, list.now);
    const rows = [["name", plan.result.name || t("pages.device.unnamed")], ["note", plan.result.note], ["rule", plan.result.rule], ["expect", plan.result.expect],
      ["addresses", plan.addresses.join(", ")], ["mute", plan.mute ? t("pages.device.join.muted") : ""],
      ["check", plan.check ? `${plan.check.address} (${plan.check.alias})` : ""]].filter(([, value]) => value);
    return [el("p", { class: "device-lead", text: t("pages.device.join.sure") }), el("p", { text: t("pages.device.join.row", { a, b }) }),
      plan.twoChecks ? el("p", { class: "device-remark", "data-tone": "warn", text: t("pages.device.join.two_checks") }) : null,
      el("h3", { text: t("pages.device.join.after") }),
      el("dl", { class: "device-after" }, rows.map(([key, value]) => el("div", {}, el("dt", { text: keyText(key) }), el("dd", { text: value })))),
      plan.lost.length ? [el("h3", { text: t("pages.device.join.lost") }), el("ul", { class: "device-lost" },
        plan.lost.map(({ key, value }) => el("li", { text: `${keyText(key)}: ${value}` })))] : line(t("pages.device.join.nothing_lost"))];
  }
  function doJoin() {
    const plan = joinPlan(detail, join.other);
    act(async () => (await apiPost(API, { action: "join", items: [itemOf(plan.first.device), itemOf(plan.second.device)],
      ...(plan.both.length || join.force ? { confirm: true } : {}) })).device, t("pages.device.join.done"));
  }

  // --- Entfernen ---
  function askRemove(redraw = true) {
    const text = removeQuestion([device()], now());
    question = { ...text, yes: t("pages.device.remove.final"), no: t("pages.device.cancel"), key: "remove", danger: true, run: async () => {
      busy = true;
      failed = null;
      paintFoot();
      try {
        const count = await removeDevices(ctx, [device()]);
        busy = false;
        ui.finish();
        toast(removedText(count));
        onRemoved();
      } catch (error) {
        busy = false;
        question = null;
        failed = { text: errorText(error), reload: error.code === "DEVICE_CHANGED" };
        paint();
      }
    } };
    if (redraw) paintFoot(true);
  }

  // --- Zeichnen ---
  function mainView() {
    const item = device();
    const parts = [];
    if (readonly) parts.push(el("p", { class: "device-remark", text: t("pages.device.readonly") }));
    if (!fresh && !readonly) parts.push(suggestionNote(item, (action) => { if (settled()) act(() => answerSuggestion(ctx, item, action), t("pages.device.saved")); }, { disabled: busy }));
    parts.push(field("name", t("pages.device.name"), { input: { maxlength: "64", placeholder: t("pages.device.name_hint") } }));
    if (!fresh && !own()) {
      parts.push(field("note", t("pages.device.note"), { tag: "textarea", input: { rows: "2", maxlength: "500" }, hint: t("pages.device.note_hint") }));
    }
    parts.push(el("section", { class: "device-part" },
      toggle("mute", t("pages.device.messages"), { on: !draft.mute, change: (value) => set("mute", !value, true), hint: draft.mute ? t("pages.device.muted") : "" }),
      fresh || own() ? null : fold("limits", t("pages.device.limits.title"), () => limitsText(draft),
        number("silent_h", t("pages.device.limits.silent_h"), { input: { placeholder: t("pages.device.off") } }),
        number("offset_ms", t("pages.device.limits.offset_ms"), { input: { placeholder: t("pages.device.limits.general") }, hint: t("pages.device.limits.offset_hint") }),
        number("offset_min", t("pages.device.limits.offset_min"), { input: { placeholder: "0" } }))));
    parts.push(checkSection());
    if (!fresh) {
      parts.push(addressSection());
      if (!readonly) parts.push(el("div", { class: "button-row device-remove" }, button(t("pages.device.remove.button"), () => askRemove(), { danger: true, disabled: busy, key: "device-remove" })));
    }
    return parts;
  }

  function paint() {
    const item = device();
    const focused = captureFocus(ui.dialog, document.activeElement);
    const top = ui.body.scrollTop;
    ui.title.textContent = fresh ? t("pages.device.new_title") : join ? t("pages.device.join.title") : item ? labelOf(item, now()) : t("pages.device.title");
    ui.sub.textContent = fresh ? t("pages.device.new_sub") : join ? labelOf(item, now()) : item ? headline(item) : "";
    if (!draft) {
      ui.body.replaceChildren(failed ? el("p", { class: "field-error", role: "alert", text: failed.text }) : line(t("pages.device.loading")));
    } else {
      summaries = {};
      ui.body.replaceChildren(...(join ? joinView() : mainView()).flat(Infinity).filter(Boolean));
      ui.body.scrollTop = top;
    }
    paintFoot();
    restoreFocus(ui.dialog, focused, document.activeElement, document.body);
    if (!ui.dialog.contains(document.activeElement)) ui.title.focus({ preventScroll: true });
  }
  const headline = (item) => {
    const view = deviceView(item, now());
    return [item.name ? item.main || item.check?.address : "", t(`pages.clients.state.${view.state}`),
      isNum(view.age) ? agoText(view.age, "pages.clients.detail.last") : ""].filter(Boolean).join(" · ");
  };

  // focusNo: Fokus auf den ungefährlichen Knopf der Rückfrage.
  function paintFoot(focusNo = false) {
    saveButton = closeButton = null;
    ui.foot.dataset.ask = question ? "1" : "0";
    const message = failed && !failed.field && draft ? el("div", { class: "device-message" },
      el("p", { class: "field-error", role: "alert", text: failed.text }),
      failed.reload ? button(t("pages.device.reload"), async () => {
        failed = null;
        try {
          const other = join?.other?.device.id;
          await load(device().id, { keep: true });
          // Auch das andere Gerät kann sich geändert haben: Sonst käme beim nächsten Versuch dieselbe Ablehnung.
          if (other && join) join.other = await apiGet(`/api/clients/detail?id=${encodeURIComponent(other)}`);
        } catch (error) { failed = { text: errorText(error) }; }
        paint();
      }) : null) : note ? el("p", { class: "device-message field-help", role: "status", text: note }) : null;
    let actions;
    if (question) {
      actions = [el("div", { class: "device-question" }, el("strong", { text: question.title }), question.text ? el("p", { class: "field-help", text: question.text }) : null),
        button(question.no, () => { question = null; paintFoot(); (ui.dialog.querySelector("[data-focus-key='device-name']") || ui.title).focus({ preventScroll: true }); },
          { disabled: busy, key: `device-${question.key || "ask"}-no` }),
        button(question.yes, () => question.run(), { danger: question.danger, primary: !question.danger, disabled: busy, key: `device-${question.key || "ask"}-yes` })];
    } else if (join) {
      actions = [button(t("pages.device.back"), closeJoin, { disabled: busy, key: "device-join-back" }),
        join.other && !joinPlan(detail, join.other).twoChecks ? button(t(join.force ? "pages.device.join.anyway" : "pages.device.join.do"), doJoin, { primary: true, disabled: busy, key: "device-join-do" }) : null];
    } else if (!draft || readonly) {
      actions = [button(t("pages.device.close"), () => ui.finish())];
    } else {
      saveButton = el("button", { type: "submit", class: "button primary", disabled: busy || null, "data-focus-key": "device-save",
        text: t(busy ? "pages.device.saving" : fresh ? "pages.device.add" : "pages.device.save") });
      closeButton = button(t("pages.device.cancel"), () => { if (!busy) ui.finish(); }, { disabled: busy, key: "device-cancel" });
      actions = [closeButton, saveButton];
    }
    ui.foot.replaceChildren(...[message, ...actions].filter(Boolean));
    sync();
    if (focusNo) ui.foot.querySelector("[data-focus-key$='-no']")?.focus({ preventScroll: true });
  }
  // Beim Tippen: nur Knopf und Zusammenfassungen, das Feld selbst bleibt unberührt.
  function sync() {
    if (saveButton && draft) {
      const { any } = changes(base, draft);
      saveButton.disabled = busy || !any;
      // Nichts zu speichern: nur „Schließen“. „Abbrechen“ klänge, als nähme es ein schon gespeichertes Verbinden zurück.
      saveButton.hidden = !fresh && !any;
      closeButton.textContent = t(saveButton.hidden ? "pages.device.close" : "pages.device.cancel");
    }
    for (const node of Object.values(summaries)) if (node) node.textContent = node.refresh();
  }

  paint();
  start();
}

// --- Einstellungen der Liste ------------------------------------------------------------------------------
/** Einstellungen der Liste. focus: "server_ip" für „Adresse dieses Servers“. */
export function openListSettings(ctx, { focus = null } = {}) {
  const readonly = Boolean(ctx.readonly);
  let base = null;
  let busy = false;
  let discard = false;
  let error = "";
  const input = el("input", { type: "text", autocomplete: "off", maxlength: "45", "aria-label": t("pages.device.server_ip"), placeholder: serverHint(ctx),
    "data-focus-key": "device-server_ip" });
  const master = el("input", { type: "checkbox", role: "switch", "aria-label": t("pages.device.list.master"), "data-focus-key": "device-master" });
  const state = el("p", { class: "field-help" });
  const dirty = () => Boolean(base) && !readonly && (master.checked !== base.enabled || input.value.trim() !== base.server_ip);
  const ui = frame({ cls: "is-small", mayClose: (leaving) => {
    if (busy || (leaving && discard)) return false;
    if (discard) { discard = false; foot(); return false; }
    if (!dirty()) return true;
    discard = true;
    foot();
    ui.foot.querySelector("button")?.focus();
    return false;
  }, onSubmit: () => save(), onClosed: () => {
    // Der Sprung hierher (#/clients?s=eigene-geraete) soll beim nächsten Klick und beim Neuladen nicht hängen bleiben.
    if (window.location.hash === "#/clients?s=eigene-geraete") window.history?.replaceState?.(window.history.state, "", LIST);
  } });
  const text = () => {
    state.textContent = !master.checked ? t("pages.device.list.off") : base.count ? t("pages.device.list.on", { count: base.count }) : t("pages.device.list.on_none");
  };
  function foot() {
    const save = el("button", { type: "submit", class: "button primary", text: t(busy ? "pages.device.saving" : "pages.device.save"), disabled: busy || !dirty() || null });
    ui.foot.replaceChildren(...[error ? el("p", { class: "device-message field-error", role: "alert", text: error }) : null,
      ...(discard ? [el("div", { class: "device-question" }, el("strong", { text: t("pages.device.discard") })),
        button(t("pages.device.discard_no"), () => { discard = false; foot(); input.focus(); }), button(t("pages.device.discard_yes"), () => ui.finish(), { primary: true })]
        : [button(t(base && !readonly ? "pages.device.cancel" : "pages.device.close"), () => ui.finish()), base && !readonly ? save : null])].filter(Boolean));
  }
  async function save() {
    if (busy || discard || !dirty()) return;
    const body = {};
    if (master.checked !== base.enabled) body.enabled = master.checked;
    if (input.value.trim() !== base.server_ip) body.server_ip = input.value.trim();
    busy = true;
    error = "";
    foot();
    try {
      await apiPost("/api/owndevices/config", body);
      busy = false;
      changed(ctx);
      ui.finish();
      toast(t("pages.device.saved"));
    } catch (failure) {
      busy = false;
      error = errorText(failure);
      foot();
    }
  }
  master.addEventListener("change", () => { text(); foot(); });
  input.addEventListener("input", foot);
  ui.title.textContent = t("pages.device.list.title");
  ui.body.append(el("p", { class: "field-help", text: t("pages.device.loading") }));
  foot();
  apiGet(API).then(({ checks }) => {
    if (!ui.dialog.isConnected) return;
    base = { enabled: Boolean(checks?.enabled), server_ip: checks?.server_ip || "", count: checks?.count || 0 };
    master.checked = base.enabled;
    input.value = base.server_ip;
    for (const node of [master, input]) node.disabled = readonly;
    text();
    ui.body.replaceChildren(...[readonly ? el("p", { class: "device-remark", text: t("pages.device.readonly") }) : null,
      el("h3", { text: t("pages.device.list.checks") }),
      checks?.error ? el("p", { class: "field-error", text: checks.error }) : null,
      el("div", { class: "device-toggle" }, el("label", { class: "switch" }, el("span", { class: "device-label", text: t("pages.device.list.master") }), master,
        el("span", { class: "switch-track", "aria-hidden": "true" })), state),
      el("div", { class: "device-field" }, el("span", { class: "device-label", "aria-hidden": "true", text: t("pages.device.server_ip") }), input,
        el("p", { class: "field-help", text: t("pages.device.server_ip_hint") }))].filter(Boolean));
    foot();
    if (focus === "server_ip") input.focus();
  }).catch((failure) => {
    ui.body.replaceChildren(el("p", { class: "field-error", role: "alert", text: errorText(failure) }));
  });
}

// --- Entfernen (auch mehrere) --------------------------------------------------------------------------------
/**
 * Rückfrage und Entfernen in einem. devices: Zeilen aus /api/clients/devices.
 * Promise: true = entfernt (Liste wird neu geholt), false = abgebrochen. Ein Fehler steht im Dialog, der dann offen bleibt.
 */
export function confirmRemove(ctx, devices) {
  if (!devices.length || ctx.readonly) return Promise.resolve(false);
  return new Promise((resolve) => {
    let done = false;
    let busy = false;
    let error = "";
    const question = removeQuestion(devices, useDevices(ctx)?.now ?? serverTime());
    const ui = frame({ cls: "is-small", mayClose: () => !busy, onClosed: () => resolve(done) });
    ui.title.textContent = question.title;
    ui.body.append(...[question.names.length ? el("ul", { class: "device-lost" }, question.names.map((name) => el("li", { text: name })),
      question.more ? el("li", { text: question.more }) : null) : null,
    question.recent ? el("p", { class: "device-remark", "data-tone": "warn", text: question.recent }) : null, el("p", { text: question.text })].filter(Boolean));
    const run = async () => {
      busy = true;
      error = "";
      foot();
      try {
        const count = await removeDevices(ctx, devices);
        busy = false;
        done = true;
        ui.finish();
        toast(removedText(count));
      } catch (failure) {
        busy = false;
        error = errorText(failure);
        foot();
      }
    };
    const foot = () => ui.foot.replaceChildren(...[error ? el("p", { class: "device-message field-error", role: "alert", text: error }) : null,
      button(t("pages.device.cancel"), () => ui.finish(), { disabled: busy }), button(t("pages.device.remove.final"), run, { danger: true, disabled: busy })].filter(Boolean));
    foot();
    ui.foot.querySelector("button")?.focus();
  });
}
