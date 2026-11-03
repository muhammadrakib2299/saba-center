import assert from "node:assert/strict";
import { test } from "node:test";

import { sliceKey, tableKey } from "./salesKeys.ts";

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

test("the paged table and a tile's slice never share a cache key", () => {
  // The table is an infinite query (pages); a tile's slice is one page. Under one key the
  // table read the slice's shape and the page threw on `pages.length` (pressing Waiting).
  for (const slice of ["waiting", "refused"]) {
    assert.equal(same(tableKey(30, "all", slice), sliceKey(30, "all", slice)), false, slice);
  }
});

test("both sit under the sales prefix, so one invalidation reaches both", () => {
  assert.equal(tableKey(30, "all", "all")[0], "sales");
  assert.equal(sliceKey(30, "all", "waiting")[0], "sales");
});
