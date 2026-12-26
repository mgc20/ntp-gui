// Karte „Regelmäßige Prüfung“ der Detailseite: Geräte im eigenen Netz prüfen – ohne Agent auf den Geräten.
// NTP-Server per NTP-Abfrage, Linux mit chrony per „chronyc tracking/sources“ (lesend). Ampel, Abweichung,
// Verlauf (24 h oder 7 Tage) und der Hinweis „folgt nicht ntp-gui“. Namen, Adressen und Referenz-IDs stehen nur
// hier im lokalen Dashboard – Ereignisse, Benachrichtigungen und /metrics kennen nur das Pseudonym (d1 …).
// Alles vom Server landet nur per textContent im DOM.
import { el, fmtDuration, fmtSeconds, fmtNumber, fmtDate, isNum } from "../util.js";
import { card, infoButton, badge, kv, copyButton, rangePicker } from "../ui.js";
import { t } from "../i18n.js";
import { sparkline } from "../charts.js";

const RANGES = [86400, 7 * 86400];
export const ANCHOR = "eigene-geraete";   // #/clients?s=eigene-geraete öffnet die Einstellungen der Liste (clients.js)

/** Ampel der Karte: Fehler rot, ohne gültige Zeit/über Toleranz/folgt nicht gelb, sonst grün. */
function deviceTone(dev) {
  const st = (dev && dev.status) || {};
  if (st.state === "error") return "crit";
  if (st.state === "unsynced") return "warn";
  if (st.state !== "ok") return "muted";
  if (overTolerance(st.offset_s, dev.tolerance_ms)) return "warn";
  if (dev.expect_follow && st.follows === false) return "warn";
  return "good";
}

function overTolerance(offset, toleranceMs) {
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

/** Gespeicherte „Adresse dieses Servers“ („“ = keine oder noch nicht geladen). Der Konfigurator und die Schnipsel der
 * Geräteseite nutzen sie, damit die Adresse nur an einer Stelle eingetragen wird. */
export function storedServerIp(ctx) {
  const data = ctx.data(`owndevices:${RANGES[0]}`, `/api/owndevices?range=${RANGES[0]}`, 15);
  const ip = data && typeof data.server_ip === "string" ? data.server_ip.trim() : "";
  return ip;
}
