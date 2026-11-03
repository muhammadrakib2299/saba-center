import assert from "node:assert/strict";
import { test } from "node:test";

import { bytes, duration } from "./format.ts";

test("bytes", () => {
  assert.equal(bytes(null), "—");
  assert.equal(bytes(512), "512 B");
  assert.equal(bytes(1536), "1.5 KB");
  assert.equal(bytes(2_097_152), "2.0 MB");
});

test("duration", () => {
  assert.equal(duration(45), "45s");
  assert.equal(duration(180), "3 min");
  assert.equal(duration(5400), "1.5 hours");
  assert.equal(duration(172800), "2 days");
});
