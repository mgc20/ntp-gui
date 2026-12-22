// Karte „Gemeinsame Zeit“ unter System → Meine Server: Platz dieses Servers und die Server mit kleinerem Platz.
// Geändert wird erst mit „Übernehmen“, über denselben Weg wie die Einstellungen (Vorschau POST /api/settings/preview,
// Speichern POST /api/settings). Ob die Reihenfolge passt, prüft der Server (sharedtime.py). „Rückgängig“ stellt den
// Stand vor dem letzten Übernehmen wieder her.
import { el, apiGet, apiPost } from "../util.js";
import { card, badge, toast, notice, emptyState } from "../ui.js";
import { t } from "../i18n.js";
import { sameValue, settingValue } from "../settingsmerge.js";
import { confirmRestart } from "../restartwarn.js";
import { previewFile } from "./settings.js";

const MAX_PLACE = 5;
const PLACE_ID = "shared-time-place";

/** Gespeicherter Stand; null, wenn der Server die Einstellungen nicht kennt oder sie noch fehlen. */
export function storedOrder(schema) {
  const place = settingValue(schema, "shared_time_place");
  const servers = settingValue(schema, "shared_time_servers");
  return Number.isInteger(place) && Array.isArray(servers) ? { place, servers } : null;
}

/** Kleinster Platz ab min, den kein anderer Server nennt; ist keiner frei: min. */
export function freePlace(min, others) {
  const taken = new Set((others || []).filter((s) => s.id !== "self").map((s) => s.place));
  for (let place = min; place <= MAX_PLACE; place += 1) if (!taken.has(place)) return place;
  return Math.min(min, MAX_PLACE);
}

/** Entwurf mit einem weiteren Server. Passt der eigene Platz nicht dahinter, schlägt der Entwurf einen freien vor. */
export function withServer(order, peer, others) {
  const lead = (others || []).find((s) => s.id === peer.id)?.place || 1;
  const place = order.place > lead ? order.place : freePlace(lead + 1, others);
  return { place, servers: order.servers.includes(peer.time_address) ? order.servers : [...order.servers, peer.time_address] };
}

function cardState(ctx) {
  const st = ctx.uiState.sharedTime = ctx.uiState.sharedTime || {};
  return st;
}

function drop(st) {
  Object.assign(st, { draft: null, base: null, preview: null, error: null });
}

export function leaveMessage(uiState) {
  return uiState?.sharedTime?.draft ? t("setup.leave") : null;
}

export function leave(uiState) {
  if (uiState?.sharedTime) drop(uiState.sharedTime);
}

const changesOf = (order) => ({ shared_time_place: order.place, shared_time_servers: order.place > 1 ? order.servers : [] });

function edit(ctx, stored, next) {
  const st = cardState(ctx);
  if (st.busy) { ctx.rerender(); return; }   // während des Speicherns ginge die Änderung verloren
  if (!st.draft) st.base = stored;
  st.draft = sameValue(changesOf(next), changesOf(st.base)) ? null : next;
  st.preview = null;
  st.error = null;
  ctx.rerender();
}

async function preview(ctx) {
  const st = cardState(ctx);
  const asked = st.draft;
  try {
    const result = await apiPost("/api/settings/preview", { changes: changesOf(asked) });
    if (st.draft !== asked) return;
    Object.assign(st, { preview: result, error: null });
  } catch (error) {
    if (st.draft !== asked) return;
    Object.assign(st, { preview: null, error });
  }
  ctx.rerender();
}

/** wanted speichern, wenn der Server noch auf dem Stand seen ist. undo: Stand, den „Rückgängig“ wiederherstellt. */
async function apply(ctx, wanted, seen, undo) {
  const st = cardState(ctx);
  if (st.busy) return;
  if (!confirmRestart(ctx)) return;
  st.busy = true;
  try {
    const fresh = await apiGet("/api/settings");
    if (!sameValue(storedOrder(fresh), seen)) {
      drop(st);
      st.undo = null;
      ctx.put("settings", "/api/settings", fresh);
      toast(t("pages.sharedtime.changed"), "warn");
      return;
    }
    const changes = changesOf(wanted);
    const result = await apiPost("/api/settings", { changes });
    drop(st);
    st.undo = undo ? { to: seen, from: { place: changes.shared_time_place, servers: changes.shared_time_servers } } : null;
    toast(result.restart ? (result.reload_triggered ? t("setup.saved_restart") : result.reload_note) : t("setup.saved"));
    for (const note of result.warnings || []) toast(note, "warn");
    if (result.reload_triggered) ctx.watchReload();
    // Erst holen, dann zeigen: So bleibt die Karte stehen und der Fokus in ihr.
    const saved = await apiGet("/api/settings").catch(() => null);
    if (saved) ctx.put("settings", "/api/settings", saved);
    else ctx.invalidate("settings");
  } catch (error) {
    st.error = error;
    st.preview = null;
  } finally {
    st.busy = false;
    const inCard = document.activeElement?.closest?.("#shared-time") || document.activeElement === document.body;
    ctx.rerender();
    // Der gedrückte Knopf ist nach dem Speichern weg.
    if (inCard && document.activeElement === document.body) {
      (document.querySelector('[data-focus-key="shared-undo"]') || document.getElementById(PLACE_ID))?.focus({ preventScroll: true });
    }
  }
}

/** Knopf „Als Zeitquelle nutzen“ für die Kachel eines Servers; null, solange er nicht möglich ist. */
export function useButton(ctx, peer, data) {
  const stored = data.group && peer.time_address ? storedOrder(ctx.data("settings", "/api/settings", 0)) : null;
  if (!stored || ctx.readonly) return null;
  const shown = cardState(ctx).draft || stored;
  if (shown.place > 1 && shown.servers.includes(peer.time_address)) return badge(t("pages.sharedtime.in_use"), "info");
  return el("button", { type: "button", class: "button", text: t("pages.sharedtime.use"), "data-focus-key": `shared-use:${peer.id}`,
    onclick: () => {
      edit(ctx, stored, withServer(shown, peer, data.group.servers));
      const place = document.getElementById(PLACE_ID);
      place?.scrollIntoView({ block: "center" });
      place?.focus({ preventScroll: true });
    } });
}

function orderList(ctx, shown, stored, peers, disabled) {
  if (!shown.servers.length) return el("p", { class: "field-help", text: t("pages.sharedtime.list_empty") });
  return el("ul", { class: "shared-servers" }, shown.servers.map((address) => {
    const name = peers.find((p) => p.time_address === address)?.name || t("pages.sharedtime.no_entry");
    return el("li", {}, el("strong", { text: name }), el("span", { class: "mono client-sub", text: address }),
      el("button", { type: "button", class: "link", text: t("pages.sharedtime.remove"), "aria-label": t("pages.sharedtime.remove_label", { name }),
        disabled, onclick: () => edit(ctx, stored, { ...shown, servers: shown.servers.filter((a) => a !== address) }) }));
  }));
}

export function previewBox(result) {
  const files = Array.isArray(result?.files) ? result.files : [];
  const touched = files.some((file) => file.status === "changed" || file.status === "new");
  return el("div", { class: "setup-preview", "aria-live": "polite" },
    el("h3", { class: "mini-head", text: t("setup.preview_title") }),
    touched ? null : el("p", { class: "preview-none", text: t("setup.preview_none") }),
    files.map(previewFile),
    (result?.notes || []).length ? el("ul", {}, result.notes.map((note) => el("li", { text: note }))) : null);
}

/** Karte; null ohne Eintrag oder wenn die Einstellungen fehlen. */
export function sharedTimeCard(ctx, data) {
  if (!data?.group) return null;
  const schema = ctx.data("settings", "/api/settings", 0);
  if (schema === undefined && !ctx.dataError?.("settings", "/api/settings")) {
    return card(t("pages.sharedtime.title"), { id: "shared-time", help: "shared_time" }, emptyState(t("setup.loading")));
  }
  const stored = storedOrder(schema);
  if (!stored) return null;
  const st = cardState(ctx);
  const shown = st.draft || stored;
  const disabled = ctx.readonly || st.busy ? true : null;
  const select = el("select", { id: PLACE_ID, disabled, "data-focus-key": PLACE_ID },
    Array.from({ length: MAX_PLACE + 1 }, (_, place) => el("option", { value: String(place),
      text: place ? t("pages.sharedtime.place_n", { n: place }) : t("pages.sharedtime.place_off") })));
  select.value = String(shown.place);
  select.addEventListener("change", () => edit(ctx, stored, { ...shown, place: Number(select.value) }));
  return card(t("pages.sharedtime.title"), { id: "shared-time", help: "shared_time", sub: t("pages.sharedtime.sub") },
    el("div", { class: "shared-order" },
      el("div", { class: "field-head" }, el("label", { for: PLACE_ID, class: "field-label", text: t("pages.sharedtime.place") })),
      select,
      shown.place > 1 ? [el("h3", { class: "mini-head", text: t("pages.sharedtime.list") }),
        orderList(ctx, shown, stored, data.peers || [], disabled)] : null,
      shown.place && settingValue(schema, "serve_unsynced") === false
        ? el("p", { class: "server-doubt", role: "note", text: t("pages.sharedtime.serve_off") }) : null),
    st.draft ? el("p", { class: "field-help", text: t("pages.sharedtime.restart") }) : null,
    st.draft ? el("div", { class: "button-row setup-apply" },
      el("button", { type: "button", class: "button", text: t("setup.preview"), "data-focus-key": "shared-preview", onclick: () => preview(ctx) }),
      el("button", { type: "button", class: "button primary", text: t("setup.apply"), disabled, "data-focus-key": "shared-apply",
        onclick: () => apply(ctx, st.draft, st.base, true) }),
      el("button", { type: "button", class: "button", text: t("setup.discard"), onclick: () => {
        drop(st);
        ctx.rerender();
        document.getElementById(PLACE_ID)?.focus();   // der Knopf ist weg
      } })) : null,
    st.error ? notice(st.error, { compact: true }) : null,
    st.preview ? previewBox(st.preview) : null,
    st.undo && !st.draft && !ctx.readonly ? el("p", { class: "shared-undo" }, el("span", { text: t("pages.sharedtime.applied") }), " ",
      el("button", { type: "button", class: "button", text: t("pages.sharedtime.undo"), disabled, "data-focus-key": "shared-undo",
        onclick: () => apply(ctx, st.undo.to, st.undo.from, false) })) : null);
}
