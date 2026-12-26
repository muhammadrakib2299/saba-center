/**
 * What an empty Inventory says, and where the rows are if they are somewhere else.
 *
 * *No accounts match these filters · Try clearing a filter* stood over every empty list. For a
 * number under another tab it did not say which one; and on *Sold*, where nothing was ever sold,
 * there was no filter to clear (`todo.md` §53, 10 and 15).
 *
 * Pure: the page hands over the counts it already has.
 */

import type { AccountFacets } from "../../api/client";
import { TAB_FROZEN_BANNED, TAB_TWOFA_WAITING } from "./inventoryTabs.ts";

export type OtherTab = { value: string; label: string; count: number };

const STATE_TAB: Record<string, [string, string]> = {
  sellable: ["sellable", "Active"],
  unverified: ["unverified", "Unverified"],
  locked_2fa: [TAB_TWOFA_WAITING, "2FA Waiting"],
  held: ["held", "Held"],
  offered: ["offered", "Offered"],
  sold: ["sold", "Sold"],
  quarantined: ["quarantined", "Set aside"],
};
const FATE_TAB: Record<string, [string, string]> = {
  waiting: [TAB_TWOFA_WAITING, "2FA Waiting"],
  frozen: [TAB_FROZEN_BANNED, "Frozen & banned"],
  banned: [TAB_FROZEN_BANNED, "Frozen & banned"],
  dead: ["dead", "Dead"],
  deleted: ["deleted", "Deleted"],
  duplicate: ["duplicate", "Duplicate"],
};

/** The other tabs these same filters find something under, most first. */
export function otherTabs(
  facets: Pick<AccountFacets, "availabilities" | "dispositions"> | undefined,
  tab: string,
): OtherTab[] {
  if (!facets) return [];
  const found = new Map<string, OtherTab>();
  const add = ([value, label]: [string, string], count: number) => {
    const seen = found.get(value);
    if (seen) seen.count += count;
    else found.set(value, { value, label, count });
  };
  // A number with a fate is *set aside* too, and shows under its fate's own tab.
  const fated = facets.dispositions.reduce((sum, fate) => sum + fate.count, 0);
  for (const state of facets.availabilities) {
    const to = STATE_TAB[state.value];
    if (to) add(to, state.value === "quarantined" ? state.count - fated : state.count);
  }
  for (const fate of facets.dispositions) if (FATE_TAB[fate.value]) add(FATE_TAB[fate.value], fate.count);
  return [...found.values()]
    .filter((other) => other.count > 0 && other.value !== tab)
    .sort((a, b) => b.count - a.count);
}

/** The two sentences of an empty list. */
export function emptyWords(at: {
  tab: string;
  filters: number;
  stock: number;
  elsewhere: OtherTab[];
}): { title: string; hint: string } {
  if (at.stock === 0) {
    return { title: "No accounts yet", hint: "Import a folder of .session and .json pairs from the Imports screen." };
  }
  if (at.filters > 0) {
    return {
      title: "No accounts match these filters here",
      hint: at.elsewhere.length ? "They match under another tab:" : "Nothing matches under any other tab either. Try clearing a filter.",
    };
  }
  if (at.tab === "sold") return { title: "Nothing sold yet", hint: "A number moves here when its sale is recorded." };
  return { title: "Nothing here now", hint: "No account is in this state." };
}
