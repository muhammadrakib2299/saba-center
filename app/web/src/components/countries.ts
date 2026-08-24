/**
 * Country names and dial codes, from what the browser already knows.
 *
 * `Intl.DisplayNames` ships with every modern browser and is what the operating system
 * itself uses for region names, so "ES" becomes "Spain" without a table to maintain. The
 * API also sends a name for account rows; this is the fallback for every other place a
 * bare ISO code appears (the price matrix, sales, charts).
 */

const cache = new Map<string, string>();
let names: Intl.DisplayNames | null | undefined;

function displayNames(): Intl.DisplayNames | null {
  if (names !== undefined) return names;
  try {
    names = new Intl.DisplayNames(["en"], { type: "region" });
  } catch {
    names = null;
  }
  return names;
}

/** `es` → `Spain`. An unknown code comes back as itself, upper-cased, never blank. */
export function countryName(iso: string | null | undefined): string {
  if (!iso) return "Unknown";
  const code = iso.toUpperCase();
  const hit = cache.get(code);
  if (hit) return hit;
  let name = code;
  try {
    name = displayNames()?.of(code) ?? code;
  } catch {
    name = code;
  }
  cache.set(code, name);
  return name;
}

/** The ISO code, upper-cased, or `??` when the number could not be resolved. */
export function isoLabel(iso: string | null | undefined): string {
  return iso ? iso.toUpperCase() : "??";
}
