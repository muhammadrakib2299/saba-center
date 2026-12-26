/**
 * Read-side trust checks for the Inventory page.
 *
 * These functions do not create business rules: they only decide whether the existing
 * inventory.stats/list_accounts responses form an actionable presentation.
 */

export function inventoryAccountsQueryKey(query) {
  return ["accounts", query];
}

/** What a query carries beside its filters: which page, how long, in what order. */
const PAGING = new Set(["page", "page_size", "sort"]);

/** *False* is a choice of its own — `stale=false` is *Fresh*, `has_notes=false` is *No note* —
 *  and a filter nobody set is `undefined`. */
function isSet(value) {
  if (Array.isArray(value)) return value.length > 0;
  return value !== undefined && value !== null && value !== "";
}

/**
 * The filters a query carries, read off the query itself.
 *
 * A list of names stood here, and the column filters written after it were never added: what
 * is ready, the exit, the dates, the notes. *Ready to sell now* was then taken for *Active
 * Stock* alone, its 84 rows were held against that tab's 116, and the page said *Totals do not
 * reconcile* for as long as the filter was on, with Verify, Sell and More off and *Refresh
 * both* unable to end it (2026-12-26). A filter this file was never taught must leave the pair
 * uncompared, never compared with the count of something else.
 */
function filtersFor(query) {
  return Object.keys(query).filter((name) => !PAGING.has(name) && isSet(query[name]));
}

/**
 * Return a comparable result count when the existing stats response has that exact slice.
 * `undefined` means the query combines axes for which the API has no aggregate, not zero.
 *
 * Two filters look as if they have one and do not. `?stale=true` lists every account past its
 * verification window in any state, while `stats.stale` counts only sellable and held ones —
 * the Dashboard's *needs re-verifying* — so one stale sold account made that view disagree for
 * good. A lone `undispositioned` lists every account with no fate, sellable and sold included;
 * only the Set aside tab's pairing with `quarantined` has a count of its own.
 */
export function expectedInventoryResultTotal(query, stats) {
  const filters = filtersFor(query);
  const availability = query.availability ?? [];
  const disposition = query.disposition ?? [];
  const liveness = query.liveness ?? [];
  const byAvailability = stats.by_availability ?? {};
  const byDisposition = stats.by_disposition ?? {};
  const byLiveness = stats.by_liveness ?? {};
  const sum = (values, counts) => values.reduce((total, value) => total + (counts[value] ?? 0), 0);

  if (filters.length === 0) return stats.total;
  if (filters.length === 1 && filters[0] === "availability") return sum(availability, byAvailability);
  if (filters.length === 1 && filters[0] === "disposition") return sum(disposition, byDisposition);
  if (filters.length === 1 && filters[0] === "liveness") return sum(liveness, byLiveness);
  if (filters.length === 1 && filters[0] === "twofa_wall") return stats.twofa_wall;
  if (filters.length === 1 && filters[0] === "country_ambiguous") return stats.country_ambiguous;
  if (filters.length === 1 && filters[0] === "twofa_waiting" && query.twofa_waiting) {
    return (byAvailability.locked_2fa ?? 0) + (byDisposition.waiting ?? 0);
  }
  if (
    filters.length === 2 &&
    filters.includes("availability") &&
    filters.includes("undispositioned") &&
    availability.length === 1 &&
    availability[0] === "quarantined" &&
    query.undispositioned
  ) {
    return Math.max(0, (byAvailability.quarantined ?? 0) - sum(Object.keys(byDisposition), byDisposition));
  }
  if (filters.length === 1 && filters[0] === "ready" && query.ready) return stats.ready;
  return undefined;
}

export function availabilityCountTotal(stats) {
  if (!stats || !Number.isInteger(stats.total) || !stats.by_availability) return undefined;
  const counts = Object.values(stats.by_availability);
  if (counts.some((count) => !Number.isInteger(count) || count < 0)) return undefined;
  return counts.reduce((total, count) => total + count, 0);
}

/**
 * Decide whether a list/stats pair is safe to present as current or to use for bulk actions.
 * Errors with cached data are explicitly stale; a filter transition with placeholder rows is
 * explicitly refreshing; mismatched totals are not actionable.
 *
 * A poll of the view already on screen is none of those. The page asks again every 3–20 s, and
 * calling every poll *refreshing* took the checkbox column, the selection bar and the Sell
 * dialog's tick away for the length of each request, several times a minute. The rows are still
 * this view's last answer while the next one is on its way. And while one of the two answers has
 * landed and the other has not, the pair on screen is half old and half new — comparing the
 * two then reports a disagreement that is only a timing, so they are compared once both land.
 */
export function inventorySnapshotState({
  stats,
  accounts,
  query,
  statsError = false,
  accountsError = false,
  statsFetching = false,
  accountsFetching = false,
  accountsPlaceholder = false,
}) {
  const hasStats = !!stats;
  const hasAccounts = !!accounts;
  let state;

  if ((statsError && !hasStats) || (accountsError && !hasAccounts)) {
    state = "error";
  } else if (statsError || accountsError) {
    state = "stale";
  } else if (!hasStats || !hasAccounts) {
    state = "loading";
  } else if (accountsPlaceholder) {
    state = "refreshing";
  } else {
    const settled = !statsFetching && !accountsFetching;
    const bucketsAddUp = availabilityCountTotal(stats) === stats.total;
    const expected = expectedInventoryResultTotal(query, stats);
    const rowsAgree = !settled || expected === undefined || expected === accounts.total;
    state = !bucketsAddUp || !rowsAgree
      ? "reconciling"
      : stats.total === 0 && accounts.total === 0 && filtersFor(query).length === 0
        ? "empty"
        : "ready";
  }

  return {
    state,
    countsAvailable: hasStats,
    canBulkAct: state === "ready",
    availabilityTotal: hasStats ? availabilityCountTotal(stats) : undefined,
    expectedFilteredTotal: hasStats ? expectedInventoryResultTotal(query, stats) : undefined,
  };
}

/** Refuse a side effect if the UI snapshot stopped being actionable after a dialog opened. */
export function runIfInventoryActionable(snapshot, action) {
  if (!snapshot?.canBulkAct) {
    throw new Error("Inventory data is loading, stale, or inconsistent; refresh before acting.");
  }
  return action();
}
