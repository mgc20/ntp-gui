// Dialog „Gerät verwalten“: Name, Notiz, Nachrichten, Grenzen, Prüfung, Adressen und Entfernen an einer Stelle.
// Bis der Dialog steht, führen die Aufrufe an die Stellen, an denen das heute geht.
import { apiPost } from "../util.js";
import { toast } from "../ui.js";
import { t } from "../i18n.js";
import { useDevices, refreshDevices, deviceView, deviceHref } from "../devicemodel.js";

const OWN_DEVICES = "#/clients?s=eigene-geraete";
const NAMES_MAX = 5;

function go(hash) {
  if (window.location.hash !== hash) window.location.hash = hash;
}

/** Gerät verwalten. id: Kennung aus /api/clients/devices ("d:…", "ip:…", "own:…"); focus: Feld, das den Fokus bekommt. */
export function openDevice(ctx, id, { focus = null } = {}) {
  const known = useDevices(ctx)?.devices?.find((device) => device.id === id);
  go(deviceHref(known || { id, main: id.startsWith("ip:") ? id.slice(3) : null }));
}

/** Gerät hinzufügen, das regelmäßig geprüft wird. */
export function openNewDevice(ctx) {
  go(OWN_DEVICES);
}

/** Einstellungen der Liste. focus: "server_ip" für „Adresse dieses Servers“. */
export function openListSettings(ctx, { focus = null } = {}) {
  go(OWN_DEVICES);
}

/**
 * Rückfrage und Entfernen in einem. devices: Zeilen aus /api/clients/devices.
 * Promise: true = entfernt (Liste wird neu geholt), false = abgebrochen oder fehlgeschlagen (Grund wurde schon gezeigt).
 */
export async function confirmRemove(ctx, devices) {
  if (!devices.length) return false;
  const names = devices.slice(0, NAMES_MAX).map((device) => deviceView(device, 0).label);
  const name = names.join(", ") + (devices.length > NAMES_MAX ? " …" : "");
  if (!window.confirm(t("pages.owndevices.delete_confirm", { name }))) return false;
  try {
    await apiPost("/api/clients/devices", { action: "remove", items: devices.map(({ id, rev }) => ({ id, rev })) });
  } catch (error) {
    toast(error.message, "crit");
    return false;
  }
  refreshDevices(ctx);
  return true;
}
