// Autopilot (1.21): Stufe wählen, Vorschläge annehmen oder ablehnen, sehen, was ntp-gui von selbst tut, und das Protokoll.
// Der Server schickt nur Kennungen und Zahlen (GET /api/autopilot), die Sätze stehen im Katalog. Namen von Quellen
// landen nur per textContent im DOM.
import { el, apiPost, fmtDate, fmtNumber, isNum } from "../util.js";
import { card, pageIntro, badge, emptyState, loadingNotice, toast } from "../ui.js";
import { t } from "../i18n.js";
import { route } from "../routes.js";
import { confirmRestart } from "../restartwarn.js";

export const MODES = ["off", "suggest", "auto"];
const URL = "/api/autopilot";
const REFRESH_SECONDS = 10;
const LOG_FIRST = 20;
const CERT_HREF = `${route("settings")}?s=nts`;
const RULE = { backup_nightly: "r1", source_observe: "r2", nts_cert: "r4" };

/** Wert einer Spalte: Zeitpunkt (Zahl) oder {key, …Zahlen}; null, wenn es nichts zu sagen gibt. */
export function valueText(value) {
  if (isNum(value)) return fmtDate(value);
  if (!value || !value.key) return null;
  const { key, t: when, ...rest } = value;
  const numbers = Object.fromEntries(Object.entries(rest).map(([name, v]) => [name, isNum(v) ? fmtNumber(v, name === "gb" ? 1 : 0) : v]));
  if (isNum(rest.count)) numbers.count = rest.count;   // Mehrzahl braucht die Zahl selbst
  return t(`autopilot.value.${key}`, { ...numbers, ...(isNum(when) ? { when: fmtDate(when) } : {}) });
}

/** Zeile im Protokoll: Text und Zusatz. */
export function logText(row) {
  if (row.kind !== "step") return { text: row.title, note: null };
  const what = t(`autopilot.log.${RULE[row.rule]}`, { name: row.name || "" });
  if (row.state === "done") return { text: what, note: row.waiting ? t("autopilot.log.waiting") : null };
  return { text: row.rule === "source_observe" && row.name ? t(`autopilot.proposal.r2.title`, { name: row.name }) : t(`autopilot.proposal.${RULE[row.rule]}.title`),
    note: t(`autopilot.log.${row.state}`) };
}

async function send(ctx, action, id, message) {
  const ui = ctx.uiState;
  ui.autopilotBusy = true;
  ctx.rerender();
  try {
    const out = await apiPost(URL, { action, id });
    if (out.reload_note) toast(out.reload_note, "warn");
    else toast(message);
    if (out.reload_triggered) ctx.watchReload();
  } catch (error) {
    toast(action === "undo" && error.status === 409 ? t("autopilot.undo.gone") : error.message, "crit");
  } finally {
    ui.autopilotBusy = false;
    ctx.expire("autopilot");
    ctx.refresh();
    ctx.rerender();
  }
}

function modeCard(ctx, data) {
  const locked = data.readonly || data.mode_source === "env";
  const choose = async (value, input) => {
    if (value === data.mode) return;
    try {
      await apiPost("/api/settings", { changes: { autopilot_mode: value } });
      ctx.put?.("autopilot", URL, { ...data, mode: value });
      toast(t("autopilot.mode.saved"));
    } catch (error) {
      input.checked = false;
      toast(error.message, "crit");
    }
    ctx.invalidate("settings");
    ctx.expire("autopilot");
    ctx.rerender();
  };
  const options = MODES.map((value) => {
    const input = el("input", { type: "radio", name: "autopilot-mode", value, id: `autopilot-${value}`, checked: value === data.mode,
      disabled: locked, "aria-describedby": `autopilot-${value}-hint` });
    input.addEventListener("change", () => choose(value, input));
    return el("label", { class: "autopilot-mode", "data-on": value === data.mode ? "1" : "0", for: `autopilot-${value}` },
      input,
      el("span", { class: "autopilot-mode-text" },
        el("strong", { text: t(`autopilot.mode.${value}`) }),
        el("span", { class: "muted", id: `autopilot-${value}-hint`, text: t(`autopilot.mode.${value}_hint`) })));
  });
  return card(t("autopilot.mode.label"), { help: "autopilot" },
    el("div", { class: "autopilot-modes", role: "radiogroup", "aria-label": t("autopilot.mode.label") }, options),
    data.mode_source === "env" ? el("p", { class: "field-help", text: t("autopilot.mode.env") }) : null,
    el("p", { class: "field-help", text: t("autopilot.limits") }));
}

function proposal(ctx, p) {
  const key = `autopilot.proposal.${RULE[p.rule]}`;
  const busy = Boolean(ctx.uiState.autopilotBusy);
  const planned = p.state === "scheduled";
  const buttons = [];
  if (p.rule === "nts_cert") {
    if (p.blocked !== "readonly") buttons.push(el("a", { class: "button primary", href: CERT_HREF, text: t("autopilot.btn.cert") }));
  } else if (p.can_apply) {
    const apply = el("button", { type: "button", class: "button primary", disabled: busy,
      text: t(planned ? "autopilot.btn.now" : "autopilot.btn.apply") });
    apply.dataset.focusKey = `autopilot-apply-${p.id}`;
    apply.addEventListener("click", () => {
      if (!p.restart || confirmRestart(ctx)) send(ctx, "apply", p.id, t("autopilot.applied"));
    });
    buttons.push(apply);
  }
  if (p.blocked !== "readonly") {
    const dismiss = el("button", { type: "button", class: "button", disabled: busy, text: t("autopilot.btn.dismiss") });
    dismiss.dataset.focusKey = `autopilot-dismiss-${p.id}`;
    dismiss.addEventListener("click", () => send(ctx, "dismiss", p.id, t("autopilot.dismissed")));
    buttons.push(dismiss);
  }
  const notes = [
    planned ? t("autopilot.scheduled", { when: fmtDate(p.due) }) : null,
    p.blocked === "env" ? t("autopilot.env_source") : p.blocked === "guard" ? t("autopilot.guard") : null,
    p.restart && p.can_apply ? t("autopilot.restart_note") : null,
  ].filter(Boolean);
  return el("li", { class: "autopilot-proposal", "data-state": p.state },
    el("h3", { text: t(`${key}.title`, { name: p.name || "" }) }),
    el("p", { text: t(`${key}.why`, { pct: isNum(p.pct) ? `${fmtNumber(p.pct, 0)} %` : "–", count: p.count ?? 0 }) }),
    notes.map((text, i) => el("p", { class: i === 0 && planned ? "autopilot-due" : "muted", text })),
    buttons.length ? el("div", { class: "autopilot-buttons" }, buttons) : null);
}

function proposalsCard(ctx, data) {
  const list = data.proposals || [];
  return card(t("autopilot.proposals.title"), {},
    data.readonly ? el("p", { class: "field-help", text: t("autopilot.readonly") }) : null,
    data.mode === "off" ? emptyState(t("autopilot.proposals.off"))
      : list.length ? el("ul", { class: "autopilot-proposals" }, list.map((p) => proposal(ctx, p)))
        : emptyState(t("autopilot.proposals.none")));
}

function automation(ctx, row) {
  const open = ctx.uiState.autopilotOpen ||= new Set();
  const rows = [["last", valueText(row.last)], ["done", valueText(row.done)], ["next", valueText(row.next)]].filter(([, text]) => text);
  const state = row.state === "problem" ? badge(t("autopilot.state.problem"), "warn") : el("span", { class: "muted", text: t(`autopilot.state.${row.state}`) });
  const name = el("span", { class: "autopilot-name", text: t(`autopilot.a.${row.id}`) });
  if (!rows.length) return el("li", { class: "autopilot-row", "data-state": row.state }, name, state);
  const box = el("details", { open: open.has(row.id) },
    el("summary", {}, name, state),
    el("dl", {}, rows.map(([key, text]) => el("div", {}, el("dt", { text: t(`autopilot.col.${key}`) }), el("dd", { text })))));
  box.firstChild.dataset.focusKey = `autopilot-row-${row.id}`;
  box.addEventListener("toggle", () => { if (box.open) open.add(row.id); else open.delete(row.id); });
  return el("li", { "data-state": row.state }, box);
}

function automationsCard(ctx, data) {
  const rows = data.automations || [];
  const off = rows.filter((row) => row.state === "off");
  const ui = ctx.uiState;
  const fold = off.length ? el("details", { class: "autopilot-off", open: Boolean(ui.autopilotOff) },
    el("summary", { text: t("autopilot.list.off", { count: off.length }) }),
    el("ul", { class: "autopilot-list" }, off.map((row) => automation(ctx, row)))) : null;
  fold?.addEventListener("toggle", (event) => { if (event.target === fold) ui.autopilotOff = fold.open; });
  return card(t("autopilot.list.title"), {},
    el("ul", { class: "autopilot-list" }, rows.filter((row) => row.state !== "off").map((row) => automation(ctx, row))), fold);
}

function logCard(ctx, data) {
  const ui = ctx.uiState;
  const rows = data.log || [];
  const shown = ui.autopilotLog ? rows : rows.slice(0, LOG_FIRST);
  const items = shown.map((row) => {
    const { text, note } = logText(row);
    const undo = row.can_undo ? el("button", { type: "button", class: "autopilot-undo", disabled: Boolean(ui.autopilotBusy), text: t("autopilot.btn.undo") }) : null;
    if (undo) {
      undo.dataset.focusKey = `autopilot-undo-${row.id}`;
      undo.setAttribute("aria-label", `${t("autopilot.btn.undo")}: ${text}`);
      undo.addEventListener("click", () => {
        if (row.rule !== "source_observe" || confirmRestart(ctx)) send(ctx, "undo", row.id, t("autopilot.undo.done"));
      });
    }
    const by = row.actor === "user" ? "by_user" : row.actor === "auto" ? "by_auto" : null;
    return el("li", {},
      el("span", { class: "autopilot-when muted" }, fmtDate(row.t), by ? ` · ${t(`autopilot.log.${by}`)}` : null),
      el("span", { class: "autopilot-what" }, text, note ? el("span", { class: "muted", text: note }) : null),
      undo);
  });
  const more = rows.length > shown.length ? el("button", { type: "button", class: "button", text: t("autopilot.log.more") }) : null;
  more?.addEventListener("click", () => { ui.autopilotLog = true; ctx.rerender(); });
  return card(t("autopilot.log.title"), {},
    items.length ? el("ul", { class: "autopilot-log" }, items) : emptyState(t("autopilot.log.none")), more);
}

export function render(ctx) {
  const intro = pageIntro(t("autopilot.intro"));
  const data = ctx.data("autopilot", URL, REFRESH_SECONDS);
  if (!data) return [intro, card(t("nav.autopilot"), {}, loadingNotice(ctx, "autopilot", URL, t("nav.autopilot")))];
  return [intro, el("div", { class: "autopilot" }, modeCard(ctx, data), proposalsCard(ctx, data), automationsCard(ctx, data), logCard(ctx, data))];
}
