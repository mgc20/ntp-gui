// Abgleich vor dem Speichern: Das Dashboard schickt Profile, Quellen und Listen immer als Ganzes. Wer sie auf einem
// alten Stand aufbaut, löscht Änderungen aus einem anderen Fenster. Hier stehen die Vergleiche dafür, ohne DOM.

function sorted(value) {
  if (Array.isArray(value)) return value.map(sorted);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort().map((key) => [key, sorted(value[key])]));
  }
  return value;
}

/** Gleicher Inhalt? Die Reihenfolge der Schlüssel zählt nicht, die der Listeneinträge schon. */
export function sameValue(a, b) {
  return JSON.stringify(sorted(a)) === JSON.stringify(sorted(b));
}

/** Wert eines Felds aus der Antwort von GET /api/settings. */
export function settingValue(schema, key) {
  return (Array.isArray(schema?.fields) ? schema.fields : []).find((field) => field.key === key)?.value;
}

// Quellen je Art und Name (so prüft auch der Server auf doppelte Einträge); null bei doppelten Einträgen.
function byHost(list) {
  const map = new Map();
  for (const row of Array.isArray(list) ? list : []) {
    const key = `${row.type}|${String(row.host ?? "").trim().toLowerCase()}`;
    if (map.has(key)) return null;
    map.set(key, row);
  }
  return map;
}

/**
 * Eigene Änderungen an der Quellenliste (base → mine) in den aktuellen Stand des Servers (theirs) übernehmen.
 * clash: Dieselbe Quelle wurde auf beiden Seiten verschieden geändert – in list steht dann die eigene Fassung.
 */
export function mergeSources(base, mine, theirs) {
  if (sameValue(base, theirs)) return { list: mine, clash: false };
  const [before, own, now] = [byHost(base), byHost(mine), byHost(theirs)];
  if (!before || !own || !now) return { list: mine, clash: true };
  const result = new Map(now);
  let clash = false;
  for (const key of new Set([...before.keys(), ...own.keys()])) {
    if (sameValue(before.get(key), own.get(key))) continue;
    if (!sameValue(before.get(key), now.get(key)) && !sameValue(own.get(key), now.get(key))) clash = true;
    if (own.has(key)) result.set(key, own.get(key));
    else result.delete(key);
  }
  return { list: [...result.values()], clash };
}
