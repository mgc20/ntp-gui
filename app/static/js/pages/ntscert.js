// Einstellungen → Quellen → NTS: „Zertifikat für NTS“ (1.21). Zwei Wege nebeneinander: selbst erzeugen (eigene kleine
// Zertifizierungsstelle) oder ein vorhandenes Zertifikat aus einem eingehängten Ordner nutzen.
//
// GET /api/nts/certificate nennt Quelle und Zustand, GET /api/nts/found das letzte Suchergebnis (Recht admin). Geändert
// wird nur auf Knopfdruck; „neu ausstellen“ und „nicht mehr selbst erzeugen“ fragen vorher nach. Suchen und neu
// ausstellen laufen im Hintergrund: Die Seite fragt alle 2 s nach, höchstens 60 s, und zeichnet nur diesen Block neu.
// Über http steht statt des Fingerabdrucks der Weg, ihn auf dem Server selbst zu holen: Wer die Seite unterwegs ändern
// kann, ändert auch den Fingerabdruck.
import { el, rich, apiGet, apiPost, fmtDate, isNum, serverTime } from "../util.js";
import { copyButton, emptyState, infoButton, loadingOr, toast } from "../ui.js";
import { captureFocus, restoreFocus } from "../focus.js";
import { confirmRestart } from "../restartwarn.js";
import { t, has } from "../i18n.js";
import { route } from "../routes.js";

export const CERT_URL = "/api/nts/certificate";
export const FOUND_URL = "/api/nts/found";
export const CA_URL = "/api/nts/ca.crt";
export const CA_FILE = "ntp-gui-ca.crt";
const BLOCK_ID = "s-nts-zertifikat";
const POLL_MS = 2000;
const POLL_LIMIT_MS = 60000;
const SLOW_POLL_MS = 30000;
const CA_SOON_DAYS = 365;
const OPEN_STATES = ["waiting_clock", "creating", "error"];   // ändern sich ohne Zutun der Seite
const CA_LOST = ["ca_untrusted", "ca_broken", "ca_missing"];

let timer = null;

const day = (unix) => fmtDate(unix, { time: false });
const plainHttp = () => window.location.protocol === "http:";

/** Satz und Ton zum Zustand der eigenen Stelle; null bei jeder anderen Quelle. */
export function stateLine(cert) {
  if (cert?.source !== "own") return null;
  switch (cert.state) {
    case "ok": return { tone: "good", text: isNum(cert.not_after) && isNum(cert.renew_at)
      ? t("nts_cert.state.ok", { date: day(cert.not_after), renew: day(cert.renew_at) }) : t("nts_cert.state.ok_plain") };
    case "waiting_clock": return cert.reason === "no_source" ? { tone: "warn", text: t("nts_cert.state.waiting_no_source") }
      : { tone: "muted", text: t("nts_cert.state.waiting_clock") };
    case "creating": return { tone: "muted", text: t("nts_cert.state.creating") };
    case "name_changed": return { tone: "warn", text: t("nts_cert.state.name_changed", { old: (cert.names || [])[0] || "–" }) };
    case "name_missing": return { tone: "warn", text: t("nts_cert.state.name_missing") };
    case "error": {
      const key = `nts_cert.error.${cert.reason}`;
      return { tone: "crit", text: t(has(key) ? key : "nts_cert.error.failed") };
    }
    default: return { tone: "muted", text: t("nts_cert.state.off") };
  }
}

/** Warum ein Zertifikat aus Dateien vorgeht und sich hier keines erzeugen lässt; null, wenn nichts sperrt. */
export function fixedText(cert) {
  switch (cert?.fixed) {
    case "env": return t("nts_cert.state.fixed_env");
    case "config": return t("nts_cert.state.fixed_config");
    case "locked": return t("nts_cert.state.fixed_locked");
    default: return null;
  }
}

/** Satz zu einem Fund der Suche. */
export function reasonText(item, name) {
  if (item.reason === "name_mismatch" && !name) return t("nts_cert.reason.name_unknown");
  const key = `nts_cert.reason.${item.reason}`;
  return has(key) ? t(key, { name }) : t("nts_cert.reason.unreadable");
}

/** Satz zu einer abgelehnten Aktion: der feste Grund des Servers, sonst seine Meldung. */
export function failText(error) {
  const key = `nts_cert.fail.${error?.reason}`;
  if (error?.reason && has(key)) return t(key);
  if (error?.code === "RATE_LIMITED") return t("nts_cert.fail.rate_limited");
  const field = Object.values(error?.fields || {})[0];
  return field || error?.message || t("nts_cert.fail.other");
}

function command(text) {
  const pre = el("pre", { class: "code", text });
  return el("div", { class: "snippet" }, el("div", { class: "snippet-head" }, el("span"), copyButton(text, pre)), pre);
}

/** Über http: Fingerabdruck auf dem Server und auf dem Gerät holen und vergleichen. path: Ort der Datei auf dem Gerät. */
export function fingerprintCheck(path = CA_FILE) {
  return el("div", { class: "ntscert-compare" },
    el("p", { class: "ntscert-note", "data-tone": "warn", text: t("nts_cert.http.text") }),
    el("p", { class: "field-help", text: t("nts_cert.http.server") }),
    command(`docker exec ntp-gui openssl x509 -noout -fingerprint -sha256 -in /run/ntp-gui/${CA_FILE}`),
    el("p", { class: "field-help", text: t("nts_cert.http.device") }),
    command(`openssl x509 -noout -fingerprint -sha256 -in ${path}`));
}

// Rückfrage als Dialog; ohne showModal (Safari vor 15.4) die des Browsers.
function ask(title, text, button) {
  const dialog = el("dialog", { class: "preview-dialog ntscert-dialog", "aria-labelledby": "ntscert-ask-title", "aria-describedby": "ntscert-ask-text" });
  if (typeof dialog.showModal !== "function") return Promise.resolve(window.confirm(`${title}\n\n${text}`));
  return new Promise((resolve) => {
    let yes = false;
    const cancel = el("button", { type: "button", class: "button", text: t("nts_cert.cancel"), onclick: () => dialog.close() });
    dialog.append(el("div", { class: "preview-head" }, el("h2", { id: "ntscert-ask-title", text: title })),
      el("p", { id: "ntscert-ask-text", text }),
      el("div", { class: "preview-actions" }, cancel,
        el("button", { type: "button", class: "button device-danger", text: button, onclick: () => { yes = true; dialog.close(); } })));
    dialog.addEventListener("close", () => { dialog.remove(); resolve(yes); });
    document.body.append(dialog);
    dialog.showModal();
    cancel.focus();
  });
}

/** Beim Verlassen der Seite: nichts Nachgefragtes behalten, der Name im Feld bleibt. */
export function forget(ui) {
  if (ui?.ntscert) ui.ntscert = { name: ui.ntscert.name };
}

/** Der Block. opts: { readonly, name, port, saved } aus den Einstellungen; saved: gespeicherter Stand der NTS-Felder als Text. */
export function certBlock(ctx, opts) {
  const ui = ctx.uiState;
  const st = ui.ntscert = ui.ntscert || {};
  const box = el("div", { class: "ntscert", id: BLOCK_ID, tabindex: "-1", role: "group", "aria-label": t("nts_cert.title") });
  // Beim Betreten der Seite und nach einer Änderung der NTS-Felder neu fragen; bis zur Antwort bleibt das Bisherige stehen.
  if (st.saved !== opts.saved) {
    if (st.saved !== undefined) st.until = Date.now() + POLL_LIMIT_MS;
    st.saved = opts.saved;
    st.cert = null;
    st.found = null;
    ctx.expire("nts-cert");
    ctx.expire("nts-found");
  }
  const cachedCert = ctx.data("nts-cert", CERT_URL, 0);
  const locked = opts.readonly || (st.cert || cachedCert)?.readonly === true;
  // Ohne Recht „admin“ antwortet die Suche mit 403: Dann gibt es hier auch nichts zu ändern.
  const cachedFound = locked ? null : ctx.data("nts-found", FOUND_URL, 0);
  const foundError = locked ? null : ctx.dataError("nts-found", FOUND_URL);
  const viewOnly = locked || foundError?.status === 401 || foundError?.status === 403;
  const canEdit = !viewOnly && Boolean(cachedFound || foundError);   // solange das Recht unbekannt ist, keine Knöpfe

  const cert = () => st.cert || cachedCert;
  const found = () => st.found || cachedFound || null;
  const shownName = (c) => String(st.name ?? (c?.name || opts.name || ""));
  const busy = () => Boolean(st.busy || st.scan || st.replace);

  const snapshot = () => JSON.stringify([st.cert, st.found, st.scan, st.replace, st.note, st.busy]);
  let drawn = "";
  const nowhere = () => !document.activeElement || document.activeElement === document.body;
  const draw = () => {
    drawn = snapshot();
    const focus = captureFocus(box, document.activeElement) || (nowhere() ? st.focus : null);
    box.replaceChildren(...content().filter(Boolean));
    restoreFocus(box, focus, document.activeElement, document.body);
    // Der Knopf ist während der Arbeit aus und nimmt keinen Fokus an: merken und danach zurückgeben.
    st.focus = focus && nowhere() ? focus : null;
  };

  // --- Nachfragen ------------------------------------------------------------------------------
  function schedule() {
    clearTimeout(timer);
    timer = null;
    const fast = st.scan || st.replace || (st.until || 0) > Date.now();
    if (!fast && !(cert()?.source === "own" && OPEN_STATES.includes(cert().state))) return;
    timer = setTimeout(tick, fast ? POLL_MS : SLOW_POLL_MS);
  }
  async function tick() {
    if (!box.isConnected || ui.ntscert !== st) return;   // neu gezeichnet oder Seite verlassen: der neue Block fragt selbst
    if (document.hidden) { schedule(); return; }
    try {
      if (st.scan) {
        const result = await apiGet(FOUND_URL);
        if (st.scan && result.scanned !== st.scan.before && isNum(result.scanned)) { st.found = result; st.scan = null; }
      } else {
        const result = await apiGet(CERT_URL);
        st.cert = result;
        if (st.replace) replaced(result);
      }
    } catch (error) { /* chronyd oder das Dashboard starten gerade neu: nächster Takt */ }
    if (st.scan && Date.now() > st.scan.until) { st.scan = null; st.note = { at: "found", tone: "warn", text: t("nts_cert.found.slow") }; }
    if (st.replace && Date.now() > st.replace.until) { st.replace = null; st.note = { at: "own", tone: "warn", text: t("nts_cert.replace.slow") }; }
    if (!box.isConnected || ui.ntscert !== st) return;
    if (snapshot() !== drawn) draw();
    schedule();
  }
  function replaced(result) {
    if (result.ca?.fingerprint && result.ca.fingerprint !== st.replace.fingerprint) {
      st.replace = null;
      st.renewed = true;
      st.note = { at: "own", tone: "good", text: t("nts_cert.replace.done") };
    } else if (result.state === "error" && result.reason !== st.replace.reason) {
      st.replace = null;   // der Zustand nennt den Grund
    }
  }

  // --- Aktionen --------------------------------------------------------------------------------
  async function act(at, run) {
    if (busy()) return;
    st.busy = at;
    st.note = null;
    draw();
    try { await run(); } catch (error) {
      st.note = { at, tone: "crit", text: failText(error) };
      if (error?.reason === "stale_scan") st.found = await apiGet(FOUND_URL).catch(() => st.found);
    }
    st.busy = null;
    if (box.isConnected) { draw(); schedule(); }
    else if (document.getElementById(BLOCK_ID)) ctx.rerender();   // inzwischen neu gezeichnet: der neue Block kennt das Ende nicht
  }
  // Antwort wie beim Speichern der Einstellungen: Neustart verfolgen, Zustand und Felder darunter neu holen.
  function saved(result, text, note = null) {
    st.cert = null;
    st.note = note;
    st.renewed = false;
    st.busy = null;
    st.focus = null;
    st.land = true;
    st.until = Date.now() + POLL_LIMIT_MS;
    toast(result.restart && !result.reload_triggered && result.reload_note ? result.reload_note : text);
    for (const note of result.warnings || []) toast(note, "warn");
    if (result.reload_triggered) ctx.watchReload();
    ctx.expire("nts-cert");
    ctx.expire("settings");
    ctx.rerender();
  }
  const create = () => {
    const name = shownName(cert()).trim();
    if (!name) { st.note = { at: "own", tone: "crit", text: t("nts_cert.fail.name_missing") }; draw(); return; }
    if (!confirmRestart(ctx)) return;
    act("own", async () => {
      const result = await apiPost(CERT_URL, { action: "create", name });
      st.name = undefined;
      saved(result, t("nts_cert.own.started"));
    });
  };
  const select = (item) => {
    if (!confirmRestart(ctx)) return;
    act("found", async () => saved(await apiPost(CERT_URL, { action: "select", id: item.id, scanned: found().scanned }), t("nts_cert.found.used")));
  };
  const scan = () => act("found", async () => {
    const before = found()?.scanned ?? null;
    await apiPost(CERT_URL, { action: "scan" });
    st.scan = { before, until: Date.now() + POLL_LIMIT_MS };
  });
  const off = async () => {
    if (!await ask(t("nts_cert.off.title"), t("nts_cert.off.confirm"), t("nts_cert.off.button")) || !confirmRestart(ctx)) return;
    act("own", async () => saved(await apiPost(CERT_URL, { action: "off" }), t("nts_cert.off.short"),
      { at: "own", tone: "good", text: t("nts_cert.off.done") }));
  };
  const replace = async () => {
    if (!await ask(t("nts_cert.replace.title"), t("nts_cert.replace.text"), t("nts_cert.replace.confirm")) || !confirmRestart(ctx)) return;
    act("own", async () => {
      const now = cert();
      await apiPost("/api/nts/replace", { confirm: true });
      st.replace = { fingerprint: now.ca?.fingerprint || null, reason: now.reason, until: Date.now() + POLL_LIMIT_MS };
    });
  };

  // --- Anzeige ---------------------------------------------------------------------------------
  const line = (tone, text, attrs = {}) => el("p", { class: "ntscert-note", "data-tone": tone, ...attrs, text });
  const note = (at) => (st.note?.at === at ? line(st.note.tone, st.note.text, { role: st.note.tone === "crit" ? "alert" : "status" }) : null);

  function caPart(c) {
    if (!c.ca) return null;
    const soon = isNum(c.ca.not_after) && c.ca.not_after - serverTime() < CA_SOON_DAYS * 86400;
    return el("div", { class: "ntscert-ca" },
      el("p", {}, el("a", { href: CA_URL, download: CA_FILE, text: t("nts_cert.ca.download"), dataset: { focusKey: "ntscert:ca" } }), " · ",
        el("a", { href: route("clients", "einrichten"), text: t("nts_cert.ca.next") })),
      soon ? line("warn", t("nts_cert.ca.expiring", { date: day(c.ca.not_after) })) : null,
      plainHttp() ? fingerprintCheck()
        : c.ca.fingerprint ? el("div", {},
          el("span", { class: "ntscert-label", text: t("nts_cert.ca.fingerprint") }),
          el("code", { class: "ntscert-fingerprint", text: c.ca.fingerprint }),
          el("p", { class: "field-help", text: t("nts_cert.ca.fingerprint_help") })) : null);
  }

  function createForm(c) {
    const blocked = fixedText(c);
    if (blocked) {
      return [line("muted", blocked), el("button", { type: "button", class: "button", disabled: true, text: t("nts_cert.own.button") })];
    }
    const input = el("input", { type: "text", id: "f-ntscert-name", value: shownName(c), maxlength: "253",
      autocomplete: "off", spellcheck: "false", class: "mono", placeholder: "zeit.example.com", "aria-describedby": "ntscert-name-help" });
    input.addEventListener("input", () => { st.name = input.value; });
    input.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); create(); } });
    return [
      el("div", { class: "ntscert-name" }, el("label", { for: "f-ntscert-name", text: t("nts_cert.own.name") }), input,
        el("p", { class: "field-help", id: "ntscert-name-help", text: t("nts_cert.own.name_help") })),
      el("button", { type: "button", class: "button primary", disabled: busy() ? true : null, text: t("nts_cert.own.button"),
        dataset: { focusKey: "ntscert:create" }, onclick: create }),
      el("p", { class: "field-help", text: t("nts_cert.own.note") }),
      el("p", { class: "field-help ntscert-port" }, rich(t("nts_cert.own.port", { port: opts.port || 4460 }))),
    ];
  }

  function ownActions(c) {
    const out = [];
    if (c.ca || CA_LOST.includes(c.reason)) {
      const allowed = c.can_replace === true;
      out.push(el("button", { type: "button", class: "button", disabled: !allowed || busy() ? true : null, text: t("nts_cert.replace.button"),
        "aria-describedby": allowed ? null : "ntscert-need-password", dataset: { focusKey: "ntscert:replace" }, onclick: replace }));
      if (!allowed) {
        out.push(el("span", { class: "field-help", id: "ntscert-need-password" }, t("nts_cert.replace.need_password"), " ",
          el("a", { href: route("settings", "", "s=zugang"), text: t("nts_cert.replace.set_password") })));
      }
    }
    out.push(el("button", { type: "button", class: "button", disabled: busy() ? true : null, text: t("nts_cert.off.button"),
      dataset: { focusKey: "ntscert:off" }, onclick: off }));
    return el("div", { class: "button-row" }, out);
  }

  function ownWay(c) {
    const state = stateLine(c);
    const idle = c.source !== "own" || !c.state || c.state === "off" || c.state === "name_missing";
    return el("section", { class: "ntscert-way", "aria-labelledby": "ntscert-own-title", "data-way": "own" },
      el("h4", { id: "ntscert-own-title", text: t("nts_cert.own.title") }),
      idle ? el("p", { text: t("nts_cert.own.text") }) : null,
      state ? line(st.replace ? "muted" : state.tone, st.replace ? t("nts_cert.replace.running") : state.text,
        { role: "status", "data-state": c.state, "data-reason": c.reason || null }) : null,
      note("own"),
      c.source === "own" && (c.state === "name_changed" || st.renewed) ? line("warn", t("nts_cert.replace.after")) : null,
      c.source === "own" ? caPart(c) : null,
      canEdit && idle ? createForm(c) : null,
      canEdit && c.source === "own" ? ownActions(c) : null);
  }

  function foundItem(item, c) {
    const names = (item.names || []).join(", ") || t("nts_cert.found.no_name");
    const facts = [item.issuer, isNum(item.not_after) ? t("nts_cert.found.until", { date: day(item.not_after) }) : null].filter(Boolean).join(" · ");
    return el("li", { class: "ntscert-item", "data-reason": item.reason },
      el("strong", { text: names }),
      facts ? el("span", { class: "field-help", text: facts }) : null,
      el("code", { class: "ntscert-path", text: item.cert }),
      el("span", { class: "ntscert-note", "data-tone": item.reason === "ok" ? "good" : item.usable ? "warn" : "muted", text: reasonText(item, c.name) }),
      item.usable ? el("button", { type: "button", class: "button", disabled: busy() ? true : null, text: t("nts_cert.found.use"),
        "aria-label": t("nts_cert.found.use_label", { name: names }), dataset: { focusKey: `ntscert:use:${item.id}` }, onclick: () => select(item) }) : null);
  }

  function filesLine(c) {
    if (c.source !== "files") return null;
    if (!isNum(c.not_after)) return line("warn", t("nts_cert.files.unreadable"));
    const params = { names: (c.names || []).join(", ") || "–", date: day(c.not_after) };
    if (c.not_after < serverTime()) return line("crit", t("nts_cert.files.expired", params));
    return line(c.enabled ? "good" : "muted", t(c.enabled ? "nts_cert.files.active" : "nts_cert.files.off", params));
  }

  function foundWay(c) {
    const result = found();
    const items = Array.isArray(result?.items) ? result.items : [];
    const searched = isNum(result?.scanned);
    return el("section", { class: "ntscert-way", "aria-labelledby": "ntscert-found-title", "data-way": "found", "aria-busy": st.scan ? "true" : "false" },
      el("h4", { id: "ntscert-found-title", text: t("nts_cert.found.title") }),
      el("p", { text: t("nts_cert.found.text") }),
      filesLine(c),
      !canEdit ? null : [
        el("button", { type: "button", class: "button", disabled: busy() ? true : null, dataset: { focusKey: "ntscert:scan" }, onclick: scan,
          text: st.scan ? t("nts_cert.found.running") : t("nts_cert.found.button") }),
        note("found"),
        searched && !st.scan ? el("p", { class: "field-help", role: "status", text: t("nts_cert.found.count", { count: items.length, time: fmtDate(result.scanned) }) }) : null,
        searched && !st.scan && !items.length ? emptyState(t("nts_cert.found.empty")) : null,
        items.length ? el("ul", { class: "ntscert-items" }, items.map((item) => foundItem(item, c))) : null,
        result?.truncated ? line("warn", t("nts_cert.found.truncated")) : null,
        result?.traefik ? line("muted", t("nts_cert.found.traefik")) : null],
      el("p", { class: "field-help", text: t("nts_cert.found.proxy") }));
  }

  function content() {
    const c = cert();
    const head = el("div", { class: "ntscert-head", "data-info-keep": true },
      el("h3", { text: t("nts_cert.title") }), infoButton("nts_own_ca", t("nts_cert.title")));
    if (!c) return [head, loadingOr(ctx, "nts-cert", CERT_URL, t("nts_cert.title"))];
    if (c.source === "custom") return [head, line("muted", t("nts_cert.state.custom"))];
    return [head,
      c.source === "none" && !viewOnly ? el("p", { class: "card-sub", text: t("nts_cert.intro") }) : null,
      viewOnly ? line("muted", t("nts_cert.view_only")) : null,
      el("div", { class: "ntscert-ways" }, ownWay(c), foundWay(c))];
  }

  if (cert()?.source === "own" && OPEN_STATES.includes(cert().state) && st.until === undefined) st.until = Date.now() + POLL_LIMIT_MS;
  drawn = snapshot();
  box.replaceChildren(...content().filter(Boolean));
  schedule();
  // Nach dem Speichern gibt es den gedrückten Knopf oft nicht mehr: mit der Tastatur geht es in diesem Block weiter.
  if (st.land) {
    setTimeout(() => {
      if (!box.isConnected || !st.land) return;
      st.land = false;
      if (nowhere()) box.focus({ preventScroll: true });
    }, 0);
  }
  return box;
}
