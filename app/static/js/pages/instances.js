// Meine Server (1.14): andere EIGENE ntp-gui-Instanzen im Verbund – Kacheln mit Ampel und Kurzzustand,
// dazu Eintragen, Ändern und Entfernen (Verwaltungsrecht). Alles, was von einer Gegenstelle kommt (Titel,
// Version, Fehlertext), landet nur per textContent im DOM – nie als HTML. Der Schlüssel der Gegenstelle kommt
// vom Server nie zurück, nur „gesetzt“ (key_set). Gegenmessung: „Abweichung zu mir“ per NTP mit Verlauf (24 h,
// nur im Arbeitsspeicher des Servers) und Toleranzband je Gegenstelle; das Pseudonym (p1 …) steht so auch in
// Ereignissen, Benachrichtigungen und /metrics.
import { el, STATUS_EVENT, apiPost, fmtSeconds, fmtNumber, fmtTime, fmtDate, serverTime } from "../util.js";
import { card, pageIntro, infoButton, badge, kv, emptyState, toast, isPopoverOpen, notice, redrawTo } from "../ui.js";
import { t } from "../i18n.js";
import { sparkline } from "../charts.js";
import { allServersCard } from "../servermap.js";
import { createMotion, pulse, stopMotion } from "../servermotion.js";
import { compareButton, compareCard } from "./comparesettings.js";
import { newWanted } from "./notify.js";
import * as sharedtime from "./sharedtime.js";

export const live = false; // Eingaben im Editor bleiben stehen; der Zustand wird gezielt nachgeladen

const REFRESH_SECONDS = 10;
const VERDICT_TONE = { good: "good", warn: "warn", crit: "crit" };
let stopWatch = () => {};
const motion = createMotion();

// Nicht übernommene Änderung an „Gemeinsame Zeit“: vor dem Verlassen nachfragen.
export const { leaveMessage, leave } = sharedtime;

function fmtWhen(unix) {
  return fmtDate(unix, { time: "medium", empty: t("pages.instances.never") });
}

/** Nur http(s)-Adressen werden zum Link – alles andere bleibt Text. */
export function safeHref(url) {
  try {
    const parsed = new URL(String(url || ""));
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch { return null; }
}

/** Ampel, Badge-Text und Ton einer Kachel aus dem Abfragezustand. */
export function tileState(status) {
  const st = status || {};
  if (st.state === "error") {
    const key = st.error_kind === "key" ? "key_rejected" : st.error_kind === "data" ? "bad_answer" : "unreachable";
    return { tone: "crit", text: t(`pages.instances.${key}`) };
  }
  if (st.state !== "ok" || !st.summary) return { tone: "muted", text: t("pages.instances.pending") };
  const verdict = st.summary.verdict;
  return { tone: VERDICT_TONE[verdict] || "muted", text: t(`pages.instances.verdict.${verdict}`) };
}

function blankDraft() {
  return { id: null, name: "", url: "", key: "", keySet: false, tolerance: "", ntpAddress: "", ntsCheck: false, ntsName: "" };
}

function draftFrom(peer) {
  return { id: peer.id, name: peer.name, url: peer.url, key: "", keySet: Boolean(peer.key_set),
    tolerance: peer.tolerance_ms === undefined || peer.tolerance_ms === null ? "" : String(peer.tolerance_ms),
    ntpAddress: peer.ntp_address || "", ntsCheck: peer.nts_check === true, ntsName: peer.nts_name || "" };
}

/** Gegenmessung: über Toleranz? null = keine Messung. */
export function offsetOver(ntp, toleranceMs) {
  if (!ntp || typeof ntp.offset_s !== "number" || !Number.isFinite(ntp.offset_s)) return null;
  const tol = typeof toleranceMs === "number" && toleranceMs > 0 ? toleranceMs : 1;
  return Math.abs(ntp.offset_s) * 1000 > tol;
}

function fmtTolerance(ms) {
  return `± ${fmtNumber(typeof ms === "number" ? ms : 1, 3, { group: false })} ms`;
}

/** Zeile „Abweichung zu mir“: Wert, Badge (innerhalb/über Toleranz) und Sparkline mit Toleranzband. */
export function offsetBlock(peer) {
  const st = peer.status || {};
  const ntp = st.ntp;
  const tol = typeof peer.tolerance_ms === "number" ? peer.tolerance_ms : 1;
  const history = (Array.isArray(peer.history) ? peer.history : [])
    .filter((p) => Array.isArray(p) && typeof p[0] === "number" && (p[1] === null || typeof p[1] === "number"));
  const over = offsetOver(ntp, tol);
  const value = ntp && ntp.error
    ? el("span", { class: "peer-error", text: ntp.error })
    : !ntp ? el("span", { class: "muted", text: "–" })
      : el("span", { class: "peer-offset-value" },
        el("strong", { class: "mono", text: fmtSeconds(ntp.offset_s, 3, true) }), " ",
        badge(over ? t("pages.instances.offset_over") : t("pages.instances.offset_ok"), over ? "warn" : "good"));
  const spark = history.filter((p) => p[1] !== null).length >= 2
    ? sparkline(history, { band: [-tol / 1000, tol / 1000], color: over ? "var(--warn)" : "var(--accent)" })
    : null;
  return el("div", { class: "peer-offset", "data-over": over ? "1" : "0" },
    el("div", { class: "peer-offset-head" },
      el("span", { class: "peer-offset-label" }, t("pages.instances.row.offset_me"), " ", infoButton("instances_offset", t("pages.instances.row.offset_me"))),
      value),
    spark ? el("div", { class: "peer-spark", role: "img", "aria-label": t("pages.instances.spark_label", { tol: fmtTolerance(tol) }) }, spark) : null,
    el("p", { class: "field-help peer-offset-foot", text: spark
      ? t("pages.instances.spark_foot", { tol: fmtTolerance(tol) })
      : t("pages.instances.spark_empty", { tol: fmtTolerance(tol) }) }));
}

/** Zeile „NTS“ der Kachel: letzte Prüfung von NTS und Zertifikat. */
export function ntsState(nts) {
  if (!nts) return { tone: "muted", text: t("pages.instances.nts.pending") };
  const date = nts.not_after ? fmtDate(nts.not_after, { time: false }) : null;
  if (!nts.problem) return { tone: "good", text: date ? t("pages.instances.nts.ok_until", { date }) : t("pages.instances.nts.ok") };
  if (nts.problem === "target") return { tone: "muted", text: t("pages.instances.nts.target") };
  // Eigene Zertifizierungsstelle des anderen Servers: von hier nicht prüfbar, aber kein Fehler.
  if (nts.problem === "own_ca") return { tone: "muted", text: t("pages.instances.nts.own_ca") };
  if (nts.problem === "expiring" && date) return { tone: "warn", text: t("pages.instances.nts.expiring", { date }) };
  return { tone: "warn", text: t(`pages.instances.nts.${nts.problem}`) };
}

function ntsValue(nts) {
  const { tone, text } = ntsState(nts);
  return el("span", {}, el("span", { class: tone === "warn" ? "peer-error" : null, text }),
    nts ? el("span", { class: "kv-note", text: t("pages.instances.nts.checked", { time: fmtWhen(nts.t) }) }) : null);
}

function fieldBlock(label, help, control, note) {
  return el("div", { class: "field" },
    el("div", { class: "field-head" }, el("span", { class: "field-label" }, el("span", { text: label }), " ", infoButton(help, label))),
    control,
    note ? el("p", { class: "field-help", text: note }) : null);
}

function summaryRows(s) {
  const yes = (v) => (v === null || v === undefined ? null : v);
  return [
    [t("pages.instances.row.verdict"), `${t(`pages.instances.verdict.${s.verdict}`)} · ${t(`pages.instances.state.${s.state}`)}`, "instances_tile"],
    [t("pages.instances.row.stratum"), yes(s.stratum) === null ? "–" : String(s.stratum), "instances_tile"],
    [t("pages.instances.row.offset"), fmtSeconds(s.offset_s, 3, true), "instances_tile"],
    [t("pages.instances.row.bound"), fmtSeconds(s.error_bound_s, 3), "instances_tile"],
    [t("pages.instances.row.hints"), s.hints === null || s.hints === undefined ? "–" : fmtNumber(s.hints, 0), "instances_tile"],
    s.reference ? [t("pages.instances.row.reference"), s.reference, "instances_tile"] : null,
    [t("pages.instances.row.version"), s.version || "–", "instances_tile"],
    s.title ? [t("pages.instances.row.title"), el("span", { class: "peer-title", text: s.title }), "instances_tile"] : null,
  ];
}

export function peerTile(ctx, peer, disabled, data = {}) {
  const ui = ctx.uiState;
  const st = peer.status || {};
  const { tone, text } = tileState(st);
  const href = safeHref(peer.url);
  const remove = async () => {
    if (!window.confirm(t("pages.instances.delete_confirm", { name: peer.name }))) return;
    try {
      await apiPost("/api/peers/delete", { id: peer.id });
      toast(t("pages.instances.deleted"));
      if (ui.peerDraft && ui.peerDraft.id === peer.id) ui.peerDraft = null;
      if (ui.peerCompare?.id === peer.id) ui.peerCompare = null;
      ui.peerNotice = null;
      ctx.invalidate("peers");
      ctx.rerender();
    } catch (error) {
      // 1.14: Meldung mit Code, „Was tun?“ und Details über den Kacheln statt einer flüchtigen Einblendung.
      ui.peerNotice = error;
      ctx.rerender();
    }
  };
  // Bei einem Fehler keine Werte von früher – nur der letzte Kontakt und der Grund.
  const rows = st.state === "ok" && st.summary ? summaryRows(st.summary) : [];
  rows.push([t("pages.instances.row.contact"), fmtWhen(st.last_ok), "instances_tile"]);
  if (peer.nts_check) rows.push([t("pages.instances.row.nts"), ntsValue(peer.nts), "instances_nts"]);
  if (st.state === "error" && st.error) rows.push([t("pages.instances.row.error"), el("span", { class: "peer-error", text: st.error }), "instances_tile"]);
  return el("li", { class: "peer-tile", "data-tone": tone, "data-peer": peer.id },
    el("div", { class: "peer-head" },
      el("span", { class: "peer-light", "data-tone": tone, "aria-hidden": "true" }),
      el("h3", { class: "peer-name", text: peer.name }),
      peer.alias ? el("span", { class: "peer-alias mono", title: t("pages.instances.alias_title"), text: peer.alias }) : null,
      badge(text, tone)),
    href ? el("a", { class: "peer-link", href, target: "_blank", rel: "noopener noreferrer", text: t("pages.instances.open_dashboard"),
      title: peer.url }) : el("span", { class: "mono muted", text: peer.url }),
    st.state === "ok" ? offsetBlock(peer) : null,
    kv(rows),
    el("div", { class: "button-row" },
      sharedtime.useButton(ctx, peer, data),
      compareButton(ctx, peer),
      el("button", { type: "button", class: "button", text: t("pages.instances.edit"), disabled,
        onclick: () => { ui.peerDraft = draftFrom(peer); ui.peerErrors = null; ctx.rerender();
          ctx.afterRender(() => document.getElementById("peer-editor")?.scrollIntoView({ behavior: "smooth", block: "start" })); } }),
      el("button", { type: "button", class: "button", text: t("pages.instances.delete"), disabled, onclick: remove })));
}

export function editorCard(ctx, disabled) {
  const ui = ctx.uiState;
  const d = ui.peerDraft;
  const name = el("input", { type: "text", maxlength: 64, value: d.name, disabled, "aria-label": t("pages.instances.editor.name"),
    placeholder: t("pages.instances.editor.name_hint") });
  name.addEventListener("input", () => { d.name = name.value; });
  const url = el("input", { type: "text", inputmode: "url", autocomplete: "off", maxlength: 300, value: d.url, disabled,
    "aria-label": t("pages.instances.editor.url"), placeholder: t("pages.instances.editor.url_hint") });
  url.addEventListener("input", () => { d.url = url.value.trim(); });
  const key = el("input", { type: "password", autocomplete: "new-password", value: d.key, disabled, "aria-label": t("pages.instances.editor.key"),
    placeholder: d.keySet ? t("pages.instances.editor.key_set") : "ntpg_…" });
  key.addEventListener("input", () => { d.key = key.value.trim(); });
  const tolerance = el("input", { type: "text", inputmode: "decimal", autocomplete: "off", maxlength: 12, value: d.tolerance, disabled,
    "aria-label": t("pages.instances.editor.tolerance"), placeholder: "1" });
  tolerance.addEventListener("input", () => { d.tolerance = tolerance.value.trim(); });
  const ntpAddress = el("input", { type: "text", autocomplete: "off", maxlength: 64, value: d.ntpAddress, disabled,
    "aria-label": t("pages.instances.editor.ntp_address"), placeholder: t("pages.instances.editor.ntp_address_hint") });
  ntpAddress.addEventListener("input", () => { d.ntpAddress = ntpAddress.value.trim(); });
  const ntsName = el("input", { type: "text", autocomplete: "off", maxlength: 253, value: d.ntsName, disabled,
    "aria-label": t("pages.instances.editor.nts_name"), placeholder: t("pages.instances.editor.nts_name_hint") });
  ntsName.addEventListener("input", () => { d.ntsName = ntsName.value.trim(); });
  const ntsNameField = fieldBlock(t("pages.instances.editor.nts_name"), "instances_nts", ntsName, t("pages.instances.editor.nts_name_note"));
  ntsNameField.hidden = !d.ntsCheck;
  const ntsText = el("span", { class: "switch-text", text: t(d.ntsCheck ? "pages.compare.on" : "pages.compare.off") });
  const ntsCheck = el("input", { type: "checkbox", role: "switch", checked: d.ntsCheck ? true : null, disabled,
    "aria-label": t("pages.instances.editor.nts_check") });
  ntsCheck.addEventListener("change", () => {
    d.ntsCheck = ntsCheck.checked;
    ntsText.textContent = t(d.ntsCheck ? "pages.compare.on" : "pages.compare.off");
    ntsNameField.hidden = !d.ntsCheck;
  });
  const save = async () => {
    const body = { name: d.name, url: d.url, tolerance_ms: d.tolerance, ntp_address: d.ntpAddress, nts_check: d.ntsCheck, nts_name: d.ntsName };
    if (d.id) body.id = d.id;
    if (d.key) body.key = d.key;
    if (ui.peerBusy) return;
    ui.peerBusy = true;
    saveButton.disabled = true;
    try {
      await apiPost("/api/peers", body);
      toast(t(d.id ? "pages.instances.saved" : "pages.instances.added"));
      ui.peerBusy = false;
      ui.peerDraft = null;
      ui.peerErrors = null;
      ctx.invalidate("peers");
      ctx.rerender();
    } catch (error) {
      ui.peerBusy = false;
      ui.peerErrors = error;   // als Meldung im Editor (Code, Ursache, „Was tun?“, Details)
      ctx.rerender();
      ctx.afterRender(() => document.querySelector("#peer-editor .notice")?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
    }
  };
  const saveButton = el("button", { type: "button", class: "button primary", disabled: disabled || ui.peerBusy ? true : null,
    text: t(d.id ? "pages.instances.editor.save" : "pages.instances.editor.create"), onclick: save });
  return card(d.id ? t("pages.instances.editor.edit", { name: d.name }) : t("pages.instances.editor.new"), { id: "peer-editor", help: "instances" },
    el("div", { class: "fields" },
      fieldBlock(t("pages.instances.editor.name"), "instances", name, t("pages.instances.editor.name_note")),
      fieldBlock(t("pages.instances.editor.url"), "instances_net", url, t("pages.instances.editor.url_note")),
      fieldBlock(t("pages.instances.editor.key"), "instances_key", key, t("pages.instances.editor.key_note")),
      fieldBlock(t("pages.instances.editor.ntp_address"), "instances_ntp", ntpAddress, t("pages.instances.editor.ntp_address_note")),
      fieldBlock(t("pages.instances.editor.tolerance"), "instances_offset", tolerance, t("pages.instances.editor.tolerance_note")),
      fieldBlock(t("pages.instances.editor.nts_check"), "instances_nts",
        el("label", { class: "switch" }, ntsCheck, el("span", { class: "switch-track", "aria-hidden": "true" }), ntsText),
        t("pages.instances.editor.nts_check_note")),
      ntsNameField),
    ui.peerErrors ? notice(ui.peerErrors, { compact: true }) : null,
    el("div", { class: "button-row" },
      saveButton,
      el("button", { type: "button", class: "button", text: t("pages.instances.editor.cancel"),
        onclick: () => { ui.peerDraft = null; ui.peerErrors = null; redrawTo(ctx, "[data-focus-key='peer-add']"); } })));
}

function emptyExplain() {
  return el("div", { class: "peer-empty" },
    el("p", { class: "empty-note", text: t("pages.instances.empty") }),
    el("p", { class: "field-help", text: t("pages.instances.empty_how") }),
    el("p", {}, el("a", { href: "#/system/einstellungen?s=api&scope=summary", text: t("pages.instances.empty_link") })));
}

// Zustand alle 10 s nachladen – nicht, solange jemand im Editor tippt oder eine Erklärung offen ist. Im verborgenen Tab
// ruht der Takt samt Bewegung; beim Zurückkehren wird gleich gefragt.
function watch(ctx, box, overview) {
  stopWatch();
  let timer = null;
  const gone = () => { if (!box.isConnected) stopWatch(); return !box.isConnected; };
  const load = () => {
    if (gone() || document.hidden || isPopoverOpen() || ctx.uiState.peerDraft) return;
    ctx.expire("peers");   // scheitert die Abfrage, bleibt der letzte Stand stehen
    ctx.data("peers", "/api/peers", 0);
  };
  const start = () => {
    clearInterval(timer);
    timer = document.hidden ? null : setInterval(load, REFRESH_SECONDS * 1000);
  };
  const onVisible = () => {
    if (gone()) return;
    start();
    if (document.hidden) stopMotion(overview); else load();
  };
  const onStatus = (event) => { if (!gone()) pulse(overview, motion.own(event.detail), motion.lit); };
  document.addEventListener("visibilitychange", onVisible);
  window.addEventListener(STATUS_EVENT, onStatus);
  stopWatch = () => {
    clearInterval(timer);
    document.removeEventListener("visibilitychange", onVisible);
    window.removeEventListener(STATUS_EVENT, onStatus);
    stopWatch = () => {};
  };
  start();
}

export function render(ctx) {
  const data = ctx.data("peers", "/api/peers", 0);
  const ui = ctx.uiState;
  const disabled = ctx.readonly ? true : null;
  const out = [];
  out.push(pageIntro(t("pages.instances.sub"), { help: "instances", title: t("pages.instances.title") }));
  const failed = data === undefined ? ctx.dataError?.("peers", "/api/peers") : null;
  if (data === undefined && !failed) {
    out.push(card(t("pages.instances.list_title"), {}, emptyState(t("pages.instances.loading"))));
    return out;
  }
  if (failed || !data) {
    const error = failed ? { endpoint: "/api/peers", method: "GET", ...failed } : { code: "UNEXPECTED_RESPONSE", endpoint: "/api/peers" };
    out.push(card(t("pages.instances.list_title"), {}, notice(error, { title: t("pages.instances.load_failed_title") })));
    return out;
  }
  if (ui.peerNotice) out.push(notice(ui.peerNotice));
  if (ctx.readonly) out.push(card("WEB_READONLY", { class: "card-alert" }, el("p", { class: "empty-note", text: t("pages.instances.readonly") })));
  const list = data.peers || [];
  const full = list.length >= ((data.limits || {}).peers || 16);
  if (newWanted(ui) !== null && !disabled && !full) {   // „?neu“: Aufgabe der Suche; Angefangenes bleibt
    ui.peerDraft = ui.peerDraft || blankDraft();
    ctx.afterRender(() => setTimeout(() => {
      document.getElementById("peer-editor")?.scrollIntoView({ block: "start" });
      document.querySelector("#peer-editor input")?.focus({ preventScroll: true });
    }, 0));
  }
  const box = list.length
    ? el("ul", { class: "peer-grid" }, list.map((peer) => peerTile(ctx, peer, disabled, data)))
    : emptyExplain();
  const fresh = motion.peers(data);
  const overview = allServersCard(data, motion, fresh);
  out.push(overview);
  out.push(card(t("pages.instances.list_title"), { help: "instances_tile",
    actions: ui.peerDraft ? null : el("button", { type: "button", class: "button primary", "data-focus-key": "peer-add", text: t("pages.instances.add"),
      disabled: disabled || full ? true : null, onclick: () => { ui.peerDraft = blankDraft(); ui.peerErrors = null; redrawTo(ctx, "#peer-editor input"); } }) }, box));
  ctx.afterRender(() => {
    watch(ctx, box, overview);
    pulse(overview, [...motion.own(ctx.status), ...fresh], motion.lit);
  });
  if (ui.peerDraft) out.push(editorCard(ctx, disabled));
  if (list.some((peer) => peer.id === ui.peerCompare?.id)) out.push(compareCard(ctx));
  out.push(sharedtime.sharedTimeCard(ctx, data));
  out.push(el("p", { class: "field-help notify-foot", text: t("pages.instances.foot", {
    time: fmtTime(serverTime()), interval: data.interval_s ?? 60, timeout: data.timeout_s ?? 5, targets: data.outbound_targets || "lan" }) }));
  return out;
}
