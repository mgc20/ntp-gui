import { t as tr } from "../i18n.js";
import { el, fmtSeconds, fmtDuration, fmtLogInterval, fmtNumber, fmtDate, isNum, rich } from "../util.js";
import { card, kv, badge, infoButton, reachRegister, rangeButtons, rangePicker, emptyState, chartCard, loadingNotice, notice, chronyFailure, stackTable } from "../ui.js";
import { agreementModel, agreementView } from "../agreement.js";
import { lineChart } from "../charts.js";
import { SELECT_STATE_HELP, SELECT_STATE_SHORT } from "../help.js";
import { axisSeconds } from "../clockhistory.js";
import { route } from "../routes.js";

export const STATE = {
  "*": ["ausgewählt", "good", "state_best"],
  "+": ["kombiniert", "good", "state_combined"],
  "-": ["nicht kombiniert", "info", "state_not_combined"],
  x: ["geht falsch", "crit", "state_falseticker"],
  "~": ["zu unruhig", "warn", "state_jittery"],
  "?": ["nicht erreichbar", "crit", "state_unreachable"],
};
const TYPE = { "^": "server", "=": "peer", "#": "refclock" };

export function stateBadge(source) {
  const [label, tone, help] = STATE[source.state] || [source.state_label || "–", "muted", null];
  return el("span", { class: "state-cell" }, badge(label, tone), help ? infoButton(help, label) : null);
}

// „Grund“ nur, wenn er mehr sagt als „Zustand“ (bei * und + wäre es dasselbe Wort).
function sameAsState(source) {
  const key = source.select_state;
  return Boolean(key) && (SELECT_STATE_SHORT[key] || key) === (STATE[source.state] || [])[0];
}

/** Sagt „Grund“ etwas anderes als „Zustand“? Nur dann steht er da (Tabelle, Details, GPS-Seite). */
export function reasonDiffers(source) {
  return Boolean(source && source.select_state) && !sameAsState(source);
}

export function reasonCell(source) {
  const key = source.select_state;
  if (!key || sameAsState(source)) return el("span", { class: "muted", text: "–" });
  const text = SELECT_STATE_SHORT[key] || key;
  return el("span", { class: "reason" }, el("span", { text }), infoButton(SELECT_STATE_HELP[key], text));
}

/**
 * Hat chrony für diese Quelle gerade einen Messwert? Nein bei Reach 0 („Letzte 8“ leer) und bei „?“/„x“
 * ohne Messreihe – dann meldet chronyc weiter Offset 0 und Fehler 0, und „0 s“/„± 0 s“ sähe aus wie
 * eine perfekte Quelle. Angezeigt wird dann „–“ (Tabelle, Details, Diagramm). Nur Darstellung: API und
 * Metriken bleiben, wie chrony es meldet.
 */
export function hasMeasurement(source) {
  if (!source) return false;
  if (isNum(source.reach) && source.reach === 0) return false;
  if ((source.state === "?" || source.state === "x") && !(isNum(source.samples) && source.samples > 0)) return false;
  return true;
}

/**
 * Offset eines Verlaufspunkts der Quelle (history[].sources[name]) oder null, wenn er keine Messung ist:
 * Kennzeichen „n“ (Reach 0 bzw. „?“/„x“ ohne Messreihe, wie hasMeasurement) oder – bei älteren
 * Punkten – „?“/„x“ mit genau 0 (chronyc ohne Messung). „?“ mit echtem Offset (z. B. nach dem Start, bis
 * chrony genug Messungen hat) bleibt stehen, wie in der Tabelle. So reißt die Linie im Diagramm „Offset je
 * Quelle“ ab dem Ausfall ab, statt auf 0 weiterzulaufen. Verdichtete Punkte ohne Messung haben o = null.
 */
export function historyOffset(point) {
  if (!point || !isNum(point.o)) return null;
  if (point.n) return null;
  if ((point.s === "?" || point.s === "x") && point.o === 0) return null;
  return point.o;
}

function lastRx(source) {
  if (!hasMeasurement(source) && !source.last_rx) return "–";
  return isNum(source.last_rx) ? `vor ${fmtDuration(source.last_rx)}` : "noch nie";
}

function offsetText(source) {
  return hasMeasurement(source) && isNum(source.offset) ? fmtSeconds(source.offset, 3, true) : "–";
}

function uncertainty(source) {
  if (!hasMeasurement(source)) return "–";
  if (isNum(source.interval_low) && isNum(source.interval_high)) {
    return `± ${fmtSeconds((source.interval_high - source.interval_low) / 2)}`;
  }
  return isNum(source.error) ? `± ${fmtSeconds(source.error)}` : "–";
}

/**
 * Wo diese Quelle eingestellt wird: { href, label, note }. Netzquellen führen zur Quellenliste; Name oder Adresse reist
 * als „q“ mit, die Zeile sucht die Seite „Einstellungen“ (settings.js sourceIndex). Referenzuhren zu GPS oder PTP.
 */
export function sourceSettings(source, sources = []) {
  if (source.mode === "#") {
    const ptp = /^(PHC|PTP)/i.test(source.name || "");
    return { href: route("settings", "", ptp ? "s=ptp" : "s=gps"), label: tr(ptp ? "pages.sources.edit_ptp" : "pages.sources.edit_gps"), note: null };
  }
  const host = source.hostname || source.name || "";
  // Mehrere Quellen mit demselben Namen sind Mitglieder eines Pools.
  const pool = Boolean(source.hostname) && sources.some((other) => other !== source && other.hostname === source.hostname);
  return { href: route("settings", "", `s=quellen&f=ntp_sources&q=${encodeURIComponent(host)}`), label: tr("pages.sources.edit_entry"),
    note: pool ? tr("settings.source_note") : null };
}

function details(source, edit) {
  const ntp = source.ntp || {};
  const auth = source.auth || {};
  const blocks = [];
  blocks.push(el("div", { class: "detail-block" }, el("h3", { text: "Auswahl durch chrony" }), kv([
    ["Zustand", stateBadge(source)],
    reasonDiffers(source) ? ["Grund", reasonCell(source), "select_reason"] : null,
    ["Vertrauensbereich", hasMeasurement(source) && isNum(source.interval_low) ? `${fmtSeconds(source.interval_low, 3, true)} … ${fmtSeconds(source.interval_high, 3, true)}` : "–", "interval"],
    ["Bewertung", isNum(source.score) ? fmtNumber(source.score, 2) : "–", "score"],
    ["Optionen", (source.effective_options || []).join(", ") || "keine", "select_options"],
    ["Jitter", hasMeasurement(source) && isNum(source.std_dev) ? fmtSeconds(source.std_dev) : "–", "jitter"],
    ["Unsicherheit", uncertainty(source), "interval"],
    ["Messwerte", isNum(source.samples) ? `${source.samples} über ${fmtDuration(source.span)}` : "–", "samples"],
    ["Letzte 8 Abfragen", reachRegister(source.reach || 0), "reach"],
    ["Letzter Empfang", lastRx(source), "last_rx"],
  ])));
  if (source.ntp) {
    blocks.push(el("div", { class: "detail-block" }, el("h3", { text: "NTP-Details" }), kv([
      ["Adresse", `${ntp.remote || source.name}${ntp.remote_port ? ` : ${ntp.remote_port}` : ""}`, "hostname_vs_ip"],
      ["Referenz des Servers", ntp.reference_name ? `${ntp.reference_id} (${ntp.reference_name})` : ntp.reference_id, "server_reference"],
      ["Paketlaufzeit", fmtSeconds(ntp.peer_delay), "peer_delay"],
      ["Antwortzeit des Servers", fmtSeconds(ntp.response_time), "response_time"],
      ["Peer Dispersion", fmtSeconds(ntp.peer_dispersion), "peer_dispersion"],
      ["Root Delay / Dispersion", `${fmtSeconds(ntp.root_delay)} / ${fmtSeconds(ntp.root_dispersion)}`, "root_delay"],
      ["Präzision", isNum(ntp.precision_seconds) ? fmtSeconds(ntp.precision_seconds) : "–", "precision"],
      ["Asymmetrie", isNum(ntp.jitter_asymmetry) ? fmtNumber(ntp.jitter_asymmetry, 2) : "–", "jitter_asymmetry"],
      ["NTP-Prüfungen", isNum(ntp.ntp_tests_passed) ? `${ntp.ntp_tests_passed}/${ntp.ntp_tests_total} bestanden` : "–", "ntp_tests"],
      ["Zeitstempel", `Senden: ${ntp.tx_timestamping || "–"} · Empfang: ${ntp.rx_timestamping || "–"}`, "timestamping"],
      ["Interleaved", ntp.interleaved || "–", "interleaved"],
      ["Pakete", `${fmtNumber(ntp.total_tx)} gesendet · ${fmtNumber(ntp.total_rx)} empfangen · ${fmtNumber(ntp.total_valid_rx)} gültig`, "packets"],
    ])));
  }
  if (source.auth) {
    const nts = auth.mode === "NTS";
    blocks.push(el("div", { class: "detail-block" }, el("h3", {}, "NTS ", infoButton("nts", "NTS")), nts ? kv([
      ["Authentifiziert", source.authenticated ? "ja, Antworten sind signiert" : "nein", "nts_authenticated"],
      ["Letzter Schlüsselaustausch", auth.last_ke_ago === null ? "noch keiner" : `vor ${fmtDuration(auth.last_ke_ago)}`, "nts_ke"],
      ["Versuche / NAK", `${auth.ke_attempts ?? 0} / ${auth.nak ?? 0}`, "nts_ke"],
      ["Cookies", `${auth.cookies ?? 0} von 8`, "nts_cookies"],
    ]) : el("p", { class: "muted" }, rich("Diese Quelle nutzt kein NTS. Bietet der Server es an (z. B. `ptbtime1.ptb.de`), schaltest du es in den Einstellungen ein."))));
  }
  return [el("div", { class: "detail-grid" }, blocks), edit ? el("div", { class: "button-row src-edit" },
    el("a", { class: "button", href: edit.href, text: edit.label }), edit.note ? el("span", { class: "field-help", text: edit.note }) : null) : null];
}

function fileState(exists, readable) {
  if (!exists) return badge("fehlt", "crit");
  return readable === false ? badge("nicht lesbar", "crit") : badge("vorhanden", "good");
}

function expiry(nts) {
  if (!nts.cert_readable) return "–";
  if (!isNum(nts.not_after)) {
    return nts.openssl === false ? "unbekannt, openssl fehlt im Image" : `unbekannt${nts.cert_error ? ` (${nts.cert_error})` : ""}`;
  }
  const days = nts.days_left;
  const warnDays = isNum(nts.warn_days) ? nts.warn_days : 21;
  const tone = days < 0 ? "crit" : days < warnDays ? "warn" : "good";
  const label = days < 0 ? `seit ${Math.ceil(-days)} Tagen abgelaufen` : `noch ${Math.floor(days)} Tage`;
  return el("span", {}, `${fmtDate(nts.not_after, { date: "medium", time: false })} `, badge(label, tone));
}

// 1.13: Zahl der Zertifikate in der Datei – nur das Blatt einer CA heißt: Zwischenzertifikat fehlt.
export function certChain(nts) {
  const count = nts.cert_pem_blocks;
  if (!nts.cert_readable || !isNum(count) || count < 1) return null;
  if (nts.cert_chain_missing) return badge(tr("pages.sources.nts_chain.missing"), "warn");
  if (nts.cert_self_signed && count === 1) return badge(tr("pages.sources.nts_chain.self_signed"), "good");
  return badge(tr("pages.sources.nts_chain.count", { count }), "good");
}

// Name, unter dem Clients den Server eintragen – passt er nicht zum Zertifikat,
// scheitert bei ihnen die TLS-Prüfung.
function serverName(nts) {
  const port = isNum(nts.port) && nts.port !== 4460 ? ` (NTS-KE-Port ${nts.port})` : "";
  const match = nts.name_matches_cert === true ? badge("passt zum Zertifikat", "good")
    : nts.name_matches_cert === false ? badge("steht nicht im Zertifikat", "crit") : null;
  return el("span", {}, el("span", { class: "mono", text: `${nts.name}${port} ` }), match);
}

// Eigener NTS-Server: nur sichtbar, wenn er eingeschaltet ist.
export function ntsServerCard(nts) {
  if (!nts || !nts.enabled) return null;
  return card("Eigener NTS-Server", { help: "nts_server",
    sub: "Gibt den Clients im LAN gesicherte Zeit: Schlüsselaustausch über TCP-Port 4460, danach signierte NTP-Pakete. Normales NTP läuft weiter." },
  el("div", { class: "grid-2" },
    kv([
      ["Zertifikat", el("span", {}, el("span", { class: "mono", text: `${nts.cert || "–"} ` }), fileState(nts.cert_exists, nts.cert_readable)), "nts_server_files"],
      ["Privater Schlüssel", el("span", {}, el("span", { class: "mono", text: `${nts.key || "–"} ` }), fileState(nts.key_exists, nts.key_readable)), "nts_server_files"],
      ["Gültig bis", expiry(nts), "nts_cert_expiry"],
      certChain(nts) ? [tr("pages.sources.nts_chain.label"), certChain(nts), "nts_cert_chain"] : null,
      ["Name im Zertifikat", (nts.names || []).join(", ") || nts.subject || "–", "nts_cert_subject"],
      nts.name ? ["Servername für Clients", serverName(nts), "nts_server_name"] : null,
      nts.cert_issuer ? ["Aussteller", String(nts.cert_issuer), "nts_cert_issuer"] : null,
    ]),
    kv([
      ["Schlüsselaustausch angenommen", fmtNumber(nts.ke_accepted), "nts_ke_server"],
      ["Schlüsselaustausch abgelehnt", fmtNumber(nts.ke_dropped), "nts_ke_server"],
      ["Authentifizierte Anfragen", fmtNumber(nts.authenticated_packets), "nts_auth_packets"],
    ])));
}

// --- Quellen-Zeugnis (1.14) -----------------------------------------------------------------------------
// GET /api/sources/report?days=7|30: je Quelle Erreichbarkeit, Anteile der Zustände, Versatz gegenüber dem Median
// aller Netzquellen (ab drei mit Messung; bei Referenzuhren nur angezeigt, nicht benotet), Streuung, Lücken und eine Note 1–5. Der Server rechnet höchstens stündlich neu.
export const REPORT_DAYS = [7, 30];
const GRADE_TONE = { 1: "good", 2: "good", 3: "info", 4: "warn", 5: "crit" };
const REPORT_FLAGS = ["reach", "falseticker", "offset", "jitter", "spread", "gaps"];

export function reportUrl(days) {
  return `/api/sources/report?days=${REPORT_DAYS.includes(days) ? days : 7}`;
}

function pct(value) {
  return isNum(value) ? `${fmtNumber(value, 1)} %` : "–";
}

/** Note als Badge: „2 · gut“. */
export function gradeBadge(src) {
  const grade = isNum(src?.grade) ? src.grade : null;
  if (!grade) return el("span", { class: "muted", text: "–" });
  return badge(`${grade} · ${tr(`pages.sources.report.grade.${grade}`)}`, GRADE_TONE[grade] || "muted");
}

/** Gründe der Note in Worten („oft Falseticker, Versatz“) oder null. */
export function flagText(src) {
  const flags = (src?.flags || []).filter((flag) => REPORT_FLAGS.includes(flag));
  return flags.length ? flags.map((flag) => tr(`pages.sources.report.flag.${flag}`)).join(", ") : null;
}

function reportRow(src, statusSources) {
  const live = statusSources.find((s) => (src.addresses || [src.name]).includes(s.name));
  const label = src.hostname && !src.group ? src.hostname : src.name;
  const why = flagText(src);
  const thin = !src.enough_data;
  return el("tr", { class: `report-row${src.group ? " in-group" : ""}`, "data-source": src.name },
    el("td", {}, el("div", { class: "mono", text: label }),
      src.hostname && !src.group ? el("div", { class: "sub mono", text: src.name }) : null,
      !live ? el("div", { class: "sub", text: tr("pages.sources.report.gone") }) : null),
    el("td", {}, gradeBadge(src), why ? el("div", { class: "sub", text: why }) : null,
      thin ? el("div", { class: "sub", text: tr("pages.sources.report.thin") }) : null),
    el("td", { class: "num", text: pct(src.reach_pct) }),
    el("td", { class: "num", text: `${pct(src.selected_pct)} / ${pct(src.combined_pct)}` }),
    el("td", { class: "num", text: `${pct(src.falseticker_pct)} / ${pct(src.unusable_pct)}` }),
    el("td", { class: "num", "data-col": "report-offset", text: isNum(src.offset_median_s) ? fmtSeconds(src.offset_median_s, 3, true) : "–" }),
    el("td", { class: "num", text: isNum(src.offset_iqr_s) ? fmtSeconds(src.offset_iqr_s) : "–" }),
    el("td", { class: "num", text: src.gaps ? tr("pages.sources.report.gaps_value", { n: src.gaps, longest: fmtDuration(src.longest_gap_s) }) : "0" }));
}

const TRUSTED = ["*", "+", "-"];

/** Karte „So einig sind sich deine Quellen“: Vertrauensbereiche auf einer Achse (agreement.js). */
function agreementCard(ctx, sources, open) {
  const entries = sources.map((source) => {
    const ok = hasMeasurement(source);
    const bounds = isNum(source.interval_low) && isNum(source.interval_high) ? [source.interval_low, source.interval_high]
      : isNum(source.offset) && isNum(source.error) ? [source.offset - source.error, source.offset + source.error] : [null, null];
    const [label, tone] = STATE[source.state] || [source.state_label || "–", "muted"];
    const doubled = sources.some((other) => other !== source && (other.hostname || other.name) === (source.hostname || source.name));
    return { name: source.name, label: doubled || !source.hostname ? source.name : source.hostname, tone, state: badge(label, tone),
      low: ok ? bounds[0] : null, high: ok ? bounds[1] : null, offset: ok && isNum(source.offset) ? source.offset : null,
      used: TRUSTED.includes(source.state), text: uncertainty(source),
      poll: isNum(source.poll) ? 2 ** source.poll : null, since: isNum(source.last_rx) ? source.last_rx : null, open: () => open(source.name) };
  });
  const model = agreementModel(entries);
  const measured = model.rows.filter((row) => row.measured).length;
  const summary = !measured ? tr("pages.sources.agree.nothing")
    : model.overlap ? tr("pages.sources.agree.overlap", { count: model.trusted, low: fmtSeconds(model.overlap.low, 3, true), high: fmtSeconds(model.overlap.high, 3, true) })
      : model.trusted > 1 ? tr("pages.sources.agree.apart") : tr("pages.sources.agree.single");
  const memory = ctx.uiState.agreePlaces || (ctx.uiState.agreePlaces = new Map());
  return card(tr("pages.sources.agree.title"), { class: "agree-card", help: "interval", sub: tr("pages.sources.agree.sub") },
    agreementView(model, { list: tr("pages.sources.agree.title"), clock: tr("pages.sources.agree.clock"), none: tr("pages.sources.agree.none"),
      open: (label) => tr("pages.sources.agree.open", { name: label }), summary,
      value: (row) => (row.measured ? `${row.offset === null ? "–" : fmtSeconds(row.offset, 3, true)}  ${row.text}` : "–") }, memory));
}

/** Zeilen des Zeugnisses, Pool-Mitglieder unter einer Kopfzeile mit dem Pool-Namen. */
export function reportRows(report, statusSources = []) {
  const rows = [];
  const columns = 8;
  const seen = new Set();
  for (const src of report.sources || []) {
    if (src.group && !seen.has(src.group)) {
      seen.add(src.group);
      const members = (report.sources || []).filter((s) => s.group === src.group).length;
      rows.push(el("tr", { class: "report-group" }, el("td", { colspan: columns },
        el("span", { class: "mono", text: src.group }), " ",
        el("span", { class: "muted", text: tr("pages.sources.report.pool", { count: members }) }))));
    }
    rows.push(reportRow(src, statusSources));
  }
  return rows;
}

function reportCard(ctx) {
  const ui = ctx.uiState;
  const days = REPORT_DAYS.includes(ui.reportDays) ? ui.reportDays : 7;
  const url = reportUrl(days);
  const report = ctx.data(`sources-report-${days}`, url, 300);
  const picker = rangePicker({ value: days * 86400, options: REPORT_DAYS.map((d) => [d * 86400, tr("pages.sources.report.days", { n: d })]),
    label: tr("pages.sources.report.range"), focusKey: "reportdays",
    onChange: (seconds) => { ui.reportDays = Math.round(seconds / 86400); ctx.rerender(); } });
  const options = { help: "source_report", actions: picker, sub: tr("pages.sources.report.sub") };
  const title = tr("pages.sources.report.title");
  if (!report) return card(title, options, loadingNotice(ctx, `sources-report-${days}`, url, tr("pages.sources.report.what")));
  if (report.status !== "ok") return card(title, options, emptyState(tr("pages.sources.report.empty")));
  const head = [
    [tr("pages.sources.report.col.source"), "hostname_vs_ip"], [tr("pages.sources.report.col.grade"), "report_grade"],
    [tr("pages.sources.report.col.reach"), "report_reach", "num"], [tr("pages.sources.report.col.used"), "report_used", "num"],
    [tr("pages.sources.report.col.bad"), "report_bad", "num"], [tr("pages.sources.report.col.offset"), "report_offset", "num"],
    [tr("pages.sources.report.col.iqr"), "report_iqr", "num"], [tr("pages.sources.report.col.gaps"), "report_gaps", "num"],
  ];
  const rows = reportRows(report, ctx.status.sources || []);
  const table = el("div", { class: "table-scroll" }, stackTable(el("table", { class: "sources-table report-table" },
    el("thead", {}, el("tr", {}, head.map(([label, help, cls]) => el("th", { class: cls || null },
      el("span", { text: label }), infoButton(help, label))))),
    el("tbody", {}, rows.length ? rows : el("tr", {}, el("td", { colspan: head.length, class: "empty-note", text: tr("pages.sources.report.none") }))))));
  const notes = [tr("pages.sources.report.stand", { time: fmtDate(report.generated, { time: "short" }), coverage: fmtNumber(report.coverage_pct, 0) })];
  if (!report.majority) notes.push(tr("pages.sources.report.no_majority", { n: report.majority_min }));
  return card(title, options, table, el("p", { class: "card-sub report-note", text: notes.join(" ") }));
}

export function render(ctx) {
  const { status, history } = ctx;
  const sources = status.sources || [];
  // 1.14: chronyd antwortet nicht → Meldung mit Code statt „Keine Zeitquellen konfiguriert“.
  const down = chronyFailure(status, ctx.uiState);
  const expanded = ctx.uiState.expandedSources || (ctx.uiState.expandedSources = new Set());

  const rows = [];
  // Spalte „Grund“ nur, wenn er bei mindestens einer Quelle mehr sagt als „Zustand“.
  const showReason = sources.some(reasonDiffers);
  const columns = showReason ? 10 : 9;
  for (const source of sources) {
    const open = expanded.has(source.name);
    const label = source.hostname || source.name;
    const toggle = () => { if (open) expanded.delete(source.name); else expanded.add(source.name); ctx.rerender(); };
    const nts = source.auth && source.auth.mode === "NTS";
    rows.push(el("tr", { class: `src-row${open ? " is-open" : ""}`, "data-source": source.name, tabindex: 0, "aria-expanded": open ? "true" : "false",
      onclick: (e) => { if (!e.target.closest("button.info")) toggle(); },
      onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } } },
      el("td", {}, el("div", { class: "src-name" }, el("span", { class: "chev", "aria-hidden": "true", text: open ? "▾" : "▸" }),
        el("div", {}, el("div", { class: "mono", text: label }),
          source.hostname ? el("div", { class: "sub mono", text: source.name }) : null,
          el("div", { class: "sub src-brief", text: tr("pages.sources.brief", { type: TYPE[source.mode] || source.mode_label || "–",
            stratum: source.stratum ?? "–", poll: fmtLogInterval(source.poll) }) }))),
        nts ? badge(source.authenticated ? "NTS ✓" : "NTS", source.authenticated ? "good" : "warn") : null),
      el("td", { "data-col": "type", text: TYPE[source.mode] || source.mode_label || "–" }),
      el("td", { class: "num", "data-col": "stratum", text: source.stratum ?? "–" }),
      el("td", { class: "num", "data-col": "poll", text: fmtLogInterval(source.poll) }),
      el("td", { "data-col": "reach" }, reachRegister(source.reach || 0)),
      el("td", { class: "num", "data-col": "offset", text: offsetText(source) }),
      el("td", { class: "num", "data-col": "jitter", text: hasMeasurement(source) && isNum(source.std_dev) ? fmtSeconds(source.std_dev) : "–" }),
      el("td", { class: "num", "data-col": "uncertainty", text: uncertainty(source) }),
      el("td", { "data-col": "state" }, stateBadge(source)),
      showReason ? el("td", { "data-col": "reason" }, reasonCell(source)) : null));
    if (open) rows.push(el("tr", { class: "src-detail" }, el("td", { colspan: columns },
      details(source, ctx.readonly ? null : sourceSettings(source, sources)))));
  }

  const head = [
    ["Quelle", "hostname_vs_ip"], ["Typ", "source_type", null, "type"], ["Stratum", "stratum", "num", "stratum"], ["Intervall", "poll", "num", "poll"],
    ["Letzte 8", "reach"], ["Offset", "source_offset", "num"], ["Jitter", "jitter", "num", "jitter"],
    ["Unsicherheit", "interval", "num"], ["Zustand", "state_combined"], showReason ? ["Grund", "select_reason"] : null,
  ].filter(Boolean);
  const table = el("div", { class: "table-scroll" }, el("table", { class: "sources-table src-cards" },
    el("thead", {}, el("tr", {}, head.map(([label, help, cls, col]) => el("th", { class: cls || null, "data-col": col || null },
      el("span", { text: label }), infoButton(help, label))))),
    el("tbody", {}, rows.length ? rows : el("tr", {}, el("td", { colspan: columns, class: "empty-note", text: "Keine Zeitquellen konfiguriert." })))));

  // Offset je Quelle
  const names = [...new Set(history.flatMap((s) => Object.keys(s.sources || {})))];
  const hostOf = (name) => (sources.find((s) => s.name === name) || {}).hostname || name;
  // Mitglieder eines Pools melden alle den Pool-Namen: dann die Adresse dazu (Legende) bzw. nur sie (Linienende),
  // sonst wären beide mehrdeutig.
  const shared = (name) => names.some((other) => other !== name && hostOf(other) === hostOf(name));
  const labelOf = (name) => (shared(name) ? `${hostOf(name)} (${name})` : hostOf(name));
  const hidden = ctx.uiState.hiddenSeries || (ctx.uiState.hiddenSeries = new Set());
  // Farbe fest je Quelle (charts.colorFor), Referenzuhren (GPS/PPS) in der Signalfarbe.
  const isRefclock = (name) => (sources.find((s) => s.name === name) || {}).mode === "#";
  const offsetSeries = names.map((name) => ({ id: name, label: labelOf(name), short: shared(name) ? name : null, signal: isRefclock(name),
    points: history.map((s) => [s.t, historyOffset((s.sources || {})[name])]) }));
  // Noch kein Verlauf → eine Zeile „sammelt seit …“ statt einer leeren Fläche. Nie „flach“:
  // Offsets mehrerer Quellen sind auch bei kleiner Spannweite aussagekräftig.
  const offsetCard = chartCard(ctx, {
    title: "Offset je Quelle", help: "source_offset", key: "sources-offset", series: offsetSeries, flat: false,
    sub: "Wie weit jede Quelle von der Systemuhr abweicht. Weicht nur das USB-GPS konstant ab, kalibriere es. Ein Klick auf die Legende blendet Quellen aus.",
    actions: rangeButtons(ctx.range, ctx.setRange), since: history.length ? history[0].t : null,
    zone: ctx.status.system?.tz_name || isNum(ctx.status.system?.utc_offset) ? ctx.status.system : null,
    draw: (host) => lineChart(host, {
      series: offsetSeries,
      format: (v) => fmtSeconds(v, 3, true), axisFormat: axisSeconds, height: 260, hidden, range: ctx.range, end: ctx.status.system?.time,
      ariaLabel: "Offset je Quelle",
      onToggle: (id) => { if (hidden.has(id)) hidden.delete(id); else hidden.add(id); ctx.rerender(); },
      emptyText: "Noch zu wenige Messwerte",
      emptyLabel: tr("pages.sources.no_measurement"),
    }),
  });

  // Klick auf einen Namen in der Übersicht der Bereiche: Zeile unten aufklappen und hinrollen.
  const openSource = (name) => {
    expanded.add(name);
    ctx.rerender();
    ctx.afterRender(() => document.querySelector(`.src-row[data-source="${CSS.escape(name)}"]`)?.scrollIntoView({ block: "center" }));
  };

  return [
    sources.length && !down ? agreementCard(ctx, sources, openSource) : null,
    card("Zeitquellen", { help: "source_type", sub: "Ein Klick auf eine Zeile zeigt alle Werte der Quelle.",
      actions: ctx.readonly ? null : el("a", { class: "button", href: route("settings", "", "s=quellen&f=ntp_sources"), text: tr("pages.sources.edit") }) },
      down ? notice(down) : null, down && !rows.length ? null : table),
    ntsServerCard(status.nts_server),
    reportCard(ctx),
    offsetCard,
    card(tr("pages.sources.steps"), { class: "explain", help: "select_reason",
      sub: tr("pages.sources.steps_line") },
      el("details", { class: "explain-more" }, el("summary", { text: tr("pages.sources.steps_more") }),
      el("ol", { class: "steps" },
        el("li", {}, rich("**Messen**: chrony fragt jede Quelle regelmäßig. Daraus entsteht ein **Vertrauensbereich**, in dem laut dieser Quelle die echte Zeit liegt.")),
        el("li", {}, rich("**Mehrheit finden**: chrony sucht, wo sich die meisten Bereiche überschneiden. Eine Quelle außerhalb **geht falsch (x)** und wird ignoriert.")),
        el("li", {}, rich("**Beste wählen**: Von den übrigen wird die genaueste Quelle **ausgewählt** (`*`). chrony wechselt nur, wenn eine andere deutlich besser ist.")),
        el("li", {}, rich("**Kombinieren**: Fast so gute Quellen werden **kombiniert (+)** und fließen in den Mittelwert ein. Schlechtere bleiben als Reserve **nicht kombiniert (−)**."))),
      emptyState("Bevorzugte Quellen („prefer“) nimmt chrony zuerst, solange sie nicht falsch gehen. Quellen auf „Nur beobachten“ („noselect“) misst es, nutzt sie aber nie."))),
  ].filter(Boolean);
}
