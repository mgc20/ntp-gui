// Karte „GPS im Netz“ auf der GPS-Seite: Ein anderes Gerät im eigenen Netz liefert Zeit vom GPS. Drei Schritte (Gerät
// wählen, Adresse prüfen, übernehmen), in jedem genau ein hervorgehobener Knopf. Der Server prüft und schickt Kennungen
// (app/netgps.py), die Sätze stehen im Katalog unter pages.netgps.
import { el, apiPost, fmtSeconds, fmtDuration, isNum } from "../util.js";
import { card, badge, toast, copyButton, loadingOr } from "../ui.js";
import { t } from "../i18n.js";
import { route } from "../routes.js";
import { confirmRestart } from "../restartwarn.js";
import { previewBox } from "./sharedtime.js";

const API = "/api/netgps";
const DOC = "https://github.com/mgc20/ntp-gui/blob/main/docs/integrationen/gps-im-netz.md";
const REFRESH_SECONDS = 15;
export const KINDS = ["ntpgui", "chrony", "other"];
const LINKS = ["lan", "wlan"];
const TONE = { ok: "good", waiting: "info", no_gps: "warn", lost: "warn", off: "warn", server_off: "warn", unsynced: "warn", no_answer: "crit", false: "crit", loop: "crit" };
const k = (key, params) => t(`pages.netgps.${key}`, params);

function flow(ctx) {
  return ctx.uiState.netgps ||= { step: 0, kind: "ntpgui", link: "lan", address: "", server: null, pps: false, result: null, preview: null,
    busy: false, error: null, ask: null };
}

const reset = (st) => Object.assign(st, { step: 0, address: "", result: null, preview: null, error: null, ask: null });

/** Satz zu einem Fehler: eigener Text für bekannte Gründe, sonst der des Servers. */
export function failText(error) {
  const reason = error?.data?.reason;
  const key = `pages.netgps.error.${reason}`;
  const text = reason ? t(key) : key;
  if (text !== key) return text;
  return error?.status ? error.message || k("error.unknown") : k("error.offline");
}

/** Satz zum Zustand eines eingetragenen Geräts. */
export function stateText(device) {
  if (device.state === "lost") return isNum(device.age_s) ? k("state.lost", { ago: fmtDuration(device.age_s) }) : k("state.lost_plain");
  return k(`state.${device.state}`, { offset: isNum(device.offset_s) ? fmtSeconds(Math.abs(device.offset_s)) : "–", limit: device.limit_ms });
}

/** Satz zum Ergebnis der Prüfung. */
export function resultText(result) {
  if (result.code === "ok" && !result.gps) return k("result.ok_other", { ref: result.refid || "–" });
  if (result.code === "lost") return isNum(result.ref_age_s) ? k("result.lost", { ago: fmtDuration(result.ref_age_s) }) : k("result.lost_plain");
  return k(`result.${result.code}`, { offset: isNum(result.offset_s) ? fmtSeconds(Math.abs(result.offset_s)) : "–", limit: result.limit_ms });
}

/** Woher das geprüfte Gerät seine Zeit hat. */
function sourceText(result) {
  if (result.code === "lost") return k("fact.free");
  if (result.stratum > 1) return k("fact.net");
  return result.gps ? k("fact.gps") : result.refid || null;
}

/** Vollständige Adresse im eigenen Netz? chronyd liest „allow 192.168.1“ als ganzes Netz und startet mit „allow cafe“ nicht. */
export function serverAddress(text) {
  const parts = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(text)?.slice(1);
  if (parts) {
    const [a, b] = parts.map(Number);
    if (parts.some((part) => Number(part) > 255 || String(Number(part)) !== part)) return false;
    return a === 10 || (a === 172 && b >= 16 && b < 32) || (a === 192 && b === 168) || (a === 100 && b >= 64 && b < 128);
  }
  if (!/^[0-9a-f:]+$/i.test(text) || !text.includes(":")) return false;
  try {
    return !["[::]", "[::1]"].includes(new URL(`http://[${text}]/`).hostname);
  } catch (error) {
    return false;
  }
}

const docLink = (anchor) => el("p", { class: "field-help" },
  el("a", { href: `${DOC}#${anchor}`, target: "_blank", rel: "noopener noreferrer", text: k("doc") }));

const effectNotes = (effects) => (effects || []).map((key) => note(k(`effect.${key}`), "warn"));

const note = (text, tone) => el("p", { class: "ntscert-note", "data-tone": tone, text });

function button(text, focus, onclick, { primary = false, disabled = false, type = "button" } = {}) {
  return el("button", { type, class: primary ? "button primary" : "button", text, disabled: disabled || null, "data-focus-key": `netgps-${focus}`, onclick });
}

function go(ctx, step) {
  Object.assign(flow(ctx), { step, error: null, ask: null, result: null, preview: null });
  ctx.rerender();
  focusHead();
  document.getElementById("netgps")?.scrollIntoView({ block: "nearest" });
}

// Ohne Schritt und Rückfrage gibt es keine Zwischenüberschrift, dann bekommt der Kartentitel den Fokus.
function focusHead() {
  (document.getElementById("netgps-head") || document.querySelector("#netgps h2"))?.focus({ preventScroll: true });
}

async function run(ctx, body, done) {
  const st = flow(ctx);
  if (st.busy) return;
  Object.assign(st, { busy: true, error: null });
  ctx.rerender();
  try {
    done(await apiPost(API, body));
  } catch (error) {
    st.error = failText(error);
  } finally {
    st.busy = false;
    ctx.rerender();
    if (document.activeElement === document.body) focusHead();
  }
}

function check(ctx) {
  const st = flow(ctx);
  st.address = st.address.trim();
  if (!st.address) {
    st.error = k("address_missing");
    ctx.rerender();
    document.getElementById("netgps-address")?.focus();
    return;
  }
  run(ctx, { action: "check", address: st.address, kind: st.kind, link: st.link, server: st.server || "" }, (out) => {
    Object.assign(st, { step: out.device.ok ? 3 : 2, result: out.device, preview: out.preview, effects: out.effects });
  });
}

/** Ändern und Karte neu laden. */
function change(ctx, body, message) {
  if (!confirmRestart(ctx)) return;
  run(ctx, body, (out) => {
    reset(flow(ctx));
    if (out.reload_note) toast(out.reload_note, "warn");
    else toast(message);
    for (const text of out.warnings || []) toast(text, "warn");
    if (body.action === "undo") for (const key of out.effects || []) toast(k(`effect.${key}`), "warn");
    if (out.reload_triggered) ctx.watchReload();
    ctx.invalidate("settings");
    ctx.expire("netgps");
    ctx.refresh();
  });
}

/** „Mitzählen lassen“, „Nur beobachten“ und „Entfernen“ zeigen zuerst, was sich ändert. */
function ask(ctx, action, address) {
  run(ctx, { action, address, preview: true }, (out) => { flow(ctx).ask = { action, address, preview: out.preview, effects: out.effects }; });
}

function choices(name, values, current, label, choose, hint = null) {
  return el("div", { class: "autopilot-modes netgps-choices", role: "radiogroup", "aria-label": label }, values.map((value) => {
    const input = el("input", { type: "radio", name: `netgps-${name}`, value, id: `netgps-${name}-${value}`, checked: value === current,
      "data-focus-key": `netgps-${name}-${value}` });
    input.addEventListener("change", () => choose(value));
    return el("label", { class: "autopilot-mode", "data-on": value === current ? "1" : "0", for: `netgps-${name}-${value}` }, input,
      el("span", { class: "autopilot-mode-text" }, el("strong", { text: k(`${name}.${value}`) }),
        hint ? el("span", { class: "muted", text: k(`${name}.${value}_hint`) }) : null));
  }));
}

function field(id, label, value, input, extra = {}) {
  return el("div", { class: "netgps-field" }, el("label", { for: id, class: "field-label", text: label }),
    el("input", { type: "text", id, value, "data-focus-key": id, autocomplete: "off", autocapitalize: "none", spellcheck: "false",
      oninput: (event) => input(event.target.value), ...extra }));
}

const steps = (key, count) => el("ol", { class: "steps" }, Array.from({ length: count }, (_, i) => el("li", { text: k(`${key}.${i + 1}`) })));

// Der Block fürs Terminal nennt die Adresse dieses Servers. Sie steht im Feld darüber und lässt sich ändern.
function snippet(ctx, data) {
  const st = flow(ctx);
  const server = st.server ?? data.server_ip;
  const valid = serverAddress(server);
  const own = data.server_ip || data.snippets.placeholder;
  const block = (st.pps ? data.snippets.pps : data.snippets.usb).replaceAll(`allow ${own}\n`, `allow ${valid ? server : data.snippets.placeholder}\n`)
    .replace(data.snippets.comment, `# ${k("chrony.comment")}`);
  const pre = el("pre", { class: "code", text: block });
  const pps = el("input", { type: "checkbox", id: "netgps-pps", checked: st.pps, "data-focus-key": "netgps-pps" });
  pps.addEventListener("change", () => { st.pps = pps.checked; ctx.rerender(); });
  return el("div", { class: "netgps-guide" },
    steps("chrony", 2),
    field("netgps-server", k("server"), server, (value) => { st.server = value.trim(); ctx.rerender(); }, { inputmode: "text", placeholder: "192.168.1.10" }),
    el("label", { class: "netgps-check", for: "netgps-pps" }, pps, el("span", { text: k("pps") })),
    st.pps ? el("p", { class: "field-help", text: k("pps_hint") }) : null,
    valid ? el("div", { class: "snippet" }, el("div", { class: "snippet-head" }, el("strong", { text: k("terminal") }), copyButton(block, pre)), pre)
      : note(k("server_missing"), "warn"),
    valid && !st.pps ? el("p", { class: "field-help", text: k("chrony.device") }) : null,
    el("p", { class: "field-help", text: k("chrony.note") }),
    docLink("raspberry-pi-mit-chrony"));
}

function guide(ctx, data) {
  const { kind } = flow(ctx);
  if (kind === "chrony") return snippet(ctx, data);
  if (kind === "other") return el("div", { class: "netgps-guide" }, note(k("untested"), "warn"), steps("other", 3), docLink("welches-gerät"));
  return el("div", { class: "netgps-guide" }, steps("ntpgui", 4),
    el("p", { class: "field-help" }, k("ntpgui.peer"), " ", el("a", { href: route("instances", "", "neu"), text: k("ntpgui.peer_link") })),
    docLink("raspberry-pi-mit-ntp-gui"));
}

function stepOne(ctx, data) {
  const st = flow(ctx);
  return [
    el("p", { class: "field-help", text: k("cable") }),
    choices("kind", KINDS, st.kind, k("steps.1"), (value) => { st.kind = value; ctx.rerender(); }, true),
    guide(ctx, data),
    el("div", { class: "button-row netgps-buttons" },
      button(k("next"), "next", () => go(ctx, 2), { primary: true }),
      button(k("cancel"), "cancel", () => { reset(st); ctx.rerender(); })),
  ];
}

function stepTwo(ctx, data) {
  const st = flow(ctx);
  const { result } = st;
  const form = el("form", { class: "netgps-form", novalidate: true },
    field("netgps-address", k("address"), st.address, (value) => { st.address = value; },
      { inputmode: "text", placeholder: "192.168.1.30", maxlength: "253", "aria-describedby": "netgps-fixed" }),
    el("p", { class: "field-help", id: "netgps-fixed", text: k("fixed") }),
    el("span", { class: "field-label", text: k("link.label") }),
    choices("link", LINKS, st.link, k("link.label"), (value) => { st.link = value; ctx.rerender(); }),
    st.link === "wlan" ? el("p", { class: "field-help", text: k("link.wlan_hint") }) : null,
    data.server_ip ? null : [field("netgps-server", k("server_optional"), st.server || "", (value) => { st.server = value.trim(); },
      { inputmode: "text", placeholder: "192.168.1.10", maxlength: "45", "aria-describedby": "netgps-server-why" }),
    el("p", { class: "field-help", id: "netgps-server-why", text: k("server_why") })],
    result ? el("div", { class: "netgps-result", role: "alert" }, note(resultText(result), "crit")) : null,
    el("div", { class: "button-row netgps-buttons" },
      button(k(st.busy ? "checking" : result ? "again" : "check"), "check", null, { primary: true, disabled: st.busy, type: "submit" }),
      button(k("back"), "back", () => go(ctx, 1), { disabled: st.busy })));
  form.addEventListener("submit", (event) => { event.preventDefault(); check(ctx); });
  return [form];
}

const facts = (rows) => el("dl", { class: "netgps-facts" },
  rows.filter(([, value]) => value).map(([label, value]) => el("div", {}, el("dt", { text: label }), el("dd", { text: value }))));

function details(ctx, preview) {
  if (!preview) return null;
  const st = flow(ctx);
  const box = el("details", { class: "explain-more", open: st.open ? true : null }, el("summary", { text: k("preview") }), previewBox(preview));
  box.firstChild.dataset.focusKey = "netgps-preview";
  box.addEventListener("toggle", () => { st.open = box.open; });
  return box;
}

const rejected = (preview) => (preview?.notes || []).some((text) => text.startsWith("FEHLER"));

function stepThree(ctx, data) {
  const st = flow(ctx);
  const { result } = st;
  const good = !rejected(st.preview);
  return [
    el("div", { role: "status" }, note(resultText(result), result.code === "ok" ? "good" : "warn")),
    facts([[k("fact.address"), result.address], [k("fact.offset"), isNum(result.offset_s) ? fmtSeconds(Math.abs(result.offset_s)) : null],
      [k("fact.source"), sourceText(result)],
      [k("fact.stratum"), String(result.stratum)]]),
    result.code === "no_gps" && !result.loop_checked ? note(k("loop_unknown"), "warn") : null,
    good ? el("p", { text: k("start") }) : null,
    good ? effectNotes(st.effects) : null,
    good && data.hints.includes("few") ? note(k("hint.few"), "warn") : null,
    good ? details(ctx, st.preview) : null,
    good ? null : note(st.preview.notes[0], "crit"),
    good ? el("p", { class: "field-help", text: k("restart") }) : null,
    el("div", { class: "button-row netgps-buttons" },
      good ? button(k("apply"), "apply", () => change(ctx, { action: "apply", address: result.address, kind: result.kind, link: result.link, server: st.server || "" }, k("applied")),
        { primary: true, disabled: st.busy })
        : button(st.busy ? k("checking") : k("again"), "again", () => check(ctx), { primary: true, disabled: st.busy }),
      button(k("back"), "back", () => go(ctx, 2), { disabled: st.busy })),
  ];
}

function wizard(ctx, data) {
  const st = flow(ctx);
  const body = st.step === 1 ? stepOne(ctx, data) : st.step === 2 ? stepTwo(ctx, data) : stepThree(ctx, data);
  return el("div", { class: "netgps-flow" },
    el("ol", { class: "netgps-steps", "aria-label": k("steps.label") }, [1, 2, 3].map((n) => el("li", { "data-on": n === st.step ? "1" : n < st.step ? "done" : "0",
      "aria-current": n === st.step ? "step" : null }, el("span", { class: "netgps-num", "aria-hidden": "true", text: String(n) }), k(`steps.${n}`)))),
    el("h3", { id: "netgps-head", tabindex: "-1", text: k("steps.head", { n: st.step, name: k(`steps.${st.step}`) }) }),
    body);
}

function confirmBox(ctx, data, device) {
  const st = flow(ctx);
  const { action, preview, effects } = st.ask;
  const count = action === "count";
  const done = { count: "counted", observe: "observed", remove: "removed" }[action];
  return el("div", { class: "netgps-ask" },
    el("h4", { id: "netgps-head", tabindex: "-1", text: k(`ask.${action}`) }),
    el("p", { text: k(`ask.${action}_text`) }),
    effectNotes(effects),
    count ? ["few", "minsources", "nts"].filter((key) => data.hints.includes(key)).map((key) => note(k(`hint.${key}`), "warn")) : null,
    details(ctx, preview),
    el("p", { class: "field-help", text: k("restart") }),
    el("div", { class: "button-row netgps-buttons" },
      button(k(`ask.${action}_yes`), "yes", () => change(ctx, { action, address: device.address }, k(done)),
        { primary: true, disabled: st.busy || rejected(preview) }),
      button(k("cancel"), "no", () => { st.ask = null; ctx.rerender(); }, { disabled: st.busy })));
}

function deviceRow(ctx, data, device) {
  const st = flow(ctx);
  const asking = st.ask?.address === device.address;
  const open = !data.blocked && !asking && !ctx.readonly;
  return el("li", { class: "netgps-device" },
    el("div", { class: "netgps-device-head" }, el("h3", { text: k(`kind.${device.kind}`) }),
      badge(k(device.counting ? "counting" : "observing"), device.counting ? "good" : "info")),
    note(stateText(device), TONE[device.state]),
    facts([[k("fact.address"), device.address], [k("fact.link"), k(`link.${device.link}`)]]),
    device.state === "no_gps" && !device.loop_checked ? note(k("loop_unknown"), "warn") : null,
    !device.counting && !asking ? el("p", { class: "field-help",
      text: k(device.state === "server_off" ? "ready_now" : device.can_count ? "ready" : "not_ready") }) : null,
    ["ok", "waiting", "server_off"].includes(device.state) ? null : docLink("was-die-zustände-bedeuten"),
    asking ? confirmBox(ctx, data, device) : null,
    open ? el("div", { class: "button-row netgps-buttons" },
      device.can_count ? button(k("count"), `count-${device.address}`, () => ask(ctx, "count", device.address), { primary: !st.ask && !st.step, disabled: st.busy }) : null,
      device.counting ? button(k("observe"), `observe-${device.address}`, () => ask(ctx, "observe", device.address), { disabled: st.busy }) : null,
      button(k("remove"), `remove-${device.address}`, () => ask(ctx, "remove", device.address), { disabled: st.busy })) : null);
}

// Sprungziel #/gps?s=netgps (Suche, Anleitung): einmal je Hash-Wechsel hinscrollen.
function jumpHere(ctx) {
  const query = String(window.location?.hash || "").split("?")[1] || "";
  if (new URLSearchParams(query).get("s") !== "netgps" || ctx.uiState.netgpsJumped) return;
  ctx.uiState.netgpsJumped = true;
  ctx.afterRender?.(() => setTimeout(() => document.getElementById("netgps")?.scrollIntoView({ block: "start" }), 0));
}

export function netGpsCard(ctx) {
  const data = ctx.data("netgps", API, REFRESH_SECONDS);
  const options = { id: "netgps", help: "netgps", class: "netgps" };
  if (!data?.devices) return card(k("title"), options, loadingOr(ctx, "netgps", API, k("what")));
  jumpHere(ctx);
  const st = flow(ctx);
  const locked = data.blocked || (ctx.readonly ? "readonly" : null);
  const devices = data.devices;
  const full = devices.length >= data.limits.devices;
  const box = card(k("title"), options,
    el("p", { text: k("lead") }),
    devices.length ? el("ul", { class: "netgps-devices" }, devices.map((device) => deviceRow(ctx, data, device))) : null,
    devices.length && data.hints.includes("few") && !st.step && !st.ask ? note(k("hint.few"), "warn") : null,
    st.step && !locked ? wizard(ctx, data) : null,
    st.error ? el("div", { role: "alert" }, note(st.error, "crit")) : null,
    locked ? el("p", { class: "field-help", text: k(`blocked.${locked}`) }) : null,
    !locked && !st.step && !st.ask ? el("div", { class: "button-row netgps-buttons" },
      full ? null : button(k(devices.length ? "more" : "begin"), "begin", () => go(ctx, 1), { primary: !devices.length }),
      data.undo ? button(k("undo"), "undo", () => change(ctx, { action: "undo" }, k("undone")), { disabled: st.busy }) : null) : null);
  const title = box.querySelector("h2");
  title.tabIndex = -1;
  title.dataset.focusKey = "netgps-title";
  return box;
}
