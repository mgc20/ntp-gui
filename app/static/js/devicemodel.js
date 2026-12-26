// Gemeinsame Sicht auf ein Gerät: eine Zeile aus GET /api/clients/devices, egal ob es fragt, geprüft wird oder beides.
// Liste, Bild, Übersicht und Dialog holen Daten und Zustand nur hier. Rein rechnend, ohne DOM.
import { t } from "./i18n.js";
import { fmtDuration, isNum } from "./util.js";
import { deviceState, isSilent, worse, SILENT_MAX } from "./pages/clientstate.js";

export const DEVICES_KEY = "clientdevices";
export const DEVICES_URL = "/api/clients/devices";
const TTL = 15;
const WRONG = 0.5;         // Sekunden, wie bei der passiven Messung (offsetTone in clientdetail.js)
const TOLERANCE_MS = 10;   // Standard der Prüfung (app/owndevices.py)

/** „vor 3 min“, unter 5 s „gerade eben“. seconds: Alter. */
export function agoText(seconds, key = "pages.clients.ago") {
  return seconds < 5 ? t("pages.clients.just_now") : t(key, { time: fmtDuration(seconds) });
}

/** Antwort von GET /api/clients/devices; undefined, solange sie lädt (Fehler: ctx.dataError mit demselben Schlüssel). */
export function useDevices(ctx) {
  return ctx.data(DEVICES_KEY, DEVICES_URL, TTL);
}

/** Nach einer Änderung neu holen. Der bisherige Stand bleibt sichtbar, bis die Antwort da ist. */
export function refreshDevices(ctx) {
  ctx.expire?.(DEVICES_KEY);
  ctx.rerender();
}

/** Adresse der Detailseite: über die Hauptadresse, sonst über die Kennung (#/clients/geraet/<id>). Nur geprüfte Geräte
 * immer über die Kennung: Unter ihrer Adresse kann noch ein anderes Gerät in der Liste stehen („Dasselbe Gerät wie …?“). */
export function deviceHref(device) {
  return device.main && !device.id.startsWith("own:") ? `#/clients/${encodeURIComponent(device.main)}` : `#/clients/geraet/${encodeURIComponent(device.id)}`;
}

const toleranceOf = (check) => (isNum(check.tolerance_ms) && check.tolerance_ms > 0 ? check.tolerance_ms : TOLERANCE_MS) / 1000;

/** Was die regelmäßige Prüfung sagt; null ohne Befund (ausgeschaltet, noch nicht gelaufen, veraltet). */
function checkState(check) {
  if (!check) return null;
  if (check.state === "error") return "noreply";
  if (check.state === "unsynced") return "unsynced";
  if (check.state !== "ok" || !isNum(check.offset_s)) return null;
  const size = Math.abs(check.offset_s);
  return size >= WRONG ? "wrong" : size > toleranceOf(check) ? "off" : "ok";
}

const CHECK_EXTRA = { pending: "check_pending", off: "check_off", stale: "check_stale" };

/**
 * Was die Oberfläche über ein Gerät sagt.
 * state: Schlüssel aus STATES (clientstate.js); extras: Textschlüssel für Zusätze; offset: Sekunden, plus = geht vor, oder null;
 * offsetFrom: "check" | "passive" | "chrony" (laut Gerät, nicht selbst gemessen) | null; age: Sekunden seit der letzten
 * Anfrage oder null; label: Name, sonst Adresse. now: Serverzeit aus der Antwort.
 *
 * Fragt ein Gerät und wird es geprüft, gewinnt der auffälligere Befund, und die Abweichung stammt aus derselben Messung.
 */
export function deviceView(device, now) {
  const entry = device.entry || undefined;
  const client = device.chrony || undefined;
  const { check } = device;
  const seen = entry?.last_seen ?? device.last_seen;
  const mainAge = isNum(client?.ntp_last_rx) ? client.ntp_last_rx : isNum(seen) ? Math.max(0, now - seen) : null;
  // entry und chrony gehören zur Hauptadresse, device.last_seen zu allen: Fragt das Gerät inzwischen nur noch über seine
  // andere Adresse (z. B. IPv6), meldet es sich trotzdem. Der alte Messwert sagt dann nichts mehr.
  const age = isNum(device.last_seen) && mainAge !== null ? Math.min(mainAge, Math.max(0, now - device.last_seen)) : mainAge;
  const moved = isSilent(entry, client, mainAge) && !isSilent(entry, client, age);
  const passive = !moved && entry?.measurable && isNum(entry.ewma) ? entry.ewma : null;
  const checked = check?.state === "ok" && isNum(check.offset_s) ? check.offset_s : null;

  const stateWith = (chatty) => (moved ? "unknown" : deviceState({ entry, client, age, chatty }));
  let asked = entry || client || isNum(age) ? stateWith(Boolean(device.chatty)) : null;
  // Ohne laufende Messung (Eintrag verfallen) bleibt nur der Zeitpunkt der letzten Anfrage.
  if (!entry && !client && age > SILENT_MAX) asked = "silent";
  // Bei geprüften Geräten gilt deren Toleranz statt der festen Grenze.
  if (asked === "off" && check && Math.abs(passive) <= toleranceOf(check)) asked = "ok";

  const found = checkState(check);
  // Viele Geräte antworten nie auf eine Prüfung. Geht ihre Uhr nachweislich richtig, ist das kein Problem.
  // Auch dann nicht, wenn es sehr oft fragt: Es meldet sich ja.
  const ignores = found === "noreply" && (asked === "ok" || asked === "chatty" && stateWith(false) === "ok");
  const state = ignores ? asked : worse(asked, found) || "unknown";
  // Der Wert gehört zum Befund: Nur wenn allein die mitgelesene Uhr auffällt, steht deren Wert da. „Laut Gerät“ (chrony)
  // ist nicht gegen diesen Server gemessen und tritt zurück, sobald die eigene Messung denselben Zustand ergibt.
  const explained = asked === state && (check?.kind === "chrony" ? state !== "silent" : found !== state && ["wrong", "off"].includes(state));
  const useCheck = checked !== null && (passive === null || !explained);

  const extras = [];
  if (device.new) extras.push("pages.clients.extra.new");
  if (ignores) extras.push("pages.clients.extra.check_ignored");
  else if (check && !["noreply", "unsynced"].includes(state)) extras.push(`pages.clients.extra.${CHECK_EXTRA[check.state] || (found === "ok" && asked === "silent" ? "check_answers" : "checked")}`);
  if (check?.state === "ok" && check.expect_follow && check.follows === false) extras.push("pages.clients.extra.not_following");
  if (device.mute) extras.push("pages.clients.extra.muted");
  return {
    state,
    extras,
    offset: useCheck ? checked : passive,
    offsetFrom: useCheck ? (check.kind === "chrony" ? "chrony" : "check") : passive !== null ? "passive" : null,
    age,
    label: device.name || device.main || check?.address || device.id,
  };
}
