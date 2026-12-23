// Karte „Lebenszeichen empfangen“ (System → Benachrichtigungen): eigene Server und Aufgaben rufen regelmäßig eine
// geheime Adresse auf, bleibt der Aufruf aus, warnt ntp-gui. Die Adresse kommt vom Server nur beim Anlegen und bei
// „Neue Adresse erzeugen“, sie steht danach nirgends mehr. Namen landen nur per textContent im DOM.
import { el, apiPost, fmtDate, fmtDuration } from "../util.js";
import { card, infoButton, badge, kv, emptyState, toast, copyButton, notice } from "../ui.js";
import { t } from "../i18n.js";

export const STATE_TONE = { waiting: "muted", ok: "good", late: "warn", failed: "warn", unclear: "muted" };
const UNITS = { min: 60, h: 3600, d: 86400 };

/** Sekunden → Zahl und größte Einheit, in der sie glatt aufgeht. */
export function splitSeconds(seconds) {
  const unit = ["d", "h"].find((key) => seconds > 0 && seconds % UNITS[key] === 0) || "min";
  return { value: String(seconds / UNITS[unit]), unit };
}

/** Eingabe → ganze Sekunden, null bei leerem oder unlesbarem Feld (der Server nennt dann den Bereich). */
export function toSeconds({ value, unit }) {
  const number = String(value).trim() === "" ? NaN : Number(value);
  return Number.isFinite(number) ? Math.round(number * UNITS[unit]) : null;
}

function draftFrom(entry) {
  return { id: entry.id || null, name: entry.name || "", interval: splitSeconds(entry.interval_s), grace: splitSeconds(entry.grace_s) };
}

/** Neu zeichnen und dorthin springen, wo es weitergeht (sonst fiele der Fokus mit dem Knopf weg). */
function redraw(ctx, target) {
  ctx.rerender();
  const node = target && document.querySelector(target);
  if (!node) return;
  node.scrollIntoView({ block: "nearest" });
  node.focus({ preventScroll: true });
}
const EDITOR = "#ping-editor input";
const ADDRESS = "#ping-address";

function fieldBlock(label, help, control, note) {
  return el("div", { class: "field" },
    el("div", { class: "field-head" }, el("span", { class: "field-label" }, el("span", { text: label }), " ", infoButton(help, label))),
    control,
    note ? el("p", { class: "field-help", text: note }) : null);
}

/** Die geheime Adresse, nur direkt nach dem Anlegen oder Erneuern. */
function addressBlock(ctx) {
  const ui = ctx.uiState;
  const url = `${window.location.origin}${ui.pingAddress.path}`;
  const code = el("code", { class: "mono", text: url });
  const title = t("pages.pings.token.title", { name: ui.pingAddress.name });
  return el("div", { class: "apikey-new", id: "ping-address", role: "status", tabindex: "-1" },
    el("div", { class: "apikey-new-head" }, el("strong", { text: title }), infoButton("pings_address", title)),
    el("p", { class: "muted", text: t("pages.pings.token.once") }),
    el("div", { class: "apikey-token" }, code, copyButton(url, code)),
    el("p", { text: t("pages.pings.token.how") }),
    el("button", { type: "button", class: "button", text: t("pages.pings.token.done"),
      onclick: () => { ui.pingAddress = null; redraw(ctx, "#pings .card-actions .button"); } }));
}

function pingTile(ctx, entry, disabled) {
  const ui = ctx.uiState;
  const act = async (path, question, done) => {
    if (ui.pingBusy || !window.confirm(t(question, { name: entry.name }))) return;
    ui.pingBusy = true;
    ui.pingNotice = null;
    let target = "#pings .notice-copy";
    try { target = done(await apiPost(path, { id: entry.id })); } catch (error) { ui.pingNotice = error; }
    ui.pingBusy = false;
    ctx.expire("pings");
    redraw(ctx, target);
  };
  const renew = () => act("/api/pings/token", "pages.pings.renew_confirm", ({ ping }) => {
    ui.pingAddress = { id: ping.id, name: ping.name, path: ping.path };
    return ADDRESS;
  });
  const remove = () => act("/api/pings/delete", "pages.pings.delete_confirm", () => {
    toast(t("pages.pings.deleted"));
    if (ui.pingDraft?.id === entry.id) ui.pingDraft = null;
    if (ui.pingAddress?.id === entry.id) ui.pingAddress = null;
    return "#pings .card-actions .button";
  });
  const tone = STATE_TONE[entry.state] || "muted";
  return el("li", { class: "peer-tile", "data-tone": tone, "data-ping": entry.alias },
    el("div", { class: "peer-head" },
      el("h3", { class: "peer-name", text: entry.name }),
      el("span", { class: "peer-alias mono", title: t("pages.pings.alias_title"), text: entry.alias }),
      badge(t(`pages.pings.state.${entry.state}`), tone)),
    kv([
      [t("pages.pings.row.last"), fmtDate(entry.last_seen, { time: "medium", empty: t("pages.pings.never") }), "pings_state"],
      [t("pages.pings.row.interval"), fmtDuration(entry.interval_s), "pings_time"],
      [t("pages.pings.row.grace"), fmtDuration(entry.grace_s), "pings_time"],
      entry.due_in_s === null ? null : [t("pages.pings.row.due"), fmtDuration(entry.due_in_s), "pings_time"],
    ]),
    el("div", { class: "button-row" },
      el("button", { type: "button", class: "button", text: t("pages.pings.edit"), disabled,
        onclick: () => { ui.pingDraft = draftFrom(entry); ui.pingErrors = null; redraw(ctx, EDITOR); } }),
      el("button", { type: "button", class: "button", text: t("pages.pings.renew"), disabled, onclick: renew }),
      el("button", { type: "button", class: "button", text: t("pages.pings.delete"), disabled, onclick: remove })));
}

function durationInput(label, part, disabled) {
  const value = el("input", { type: "number", min: 0, step: "any", inputmode: "decimal", value: part.value, disabled, "aria-label": label });
  value.addEventListener("input", () => { part.value = value.value; });
  const unit = el("select", { disabled, "aria-label": t("pages.pings.unit_label", { field: label }) }, Object.keys(UNITS).map((key) =>
    el("option", { value: key, selected: key === part.unit ? true : null, text: t(`pages.pings.unit.${key}`) })));
  unit.addEventListener("change", () => { part.unit = unit.value; });
  return el("div", { class: "input-wrap" }, value, unit);
}

function editorCard(ctx, disabled) {
  const ui = ctx.uiState;
  const d = ui.pingDraft;
  const name = el("input", { type: "text", maxlength: 64, value: d.name, disabled, "aria-label": t("pages.pings.editor.name"),
    placeholder: t("pages.pings.editor.name_hint") });
  name.addEventListener("input", () => { d.name = name.value; });
  const save = async () => {
    if (ui.pingBusy) return;   // Doppelklick: sonst entstünde ein zweiter Eintrag, dessen Adresse niemand sieht
    ui.pingBusy = true;
    saveButton.disabled = true;
    let target = "#pings .card-actions .button";
    try {
      const body = { name: d.name, interval_s: toSeconds(d.interval), grace_s: toSeconds(d.grace) };
      const { ping } = await apiPost("/api/pings", d.id ? { ...body, id: d.id } : body);
      if (ping.path) {
        ui.pingAddress = { id: ping.id, name: ping.name, path: ping.path };
        target = ADDRESS;
      } else toast(t("pages.pings.saved"));
      ui.pingDraft = null;
      ui.pingErrors = null;
      ctx.expire("pings");
    } catch (error) {
      ui.pingErrors = error;
      target = "#ping-editor .notice-copy";
    }
    ui.pingBusy = false;
    redraw(ctx, target);
  };
  const saveButton = el("button", { type: "button", class: "button primary", disabled: disabled || ui.pingBusy ? true : null,
    text: t(d.id ? "pages.pings.editor.save" : "pages.pings.editor.create"), onclick: save });
  return card(d.id ? t("pages.pings.editor.edit", { name: d.name }) : t("pages.pings.editor.new"), { id: "ping-editor", help: "pings" },
    el("div", { class: "fields" },
      fieldBlock(t("pages.pings.editor.name"), "pings", name, t("pages.pings.editor.name_note")),
      fieldBlock(t("pages.pings.row.interval"), "pings_time", durationInput(t("pages.pings.row.interval"), d.interval, disabled),
        t("pages.pings.editor.interval_note")),
      fieldBlock(t("pages.pings.row.grace"), "pings_time", durationInput(t("pages.pings.row.grace"), d.grace, disabled),
        t("pages.pings.editor.grace_note"))),
    ui.pingErrors ? notice(ui.pingErrors, { compact: true }) : null,
    el("div", { class: "button-row" },
      saveButton,
      el("button", { type: "button", class: "button", text: t("pages.pings.editor.cancel"),
        onclick: () => { ui.pingDraft = null; ui.pingErrors = null; redraw(ctx, "#pings .card-actions .button"); } })));
}

/** Karte samt Editor (falls offen) für die Seite „Benachrichtigungen“. */
export function pingCards(ctx, disabled) {
  const ui = ctx.uiState;
  const data = ctx.data("pings", "/api/pings", 0);
  const failed = data === undefined ? ctx.dataError?.("pings", "/api/pings") : null;
  if (!data) {
    return [card(t("pages.pings.title"), { id: "pings", help: "pings", sub: t("pages.pings.sub") },
      failed ? notice({ endpoint: "/api/pings", method: "GET", ...failed }) : emptyState(t("pages.pings.loading")))];
  }
  const list = data.pings || [];
  const full = list.length >= (data.limits?.pings || 16);
  const add = () => { ui.pingDraft = draftFrom(data.defaults); ui.pingErrors = null; redraw(ctx, EDITOR); };
  return [
    card(t("pages.pings.title"), { id: "pings", help: "pings", sub: t("pages.pings.sub"),
      actions: ui.pingDraft ? null : el("button", { type: "button", class: "button primary", text: t("pages.pings.add"),
        disabled: disabled || full ? true : null, onclick: add }) },
    ui.pingNotice ? notice(ui.pingNotice) : null,
    ui.pingAddress ? addressBlock(ctx) : null,
    list.length ? el("ul", { class: "peer-grid" }, list.map((entry) => pingTile(ctx, entry, disabled))) : emptyState(t("pages.pings.empty")),
    el("p", { class: "field-help", text: t("pages.pings.secret_note") })),
    ui.pingDraft ? editorCard(ctx, disabled) : null,
  ].filter(Boolean);
}
