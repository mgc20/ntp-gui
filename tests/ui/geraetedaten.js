// Erfundene Geräte für die Rundgänge: beantwortet GET und POST /api/clients/devices im Browser aus devices_beispiel.json,
// mit Zeiten von heute. Namen und Entfernen wirken wie im Server, alles andere bleibt, wie es ist.
const fs = require("fs");
const path = require("path");

const RAW = fs.readFileSync(path.join(__dirname, "devices_beispiel.json"), "utf8");
const TIMES = ["first_seen", "last_seen", "last_attempt", "last_ok"];

function example() {
  const { devices } = JSON.parse(RAW);
  const shift = Date.now() / 1000 - devices.now;
  const move = (item) => { for (const key of TIMES) if (item && typeof item[key] === "number") item[key] += shift; };
  devices.now += shift;
  for (const row of devices.devices) { move(row); move(row.entry); move(row.check); }
  return devices;
}

/** page.route für eine Seite oder einen Browser-Kontext. Rückgabe: { data, posts, down }; data darf der Rundgang ändern,
 * down = true lässt jede Abfrage scheitern. */
async function fakeDevices(target, change = () => {}) {
  const state = { data: example(), posts: [], down: false };
  change(state.data);
  await target.route("**/api/clients/devices", async (route) => {
    const list = state.data.devices;
    if (state.down) { await route.fulfill({ status: 503, json: { error: "Gerade nicht erreichbar.", code: "INTERNAL" } }); return; }
    if (route.request().method() === "GET") { await route.fulfill({ json: state.data }); return; }
    const body = route.request().postDataJSON();
    state.posts.push(body);
    const ids = body.items.map((item) => item.id);
    if (body.name === "Doppelt") { await route.fulfill({ status: 422, json: { error: "Den Namen gibt es schon.", code: "VALIDATION", field: "name" } }); return; }
    const known = list.find((row) => row.id === ids[0]);
    if (body.action === "update" && known?.rev && body.items[0].rev !== known.rev) {   // an der Adresse fragt inzwischen ein anderes Gerät
      await route.fulfill({ status: 409, json: { error: "Hier fragt inzwischen ein anderes Gerät. Lade die Liste neu.", code: "DEVICE_CHANGED" } });
      return;
    }
    if (body.action === "confirm" || body.action === "reject") {
      known.suggestion = null;
      await route.fulfill({ json: { device: known } });
      return;
    }
    if (body.action === "update") {
      const at = list.findIndex((row) => row.id === ids[0]);
      const id = ids[0].startsWith("ip:") ? `d:${String(at).padStart(10, "0")}` : ids[0];
      list[at] = { ...list[at], id, name: body.name || null, new: false };
      await route.fulfill({ json: { device: list[at] } });
    } else if (body.action === "remove") {
      state.data.devices = list.filter((row) => !ids.includes(row.id));
      await route.fulfill({ json: { removed: ids.length } });
    } else {
      for (const row of list) if (ids.includes(row.id) && body.action === "mute") row.mute = body.mute;
      await route.fulfill({ json: { updated: ids.length } });
    }
  });
  return state;
}

module.exports = { example, fakeDevices };
