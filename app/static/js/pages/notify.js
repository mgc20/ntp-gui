// Benachrichtigungen: Kanäle (Webhook, ntfy, Gotify, Apprise-API, E-Mail) mit Filtern, Test-Knopf und Zustellstand.
// Tokens kommen vom Server nie zurück – nur „gesetzt“ (secret_set). Adressen mit Pfad/Abfrage nur gekürzt
// (url_hidden): Dort stecken oft Zugangsdaten (Webhook-ID, ?auth=…). Ändert sich Ziel oder Art, muss das
// Token neu eingegeben werden – der Server schickt ein gespeichertes Token nie an ein neues Ziel.
import { el, rich, apiPost, fmtTime, fmtDate, serverTime } from "../util.js";
import { icon } from "../icons.js";
import { isStill } from "../motion.js";
import { card, pageIntro, infoButton, badge, kv, emptyState, toast, isPopoverOpen, redrawTo } from "../ui.js";
import { t, has } from "../i18n.js";
import { pingCards } from "./pings.js";
import { route } from "../routes.js";

export const live = false; // Eingaben im Editor bleiben stehen; der Zustand wird gezielt nachgeladen

const STATE_BADGE = {
  ok: ["zugestellt", "good"], error: ["Fehler", "crit"], never: ["noch nichts gesendet", "muted"], off: ["aus", "muted"],
};
const LEVEL_TEXT = { info: "alles ab Info", warn: "ab Warnung", crit: "nur Kritisch" };
// Was die Felder „Thema“ und „Token“ je Kanalart bedeuten.
const TYPE_FIELDS = {
  webhook: { url: "z. B. http://homeassistant.lan:8123/api/webhook/ntp", topic: null,
    secret: "Signatur-Schlüssel (optional)", secretHelp: "Damit trägt jede Anfrage den Header `X-NTPGUI-Signature: sha256=<HMAC>`. So kann dein Empfänger prüfen, dass die Meldung von hier kommt." },
  ntfy: { url: "z. B. https://ntfy.sh oder http://ntfy.lan", topic: "Thema", topicHint: "lang und schwer zu erraten",
    secret: "Zugangs-Token (optional)", secretHelp: "Nur nötig, wenn dein ntfy-Server das Thema schützt (`tk_…`). Auf ntfy.sh liest jeder mit, der das Thema kennt. Nimm einen schwer zu ratenden Namen." },
  gotify: { url: "z. B. http://gotify.lan", topic: null, secret: "App-Token",
    secretHelp: "Leg in Gotify unter **Apps** eine App an und trag ihr Token hier ein." },
  apprise: { url: "z. B. http://apprise:8000", topic: "Konfigurations-Schlüssel", topicHint: "z. B. ntp",
    secret: "Apprise-URLs (statt Schlüssel)", secretHelp: "Empfohlen: ein **Schlüssel** aus der Apprise-API. Oder trag hier Apprise-URLs wie `mailto://…` oder `tgram://…` ein. Sie enthalten Zugangsdaten und werden wie ein Token geschützt." },
};

// E-Mail (1.16): Server, Port und Verschlüsselung bilden das Ziel; Absender, Empfänger, Benutzer, CA-Datei und die
// Tageszusammenfassung stehen im Objekt „email“. Das Passwort ist das Geheimnis des Kanals (wie ein Token).
const EMAIL_PORTS = { tls: 465, starttls: 587, plain: 25 };

function blankEmail() {
  return { host: "", port: "", security: "starttls", from: "", to: "", user: "", ca_file: "", digest: false };
}

function emailFrom(channel) {
  const m = channel.email || {};
  const security = m.security || "starttls";
  return { host: m.host || "", port: m.port && m.port !== EMAIL_PORTS[security] ? String(m.port) : "", security,
    from: m.from || "", to: (m.to || []).join(", "), user: m.user || "", ca_file: m.ca_file || "", digest: Boolean(m.digest) };
}

function emailTarget(m) {
  const port = m.port === "" || m.port == null ? EMAIL_PORTS[m.security] : Number.parseInt(m.port, 10);
  return `${m.security}|${String(m.host || "").trim().toLowerCase()}|${port}`;
}

const REFRESH_SECONDS = 15;
let refreshTimer = null;

function fmtWhen(unix) {
  return fmtDate(unix, { time: "medium", empty: "nie" });
}

/** Name für einen neuen Kanal: nach der Art, bei Doppelung mit Zahl („Handy (ntfy) 2“). */
export function defaultName(type, channels = []) {
  const key = `pages.notify_editor.names.${type}`;
  const base = has(key) ? t(key) : type;
  const taken = new Set(channels.map((c) => c.name));
  let name = base;
  for (let n = 2; taken.has(name); n += 1) name = `${base} ${n}`;
  return name;
}

/** Weicht unter „Mehr Einstellungen“ etwas vom Standard ab? Der Name zählt nicht, er steht im Titel. */
export function differsFromDefaults(d, cfg) {
  const base = cfg.defaults || {};
  return Boolean(d.kinds.length) || d.debounce_min !== (base.debounce_min ?? 15) || d.rate_per_hour !== (base.rate_per_hour ?? 30)
    || !d.resolved || !d.enabled;
}

/** Die geltenden Werte unter „Mehr Einstellungen“ in einer Zeile. */
export function moreSummary(d, cfg) {
  const number = (value) => (value === "" || Number.isNaN(value) ? "–" : value);
  return [d.name.trim(), d.kinds.length > 2 ? t("pages.notify_editor.sum.kinds", { count: d.kinds.length }) : kindsText(d, cfg),
    t("pages.notify_editor.sum.rate", { count: number(d.rate_per_hour) }),
    d.debounce_min === 0 ? t("pages.notify_editor.sum.no_pause") : t("pages.notify_editor.sum.pause", { count: number(d.debounce_min) }),
    d.resolved ? "" : t("pages.notify_editor.sum.unresolved"), d.enabled ? "" : t("pages.notify_editor.sum.disabled")].filter(Boolean).join(", ");
}

// 32 Zeichen ohne leicht verwechselbare: 5 Bit je Zeichen, 18 Zeichen = 90 Bit.
const TOPIC_CHARS = "abcdefghijkmnpqrstuvwxyz23456789";

/** Zufälliges ntfy-Thema. Es nennt weder ntp-gui noch den Rechner. */
export function randomTopic() {
  return [...crypto.getRandomValues(new Uint8Array(18))].map((byte) => TOPIC_CHARS[byte % 32]).join("");
}

/**
 * „?neu“ in der Adresse öffnet ein leeres Formular (Aufgaben der Suche), einmal je Aufruf. Ergebnis: Angabe („ntfy“),
 * leer ohne Wert, null ohne Wunsch. Auch für „Meine Server“ (instances.js).
 */
export function newWanted(ui) {
  const visit = ui.visit || 0;
  if (ui.newSeen === visit) return null;
  ui.newSeen = visit;
  return new URLSearchParams((window.location.hash || "").split("?")[1] || "").get("neu");
}

export function blankDraft(cfg, type = "ntfy") {
  const d = cfg.defaults || {};
  return { id: null, name: defaultName(type, cfg.channels), autoName: true, more: false, type, url: "", topic: "", urlHidden: false, urlShown: "", origType: null, secret: "", clearSecret: false, secretSet: false,
    min_level: d.min_level || "warn", kinds: [], debounce_min: d.debounce_min ?? 15,
    rate_per_hour: d.rate_per_hour ?? 30, resolved: true, enabled: true, email: blankEmail(), emailOrig: null };
}

function draftFrom(channel, cfg) {
  return { more: differsFromDefaults(channel, cfg), id: channel.id, name: channel.name, type: channel.type, url: channel.url_hidden ? "" : channel.url,
    urlHidden: Boolean(channel.url_hidden), urlShown: channel.url, origType: channel.type, topic: channel.topic || "",
    secret: "", clearSecret: false, secretSet: channel.secret_set, min_level: channel.min_level,
    kinds: [...channel.kinds], debounce_min: channel.debounce_min, rate_per_hour: channel.rate_per_hour,
    resolved: channel.resolved, enabled: channel.enabled, email: channel.type === "email" ? emailFrom(channel) : blankEmail(),
    emailOrig: channel.type === "email" ? emailTarget(emailFrom(channel)) : null };
}

// Schema, Host und Port – nur wenn die sich ändern, gilt das gespeicherte Token nicht mehr.
function origin(text) {
  try {
    const u = new URL(text);
    return `${u.protocol}//${u.host}`;
  } catch { return null; }
}

// Token neu nötig? Gleiche Regel wie auf dem Server (validate): Art geändert oder neues Ziel.
function secretInvalid(d) {
  if (!d.id || !d.secretSet) return false;
  if (d.type !== d.origType) return true;
  if (d.type === "email") return emailTarget(d.email) !== d.emailOrig;
  if (!d.url) return false; // Adresse leer = bisherige behalten
  return origin(d.url) !== origin(d.urlShown);
}

function switchControl(checked, label, onChange, disabled) {
  const input = el("input", { type: "checkbox", checked, disabled, role: "switch", "aria-label": label });
  const text = el("span", { class: "switch-text", text: checked ? "an" : "aus" });
  input.addEventListener("change", () => { text.textContent = input.checked ? "an" : "aus"; onChange(input.checked); });
  return el("label", { class: "switch" }, input, el("span", { class: "switch-track", "aria-hidden": "true" }), text);
}

function fieldBlock(label, help, control, note) {
  return el("div", { class: "field" },
    el("div", { class: "field-head" }, el("span", { class: "field-label" }, el("span", { text: label }), " ", infoButton(help, label))),
    control,
    note ? el("p", { class: "field-help" }, rich(note)) : null);
}

function kindsText(channel, cfg) {
  if (!channel.kinds.length) return "alle Arten";
  const labels = Object.fromEntries((cfg.kinds || []).map((k) => [k.value, k.label]));
  return channel.kinds.map((k) => labels[k] || k).join(", ");
}

/** Testnachricht über den Kanal; das Ergebnis steht danach auch in seiner Karte. */
async function sendTest(ctx, id) {
  const ui = ctx.uiState;
  ui.notifyBusy = id;
  ctx.rerender();
  try {
    const result = await apiPost("/api/notify/test", { id });
    if (result.ok) toast("Testnachricht zugestellt");
    else toast(`Testnachricht nicht zugestellt: ${result.error}`, "crit");
  } catch (error) { toast(error.message, "crit"); }
  ui.notifyBusy = null;
  ctx.invalidate("notify");
  ctx.rerender();
}

// --- Liste der Kanäle --------------------------------------------------------------
export function channelCard(ctx, cfg, channel, disabled) {
  const ui = ctx.uiState;
  const st = channel.status || {};
  const [stateText, tone] = STATE_BADGE[st.state] || STATE_BADGE.never;
  const busy = ui.notifyBusy === channel.id;
  const test = () => sendTest(ctx, channel.id);
  // Gerade angelegt: Der Editor ist weg, die Karte ins Bild holen. app.js stellt vorher die alte Rollposition her.
  if (ui.notifyShow === channel.id) {
    ctx.afterRender(() => setTimeout(() => {
      if (ui.notifyShow !== channel.id || ui.notifyDraft) return;
      const node = document.getElementById(`kanal-${channel.id}`);
      node?.scrollIntoView({ block: "nearest" });
      if (ui.notifyBusy) return;   // nach dem Test noch einmal, dann steht das Ergebnis da
      ui.notifyShow = null;
      if (document.activeElement === document.body) node?.querySelector(".button")?.focus({ preventScroll: true });
    }, 0));
  }
  const remove = async () => {
    if (!window.confirm(`Kanal „${channel.name}“ löschen? Über ihn kommen dann keine Meldungen mehr.`)) return;
    try {
      await apiPost("/api/notify/channels/delete", { id: channel.id });
      toast("Gelöscht");
      if (ui.notifyDraft && ui.notifyDraft.id === channel.id) ui.notifyDraft = null;
      ctx.invalidate("notify");
      ctx.rerender();
    } catch (error) { toast(error.message, "crit"); }
  };
  const mail = channel.type === "email" ? channel.email || {} : null;
  const target = mail ? `${mail.host}:${mail.port} · ${(cfg.email?.security || []).find((s) => s.value === mail.security)?.label || mail.security}`
    : channel.type === "ntfy" || (channel.type === "apprise" && channel.topic)
      ? `${channel.url} · ${channel.topic}` : channel.url;
  return el("li", { class: "notify-channel", id: `kanal-${channel.id}` },
    el("div", { class: "notify-channel-head" },
      el("strong", { text: channel.name }), " ", badge(channel.type_label || channel.type, "info"), " ",
      el("span", { class: "mono muted", text: channel.id, title: "Kennung: So steht der Kanal im Ereignisprotokoll" }), " ",
      badge(stateText, tone), infoButton("notify_status", "Zustellstand")),
    kv([
      ["Ziel", el("span", { class: "mono", text: target }), "notify_target"],
      mail ? [t("pages.notify_email.row_recipients"), el("span", { class: "mono", text: `${mail.from} → ${(mail.to || []).join(", ")}` }), "notify_email"] : null,
      mail ? [t("pages.notify_email.row_password"), t(channel.secret_set ? "pages.notify_email.password_row_set" : "pages.notify_email.password_row_none"), "notify_email"]
        : ["Token", channel.secret_set ? "gesetzt (wird nie angezeigt)" : "keins", "notify_secret"],
      mail ? [t("pages.notify_email.row_digest"), mail.digest ? t("pages.notify_email.digest_on", { hour: cfg.email?.digest_hour ?? 6 })
        : t("pages.notify_email.digest_off"), "notify_email"] : null,
      ["Filter", `${LEVEL_TEXT[channel.min_level] || channel.min_level} · ${kindsText(channel, cfg)}`, "notify_filter"],
      ["Wiederholung", channel.debounce_min ? `gleiche Meldung frühestens nach ${channel.debounce_min} min` : "aus", "notify_debounce"],
      ["Höchstens", `${channel.rate_per_hour} je Stunde`, "notify_rate"],
      ["„Behoben“ melden", channel.resolved ? "ja, mit Dauer" : "nein", "notify_resolved"],
      ["Zuletzt zugestellt", fmtWhen(st.last_ok), "notify_status"],
      st.last_error ? ["Letzter Fehler", `${st.last_error} (${fmtWhen(st.last_error_t)})`, "notify_error"] : null,
      ["Gesendet / fehlgeschlagen / verworfen", `${st.sent || 0} / ${st.failed || 0} / ${st.dropped || 0}`, "notify_counts"],
      st.queued ? ["Wartet auf Versand", String(st.queued), "notify_retry"] : null,
    ]),
    el("div", { class: "button-row" },
      el("button", { type: "button", class: "button", text: busy ? "Sende …" : "Testnachricht senden", disabled: disabled || busy ? true : null, onclick: test }),
      el("button", { type: "button", class: "button", text: "Bearbeiten", disabled,
        onclick: () => { ui.notifyDraft = draftFrom(channel, cfg); ui.notifyErrors = null; ctx.rerender();
          ctx.afterRender(() => document.getElementById("notify-editor")?.scrollIntoView({ behavior: "smooth", block: "start" })); } }),
      el("button", { type: "button", class: "button", text: "Löschen", disabled, onclick: remove })));
}

// --- E-Mail-Felder im Editor (1.16) ----------------------------------------------------
function emailFields(cfg, d, disabled, targetChanged) {
  const m = d.email;
  const text = (key, opts = {}) => {
    const input = el("input", { type: opts.type || "text", value: m[key], disabled, maxlength: opts.max || 254, autocomplete: "off",
      spellcheck: "false", inputmode: opts.inputmode || null, "aria-label": t(`pages.notify_email.${opts.label || key}`),
      placeholder: opts.placeholder || "" });
    input.addEventListener("input", () => { m[key] = input.value; if (opts.target) targetChanged(); });
    return input;
  };
  const options = cfg.email?.security || Object.keys(EMAIL_PORTS).map((value) => ({ value, label: value, port: EMAIL_PORTS[value] }));
  const port = text("port", { type: "number", max: 5, inputmode: "numeric", target: true, placeholder: String(EMAIL_PORTS[m.security]) });
  port.min = 1;
  port.max = 65535;
  const portHint = el("p", { class: "field-help", text: t("pages.notify_email.port_hint", { port: EMAIL_PORTS[m.security] }) });
  const caBlock = fieldBlock(t("pages.notify_email.ca"), "notify_email",
    text("ca_file", { label: "ca", max: 64, placeholder: t("pages.notify_email.ca_placeholder") }), t("pages.notify_email.ca_hint"));
  const plainNote = el("p", { class: "field-help", text: t("pages.notify_email.plain_hint") });
  const showSecurity = () => {
    caBlock.hidden = m.security === "plain";
    plainNote.hidden = m.security !== "plain";
    port.placeholder = String(EMAIL_PORTS[m.security]);
    portHint.textContent = t("pages.notify_email.port_hint", { port: EMAIL_PORTS[m.security] });
  };
  const security = el("select", { disabled, "aria-label": t("pages.notify_email.security") }, options.map((o) =>
    el("option", { value: o.value, selected: o.value === m.security ? true : null, text: `${o.label} · ${o.port}` })));
  security.addEventListener("change", () => { m.security = security.value; showSecurity(); targetChanged(); });
  const recipients = el("textarea", { rows: 2, disabled, maxlength: 1400, spellcheck: "false", "aria-label": t("pages.notify_email.to"),
    placeholder: t("pages.notify_email.to_placeholder") });
  recipients.value = m.to;
  recipients.addEventListener("input", () => { m.to = recipients.value; });
  showSecurity();
  return el("div", { class: "fields notify-email" },
    fieldBlock(t("pages.notify_email.host"), "notify_email",
      text("host", { max: 253, target: true, placeholder: t("pages.notify_email.host_placeholder") }), t("pages.notify_email.host_hint")),
    fieldBlock(t("pages.notify_email.security"), "notify_email", el("div", {}, security, plainNote), null),
    fieldBlock(t("pages.notify_email.port"), "notify_email", el("div", {}, port, portHint), null),
    caBlock,
    fieldBlock(t("pages.notify_email.from"), "notify_email",
      text("from", { inputmode: "email", placeholder: t("pages.notify_email.from_placeholder") }), null),
    fieldBlock(t("pages.notify_email.to"), "notify_email", recipients,
      t("pages.notify_email.to_hint", { max: cfg.email?.max_recipients ?? 5 })),
    fieldBlock(t("pages.notify_email.user"), "notify_email",
      text("user", { max: 128, placeholder: t("pages.notify_email.user_placeholder") }), null));
}

// --- Editor --------------------------------------------------------------------------
export function editorCard(ctx, cfg, disabled) {
  const ui = ctx.uiState;
  const d = ui.notifyDraft;
  const fields = TYPE_FIELDS[d.type] || TYPE_FIELDS.webhook;
  const set = (patch) => Object.assign(d, patch);

  const more = el("span", { class: "notify-more-now", text: moreSummary(d, cfg) });
  const setMore = (patch) => { set(patch); more.textContent = moreSummary(d, cfg); };
  const name = el("input", { type: "text", maxlength: 64, value: d.name, disabled, "aria-label": "Name", placeholder: "z. B. Handy (ntfy)" });
  name.addEventListener("input", () => setMore({ name: name.value, autoName: false }));
  const type = el("select", { disabled, "aria-label": "Art" }, (cfg.types || []).map((t) =>
    el("option", { value: t.value, selected: t.value === d.type ? true : null, text: t.label })));
  type.addEventListener("change", () => {
    set({ type: type.value });
    if (d.autoName) d.name = defaultName(d.type, cfg.channels);
    ctx.rerender();
  });
  const url = el("input", { type: "text", inputmode: "url", autocomplete: "off", value: d.url, disabled, "aria-label": "Adresse",
    placeholder: d.urlHidden ? `${d.urlShown} (leer lassen = gespeicherte Adresse behalten)` : fields.url });
  const topic = fields.topic ? el("input", { type: "text", maxlength: 64, value: d.topic, disabled, "aria-label": fields.topic, placeholder: fields.topicHint }) : null;
  topic?.addEventListener("input", () => set({ topic: topic.value.trim() }));
  const dice = d.type === "ntfy" ? el("button", { type: "button", class: "button", disabled, text: t("pages.notify_editor.dice"),
    onclick: () => { set({ topic: randomTopic() }); topic.value = d.topic; } }) : null;
  const isMail = d.type === "email";
  const secretPlaceholder = () => (secretInvalid(d) ? (isMail ? t("pages.notify_email.password_stale") : "neues Ziel: Token bitte neu eingeben")
    : d.secretSet ? (isMail ? t("pages.notify_email.password_set") : "gesetzt, leer lassen = behalten") : "");
  const secret = el("input", { type: "password", autocomplete: "new-password", value: d.secret, disabled,
    "aria-label": isMail ? t("pages.notify_email.password") : fields.secret, placeholder: secretPlaceholder() });
  secret.addEventListener("input", () => set({ secret: secret.value }));
  const staleNote = el("p", { class: "field-error", role: "status", hidden: secretInvalid(d) ? null : true,
    text: isMail ? t("pages.notify_email.stale_note")
      : "Ziel oder Art geändert. Gib das Token neu ein oder wähle „entfernen“: ntp-gui schickt das gespeicherte nicht an ein neues Ziel." });
  const targetChanged = () => {
    secret.placeholder = secretPlaceholder();
    staleNote.hidden = !secretInvalid(d);
  };
  url.addEventListener("input", () => {
    set({ url: url.value.trim() });
    targetChanged();
  });
  const clear = d.secretSet ? el("label", { class: "notify-inline" },
    el("input", { type: "checkbox", checked: d.clearSecret, disabled, onchange: (e) => set({ clearSecret: e.target.checked }) }),
    el("span", { text: isMail ? t("pages.notify_email.password_clear") : "gespeichertes Token entfernen" })) : null;
  const level = el("select", { disabled, "aria-label": "Mindeststufe" }, (cfg.levels || []).map((lv) =>
    el("option", { value: lv.value, selected: lv.value === d.min_level ? true : null, text: LEVEL_TEXT[lv.value] || lv.label })));
  level.addEventListener("change", () => set({ min_level: level.value }));
  const kinds = el("div", { class: "notify-kinds", role: "group", "aria-label": "Arten" },
    (cfg.kinds || []).map((k) => {
      const on = d.kinds.includes(k.value);
      return el("button", { type: "button", class: "chip", "aria-pressed": on ? "true" : "false", text: k.label, disabled,
        "data-focus-key": `kind:${k.value}`,
        onclick: (e) => {
          d.kinds = on ? d.kinds.filter((x) => x !== k.value) : [...d.kinds, k.value];
          e.currentTarget.setAttribute("aria-pressed", on ? "false" : "true");
          ctx.rerender();
        } });
    }));
  const number = (key, min, max, label, unit) => {
    const input = el("input", { type: "number", min, max, step: 1, value: d[key], disabled, "aria-label": label, inputmode: "numeric" });
    input.addEventListener("input", () => setMore({ [key]: input.value === "" ? "" : Number.parseInt(input.value, 10) }));
    return el("div", { class: "input-wrap" }, input, el("span", { class: "unit-suffix", text: unit }));
  };
  const errors = ui.notifyErrors;

  // test: nach dem Anlegen gleich eine Testnachricht. Ein ausgeschalteter Kanal bekommt keine.
  const save = async (test) => {
    const body = { name: d.name, type: d.type, min_level: d.min_level, kinds: d.kinds,
      debounce_min: d.debounce_min, rate_per_hour: d.rate_per_hour, resolved: d.resolved, enabled: d.enabled };
    if (isMail) {
      const m = d.email;
      body.email = { host: m.host.trim(), port: m.port === "" ? "" : Number.parseInt(m.port, 10), security: m.security,
        from: m.from.trim(), to: m.to.split(/[\s,;]+/).filter(Boolean), user: m.user.trim(),
        ca_file: m.security === "plain" ? "" : m.ca_file.trim(), digest: m.digest };
    } else {
      body.topic = d.topic;
      if (d.url || !d.id) body.url = d.url; // beim Ändern: leer = gespeicherte (gekürzt angezeigte) Adresse behalten
    }
    if (d.id) body.id = d.id;
    if (d.clearSecret) body.secret = "";
    else if (d.secret) body.secret = d.secret;
    if (ui.notifySaving) return;   // Doppelklick: sonst entstünden zwei gleiche Kanäle
    ui.notifySaving = true;
    for (const button of buttons.querySelectorAll("button.create")) button.disabled = true;
    const testing = test && !d.id && d.enabled;
    try {
      const { channel } = await apiPost("/api/notify/channels", body);
      if (d.id) toast("Gespeichert");
      else {
        if (!testing) toast(t("pages.notify_editor.created"));
        ui.notifyShow = channel.id;
      }
      ui.notifySaving = false;
      ui.notifyDraft = null;
      ui.notifyErrors = null;
      ctx.invalidate("notify");
      if (testing) await sendTest(ctx, channel.id);
      else ctx.rerender();
    } catch (error) {
      ui.notifySaving = false;
      ui.notifyErrors = error.message;
      d.more = true;   // der Fehler kann auch in einem eingeklappten Feld stecken
      toast(error.message, "crit");
      ctx.rerender();
      ctx.afterRender(() => document.querySelector("#notify-editor .field-error[role=alert]")?.scrollIntoView({ block: "nearest" }));
    }
  };

  const saveButton = (text, primary, test) => el("button", { type: "button", class: `button create${primary ? " primary" : ""}`,
    disabled: disabled || ui.notifySaving ? true : null, text, onclick: () => save(test) });
  const buttons = el("div", { class: "button-row" });
  const drawButtons = () => buttons.replaceChildren(
    ...(d.id ? [saveButton("Speichern", true, false)]
      : d.enabled ? [saveButton(t("pages.notify_editor.create_test"), true, true), saveButton(t("pages.notify_editor.create"), false, false)]
        : [saveButton(t("pages.notify_editor.create"), true, false)]),
    el("button", { type: "button", class: "button", text: "Abbrechen", onclick: () => { ui.notifyDraft = null; ui.notifyErrors = null; redrawTo(ctx, "[data-focus-key='channel-add']"); } }));
  drawButtons();
  return card(d.id ? `Kanal „${d.name}“ bearbeiten` : "Neuer Kanal", { id: "notify-editor", help: "notify_channel" },
    el("div", { class: "fields" },
      fieldBlock("Art", d.type === "webhook" ? "notify_webhook" : d.type === "apprise" ? "notify_apprise" : isMail ? "notify_email" : "notify_types", type, d.type === "apprise"
        ? "Die Apprise-API läuft als eigener Container und leitet an Telegram, Matrix, Signal und über 100 weitere Dienste weiter. Ein Compose-Beispiel steht in der Hilfe."
        : isMail ? t("pages.notify_email.type_hint") : null),
      isMail ? emailFields(cfg, d, disabled, targetChanged) : null,
      isMail ? null : fieldBlock("Adresse", "notify_target", url, d.urlHidden
        ? "Der Pfad der gespeicherten Adresse bleibt verborgen, weil dort oft ein Schlüssel steckt. Leer lassen = Adresse behalten."
        : "Nur `http://` oder `https://`. Trag die endgültige Adresse ein: ntp-gui folgt keinen Weiterleitungen."),
      topic && !isMail ? fieldBlock(fields.topic, "notify_target", dice ? el("div", { class: "notify-topic" }, topic, dice) : topic,
        dice ? t("pages.notify_editor.topic_hint") : null) : null,
      fieldBlock(isMail ? t("pages.notify_email.password") : fields.secret, isMail ? "notify_email" : "notify_secret",
        el("div", { class: "notify-secret" }, secret, clear, staleNote), isMail ? t("pages.notify_email.password_hint") : fields.secretHelp),
      isMail ? fieldBlock(t("pages.notify_email.digest"), "notify_email",
        switchControl(d.email.digest, t("pages.notify_email.digest"), (v) => { d.email.digest = v; }, disabled),
        t("pages.notify_email.digest_hint", { hour: cfg.email?.digest_hour ?? 6 })) : null,
      fieldBlock("Ab Stufe", "notify_filter", level, null)),
    el("details", { class: "explain-more notify-more", open: d.more ? true : null, ontoggle: (e) => { d.more = e.currentTarget.open; } },
      el("summary", {}, el("span", { text: t("pages.notify_editor.more") }), more),
      el("div", { class: "fields" },
      fieldBlock("Name", "notify_channel", name, "Nur für dich. Der Name steht nie in einer Nachricht."),
      fieldBlock("Arten", "notify_filter", kinds, d.kinds.length ? "Nur die markierten Arten." : "Keine markiert = **alle**, auch künftige."),
      fieldBlock(t("pages.notify_editor.pause"), "notify_debounce", number("debounce_min", 0, 1440, t("pages.notify_editor.pause_label"), "min"),
        "So lange kommt dieselbe Meldung nicht noch einmal. 0 = aus."),
      fieldBlock("Höchstens je Stunde", "notify_rate", number("rate_per_hour", 1, 600, "Höchstens je Stunde", "Nachrichten"), null),
      fieldBlock("„Behoben“ melden", "notify_resolved", switchControl(d.resolved, "Behoben melden", (v) => setMore({ resolved: v }), disabled), null),
      fieldBlock("Aktiv", "notify_enabled", switchControl(d.enabled, "Kanal aktiv", (v) => { setMore({ enabled: v }); drawButtons(); }, disabled), null))),
    errors ? el("p", { class: "field-error", role: "alert", text: errors }) : null,
    buttons);
}

// --- Zeitwächter-Ping (1.11) ------------------------------------------------------------------------
// Lebenszeichen an einen eigenen Wächter. Eingestellt wird er unter Einstellungen → Dashboard & Zugang;
// hier stehen Zustand, letztes Ergebnis und „Jetzt senden“. Die Adresse kommt vom Server nur gekürzt.
const HEARTBEAT_FLAVOR = {
  kuma: "pages.heartbeat.flavor.kuma", healthchecks: "pages.heartbeat.flavor.healthchecks", silent: "pages.heartbeat.flavor.silent",
};

/** Zeilen für Zustand und letztes Ergebnis – auch für den Einstellungs-Reiter (ohne Ziel-Zeile). */
export function heartbeatRows(hb, withTarget = false) {
  if (!hb || !hb.enabled) return [];
  const failed = typeof hb.error === "string" && hb.error;
  const sentText = hb.last_attempt == null ? t("pages.heartbeat.never")
    : failed ? badge(t("pages.heartbeat.state.error"), "crit")
      : hb.last_sent === "fail" ? badge(t("pages.heartbeat.state.fail"), "warn")
        : hb.last_sent === "up" && hb.held ? badge(t("pages.heartbeat.state.held"), "warn")
          : hb.last_sent === "up" ? badge(t("pages.heartbeat.state.up"), "good")
            : badge(t("pages.heartbeat.state.none"), "warn");
  const flavorKey = HEARTBEAT_FLAVOR[hb.flavor];
  return [
    withTarget && hb.url ? [t("pages.heartbeat.row.target"), el("span", { class: "mono", text: hb.url }), "heartbeat"] : null,
    [t("pages.heartbeat.row.mode"), `${flavorKey ? t(flavorKey) : "–"} · ${t("pages.heartbeat.interval", { seconds: hb.interval ?? "–" })}`, "heartbeat_mode"],
    [t("pages.heartbeat.row.last"), el("span", {}, sentText, hb.last_attempt != null ? ` ${fmtWhen(hb.last_attempt)}` : ""), "heartbeat_status"],
    [t("pages.heartbeat.row.last_ok"), hb.last_ok != null ? fmtWhen(hb.last_ok) : t("pages.heartbeat.never"), "heartbeat_status"],
    [t("pages.heartbeat.row.next"), hb.next != null ? fmtWhen(hb.next) : "–", "heartbeat_status"],
  ];
}

/** Fehlerzeile unter den Zeilen (letzter Fehler, Zahl der Fehlschläge in Folge). */
export function heartbeatError(hb) {
  if (!hb || !hb.enabled || !hb.error) return null;
  return el("p", { class: "field-error", role: "alert",
    text: t("pages.heartbeat.error", { error: hb.error, count: hb.failures ?? 1 }) });
}

// Sprung zum Feld in den Einstellungen; eingetragen wird nur dort.
const fieldHref = (key) => route("settings", "", `s=zugang&f=${key}`);

/** Ausgeschaltet: ein Satz und „Einrichten“, darunter bleibt, was gesendet würde. */
function offCard(id, options, key, disabled) {
  return card(t(`pages.${id}.title`), options, emptyState(t(`pages.${id}.off`)),
    disabled ? null : el("div", { class: "button-row" }, el("a", { class: "button", href: fieldHref(key), text: t("pages.notify_ways.setup") })),
    el("p", { class: "field-help", text: t(`pages.${id}.privacy`) }));
}

export function heartbeatCard(ctx, hb, disabled) {
  const ui = ctx.uiState;
  const send = async () => {
    ui.heartbeatBusy = true;
    try {
      const result = await apiPost("/api/notify/heartbeat/test", {});
      if (result.ok) toast(t("pages.heartbeat.sent_ok"));
      else if (!result.error && result.note) toast(t("pages.heartbeat.sent_none"), "warn");
      else toast(t("pages.heartbeat.sent_failed", { error: result.error || "?" }), "crit");
    } catch (error) { toast(error.message, "crit"); }
    ui.heartbeatBusy = false;
    ctx.invalidate("notify");
    ctx.rerender();
  };
  if (!hb?.enabled) return offCard("heartbeat", { help: "heartbeat", id: "heartbeat" }, "heartbeat_url", disabled);
  return card(t("pages.heartbeat.title"), { help: "heartbeat", id: "heartbeat", sub: t("pages.heartbeat.sub"),
    actions: el("button", { type: "button", class: "button", text: t("pages.heartbeat.send_now"),
      disabled: disabled || ui.heartbeatBusy ? true : null, onclick: send }) },
  kv(heartbeatRows(hb, true)),
  heartbeatError(hb),
  el("p", { class: "field-help" }, el("span", { text: `${t("pages.heartbeat.privacy")} ` })),
  el("p", { class: "field-help" }, el("span", { text: `${t("pages.heartbeat.where")} ` }),
    el("a", { class: "action-link", href: fieldHref("heartbeat_url"), text: t("pages.heartbeat.settings_link") })));
}

// --- MQTT an den eigenen Broker (1.15) ----------------------------------------------------------------
// Eingestellt unter Einstellungen → Dashboard & Zugang; hier stehen Verbindung, letzte Sendung, der letzte
// Fehler als fester Code und „Verbindung testen“. Zugangsdaten kommen vom Server nie zurück (nur „gesetzt“).
function mqttErrorText(code, fallback) {
  const key = `pages.mqtt.codes.${code}`;
  const text = t(key);
  return text && text !== key ? text : (fallback || code || "?");
}

/** Zeilen für Zustand und letzte Sendung – auch für den Einstellungs-Reiter (ohne Broker-Zeile). */
export function mqttRows(m, withTarget = false) {
  if (!m || !m.enabled) return [];
  const conn = m.connected ? badge(t("pages.mqtt.state.connected"), "good")
    : m.error ? badge(t("pages.mqtt.state.error"), "crit") : badge(t("pages.mqtt.state.connecting"), "warn");
  const access = m.password_set ? "pages.mqtt.access.password" : m.user_set ? "pages.mqtt.access.user" : "pages.mqtt.access.none";
  const onOff = (v) => (v ? t("pages.mqtt.on") : t("pages.mqtt.off_short"));
  return [
    [t("pages.mqtt.row.connection"), conn, "mqtt_status"],
    withTarget && m.broker ? [t("pages.mqtt.row.broker"), el("span", { class: "mono", text: m.broker }), "mqtt_security"] : null,
    withTarget && m.broker ? [t("pages.mqtt.row.access"), t(access), "mqtt_security"] : null,
    [t("pages.mqtt.row.topics"), el("span", {}, el("span", { class: "mono", text: `${m.prefix || "ntp-gui"}/state` }),
      ` · ${t("pages.mqtt.interval", { seconds: m.interval ?? "–" })}`), "mqtt_topics"],
    [t("pages.mqtt.row.extras"), `${onOff(m.events)} · ${onOff(m.discovery)}`, "mqtt_topics"],
    [t("pages.mqtt.row.last"), m.last_publish != null ? fmtWhen(m.last_publish) : t("pages.mqtt.never"), "mqtt_status"],
    !m.connected && m.next_retry != null ? [t("pages.mqtt.row.retry"), fmtWhen(m.next_retry), "mqtt_status"] : null,
  ];
}

/** Fehlerzeile (fester Code, übersetzt) und Zähler „zurückgehalten“. */
export function mqttError(m) {
  if (!m || !m.enabled) return null;
  const out = [];
  if (m.error) {
    out.push(el("p", { class: "field-error", role: "alert",
      text: t("pages.mqtt.error", { error: mqttErrorText(m.error, m.error_text), code: m.error, count: m.failures || 1 }) }));
  }
  if (m.withheld) out.push(el("p", { class: "field-help", text: t("pages.mqtt.withheld", { count: m.withheld }) }));
  return out.length ? out : null;
}

export function mqttCard(ctx, m, disabled) {
  const ui = ctx.uiState;
  const configured = Boolean(m && m.broker);
  const test = async () => {
    ui.mqttBusy = true;
    ctx.rerender();
    try {
      const result = await apiPost("/api/mqtt/test", {});
      if (result.ok) toast(t("pages.mqtt.test_ok"));
      else toast(t("pages.mqtt.test_failed", { error: mqttErrorText(result.error, result.message) }), "crit");
    } catch (error) { toast(error.message, "crit"); }
    ui.mqttBusy = false;
    ctx.invalidate("notify");
    ctx.rerender();
  };
  const options = { help: "mqtt", id: "mqtt",
    actions: configured ? el("button", { type: "button", class: "button", text: t("pages.mqtt.test"),
      disabled: disabled || ui.mqttBusy ? true : null, onclick: test }) : null };
  if (!m?.enabled) return offCard("mqtt", options, "mqtt_enable", disabled);
  return card(t("pages.mqtt.title"), { ...options, sub: t("pages.mqtt.sub") },
  kv(mqttRows(m, true)),
  mqttError(m),
  el("p", { class: "field-help" }, el("span", { text: `${t("pages.mqtt.privacy")} ` })),
  el("p", { class: "field-help" }, el("span", { text: `${t("pages.mqtt.where")} ` }),
    el("a", { class: "action-link", href: fieldHref("mqtt_enable"), text: t("pages.mqtt.settings_link") })));
}

// Zustand alle 15 s nachladen – aber nicht, solange jemand im Editor tippt, Text markiert hat oder eine Erklärung offen ist.
function watch(ctx, box) {
  clearInterval(refreshTimer);
  refreshTimer = setInterval(() => {
    if (!box.isConnected) { clearInterval(refreshTimer); refreshTimer = null; return; }
    if (document.hidden || isPopoverOpen() || ctx.uiState.notifyDraft || ctx.uiState.notifyBusy || ctx.uiState.heartbeatBusy || ctx.uiState.mqttBusy
      || ctx.uiState.pingDraft || ctx.uiState.pingBusy) return;
    if (String(window.getSelection?.() || "")) return;   // z. B. die geheime Adresse markiert: Neuzeichnen löschte die Auswahl
    ctx.expire("notify");   // scheitert die Abfrage, bleibt der letzte Stand stehen
    ctx.data("notify", "/api/notify", 0);
    ctx.expire("pings");
    ctx.data("pings", "/api/pings", 0);
  }, REFRESH_SECONDS * 1000);
}

// --- Alle Wege auf einen Blick --------------------------------------------------------------------------
/** Zustand der vier Wege: { id (Sprungziel), icon, name, text, tone }. pings: Antwort von /api/pings oder undefined. */
export function notifyWays(cfg, pings) {
  const channels = cfg.channels || [];
  const active = channels.filter((c) => c.enabled !== false);
  const broken = active.filter((c) => c.status?.state === "error");
  const hb = cfg.heartbeat || {};
  const m = cfg.mqtt || {};
  const entries = pings?.pings || [];
  const late = entries.filter((p) => p.state === "late" || p.state === "failed").length;
  return [
    { id: "kanaele", icon: "notify", name: t("pages.notify_ways.channels"), tone: broken.length ? "crit" : active.length ? "good" : "muted",
      text: broken.length ? t("pages.notify_ways.broken", { count: broken.length })
        : active.length ? t("pages.notify_ways.active", { count: active.length }) : t("pages.notify_ways.none") },
    { id: "heartbeat", icon: "diagnose", name: t("pages.heartbeat.title"), tone: !hb.enabled ? "muted" : hb.error ? "crit" : "good",
      text: !hb.enabled ? t("pages.notify_ways.off") : hb.error ? t("pages.notify_ways.error") : t("pages.notify_ways.on") },
    { id: "pings", icon: "instances", name: t("pages.pings.title"), tone: late ? "warn" : entries.length ? "good" : "muted",
      text: pings === undefined ? "–" : late ? t("pages.notify_ways.late", { count: late })
        : entries.length ? t("pages.notify_ways.watching", { count: entries.length }) : t("pages.notify_ways.none") },
    { id: "mqtt", icon: "sources", name: t("pages.mqtt.title"), tone: !m.enabled ? "muted" : m.connected ? "good" : m.error ? "crit" : "warn",
      text: !m.enabled ? t("pages.notify_ways.off") : m.connected ? t("pages.notify_ways.connected")
        : m.error ? t("pages.notify_ways.error") : t("pages.notify_ways.connecting") },
  ];
}

function waysRow(ctx, cfg) {
  return el("ul", { class: "ways", "aria-label": t("pages.notify_ways.label") }, notifyWays(cfg, ctx.data("pings", "/api/pings", 0)).map((way) =>
    el("li", {}, el("button", { type: "button", class: "way", "data-tone": way.tone,
      onclick: () => document.getElementById(way.id)?.scrollIntoView({ behavior: isStill() ? "auto" : "smooth", block: "start" }) },
    el("span", { class: "way-icon" }, icon(way.icon, 22)),
    el("span", { class: "way-name", text: way.name }),
    el("span", { class: "way-state", text: way.text })))));
}

export function render(ctx) {
  const cfg = ctx.data("notify", "/api/notify", 0);
  const ui = ctx.uiState;
  const disabled = ctx.readonly ? true : null;
  const out = [];
  // Eine Zeile sichtbar; Datenschutzfilter, Entprellen und „behoben“ stehen im ⓘ der Karte.
  out.push(pageIntro("Meldet Probleme aufs Handy (ntfy, Gotify), an Home Assistant (Webhook), per E-Mail über dein Mail-Relay oder über Apprise. "
      + "Ist ein Problem vorbei, kommt „behoben“ mit der Dauer. "
      + "Der **Datenschutzfilter** entfernt Koordinaten, öffentliche IP-Adressen und eigene Hostnamen. "
      + "Ohne Kanal verlässt keine Meldung den Server.", { help: "notify", title: "Benachrichtigungen" }));
  const failed = cfg === undefined ? ctx.dataError?.("notify", "/api/notify") : null;
  if (cfg === undefined && !failed) {
    out.push(card("Kanäle", {}, emptyState("Wird geladen …")));
    return out;
  }
  if (failed) {
    out.push(card("Kanäle", { class: "card-alert" }, emptyState(failed.status === 401 || failed.status === 403
      ? "Dafür brauchst du das Verwaltungsrecht: das Passwort oder einen Schlüssel mit „verwalten“."
      : `Konnte die Kanäle nicht laden (${failed.message || `HTTP ${failed.status}`}).`)));
    return out;
  }
  if (!cfg) {
    out.push(card("Kanäle", { class: "card-alert" }, emptyState("Konnte die Kanäle nicht laden. Dafür brauchst du das Verwaltungsrecht.")));
    return out;
  }
  if (ctx.readonly) out.push(card("Gesperrt", { class: "card-alert" }, emptyState("`WEB_READONLY=true` ist gesetzt. Du kannst Kanäle nur ansehen.")));
  const channels = cfg.channels || [];
  out.push(waysRow(ctx, cfg));
  const list = channels.length
    ? el("ul", { class: "notify-list" }, channels.map((c) => channelCard(ctx, cfg, c, disabled)))
    : emptyState("Noch kein Kanal. Am schnellsten geht **ntfy**: Installier die App auf dem Handy, denk dir ein Thema aus, trag es hier ein und schick eine Testnachricht.");
  const full = channels.length >= ((cfg.limits || {}).channels || 10);
  const type = newWanted(ui);
  if (type !== null && !disabled && !full) {
    // Angefangenes bleibt; ein unberührtes Formular darf die Art wechseln.
    const old = ui.notifyDraft;
    if (!old || JSON.stringify(old) === JSON.stringify(blankDraft(cfg, old.type))) {
      ui.notifyDraft = blankDraft(cfg, TYPE_FIELDS[type] || type === "email" ? type : "ntfy");
      ui.notifyErrors = null;
    }
    // Die Karten unter dem Editor laden nach; app.js stellt die alte Rollposition wieder her.
    ctx.afterRender(() => setTimeout(() => {
      document.getElementById("notify-editor")?.scrollIntoView({ block: "start" });
      document.querySelector("#notify-editor :is(input, select)")?.focus({ preventScroll: true });
    }, 0));
  }
  out.push(card("Kanäle", { help: "notify_channel", id: "kanaele",
    actions: ui.notifyDraft ? null : el("button", { type: "button", class: "button primary", "data-focus-key": "channel-add", text: "+ Kanal", disabled: disabled || full ? true : null,
      onclick: () => { ui.notifyDraft = blankDraft(cfg); ui.notifyErrors = null; redrawTo(ctx, "#notify-editor :is(input, select)"); } }) }, list));
  ctx.afterRender(() => watch(ctx, list));
  if (ui.notifyDraft) out.push(editorCard(ctx, cfg, disabled));
  out.push(heartbeatCard(ctx, cfg.heartbeat, disabled));
  out.push(...pingCards(ctx, disabled));
  out.push(mqttCard(ctx, cfg.mqtt, disabled));
  out.push(card("Link zum Dashboard", { help: "notify_link" },
    kv([["Adresse", cfg.dashboard_url ? el("span", { class: "mono", text: cfg.dashboard_url }) : "nicht gesetzt, Nachrichten ohne Link", "notify_link"]]),
    el("p", { class: "field-help" }, rich("Einstellen unter **Einstellungen → Dashboard & Zugang → Erweitert** (`NOTIFY_DASHBOARD_URL`). "),
      el("a", { class: "action-link", href: fieldHref("notify_dashboard_url"), text: "Zu den Einstellungen →" }))));
  out.push(el("p", { class: "field-help notify-foot" }, `Stand ${fmtTime(serverTime())}. Klappt eine Zustellung nicht, versucht ntp-gui es nach 30 s, 2 min und 10 min erneut. Danach verwirft es die Nachricht und vermerkt das im Ereignisprotokoll.`));
  return out;
}
