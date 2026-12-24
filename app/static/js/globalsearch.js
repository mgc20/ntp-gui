// Globale Suche („/“): Seiten, Geräte, Einstellungen und Hilfe in einem Feld.
//
//   pageEntries() / deviceEntries() / settingEntries() / helpEntries()   Einträge je Bereich (ohne DOM, in Node getestet)
//   findAll(groups, text, open)   Treffer je Bereich, beste zuerst, höchstens PER_GROUP; Bereiche in open ganz. Geräte vor
//                                 Seiten, wenn nur ihr Name so beginnt
//   createSearch(options)   Dialog; open() öffnet ihn. Gerätenamen und Adressen erscheinen nur als Text.
//
// Einstellungen und Geräte holt der Dialog erst beim Öffnen. Gelingt das nicht, sucht er im Rest weiter.
import { el } from "./util.js";
import { t } from "./i18n.js";
import { icon } from "./icons.js";
import { PAGES, NAV, route, navOf } from "./routes.js";
import { HELP } from "./help.js";
import { TOPICS, helpHref, topicHref } from "./helpnav.js";
import { normalize, search as searchSettings, searchIndex, wordRank, TABS } from "./pages/settings.js";

export const PER_GROUP = 6;

// Weitere Wörter je Seite: frühere Namen, Abkürzungen, englische Begriffe.
const PAGE_WORDS = {
  overview: "start dashboard status overview zustand", sources: "zeitquellen server ntp nts pool sources stratum",
  gps: "satelliten antenne empfang pps gnss", clients: "clients geräte uhren netz devices abweichung",
  clockquality: "qualität allan drift frequenz stabilität", hardware: "pi temperatur cpu raspberry sensor strom",
  ptp: "ptp grandmaster hardware zeitstempel", displays: "vollbild uhr wandmonitor studiouhr anzeige clock",
  diagnose: "log protokoll ereignisse diagnosepaket fehler", notify: "benachrichtigungen ntfy mail mqtt lebenszeichen alarm",
  instances: "instanzen verbund peers eigene server", report: "bericht woche monat kalender csv export druck",
  settings: "konfiguration optionen passwort sicherung", setup: "assistent einrichten erste schritte",
  help: "erklärung glossar api",
};
// Bereiche einer Seite mit eigener Adresse.
const PLACES = [
  { titleKey: "app.search.place_configurator", href: "#/clients/einrichten", nav: "clients", words: "konfigurator chrony windows router dhcp" },
  { titleKey: "app.search.place_troubleshoot", href: "#/clients/probleme", nav: "clients", words: "fehlersuche keine zeit problem firewall" },
  { titleKey: "app.search.place_output", href: "#/clients/probleme?s=ausgabe", nav: "clients", words: "w32tm timedatectl chronyc ntpq befehl" },
  { titleKey: "app.search.place_enforce", href: "#/clients/einrichten/umleiten", nav: "clients", words: "dns nat umschreibung firewall erzwingen fernseher kamera" },
  { titleKey: "app.search.place_owndevices", href: "#/clients?s=eigene-geraete", nav: "clients", words: "nas router prüfen überwachen" },
  { titleKey: "app.search.place_clock", href: "/clock", nav: "uhr", words: "studiouhr wandmonitor tablet clock" },
];

// words: Suchwörter (zählen fast wie der Name), body: weiterer Text.
const entry = (title, where, href, name, words = "", body = "") => ({ title, where, href, icon: name,
  name: normalize(title), keys: normalize(words), text: normalize(`${title} ${where} ${words} ${body}`) });

export function pageEntries() {
  const pages = PAGES.filter((page) => !page.dev).map((page) => {
    const nav = navOf(page);
    const parent = nav && nav.titleKey !== page.titleKey ? t(nav.titleKey) : "";
    return entry(t(page.titleKey), parent, route(page.id), nav?.id || page.id, PAGE_WORDS[page.id]);
  });
  return pages.concat(PLACES.map((place) => entry(t(place.titleKey), t(NAV.find((n) => n.id === place.nav).titleKey),
    place.href, place.nav, place.words)));
}

/** Geräte aus Status, passiver Messung (names) und „Eigene Geräte“ – je Adresse ein Eintrag, benannte zuerst. */
export function deviceEntries({ clients = [], monitor = null, own = [] } = {}) {
  const names = new Map();
  const add = (address, name) => {
    if (typeof address !== "string" || !address) return;
    if (!names.get(address)) names.set(address, typeof name === "string" ? name : "");
  };
  for (const [address, name] of Object.entries(monitor?.names || {})) add(address, name);
  for (const item of clients) add(item?.address, item?.name);
  for (const address of Object.keys(monitor?.clients || {})) add(address, "");
  const out = [...names].map(([address, name]) => entry(name || address, name ? address : "", route("clients", encodeURIComponent(address)), "clients"));
  for (const item of own) {
    if (!item?.name || names.has(item.address)) continue;
    out.push(entry(String(item.name), String(item.address || ""), "#/clients?s=eigene-geraete", "clients"));
  }
  return out.sort((a, b) => Number(!a.where) - Number(!b.where));
}

export function settingEntries(fields) {
  return searchIndex(fields, HELP).map((item) => ({ ...item, title: item.label, icon: "settings", setting: item,
    where: t(TABS.find((tab) => tab.id === item.tab)?.titleKey || TABS[0].titleKey),
    href: route("settings", "", `s=${item.tab}`) }));
}

export function helpEntries() {
  const seen = new Set();
  return TOPICS.flatMap((topic) => [
    { ...entry(topic.title, t("nav.help"), topicHref(topic.id), "help") },
    ...topic.keys.filter((key) => HELP[key] && !seen.has(key) && seen.add(key))
      .map((key) => entry(HELP[key].title, topic.title, helpHref(key), "help", "", HELP[key].text)),
  ]);
}

/** groups: [{ id, entries }] → [{ id, hits, total }] ohne leere Bereiche. open: Kennungen ungekürzter Bereiche. */
export function findAll(groups, text, open = new Set()) {
  const words = normalize(text).split(" ").filter(Boolean);
  if (!words.length) return [];
  const best = {};
  const out = groups.map(({ id, entries }) => {
    const ranked = id === "settings" ? null : entries.map((item, order) => ({ item, order })).filter(({ item }) => words.every((word) => item.text.includes(word)))
        .map((hit) => ({ ...hit, rank: wordRank(hit.item, words) }))
        .sort((a, b) => a.rank - b.rank || a.order - b.order);
    const found = ranked ? ranked.map((hit) => hit.item) : searchSettings(entries, text);
    if (ranked?.length) best[id] = ranked[0].rank;
    return { id, hits: open.has(id) ? found : found.slice(0, PER_GROUP), total: found.length };
  }).filter((group) => group.total);
  // Beginnt ein Wort im Gerätenamen so, während eine Seite nur über ein Stichwort passt, stehen die Geräte vorn: Enter
  // öffnet den ersten Treffer.
  const devices = out.findIndex((group) => group.id === "devices");
  if (devices > 0 && best.devices <= 0 && best.devices < (best.pages ?? Infinity)) out.unshift(...out.splice(devices, 1));
  return out;
}

/**
 * Suchdialog. options: load() → Promise({ fields, devices }) holt Einstellungen und Geräte,
 * choose(item) öffnet einen Treffer. Bedienung: Pfeiltasten wählen, Enter öffnet, Esc schließt.
 */
export function createSearch({ load, choose }) {
  const list = el("div", { class: "gsearch-list", id: "gsearch-list", role: "listbox", "aria-label": t("app.search.results") });
  const status = el("p", { class: "gsearch-status muted", role: "status" });
  const input = el("input", { type: "search", class: "gsearch-input", id: "gsearch-input", autocomplete: "off", spellcheck: "false",
    role: "combobox", "aria-expanded": "false", "aria-controls": "gsearch-list", "aria-autocomplete": "list",
    "aria-label": t("app.search.label"), placeholder: t("app.search.placeholder") });
  const close = el("button", { type: "button", class: "icon-button", "aria-label": t("app.shortcuts.close"), text: "✕",
    onclick: () => dialog.close() });
  const dialog = el("dialog", { class: "gsearch", "aria-label": t("app.search.label") },
    el("div", { class: "gsearch-head" }, icon("search", 20), input, close), list, status);
  let groups = [];
  let shown = [];
  let active = -1;
  let opened = 0;
  let full = new Set();   // Bereiche, die alle Treffer zeigen

  const mark = (index, scroll = true) => {
    active = shown.length ? (index + shown.length) % shown.length : -1;
    shown.forEach(({ node }, i) => node.setAttribute("aria-selected", i === active ? "true" : "false"));
    const node = shown[active]?.node;
    if (node) { input.setAttribute("aria-activedescendant", node.id); if (scroll) node.scrollIntoView({ block: "nearest" }); }
    else input.removeAttribute("aria-activedescendant");
  };
  const pick = (item) => {
    if (!item.more) { dialog.close(); choose(item); return; }
    const at = shown.findIndex((entry) => entry.item === item);
    full.add(item.more);
    draw();
    mark(at);   // weiter beim ersten neu gezeigten Treffer
    input.focus({ preventScroll: true });
  };
  const row = (item) => {
    const node = el("div", { class: `gsearch-hit${item.more ? " gsearch-more" : ""}`, role: "option", id: `gsearch-${shown.length}`, "aria-selected": "false",
      onclick: () => pick(item) }, icon(item.icon, 18),
    el("span", { class: "gsearch-title", text: item.title }), item.where ? el("span", { class: "gsearch-where", text: item.where }) : null);
    shown.push({ item, node });
    return node;
  };
  const draw = () => {
    shown = [];
    const text = input.value.trim();
    // Ohne Eingabe: die Seiten der Navigation zum schnellen Springen.
    const found = text ? findAll(groups, text, full)
      : [{ id: "pages", hits: NAV.map((n) => entry(t(n.titleKey), "", n.href, n.id)), total: 0 }];
    list.replaceChildren(...found.map(({ id, hits, total }) => el("div", { class: "gsearch-group", role: "group", "aria-label": t(`app.search.group.${id}`) },
      el("div", { class: "gsearch-group-title", "aria-hidden": "true", text: t(`app.search.group.${id}`) }), hits.map(row),
      total > hits.length ? row({ more: id, icon: "many", title: t("app.search.more", { count: total - hits.length }) }) : null)));
    const count = found.reduce((sum, group) => sum + group.total, 0);
    status.textContent = !text ? t("app.search.hint") : count ? t("app.search.hits", { count }) : t("app.search.none", { query: text });
    input.setAttribute("aria-expanded", shown.length ? "true" : "false");
    mark(shown.length ? 0 : -1, false);
    list.scrollTop = 0;
  };
  input.addEventListener("input", () => { full = new Set(); draw(); });
  input.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); mark(active + (event.key === "ArrowDown" ? 1 : -1)); }
    else if (event.key === "Enter" && shown[active]) { event.preventDefault(); pick(shown[active].item); }
    // Suchfelder leeren sich bei Esc sonst nur; hier schließt Esc immer den Dialog.
    else if (event.key === "Escape") { event.preventDefault(); dialog.close(); }
  });
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
  document.body.append(dialog);

  return {
    dialog,
    open() {
      if (dialog.open) return;
      const turn = opened += 1;
      groups = [{ id: "pages", entries: pageEntries() }, { id: "help", entries: helpEntries() }];
      input.value = "";
      full = new Set();
      draw();
      dialog.showModal();
      input.focus();
      Promise.resolve(load()).then(({ fields, devices }) => {
        if (turn !== opened || !dialog.open) return;
        groups = [groups[0], { id: "devices", entries: deviceEntries(devices) },
          { id: "settings", entries: settingEntries(fields) }, groups[groups.length - 1]];
        if (input.value.trim()) draw();
      }).catch(() => {});
    },
  };
}
