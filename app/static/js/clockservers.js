// „Meine Server“ auf der Vollbild-Uhr (/clock?servers=1): je Server Zustand und Abweichung, für den Wandmonitor.
//
// clock.js lädt diese Datei erst, wenn der Server die volle Antwort gibt, die nur Angemeldete bekommen. Die Daten kommen aus
// GET /api/peers und brauchen dort das Recht „read“. Die offene Uhr fragt nie danach. Namen landen nur per textContent im DOM.
// Nichts bewegt sich. Im verborgenen Tab ruht die Abfrage.
import { el, apiGet, fmtSeconds } from "./util.js";
import { t } from "./i18n.js";
import { serverModel, scaleModel, groupText, groupTone, SELF } from "./servermap.js";

export const REFRESH_MS = 10_000;
export const LOST_MS = 30_000;   // so lange ohne Antwort gilt der letzte Stand, danach ist alles unbekannt
const MARK = { ready: "✓", waiting: "!", unknown: "?" };
const TONE = { ready: "good", waiting: "warn", unknown: "muted" };

/** Was die Ansicht zeigt: { tone, summary, rows: [{ name, tone, mark, state, offset, over }] }. lost: Antwort zu alt. */
export function wallModel(data, lost = false) {
  const servers = serverModel(data);
  if (!data?.group || servers.length < 2) return { tone: "muted", summary: t("clock.servers.none"), rows: [] };
  const rows = scaleModel(servers).rows.map((row) => {
    const state = lost ? "unknown" : row.state;
    const known = !lost && row.offset_s !== null;
    return { name: row.name, tone: TONE[state], mark: MARK[state], state: t(`pages.servermap.state.${state}`),
      offset: row.id === SELF ? t("clock.servers.self") : known ? fmtSeconds(row.offset_s, 3, true) : t("pages.servermap.scale.missing"),
      over: known && row.over };
  });
  return lost ? { tone: "muted", summary: t("clock.servers.lost"), rows }
    : { tone: groupTone(data.group), summary: groupText(data.group).join(", "), rows };
}

export function wallList(model) {
  return el("ul", { class: "clock-servers-list", dataset: { many: model.rows.length > 6 ? "1" : "0" } }, model.rows.map((row) =>
    el("li", { "data-tone": row.tone },
      el("span", { class: "clock-servers-mark", "aria-hidden": "true", text: row.mark }),
      el("span", { class: "clock-servers-name", text: row.name }),
      el("span", { class: "clock-servers-facts" }, el("span", { text: row.state }), " ",
        el("span", { class: "clock-servers-offset", dataset: { over: row.over ? "1" : "0" },
          text: row.over ? `${row.offset} · ${t("pages.servermap.scale.over")}` : row.offset })))));
}

/** Ansicht starten. show(text, tone, list) schreibt in die Seite. Liefert { draw, stop }. */
export function start(show) {
  let timer = null;
  let data = null;
  let okAt = 0;
  let busy = false;
  let stopped = false;
  let shown = "";
  const lost = () => performance.now() - okAt > LOST_MS;
  const draw = (force = false) => {
    if (stopped) return;
    const model = data ? wallModel(data, lost()) : { tone: "muted", summary: t("clock.servers.loading"), rows: [] };
    const key = JSON.stringify(model);
    if (!force && key === shown) return;   // unverändert: nichts anfassen (E-Ink, Screenreader)
    shown = key;
    show(model.summary, model.tone, model.rows.length ? wallList(model) : null);
  };
  const load = async () => {
    clearTimeout(timer);
    if (stopped || busy || document.hidden) return;
    busy = true;
    try {
      data = await apiGet("/api/peers");
      okAt = performance.now();
    } catch (error) {
      if (error.status === 401 || error.status === 403) data = null;   // abgemeldet: nichts stehen lassen
    } finally {
      busy = false;
    }
    draw();
    clearTimeout(timer);
    if (!stopped && !document.hidden) timer = setTimeout(load, REFRESH_MS);
  };
  const onVisible = () => {
    clearTimeout(timer);
    if (document.hidden) return;
    draw();
    load();
  };
  document.addEventListener("visibilitychange", onVisible);
  draw();
  load();
  return { draw, stop: () => {
    stopped = true;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", onVisible);
  } };
}
