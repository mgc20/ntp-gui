import { language } from "./i18n.js";

// Kleine Helfer: DOM-Bau, Formatierung, API-Zugriff.
// Daten aus der API landen ausschließlich als Text im DOM (textContent),
// nie als HTML – Hostnamen, Logzeilen oder Gerätenamen können so nichts
// einschleusen.

// Neuer Zustand aus /api/status (app.js nach jedem Abruf, detail = Zustand): Seiten, die nicht bei jedem Refresh
// neu aufgebaut werden (live = false), ziehen damit einzelne Blöcke nach.
export const STATUS_EVENT = "ntp-gui:status";

export function el(tag, attrs = {}, ...children) {
  const node = tag === "svg" || attrs.svg ? document.createElementNS("http://www.w3.org/2000/svg", tag)
    : document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false || key === "svg") continue;
    if (key === "class") node.setAttribute("class", value);
    else if (key === "text") node.textContent = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    // CSSOM statt style-Attribut: Die Content-Security-Policy (style-src 'self') sperrt style-Attribute.
    else if (key === "style") node.style.cssText = value;
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else if (key === "value" && "value" in node) node.value = value;
    else if (key === "checked") node.checked = Boolean(value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function svgEl(tag, attrs = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== null && value !== undefined) node.setAttribute(key, value);
  }
  return node;
}

// Vertrauenswürdige, im Code geschriebene Texte mit **fett** und `code`.
export function rich(text) {
  const span = document.createElement("span");
  const parts = String(text).split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  for (const part of parts) {
    if (part.startsWith("**") && part.endsWith("**")) span.append(el("strong", { text: part.slice(2, -2) }));
    else if (part.startsWith("`") && part.endsWith("`")) span.append(el("code", { text: part.slice(1, -1) }));
    else if (part) span.append(document.createTextNode(part));
  }
  return span;
}

export function isNum(value) {
  return typeof value === "number" && Number.isFinite(value);
}

// --- Zahlen und Zeiten (T2) ---------------------------------------------------
// Alle Zahlen im Dashboard laufen über fmtNumber und seine Verwandten: Intl.NumberFormat in der
// gewählten Sprache (Deutsch: Komma als Dezimalzeichen, Punkt als Tausendertrenner) und **ohne
// Nullen am Ende** („± 1 ms“ statt „± 1,000 ms“ – das läse sich im Deutschen wie tausend).
// Feste Nachkommastellen nur noch für Achsenbeschriftungen (fmtFixed), wo benachbarte Striche
// gleich breit sein sollen. `toFixed` ist in den Seiten verboten (tests/test_gui_bausteine.py).
const LOCALES = { de: "de-DE", en: "en-GB" };
/** Minuszeichen aller formatierten Zahlen (fmtNumber, fmtSeconds, fmtPpm, Achsen): U+2212. */
export const MINUS = "\u2212";

/** BCP-47-Tag der gewählten Sprache für Intl (Deutsch, wenn unbekannt). */
export function locale() {
  return LOCALES[language()] || LOCALES.de;
}

const NUMBER_FORMATS = new Map();
function numberFormat(options) {
  const key = `${locale()}|${JSON.stringify(options)}`;
  let format = NUMBER_FORMATS.get(key);
  if (!format) {
    format = new Intl.NumberFormat(locale(), options);
    NUMBER_FORMATS.set(key, format);
  }
  return format;
}

/**
 * Zahl in der gewählten Sprache. digits = höchstens so viele Nachkommastellen (Nullen am Ende
 * fallen weg). opts: { fixed: true – genau digits Stellen (nur für Achsen), sig: n – höchstens n
 * signifikante Stellen statt digits, signed: true – „+“ vor positiven Werten (nie „+0“),
 * group: false – ohne Tausenderpunkt (für Sekunden: „1000 s“ statt „1.000 s“, das läse sich als 1 s) }.
 * „-0“ nach dem Runden wird zu „0“. Negative Werte stehen immer mit „−“ (MINUS) da, nie mit „-“.
 */
export function fmtNumber(value, digits = 0, opts = {}) {
  if (!isNum(value)) return "–";
  const options = opts.sig
    ? { maximumSignificantDigits: opts.sig }
    : { minimumFractionDigits: opts.fixed ? digits : 0, maximumFractionDigits: digits };
  if (opts.group === false) options.useGrouping = false;
  let text = numberFormat(options).format(value);
  if (/^-0([.,]0*)?$/.test(text)) text = text.slice(1);
  // Ein Minuszeichen in der ganzen App: das typografische „−“ (U+2212), mit und ohne signed.
  if (text.startsWith("-")) return `${MINUS}${text.slice(1)}`;
  if (!opts.signed) return text;
  return /^0([.,]0*)?$/.test(text) ? text : `+${text}`;
}

// Feste Nachkommastellen (mit Nullen am Ende) – nur für Achsenbeschriftungen.
export function fmtFixed(value, digits = 0) {
  return fmtNumber(value, digits, { fixed: true });
}

// Messwert in Sekunden mit passender Einheit (ns/µs/ms/s), ohne Nullen am Ende.
// digits: höchstens so viele Nachkommastellen in ms bzw. s; signed: „+“ vor positiven Werten.
// Vorzeichen und Minuszeichen kommen aus fmtNumber: kein „+0 ns“, immer „−“. Ohne Tausenderpunkt.
export function fmtSeconds(value, digits = 3, signed = false) {
  if (!isNum(value)) return "–";
  const abs = Math.abs(value);
  if (abs === 0) return "0 s";
  if (abs >= LONG_SECONDS) return fmtLongSeconds(value, signed);
  // [Einheit, Faktor, Nachkommastellen]. Höchstens vier bis fünf signifikante Stellen.
  const units = [
    ["ns", 1e9, abs < 1e-8 ? 1 : 0],
    ["µs", 1e6, abs < 1e-5 ? 2 : 1],
    ["ms", 1e3, Math.min(digits, abs >= 0.1 ? 1 : abs >= 0.01 ? 2 : 3)],
    ["s", 1, digits],
  ];
  let index = abs < 1e-6 ? 0 : abs < 1e-3 ? 1 : abs < 1 ? 2 : 3;
  // Rundet der Wert auf 1000 der Einheit (999,96 µs → „1.000 µs“), gilt die nächstgrößere: „1 ms“.
  while (index < 3) {
    const [, factor, places] = units[index];
    if (Math.abs(Number((abs * factor).toFixed(places))) < 1000) break;
    index += 1;
  }
  const [unit, factor, places] = units[index];
  return `${fmtNumber(value * factor, places, { group: false, signed })} ${unit}`;
}

// Ab 2 Minuten (Uhr steht falsch, Quelle mit falschem Jahr): gegliedert in min/h/d statt einer zehnstelligen
// Sekundenzahl – „−20.717 d 14 h“ statt „−1790000000 s“. Tage mit Tausenderpunkt.
const LONG_SECONDS = 120;
function fmtLongSeconds(value, signed) {
  const sign = value < 0 ? MINUS : signed ? "+" : "";
  const s = Math.round(Math.abs(value));
  const pair = (big, bigUnit, small, smallUnit) => (small ? `${big} ${bigUnit} ${small} ${smallUnit}` : `${big} ${bigUnit}`);
  let text;
  if (s < 3600) text = pair(Math.floor(s / 60), "min", s % 60, "s");
  else if (s < 86400) text = pair(Math.floor(s / 3600), "h", Math.floor((s % 3600) / 60), "min");
  else text = pair(fmtNumber(Math.floor(s / 86400), 0), "d", Math.floor((s % 86400) / 3600), "h");
  return `${sign}${text}`;
}

export function fmtNs(value) {
  return isNum(value) ? fmtSeconds(value / 1e9, 2, true) : "–";
}

/**
 * Zeitspanne: unter einer Sekunde mit passender Einheit (ns/µs/ms), sonst s, min, h, d – ohne
 * Nullteile am Ende („1 h“ statt „1 h 0 min“). Negative Spannen gelten als 0.
 */
export function fmtDuration(seconds) {
  if (!isNum(seconds)) return "–";
  if (seconds > 0 && seconds < 0.5) return fmtSeconds(seconds);
  const s = Math.max(0, Math.round(seconds));
  const pair = (big, bigUnit, small, smallUnit) => (small ? `${big} ${bigUnit} ${small} ${smallUnit}` : `${big} ${bigUnit}`);
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return pair(Math.floor(s / 3600), "h", Math.floor((s % 3600) / 60), "min");
  return pair(Math.floor(s / 86400), "d", Math.floor((s % 86400) / 3600), "h");
}

export function fmtLogInterval(exponent) {
  if (!isNum(exponent)) return "–";
  const seconds = 2 ** exponent;
  return seconds < 1 ? `${fmtNumber(seconds, 3)} s` : fmtDuration(seconds);
}

/**
 * Frequenzabweichung in ppm. Ohne digits richtet sich die Genauigkeit nach der Größe
 * (12,3 ppm · 1,23 ppm · 0,123 ppm), Nullen am Ende fallen weg. signed: „+“ davor. Ohne
 * Tausenderpunkt („1235 ppm“ – „1.235 ppm“ läse sich wie gut 1 ppm).
 */
export function fmtPpm(value, { digits, signed = false } = {}) {
  if (!isNum(value)) return "–";
  const abs = Math.abs(value);
  const places = isNum(digits) ? digits : abs >= 100 ? 0 : abs >= 10 ? 1 : abs >= 1 ? 2 : 3;
  return `${fmtNumber(value, places, { signed, group: false })} ppm`;
}

// Anfragen pro Minute: ganze Zahl, nur unter 10/min mit (höchstens) einer Nachkommastelle.
export function fmtRate(value) {
  return isNum(value) ? fmtNumber(value, Math.abs(value) < 10 ? 1 : 0) : "–";
}

// Zeitzone des Servers für Intl. Bevorzugt der IANA-Name (system.tz_name, z. B. „Europe/Berlin“): Damit
// steht jedes Ereignis mit der Sommer-/Winterzeit seines eigenen Tages da. Kennt der Browser den Namen
// nicht (oder der Server liefert keinen), gilt system.utc_offset – der stimmt nur für die aktuelle Zeit.
// Ohne beides (älterer Server): Zeitzone des Browsers. „zone“ darf auch eine Zahl sein (nur Offset).
const ZONES = new Map();
export function knownZone(name) {
  if (typeof name !== "string" || !name || name.length > 64) return false;
  if (!ZONES.has(name)) {
    let ok = false;
    try { new Intl.DateTimeFormat("de-DE", { timeZone: name }); ok = true; } catch (error) { ok = false; }
    ZONES.set(name, ok);
  }
  return ZONES.get(name);
}

export function serverZone(zone) {
  if (isNum(zone)) return { timeZone: "UTC", shift: zone };
  if (!zone || typeof zone !== "object") return null;
  // system.timezone ist meist nur die Abkürzung („CEST“) – als IANA-Name nur mit „/“ brauchbar.
  for (const name of [zone.tz_name, typeof zone.timezone === "string" && zone.timezone.includes("/") ? zone.timezone : null]) {
    if (knownZone(name)) return { timeZone: name, shift: 0 };
  }
  if (isNum(zone.utc_offset)) return { timeZone: "UTC", shift: zone.utc_offset };
  return null;
}

// Zeitzone des Servers für alle Zeitangaben ohne eigene „zone“: app.js trägt sie nach jedem Status ein.
let SERVER_ZONE = null;
export function noteServerZone(zone) {
  SERVER_ZONE = serverZone(zone);
}

// Zeitpunkt (Unix-Sekunden) mit Intl-Optionen in der Zeitzone des Servers formatieren.
// method: "toLocaleString", "toLocaleDateString" oder "toLocaleTimeString". Ohne lang: gewählte Sprache.
export function fmtZoned(unix, zone, options = {}, lang = null, method = "toLocaleString") {
  const tag = lang || locale();
  const z = serverZone(zone) || SERVER_ZONE;
  if (!z) return new Date(unix * 1000)[method](tag, options);
  return new Date((unix + z.shift) * 1000)[method](tag, { ...options, timeZone: z.timeZone });
}

// Abstand der Serverzeit zu UTC in Sekunden zum Zeitpunkt unix (mit der Sommer-/Winterzeit dieses Tages).
const OFFSET_FORMATS = new Map();
export function zoneOffset(unix, zone = null) {
  const z = serverZone(zone) || SERVER_ZONE;
  if (!z) return -new Date(unix * 1000).getTimezoneOffset() * 60;
  if (z.timeZone === "UTC") return z.shift;
  if (!OFFSET_FORMATS.has(z.timeZone)) {
    OFFSET_FORMATS.set(z.timeZone, new Intl.DateTimeFormat("en-US", { timeZone: z.timeZone, hourCycle: "h23", year: "numeric",
      month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric" }));
  }
  const whole = Math.floor(unix);
  const part = {};
  for (const { type, value } of OFFSET_FORMATS.get(z.timeZone).formatToParts(whole * 1000)) part[type] = Number(value);
  return Date.UTC(part.year, part.month - 1, part.day, part.hour, part.minute, part.second) / 1000 - whole;
}

// zone: system-Objekt des Servers (tz_name/utc_offset) oder ein Offset in Sekunden.
export function fmtTime(unix, seconds = true, zone = null) {
  const options = seconds ? { hour: "2-digit", minute: "2-digit", second: "2-digit" } : { hour: "2-digit", minute: "2-digit" };
  return fmtZoned(unix, zone, options, null, "toLocaleTimeString");
}

const DATE_PARTS = {
  short: { dateStyle: "short" }, medium: { dateStyle: "medium" }, long: { dateStyle: "long" },
  numeric: { day: "2-digit", month: "2-digit", year: "numeric" }, day: { day: "2-digit", month: "2-digit" },
};

/**
 * Zeitpunkt als Datum (und Uhrzeit) in der gewählten Sprache. value: Unix-Sekunden, Date oder
 * ISO-Text („2026-11-08T12:34:56Z“, auch nur „2026-11-08“ – dann ohne Uhrzeit, als Kalendertag).
 * opts: { date: "short" | "medium" | "long" | "numeric" | "day" | false, time: "short" | "medium" | false,
 *         zone – Zeitzone (system-Objekt oder Offset; Standard: die des Servers), utc: true – in UTC,
 *         empty – Text für fehlende Werte (Standard „–“) }.
 */
export function fmtDate(value, opts = {}) {
  const empty = opts.empty ?? "–";
  let unix = null;
  let dayOnly = false;
  if (isNum(value)) unix = value;
  else if (value instanceof Date) unix = value.getTime() / 1000;
  else if (typeof value === "string" && value) {
    dayOnly = /^\d{4}-\d{2}-\d{2}$/.test(value);
    const ms = Date.parse(dayOnly ? `${value}T00:00:00Z` : value);
    unix = Number.isNaN(ms) ? null : ms / 1000;
  }
  if (!isNum(unix)) return empty;
  const date = opts.date === undefined ? "short" : opts.date;
  const time = dayOnly ? false : opts.time === undefined ? "short" : opts.time;
  const datePart = date ? DATE_PARTS[date] || DATE_PARTS.short : {};
  let options;
  if (datePart.dateStyle || !date) {
    options = { ...datePart, ...(time ? { timeStyle: time } : {}) };
  } else {
    options = { ...datePart, ...(time ? { hour: "2-digit", minute: "2-digit", ...(time === "medium" ? { second: "2-digit" } : {}) } : {}) };
  }
  const method = date && time ? "toLocaleString" : date ? "toLocaleDateString" : "toLocaleTimeString";
  const zone = opts.utc || dayOnly ? 0 : opts.zone ?? null;
  return fmtZoned(unix, zone, options, null, method);
}

// Datum und Uhrzeit des Servers für die Kopfzeile. Ohne tz_name und utc_offset (älterer Server) gilt UTC.
export function fmtServerDateTime(sys, lang = null) {
  return fmtZoned(sys?.time || 0, serverZone(sys) ? sys : 0, {}, lang);
}

// Hinweis bei Verbindungsverlust: seit wann die angezeigten Werte nicht mehr frisch sind.
export function staleText(lastOkMs, zone = null) {
  if (!isNum(lastOkMs)) return "Keine Verbindung zum Server. Die Werte sind veraltet.";
  return `Keine Verbindung zum Server. Werte veraltet seit ${fmtTime(lastOkMs / 1000, true, zone)}. Neuer Versuch läuft.`;
}

// Serveruhr im Browser fortschreiben: Die Uhr des Betrachter-PCs kann vor- oder nachgehen, Zeitstempel des
// Servers (z. B. reload.json) dürfen nur mit der Serverzeit verglichen werden. serverClock() merkt sich
// beim Abruf des Status Serverzeit (s) und Browserzeit (ms), serverNow() rechnet daraus die Serverzeit jetzt.
export function serverClock(serverTime, browserMs = Date.now()) {
  return isNum(serverTime) && isNum(browserMs) ? { server: serverTime, browser: browserMs } : null;
}

export function serverNow(clock, browserMs = Date.now()) {
  return clock ? clock.server + (browserMs - clock.browser) / 1000 : browserMs / 1000;
}

// Zeitpunkt eines Fehlers für die Meldung (ms) in Serverzeit: Das Server-Log ist mit der Serveruhr gestempelt,
// „Log dieser Minute“ und die kopierte Zeit müssen dazu passen, auch wenn die Uhr des Betrachter-PCs falsch geht.
// Vorrang: zuletzt gemerkte Serveruhr (app.js nach jedem Status), sonst der Date-Kopf der Antwort, sonst Browser.
let FAILURE_CLOCK = null;
export function noteServerClock(clock) {
  if (clock && isNum(clock.server) && isNum(clock.browser)) FAILURE_CLOCK = clock;
}

/** Jetzt in Serverzeit (Unix-Sekunden) – auch wenn die Uhr des Betrachter-PCs falsch geht. */
export function serverTime(browserMs = Date.now()) {
  return serverNow(FAILURE_CLOCK, browserMs);
}

export function failureTime(dateHeader = null, browserMs = Date.now()) {
  if (FAILURE_CLOCK) return Math.round(serverNow(FAILURE_CLOCK, browserMs) * 1000);
  const fromHeader = dateHeader ? Date.parse(dateHeader) : NaN;
  return Number.isFinite(fromHeader) ? fromHeader : browserMs;
}

// Neustart der Zeitdienste abgeschlossen? Nur ein Ergebnis, das nach dem Auslösen (Serverzeit) geschrieben wurde.
export function reloadSettled(status, started) {
  return Boolean(status) && isNum(status.time) && status.time >= started && (status.state === "done" || status.state === "error");
}

// ISO-Zeit (z. B. gpsd „2026-11-08T12:34:56.000Z“) als „08.11.26, 12:34:56 UTC“.
export function fmtIsoUtc(iso) {
  const text = fmtDate(iso, { date: "short", time: "medium", utc: true, empty: "" });
  return text ? `${text} UTC` : "–";
}

export function sourceLabel(source) {
  if (!source) return "–";
  return source.hostname || source.name || "–";
}

// --- API -------------------------------------------------------------------

// Zeitlimits: Antwortet der Server nicht (hängt, Verbindung ohne RST weg), endet die Abfrage trotzdem – sonst
// bliebe die Anzeige ohne Veraltet-Hinweis auf dem letzten Stand stehen und „Lade …“ für immer.
export const API_TIMEOUT_MS = 20000;
export const POST_TIMEOUT_MS = 60000;
export const UNEXPECTED_RESPONSE = "Unerwartete Antwort des Servers. Steht ein Proxy oder eine Anmeldeseite davor?";

function timeoutSignal(ms) {
  if (!(ms > 0)) return { signal: undefined, done() {} };
  if (typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function") {
    return { signal: AbortSignal.timeout(ms), done() {} };
  }
  if (typeof AbortController === "undefined") return { signal: undefined, done() {} };
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  return { signal: controller.signal, done() { clearTimeout(timer); } };
}

// fetch mit Zeitlimit; ein Abbruch wird zu einer deutschen Meldung (status 0 wie ein Netzfehler).
async function fetchWithin(path, options, ms) {
  const limit = timeoutSignal(ms);
  try {
    return await fetch(path, { ...options, ...(limit.signal ? { signal: limit.signal } : {}) });
  } catch (error) {
    if (error && (error.name === "TimeoutError" || error.name === "AbortError")) {
      const failure = new Error(`Zeitüberschreitung: Der Server hat nicht innerhalb von ${Math.round(ms / 1000)} s geantwortet.`);
      failure.status = 0;
      failure.timeout = true;
      throw failure;
    }
    throw error;
  } finally {
    limit.done();
  }
}

// Rumpf als JSON lesen. null, wenn er leer oder kein JSON ist (HTML-Seite eines Proxys, abgeschnitten).
async function readJson(response) {
  if (typeof response.text !== "function") {
    try { return await response.json(); } catch (error) { return null; }
  }
  let text = "";
  try { text = await response.text(); } catch (error) { return null; }
  if (!text.trim()) return null;
  try { return JSON.parse(text); } catch (error) { return null; }
}

function unexpected(status) {
  const failure = new Error(UNEXPECTED_RESPONSE);
  failure.status = status;
  failure.unexpected = true;
  failure.code = "UNEXPECTED_RESPONSE";
  return failure;
}

// --- Fehlercodes (1.14) --------------------------------------------------------------------------------------
// Jede JSON-Fehlerantwort des Servers nennt einen Code (apiv1.ERROR_CODES). Fehlt er (alter Server, Proxy davor),
// gilt der Standard zum HTTP-Status – wie auf dem Server. Ohne Antwort: TIMEOUT bzw. NETWORK.
export const STATUS_CODES = {
  400: "VALIDATION", 401: "AUTH", 403: "FORBIDDEN", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 409: "CONFLICT",
  413: "TOO_LARGE", 422: "VALIDATION", 429: "RATE_LIMITED", 500: "INTERNAL", 501: "NOT_IMPLEMENTED", 503: "UNAVAILABLE",
};

/** Code eines Fehlers: der vom Server (nur A–Z, 0–9, _), sonst aus Status bzw. Art des Fehlers. */
export function errorCode(error) {
  const given = typeof error?.code === "string" && /^[A-Z][A-Z0-9_]{1,39}$/.test(error.code) ? error.code : null;
  if (given) return given;
  if (error?.timeout) return "TIMEOUT";
  if (error?.unexpected) return "UNEXPECTED_RESPONSE";
  const status = Number(error?.status) || 0;
  if (!status) return "NETWORK";
  return STATUS_CODES[status] || (status >= 500 ? "INTERNAL" : "VALIDATION");
}

/**
 * Fehler einer API-Anfrage mit allem, was die Meldung braucht: code, status, Endpunkt (Methode und Pfad ohne
 * Abfrage), Zeitpunkt (Serverzeit, ms – failureTime) und ggf. die Felder einer Formularprüfung.
 * serverMessage: true nur, wenn message der Text „error“ einer JSON-Fehlerantwort ist – sonst (Platzhalter wie
 * „HTTP 503“ hinter einem Proxy) nimmt die Meldung die Ursache zum Code aus i18n.
 */
export function apiFailure(message, { status = 0, data = null, method = "GET", path = "", date = null } = {}) {
  const failure = new Error(message);
  failure.status = status;
  if (data && typeof data.code === "string") failure.code = data.code;
  if (data && typeof data.reason === "string") failure.reason = data.reason;   // fester Grund, z. B. stale_scan (NTS-Zertifikat)
  if (data && data.values && typeof data.values === "object") failure.values = data.values;   // Angaben für den eigenen Text zum Grund
  failure.code = errorCode(failure);
  failure.method = method;
  failure.endpoint = String(path || "").split("?")[0];
  failure.time = failureTime(date);
  failure.serverMessage = Boolean(data && typeof data.error === "string" && data.error.trim());
  return failure;
}

// Netz- und Zeitfehler von fetch um Endpunkt, Zeit und Code ergänzen (die Meldung nennt sie). Der Text stammt
// vom Browser („Failed to fetch“) bzw. von hier – nie als Ursache in der Meldung (serverMessage false).
function annotate(error, method, path) {
  if (error && typeof error === "object") {
    if (!error.method) error.method = method;
    if (!error.endpoint) error.endpoint = String(path || "").split("?")[0];
    if (!error.time) error.time = failureTime();
    error.code = errorCode(error);
    error.serverMessage = false;
  }
  return error;
}

function dateOf(response) {
  try { return response?.headers?.get?.("Date") || null; } catch (error) { return null; }
}

export async function apiGet(path, { timeout = API_TIMEOUT_MS } = {}) {
  let response;
  try {
    response = await fetchWithin(path, { cache: "no-store", headers: { Accept: "application/json" } }, timeout);
  } catch (error) { throw annotate(error, "GET", path); }
  const data = await readJson(response);
  if (!response.ok) {
    throw apiFailure(data?.error || `${path}: HTTP ${response.status}`, { status: response.status, data, method: "GET", path,
      date: dateOf(response) });
  }
  if (data === null || typeof data !== "object") throw annotate(unexpected(response.status), "GET", path);
  return data;
}

// POST: Erfolg nur mit einer JSON-Antwort (Objekt oder Liste). Ein 2xx mit leerem Rumpf oder einer HTML-Seite
// (Proxy, Anmeldeseite eines Portals) ist kein „Gespeichert“.
export async function apiPost(path, body, { timeout = POST_TIMEOUT_MS } = {}) {
  let response;
  try {
    response = await fetchWithin(path, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json", "X-NTP-GUI": "1" },
      body: JSON.stringify(body || {}),
    }, timeout);
  } catch (error) { throw annotate(error, "POST", path); }
  const data = await readJson(response);
  if (!response.ok) {
    const failure = apiFailure(data?.error || `HTTP ${response.status}`, { status: response.status, data, method: "POST", path,
      date: dateOf(response) });
    failure.fields = data?.fields || {};
    failure.field = data?.field || null;
    throw failure;
  }
  if (data === null || typeof data !== "object") {
    const failure = annotate(unexpected(response.status), "POST", path);
    failure.fields = {};
    throw failure;
  }
  return data;
}

// Abmelden. Basic-Auth kennt kein Abmelden: Der Server vergisst die geprüfte Anmeldung, danach bringt ein Abruf von
// /logout mit dem Platzhalter-Benutzer „abgemeldet“ den Browser dazu, diesen statt der echten Angaben zu merken.
// Die Seite /logout sagt danach, dass man abgemeldet ist (mit Link zum erneuten Anmelden).
export async function logout() {
  try { await apiPost("/api/auth/logout", {}); } catch (error) { /* trotzdem den Browser abmelden */ }
  await new Promise((resolve) => {
    try {
      const xhr = new XMLHttpRequest();
      xhr.open("GET", "/logout", true, "abgemeldet", "abgemeldet");
      xhr.onloadend = () => resolve();
      xhr.send();
    } catch (error) { resolve(); }
  });
  window.location.replace("/logout");
}

// Datei als Body hochladen (Sicherung wiederherstellen). Gleicher Schutz wie apiPost: Pflicht-Kopf X-NTP-GUI.
export async function apiUpload(path, file, type = "application/gzip") {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": type, "X-NTP-GUI": "1" },
      body: file,
    });
  } catch (error) { throw annotate(error, "POST", path); }
  const data = await readJson(response);
  if (!response.ok) {
    throw apiFailure(data?.error || `HTTP ${response.status}`, { status: response.status, data, method: "POST", path,
      date: dateOf(response) });
  }
  if (data === null || typeof data !== "object") throw annotate(unexpected(response.status), "POST", path);
  return data;
}

/**
 * Große Datei senden oder holen, mit Fortschritt (fetch kennt beim Senden keinen). Gleicher Schutz und gleiche Fehler wie apiPost.
 * opts: { body, type, download: Antwort ist eine Datei, onProgress(Prozent) – nur mit bekannter Gesamtgröße }.
 * Ergebnis: das JSON der Antwort, mit download { blob, header(name) }.
 */
export function apiTransfer(path, { body, type = "application/json", download = false, onProgress = () => {} } = {}) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const progress = (event) => { if (event.lengthComputable && event.total > 0) onProgress(Math.floor((event.loaded / event.total) * 100)); };
    xhr.open("POST", path);
    xhr.setRequestHeader("Content-Type", type);
    xhr.setRequestHeader("X-NTP-GUI", "1");
    if (download) xhr.responseType = "blob";
    if (download) xhr.onprogress = progress; else xhr.upload.onprogress = progress;
    xhr.onerror = () => reject(annotate(new Error("NETWORK"), "POST", path));
    xhr.onload = async () => {
      const ok = xhr.status >= 200 && xhr.status < 300;
      if (ok && download) { resolve({ blob: xhr.response, header: (name) => xhr.getResponseHeader(name) }); return; }
      let data = null;
      try { data = JSON.parse(download ? await xhr.response.text() : xhr.responseText); } catch (error) { /* kein JSON */ }
      if (ok && data && typeof data === "object") { resolve(data); return; }
      reject(ok ? annotate(unexpected(xhr.status), "POST", path)
        : apiFailure(data?.error || `HTTP ${xhr.status}`, { status: xhr.status, data, method: "POST", path, date: xhr.getResponseHeader("Date") }));
    };
    xhr.send(body);
  });
}

// 1.5.3: Läuft ein Holdover-Test, bricht jeder Neustart von chronyd ihn ab – Zusatz für Rückfragen.
export function holdoverNote(ctx) {
  return ctx?.status?.holdover_active
    ? " Achtung: Gerade läuft ein Freilauf-Test. Der Neustart bricht ihn ab. Das Ergebnis bis jetzt bleibt erhalten."
    : "";
}

export function storageGet(key, fallback) {
  try { return JSON.parse(window.localStorage.getItem(key)) ?? fallback; } catch (error) { return fallback; }
}

export function storageSet(key, value) {
  try { window.localStorage.setItem(key, JSON.stringify(value)); } catch (error) { /* privat */ }
}

// --- Zwischenablage ----------------------------------------------------------
// navigator.clipboard gibt es nur in einem „sicheren Kontext“ (https oder
// localhost). Im LAN wird das Dashboard aber meist per http://<IP>:8080
// geöffnet – dann bleibt nur der alte Weg über ein verstecktes Textfeld und
// document.execCommand("copy"). Liefert true, wenn kopiert wurde; wirft nie.
export async function copyText(text) {
  const value = String(text ?? "");
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(value); return true; } catch (error) { /* weiter mit dem Fallback */ }
  }
  const area = document.createElement("textarea");
  area.value = value;
  area.setAttribute("readonly", "");
  area.setAttribute("aria-hidden", "true");
  area.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;padding:0;border:0;opacity:0;";
  const active = document.activeElement;
  document.body.append(area);
  let ok = false;
  try {
    area.focus({ preventScroll: true });
    area.select();
    area.setSelectionRange(0, value.length);
    ok = document.execCommand("copy");
  } catch (error) {
    ok = false;
  } finally {
    area.remove();
    if (active && typeof active.focus === "function") active.focus({ preventScroll: true });
  }
  return ok;
}

// Markiert den Inhalt eines Elements, damit nur noch Strg+C fehlt.
export function selectContents(node) {
  if (!node) return false;
  try {
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(node);
    selection.removeAllRanges();
    selection.addRange(range);
    return true;
  } catch (error) {
    return false;
  }
}
