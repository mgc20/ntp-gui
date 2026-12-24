// Geräte rund um den Server (#/clients): Mitte = dieser Server, Abstand zur Mitte = Abweichung der Uhr (logarithmisch,
// 0,1 ms bis 10 s, darüber am Rand). Geräte ohne messbare Uhr stehen auf der gestrichelten Bahn außen.
//
// Alles kommt aus echten Daten: Ein Punkt läuft genau dann zur Mitte und zurück, wenn ein Gerät seit dem letzten
// Status neu gefragt hat. Der Zeiger ist der Sekundenzeiger des Servers. Verstummte Geräte sind ein Kreuz ohne Bewegung.
// Farbe steht nie allein: jeder Zustand hat eine Form. Für Tastatur und Vorleser gibt es die Liste daneben.
import { t } from "../i18n.js";
import { el, isNum } from "../util.js";
import { card } from "../ui.js";
import { scene, isStill, isStale, offscreen, discard } from "../motion.js";
import { STATES } from "./clientstate.js";
import { clientHref } from "./clientdetail.js";

const RINGS = [[0.001, "1 ms"], [0.01, "10 ms"], [0.1, "100 ms"], [1, "1 s"]];
const CORE = 0.2;        // Scheibe des Servers, Anteil am Radius
const NEAR = 0.27;       // 0,1 ms und besser
const FAR = 0.88;        // 10 s und mehr
const LANE = 1;          // ohne messbare Uhr
const TRIP_MS = 900;     // eine Strecke Gerät → Server
const GAP = Math.PI / 3; // oben frei für die Skala
const NAMED = 5;         // so viele Auffällige tragen ihren Namen im Bild

/** Abstand zur Mitte (0 … 1) zu einer Abweichung in Sekunden; null = nicht messbar. */
export function radius(offset) {
  if (!isNum(offset)) return LANE;
  const part = (Math.log10(Math.max(Math.abs(offset), 1e-4)) + 4) / 5;
  return NEAR + (FAR - NEAR) * Math.min(1, part);
}

/** Feste Plätze im Kreis: nach Adresse sortiert, damit niemand springt, wenn sich die Liste umsortiert. Oben bleibt Platz
 * für die Beschriftung der Ringe. */
export function layout(devices) {
  const order = [...devices].sort((a, b) => (a.address < b.address ? -1 : 1));
  return order.map((d, i) => ({ ...d, angle: (GAP - Math.PI) / 2 + ((i + 0.5) / order.length) * (2 * Math.PI - GAP), r: radius(d.offset) }));
}

function mark(x, shape, px, py, size, color) {
  x.beginPath();
  if (shape === "square") x.rect(px - size, py - size, 2 * size, 2 * size);
  else if (shape === "diamond") {
    const s = size * 1.45;
    x.moveTo(px, py - s); x.lineTo(px + s, py); x.lineTo(px, py + s); x.lineTo(px - s, py); x.closePath();
  } else if (shape === "cross") {
    x.moveTo(px - size, py - size); x.lineTo(px + size, py + size);
    x.moveTo(px + size, py - size); x.lineTo(px - size, py + size);
  } else x.arc(px, py, size, 0, 7);
  if (shape === "ring" || shape === "cross") { x.lineWidth = shape === "cross" ? 2.5 : 2; x.strokeStyle = color; x.stroke(); } else { x.fillStyle = color; x.fill(); }
}

function paintGround(x, w, h, c, lane) {
  const cx = w / 2;
  const cy = h / 2;
  const R = reach(w, h);
  const glow = x.createRadialGradient(cx, cy, 0, cx, cy, R);
  glow.addColorStop(0, c.band);
  glow.addColorStop(1, clear(c.band));
  x.fillStyle = glow;
  x.beginPath(); x.arc(cx, cy, R, 0, 7); x.fill();
  x.strokeStyle = c.border;
  x.lineWidth = 1;
  for (const [value] of RINGS) { x.beginPath(); x.arc(cx, cy, radius(value) * R, 0, 7); x.stroke(); }
  if (lane) {
    x.setLineDash([3, 6]);
    x.beginPath(); x.arc(cx, cy, R, 0, 7); x.stroke();
    x.setLineDash([]);
  }
}

function paintScale(x, w, h, c) {
  const R = reach(w, h);
  x.font = "500 11px Inter, system-ui, sans-serif";
  x.textAlign = "center";
  x.textBaseline = "middle";
  for (const [value, text] of RINGS) {
    const py = h / 2 - radius(value) * R;
    const width = x.measureText(text).width + 8;
    x.fillStyle = c.surface;
    x.fillRect(w / 2 - width / 2, py - 7, width, 14);
    x.fillStyle = c.muted;
    x.fillText(text, w / 2, py);
  }
}

// Dieselbe Farbe ohne Deckkraft: „transparent“ wäre durchsichtiges Schwarz und ergäbe im hellen Thema Grau.
const clear = (color) => (/^#[0-9a-f]{8}$/i.test(color) ? `${color.slice(0, 7)}00` : "transparent");
const reach = (w, h) => Math.max(20, Math.min(w, h) / 2 - 16);
const toneOf = (c, tone) => c[tone] || c.muted;

// Ruhendes Bild: Boden, Linien, Skala, Server, Punkte und Namen. Fertig aufgebaut kommt es aus dem Speicher; gezeichnet
// wird es neu nur bei neuen Daten, anderem gewählten Gerät, anderer Größe oder anderem Thema.
function paintDevices(x, w, h, c, ui, spots) {
  const cx = w / 2;
  const cy = h / 2;
  const R = reach(w, h);
  const size = markSize(ui);
  for (const { d, p } of spots) {
    const hot = ui.hot === d.address;
    x.globalAlpha = hot ? 0.9 : spots.length > 60 ? 0.15 : 0.32;
    x.lineWidth = hot ? 2 : 1;
    x.strokeStyle = toneOf(c, STATES[d.state].tone);
    if (d.state === "silent") x.setLineDash([2, 5]);
    x.beginPath();
    x.moveTo(cx + Math.cos(d.angle) * CORE * R, cy + Math.sin(d.angle) * CORE * R);
    x.lineTo(p[0], p[1]);
    x.stroke();
    x.setLineDash([]);
  }
  x.globalAlpha = 1;
  paintScale(x, w, h, c);

  // Mitte: dieser Server.
  x.fillStyle = c.surface2;
  x.beginPath(); x.arc(cx, cy, CORE * R, 0, 7); x.fill();
  x.strokeStyle = c.accent;
  x.lineWidth = 1.5;
  x.stroke();
  x.fillStyle = c.ink;
  x.textAlign = "center";
  x.textBaseline = "middle";
  x.font = `600 ${R > 120 ? 13 : 11}px "Space Grotesk", Inter, sans-serif`;
  x.fillText(t("pages.clients.radar.center"), cx, cy);

  for (const { d, p } of spots) {
    const hot = ui.hot === d.address;
    const { tone, shape } = STATES[d.state];
    // Heller Rand trennt Punkte, die sich fast berühren.
    mark(x, "circle", p[0], p[1], size + 2, c.surface);
    mark(x, shape, p[0], p[1], hot ? size + 2 : size, toneOf(c, tone));
  }
  labels(x, spots, ui, w, h, c);
}

const markSize = (ui) => (ui.devices.length > 60 ? 3.5 : 5);

function draw(ui, f) {
  const { x, w, h, colors: c } = f;
  const cx = w / 2;
  const cy = h / 2;
  const R = reach(w, h);
  const lane = ui.devices.some((d) => d.r === LANE);
  const same = (image) => image?.node.width && image.w === w && image.h === h && image.dpr === f.dpr && image.colors === c;
  if (!same(ui.ground) || ui.ground.lane !== lane) {
    discard(ui.ground?.node);
    ui.ground = { w, h, dpr: f.dpr, colors: c, lane, node: offscreen(w, h, f.dpr, (p) => paintGround(p, w, h, c, lane)) };
  }
  x.drawImage(ui.ground.node, 0, 0, w, h);

  // Sekundenzeiger des Servers mit kurzem Nachleuchten. Er springt je Sekunde; ohne Verbindung fehlt er.
  if (!f.still && !isStale() && isNum(ui.skew) && typeof x.createConicGradient === "function") {
    const hand = ((Math.floor((Date.now() / 1000 + ui.skew) % 60) / 60) * 2 * Math.PI) - Math.PI / 2;
    const trail = x.createConicGradient(hand - Math.PI / 3, cx, cy);
    trail.addColorStop(0, clear(c.band));
    trail.addColorStop(1 / 6, c.band);
    trail.addColorStop(1 / 6 + 0.0001, clear(c.band));
    x.fillStyle = trail;
    x.beginPath(); x.arc(cx, cy, R, 0, 7); x.fill();
  }

  const at = (d, i) => {
    const part = f.still ? 1 : Math.min(1, f.grow * (1 + 0.5 * (1 - i / ui.devices.length)));
    const len = (CORE + (d.r - CORE) * part) * R;
    return [cx + Math.cos(d.angle) * len, cy + Math.sin(d.angle) * len, len];
  };
  if (f.grow < 1) {
    ui.spots = ui.devices.map((d, i) => ({ d, p: at(d, i) }));
    paintDevices(x, w, h, c, ui, ui.spots);
  } else {
    if (!same(ui.image) || ui.image.devices !== ui.devices || ui.image.hot !== ui.hot) {
      ui.spots = ui.devices.map((d, i) => ({ d, p: at(d, i) }));
      discard(ui.image?.node);
      ui.image = { w, h, dpr: f.dpr, colors: c, devices: ui.devices, hot: ui.hot,
        node: offscreen(w, h, f.dpr, (p) => paintDevices(p, w, h, c, ui, ui.spots)) };
    }
    x.drawImage(ui.image.node, 0, 0, w, h);
  }

  // Anfrage hin (Farbe der Geräte), Antwort zurück (Farbe der Zeit), dann ein Ring am Gerät.
  let answering = 0;
  if (!f.still && ui.trips.length) {
    ui.trips = ui.trips.filter((trip) => f.now - trip.start < 3 * TRIP_MS);
    const places = new Map(ui.spots.map((spot) => [spot.d.address, spot]));
    for (const trip of ui.trips) {
      const spot = places.get(trip.address);
      const age = (f.now - trip.start) / TRIP_MS;
      if (!spot || age < 0) continue;
      const [px, py, len] = spot.p;
      if (age < 2) {
        const part = age < 1 ? 1 - age : age - 1;
        const r = CORE * R + (len - CORE * R) * (part * part * (3 - 2 * part));
        if (Math.abs(age - 1) < 0.25) answering = Math.max(answering, 1 - Math.abs(age - 1) * 4);
        mark(x, "circle", cx + Math.cos(spot.d.angle) * r, cy + Math.sin(spot.d.angle) * r, 3.2, age < 1 ? c.dev : c.accent);
      } else {
        x.globalAlpha = 3 - age;
        x.strokeStyle = c.accent;
        x.lineWidth = 1.5;
        x.beginPath(); x.arc(px, py, markSize(ui) + (age - 2) * 14, 0, 7); x.stroke();
        x.globalAlpha = 1;
      }
    }
  }
  if (answering) {
    x.strokeStyle = c.accent;
    x.lineWidth = 1.5 + answering * 2.5;
    x.beginPath(); x.arc(cx, cy, CORE * R, 0, 7); x.stroke();
  }
  ui.scene?.fps(f.grow < 1 || ui.trips.length ? 30 : 1);   // in Ruhe reicht ein Bild je Sekunde
}

const hits = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];

/**
 * Platz für ein Namensschild am Punkt p: rechts oder links (nach außen zuerst), sonst etwas höher oder tiefer. Rückgabe
 * [links, oben, rechts, unten] ohne Überschneidung mit den Flächen in taken und innerhalb des Bildes, sonst null.
 */
export function labelPlace(p, width, w, h, taken) {
  const out = p[0] >= w / 2 ? 1 : -1;
  const tries = [];
  for (const dy of [0, -13, 13, -22, 22]) for (const side of [out, -out]) tries.push([side * (dy ? 8 : 11), dy]);
  tries.push([0, -19], [0, 19]);
  for (const [dx, dy] of tries) {
    const left = dx > 0 ? p[0] + dx : dx < 0 ? p[0] + dx - width : p[0] - width / 2;
    const box = [left - 3, p[1] + dy - 8, left + width + 3, p[1] + dy + 8];
    if (box[0] >= 0 && box[1] >= 0 && box[2] <= w && box[3] <= h && !taken.some((o) => hits(box, o))) return box;
  }
  return null;
}

/** Namen an den Auffälligen und am gewählten Gerät. Sie weichen Punkten, Skala, Server und einander aus; ohne freien Platz
 * bleibt der Name weg, beim gewählten Gerät steht er unter dem Bild. */
function labels(x, spots, ui, w, h, c) {
  const notable = spots.filter(({ d }) => STATES[d.state].rank < STATES.ok.rank)
    .sort((a, b) => STATES[a.d.state].rank - STATES[b.d.state].rank);
  const few = spots.length <= 12 ? spots.filter((s) => !notable.includes(s)) : [];
  const hot = spots.filter(({ d }) => d.address === ui.hot);
  const R = reach(w, h);
  const core = CORE * R + 2;
  const size = markSize(ui) + 2;
  const taken = [[w / 2 - core, h / 2 - core, w / 2 + core, h / 2 + core],
    ...RINGS.map(([value]) => [w / 2 - 28, h / 2 - radius(value) * R - 8, w / 2 + 28, h / 2 - radius(value) * R + 8]),
    ...spots.map(({ p }) => [p[0] - size, p[1] - size, p[0] + size, p[1] + size])];
  x.textBaseline = "middle";
  x.textAlign = "left";
  for (const { d, p } of new Set([...hot, ...notable.slice(0, NAMED), ...few])) {
    x.font = `${d.address === ui.hot ? 600 : 500} 12px Inter, system-ui, sans-serif`;
    const full = d.name || d.address;
    const text = full.length > 20 ? `${full.slice(0, 19)}…` : full;
    const box = labelPlace(p, x.measureText(text).width, w, h, taken);
    if (!box) continue;
    taken.push(box);
    x.globalAlpha = 0.82;
    x.fillStyle = c.surface;
    x.fillRect(box[0], box[1], box[2] - box[0], box[3] - box[1]);
    x.globalAlpha = 1;
    x.fillStyle = d.address === ui.hot ? c.ink : c.ink2;
    x.fillText(text, box[0] + 3, (box[1] + box[3]) / 2);
  }
}

function nearest(ui, event) {
  const box = ui.canvas.getBoundingClientRect();
  const px = event.clientX - box.left;
  const py = event.clientY - box.top;
  let best = null;
  for (const { d, p } of ui.spots || []) {
    const far = Math.hypot(p[0] - px, p[1] - py);
    if (far < 22 && (!best || far < best.far)) best = { d, far };
  }
  return best ? best.d : null;
}

function captionText(ui) {
  const d = ui.devices.find((item) => item.address === ui.hot);
  if (!d) {
    // Ganz außen heißt nicht „ganz falsch“: Die gestrichelte Bahn braucht ihre eigene Erklärung.
    const lane = ui.devices.some((item) => item.r === LANE) ? ` ${t("pages.clients.radar.lane")}` : "";
    return [el("span", { text: t("pages.clients.radar.legend") + lane })];
  }
  return [el("a", { href: clientHref(d.address), text: d.name || d.address }), " ",
    el("span", { text: [t(`pages.clients.state.${d.state}`), d.offsetText, d.lastText].filter(Boolean).join(" · ") })];
}

/** Ein Gerät hervorheben, im Bild und in der Liste zugleich (null = keins). */
export function highlight(ctx, address) {
  const ui = ctx.uiState.clientRadar;
  if (!ui || ui.hot === address) return;
  ui.hot = address;
  ui.caption?.replaceChildren(...captionText(ui));
  for (const row of document.querySelectorAll("#main [data-address]")) row.classList.toggle("is-hot", row.dataset.address === address);
  ui.scene?.invalidate();
}

function createUi(ctx) {
  const canvas = el("canvas", { class: "radar-canvas", role: "img" });
  const ui = { canvas, devices: [], trips: [], asked: new Map(), hot: null, skew: null };
  let touched = false;
  canvas.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch") return;
    const d = nearest(ui, event);
    canvas.classList.toggle("is-link", Boolean(d));
    highlight(ctx, d ? d.address : null);
  });
  canvas.addEventListener("pointerleave", (event) => { if (event.pointerType !== "touch") highlight(ctx, null); });
  canvas.addEventListener("pointerdown", (event) => { touched = event.pointerType === "touch"; });
  // Maus: Klick öffnet das Gerät. Finger: Tippen wählt es, der Link steht dann unter dem Bild.
  canvas.addEventListener("click", (event) => {
    const d = nearest(ui, event);
    if (touched) highlight(ctx, d ? d.address : null);
    else if (d) window.location.hash = clientHref(d.address).slice(1);
  });
  return ui;
}

/** Neue Anfragen seit dem letzten Status: time = Serverzeit der letzten Anfrage je Gerät. */
export function newRequests(asked, devices, now) {
  const fresh = [];
  for (const d of devices) {
    if (!isNum(d.age)) continue;
    const time = now - d.age;
    const before = asked.get(d.address);
    asked.set(d.address, before === undefined ? time : Math.max(time, before));
    // Ganze Sekunden in beiden Werten: erst ab 2 s Abstand sicher eine neue Anfrage.
    if (before !== undefined && time - before >= 2) fresh.push(d.address);
  }
  return fresh;
}

/** Karte mit dem Bild. devices: [{ address, name, state, offset, age, offsetText, lastText }], now: Serverzeit. */
export function radarCard(ctx, devices, now) {
  const ui = ctx.uiState.clientRadar || (ctx.uiState.clientRadar = createUi(ctx));
  ui.devices = layout(devices);
  const skew = now - Date.now() / 1000;
  if (!isNum(ui.skew) || Math.abs(skew - ui.skew) > 1.5) ui.skew = skew;
  const fresh = newRequests(ui.asked, devices, now);
  if (fresh.length && !isStill()) {
    const start = globalThis.performance.now();
    ui.trips.push(...fresh.slice(0, 40).map((address, i) => ({ address, start: start + i * 180 })));
  }
  if (ui.hot && !devices.some((d) => d.address === ui.hot)) ui.hot = null;
  const count = (key) => devices.filter((d) => d.state === key).length;
  ui.canvas.setAttribute("aria-label", t("pages.clients.radar.label", { total: devices.length, ok: count("ok"),
    wrong: count("wrong"), silent: count("silent") }));
  ui.caption = el("p", { class: "radar-caption" }, captionText(ui));
  ctx.afterRender(() => { ui.scene = scene(ui.canvas, { draw: (f) => draw(ui, f), animate: true, fps: ui.trips.length ? 30 : 1 }); });
  return card(t("pages.clients.radar.title"), { class: "radar-card" }, ui.canvas, ui.caption);
}
