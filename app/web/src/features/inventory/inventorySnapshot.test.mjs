import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { QueryClient } from "@tanstack/query-core";

import {
  inventoryAccountsQueryKey,
  inventorySnapshotState,
  runIfInventoryActionable,
} from "./inventorySnapshot.js";
import { buildAccountQuery, BUILTIN_PRESETS } from "./inventoryFilters.ts";

const emptyQuery = {};
const threeAccounts = {
  total: 3,
  by_availability: { sellable: 1, sold: 1, quarantined: 1 },
  by_disposition: { dead: 1 },
  by_liveness: { alive: 2, dead: 1 },
  ready: 1,
  twofa_wall: 0,
  stale: 2,
  country_ambiguous: 1,
};
const allRows = { total: 3 };

test("unresolved first-load requests are loading, not a zero inventory, and cannot bulk-act", () => {
  const view = inventorySnapshotState({
    stats: null,
    accounts: null,
    query: emptyQuery,
    statsFetching: true,
    accountsFetching: true,
  });

  assert.equal(view.state, "loading");
  assert.equal(view.countsAvailable, false);
  assert.equal(view.canBulkAct, false);
  assert.equal(view.availabilityTotal, undefined);
});

test("an initial API failure is not a genuine empty inventory", () => {
  const view = inventorySnapshotState({
    stats: null,
    accounts: null,
    query: emptyQuery,
    statsError: true,
    accountsError: true,
  });

  assert.equal(view.state, "error");
  assert.equal(view.countsAvailable, false);
  assert.equal(view.canBulkAct, false);
});

test("a failed refresh with cached data is explicitly stale and disables bulk actions", () => {
  const view = inventorySnapshotState({
    stats: threeAccounts,
    accounts: allRows,
    query: emptyQuery,
    statsError: true,
  });

  assert.equal(view.state, "stale");
  assert.equal(view.countsAvailable, true);
  assert.equal(view.canBulkAct, false);
});

test("a previous-filter placeholder is explicit and non-actionable", () => {
  const placeholder = inventorySnapshotState({
    stats: threeAccounts,
    accounts: { total: 3 },
    query: { availability: ["sellable"] },
    accountsPlaceholder: true,
  });

  assert.equal(placeholder.state, "refreshing");
  assert.equal(placeholder.canBulkAct, false);
});

test("a poll of the view already on screen keeps it actionable", () => {
  // The page polls every 3–20 s. Calling each poll non-actionable took the checkboxes, the
  // selection bar and the Sell dialog's tick away for the length of every request.
  for (const fetching of [{ accountsFetching: true }, { statsFetching: true }, { accountsFetching: true, statsFetching: true }]) {
    const view = inventorySnapshotState({ stats: threeAccounts, accounts: allRows, query: emptyQuery, ...fetching });
    assert.equal(view.state, "ready", JSON.stringify(fetching));
    assert.equal(view.canBulkAct, true, JSON.stringify(fetching));
  }
});

test("a half-arrived pair is not a disagreement; the same pair once settled is", () => {
  // The rows came back with the account the worker just verified; the counts are still the
  // previous answer. That is a timing until both have landed.
  const halfArrived = inventorySnapshotState({
    stats: threeAccounts,
    accounts: { total: 2 },
    query: { availability: ["sellable"] },
    statsFetching: true,
  });
  const settled = inventorySnapshotState({
    stats: threeAccounts,
    accounts: { total: 2 },
    query: { availability: ["sellable"] },
  });

  assert.equal(halfArrived.state, "ready");
  assert.equal(settled.state, "reconciling");
  assert.equal(settled.canBulkAct, false);
});

test("counts that do not add up are reconciling even while a poll is in flight", () => {
  // Not a timing: one response disagreeing with itself.
  const view = inventorySnapshotState({
    stats: { ...threeAccounts, by_availability: { sellable: 1, sold: 1 } },
    accounts: allRows,
    query: emptyQuery,
    accountsFetching: true,
  });

  assert.equal(view.state, "reconciling");
});

test("Dashboard total, Inventory All total and availability buckets reconcile", () => {
  const view = inventorySnapshotState({ stats: threeAccounts, accounts: allRows, query: emptyQuery });

  assert.equal(view.state, "ready");
  assert.equal(view.availabilityTotal, threeAccounts.total);
  assert.equal(view.canBulkAct, true);
});

test("a response whose state counts or comparable filtered total disagree is non-actionable", () => {
  const badBuckets = inventorySnapshotState({
    stats: { ...threeAccounts, by_availability: { sellable: 1, sold: 1 } },
    accounts: allRows,
    query: emptyQuery,
  });
  const badFilter = inventorySnapshotState({
    stats: threeAccounts,
    accounts: { total: 0 },
    query: { availability: ["sellable"] },
  });

  assert.equal(badBuckets.state, "reconciling");
  assert.equal(badBuckets.canBulkAct, false);
  assert.equal(badFilter.state, "reconciling");
  assert.equal(badFilter.expectedFilteredTotal, 1);
});

test("a valid single-state filter reconciles to its existing aggregate count", () => {
  const view = inventorySnapshotState({
    stats: threeAccounts,
    accounts: { total: 1 },
    query: { availability: ["sellable"] },
  });

  assert.equal(view.state, "ready");
  assert.equal(view.expectedFilteredTotal, 1);
});

test("every supported single-axis filter reconciles to its existing stats bucket", () => {
  const cases = [
    [{ liveness: ["dead"] }, 1],
    [{ disposition: ["dead"] }, 1],
    [{ ready: true }, 1],
    [{ twofa_waiting: true }, 0],
    [{ twofa_wall: true }, 0],
    [{ country_ambiguous: true }, 1],
    [{ availability: ["quarantined"], undispositioned: true }, 0],
  ];

  for (const [query, count] of cases) {
    const view = inventorySnapshotState({ stats: threeAccounts, accounts: { total: count }, query });
    assert.equal(view.state, "ready", `query ${JSON.stringify(query)}`);
    assert.equal(view.expectedFilteredTotal, count, `query ${JSON.stringify(query)}`);
  }
});

test("a filter whose list counts a different set from its stats bucket is not compared", () => {
  // `stats.stale` counts sellable and held accounts only and `?stale=true` lists every state, so
  // the two differ whenever a sold or set-aside account is past its window. A lone
  // `undispositioned` lists every unfated account — here the sellable and the sold one.
  const cases = [
    [{ stale: true }, 3],
    [{ undispositioned: true }, 2],
  ];

  for (const [query, count] of cases) {
    const view = inventorySnapshotState({ stats: threeAccounts, accounts: { total: count }, query });
    assert.equal(view.state, "ready", `query ${JSON.stringify(query)}`);
    assert.equal(view.expectedFilteredTotal, undefined, `query ${JSON.stringify(query)}`);
  }
});

/** What the page sends for an address, exactly as the page builds it. */
const asked = (search) =>
  buildAccountQuery(new URLSearchParams(search), { page: 1, pageSize: 50, defaultSort: "-imported_at" });

test("none of the page's own views pauses the bulk actions", () => {
  // Seen 2026-12-26: *Ready to sell now* listed 84 of 116, was held against the whole *Active*
  // tab, and said *Totals do not reconcile* for as long as it was open, with Verify,
  // Sell and More off. *Refresh both* could not end it: nothing had moved.
  for (const preset of BUILTIN_PRESETS) {
    const query = asked(preset.build(new Date("2026-12-26T10:00:00Z")));
    const view = inventorySnapshotState({ stats: threeAccounts, accounts: { total: 0 }, query });
    assert.equal(view.state, "ready", `${preset.name}: ${JSON.stringify(query)}`);
    assert.equal(view.canBulkAct, true, preset.name);
  }
});

test("a filter the counts know nothing about is not compared with them", () => {
  // Every filter the page can send, one at a time beside *Active*, read off the query the
  // page builds: a filter added later is asked here without anybody remembering to.
  const sample = { page: 2, page_size: 100, sort: "phone" };
  const lists = ["liveness", "disposition", "country", "twofa", "proxy_health", "proxy_provider",
    "reg_outcome", "import_ids", "blocker", "sold_to", "sold_by", "sale_status"];
  const names = Object.keys(asked("")).filter((name) => !(name in sample) && name !== "availability");
  assert.ok(names.length >= 24, `the page sends ${names.length} filters`);

  for (const name of names) {
    // *False* is a filter of its own: `stale=false` is *Fresh*, `has_notes=false` is *No note*.
    for (const value of lists.includes(name) ? [["x"]] : [true, false, "2026-12-26"]) {
      const query = { ...sample, availability: ["sellable"], [name]: value };
      const view = inventorySnapshotState({ stats: threeAccounts, accounts: { total: 0 }, query });
      assert.equal(view.state, "ready", JSON.stringify(query));
    }
  }
});

test("the page, its length and its order are not filters", () => {
  const query = { availability: ["sellable"], page: 2, page_size: 100, sort: "phone" };
  const view = inventorySnapshotState({ stats: threeAccounts, accounts: { total: 0 }, query });

  assert.equal(view.expectedFilteredTotal, 1);
  assert.equal(view.state, "reconciling");
});

test("a real zero-stock response remains a genuine empty inventory", () => {
  const zero = { total: 0, by_availability: {}, by_disposition: {}, by_liveness: {}, ready: 0 };
  const view = inventorySnapshotState({ stats: zero, accounts: { total: 0 }, query: emptyQuery });

  assert.equal(view.state, "empty");
  assert.equal(view.countsAvailable, true);
  assert.equal(view.availabilityTotal, 0);
  assert.equal(view.canBulkAct, false);
});

test("a filtered no-match result is not mislabeled as globally empty stock", () => {
  const view = inventorySnapshotState({
    stats: threeAccounts,
    accounts: { total: 0 },
    query: { q: "no such account" },
  });

  assert.equal(view.state, "ready");
  assert.equal(view.canBulkAct, true);
});

test("an invalid snapshot cannot dispatch a bulk side effect after a confirmation opened", () => {
  let dispatched = false;
  const valid = inventorySnapshotState({ stats: threeAccounts, accounts: allRows, query: emptyQuery });
  const stale = inventorySnapshotState({
    stats: threeAccounts,
    accounts: allRows,
    query: emptyQuery,
    accountsError: true,
  });

  assert.equal(runIfInventoryActionable(valid, () => (dispatched = true)), true);
  dispatched = false;
  assert.throws(() => runIfInventoryActionable(stale, () => (dispatched = true)), /refresh before acting/);
  assert.equal(dispatched, false);
});

test("late results for an older filter stay in that query cache, not the current filter", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  let resolveOld;
  let resolveCurrent;
  const oldResult = new Promise((resolve) => (resolveOld = resolve));
  const currentResult = new Promise((resolve) => (resolveCurrent = resolve));
  const oldKey = inventoryAccountsQueryKey({ q: "old filter", page: 1 });
  const currentKey = inventoryAccountsQueryKey({ q: "current filter", page: 1 });

  const oldRequest = client.fetchQuery({ queryKey: oldKey, queryFn: () => oldResult, staleTime: Infinity });
  const currentRequest = client.fetchQuery({ queryKey: currentKey, queryFn: () => currentResult, staleTime: Infinity });
  resolveCurrent({ total: 2, label: "current" });
  await currentRequest;
  resolveOld({ total: 1, label: "late old result" });
  await oldRequest;

  assert.equal(client.getQueryData(currentKey).label, "current");
  assert.equal(client.getQueryData(oldKey).label, "late old result");
  client.clear();
});

test("the page holds its rows against the counts that came with them", () => {
  const page = readFileSync(new URL("./InventoryPage.tsx", import.meta.url), "utf8");
  assert.match(page, /api\.accounts\(\{ \.\.\.query, with_counts: true \}\)/);
  assert.match(page, /const counts = accounts\.data\?\.counts \?\? stats\.data;/);
  assert.match(page, /inventorySnapshotState\(\{\s+stats: counts,/);
  // Nothing on the page reads the other request's counts beside them.
  assert.equal(page.match(/stats\.data/g).length, 1);
});
