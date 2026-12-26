// Geräte → „Eigene Geräte“ (1.16): Geräte im eigenen Netz regelmäßig prüfen – ohne Agent auf den Geräten.
// NTP-Server per NTP-Abfrage, Linux mit chrony per „chronyc tracking/sources“ (lesend). Ampel, Abweichung,
// Verlauf (24 h oder 7 Tage) und der Hinweis „folgt nicht ntp-gui“. Namen, Adressen und Referenz-IDs stehen nur
// hier im lokalen Dashboard – Ereignisse, Benachrichtigungen und /metrics kennen nur das Pseudonym (d1 …).
// Alles vom Server landet nur per textContent im DOM.
import { el, apiPost, fmtDuration, fmtSeconds, fmtNumber, fmtDate, isNum } from "../util.js";
import { card, infoButton, badge, kv, emptyState, toast, notice, copyButton, rangePicker, redrawTo } from "../ui.js";
import { t } from "../i18n.js";
import { sparkline } from "../charts.js";

const RANGES = [86400, 7 * 86400];
export const ANCHOR = "eigene-geraete";

// Sprungziel #/clients?s=eigene-geraete (aus dem Konfigurator): einmal je Hash-Wechsel zur Karte rollen und das
// Feld „Adresse dieser Instanz“ fokussieren – erst, wenn die Karte geladen ist.
function jumpHere(ctx) {
  const query = String(window.location?.hash || "").split("?")[1] || "";
  if (new URLSearchParams(query).get("s") !== ANCHOR || ctx.uiState.scrolled) return;
  ctx.uiState.scrolled = true;
  ctx.afterRender(() => setTimeout(() => {
    const node = document.getElementById(ANCHOR);
    if (!node) return;
    node.scrollIntoView({ block: "start" });
    node.querySelector(".device-config input[type='text']")?.focus({ preventScroll: true });
  }, 0));
}

/** Ampel einer Kachel: Fehler rot, ohne gültige Zeit/über Toleranz/folgt nicht gelb, sonst grün. */
export function deviceTone(dev) {
  const st = (dev && dev.status) || {};
  if (st.state === "error") return "crit";
  if (st.state === "unsynced") return "warn";
  if (st.state !== "ok") return "muted";
  if (overTolerance(st.offset_s, dev.tolerance_ms)) return "warn";
  if (dev.expect_follow && st.follows === false) return "warn";
  return "good";
}

export function overTolerance(offset, toleranceMs) {
  if (typeof offset !== "number" || !Number.isFinite(offset)) return false;
  const tol = typeof toleranceMs === "number" && toleranceMs > 0 ? toleranceMs : 10;
  return Math.abs(offset) * 1000 > tol;
}

function stateText(dev) {
  const st = dev.status || {};
  if (st.state === "error") return t("pages.owndevices.state.error");
  if (st.state === "unsynced") return t("pages.owndevices.state.unsynced");
  if (st.state === "off") return t("pages.owndevices.state.off");
  if (st.state === "stale") return t("pages.owndevices.state.stale");
  if (st.state !== "ok") return t("pages.owndevices.state.pending");
  if (overTolerance(st.offset_s, dev.tolerance_ms)) return t("pages.owndevices.state.over");
  return t("pages.owndevices.state.ok");
}

function followBadge(dev) {
  const st = dev.status || {};
  if (st.state !== "ok" || st.follows === null || st.follows === undefined) return null;
  if (st.follows) return badge(t("pages.owndevices.follows_yes"), "good");
  return badge(t("pages.owndevices.follows_no"), dev.expect_follow ? "warn" : "muted", t("pages.owndevices.follows_no_title"));
}

function blankDraft() {
  return { id: null, name: "", address: "", kind: "ntp", interval: "", tolerance: "", follow: true };
}

function draftFrom(dev) {
  return { id: dev.id, name: dev.name, address: dev.address, kind: dev.kind, interval: String(dev.interval_s ?? ""),
    tolerance: String(dev.tolerance_ms ?? ""), follow: dev.expect_follow !== false };
}

function fieldBlock(label, help, control, note) {
  return el("div", { class: "field" },
    el("div", { class: "field-head" }, el("span", { class: "field-label" }, el("span", { text: label }), " ", infoButton(help, label))),
    control,
    note ? el("p", { class: "field-help", text: note }) : null);
}

function switchControl(checked, label, onChange, disabled) {
  const input = el("input", { type: "checkbox", checked: checked ? true : null, disabled, role: "switch", "aria-label": label });
  const text = el("span", { class: "switch-text", text: t(checked ? "pages.owndevices.on" : "pages.owndevices.off") });
  input.addEventListener("change", () => {
    text.textContent = t(input.checked ? "pages.owndevices.on" : "pages.owndevices.off");
    onChange(input.checked);
  });
  return el("label", { class: "switch" }, input, el("span", { class: "switch-track", "aria-hidden": "true" }), text);
}

/** Snippet für chrony-Geräte: oben nur Zeilen für chrony.conf (kopierbar), darunter getrennt die Shell-Befehle.
 * Der Offen-Zustand steht je Gerät in ui.deviceSnippetOpen – die regelmäßige Aktualisierung klappt ihn nicht zu. */
function snippetBlock(ctx, dev) {
  const ui = ctx.uiState;
  if (!ui.deviceSnippetOpen || typeof ui.deviceSnippetOpen !== "object") ui.deviceSnippetOpen = {};
  const code = dev.snippet;
  const shell = typeof dev.snippet_shell === "string" && dev.snippet_shell ? dev.snippet_shell : null;
  const pre = el("pre", { class: "code", text: code });
  const shellPre = shell ? el("pre", { class: "code", text: shell }) : null;
  const details = el("details", { class: "explain-more device-snippet", open: ui.deviceSnippetOpen[dev.id] ? true : null },
    el("summary", { text: t("pages.owndevices.snippet_title") }),
    el("p", { class: "field-help", text: t("pages.owndevices.snippet_note") }),
    el("div", { class: "snippet" }, el("div", { class: "snippet-head" }, el("strong", { text: "chrony.conf" }), copyButton(code, pre)), pre),
    shell ? el("div", { class: "snippet device-snippet-shell" },
      el("div", { class: "snippet-head" }, el("strong", { text: t("pages.owndevices.snippet_shell_title") }), copyButton(shell, shellPre)),
      el("p", { class: "field-help", text: t("pages.owndevices.snippet_shell_note") }), shellPre) : null);
  details.addEventListener("toggle", () => { ui.deviceSnippetOpen[dev.id] = details.open; });
  return details;
}

function offsetBlock(dev, range) {
  const st = dev.status || {};
  const tol = typeof dev.tolerance_ms === "number" ? dev.tolerance_ms : 10;
  const history = (Array.isArray(dev.history) ? dev.history : [])
    .filter((p) => Array.isArray(p) && typeof p[0] === "number" && (p[1] === null || typeof p[1] === "number"));
  const over = overTolerance(st.offset_s, tol);
  const tolText = `± ${fmtNumber(tol, 3, { group: false })} ms`;
  const value = st.state === "ok" && typeof st.offset_s === "number"
    ? el("span", { class: "peer-offset-value" }, el("strong", { class: "mono", text: fmtSeconds(st.offset_s, 3, true) }), " ",
      badge(over ? t("pages.owndevices.offset_over") : t("pages.owndevices.offset_ok"), over ? "warn" : "good"))
    : el("span", { class: "muted", text: "–" });
  const spark = history.filter((p) => p[1] !== null).length >= 2
    ? sparkline(history, { band: [-tol / 1000, tol / 1000], color: over ? "var(--warn)" : "var(--accent)" })
    : null;
  const label = dev.kind === "chrony" ? t("pages.owndevices.row.offset_chrony") : t("pages.owndevices.row.offset");
  return el("div", { class: "peer-offset", "data-over": over ? "1" : "0" },
    el("div", { class: "peer-offset-head" },
      el("span", { class: "peer-offset-label" }, label, " ", infoButton("own_devices_offset", label)), value),
    spark ? el("div", { class: "peer-spark", role: "img", "aria-label": t("pages.owndevices.spark_label", { tol: tolText }) }, spark) : null,
    el("p", { class: "field-help peer-offset-foot", text: spark
      ? t("pages.owndevices.spark_foot", { tol: tolText, range: range > 86400 ? t("pages.owndevices.range_7d") : t("pages.owndevices.range_24h") })
      : t("pages.owndevices.spark_empty") }));
}

/** Abstand zweier Prüfungen: „64 s“, „5 min“ – nie auf ganze Minuten gerundet. */
export const everyText = (seconds) => (isNum(seconds) && (seconds < 60 || seconds % 60) ? `${fmtNumber(seconds, 0, { group: false })} s` : fmtDuration(seconds));

/**
 * Karte „Regelmäßige Prüfung“ der Detailseite. dev: check_detail aus /api/clients/detail, device: Zeile aus /api/clients/devices.
 * manage(focus) öffnet den Dialog, settings() die Einstellungen der Liste.
 */
export function checkCard(ctx, dev, device, { range = RANGES[0], onRange, manage, settings }) {
  const st = dev.status || {};
  const tone = deviceTone(dev);
  const locked = ctx.readonly;
  const remark = (text, label, run) => el("div", { class: "device-remark", "data-tone": "warn" }, el("span", { text }),
    locked ? null : el("button", { type: "button", class: "button", text: label, onclick: run }));
  const own = String(device?.id || "").startsWith("own:");
  const moved = device?.check?.current === false && device.main;
  return card(t("pages.device.check.card"), { id: "device-check", class: "device-check", help: "own_devices", badge: badge(stateText(dev), tone),
    actions: [rangePicker({ value: range, options: RANGES.map((s) => [s, s > 86400 ? t("pages.owndevices.range_7d") : t("pages.owndevices.range_24h")]),
      label: t("pages.owndevices.range_label"), focusKey: "device-range", onChange: onRange }),
    el("button", { type: "button", class: "button", text: t("pages.device.check.adjust"), "data-focus-key": "device-check-edit", onclick: () => manage("check") })] },
  st.state === "off" ? remark(t("pages.device.check.master_off"), t("pages.device.list.title"), settings) : null,
  moved ? remark(t("pages.device.check.moved", { old: dev.address, address: device.main }), t("pages.device.check.move"), () => manage("address")) : null,
  st.state === "error" && !st.last_ok ? remark(t("pages.device.check.never"), t(own ? "pages.device.remove.button" : "pages.device.check.stop"),
    () => manage(own ? "remove" : "check_off")) : null,
  offsetBlock(dev, range),
  kv([
    [t("pages.device.check.row_address"), el("span", { class: "mono", text: dev.address }), "own_devices_net"],
    [t("pages.device.check.kind"), t("pages.device.check.row_kind", { kind: dev.kind_label || dev.kind, time: everyText(dev.interval_s) }), "own_devices_kind"],
    [t("pages.device.check.row_follow"), followBadge(dev) || "–", "own_devices_follow"],
    [t("pages.owndevices.row.stratum"), st.stratum === null || st.stratum === undefined ? "–" : String(st.stratum), "stratum"],
    [t("pages.owndevices.row.refid"), el("span", { class: "mono", text: st.refid || "–" }), "own_devices_follow"],
    [t("pages.owndevices.row.checked"), fmtDate(st.last_attempt, { time: "medium", empty: t("pages.owndevices.never") }), "own_devices"],
    st.error ? [t("pages.owndevices.row.error"), el("span", { class: "peer-error", text: st.error }), "own_devices"] : null,
    [t("pages.device.check.row_alias"), el("span", { class: "mono", text: dev.alias }), "own_devices"],
  ]),
  dev.kind === "chrony" && dev.snippet ? snippetBlock(ctx, dev) : null);
}

function deviceTile(ctx, dev, disabled, range) {
  const ui = ctx.uiState;
  const st = dev.status || {};
  const tone = deviceTone(dev);
  const remove = async () => {
    if (!window.confirm(t("pages.owndevices.delete_confirm", { name: dev.name }))) return;
    try {
      await apiPost("/api/owndevices/delete", { id: dev.id });
      toast(t("pages.owndevices.deleted"));
      if (ui.deviceDraft && ui.deviceDraft.id === dev.id) ui.deviceDraft = null;
      ui.deviceNotice = null;
      ctx.invalidate(`owndevices:${range}`);
      ctx.rerender();
    } catch (error) {
      ui.deviceNotice = error;
      ctx.rerender();
    }
  };
  const rows = [
    [t("pages.owndevices.row.kind"), dev.kind_label || dev.kind, "own_devices_kind"],
    st.state === "ok" ? [t("pages.owndevices.row.stratum"), st.stratum === null || st.stratum === undefined ? "–" : String(st.stratum), "stratum"] : null,
    st.state === "ok" ? [t("pages.owndevices.row.refid"), el("span", { class: "mono", text: st.refid || "–" }), "own_devices_follow"] : null,
    [t("pages.owndevices.row.checked"), fmtDate(st.last_attempt, { time: "medium", empty: t("pages.owndevices.never") }), "own_devices"],
    st.error ? [t("pages.owndevices.row.error"), el("span", { class: "peer-error", text: st.error }), "own_devices"] : null,
  ];
  return el("li", { class: "peer-tile device-tile", "data-tone": tone, "data-device": dev.id },
    el("div", { class: "peer-head" },
      el("span", { class: "peer-light", "data-tone": tone, "aria-hidden": "true" }),
      el("h3", { class: "peer-name", text: dev.name }),
      el("span", { class: "peer-alias mono", title: t("pages.owndevices.alias_title"), text: dev.alias }),
      badge(stateText(dev), tone), followBadge(dev)),
    el("span", { class: "mono muted device-address", text: dev.address }),
    offsetBlock(dev, range),
    kv(rows),
    dev.kind === "chrony" && dev.snippet ? snippetBlock(ctx, dev) : null,
    el("div", { class: "button-row" },
      el("button", { type: "button", class: "button", text: t("pages.owndevices.edit"), disabled,
        onclick: () => { ui.deviceDraft = draftFrom(dev); ui.deviceErrors = null; ctx.rerender();
          ctx.afterRender(() => document.getElementById("device-editor")?.scrollIntoView({ behavior: "smooth", block: "start" })); } }),
      el("button", { type: "button", class: "button", text: t("pages.owndevices.delete"), disabled, onclick: remove })));
}

function editor(ctx, data, disabled, range) {
  const ui = ctx.uiState;
  const d = ui.deviceDraft;
  const mins = data.min_interval_s || { ntp: 64, chrony: 300 };
  const name = el("input", { type: "text", maxlength: 64, value: d.name, disabled, "aria-label": t("pages.owndevices.editor.name"),
    placeholder: t("pages.owndevices.editor.name_hint") });
  name.addEventListener("input", () => { d.name = name.value; });
  const address = el("input", { type: "text", autocomplete: "off", maxlength: 253, value: d.address, disabled,
    "aria-label": t("pages.owndevices.editor.address"), placeholder: "192.168.1.20" });
  address.addEventListener("input", () => { d.address = address.value.trim(); });
  const kind = el("select", { disabled, "aria-label": t("pages.owndevices.editor.kind") },
    (data.kinds || []).map((k) => el("option", { value: k.key, text: k.label })));
  kind.value = d.kind;
  kind.addEventListener("change", () => { d.kind = kind.value; ctx.rerender(); });
  const interval = el("input", { type: "text", inputmode: "numeric", autocomplete: "off", maxlength: 6, value: d.interval, disabled,
    "aria-label": t("pages.owndevices.editor.interval"), placeholder: String(mins[d.kind] || 64) });
  interval.addEventListener("input", () => { d.interval = interval.value.trim(); });
  const tolerance = el("input", { type: "text", inputmode: "decimal", autocomplete: "off", maxlength: 12, value: d.tolerance, disabled,
    "aria-label": t("pages.owndevices.editor.tolerance"), placeholder: String(data.tolerance_default_ms ?? 10) });
  tolerance.addEventListener("input", () => { d.tolerance = tolerance.value.trim(); });
  const follow = switchControl(d.follow, t("pages.owndevices.editor.follow"), (on) => { d.follow = on; }, disabled);
  const save = async () => {
    const body = { name: d.name, address: d.address, kind: d.kind, interval_s: d.interval, tolerance_ms: d.tolerance,
      expect_follow: d.follow };
    if (d.id) body.id = d.id;
    if (ui.deviceBusy) return;
    ui.deviceBusy = true;
    saveButton.disabled = true;
    try {
      await apiPost("/api/owndevices", body);
      toast(t(d.id ? "pages.owndevices.saved" : "pages.owndevices.added"));
      ui.deviceBusy = false;
      ui.deviceDraft = null;
      ui.deviceErrors = null;
      ctx.invalidate(`owndevices:${range}`);
      ctx.rerender();
    } catch (error) {
      ui.deviceBusy = false;
      ui.deviceErrors = error;
      ctx.rerender();
    }
  };
  const saveButton = el("button", { type: "button", class: "button primary", disabled: disabled || ui.deviceBusy ? true : null,
    text: t(d.id ? "pages.owndevices.editor.save" : "pages.owndevices.editor.create"), onclick: save });
  return card(d.id ? t("pages.owndevices.editor.edit", { name: d.name }) : t("pages.owndevices.editor.new"), { id: "device-editor", help: "own_devices" },
    el("div", { class: "fields" },
      fieldBlock(t("pages.owndevices.editor.name"), "own_devices", name, t("pages.owndevices.editor.name_note")),
      fieldBlock(t("pages.owndevices.editor.address"), "own_devices_net", address, t("pages.owndevices.editor.address_note")),
      fieldBlock(t("pages.owndevices.editor.kind"), "own_devices_kind", kind,
        t(d.kind === "chrony" ? "pages.owndevices.editor.kind_chrony" : "pages.owndevices.editor.kind_ntp")),
      fieldBlock(t("pages.owndevices.editor.interval"), "own_devices_kind", interval,
        t("pages.owndevices.editor.interval_note", { min: mins[d.kind] || 64 })),
      fieldBlock(t("pages.owndevices.editor.tolerance"), "own_devices_offset", tolerance, t("pages.owndevices.editor.tolerance_note")),
      fieldBlock(t("pages.owndevices.editor.follow"), "own_devices_follow", follow, t("pages.owndevices.editor.follow_note"))),
    ui.deviceErrors ? notice(ui.deviceErrors, { compact: true }) : null,
    el("div", { class: "button-row" },
      saveButton,
      el("button", { type: "button", class: "button", text: t("pages.owndevices.editor.cancel"),
        onclick: () => { ui.deviceDraft = null; ui.deviceErrors = null; redrawTo(ctx, "[data-focus-key='device-add']"); } })));
}

function configRow(ctx, data, disabled, range, suggested) {
  const ui = ctx.uiState;
  const apply = async (body) => {
    try {
      await apiPost("/api/owndevices/config", body);
      ui.deviceNotice = null;
      ctx.invalidate(`owndevices:${range}`);
      ctx.rerender();
    } catch (error) {
      ui.deviceNotice = error;
      ctx.rerender();
    }
  };
  if (ui.deviceServerIp === undefined || ui.deviceServerIp === null) ui.deviceServerIp = data.server_ip || "";
  const ip = el("input", { type: "text", autocomplete: "off", maxlength: 45, value: ui.deviceServerIp, disabled,
    "aria-label": t("pages.owndevices.server_ip"), placeholder: suggested || "192.168.1.10" });
  ip.addEventListener("input", () => { ui.deviceServerIp = ip.value.trim(); });
  const changed = (ui.deviceServerIp || "") !== (data.server_ip || "");
  return el("div", { class: "fields device-config" },
    fieldBlock(t("pages.owndevices.enable"), "own_devices",
      switchControl(Boolean(data.enabled), t("pages.owndevices.enable"), (on) => apply({ enabled: on }), disabled),
      t(data.enabled ? (data.running ? "pages.owndevices.enable_running" : "pages.owndevices.enable_idle") : "pages.owndevices.enable_off")),
    fieldBlock(t("pages.owndevices.server_ip"), "own_devices_follow",
      el("div", { class: "inline-input" }, ip,
        el("button", { type: "button", class: "button", text: t("pages.owndevices.server_ip_save"), disabled: disabled || !changed ? true : null,
          onclick: () => apply({ server_ip: ui.deviceServerIp || "" }) })),
      t("pages.owndevices.server_ip_note")));
}

/** Unter „Eigene Geräte“ gespeicherte Adresse dieser Instanz („“ = keine oder noch nicht geladen). Dieselbe
 * Abfrage wie die Karte (gleicher Schlüssel im Cache) – der Konfigurator und die Schnipsel der Clients-Seite
 * nutzen sie, damit die Adresse nur an einer Stelle eingetragen wird. */
export function storedServerIp(ctx) {
  const range = RANGES.includes(ctx.uiState?.deviceRange) ? ctx.uiState.deviceRange : RANGES[0];
  const data = ctx.data(`owndevices:${range}`, `/api/owndevices?range=${range}`, 15);
  const ip = data && typeof data.server_ip === "string" ? data.server_ip.trim() : "";
  return ip;
}

/** Karten „Eigene Geräte“ (und ggf. der Editor) für die Clients-Seite. suggested: Adresse dieser Instanz, wie der Browser sie kennt. */
export function ownDevicesCard(ctx, suggested) {
  const ui = ctx.uiState;
  const range = RANGES.includes(ui.deviceRange) ? ui.deviceRange : RANGES[0];
  const url = `/api/owndevices?range=${range}`;
  const data = ctx.data(`owndevices:${range}`, url, 15);
  const disabled = ctx.readonly ? true : null;
  const title = t("pages.owndevices.title");
  if (data === undefined) {
    const failed = ctx.dataError?.(`owndevices:${range}`, url);
    if (failed) return [card(title, { help: "own_devices" }, notice({ endpoint: "/api/owndevices", method: "GET", ...failed }, { compact: true }))];
    return [card(title, { help: "own_devices" }, emptyState(t("pages.owndevices.loading")))];
  }
  if (!data || !Array.isArray(data.devices)) return [card(title, { help: "own_devices" }, emptyState(t("pages.owndevices.unavailable")))];
  jumpHere(ctx);
  const list = data.devices;
  const full = list.length >= ((data.limits || {}).devices || 64);
  const add = ui.deviceDraft ? null : el("button", { type: "button", class: "button primary", "data-focus-key": "device-add", text: t("pages.owndevices.add"),
    disabled: disabled || full ? true : null, onclick: () => { ui.deviceDraft = blankDraft(); ui.deviceErrors = null; redrawTo(ctx, "#device-editor :is(input, select)"); } });
  const picker = list.length ? rangePicker({ value: range, options: RANGES.map((s) => [s, s > 86400 ? t("pages.owndevices.range_7d") : t("pages.owndevices.range_24h")]),
    label: t("pages.owndevices.range_label"), focusKey: "device-range",
    onChange: (seconds) => { ui.deviceRange = seconds; ctx.rerender(); } }) : null;
  const body = list.length
    ? el("ul", { class: "peer-grid" }, list.map((dev) => deviceTile(ctx, dev, disabled, range)))
    : el("p", { class: "empty-note", text: t("pages.owndevices.empty") });
  const main = card(title, { help: "own_devices", id: "eigene-geraete", sub: t("pages.owndevices.sub"),
    actions: el("div", { class: "button-row" }, picker, add) },
  ui.deviceNotice ? notice(ui.deviceNotice, { compact: true }) : null,
  configRow(ctx, data, disabled, range, suggested),
  body,
  el("p", { class: "field-help notify-foot", text: t("pages.owndevices.foot", {
    targets: data.outbound_targets || "lan", confirm: data.confirm ?? 2 }) }));
  return ui.deviceDraft ? [main, editor(ctx, data, disabled, range)] : [main];
}
