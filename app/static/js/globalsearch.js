// Globale Suche („/“): Aufgaben, Seiten, Geräte, Einstellungen und Hilfe in einem Feld.
//
//   taskEntries()   „Was möchtest du tun?“: je Aufgabe ein Sprung zum Formular oder Feld; Füllwörter dürfen fehlen
//   pageEntries() / deviceEntries() / settingEntries() / helpEntries()   Einträge je Bereich (ohne DOM, in Node getestet)
//   findAll(groups, text, open)   Treffer je Bereich, beste zuerst, höchstens PER_GROUP; Bereiche in open ganz. Geräte vor
//                                 Seiten und Aufgaben, wenn nur ihr Name so beginnt
//   createSearch(options)   Dialog; open() öffnet ihn. Gerätenamen und Adressen erscheinen nur als Text.
//
// Einstellungen und Geräte holt der Dialog erst beim Öffnen. Gelingt das nicht, sucht er im Rest weiter.
import { el } from "./util.js";
import { t } from "./i18n.js";
import { icon } from "./icons.js";
import { PAGES, NAV, route, navOf } from "./routes.js";
import { HELP } from "./help.js";
import { TOPICS, helpHref, topicHref } from "./helpnav.js";
import { deviceHref } from "./devicemodel.js";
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
  settings: "konfiguration optionen passwort sicherung", setup: "assistent einrichten erste schritte umzugsdatei einspielen",
  help: "erklärung glossar api",
};
// Bereiche einer Seite mit eigener Adresse.
const PLACES = [
  { titleKey: "app.search.place_configurator", href: "#/clients/einrichten", nav: "clients", words: "konfigurator chrony windows router dhcp" },
  { titleKey: "app.search.place_troubleshoot", href: "#/clients/probleme", nav: "clients", words: "fehlersuche keine zeit problem firewall" },
  { titleKey: "app.search.place_output", href: "#/clients/probleme?s=ausgabe", nav: "clients", words: "w32tm timedatectl chronyc ntpq befehl" },
  { titleKey: "app.search.place_enforce", href: "#/clients/einrichten/umleiten", nav: "clients", words: "dns nat umschreibung firewall erzwingen fernseher kamera" },
  { titleKey: "app.search.place_owndevices", href: "#/clients?s=eigene-geraete", nav: "clients", words: "nas router prüfen überwachen" },
  { titleKey: "app.search.place_netgps", href: "#/gps?s=netgps", nav: "gps", words: "raspberry pi zero esp32 fenster entfernt remote gpsd" },
  { titleKey: "app.search.place_clock", href: "/clock", nav: "uhr", words: "studiouhr wandmonitor tablet clock" },
];

// „Was möchtest du tun?“ – Alltagsworte führen zum passenden Formular. key: app.search.task.<key>; start: ohne Eingabe zu sehen.
export const TASKS = [
  { key: "source", start: true, href: route("settings", "", "s=quellen&f=ntp_sources"), icon: "sources",
    words: "quellen zeitquelle zeitquellen server zeitserver ntp pool hinzufügen eintragen anlegen ändern bearbeiten löschen entfernen add remove delete source time" },
  { key: "device", start: true, href: "#/clients/einrichten", icon: "clients",
    words: "geräte client pc windows linux mac computer drucker kamera nas zeitserver eintragen einstellen anleitung set up device" },
  { key: "router", href: "#/clients/einrichten/router", icon: "router",
    words: "fritzbox fritz!box fritz-box fritz box dhcp option 42 opnsense openwrt unifi speedport einrichten verteilen set up" },
  { key: "wrong", href: "#/clients/probleme?s=fehlersuche", icon: "clients",
    words: "uhr uhrzeit zeit stimmt nicht falsche vor nach pc handy abweichung prüfen device wrong time clock" },
  { key: "no_time", start: true, href: "#/clients/probleme?s=fehlersuche", icon: "clients",
    words: "uhr hat synchronisiert nicht geht antwort erreicht server firewall port 123 fehlersuche device has no time" },
  { key: "phone", start: true, href: route("notify", "", "neu=ntfy"), icon: "notify",
    words: "meldungen benachrichtigung benachrichtigungen benachrichtigen push ntfy smartphone telefon iphone android alarm nachricht phone notification" },
  { key: "email", href: route("notify", "", "neu=email"), icon: "notify",
    words: "email mail mails smtp problem benachrichtigung meldung alarm schicken alert" },
  { key: "peer", href: route("instances", "", "neu"), icon: "instances",
    words: "zweiter weiterer weiteren anderen eigenen server zeitserver instanz verbund hinzufügen vergleichen meine second add connect" },
  { key: "move", href: route("settings", "", "s=sichern&f=umzug"), icon: "settings",
    words: "umzug umziehen neues gerät neuer raspberry pi sd-karte umzugsdatei einspielen mitnehmen wechseln new device migrate transfer" },
  { key: "backup", href: route("settings", "", "s=sichern&f=backup"), icon: "settings",
    words: "backup datensicherung sichern speichern export wiederherstellen download" },
  { key: "password", href: route("settings", "", "s=zugang&f=auth"), icon: "settings",
    words: "kennwort zugang schutz schützen login anmeldung ändern sperren set access" },
  { key: "gps", href: route("settings", "", "s=gps&f=gps_enable"), icon: "gps",
    words: "gnss empfänger maus usb antenne satellit aktivieren anschließen einrichten enable turn on receiver" },
  { key: "netgps", href: "#/gps?s=netgps", icon: "gps",
    words: "gnss empfänger netzwerk entfernt raspberry pi zero esp32 fenster dachboden anderes gerät stratum add remote receiver" },
  { key: "homeassistant", href: route("settings", "", "s=zugang&f=mqtt_enable"), icon: "settings",
    words: "homeassistant home-assistant hass mqtt mosquitto broker smarthome smart einrichten anbinden connect" },
];
// Fehlt eins davon in einer Aufgabe, passt sie trotzdem („ich möchte eine neue Quelle hinzufügen“).
const FILLERS = new Set(normalize("ich du mir mich mein meine meinen meinem meiner ein eine einen einem einer der die das den dem des neu neue neuen neues "
  + "möchte will kann soll muss wie wo was bitte im in am an auf aufs aus bei für mit per über von vom zu zum zur und oder es ist wird werden bekommen "
  + "how to do i can want my the a an on for with please new").split(" "));

// words: Suchwörter (zählen fast wie der Name), body: weiterer Text.
const entry = (title, where, href, name, words = "", body = "") => ({ title, where, href, icon: name,
  name: normalize(title), keys: normalize(words), text: normalize(`${title} ${where} ${words} ${body}`) });

export function taskEntries(start = false) {
  return TASKS.filter((task) => !start || task.start)
    .map((task) => ({ ...entry(t(`app.search.task.${task.key}`), "", task.href, task.icon, task.words), task: true }));
}

// Muss jedes Wort vorkommen? Bei Aufgaben nicht die Füllwörter, solange ein anderes Wort übrig ist.
function needed(item, words) {
  if (!item.task) return words;
  const rest = words.filter((word) => !FILLERS.has(word) || item.text.includes(word));
  return rest.some((word) => !FILLERS.has(word)) ? rest : words;
}

export function pageEntries() {
  const pages = PAGES.filter((page) => !page.dev).map((page) => {
    const nav = navOf(page);
    const parent = nav && nav.titleKey !== page.titleKey ? t(nav.titleKey) : "";
    return entry(t(page.titleKey), parent, route(page.id), nav?.id || page.id, PAGE_WORDS[page.id]);
  });
  return pages.concat(PLACES.map((place) => entry(t(place.titleKey), t(NAV.find((n) => n.id === place.nav).titleKey),
    place.href, place.nav, place.words)));
}

/**
 * Je Gerät ein Eintrag, benannte zuerst. devices: Zeilen aus /api/clients/devices (alle Adressen und das Kürzel d1 … der
 * Prüfung sind Suchwörter), clients: Geräte aus dem Status, falls eins davon dort noch fehlt.
 */
export function deviceEntries({ clients = [], devices = [] } = {}) {
  const seen = new Set();
  const out = [];
  for (const device of devices) {
    const addresses = (device.addresses || []).filter((address) => typeof address === "string");
    const main = device.main || device.check?.address || "";
    addresses.forEach((address) => seen.add(address));
    out.push(entry(String(device.name || main || device.id), device.name ? main : "", deviceHref(device), "clients",
      [...addresses, device.check?.address, device.check?.alias].filter(Boolean).join(" ")));
  }
  for (const { address } of clients) {
    if (typeof address === "string" && address && !seen.has(address)) out.push(entry(address, "", route("clients", encodeURIComponent(address)), "clients"));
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
    const ranked = id === "settings" ? null : entries.map((item, order) => ({ item, order, words: needed(item, words) }))
        .filter((hit) => hit.words.every((word) => hit.item.text.includes(word)))
        .map((hit) => ({ ...hit, rank: wordRank(hit.item, hit.words) }))
        .sort((a, b) => a.rank - b.rank || a.order - b.order);
    const found = ranked ? ranked.map((hit) => hit.item) : searchSettings(entries, text);
    if (ranked?.length) best[id] = ranked[0].rank;
    return { id, hits: open.has(id) ? found : found.slice(0, PER_GROUP), total: found.length };
  }).filter((group) => group.total);
  // Beginnt der Name einer Seite mindestens so gut, steht sie vor den Aufgaben: Wer „GPS“ tippt, will meist dorthin.
  const at = (id) => out.findIndex((group) => group.id === id);
  if (at("tasks") === 0 && at("pages") === 1 && best.pages <= 0 && best.pages <= best.tasks) out.unshift(...out.splice(1, 1));
  // Beginnt ein Wort im Gerätenamen so, während eine Seite nur über ein Stichwort passt, stehen die Geräte vorn: Enter
  // öffnet den ersten Treffer.
  const devices = at("devices");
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
    // Ohne Eingabe: vier Aufgaben und die Seiten der Navigation zum schnellen Springen.
    const found = text ? findAll(groups, text, full)
      : [{ id: "tasks", hits: taskEntries(true), total: 0 }, { id: "pages", hits: NAV.map((n) => entry(t(n.titleKey), "", n.href, n.id)), total: 0 }];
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
      groups = [{ id: "tasks", entries: taskEntries() }, { id: "pages", entries: pageEntries() }, { id: "help", entries: helpEntries() }];
      input.value = "";
      full = new Set();
      draw();
      dialog.showModal();
      input.focus();
      Promise.resolve(load()).then(({ fields, devices }) => {
        if (turn !== opened || !dialog.open) return;
        groups = [groups[0], groups[1], { id: "devices", entries: deviceEntries(devices) },
          { id: "settings", entries: settingEntries(fields) }, groups[groups.length - 1]];
        if (input.value.trim()) draw();
      }).catch(() => {});
    },
  };
}
