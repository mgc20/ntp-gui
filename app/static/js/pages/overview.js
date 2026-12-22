import { el, apiPost, fmtSeconds, fmtNs, fmtNumber, fmtFixed, fmtRate, fmtDuration, fmtPpm, fmtDate, isNum, sourceLabel, serverZone, fmtZoned } from "../util.js";
import { card, statCard, kv, badge, toast, insightLink, insightAction, insightFixes, rangeButtons, infoButton, emptyState, loadingOr, chartCard, oneLine, ACTION_LABEL } from "../ui.js";
import { lineChart, sparkline, stepDecimals } from "../charts.js";
import { t as tr } from "../i18n.js";
import { route, setupHref } from "../routes.js";
import { timelineCard, dailyReportCard } from "../timeline.js";
import { groupLine } from "../servermap.js";


function offsetTone(offset) {
  if (!isNum(offset)) return "muted";
  const abs = Math.abs(offset);
  return abs < 0.005 ? "good" : abs < 0.05 ? "warn" : "crit";
}

export function requestRate(samples) {
  const out = [];
  for (let i = 1; i < samples.length; i += 1) {
    const a = samples[i - 1];
    const b = samples[i];
    if (!isNum(a.served) || !isNum(b.served) || b.t <= a.t) continue;
    const delta = b.served - a.served;
    out.push([b.t, delta >= 0 ? (delta / (b.t - a.t)) * 60 : null]);
  }
  return out;
}

// „Anfragen/min jetzt“: Mittel über das letzte Zeitfenster (Standard 60 s) statt nur über das letzte
// Messintervall – bei 10 s Abstand sprang ein Gerät, das alle 20 s fragt, sonst zwischen 6 und 0/min.
// Nach einem Zählerrücksprung (Neustart von chronyd) zählt nur die Zeit danach. Liegen die Punkte
// weiter auseinander als das Fenster (lange Zeiträume), gilt das letzte Intervall. Kein Wert: null.
// recentRateInfo liefert zusätzlich, über wie viele Sekunden gemittelt wurde (für eine ehrliche Notiz).
export function recentRateInfo(samples, window = 60) {
  const pts = (samples || []).filter((s) => s && isNum(s.t) && isNum(s.served));
  if (pts.length < 2) return { rate: null, seconds: null };
  const b = pts[pts.length - 1];
  let a = null;
  for (let i = pts.length - 2; i >= 0; i -= 1) {
    const p = pts[i];
    if (p.served > pts[i + 1].served || p.t >= pts[i + 1].t) break; // Zählerrücksprung oder Zeit rückwärts
    if (a && b.t - p.t > window) break;
    a = p;
    if (b.t - p.t >= window) break;
  }
  return a && b.t > a.t ? { rate: ((b.served - a.served) / (b.t - a.t)) * 60, seconds: b.t - a.t } : { rate: null, seconds: null };
}

export function recentRate(samples, window = 60) {
  return recentRateInfo(samples, window).rate;
}

// Notiz zur Rate: „Mittel der letzten 60 s“, „Mittel der letzten 2,4 min“ – das tatsächliche Fenster.
export function rateWindowText(seconds) {
  if (!isNum(seconds) || seconds <= 0) return "noch zu wenige Messpunkte";
  if (seconds < 90) return `Mittel der letzten ${fmtNumber(Math.round(seconds), 0, { group: false })} s`;
  if (seconds < 5400) {
    const min = seconds / 60;
    return `Mittel der letzten ${fmtNumber(min, 1)} min`;
  }
  return `Mittel der letzten ${fmtNumber(seconds / 3600, 1)} h`;
}

// Inselbetrieb: die eigene Uhr – oder ein Server, der selbst keine Quelle hat (chronyd hält sich dann für synchron).
const isIsland = (t) => Boolean(t.local_reference) || t.reference_state === "island";

const LEAP = {
  normal: ["Normal", "good"], "insert second": ["Schaltsekunde wird eingefügt", "info"],
  "delete second": ["Schaltsekunde wird entfernt", "info"], "not synchronised": ["Nicht synchron", "warn"],
};

function ppm(value) {
  return fmtPpm(value, { digits: 3 });
}

// Alles, was „chronyc tracking“ über die Systemuhr weiß – jede Zeile mit ⓘ.
export function trackingDetails(status, ref) {
  const t = status.tracking || {};
  const system = status.system || {};
  const refName = ref ? sourceLabel(ref) : (t.ref_name || "");
  const refText = t.local_reference ? "keine – Inselbetrieb (LOCAL)"
    : [refName, t.ref_id && t.ref_id !== refName ? `ID ${t.ref_id}` : ""].filter(Boolean).join(" · ") || "–";
  const leap = LEAP[(t.leap_status || "").toLowerCase()];
  const refAge = isNum(t.ref_time) && t.ref_time > 0 ? Date.now() / 1000 - t.ref_time : null;
  const control = system.clock_control;
  return el("div", { class: "grid-2" }, kv([
    ["Referenz", refText, "reference"],
    ["Stratum", t.stratum ?? "–", "stratum"],
    ["Abweichung jetzt", fmtSeconds(t.system_time_offset, 3, true), "system_offset"],
    ["RMS-Mittel", fmtSeconds(t.rms_offset), "rms_offset"],
    ["Frequenzfehler", ppm(t.frequency_ppm), "frequency"],
    ["Skew (Unsicherheit der Frequenz)", ppm(t.skew_ppm), "skew"],
  ]), kv([
    ["Root Delay", fmtSeconds(t.root_delay), "root_delay"],
    ["Root Dispersion", fmtSeconds(t.root_dispersion), "root_dispersion"],
    ["Schaltsekunden-Status", leap ? badge(leap[0], leap[1]) : (t.leap_status || "–"), "leap"],
    ["Aktualisierungsintervall", isNum(t.update_interval) ? fmtDuration(t.update_interval) : "–", "update_interval"],
    ["Referenzzeit", refAge === null ? "–"
      : `${fmtDate(t.ref_time, { time: "medium", zone: serverZone(status.system) ? status.system : null })} (vor ${fmtDuration(refAge)})`, "ref_time"],
    ["Uhrensteuerung", control === true ? badge("aktiv, chrony stellt die Uhr", "good")
      : control === false ? badge("aus (-x), nur messen und verteilen", "warn") : "unbekannt", "clock_control"],
  ]));
}

// Dienste unter dem Supervisor (aus RUN_DIR/services.json).
const SERVICE_STATE = {
  running: ["läuft", "good"],
  restarting: ["Neustart geplant", "warn"],
  failed: ["ausgefallen", "crit"],
  stopped: ["aus", "muted"],
};
const SERVICE_ORDER = ["chronyd", "gpsd", "ptp4l", "phc2sys", "dnsfwd", "web"];
const SERVICE_INFO = { chronyd: "chronyd", ptp4l: "ptp_requirements", phc2sys: "phc2sys", dnsfwd: "dns" };

function serviceSince(svc) {
  if (!isNum(svc.since)) return "–";
  const age = Math.max(0, Date.now() / 1000 - svc.since);
  return `seit ${fmtDuration(age)}`;
}

// --- Übersicht: alles auf einen Blick ----------------------------------------
// Aufbau: Statusband (Gesamturteil + Kennzahlen mit Mini-Verlauf + wichtige
// Hinweise), darunter je Teilsystem eine Kachel mit Link zur Detailseite,
// dann die Verläufe und ganz unten die Details der Systemuhr.

const VERDICT_ICON = { good: "✓", warn: "!", crit: "✕", muted: "…" };
const LEVEL_RANK = { crit: 0, warn: 1, info: 2, ok: 3 };
const TONE_RANK = { muted: 0, good: 1, info: 1, warn: 2, crit: 3 };
const LEVEL_ICON = { ok: "✓", info: "i", warn: "!", crit: "✕" };

/**
 * Gesamturteil – auch die Kopfzeile (app.js) nutzt es, damit Statusband und
 * Statuspunkt oben rechts nie Verschiedenes sagen.
 */
export function verdict(status, insights) {
  const t = status.tracking || {};
  const crit = insights.filter((i) => i.level === "crit");
  const warn = insights.filter((i) => i.level === "warn");
  const issues = crit.length + warn.length;
  const more = issues ? tr("overview.verdict.check_count", { count: issues }) : tr("overview.verdict.no_issues");
  const stratum = isNum(t.stratum) && t.stratum > 0 && t.stratum < 16 ? tr("overview.verdict.stratum", { n: t.stratum }) : null;
  const synced = tr("overview.verdict.synced");
  // Kopfzeile (1.13): Die Pille zeigt lang wie kurz dasselbe Urteil – das Stratum steht nur noch im Titel
  // und im aria-label, das auch die Zahl der Hinweise nennt.
  const finish = (v) => {
    const hints = issues ? tr("overview.verdict.hint_count", { count: issues }) : tr("overview.verdict.no_hints");
    const parts = [v.pill, v.pill.includes(hints) ? null : hints, stratum].filter(Boolean);
    return { ...v, hints: issues, pillTitle: [v.title, stratum].filter(Boolean).join(" · "),
      ariaLabel: tr("overview.verdict.pill_aria", { state: parts.join(" · ") }) };
  };
  if (!status.chrony_running) {
    return finish({ tone: "crit", title: tr("overview.verdict.down_title"), text: tr("overview.verdict.down_text"),
      pill: tr("overview.verdict.down_pill"), pillShort: tr("overview.verdict.down_pill_short") });
  }
  if (crit.length) {
    // Ein einzelner Hinweistitel kommt vom Server und ist vorerst deutsch.
    return finish({ tone: "crit", title: crit.length === 1 ? crit[0].title : tr("overview.verdict.crit_title", { count: crit.length }), text: more,
      pill: tr("overview.verdict.crit_pill"), pillShort: tr("overview.verdict.crit_pill_short") });
  }
  if (!t.synchronised || isIsland(t)) {
    return finish(isIsland(t)
      ? { tone: "warn", title: tr("overview.verdict.island_title"), text: `${tr("overview.verdict.island_text")} · ${more}`,
        pill: tr("overview.verdict.island_title"), pillShort: tr("overview.verdict.island_pill_short") }
      : { tone: "warn", title: tr("overview.verdict.syncing_title"), text: `${tr("overview.verdict.syncing_text")} · ${more}`,
        pill: tr("overview.verdict.syncing_title"), pillShort: tr("overview.verdict.syncing_pill_short") });
  }
  if (warn.length) {
    const count = tr("overview.verdict.warn_count", { count: warn.length });
    return finish({ tone: "warn", title: tr("overview.verdict.warn_title"), text: more,
      pill: `${synced} · ${count}`, pillShort: count });
  }
  return finish({ tone: "good", title: tr("overview.verdict.good_title"), text: tr("overview.verdict.good_text"),
    pill: synced, pillShort: synced });
}

// Zu welcher Kachel gehört ein Hinweis? So färbt sich die betroffene Kachel mit,
// und die Hinweiszeile nennt den Bereich.
const PANEL_NAME_KEY = { clock: "overview.area.clock", sources: "overview.area.sources", gps: "overview.area.gps",
  ptp: "overview.area.ptp", clients: "overview.area.clients", services: "overview.area.services" };
const CLOCK_KEYS = new Set(["chrony_down", "no_clock_control", "island", "syncing", "synced", "partner_lost",
  "partner_unknown", "holdover_running"]);

export function panelOf(item) {
  const key = String(item.key || "");
  if (CLOCK_KEYS.has(key)) return "clock";
  if (key === "dns_loop" || key === "dns_loop_risk" || key.startsWith("loop_")) return "sources";
  if (key.startsWith("service_") || key === "storage" || key.startsWith("dns_")) return "services";
  if (key.startsWith("hw_gps") || key.startsWith("gps") || item.action === "gps") return "gps";
  if (key.startsWith("hw_ptp") || key.startsWith("ptp") || item.action === "ptp") return "ptp";
  if (key.startsWith("nts_server") || key === "hw_nts" || item.action === "clients") return "clients";
  if (item.action === "sources" || key === "minsources" || key.startsWith("unreach:") || key.startsWith("nts:")) return "sources";
  return null;
}

// Kurzer Zustand für das Badge der Kachel, wenn ein Hinweis sie einfärbt.
const ISSUE_BADGE = {
  no_clock_control: "nicht geregelt", island: "Inselbetrieb", syncing: "synchronisiert …", chrony_down: "keine Antwort",
  gpsd_down: "gpsd offline", gps_nofix: "kein Fix", gps_falseticker: "geht falsch", hw_gps_usb: "Empfänger fehlt",
  hw_gps_pps: "PPS fehlt", ptp_down: "ptp4l aus", minsources: "zu wenige", storage: "kein Volume",
  nts_server_files: "NTS-Zertifikat", dns_loop: "Schleife", loop_nat: "Schleife", loop_self: "Schleife",
  gnss_stage: "GNSS gestört?", gnss_lock: "GPS gesperrt", holdover_running: "Freilauf-Test",
};

function issuesFor(insights, id) {
  return insights.filter((i) => (i.level === "warn" || i.level === "crit") && panelOf(i) === id)
    .sort((a, b) => LEVEL_RANK[a.level] - LEVEL_RANK[b.level]);
}

function hintRow(ctx, item) {
  const key = String(item.key || item.title);
  const crit = item.level === "crit";
  const openSet = ctx.uiState.overviewHintOpen || (ctx.uiState.overviewHintOpen = new Set());
  const open = crit || openSet.has(key);
  const area = panelOf(item);
  const textId = `hint-text-${key.replace(/[^\w-]/g, "_")}`;
  return el("li", { class: `hint-row${open ? " is-open" : ""}`, "data-level": item.level },
    el("span", { class: "insight-icon", "aria-hidden": "true", text: LEVEL_ICON[item.level] || "i" }),
    el("div", { class: "hint-main" },
      el("div", { class: "hint-title" },
        el("strong", { text: item.title }),
        area ? el("span", { class: "hint-area", text: tr(PANEL_NAME_KEY[area]) }) : null),
      // Zu: Titel + eine Zeile (erster Satz); „Details“ zeigt den ganzen Text. Störungen (crit) bleiben offen.
      open ? el("p", { class: "hint-text", id: textId, text: item.text }) : oneLine(item.text, item.title, { info: false })),
    // Aktionen rechts in einer Reihe: „Beheben“-Knopf, Details, Link zur Seite (bei 390 px unter dem Text).
    el("div", { class: "hint-actions" },
      insightFixes(item, ctx),
      crit ? null : el("button", {
        type: "button", class: "link hint-toggle", "aria-expanded": open ? "true" : "false",
        "aria-controls": open ? textId : null, "data-focus-key": `hint:${key}`,
        "aria-label": tr(open ? "overview.hints.details_hide" : "overview.hints.details_show", { title: item.title }),
        onclick: () => { if (open) openSet.delete(key); else openSet.add(key); ctx.rerender(); },
      }, tr(open ? "overview.hints.less" : "overview.hints.details")),
      insightLink(item),
      insightAction(item)));
}

export function hintsBlock(ctx, insights) {
  // „Synchron mit …“ sagt das Statusband schon – keine eigene Zeile.
  const shown = insights.filter((i) => i.key !== "synced");
  const sorted = [...shown].sort((a, b) => (LEVEL_RANK[a.level] ?? 2) - (LEVEL_RANK[b.level] ?? 2));
  const serious = sorted.filter((i) => i.level === "crit" || i.level === "warn");
  const rest = sorted.filter((i) => i.level !== "crit" && i.level !== "warn");
  const infos = rest.filter((i) => i.level !== "ok");
  const oks = rest.filter((i) => i.level === "ok");
  const open = Boolean(ctx.uiState.overviewHintsOpen);
  const parts = [];
  if (serious.length) parts.push(el("ul", { class: "hint-list", "aria-label": tr("overview.hints.serious_label") }, serious.map((i) => hintRow(ctx, i))));
  if (rest.length) {
    const toggle = el("button", {
      type: "button", class: "hint-summary", "aria-expanded": open ? "true" : "false", "aria-controls": "hints-rest",
      "data-focus-key": "hints-toggle",
      onclick: () => { ctx.uiState.overviewHintsOpen = !open; ctx.rerender(); },
    },
    el("span", { class: "hint-summary-icons", "aria-hidden": "true" }, rest.slice(0, 4).map((i) =>
      el("span", { class: "insight-icon", "data-level": i.level, text: LEVEL_ICON[i.level] || "i" }))),
    el("span", { class: "hint-summary-text" },
      // 1.6.1: Erfolgsmeldungen („GPS wird genutzt“) sind keine Informationen – eigene Zahl „in Ordnung“.
      el("strong", { text: [
        infos.length ? tr("overview.hints.info_count", { count: infos.length }) : null,
        oks.length ? tr("overview.hints.ok_count", { count: oks.length }) : null,
      ].filter(Boolean).join(" · ") }),
      el("span", { class: "muted", text: ` · ${rest.map((i) => i.title).join(" · ")}` })),
    el("span", { class: "hint-summary-action", text: tr(open ? "overview.hints.hide" : "overview.hints.show") }));
    parts.push(el("div", { class: "hint-more" }, toggle, infoButton("overview_hints", tr("overview.hints.label"))));
    // 1.6.1: Ausgeklappte Infos sehen aus wie die Warnungen darüber (kompakte Zeile, Aktionen rechts) –
    // nicht als größere Karten, die mehr Platz brauchen als das Wichtigere.
    if (open) parts.push(el("div", { class: "insights-rest", id: "hints-rest" },
      el("ul", { class: "hint-list", "aria-label": tr("overview.hints.rest_label") }, rest.map((i) => hintRow(ctx, i)))));
  } else if (serious.length) {
    parts.push(el("div", { class: "hint-more hint-more-quiet" }, infoButton("overview_hints", tr("overview.hints.label"))));
  }
  return parts.length ? el("div", { class: "hero-hints" }, parts) : null;
}

/** Kachel eines Teilsystems: Zustand, Hauptwert, ein paar Zeilen, Link zur Detailseite. */
function panel({ title, help, tone = "muted", state, value, valueNote, href, linkLabel, body, extra, id, issues = [] }) {
  // Hinweise zu diesem Bereich heben die Farbe auf ihre Stufe und stehen in der Kachel.
  const worst = issues[0];
  if (worst && TONE_RANK[worst.level] > (TONE_RANK[tone] ?? 0)) {
    tone = worst.level;
    state = issues.length === 1 ? (ISSUE_BADGE[worst.key] || "1 Hinweis") : `${issues.length} Hinweise`;
  }
  return el("section", { class: "card panel", "data-tone": tone, id: id || null },
    el("div", { class: "panel-head" },
      el("div", { class: "card-title" }, el("h2", { text: title }), help ? infoButton(help, title) : null),
      state ? badge(state, tone) : null),
    value !== undefined ? el("div", { class: "panel-value" },
      el("span", { class: "panel-number", text: String(value) }),
      valueNote ? el("span", { class: "panel-note", text: valueNote }) : null) : null,
    issues.length ? el("ul", { class: "panel-issues", "aria-label": "Hinweise zu diesem Bereich" }, issues.map((i) =>
      el("li", { class: "panel-issue", "data-level": i.level },
        el("span", { class: "insight-icon", "aria-hidden": "true", text: LEVEL_ICON[i.level] }),
        el("span", { text: i.title })))) : null,
    el("div", { class: "panel-body" }, body),
    extra || null,
    href ? el("a", { class: "panel-link", href, text: `${linkLabel || "Details"} →` }) : null);
}

function meter(used, total, label) {
  const pct = total > 0 ? Math.min(100, (used / total) * 100) : 0;
  return el("span", { class: "meter-cell" },
    el("span", { class: "meter", role: "img", "aria-label": label },
      el("span", { class: "meter-fill", style: `width:${Math.round(pct)}%` })),
    el("span", { text: `${used} / ${total}` }));
}

// Schaltsekunden-Liste in einer Zeile: Tage bis zum Ablauf, nur wenn chrony die Datei liest.
function leapText(leap) {
  if (!leap || leap.source === "tz") return leap && leap.source === "tz" ? "über Zeitzone (leapsectz)" : "–";
  if (leap.reason === "disabled") return badge("abgeschaltet", "warn");
  if (!leap.available) return badge("fehlt", "warn");
  if (leap.reason === "hash") return badge("Prüfsumme falsch", "warn");
  if (leap.expired || (isNum(leap.days_left) && leap.days_left < 0)) return badge("abgelaufen", "warn");
  const tone = leap.level === "warn" ? "warn" : "good";
  return badge(`noch ${leap.days_left} Tage`, tone, leap.expires_date ? `gilt bis ${leap.expires_date}` : null);
}

function syncPanel(status, ref, rootDistance, issues, temp) {
  const t = status.tracking || {};
  if (!status.chrony_running) {
    return panel({ title: "Systemuhr", help: "chronyd", tone: "crit", state: "keine Antwort", value: "–",
      valueNote: "chronyd läuft nicht", body: emptyState("Ohne chronyd verteilt der Server keine Zeit. Den Grund nennt meist das Log auf der Diagnose-Seite."),
      href: "#/system/diagnose", linkLabel: "Zur Diagnose" });
  }
  const local = isIsland(t);
  const synced = t.synchronised && !local;
  const lost = synced && t.reference_state === "partner_lost";
  const tone = synced && !lost ? offsetTone(t.system_time_offset) : "warn";
  return panel({
    title: "Systemuhr", help: "system_offset", tone, issues,
    state: lost ? "ohne Quelle" : synced ? "synchron" : local ? "Inselbetrieb" : "synchronisiert …",
    value: fmtSeconds(t.system_time_offset, 3, true), valueNote: "Abweichung jetzt",
    body: kv([
      ["Max. Fehler", rootDistance === null ? "–" : `± ${fmtSeconds(rootDistance)}`, "uncertainty"],
      ["Stratum", t.stratum ?? "–", "stratum"],
      ["Referenz", t.local_reference ? "LOCAL" : (sourceLabel(ref) !== "–" ? sourceLabel(ref) : t.ref_name || "–"), "reference"],
      ["Uhrensteuerung", status.system?.clock_control === false ? "aus (-x)" : status.system?.clock_control ? "aktiv" : "–", "clock_control"],
      isNum(temp) ? ["Temperatur", `${fmtNumber(temp, 1)} °C`, "temp_now"] : null,
      ["Schaltsekunden-Liste", leapText(status.leap), "leap_expiry"],
    ].filter(Boolean)),
    href: "#/quellen", linkLabel: "Zu den Quellen",
  });
}

function sourcesPanel(status, issues) {
  const sources = status.sources || [];
  const used = sources.filter((s) => s.state === "*" || s.state === "+");
  const best = sources.find((s) => s.state === "*");
  const reachable = sources.filter((s) => (s.reach_percent ?? 0) > 0);
  const nts = sources.filter((s) => s.authenticated).length;
  const avgReach = sources.length ? sources.reduce((sum, s) => sum + (s.reach_percent || 0), 0) / sources.length : null;
  const tone = !sources.length ? "warn" : used.length ? (used.length < sources.length && reachable.length < sources.length ? "warn" : "good") : "crit";
  return panel({
    title: "Zeitquellen", help: "state_combined", tone, issues,
    state: !sources.length ? "keine" : used.length ? `${used.length} genutzt` : "keine nutzbar",
    value: `${used.length} / ${sources.length}`, valueNote: "genutzt / eingetragen",
    body: kv([
      ["Ausgewählt", best ? `${sourceLabel(best)} (${fmtSeconds(best.offset, 1, true)})` : "–", "overview_best_source"],
      ["Erreichbar", sources.length ? `${reachable.length} von ${sources.length} · Ø ${fmtNumber(avgReach, 0)} %` : "–", "reach"],
      ["NTS-gesichert", sources.length ? `${nts} von ${sources.length}` : "–", "nts_authenticated"],
    ]),
    href: "#/quellen", linkLabel: "Zeitquellen",
  });
}

// Empfangsampel (24 h) aus gpsquality.overview – nur Stufe und Satz, keine Satellitenwinkel.
const RECEPTION = { green: ["gut", "good"], yellow: ["mäßig", "warn"], red: ["schwach", "crit"], unknown: ["noch offen", "muted"] };

function gpsRoleText(summary) {
  if (!summary || !summary.role_label) return "–";
  const used = summary.active === true ? " · in Benutzung" : summary.active === false ? " · gerade nicht genutzt" : "";
  return `${summary.role_label}${used}`;
}

function gpsPanel(status, issues) {
  const gps = status.gps || {};
  const summary = status.gps_summary || null;
  const unstet = summary && summary.stability === "unstet";
  const tone = gps.has_fix ? (unstet ? "warn" : "good") : gps.running ? "warn" : "crit";
  const pps = gps.pps_missing ? `fehlt (${gps.pps_missing})` : gps.pps ? gps.pps : "nicht eingerichtet";
  const [recLabel, recTone] = RECEPTION[summary ? summary.level || "unknown" : "unknown"] || RECEPTION.unknown;
  const reception = el("span", { title: summary && summary.sentence ? summary.sentence : null },
    badge(recLabel, recTone), unstet ? " · unstet" : "");
  return panel({
    title: "GPS", help: gps.running && !gps.has_fix ? "cold_start" : "fix", tone, issues,
    state: gps.running ? (unstet ? "unstet" : (gps.mode_label || "–")) : "gpsd offline",
    value: gps.running ? `${gps.satellites_used ?? 0}` : "–", valueNote: gps.running ? "Satelliten im Fix" : "keine Verbindung zu gpsd",
    body: kv([
      ["Rolle", gpsRoleText(summary), "gpsq_role"],
      ["Empfang 24 h", reception, "gpsq_assessment"],
      ["Satelliten", meter(gps.satellites_used ?? 0, gps.satellites_seen ?? 0, "genutzt von sichtbar"), "satellites"],
      ["Signal", isNum(gps.snr_avg) ? `${fmtNumber(gps.snr_avg, 1)} dB-Hz` : "–", "snr"],
      ["PPS", pps, "pps"],
    ]),
    href: "#/gps", linkLabel: "Zur GPS-Seite",
  });
}

function ptpPanel(status, issues) {
  const ptp = status.ptp || {};
  const tone = ptp.running ? (ptp.synchronised || ptp.is_grandmaster ? "good" : "warn") : "crit";
  const short = { SLAVE: "Slave", MASTER: "Master", GRAND_MASTER: "Grandmaster", LISTENING: "hört zu",
    UNCALIBRATED: "kalibriert", PASSIVE: "passiv", FAULTY: "Fehler", INITIALIZING: "startet" };
  const role = !ptp.running ? "läuft nicht" : ptp.is_grandmaster ? "Grandmaster"
    : (short[String(ptp.portState || "").toUpperCase()] || ptp.portState || "–");
  return panel({
    title: "PTP", help: "port_state", tone, state: role, issues,
    value: ptp.running && !ptp.is_grandmaster ? fmtNs(ptp.offset_ns) : ptp.running ? "GM" : "–",
    valueNote: ptp.running ? (ptp.is_grandmaster ? "gibt die Zeit vor" : "Offset zum Master") : "ptp4l antwortet nicht",
    body: kv([
      ["Port-Zustand", ptp.port_state_label || ptp.portState || "–", "port_state"],
      ["Offset", fmtNs(ptp.offset_ns), "offset_from_master"],
      ["Laufzeit", fmtNs(ptp.meanPathDelay), "mean_path_delay"],
      ["Netzwerkkarte", ptp.interface || ptp.ptp_interface || "–", "ptp_interface"],
    ]),
    href: "#/uhr/ptp", linkLabel: "Zur PTP-Seite",
  });
}

/** Nicht genutzte Module (GPS, PTP aus): eine schmale Zeile statt leerer Kacheln. */
function unusedStrip(status) {
  const off = [];
  if (!(status.gps || {}).enabled) off.push({ name: "GPS", help: "gps", href: "#/gps", pitch: "liefert die Zeit direkt, auch ohne Internet (Stratum 1)" });
  if (!(status.ptp || {}).enabled) off.push({ name: "PTP", help: "ptp", href: "#/uhr/ptp", pitch: "verteilt die Zeit im LAN auf Mikrosekunden genau" });
  if (!off.length) return null;
  return el("div", { class: "unused-strip", role: "note" },
    el("span", { class: "unused-label", text: "Nicht genutzt" }),
    off.map((m) => el("span", { class: "unused-item" },
      badge("aus", "muted"), el("strong", { text: m.name }), infoButton(m.help, m.name),
      el("span", { class: "muted unused-pitch", text: ` – ${m.pitch}` }),
      el("a", { href: m.href, text: "mehr →", "aria-label": `${m.name}: mehr erfahren und einrichten` }))));
}

function clientsPanel(ctx, lastRate, rate, issues, spanOpts) {
  const { status } = ctx;
  const count = status.client_count ?? 0;
  const mon = ctx.data("clientoffsets", "/api/clients/offsets", 15);
  let worst = null;
  for (const [ip, entry] of Object.entries((mon && mon.clients) || {})) {
    if (entry && entry.measurable && isNum(entry.ewma) && (!worst || Math.abs(entry.ewma) > Math.abs(worst.ewma))) {
      worst = { ip: entry.name || entry.hostname || ip, ewma: entry.ewma };
    }
  }
  const served = (status.serverstats || {}).ntp_packets_received;
  return panel({
    title: "Clients", help: "served_rate", tone: count ? "good" : "muted", state: count ? "aktiv" : "noch keine", issues,
    value: fmtNumber(count), valueNote: count === 1 ? "Gerät fragt nach der Zeit" : "Geräte fragen nach der Zeit",
    body: kv([
      ["Anfragen/min", fmtRate(lastRate), "served_rate"],
      ["Anfragen gesamt", fmtNumber(served), "client_packets"],
      ["Größte Client-Abweichung", worst ? `${fmtSeconds(worst.ewma, 1, true)} · ${worst.ip}` : "–", "client_offset"],
    ]),
    extra: rate.some((p) => isNum(p[1])) ? el("div", { class: "panel-spark" },
      el("span", { class: "panel-spark-label", text: "Anfragen/min im gewählten Zeitraum" }), sparkline(rate, { min: 0, ...spanOpts })) : null,
    href: "#/clients", linkLabel: "Zu den Clients",
  });
}

// DNS-Modus und Benachrichtigungen: zwei Zeilen unter der Dienstliste.
function opsRows(status) {
  const dns = status.dns || {};
  const dnsState = { ok: ["ok", "good"], fallback: ["System-DNS", "warn"], failing: ["gestört", "crit"], down: ["läuft nicht", "crit"] };
  const ds = dnsState[dns.state];
  const dnsValue = !dns.mode || dns.mode === "system" ? "System-DNS"
    : el("span", {}, `${dns.mode_label || dns.mode} `, ds ? badge(ds[0], ds[1]) : null);
  const n = status.notify || {};
  const notifyValue = !n.channels ? "kein Kanal"
    : !n.enabled ? badge("alle Kanäle aus", "muted")
      : n.failing ? el("span", {}, `${n.enabled} aktiv `, badge(`${n.failing} mit Fehler`, "warn"))
        : el("span", {}, `${n.enabled} aktiv `, badge("zugestellt", "good"));
  const rows = [
    ["DNS für ntp-gui", dnsValue, "dns_modes"],
    ["Benachrichtigungen", el("a", { href: "#/system/benachrichtigungen" }, notifyValue), "notify"],
  ];
  // Ohne GPS gibt es keine Automatik, die chronyd neu startet – die Zeile nur zeigen, wenn sie etwas sagt.
  const r = status.restarts || {};
  const relevant = (status.config || {}).gps_enable || r.auto_24h > 0 || (Array.isArray(r.pending) && r.pending.length);
  const restarts = relevant ? restartsValue(r, status.system || {}) : null;
  if (restarts) rows.push([tr("overview.auto_restarts.label"), restarts, "auto_restarts"]);
  return kv(rows);
}

// 1.12: Neustart-Koordinator – automatische Neustarts von chronyd in 24 h und was gerade wartet.
export function restartsValue(r, system = {}) {
  if (!r || !isNum(r.auto_24h) || !isNum(r.limit)) return null;
  const text = tr("overview.auto_restarts.value", { count: r.auto_24h, limit: r.limit });
  const pending = Array.isArray(r.pending) ? r.pending : [];
  if (!pending.length) return text;
  const at = isNum(r.next_try) ? fmtZoned(r.next_try, serverZone(system) ? system : null,
    { hour: "2-digit", minute: "2-digit" }, null, "toLocaleTimeString") : "";
  const [label, tone] = r.state === "limit" ? [tr("overview.auto_restarts.limit", { time: at }), "warn"]
    : r.state === "retry" ? [tr("overview.auto_restarts.retry", { time: at }), "warn"]
      : r.state === "holdover" ? [tr("overview.auto_restarts.holdover"), "muted"]
        : r.state === "peers" ? [tr("overview.auto_restarts.peers"), "muted"]
          : [tr("overview.auto_restarts.collecting"), "muted"];
  // Feste Kennungen (pending_ids) übersetzen; ohne sie (älterer Server) die Namen aus dem Status.
  const ids = Array.isArray(r.pending_ids) && r.pending_ids.length === pending.length ? r.pending_ids : null;
  const names = pending.map((name, i) => {
    const key = ids && ["autocal", "gps_bound"].includes(ids[i]) ? `overview.auto_restarts.who.${ids[i]}` : null;
    return key ? tr(key) : name;
  });
  return el("span", { title: tr("overview.auto_restarts.title", { names: names.join(", ") }) }, `${text} `, badge(label, tone));
}

function servicesPanel(services, issues, status = {}) {
  const names = Object.keys(services || {});
  names.sort((a, b) => {
    const ia = SERVICE_ORDER.indexOf(a); const ib = SERVICE_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
  });
  // Ohne Supervisor gibt es keine Dienstliste – dann keine leere Kachel.
  if (!names.length) return null;
  const count = (state) => names.filter((n) => services[n].state === state).length;
  const running = count("running");
  const failed = count("failed");
  const restarting = count("restarting");
  const off = count("stopped");
  const unclear = names.length - running - failed - restarting - off;
  const tone = failed ? "crit" : restarting || unclear ? "warn" : "good";
  const list = el("ul", { class: "svc-list" }, names.map((name) => {
    const svc = services[name] || {};
    const [label, stTone] = SERVICE_STATE[svc.state] || ["unklar", "warn"];
    const restarts = svc.restarts ?? 0;
    const full = svc.label || name;
    return el("li", { class: "svc", "data-tone": stTone, title: svc.state === "stopped" ? full : `${full} · ${serviceSince(svc)}` },
      el("span", { class: "svc-dot", "aria-hidden": "true" }),
      el("span", { class: "svc-name" }, el("span", { text: SERVICE_SHORT[name] || full }),
        SERVICE_INFO[name] ? infoButton(SERVICE_INFO[name], svc.label || name) : null),
      restarts ? el("span", { class: "svc-restarts", text: `${restarts}× neu` }) : null,
      badge(label, stTone),
      svc.message && svc.state !== "running" ? el("span", { class: "svc-message", text: svc.message }) : null);
  }));
  return panel({
    title: "Dienste", help: "services", tone, issues,
    state: failed ? `${failed} ausgefallen` : restarting ? "Neustart läuft" : unclear ? `${unclear} unklar` : "alle laufen",
    value: `${running} / ${names.length - off}`, valueNote: off ? `laufen · ${off} aus` : "laufen",
    body: el("div", {}, list, opsRows(status), el("p", { class: "panel-foot" }, "Neustarts seit dem Start des Containers ", infoButton("overview_restarts", "Neustarts"))),
  });
}

// Kurze Namen für die Dienste-Kachel; der volle Name steht im Tooltip.
const SERVICE_SHORT = { chronyd: "chronyd", gpsd: "gpsd", ptp4l: "ptp4l", phc2sys: "phc2sys", dnsfwd: "DNS", web: "Dashboard" };

const EVENT_LABEL = { info: "Info", warn: "Warnung", crit: "Kritisch" };

// Uhrzeit eines Ereignisses in der Zeitzone des Servers (wie die Kopfzeile): mit system.tz_name
// sommerzeitrichtig für den Tag des Ereignisses, sonst mit utc_offset, ohne beides (alter Server)
// in der Zeitzone des Browsers.
export function eventTime(unix, system = {}) {
  const zone = serverZone(system) ? system : null;
  const now = isNum(system.time) ? system.time : Date.now() / 1000;
  const day = (t) => fmtZoned(t || 0, zone, { day: "2-digit", month: "2-digit", year: "numeric" }, null, "toLocaleDateString");
  const clock = fmtZoned(unix || 0, zone, { hour: "2-digit", minute: "2-digit" }, null, "toLocaleTimeString");
  return day(unix) === day(now) ? clock
    : `${fmtZoned(unix || 0, zone, { day: "2-digit", month: "2-digit" }, null, "toLocaleDateString")} ${clock}`;
}

function eventsPanel(ctx) {
  const url = "/api/events?limit=5";
  const data = ctx.data("overview-events", url, 20);
  const events = data && Array.isArray(data.events) ? data.events.slice(0, 5) : null;
  const body = events === null ? (data === undefined ? loadingOr(ctx, "overview-events", url, "Ereignisse")
    : emptyState("Ereignisse nicht verfügbar."))
    : !events.length ? emptyState("Noch keine Ereignisse. Hier erscheinen Quellenwechsel, GPS-Ausfälle, Neustarts und Änderungen.")
      : el("ol", { class: "event-list" }, events.map((event) => {
        const d = new Date((event.t || 0) * 1000);
        const time = eventTime(event.t, ctx.status.system || {});
        const level = event.level === "crit" || event.level === "warn" ? event.level : "info";
        return el("li", { class: "event", "data-level": level },
          el("time", { class: "event-time", datetime: d.toISOString(), title: `vor ${fmtDuration(Date.now() / 1000 - (event.t || 0))}`, text: time }),
          el("span", { class: "event-level", text: EVENT_LABEL[level] }),
          el("span", { class: "event-title", text: event.display_title || event.title || "" }));
      }));
  return panel({ title: "Letzte Ereignisse", help: "overview_events", tone: "muted", body,
    href: "#/system/diagnose", linkLabel: "Alle Ereignisse" });
}

const OFFSET_BANDS = [
  { from: 0.005, to: 0.05, tone: "warn", label: "> 5 ms" }, { from: -0.05, to: -0.005, tone: "warn", label: "< −5 ms" },
  { from: 0.05, tone: "crit", label: "> 50 ms" }, { to: -0.05, tone: "crit", label: "< −50 ms" },
];

const TONE_WORD_KEY = { warn: "overview.kpi.tone_warn", crit: "overview.kpi.tone_crit" };

// --- Einrichtung (1.6, T3) ---------------------------------------------------------
// Update von 1.5.x: einmalig der dezente Hinweis „Einrichtung prüfen“. Erststart oder nach „Fertig“: die
// Checkliste („3 von 5 erledigt“), bis alles grün ist oder jemand sie schließt (beides merkt sich der Server).
async function setupAction(ctx, action) {
  try {
    await apiPost("/api/setup", { action });
    // Die Karte samt ✕ verschwindet: Fokus auf den Hauptinhalt, sonst landet er auf <body>.
    document.getElementById("main")?.focus({ preventScroll: true });
    ctx.invalidate("setup");
    ctx.refresh();
  } catch (error) { toast(error.message, "crit"); }
}

export function setupCard(ctx, brief) {
  if (!brief || ctx.readonly) return null;
  const close = (action, label) => el("button", { type: "button", class: "icon-button", text: "✕", "aria-label": label,
    onclick: () => setupAction(ctx, action) });
  if (brief.hint) {
    return el("section", { class: "card setup-note", "aria-label": tr("setup.hint.title") },
      el("p", { class: "setup-note-text" }, el("strong", { text: tr("setup.hint.title") }), " ",
        el("span", { text: tr("setup.hint.text") }), " ",
        el("a", { href: route("setup"), text: tr("setup.hint.open") })),
      close("close_hint", tr("setup.hint.close")));
  }
  if (!brief.checklist) return null;
  const data = ctx.data("setup", "/api/setup", 30);
  const list = data?.checklist;
  if (!list?.show) return null;
  return card(tr("setup.checklist.title", { done: list.done, total: list.total }), { id: "setup-checklist", class: "setup-checklist",
    help: "setup",
    actions: [el("a", { class: "button", href: route("setup"), text: tr("setup.checklist.open") }),
      close("close_checklist", tr("setup.checklist.close"))] },
  el("ul", { class: "setup-checklist-items" }, list.items.map((item) => el("li", { "data-ok": item.ok ? "true" : "false" },
    el("span", { class: "setup-mark", "aria-hidden": "true", text: item.ok ? "✓" : "○" }),
    el("a", { href: setupHref(item.id) }, tr(`setup.checklist.${item.id}`)),
    el("span", { class: "sr-only", text: ` – ${tr(item.ok ? "setup.checklist.ok" : "setup.checklist.open_item")}` }),
    item.optional ? el("span", { class: "muted", text: ` (${tr("setup.checklist.optional")})` }) : null))));
}

// --- Versionswechsel (1.13) ------------------------------------------------------------
// Einmal nach einem Update „Was ist neu“ mit Link in die Hilfe (lokal, keine Netzabfrage) und dem Namen der Sicherung
// vor dem Update; nach einem Downgrade eine deutliche Warnung mit Verweis auf die passende Sicherung. ✕ quittiert.
async function closeVersionNote(ctx) {
  try {
    await apiPost("/api/version/notice", { action: "close" });
    document.getElementById("main")?.focus({ preventScroll: true });
    ctx.refresh();
  } catch (error) { toast(error.message, "crit"); }
}

export function versionNote(ctx, note) {
  if (!note || ctx.readonly || !note.to) return null;
  const down = note.direction === "down";
  const warn = down || Boolean(note.backup_error);
  const parts = [];
  if (down) {
    parts.push(tr("update_note.down_text", { from: note.from || "?", to: note.to }));
    parts.push(note.previous_backup ? tr("update_note.down_restore", { to: note.to, name: note.previous_backup })
      : tr("update_note.down_none", { to: note.to }));
  } else {
    parts.push(note.from ? tr("update_note.text_up", { from: note.from, to: note.to }) : tr("update_note.text_unknown", { to: note.to }));
  }
  if (note.backup_error) parts.push(tr("update_note.backup_failed", { error: note.backup_error }));
  else if (note.backup_disabled) parts.push(tr("update_note.backup_disabled"));
  else if (note.backup && !down) parts.push(tr("update_note.backup", { name: note.backup, keep: note.keep ?? 3 }));
  // Titel und Text mit Gedankenstrich trennen: Der Titel endet mit der Version, sonst lese sich „1.12.1 1.12.1 …“.
  const title = down ? tr("update_note.title_down", { to: note.to }) : tr("update_note.title_up", { to: note.to });
  return el("section", { class: "card setup-note update-note", "data-level": warn ? "warn" : "info", "aria-label": title,
    role: down ? "alert" : null },
  el("p", { class: "setup-note-text" },
    down ? el("span", { class: "update-note-mark", "aria-hidden": "true", text: "⚠ " }) : null,
    el("strong", { text: title }), " – ", el("span", { text: parts.join(" ") }), " ",
    el("a", { href: down ? "#/hilfe/update/update_downgrade" : "#/hilfe/update/update_whatsnew",
      text: tr(down ? "update_note.open_down" : "update_note.open") }),
    note.backup || note.previous_backup || note.backup_error ? [" · ",
      el("a", { href: route("settings", "", "s=sichern"), text: tr("update_note.backups") })] : null),
  el("button", { type: "button", class: "icon-button", text: "✕", "aria-label": tr("update_note.close"),
    onclick: () => closeVersionNote(ctx) }));
}

export function render(ctx) {
  const { status, history } = ctx;
  const t = status.tracking || {};
  const sources = status.sources || [];
  const insights = status.insights || [];
  const rootDistance = isNum(t.root_delay) && isNum(t.root_dispersion) ? t.root_delay / 2 + t.root_dispersion : null;
  const rate = requestRate(history);
  const lastRate = recentRate(history);
  const ref = sources.find((s) => s.state === "*");
  // x-Achse aller Verläufe: gewählter Zeitraum bis jetzt (Serverzeit).
  const span = { range: ctx.range, end: isNum(status.system?.time) ? status.system.time : Date.now() / 1000 };
  // Temperatur: letzter Messpunkt des Verlaufs (nur wenn ein Sensor aufzeichnet, höchstens 5 min alt – nach Serverzeit).
  const lastSample = history.length ? history[history.length - 1] : null;
  const lastTemp = lastSample && isNum(lastSample.temp) && span.end - lastSample.t < 300 ? lastSample.temp : null;

  const series = (key) => history.map((s) => [s.t, isNum(s[key]) ? s[key] : null]);
  const distance = history.map((s) => [s.t, isNum(s.root_delay) && isNum(s.root_dispersion) && s.stratum > 0 && s.stratum < 16
    ? s.root_delay / 2 + s.root_dispersion : null]);
  const offsets = series("offset");
  const freq = series("freq");

  // --- Statusband -------------------------------------------------------------
  const v = verdict(status, insights);
  const clientCount = status.client_count ?? 0;
  const facts = status.chrony_running ? [
    t.stratum ? tr("overview.verdict.stratum", { n: t.stratum }) : null,
    ref ? tr("overview.facts.via", { source: sourceLabel(ref) }) : t.local_reference ? tr("overview.facts.local_clock") : null,
    tr("overview.facts.sources_used", { used: sources.filter((s) => s.state === "*" || s.state === "+").length, total: sources.length }),
    tr("overview.facts.clients", { count: clientCount, n: fmtNumber(clientCount) }),
  ].filter(Boolean) : null;
  const offTone = offsetTone(t.system_time_offset);
  const kpis = el("div", { class: "hero-kpis" },
    statCard({ label: tr("overview.kpi.offset"), help: "system_offset", value: fmtSeconds(t.system_time_offset, 3, true), tone: offTone,
      note: TONE_WORD_KEY[offTone] ? el("span", {}, badge(tr(TONE_WORD_KEY[offTone]), offTone), ` RMS ${fmtSeconds(t.rms_offset)}`) : `RMS ${fmtSeconds(t.rms_offset)}`,
      spark: sparkline(offsets, { zero: true, ...span }) }),
    statCard({ label: tr("overview.kpi.max_error"), help: "uncertainty", value: rootDistance === null ? "–" : `± ${fmtSeconds(rootDistance)}`,
      tone: "muted", note: tr("overview.kpi.max_error_note"), spark: sparkline(distance, { min: 0, ...span }) }),
    statCard({ label: tr("overview.kpi.frequency"), help: "frequency", value: fmtNumber(t.frequency_ppm, 3, { group: false }), unit: "ppm",
      tone: "muted", note: `Skew ${fmtPpm(t.skew_ppm, { digits: 3 })}`, spark: sparkline(freq, span) }),
    statCard({ label: tr("overview.kpi.requests"), help: "served_rate", value: fmtRate(lastRate), unit: "/min",
      tone: "muted", note: tr("overview.kpi.requests_note", { count: clientCount, n: fmtNumber(clientCount) }),
      spark: sparkline(rate, { min: 0, ...span }) }));
  const hero = el("section", { class: "card hero", "data-tone": v.tone, "aria-label": tr("overview.band_label") },
    el("div", { class: "hero-top" },
      el("div", { class: "hero-verdict" },
        el("span", { class: "verdict-icon", "aria-hidden": "true", text: VERDICT_ICON[v.tone] }),
        el("div", { class: "verdict-text" },
          el("div", { class: "verdict-title" }, el("h2", { text: v.title }), infoButton("overview_verdict", tr("overview.band_label"))),
          el("p", { class: "verdict-sub", text: v.text }),
          facts ? el("p", { class: "verdict-facts" }, facts.map((f, i) => el("span", { class: "fact", text: i ? `· ${f}` : f }))) : null,
          // Nur mit eingetragenen Servern.
          groupLine(ctx.data("overview-peers", "/api/peers", 30)))),
      kpis),
    hintsBlock(ctx, insights));

  // --- Teilsysteme ------------------------------------------------------------
  const own = (id) => issuesFor(insights, id);
  const list = [
    syncPanel(status, ref, rootDistance, own("clock"), lastTemp), sourcesPanel(status, own("sources")),
    (status.gps || {}).enabled ? gpsPanel(status, own("gps")) : null,
    (status.ptp || {}).enabled ? ptpPanel(status, own("ptp")) : null,
    clientsPanel(ctx, lastRate, rate, own("clients"), span), servicesPanel(status.services, own("services"), status),
  ].filter(Boolean);
  // Die Ereignisse füllen die Zeile auf (4 bzw. 2 Spalten), damit keine Lücke bleibt.
  const events = eventsPanel(ctx);
  const n = list.length;
  events.style.setProperty("--span4", String(4 - (n % 4)));
  events.style.setProperty("--span2", String(2 - (n % 2)));
  events.classList.add("panel-fill");
  const panels = el("div", { class: "panels" }, list, events);

  // --- Verläufe -----------------------------------------------------------------
  const charts = el("div", { class: "charts-grid" });
  const chartCards = [
    ["Abweichung der Systemuhr", "system_offset", "Negativ heißt: Die Systemuhr geht vor.",
      { series: [{ id: "offset", label: "Abweichung", color: "var(--accent)", points: offsets }], current: t.system_time_offset,
        format: (x) => fmtSeconds(x, 3, true), axisFormat: axisSeconds, bands: OFFSET_BANDS,
        ariaLabel: "Verlauf der Abweichung der Systemuhr" }],
    ["Maximaler Fehler zu UTC", "uncertainty", "So weit kann die Uhr höchstens von UTC abweichen.",
      { series: [{ id: "dist", label: "± max.", color: "var(--accent)", points: distance }], current: rootDistance,
        format: (x) => `± ${fmtSeconds(x)}`, axisFormat: axisSeconds, min: 0, zeroLine: false,
        ariaLabel: "Verlauf des maximalen Fehlers zu UTC" }],
    ["Frequenzfehler", "frequency", "Wie schnell der Quarz ungeregelt laufen würde.",
      { series: [{ id: "freq", label: "ppm", color: "var(--accent)", points: freq }], current: t.frequency_ppm,
        format: (x) => fmtPpm(x, { digits: 3 }), axisFormat: (x, step) => `${fmtFixed(x, stepDecimals(step))} ppm`, zeroLine: false,
        ariaLabel: "Verlauf des Frequenzfehlers" }],
    ["Beantwortete Anfragen", "served_rate", "NTP-Anfragen aus dem LAN pro Minute.",
      { series: [{ id: "rate", label: "pro Minute", color: "var(--accent)", points: rate }], current: lastRate ?? undefined,
        nowLabel: "zuletzt", format: (x) => `${fmtRate(x)}/min`, axisFormat: (x, step) => fmtNumber(x, stepDecimals(step)), min: 0,
        emptyText: "Noch keine Anfragen gemessen", ariaLabel: "Verlauf der beantworteten Anfragen pro Minute" }],
  ];
  // Flache oder leere Verläufe klappen zu einer Zeile zusammen („stabil um ± 420 µs – Diagramm zeigen“).
  // Die Abweichung schwankt um 0 – „flach“ heißt dort: Spannweite unter 1 µs.
  const flat = { offset: { flatAbs: 1e-6 }, dist: { flatRel: 0.02 }, freq: { flatAbs: 0.005 }, rate: { flatRel: 0.05 } };
  const zone = serverZone(status.system) ? status.system : null;
  for (const [title, help, sub, opts] of chartCards) {
    const id = opts.series[0].id;
    charts.append(chartCard(ctx, { title, help, sub, key: `overview-${id}`, series: opts.series, format: opts.format, zone,
      current: opts.current,
      spark: () => sparkline(opts.series[0].points, { ...span, zero: opts.zeroLine !== false, min: opts.min }),
      ...flat[id], draw: (host) => lineChart(host, { height: 200, key: `overview-${id}`, cursorLabel: title, ...span, ...opts }) }));
  }
  arrangeCharts(charts);

  return [
    hero,
    versionNote(ctx, status.ui?.version_change),
    setupCard(ctx, status.ui?.setup),
    // 1.6 (T7): „Was war um 03:12?“ – Zustandsband der letzten 24 h mit Ereignismarkern, darunter der Tagesbericht.
    timelineCard(ctx),
    dailyReportCard(ctx),
    panels,
    unusedStrip(status),
    el("div", { class: "toolbar section-head" },
      el("h2", { class: "section-title", text: "Verlauf" }),
      el("span", { class: "toolbar-label", text: "Zeitraum" }), rangeButtons(ctx.range, ctx.setRange)),
    charts,
    status.chrony_running ? card("Details zur Systemuhr", { help: "reference", id: "systemuhr",
      sub: "Was chrony über die eigene Uhr meldet (`chronyc tracking`). Das ⓘ erklärt jeden Wert." },
    trackingDetails(status, ref)) : null,
  ].filter(Boolean);
}

/**
 * Raster der Verläufe (1.15): Eingeklappte Kurven stehen als volle Zeile. Bleibt von den offenen Diagrammen eines
 * übrig (ungerade Anzahl im 2-Spalten-Raster), wird das letzte breit – kein Diagramm mit leerer Hälfte daneben.
 * data-open sagt dem 4-Spalten-Raster großer Monitore, wie es die offenen Diagramme verteilt (app.css).
 */
export function arrangeCharts(grid) {
  const open = [...grid.childNodes].filter((node) => node.classList && !node.classList.contains("is-collapsed"));
  grid.setAttribute("data-open", String(open.length));
  open.forEach((node, i) => node.classList.toggle("chart-odd-last", open.length % 2 === 1 && i === open.length - 1));
  return open.length;
}

// Achsenbeschriftung: Einheit aus dem ganzen Achsenbereich (`extent`), damit eine
// Achse nicht mitten drin von ns auf µs springt; Nachkommastellen aus der
// Schrittweite, damit sich benachbarte Gitterlinien nie gleich beschriften.
export function axisSeconds(value, step, extent) {
  const abs = Math.max(isNum(extent) ? extent : Math.abs(value), step);
  let unit = "s"; let scale = 1;
  if (abs < 1e-6) { unit = "ns"; scale = 1e9; } else if (abs < 1e-3) { unit = "µs"; scale = 1e6; } else if (abs < 1) { unit = "ms"; scale = 1e3; }
  const scaled = step * scale;
  const decimals = scaled >= 1 ? 0 : Math.min(3, Math.ceil(-Math.log10(scaled) - 1e-9));
  return `${value === 0 ? "0" : fmtFixed(value * scale, decimals)} ${unit}`;
}


