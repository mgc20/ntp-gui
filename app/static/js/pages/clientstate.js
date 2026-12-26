// Zustand eines Geräts in der Liste (#/clients): eine Aussage je Gerät und die Reihenfolge „Auffällige zuerst“.
// Rein rechnend, ohne DOM. Grundlage sind nur echte Werte: die passive Messung, die Client-Liste von chronyd und die
// regelmäßige Prüfung (GET /api/clients/devices, zusammengeführt in devicemodel.js). Was fehlt, heißt „Uhrzeit unbekannt“ und wird nie geschätzt.
import { isNum } from "../util.js";
import { offsetTone } from "./clientdetail.js";

// Wie app/clientinfo.py (silent_reason): Ab wann gilt ein Gerät als verstummt?
const SILENT_FACTOR = 3;
export const SILENT_MAX = 86400;
const SILENT_MIN = 120;

/** Zustände in der Reihenfolge der Liste: tone = Farbe, shape = Form (Farbe steht nie allein). */
export const STATES = {
  wrong: { rank: 0, tone: "crit", shape: "diamond" },
  silent: { rank: 1, tone: "warn", shape: "cross" },
  noreply: { rank: 2, tone: "warn", shape: "cross" },       // nur regelmäßig geprüfte Geräte
  unsynced: { rank: 3, tone: "warn", shape: "square" },     // ebenso: antwortet, hat selbst keine gültige Zeit
  chatty: { rank: 4, tone: "warn", shape: "square" },
  off: { rank: 5, tone: "warn", shape: "square" },
  ok: { rank: 6, tone: "good", shape: "circle" },
  unknown: { rank: 7, tone: "muted", shape: "ring" },
};

function expectedInterval(entry, client) {
  if (isNum(entry?.interval) && entry.interval > 0) return entry.interval;
  if (Number.isInteger(entry?.poll) && entry.poll >= 4 && entry.poll <= 17) return 2 ** entry.poll;
  // chronyd nennt den Abstand als Zweierpotenz; 127 heißt „noch unbekannt“.
  if (isNum(client?.ntp_interval) && client.ntp_interval >= 0 && client.ntp_interval <= 17) return 2 ** client.ntp_interval;
  return null;
}

/** Fragt das Gerät länger nicht mehr, als sein Abstand erwarten lässt? age: Sekunden seit der letzten Anfrage. */
export function isSilent(entry, client, age) {
  if (!isNum(age) || Math.max(entry?.requests || 0, client?.ntp_packets || 0) < 2) return false;
  if (age > SILENT_MAX) return true;
  const expected = expectedInterval(entry, client);
  return expected !== null && age > Math.max(SILENT_FACTOR * expected, SILENT_MIN);
}

/** Schlüssel aus STATES. chatty: Fragt laut Netzüberblick auffällig oft. */
export function deviceState({ entry, client, age, chatty = false }) {
  if (isSilent(entry, client, age)) return "silent";
  const measured = Boolean(entry?.measurable) && isNum(entry.ewma);
  if (measured && (entry.state === "falsche Uhr" || offsetTone(entry.ewma) === "crit")) return "wrong";
  if (chatty) return "chatty";
  if (!measured) return "unknown";
  return offsetTone(entry.ewma) === "good" ? "ok" : "off";
}

/** Der auffälligere von zwei Zuständen; null heißt „kein Befund“. */
export function worse(a, b) {
  if (!a || !b) return a || b;
  return STATES[a].rank <= STATES[b].rank ? a : b;
}

/** Meldet sich nicht: fragt nicht mehr oder antwortet nicht auf die Prüfung. */
export const isQuiet = (state) => state === "silent" || state === "noreply";

/** Auffällige zuerst; darin große Abweichung vor kleiner, sonst zuletzt gesehene zuerst. */
export function byNotice(a, b) {
  return STATES[a.state].rank - STATES[b.state].rank
    || (a.state === "wrong" || a.state === "off" ? Math.abs(b.offset ?? 0) - Math.abs(a.offset ?? 0) : 0)
    || (a.age ?? 1e12) - (b.age ?? 1e12);
}
