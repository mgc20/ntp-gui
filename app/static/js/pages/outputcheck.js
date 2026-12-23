// Geräte → „Ausgabe vom Gerät prüfen“ (1.16): Die Ausgabe eines Bordmittel-Befehls (w32tm, timedatectl, chronyc,
// ntpq) einfügen, der Server erkennt den Typ und nennt genau einen Befund mit dem nächsten Schritt
// (POST /api/clients/outputcheck, Recht „read“). Der Text bleibt nur im Speicher dieser Seite – kein
// localStorage, der Server speichert ihn nicht. Alles vom Server landet nur per textContent im DOM.
import { t as tr } from "../i18n.js";
import { el, apiPost } from "../util.js";
import { card, infoButton } from "../ui.js";
import { configState, configHref } from "./clientconf.js";

export const MAX_BYTES = 32 * 1024;
export const ANCHOR = "ausgabe";
const TONE = { ok: "good", warn: "warn", crit: "crit", info: "muted" };
// Befehle je System – zum Kopieren auf das Gerät (feste Texte, nichts vom Server).
export const COMMANDS = [
  ["windows", ["w32tm /query /status /verbose", "w32tm /query /peers"]],
  ["systemd", ["timedatectl timesync-status", "timedatectl status"]],
  ["chrony", ["chronyc -n tracking", "chronyc -n sources"]],
  ["ntpd", ["ntpq -pn"]],
];

let state = { text: "", checked: null, busy: false, result: null, error: null };

export function byteLength(text) {
  return new TextEncoder().encode(String(text ?? "")).length;
}

// Vorprüfung im Browser (die strenge Prüfung macht der Server): null oder i18n-Schlüssel.
export function precheck(text) {
  if (!String(text ?? "").trim()) return "pages.outputcheck.empty";
  if (byteLength(text) > MAX_BYTES) return "pages.outputcheck.too_large";
  return null;
}

export async function check(ctx, text) {
  const value = String(text ?? "");
  state.text = value;
  const problem = precheck(value);
  if (problem) {
    state = { ...state, result: null, checked: null, error: tr(problem) };
    ctx.rerender();
    return;
  }
  state = { ...state, busy: true, error: null };
  ctx.rerender();
  try {
    state.result = await apiPost("/api/clients/outputcheck", { text: value });
    state.checked = value;
  } catch (error) {
    state.result = null;
    state.checked = null;
    state.error = error.message;
  }
  state.busy = false;
  ctx.rerender();
}

function resultView(ctx, result, knownIp) {
  const tone = TONE[result.level] || "muted";
  const facts = (result.facts || []).filter((f) => f && f.value !== "");
  const links = [];
  if (result.generator) {
    links.push(el("a", { href: configHref(result.generator), text: tr("pages.outputcheck.generator", {
      platform: tr(`pages.clientconf.format.${result.generator}`) }),
    onclick: () => { configState(ctx, knownIp).format = result.generator; } }));
  }
  if (result.level === "crit" || result.level === "warn") {
    links.push(el("a", { href: "#/clients/probleme?s=fehlersuche", text: tr("pages.outputcheck.troubleshoot") }));
  }
  return el("div", { class: "ts-result oc-result" },
    el("div", { class: "verdict", "data-tone": tone, role: "status" },
      el("div", { class: "verdict-label" }, el("span", { text: tr("pages.outputcheck.verdict") }),
        infoButton("output_check_verdict")),
      el("p", {}, el("strong", { text: result.title || "" })),
      el("p", { class: "oc-type", text: tr("pages.outputcheck.detected", { type: result.type_label || "?" }) }),
      result.text ? el("p", { text: result.text }) : null,
      result.next ? el("p", {}, el("strong", { text: `${tr("pages.clients.ts.next")}: ` }), result.next) : null,
      links.length ? el("p", { class: "ts-links" }, links.flatMap((link, i) => (i ? [" · ", link] : [link]))) : null),
    facts.length ? el("dl", { class: "oc-facts" }, facts.map((f) => el("div", { class: "oc-fact" },
      el("dt", { text: f.label || "" }), el("dd", { class: "mono", text: f.value })))) : null,
    result.own_known === false ? el("p", { class: "field-help", text: tr("pages.outputcheck.own_unknown") }) : null);
}

function commandList() {
  return el("div", { class: "oc-commands" },
    el("span", { class: "field-help", text: tr("pages.outputcheck.commands") }),
    el("ul", {}, COMMANDS.map(([platform, cmds]) => el("li", {},
      el("strong", { text: `${tr(`pages.outputcheck.platform.${platform}`)}: ` }),
      cmds.flatMap((cmd, i) => (i ? [", ", el("code", { text: cmd })] : [el("code", { text: cmd })]))))));
}

// Sprungziel #/clients?s=ausgabe (führt zu #/clients/probleme; Hinweis in der Fehlersuche): einmal je Hash-Wechsel hinscrollen.
function jumpHere(ctx) {
  const query = String(window.location?.hash || "").split("?")[1] || "";
  if (new URLSearchParams(query).get("s") !== ANCHOR || ctx.uiState.scrolled) return;
  ctx.uiState.scrolled = true;
  ctx.afterRender(() => setTimeout(() => {
    const node = document.getElementById("ausgabe-pruefen");
    if (!node) return;
    node.scrollIntoView({ block: "start" });
    node.querySelector("textarea")?.focus({ preventScroll: true });
  }, 0));
}

export function outputCheckCard(ctx, knownIp) {
  jumpHere(ctx);
  const area = el("textarea", { rows: "8", class: "mono oc-text", spellcheck: "false", autocomplete: "off",
    "aria-label": tr("pages.outputcheck.input_label"), placeholder: tr("pages.outputcheck.placeholder"),
    "data-focus-key": "outputcheck-text",
    oninput: (event) => { state.text = event.target.value; } });
  area.value = state.text;
  const submit = el("button", { type: "submit", class: "button primary", disabled: state.busy || null,
    text: state.busy ? tr("pages.clients.ts.busy") : tr("pages.outputcheck.run") });
  const clear = el("button", { type: "button", class: "button", disabled: state.busy || null,
    text: tr("pages.outputcheck.clear"),
    onclick: () => { state = { text: "", checked: null, busy: false, result: null, error: null }; ctx.rerender(); } });
  const form = el("form", { class: "oc-form", onsubmit: (event) => { event.preventDefault(); check(ctx, area.value); } },
    area, el("div", { class: "oc-actions" }, submit, clear));
  // Ergebnis nur zum Text im Feld – wer etwas anderes einfügt, sieht kein altes Ergebnis.
  const matches = state.result && state.checked !== null && state.text === state.checked;
  return card(tr("pages.outputcheck.title"), { help: "output_check", id: "ausgabe-pruefen",
    sub: tr("pages.outputcheck.sub") },
    commandList(), form,
    state.error ? el("p", { class: "field-error", role: "alert", text: state.error }) : null,
    matches ? resultView(ctx, state.result, knownIp) : null);
}

// Für Tests: Zustand zurücksetzen bzw. lesen.
export function _reset() { state = { text: "", checked: null, busy: false, result: null, error: null }; }
export function _state() { return state; }
