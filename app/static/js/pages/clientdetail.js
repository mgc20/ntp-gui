// Detailseite eines Clients: #/clients/<adresse>
// (#/clients/geraet/<kennung>, wenn es gerade keine Adresse hat).
// Verlauf der Abweichung, Abstand/Poll, Zustand mit Grund, vermutete Software, regelmäßige Prüfung, „Aktiv nachmessen“.
// Alles kommt aus /api/clients/detail. Name, Notiz, Grenzen und Prüfung ändert der Dialog „Verwalten“ (devicedialog.js);
// hier wird nur die erwartete Software gespeichert und nachgemessen (Admin).
import { el, apiPost, fmtDuration, fmtNumber, fmtSeconds, fmtTime, fmtLogInterval, fmtPpm, fmtDate, isNum, serverTime } from "../util.js";
import { card, statCard, statGroup, infoButton, badge, kv, emptyState, toast, rangePicker, chartCard, explainLine } from "../ui.js";
import { lineChart } from "../charts.js";
import { axisSeconds } from "../clockhistory.js";
import { t as tr } from "../i18n.js";
import { STATES, deviceState, isSilent } from "./clientstate.js";
import { run as findCause } from "./troubleshoot.js";
import { checkCard } from "./owndevices.js";
import { openDevice, openListSettings, suggestionNote, answerSuggestion } from "./devicedialog.js";
import { agoText, deviceView, refreshDevices } from "../devicemodel.js";

// --- Gemeinsame Helfer (auch für die Client-Liste) -----------------------------
export const STATE_TONE = { ok: "good", "falsche Uhr": "crit", verschleiert: "muted", "ohne Zeitstempel": "muted" };
export const STATE_SHORT = { ok: "messbar", "falsche Uhr": "messbar", verschleiert: "verschleiert",
  "ohne Zeitstempel": "ohne Zeitstempel" };

export function fmtOffset(value, digits = 3) {
  if (!isNum(value)) return "–";
  const abs = Math.abs(value);
  if (abs >= 86400) return `${value > 0 ? "+" : "−"}${fmtDuration(abs)}`;
  return fmtSeconds(value, digits, true);
}

export function offsetTone(value) {
  if (!isNum(value)) return "muted";
  const abs = Math.abs(value);
  return abs < 0.005 ? "good" : abs < 0.5 ? "warn" : "crit";
}

export function fmtInterval(seconds) {
  if (!isNum(seconds)) return "–";
  if (seconds < 10) return `${fmtNumber(seconds, 1, { group: false })} s`;
  return fmtDuration(seconds);
}

export function clientHref(address) {
  return `#/clients/${encodeURIComponent(address)}`;
}

const RANGES = [3600, 21600, 86400, 604800];
const CHECK_RANGE = 86400;   // Standard des Servers für den Verlauf der Prüfung
const BY_ID = "geraet/";

function rangeGroup(current, onChange) {
  return rangePicker({ value: current, onChange, options: RANGES, focusKey: "clientrange" });
}

// --- Aktiv nachmessen ---------------------------------------------------------------
const probeBusy = new Set();

function probeCard(ctx, ip, detail) {
  const results = ctx.uiState.clientProbe || (ctx.uiState.clientProbe = {});
  const result = results[ip];
  const busy = probeBusy.has(ip);
  const run = async () => {
    probeBusy.add(ip);
    ctx.rerender();
    try {
      results[ip] = await apiPost("/api/clients/probe", { ip });
    } catch (error) {
      toast(error.message, "warn");
    }
    probeBusy.delete(ip);
    ctx.rerender();
  };
  const allowed = detail.probe_allowed && !ctx.readonly;
  const button = el("button", { type: "button", class: "button", disabled: busy || !allowed || null,
    text: busy ? "Messe …" : "Aktiv nachmessen", onclick: run });
  let body;
  if (!result) {
    body = explainLine(detail.probe_allowed
      ? "Schickt **eine** NTP-Anfrage an das Gerät (Port 123, 2 s Zeitlimit). Antwortet es, siehst du seine Uhr auch dann, "
        + "wenn es in Anfragen keine echte Uhrzeit sendet. Das klappt bei Routern, NAS und manchen Kameras."
      : detail.probe_blocked || "Nachmessen geht nur bei Geräten mit privater Adresse, die diesen Server schon gefragt haben.",
    { class: "empty-note", title: "Aktiv nachmessen" });
  } else if (!result.answered || !isNum(result.offset)) {
    body = el("p", { class: "card-sub" }, el("strong", { text: `${fmtTime(result.t)}: ` }), el("span", { text: result.text }));
  } else {
    body = el("div", {},
      kv([
        ["Uhr geht falsch um", el("span", { class: "offset-value", "data-tone": offsetTone(result.offset), text: fmtOffset(result.offset) }), "client_probe"],
        ["Laufzeit hin und zurück", fmtSeconds(result.rtt, 3), "client_probe"],
        ["Stratum des Geräts", String(result.stratum ?? "–"), "client_probe"],
      ]),
      el("p", { class: "card-sub" }, el("span", { text: `${fmtTime(result.t)}: ${result.text}` })));
  }
  return card("Aktiv nachmessen", { help: "client_probe", actions: button }, body);
}

// --- Vermutete Software -------------------------------------------------------------
/** „Erwartete Software“: gespeichert wird nur diese Angabe, die Grenzen des Geräts bleiben, wie sie sind. */
function expectRow(ctx, detail) {
  const device = detail.device;
  if (!device || !(detail.expect_options || []).length) return null;
  const saved = detail.rule?.expect || "";
  const drafts = ctx.uiState.clientExpect || (ctx.uiState.clientExpect = {});
  const label = tr("pages.device.expect.label");
  const select = el("select", { disabled: ctx.readonly || null, "aria-label": label, "data-focus-key": "device-expect" },
    el("option", { value: "", text: tr("pages.device.expect.none") }), detail.expect_options.map((o) => el("option", { value: o.key, text: o.label })));
  select.value = drafts[device.id] ?? saved;
  const save = async () => {
    button.disabled = true;
    try {
      await apiPost("/api/clients/devices", { action: "update", items: [{ id: device.id, rev: device.rev || 0 }], rule: { expect: select.value } });
      delete drafts[device.id];
      toast(tr("pages.device.saved"));
      ctx.expire?.(`clientdetail:${device.id}`);
      ctx.expire?.(`clientdetail:${detail.address}`);
      ctx.expire?.("clientgroups");
      refreshDevices(ctx);
    } catch (error) {
      toast(error.message, "crit");
      button.disabled = false;
    }
  };
  const button = el("button", { type: "button", class: "button", text: tr("pages.device.save"), disabled: ctx.readonly || select.value === saved || null,
    "data-focus-key": "device-expect-save", onclick: save });
  select.addEventListener("change", () => {
    if (select.value === saved) delete drafts[device.id]; else drafts[device.id] = select.value;
    button.disabled = Boolean(ctx.readonly) || select.value === saved;
  });
  return el("div", { class: "field device-expect" },
    el("div", { class: "field-head" }, el("span", { class: "field-label" }, label, " ", infoButton("client_rule_expect", label))),
    el("div", { class: "inline-input" }, select, ctx.readonly ? null : button));
}

function softwareCard(ctx, detail) {
  const sw = detail.software || {};
  const list = sw.candidates || [];
  return card("Vermutete Client-Software", { help: "client_software",
    badge: badge("Vermutung", "warn", "Aus Hinweisen geschätzt, kein Beweis") },
  detail.expect_mismatch ? el("p", { class: "client-mismatch", text: detail.expect_mismatch }) : null,
  list.length ? el("ul", { class: "client-guess" }, list.map((c) => el("li", {},
    el("div", { class: "client-guess-head" }, el("strong", { text: c.label }),
      badge(c.confidence, c.confidence === "wahrscheinlich" ? "good" : "muted")),
    el("ul", { class: "client-guess-reasons" }, (c.reasons || []).map((r) => el("li", { text: r }))))))
    : emptyState("Zu wenig Hinweise für eine Vermutung."),
  (sw.basis || []).length ? el("p", { class: "field-help", text: `Grundlage: ${sw.basis.join(" · ")}` }) : null,
  expectRow(ctx, detail));
}

// --- Clients 3 (1.5): Uhrgüte, Regeln, NTS -------------------------------------------
export function qualityBadge(q) {
  if (!q || !isNum(q.score)) return badge(q?.grade || "–", "muted", q?.text || null);
  return badge(`${q.score} · ${q.grade}`, q.tone || "muted", q.text || null);
}

// Gang eines Clients: ganze ppm, unter 10 ppm mit einer Nachkommastelle, immer mit Vorzeichen.
function driftPpm(value) {
  return fmtPpm(value, { digits: isNum(value) && Math.abs(value) < 10 ? 1 : 0, signed: true });
}

// Gangabweichung aus der Uhrgüte: gemessen (drift_ppm) oder – bei gleichmäßigen Abständen – nur eine
// Obergrenze (drift_bound_ppm), weil fester Versatz und Gang dann nicht zu trennen sind.
export function fmtDrift(q) {
  if (!q) return "–";
  if (isNum(q.drift_ppm)) return driftPpm(q.drift_ppm);
  if (isNum(q.drift_bound_ppm)) {
    const v = Math.abs(q.drift_bound_ppm);
    return `höchstens ${fmtNumber(v, v < 10 ? 1 : 0, { group: false })} ppm`;
  }
  return "–";
}

function qualityCard(detail) {
  const q = detail.quality;
  if (!q) return null;
  const parts = q.components || [];
  return card("Uhrgüte", { help: "client_quality", badge: qualityBadge(q),
    sub: q.text || null },
  kv([
    ["Gangabweichung", isNum(q.drift_ppm) ? `${driftPpm(q.drift_ppm)}${isNum(q.drift_err_ppm) ? ` (± ${fmtNumber(q.drift_err_ppm, 1)})` : ""}` : fmtDrift(q), "client_drift"],
    ["Abfrage-Intervall", fmtInterval(q.interval), "client_typical_interval"],
    ["Streuung", isNum(q.jitter) ? `± ${fmtOffset(q.jitter).replace(/^[+−]/, "")}` : "–", "client_quality_parts"],
    ["Messungen ausgewertet", fmtNumber(q.n || 0), "client_quality"],
  ]),
  parts.length ? el("h3", { class: "mini-head" }, tr("pages.clients.detail.points"), " ", infoButton("client_quality_parts", tr("pages.clients.detail.points"))) : null,
  parts.length ? el("ul", { class: "quality-parts", "aria-label": "Bestandteile der Uhrgüte" }, parts.map((c) =>
    el("li", {},
      el("span", { class: "quality-part-label", text: c.label }),
      el("span", { class: "quality-part-bar", "aria-hidden": "true" },
        el("span", { class: "quality-part-fill", style: `width:${(c.points / c.max) * 100}%` })),
      el("span", { class: "quality-part-points", text: `${c.points}/${c.max}` }),
      el("span", { class: "field-help", text: c.text })))) : null);
}

function ntsCard(detail) {
  const nts = detail.nts;
  if (!nts) return null;
  const tone = nts.uses ? "good" : nts.server ? "muted" : "muted";
  const can = nts.can === true ? "ja" : nts.can === false ? "nein" : "je nach Variante";
  return card("NTS für dieses Gerät", { help: "client_nts",
    badge: badge(nts.uses ? "nutzt NTS" : nts.server ? "kein NTS" : "NTS-Server aus", tone) },
  kv([
    ["NTS-Server hier", nts.server ? "an" : "aus", "client_nts"],
    ["Nutzt NTS", nts.uses === null ? "–" : nts.uses ? `ja (${fmtNumber(nts.nts_ke || 0)} Schlüsselaustausche)` : "nein", "client_nts"],
    ["Software kann NTS", can, "client_nts"],
  ]),
  explainLine([nts.text, nts.how].filter(Boolean).join(" "), { class: "field-help", title: "NTS für dieses Gerät", max: 120 }));
}

// Zähler aus chronyd („chronyc clients“). Kennt die eigene Messung das Gerät noch nicht (aus oder gerade
// gestartet), steht hier wenigstens, was chrony weiß – statt „keine Daten“.
export function ownKnown(detail) {
  return Boolean(detail.entry && Object.keys(detail.entry).length) || (detail.samples || []).length > 0;
}

// Kennt nur chrony das Gerät, kommen „Zuletzt“ und „Anfragen“ aus chronyd – sonst widerspräche die
// Kachelreihe („0 Anfragen“) der Karte „Laut chrony“ darunter. Sonst gilt wie in der Liste chronys Alter vor dem eigenen.
// stale: Die eigene Messung steht (aus oder ausgefallen), chronyd hat das Gerät aber danach noch gesehen. Dann ist es nicht
// verstummt, und der letzte Messwert sagt nichts mehr über jetzt. now: Serverzeit, denn damit ist last_seen gestempelt.
export function seenFacts(detail, now = serverTime()) {
  const entry = detail.entry || {};
  const c = !ownKnown(detail) && detail.chrony ? detail.chrony : null;
  if (c) {
    return { age: isNum(c.ntp_last_rx) ? Math.max(0, c.ntp_last_rx) : null, requests: isNum(c.ntp_packets) ? c.ntp_packets : 0,
      lastText: "laut chrony", source: "chrony", silent: null, stale: false, ownAge: null };
  }
  const ownAge = isNum(entry.last_seen) ? Math.max(0, now - entry.last_seen) : null;
  const rx = isNum(detail.chrony?.ntp_last_rx) ? Math.max(0, detail.chrony.ntp_last_rx) : null;
  const stale = rx !== null && ownAge !== null && rx + 60 < ownAge && !isSilent(entry, detail.chrony, rx)
    && Boolean(detail.silent || isSilent(entry, null, ownAge));
  return { age: rx ?? ownAge, requests: entry.requests || 0, lastText: stale ? "laut chrony" : fmtDate(entry.last_seen),
    source: "own", silent: stale ? null : detail.silent || null, stale, ownAge };
}

export function chronyCard(detail) {
  const c = detail.chrony;
  if (!c) return null;
  const known = ownKnown(detail);
  return card("Laut chrony", { help: "client_packets" },
    kv([
      ["Anfragen", fmtNumber(c.ntp_packets), "client_packets"],
      ["Verworfen", fmtNumber(c.ntp_dropped), "client_dropped"],
      ["Intervall", fmtLogInterval(c.ntp_interval), "client_interval"],
      ["Zuletzt", isNum(c.ntp_last_rx) ? `vor ${fmtDuration(c.ntp_last_rx)}` : "–", "client_last"],
    ]),
    known ? null : explainLine("ntp-gui hat das Gerät noch nicht gemessen. Die Messung ist aus oder gerade gestartet. Deshalb bleiben "
      + "Abweichung, Verlauf und Software leer. Die Zähler oben kommen von chronyd.", { class: "field-help", title: "Laut chrony", max: 90 }));
}

// --- Antwort: Geht die Uhr richtig? ----------------------------------------------------
/**
 * Erste Zeile der Detailseite und des Steckbriefs: derselbe Zustand wie in der Liste (clientstate.js), ein Satz dazu
 * und bei Auffälligem der Weg zur Ursache. detail: Antwort von /api/clients/detail oder /pass, seen: seenFacts().
 */
export function deviceAnswer(ctx, detail, seen, { actions = true } = {}) {
  const entry = detail.entry || {};
  const current = seen.stale ? { ...entry, measurable: false } : entry;
  const chatty = (ctx.data("clientoverview", "/api/clients/overview", 15)?.chatty || []).some((item) => item.address === detail.address);
  // Wird das Gerät auch geprüft, gilt derselbe Zustand wie in der Liste: Der auffälligere Befund gewinnt.
  const view = detail.device && !seen.stale && (detail.device.check || !detail.address) ? deviceView(detail.device, serverTime()) : null;
  const state = view ? view.state : seen.silent ? "silent" : deviceState({ entry: current, client: detail.chrony, age: seen.age, chatty });
  const { tone, shape } = STATES[state] || STATES.unknown;
  const last = isNum(seen.age) ? agoText(seen.age, "pages.clients.detail.last") : "";
  const offset = view ? (isNum(view.offset) ? fmtOffset(view.offset) : "") : current.measurable && isNum(entry.ewma) ? fmtOffset(entry.ewma) : "";
  // „fragt sehr oft“ sagt nichts über die Uhr: Die Abweichung steht deshalb mit ihrem Namen dabei.
  const value = { wrong: offset, off: offset, ok: offset, silent: last,
    chatty: offset && tr("pages.clients.detail.offset", { value: offset }) }[state];
  const why = state === "silent" ? seen.silent
    : seen.stale ? tr("pages.clients.detail.stale", { time: fmtDuration(seen.ownAge) })
    : !detail.address && detail.device ? null
    : state === "unknown" ? detail.measurable_reason || entry.state_text : detail.quality?.text;
  // „stumm“ steht schon mit Erklärung im Kopf. Die Zahl oben kann aus der Prüfung stammen, die Kacheln darunter zeigen die mitgelesene Uhr.
  const extras = [...(view?.extras || []).filter((key) => !key.endsWith(".muted")).map((key) => tr(key)),
    ["check", "chrony"].includes(view?.offsetFrom) ? tr(`pages.device.check.from_${view.offsetFrom}`) : null].filter(Boolean).join(" · ");
  const search = () => {
    window.location.hash = "#/clients/probleme";
    findCause(ctx, detail.address);
  };
  return el("section", { class: "card device-answer", "data-tone": tone },
    el("span", { class: "state-mark", "data-shape": shape, "data-tone": tone, "aria-hidden": "true" }),
    el("div", { class: "device-answer-text" },
      el("h2", {}, el("span", { class: "device-answer-state", text: tr(`pages.clients.state.${state}`) }), value ? el("span", { class: "device-answer-value", text: value }) : null),
      why ? el("p", { text: why }) : null,
      extras ? el("p", { text: extras }) : null),
    actions && detail.address && tone !== "good" && state !== "off" && state !== "unknown"
      ? el("button", { type: "button", class: "button primary no-print", text: tr("pages.clients.detail.find_cause"), onclick: search }) : null);
}

// --- Seite --------------------------------------------------------------------------
function sectionHead(title) {
  return el("div", { class: "toolbar section-head" }, el("h2", { class: "section-title", text: title }));
}

/** Zwei Spalten mit Karten in natürlicher Höhe – keine leeren Flächen neben hohen Karten. */
function columns(...sides) {
  return el("div", { class: "grid-2 grid-natural" }, sides.map((cards) => el("div", { class: "card-column" }, cards)));
}

/** Kopf: Name, Adresse, Notiz, „Verwalten“ und was gerade für das Gerät gilt (stumm, Alarm offen, frühere Adresse, Vorschlag). */
function head(ctx, detail, id) {
  const device = detail.device || {};
  const manage = (focus = null) => openDevice(ctx, id, { focus });
  const name = detail.name || device.name;
  const address = detail.address || device.check?.address;
  const former = detail.former;
  const answer = async (action) => {
    try {
      const after = await answerSuggestion(ctx, device, action);
      toast(tr("pages.device.saved"));
      if (after?.id && window.location.hash.startsWith(`#/clients/${BY_ID}`)) window.location.hash = `#/clients/${BY_ID}${encodeURIComponent(after.id)}`;
    } catch (error) {
      toast(error.message, "crit");
    }
  };
  const lines = [
    detail.note ? el("p", { class: "device-note", text: detail.note }) : null,
    device.mute ? el("p", { class: "device-state-line" }, el("strong", { text: tr("pages.device.mute_short") }), ` ${tr("pages.device.mute_text")}`) : null,
    former ? el("p", { class: "device-state-line" }, tr("pages.device.former", { time: fmtDate(former.until) }), " ",
      el("a", { href: `#/clients/${BY_ID}${encodeURIComponent(former.id)}`, text: former.name || tr("pages.device.unnamed") })) : null,
    !detail.address && !device.check ? el("p", { class: "device-state-line", text: lastAddress(detail) }) : null,
    ctx.readonly || device.suggestion?.kind === "v6" ? null : suggestionNote(device, answer),
  ].filter(Boolean);
  return [el("div", { class: "client-head" },
    el("h1", { class: "client-title", text: name || address || id }),
    (device.alarms || []).length ? badge(tr("pages.device.alarm_open"), "warn",
      device.alarms.map((key) => tr(`pages.device.alarm.${key === "silent" ? "silent" : "offset"}`)).join(", ")) : null,
    name && address ? el("span", { class: "mono client-sub", text: address }) : null,
    detail.rdns ? el("span", { class: "mono client-sub", text: detail.rdns }) : null,
    el("div", { class: "button-row client-pass-link" },
      el("button", { type: "button", class: "button primary", text: tr("pages.device.manage"), "data-focus-key": "device-manage", onclick: () => manage() }),
      detail.address ? el("a", { class: "button", href: `${clientHref(detail.address)}/pass`, text: "Steckbrief" }) : null,
      detail.address ? infoButton("client_pass", "Steckbrief") : null)),
  lines.length ? el("div", { class: "device-lines" }, lines) : null];
}

/** Alle aktuellen Adressen untereinander, die gerade benutzte zuerst. */
function addressText(detail) {
  const all = [detail.address, ...(detail.device?.addresses || [])].filter((ip, i, list) => ip && list.indexOf(ip) === i);
  return el("span", { class: "device-address-list" }, all.length ? all.map((ip) => el("span", { class: "mono", text: ip })) : "–");
}

function lastAddress(detail) {
  const last = (detail.address_list || []).filter((item) => isNum(item.until)).sort((a, b) => b.until - a.until)[0];
  return last ? tr("pages.device.no_address_last", { address: last.ip, time: fmtDate(last.until) }) : tr("pages.device.no_address");
}

/** Karte der regelmäßigen Prüfung, oder der Weg dorthin. */
function checkPart(ctx, detail, id, range) {
  if (!detail.device) return null;
  if (detail.check_detail) {
    return checkCard(ctx, detail.check_detail, detail.device, { range, manage: (focus) => openDevice(ctx, id, { focus }), settings: () => openListSettings(ctx),
      onRange: (seconds) => { ctx.uiState.deviceCheckRange = seconds; ctx.rerender(); } });
  }
  return card(tr("pages.device.check.card"), { id: "device-check", help: "own_devices",
    actions: ctx.readonly ? null : el("button", { type: "button", class: "button", text: tr("pages.device.check.start"), "data-focus-key": "device-check-edit",
      onclick: () => openDevice(ctx, id, { focus: "check" }) }) },
  el("p", { class: "empty-note", text: tr("pages.device.check.card_off") }));
}

/** Detailseite. ip: Adresse aus #/clients/<ip>. Mit id (Kennung aus /api/clients/devices) wird statt der Adresse das
 * Gerät geholt, auch wenn es gerade keine hat (#/clients/geraet/<id>). */
export function renderDetail(ctx, ip, { id = null } = {}) {
  // Auch der Unterpfad als Ganzes (geraet/<id>) führt zum Gerät.
  if (!id && ip?.startsWith(BY_ID)) { id = ip.slice(BY_ID.length); ip = null; }
  const range = ctx.uiState.clientRange || 86400;
  const checkRange = ctx.uiState.deviceCheckRange || CHECK_RANGE;
  const key = `clientdetail:${id || ip}`;
  const url = `/api/clients/detail?${id ? `id=${encodeURIComponent(id)}` : `ip=${encodeURIComponent(ip)}`}&range=${range}`
    + (checkRange === CHECK_RANGE ? "" : `&check_range=${checkRange}`);
  const detail = ctx.data(key, url, 15);
  ip = ip || detail?.address || detail?.device?.name || id;
  const back = el("p", { class: "client-back" }, el("a", { href: "#/clients", text: "← Alle Geräte" }));
  const failed = detail === undefined ? ctx.dataError?.(key, url) : null;
  if (failed && failed.status === 400) {
    return [back, card(ip, { help: "client_detail" },
      emptyState("Im Link steht keine gültige IPv4- oder IPv6-Adresse. Wähle das Gerät unter **Alle Geräte**."))];
  }
  if (failed && failed.status !== 404) {
    return [back, card(ip, { help: "client_detail" },
      emptyState(`Konnte die Daten des Geräts nicht laden (${failed.message}). Neuer Versuch läuft.`))];
  }
  if (detail === undefined && !failed) return [back, emptyState("Lade Daten des Geräts …")];
  if (!detail || !(detail.address || detail.device)) {
    return [back, card(ip, { help: "client_detail" },
      emptyState("Zu diesem Gerät gibt es keine Daten. Es hat diesen Server nicht gefragt, seit die Messung läuft, "
        + "oder seine Daten sind älter als 30 Tage."))];
  }
  const target = detail.device?.id || `ip:${detail.address}`;
  // Nur geprüft oder gerade ohne Adresse: Es gibt keine Anfragen, also auch keine Kennzahlen und Verläufe dazu.
  if (!detail.address && !(detail.samples || []).length) {
    return [back, ...head(ctx, detail, target), deviceAnswer(ctx, detail, seenFacts(detail)), checkPart(ctx, detail, target, checkRange)];
  }
  const entry = detail.entry || {};
  const samples = detail.samples || [];
  const title = detail.name || detail.device?.name || detail.address;
  const seen = seenFacts(detail);
  const age = seen.age;
  const viaChrony = seen.source === "chrony";
  const known = ownKnown(detail);
  const end = ctx.status.system?.time;

  const offsets = samples.filter((s) => isNum(s[1])).map((s) => [s[0], s[1]]);
  const intervals = samples.filter((s) => isNum(s[4])).map((s) => [s[0], s[4]]);
  const polls = samples.filter((s) => isNum(s[2]) && s[2] > 0 && s[2] <= 17).map((s) => [s[0], 2 ** s[2]]);
  const offsetSeries = [{ id: "offset", label: "Abweichung", color: "var(--accent)", points: offsets }];
  const intervalSeries = [
    { id: "interval", label: "Abstand", points: intervals },
    { id: "poll", label: "Poll-Feld", points: polls },
  ];
  const offsetEmpty = entry.measurable === false ? "Nicht messbar: Das Gerät schickt keine echte Uhrzeit" : "Noch zu wenige Messwerte";
  const setRange = (seconds) => { ctx.uiState.clientRange = seconds; ctx.rerender(); };
  const mac = detail.mac;
  const macText = mac ? `${mac.mac}${mac.random ? " (zufällig gewählt)" : ""}` : "–";
  const vendorText = !mac ? "–" : mac.random ? "– (zufällige MAC verrät keinen Hersteller)"
    : mac.vendor || (mac.vendor_list ? "unbekannt" : "– (keine Herstellerliste im Image)");
  const stateBadge = badge(STATE_SHORT[entry.state] || "–", STATE_TONE[entry.state] || "muted", entry.state_text);

  return [
    back,
    ...head(ctx, detail, target),
    deviceAnswer(ctx, detail, seen),
    statGroup([
      statCard({ label: "Abweichung", help: "client_offset", value: entry.measurable ? fmtOffset(entry.ewma) : "–",
        tone: entry.measurable && !seen.stale ? offsetTone(entry.ewma) : "muted",
        note: entry.measurable && isNum(entry.min) ? `${fmtOffset(entry.min)} … ${fmtOffset(entry.max)}` : (entry.state_text || (viaChrony ? "noch nicht gemessen" : "noch keine Anfrage")) }),
      statCard({ label: "Zuletzt", help: "client_seen", value: isNum(age) ? `vor ${fmtDuration(age)}` : "–",
        tone: seen.silent ? "warn" : "muted", note: seen.silent || seen.lastText }),
      statCard({ label: "Typischer Abstand", help: "client_typical_interval", value: fmtInterval(entry.interval),
        tone: isNum(entry.interval) && entry.interval < 8 ? "warn" : "muted",
        note: isNum(entry.poll) ? `Poll-Feld ${entry.poll}${entry.poll === 0 ? " (nicht gesetzt)" : ""}` : "Poll-Feld unbekannt" }),
      statCard({ label: "NTP-Version", help: "client_version", value: isNum(entry.version) ? String(entry.version) : "–",
        tone: "muted", note: `${fmtNumber(seen.requests)} Anfragen${viaChrony ? " (laut chrony)" : ""}` }),
      statCard({ label: "Uhrgüte", help: "client_quality", value: isNum(detail.quality?.score) ? String(detail.quality.score) : "–",
        unit: isNum(detail.quality?.score) ? "/100" : null, tone: detail.quality?.tone || "muted",
        note: isNum(detail.quality?.drift_ppm) || isNum(detail.quality?.drift_bound_ppm)
          ? `${detail.quality.grade} · ${fmtDrift(detail.quality)}` : (detail.quality?.grade || "–") }),
    ], { title: tr("pages.clients.detail.state") }),
    // Kennt nur chrony das Gerät, steht seine Karte vorn: Mehr weiß ntp-gui noch nicht.
    known ? null : chronyCard(detail),
    sectionHead(tr("pages.clients.detail.history")),
    // chartCard: ohne Messwerte eine Zeile statt einer leeren Fläche; gleichbleibend → „stabil um …“.
    chartCard(ctx, { title: "Abweichung über die Zeit", help: "client_offset_chart", key: `client-offset:${ip}`,
      actions: rangeGroup(range, setRange), series: offsetSeries, format: fmtOffset, flatAbs: 0.0005,
      sub: `Jeder Punkt ist eine Anfrage, höchstens eine alle 2 min. ntp-gui speichert sie ${fmtNumber(detail.retention_days || 7)} Tage.`,
      emptyText: entry.measurable === false ? "nicht messbar: Das Gerät schickt keine echte Uhrzeit" : undefined,
      draw: (host) => lineChart(host, {
        key: `client-offset:${ip}`, series: offsetSeries,
        format: fmtOffset, axisFormat: axisSeconds, range, end, ariaLabel: `Abweichung der Uhr von ${title} über die Zeit`,
        emptyText: offsetEmpty,
      }) }),
    chartCard(ctx, { title: "Abstand der Anfragen und Poll", help: "client_interval_chart", key: `client-interval:${ip}`,
      series: intervalSeries, flat: false,
      draw: (host) => lineChart(host, {
        key: `client-interval:${ip}`, series: intervalSeries,
        format: fmtInterval, range, end, scale: "log", zeroLine: false,
        hidden: ctx.uiState.clientIntervalHidden || new Set(),
        onToggle: (id) => {
          const set = ctx.uiState.clientIntervalHidden || (ctx.uiState.clientIntervalHidden = new Set());
          if (set.has(id)) set.delete(id); else set.add(id);
          ctx.rerender();
        },
        ariaLabel: `Abstand der Anfragen und Poll-Feld von ${title}`, emptyText: "Noch zu wenige Anfragen",
      }) }),
    sectionHead(tr("pages.clients.detail.facts")),
    columns([card("Gerät", { help: "client_detail" },
        kv([
          ["Adresse", addressText(detail), "client_address"],
          ["Name aus dem DNS", detail.rdns || (detail.rdns_skipped ? "nicht abgefragt" : "kein Eintrag"), "client_rdns"],
          ["MAC-Adresse", macText, "client_mac"],
          ["Hersteller", vendorText, "client_mac"],
          ["VLAN", isNum(entry.vlan) ? String(entry.vlan) : "–", "client_vlan"],
          ["Gruppe", detail.group ? `${detail.group.name} (${detail.group.network})` : "ohne Gruppe", "client_group"],
          ["Zuerst gesehen", fmtDate(entry.first_seen), "client_seen"],
          ["Zuletzt gesehen", seen.stale ? `vor ${fmtDuration(age)} (laut chrony)` : fmtDate(entry.last_seen), "client_seen"],
          ["Anfragen", `${fmtNumber(seen.requests)}${viaChrony ? " (laut chrony)" : ""}`, "client_packets"],
          ["Messbar", stateBadge, "client_measurable"],
        ]),
        explainLine([detail.measurable_reason, detail.rdns_skipped ? `DNS: ${detail.rdns_skipped}` : ""].filter(Boolean).join(" "),
          { class: "field-help", title: "Gerät", max: 120 })),
      softwareCard(ctx, detail)], [qualityCard(detail), known ? chronyCard(detail) : null, ntsCard(detail)]),
    sectionHead(tr("pages.clients.detail.adjust")),
    columns([checkPart(ctx, detail, target, checkRange)], [detail.address ? probeCard(ctx, detail.address, detail) : null]),
  ];
}

