// Mehrsprachigkeit – bewusst winzig, ohne Bibliothek.
//
// Kataloge: /static/i18n/<sprache>.json, verschachteltes JSON im i18next-v4-Format (Weblate:
// „i18next JSON v4“). Deutsch (de) ist die Referenz und immer vollständig; Englisch darf
// hinterherhinken – fehlt ein Schlüssel, steht der deutsche Text da, nie der rohe Schlüssel.
//
//   t("nav.overview")                       → „Übersicht“
//   t("overview.facts.clients", { count })  → „1 Gerät“ / „5 Geräte“ (Plural: _one/_other)
//   t("x.y", { name: "GPS" })               → ersetzt {name}
//
// Texte landen wie überall nur per textContent im DOM; Parameter werden nicht als HTML gelesen.
// Die Sprache gilt je Browser (localStorage), nicht für den Server: Jeder Betrachter wählt selbst.
// Die ⓘ-Erklärungen (help*.js) und Texte vom Server (Hinweise, Ereignisse) sind vorerst deutsch.

export const LANGUAGES = [
  { code: "de", label: "Deutsch" },
  { code: "en", label: "English (Beta)" },  // nur Navigation, Kopfzeile, Teile der Übersicht übersetzt
];
export const REFERENCE = "de";
const STORAGE_KEY = "ntp-gui-lang";

// Notfallkatalog: Lädt de.json nicht (Netzfehler, Proxy sperrt .json, 401 beim Anmelden), stehen
// wenigstens Navigation, Kopfzeile und Übersicht auf Deutsch da statt roher Schlüssel.
// Muss mit de.json übereinstimmen (tests/test_i18n.py prüft das).
export const CORE_DE = {
  "app": {
    "skip_link": "Zum Inhalt springen",
    "connecting": "verbinde …",
    "connecting_server": "Verbinde mit dem Server …",
    "no_connection": "keine Verbindung",
    "tab_offline": "Keine Verbindung",
    "render_error": "Darstellungsfehler: {message}",
    "footer": "ntp-gui {version} · aktualisiert {time} · alle {seconds} s",
    "clock_link_title": "Vollbild-Uhr, z. B. für Wandmonitor oder Tablet",
    "clock_link_label": "Vollbild-Uhr öffnen",
    "theme_title": "Hell / Dunkel",
    "theme_label": "Hell oder dunkel umschalten",
    "language_title": "Sprache: Deutsch / English (Beta)",
    "language_label": "Sprache wechseln (Language)",
    "clock_link_text": "Uhr im Vollbild",
    "search": {
      "open": "Suchen",
      "label": "Seiten, Geräte, Einstellungen und Hilfe durchsuchen",
      "placeholder": "Seite, Gerät, Einstellung oder Begriff",
      "results": "Treffer",
      "hint": "Pfeiltasten wählen, Enter öffnet, Esc schließt.",
      "hits_one": "{count} Treffer",
      "hits_other": "{count} Treffer",
      "more_one": "{count} weiteren anzeigen",
      "more_other": "{count} weitere anzeigen",
      "none": "Nichts gefunden zu „{query}“.",
      "place_configurator": "Geräte einrichten",
      "place_troubleshoot": "Mein Gerät bekommt keine Zeit",
      "place_output": "Ausgabe vom Gerät prüfen",
      "place_enforce": "Zeitserver erzwingen",
      "place_owndevices": "Eigene Geräte",
      "place_clock": "Vollbild-Uhr",
      "place_netgps": "GPS im Netz",
      "task": {
        "source": "Quelle hinzufügen oder entfernen",
        "device": "Gerät einrichten",
        "router": "Router einstellen",
        "wrong": "Gerät geht falsch",
        "no_time": "Gerät bekommt keine Zeit",
        "phone": "Meldung aufs Handy",
        "email": "E-Mail bei Problemen",
        "peer": "Zweiten Server verbinden",
        "move": "Auf ein neues Gerät umziehen",
        "backup": "Sicherung herunterladen",
        "password": "Passwort setzen",
        "gps": "GPS einschalten",
        "netgps": "GPS-Gerät im Netz einbinden",
        "homeassistant": "Home Assistant verbinden"
      },
      "group": {
        "tasks": "Was möchtest du tun?",
        "pages": "Seiten",
        "devices": "Geräte",
        "settings": "Einstellungen",
        "help": "Hilfe"
      }
    },
    "bottom_label": "Hauptbereiche",
    "more": "Mehr",
    "more_label": "Weitere Bereiche",
    "logout": "Abmelden",
    "shortcuts": {
      "hint": "Tastenkürzel (?)",
      "title": "Tastenkürzel",
      "search": "Alles durchsuchen",
      "help": "Diese Übersicht",
      "then": "dann",
      "close": "Schließen",
      "note": "Beim Tippen in ein Eingabefeld sind die Kürzel aus."
    }
  },
  "nav": {
    "label": "Bereiche",
    "overview": "Übersicht",
    "sources": "Quellen",
    "gps": "GPS",
    "ptp": "PTP",
    "clockquality": "Uhrqualität",
    "hardware": "Hardware",
    "clients": "Geräte",
    "diagnose": "Diagnose",
    "notify": "Meldungen",
    "instances": "Meine Server",
    "report": "Bericht",
    "autopilot": "Autopilot",
    "settings": "Einstellungen",
    "setup": "Einrichtung",
    "help": "Hilfe",
    "uhr": "Uhr & Hardware",
    "displays": "Anzeigen",
    "manage": "Verwalten"
  },
  "overview": {
    "autopilot_one": "{count} Vorschlag vom Autopiloten",
    "autopilot_other": "{count} Vorschläge vom Autopiloten",
    "band_label": "Gesamtzustand",
    "verdict": {
      "check_count_one": "{count} Punkt prüfen",
      "check_count_other": "{count} Punkte prüfen",
      "no_issues": "keine offenen Hinweise",
      "stratum": "Stratum {n}",
      "warn_count_one": "{count} Hinweis",
      "warn_count_other": "{count} Hinweise",
      "hint_count_one": "{count} Hinweis",
      "hint_count_other": "{count} Hinweise",
      "no_hints": "keine Hinweise",
      "pill_aria": "Zustand: {state}",
      "down_title": "Zeitdienst antwortet nicht",
      "down_text": "chronyd läuft nicht. Geräte im LAN bekommen gerade keine Zeit.",
      "down_pill": "chronyd offline",
      "down_pill_short": "offline",
      "crit_title_one": "{count} Störung",
      "crit_title_other": "{count} Störungen",
      "crit_pill": "Störung",
      "crit_pill_short": "Störung",
      "island_title": "Inselbetrieb",
      "island_text": "Keine Zeitquelle erreichbar, die Uhr läuft frei weiter",
      "island_pill_short": "Insel",
      "syncing_title": "Synchronisiert …",
      "syncing_text": "chrony sucht noch eine verlässliche Quelle",
      "syncing_pill_short": "sync …",
      "warn_title": "Synchron – mit Hinweisen",
      "synced": "Synchron",
      "time_ok": "Die Serverzeit stimmt",
      "good_title": "Alles in Ordnung",
      "good_text": "Die Uhr ist synchron, alle Dienste laufen."
    },
    "facts": {
      "via": "über {source}",
      "local_clock": "lokale Uhr",
      "sources_used": "{used} von {total} Quellen genutzt",
      "clients_one": "{n} Gerät",
      "clients_other": "{n} Geräte"
    },
    "kpi": {
      "offset": "Abweichung",
      "max_error": "Max. Fehler",
      "max_error_note": "größte mögliche Abweichung von UTC",
      "frequency": "Frequenz",
      "requests": "Anfragen",
      "requests_note_one": "{n} Gerät im LAN",
      "requests_note_other": "{n} Geräte im LAN",
      "tone_warn": "erhöht",
      "tone_crit": "kritisch"
    },
    "area": {
      "clock": "Systemuhr",
      "sources": "Zeitquellen",
      "gps": "GPS",
      "ptp": "PTP",
      "clients": "Geräte",
      "services": "Dienste"
    },
    "hints": {
      "serious_label": "Warnungen und Störungen",
      "rest_label": "Informationen und Bestätigungen",
      "info_count_one": "{count} Information",
      "info_count_other": "{count} Informationen",
      "ok_count_one": "{count} in Ordnung",
      "ok_count_other": "{count} in Ordnung",
      "show": "anzeigen",
      "hide": "ausblenden",
      "details": "Details",
      "less": "weniger",
      "details_show": "Details anzeigen: {title}",
      "details_hide": "Details ausblenden: {title}",
      "label": "Hinweise"
    },
    "auto_restarts": {
      "label": "Automatische Neustarts",
      "value": "{count} von {limit} in 24 h",
      "collecting": "startet in Kürze neu",
      "limit": "wartet bis {time}",
      "retry": "neuer Versuch {time}",
      "title": "Wartet: {names}",
      "holdover": "wartet auf Freilauf-Test",
      "peers": "wartet auf anderen Server",
      "who": {
        "autocal": "GPS-Kalibrierung (Offset)",
        "gps_bound": "GPS: max. Fehler",
        "autopilot": "Autopilot"
      }
    }
  },
  // Seiten (T2 „Seiten entschlacken“): kurze Texte, die auch ohne Katalog lesbar sein müssen.
  "pages": {
    "gps": {
      "bound_badge": "wartet auf Neustart",
      "bound_pending": "gespeichert: {delay}, gilt ab dem nächsten Neustart von chronyd ({when})",
      "bound_when": {
        "collecting": "in Kürze",
        "limit": "Tagesgrenze automatischer Neustarts erreicht, frei ab {time}",
        "holdover": "nach dem Freilauf-Test",
        "retry": "neuer Versuch {time}",
        "peers": "sobald ein anderer Server bereit ist, spätestens nach 30 min"
      }
    },
    "clients": {
      "name_add": "Namen geben",
      "name_change": "Namen ändern",
      "name_input": "Eigener Name für {address} (Enter speichert, Esc bricht ab)",
      "name_placeholder": "z. B. NAS im Keller",
      "name_saved": "Name gespeichert",
      "name_removed": "Name entfernt",
      "name_failed": "Nicht gespeichert: {message}",
      "cards_label": "Geräte",
      "ignore_42": "Geräte, die Option 42 ignorieren (Windows, Linux, macOS)",
      "notes": "Hinweise zu {system} ({count})",
      "check_line": "„Prüfen“ testet die Umleitung von hier aus."
    },
    "sources": {
      "steps": "So wählt chrony die Zeit",
      "steps_line": "Messen → Mehrheit finden → beste wählen → kombinieren."
    },
    "diagnose": {
      "intro": "Log, Ereignisse und Diagnosepaket für die Fehlersuche. Nichts wird automatisch hochgeladen.",
      "privacy": "Mit Datenschutzfilter."
    },
    "more": "Mehr dazu"
  },
  "clock": {
    "back": "← Dashboard",
    "tools_label": "Darstellung",
    "design_label": "Design",
    "design_title": "Design der Uhr",
    "design": {
      "digital": "Digital",
      "studio": "Studio",
      "bahnhof": "Bahnhofsuhr",
      "nixie": "Nixie",
      "flip": "Klappzahlen",
      "wort": "Wortuhr",
      "tc": "Timecode"
    },
    "tc_label": "Anzeige-Timecode – nicht genlocked",
    "theme_title": "Hell oder dunkel",
    "theme_light": "Hell",
    "theme_dark": "Dunkel",
    "red": "Rotlicht",
    "red_title": "Rotlicht: schont die Augen im Dunkeln",
    "tone": "Ton",
    "device": "Mein Gerät",
    "full": "Vollbild",
    "full_title": "Vollbild ein oder aus (Taste F)",
    "full_title_locked": "Vollbild ein oder aus",
    "local": "Ortszeit",
    "week": "KW {week}",
    "face_label": "{time} Uhr",
    "tone_title": "Ton auf der Sekunde",
    "tone_line": "Zum Stellen anderer Uhren: kurzer Piep jede Sekunde, langer Ton zur vollen Minute.",
    "tone_seconds": "Sekundenpiep",
    "tone_countdown": "Uhr stellen",
    "tone_off": "Aus",
    "tone_running": "Läuft · Genauigkeit etwa {acc}, ohne die Verzögerung im Lautsprecher.",
    "tone_unsynced": "Läuft · noch nicht mit dem Server abgeglichen, die Töne folgen vorerst der Uhr dieses Geräts.",
    "tone_blocked": "Der Browser blockiert den Ton noch. Tippe noch einmal auf „Sekundenpiep“ oder „Uhr stellen“.",
    "tone_unsupported": "Dein Browser kann hier keinen Ton erzeugen.",
    "tone_stopped": "Ton aus.",
    "countdown_wait": "Drücke bei 0 · Countdown in {seconds} s",
    "countdown_now": "0",
    "tone_info_title": "Ton auf der Sekunde",
    "tone_info": "„Sekundenpiep“ piept jede Sekunde, mit langem Ton zur vollen Minute. „Uhr stellen“ zählt die letzten 10 Sekunden herunter; beim langen Ton drückst du an deiner Uhr. Achtung: Bluetooth-Lautsprecher hängen 100 bis 300 ms hinterher.",
    "device_title": "Wie falsch geht dein Gerät?",
    "device_measuring": "misst …",
    "device_behind": "Dein Gerät geht {value} nach",
    "device_ahead": "Dein Gerät geht {value} vor",
    "device_exact": "Dein Gerät geht richtig",
    "device_line_unknown": "Die Seite vergleicht gerade die Uhr dieses Geräts mit dem Zeitserver.",
    "device_line_good": "Passt: weniger als 0,1 s daneben, gemessen auf {acc} genau.",
    "device_line_warn": "Weniger als eine Sekunde daneben, im Alltag kein Problem.",
    "device_line_crit": "Deutlich daneben. Schalte auf deinem Gerät „Uhrzeit automatisch einstellen“ ein.",
    "device_uncertain": "Messung zu ungenau",
    "device_line_uncertain": "Gemessen nur auf {acc} genau, das reicht für ein Urteil nicht. Probier es in einem schnelleren Netz.",
    "device_info_title": "Wie falsch geht dein Gerät?",
    "device_info": "Vergleicht die Uhr dieses Geräts mit dem Zeitserver. Grün: unter 0,1 s daneben, gelb: unter 1 s, rot: ab 1 s, grau: zu ungenau gemessen. Das Ergebnis bleibt in diesem Browser und wird nicht gespeichert. Manche Browser runden ihre Uhr, dann sind kleine Werte ungenauer.",
    "info_label": "Erklärung: {title}",
    "egg_possible": "Heute wäre eine Schaltsekunde (23:59:60 UTC) möglich, es ist aber keine angekündigt.",
    "egg_insert": "Heute gibt es eine Schaltsekunde: Auf 23:59:59 UTC folgt 23:59:60.",
    "egg_delete": "Heute fällt eine Sekunde aus: Nach 23:59:58 UTC beginnt gleich der neue Tag.",
    "state": {
      "good": "synchron",
      "warn": "eingeschränkt",
      "crit": "nicht synchron"
    },
    "connecting": "verbinde …",
    "no_connection": "keine Verbindung ({error})",
    "no_connection_since": "keine Verbindung seit {seconds} s",
    "stale_detail": "die Uhr läuft trotzdem weiter",
    "chrony_down": "chronyd antwortet nicht",
    "unsynced": "nicht synchron",
    "unsynced_kind": "nicht synchron · {kind}",
    "synced": "{state} · {source}",
    "source_unknown": "Quelle",
    "server_acc": "Server {acc}",
    "leap_announced": "Schaltsekunde angekündigt ({leap})",
    "match_acc": "Abgleich {acc} (RTT {rtt})",
    "sync_ok": "abgeglichen · Anzeige {acc}",
    "sync_free": "frei laufend seit {since} · {acc}",
    "sync_degraded": "unsicher · Anzeige {acc}",
    "sync_degraded_unknown": "unsicher · Genauigkeit des Servers unbekannt",
    "sync_jump": "unsicher · Geräteuhr ist gesprungen, warte auf neuen Abgleich",
    "sync_none": "Gerätezeit, nicht abgeglichen",
    "sync_lead": "Vorlauf {ms} ms",
    "band_title": "Server: Genauigkeit der Serveruhr. Abgleich: Genauigkeit der Messung zwischen Server und diesem Gerät. Der Wert unter der Uhr enthält beides.",
    "band_unsure": "Anzeige unsicher · Server {server}",
    "wake_on": "Bildschirm bleibt an",
    "wake_https": "Bildschirm kann ausgehen, wach halten geht nur über HTTPS",
    "err_login": "Anmeldung nötig",
    "err_timeout": "Zeitüberschreitung",
    "cd_start": "Start",
    "cd_stop": "Anhalten",
    "cd_resume": "Weiter",
    "cd_reset": "Zurücksetzen",
    "cd_until": "bis {time}",
    "cd_until_zone": "bis {time} · Zeitzone {zone}",
    "cd_timer": "Timer {time}",
    "cd_stopwatch": "Stoppuhr",
    "cd_below": "unter {limit}",
    "cd_over": "Überzeit",
    "cd_done": "Zeit abgelaufen",
    "cd_idle": "bereit, starten mit Leertaste oder Start",
    "cd_locked": "bereit, Bedienung gesperrt (lock=1)",
    "cd_paused": "angehalten",
    "cd_day": "T",
    "keys_title": "Tastenkürzel",
    "keys": {
      "f": "Vollbild",
      "d": "nächstes Design",
      "l": "nächstes Layout",
      "u": "UTC groß oder Ortszeit groß",
      "t": "Zehntel bei Stoppuhr und Timer (Timecode: Zehntel oder Frames)",
      "o": "On Air an oder aus, nur auf diesem Gerät",
      "space": "Timer oder Stoppuhr starten und anhalten",
      "r": "Timer oder Stoppuhr zurücksetzen",
      "size": "größer oder kleiner",
      "a": "Uhrzeit für den Screenreader ansagen",
      "help": "diese Übersicht"
    },
    "keys_note": "Mit lock=1 in der Adresse sind die Kürzel aus.",
    "keys_close": "Schließen",
    "signal": {
      "on_air": "ON AIR",
      "rec": "REC"
    },
    "signal_local": "nur dieses Gerät",
    "signal_stale": "Stand unklar, Server antwortet nicht",
    "signal_stale_short": "unklar",
    "servers": {
      "title": "Meine Server",
      "login": "Nur für Angemeldete. Öffne in diesem Browser zuerst das Dashboard."
    },
    "test_title": "Prüfbild: Sekundenblitz",
    "test_group": "Prüfbild",
    "test_warn": "Achtung: Die Fläche blitzt jede Sekunde hell und dunkel. Nicht auf Sendung und nicht vor Publikum zeigen. Esc beendet.",
    "test_tone": "Ton-Klick",
    "test_less": "Vorlauf − 10 ms",
    "test_more": "Vorlauf + 10 ms",
    "test_stop": "Beenden (Esc)",
    "say_time": "Es ist {time} Uhr.",
    "say_left": "Noch {limit}.",
    "say_target": "Ziel erreicht.",
    "hint_design": "Design: {name}",
    "hint_layout": "Layout: {name}",
    "hint_scale": "Größe {value} %",
    "hint_tenths_on": "Zehntel an (Stoppuhr und Timer)",
    "hint_tenths_off": "Zehntel aus",
    "hint_utc": "UTC groß",
    "hint_local": "Ortszeit groß",
    "hint_no_timer": "Dieser Countdown hat ein festes Ziel und lässt sich nicht anhalten.",
    "layout_name": {
      "auto": "automatisch",
      "normal": "normal",
      "banner": "Banner",
      "column": "Spalte",
      "strip": "Streifen",
      "tile": "Kachel",
      "world": "Weltzeit"
    },
    "world_label": "Weltzeit",
    "world_day": "Tag",
    "world_days": "Tage",
    "world_daytime": "Tag",
    "world_night": "Nacht",
    "world_delta_title": "Unterschied zur großen Zeit ({ref})",
    "world_more_one": "{count} weitere Zeitzone passt hier nicht",
    "world_more_other": "{count} weitere Zeitzonen passen hier nicht"
  }
};

const catalogs = new Map();   // Sprache → Objekt
let current = REFERENCE;
const listeners = new Set();

function supported(code) {
  return LANGUAGES.some((l) => l.code === code);
}

function readStored() {
  try { return window.localStorage.getItem(STORAGE_KEY); } catch (error) { return null; }
}

function writeStored(code) {
  try { window.localStorage.setItem(STORAGE_KEY, code); } catch (error) { /* privater Modus */ }
}

/** Sprache des Browsers (navigator.languages), sonst Deutsch. */
export function browserLanguage(list = (typeof navigator !== "undefined" && (navigator.languages || [navigator.language])) || []) {
  for (const tag of list) {
    const code = String(tag || "").toLowerCase().split(/[-_]/)[0];
    if (supported(code)) return code;
  }
  return REFERENCE;
}

export function language() { return current; }

/** Wert unter einem Punkt-Pfad („nav.overview“) – nur Strings zählen. */
function lookup(catalog, key) {
  let node = catalog;
  for (const part of key.split(".")) {
    if (!node || typeof node !== "object" || !Object.prototype.hasOwnProperty.call(node, part)) return undefined;
    node = node[part];
  }
  return typeof node === "string" ? node : undefined;
}

const pluralRules = new Map();
function pluralForm(lang, count) {
  let rules = pluralRules.get(lang);
  if (!rules) {
    try { rules = new Intl.PluralRules(lang); } catch (error) { rules = { select: (n) => (n === 1 ? "one" : "other") }; }
    pluralRules.set(lang, rules);
  }
  return rules.select(count);
}

function find(lang, key, params) {
  const catalog = catalogs.get(lang);
  if (!catalog) return undefined;
  if (params && typeof params.count === "number") {
    const form = lookup(catalog, `${key}_${pluralForm(lang, params.count)}`) ?? lookup(catalog, `${key}_other`);
    if (form !== undefined) return form;
  }
  return lookup(catalog, key);
}

/** Gibt es den Schlüssel in der Referenz (oder der aktuellen Sprache)? */
export function has(key) {
  return find(current, key, null) !== undefined || find(REFERENCE, key, null) !== undefined
    || find(REFERENCE, key, { count: 2 }) !== undefined;
}

function findCore(key, params) {
  if (params && typeof params.count === "number") {
    const form = lookup(CORE_DE, `${key}_${pluralForm(REFERENCE, params.count)}`) ?? lookup(CORE_DE, `${key}_other`);
    if (form !== undefined) return form;
  }
  return lookup(CORE_DE, key);
}

function resolveText(key, params) {
  let text = find(current, key, params);
  if (text === undefined && current !== REFERENCE) text = find(REFERENCE, key, params);
  if (text === undefined) text = findCore(key, params);
  return text;
}

/** Übersetzung mit {platzhalter}; Rückfall: Deutsch, Notfallkatalog, dann der Schlüssel selbst. */
export function t(key, params) {
  const text = resolveText(key, params);
  if (text === undefined) return key;
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (match, name) =>
    (Object.prototype.hasOwnProperty.call(params, name) && params[name] !== null && params[name] !== undefined
      ? String(params[name]) : match));
}

async function load(lang) {
  if (catalogs.has(lang)) return true;
  try {
    const response = await fetch(`/static/i18n/${lang}.json`, { credentials: "same-origin", cache: "no-cache" });
    if (!response.ok) return false;
    const data = await response.json();
    if (!data || typeof data !== "object" || Array.isArray(data)) return false;
    catalogs.set(lang, data);
    return true;
  } catch (error) {
    return false;
  }
}

/**
 * Beim Start: gespeicherte Wahl, sonst Deutsch; Deutsch wird immer mitgeladen (Rückfall).
 * Bewusst KEINE automatische Wahl nach Browsersprache: Englisch ist noch Beta (große Teile der Seiten
 * sind fest deutsch) und gilt nur, wenn es jemand ausdrücklich gewählt hat. browserLanguage() bleibt
 * für später exportiert.
 */
export async function initI18n() {
  const stored = readStored();
  const wanted = supported(stored) ? stored : REFERENCE;
  // Deutsch ist der Rückfall für alles – bei einem kurzen Netzfehler lieber nochmal versuchen.
  for (let attempt = 0; attempt < 3 && !await load(REFERENCE); attempt += 1) {
    await new Promise((done) => setTimeout(done, 300 * (attempt + 1)));
  }
  current = wanted !== REFERENCE && await load(wanted) ? wanted : REFERENCE;
  applyDocument();
  return current;
}

export async function setLanguage(code) {
  if (!supported(code)) return current;
  if (code !== REFERENCE && !await load(code)) return current;
  current = code;
  writeStored(code);
  applyDocument();
  for (const fn of listeners) { try { fn(current); } catch (error) { console.error(error); } }
  return current;
}

export function onLanguageChange(fn) { listeners.add(fn); }

/**
 * Feste Texte in index.html: data-i18n="schlüssel" setzt textContent,
 * data-i18n-title / data-i18n-aria-label die Attribute.
 */
export function applyDocument(root = typeof document !== "undefined" ? document : null) {
  if (!root) return;
  if (root.documentElement) root.documentElement.lang = current;
  // Unbekannter Schlüssel: den deutschen Text aus index.html stehen lassen, nie den Schlüssel zeigen.
  for (const node of root.querySelectorAll("[data-i18n]")) {
    const text = resolveText(node.dataset.i18n);
    if (text !== undefined) node.textContent = text;
  }
  for (const node of root.querySelectorAll("[data-i18n-title]")) {
    const text = resolveText(node.dataset.i18nTitle);
    if (text !== undefined) node.setAttribute("title", text);
  }
  for (const node of root.querySelectorAll("[data-i18n-aria-label]")) {
    const text = resolveText(node.dataset.i18nAriaLabel);
    if (text !== undefined) node.setAttribute("aria-label", text);
  }
}

/** Für Tests: Kataloge direkt setzen. */
export function _setCatalogs(map, lang = REFERENCE) {
  catalogs.clear();
  for (const [code, data] of Object.entries(map)) catalogs.set(code, data);
  current = lang;
}
