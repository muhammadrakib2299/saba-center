import { test } from "node:test";
import assert from "node:assert/strict";

import { uniqueKeys } from "./uniqueKeys.ts";

/* The import preview keyed rows on the stem, but the server groups by (folder, stem), so one
   stem in two subfolders is two rows; the report keyed on masked number and outcome, and masked
   numbers repeat (96399…718 twice in the operator's own data). React drops or repeats rows
   whose keys collide. */

test("rows whose base keys collide still get distinct keys", () => {
  const a = { stem: "8801712345678" };
  const b = { stem: "8801712345678" };
  const c = { stem: "8801712345679" };
  const keyOf = uniqueKeys([a, b, c], (row) => row.stem);
  const keys = [a, b, c].map(keyOf);
  assert.equal(new Set(keys).size, 3);
  assert.equal(keyOf(c), "8801712345679");
});

test("a key is stable for the same row object", () => {
  const a = { stem: "x" };
  const keyOf = uniqueKeys([a, { stem: "x" }], (row) => row.stem);
  assert.equal(keyOf(a), keyOf(a));
  assert.equal(keyOf(a), "x");
});
