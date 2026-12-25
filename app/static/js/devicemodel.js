// Gemeinsame Sicht auf ein Gerät: eine Zeile aus GET /api/clients/devices, egal ob es fragt, geprüft wird oder beides.
// Liste, Bild, Übersicht und Dialog holen Daten und Zustand nur hier. Rein rechnend, ohne DOM.
import { isNum } from "./util.js";
import { deviceState } from "./pages/clientstate.js";

const KEY = "clientdevices";
const URL = "/api/clients/devices";
const TTL = 15;

/** Antwort von GET /api/clients/devices; undefined, solange sie lädt (Fehler: ctx.dataError mit demselben Schlüssel). */
export function useDevices(ctx) {
  return ctx.data(KEY, URL, TTL);
}

/** Nach einer Änderung neu holen. Der bisherige Stand bleibt sichtbar, bis die Antwort da ist. */
export function refreshDevices(ctx) {
  ctx.expire?.(KEY);
  ctx.rerender();
}

/** Adresse der Detailseite: über die Hauptadresse, sonst über die Kennung (#/clients/geraet/<id>). */
export function deviceHref(device) {
  return device.main ? `#/clients/${encodeURIComponent(device.main)}` : `#/clients/geraet/${encodeURIComponent(device.id)}`;
}

/**
 * Was die Oberfläche über ein Gerät sagt.
 * state: Schlüssel aus STATES (clientstate.js); extras: Textschlüssel für Zusätze; offset: Sekunden, plus = geht vor, oder null;
 * offsetFrom: "check" | "passive" | "chrony" (laut Gerät, nicht selbst gemessen) | null; age: Sekunden seit der letzten
 * Anfrage oder null; label: Name, sonst Adresse. now: Serverzeit aus der Antwort.
 */
export function deviceView(device, now) {
  const entry = device.entry || undefined;
  const client = device.chrony || undefined;
  const seen = entry?.last_seen ?? device.last_seen;
  const age = isNum(client?.ntp_last_rx) ? client.ntp_last_rx : isNum(seen) ? Math.max(0, now - seen) : null;
  const passive = entry?.measurable && isNum(entry.ewma) ? entry.ewma : null;
  const checked = device.check?.state === "ok" && isNum(device.check.offset_s) ? device.check.offset_s : null;
  return {
    state: deviceState({ entry, client, age, chatty: Boolean(device.chatty) }),
    extras: [],
    offset: checked ?? passive,
    offsetFrom: checked !== null ? (device.check.kind === "chrony" ? "chrony" : "check") : passive !== null ? "passive" : null,
    age,
    label: device.name || device.main || device.check?.address || device.id,
  };
}
