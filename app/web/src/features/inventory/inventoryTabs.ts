/**
 * Inventory's tab bar as URL state. Pure, so the mapping can be pinned.
 *
 * One tab is one axis of the URL: `ready`, `twofa_waiting`, a `disposition` (or two), or an
 * `availability`. Choosing a tab clears every other axis, the page and the sort, so each tab
 * opens on its own default, and the filters that only one tab can answer (`ONE_TAB_ONLY`); the
 * others stay, and their chips say so. *Frozen & banned* is one tab over two fates (2026-11-04, at the
 * operator's request): it writes both dispositions, and a link that carries only one of them —
 * an old bookmark, the bell's link — still lands on it. The stamp on each row says which.
 */

import type { AccountStats } from "../../api/client";
import { CLIENT_FILTER_PREFIX, NOT_A_FILTER } from "./inventoryFilters.ts";

export const TAB_FROZEN_BANNED = "frozen_banned";
export const TAB_TWOFA_WAITING = "twofa_waiting";

/** The fates a set-aside account can carry; each is a `disposition` on a `quarantined` row. */
export const FATES = ["banned", "frozen", "dead", "deleted", "waiting", "duplicate"] as const;
const MERGED = ["frozen", "banned"];

/** Every key a tab writes, and the paging and sorting a new tab must not inherit. */
const AXES = ["availability", "disposition", "undispositioned", TAB_TWOFA_WAITING, "ready", "page", "sort"];

/** The filters that no row of another tab can match: only a number for sale is ready or has a
 *  reason not to be, and only a sold one has a buyer. Kept, they left *Sold 3* over an empty
 *  list. What the browser filters and sorts by itself (`col.…`) belongs to its column, and goes
 *  with it. */
const ONE_TAB_ONLY = [
  "blocker",
  "sold_to",
  "sold_by",
  "sale_status",
  "sold_quoted",
  "sold_price",
  "sold_window",
  "sold_from",
  "sold_until",
];

/** Are these params states of two tabs picked together, rather than one tab in two words? */
function statesOfTwoTabs(params: URLSearchParams): boolean {
  const outside = (allowed: string[]) => params.getAll("availability").some((state) => !allowed.includes(state));
  const fates = params.getAll("disposition");
  if (params.get(TAB_TWOFA_WAITING) === "true") {
    return outside(["locked_2fa"]) || fates.some((fate) => fate !== "waiting");
  }
  if (fates.length > 0) return outside(["quarantined"]);
  return params.get("undispositioned") === "true" && outside(["quarantined"]);
}

export function tabFromParams(params: URLSearchParams): string {
  if (params.get("ready") === "true") return "ready";
  if (statesOfTwoTabs(params)) return "multi";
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
  for (const key of [...AXES, ...ONE_TAB_ONLY]) next.delete(key);
  for (const key of [...next.keys()]) if (key.startsWith(CLIENT_FILTER_PREFIX)) next.delete(key);
  // What a country pays today is nothing to a number that has gone, and Sold has no such column.
  if (value === "sold") next.delete("worth");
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

/** Does a page arriving on these params open on *Active*? Only when the link names no tab
 *  — a bell link or bookmark (`?disposition=frozen`, `?twofa_waiting=true`) already is one —
 *  and no filter either, and only when there is sellable stock to land on; otherwise *All* is
 *  the better first view.
 *
 *  A filter is what the link is for: *Open these accounts*, after an import, showed 27 of its 38
 *  here, and a sold number looked up with Ctrl+K was not found (2026-12-26). */
export function opensOnActiveStock(params: URLSearchParams, sellable: number): boolean {
  return sellable > 0 && [...params.keys()].every((key) => NOT_A_FILTER.has(key));
}
