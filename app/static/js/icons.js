// Strichsymbole der Oberfläche (24 × 24, Strich in Schriftfarbe). Nur feste Pfade, keine fremden Dateien.
import { svgEl } from "./util.js";

const PATHS = {
  brand: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16 16l5 5",
  overview: "M4 11l8-7 8 7v9h-5v-6H9v6H4z",
  sources: "M12 3v6m0 6v6M3 12h6m6 0h6M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  gps: "M12 21s-7-6-7-11a7 7 0 0 1 14 0c0 5-7 11-7 11zM12 8a2 2 0 1 0 0 4 2 2 0 0 0 0-4z",
  clients: "M3 5h18v11H3zM8 20h8M12 16v4",
  instances: "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01",
  uhr: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2",
  autopilot: "M20 12a8 8 0 1 1-2.6-5.9M20 3v4h-4M8.5 12.2l2.5 2.5 4.5-5",
  notify: "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4",
  settings: "M4 7h10m4 0h2M4 17h4m4 0h8M16 5v4M10 15v4",
  diagnose: "M3 12h4l3-7 4 14 3-7h4",
  help: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17h.01",
  // Geräte → Gerät einrichten (pages/clients.js)
  router: "M4 14h16v6H4zM8 17h.01M12 17h4M12 14v-4M8 7a6 6 0 0 1 8 0M5.5 4a10 10 0 0 1 13 0",
  terminal: "M3 4h18v16H3zM7 9l3 3-3 3M13 15h4",
  laptop: "M5 5h14v10H5zM2 19h20",
  many: "M8 3h13v9H8zM16 12v4H3V7h5M3 20h13",
  redirect: "M4 6h7a4 4 0 0 1 4 4v8M11 14l4 4 4-4M4 18h4",
  play: "M7 5l12 7-12 7z",
  pause: "M8 5v14M16 5v14",
  hardware: "M10 4a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0zM12 9v8",
  more: "M5 12h.01M12 12h.01M19 12h.01",
};

/** Symbol zu einem Namen (Navigationseintrag aus routes.js, „search“, „more“); unbekannt: null. */
export function icon(name, size = 20) {
  if (!Object.prototype.hasOwnProperty.call(PATHS, name)) return null;
  const node = svgEl("svg", { class: "icon", viewBox: "0 0 24 24", width: size, height: size, "aria-hidden": "true",
    fill: "none", stroke: "currentColor", "stroke-width": name === "more" ? 2.6 : 1.8, "stroke-linecap": "round",
    "stroke-linejoin": "round" });
  node.append(svgEl("path", { d: PATHS[name] }));
  return node;
}
