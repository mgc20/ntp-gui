// Zustand im Browser-Tab (1.13): Favicon-Ampel und Zähler im Fenstertitel.
// Ohne DOM und ohne Importe – app.js und clock.js geben Speicher, Uhr und die Setzer hinein (in Node getestet).
//
// Das Symbol ist ein data:-SVG (CSP: img-src 'self' data:), es entsteht im Browser, nichts geht ins Netz.
// Die Zustände unterscheiden sich nicht nur in der Farbe, sondern auch in der Form des Zeichens unten rechts:
//   good    – grüner Punkt
//   warn    – gelbes Dreieck
//   crit    – roter Punkt mit Ausrufezeichen
//   offline – grauer, durchgestrichener Ring („keine Verbindung zum Server“)

/** Schalter „Zustand im Browser-Tab“ (System → Einstellungen → Dashboard & Zugang), nur im Browser (localStorage). Standard an. */
export const STORAGE_KEY = "ntp-gui-tab-state";
/** Ereignis, mit dem die Einstellungsseite den geänderten Schalter meldet. */
export const CHANGE_EVENT = "ntp-gui-tab-state";
/**
 * Entprellung: Erst wenn seit der letzten Antwort so viel Zeit vergangen ist und mindestens zwei Abfragen in Folge
 * gescheitert sind, gilt der Server als nicht erreichbar – dieselbe Frist wie das Band „keine Verbindung seit …“ der
 * Vollbild-Uhr (clockkit.js STALE_MS). Eine einzelne verlorene Abfrage ändert also nichts. Gemessen wird auf der
 * monotonen Uhr (performance.now), damit ein Sprung der Geräteuhr die Frist weder verlängert noch verkürzt.
 */
export const OFFLINE_AFTER_MS = 10_000;
export const OFFLINE_AFTER_FAILURES = 2;
export const TONES = ["good", "warn", "crit", "offline"];

// Uhrsymbol wie das statische Favicon (index.html, clock.html), etwas nach links oben gerückt.
const CLOCK = "<circle cx='10' cy='10' r='8' fill='none' stroke='#4493f8' stroke-width='2'/>"
  + "<path d='M10 5.5v4.5l3 1.8' fill='none' stroke='#4493f8' stroke-width='2' stroke-linecap='round'/>";
// Weißer Rand um das Zeichen, damit es auf hellen und dunklen Tab-Leisten absetzt.
const RING = "stroke='#ffffff' stroke-width='1.5'";
const MARKS = {
  good: `<circle cx='17' cy='17' r='6' fill='#1a7f37' ${RING}/>`,
  warn: `<path d='M17.5 11L23.5 22.5H11.5z' fill='#d29922' ${RING} stroke-linejoin='round'/>`,
  crit: `<circle cx='17' cy='17' r='6.25' fill='#cf222e' ${RING}/>`
    + "<path d='M17 13.3v4.4' stroke='#ffffff' stroke-width='2' stroke-linecap='round'/>"
    + "<circle cx='17' cy='20.5' r='1.1' fill='#ffffff'/>",
  offline: "<circle cx='17' cy='17' r='5.5' fill='#ffffff' stroke='#6e7781' stroke-width='2'/>"
    + "<path d='M13.1 20.9l7.8-7.8' stroke='#6e7781' stroke-width='2' stroke-linecap='round'/>",
};

/** SVG-Quelltext des Symbols für einen Zustand (unbekannter Zustand: null). */
export function faviconSvg(tone) {
  const mark = MARKS[tone];
  if (!mark) return null;
  return `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'>${CLOCK}${mark}</svg>`;
}

/** data:-Adresse des Symbols für link[rel=icon] (unbekannter Zustand: null). */
export function faviconHref(tone) {
  const svg = faviconSvg(tone);
  return svg ? `data:image/svg+xml,${encodeURIComponent(svg)}` : null;
}

/**
 * Fenstertitel mit Vorsilbe: „(2) Übersicht · ntp-gui“, ohne Verbindung „⚠ Keine Verbindung · Übersicht · ntp-gui“.
 * count = Zahl der Warnungen und kritischen Hinweise (wie das Abzeichen an „Übersicht“); 0 ergibt keine Vorsilbe.
 */
export function tabTitle(base, { tone = null, count = 0, offlineText = "Keine Verbindung" } = {}) {
  const text = String(base ?? "");
  if (tone === "offline") return `⚠ ${offlineText} · ${text}`;
  const n = Number.isFinite(count) ? Math.max(0, Math.floor(count)) : 0;
  return n ? `(${n}) ${text}` : text;
}

/** Schalterwert aus dem Speicher: alles außer ausdrücklich false gilt als an. */
export function enabledFrom(stored) {
  return stored !== false;
}

/** Monotone Uhr in ms; ohne performance (sehr alte Umgebungen) die Geräteuhr. */
export function monotonicNow() {
  const perf = globalThis.performance;
  return typeof perf?.now === "function" ? perf.now() : Date.now();
}

/**
 * Steuerung mit Entprellung. Optionen:
 *   enabled()        – Schalter (wird bei jedem apply gefragt)
 *   setIcon(href)    – setzt link[rel=icon]; nur bei geändertem href aufgerufen
 *   setTitle(text)   – setzt document.title (weglassen: Titel bleibt unberührt, z. B. /clock)
 *   staticHref       – das statische Symbol aus dem HTML (Schalter aus, noch kein Zustand)
 *   offlineText()    – „Keine Verbindung“ in der Sprache des Dashboards
 *   counter          – false: nie eine Zahl im Titel (Vollbild-Uhr)
 *   now()            – monotone Uhr in ms (Standard performance.now; Tests geben eine eigene hinein)
 * Aufrufe: ok(tone, count) nach jeder erfolgreichen Abfrage, fail() nach jeder gescheiterten, offline() wenn der
 * Aufrufer selbst schon entprellt hat, base(text) bei neuem Seitentitel, apply() nach Umschalten des Schalters.
 * Symbol und Titel werden nur gesetzt, wenn sie sich ändern.
 */
export function createTabState({ enabled = () => true, setIcon = () => {}, setTitle = null, staticHref = null,
  offlineText = () => "Keine Verbindung", counter = true, now = monotonicNow } = {}) {
  const st = { tone: null, count: 0, lastOk: now(), failures: 0, offline: false, base: null, href: null, title: null };

  function current() {
    if (st.offline) return "offline";
    return TONES.includes(st.tone) ? st.tone : null;
  }

  function apply() {
    const on = Boolean(enabled());
    const tone = on ? current() : null;
    const href = (tone && faviconHref(tone)) || staticHref;
    if (href && href !== st.href) {
      st.href = href;
      setIcon(href);
    }
    if (setTitle && st.base !== null) {
      const title = on ? tabTitle(st.base, { tone, count: counter ? st.count : 0, offlineText: offlineText() }) : st.base;
      if (title !== st.title) {
        st.title = title;
        setTitle(title);
      }
    }
  }

  return {
    ok(tone, count = 0) {
      st.lastOk = now();
      st.failures = 0;
      st.offline = false;
      st.tone = tone;
      st.count = count;
      apply();
    },
    fail() {
      st.failures += 1;
      if (!st.offline && st.failures >= OFFLINE_AFTER_FAILURES && now() - st.lastOk >= OFFLINE_AFTER_MS) {
        st.offline = true;
        apply();
      }
    },
    offline() {
      st.offline = true;
      apply();
    },
    forget() {
      st.tone = null;
      st.count = 0;
      st.offline = false;
      apply();
    },
    base(text) {
      st.base = String(text ?? "");
      st.title = null; // neu setzen, auch wenn der Text gleich bleibt
      apply();
    },
    apply,
    get state() { return { tone: current(), count: st.count, href: st.href, title: st.title }; },
  };
}
