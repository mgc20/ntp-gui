// Seite „Diagnose“: Log, Ereignisse, Diagnosepaket mit Vorschau, Aufzeichnung.
// Alles bleibt lokal: Das Paket wird nur heruntergeladen, nie hochgeladen.
import { t as tr } from "../i18n.js";
import { el, apiPost, isNum, fmtNumber, fmtZoned, serverZone, serverTime } from "../util.js";
import { eventStrip } from "../eventstrip.js";
import { card, pageIntro, infoButton, badge, kv, emptyState, toast, rangePicker } from "../ui.js";
import { helpHref } from "../helpnav.js";

// Nicht bei jedem Status-Refresh neu aufbauen – Filter, Vorschau und Scrollposition bleiben stehen.
export const live = false;

const LOG_REFRESH_MS = 5000;
const RECORDING_REFRESH_MS = 5000;
const LOG_LINES = 500;
const EVENT_LIMIT = 300;

const EVENT_KINDS = {
  service: "Dienst", reload: "Neuladen", settings: "Einstellungen", source: "Quelle", gps: "GPS",
  pps: "PPS", calibration: "Kalibrierung", cert: "Zertifikat", leap: "Schaltsekunde", startup: "Start",
  clients: "Geräte", api: "API", notify: "Benachrichtigung", dns: "DNS", update: "Update-Hinweis", pi: "Pi-Zustand", access: "Zugang", heartbeat: "Lebenszeichen", backup: "Sicherung", peer: "Meine Server", ptp: "PTP", device: "Eigene Geräte", autopilot: "Autopilot", other: "Sonstiges",
};
// Filter „Stufe“: die API liefert ab der gewählten Stufe aufwärts (warn → warn + crit).
const LEVEL_FILTERS = [["", "alle Stufen"], ["warn", "ab Warnung"], ["crit", "nur Kritisch"]];
const LEVEL_LABEL = { info: "Info", warn: "Warnung", crit: "Kritisch" };
const EVENT_RANGES = [[86400, "24 h"], [7 * 86400, "7 Tage"], [30 * 86400, "30 Tage"]];

// Laufende Intervalle dieser Seite – beim nächsten Aufbau bzw. Verlassen beendet.
let timers = [];

function clearTimers() {
  for (const id of timers) clearInterval(id);
  timers = [];
}

function every(ms, node, fn) {
  const id = setInterval(() => {
    if (!node.isConnected) { clearInterval(id); timers = timers.filter((t) => t !== id); return; }
    if (!document.hidden) fn();
  }, ms);
  timers.push(id);
}

function uiState(ctx) {
  if (!ctx.uiState.diag) {
    ctx.uiState.diag = { q: "", problems: false, auto: true, eventRange: 86400, eventKind: "", eventLevel: "", clients: false,
      recording: false, minutes: 5 };
  }
  return ctx.uiState.diag;
}

// --- Helfer ------------------------------------------------------------------
async function getJson(path) {
  const response = await fetch(path, { cache: "no-store", headers: { Accept: "application/json" } });
  let data = null;
  try { data = await response.json(); } catch (error) { /* keine JSON-Antwort */ }
  if (!response.ok) {
    const failure = new Error((data && data.error) || `HTTP ${response.status}`);
    failure.status = response.status;
    failure.data = data;
    throw failure;
  }
  return data;
}

function fmtBytes(bytes) {
  if (!isNum(bytes)) return "–";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${fmtNumber(bytes / 1024, 1)} KB`;
  return `${fmtNumber(bytes / 1024 / 1024, 1)} MB`;
}

// Zeitpunkt in der Zeitzone des Servers – wie Kopfzeile und Ereigniskarte der Übersicht (sys: system aus /api/status).
export function fmtDateTime(unix, sys = null) {
  if (!isNum(unix)) return "–";
  return fmtZoned(unix, serverZone(sys) ? sys : null, { day: "2-digit", month: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function switchControl(label, checked, onChange, help, disabled = false) {
  const input = el("input", { type: "checkbox", checked, disabled, role: "switch",
    onchange: () => onChange(input.checked) });
  return el("span", { class: "diag-switch" },
    el("label", { class: "switch" }, input, el("span", { class: "switch-track", "aria-hidden": "true" }),
      el("span", { class: "switch-text", text: label })),
    infoButton(help, label));
}

// --- Log -------------------------------------------------------------------------
// 1.14: #/system/diagnose?minute=<Unix-Sekunden> (Link „Log dieser Minute“ aus einer Meldung) filtert das Log auf
// diese Minute (der Server nimmt eine Minute davor und danach dazu). Ungültige Werte werden ignoriert – derselbe
// Bereich wie diagnostics.parse_minute (2000 bis 3000), sonst zeigte der Chip einen Filter, den der Server nicht
// anwendet.
export const MINUTE_MIN = 946684800;
export const MINUTE_MAX = 32503680000;
export function minuteFromQuery(query) {
  let value = null;
  try { value = new URLSearchParams(String(query || "")).get("minute"); } catch (error) { value = null; }
  if (!value || !/^\d{9,11}$/.test(value)) return null;
  const number = Number(value);
  if (number < MINUTE_MIN || number > MINUTE_MAX) return null;
  return number - (number % 60);
}

// Der Filter folgt allein dem Link: mit ?minute gefiltert, ohne ?minute nicht. scroll: neu gesetzt (zum Log rollen).
export function minuteState(state, query) {
  const minute = minuteFromQuery(query);
  const scroll = Boolean(minute) && minute !== state.logMinute;
  state.logMinute = minute;
  return scroll;
}

// Chip-Zeit ohne Sekunden: Das Fenster umfasst eine Minute davor und danach.
function fmtMinute(unix, sys = null) {
  if (!isNum(unix)) return "–";
  return fmtZoned(unix, serverZone(sys) ? sys : null, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function hashQuery() {
  const hash = (typeof window !== "undefined" && window.location?.hash) || "";
  const index = hash.indexOf("?");
  return index < 0 ? "" : hash.slice(index + 1);
}

function logCard(state, system) {
  const list = el("div", { class: "diag-log", role: "log", tabindex: "0", "aria-label": "Log" });
  const meta = el("span", { class: "toolbar-label", text: "lädt …" });
  let first = true;
  let loading = false;
  let again = false;

  // Filter während einer laufenden Abfrage geändert: deren Antwort passt nicht mehr – verwerfen und neu fragen.
  const load = async () => {
    if (loading) { again = true; return; }
    loading = true;
    const params = new URLSearchParams({ lines: String(LOG_LINES) });
    if (state.q) params.set("q", state.q);
    if (state.problems) params.set("level", "warn");
    if (state.logMinute) params.set("minute", String(state.logMinute));
    try {
      const data = (await getJson(`/api/logs?${params}`)) || {};
      if (again) return;
      const lines = Array.isArray(data.lines) ? data.lines : [];
      const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
      if (!lines.length) {
        list.replaceChildren(emptyState(data.available === false
          ? "Noch kein Log. Es entsteht, sobald der Container läuft (`ntp-gui.log`)."
          : state.logMinute ? tr("pages.diagnose.minute_empty") : "Keine passenden Zeilen."));
      } else {
        list.replaceChildren(...lines.map((line) => el("div", { class: "diag-log-line", dataset: { level: line.level || "info" } },
          el("span", { class: "diag-log-n", "aria-hidden": "true", text: String(line.n ?? "") }),
          el("span", { class: "diag-log-text", text: line.text }))));
      }
      const shown = lines.length;
      meta.textContent = data.truncated || (isNum(data.total) && data.total > shown)
        ? `${shown} von ${fmtNumber(data.total)} Zeilen` : `${shown} Zeilen`;
      if (first || atBottom) list.scrollTop = list.scrollHeight;
      first = false;
    } catch (error) {
      if (again) return;
      list.replaceChildren(emptyState(error.status === 404
        ? "Diese Version kann das Log noch nicht anzeigen."
        : `Log nicht abrufbar: ${error.message}`));
      meta.textContent = "";
    } finally {
      loading = false;
      if (again) { again = false; load(); }
    }
  };

  let debounce = null;
  const search = el("input", { type: "search", placeholder: "Filtern …", value: state.q, "aria-label": "Log filtern",
    oninput: () => {
      state.q = search.value;
      clearTimeout(debounce);
      debounce = setTimeout(() => { first = true; load(); }, 300);
    } });
  // Filter auf eine Minute (aus einer Meldung): als Chip mit „✕“ zum Aufheben.
  const minuteChip = state.logMinute ? el("button", { type: "button", class: "chip diag-minute", "aria-pressed": "true",
    "aria-label": tr("pages.diagnose.minute_clear"),
    text: `${tr("pages.diagnose.minute_filter", { time: fmtMinute(state.logMinute, system ? system() : null) })} ✕`,
    onclick: () => {
      state.logMinute = null;
      minuteChip.remove();
      try { window.history.replaceState(window.history.state, "", "#/system/diagnose"); } catch (error) { /* egal */ }
      first = true;
      load();
    } }) : null;
  const toolbar = el("div", { class: "toolbar diag-toolbar" },
    minuteChip,
    el("span", { class: "diag-field" }, search, infoButton("diag_log_filter", "Log filtern")),
    switchControl("nur Warnungen/Fehler", state.problems, (on) => { state.problems = on; first = true; load(); },
      "diag_log_problems"),
    switchControl("automatisch aktualisieren", state.auto, (on) => { state.auto = on; if (on) load(); }, "diag_log_auto"),
    el("button", { type: "button", class: "button", text: "Aktualisieren", onclick: () => load() }),
    meta);

  load();
  every(LOG_REFRESH_MS, list, () => { if (state.auto && !loading) load(); });

  return card("Log", { help: "diag_log", id: "diag-log",
    sub: "Meldungen aller Dienste, neueste unten. Gelb = Warnung, Rot = Fehler." },
  toolbar,
  el("div", { class: "diag-legend" },
    el("span", { class: "diag-legend-item", dataset: { level: "warn" }, text: "Warnung" }),
    el("span", { class: "diag-legend-item", dataset: { level: "crit" }, text: "Fehler" }),
    infoButton("diag_log_level", "Einstufung der Zeilen")),
  list);
}

// --- Ereignisse ------------------------------------------------------------------
// Rohdaten eines Ereignisses (k=v) sind eingeklappt – sichtbar bleibt der Titel.
function eventKey(event) {
  return `${event.t ?? ""}|${event.kind ?? ""}|${event.title ?? ""}`;
}

// Neuaufbau der Liste (alle 30 s, Filter): aufgeklappte Rohdaten bleiben offen, der Fokus bleibt auf
// ihrer Zusammenfassung.
function keepRawState(body, rebuild) {
  const open = new Set([...body.querySelectorAll("details.diag-event-raw[open]")].map((d) => d.dataset.key));
  const active = document.activeElement;
  const focused = active && body.contains(active) ? active.closest("details.diag-event-raw")?.dataset.key : null;
  rebuild();
  for (const details of body.querySelectorAll("details.diag-event-raw")) {
    if (open.has(details.dataset.key)) details.open = true;
    if (focused && details.dataset.key === focused) details.querySelector("summary")?.focus({ preventScroll: true });
  }
}

export function eventRow(event, sys = null) {
  const data = event.data && typeof event.data === "object" ? Object.entries(event.data) : [];
  return el("li", { class: "diag-event", dataset: { level: event.level || "info" } },
    el("span", { class: "diag-event-time mono", text: fmtDateTime(event.t, sys) }),
    badge(LEVEL_LABEL[event.level] || event.level || "Info", event.level === "crit" ? "crit"
      : event.level === "warn" ? "warn" : "info"),
    el("span", { class: "diag-event-kind", text: EVENT_KINDS[event.kind] || event.kind || "–" }),
    el("span", { class: "diag-event-title", text: event.display_title || event.title || "" }),
    data.length ? el("details", { class: "diag-event-raw", dataset: { key: eventKey(event) } }, el("summary", { text: "Rohdaten" }),
      el("code", { class: "diag-event-data mono",
        text: data.map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ") })) : null);
}

function eventsCard(state, system = () => null) {
  const body = el("div", { class: "diag-events" }, emptyState("lädt …"));
  let latest = 0;
  const load = async () => {
    const seq = latest += 1;   // nur die Antwort auf die jüngste Anfrage zählt
    const since = Math.floor(serverTime()) - state.eventRange;
    const params = new URLSearchParams({ since: String(since), limit: String(EVENT_LIMIT) });
    if (state.eventKind) params.set("kinds", state.eventKind);
    if (state.eventLevel) params.set("level", state.eventLevel);
    const filtered = Boolean(state.eventKind || state.eventLevel);
    try {
      const data = await getJson(`/api/events?${params}`);
      if (seq !== latest) return;
      const list = Array.isArray(data) ? data : (data && Array.isArray(data.events) ? data.events : []);
      const events = list.filter((e) => e && typeof e === "object").sort((a, b) => (b.t || 0) - (a.t || 0));
      keepRawState(body, () => body.replaceChildren(...(events.length
        ? [eventStrip(events, { since, until: serverTime(), kinds: EVENT_KINDS, levels: LEVEL_LABEL, sys: system(),
          full: events.length < EVENT_LIMIT, open: (i) => body.querySelectorAll(".diag-event")[i] }),
        el("ul", { class: "diag-event-list" }, events.map((e) => eventRow(e, system())))]
        : [emptyState(filtered ? "Keine Ereignisse, die zum Filter passen."
          : "In diesem Zeitraum ist nichts Besonderes passiert.")])));
    } catch (error) {
      if (seq !== latest) return;
      body.replaceChildren(emptyState(error.status === 404
        ? "Diese Version hat noch kein Ereignisprotokoll."
        : `Ereignisse nicht abrufbar: ${error.message}`));
    }
  };
  // Zeitraum: derselbe Baustein wie auf allen anderen Seiten (ui.rangePicker).
  const ranges = rangePicker({ value: state.eventRange, options: EVENT_RANGES, label: "Zeitraum", focusKey: "eventrange",
    onChange: (seconds) => { state.eventRange = seconds; load(); } });
  const select = (options, value, label, onPick) => {
    const node = el("select", { "aria-label": label }, options.map(([v, text]) =>
      el("option", { value: v, selected: v === value ? true : null, text })));
    node.addEventListener("change", () => { onPick(node.value); load(); });
    return node;
  };
  const kindSelect = select([["", "alle Arten"], ...Object.entries(EVENT_KINDS)], state.eventKind,
    "Art des Ereignisses", (v) => { state.eventKind = v; });
  const levelSelect = select(LEVEL_FILTERS, state.eventLevel, "Stufe", (v) => { state.eventLevel = v; });
  load();
  every(30000, body, load);
  return card("Ereignisse", { help: "diag_events",
    actions: ranges,
    sub: "Neustarts, Quellenwechsel, GPS-Fix und Zertifikate, neueste oben." },
  el("div", { class: "toolbar diag-toolbar diag-event-filters" },
    el("label", { class: "diag-field" }, el("span", { class: "toolbar-label", text: "Art" }), kindSelect),
    infoButton("diag_event_kind", "Art des Ereignisses"),
    el("label", { class: "diag-field" }, el("span", { class: "toolbar-label", text: "Stufe" }), levelSelect),
    infoButton("diag_event_level", "Stufe")),
  body);
}

// --- Diagnosepaket --------------------------------------------------------------------
function sectionText(name, value) {
  if (typeof value === "string") return value;
  if (value && typeof value === "object" && !Array.isArray(value)
      && ["config", "chrony", "logs", "recording"].includes(name)) {
    return Object.entries(value).map(([k, v]) => `===== ${k} =====\n${typeof v === "string" ? v
      : JSON.stringify(v, null, 2)}\n`).join("\n");
  }
  return JSON.stringify(value, null, 2);
}

function sectionDetails(section, value) {
  const pre = el("pre", { class: "code diag-pre" });
  const details = el("details", { class: "diag-section" },
    el("summary", {},
      el("span", { class: "diag-section-title", text: section.title || section.name }),
      el("span", { class: "diag-section-file mono", text: section.file || "" }),
      el("span", { class: "diag-section-size", text: fmtBytes(section.size) }),
      section.truncated ? badge("gekürzt", "warn") : null),
    pre);
  // Erst beim Aufklappen füllen: ein großes Log soll die Seite nicht bremsen.
  details.addEventListener("toggle", () => {
    if (details.open && !pre.textContent) pre.textContent = sectionText(section.name, value);
  });
  return details;
}

function previewView(data) {
  if (!data || data.ok === false) {
    const leaks = (data && data.leaks) || [];
    return el("div", { class: "diag-preview", "data-state": "error" },
      el("p", { class: "diag-error", text: (data && data.error) || "Vorschau fehlgeschlagen." }),
      leaks.length ? el("ul", { class: "diag-removed" }, leaks.slice(0, 20).map((f) =>
        el("li", { text: `${f.kind}: ${f.path}` }))) : null);
  }
  const sections = data.sections || [];
  const removed = (data.removed && data.removed.removed) || {};
  const labels = (data.removed && data.removed.labels) || {};
  const total = sections.reduce((sum, s) => sum + (s.size || 0), 0);
  const entries = Object.entries(removed).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  return el("div", { class: "diag-preview" },
    kv([
      ["Abschnitte", `${sections.length} Dateien + MANIFEST.txt`, "diag_sections"],
      ["Größe (ungepackt)", fmtBytes(total), "diag_sections"],
      ["Pseudonyme", fmtNumber((data.removed || {}).pseudonyms || 0), "diag_pseudonyms"],
    ]),
    el("h3", { class: "diag-subhead" }, el("span", { text: "Entfernt oder ersetzt" }), infoButton("diag_removed")),
    entries.length
      ? el("ul", { class: "diag-removed" }, entries.map(([key, count]) => el("li", {},
        el("strong", { text: `${fmtNumber(count)} ×` }), " ", el("span", { text: labels[key] || key }))))
      : emptyState("Es gab nichts zu entfernen."),
    el("h3", { class: "diag-subhead" }, el("span", { text: "So sieht das Paket aus" }), infoButton("diag_preview")),
    el("div", { class: "diag-sections" }, sections.map((s) => sectionDetails(s, (data.content || {})[s.name]))));
}

function filenameFrom(response) {
  const header = response.headers.get("Content-Disposition") || "";
  const match = header.match(/filename="?([^";]+)"?/);
  return match ? match[1] : "ntp-gui-diagnose.tar.gz";
}

function bundleCard(state) {
  const output = el("div", { class: "diag-output" });
  const query = () => new URLSearchParams({ clients: state.clients ? "1" : "0",
    recording: state.recording ? "1" : "0" }).toString();
  const previewButton = el("button", { type: "button", class: "button", text: "Vorschau" });
  const downloadButton = el("button", { type: "button", class: "button primary", text: "Herunterladen" });

  const clientSwitch = switchControl("Client-Liste einschließen (pseudonymisiert)", state.clients,
    (on) => { state.clients = on; staleView(); }, "diag_include_clients");
  const recordingSwitch = switchControl("Aufzeichnung einschließen", state.recording,
    (on) => { state.recording = on; staleView(); }, "diag_include_recording");
  // Während ein Paket entsteht, sind auch die Schalter gesperrt: Sein Inhalt steht mit dem Start fest.
  const lock = (on) => {
    for (const node of [previewButton, downloadButton, clientSwitch.querySelector("input"),
      recordingSwitch.querySelector("input")]) node.disabled = on;
  };

  // Die angezeigte Vorschau: ihr Merker (reuse) und die Schalter, mit denen sie entstand. Nur dann
  // liefert der Download genau dieses Paket; sonst baut der Server neu.
  let shown = null;

  const busyNote = (seconds) => emptyState("Paket wird erstellt und gefiltert … "
    + (isNum(seconds) && seconds > 0 ? `(seit ${seconds} s) ` : "")
    + (state.recording ? "Mit Aufzeichnung dauert das auf einem Raspberry Pi oft mehrere Minuten. " : "")
    + "Du kannst das Dashboard weiter benutzen.");

  // Der Server baut im Hintergrund und antwortet spätestens nach etwa 10 s – fertig oder „läuft noch“
  // (202). Keine Anfrage bleibt lange offen, sonst bricht ein Reverse Proxy sie ab (oft nach 60 s).
  async function buildPreview(asked) {
    let data = await getJson(`/api/diagnostics/preview?${asked}&async=1`);
    while (data && data.pending && data.job) {
      output.replaceChildren(busyNote(data.seconds));
      await new Promise((resolve) => setTimeout(resolve, 2000));
      data = await getJson(`/api/diagnostics/preview?${new URLSearchParams({ job: String(data.job) })}`);
    }
    return data;
  }

  // Vorschau holen und anzeigen; true, wenn sie heruntergeladen werden kann.
  async function showPreview() {
    shown = null;
    output.replaceChildren(busyNote());
    const asked = query();
    try {
      const data = await buildPreview(asked);
      output.replaceChildren(previewView(data));
      if (data && data.ok !== false && data.reuse) shown = { query: asked, reuse: String(data.reuse) };
    } catch (error) {
      output.replaceChildren(previewView(error.data || { ok: false, error: error.message }));
    }
    return shown !== null;
  }

  previewButton.addEventListener("click", async () => {
    lock(true);
    try {
      await showPreview();
    } finally {
      lock(false);
    }
  });

  // Schalter geändert: Die angezeigte Vorschau zeigt nicht mehr, was heruntergeladen würde.
  const staleView = () => {
    if (shown === null && !output.firstChild) return;
    shown = null;
    if (!previewButton.disabled) output.replaceChildren();
  };

  downloadButton.addEventListener("click", async () => {
    lock(true);
    // Heruntergeladen wird immer das Paket einer Vorschau (dieselben Daten, sofort). Gibt es zu den
    // Schaltern noch keine, wird sie zuerst gebaut und angezeigt – so bleibt auch hier keine Anfrage
    // minutenlang offen.
    const asked = query();
    const hadPreview = shown !== null && shown.query === asked
      && output.querySelector(".diag-preview:not([data-state=error])") !== null;
    if (!hadPreview && !(await showPreview())) {
      lock(false);
      toast("Diagnosepaket nicht erstellt", "crit");
      return;
    }
    // Seite inzwischen verlassen und die Schalter dort geändert: nichts speichern, was abgewählt ist.
    const outdated = () => {
      if (shown.query === query()) return false;
      toast(tr("pages.diagnose.bundle_outdated"), "warn");
      return true;
    };
    if (outdated()) { lock(false); return; }
    const reuse = `&${new URLSearchParams({ reuse: shown.reuse })}`;
    try {
      let response = await fetch(`/api/diagnostics/bundle?${shown.query}${reuse}`, { cache: "no-store" });
      // 409: Die Vorschau gilt nicht mehr (zu alt, Einstellungen geändert, anderswo ersetzt). Statt eines
      // langen Baus in dieser Anfrage eine neue Vorschau im Hintergrund – und die dann herunterladen.
      if (response.status === 409 && await showPreview()) {
        if (outdated()) return;
        response = await fetch(`/api/diagnostics/bundle?${shown.query}&${new URLSearchParams({ reuse: shown.reuse })}`,
          { cache: "no-store" });
      }
      if (!response.ok) {
        let data = null;
        try { data = await response.json(); } catch (error) { /* kein JSON */ }
        shown = null;
        output.replaceChildren(previewView(data || { ok: false, error: `HTTP ${response.status}` }));
        toast("Diagnosepaket nicht erstellt", "crit");
        return;
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = el("a", { href: url, download: filenameFrom(response), hidden: true });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      toast("Diagnosepaket gespeichert, nichts wurde hochgeladen");
    } catch (error) {
      toast(`Herunterladen fehlgeschlagen: ${error.message}`, "crit");
    } finally {
      lock(false);
    }
  });

  return card("Diagnosepaket", { help: "diag_bundle",
    sub: "Für ein GitHub-Issue oder für jemanden, der dir hilft. Die Vorschau zeigt vorher "
      + "**genau**, was drinsteht." },
  el("p", { class: "diag-privacy" },
    el("span", { text: `${tr("pages.diagnose.privacy")} ` }), infoButton("diag_privacy", "Datenschutzfilter", { title: "Datenschutzfilter",
      text: "Diese Daten stehen nie im Paket: Koordinaten, Satellitenwinkel, Seriennummern, MAC-Adressen, öffentliche "
      + "IP-Adressen, eigene Domains und Zeitzonennamen.", withHelp: true }),
    infoButton("diag_no_upload", "Nichts wird hochgeladen", { title: "Nichts wird hochgeladen", withHelp: true,
      text: "Nichts wird hochgeladen: Du lädst das Paket selbst herunter. Die Vorschau zeigt vorher genau, was drinsteht." })),
  el("div", { class: "diag-options" }, clientSwitch, recordingSwitch),
  el("div", { class: "button-row" },
    previewButton, infoButton("diag_preview", "Vorschau"),
    downloadButton, infoButton("diag_download", "Herunterladen")),
  output);
}

// --- Aufzeichnung -------------------------------------------------------------------------
function recordingCard(state, readonly, system = () => null) {
  const status = el("div", { class: "diag-recording-status" }, emptyState("lädt …"));
  const minutes = el("input", { type: "number", min: "1", max: "60", step: "1", value: String(state.minutes),
    "aria-label": "Dauer in Minuten", class: "diag-minutes", disabled: readonly,
    onchange: () => { state.minutes = Math.min(60, Math.max(1, Math.round(Number(minutes.value) || 5))); minutes.value = String(state.minutes); } });
  const start = el("button", { type: "button", class: "button primary", text: "Aufzeichnung starten", disabled: readonly });
  const stop = el("button", { type: "button", class: "button", text: "Stoppen", hidden: true, disabled: readonly });

  const show = (raw) => {
    const data = raw && typeof raw === "object" ? raw : {};
    const active = Boolean(data.active);
    start.hidden = active;
    stop.hidden = !active;
    const state_ = active
      ? `läuft${isNum(data.ends) ? ` bis ${fmtDateTime(data.ends, system())}` : ""}`
      : data.available ? `fertig${isNum(data.started) ? ` (gestartet ${fmtDateTime(data.started, system())})` : ""}` : "keine Aufzeichnung";
    status.replaceChildren(kv([
      ["Zustand", active ? badge(state_, "info") : state_, "diag_recording_status"],
      ["Einträge", isNum(data.entries) ? fmtNumber(data.entries) : "–", "diag_recording_entries"],
      ["Größe", fmtBytes(data.size), "diag_recording_size"],
    ]));
  };
  let starting = false;
  const load = async () => {
    try {
      show(await getJson("/api/recording"));
      start.disabled = readonly || starting;
    } catch (error) {
      if (error.status === 404) start.disabled = true;   // sonst nur eine Störung: Der Knopf bleibt nutzbar
      status.replaceChildren(emptyState(error.status === 404
        ? "Diese Version kann noch nicht aufzeichnen."
        : `Zustand nicht abrufbar: ${error.message}`));
    }
  };
  start.addEventListener("click", async () => {
    starting = true;
    start.disabled = true;
    try {
      show(await apiPost("/api/recording", { seconds: state.minutes * 60 }));
      toast(`Aufzeichnung läuft ${state.minutes} min`);
    } catch (error) {
      toast(`Aufzeichnung nicht gestartet: ${error.message}`, "crit");
    } finally {
      starting = false;
      start.disabled = readonly;
    }
  });
  stop.addEventListener("click", async () => {
    stop.disabled = true;
    try {
      show(await apiPost("/api/recording", { stop: true }));
      toast("Aufzeichnung beendet");
    } catch (error) {
      toast(`Stoppen fehlgeschlagen: ${error.message}`, "crit");
    } finally {
      stop.disabled = readonly;
    }
  });
  load();
  every(RECORDING_REFRESH_MS, status, load);

  return card("Aufzeichnung", { help: "diag_recording",
    sub: "Speichert, was ntp-gui von chronyc, gpsd, pmc und ethtool liest. So können Entwickler dein Problem "
      + "**genau** nachstellen. Die Datei bleibt auf diesem Server. Ins Diagnosepaket kommt "
      + "sie nur mit „Aufzeichnung einschließen“, gefiltert wie alles andere." },
  el("div", { class: "button-row" },
    el("label", { class: "diag-field" }, el("span", { class: "toolbar-label", text: "Dauer (Minuten)" }), minutes),
    infoButton("diag_recording_duration", "Dauer"),
    start, stop),
  readonly ? emptyState("Das Dashboard ist schreibgeschützt (`WEB_READONLY`). Aufzeichnen ist gesperrt.") : null,
  status);
}

// --- Seite ---------------------------------------------------------------------------------
export function render(ctx) {
  clearTimers();
  const state = uiState(ctx);
  const system = () => ctx.status?.system || null;
  if (minuteState(state, hashQuery()) && ctx.afterRender) {
    ctx.afterRender(() => document.getElementById("diag-log")?.scrollIntoView({ block: "start" }));
  }
  return [
    // Eine Zeile: wofür die Seite ist und dass nichts hochgeladen wird; der Rest im ⓘ.
    pageIntro(tr("pages.diagnose.intro"), { help: "diag_page", title: "Diagnose" },
    el("p", { class: "page-intro-text" }, `${tr("pages.diagnose.troubleshoot_hint")} `,
      el("a", { href: "#/clients/probleme?s=fehlersuche", text: tr("pages.diagnose.troubleshoot_link") }), " · ",
      // Statt eines ⓘ direkt am Link (dessen Tippfläche überdeckte den Link): Verweis auf den Hilfe-Eintrag.
      el("a", { href: helpHref("troubleshoot"), text: tr("help.more") }))),
    eventsCard(state, system),
    logCard(state, system),
    bundleCard(state),
    recordingCard(state, ctx.readonly, system),
  ];
}
