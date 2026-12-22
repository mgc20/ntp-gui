// „Alle Server“ (System → Meine Server): Skizze Quelle → Server, Abstand der Uhren und was bei einem Ausfall bleibt.
//
// Getrennt in Modell und Zeichnung, damit andere Ansichten dieselben Daten verwenden können:
//   serverModel(data)   Liste aller Server aus GET /api/peers, dieser Server zuerst (id „self“)
//   linkModel(servers)  Spalte der Quellenarten und Linien Quelle → Server
//   scaleModel(servers) gemeinsamer Maßstab und Position jeder Uhr (−1 … 1)
//   drawMap(servers)    SVG; jede Linie trägt data-link="<Server>", jeder Server data-server="<Server>"
//   drawScale(servers)  Skala als Zeilen, je Server eine Marke im selben Maßstab
//   drawPendulums(servers)  je anderem Server ein Pendel im Maßstab der Skala
// Was sich wann bewegt, entscheidet servermotion.js; ohne neue Messung steht alles.
// Alles steht daneben auch als Text. Namen der Server landen nur per textContent im DOM.
import { el, svgEl, fmtSeconds, fmtNumber, fmtTime, isNum } from "./util.js";
import { card, infoButton, badge } from "./ui.js";
import { t } from "./i18n.js";
import { isCalm, swing } from "./servermotion.js";

export const SELF = "self";
const MARK = { ready: "✓", waiting: "!", unknown: "?" };
const TONE = { ready: "good", waiting: "warn", unknown: "muted" };
// mine: folgt einem anderen eigenen Server.
const KINDS = ["GPS", "PPS", "PTP", "DCF77", "REFCLOCK", "NTP", "mine"];
const CLIP_FACTOR = 10;   // weiter als das Zehnfache der größten Toleranz reicht die Skala nicht

/** Quellenart eines Servers für die Skizze; null = gerade keine Quelle oder keine Auskunft. */
export function sourceKind(member) {
  if (!member?.reference || member.reference === "LOCAL") return null;
  // Ohne eigene Quelle und nicht bereit heißt Freilauf: Dann führt keine Linie zu ihm.
  if (member.own_source === false) return member.ready ? "mine" : null;
  return KINDS.includes(member.reference) ? member.reference : null;
}

/** Alle Server aus GET /api/peers, dieser zuerst. Leer ohne Eintrag. offset_s: null = nicht gemessen. */
export function serverModel(data) {
  const group = data?.group;
  const members = Array.isArray(group?.servers) ? group.servers : [];
  const peers = new Map((data?.peers || []).map((peer) => [peer.id, peer]));
  return members.filter((m) => m.id === SELF || peers.has(m.id)).map((m) => {
    const peer = peers.get(m.id);
    const ntp = peer?.status?.ntp;
    const measured = ntp && !ntp.error && isNum(ntp.offset_s);
    return { id: m.id, name: peer ? peer.name : t("pages.servermap.self"),
      state: m.ready === true ? "ready" : m.ready === false ? "waiting" : "unknown",
      source: sourceKind(m), place: isNum(m.place) ? m.place : null, seen: isNum(peer?.status?.last_ok) ? peer.status.last_ok : null,
      offset_s: peer ? (measured ? ntp.offset_s : null) : 0,
      tolerance_s: peer ? (isNum(peer.tolerance_ms) && peer.tolerance_ms > 0 ? peer.tolerance_ms : 1) / 1000 : null };
  });
}

/** Spalte der Quellenarten und Linien zu den Servern (Nummern der Zeilen). */
export function linkModel(servers) {
  // In der Reihenfolge der Server, damit sich möglichst wenige Linien kreuzen.
  const kinds = [...new Set(servers.map((s) => s.source).filter(Boolean))];
  return { kinds, links: servers.flatMap((s, row) => (s.source ? [{ id: s.id, kind: s.source, from: kinds.indexOf(s.source), row }] : [])) };
}

/** Gemeinsamer Maßstab: range_s ist der Rand der Skala. Weiter entfernte Uhren stehen am Rand (clipped). */
export function scaleModel(servers) {
  const others = servers.filter((s) => s.id !== SELF);
  const tolerance = Math.max(0, ...others.map((s) => s.tolerance_s));
  const want = Math.max(tolerance, ...others.filter((s) => s.offset_s !== null).map((s) => Math.abs(s.offset_s))) * 1.15;
  const range = Math.min(want, tolerance * CLIP_FACTOR) || 0.001;
  return { range_s: range, rows: servers.map((s) => {
    const pos = s.offset_s === null ? null : s.offset_s / range;
    return { ...s, pos: pos === null ? null : Math.min(1, Math.max(-1, pos)), clipped: pos !== null && Math.abs(pos) > 1,
      over: s.id !== SELF && s.offset_s !== null && Math.abs(s.offset_s) > s.tolerance_s };
  }) };
}

const WORDS = { mine: "mine", REFCLOCK: "refclock" };   // die übrigen Arten heißen überall gleich
const kindLabel = (kind) => (WORDS[kind] ? t(`pages.servermap.kind.${WORDS[kind]}`) : kind);
const stateText = (server) => t(`pages.servermap.state.${server.state}`);
const sourceText = (server) => (server.source ? t("pages.servermap.source", { kind: kindLabel(server.source) })
  : t(server.state === "unknown" ? "pages.servermap.source_unknown" : "pages.servermap.source_none"));

function joined(names) {
  return names.length < 2 ? names.join("") : t("pages.servermap.and", { first: names.slice(0, -1).join(", "), last: names[names.length - 1] });
}

/** Ein Satz je Server: Was bleibt, wenn er ausfällt? */
export function outageText(item, servers) {
  const nameOf = (id, start) => (id === SELF ? t(start ? "pages.servermap.self" : "pages.servermap.self_inline") : servers.find((s) => s.id === id)?.name || "?");
  const name = nameOf(item.id);
  if (item.result !== "yes") return t(`pages.servermap.outage.${item.result}`, { name });
  const by = item.by || [];
  if (by.length > 3) return t("pages.servermap.outage.yes_count", { name, count: by.length });
  return t(by.length > 1 ? "pages.servermap.outage.yes_several" : "pages.servermap.outage.yes", { name, by: joined(by.map((id) => nameOf(id))) });
}

// --- Skizze ------------------------------------------------------------------------------------------------------
const MAP = { width: 360, row: 46, box: 34, kindWidth: 108, serverX: 176 };

function svgText(x, y, text, cls) {
  const node = svgEl("text", { x, y, class: cls });
  node.textContent = text;
  return node;
}

/** Statische Skizze Quellenart → Server. Farbe, Zeichen und Text nennen denselben Zustand. */
export function drawMap(servers) {
  const { kinds, links } = linkModel(servers);
  const height = MAP.row * Math.max(servers.length, kinds.length, 1);
  const middle = (row, count) => (height / count) * (row + 0.5);
  const svg = svgEl("svg", { viewBox: `0 0 ${MAP.width} ${height}`, class: "server-map", role: "img", focusable: "false",
    "aria-label": t("pages.servermap.map_label") });
  for (const link of links) {
    const y1 = middle(link.from, kinds.length);
    const y2 = middle(link.row, servers.length);
    const [x1, x2] = [MAP.kindWidth + 1, MAP.serverX - 1];
    const mid = (x1 + x2) / 2;
    svg.append(svgEl("path", { d: `M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`, class: "map-link", "data-link": link.id,
      "data-kind": link.kind, "data-tone": TONE[servers[link.row].state] }));
  }
  kinds.forEach((kind, i) => {
    const y = middle(i, kinds.length);
    svg.append(svgEl("rect", { x: 1, y: y - MAP.box / 2, width: MAP.kindWidth, height: MAP.box, rx: 8, class: "map-box" }),
      svgText(MAP.kindWidth / 2 + 1, y + 4.5, WORDS[kind] ? t(`pages.servermap.kind_short.${WORDS[kind]}`) : kind, "map-kind"));
  });
  servers.forEach((server, i) => {
    const y = middle(i, servers.length);
    const width = MAP.width - MAP.serverX - 1;
    // Eigenes Koordinatensystem je Server: Lange Namen enden am Rand des Kastens.
    const box = svgEl("svg", { x: MAP.serverX, y: y - MAP.box / 2, width, height: MAP.box, class: "map-server",
      "data-server": server.id, "data-tone": TONE[server.state] });
    const title = svgEl("title");
    title.textContent = `${server.name}: ${stateText(server)}`;
    const letters = [...server.name];   // nach Zeichen, sonst zerfiele ein Emoji am Ende
    const name = letters.length > 18 ? `${letters.slice(0, 17).join("")}…` : server.name;
    box.append(title, svgEl("rect", { x: 0.75, y: 0.75, width: width - 1.5, height: MAP.box - 1.5, rx: 8, class: "map-box" }),
      svgText(17, MAP.box / 2 + 5, MARK[server.state], "map-mark"), svgText(32, MAP.box / 2 + 4.5, name, "map-name"));
    svg.append(box);
  });
  return svg;
}

function serverList(servers) {
  return el("ul", { class: "server-states" }, servers.map((server) => el("li", { "data-tone": TONE[server.state] },
    el("span", { class: "server-mark", "aria-hidden": "true", text: MARK[server.state] }),
    el("span", {}, el("strong", { text: server.name }), " ", el("span", { class: "server-detail", text: [stateText(server), sourceText(server), server.place ? t("pages.servermap.place", { n: server.place }) : null,
      server.seen ? t("pages.servermap.seen", { time: fmtTime(server.seen) }) : null]
      .filter(Boolean).join(" · ") })))));
}

// --- Abstand der Uhren -------------------------------------------------------------------------------------------
const percent = (pos) => `${fmtPlain(50 + pos * 48)}%`;   // 2 % Rand, damit Marken am Ende ganz zu sehen sind
const fmtPlain = (value) => String(Math.round(value * 100) / 100);

function scaleTrack(row, range) {
  const svg = svgEl("svg", { class: "clock-track", "aria-hidden": "true", focusable: "false" });
  svg.append(svgEl("line", { x1: "2%", x2: "98%", y1: "50%", y2: "50%", class: "track-line" }));
  if (row.tolerance_s !== null) {
    const half = Math.min(1, row.tolerance_s / range) * 48;
    svg.append(svgEl("rect", { x: `${fmtPlain(50 - half)}%`, width: `${fmtPlain(half * 2)}%`, y: "18%", height: "64%", class: "track-band" }));
  }
  svg.append(svgEl("line", { x1: "50%", x2: "50%", y1: "8%", y2: "92%", class: "track-zero" }));
  if (row.pos !== null) {
    svg.append(svgEl("circle", { cx: percent(row.pos), cy: "50%", r: 6, class: "track-mark", "data-server": row.id,
      "data-tone": row.over ? "warn" : "good" }));
  }
  return svg;
}

function scaleValue(row) {
  if (row.id === SELF) return el("span", { class: "muted", text: t("pages.servermap.scale.reference") });
  if (row.pos === null) return el("span", { class: "muted", text: t("pages.servermap.scale.missing") });
  return el("span", {}, el("strong", { class: "mono", text: `${fmtSeconds(row.offset_s, 3, true)}${row.clipped ? ` ${row.offset_s > 0 ? "→" : "←"}` : ""}` }), " ",
    badge(t(row.over ? "pages.servermap.scale.over" : "pages.servermap.scale.within"), row.over ? "warn" : "good"),
    row.clipped ? el("span", { class: "sr-only", text: ` ${t("pages.servermap.scale.clipped")}` }) : null);
}

/** Alle Uhren in einem Maßstab, dieser Server bei 0. */
export function drawScale(servers) {
  const { range_s: range, rows } = scaleModel(servers);
  return el("div", { class: "clock-scale" },
    el("ul", { class: "clock-rows" }, rows.map((row) => el("li", { "data-over": row.over ? "1" : "0" },
      el("span", { class: "clock-name", text: row.name }), scaleValue(row), scaleTrack(row, range)))),
    el("div", { class: "clock-axis mono", "aria-hidden": "true" },
      [-range, 0, range].map((value) => el("span", { text: value === 0 ? "0" : fmtSeconds(value, 1, true) }))));
}

// --- Pendel --------------------------------------------------------------------------------------------------------
const SWING = { max: 40, arm: 78, scale: 90 };   // größter Ausschlag in Grad, Länge des Arms, Radius der Skala

/** Ausschlag in Grad im Maßstab der Skala, nach rechts positiv; null ohne Messung. */
export function pendulumAngle(row) {
  return row.pos === null ? null : row.pos * SWING.max;
}

function arcPoint(angle, radius) {
  const rad = (angle * Math.PI) / 180;
  return `${fmtPlain(Math.sin(rad) * radius)},${fmtPlain(Math.cos(rad) * radius)}`;
}

const arc = (half) => `M${arcPoint(-half, SWING.scale)} A${SWING.scale},${SWING.scale} 0 0 0 ${arcPoint(half, SWING.scale)}`;

function pendulumValue(row) {
  if (row.pos === null) return t("pages.servermap.pendulum.still");
  return `${fmtSeconds(row.offset_s, 3, true)}, ${t(`pages.servermap.scale.${row.over ? "over" : "within"}`)}${row.clipped
    ? `, ${t("pages.servermap.scale.clipped")}` : ""}`;
}

function drawPendulum(row, range) {
  const angle = pendulumAngle(row);
  // Der Drehpunkt liegt im Nullpunkt, so dreht CSS ohne eigene Angabe um ihn.
  const svg = svgEl("svg", { viewBox: "-100 -8 200 128", class: "pendulum", "aria-hidden": "true", focusable: "false" });
  const label = (x, y, text) => svg.append(svgText(x, y, text, "pendulum-label"));
  svg.append(svgEl("path", { d: arc(SWING.max * Math.min(1, row.tolerance_s / range)), class: "pendulum-band" }),
    svgEl("path", { d: arc(SWING.max), class: "pendulum-scale" }),
    svgEl("line", { x1: 0, y1: 0, x2: 0, y2: SWING.scale + 6, class: "pendulum-zero" }));
  label(-66, 92, fmtSeconds(-range, 1, true));
  label(0, 114, "0");
  label(66, 92, fmtSeconds(range, 1, true));
  // SVG dreht im Uhrzeigersinn: Ein nach unten hängender Arm geht dabei nach links.
  const hold = svgEl("g", { transform: `rotate(${fmtPlain(-(angle ?? 0))})` });
  const arm = svgEl("g", { class: "pendulum-arm", "data-pendulum": row.id, "data-tone": angle === null ? "muted" : row.over ? "warn" : "good" });
  arm.append(svgEl("line", { x1: 0, y1: 0, x2: 0, y2: SWING.arm - 9 }), svgEl("circle", { cy: SWING.arm, r: 9 }));
  hold.append(arm);
  svg.append(hold, svgEl("circle", { r: 3.5, class: "pendulum-pivot" }));
  return { svg, arm };
}

/**
 * Abstand der Uhren als Pendel, alle im Maßstab der Skala. motion (servermotion.js) und fresh (Einträge mit neuer
 * Messung): Nur diese Pendel schwingen vom vorigen Ausschlag auf den neuen ein, alle anderen stehen.
 */
export function drawPendulums(servers, motion = null, fresh = []) {
  const { range_s: range, rows } = scaleModel(servers);
  const calm = !motion || isCalm();
  return el("div", { class: "pendulums" }, rows.filter((row) => row.id !== SELF).map((row) => {
    const { svg, arm } = drawPendulum(row, range);
    const angle = pendulumAngle(row);
    if (!calm && angle !== null && fresh.includes(row.id)) swing(arm, fmtPlain(angle - (motion.angles.get(row.id) ?? 0)));
    motion?.angles.set(row.id, angle);
    return el("figure", { "data-over": row.over ? "1" : "0" }, svg,
      el("figcaption", {}, el("strong", { text: row.name }), el("span", { text: pendulumValue(row) })));
  }));
}

/** „2 von 3 bereit“ und, wenn nötig, „1 unbekannt“. */
export function groupText(group) {
  return [t("pages.servermap.ready", { ready: fmtNumber(group.ready), total: fmtNumber(group.total) }),
    group.unknown ? t("pages.servermap.unknown", { count: fmtNumber(group.unknown) }) : null].filter(Boolean);
}

export function groupTone(group) {
  return group.ready === group.total ? "good" : group.ready || group.unknown ? "warn" : "crit";
}

/** Kopfkarte „Alle Server“; null ohne Eintrag. motion und fresh: siehe drawPendulums. */
export function allServersCard(data, motion = null, fresh = []) {
  const group = data?.group;
  const servers = serverModel(data);
  if (!group || servers.length < 2) return null;
  const rows = scaleModel(servers).rows;
  const [ready, unknown] = groupText(group);
  return card(t("pages.servermap.title"), { id: "all-servers", help: "instances_group",
    actions: el("a", { class: "button", href: "/clock?servers=1", target: "_blank", rel: "noopener", title: t("pages.servermap.wall_title"),
      text: t("pages.servermap.wall") }),
    badge: el("span", { class: "server-count" }, badge(ready, groupTone(group)), unknown ? badge(unknown, "muted") : null) },
  el("div", { class: "server-overview" },
    el("div", { class: "server-sketch" }, drawMap(servers),
      el("p", { class: "field-help", text: t("pages.servermap.pulse_note") }), serverList(servers)),
    el("div", { class: "server-facts" },
      el("h3", { class: "mini-head", text: t("pages.servermap.outage.title") }),
      el("ul", { class: "server-outage" }, (group.outage || []).filter((item) => servers.some((s) => s.id === item.id))
        .map((item) => el("li", { "data-result": item.result, text: outageText(item, servers) }))),
      el("p", { class: "field-help", text: t("pages.servermap.uplink") }),
      el("h3", { class: "mini-head" }, t("pages.servermap.scale.title"), infoButton("instances_scale", t("pages.servermap.scale.title"))),
      drawScale(servers),
      servers.length === 2 && rows[1].over ? el("p", { class: "server-doubt", role: "note", text: t("pages.servermap.scale.two") }) : null)),
  el("h3", { class: "mini-head pendulum-head" }, t("pages.servermap.pendulum.title"),
    infoButton("instances_pendulum", t("pages.servermap.pendulum.title"))),
  el("p", { class: "field-help", text: t("pages.servermap.pendulum.note", { range: fmtSeconds(scaleModel(servers).range_s, 3) }) }),
  drawPendulums(servers, motion, fresh));
}

/** Zeile für die Übersicht; null ohne Eintrag. */
export function groupLine(data) {
  if (!data?.group) return null;
  return el("p", { class: "verdict-facts server-line" }, el("a", { href: "#/system/instanzen",
    text: t("pages.servermap.line", { state: groupText(data.group).join(", ") }) }));
}
