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
  daysAgo,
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

/** Runs `check` as on a PC in that time zone, and puts this one's back. */
function onAPcIn(zone, check) {
  const was = process.env.TZ;
  process.env.TZ = zone;
  try {
    check();
  } finally {
    if (was === undefined) delete process.env.TZ;
    else process.env.TZ = was;
  }
}
const asked = (search) =>
  buildAccountQuery(new URLSearchParams(search), { page: 1, pageSize: 50, defaultSort: "-imported_at" });

test("a day in a date filter is the day this PC's calendar shows, not the day in UTC", () => {
  // Seen 2026-12-26 in Dhaka: a delivery taken in at 05:16 read *Dec 26* in its own column, and
  // *Imported from 2026-12-26* found none of it. In UTC it was still the 25th.
  onAPcIn("Asia/Dhaka", () => {
    for (const [from, to] of [
      ["imported_from", "imported_to"],
      ["registered_from", "registered_to"],
      ["sold_from", "sold_until"],
    ]) {
      const query = asked(`${from}=2026-12-26&${to}=2026-12-26`);
      assert.equal(query[from], "2026-12-25T18:00:00.000Z", from);
      assert.equal(query[to], "2026-12-26T17:59:59.999Z", to);
    }
  });
  onAPcIn("America/New_York", () => {
    const query = asked("imported_from=2026-12-26&imported_to=2026-12-26");
    assert.equal(query.imported_from, "2026-12-26T05:00:00.000Z");
    assert.equal(query.imported_to, "2026-12-27T04:59:59.999Z");
    // The day the clocks go forward is 23 hours long, and is still one whole day.
    const short = asked("imported_from=2026-03-08&imported_to=2026-03-08");
    assert.equal(short.imported_from, "2026-03-08T05:00:00.000Z");
    assert.equal(short.imported_to, "2026-03-09T03:59:59.999Z");
  });
});

test("a date that is not a plain day goes to the server as it was written", () => {
  // A moment is already exact, and a day no calendar has is the server's to refuse in words.
  for (const written of ["2026-12-26T10:00:00Z", "2026-02-31", "2026-13-45", "yesterday"]) {
    assert.equal(asked(`imported_from=${written}`).imported_from, written);
  }
  assert.equal(asked("").imported_from, undefined);
});

test("*today* and *3d* are counted from this PC's own midnight", () => {
  const today = BUILTIN_PRESETS.find((preset) => preset.id === "arrived-today");
  onAPcIn("Asia/Dhaka", () => {
    const morning = new Date("2026-12-25T23:19:59Z"); // 05:19 on the 26th here
    assert.equal(today.build(morning).get("imported_from"), "2026-12-26");
    assert.equal(daysAgo(0, morning), "2026-12-26");
    assert.equal(daysAgo(3, morning), "2026-12-23");
  });
  onAPcIn("America/New_York", () => {
    const evening = new Date("2026-12-26T02:00:00Z"); // 21:00 on the 25th here
    assert.equal(today.build(evening).get("imported_from"), "2026-12-25");
    // Three days back over the night the clocks change is still three days back.
    assert.equal(daysAgo(3, new Date("2026-03-10T04:30:00Z")), "2026-03-07");
  });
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
