import { t as tr } from "../i18n.js";
import { el, apiGet, apiPost, fmtNumber, fmtRate, isNum, rich } from "../util.js";
import { card, statCard, infoButton, badge, rangeButtons, emptyState, toast, copyButton, loadingOr, loadingText, explainLine } from "../ui.js";
import { lineChart, stepDecimals } from "../charts.js";
import { requestRate, recentRateInfo, rateWindowText } from "../clockhistory.js";
import { renderDetail, fmtOffset, offsetTone, clientHref, qualityBadge, fmtDrift } from "./clientdetail.js";
import { renderPass } from "./clientpass.js";
import { troubleshootCard, noticeableCard } from "./troubleshoot.js";
import { ANCHOR, storedServerIp } from "./owndevices.js";
import { renderConfigurator } from "./clientconf.js";
import { outputCheckCard } from "./outputcheck.js";
import { useDevices } from "../devicemodel.js";
import { deviceList, deviceRows, closeList, stateMark } from "./clientlist.js";
import { openListSettings } from "./devicedialog.js";
import { icon } from "../icons.js";

// Drei Bereiche mit eigener Adresse (1.18): #/clients, #/clients/probleme, #/clients/einrichten. Geräte stehen
// unter ihrer IP-Adresse (#/clients/<adresse>), die Wörter kollidieren mit keiner.
export const PROBLEMS_PATH = "probleme";
export const CONFIGURATOR_PATH = "einrichten";
const DEVICE_PATH = "geraet/";   // #/clients/geraet/<Kennung>: Geräte ohne Adresse, z. B. nur regelmäßig geprüfte

// „Wo möchtest du die Zeit eintragen?“ – je Antwort eine Adresse (#/clients/einrichten/<id>) und die passenden
// Formate des Konfigurators (clientconf.js).
export const SETUP_PLACES = [
  { id: "router", icon: "router", formats: ["dhcp"] },
  { id: "windows", icon: "clients", formats: ["windows"] },
  { id: "linux", icon: "terminal", formats: ["chrony", "timesyncd"] },
  { id: "mac", icon: "laptop", formats: [] },
  { id: "viele", icon: "many", formats: ["ansible", "cloudinit"] },
  { id: "umleiten", icon: "redirect", formats: [] },
];
export const ENFORCE_HREF = `#/clients/${CONFIGURATOR_PATH}/umleiten`;

// Platzhalter, wenn die LAN-Adresse nicht bekannt ist – in den Beispielen gut sichtbar.
export const IP_PLACEHOLDER = "<IP-des-Servers>";

// Loopback und das Standard-Docker-Bridge-Netz (172.17.0.0/16) sind von anderen
// Geräten im LAN aus nicht erreichbar – solche Adressen nie als Serveradresse zeigen.
// Auch im Willkommens-Assistenten (pages/setup.js): Loopback und Docker-Brücke helfen keinem Gerät im Netz.
export function usableAddress(addr) {
  if (!addr) return false;
  const a = String(addr).toLowerCase().replace(/^\[|\]$/g, "");
  if (a === "localhost" || a === "::1" || a === "0.0.0.0" || a.startsWith("127.")) return false;
  if (a.startsWith("172.17.")) return false;
  return true;
}

// Rechnername des Servers, den Geräte im LAN auflösen können – nicht die Container-ID, die Docker im Bridge-Netz
// ohne „hostname:“ vergibt (12 oder 64 Hex-Zeichen, nach jedem Neuerstellen anders), und nicht localhost.
export function usableHostname(name) {
  const host = String(name || "").trim().toLowerCase();
  if (!host || host === "localhost" || host.startsWith("localhost.")) return false;
  return !/^(?:[0-9a-f]{12}|[0-9a-f]{64})$/.test(host);
}

function isIp(text) {
  const a = String(text || "").replace(/^\[|\]$/g, "");
  return /^\d{1,3}(\.\d{1,3}){3}$/.test(a) || (/^[0-9a-f:]+$/i.test(a) && a.includes(":"));
}

// Adresse, unter der Clients diesen Server erreichen – oder null, wenn keine bekannt ist.
export function serverAddress(status) {
  const host = window.location.hostname;
  if (usableAddress(host) && isIp(host)) return host.replace(/^\[|\]$/g, "");
  const addresses = (status.system || {}).addresses || [];
  const lan = addresses.find((a) => /^\d+\.\d+\.\d+\.\d+$/.test(a) && usableAddress(a));
  if (lan) return lan;
  // Ein Hostname im Browser ist besser als nichts – für DHCP-Snippets, nicht für DNS-Umschreibung.
  return usableAddress(host) ? host : null;
}

// Adresse dieser Instanz für Schnipsel, Pass und Konfigurator: die unter „Eigene Geräte“ gespeicherte
// (ausdrücklich eingetragen, auch im Docker-Bridge-Betrieb oder bei Aufruf über einen Namen richtig), sonst die
// aus Browser und Interfaces geschätzte. stored: true, wenn die gespeicherte gilt.
export function instanceAddress(ctx) {
  const stored = storedServerIp(ctx);
  if (stored) return { address: stored, stored: true };
  return { address: serverAddress(ctx.status), stored: false };
}

// Schnipsel für Geräte, die Option 42 ignorieren – auch im Willkommens-Assistenten (pages/setup.js).
export function clientSnippets(ip) {
  return [
    snippet("Windows (als Administrator)", `w32tm /config /manualpeerlist:"${ip},0x8" /syncfromflags:manual /update\nw32tm /resync /force\nw32tm /query /status`),
    snippet("Linux mit systemd-timesyncd", `# /etc/systemd/timesyncd.conf\n[Time]\nNTP=${ip}\n\nsudo systemctl restart systemd-timesyncd\ntimedatectl timesync-status`),
    snippet("Linux mit chrony", `# /etc/chrony/chrony.conf (oder /etc/chrony.conf)\nserver ${ip} iburst\n\nsudo systemctl restart chrony\nchronyc sources`),
    macSnippet(ip),
  ];
}

function macSnippet(ip) {
  return snippet("macOS", `sudo systemsetup -setnetworktimeserver ${ip}\nsudo sntp -sS ${ip}`);
}

export function snippet(title, code) {
  const pre = el("pre", { class: "code", text: code });
  const copy = copyButton(code, pre);
  return el("div", { class: "snippet" }, el("div", { class: "snippet-head" }, el("strong", { text: title }), copy), pre);
}

// --- Mehr über dein Netz ----------------------------------------------------------
function clientLink(item) {
  return el("a", { href: clientHref(item.address), class: "client-link" },
    item.name ? el("span", { text: item.name }) : el("span", { class: "mono", text: item.address }),
    item.name ? el("span", { class: "mono client-sub", text: ` ${item.address}` }) : null);
}

function qualityData(ctx) {
  return ctx.data("clientquality", "/api/clients/quality", 30);
}

function worstClocks(ctx) {
  const data = qualityData(ctx);
  const items = (data && data.worst) || [];
  return card("Schlechteste Uhren im Haus", { help: "clients_worst_clocks",
    sub: items.length && data.rated > items.length ? `${fmtNumber(items.length)} von ${fmtNumber(data.rated)} bewerteten Geräten.` : null },
  items.length ? el("ul", { class: "net-items" }, items.map((item) => el("li", {}, clientLink(item),
    el("span", { class: "worst-clock" }, qualityBadge(item),
      isNum(item.drift_ppm) || isNum(item.drift_bound_ppm) ? el("span", { class: "field-help", text: ` ${fmtDrift(item)}` }) : null))))
    : el("p", { class: "field-help", text: data === undefined ? loadingText(ctx, "clientquality", "/api/clients/quality", "Uhrgüte")
      : "Noch kein Gerät bewertbar. Nötig sind mindestens 4 Messungen." }));
}

const GROUP_BYS = [["group", "Gruppe"], ["vlan", "VLAN"], ["software", "Software"]];
const MEMBERS_SHOWN = 100;

function pct(value) {
  return isNum(value) ? `${fmtNumber(value * 100, 0)} %` : "–";
}

function groupForm(ctx, data) {
  const draft = ctx.uiState.groupDraft || (ctx.uiState.groupDraft = { name: "", network: "" });
  const name = el("input", { type: "text", maxlength: "40", value: draft.name, placeholder: "z. B. IoT",
    "aria-label": "Name der Gruppe" });
  const network = el("input", { type: "text", maxlength: "64", value: draft.network, placeholder: "z. B. 10.0.30.0/24",
    "aria-label": "Netz der Gruppe", class: "mono" });
  name.addEventListener("input", () => { draft.name = name.value; });
  network.addEventListener("input", () => { draft.network = network.value; });
  const add = async () => {
    try {
      await apiPost("/api/clients/groups", { name: draft.name, network: draft.network });
      ctx.uiState.groupDraft = { name: "", network: "" };
      toast("Gruppe angelegt");
      ctx.invalidate("clientgroups");
      ctx.rerender();
    } catch (error) {
      toast(`Nicht angelegt: ${error.message}`, "crit");
    }
  };
  const suggestions = data.suggestions || [];
  return el("div", { class: "group-form" },
    el("div", { class: "group-form-row" },
      el("label", { class: "inline-field" }, el("span", { text: "Name" }), name),
      el("label", { class: "inline-field" }, el("span", { text: "Netz" }), network),
      el("button", { type: "button", class: "button primary", text: "Gruppe anlegen", onclick: add })),
    suggestions.length ? el("div", { class: "group-suggest" },
      el("span", { class: "field-help" }, "Vorschläge aus gesehenen Netzen: ", infoButton("clients_group_suggest")),
      suggestions.map((sug) => el("button", { type: "button", class: "chip mono",
        text: `${sug.network} (${fmtNumber(sug.count)})`,
        onclick: () => { draft.network = sug.network; ctx.rerender(); } }))) : null);
}

function groupRow(ctx, group, by) {
  const del = by === "group" && group.group_id && !ctx.readonly ? el("button", { type: "button", class: "button",
    text: "Löschen", "aria-label": `Gruppe ${group.label} löschen`,
    onclick: async () => {
      try {
        await apiPost("/api/clients/groups/delete", { id: group.group_id });
        ctx.invalidate("clientgroups");
        ctx.rerender();
      } catch (error) { toast(error.message, "crit"); }
    } }) : null;
  const names = ctx.uiState.groupNames || {};
  const members = group.members || [];
  const list = members.length ? el("details", { class: "group-members" },
    el("summary", { text: `${fmtNumber(members.length)} Geräte zeigen` }),
    el("ul", { class: "group-member-list" }, members.slice(0, MEMBERS_SHOWN).map((address) =>
      el("li", {}, clientLink({ address, name: names[address] })))),
    members.length > MEMBERS_SHOWN ? el("p", { class: "field-help", text: `… und ${fmtNumber(members.length - MEMBERS_SHOWN)} weitere` }) : null)
    : null;
  return [
    el("tr", {},
      el("td", {}, el("strong", { text: group.label }),
        group.network ? el("span", { class: "mono client-sub", text: ` ${group.network}` }) : null),
      el("td", { class: "num", text: `${fmtNumber(group.total)} (${fmtNumber(group.active)})` }),
      el("td", { class: "num", text: fmtNumber(group.measured) }),
      el("td", { class: "num" }, isNum(group.median_offset)
        ? el("span", { class: "offset-value", "data-tone": offsetTone(group.median_offset), text: fmtOffset(group.median_offset).replace(/^\+/, "") })
        : "–"),
      el("td", { class: "num", text: pct(group.good_share) }),
      el("td", { class: "num", text: isNum(group.score_median) ? fmtNumber(group.score_median, 0) : "–" }),
      el("td", {}, del)),
    group.hint || list ? el("tr", { class: "group-extra" }, el("td", { colspan: "7" },
      group.hint ? el("p", { class: "group-hint" }, el("span", { text: group.hint }), " ",
        el("a", { href: ENFORCE_HREF, text: "Zu „Zeitserver erzwingen“" })) : null,
      list)) : null,
  ];
}

// Gruppen zählen nur Geräte aus der eigenen (passiven) Messung, die Liste oben kommt von chronyd.
// Kennt chrony schon Geräte, darf hier nicht „noch keine Geräte“ stehen.
function emptyGroupsNote(ctx) {
  const known = (ctx.status.clients || []).length;
  if (!known) return emptyState("Noch keine Geräte gesehen.");
  return explainLine(`Noch leer: chrony kennt ${fmtNumber(known)} ${known === 1 ? "Gerät" : "Geräte"} (Liste oben), die Messung von ntp-gui `
    + "noch keins. Sie ist aus oder gerade erst gestartet.",
  { class: "empty-note", title: "Gruppen und Netze" });
}

function groupsCard(ctx) {
  const by = ctx.uiState.groupBy || "group";
  const groupsUrl = `/api/clients/groups?by=${by}`;
  const data = ctx.data("clientgroups", groupsUrl, 30);
  const known = useDevices(ctx)?.devices || [];
  ctx.uiState.groupNames = Object.fromEntries(known.flatMap((device) => (device.addresses || []).map((address) => [address, device.name])));
  const switcher = el("div", { class: "range-group", role: "group", "aria-label": "Ansicht der Gruppen" },
    GROUP_BYS.map(([key, label]) => el("button", { type: "button", class: `range${by === key ? " is-active" : ""}`,
      text: label, "aria-pressed": by === key ? "true" : "false", "data-focus-key": `groupby:${key}`,
      onclick: () => { ctx.uiState.groupBy = key; ctx.rerender(); } })),
    infoButton("clients_group_by", "Ansicht"));
  if (data === undefined) return card("Gruppen und Netze", { help: "clients_groups", id: "gruppen", actions: switcher }, loadingOr(ctx, "clientgroups", groupsUrl, "Gruppen"));
  if (!data || !Array.isArray(data.groups)) {
    return card("Gruppen und Netze", { help: "clients_groups", id: "gruppen", actions: switcher }, emptyState("Gruppen nicht verfügbar."));
  }
  const table = data.groups.length ? el("div", { class: "table-scroll" }, el("table", { class: "group-table" },
    el("thead", {}, el("tr", {},
      el("th", {}, by === "vlan" ? "VLAN " : by === "software" ? "Software " : "Gruppe ", infoButton("clients_group_by")),
      el("th", { class: "num" }, "Geräte (aktiv) ", infoButton("clients_group_stats")),
      el("th", { class: "num" }, "Messbar ", infoButton("client_measurable")),
      el("th", { class: "num" }, "Median ", infoButton("clients_group_stats")),
      el("th", { class: "num" }, "Anteil gut ", infoButton("clients_group_stats")),
      el("th", { class: "num" }, "Uhrgüte ", infoButton("client_quality")),
      el("th", { "aria-label": "Aktion" }))),
    el("tbody", {}, data.groups.map((g) => groupRow(ctx, g, by)))))
    : emptyGroupsNote(ctx);
  return card("Gruppen und Netze", { help: "clients_groups", id: "gruppen", actions: switcher,
    sub: by === "group" ? "Gib Netzen Namen, z. B. „IoT = 10.0.30.0/24“. Bei Überschneidung gilt das kleinste Netz. Die Zahlen "
      + "zeigen, wie gut die Uhren je Gruppe gehen." : by === "vlan"
      ? "Geht nur, wenn die VLAN-Kennung im Paket beim Host ankommt (Trunk). Sonst stehen alle unter „ohne VLAN-Kennung“."
      : "Nach der Software, die du am Gerät eingetragen hast. Sonst nach der Vermutung aus den Anfragen." },
  table,
  by === "group" && !ctx.readonly ? groupForm(ctx, data) : null);
}

// --- Zeitserver erzwingen ------------------------------------------------------
let checkResult = null;
let checkBusy = false;

async function runCheck(ctx, ip) {
  if (checkBusy) return;
  checkBusy = true;
  ctx.rerender();
  try {
    checkResult = await apiGet(`/api/enforce/check${ip ? `?ip=${encodeURIComponent(ip)}` : ""}`);
    if (checkResult.cached) toast(`Letzte Prüfung ist noch frisch. Neu prüfen in ${Math.ceil(checkResult.retry_after || 30)} s`, "warn");
  } catch (error) {
    toast(`Prüfung fehlgeschlagen: ${error.message}`, "crit");
  }
  checkBusy = false;
  ctx.rerender();
}

const VERDICT_LABEL = {
  dns_rewrite: "umgeschrieben", answered_by_us: "antwortet wie dieser Server", dns_partial: "teilweise",
  not_redirected: "nicht umgeschrieben", no_reply: "keine Antwort", dns_error: "DNS-Fehler",
  direct: "erreicht echten Server", loop: "Schleife",
  foreign: "fremder Server", self_reply: "Schleife", self_address: "Schleife",
};

// Kette „Name → Resolver → Adresse → Antwort“ für eine eigene Quelle (1.5).
function chainRow(item) {
  const reply = item.reply;
  const answer = reply ? `Stratum ${reply.stratum ?? "?"} · ${reply.ref_label || reply.ref_id || "?"}` : "keine Antwort";
  const steps = [
    item.by === "name" ? item.host : `${item.host} (feste IP)`,
    item.by === "name" ? (item.resolver || "System-DNS") : null,
    item.address || (item.by === "name" ? "keine Adresse" : null),
    answer,
  ].filter(Boolean);
  const chain = el("ol", { class: "enforce-chain", "aria-label": "Name, Resolver, Adresse, Antwort" },
    steps.map((step) => el("li", { class: "mono", text: step })));
  return el("li", { class: "enforce-row", "data-level": item.level },
    el("div", { class: "enforce-row-head" },
      el("span", { class: "mono", text: item.host + (item.nts ? " · NTS" : "") }),
      badge(VERDICT_LABEL[item.state] || item.state || "–", item.level === "info" ? "muted" : item.level)),
    chain,
    el("p", { text: item.verdict || "" }));
}

function checkView(result) {
  if (!result) return null;
  const row = (label, item) => el("li", { class: "enforce-row", "data-level": item.level },
    el("div", { class: "enforce-row-head" },
      el("span", { class: "mono", text: label }),
      badge(VERDICT_LABEL[item.state] || item.state || "–", item.level === "info" ? "muted" : item.level)),
    el("p", { text: item.verdict || "" }));
  // Nur Schleifen ausblenden, die die Kette selbst schon als Schleife zeigt – sonst bliebe eine
  // Schleife unsichtbar, deren Kettenzeile (z. B. nur IPv4 geprüft) „fremder Server“ sagt.
  const chained = new Set((result.upstream || [])
    .filter((u) => u.state === "self_address" || u.state === "self_reply").map((u) => u.host));
  return el("div", { class: "enforce-result" },
    el("div", { class: "verdict", "data-tone": result.level === "info" ? null : result.level },
      el("div", { class: "verdict-label" }, el("span", { text: "Ergebnis" }), infoButton("enforce_verdict")),
      el("p", { text: result.summary || "" })),
    // Schleifen, die unten in der Kette der eigenen Quellen stehen, nicht doppelt zeigen.
    (result.loops || []).some((l) => !chained.has(l.host)) ? el("ul", { class: "enforce-list" },
      result.loops.filter((l) => !chained.has(l.host)).map((l) => row(l.host, { ...l, state: "loop" }))) : null,
    (result.upstream || []).length ? el("h3", { class: "mini-head" },
      el("span", { text: "Eigene Quellen: Name → Resolver → Adresse → Antwort" }), infoButton("enforce_upstream")) : null,
    (result.upstream || []).length ? el("ul", { class: "enforce-list" }, result.upstream.map(chainRow)) : null,
    result.resolver && result.resolver.note ? emptyState(result.resolver.note) : null,
    el("h3", { class: "mini-head", text: "Namen (über den DNS-Server dieses Containers)" }),
    el("ul", { class: "enforce-list" }, (result.hosts || []).map((h) => row(h.host, h))),
    el("h3", { class: "mini-head", text: "ntp-gui selbst → öffentliche Server" }),
    el("ul", { class: "enforce-list" }, (result.public || []).map((p) => row(`${p.label} (${p.ip})`, p))),
    result.ours_note ? emptyState(result.ours_note) : null,
    emptyState(result.resolver_note || ""));
}

function selfTest(status, ip) {
  const t = status.tracking || {};
  const stratum = isNum(t.stratum) ? String(t.stratum) : "?";
  const ref = t.ref_id || "?";
  const target = "time.google.com";
  // Feste Adresse von time.google.com: Ein Name würde die DNS-Umschreibung testen, nicht die Firewall.
  const natTarget = "216.239.35.0";
  return el("details", { class: "enforce-selftest explain-more" },
    el("summary", {}, "Selbsttest auf einem Gerät ", infoButton("enforce_selftest")),
    el("p", { class: "card-sub" }, rich(`Frage auf einem Gerät einen **öffentlichen** Server ab. Kommt die Antwort mit `
      + `**Stratum ${stratum}** und **Referenz-ID ${ref}**, wirkt die Umleitung: Das sind die Werte `
      + `dieses Servers. **Per Name** prüfst du die DNS-Umschreibung, **per IP-Adresse** die Firewall-Umleitung `
      + `(NAT).`)),
    el("div", { class: "snippets" },
      snippet("DNS-Umschreibung – Windows", `w32tm /stripchart /computer:${target} /samples:1 /packetinfo`),
      snippet("DNS-Umschreibung – macOS/Linux", `sntp -d ${target}`),
      snippet("Firewall-Umleitung (NAT) – Windows", `w32tm /stripchart /computer:${natTarget} /samples:3 /packetinfo`),
      snippet("Firewall-Umleitung (NAT) – macOS/Linux", `sntp -d ${natTarget}`),
      snippet("Linux mit chrony", `chronyc tracking\nchronyc ntpdata   # Stratum und Referenz-ID je Quelle`),
      snippet("Gegenprobe: direkt an ntp-gui", ip ? `sntp -d ${ip}` : `sntp -d ${IP_PLACEHOLDER}`)),
    el("p", { class: "card-sub" }, rich("**Zeitüberschreitung beim NAT-Test**, aber das Gerät erscheint unter "
      + "**Alle Geräte**? Dann kommt nur die Antwort nicht zurück: das "
      + "**Hairpin-Problem** (Gerät und ntp-gui im selben Netz). Dagegen hilft eine Masquerade-/SNAT-Regel oder ein "
      + "eigenes VLAN für ntp-gui, siehe Anleitung unten.")));
}

function enforceSection(ctx, ip) {
  const query = ip && isIp(ip) ? `&ip=${encodeURIComponent(ip)}` : "";
  const enforceUrl = `/api/enforce/snippets?system=all${query}`;
  const data = ctx.data("enforce", enforceUrl, 300);
  if (data === undefined) {
    return card("Zeitserver erzwingen", { help: "enforce" }, loadingOr(ctx, "enforce", enforceUrl, "Anleitungen"));
  }
  if (!data || !Array.isArray(data.snippets)) {
    return card("Zeitserver erzwingen", { help: "enforce" }, emptyState("Anleitungen nicht verfügbar."));
  }
  const systems = data.snippets;
  const selected = systems.find((s) => s.id === ctx.uiState.enforceSystem) || systems[0];
  // Das ⓘ sitzt neben der Gruppenbeschriftung – hinter den Knöpfen rutschte es auf schmalen
  // Bildschirmen allein in eine eigene Zeile.
  const group = (kind, label, help) => el("div", { class: "enforce-tabs", role: "group", "aria-label": label },
    el("span", { class: "enforce-kind" }, label, " ", infoButton(help, label)),
    systems.filter((s) => s.kind === kind).map((s) => el("button", {
      type: "button", class: `range${s.id === selected.id ? " is-active" : ""}`, text: s.title,
      "aria-pressed": s.id === selected.id ? "true" : "false",
      onclick: () => { ctx.uiState.enforceSystem = s.id; ctx.rerender(); },
    })));
  const names = (data.hostnames || []).map((h) => h.host);
  const checkButton = el("button", { type: "button", class: "button primary", disabled: checkBusy || null,
    text: checkBusy ? "Prüfe …" : "Prüfen", onclick: () => runCheck(ctx, data.server_ip) });

  return card("Zeitserver erzwingen", { help: "enforce", id: "erzwingen",
    sub: "Für Geräte, die den Zeitserver aus DHCP ignorieren und feste Namen wie time.windows.com "
      + "oder pool.ntp.org fragen. Wähle dein System. Die Anleitung enthält schon die Adresse dieses Servers"
      + (data.server_ip ? ` (**${data.server_ip}**).` : ", sobald sie bekannt ist. Bis dahin steht dort **<IP-des-Servers>**."),
    actions: checkButton },
    // „Nie umschreiben: NTS-Server“ kommt mit der Begründung aus dem Server-Text (enforce.EXPLAIN).
    el("div", { class: "enforce-explain" }, (data.explain || []).map((item) => el("details", {},
      el("summary", {}, item.title, /NTS/.test(item.title || "") ? [" ", infoButton("enforce_nts")] : null),
      el("p", {}, rich(item.text))))),
    el("div", { class: "enforce-tabbar" },
      el("div", { class: "enforce-group" }, group("dns", "DNS-Umschreibung", "enforce_dns")),
      el("div", { class: "enforce-group" }, group("nat", "Firewall-Umleitung", "enforce_nat"))),
    el("div", { class: "enforce-panel" },
      explainLine(selected.intro || "", { title: selected.title }),
      el("div", { class: "enforce-blocks" }, (selected.blocks || []).map((b) => snippet(b.title, b.code))),
      (selected.notes || []).length ? el("details", { class: "explain-more" },
        el("summary", { text: tr("pages.clients.notes", { system: selected.title, count: fmtNumber(selected.notes.length) }) }),
        el("ul", { class: "enforce-notes" }, selected.notes.map((n) => el("li", {}, rich(n))))) : null,
      selected.kind === "nat" ? el("p", { class: "enforce-hint" }, "Warum Masquerade? ", infoButton("enforce_hairpin")) : null),
    el("details", { class: "enforce-names" },
      el("summary", {}, `Umgeleitete Namen (${fmtNumber(names.length)}) `, infoButton("enforce_hostnames")),
      el("p", { class: "mono enforce-hostlist", text: names.join("  ") }),
      (data.skipped || []).length ? el("ul", { class: "enforce-notes" }, data.skipped.map((s) =>
        el("li", {}, el("span", { class: "mono", text: s.host }), el("span", { text: ` – nicht übernommen: ${s.reason}` })))) : null),
    el("details", { class: "enforce-names" },
      el("summary", {}, "Geräte ohne NTP (Fernseher) ", infoButton("enforce_not_ntp")),
      el("ul", { class: "enforce-notes" }, (data.not_ntp || []).map((n) =>
        el("li", {}, el("strong", { text: n.label }), el("span", { text: ` ${n.text}` }))))),
    el("div", { class: "enforce-check" },
      el("h3", { class: "mini-head" }, "Prüfung ", infoButton("enforce_check")),
      checkResult ? checkView(checkResult)
        : el("p", { class: "empty-note" }, `${tr("pages.clients.check_line")} `, infoButton(null, "Was „Prüfen“ macht", {
          title: "Prüfung", text: "„Prüfen“ fragt ein paar bekannte Namen über den DNS-Server dieses Containers ab. Dann schickt "
          + "es je eine NTP-Anfrage an die Antwort und an zwei öffentliche Server. Sonst werden keine Daten übertragen." }))),
    selfTest(ctx.status, data.server_ip));
}

// --- Bereiche -------------------------------------------------------------------------
function areaTabs(active) {
  const areas = [["list", "#/clients"], ["problems", `#/clients/${PROBLEMS_PATH}`], ["setup", `#/clients/${CONFIGURATOR_PATH}`]];
  return el("nav", { class: "area-tabs", "aria-label": tr("pages.clients.area.label") }, areas.map(([id, href]) =>
    el("a", { class: "area-tab", href, "aria-current": id === active ? "page" : null, "data-focus-key": `area:${id}`,
      text: tr(`pages.clients.area.${id}`) })));
}

// Das regelmäßige Neuzeichnen (app.js) ruht, solange Namen der Reihe nach vergeben werden: Es nähme der Tastatur am Handy
// immer wieder das Feld weg.
export let live = true;

/** Andere Seite geöffnet: Felder und Auswahl sind dann zu. */
export function left(uiState) {
  closeList(uiState);
}

export function render(ctx) {
  const sub = ctx.subpath || "";
  live = true;
  if (sub) closeList(ctx.uiState);
  if (sub.endsWith("/pass")) {
    const known = instanceAddress(ctx).address;
    return renderPass(ctx, sub.slice(0, -5), known && isIp(known) ? known : null);
  }
  if (sub === PROBLEMS_PATH) return renderProblems(ctx);
  if (sub === CONFIGURATOR_PATH || sub.startsWith(`${CONFIGURATOR_PATH}/`)) {
    return renderSetup(ctx, sub.slice(CONFIGURATOR_PATH.length + 1));
  }
  if (sub.startsWith(DEVICE_PATH)) return renderDetail(ctx, undefined, { id: sub.slice(DEVICE_PATH.length) });
  if (sub) return renderDetail(ctx, sub);
  return renderList(ctx);
}

/** #/clients/probleme: Adresse prüfen lassen oder die Ausgabe des Geräts einfügen; Auffällige zum Antippen. */
function renderProblems(ctx) {
  const knownIp = instanceAddress(ctx).address;
  const odd = deviceRows(useDevices(ctx)).filter((d) => d.device.main && ["wrong", "silent", "chatty"].includes(d.state));
  return [
    areaTabs("problems"),
    noticeableCard(ctx, odd, stateMark),
    el("div", { class: "problem-grid" },
      troubleshootCard(ctx, clientSnippets(knownIp || IP_PLACEHOLDER)),
      outputCheckCard(ctx, knownIp)),
  ];
}

/** #/clients/einrichten: erst die Frage, dann genau die passende Anleitung (#/clients/einrichten/<id>). */
function renderSetup(ctx, id) {
  const own = instanceAddress(ctx);
  const place = SETUP_PLACES.find((p) => p.id === id);
  if (!place) return [areaTabs("setup"), placeQuestion(own.address)];
  const ip = own.address || IP_PLACEHOLDER;
  const title = tr(`pages.clients.place.${place.id}.title`);
  const configurator = () => renderConfigurator(ctx, own.address, { stored: own.stored, formats: place.formats, title });
  const body = place.id === "umleiten" ? [enforceSection(ctx, own.address && isIp(own.address) ? own.address : null)]
    : place.id === "mac" ? [card(title, { sub: addressLine(own.address) }, el("div", { class: "snippets" }, macSnippet(ip)))]
      : place.id === "router" ? [routerCard(own.address), ...configurator()] : configurator();
  return [
    areaTabs("setup"),
    el("nav", { class: "place-row", "aria-label": tr("pages.clients.place.question") }, SETUP_PLACES.map((p) =>
      el("a", { class: "place-chip", href: `#/clients/${CONFIGURATOR_PATH}/${p.id}`, "aria-current": p === place ? "page" : null,
        "data-focus-key": `place:${p.id}` }, icon(p.icon, 18), el("span", { text: tr(`pages.clients.place.${p.id}.short`) })))),
    ...body,
  ];
}

function placeQuestion(address) {
  return el("section", { class: "place-question" },
    el("h2", { text: tr("pages.clients.place.question") }),
    el("p", { class: "card-sub" }, rich(addressLine(address))),
    el("div", { class: "place-grid" }, SETUP_PLACES.map((p) => el("a", { class: "place-tile",
      href: `#/clients/${CONFIGURATOR_PATH}/${p.id}`, "data-focus-key": `place:${p.id}` },
    el("span", { class: "place-icon" }, icon(p.icon, 24)),
    el("span", { class: "place-text" },
      el("strong", { text: tr(`pages.clients.place.${p.id}.title`) }),
      el("span", { text: tr(`pages.clients.place.${p.id}.text`) }))))));
}

function addressLine(address) {
  return `Adresse dieses Servers: ${address ? `**${address}**` : "**unbekannt**, setze die IP des Hosts ein"}.`;
}

// Eine Zeile sichtbar (Adresse), Erklärung und FRITZ!Box-Hinweis im ⓘ; die Anleitungen für Geräte, die
// Option 42 ignorieren, eingeklappt.
function routerCard(knownIp) {
  const ip = knownIp || IP_PLACEHOLDER;
  return card(tr("pages.clients.place.router.title"), { help: "dhcp42",
    sub: `${addressLine(knownIp)} Am einfachsten geht es per DHCP Option 42: Viele Geräte übernehmen den Server dann selbst. `
      + "Bei der FRITZ!Box kannst du Option 42 nicht frei setzen. Stell die Geräte dort direkt ein oder nimm einen anderen DHCP-Server, z. B. Pi-hole. "
      + "Für Geräte mit fest eingebautem Server hilft **Anfragen umleiten**." },
  el("div", { class: "snippets" },
    snippet("dnsmasq / Pi-hole", `dhcp-option=42,${ip}`),
    snippet("ISC dhcpd", `option ntp-servers ${ip};`),
    snippet("Kea DHCPv4", `"option-data": [ { "name": "ntp-servers", "data": "${ip}" } ]`),
    snippet("MikroTik RouterOS", `/ip dhcp-server network set [find] ntp-server=${ip}`),
    snippet("OPNsense / pfSense", `Dienste → DHCP-Server → dein LAN → NTP-Server 1: ${ip}`),
    snippet("UniFi", `Einstellungen → Netzwerke → DHCP → NTP-Server: ${ip}`)),
  el("details", { class: "explain-more" }, el("summary", { text: tr("pages.clients.ignore_42") }),
    el("div", { class: "snippets" }, clientSnippets(ip))));
}

/** #/clients?s=eigene-geraete (Konfigurator, Suche, alte Links): einmal je Hash-Wechsel die Einstellungen der Liste öffnen. */
function jumpToSettings(ctx) {
  const query = String(window.location?.hash || "").split("?")[1] || "";
  if (new URLSearchParams(query).get("s") !== ANCHOR || ctx.uiState.scrolled) return;
  ctx.uiState.scrolled = true;
  ctx.afterRender(() => setTimeout(() => openListSettings(ctx, { focus: "server_ip" }), 0));
}

function renderList(ctx) {
  jumpToSettings(ctx);
  const openGroups = () => {
    ctx.uiState.clientNet = true;
    ctx.rerender();
    ctx.afterRender(() => document.getElementById("gruppen")?.scrollIntoView({ block: "start" }));
  };
  const nodes = [areaTabs("list"), ...deviceList(ctx, { scores: qualityData(ctx)?.scores, openGroups }), networkMore(ctx)];
  live = !ctx.uiState.clientSeries;
  return nodes;
}

/** Zugeklappt; geladen wird erst beim Öffnen. */
function networkMore(ctx) {
  const open = Boolean(ctx.uiState.clientNet);
  const summary = el("summary", { "data-focus-key": "client-net", onclick: (event) => {
    event.preventDefault();
    ctx.uiState.clientNet = !open;
    ctx.rerender();
  } }, tr("pages.clients.net.title"), el("span", { class: "client-sub", text: tr("pages.clients.net.sub") }));
  return el("details", { class: "client-net", open: open || null }, summary,
    open ? el("div", { class: "client-net-body" }, groupsCard(ctx), worstClocks(ctx), rateCard(ctx)) : null);
}

function rateCard(ctx) {
  const { history, status } = ctx;
  const stats = status.serverstats || {};
  const recent = recentRateInfo(history);
  const known = useDevices(ctx);
  const asking = (known?.devices || []).filter((device) => device.entry);
  const measured = asking.filter(({ entry }) => entry.measurable && isNum(entry.ewma)).length;
  const chartHost = el("div", { class: "chart-host" });
  ctx.afterRender(() => lineChart(chartHost, {
    series: [{ id: "rate", label: "pro Minute", color: "var(--dev)", points: requestRate(history) }],
    format: (v) => `${fmtRate(v)}/min`, axisFormat: (v, step) => fmtNumber(v, stepDecimals(step)), area: true, min: 0,
    range: ctx.range, end: status.system?.time, ariaLabel: "Beantwortete Anfragen pro Minute",
    emptyText: "Noch keine Anfragen gemessen",
  }));
  const dropped = stats.ntp_packets_dropped || 0;
  return card("Anfragen pro Minute", { help: "served_rate", actions: rangeButtons(ctx.range, ctx.setRange) },
    chartHost,
    el("div", { class: "stat-row rate-stats" },
      statCard({ label: "Anfragen pro Minute", help: "served_rate", value: fmtRate(recent.rate), note: rateWindowText(recent.seconds) }),
      statCard({ label: "Anfragen insgesamt", help: "client_packets", value: fmtNumber(stats.ntp_packets_received),
        note: "seit dem Start von chrony" }),
      statCard({ label: "Verworfen", help: "client_dropped", value: fmtNumber(dropped), tone: dropped > 0 ? "warn" : "muted",
        note: "z. B. durch Begrenzung" }),
      statCard({ label: "Messbare Uhren", help: "client_measurable", value: known?.running ? `${fmtNumber(measured)} von ${fmtNumber(asking.length)}` : "–",
        note: known?.running ? "senden ihre echte Uhrzeit" : "Messung nicht aktiv" })));
}

export { rich };
