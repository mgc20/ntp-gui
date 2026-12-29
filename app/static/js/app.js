// Einstieg: Navigation, Aktualisierung, Datencache, Neustart-Anzeige.
import { el, STATUS_EVENT, apiGet, storageGet, storageSet, fmtTime, fmtServerDateTime, serverZone, staleText, isNum, serverClock, serverNow, reloadSettled, logout, noteServerClock, noteServerZone } from "./util.js";
import { toast, isPopoverOpen, infoButton, badge, gatherInfos } from "./ui.js";
import { resetChartState, setChartMarkers } from "./charts.js";
import * as overview from "./pages/overview.js";
import * as sources from "./pages/sources.js";
import * as gps from "./pages/gps.js";
import * as ptp from "./pages/ptp.js";
import * as clockquality from "./pages/clockquality.js";
import * as hardware from "./pages/hardware.js";
import * as displays from "./pages/displays.js";
import * as clients from "./pages/clients.js";
import * as diagnose from "./pages/diagnose.js";
import * as autopilot from "./pages/autopilot.js";
import * as notify from "./pages/notify.js";
import * as instances from "./pages/instances.js";
import * as report from "./pages/report.js";
import * as settings from "./pages/settings.js";
import * as setup from "./pages/setup.js";
import * as help from "./pages/help.js";
import * as muster from "./pages/muster.js";
import { t, initI18n, setLanguage, language, LANGUAGES, onLanguageChange } from "./i18n.js";
import { NAV, resolve, route, tabsOf, navOf, stampEntry, hashChange } from "./routes.js";
import { pageTopic, topicHref } from "./helpnav.js";
import { icon } from "./icons.js";
import { releaseDetached } from "./motion.js";
import { createSearch } from "./globalsearch.js";
import { createShortcuts, shortcutList } from "./shortcuts.js";
import { captureFocus, restoreFocus, renderGate, afterQueue } from "./focus.js";
import { createTabState, enabledFrom, STORAGE_KEY as TAB_STATE_KEY, CHANGE_EVENT as TAB_STATE_EVENT } from "./tabstate.js";

// Routentabelle, alte Routen und Reiter stehen in routes.js (ohne DOM, in Node getestet).
const MODULES = { overview, sources, gps, clients, clockquality, hardware, ptp, displays, autopilot, diagnose, notify, instances, report, settings, setup, help, muster };

// ?dev=1 in der Adresse (vor oder nach dem #) schaltet die Entwicklerseiten frei.
function devMode() {
  const hashQuery = window.location.hash.split("?")[1] || "";
  return new URLSearchParams(window.location.search).get("dev") === "1" || new URLSearchParams(hashQuery).get("dev") === "1";
}

function pageTitle(page) {
  return page.title || t(page.titleKey);
}

const state = {
  status: null,
  history: [],
  range: storageGet("ntp-gui-range", 3600),
  uiState: {},
  cache: new Map(),
  timer: null,
  failed: 0,
  reload: null,
  lastOk: null,   // Serverzeit (ms) der letzten erfolgreichen Abfrage – für „veraltet seit …“
  clock: null,    // Serverzeit und Browserzeit beim letzten Status – die Browseruhr kann falsch gehen
};

const main = document.getElementById("main");
const nav = document.getElementById("nav");

// 1.13: Zustand im Browser-Tab – Favicon-Ampel und Zahl der Hinweise im Titel (tabstate.js). Schalter unter
// Einstellungen → Dashboard & Zugang, nur in diesem Browser; „keine Verbindung“ erst nach der Entprellfrist.
const favicon = document.querySelector("link[rel~='icon']");
const tabStateOn = () => enabledFrom(storageGet(TAB_STATE_KEY, true));
const tabState = createTabState({
  enabled: tabStateOn,
  staticHref: favicon?.getAttribute("href") || null,
  setIcon: (href) => favicon?.setAttribute("href", href),
  setTitle: (text) => { document.title = text; },
  offlineText: () => t("app.tab_offline"),
});
// Schalter umgelegt (hier oder in einem anderen Tab): Ein verborgener Tab holt eingeschaltet sofort den Status und
// fragt dann alle 30 s weiter ab; ausgeschaltet hört er auf. Den Zustand vom Verbergen zeigt er nicht wieder an.
function tabStateChanged() {
  tabState.apply();
  if (!document.hidden) return;
  if (tabStateOn()) refresh();
  else clearTimeout(state.timer);
}
window.addEventListener(TAB_STATE_EVENT, tabStateChanged);
window.addEventListener("storage", (event) => { if (event.key === TAB_STATE_KEY || event.key === null) tabStateChanged(); });
// Verborgener Tab mit eingeschaltetem Zustand im Tab: nur noch der Status, alle 30 s – damit Symbol und Titel
// auch im Hintergrund stimmen. Ohne den Schalter fragt ein verborgener Tab wie bisher gar nicht ab.
const HIDDEN_REFRESH_MS = 30_000;

// #/<seite>/<unterpfad> – der Unterpfad (z. B. die Adresse auf #/clients/192.0.2.5) geht als
// ctx.subpath an die Seite. Alte Routen löst resolve() zu ihrem Ziel auf; die Adresszeile stellt
// redirectLegacy() um.
function currentRoute() {
  let found = resolve(window.location.hash, devMode());
  if (found.redirect) found = resolve(found.redirect, devMode());
  return found.redirect ? resolve("#/") : found;
}

function currentPage() {
  const page = currentRoute().page;
  return { ...page, module: MODULES[page.id] };
}

// Alte Lesezeichen (#/ptp, #/einstellungen?s=gps, #/hardware/…): Adresse ersetzen, ohne Verlaufseintrag.
// Der folgende hashchange zeichnet die neue Seite.
function redirectLegacy() {
  const found = resolve(window.location.hash, devMode());
  if (!found.redirect) return false;
  window.location.replace(found.redirect);
  return true;
}

// --- Datencache für seitenbezogene Abfragen ---------------------------------
function data(key, url, ttlSeconds) {
  const entry = state.cache.get(key);
  const now = Date.now();
  // Ein Fehler gilt ttlSeconds lang (bei 0: 5 s) – sonst fragte die Seite nach einem 404 bei jedem
  // Neuzeichnen neu.
  const fresh = entry && entry.url === url && !entry.stale && (entry.data !== undefined
    ? ttlSeconds === 0 || now - entry.time < ttlSeconds * 1000
    : Boolean(entry.error) && now - entry.time < (ttlSeconds || 5) * 1000);
  if (!fresh && !(entry && entry.pending && entry.url === url)) {
    const same = entry?.url === url;
    const record = { url, pending: true, time: entry?.time || 0, data: same ? entry.data : undefined,
      error: same ? entry.error || null : null };
    state.cache.set(key, record);
    apiGet(url).then((result) => {
      Object.assign(record, { data: result, time: Date.now(), pending: false, error: null });
      render({ background: true });
    }).catch((error) => {
      const known = record.error;
      Object.assign(record, { pending: false, time: Date.now(), error: { status: error.status || 0, message: error.message,
        code: error.code, method: error.method, endpoint: error.endpoint, time: error.time,
        serverMessage: error.serverMessage } });
      // Nur neu zeichnen, wenn der Fehler neu ist – sonst hinge die Seite in einer Schleife.
      if (!known || known.status !== record.error.status) render({ background: true });
      if (!record.error.status || record.error.status >= 500) retryLater(record, key, url, ttlSeconds, state.shown?.id);
    });
  }
  const current = state.cache.get(key);
  return current && current.url === url ? current.data : undefined;
}

// Nach einem Netz- oder Serverfehler von selbst erneut fragen, solange dieselbe Seite offen ist: Seiten mit
// live = false zeichnet sonst nichts neu, und der Fehler bliebe stehen. Neu gezeichnet wird erst, wenn sich etwas ändert.
function retryLater(record, key, url, ttlSeconds, pageId) {
  setTimeout(() => {
    if (state.cache.get(key) !== record || record.pending || !record.error || state.shown?.id !== pageId) return;
    if (document.hidden) { retryLater(record, key, url, ttlSeconds, pageId); return; }
    record.stale = true;
    data(key, url, ttlSeconds);
  }, (ttlSeconds || 5) * 1000);
}

// Letzter Fehler einer Abfrage ({status, message}) – z. B. 404, damit eine Seite „keine Daten“
// statt endlos „Lade …“ zeigen kann. null, solange die letzte Abfrage geklappt hat.
function dataError(key, url) {
  const entry = state.cache.get(key);
  return entry && entry.url === url && entry.data === undefined ? entry.error || null : null;
}

// Es gibt schon eine Antwort, die letzte Abfrage ist aber gescheitert: Gezeigt wird ein alter Stand.
function isOutdated(key) {
  const entry = state.cache.get(key);
  return Boolean(entry && entry.data !== undefined && entry.error);
}

function invalidate(key) { state.cache.delete(key); }

// Beim nächsten data() neu holen; bis die Antwort da ist (oder wenn sie ausbleibt), bleibt der bisherige Stand stehen.
// Läuft gerade eine Abfrage, kann ihre Antwort schon überholt sein: Sie wird gezeigt, danach wird noch einmal gefragt.
function expire(key) {
  const entry = state.cache.get(key);
  if (entry) entry.stale = true;
}

// Eine selbst geholte Antwort übernehmen und zeigen. Eine noch laufende ältere Abfrage zählt danach nicht mehr.
function put(key, url, result) {
  state.cache.set(key, { url, pending: false, time: Date.now(), data: result, error: null });
  render({ background: true });
}

// --- Rendern -----------------------------------------------------------------
const after = afterQueue();

// Tastaturfokus, Cursor und Markierung über das Neuzeichnen retten: focus.js.
// Neuzeichnen im Hintergrund (Refresh, nachgeladene Daten, Fenstergröße) wartet, solange jemand in einem
// Zahlenfeld oder einer Auswahlliste ist oder einen Zeiger in #main gedrückt hält (renderGate in focus.js).
// Nachgeholt wird erst nach dem Fokuswechsel bzw. nach dem Klick (setTimeout 0 nach pointerup läuft nach
// dem click-Ereignis): Dann kennt captureFocus() das neue Feld, und der Klick traf noch sein Element.
const gate = renderGate(() => setTimeout(() => { if (gate.deferred) render({ background: true }); }, 0));
main.addEventListener("pointerdown", () => gate.pointerDown(), true);
for (const type of ["pointerup", "pointercancel"]) window.addEventListener(type, () => gate.pointerUp(), true);
window.addEventListener("blur", () => gate.pointerUp());
main.addEventListener("focusout", () => gate.focusOut());

// Seiten mit Zeitdiagrammen – nur dort werden Ereignismarker geladen.
const CHART_PAGES = new Set(["overview", "sources", "gps", "ptp", "clients", "clockquality", "muster"]);
const MARKER_RANGE = 31 * 86400;

function render({ background = false } = {}) {
  if (gate.blocks(background, main, document.activeElement)) return;
  const route = currentRoute();
  const page = currentPage();
  state.shown = page;
  tabState.base(`${pageTitle(page)} · ${state.status?.system?.title || "ntp-gui"}`);
  markActive(page);
  renderTitle(page);
  renderTabs(page);
  if (!state.status && !["help", "settings", "muster"].includes(page.id)) {
    main.replaceChildren(el("p", { class: "empty-note", text: t("app.connecting_server") }));
    return;
  }
  const scroll = window.scrollY;
  after.begin();
  // 1.6 (T7): Ereignismarker für alle Zeitdiagramme der Seite (höchstens 31 Tage, einmal je Minute).
  setChartMarkers(CHART_PAGES.has(page.id) ? data("chart-markers", `/api/timeline/markers?range=${MARKER_RANGE}`, 60)?.markers : []);
  const ctx = {
    status: state.status || {},
    history: state.history,
    range: state.range,
    uiState: state.uiState,
    subpath: route.sub,
    readonly: Boolean(state.status?.ui?.readonly),
    setRange: (seconds) => { state.range = seconds; storageSet("ntp-gui-range", seconds); refresh(); },
    rerender: () => render(),
    afterRender: (fn) => after.add(fn),
    data, dataError, isOutdated, invalidate, expire, put,
    watchReload,
    refresh: () => refresh(),
  };
  let nodes;
  try {
    nodes = page.module.render(ctx);
  } catch (error) {
    console.error(error);
    nodes = [el("p", { class: "empty-note", text: t("app.render_error", { message: error.message }) })];
  }
  const focus = captureFocus(main, document.activeElement);
  main.replaceChildren(...nodes.filter(Boolean), pageHelpLink(page.id));
  gatherInfos(main);
  releaseDetached();
  after.flush();
  restoreFocus(main, focus, document.activeElement, document.body);
  window.scrollTo(0, scroll);
}

// 1.11: Unter den Seiten (nicht Einstellungen, Hilfe, Einrichtung) ein Verweis auf das passende Hilfe-Thema
// (helpnav.js PAGE_TOPICS).
function pageHelpLink(pageId) {
  const topic = pageTopic(pageId);
  return topic ? el("p", { class: "page-help" }, el("a", { href: topicHref(topic.id), text: t("help.page_more", { topic: topic.title }) })) : "";
}

function renderHeader() {
  const status = state.status;
  const pill = document.getElementById("sync-pill");
  const label = document.getElementById("sync-label");
  if (!status) return;
  const sys = status.system || {};
  document.getElementById("title").textContent = sys.title || "ntp-gui";
  document.getElementById("hostname").textContent = sys.hostname || "";
  renderMoreHost();
  // Uhrzeit des Servers, nicht die des Browsers (sys.timezone ist nur die Abkürzung, z. B. „CEST“).
  const zone = serverZone(sys) ? sys.timezone || "" : "UTC";
  document.getElementById("clock").textContent = `${fmtServerDateTime(sys, language() === "en" ? "en-GB" : "de-DE")} ${zone}`;
  // Dieselbe Bewertung wie das Statusband der Übersicht – Kopfzeile und Übersicht
  // dürfen sich nie widersprechen. Schmal: nur Punkt + Kurzform desselben Urteils; Stratum und
  // Hinweiszahl stehen in title bzw. aria-label.
  const v = overview.verdict(status, status.insights || []);
  pill.dataset.state = v.tone;
  label.replaceChildren(el("span", { class: "pill-long", text: v.pill }), el("span", { class: "pill-short", text: v.pillShort }));
  pill.title = v.pillTitle;
  pill.setAttribute("aria-label", v.ariaLabel);
  const serious = (status.insights || []).filter((i) => i.level === "warn" || i.level === "crit");
  // Übersicht zählt alle Probleme, „Uhr & Hardware“ nur die aus dem Hardware-Check.
  setBadge("overview", serious.length);
  setBadge("uhr", serious.filter((i) => i.action === "hardware").length);
  renderUpdateBanner(status.update);
  // Abmelden nur, wenn diese Sitzung mit Benutzer/Passwort angemeldet ist.
  const logoutButton = document.getElementById("logout-button");
  if (logoutButton) logoutButton.hidden = !status.ui?.auth?.login;
  document.getElementById("footer-note").textContent =
    t("app.footer", { version: sys.version || "", time: fmtTime(sys.time, true, serverZone(sys) ? sys : 0),
      seconds: sys.refresh_seconds });
  return { tone: v.tone, count: serious.length };
}

// --- Update-Hinweis (opt-in) ---------------------------------------------------
// Nur ein Link nach github.com/mgc20/ntp-gui – der Server baut ihn aus der geprüften Versionsnummer.
const RELEASE_LINK = /^https:\/\/github\.com\/mgc20\/ntp-gui\/releases(\/tag\/v[0-9A-Za-z.-]+)?$/;
// 1.15: Abschnitte „Von … auf …“ der README – der Server baut sie aus geprüften Versionsnummern.
const README_LINK = /^https:\/\/github\.com\/mgc20\/ntp-gui#[a-z0-9-]+$/;

function skippedText(skipped) {
  const count = Number(skipped?.count) || 0;
  if (!count) return "";
  return t(skipped.more ? "update_note.skipped_more" : "update_note.skipped", { count });
}

function renderUpdateBanner(update) {
  const banner = document.getElementById("update-banner");
  if (!banner) return;
  const latest = update?.latest;
  const dismissed = storageGet("ntp-gui-update-dismissed", "");
  if (!update?.available || !latest?.version || dismissed === latest.version) {
    banner.hidden = true;
    banner.replaceChildren();
    return;
  }
  const skipped = update.skipped && typeof update.skipped === "object" ? update.skipped : null;
  const key = `${latest.version}:${update.attention}:${skipped?.count || 0}:${skipped?.more ? 1 : 0}`;
  if (banner.dataset.version === key && !banner.hidden) return; // offenes ⓘ nicht wegreißen
  banner.dataset.version = key;
  banner.dataset.state = update.attention ? "warn" : "info";
  const link = RELEASE_LINK.test(latest.url || "") ? latest.url : null;
  const readme = (Array.isArray(skipped?.links) ? skipped.links : []).map((l) => l?.url).find((u) => README_LINK.test(u || ""));
  const jump = skippedText(skipped);
  banner.replaceChildren(
    el("span", { class: "update-text" },
      el("strong", { text: `Neue Version ${latest.version} verfügbar` }),
      latest.title ? el("span", { class: "update-title", text: ` – ${latest.title}` }) : null),
    jump ? el("span", { class: "update-skipped" }, jump,
      readme ? el("a", { href: readme, target: "_blank", rel: "noopener noreferrer", text: ` · ${t("update_note.readme_link")}` }) : null)
      : null,
    update.attention ? el("span", { class: "update-attention" }, badge("Achtung beim Update", "warn"),
      infoButton("update_attention", "Achtung beim Update")) : null,
    link ? el("a", { href: link, target: "_blank", rel: "noopener noreferrer", text: "Release-Notizen →" }) : null,
    infoButton("update_banner", "Neue Version verfügbar"),
    el("button", { type: "button", class: "icon-button update-close", "aria-label": `Version ${latest.version} ausblenden`,
      text: "✕", onclick: () => { storageSet("ntp-gui-update-dismissed", latest.version); renderUpdateBanner(update); } }));
  banner.hidden = false;
}

// Zähler an einem Navigationseintrag – oben, in der unteren Leiste, im „Mehr“-Menü und am Reiter
// „Hardware“. „Mehr“ zählt zusammen, was sich darunter verbirgt.
const badges = {};

function setBadge(navId, count) {
  badges[navId] = count || 0;
  paintBadges();
}

function paintBadges() {
  const counts = { ...badges, more: MORE.reduce((sum, id) => sum + (badges[id] || 0), 0), "tab-hardware": badges.uhr || 0 };
  for (const node of document.querySelectorAll("[data-badge]")) {
    const count = counts[node.dataset.badge] || 0;
    node.textContent = count ? String(count) : "";
    node.hidden = !count;
  }
}

// --- Aktualisierung ------------------------------------------------------------
async function refresh() {
  clearTimeout(state.timer);
  const page = currentPage();
  const hidden = document.hidden;
  try {
    const [status, history] = await Promise.all([
      apiGet("/api/status"),
      page.history && !hidden ? apiGet(`/api/history?range=${state.range}&points=600`) : Promise.resolve(null),
    ]);
    state.status = status;
    openSetupOnce(status);
    if (history) state.history = history.samples || [];
    state.failed = 0;
    state.lastOk = (isNum(status?.system?.time) ? status.system.time : Date.now() / 1000) * 1000;
    state.clock = serverClock(status?.system?.time) || state.clock;
    noteServerZone(status?.system);
    noteServerClock(state.clock);   // Fehlerzeitpunkte der Meldungen in Serverzeit („Log dieser Minute“)
    document.body.classList.remove("is-stale");
    showStale(false);
    const header = renderHeader();
    tabState.ok(header.tone, header.count);
    if (hidden) { scheduleHidden(); return; } // Seite erst beim Zurückkehren neu zeichnen (visibilitychange)
    // Offene Erklärung nicht wegreißen: dann nur die Kopfzeile aktualisieren. Seiten mit live = false nur dann
    // neu aufbauen, wenn #main selbst bloß den Platzhalter zeigt – nicht wegen eines leeren Hinweises in einer
    // Karte (sonst klappte z. B. die Diagnose alle paar Sekunden alles zu und verlöre den Fokus).
    if (page.module.live !== false && !isPopoverOpen()) render({ background: true });
    else if (!main.childElementCount || main.querySelector(":scope > .empty-note:only-child")) render({ background: true });
    else window.dispatchEvent(new CustomEvent(STATUS_EVENT, { detail: status }));
  } catch (error) {
    state.failed += 1;
    document.body.classList.add("is-stale");
    document.getElementById("sync-pill").dataset.state = "crit";
    document.getElementById("sync-label").textContent = t("app.no_connection");
    document.getElementById("sync-pill").setAttribute("aria-label", t("app.no_connection"));
    showStale(true);
    tabState.fail();
  }
  // Verborgener Tab: nicht weiter abfragen – visibilitychange holt beim Zurückkehren sofort neu. Mit dem
  // Zustand im Tab langsam weiter (nur der Status).
  if (document.hidden) { scheduleHidden(); return; }
  const every = Math.max(1, state.status?.system?.refresh_seconds || 5) * 1000;
  clearTimeout(state.timer); // zwei überlappende Abfragen (online + Timer) dürfen keine zweite Kette starten
  state.timer = setTimeout(refresh, state.failed ? Math.min(30000, every * (state.failed + 1)) : every);
}

function scheduleHidden() {
  clearTimeout(state.timer);
  if (tabStateOn()) state.timer = setTimeout(refresh, HIDDEN_REFRESH_MS);
  else tabState.forget(); // ohne Abfrage im Hintergrund veraltet der Zustand – nicht später wieder anzeigen
}

// 1.6 (T3): Erststart (frische Installation, Einrichtung nicht abgeschlossen) – der Willkommens-Assistent
// erscheint von selbst, aber nur beim Öffnen der Startseite und nur einmal je Browser (localStorage): Wer
// „Später“ wählt und zur Übersicht geht, findet dort die Checkliste und landet nicht immer wieder im Assistenten.
// Ohne Schreibrecht (WEB_READONLY) meldet der Server auto_open = false.
let setupChecked = false;
function openSetupOnce(status) {
  if (setupChecked) return false;
  setupChecked = true;
  const hash = window.location.hash;
  if (!status?.ui?.setup?.auto_open || (hash && hash !== "#/" && hash !== "#")) return false;
  if (storageGet("ntp-gui-setup-opened", false)) return false;
  storageSet("ntp-gui-setup-opened", true);
  window.location.replace(route("setup")); // hashchange zeichnet den Assistenten
  return true;
}

// Verbindungsverlust sichtbar machen: Inhalt bleibt stehen, darüber steht, seit wann er veraltet ist.
function showStale(stale) {
  const banner = document.getElementById("stale-banner");
  if (!banner) return;
  if (!stale) { banner.hidden = true; banner.textContent = ""; return; }
  const sys = state.status?.system;
  banner.textContent = staleText(state.lastOk, serverZone(sys) ? sys : 0);
  banner.hidden = false;
}

// Netz wieder da oder Tab wieder sichtbar: sofort abfragen statt bis zu 30 s Backoff abzuwarten.
window.addEventListener("online", () => { state.failed = 0; refresh(); });
document.addEventListener("visibilitychange", () => {
  if (document.hidden) scheduleHidden();
  else refresh();
});

// --- Neustart der Zeitdienste verfolgen ------------------------------------------
function watchReload() {
  const banner = document.getElementById("reload-banner");
  // Serverzeit, nicht die Uhr des Browsers: reload.json trägt den Zeitstempel des Servers.
  const started = serverNow(state.clock) - 2;
  let tries = 0;
  banner.hidden = false;
  banner.dataset.state = "running";
  banner.textContent = "Zeitdienste starten neu …";
  const poll = async () => {
    tries += 1;
    try {
      const status = await apiGet("/api/reload");
      if (reloadSettled(status, started)) {
        banner.dataset.state = status.state === "done" ? "done" : "error";
        banner.textContent = status.message || (status.state === "done" ? "Neue Einstellungen aktiv" : "Fehler beim Neustart");
        if (status.state === "error") toast(status.message, "crit");
        state.cache.clear();
        setTimeout(() => { banner.hidden = true; }, status.state === "done" ? 4000 : 12000);
        refresh();
        return;
      }
    } catch (error) { /* Server startet evtl. gerade */ }
    if (tries < 60) setTimeout(poll, 1000);
    else { banner.dataset.state = "error"; banner.textContent = "Der Neustart dauert ungewöhnlich lange. Sieh ins Container-Log."; }
  };
  setTimeout(poll, 800);
}

// --- Navigation ----------------------------------------------------------------------
// Ab 1000 px (app.css) die Seitenleiste mit allen Einträgen, schmaler stattdessen die untere Leiste mit vier
// Einträgen und „Mehr“. Gruppen („Uhr & Hardware“, „Diagnose“) zeigen über dem Inhalt Reiter.
const MORE = NAV.filter((n) => !n.bottom).map((n) => n.id);
const bottombar = document.getElementById("bottombar");
const tabsNav = document.getElementById("tabs");
let moreButton = null;
let moreMenu = null;

// Die nächste Sprache in der Reihe – dorthin schaltet der Knopf.
function otherLanguage() {
  return LANGUAGES[(LANGUAGES.findIndex((l) => l.code === language()) + 1) % LANGUAGES.length];
}

function navLink(entry, label, extra = {}) {
  return el("a", { href: entry.href, dataset: { nav: entry.id }, ...extra }, icon(entry.id),
    el("span", { class: "nav-label", text: label }),
    el("span", { class: "nav-badge", hidden: true, dataset: { badge: entry.id } }));
}

function buildNav() {
  const links = (list) => list.map((entry) => navLink(entry, t(entry.titleKey)));
  nav.replaceChildren(...links(NAV.filter((n) => !n.manage)),
    el("div", { class: "nav-section", role: "group", "aria-labelledby": "nav-manage" },
      el("div", { class: "nav-head", id: "nav-manage", text: t("nav.manage") }), links(NAV.filter((n) => n.manage))));
  buildBottomBar();
  paintBadges();
}

function buildBottomBar() {
  if (!bottombar) return;
  closeMore(false);
  moreButton = el("button", { type: "button", class: "bottom-more", "aria-expanded": "false", "aria-controls": "more-menu",
    onclick: () => (moreMenu.hidden ? openMore() : closeMore(true)) },
  icon("more"), el("span", { class: "nav-label", text: t("app.more") }),
  el("span", { class: "nav-badge", hidden: true, dataset: { badge: "more" } }));
  moreMenu = el("div", { id: "more-menu", class: "more-menu", hidden: true },
    el("p", { class: "more-host", id: "more-host" }),
    el("ul", { "aria-label": t("app.more_label") }, NAV.filter((n) => MORE.includes(n.id)).map((entry) =>
      el("li", {}, navLink(entry, t(entry.titleKey), { onclick: chooseMore })))),
    // Handy: stehen dort nicht in der Kopfzeile (app.css).
    el("div", { class: "more-extra" },
      el("a", { href: "/clock", class: "button", text: t("app.clock_link_text") }),
      el("button", { type: "button", class: "button", text: otherLanguage().label, lang: otherLanguage().code,
        onclick: () => { chooseMore(); setLanguage(otherLanguage().code); } })));
  bottombar.replaceChildren(
    ...NAV.filter((n) => n.bottom).map((entry) => navLink(entry, t(entry.titleKey))),
    moreButton, moreMenu);
  renderMoreHost();
  markActive(currentPage());
}

// Rechnername im „Mehr“-Menü (schmal gibt es keine Seitenleiste, in der er sonst steht).
function renderMoreHost() {
  const node = document.getElementById("more-host");
  if (!node) return;
  const sys = state.status?.system || {};
  const parts = [sys.title, sys.hostname].filter(Boolean);
  node.textContent = parts.length ? parts.join(" · ") : "";
  node.hidden = !parts.length;
}

function openMore() {
  if (!moreMenu) return;
  moreMenu.hidden = false;
  moreButton.setAttribute("aria-expanded", "true");
  moreMenu.querySelector("a")?.focus();
}

// focusButton: Fokus zurück auf „Mehr“ (Esc, zweiter Klick) – nicht, wenn ein Eintrag gewählt wurde.
function closeMore(focusButton) {
  if (!moreMenu || moreMenu.hidden) return;
  moreMenu.hidden = true;
  moreButton.setAttribute("aria-expanded", "false");
  if (focusButton) moreButton.focus();
}

// Eintrag im Menü gewählt: Menü zu, Fokus auf den Inhalt (nicht auf <body>) – auch wenn der Eintrag
// zur schon aktiven Seite führt und kein hashchange folgt.
function chooseMore() {
  closeMore(false);
  main.focus({ preventScroll: true });
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && moreMenu && !moreMenu.hidden) {
    event.preventDefault();
    closeMore(true);
  }
});
// Klick daneben schließt; der Fokus kehrt auf „Mehr“ zurück, wenn er im Menü stand.
document.addEventListener("pointerdown", (event) => {
  if (!moreMenu || moreMenu.hidden || moreMenu.contains(event.target) || moreButton.contains(event.target)) return;
  closeMore(moreMenu.contains(document.activeElement));
});
// Fokus verlässt das Menü (Tab hinaus): zuklappen, damit es nicht offen über dem Inhalt stehen bleibt.
// relatedTarget ist null, wenn der Fokus das Dokument verlässt (Tab hinter den letzten Eintrag) – das
// zählt ebenfalls als Verlassen – nicht aber während eines Klicks oder Tippens: Safari fokussiert Knöpfe
// beim Klick nicht (relatedTarget null), sonst ginge das Menü beim zweiten Klick auf „Mehr“ zu und gleich
// wieder auf. Klicks daneben behandelt der pointerdown-Handler.
let pointerDown = false;
document.addEventListener("pointerdown", () => { pointerDown = true; }, true);
for (const type of ["pointerup", "pointercancel"]) document.addEventListener(type, () => { pointerDown = false; }, true);
bottombar?.addEventListener("focusout", (event) => {
  if (!moreMenu || moreMenu.hidden) return;
  if (event.relatedTarget ? !bottombar.contains(event.relatedTarget) : !pointerDown) closeMore(false);
});

function markActive(page) {
  for (const link of document.querySelectorAll("#nav a[data-nav], #bottombar a[data-nav]")) {
    const active = link.dataset.nav === page.nav;
    link.classList.toggle("is-active", active);
    if (active) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
  }
  moreButton?.classList.toggle("is-active", MORE.includes(page.nav));
}

// Überschrift der Seite: Name des Navigationseintrags; Seiten ohne eigenen Reiter (Einrichtung) mit eigenem Namen.
function renderTitle(page) {
  const group = navOf(page);
  const text = page.tab && group ? t(group.titleKey) : pageTitle(page);
  const node = document.getElementById("page-title");
  if (node && node.textContent !== text) node.textContent = text;
}

// Reiterleiste einer Gruppe: echte Links (Mittelklick, Lesezeichen), aria-current am aktiven Reiter,
// Pfeiltasten wechseln den Fokus zwischen den Reitern. Nur neu bauen, wenn sich Gruppe oder Sprache
// ändern – sonst verlöre ein fokussierter Reiter den Fokus (bei jeder Aktualisierung und beim Wechsel
// per Enter innerhalb der Gruppe). Innerhalb der Gruppe nur den aktiven Reiter umschalten.
function renderTabs(page) {
  if (!tabsNav) return;
  const tabs = page.tab ? tabsOf(page.nav) : [];
  const key = tabs.length ? `${language()}|${page.nav}` : "";
  if (tabsNav.dataset.key === key) {
    for (const link of tabsNav.querySelectorAll("a.tab")) {
      const active = link.getAttribute("href") === route(page.id);
      link.classList.toggle("is-active", active);
      if (active) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
    }
    return;
  }
  tabsNav.dataset.key = key;
  if (!tabs.length) { tabsNav.hidden = true; tabsNav.replaceChildren(); return; }
  const group = navOf(page);
  tabsNav.setAttribute("aria-label", t(group.titleKey));
  tabsNav.replaceChildren(
    el("div", { class: "tabs-row" }, tabs.map((tab) => el("a", {
      href: route(tab.id), class: `tab${tab.id === page.id ? " is-active" : ""}`,
      "aria-current": tab.id === page.id ? "page" : null },
    el("span", { text: t(tab.titleKey) }),
    tab.id === "hardware" ? el("span", { class: "nav-badge", hidden: true, dataset: { badge: "tab-hardware" } }) : null))));
  tabsNav.hidden = false;
  paintBadges();
}

tabsNav?.addEventListener("keydown", (event) => {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key) || event.altKey || event.ctrlKey || event.metaKey) return;
  const links = [...tabsNav.querySelectorAll("a.tab")];
  const index = links.indexOf(document.activeElement);
  if (index < 0) return;
  event.preventDefault();
  const next = event.key === "Home" ? 0 : event.key === "End" ? links.length - 1
    : (index + (event.key === "ArrowRight" ? 1 : -1) + links.length) % links.length;
  links[next].focus();
});

// Karten, die eine Seite nachträglich füllt (ohne render), bekommen dieselbe ⓘ-Regel.
let infoFrame = 0;
new MutationObserver((list) => {
  if (infoFrame || !list.some((m) => m.addedNodes.length)) return;
  infoFrame = requestAnimationFrame(() => { infoFrame = 0; gatherInfos(main); });
}).observe(main, { childList: true, subtree: true });

function initTheme() {
  let theme = storageGet("ntp-gui-theme", null);
  if (!theme) theme = window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
  document.getElementById("theme-toggle").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    storageSet("ntp-gui-theme", next);
    render();
  });
}

let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (currentPage().module.live !== false) render({ background: true }); }, 200);
});
// Ungespeicherte Änderungen (Einstellungen): Seite mit leaveMessage(uiState) fragt vor dem Verlassen nach –
// beim Wechsel auf eine andere Seite (Hash) und beim Schließen/Neuladen (beforeunload). „Abbrechen“ springt
// im Verlauf auf den gezeigten Eintrag zurück, ohne neu zu zeichnen; „OK“ verwirft die Änderungen (leave).
// Dafür trägt jeder gezeigte Eintrag eine laufende Nummer (navIndex). Die Entscheidung trifft
// routes.js: hashChange (ohne DOM getestet), hier bleibt nur das Zeichnen.
let navIndex = 0;
// Seitenwechsel: Dialoge der alten Seite (Vorschau der Einstellungen, „So sah es um … aus“) gehören nicht
// über die neue – sie hängen an <body> und überlebten sonst das Neuzeichnen.
function closeDialogs() {
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
}
function leaveAllowed() {
  const shown = state.shown;
  const next = currentPage();
  if (!shown || shown.id === next.id) return true;
  const message = shown.module?.leaveMessage?.(state.uiState);
  if (!message) return true;
  if (!window.confirm(message)) return false;
  shown.module.leave?.(state.uiState);
  return true;
}
window.addEventListener("beforeunload", (event) => {
  if (!state.shown?.module?.leaveMessage?.(state.uiState)) return;
  event.preventDefault();
  event.returnValue = "";
});
window.addEventListener("hashchange", () => {
  const step = hashChange(history, navIndex, { leaveAllowed, redirect: redirectLegacy });
  navIndex = step.shown;
  if (!step.show) return;
  if (state.shown && state.shown.id !== currentPage().id) {
    closeDialogs();
    state.shown.module?.left?.(state.uiState);
    expire("settings");   // in einem anderen Fenster geändert? Die nächste Seite fragt neu
  }
  closeMore(false);
  state.uiState.scrolled = false;
  state.uiState.visit = (state.uiState.visit || 0) + 1;   // Seiten erkennen daran ein neues Betreten
  resetChartState();
  window.scrollTo(0, 0);
  const page = currentPage();
  if (page.history) refresh(); else render();
});

// Sprache: je Browser (localStorage), Standard = Deutsch – Englisch (Beta) nur auf ausdrücklichen Wunsch.
// Der Knopf schaltet reihum.
function initLanguage() {
  const button = document.getElementById("lang-toggle");
  const code = document.getElementById("lang-code");
  const show = () => { if (code) code.textContent = language().toUpperCase(); };
  show();
  button?.addEventListener("click", () => {
    setLanguage(otherLanguage().code);
  });
  onLanguageChange(() => {
    show();
    buildNav();
    renderHeader();
    render();
  });
}

// --- Tastenkürzel ------------------------------------------------------------------------
let shortcutDialog = null;

// Globale Suche (globalsearch.js): Einstellungen und Geräte erst beim Öffnen holen, jede Quelle für sich – fehlt
// eine, bleibt der Rest durchsuchbar.
let searchDialog = null;
let searchLang = null;

function openSearch() {
  if (!searchDialog || searchLang !== language()) {
    searchDialog?.dialog.remove();
    searchLang = language();
    searchDialog = createSearch({ load: loadSearch, choose: chooseHit });
  }
  closeMore(false);
  searchDialog.open();
}

async function loadSearch() {
  const [settingsData, known] = await Promise.all(["/api/settings", "/api/clients/devices"]
    .map((url) => apiGet(url).catch(() => null)));
  return { fields: (settingsData?.fields || []).filter((f) => f.type !== "clockprofiles" && f.type !== "netgps"),
    devices: { clients: state.status?.clients || [], devices: known?.devices || [] } };
}

function chooseHit(item) {
  if (!item.href.startsWith("#")) { window.location.href = item.href; return; }
  if (item.setting) settings.showEntry(state.uiState, item.setting);
  state.uiState.helpQuery = "";
  if (window.location.hash === item.href) {   // schon dort: wie ein neues Betreten, der Sprung geht noch einmal
    state.uiState.scrolled = false;
    state.uiState.visit = (state.uiState.visit || 0) + 1;
    render();
  } else window.location.hash = item.href;
  if (!item.setting) main.focus({ preventScroll: true });
}

for (const button of document.querySelectorAll("[data-search]")) {
  button.prepend(icon("search", 18));
  button.addEventListener("click", openSearch);
}
document.querySelector(".brand")?.prepend(icon("brand", 26));

function showShortcuts() {
  if (!shortcutDialog || shortcutDialog.dataset.lang !== language()) {
    shortcutDialog?.remove();
    shortcutDialog = el("dialog", { class: "shortcuts-dialog", "aria-labelledby": "shortcuts-title", dataset: { lang: language() } },
      el("div", { class: "shortcuts-head" },
        el("h2", { id: "shortcuts-title", text: t("app.shortcuts.title") }),
        el("button", { type: "button", class: "icon-button", "aria-label": t("app.shortcuts.close"), text: "✕",
          onclick: () => shortcutDialog.close() })),
      el("dl", { class: "shortcuts-list" }, shortcutList().map(([keys, label]) => el("div", { class: "shortcut" },
        el("dt", {}, keys.map((k, i) => [i ? el("span", { class: "muted", text: ` ${t("app.shortcuts.then")} ` }) : null,
          el("kbd", { text: k })])),
        el("dd", { text: t(label) })))),
      el("p", { class: "muted shortcuts-note", text: t("app.shortcuts.note") }));
    // Klick auf den abgedunkelten Rand schließt.
    shortcutDialog.addEventListener("click", (event) => { if (event.target === shortcutDialog) shortcutDialog.close(); });
    document.body.append(shortcutDialog);
  }
  if (!shortcutDialog.open) shortcutDialog.showModal();
}

const onShortcut = createShortcuts({
  go: (navId) => {
    const entry = NAV.find((n) => n.id === navId);
    if (entry) window.location.hash = entry.href.slice(1);
  },
  // „/“: globale Suche über Seiten, Geräte, Einstellungen und Hilfe.
  search: () => { openSearch(); return true; },
  help: showShortcuts,
});
// Kürzel ruhen auch bei jedem anderen offenen modalen Dialog (Vorschau, „So sah es um … aus“): Die Seite darunter bleibt.
document.addEventListener("keydown", (event) => {
  if (shortcutDialog?.open || document.querySelector("dialog[open]") || isPopoverOpen() || (moreMenu && !moreMenu.hidden)) return;
  onShortcut(event);
});
document.getElementById("shortcuts-button")?.addEventListener("click", showShortcuts);
document.getElementById("logout-button")?.addEventListener("click", () => logout());

// „Zum Inhalt springen“: Fokus auf den Inhalt, ohne den Hash (die Route) zu ändern.
document.querySelector(".skip-link")?.addEventListener("click", (event) => {
  event.preventDefault();
  main.focus();
});

await initI18n();
redirectLegacy();
navIndex = stampEntry(history, navIndex);
buildNav();
initTheme();
initLanguage();
render();
document.documentElement.dataset.started = "";   // boot.js
refresh();
