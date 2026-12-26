/* A batch's ID as every screen writes it (D270). */

import assert from "node:assert/strict";
import { test } from "node:test";

import { batchId, batchSaidAs } from "./batchId.ts";

test("five digits, counted from the first batch", () => {
  assert.equal(batchId(1), "10001");
  assert.equal(batchId("2"), "10002");
  assert.equal(batchId(89_999), "99999");
});

test("a batch is named in words where it stands alone", () => {
  assert.equal(batchSaidAs(2), "Batch 10002");
});

test("what is no import's number is given back as it came", () => {
  assert.equal(batchId("none"), "none");
});
