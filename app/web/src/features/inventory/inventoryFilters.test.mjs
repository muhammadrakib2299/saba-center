import assert from "node:assert/strict";
import test from "node:test";

import {
  activeFilterCount,
  applyMultiStates,
  applySort,
  buildAccountQuery,
  buildServerFilterChips,
  BUILTIN_PRESETS,
  clearFilters,
  compactList,
  readFilterState,
  resolveSort,
  setMultiParam,
} from "./inventoryFilters.ts";

test("resolveSort lets client-side col.sort win over the default server sort", () => {
  const params = new URLSearchParams("col.sort=-worth");
  assert.deepEqual(resolveSort(params, "-imported_at"), { key: "worth", dir: "desc" });

  const serverParams = new URLSearchParams("sort=phone");
  assert.deepEqual(resolveSort(serverParams, "-imported_at"), { key: "phone", dir: "asc" });

  const defaultParams = new URLSearchParams();
  assert.deepEqual(resolveSort(defaultParams, "-imported_at"), { key: "imported", dir: "desc" });
});

test("applySort writes server keys to sort and client keys to col.sort", () => {
  const p1 = applySort(new URLSearchParams("page=3"), { key: "worth", dir: "desc" });
  assert.equal(p1.get("col.sort"), "-worth");
  assert.equal(p1.get("sort"), null);
  assert.equal(p1.get("page"), null);

  const p2 = applySort(p1, { key: "health", dir: "asc" });
  assert.equal(p2.get("sort"), "liveness");
  assert.equal(p2.get("col.sort"), null);
});

test("multi-select country combines ISOs and ambiguous cleanly without collapsing", () => {
  const p = setMultiParam(new URLSearchParams("page=2"), "country", ["de", "es", "ambiguous"]);
  const query = buildAccountQuery(p, { page: 1, pageSize: 50, defaultSort: "-imported_at" });
  assert.deepEqual(query.country, ["de", "es", "ambiguous"]);
  assert.equal(query.country_ambiguous, undefined);

  const onlyAmb = setMultiParam(new URLSearchParams(), "country", ["ambiguous"]);
  const qAmb = buildAccountQuery(onlyAmb, { page: 1, pageSize: 50, defaultSort: "-imported_at" });
  assert.equal(qAmb.country, undefined);
  assert.equal(qAmb.country_ambiguous, true);
});

test("legacy has_2fa and twofa_wall links normalize into multi-select twofa state", () => {
  const state = readFilterState(new URLSearchParams("has_2fa=true&twofa_wall=true"));
  assert.deepEqual(state.twofa, ["stored", "gap", "wall"]);
});

test("clearFilters preserves run console, page size, sort, and current tab", () => {
  const before = new URLSearchParams(
    "availability=sellable&country=de&country=es&liveness=alive&run=42&size=100&sort=phone&col.worth=tier_high&page=4",
  );
  const kept = clearFilters(before, { keepTab: true });
  assert.equal(kept.get("availability"), "sellable");
  assert.equal(kept.get("run"), "42");
  assert.equal(kept.get("size"), "100");
  assert.equal(kept.get("sort"), "phone");
  assert.equal(kept.get("country"), null);
  assert.equal(kept.get("liveness"), null);
  assert.equal(kept.get("col.worth"), null);
  assert.equal(kept.get("page"), null);

  const resetAll = clearFilters(before, { keepTab: false });
  assert.equal(resetAll.get("availability"), null);
  assert.equal(resetAll.get("run"), "42");
  assert.equal(resetAll.get("size"), "100");
});

test("applyMultiStates combines availabilities and dispositions cleanly", () => {
  const p = applyMultiStates(new URLSearchParams("page=2"), ["sellable", "held", "disp_frozen"]);
  assert.deepEqual(p.getAll("availability"), ["sellable", "held"]);
  assert.deepEqual(p.getAll("disposition"), ["frozen"]);
  assert.equal(p.get("page"), null);
});

test("buildServerFilterChips produces compact, non-duplicate chips", () => {
  const params = new URLSearchParams(
    "country=de&country=es&country=fr&stale=false&has_notes=true&proxy_health=dead&proxy_health=degraded",
  );
  let last = null;
  const chips = buildServerFilterChips(params, undefined, (next) => {
    last = next;
  });
  const keys = chips.map((c) => c.key);
  assert.deepEqual(keys, ["country", "stale", "proxy_health", "has_notes"]);
  assert.equal(chips[0].value, "Germany, Spain +1");
  assert.equal(chips[1].value, "Fresh");
  assert.equal(activeFilterCount(params), 4);

  const multiState = applyMultiStates(new URLSearchParams(), ["sellable", "held"]);
  const multiChips = buildServerFilterChips(multiState, undefined, () => {});
  assert.equal(multiChips[0]?.key, "states");
  assert.equal(multiChips[0]?.value, "Active Stock, Held");

  const frozenBanned = new URLSearchParams("disposition=frozen&disposition=banned");
  assert.deepEqual(
    buildServerFilterChips(frozenBanned, undefined, () => {}).map((c) => c.key),
    [],
  );

  chips[0].onRemove();
  assert.ok(last !== null);
  assert.deepEqual(last.getAll("country"), []);
  assert.equal(last.get("stale"), "false");
});

test("compactList formats 1, 2, and 3+ labels cleanly", () => {
  assert.equal(compactList(["Germany"]), "Germany");
  assert.equal(compactList(["Germany", "Spain"]), "Germany, Spain");
  assert.equal(compactList(["Germany", "Spain", "France", "Italy"]), "Germany, Spain +2");
});

test("built-in presets generate valid URLSearchParams", () => {
  const fixed = new Date("2026-11-29T10:00:00Z");
  for (const preset of BUILTIN_PRESETS) {
    const p = preset.build(fixed);
    assert.ok(p.toString().length > 0, `preset ${preset.id} should set params`);
  }
});

test("buildServerFilterChips emits States chip only for combined multi-state filters", () => {
  const single = new URLSearchParams("availability=sellable");
  assert.deepEqual(
    buildServerFilterChips(single, undefined, () => {}),
    [],
  );

  const frozenBanned = new URLSearchParams("disposition=frozen&disposition=banned");
  assert.deepEqual(
    buildServerFilterChips(frozenBanned, undefined, () => {}),
    [],
  );

  let cleared = null;
  const multi = new URLSearchParams("availability=sellable&availability=held&disposition=frozen");
  const chips = buildServerFilterChips(multi, undefined, (next) => {
    cleared = next;
  });
  assert.equal(chips.length, 1);
  assert.equal(chips[0].key, "states");
  assert.equal(chips[0].value, "Active Stock, Held +1");
  chips[0].onRemove();
  assert.ok(cleared !== null);
  assert.deepEqual(cleared.getAll("availability"), []);
  assert.deepEqual(cleared.getAll("disposition"), []);
});
