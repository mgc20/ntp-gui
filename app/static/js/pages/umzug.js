// Umzug auf ein neues Gerät (1.22). Drei Stellen, eine Datei:
//   exportCard()   altes Gerät: Einstellungen → Sichern – Passwort zeigen, Datei laden, was als Nächstes kommt
//   importView()   neues Gerät: #/system/einrichtung/umzug (aus dem Willkommens-Assistenten und aus „Sichern“) –
//                  Datei und Passwort, Vorschau, übernehmen
//   doneCard()     Übersicht des neuen Geräts: „Umzug fertig“, bis jemand „Erledigt“ wählt
//
// Das Passwort der Datei entsteht hier im Browser und steht nur auf dieser Seite. Passwörter und Codes gehen nur im
// Rumpf der Anfrage zum Server und nie in Adresse oder Speicher des Browsers. Jeder Fehler sagt, ob etwas geändert
// ist, und lässt Datei und Eingaben stehen: Es geht immer mit demselben Knopf weiter.
import { el, rich, apiGet, apiPost, apiTransfer, fmtDate, fmtNumber, fmtTime, isNum, serverZone } from "../util.js";
import { card, copyButton, loadingOr, toast } from "../ui.js";
import { t, has } from "../i18n.js";
import { route } from "../routes.js";
import { helpHref } from "../helpnav.js";
import { confirmRestart } from "../restartwarn.js";

export const MOVE_URL = "/api/move";
export const IMPORT_SUB = "umzug";
export const importHref = () => route("setup", IMPORT_SUB);
const ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"; // wie umzugbox.ALPHABET: ohne I, O, 0 und 1
const LENGTH = 20;
const MAGIC = "NTPGUI-UMZUG";
const APPLY_TIMEOUT_MS = 900000;
const RESTORE = () => route("settings", "", "s=sichern&f=backup");
const PASSWORD = () => route("settings", "", "s=zugang&f=auth");

// --- Passwort und Code -------------------------------------------------------------------------------------
const grouped = (text) => text.replace(/(.{5})(?=.)/g, "$1-");

/** Neues Passwort: 20 Zeichen, 100 Bit, in Fünfergruppen. */
export function newSecret(source = window.crypto) {
  return grouped([...source.getRandomValues(new Uint8Array(LENGTH))].map((byte) => ALPHABET[byte & 31]).join(""));
}

export function cleanSecret(text) {
  return String(text ?? "").replace(/[\s\-‐‑‒–—]/g, "").toUpperCase();
}

/** Satz zur Form der Eingabe, null wenn sie passt. */
export function secretProblem(text) {
  const clean = cleanSecret(text);
  if (!clean) return t("umzug.secret.missing");
  if ([...clean].some((ch) => !ALPHABET.includes(ch))) return t("umzug.secret.chars");
  return clean.length === LENGTH ? null : t("umzug.secret.length", { n: clean.length });
}

/** Satz zu einem Fehler: der eigene zum festen Grund, sonst der des Servers. */
export function failText(error) {
  if (noAnswer(error)) return t("umzug.error.network");
  const values = error?.values || {};
  const key = `umzug.error.${{ newer: values.app ? "newer_app" : "newer", apply: `apply_${values.state}` }[error?.reason] || error?.reason}`;
  return error?.reason && has(key) ? t(key, values) : error?.message || t("umzug.error.other");
}
const noAnswer = (error) => !error?.status && error?.code === "NETWORK";
/** Fehlt die Antwort auf etwas, das der Server vielleicht schon getan hat, darf niemand „Nichts wurde geändert“ sagen. */
export const lateText = (error) => (noAnswer(error) ? t("umzug.error.no_answer_yet") : failText(error));

/** Hinweis des Servers in der Sprache des Browsers. Ohne eigenen Text zum festen Grund bleibt der des Servers. */
export function noteText(item) {
  const key = `umzug.note.${item.code === "lost" ? `lost_${item.values?.what}` : item.code}`;
  return has(key) ? t(key, item.values || {}) : item.text;
}

// Feste Wörter des Servers in der Liste „Was genau?“
const VALUES = { an: "on", aus: "off", leer: "empty", "Standard bzw. Wert aus der Compose-Datei": "default" };
const valueText = (text) => (VALUES[text] ? t(`umzug.value.${VALUES[text]}`) : text);
const scopeText = (key) => (has(`settings.apikey.scope_${key.scope}`) ? t(`settings.apikey.scope_${key.scope}`) : key.scope_label);

/** Satz zur Form des NTS-Codes. Die Nummer davor ist nicht der Code. */
export function codeProblem(text, number) {
  return number && cleanSecret(text) === number ? t("umzug.nts.only_number") : secretProblem(text);
}

/** Was ist das für eine Datei? null = Umzugsdatei, sonst "backup" oder "foreign". So fällt es vor dem Hochladen auf. */
export function fileKind(bytes) {
  if ([...MAGIC].every((ch, i) => bytes[i] === ch.charCodeAt(0))) return null;
  return bytes[0] === 0x1f && bytes[1] === 0x8b ? "backup" : "foreign";
}

// --- Bausteine -----------------------------------------------------------------------------------------------
function moveState(ctx) {
  const all = ctx.uiState.umzug = ctx.uiState.umzug || {};
  all.out = all.out || {};
  all.in = all.in || {};
  return all;
}

const link = (href, text, primary = false) => el("a", { class: primary ? "button primary" : "button", href, text });
const button = (text, onclick, primary = false) => el("button", { type: "button", class: primary ? "button primary" : "button", text, onclick });
const row = (...nodes) => el("div", { class: "button-row umzug-buttons" }, nodes);
const note = (text, tone = "warn") => el("p", { class: "umzug-note", "data-tone": tone, role: tone === "crit" ? "alert" : null }, rich(text));
const locked = () => note(t("umzug.readonly"));

function command(text) {
  const code = el("code", { class: "umzug-code", text });
  return el("div", { class: "umzug-copy" }, code, copyButton(text, code));
}

// Ohne HTTPS kann jemand im Netz mitlesen. Der eigene Rechner und ein SSH-Tunnel sind sicher.
export function openLine(location = window.location) {
  return location.protocol === "http:" && !/^(localhost|127\.[\d.]+|\[::1\])$/.test(location.hostname);
}
const lineNote = () => (openLine() ? note(t("umzug.http")) : null);

// Überschrift eines Schritts. Der gedrückte Knopf ist danach weg: Der Fokus geht hierher.
function heading(ctx, st, text) {
  const id = "umzug-title";
  if (st.land) {
    st.land = false;
    ctx.afterRender(() => {
      const node = document.getElementById(id);
      node?.focus({ preventScroll: true });
      if (node && node.getBoundingClientRect().top < 0) node.scrollIntoView({ block: "center" });
    });
  }
  return el("h3", { id, class: "umzug-title", tabindex: "-1", text });
}

function step(ctx, st, name, more = {}) {
  Object.assign(st, { step: name, land: true, error: null, fieldError: null, codeError: null, percent: null }, more);
  ctx.rerender();
}

// Fehler am Feld: Fokus hinein, damit man gleich weitertippt.
function fieldFail(ctx, st, key, text, id) {
  Object.assign(st, { error: null, fieldError: null, codeError: null, [key]: text });
  ctx.rerender();
  document.getElementById(id)?.focus();
}

/** Eingabefeld mit Beschriftung und Fehler darunter; der Wert steht in st[key] und übersteht das Neuzeichnen. */
function field(st, key, id, label, error, attrs = {}) {
  const input = el("input", { type: "text", id, autocomplete: "off", spellcheck: "false", value: st[key] || "",
    "aria-invalid": error ? "true" : null, "aria-describedby": error ? `${id}-error` : null, ...attrs });
  input.addEventListener("input", () => { st[key] = input.value; });
  return el("div", { class: "umzug-field" }, el("label", { for: id, text: label }), input,
    error ? el("p", { class: "field-error", id: `${id}-error`, role: "alert", text: error }) : null);
}
const SECRET_FIELD = { class: "umzug-secret", autocapitalize: "characters" };

// Fortschritt: Prozente nur, wenn es welche gibt. st.tick zieht sie nach, ohne die Seite neu zu zeichnen.
function progress(st, text) {
  const line = el("p", { class: "umzug-progress-text" });
  const bar = el("progress", { max: "100", "aria-label": text });
  st.tick = () => {
    line.textContent = isNum(st.percent) ? `${st.percentText || text} ${fmtNumber(st.percent)} %` : text;
    bar.hidden = !isNum(st.percent);
    if (isNum(st.percent)) bar.value = st.percent;
  };
  st.tick();
  return el("div", { class: "umzug-progress" }, line, bar);
}
const onProgress = (st) => (percent) => { st.percent = percent; st.tick?.(); };

function codeHelp(number, old = false) {
  return [el("p", {}, rich(t(old ? "umzug.nts.where_old" : "umzug.nts.where", { number }))), command(`docker compose logs ntp-gui | grep "Umzugscode ${number}"`)];
}

/** Beim Verlassen der Seite mitten im Umzug nachfragen. */
export function leaveMessage(uiState) {
  return ["upload", "check", "apply"].includes(uiState?.umzug?.in?.step) ? t("umzug.leave") : null;
}

// --- Altes Gerät: Einstellungen → Sichern ----------------------------------------------------------------
function fileName(header) {
  return /filename="(ntp-gui-umzug-[\d-]+\.ntpumzug)"/.exec(header || "")?.[1] || "ntp-gui-umzug.ntpumzug";
}

function saveFile(st) {
  const save = el("a", { href: st.url, download: st.name, hidden: true });
  document.body.append(save);
  save.click();
  save.remove();
}

function closeExport(ctx, st) {
  if (st.url) URL.revokeObjectURL(st.url);
  for (const key of Object.keys(st)) delete st[key];
  ctx.rerender();
  document.getElementById("umzug-start")?.focus({ preventScroll: true });
}

async function startExport(ctx, st, withoutNts = false) {
  if (!st.current) { fieldFail(ctx, st, "fieldError", t("umzug.export.current_missing"), "umzug-current"); return; }
  step(ctx, st, "busy", { percentText: t("umzug.export.loading") });
  try {
    const { blob, header } = await apiTransfer(`${MOVE_URL}/export`, { download: true, onProgress: onProgress(st),
      body: JSON.stringify({ password: cleanSecret(st.password), current_password: st.current, ...(withoutNts ? { without_nts: true } : {}) }) });
    const number = header("X-NTPGUI-NTS") || "";
    st.url = URL.createObjectURL(blob);
    st.name = fileName(header("Content-Disposition"));
    st.nts = /^[0-9A-Z]{4}$/.test(number) ? number : null;
    st.current = "";
    saveFile(st);
    step(ctx, st, "done");
  } catch (error) {
    if (error.reason === "password_required") ctx.invalidate("move");
    step(ctx, st, "form", { land: false, ntsFailed: error.reason === "nts" });
    if (error.reason === "current_password") { st.current = ""; fieldFail(ctx, st, "fieldError", failText(error), "umzug-current"); }
    else fieldFail(ctx, st, "error", st.ntsFailed ? t("umzug.export.nts_failed") : failText(error), "umzug-load");
  }
}

function secretBox(st) {
  const code = el("code", { class: "umzug-password", text: st.password });
  return el("div", { class: "umzug-box" }, el("div", { class: "umzug-copy" }, code, copyButton(st.password, code)),
    el("p", { class: "field-help", text: t("umzug.export.password_note") }));
}

function exportForm(ctx, st) {
  const form = el("form", { class: "umzug-form" }, secretBox(st),
    field(st, "current", "umzug-current", t("umzug.export.current"), st.fieldError, { type: "password", autocomplete: "current-password" }),
    st.error ? note(st.error, "crit") : null,
    st.ntsFailed ? el("div", { class: "umzug-box" }, el("p", { text: t("umzug.nts.without_note") }),
      row(button(t("umzug.export.load_without"), () => startExport(ctx, st, true)))) : null, lineNote(),
    row(el("button", { type: "submit", class: "button primary", id: "umzug-load", text: t("umzug.export.load") }),
      button(t("umzug.cancel"), () => closeExport(ctx, st))));
  form.addEventListener("submit", (event) => { event.preventDefault(); startExport(ctx, st); });
  return [heading(ctx, st, t("umzug.export.password")), form];
}

function exportDone(ctx, st) {
  return [heading(ctx, st, t("umzug.export.saved")),
    el("p", { class: "umzug-file umzug-copy" }, el("code", { text: st.name }),
      el("button", { type: "button", class: "copy", text: t("umzug.export.save_again"), onclick: () => saveFile(st) })),
    el("p", { class: "umzug-label", text: t("umzug.export.password") }), secretBox(st),
    st.nts ? el("div", { class: "umzug-box" }, el("p", { class: "umzug-label", text: t("umzug.nts.title") }), codeHelp(st.nts, true)) : null,
    el("p", { class: "umzug-label", text: t("umzug.export.next") }),
    el("ol", { class: "umzug-steps" }, ["one", "two", "three"].map((key) => el("li", {}, rich(t(`umzug.export.steps.${key}`))))),
    el("p", { class: "field-help", text: t("umzug.export.late") }),
    row(button(t("umzug.export.finish"), () => closeExport(ctx, st), true))];
}

export function exportCard(ctx, readonly) {
  const st = moveState(ctx).out;
  const move = ctx.data("move", MOVE_URL, 30);
  let body;
  if (st.step === "done") body = exportDone(ctx, st);
  else if (st.step === "busy") body = [heading(ctx, st, t("umzug.export.title")), progress(st, t("umzug.export.creating"))];
  else if (readonly || move?.readonly) body = [locked()];
  else if (!move) body = [loadingOr(ctx, "move", MOVE_URL, t("umzug.export.title"))];
  else if (st.step === "form") body = exportForm(ctx, st);
  else {
    const start = button(t("umzug.export.start"), () => step(ctx, st, "form", { password: newSecret() }), true);
    start.id = "umzug-start";
    body = [el("div", { class: "umzug-ways" },
      el("div", { class: "umzug-way" }, el("h3", { text: t("umzug.old") }),
        el("p", { text: t(move.export ? "umzug.export.text" : "umzug.export.need_password") }),
        move.export ? start : link(PASSWORD(), t("umzug.export.set_password"), true)),
      el("div", { class: "umzug-way" }, el("h3", { text: t("umzug.new") }), el("p", { text: t("umzug.import.replaces") }),
        link(importHref(), t("umzug.import.start"))))];
  }
  return card(t("umzug.export.title"), { id: "s-umzug", class: "umzug", help: "umzug", sub: t("umzug.export.sub") }, body);
}

// --- Neues Gerät: Datei wählen, prüfen, übernehmen ----------------------------------------------------------
async function chooseFile(ctx, st, file) {
  if (!file) return;
  drop(st);
  let kind = "foreign";
  try { kind = fileKind(new Uint8Array(await file.slice(0, MAGIC.length).arrayBuffer())); } catch (error) { /* nicht lesbar */ }
  Object.assign(st, { file: kind ? null : file, reason: kind, error: kind ? t(`umzug.error.${kind}`) : null, fieldError: null });
  ctx.rerender();
  document.getElementById(kind ? "umzug-choose" : "umzug-password")?.focus();
}

// Hochgeladenes auf dem Server verwerfen; es verfällt sonst nach 15 Minuten.
function drop(st) {
  if (st.token) apiPost(`${MOVE_URL}/cancel`, { token: st.token }).catch(() => {});
  st.token = null;
}

async function checkFile(ctx, st) {
  if (!st.file) { fieldFail(ctx, st, "error", t("umzug.import.file_missing"), "umzug-choose"); return; }
  const problem = secretProblem(st.password);
  if (problem) { fieldFail(ctx, st, "fieldError", problem, "umzug-password"); return; }
  st.reason = null;
  try {
    for (let fresh = !st.token; ; fresh = true) {
      if (fresh) {
        step(ctx, st, "upload", { token: null });
        st.token = (await apiTransfer(`${MOVE_URL}/upload`, { body: st.file, type: "application/octet-stream", onProgress: onProgress(st) })).token;
      }
      step(ctx, st, "check");
      try {
        st.preview = (await apiPost(`${MOVE_URL}/open`, { token: st.token, password: cleanSecret(st.password) }, { timeout: APPLY_TIMEOUT_MS })).preview;
        break;
      } catch (error) {
        if (error.reason !== "expired" || fresh) throw error;   // liegt nicht mehr auf dem Server: einmal neu hochladen
      }
    }
    step(ctx, st, "preview", { password: "", code: "", without: false });
  } catch (error) {
    if (!["wrong", "secret"].includes(error.reason)) drop(st);
    step(ctx, st, "form", { land: false, reason: error.reason });
    if (["wrong", "secret"].includes(error.reason)) fieldFail(ctx, st, "fieldError", failText(error), "umzug-password");
    else fieldFail(ctx, st, "error", failText(error), "umzug-check");
  }
}

function leaveTo(hash) {
  window.location.replace(hash);
  window.location.reload();   // Titel, Sprache und Zwischenspeicher gehören noch zum alten Stand
}

async function applyMove(ctx, st) {
  const wanted = st.preview.nts && !st.without;
  const problem = wanted ? codeProblem(st.code, st.preview.nts.number) : null;
  if (problem) { fieldFail(ctx, st, "codeError", cleanSecret(st.code) ? problem : t("umzug.error.code_missing"), "umzug-code"); return; }
  if (!confirmRestart(ctx)) return;
  const before = (ctx.data("move", MOVE_URL, 30)?.done || {}).t || null;
  step(ctx, st, "apply");
  try {
    const body = { token: st.token };
    if (wanted) body.code = cleanSecret(st.code);
    else if (st.preview.nts) body.without_nts = true;
    const result = await apiPost(`${MOVE_URL}/apply`, body, { timeout: APPLY_TIMEOUT_MS });
    const user = result.login ? st.preview.login : null;
    ctx.uiState.umzug = { in: { step: "finished", user } };
    if (user) step(ctx, moveState(ctx).in, "finished");
    else leaveTo("#/");
  } catch (error) {
    if (["code", "code_missing"].includes(error.reason)) {
      step(ctx, st, "preview", { land: false });
      fieldFail(ctx, st, "codeError", failText(error), "umzug-code");
    } else if (error.reason === "busy") {
      step(ctx, st, "preview", { land: false });
      fieldFail(ctx, st, "error", failText(error), "umzug-apply");
    } else if (!error.status || error.status >= 500) step(ctx, st, "unknown", { before });   // die Antwort fehlt: nachsehen statt raten
    else step(ctx, st, "form", { token: null, preview: null, error: error.reason === "expired" ? t("umzug.import.expired") : failText(error) });
  }
}

async function lookAfter(ctx, st) {
  try {
    const move = await apiGet(MOVE_URL);
    if (move.done && move.done.t !== st.before) { step(ctx, st, "finished", { user: null }); leaveTo("#/"); return; }
    step(ctx, st, "form", { token: null, preview: null, error: t("umzug.import.not_applied") });
  } catch (error) {
    if (error.status === 401) { st.step = "finished"; leaveTo("#/"); return; }   // der Login des alten Geräts gilt schon
    toast(lateText(error), "crit");
  }
}

function cancelImport(ctx, st) {
  drop(st);
  ctx.uiState.umzug.in = {};
  const setup = ctx.status?.ui?.setup;
  window.location.hash = setup?.install === "fresh" && !setup.done ? route("setup") : route("settings", "", "s=sichern");
}

function importForm(ctx, st) {
  const picker = el("input", { type: "file", hidden: true, id: "umzug-file" });
  picker.addEventListener("change", () => chooseFile(ctx, st, picker.files[0]));
  const form = el("form", { class: "umzug-form" },
    el("div", { class: "umzug-field" }, el("span", { class: "umzug-label", id: "umzug-file-label", text: t("umzug.import.file") }),
      el("div", { class: "umzug-pick" },
        el("button", { type: "button", id: "umzug-choose", class: st.file ? "button" : "button primary", "aria-describedby": "umzug-file-label umzug-file-name",
          text: t(st.file ? "umzug.import.choose_other" : "umzug.import.choose"), onclick: () => picker.click() }),
        el("span", { id: "umzug-file-name", class: "umzug-name", text: st.file ? st.file.name : "" }), picker)),
    st.file ? field(st, "password", "umzug-password", t("umzug.import.password"), st.fieldError, SECRET_FIELD) : null,
    st.error ? note(st.error, "crit") : null,
    st.reason === "backup" ? row(link(RESTORE(), t("umzug.import.restore"))) : null,
    lineNote(),
    row(st.file ? el("button", { type: "submit", class: "button primary", id: "umzug-check", text: t("umzug.import.check") }) : null,
      button(t("umzug.cancel"), () => cancelImport(ctx, st))));
  form.addEventListener("submit", (event) => { event.preventDefault(); checkFile(ctx, st); });
  return [heading(ctx, st, t("umzug.import.title")),
    el("p", { text: t("umzug.import.replaces") }),
    st.file ? null : el("p", {}, rich(t("umzug.import.where"))),
    form,
    el("details", { class: "more umzug-more" }, el("summary", { text: t("umzug.import.trouble") }),
      el("p", {}, rich(t("umzug.import.lost_password"))), el("p", {}, rich(t("umzug.import.broken"))),
      el("p", {}, link(RESTORE(), t("umzug.import.restore"))))];
}

/** „heute, 14:10“ oder das ganze Datum. */
export function fileDate(unix, zone, now = Date.now() / 1000) {
  const day = (value) => fmtDate(value, { date: "numeric", time: false, zone });
  return day(unix) === day(now) ? t("umzug.import.today", { time: fmtTime(unix, false, zone) }) : fmtDate(unix, { zone });
}

/** Was mitkommt, als kurze Teile; Leeres fehlt. */
export function comesAlong(preview) {
  const counts = preview.counts || {};
  const out = ["devices", "days", "channels", "api_keys", "peers", "own_devices", "pings"].flatMap((key) => {
    const n = key === "days" ? Math.ceil(counts.days || 0) : counts[key] || 0;
    return n > 0 ? [t(`umzug.count.${key}`, { count: n, n: fmtNumber(n) })] : [];
  });
  if (preview.login) out.push(t("umzug.count.login", { user: preview.login }));
  return [t("umzug.count.settings"), ...out];
}

function envCopy(item) {
  if (!item.name || !item.value) return null;
  return command(`${item.name}: ${JSON.stringify(item.value)}`);
}

function previewView(ctx, st) {
  const p = st.preview;
  const zone = serverZone(ctx.status?.system) ? ctx.status.system : null;
  const notes = p.notes || [];
  const details = [...(p.channels || []).map((c) => `${c.name}: ${c.type}${c.host ? ` → ${c.host}` : ""}`),
    ...(p.api_keys || []).map((k) => t("umzug.import.api_key", { name: k.name, scope: scopeText(k) })),
    ...(p.security || []).map((s) => `${s.label}: ${valueText(s.before)} → ${valueText(s.after)}`)];
  const box = el("input", { type: "checkbox", id: "umzug-without", checked: Boolean(st.without) });
  box.addEventListener("change", () => { st.without = box.checked; st.codeError = null; ctx.rerender(); });
  const part = (title, ...nodes) => el("section", { class: "umzug-part" }, el("h4", { text: title }), nodes);
  return [heading(ctx, st, t("umzug.import.unchanged")),
    el("p", {}, el("strong", { text: p.title || "ntp-gui" }), ` · ${t("umzug.import.file_from", { date: fileDate(p.created, zone) })}`),
    part(t("umzug.import.comes"), el("ul", { class: "umzug-list" }, comesAlong(p).map((text) => el("li", { text }))),
      details.length ? el("details", { class: "more umzug-more" }, el("summary", { text: t("umzug.import.details") }),
        el("ul", {}, details.map((text) => el("li", { text })))) : null),
    notes.length ? part(t("umzug.import.look"), el("ul", { class: "umzug-notes" }, notes.map((item) => el("li", {}, el("span", { text: noteText(item) }), envCopy(item))))) : null,
    part(t("umzug.import.learns"), el("p", { text: t("umzug.import.position") })),
    p.nts ? part(t("umzug.nts.title"),
      st.without ? null : codeHelp(p.nts.number),
      st.without ? null : field(st, "code", "umzug-code", t("umzug.nts.code"), st.codeError, SECRET_FIELD),
      el("label", { class: "umzug-check" }, box, el("span", { text: t("umzug.nts.without") })),
      st.without ? note(t("umzug.nts.without_note")) : null) : null,
    p.login ? note(t("umzug.import.login_next", { user: p.login }), "info") : null,
    st.error ? note(st.error, "crit") : null,
    el("p", { class: "field-help", text: t("umzug.import.replaces") }),
    row(el("button", { type: "button", class: "button primary", id: "umzug-apply", text: t("umzug.import.apply"), onclick: () => applyMove(ctx, st) }),
      button(t("umzug.cancel"), () => cancelImport(ctx, st)))];
}

export function importView(ctx) {
  const st = moveState(ctx).in;
  let body;
  if (st.step === "finished") {
    body = [heading(ctx, st, t("umzug.import.applied")), st.user ? el("p", {}, rich(t("umzug.import.login_now", { user: st.user }))) : null,
      row(button(t("umzug.import.go_on"), () => leaveTo("#/"), true))];
  } else if (st.step === "upload") body = [heading(ctx, st, t("umzug.import.title")), progress(st, t("umzug.import.uploading"))];
  else if (st.step === "check") body = [heading(ctx, st, t("umzug.import.title")), progress(st, t("umzug.import.checking"))];
  else if (st.step === "apply") body = [heading(ctx, st, t("umzug.import.running")), el("p", { text: t("umzug.import.keep_on") })];
  else if (st.step === "unknown") {
    body = [heading(ctx, st, t("umzug.import.no_answer")), el("p", { text: t("umzug.import.no_answer_text") }),
      row(button(t("umzug.import.look_after"), () => lookAfter(ctx, st), true))];
  } else {
    const move = ctx.data("move", MOVE_URL, 30);
    if (!move) body = [loadingOr(ctx, "move", MOVE_URL, t("umzug.import.title"))];
    else if (move.readonly || ctx.readonly) body = [locked()];
    else body = st.step === "preview" ? previewView(ctx, st) : importForm(ctx, st);
  }
  return [card(t("umzug.export.title"), { class: "umzug", help: "umzug" }, body)];
}

/** Erste Seite des Assistenten auf einem frischen Gerät. onNew: „Neu einrichten“. */
export function welcomeCard(onNew) {
  return card(t("umzug.welcome.title"), { class: "umzug umzug-welcome" },
    el("div", { class: "umzug-ways" },
      el("div", { class: "umzug-way" }, el("h3", { text: t("umzug.welcome.fresh") }), el("p", { text: t("umzug.welcome.fresh_text") }),
        button(t("umzug.welcome.fresh_button"), onNew, true)),
      el("div", { class: "umzug-way" }, el("h3", { text: t("umzug.welcome.move") }), el("p", { text: t("umzug.welcome.move_text") }),
        link(importHref(), t("umzug.welcome.move_button")))));
}

// --- Übersicht: „Umzug fertig“ ----------------------------------------------------------------------------
async function closeCard(ctx, open) {
  if (open && !window.confirm(t("umzug.done.close_open"))) return;
  try {
    await apiPost(`${MOVE_URL}/close`, {});
    document.getElementById("main")?.focus({ preventScroll: true });
    ctx.invalidate("move");
    ctx.refresh();
  } catch (error) { toast(lateText(error), "crit"); }
}

async function retryNts(ctx, st, number) {
  const problem = codeProblem(st.code, number);
  if (problem) { fieldFail(ctx, st, "codeError", problem, "umzug-code"); return; }
  st.busy = true;
  ctx.rerender();
  try {
    const result = await apiPost(`${MOVE_URL}/nts`, { code: cleanSecret(st.code) });
    ctx.uiState.umzug.done = {};
    toast(t("umzug.done.nts_ok"));
    if (result.reload_triggered) ctx.watchReload();
    ctx.invalidate("move");
    ctx.rerender();
  } catch (error) {
    st.busy = false;
    if (error.reason === "expired" || noAnswer(error)) ctx.invalidate("move");
    fieldFail(ctx, st, "codeError", { expired: t("umzug.done.nts_gone"), nts: t("umzug.done.nts_failed") }[error.reason] || lateText(error), "umzug-code");
  }
}

function ntsRetry(ctx, done) {
  const all = moveState(ctx);
  const st = all.done = all.done || {};
  const form = el("form", { class: "umzug-box umzug-form" }, note(t("umzug.done.nts_open")), done.number ? codeHelp(done.number) : null,
    field(st, "code", "umzug-code", t("umzug.nts.code"), st.codeError, SECRET_FIELD),
    row(el("button", { type: "submit", class: "button primary", disabled: st.busy ? true : null, text: t(st.busy ? "umzug.done.nts_busy" : "umzug.again") })));
  form.addEventListener("submit", (event) => { event.preventDefault(); if (!st.busy) retryNts(ctx, st, done.number); });
  return form;
}

const isAddress = (text) => (/^\d+\.\d+\.\d+\.\d+$/.test(text) && !text.startsWith("127.")) || (text.includes(":") && text !== "::1");

/** Schritt „alte Adresse“: Satz je nachdem, ob sie bekannt ist, hier schon gilt oder wegen NTS bleiben muss. */
export function addressText(done, host = window.location.hostname) {
  const address = isAddress(done.address || "") ? done.address : "";
  if (address && host.replace(/^\[|\]$/g, "") === address) return t("umzug.done.address_here", { address });
  const first = address ? t("umzug.done.address", { address }) : t("umzug.done.address_plain");
  return `${first} ${t(done.keep_address ? "umzug.done.address_keep" : "umzug.done.address_or")}`;
}

export function doneCard(ctx, synced) {
  if (!ctx.status?.ui?.move_done || ctx.readonly) return null;
  const move = ctx.data("move", MOVE_URL, 30);
  const done = move?.done;
  if (!done) return null;
  const todo = done.todo || [];
  const extra = (item) => (["login_weak", "login_new"].includes(item.code) ? link(PASSWORD(), t("umzug.export.set_password")) : envCopy(item));
  return card(t("umzug.done.title"), { id: "umzug-fertig", class: "umzug", help: "umzug" },
    el("p", { class: "umzug-clock", "data-ok": synced ? "true" : "false" }, synced ? el("span", { "aria-hidden": "true", text: "✓ " }) : null,
      t(synced ? "umzug.done.clock_ok" : "umzug.done.clock_wait")),
    move.nts_open ? ntsRetry(ctx, done) : null,
    todo.length ? el("section", { class: "umzug-part" }, el("h3", { text: t("umzug.done.todo") }),
      el("ul", { class: "umzug-notes" }, todo.map((item) => el("li", {}, el("span", { text: noteText(item) }), extra(item))))) : null,
    el("ol", { class: "umzug-steps" },
      el("li", {}, el("span", { text: t("umzug.done.off") }), command("docker compose down"), el("span", { class: "field-help", text: t("umzug.done.off_note") })),
      el("li", {}, rich(addressText(done)), " ", el("a", { href: helpHref("umzug_address"), text: t("umzug.done.guide") }),
        done.linked ? el("p", { class: "field-help", text: t("umzug.done.linked") }) : null),
      done.channels ? el("li", {}, `${t("umzug.done.test")} `, el("a", { href: route("notify"), text: t("umzug.done.channels") })) : null,
      el("li", { text: t("umzug.done.wipe") })),
    el("p", { class: "field-help", text: t("umzug.done.double") }),
    row(button(t("umzug.done.close"), () => closeCard(ctx, move.nts_open), !move.nts_open)));
}
