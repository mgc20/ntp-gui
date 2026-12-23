// Karte „Einstellungen vergleichen“ unter System → Meine Server. Gelesen wird nur auf Klick (POST /api/peers/compare),
// der Server gibt nur eine feste Liste von Schwellen, Anzeige- und Auswahlwerten heraus. Übernommen wird einzeln, über
// denselben Weg wie die Einstellungen: Vorschau (POST /api/settings/preview), Speichern (POST /api/settings) und
// „Rückgängig“. Beim anderen Server ändert sich nie etwas.
import { el, apiGet, apiPost, fmtNumber } from "../util.js";
import { card, badge, toast, notice, emptyState, infoButton } from "../ui.js";
import { t } from "../i18n.js";
import { sameValue, settingValue } from "../settingsmerge.js";
import { confirmRestart } from "../restartwarn.js";
import { previewBox } from "./sharedtime.js";

const CARD_ID = "peer-compare";

const fieldOf = (schema, key) => (Array.isArray(schema?.fields) ? schema.fields : []).find((field) => field.key === key);

/** Wert für Menschen: Beschriftung der Auswahl, sonst Zahl mit Einheit. */
export function valueText(field, value) {
  if (value === null || value === undefined) return "–";
  const option = (field?.options || []).find((o) => o.value === value);
  if (option) return option.label;
  if (typeof value === "boolean") return t(value ? "pages.compare.on" : "pages.compare.off");
  const text = typeof value === "number" ? fmtNumber(value, 6, { group: false }) : String(value);
  return field?.unit ? `${text} ${field.unit}` : text;
}

/** Zeilen mit dem Stand von jetzt: Nach dem Übernehmen zählt der gespeicherte Wert, nicht der von der Abfrage. */
export function currentRows(schema, rows) {
  return (rows || []).filter((row) => fieldOf(schema, row.key)).map((row) => {
    const own = settingValue(schema, row.key);
    const known = row.state === "same" || row.state === "differs";
    return { ...row, own, state: known ? (sameValue(own, row.other) ? "same" : "differs") : row.state };
  });
}

/** Vergleich mit einem Server starten. */
async function load(ctx, peer) {
  const st = ctx.uiState.peerCompare = { id: peer.id, name: peer.name, loading: true, result: null, error: null, preview: null, undo: {}, busy: false };
  ctx.rerender();
  try {
    ctx.invalidate("settings");
    const result = await apiPost("/api/peers/compare", { id: peer.id }, { timeout: 20000 });
    Object.assign(st, { loading: false, result });
  } catch (error) {
    Object.assign(st, { loading: false, error });
  }
  if (ctx.uiState.peerCompare !== st) return;
  ctx.rerender();
  ctx.afterRender(() => document.getElementById(CARD_ID)?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
}

/** Knopf für die Kachel; null ohne Schreibrecht. */
export function compareButton(ctx, peer) {
  if (ctx.readonly) return null;
  return el("button", { type: "button", class: "button", text: t("pages.compare.button"), "data-focus-key": `peer-compare:${peer.id}`,
    disabled: ctx.uiState.peerCompare?.loading ? true : null, onclick: () => load(ctx, peer) });
}

async function preview(ctx, st, row) {
  try {
    const result = await apiPost("/api/settings/preview", { changes: { [row.key]: row.other } });
    st.preview = { key: row.key, result };
    st.error = null;
  } catch (error) {
    Object.assign(st, { preview: null, error });
  }
  ctx.rerender();
}

/** body speichern, wenn hier noch der Wert seen gilt. applied: übernommener Wert, für den „Rückgängig“ gilt; ohne ihn kein Rückweg. */
async function store(ctx, st, field, body, seen, applied) {
  if (st.busy) return;
  if (field.restart === "services" && !confirmRestart(ctx)) return;
  st.busy = true;
  try {
    const fresh = await apiGet("/api/settings");
    const now = fieldOf(fresh, field.key);
    if (!sameValue(now?.value, seen)) {
      delete st.undo[field.key];
      st.preview = null;
      ctx.put("settings", "/api/settings", fresh);
      toast(t("pages.compare.changed"), "warn");
      return;
    }
    const result = await apiPost("/api/settings", body);
    st.preview = null;
    st.error = null;
    if (applied !== undefined) {
      st.undo[field.key] = { applied, body: now.source === "default" ? { changes: {}, defaults: [field.key] } : { changes: { [field.key]: seen } } };
    }
    else delete st.undo[field.key];
    toast(result.restart ? (result.reload_triggered ? t("setup.saved_restart") : result.reload_note) : t("setup.saved"));
    for (const note of result.warnings || []) toast(note, "warn");
    if (result.reload_triggered) ctx.watchReload();
    const saved = await apiGet("/api/settings").catch(() => null);
    if (saved) ctx.put("settings", "/api/settings", saved);
    else ctx.invalidate("settings");
  } catch (error) {
    st.error = error;
    st.preview = null;
  } finally {
    st.busy = false;
    ctx.rerender();
    if (document.activeElement === document.body) document.getElementById(`${CARD_ID}-${field.key}`)?.focus({ preventScroll: true });
  }
}

/** Rückweg nur, solange hier der übernommene Wert gilt: Danach anderswo Geändertes bleibt. */
export function undoOf(st, row) {
  const undo = st.undo[row.key];
  return undo && sameValue(undo.applied, row.own) ? undo : null;
}

function actions(ctx, st, field, row) {
  const disabled = ctx.readonly || st.busy ? true : null;
  const undo = undoOf(st, row);
  if (undo) {
    return el("button", { type: "button", class: "button", text: t("pages.compare.undo"), disabled, "data-focus-key": `compare-undo:${row.key}`,
      "aria-label": `${field.label}: ${t("pages.compare.undo")}`, onclick: () => store(ctx, st, field, undo.body, row.own) });
  }
  if (row.state !== "differs") return badge(t(`pages.compare.state.${row.state}`), row.state === "invalid" ? "warn" : "muted");
  return el("div", { class: "button-row" },
    el("button", { type: "button", class: "button", text: t("setup.preview"), "data-focus-key": `compare-preview:${row.key}`,
      "aria-label": `${field.label}: ${t("setup.preview")}`, onclick: () => preview(ctx, st, row) }),
    el("button", { type: "button", class: "button primary", text: t("setup.apply"), disabled, "data-focus-key": `compare-apply:${row.key}`,
      "aria-label": `${field.label}: ${t("setup.apply")}`,
      onclick: () => store(ctx, st, field, { changes: { [row.key]: row.other } }, row.own, row.other) }));
}

function table(ctx, st, schema) {
  const rows = currentRows(schema, st.result.rows);
  const shown = rows.filter((row) => row.state !== "same" || undoOf(st, row));
  const same = rows.length - shown.length;
  return [
    shown.length ? el("table", { class: "mini-table compare-table" },
      el("thead", {}, el("tr", {}, ["setting", "here", "there", "action"].map((key) =>
        el("th", { scope: "col", text: key === "there" ? st.name : t(`pages.compare.${key}`) })))),
      el("tbody", {}, shown.map((row) => {
        const field = fieldOf(schema, row.key);
        return el("tr", { id: `${CARD_ID}-${row.key}`, tabindex: "-1" },
          el("th", { scope: "row", text: field.label }),
          el("td", { "data-label": t("pages.compare.here"), text: valueText(field, row.own) }),
          el("td", { "data-label": st.name, text: valueText(field, row.other) }),
          el("td", {}, actions(ctx, st, field, row)));
      }))) : null,
    el("p", { class: "field-help", text: shown.length ? t("pages.compare.same", { n: same, total: rows.length })
      : t("pages.compare.all_same", { total: rows.length }) }),
  ];
}

/** Karte; null, solange niemand verglichen hat. */
export function compareCard(ctx) {
  const st = ctx.uiState.peerCompare;
  if (!st) return null;
  const schema = ctx.data("settings", "/api/settings", 0);
  const failed = st.result && !st.result.ok ? st.result : null;
  const unread = st.result?.ok && !schema ? ctx.dataError?.("settings", "/api/settings") : null;
  return card(t("pages.compare.title"), { id: CARD_ID, help: "instances_compare", sub: t("pages.compare.sub", { name: st.name }),
    actions: el("button", { type: "button", class: "button", text: t("pages.compare.close"), onclick: () => {
      ctx.uiState.peerCompare = null;
      ctx.rerender();
      document.querySelector(`[data-focus-key="peer-compare:${CSS.escape(st.id)}"]`)?.focus();
    } }) },
  st.loading || (st.result?.ok && !schema && !unread) ? emptyState(t("pages.compare.loading")) : null,
  failed ? el("div", { role: "alert" },
    el("p", { class: "field-error" }, el("span", { text: failed.error === "scope" ? t("pages.compare.need_read")
      : failed.error === "key" ? t("pages.compare.key_rejected") : failed.message }), " ",
    failed.error === "scope" ? infoButton("instances_key", t("pages.instances.editor.key")) : null)) : null,
  unread ? notice(unread, { compact: true }) : null,
  st.error ? notice(st.error, { compact: true }) : null,
  st.result?.ok && schema ? table(ctx, st, schema) : null,
  st.preview ? previewBox(st.preview.result) : null);
}
