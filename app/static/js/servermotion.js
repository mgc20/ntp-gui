// Bewegung auf „Meine Server“: Puls auf der Skizze und Ausschlag der Pendel – nur nach einer wirklich neuen Messung.
//
//   createMotion()   merkt sich je Server die zuletzt gesehene Messung und nennt, was seitdem neu ist
//   pulse()          lässt die Linien dieser Server einmal aufleuchten
//   stopMotion()     beendet alles sofort (Tab verborgen)
// Der erste Stand ist nur der Vergleichswert. Bei „weniger Bewegung“ und im verborgenen Tab bewegt sich nichts, auch
// nicht nachträglich. Kein Zeitgeber: Die Bewegung läuft per CSS einmal ab und räumt sich danach selbst weg.
import { svgEl, isNum } from "./util.js";

const SELF = "self";
const PULSE_MS = 1200;   // wie map-pulse in app.css

/** Bewegung unerwünscht: „weniger Bewegung“ im System oder Tab verborgen. */
export function isCalm() {
  return document.hidden === true || window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches === true;
}

export function createMotion() {
  const answers = new Map();   // Eintrag → Zeitpunkt der letzten gültigen Antwort
  let own = null;              // gewählte Zeitquelle dieses Servers: { name, rx }
  return {
    lit: new Map(),            // Linie → Beginn ihres letzten Pulses (performance.now())
    angles: new Map(),         // Eintrag → zuletzt gezeichneter Ausschlag des Pendels
    /** GET /api/peers: Einträge, die seit dem letzten Aufruf eine neue gültige Antwort haben. */
    peers(data) {
      const fresh = [];
      const list = data?.peers || [];
      for (const peer of list) {
        const at = isNum(peer.status?.last_ok) ? peer.status.last_ok : null;
        if (answers.has(peer.id) && at !== null && at !== answers.get(peer.id)) fresh.push(peer.id);
        answers.set(peer.id, at);
      }
      for (const known of [...answers.keys()]) {
        if (list.some((peer) => peer.id === known)) continue;
        answers.delete(known);
        this.angles.delete(known);
      }
      return fresh;
    },
    /**
     * GET /api/status: „self“, wenn die gewählte Quelle seit dem letzten Aufruf neu gemessen hat. Beleg ist nur ein
     * zurückgesprungenes „LastRx“ derselben Quelle; ein Wechsel der Quelle zählt nicht.
     */
    own(status) {
      const source = (status?.sources || []).find((s) => s.state === "*");
      const now = source ? { name: source.name, rx: isNum(source.last_rx) ? source.last_rx : null } : null;
      const fresh = Boolean(own && now && own.name === now.name && own.rx !== null && now.rx !== null && now.rx < own.rx);
      own = now;
      return fresh ? [SELF] : [];
    },
  };
}

/**
 * Linien der genannten Server einmal aufleuchten lassen. lit (createMotion) merkt sich den Beginn: Wird die Karte mitten
 * im Puls neu gezeichnet, läuft derselbe Puls weiter statt zu verschwinden oder neu zu beginnen.
 */
export function pulse(root, ids, lit = new Map()) {
  if (isCalm()) { lit.clear(); return; }
  const now = performance.now();
  for (const id of ids) lit.set(id, now);
  for (const [id, begun] of [...lit]) if (now - begun >= PULSE_MS) lit.delete(id);
  if (!root || !lit.size) return;
  for (const link of root.querySelectorAll("[data-link]")) {
    const begun = lit.get(link.dataset.link);
    if (begun === undefined) continue;
    link.parentNode.querySelector(`[data-pulse="${CSS.escape(link.dataset.link)}"]`)?.remove();
    const light = svgEl("path", { d: link.getAttribute("d"), class: "map-pulse", pathLength: 1, "data-pulse": link.dataset.link,
      "data-begun": begun });
    if (begun < now) light.style.setProperty("animation-delay", `${Math.round(begun - now)}ms`);
    light.addEventListener("animationend", () => light.remove());
    link.after(light);
  }
}

/** Ein Pendel vom vorigen Ausschlag aus einpendeln lassen (Winkel in Grad, relativ zur neuen Stellung). */
export function swing(arm, from) {
  arm.style.setProperty("--from", `${from}deg`);
  arm.classList.add("is-moving");
  arm.addEventListener("animationend", () => arm.classList.remove("is-moving"));
}

/** Laufende Bewegung sofort beenden. */
export function stopMotion(root) {
  for (const light of root?.querySelectorAll(".map-pulse") || []) light.remove();
  for (const arm of root?.querySelectorAll(".is-moving") || []) arm.classList.remove("is-moving");
}
