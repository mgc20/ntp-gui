import { el, rich, STATUS_EVENT, apiPost, apiGet, apiUpload, logout, storageGet, storageSet, fmtNumber, fmtDate as fmtDateTime, fmtZoned, serverZone, isNum, failureTime } from "../util.js";
import { mergeSources, sameValue, settingValue } from "../settingsmerge.js";
import { aloneNote, confirmRestart } from "../restartwarn.js";
import { card, infoButton, badge, kv, emptyState, errorState, loadingOr, toast, copyButton, isPopoverOpen, notice } from "../ui.js";
import { t, has, language, setLanguage, LANGUAGES } from "../i18n.js";
import { HELP } from "../help.js";
import { route } from "../routes.js";
import { heartbeatRows, heartbeatError, mqttRows, mqttError } from "./notify.js";
import { certBlock, forget as forgetCert } from "./ntscert.js";
import { exportCard } from "./umzug.js";
import { enabledFrom, STORAGE_KEY as TAB_STATE_KEY, CHANGE_EVENT as TAB_STATE_EVENT } from "../tabstate.js";

export const live = false; // nicht bei jedem Refresh neu aufbauen – Eingaben bleiben stehen

// Vorlagen für Zeitquellen – feste Liste im Code (auch im Willkommens-Assistenten, pages/setup.js).
export const PRESETS = [
  ["PTB (NTS)", [["server", "ptbtime1.ptb.de", true], ["server", "ptbtime2.ptb.de", true], ["server", "ptbtime3.ptb.de", true]]],
  ["Cloudflare (NTS)", [["server", "time.cloudflare.com", true]]],
  ["Netnod (NTS)", [["server", "nts.netnod.se", true]]],
  ["de.pool.ntp.org", [["pool", "de.pool.ntp.org", false]]],
  ["pool.ntp.org", [["pool", "pool.ntp.org", false]]],
];

/** Quellenliste plus Vorlage: vorhandene Einträge bleiben, nur fehlende Server kommen hinten dazu. */
export function withPreset(items, entries) {
  const next = JSON.parse(JSON.stringify(items || []));
  for (const [type, host, nts] of entries) {
    if (!next.some((r) => r.host === host)) next.push({ type, host, nts, prefer: false, noselect: false, options: "" });
  }
  return next;
}

// ⓘ neben einzelnen Feldern: verweist auf die ausführliche Erklärung in der Hilfe.
// Die sichtbare Zeile unter jedem Feld („hint“) und der Rest im ⓘ („more“) kommen vom Server (Schema).
export const FIELD_HELP = {
  ntp_sources: "source_type", ntp_minsources: "minsources", leapsectz: "leap_source", leapseclist: "leap_source",
  serve_unsynced: "island", local_stratum: "island", local_orphan: "local_orphan",
  shared_time_place: "shared_time", shared_time_servers: "shared_time", ntp_ratelimit: "ratelimit",
  ntp_hw_timestamp: "timestamping",
  nts_nocerttimecheck: "nocerttimecheck", nts_server_enable: "nts_server",
  nts_own_ca: "nts_own_ca", nts_server_cert: "nts_server_files", nts_server_key: "nts_server_files",
  nts_server_name: "nts_server_name", nts_server_port: "nts_server_name",
  gps_enable: "gps", gps_offset: "gps_recalibrate", gps_delay: "gps_delay", gps_select: "gps_role",
  gps_pps_device: "pps",
  ptp_enable: "ptp_vs_ntp", ptp_interface: "ptp_requirements", ptp_mode: "grandmaster", ptp_domain: "ptp_domain",
  ptp_transport: "ptp_transport", ptp_profile: "ptp_profile", ptp_time_stamping: "timestamping",
  ptp_clock_class: "clock_class", ptp_alarm_ns: "ptp_events", phc2sys_enable: "phc2sys", phc_refclock: "phc",
  gps_autocal: "autocal_mode", gps_autocal_max_step_ms: "autocal_step", gps_autocal_min_hours: "autocal_window",
  clientmon_enable: "clientmon", clients_alarm_ms: "clients_alarm", clients_rdns: "client_rdns",
  clients_new_device_alarm: "clients_new_device", notify_lan_addresses: "notify_lan_addresses",
  web_title: "web_title", federation_title: "federation_summary", web_refresh_seconds: "web_refresh", history_interval: "history_interval",
  notify_dashboard_url: "notify_link",
  temp_sensor: "temp_sensor", clock_public: "clock_public", autopilot_mode: "autopilot", update_check: "update_check", backup_nightly: "backup_nightly",
  metrics_group_names: "metrics_privacy", ready_max_error_ms: "readyz",
  heartbeat_url: "heartbeat", heartbeat_interval: "heartbeat_mode", heartbeat_mode: "heartbeat_mode",
  mqtt_enable: "mqtt", mqtt_url: "mqtt_security", mqtt_user: "mqtt_security", mqtt_password: "mqtt_security",
  mqtt_ca_file: "mqtt_security", mqtt_prefix: "mqtt_topics", mqtt_interval: "mqtt_topics", mqtt_events: "mqtt_topics",
  mqtt_discovery: "mqtt_topics",
  trusted_proxies: "trusted_proxies", web_allowed_hosts: "allowed_hosts",
  dns_mode: "dns_modes", dns_servers: "dns_upstreams", dns_dot: "dns_modes", dns_doh: "dns_modes",
  dns_pin: "dns_pin", dns_fallback: "dns_fallback",
  gps_device: "hw_device_path", allow_networks: "allow_networks", gps_show_position: "gps_show_position",
};

// Sprache des Dashboards: keine Server-Einstellung, sondern je Browser (i18n.js, localStorage).
function languageRow() {
  const select = el("select", { id: "f-ui-language" }, LANGUAGES.map((l) =>
    el("option", { value: l.code, selected: l.code === language() ? true : null, text: l.label })));
  select.addEventListener("change", () => { setLanguage(select.value); });
  return el("div", { class: "fields" }, el("div", { class: "field", id: "row-ui-language" },
    el("div", { class: "field-head" },
      el("span", { class: "field-label" }, el("label", { for: "f-ui-language", text: t("settings.language.label") }), " ",
        infoButton("ui_language", t("settings.language.label"),
          { title: t("settings.language.label"), text: t("settings.language.note_more") }))),
    select,
    el("p", { class: "field-help", text: t("settings.language.note") })));
}

// 1.13: Zustand im Browser-Tab (Favicon-Ampel, Zahl der Hinweise im Titel) – wie die Sprache nur in diesem Browser.
// Wirkt sofort (Ereignis an app.js), ohne Speichern; auch für die Vollbild-Uhr im selben Browser.
function tabStateRow() {
  const on = enabledFrom(storageGet(TAB_STATE_KEY, true));
  const input = el("input", { type: "checkbox", id: "f-ui-tabstate", checked: on, role: "switch" });
  const text = el("span", { class: "switch-text", text: on ? t("settings.tabstate.on") : t("settings.tabstate.off") });
  input.addEventListener("change", () => {
    storageSet(TAB_STATE_KEY, input.checked);
    text.textContent = input.checked ? t("settings.tabstate.on") : t("settings.tabstate.off");
    window.dispatchEvent(new Event(TAB_STATE_EVENT));
  });
  return el("div", { class: "fields" }, el("div", { class: "field", id: "row-ui-tabstate" },
    el("div", { class: "field-head" },
      el("span", { class: "field-label" }, el("label", { for: "f-ui-tabstate", text: t("settings.tabstate.label") }), " ",
        infoButton("ui_tabstate", t("settings.tabstate.label"),
          { title: t("settings.tabstate.label"), text: t("settings.tabstate.note_more") }))),
    el("label", { class: "switch" }, input, el("span", { class: "switch-track", "aria-hidden": "true" }), text),
    el("p", { class: "field-help", text: t("settings.tabstate.note") })));
}

// Datum und Uhrzeit, ohne Wert „nie“.
function dateOrNever(unix) {
  return fmtDateTime(unix, { empty: "nie" });
}

// Update-Hinweise: was die Migration der Einstellungen geändert hat und warum.
function notesCard(ctx, notes, readonly) {
  if (!notes || !notes.length) return null;
  const ack = async () => {
    try {
      await apiPost("/api/settings/notes/ack", {});
      ctx.invalidate("settings");
      ctx.rerender();
    } catch (error) { toast(error.message, "crit"); }
  };
  return card("Was sich beim Update geändert hat", { help: "settings_notes", class: "card-alert",
    actions: readonly ? null : el("button", { type: "button", class: "button", text: "Gelesen", onclick: ack }) },
  el("ul", { class: "update-notes" }, notes.map((note) => el("li", {},
    el("strong", { text: note.title }), el("p", {}, rich(note.text))))));
}

// Liste der Schlüssel. „Zuletzt benutzt“ ändert sich, während die Seite offen ist –
// deshalb tauscht ein Zeitgeber nur diese Liste aus (die Seite selbst baut sich
// nicht neu auf, damit Eingaben stehen bleiben).
const KEYS_REFRESH_SECONDS = 30;
let keysTimer = null;

function keyListNodes(ctx, keys, disabled) {
  if (keys === undefined) return [emptyState("Schlüssel werden geladen …")];
  if (!keys || !keys.keys || !keys.keys.length) return [emptyState("Noch keine Schlüssel angelegt.")];
  // Ohne Passwort konnte jeder im Netz Schlüssel anlegen: Nach dem Setzen eines Passworts zur Prüfung zeigen.
  const review = Boolean(keys.auth_enabled);
  const open = review ? keys.keys.filter((key) => key.open_mode) : [];
  const keep = async (key) => {
    try {
      await apiPost("/api/apikeys/keep", { id: key.id });
      toast("Behalten");
      ctx.invalidate("apikeys");
      ctx.rerender();
    } catch (error) { toast(error.message, "crit"); }
  };
  const revoke = async (key) => {
    if (!window.confirm(`Schlüssel „${key.name}“ widerrufen? Programme, die ihn nutzen, bekommen danach keinen Zugriff mehr.`)) return;
    try {
      await apiPost("/api/apikeys/revoke", { id: key.id });
      toast("Widerrufen");
      ctx.invalidate("apikeys");
      ctx.rerender();
    } catch (error) { toast(error.message, "crit"); }
  };
  const flagged = (key) => review && key.open_mode;
  return [open.length ? el("p", { class: "apikey-review", role: "status" }, rich(
    `**${open.length === 1 ? "1 Schlüssel wurde" : `${open.length} Schlüssel wurden`} angelegt, als das Dashboard noch ohne Passwort offen war.** `
    + "Das kann jedes Gerät im Netz gewesen sein. Behalte nur, was du selbst angelegt hast, und widerrufe den Rest.")) : null,
  el("ul", { class: "apikey-list" }, keys.keys.map((key) => el("li", { class: "apikey" },
    el("div", { class: "apikey-main" },
      el("strong", { text: key.name }), " ", badge(scopeLabel(key.scope, key.scope_label), SCOPES_WARN.includes(key.scope) ? "warn" : "info"),
      flagged(key) ? badge("ohne Passwort angelegt", "warn") : null,
      el("span", { class: "mono muted", text: ` ntpg_${key.id}…` })),
    kv([["Angelegt", dateOrNever(key.created), "api_keys"], ["Zuletzt benutzt", dateOrNever(key.last_used), "api_key_used"]]),
    el("div", { class: "button-row" },
      flagged(key) ? el("button", { type: "button", class: "button", text: "Behalten", disabled, onclick: () => keep(key) }) : null,
      el("button", { type: "button", class: "button", text: "Widerrufen", disabled, onclick: () => revoke(key) })))))];
}

// Rechte der API-Schlüssel – Auswahlfeld und Badge nennen dasselbe Recht gleich (i18n, wie apikeys.SCOPES).
const API_KEY_SCOPES = ["read", "admin", "clock", "summary", "check", "backup"];
// Enge Rechte mit eigener Erklärung unter der Auswahl (settings.apikey.scope_<recht>_note).
const SCOPES_WITH_NOTE = ["summary", "check", "backup"];
// Rechte, die viel lesen oder ändern dürfen – in der Liste als Warnung markiert.
const SCOPES_WARN = ["admin", "backup"];
function scopeLabel(scope, fallback) {
  return API_KEY_SCOPES.includes(scope) && has(`settings.apikey.scope_${scope}`)
    ? t(`settings.apikey.scope_${scope}`) : (fallback || scope);
}

function watchKeys(ctx, box, disabled) {
  clearInterval(keysTimer);
  keysTimer = setInterval(async () => {
    if (!box.isConnected) { clearInterval(keysTimer); keysTimer = null; return; }
    if (document.hidden || isPopoverOpen() || box.contains(document.activeElement)) return;
    try {
      const fresh = await apiGet("/api/apikeys");
      if (box.isConnected) box.replaceChildren(...keyListNodes(ctx, fresh, disabled));
    } catch (error) { /* nächster Versuch beim nächsten Takt */ }
  }, KEYS_REFRESH_SECONDS * 1000);
}

// Eingaben für Passwort und neuen Schlüssel: nur im Arbeitsspeicher, damit ein Neuzeichnen durch nachgeladene Daten
// sie nicht leert. left() vergisst sie beim Verlassen der Seite.
function accessForm(ui) {
  ui.access = ui.access || {};
  return ui.access;
}

export function left(uiState) {
  if (uiState) uiState.access = null;
  forgetCert(uiState);
}

// API-Schlüssel anlegen, auflisten, widerrufen + Instanz-Kennung.
function apiCard(ctx, readonly, auth) {
  const ui = ctx.uiState;
  const keys = ctx.data("apikeys", "/api/apikeys", KEYS_REFRESH_SECONDS);
  const inst = ctx.data("instance", "/api/v1/instance", 0);
  const disabled = readonly ? true : null;
  const body = [];
  if (!auth.enabled) {
    body.push(emptyState("Noch ist **kein Passwort** gesetzt. Dashboard und API sind im LAN offen. "
      + "Schlüssel brauchst du erst, wenn du oben ein Passwort setzt."));
  }
  if (ui.newKey) {
    const token = ui.newKey.token;
    body.push(el("div", { class: "apikey-new", role: "status" },
      el("div", { class: "apikey-new-head" }, el("strong", { text: `Neuer Schlüssel „${ui.newKey.name}“` }), infoButton("api_key_token", "Neuer Schlüssel")),
      el("p", { class: "muted", text: "Jetzt kopieren: Er wird nur dieses eine Mal angezeigt." }),
      el("div", { class: "apikey-token" },
        el("code", { class: "mono", text: token }),
        copyButton(token)),
      el("button", { type: "button", class: "button", text: "Ich habe ihn gespeichert",
        onclick: () => { ui.newKey = null; ctx.rerender(); } })));
  }
  const form = accessForm(ui);
  const name = el("input", { type: "text", maxlength: 64, value: form.keyName || "", placeholder: "z. B. Home Assistant", "aria-label": "Name des Schlüssels", disabled });
  const scope = el("select", { "aria-label": "Recht", disabled },
    ...API_KEY_SCOPES.map((value) => el("option", { value, text: scopeLabel(value) })));
  // Erklärung zum gewählten Recht – die engen Rechte „summary“ (eigene andere Instanzen), „check“ (Monitoring)
  // und „backup“ (Sicherung abholen) dürfen nur ihre Endpunkte; was genau, steht direkt unter der Auswahl.
  const scopeNote = el("p", { class: "field-help apikey-scope-note", id: "apikey-scope-note", hidden: true });
  const showScopeNote = (value) => {
    const key = `settings.apikey.scope_${value}_note`;
    scopeNote.hidden = !SCOPES_WITH_NOTE.includes(value);
    scopeNote.textContent = scopeNote.hidden ? "" : t(key);
  };
  scope.setAttribute("aria-describedby", "apikey-scope-note");
  scope.addEventListener("change", () => showScopeNote(scope.value));
  scope.value = form.keyScope || scopeFromQuery(hashQuery()) || API_KEY_SCOPES[0];
  showScopeNote(scope.value);
  name.addEventListener("input", () => { form.keyName = name.value; });
  scope.addEventListener("change", () => { form.keyScope = scope.value; });
  const create = async () => {
    if (ui.keyBusy) return;   // Doppelklick: sonst entstünde ein zweiter Schlüssel, dessen Token niemand sieht
    ui.keyBusy = true;
    createButton.disabled = true;
    try {
      const result = await apiPost("/api/apikeys", { name: name.value, scope: scope.value });
      ui.newKey = { token: result.token, name: result.name };
      form.keyName = "";
      form.keyScope = "";
      ctx.invalidate("apikeys");
    } catch (error) { toast(error.message, "crit"); }
    ui.keyBusy = false;
    ctx.rerender();
  };
  const createButton = el("button", { type: "button", class: "button primary", text: "Schlüssel anlegen",
    disabled: disabled || ui.keyBusy ? true : null, onclick: create });
  body.push(el("div", { class: "auth-form" },
    el("label", {}, el("span", { text: "Name" }), name),
    el("label", {}, el("span", {}, "Recht ", infoButton("api_key_scope", "Recht")), scope),
    createButton));
  body.push(scopeNote);
  const keyBox = el("div", { class: "apikey-box" }, keyListNodes(ctx, keys, disabled));
  body.push(keyBox);
  ctx.afterRender(() => watchKeys(ctx, keyBox, disabled));
  body.push(el("p", { class: "field-help" }, rich("Alle Endpunkte mit nötigem Recht: `GET /api/v1`. "
    + "Beispiel: `curl -H \"Authorization: Bearer ntpg_…\" http://<server>:8080/api/v1/status`"), " ", infoButton("api_v1", "Versionierte API")));

  const rotate = async () => {
    if (!window.confirm("Neue Kennung für diesen Server erzeugen? Die alte wird verworfen.")) return;
    try {
      await apiPost("/api/instance/rotate", {});
      toast("Neue Kennung erzeugt");
      ctx.invalidate("instance");
      ctx.rerender();
    } catch (error) { toast(error.message, "crit"); }
  };
  const instanceRow = el("div", { class: "instance-row" },
    kv([["Server-Kennung", inst ? el("code", { class: "mono", text: inst.instance_id }) : "–", "instance_id"],
      ["Seit", inst ? dateOrNever(inst.since) : "–", "instance_id"]]),
    el("button", { type: "button", class: "button", text: "Neu erzeugen", disabled, onclick: rotate }));
  return card("API-Schlüssel und Kennung", { id: "s-api", help: "api_keys",
    sub: "Für Skripte und Programme: Schlüssel statt Passwort. Jeden kannst du einzeln widerrufen." },
  body, el("h3", { class: "subhead", text: "Dieser Server" }), instanceRow);
}

// DNS für ntp-gui: Zustand des Weiterleiters (Stand beim Laden der Seite).
const DNS_STATE = {
  system: ["System-DNS, keine eigenen Server", "muted"],
  starting: ["läuft, wartet auf die erste Anfrage", "info"],
  ok: ["läuft, eigene Server antworten", "good"],
  fallback: ["System-DNS springt ein", "warn"],
  failing: ["keine Auflösung", "crit"],
  down: ["nicht gestartet", "crit"],
};
const RESOLV_STATE = {
  local: ["zeigt auf 127.0.0.1", "good"],
  system: ["System-DNS", "muted"],
  readonly: ["schreibgeschützt", "warn"],
  error: ["Fehler", "crit"],
};

function fmtAgo(unix) {
  if (typeof unix !== "number" || !Number.isFinite(unix)) return "nie";
  const age = Math.max(0, Date.now() / 1000 - unix);
  return age < 90 ? `vor ${Math.round(age)} s` : age < 5400 ? `vor ${Math.round(age / 60)} min` : dateOrNever(unix);
}

// Update-Hinweis: nur Zustand anzeigen; ein-/ausschalten über das Feld „update_check“ darunter.
const RELEASE_LINK = /^https:\/\/github\.com\/mgc20\/ntp-gui\/releases(\/tag\/v[0-9A-Za-z.-]+)?$/;
const README_LINK = /^https:\/\/github\.com\/mgc20\/ntp-gui#[a-z0-9-]+$/;

// 1.15: übersprungene Versionen – Zahl, Achtung-Zeilen je Version und die README-Abschnitte.
function skippedNodes(skipped) {
  const count = Number(skipped?.count) || 0;
  const notes = (Array.isArray(skipped?.notes) ? skipped.notes : [])
    .filter((n) => n && typeof n.version === "string" && typeof n.note === "string");
  const links = (Array.isArray(skipped?.links) ? skipped.links : [])
    .filter((l) => l && typeof l.label === "string" && README_LINK.test(l.url || ""));
  return el("div", { class: "update-skipped" },
    el("span", { text: count ? t(skipped.more ? "update_note.skipped_more" : "update_note.skipped", { count })
      : t("update_note.skipped_none") }),
    links.length ? el("span", { class: "update-skipped-links" }, " · ",
      ...links.flatMap((l, i) => [i ? " · " : null,
        el("a", { href: l.url, target: "_blank", rel: "noopener noreferrer", text: l.label })])) : null,
    notes.length ? el("ul", { class: "update-skipped-notes", "aria-label": t("update_note.attention_label") },
      notes.map((n) => el("li", {}, el("strong", { text: `${n.version}: ` }), n.note))) : null);
}

function updateStatus(upd) {
  if (!upd || !upd.enabled) return null;
  const latest = upd.latest || null;
  const link = latest && RELEASE_LINK.test(latest.url || "") ? latest.url : null;
  const latestValue = !latest ? "noch nicht geprüft"
    : el("span", {},
      `${latest.version}${latest.title ? ` – ${latest.title}` : ""} `,
      upd.available ? badge(upd.attention ? "neuer · Achtung beim Update" : "neuer", upd.attention ? "warn" : "info")
        : badge("aktuell", "good"),
      link ? el("a", { href: link, target: "_blank", rel: "noopener noreferrer", class: "update-link", text: " Release-Notizen →" }) : null);
  const rows = [
    ["Installiert", upd.current_valid ? upd.current : `${upd.current || "unbekannt"} (keine Versionsnummer)`, "update_current"],
    ["Neueste auf GitHub", latestValue, "update_latest"],
    upd.skipped ? [t("update_note.skipped_label"), skippedNodes(upd.skipped), "update_skipped"] : null,
    ["Letzte Prüfung", upd.last_attempt ? `${fmtAgo(upd.last_attempt)}${upd.error ? "" : " · ok"}` : "noch keine", "update_last"],
    ["Nächste Prüfung", typeof upd.next_check === "number" ? dateOrNever(upd.next_check) : "–", "update_next"],
  ];
  return el("div", { class: "update-status" },
    el("h3", { class: "mini-head" }, "Update-Hinweis ", infoButton("update_check", "Update-Hinweis")),
    kv(rows),
    upd.error ? el("p", { class: "field-error", role: "alert", text: `Letzte Prüfung gescheitert: ${upd.error}` }) : null);
}

// Zeitwächter-Ping: Zustand aus /api/status (ohne Adresse); steht direkt unter dem Feld heartbeat_url.
function heartbeatStatus(hb) {
  if (!hb || !hb.enabled) return null;
  return el("div", { class: "heartbeat-status" },
    el("h3", { class: "mini-head" }, `${t("pages.heartbeat.title")} `, infoButton("heartbeat", t("pages.heartbeat.title"))),
    kv(heartbeatRows(hb)),
    heartbeatError(hb),
    el("p", { class: "field-help" }, el("a", { href: "#/system/benachrichtigungen", text: t("pages.heartbeat.notify_link") })));
}

// MQTT: Zustand aus /api/status (ohne Broker und Zugangsdaten); steht direkt unter dem Schalter mqtt_enable.
function mqttStatus(m) {
  if (!m || !m.enabled) return null;
  return el("div", { class: "heartbeat-status" },
    el("h3", { class: "mini-head" }, `${t("pages.mqtt.title")} `, infoButton("mqtt_status", t("pages.mqtt.title"))),
    kv(mqttRows(m)),
    mqttError(m),
    el("p", { class: "field-help" }, el("a", { href: "#/system/benachrichtigungen", text: t("pages.mqtt.notify_link") })));
}

// Zustandsblöcke unter einzelnen Feldern (Zeitwächter, MQTT): Die Seite wird nicht bei jedem Refresh neu
// aufgebaut (live = false). Kommt /api/status erst nach dem Aufbau oder ändert er sich, zieht ein Platzhalter
// den Block nach – ohne die Eingaben anzufassen. Offene Erklärungen und der Fokus im Block bleiben unberührt.
const STATUS_SLOTS = {
  heartbeat_url: (status) => heartbeatStatus(status?.heartbeat),
  mqtt_enable: (status) => mqttStatus(status?.mqtt),
};

// Erweiterte Felder, die sichtbar werden, sobald ihr Schalter an ist (z. B. der Broker zu „MQTT an eigenen
// Broker“) – auch wenn sie selbst noch auf dem Standard stehen.
const REVEAL_WITH = { mqtt_url: "mqtt_enable" };

function fillStatusSlot(slot, status) {
  const node = STATUS_SLOTS[slot.dataset.statusSlot]?.(status);
  slot.replaceChildren(...(node ? [node] : []));
}

export function statusSlot(key, status) {
  const slot = el("div", { class: "status-slot", dataset: { statusSlot: key } });
  fillStatusSlot(slot, status);
  return slot;
}

export function refreshStatusSlots(status, root = document) {
  if (isPopoverOpen()) return;
  for (const slot of root.querySelectorAll("[data-status-slot]")) {
    if (slot.contains(document.activeElement)) continue;
    fillStatusSlot(slot, status);
  }
}

window.addEventListener(STATUS_EVENT, (event) => refreshStatusSlots(event.detail));

function dnsStatus(ctx, dns) {
  if (dns === undefined) return loadingOr(ctx, "dns", "/api/dns", "den Zustand");
  if (!dns) return emptyState("Zustand nicht verfügbar.");
  const [stateText, stateTone] = DNS_STATE[dns.state] || ["unklar", "warn"];
  const resolv = dns.resolv || {};
  const [resolvText, resolvTone] = RESOLV_STATE[resolv.state] || [dns.effective_mode === "system" ? "System-DNS" : "unbekannt", "muted"];
  const stats = dns.stats || {};
  const ups = Array.isArray(dns.upstreams) ? dns.upstreams : [];
  const rows = [
    ["Aktiver Modus", dns.effective_label || dns.effective_mode || "–", "dns_modes"],
    ["Zustand", badge(stateText, stateTone), "dns_state"],
    dns.effective_mode !== "system" ? ["resolv.conf", el("span", {}, badge(resolvText, resolvTone),
      resolv.message ? el("span", { class: "muted", text: ` ${resolv.message}` }) : null), "dns_resolv"] : null,
    dns.effective_mode !== "system" ? ["System-DNS als Ersatz", !dns.fallback_enabled ? "aus"
      : (dns.fallback_servers || []).length ? `an (${dns.fallback_servers.join(", ")})` : "an, aber kein System-DNS bekannt", "dns_fallback"] : null,
    dns.running ? ["Anfragen", `${stats.queries ?? 0} · Cache ${stats.cache_hits ?? 0} · per System-DNS ${stats.fallback ?? 0}`
      + ` · ohne Antwort ${stats.servfail ?? 0}`, "dns_counts"] : null,
    dns.effective_mode !== "system" && dns.running ? ["Letzte erfolgreiche Auflösung",
      typeof dns.last_success === "number" ? fmtAgo(dns.last_success) : "noch keine", "dns_last_ok"] : null,
    dns.effective_mode !== "system" && dns.running ? ["Erreichbar", `${dns.reachable ?? 0} von ${ups.length} Servern`
      + (typeof stats.health_last === "number" ? ` · zuletzt geprüft ${fmtAgo(stats.health_last)}` : ""), "dns_reachable"] : null,
  ];
  return el("div", { class: "dns-status" },
    kv(rows),
    dns.error ? el("p", { class: "field-error", role: "alert", text: dns.error }) : null,
    (dns.warnings || []).map((w) => el("p", { class: "field-error", text: w })),
    dns.nts_note ? el("p", { class: "card-sub" }, el("span", { text: dns.nts_note }), infoButton("dns_nts", "NTS und DNS")) : null,
    ups.length ? el("div", {},
      el("h3", { class: "mini-head" }, "Eigene Server ", infoButton("dns_upstreams", "Eigene Server")),
      el("ul", { class: "svc-list" }, ups.map((u) => {
        const down = typeof u.down_until === "number" && u.down_until * 1000 > Date.now();
        const tone = down ? "warn" : u.ok ? "good" : u.fail ? "warn" : "muted";
        return el("li", { class: "svc", "data-tone": tone },
          el("span", { class: "svc-dot", "aria-hidden": "true" }),
          el("span", { class: "svc-name mono", text: u.label }),
          badge(down ? "übersprungen" : u.ok ? "antwortet" : u.fail ? "Fehler" : "noch nicht gefragt", tone),
          el("span", { class: "svc-message", text: `${u.ok} ok · ${u.fail} Fehler · zuletzt ok ${fmtAgo(u.last_ok)}`
            + (typeof u.rtt_ms === "number" ? ` · ${fmtNumber(u.rtt_ms, 1, { group: false })} ms` : "")
            + (u.last_error ? ` · letzter Fehler (${fmtAgo(u.last_error_t)}): ${u.last_error}` : "") }));
      }))) : null);
}

// --- Sichern und wiederherstellen (1.6, T5) ---------------------------------------------------------
// Herunterladen ist ein Link (GET /api/backup); Wiederherstellen in zwei Schritten: Datei hochladen →
// Vorschau vom Server (prüft alles, ändert nichts) → „Übernehmen“ mit Rückfrage.
function backupDate(ctx, unix) {
  if (!isNum(unix)) return "–";
  const sys = ctx.status?.system || null;
  return fmtZoned(unix, serverZone(sys) ? sys : null, { day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit" });
}

function plural(n, one, other) {
  return `${fmtNumber(n)} ${n === 1 ? one : other}`;
}

function fmtSize(bytes) {
  if (!isNum(bytes)) return "–";
  return bytes >= 1024 * 1024 ? `${fmtNumber(bytes / (1024 * 1024), 1)} MiB` : `${fmtNumber(Math.max(1, Math.round(bytes / 1024)))} KiB`;
}

function backupPreview(ctx, preview) {
  const history = preview.history || {};
  const cal = preview.calibration || {};
  const channels = preview.channels || {};
  const setts = preview.settings || {};
  const reenter = [
    ...(setts.reenter || []).map((item) => `Einstellung „${item.label}“`),
    ...(channels.reenter || []).map((item) => `Kanal „${item.name}“ (${item.type}): ${item.what}`),
    ...((preview.peers || {}).note ? [preview.peers.note] : []),
    ...((preview.pings || {}).note ? [preview.pings.note] : []),
    ...((preview.devices_own || {}).note ? [preview.devices_own.note] : []),
  ];
  const days = isNum(history.days) ? history.days : 0;
  const items = channels.items || [];
  const removed = channels.removed || [];
  const replaced = channels.replaced || [];
  const security = setts.security || [];
  const changes = setts.changes || [];
  const dropped = cal.dropped || [];
  const channelText = (item) => {
    if (item.dropped) return `${item.type} → ${item.host}: wird nicht übernommen (${item.dropped})`;
    const parts = [`${item.type} → ${item.host}`, item.known ? "vorhanden" : "neu"];
    parts.push(item.enabled ? "bleibt eingeschaltet" : "wird ausgeschaltet übernommen");
    if (item.reenter) parts.push(`neu einzugeben: ${item.reenter}`);
    return parts.join(" · ");
  };
  return el("div", { class: "backup-preview" },
    kv([
      ["Sicherung vom", `${backupDate(ctx, preview.created)}${preview.version ? ` · ntp-gui ${preview.version}` : ""}`
        + (preview.schema?.migrated ? " · ältere Version, wird umgewandelt" : ""), "backup_created"],
      ["Verlauf", `${fmtNumber(days, days < 10 ? 1 : 0)} Tage · ${plural(history.samples || 0, "Messpunkt", "Messpunkte")}`
        + (history.calendar_days ? ` · ${plural(history.calendar_days, "Tag", "Tage")} im Jahreskalender` : "")
        + (history.skipped ? ` · ${plural(history.skipped, "Messpunkt liegt", "Messpunkte liegen")} nach der Sicherung oder in der Zukunft und ${history.skipped === 1 ? "entfällt" : "entfallen"}` : ""), "backup_history"],
      ["Geräte", `${plural(preview.devices || 0, "Gerät", "Geräte")}, ${fmtNumber(preview.names || 0)} mit eigenem Namen`, "backup_devices"],
      ["Gruppen und Regeln", `${plural(preview.groups || 0, "Gruppe", "Gruppen")}, ${plural(preview.rules || 0, "Regel", "Regeln")}`, "backup_groups"],
      ["Ereignisse", fmtNumber(preview.events || 0), "backup_events"],
      ["Kalibrierung", (isNum(cal.last_change) ? `letzte Änderung ${backupDate(ctx, cal.last_change)}` : "kein Protokoll")
        + (isNum(cal.gps_offset) ? ` · GPS-Offset ${fmtNumber(cal.gps_offset, 4, { group: false })} s` : "")
        + (dropped.length ? ` · ${plural(dropped.length, "ungültiger Teil", "ungültige Teile")} verworfen` : ""), "backup_calibration"],
      ["Benachrichtigungen", `${plural(channels.count || 0, "Kanal", "Kanäle")}`
        + (items.some((item) => !item.dropped && !item.enabled) ? `, ${fmtNumber(items.filter((item) => !item.dropped && !item.enabled).length)} ausgeschaltet` : "")
        + ((channels.reenter || []).length ? `, ${fmtNumber(channels.reenter.length)} ohne Token oder Adresse, bitte neu eingeben` : "")
        + (removed.length ? `, ${plural(removed.length, "Kanal", "Kanäle")} von hier ${removed.length === 1 ? "fällt" : "fallen"} weg` : "")
        + (replaced.length ? `, ${plural(replaced.length, "Kanal", "Kanäle")} von hier ${replaced.length === 1 ? "wird" : "werden"} ersetzt` : ""), "backup_channels"],
      ["Einstellungen", `${plural(setts.count || 0, "gespeicherter Wert", "gespeicherte Werte")}`
        + (setts.restart ? " · Zeitdienste starten danach neu" : " · ohne Neustart der Zeitdienste"), "backup_settings"],
    ]),
    items.length ? el("div", { class: "backup-reenter" },
      el("p", { class: "field-help" }, el("strong", { text: "Benachrichtigungskanäle: " }), infoButton("backup_channels", "Benachrichtigungskanäle")),
      el("ul", {}, items.map((item) => el("li", {}, el("strong", { text: `${item.name}: ` }), el("span", { text: channelText(item) }))))) : null,
    removed.length ? el("div", { class: "backup-reenter" },
      el("p", { class: "field-help" }, el("strong", { text: "Diese Kanäle gibt es nur hier. Sie werden gelöscht: " }), infoButton("backup_channels", "Benachrichtigungskanäle")),
      el("ul", {}, removed.map((item) => el("li", {}, el("strong", { text: `${item.name}: ` }),
        el("span", { text: `${item.type} → ${item.host}${item.secret ? " · Token oder Adresse geht verloren, auch die automatische Sicherung davor enthält sie nicht" : ""}` }))))) : null,
    replaced.length ? el("div", { class: "backup-reenter" },
      el("p", { class: "field-help" }, el("strong", { text: "Diese Kanäle haben in der Sicherung eine andere Art oder einen anderen Server. Sie werden ersetzt: " }), infoButton("backup_channels", "Benachrichtigungskanäle")),
      el("ul", {}, replaced.map((item) => el("li", {}, el("strong", { text: `${item.name}: ` }),
        el("span", { text: `jetzt ${item.type} → ${item.host}, danach ${item.new_type} → ${item.new_host}${item.secret ? " · jetziger Token oder Adresse geht verloren, auch die automatische Sicherung davor enthält sie nicht" : ""}` }))))) : null,
    security.length ? el("div", { class: "backup-reenter" },
      el("p", { class: "field-help" }, el("strong", { text: "Diese Einstellungen für die Sicherheit ändern sich: " }), infoButton("backup_security", "Sicherheitsrelevante Einstellungen")),
      el("ul", {}, security.map((item) => el("li", { text: `${item.label}: ${item.before} → ${item.after}` })))) : null,
    changes.length ? el("div", { class: "backup-reenter" },
      el("p", { class: "field-help" }, el("strong", { text: `Weitere Einstellungen, die sich ändern (${fmtNumber(changes.length)}): ` }), infoButton("backup_changes", "Weitere Änderungen")),
      el("ul", {}, changes.map((item) => el("li", { text: `${item.label}: ${item.before} → ${item.after}` })))) : null,
    dropped.length ? el("div", { class: "backup-reenter" },
      el("p", { class: "field-help" }, el("strong", { text: "Kalibrierung, verworfen weil ungültig: " }), infoButton("backup_calibration", "Kalibrierung")),
      el("ul", {}, dropped.map((text) => el("li", { text })))) : null,
    reenter.length ? el("div", { class: "backup-reenter" },
      el("p", { class: "field-help" }, el("strong", { text: "Bitte nach dem Übernehmen neu eingeben: " }), infoButton("backup_reenter", "Bitte neu eingeben")),
      el("ul", {}, reenter.map((text) => el("li", { text })))) : null,
    (setts.skipped || []).length ? el("div", { class: "backup-reenter" },
      el("p", { class: "field-help" }, el("strong", { text: "Übersprungen (ungültig oder unbekannt): " }), infoButton("backup_settings", "Einstellungen")),
      el("ul", {}, setts.skipped.map((item) => el("li", { text: `${item.label}: ${item.why}` })))) : null,
    (setts.notes || []).length ? el("ul", { class: "backup-notes" }, setts.notes.map((text) => el("li", { text }))) : null);
}

// rows: Feldzeilen aus dem Schema, die hier stehen (Schalter „Nächtliche Sicherung“).
function backupCard(ctx, readonly, rows = []) {
  const ui = ctx.uiState;
  ui.backup = ui.backup || {};
  const state = ui.backup;
  const stored = ctx.data("backups", "/api/backup/list", 60);
  const fileInput = el("input", { type: "file", accept: ".gz,.tgz,application/gzip", hidden: true });
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    state.busy = "Prüfe die Sicherung …"; state.preview = null; state.result = null; state.error = null;
    ctx.rerender();
    try {
      const answer = await apiUpload("/api/restore/preview", file);
      state.preview = answer.preview; state.token = answer.token;
    } catch (error) {
      state.error = error.message;
    }
    state.busy = null;
    ctx.rerender();
  });
  const discard = async () => {
    const token = state.token;
    state.preview = null; state.token = null; state.error = null;
    ctx.rerender();
    if (token) { try { await apiPost("/api/restore/cancel", { token }); } catch (error) { /* verfällt ohnehin */ } }
  };
  const take = async () => {
    const restart = state.preview?.settings?.restart;
    const holdover = ctx.status?.holdover_active && restart ? " Gerade läuft ein Freilauf-Test. Der Neustart bricht ihn ab." : "";
    const alone = restart ? aloneNote(ctx) : "";
    const removed = state.preview?.channels?.removed || [];
    const replaced = state.preview?.channels?.replaced || [];
    if (!window.confirm("Die Sicherung ersetzt Einstellungen, Verlauf, Ereignisse, Geräte, Namen, Gruppen, Regeln, "
      + "Kalibrierung und Benachrichtigungskanäle. Der jetzige Stand wird vorher im Datenverzeichnis gesichert, ohne "
      + "Tokens. Kanäle mit gleicher Kennung, gleicher Art und gleichem Server behalten ihre Tokens; alle anderen "
      + "kommen ausgeschaltet"
      + (removed.length ? `; ${plural(removed.length, "Kanal", "Kanäle")}, die es nur hier gibt, ${removed.length === 1 ? "wird" : "werden"} samt Token gelöscht` : "")
      + (replaced.length ? `; ${plural(replaced.length, "Kanal", "Kanäle")} mit anderer Art oder anderem Server in der Sicherung ${replaced.length === 1 ? "wird" : "werden"} ersetzt, ${replaced.length === 1 ? "sein" : "ihr"} jetziger Token geht verloren` : "")
      + ". Das Dashboard ist dabei einige "
      + `Sekunden beschäftigt.${restart ? " Die Zeitdienste starten danach neu." : ""}${holdover}${alone} Übernehmen?`)) return;
    state.busy = "Übernehme die Sicherung … Das Dashboard ist dabei einige Sekunden beschäftigt.";
    ctx.rerender();
    try {
      const result = await apiPost("/api/restore/apply", { token: state.token }, { timeout: 600000 });
      state.result = result; state.preview = null; state.token = null;
      toast(result.reload_triggered ? "Wiederhergestellt, Zeitdienste starten neu" : "Wiederhergestellt");
      if (result.reload_triggered) ctx.watchReload();
      ctx.invalidate("settings"); ctx.invalidate("backups");
    } catch (error) {
      state.error = error.message; state.preview = null; state.token = null;
      toast(`Wiederherstellen fehlgeschlagen: ${error.message}`, "crit");
    }
    state.busy = null;
    ctx.rerender();
  };

  const body = [
    el("p", { class: "field-help export-note backup-warning" }, el("span", {}, rich("Die Sicherung **enthält Daten über Geräte "
      + "in deinem Netz** (Adressen, Namen, Verlauf). Teile sie nicht öffentlich. Nimm für Fehlerberichte das gefilterte "
      + "**Diagnosepaket**.")), infoButton("backup_privacy", "Wer die Datei sehen darf")),
    kv([
      ["Enthalten", "Einstellungen, Verlauf, Ereignisse, Geräte mit Namen, Gruppen, Regeln, Kalibrierung, Benachrichtigungskanäle", "backup_contents"],
      ["Nie enthalten", "GPS-Position, Satellitenwinkel, Passwort, API-Schlüssel, Tokens, NTS-Schlüssel", "backup_excluded"],
    ]),
    el("div", { class: "button-row" },
      el("a", { class: "button primary", href: "/api/backup", download: "", text: "Sicherung herunterladen" }),
      el("button", { type: "button", class: "button", text: "Wiederherstellen …", disabled: readonly || state.busy ? true : null,
        onclick: () => fileInput.click() }),
      infoButton("backup_restore", "Wiederherstellen"),
      fileInput),
  ];
  if (state.busy) body.push(emptyState(state.busy));
  if (state.error) body.push(el("p", { class: "field-error", role: "alert", text: state.error }));
  if (state.preview) {
    body.push(el("h3", { class: "mini-head", text: "Vorschau: Noch ist nichts geändert" }));
    body.push(backupPreview(ctx, state.preview));
    body.push(el("p", { class: "field-help" }, el("span", { text: "Beim Übernehmen ist das Dashboard einige Sekunden beschäftigt." }),
      infoButton("backup_busy", "Während der Übernahme")));
    body.push(el("div", { class: "button-row" },
      el("button", { type: "button", class: "button primary", text: "Übernehmen", disabled: readonly || state.busy ? true : null, onclick: take }),
      el("button", { type: "button", class: "button", text: "Verwerfen", onclick: discard })));
  }
  if (state.result) {
    const result = state.result;
    body.push(el("div", { class: "backup-result", role: "status" },
      el("p", {}, el("strong", { text: `Wiederhergestellt aus der Sicherung vom ${backupDate(ctx, result.created)}. ` }),
        el("span", { text: `Der vorherige Stand liegt als „${result.before}“ im Ordner „sicherungen“.` })),
      (result.reenter || []).length ? el("div", { class: "backup-reenter" },
        el("p", { class: "field-help" }, el("strong", { text: "Jetzt bitte neu eingeben: " }), infoButton("backup_reenter", "Bitte neu eingeben")),
        el("ul", {}, result.reenter.map((text) => el("li", { text })))) : null));
  }
  const list = stored?.backups || [];
  if (rows.length) body.push(el("div", { class: "fields" }, rows));
  body.push(el("h3", { class: "mini-head" }, "Gespeicherte Sicherungen ", infoButton("backup_stored", "Gespeicherte Sicherungen")));
  body.push(list.length
    ? el("ul", { class: "backup-list" }, list.map((item) => el("li", {},
      // 1.13: Ordner „vor-update-…“ enthalten die rohen Dateien samt Geheimnissen – nur im Datenverzeichnis.
      item.kind === "update" ? el("code", { text: item.name })
        : el("a", { href: `/api/backup?name=${encodeURIComponent(item.name)}`, download: "", text: item.name }),
      el("span", { class: "muted", text: ` · ${BACKUP_KIND[item.kind] || BACKUP_KIND.auto} · ${backupDate(ctx, item.t)} · ${fmtSize(item.size)}` }),
      item.kind === "update" ? el("span", { class: "muted", text: " · nur im Datenverzeichnis " }) : null,
      item.kind === "update" ? infoButton("backup_update", "Sicherung vor einem Update") : null)))
    : emptyState(stored?.nightly ? "Noch keine. Die erste nächtliche Sicherung entsteht gegen 3 Uhr."
      : "Keine. Schalte oben **Nächtliche Sicherung** ein."));
  return card("Sichern", { id: "s-backup", help: "backup",
    sub: "Eine Datei für den Notfall. Ohne Position, Passwörter und Schlüssel." }, body);
}


const BACKUP_KIND = { nightly: "nächtlich", auto: "vor einer Wiederherstellung", update: "vor einem Update" };

function clone(value) { return JSON.parse(JSON.stringify(value)); }

// --- Einstellungen 2.0 (1.6, T2) ---------------------------------------------------------------------
// Reiter im Abfrageteil (#/system/einstellungen?s=gps), mit &f=<feldschlüssel> samt Sprung zum Feld;
// frühere Sprungziele ?s=<abschnitt> (ntp, nts, dns, web, auth, api, backup …) landen im passenden Reiter.
// Suche über alle Reiter, Schalter „nur Geänderte“,
// Abzeichen nur bei geänderten Werten, klebende Speicherleiste mit Vorschau (Diff der chrony.conf/ptp4l.conf
// vom Server: POST /api/settings/preview prüft wie Speichern und schreibt nichts).
export const TABS = [
  { id: "quellen", titleKey: "settings.tab.quellen", sections: ["ntp", "nts", "dns"] },
  { id: "lan", titleKey: "settings.tab.lan", sections: ["lan"] },
  { id: "gps", titleKey: "settings.tab.gps", sections: ["gps"] },
  { id: "ptp", titleKey: "settings.tab.ptp", sections: ["ptp"] },
  { id: "zugang", titleKey: "settings.tab.zugang", sections: ["web"] },
  { id: "sichern", titleKey: "settings.tab.sichern", sections: [] },
];
const DEFAULT_TAB = TABS[0].id;
// Karten außerhalb des Schemas und ihr Reiter.
const EXTRA_TAB = { auth: "zugang", api: "zugang", env: "zugang", backup: "sichern", export: "sichern" };
// Einzelne Felder, die nicht im Reiter ihres Abschnitts stehen (Schalter beim zugehörigen Bereich).
const FIELD_TAB = { backup_nightly: "sichern" };
const own = (object, key) => Object.prototype.hasOwnProperty.call(object, key);

/** Reiter eines Abschnitts (Schema) oder einer Zusatzkarte; Unbekanntes landet im ersten Reiter. */
export function tabOf(section) {
  const tab = TABS.find((entry) => entry.sections.includes(section));
  if (tab) return tab.id;
  return own(EXTRA_TAB, section) ? EXTRA_TAB[section] : DEFAULT_TAB;
}

/** Reiter eines Felds: eigener Eintrag in FIELD_TAB, sonst der Reiter seines Abschnitts. */
export function fieldTab(field) {
  return own(FIELD_TAB, field?.key) ? FIELD_TAB[field.key] : tabOf(field?.section);
}

/** Reiter aus dem Abfrageteil („s=gps“, auch alte Sprungziele wie „s=web“). */
export function tabFromQuery(query) {
  const target = new URLSearchParams(query || "").get("s") || "";
  if (TABS.some((tab) => tab.id === target)) return target;
  return tabOf(target);
}

/** Sprungziel aus dem Abfrageteil („f=ntp_sources“): Eintrag aus searchIndex() oder null. Nur bekannte Schlüssel zählen. */
export function fieldFromQuery(query, index) {
  const key = new URLSearchParams(query || "").get("f") || "";
  return index.find((entry) => entry.id === key) || null;
}

// Adresse zum Vergleichen: ohne Groß-/Kleinschreibung und Punkt am Ende, IPv6 in der kurzen Form.
function plainHost(text) {
  const host = String(text ?? "").trim().toLowerCase().replace(/^\[|\]$/g, "").replace(/\.$/, "");
  if (!host.includes(":")) return host;
  try { return new URL(`http://[${host}]`).hostname.slice(1, -1); } catch { return host; }
}

/**
 * Zeile der Quellenliste zu einer laufenden Quelle („q=ptbtime1.ptb.de“) oder -1: kein Eintrag, mehrere oder ein Pool –
 * dessen Server kommen und gehen, einzeln ändern lassen sie sich nicht.
 */
export function sourceIndex(items, address) {
  const wanted = plainHost(address);
  const hits = wanted ? (items || []).flatMap((item, i) => (plainHost(item?.host) === wanted ? [i] : [])) : [];
  return hits.length === 1 && items[hits[0]].type !== "pool" ? hits[0] : -1;
}

/** Vorausgewähltes Recht im Schlüssel-Dialog aus dem Abfrageteil („scope=summary“, z. B. vom Link der
 * Instanzen-Seite); nur bekannte Rechte, sonst null (dann steht „read“ als erster Eintrag da). */
export function scopeFromQuery(query) {
  const scope = new URLSearchParams(query || "").get("scope") || "";
  return API_KEY_SCOPES.includes(scope) ? scope : null;
}

function hashQuery() {
  const hash = window.location.hash || "";
  const index = hash.indexOf("?");
  return index < 0 ? "" : hash.slice(index + 1);
}

// Suche: Name, Schlüssel, sichtbare Zeile, ⓘ-Text (Rest des Hilfetexts und die Erklärung aus der Hilfe),
// Umgebungsvariable und Auswahlwerte. Groß/klein und Akzente egal; jedes Wort muss vorkommen.
export function normalize(text) {
  return String(text ?? "").replace(/[*`]/g, "").toLocaleLowerCase("de").replace(/ß/g, "ss").normalize("NFKD")
    .replace(/[̀-ͯ]/g, "").replace(/\s+/g, " ").trim();
}

// nts_own_ca ist ein Feld des Schemas, hat aber statt eines Schalters den Block „Zertifikat für NTS“ (ntscert.js).
const CERT_FIELD = "nts_own_ca";
const CERT_WORDS = "Zertifizierungsstelle CA selbst erzeugen Reverse Proxy Let's Encrypt Certbot Fingerabdruck";
const EXTRA_ENTRIES = [
  { id: "ui_language", tab: "zugang", target: "row-ui-language", labelKey: "settings.language.label",
    words: "Sprache Language Deutsch English Beta" },
  { id: "ui_tabstate", tab: "zugang", target: "row-ui-tabstate", labelKey: "settings.tabstate.label",
    words: "Browser Tab Reiter Favicon Symbol Ampel Titel Zähler" },
  { id: "auth", tab: "zugang", target: "s-auth", label: "Zugang zum Dashboard", words: "Passwort Benutzer Anmeldung Schutz" },
  { id: "api", tab: "zugang", target: "s-api", label: "API-Schlüssel und Kennung",
    words: "API Schlüssel Token Bearer Instanz-Kennung Server-Kennung Skripte" },
  { id: "env", tab: "zugang", target: "s-env", label: "Nur per Umgebungsvariable", words: "Compose Umgebungsvariable" },
  { id: "umzug", tab: "sichern", target: "s-umzug", labelKey: "umzug.export.title",
    words: "Umzug umziehen neues Gerät neuer Raspberry Pi neue SD-Karte Umzugsdatei einspielen Passwörter Schlüssel mitnehmen" },
  { id: "backup", tab: "sichern", target: "s-backup", label: "Sichern",
    words: "Sicherung herunterladen wiederherstellen nächtliche Sicherung Backup" },
  { id: "export", tab: "sichern", target: "s-export", label: "Nur Einstellungen übertragen",
    words: "Exportieren Importieren JSON Datei" },
];

/** Suchindex über alle Felder (Schema vom Server) und die Karten außerhalb des Schemas. */
export function searchIndex(fields, help = {}) {
  const out = (Array.isArray(fields) ? fields : []).map((field) => {
    const info = help[FIELD_HELP[field.key]];
    const options = (field.options || []).map((option) => `${option.label} ${option.value}`).join(" ");
    const entry = {
      id: field.key, tab: fieldTab(field), section: field.section, label: field.label,
      advanced: Boolean(field.advanced), target: `row-${field.key}`,
      name: normalize(field.label), key: normalize(field.key),
      text: normalize([field.label, field.key, field.env, field.hint, field.more, field.help, options,
        info?.title, info?.text].filter(Boolean).join(" ")),
    };
    if (field.key !== CERT_FIELD) return entry;
    const label = t("nts_cert.title");
    return { ...entry, label, advanced: false, target: "s-nts-zertifikat", name: normalize(label), keys: normalize(CERT_WORDS),
      text: `${entry.text} ${normalize(`${label} ${CERT_WORDS}`)}` };
  });
  for (const entry of EXTRA_ENTRIES) {
    const label = entry.labelKey ? t(entry.labelKey) : entry.label;
    out.push({ id: entry.id, tab: entry.tab, section: null, label, advanced: false, target: entry.target,
      name: normalize(label), keys: normalize(entry.words), key: normalize(entry.id), text: normalize(`${label} ${entry.id} ${entry.words}`) });
  }
  return out;
}

// Beginnt in text ein Wort mit word? „nts“ trifft „NTS-Server“, aber nicht „Clients“.
function startsWord(text, word) {
  for (let i = (text || "").indexOf(word); i >= 0; i = text.indexOf(word, i + 1)) if (!i || !/[\p{L}\p{N}]/u.test(text[i - 1])) return true;
  return false;
}

/**
 * Rang eines Treffers, klein = gut: Wortanfang im Namen, in den Suchwörtern (keys), im Schlüssel, dann mitten im Namen,
 * Wortanfang im übrigen Text, Rest. Bei mehreren Wörtern zählt das schlechteste. Auch für die globale Suche.
 */
export function wordRank(item, words) {
  const needle = words.join(" ");
  if (item.name === needle) return -2;
  if (item.name.startsWith(needle)) return -1;
  return Math.max(...words.map((w) => (startsWord(item.name, w) ? 0 : startsWord(item.keys, w) ? 1 : startsWord(item.key, w) ? 2
    : item.name.includes(w) ? 3 : startsWord(item.text, w) ? 4 : 5)));
}

/** Treffer für eine Eingabe, beste zuerst (wordRank), sonst in Schema-Reihenfolge. */
export function search(index, query) {
  const words = normalize(query).split(" ").filter(Boolean);
  if (!words.length) return [];
  return index.map((entry, order) => ({ entry, order }))
    .filter(({ entry }) => words.every((w) => entry.text.includes(w)))
    .map((hit) => ({ ...hit, rank: wordRank(hit.entry, words) }))
    .sort((a, b) => a.rank - b.rank || a.order - b.order)
    .map((hit) => hit.entry);
}

/** Feld eines Treffers der globalen Suche beim nächsten Zeichnen zeigen (globalsearch.js); die Adresse setzt app.js. */
export function showEntry(uiState, entry) {
  const st = uiState.settings = uiState.settings || {};
  st.query = "";
  st.focus = entry.target;
  st.onlyChanged = false;
  st.showAdvanced = st.showAdvanced || {};
  if (entry.advanced && entry.section) st.showAdvanced[entry.section] = true;
}

// Verlassen der Seite (app.js: Hash-Wechsel und beforeunload) mit ungespeicherten Änderungen.
export function leaveMessage(uiState) {
  return uiState?.settings?.pending ? t("settings.leave") : null;
}

export function leave(uiState) {
  if (uiState?.settings) Object.assign(uiState.settings, { draft: {}, defaults: {}, base: {}, fieldErrors: {}, pending: 0, saveError: null });
}

// Diff-Zeile → CSS-Klasse; „−“ statt „-“ für entfernte Zeilen (lesbarer), sonst unverändert.
function diffLine(line) {
  if (line.startsWith("+++") || line.startsWith("---")) return el("span", { class: "diff-line diff-file", text: line });
  if (line.startsWith("@@")) return el("span", { class: "diff-line diff-hunk", text: line });
  if (line.startsWith("+")) return el("span", { class: "diff-line diff-add", text: line });
  if (line.startsWith("-")) return el("span", { class: "diff-line diff-del", text: `−${line.slice(1)}` });
  return el("span", { class: "diff-line diff-ctx", text: line });
}

const PREVIEW_STATUS = {
  changed: "settings.preview.changed", same: "settings.preview.same", new: "settings.preview.new",
  unused: "settings.preview.unused", custom: "settings.preview.custom",
};

export function previewFile(file) {
  const lines = Array.isArray(file.diff) ? file.diff : [];
  const added = lines.filter((l) => l.startsWith("+") && !l.startsWith("+++")).length;
  const removed = lines.filter((l) => l.startsWith("-") && !l.startsWith("---")).length;
  const status = t(PREVIEW_STATUS[file.status] || "settings.preview.changed");
  return el("section", { class: "preview-file" },
    el("h3", { class: "preview-name" }, el("code", { text: file.name }), " ",
      badge(status, file.status === "changed" || file.status === "new" ? "info" : "muted"),
      lines.length ? el("span", { class: "muted preview-count", text: ` ${t("settings.preview.lines", { added, removed })}` }) : null),
    lines.length ? el("pre", { class: "diff", tabindex: "0", "aria-label": file.name }, lines.map(diffLine)) : null,
    file.truncated ? el("p", { class: "field-help", text: t("settings.preview.truncated") }) : null);
}

export function render(ctx) {
  const schema = ctx.data("settings", "/api/settings", 0);
  const devices = ctx.data("devices", "/api/devices", 60);
  const dns = ctx.data("dns", "/api/dns", 0);
  const update = ctx.data("update", "/api/update", 60);
  if (!schema) {
    // Nach einem Serverfehler nicht endlos „Wird geladen …“: sagen, was schiefging (der Cache fragt erneut).
    const failed = ctx.dataError ? ctx.dataError("settings", "/api/settings") : null;
    return [card("Einstellungen", failed ? { class: "card-alert" } : {},
      failed ? errorState(failed, "die Einstellungen") : emptyState("Wird geladen …"))];
  }
  const ui = ctx.uiState;
  const st = ui.settings = ui.settings || {};
  st.draft = st.draft || {};
  st.defaults = st.defaults || {};
  st.base = st.base || {};   // je Entwurf der Serverwert, auf dem er aufbaut
  st.showAdvanced = st.showAdvanced || {};
  st.fieldErrors = st.fieldErrors || {};
  const readonly = schema.readonly;
  // Uhr-Profile (Uhr & Hardware → Anzeigen) und GPS im Netz (GPS-Seite) haben ihren eigenen Platz.
  const shownFields = (Array.isArray(schema.fields) ? schema.fields : []).filter((f) => f.type !== "clockprofiles" && f.type !== "netgps");
  const fields = shownFields.filter((f) => f.key !== CERT_FIELD);
  const certField = fields.length !== shownFields.length;   // fehlt auf einem älteren Server: dann auch kein Block
  const byKey = Object.fromEntries(fields.map((f) => [f.key, f]));
  const query = hashQuery();
  const index = searchIndex(shownFields, HELP);
  const wanted = fieldFromQuery(query, index);
  const tab = wanted ? wanted.tab : tabFromQuery(query);
  // Serverwert, auf dem das gezeichnete Feld beruht. save() trägt hier das Gespeicherte ein: Bis neu gezeichnet wird,
  // stünde in byKey noch der Wert von vorher.
  st.known = Object.fromEntries(fields.map((f) => [f.key, f.value]));
  const current = (key) => (key in st.draft ? st.draft[key] : st.known[key]);
  // Sprung zu einem Feld (?f=…), einmal je Aufruf der Adresse: ui.scrolled setzt app.js bei jedem Hash-Wechsel zurück.
  // Ein gewählter Suchtreffer (st.focus) geht vor.
  if (!ui.scrolled) st.sourceNote = false;
  if (wanted && !ui.scrolled && !st.focus) {
    showEntry(ui, wanted);
    const address = wanted.id === "ntp_sources" ? new URLSearchParams(query).get("q") : null;
    if (address) {
      const row = sourceIndex(current("ntp_sources"), address);
      if (row >= 0) st.focus = `src-${row}`;
      else st.sourceNote = true;
    }
  }
  // Entwürfe für Felder, die der Server nicht (mehr) kennt, zählen nicht.
  // Geheimnisse (Typ „secret“): Der Server schickt nie den Wert – ein leeres Feld heißt „behalten“, entfernen geht
  // über „auf den Standard“.
  const draftDiffers = (key) => key in st.draft && key in byKey && (byKey[key].type === "secret"
    ? st.draft[key] !== "" || Boolean(st.defaults[key]) : !sameValue(st.draft[key], st.known[key]));
  const changedKeys = () => Object.keys(st.draft).filter(draftDiffers);
  const differsFromDefault = (field) => field.type !== "secret" && !sameValue(current(field.key), field.default);
  const isChanged = (field) => differsFromDefault(field) || draftDiffers(field.key);

  // 1.5.3: Läuft ein Holdover-Test, bricht jeder Neustart von chronyd ihn ab – vorher nachfragen.
  const holdoverActive = () => Boolean(ctx.status?.holdover_active);
  // Ebenso, wenn kein anderer eigener Server bereit ist.
  const askRestart = () => confirmRestart(ctx,
    "Gerade läuft ein Freilauf-Test. Speichern startet chronyd neu und bricht ihn ab. " +
    "Das Ergebnis bis jetzt bleibt erhalten. Trotzdem speichern?");

  const metaBoxes = {};
  const tabCounts = {};
  const saveSummary = el("span", { class: "save-summary" });
  const saveBar = el("div", { class: "save-bar", role: "region", "aria-label": t("settings.savebar.label"), hidden: true },
    saveSummary,
    el("div", { class: "save-actions" },
      el("button", { type: "button", class: "button", text: t("settings.savebar.preview"), onclick: openPreview }),
      el("button", { type: "button", class: "button", text: t("settings.savebar.discard"), onclick: discard }),
      el("button", { type: "button", class: "button primary", text: t("settings.savebar.save"), disabled: readonly ? true : null,
        onclick: save })));
  let previewDialog = null;

  const updateTabCounts = (changed) => {
    for (const entry of TABS) {
      const count = changed.filter((key) => fieldTab(byKey[key]) === entry.id).length;
      const node = tabCounts[entry.id];
      if (!node) continue;
      node.hidden = count === 0;
      node.textContent = count ? String(count) : "";
    }
  };
  const updateBar = () => {
    const changed = changedKeys();
    st.pending = changed.length;
    saveBar.hidden = changed.length === 0;
    const restart = changed.some((k) => byKey[k].restart === "services");
    const parts = [t("settings.savebar.changes", { count: changed.length })];
    if (restart) parts.push(t("settings.savebar.restart"));
    if (restart && holdoverActive()) parts.push(t("settings.savebar.holdover"));
    // Nur den Text tauschen, die Knöpfe bleiben: Verliert ein Feld beim Drücken auf „Speichern“ den Fokus und
    // ändert dabei den Entwurf, müssen Drücken und Loslassen denselben Knopf treffen – sonst kommt kein Klick an.
    saveSummary.textContent = parts.join(" · ");
    updateTabCounts(changed);
  };
  const refreshMeta = (key) => { if (metaBoxes[key] && byKey[key]) metaBoxes[key].replaceChildren(...metaNodes(byKey[key])); };
  const remember = (key) => { if (!(key in st.draft)) st.base[key] = st.known[key]; };
  const forget = (key) => { for (const part of [st.draft, st.defaults, st.base]) delete part[key]; };
  // Ein Entwurf ohne Unterschied zum Server ist keiner mehr. Während des Speicherns bleibt er: Dann ist der Serverwert
  // gerade im Wechsel, und wer auf den alten Wert zurückstellt, meint das auch so.
  const dropUnchanged = () => {
    if (st.saving) return;
    for (const key of Object.keys(st.draft)) if (!draftDiffers(key)) forget(key);
  };
  dropUnchanged();
  const setDraft = (key, value) => {
    remember(key);
    st.draft[key] = value;
    delete st.defaults[key];
    delete st.fieldErrors[key];
    dropUnchanged();
    updateBar();
    refreshMeta(key);
  };
  function discard() {
    st.saveError = null;
    leave(ui);
    closePreview();
    st.refocus = { tab: true };
    ctx.rerender();
  }

  // Was die Speicherleiste schickt: geänderte Werte und Schlüssel, die auf ihren Standard zurückgehen.
  function payload() {
    const changed = changedKeys();
    return {
      changes: Object.fromEntries(changed.filter((k) => !st.defaults[k]).map((k) => [k, st.draft[k]])),
      defaults: changed.filter((k) => st.defaults[k]),
      restart: changed.some((k) => byKey[k]?.restart === "services"),
    };
  }

  // Vor dem Speichern mit dem aktuellen Stand des Servers vergleichen. Hat ein anderes Fenster dasselbe Feld geändert,
  // wird nichts überschrieben; Quellenlisten werden zusammengeführt, solange es nicht um dieselbe Quelle geht.
  async function reconcile(changes, defaults) {
    const fresh = await apiGet("/api/settings");
    const clash = [];
    let merged = false;
    for (const key of [...Object.keys(changes), ...defaults]) {
      const base = key in st.base ? st.base[key] : st.known[key];
      const now = settingValue(fresh, key);
      if (now === undefined || sameValue(base, now) || sameValue(st.draft[key], now)) continue;
      if (key in changes && byKey[key]?.type === "sources") {
        const { list, clash: same } = mergeSources(base, changes[key], now);
        if (!same) { changes[key] = list; merged = true; continue; }
        st.draft[key] = list;   // Entwurf samt der fremden Einträge zeigen, bevor er überschreibt
      }
      clash.push(key);
      st.base[key] = now;   // gesehen: erneutes Speichern überschreibt
    }
    if (!clash.length) return merged;
    ctx.put("settings", "/api/settings", fresh);
    throw Object.assign(new Error(t("settings.changed_elsewhere", { fields: clash.map((key) => byKey[key].label).join(", ") })), {
      code: "CONFLICT", status: 409, method: "POST", endpoint: "/api/settings", time: failureTime(),
      fields: Object.fromEntries(clash.map((key) => [key, t("settings.changed_elsewhere_field")])) });
  }

  async function save() {
    if (st.saving) { st.saveAgain = true; return; }   // gleich danach, sonst ginge der Klick unbemerkt verloren
    const { changes, defaults, restart } = payload();
    if (!Object.keys(changes).length && !defaults.length) return;
    if (restart && !askRestart()) return;
    st.saveError = null;
    st.saving = true;
    const sent = [...Object.keys(changes), ...defaults].map((key) => [key, clone(st.draft[key]), Boolean(st.defaults[key])]);
    try {
      const merged = await reconcile(changes, defaults);
      const result = await apiPost("/api/settings", { changes, defaults });
      const stored = await apiGet("/api/settings").catch(() => null);
      for (const [key, value, reset] of sent) {
        // So, wie ihn der Server geschrieben hat. Quellen: die eigene Liste – die fremden Einträge sind noch nicht zu sehen.
        if (byKey[key].type !== "secret") st.known[key] = stored && byKey[key].type !== "sources" ? settingValue(stored, key) : value;
        // Nur das Gesendete ist gespeichert; was inzwischen weitergetippt wurde, bleibt ein Entwurf.
        if (sameValue(st.draft[key], value) && Boolean(st.defaults[key]) === reset) forget(key);
        else if (key in st.draft) st.base[key] = st.known[key];
      }
      st.fieldErrors = {};
      updateBar();
      closePreview();
      if (merged) toast(t("settings.merged"), "warn");
      toast(result.restart ? (result.reload_triggered ? "Gespeichert, Zeitdienste starten neu" : result.reload_note) : "Gespeichert");
      for (const note of result.warnings || []) toast(note, "warn");
      if (result.reload_triggered) ctx.watchReload();
      ctx.put("settings", "/api/settings", stored || { ...schema, fields: schema.fields.map((f) => (f.key in st.known ? { ...f, value: st.known[f.key] } : f)) });
      if (!stored) { ctx.expire("settings"); ctx.rerender(); }   // neu zeichnen fragt noch einmal
      ctx.refresh();
    } catch (error) {
      st.saveAgain = false;
      st.fieldErrors = error.fields || {};
      // 1.14: Meldung mit Code, Ursache, „Was tun?“ und Details über dem Reiter statt einer flüchtigen Einblendung.
      st.saveError = error;
      closePreview();
      ctx.rerender();
      ctx.afterRender(() => document.querySelector(".settings-save-notice")?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
    } finally {
      st.saving = false;
      dropUnchanged();
    }
    if (st.saveAgain) { st.saveAgain = false; await save(); }
  }

  function closePreview() {
    if (previewDialog?.open) previewDialog.close();
  }

  async function openPreview() {
    const { changes, defaults, restart } = payload();
    if (!Object.keys(changes).length && !defaults.length) return;
    const content = el("div", { class: "preview-body", "aria-live": "polite" }, emptyState(t("settings.preview.loading")));
    previewDialog?.remove();
    const dialog = el("dialog", { class: "preview-dialog", "aria-labelledby": "preview-title" },
      el("div", { class: "preview-head" },
        el("h2", { id: "preview-title", text: t("settings.preview.title") }),
        el("button", { type: "button", class: "icon-button", "aria-label": t("settings.preview.close"), text: "✕",
          onclick: () => dialog.close() })),
      content,
      el("div", { class: "preview-actions" },
        el("button", { type: "button", class: "button", text: t("settings.preview.close"), onclick: () => dialog.close() }),
        el("button", { type: "button", class: "button primary", text: t("settings.savebar.save"), disabled: readonly ? true : null,
          onclick: save })));
    dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener("close", () => { dialog.remove(); if (previewDialog === dialog) previewDialog = null; });
    previewDialog = dialog;
    document.body.append(dialog);
    dialog.showModal();
    try {
      const result = await apiPost("/api/settings/preview", { changes, defaults });
      const files = Array.isArray(result.files) ? result.files : [];
      const touched = files.some((file) => file.status === "changed" || file.status === "new");
      // Natives replaceChildren macht aus null den Text „null“ – leere Teile vorher weglassen.
      content.replaceChildren(...[
        // Beide Dateien gleich: Werte wie GPS-Gerät, Baudrate, DNS-Modus oder phc2sys-Optionen wirken trotzdem –
        // über den Neustart der Zeitdienste. „Nur im Dashboard“ stimmt nur ohne solche Änderungen.
        touched ? null : el("p", { class: "preview-none", text: t(restart ? "settings.preview.none_restart" : "settings.preview.none") }),
        ...files.map(previewFile),
        (result.notes || []).length ? el("div", { class: "preview-notes" },
          el("h3", { class: "mini-head", text: t("settings.preview.notes") }),
          el("ul", {}, result.notes.map((note) => el("li", { text: note })))) : null,
      ].filter(Boolean));
    } catch (error) {
      st.fieldErrors = error.fields || {};
      content.replaceChildren(el("p", { class: "field-error", role: "alert", text: t("settings.preview.error", { message: error.message }) }));
      for (const key of Object.keys(st.fieldErrors)) {
        const row = document.getElementById(`row-${key}`);
        if (row && !row.querySelector(".field-error")) {
          row.classList.add("has-error");
          row.append(el("p", { class: "field-error", role: "alert", text: st.fieldErrors[key] }));
        }
      }
    }
  }

  // „zurücksetzen“: auf den Standard – wirkt erst mit dem Speichern.
  function resetToDefault(field) {
    if (sameValue(st.known[field.key], field.default)) {
      forget(field.key);
    } else {
      remember(field.key);
      st.draft[field.key] = clone(field.default);
      st.defaults[field.key] = true;
    }
    delete st.fieldErrors[field.key];
    st.refocus = { key: field.key };
    ctx.rerender();
  }
  function removeSecret(field) {
    remember(field.key);
    st.draft[field.key] = "";
    st.defaults[field.key] = true;
    delete st.fieldErrors[field.key];
    st.refocus = { key: field.key };
    ctx.rerender();
  }
  function undoReset(field) {
    forget(field.key);
    st.refocus = { key: field.key };
    ctx.rerender();
  }

  // Abzeichen nur bei geänderten Werten: „geändert · zurücksetzen“ (bzw. „ungespeichert“ für Entwürfe).
  function metaNodes(field) {
    const key = field.key;
    const nodes = [];
    if (st.defaults[key] && draftDiffers(key)) {
      nodes.push(badge(t("settings.badge.to_default"), "info"));
      nodes.push(el("button", { type: "button", class: "link", text: t("settings.badge.undo"), onclick: () => undoReset(field) }));
      return nodes;
    }
    if (field.type === "secret" && field.secret_set) {
      nodes.push(badge(t("settings.secret.set"), "info"));
      if (!readonly) {
        nodes.push(el("span", { class: "muted", "aria-hidden": "true", text: "·" }));
        nodes.push(el("button", { type: "button", class: "link", text: t("settings.secret.remove"),
          "aria-label": `${field.label}: ${t("settings.secret.remove")}`, onclick: () => removeSecret(field) }));
      }
    }
    if (differsFromDefault(field)) {
      const env = field.source === "env" && field.env && !draftDiffers(key);
      nodes.push(badge(t("settings.badge.changed"), "info", env ? t("settings.badge.env", { name: field.env }) : null));
      if (env) nodes.push(el("span", { class: "field-source muted", text: t("settings.badge.env", { name: field.env }) }));
      if (!readonly) {
        nodes.push(el("span", { class: "muted", "aria-hidden": "true", text: "·" }));
        nodes.push(el("button", { type: "button", class: "link", text: t("settings.badge.reset"),
          title: t("settings.badge.reset_title"), "aria-label": `${field.label}: ${t("settings.badge.reset_title")}`,
          onclick: () => resetToDefault(field) }));
      }
    }
    if (draftDiffers(key)) nodes.push(badge(t("settings.badge.unsaved"), "warn"));
    return nodes;
  }

  function control(field) {
    const id = `f-${field.key}`;
    const value = current(field.key);
    const disabled = readonly ? true : null;
    switch (field.type) {
      case "bool": {
        const input = el("input", { type: "checkbox", id, checked: value, disabled, role: "switch" });
        const text = el("span", { class: "switch-text", text: value ? "an" : "aus" });
        input.addEventListener("change", () => { text.textContent = input.checked ? "an" : "aus"; setDraft(field.key, input.checked); });
        return el("label", { class: "switch" }, input, el("span", { class: "switch-track", "aria-hidden": "true" }), text);
      }
      case "select": {
        const select = el("select", { id, disabled }, (field.options || []).map((o) =>
          el("option", { value: o.value, selected: o.value === value ? true : null, text: o.label })));
        select.addEventListener("change", () => setDraft(field.key, select.value));
        return select;
      }
      case "hostlist": {
        const area = el("textarea", { id, rows: Math.max(2, (value || []).length + 1), disabled,
          placeholder: field.placeholder || "ein Name pro Zeile", value: (value || []).join("\n") });
        area.addEventListener("input", () => setDraft(field.key, area.value.split(/[\n,\s]+/).map((s) => s.trim()).filter(Boolean)));
        return area;
      }
      case "networks": {
        const area = el("textarea", { id, rows: Math.max(2, (value || []).length + 1), disabled,
          placeholder: "ein Netz pro Zeile, z. B. 192.168.0.0/16", value: (value || []).join("\n") });
        area.addEventListener("input", () => setDraft(field.key, area.value.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean)));
        return area;
      }
      case "secret": {
        const removing = Boolean(st.defaults[field.key]);
        const input = el("input", { id, type: "password", autocomplete: "new-password", disabled,
          value: removing ? "" : (typeof st.draft[field.key] === "string" ? st.draft[field.key] : ""),
          placeholder: removing ? t("settings.secret.removing") : field.secret_set ? t("settings.secret.keep") : t("settings.secret.empty") });
        input.addEventListener("input", () => setDraft(field.key, input.value));
        return el("div", { class: "input-wrap" }, input);
      }
      case "sources": return sourcesEditor(field, value || [], disabled);
      default: {
        const listId = field.type === "device" || field.type === "interface" ? `${id}-list` : null;
        const input = el("input", {
          id, type: field.type === "int" || field.type === "float" ? "number" : "text",
          step: field.type === "float" ? "any" : field.type === "int" ? "1" : null,
          value: value ?? "", placeholder: field.placeholder || null, disabled, list: listId,
          inputmode: field.type === "float" ? "decimal" : null, autocomplete: "off",
        });
        input.addEventListener("input", () => {
          const raw = input.value;
          setDraft(field.key, field.type === "int" ? (raw === "" ? raw : Number.parseInt(raw, 10))
            : field.type === "float" ? (raw === "" ? raw : Number.parseFloat(raw)) : raw);
        });
        const wrap = [input];
        if (listId && devices) {
          const options = field.type === "interface"
            ? (devices.interfaces || []).map((n) => [n.name, n.ptp_hardware ? "PTP-tauglich" : n.virtual_nic ? "virtuell" : "nur Software"])
            : [...(devices.serial || []).map((d) => [d.path, d.description]), ...(devices.serial || []).filter((d) => d.stable_path).map((d) => [d.stable_path, "fester Name"]),
              ...(devices.pps || []).map((d) => [d.path, d.description]), ...(devices.ptp_clocks || []).map((d) => [d.path, d.description])];
          wrap.push(el("datalist", { id: listId }, options.map(([v, l]) => el("option", { value: v, label: l }))));
        }
        if (field.unit) wrap.push(el("span", { class: "unit-suffix", text: field.unit }));
        return el("div", { class: "input-wrap" }, wrap);
      }
    }
  }

  function sourcesEditor(field, rows, disabled) {
    const list = el("div", { class: "src-editor" });
    let items = [];
    // Neu gezeichnet wird nur, wenn Zeilen dazukommen oder wegfallen. Änderungen in einer Zelle (Name beim Tippen,
    // Typ, Kästchen) lassen den Editor stehen: Das Element behält den Fokus, Tab geht zur nächsten Zelle.
    const commit = (next, redraw = true) => { items = next; setDraft(field.key, next); if (redraw) draw(); };
    function draw() {
      list.replaceChildren(
        el("div", { class: "src-editor-head" }, ["Typ", "Server oder Pool", "NTS", "bevorzugen", "nur beobachten", ""].map((h) => el("span", { text: h }))),
        ...items.map((row, index) => {
          const update = (patch) => { const next = clone(items); next[index] = { ...next[index], ...patch }; commit(next, false); };
          const type = el("select", { disabled, "aria-label": "Typ" }, ["server", "pool", "peer"].map((t) =>
            el("option", { value: t, selected: row.type === t ? true : null, text: t })));
          type.addEventListener("change", () => update({ type: type.value }));
          const host = el("input", { type: "text", value: row.host, disabled, "aria-label": "Server oder Pool", placeholder: "z. B. ptbtime1.ptb.de" });
          const remove = el("button", { type: "button", class: "icon-button", disabled, "aria-label": `${row.host} entfernen`, text: "✕",
            onclick: () => commit(items.filter((_, i) => i !== index)) });
          host.addEventListener("input", () => {
            update({ host: host.value.trim() });
            remove.setAttribute("aria-label", `${host.value.trim()} entfernen`);
          });
          const box = (key, label) => {
            const input = el("input", { type: "checkbox", checked: row[key], disabled, "aria-label": label });
            input.addEventListener("change", () => update({ [key]: input.checked }));
            return el("label", { class: "cell-check" }, input, el("span", { class: "cell-check-text", text: label }));
          };
          return el("div", { class: "src-editor-row", id: `src-${index}` }, type, host, box("nts", "NTS"), box("prefer", "bevorzugen"),
            box("noselect", "nur beobachten"), remove);
        }),
        el("div", { class: "src-editor-tools" },
          el("button", { type: "button", class: "button", disabled, text: "+ Quelle",
            onclick: () => commit([...items, { type: "server", host: "", nts: false, prefer: false, noselect: false, options: "" }]) }),
          el("span", { class: "muted", text: "Vorlagen:" }),
          PRESETS.map(([label, entries]) => el("button", { type: "button", class: "chip", disabled, text: label, onclick: () => {
            commit(withPreset(items, entries));
          } }))));
    }
    items = rows.map((r) => ({ options: "", ...r }));
    draw();
    return list;
  }

  // Zusätzliche Werte aus der Umgebung, die neben dem Dashboard-Wert gelten (nur lesend, z. B. WEB_ALLOWED_HOSTS).
  function envExtra(field) {
    const extra = field.env_extra;
    const values = Array.isArray(extra?.values) ? extra.values : [];
    if (!values.length) return null;
    const parts = [];
    values.forEach((v, i) => { if (i) parts.push(", "); parts.push(el("code", { text: String(v) })); });
    return el("p", { class: "field-help", id: `env-${field.key}` },
      el("strong", { text: `Zusätzlich aus ${extra.name} (nur in der Compose-Datei änderbar): ` }), ...parts,
      values.includes("*") ? el("span", { text: " „*“ schaltet die Namensprüfung ganz ab." }) : null);
  }

  // Pro Feld höchstens eine sichtbare Zeile (Schema: „hint“ ≤ 140 Zeichen); der Rest („more“) steht im ⓘ.
  function fieldRow(field) {
    const error = st.fieldErrors[field.key] || field.error;
    const hint = field.hint ?? field.help;
    const more = field.more ? { title: field.label, text: field.more } : null;
    const meta = el("span", { class: "field-meta" }, metaNodes(field));
    metaBoxes[field.key] = meta;
    return el("div", { class: `field${error ? " has-error" : ""}`, id: `row-${field.key}` },
      el("div", { class: "field-head" },
        el("span", { class: "field-label" }, el("label", { for: `f-${field.key}`, text: field.label }), " ",
          infoButton(FIELD_HELP[field.key] || "", field.label, more)),
        meta),
      field.key === "ntp_sources" && st.sourceNote ? el("p", { class: "field-help source-note", role: "status", text: t("settings.source_note") }) : null,
      control(field),
      envExtra(field),
      hint ? el("p", { class: "field-help" }, rich(hint)) : null,
      error ? el("p", { class: "field-error", role: "alert", text: error }) : null,
      STATUS_SLOTS[field.key] && !st.onlyChanged ? statusSlot(field.key, ctx.status) : null);
  }

  function sectionCard(section) {
    const sectionFields = fields.filter((f) => f.section === section.key && fieldTab(f) === tabOf(section.key));
    if (!sectionFields.length) return null;
    let basic;
    let advanced = [];
    if (st.onlyChanged) {
      basic = sectionFields.filter(isChanged);
      if (!basic.length) return null;
    } else {
      // Eingeklappt bleiben nur erweiterte Felder auf ihrem Standard (Geändertes und Fehler stehen immer da).
      basic = sectionFields.filter((f) => !f.advanced || isChanged(f) || st.fieldErrors[f.key] || f.error
        || (f.env_extra?.values || []).length > 0 || (f.type === "secret" && f.secret_set)
        || (REVEAL_WITH[f.key] && current(REVEAL_WITH[f.key]) === true));
      advanced = sectionFields.filter((f) => !basic.includes(f));
    }
    const showAdv = Boolean(st.showAdvanced[section.key]) && advanced.length > 0;
    const toggle = advanced.length ? el("button", { type: "button", class: "link advanced-toggle",
      text: showAdv ? t("settings.advanced.hide") : t("settings.advanced.show", { count: advanced.length }),
      "aria-expanded": showAdv ? "true" : "false",
      onclick: () => { st.showAdvanced[section.key] = !showAdv; ctx.rerender(); } }) : null;
    const helpKey = { ntp: "minsources", lan: "island", nts: "nts", dns: "dns", gps: "gps_value", ptp: "ptp_requirements", web: "settings_source" }[section.key];
    // Titel und Beschreibung aus dem Sprachkatalog; unbekannte Abschnitte behalten den Servertext.
    const titleKey = `settings.section.${section.key}.title`;
    const descKey = `settings.section.${section.key}.description`;
    return card(has(titleKey) ? t(titleKey) : section.label, { id: `s-${section.key}`, help: helpKey,
      sub: has(descKey) ? t(descKey) : section.description, actions: toggle },
    !st.onlyChanged && section.key === "dns" ? dnsStatus(ctx, dns) : null,
    !st.onlyChanged && section.key === "nts" && certField
      ? certBlock(ctx, { readonly, name: st.known.nts_server_name, port: st.known.nts_server_port,
        saved: JSON.stringify(shownFields.filter((f) => f.section === "nts").map((f) => [f.key, f.value])) }) : null,
    !st.onlyChanged && section.key === "web" ? updateStatus(update) : null,
    !st.onlyChanged && section.key === "web" ? languageRow() : null,
    !st.onlyChanged && section.key === "web" ? tabStateRow() : null,
    el("div", { class: "fields" }, basic.map(fieldRow)),
    showAdv ? el("div", { class: "fields fields-advanced" }, advanced.map(fieldRow)) : null);
  }

  // --- Kopf: Reiter, Suche, „nur Geänderte“ ---------------------------------------------------------
  const tabTitle = (id) => t(TABS.find((entry) => entry.id === id)?.titleKey || "settings.tab.quellen");
  const tabsNav = el("nav", { class: "settings-tabs", "aria-label": t("settings.tabs_label") },
    TABS.map((entry) => {
      const count = el("span", { class: "nav-badge tab-count", hidden: true });
      tabCounts[entry.id] = count;
      return el("a", { href: route("settings", "", `s=${entry.id}`), class: `subtab${entry.id === tab ? " is-active" : ""}`,
        "aria-current": entry.id === tab ? "true" : null, dataset: { tab: entry.id } },
      el("span", { text: t(entry.titleKey) }), count);
    }));
  const searchInput = el("input", { type: "search", id: "settings-search", class: "settings-search", autocomplete: "off",
    placeholder: t("settings.search.placeholder"), "aria-label": t("settings.search.label"), "aria-controls": "settings-hits",
    value: st.query || "" });
  const hitsBox = el("div", { class: "search-hits", id: "settings-hits", "aria-live": "polite", hidden: true });
  let hits = [];
  const jump = (entry) => {
    st.query = "";
    st.focus = entry.target;
    if (entry.advanced && entry.section) st.showAdvanced[entry.section] = true;
    if (st.onlyChanged && byKey[entry.id] && !isChanged(byKey[entry.id])) st.onlyChanged = false;
    if (st.onlyChanged && !byKey[entry.id]) st.onlyChanged = false;
    if (entry.tab !== tab) window.location.hash = route("settings", "", `s=${entry.tab}`);
    else ctx.rerender();
  };
  const drawHits = () => {
    hits = search(index, st.query || "");
    hitsBox.hidden = !(st.query || "").trim();
    if (hitsBox.hidden) { hitsBox.replaceChildren(); return; }
    hitsBox.replaceChildren(
      el("p", { class: "search-count muted", text: hits.length ? t("settings.search.hits", { count: hits.length })
        : t("settings.search.none", { query: st.query.trim() }) }),
      hits.length ? el("ul", { class: "search-list" }, hits.slice(0, 12).map((entry) => el("li", {},
        el("button", { type: "button", class: "search-hit", onclick: () => jump(entry) },
          el("span", { class: "search-hit-label", text: entry.label }),
          el("span", { class: "search-hit-where muted", text: entry.advanced
            ? `${tabTitle(entry.tab)} · ${t("settings.search.advanced")}` : tabTitle(entry.tab) }))))) : null);
  };
  searchInput.addEventListener("input", () => { st.query = searchInput.value; drawHits(); });
  searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && hits.length) { event.preventDefault(); jump(hits[0]); }
    if (event.key === "Escape" && searchInput.value) {
      event.preventDefault(); event.stopPropagation();
      searchInput.value = ""; st.query = ""; drawHits();
    }
  });
  drawHits();
  const onlyChanged = el("button", { type: "button", class: "chip only-changed", "aria-pressed": st.onlyChanged ? "true" : "false",
    text: t("settings.only_changed"), onclick: () => { st.onlyChanged = !st.onlyChanged; ctx.rerender(); } });
  const head = el("div", { class: "settings-head" }, tabsNav,
    el("div", { class: "settings-tools" }, searchInput, onlyChanged,
      el("a", { class: "chip", href: route("setup"), text: t("settings.setup_link") }),
      el("span", { class: "settings-intro muted" }, rich("Dashboard-Werte haben **Vorrang** vor der Compose-Datei."), " ",
        infoButton("settings_source", "Wie Einstellungen wirken", { title: "Wie Einstellungen wirken", text:
          "Werte aus dem Dashboard haben **Vorrang** vor Umgebungsvariablen aus der Compose-Datei. Diese sind nur Startwerte. "
          + "Nach dem Speichern starten die Zeitdienste in wenigen Sekunden neu. chrony behält seine Messwerte. "
          + "Ausnahme ist „Gemeinsame Zeit“: Speichere dann nicht während eines Ausfalls. "
          + "Eine eigene `/config/chrony.conf` ersetzt die Konfiguration von ntp-gui komplett." }))),
    hitsBox);

  // --- Seite ---------------------------------------------------------------------------------------
  const out = [];
  out.push(notesCard(ctx, schema.notes, readonly));
  if (!fields.length) {
    out.push(card("Einstellungen nicht lesbar", { class: "card-alert" },
      emptyState("Der Server hat keine Einstellungen geliefert. Lade die Seite neu oder sieh ins Container-Log.")));
  }
  if (readonly) out.push(card("Einstellungen gesperrt", { class: "card-alert" }, emptyState("`WEB_READONLY=true` ist gesetzt. Du kannst hier nur ansehen, nicht ändern.")));
  if (!((schema.storage || {}).persistent ?? true)) {
    out.push(card("Einstellungen gehen verloren", { class: "card-alert" }, el("p", {}, rich(
      "`/var/lib/chrony` liegt auf keinem Volume. Gespeichertes geht verloren, wenn du den Container **neu erstellst**. Ein Neustart ist harmlos. "
      + "Trag in die Compose-Datei ein: `volumes: [chrony-data:/var/lib/chrony]`."))));
  }
  out.push(head);

  const tabEntry = TABS.find((entry) => entry.id === tab);
  const panel = [];
  const sections = Array.isArray(schema.sections) ? schema.sections : [];
  for (const section of sections) {
    if (tabOf(section.key) !== tab) continue;
    panel.push(sectionCard(section));
  }

  if (!st.onlyChanged && tab === "zugang") panel.push(...accessCards(ctx, schema, readonly));
  // Felder aus FIELD_TAB, die in diesem Reiter stehen (z. B. „Nächtliche Sicherung“ in „Sichern“).
  const movedHere = fields.filter((f) => fieldTab(f) === tab && tabOf(f.section) !== tab);
  if (tab === "sichern") {
    if (!st.onlyChanged) panel.push(...backupCards(ctx, readonly, askRestart, movedHere.map(fieldRow)));
    else if (movedHere.some(isChanged)) {
      panel.push(card(t(tabEntry.titleKey), {}, el("div", { class: "fields" }, movedHere.filter(isChanged).map(fieldRow))));
    }
  }
  if (!panel.filter(Boolean).length) {
    panel.push(card(t(tabEntry.titleKey), {}, emptyState(st.onlyChanged ? t("settings.only_changed_none") : "Hier gibt es nichts einzustellen.")));
  }
  if (st.saveError) {
    out.push(el("div", { class: "settings-save-notice" }, notice(st.saveError, { title: t("settings.save_failed") })));
  }
  out.push(el("div", { class: "settings-panel", id: `panel-${tab}` }, panel));

  out.push(saveBar);
  updateBar();
  const toHit = (node) => {
    node.scrollIntoView({ block: node.offsetHeight > window.innerHeight * 0.7 ? "start" : "center" });
    st.hit.y = window.scrollY;
  };
  ctx.afterRender(() => {
    // Der gedrückte Knopf ist nach dem Neuzeichnen weg (bzw. die Speicherleiste versteckt): Fokus bewusst setzen –
    // nach „zurücksetzen“/„rückgängig“ auf den Gegenknopf im Abzeichen oder das Feld, nach „Verwerfen“ auf den Reiter.
    const refocus = st.refocus;
    st.refocus = null;
    if (refocus) {
      const node = refocus.key
        ? document.querySelector(`#row-${refocus.key} .field-meta button.link`) || document.getElementById(`f-${refocus.key}`)
        : document.querySelector(".settings-tabs a[aria-current]");
      node?.focus({ preventScroll: true });
    }
    // Sprungziel: Suchtreffer oder früheres ?s=<abschnitt> (z. B. ?s=nts im Reiter „Quellen“). Erst nach
    // dem Zeichnen – app.js stellt danach noch die Scrollposition wieder her.
    const s = new URLSearchParams(query).get("s") || "";
    let target = st.focus || null;
    const focusField = Boolean(st.focus);
    st.focus = null;
    // ui.scrolled setzt app.js bei jedem Hash-Wechsel zurück – so scrollt auch der zweite Sprung in der
    // Sitzung, das regelmäßige Neuzeichnen aber nicht.
    if (!target && s && s !== tab && !ui.scrolled && document.getElementById(`s-${s}`)) target = `s-${s}`;
    // Neu gezeichnet, während der Treffer noch leuchtet (z. B. nach dem ersten Laden): Markierung behalten.
    const left = (st.hit?.until || 0) - Date.now();
    const marked = left > 0 && !target ? document.getElementById(st.hit.target) : null;
    if (marked) {
      marked.classList.add("is-hit");
      // Kam darüber Nachgeladenes dazu, wandert das Ziel mit – aber nur, solange niemand selbst gerollt hat.
      setTimeout(() => { if (Math.abs(window.scrollY - st.hit.y) < 2) toHit(marked); }, 0);
      setTimeout(() => marked.classList.remove("is-hit"), left);
    }
    if (!target) return;
    ui.scrolled = true;
    setTimeout(() => {
      const node = document.getElementById(target);
      if (!node) return;
      if (!focusField) { node.scrollIntoView({ block: "start" }); return; }
      node.classList.add("is-hit");
      st.hit = { target, until: Date.now() + 2400 };
      toHit(node);
      // Nie auf „zurücksetzen“ im Kopf des Felds: Enter würde dort den Wert verwerfen.
      [...node.querySelectorAll(target.startsWith("src-") ? "input" : "input:not([type=hidden]):not([hidden]), select, textarea, a.button, button:not(.info)")]
        .find((control) => !control.closest(".field-head"))?.focus({ preventScroll: true });
      setTimeout(() => node.classList.remove("is-hit"), 2400);
    }, 0);
  });
  return out;
}

// Dashboard & Zugang: Passwort, API-Schlüssel, Werte nur per Umgebungsvariable.
function accessCards(ctx, schema, readonly) {
  const out = [];
  const auth = schema.auth || {};
  const authBody = [];
  if (auth.source === "env") {
    authBody.push(emptyState(auth.user ? `Geschützt per Umgebungsvariable (Benutzer **${auth.user}**). Ändern geht nur in der Compose-Datei.`
      : "Geschützt per Umgebungsvariable. Ändern geht nur in der Compose-Datei."));
    if (auth.weak) {
      authBody.push(el("p", { class: "field-error" }, rich("Das Passwort aus der Umgebung ist **schwach** (kurz oder ein Beispielwert). "
        + "Setz in der Compose-Datei eins mit mindestens 12 Zeichen oder nimm `WEB_PASSWORD_FILE` mit einem Docker Secret.")));
    }
    if (auth.gui_overridden) {
      authBody.push(el("p", { class: "muted" }, rich("Im Dashboard ist auch ein Passwort gespeichert. Es **gilt nicht**, solange "
        + "`WEB_PASSWORD` oder `WEB_PASSWORD_FILE` gesetzt ist. Soll es gelten, entferne beides und `WEB_USER` aus der Compose-Datei.")));
    }
  } else {
    const form = accessForm(ctx.uiState);
    const keep = (key, node) => { node.addEventListener("input", () => { form[key] = node.value; }); return node; };
    const user = keep("user", el("input", { type: "text", autocomplete: "username", value: form.user ?? (auth.user || "admin"), "aria-label": "Benutzername", disabled: readonly ? true : null }));
    const current = auth.enabled ? keep("current", el("input", { type: "password", autocomplete: "current-password", value: form.current || "", placeholder: "zur Bestätigung", "aria-label": "Bisheriges Passwort", disabled: readonly ? true : null })) : null;
    const pass = keep("pass", el("input", { type: "password", autocomplete: "new-password", value: form.pass || "", placeholder: "mindestens 8, besser 12 Zeichen", "aria-label": "Passwort", disabled: readonly ? true : null }));
    const pass2 = keep("pass2", el("input", { type: "password", autocomplete: "new-password", value: form.pass2 || "", placeholder: "wiederholen", "aria-label": "Passwort wiederholen", disabled: readonly ? true : null }));
    const setPw = async () => {
      if (pass.value !== pass2.value) { toast("Die Passwörter stimmen nicht überein", "crit"); return; }
      try {
        const body = { user: user.value, password: pass.value };
        if (current) body.current_password = current.value;
        const result = await apiPost("/api/auth", body);
        const open = (result.open_keys || []).length;
        if (open) {
          toast(`${open === 1 ? "1 API-Schlüssel wurde" : `${open} API-Schlüssel wurden`} ohne Passwort angelegt. Bitte unten behalten oder widerrufen`, "warn");
        }
        toast("Passwort gesetzt. Der Browser fragt gleich danach");
        setTimeout(() => window.location.reload(), open ? 2500 : 900);
      } catch (error) { toast(error.message, "crit"); }
    };
    const clearPw = async () => {
      if (!current.value) { toast("Zum Entfernen bitte das bisherige Passwort eingeben", "crit"); current.focus(); return; }
      if (!window.confirm("Passwortschutz entfernen? Danach kann jeder, der das Dashboard erreicht, alles ändern.")) return;
      try { await apiPost("/api/auth", { clear: true, current_password: current.value }); toast("Schutz entfernt"); ctx.uiState.access = null; ctx.invalidate("settings"); ctx.rerender(); } catch (error) { toast(error.message, "crit"); }
    };
    authBody.push(el("p", {}, rich(auth.enabled ? (auth.user ? `Geschützt, Benutzer **${auth.user}**.` : "Geschützt.") : "**Ohne Passwort** kann jeder im LAN die Einstellungen ändern.")));
    authBody.push(el("div", { class: "auth-form" },
      el("label", {}, el("span", { text: "Benutzer" }), user),
      current ? el("label", {}, el("span", { text: "Bisheriges Passwort" }), current) : null,
      el("label", {}, el("span", { text: auth.enabled ? "Neues Passwort" : "Passwort" }), pass),
      el("label", {}, el("span", { text: "Wiederholen" }), pass2),
      el("button", { type: "button", class: "button primary", text: auth.enabled ? "Passwort ändern" : "Passwort setzen", disabled: readonly ? true : null, onclick: setPw }),
      auth.enabled ? el("button", { type: "button", class: "button", text: "Schutz entfernen", disabled: readonly ? true : null, onclick: clearPw }) : null));
    authBody.push(emptyState("Gilt für Dashboard und API. `/healthz` und `/readyz` bleiben für Healthchecks offen. Die Verbindung ist nicht verschlüsselt: Setz für Zugriff von außen einen Reverse Proxy davor."));
  }
  if (auth.login) {
    authBody.push(el("div", { class: "button-row" },
      el("button", { type: "button", class: "button", text: "Abmelden", onclick: () => logout() })));
  }
  out.push(card("Zugang zum Dashboard", { id: "s-auth" }, authBody));
  if (auth.enabled || !readonly) out.push(apiCard(ctx, readonly, auth));
  out.push(card("Nur per Umgebungsvariable", { id: "s-env", sub: "Diese Werte braucht schon der Start. Du setzt sie nur in der Compose-Datei." },
    el("table", { class: "mini-table env-table" }, el("tbody", {}, (schema.env_only || []).map((e) => el("tr", {},
      el("td", { class: "mono", text: e.name }), el("td", { text: e.label }),
      el("td", { class: "mono", text: e.set ? (e.value || "(gesetzt)") : "–" })))))));
  return out;
}

// Sichern: Sicherung (T5, unverändert) und „Nur Einstellungen übertragen“.
function backupCards(ctx, readonly, askRestart, rows = []) {
  const fileInput = el("input", { type: "file", accept: "application/json,.json", hidden: true });
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files[0];
    if (!file) return;
    if (!askRestart()) { fileInput.value = ""; return; }
    try {
      const data = JSON.parse(await file.text());
      const result = await apiPost("/api/settings/import", data.values ? { values: data.values, schema: data.schema ?? 1 } : { values: data });
      toast(result.reload_triggered ? "Importiert, Zeitdienste starten neu" : "Importiert");
      for (const note of result.notes || []) toast(note, "warn");
      if (result.reload_triggered) ctx.watchReload();
      ctx.invalidate("settings"); ctx.rerender();
    } catch (error) { toast(`Import fehlgeschlagen: ${error.message}`, "crit"); }
    fileInput.value = "";
  });
  return [exportCard(ctx, readonly), backupCard(ctx, readonly, rows),
    card("Nur Einstellungen übertragen", { id: "s-export" },
      el("p", { text: "Sichere die Werte aus dem Dashboard als Datei oder übertrage sie auf einen anderen Server. Ohne Passwort." }),
      el("div", { class: "button-row" },
        el("a", { class: "button", href: "/api/settings/export", download: "ntp-gui-einstellungen.json", text: "Exportieren" }),
        el("button", { type: "button", class: "button", text: "Importieren …", disabled: readonly ? true : null, onclick: () => fileInput.click() }),
        fileInput),
      el("p", { class: "field-help export-note" }, el("span", {}, rich("Die Datei ist **ungefiltert**: Sie enthält "
        + "Hostnamen, Server und Netze wie hier eingetragen. Teile sie nicht öffentlich. Nimm für "
        + "Fehlerberichte das gefilterte **Diagnosepaket**.")), infoButton("settings_export", "Sicherung")))];
}

export { apiGet };
