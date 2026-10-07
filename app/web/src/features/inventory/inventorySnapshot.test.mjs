import assert from "node:assert/strict";
import { test } from "node:test";
import { QueryClient } from "@tanstack/query-core";

import {
  inventoryAccountsQueryKey,
  inventorySnapshotState,
  runIfInventoryActionable,
} from "./inventorySnapshot.js";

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

test("an in-flight refresh or previous-filter placeholder is explicit and non-actionable", () => {
  const refresh = inventorySnapshotState({
    stats: threeAccounts,
    accounts: allRows,
    query: emptyQuery,
    accountsFetching: true,
  });
  const placeholder = inventorySnapshotState({
    stats: threeAccounts,
    accounts: { total: 3 },
    query: { availability: ["sellable"] },
    accountsPlaceholder: true,
  });

  assert.equal(refresh.state, "refreshing");
  assert.equal(refresh.canBulkAct, false);
  assert.equal(placeholder.state, "refreshing");
  assert.equal(placeholder.canBulkAct, false);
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
    [{ stale: true }, 2],
    [{ country_ambiguous: true }, 1],
    [{ availability: ["quarantined"], undispositioned: true }, 0],
    [{ undispositioned: true }, 0],
  ];

  for (const [query, count] of cases) {
    const view = inventorySnapshotState({ stats: threeAccounts, accounts: { total: count }, query });
    assert.equal(view.state, "ready", `query ${JSON.stringify(query)}`);
    assert.equal(view.expectedFilteredTotal, count, `query ${JSON.stringify(query)}`);
  }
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
