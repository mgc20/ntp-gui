// Geräte → „Gerät einrichten“ (1.16): Konfigurator für Geräte, die ntp-gui als Zeitserver nutzen sollen.
// Eingaben: diese Instanz, weitere eigene Instanzen aus dem Verbund, frei eingetragene Server, gemeinsame Adresse,
// NTS (nur wenn hier aktiv), Poll-Intervall, Notfall-Quelle. Den Text baut der Server (GET /api/clients/config,
// reine Funktion ohne Netzverbindung); hier nur Anzeige, Kopieren und Herunterladen (Blob im Browser).
// Danach erkennt die Seite passiv, ob ein Gerät nach der Zeit fragt – aus der Client-Liste und der passiven
// Messung (GET /api/clients/offsets, wie die Liste unter Clients).
// Alles vom Server landet nur per textContent im DOM.
import { el, fmtDuration, isNum } from "../util.js";
import { card, infoButton, badge, toast, copyButton, emptyState } from "../ui.js";
import { t } from "../i18n.js";
import { clientHref } from "./clientdetail.js";
import { CA_FILE, fingerprintCheck } from "./ntscert.js";

export const FORMAT_IDS = ["chrony", "timesyncd", "windows", "cloudinit", "ansible", "dhcp"];
// Unterseite je Format (#/clients/einrichten/<id>, siehe SETUP_PLACES in clients.js).
const FORMAT_PLACE = { chrony: "linux", timesyncd: "linux", windows: "windows", cloudinit: "viele", ansible: "viele", dhcp: "router" };
export const configHref = (format) => `#/clients/einrichten${FORMAT_PLACE[format] ? `/${FORMAT_PLACE[format]}` : ""}`;
const POLLS = [4, 5, 6, 7, 8, 9, 10];
const NTP_STATES = ["ok", "off", "none"];   // letzte NTP-Messung eines eigenen Servers (clientconf.peer_hosts)
const NEW_SHOWN = 10;
const DEBOUNCE_MS = 400;

/** Zustand des Konfigurators (bleibt über das Neuzeichnen erhalten). Kommt die Adresse dieser Instanz erst
 * später (gespeicherte Adresse aus „Eigene Geräte“ nachgeladen), füllt sie das leere Feld und hakt
 * „Diese Instanz“ an – solange der Haken nicht von Hand gesetzt wurde (ownTouched). */
export function configState(ctx, knownIp) {
  const ui = ctx.uiState;
  if (!ui.clientconf || typeof ui.clientconf !== "object") {
    ui.clientconf = { own: Boolean(knownIp), ownAddr: knownIp || "", peers: {}, extra: "", shared: "",
      nts: false, poll: "", fallback: "", format: "chrony", device: "" };
  }
  if (!ui.clientconf.ownAddr && knownIp) {
    ui.clientconf.ownAddr = knownIp;
    if (!ui.clientconf.ownTouched) ui.clientconf.own = true;
  }
  return ui.clientconf;
}

/** Server-Liste aus dem Zustand: diese Instanz, angehakte Instanzen des Verbunds, freie Einträge. */
export function serverList(state) {
  const out = [];
  const add = (value) => {
    const text = String(value || "").trim();
    if (text && !out.includes(text)) out.push(text);
  };
  if (state.own) add(state.ownAddr);
  for (const [host, on] of Object.entries(state.peers || {})) if (on) add(host);
  for (const part of String(state.extra || "").split(/[\s,]+/)) add(part);
  return out;
}

/**
 * Meine anderen Server vorwählen: alle mit gültiger NTP-Messung, bis jemand einen Haken ändert (peersTouched), und
 * zusammen nie mehr als limit Server. Entfernte Einträge fallen aus der Auswahl. true = die Auswahl hat sich geändert.
 */
export function preselect(state, peers, limit) {
  const before = JSON.stringify(state.peers || {});
  const known = new Set(peers.map((peer) => peer.host));
  state.peers = Object.fromEntries(Object.entries(state.peers || {}).filter(([host]) => known.has(host)));
  if (!state.peersTouched) {
    // Die eigene Adresse kommt oft erst danach: Platz für sie frei lassen.
    const room = limit - (state.ownAddr || state.ownTouched ? 0 : 1);
    for (const { host, ntp } of peers) {
      if (ntp === "ok" && state.peers[host] === undefined && serverList(state).length < room) state.peers[host] = true;
    }
  }
  return JSON.stringify(state.peers) !== before;
}

/** Abfrage für GET /api/clients/config. */
export function configQuery(state, ntsAvailable) {
  const params = new URLSearchParams();
  params.set("servers", serverList(state).join(","));
  if (state.shared.trim()) params.set("shared", state.shared.trim());
  if (state.fallback.trim()) params.set("fallback", state.fallback.trim());
  if (state.nts && ntsAvailable) params.set("nts", "1");
  if (state.poll) params.set("poll", state.poll);
  return params.toString();
}

/** Text zum Herunterladen: Windows-Dateien mit CRLF. */
export function downloadText(block) {
  const code = String(block.code || "");
  return block.crlf ? code.replace(/\r?\n/g, "\r\n") : code;
}

function download(block) {
  const blob = new Blob([downloadText(block)], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = el("a", { href: url, download: block.filename || "ntp-gui.txt", hidden: true });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
  toast(t("pages.clientconf.downloaded", { name: block.filename || "ntp-gui.txt" }));
}

function field(label, help, control, note) {
  return el("label", { class: "inline-field clientconf-field" },
    el("span", {}, label, help ? infoButton(help, label) : null),
    control,
    note ? el("small", { class: "field-help", text: note }) : null);
}

function textInput(state, key, schedule, attrs = {}) {
  const input = el("input", { type: "text", value: state[key] || "", maxlength: "253", spellcheck: "false",
    autocomplete: "off", class: "mono", ...attrs });
  input.addEventListener("input", () => { state[key] = input.value; schedule(); });
  return input;
}

function checkbox(checked, label, onChange, attrs = {}) {
  const input = el("input", { type: "checkbox", checked, ...attrs });
  input.addEventListener("change", () => onChange(input.checked));
  return el("label", { class: "clientconf-check" }, input, el("span", {}, ...[].concat(label)));
}

function codeBlock(block) {
  const pre = el("pre", { class: "code", text: block.code });
  const head = el("div", { class: "snippet-head" },
    el("strong", {}, block.title, block.path ? el("span", { class: "mono client-sub", text: ` ${block.path}` }) : null),
    el("span", { class: "clientconf-actions" },
      copyButton(block.code, pre),
      el("button", { type: "button", class: "copy", text: t("pages.clientconf.download"),
        "aria-label": t("pages.clientconf.download_label", { name: block.filename || "" }),
        onclick: () => download(block) })));
  return el("div", { class: "snippet" }, head, pre);
}

function lineBlock(title, code) {
  const pre = el("pre", { class: "code", text: code });
  return el("div", { class: "snippet" }, el("div", { class: "snippet-head" }, el("strong", { text: title }),
    copyButton(code, pre)), pre);
}

const NTS_FORMATS = ["chrony", "cloudinit", "ansible"];
const CA_ON_DEVICE = `/etc/chrony/${CA_FILE}`;

/** Hinweise über den Blöcken, wenn dieser Server NTS mit einer eigenen Zertifizierungsstelle anbietet. */
export function ownCaNotes(entry, http) {
  const said = (word) => (entry.notes || []).some((note) => note.includes(word));
  if (!NTS_FORMATS.includes(entry.id)) return { above: said("NTS") ? [] : ["nts_plain"], check: false, below: [] };
  return { above: ["nts_ca"], check: Boolean(http), below: said("nocerttimecheck") ? ["nts_multi"] : ["nts_multi", "nts_no_rtc"] };
}

function formatView(entry, ownCa) {
  const extra = ownCa ? ownCaNotes(entry, window.location.protocol === "http:") : { above: [], check: false, below: [] };
  const notes = [...(entry.notes || []), ...extra.below.map((key) => t(`pages.clientconf.${key}`))];
  return el("div", { class: "clientconf-output", "data-format": entry.id },
    extra.above.map((key) => el("p", { class: "clientconf-own-ca", text: t(`pages.clientconf.${key}`) })),
    extra.check ? fingerprintCheck(CA_ON_DEVICE) : null,
    entry.blocks.length ? el("div", { class: "snippets" }, entry.blocks.map(codeBlock)) : null,
    entry.apply ? lineBlock(t("pages.clientconf.apply"), entry.apply) : null,
    entry.check ? lineBlock(t("pages.clientconf.check"), entry.check) : null,
    notes.length
      ? el("ul", { class: "clientconf-notes" }, notes.map((note) => el("li", { text: note }))) : null);
}

function formatPicker(state, formats, rerender) {
  if (formats.length < 2) return null;
  return el("div", { class: "clientconf-formats", role: "group", "aria-label": t("pages.clientconf.formats_label") },
    formats.map((fid) => el("button", { type: "button", class: "chip", text: t(`pages.clientconf.format.${fid}`),
      "aria-pressed": state.format === fid ? "true" : "false", "data-focus-key": `clientconf-format:${fid}`,
      onclick: () => { state.format = fid; rerender(); } })));
}

/** Passiv: Fragt die Adresse schon nach der Zeit? Aus status.clients und der passiven Messung.
 * nowSeconds ist die Serverzeit (status.system.time) – last_seen stammt von der Serveruhr. */
export function deviceSeen(address, clients, offsets, nowSeconds) {
  const ip = String(address || "").trim().toLowerCase();
  if (!ip) return null;
  const hit = (clients || []).find((c) => String(c.address || "").toLowerCase() === ip);
  if (hit && isNum(hit.ntp_last_rx)) return { seen: true, age: hit.ntp_last_rx };
  const mon = Object.entries(offsets || {}).find(([addr]) => addr.toLowerCase() === ip);
  if (mon && isNum(mon[1]?.last_seen) && isNum(nowSeconds)) {
    return { seen: true, age: Math.max(0, nowSeconds - mon[1].last_seen) };
  }
  if (hit || mon) return { seen: true, age: null };
  return { seen: false };
}

/** Adressen, die seit dem Öffnen des Konfigurators neu fragen. */
export function newSince(snapshot, addresses) {
  const known = new Set(snapshot || []);
  return [...new Set(addresses)].filter((a) => a && !known.has(a));
}

/** Passive Messung wie in der Client-Liste: aus /api/status, sonst eigener Endpunkt (undefined = lädt noch). */
function offsetData(ctx) {
  if (ctx.status.clientmon) return ctx.status.clientmon;
  return ctx.data("clientoffsets", "/api/clients/offsets", 10);
}

/** Momentaufnahme der bekannten Adressen – neu bei jedem Betreten der Seite (visit zählt app.js bei jedem
 * Seitenwechsel hoch), nicht beim Neuzeichnen. Ohne geladene Messung wartet sie, damit deren Geräte nicht
 * später als „neu“ erscheinen. */
export function snapshotFor(ui, addresses, ready) {
  const visit = ui.visit || 0;
  if (ui.clientconfVisit !== visit) {
    ui.clientconfVisit = visit;
    ui.clientconfSnapshot = null;
  }
  if (!Array.isArray(ui.clientconfSnapshot) && ready) ui.clientconfSnapshot = [...new Set(addresses)];
  return ui.clientconfSnapshot;
}

function seenCard(ctx, state) {
  const clients = ctx.status.clients || [];
  const mon = offsetData(ctx);
  const offsets = mon?.clients || {};
  const addresses = clients.map((c) => c.address).concat(Object.keys(offsets));
  const ui = ctx.uiState;
  const monFailed = mon === undefined && !ctx.status.clientmon
    && Boolean(ctx.dataError?.("clientoffsets", "/api/clients/offsets"));
  const snapshot = snapshotFor(ui, addresses, mon !== undefined || monFailed);
  const now = isNum(ctx.status.system?.time) ? ctx.status.system.time : null;
  const fresh = snapshot ? newSince(snapshot, addresses) : [];
  const result = el("p", { class: "clientconf-seen", "aria-live": "polite" });
  const show = () => {
    const seen = deviceSeen(state.device, clients, offsets, now);
    if (!seen) {
      result.replaceChildren(el("span", { class: "field-help", text: t("pages.clientconf.seen_hint") }));
    } else if (seen.seen) {
      result.replaceChildren(badge(t("pages.clientconf.seen_yes"), "good"), " ",
        el("span", { text: isNum(seen.age) ? t("pages.clientconf.seen_age", { age: fmtDuration(seen.age) }) : "" }), " ",
        el("a", { href: clientHref(state.device.trim()), text: t("pages.clientconf.seen_detail") }));
    } else {
      result.replaceChildren(badge(t("pages.clientconf.seen_no"), "warn"), " ",
        el("span", { class: "field-help", text: t("pages.clientconf.seen_no_text") }));
    }
  };
  const input = el("input", { type: "text", value: state.device, maxlength: "64", class: "mono", spellcheck: "false",
    autocomplete: "off", placeholder: t("pages.clientconf.device_placeholder"), "aria-label": t("pages.clientconf.device") });
  input.addEventListener("input", () => { state.device = input.value; show(); });
  show();
  return card(t("pages.clientconf.seen_title"), { help: "client_config_seen", sub: t("pages.clientconf.seen_sub") },
    field(t("pages.clientconf.device"), null, input), result,
    el("div", { class: "clientconf-new" },
      el("strong", { text: t("pages.clientconf.new_title") }),
      fresh.length
        ? el("ul", { class: "net-items" }, fresh.slice(0, NEW_SHOWN).map((address) =>
          el("li", {}, el("a", { href: clientHref(address), class: "mono", text: address }))))
        : el("p", { class: "field-help", text: t("pages.clientconf.new_none") })));
}

/** Karten des Konfigurators (#/clients/einrichten/<id>). knownIp: Adresse dieses Servers aus Sicht der Geräte (oder
 * null); opts.stored: sie stammt aus „Eigene Geräte → Adresse dieser Instanz“; opts.formats: nur diese Formate;
 * opts.title: Überschrift. */
export function renderConfigurator(ctx, knownIp, opts = {}) {
  const state = configState(ctx, knownIp);
  const formats = opts.formats?.length ? opts.formats : FORMAT_IDS;
  if (!formats.includes(state.format)) state.format = formats[0];
  const ui = ctx.uiState;
  const schedule = () => {
    clearTimeout(ui.clientconfTimer);
    ui.clientconfTimer = setTimeout(() => ctx.rerender(), DEBOUNCE_MS);
  };
  const ntsAvailable = Boolean(ui.clientconfLast?.nts?.available);
  let url = `/api/clients/config?${configQuery(state, ntsAvailable)}`;
  let data = ctx.data("clientconf", url, 60);
  if (data && preselect(state, data.peers || [], data.limits?.servers ?? 8)) {
    ui.clientconfLast = data;
    url = `/api/clients/config?${configQuery(state, ntsAvailable)}`;
    data = ctx.data("clientconf", url, 60);
  }
  const error = data === undefined ? ctx.dataError("clientconf", url) : null;
  if (data) ui.clientconfLast = data;
  const shown = data || ui.clientconfLast || null;
  const meta = shown || {};
  const peers = meta.peers || [];
  const nts = meta.nts || {};

  const ownInput = textInput(state, "ownAddr", schedule, { "aria-label": t("pages.clientconf.own_addr"),
    placeholder: t("pages.clientconf.own_placeholder") });
  const ownRow = el("div", { class: "clientconf-own" },
    checkbox(state.own, t("pages.clientconf.own"), (on) => { state.own = on; state.ownTouched = true; ctx.rerender(); }), ownInput);
  // Woher die Adresse kommt – und wo sie dauerhaft steht (eine Stelle für Konfigurator, Schnipsel und Prüfung).
  const ownSource = el("p", { class: "field-help clientconf-own-source" },
    opts.stored ? t("pages.clientconf.own_stored") : t("pages.clientconf.own_store_hint"), " ",
    el("a", { href: "#/clients?s=eigene-geraete", text: t("pages.clientconf.own_store_link") }));
  const peerRows = peers.length ? el("div", { class: "clientconf-peers" },
    el("span", { class: "field-help", text: t("pages.clientconf.peers") }),
    peers.map((peer) => checkbox(Boolean(state.peers[peer.host]),
      [peer.name ? `${peer.name} ` : "", el("span", { class: "mono client-sub", text: peer.host }), " ",
        el("span", { class: "client-sub", text: t(`pages.clientconf.ntp.${NTP_STATES.includes(peer.ntp) ? peer.ntp : "none"}`) })],
      (on) => { state.peers[peer.host] = on; state.peersTouched = true; ctx.rerender(); },
      { "data-focus-key": `clientconf-peer:${peer.host}` }))) : null;

  const pollSelect = el("select", { "aria-label": t("pages.clientconf.poll") },
    el("option", { value: "", text: t("pages.clientconf.poll_default") }),
    POLLS.map((p) => el("option", { value: String(p), text: t("pages.clientconf.poll_option", { exp: p, seconds: 2 ** p }) })));
  pollSelect.value = state.poll || "";
  pollSelect.addEventListener("change", () => { state.poll = pollSelect.value; ctx.rerender(); });

  const ntsControl = nts.available
    ? checkbox(Boolean(state.nts), t("pages.clientconf.nts_on"), (on) => {
      state.nts = on;
      // Mit NTS zählt der Name aus dem Zertifikat – IP-Adressen stehen dort meist nicht.
      if (on && nts.name && state.ownAddr === (knownIp || "")) {
        state.ownAddr = nts.name;
        if (!state.ownTouched) state.own = true;   // Adresse war unbekannt, jetzt ist sie es nicht mehr
      }
      if (!on && nts.name && state.ownAddr === nts.name && knownIp) state.ownAddr = knownIp;
      ctx.rerender();
    })
    : el("p", { class: "field-help", text: t("pages.clientconf.nts_off") });

  const inputs = el("div", { class: "clientconf-inputs" },
    el("div", { class: "clientconf-servers" },
      el("div", { class: "field-head" }, el("strong", { text: t("pages.clientconf.servers") }), " ",
        infoButton("client_config_servers", t("pages.clientconf.servers"))),
      ownRow, ownSource, peerRows,
      field(t("pages.clientconf.extra"), null, textInput(state, "extra", schedule,
        { placeholder: t("pages.clientconf.extra_placeholder"), maxlength: "1200" })),
      field(t("pages.clientconf.shared"), "client_config_shared", textInput(state, "shared", schedule,
        { placeholder: t("pages.clientconf.shared_placeholder") }))),
    el("div", { class: "clientconf-options" },
      field(t("pages.clientconf.nts"), "client_config_nts", ntsControl),
      field(t("pages.clientconf.poll"), "client_config_poll", pollSelect),
      field(t("pages.clientconf.fallback"), "client_config_fallback", textInput(state, "fallback", schedule,
        { placeholder: t("pages.clientconf.fallback_placeholder") }))));

  let output;
  if (error) {
    output = el("p", { class: "clientconf-error", role: "alert" }, badge(t("pages.clientconf.invalid"), "crit"), " ",
      el("span", { text: error.message || "" }));
  } else if (!shown) {
    output = emptyState(t("pages.clientconf.loading"));
  } else if (!serverList(state).length && !state.shared.trim()) {
    output = emptyState(t("pages.clientconf.need_server"));
  } else {
    const entry = (shown.formats || []).find((f) => f.id === state.format);
    output = entry ? formatView(entry, Boolean(state.nts && nts.available && nts.own_ca)) : emptyState(t("pages.clientconf.loading"));
  }

  return [
    card(formats.includes("dhcp") && formats.length === 1 ? t("pages.clientconf.dhcp_title") : opts.title || t("pages.clientconf.title"), { help: "client_config", sub: t("pages.clientconf.sub") },
      inputs, formatPicker(state, formats, () => ctx.rerender()),
      el("div", { class: "clientconf-result", "aria-busy": data === undefined && !error ? "true" : "false" }, output)),
    seenCard(ctx, state),
  ];
}
