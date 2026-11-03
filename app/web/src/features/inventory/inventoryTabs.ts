/**
 * Inventory's tab bar as URL state. Pure, so the mapping can be pinned.
 *
 * One tab is one axis of the URL: `ready`, `twofa_waiting`, a `disposition` (or two), or an
 * `availability`. Choosing a tab clears every other axis, the page and the sort, so each tab
 * opens on its own default. *Frozen & banned* is one tab over two fates (2026-11-04, at the
 * operator's request): it writes both dispositions, and a link that carries only one of them —
 * an old bookmark, the bell's link — still lands on it. The stamp on each row says which.
 */

import type { AccountStats } from "../../api/client";

export const TAB_FROZEN_BANNED = "frozen_banned";
export const TAB_TWOFA_WAITING = "twofa_waiting";

/** The fates a set-aside account can carry; each is a `disposition` on a `quarantined` row. */
export const FATES = ["banned", "frozen", "dead", "deleted", "waiting", "duplicate"] as const;
const MERGED = ["frozen", "banned"];

/** Every key a tab writes, and the paging and sorting a new tab must not inherit. */
const AXES = ["availability", "disposition", "undispositioned", TAB_TWOFA_WAITING, "ready", "page", "sort", "col.sort"];

export function tabFromParams(params: URLSearchParams): string {
  if (params.get("ready") === "true") return "ready";
  if (params.get(TAB_TWOFA_WAITING) === "true") return TAB_TWOFA_WAITING;
  const dispositions = params.getAll("disposition");
  if (dispositions.length > 0 && dispositions.every((value) => MERGED.includes(value))) return TAB_FROZEN_BANNED;
  if (dispositions.length === 1) return dispositions[0];
  if (params.get("undispositioned") === "true") return "quarantined";
  const availability = params.getAll("availability");
  if (availability.length === 1 && dispositions.length === 0) return availability[0];
  if (availability.length > 0 || dispositions.length > 0) return "multi";
  return "";
}

export function applyTab(params: URLSearchParams, value: string): URLSearchParams {
  const next = new URLSearchParams(params);
  for (const key of AXES) next.delete(key);
  if (value === "ready") next.set("ready", "true");
  else if (value === TAB_TWOFA_WAITING) next.set(TAB_TWOFA_WAITING, "true");
  else if (value === TAB_FROZEN_BANNED) MERGED.forEach((fate) => next.append("disposition", fate));
  else if ((FATES as readonly string[]).includes(value)) next.append("disposition", value);
  else if (value === "quarantined") {
    // *Set aside* is quarantine with no fate; the fated ones have tabs of their own.
    next.append("availability", "quarantined");
    next.set("undispositioned", "true");
  } else if (value && value !== "multi") next.append("availability", value);
  return next;
}

/** The count a tab shows, from the stats the bar already has. */
export function tabCountFor(
  value: string,
  stats: Pick<AccountStats, "by_availability" | "by_disposition"> & { total?: number },
): number | undefined {
  const mix = stats.by_availability ?? {};
  const dispo = stats.by_disposition ?? {};
  if (value === TAB_FROZEN_BANNED) return (dispo.frozen ?? 0) + (dispo.banned ?? 0);
  if (value === TAB_TWOFA_WAITING) return (mix.locked_2fa ?? 0) + (dispo.waiting ?? 0);
  if ((FATES as readonly string[]).includes(value)) return dispo[value] ?? 0;
  if (value === "quarantined") {
    const fated = FATES.reduce((sum, fate) => sum + (dispo[fate] ?? 0), 0);
    return (mix.quarantined ?? 0) - fated;
  }
  if (value === "") return stats.total;
  if (value === "multi" || value === "ready") return undefined;
  return mix[value] ?? 0;
}

/** Does a page arriving on these params open on *Active Stock*? Only when the link names no tab
 *  — a bell link or bookmark (`?disposition=frozen`, `?twofa_waiting=true`) already is one —
 *  and only when there is sellable stock to land on; otherwise *All* is the better first view. */
export function opensOnActiveStock(params: URLSearchParams, sellable: number): boolean {
  return tabFromParams(params) === "" && sellable > 0;
}
