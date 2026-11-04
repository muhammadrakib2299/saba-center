import { test } from "node:test";
import assert from "node:assert/strict";

import { keepsArmed, previewWarnings } from "./sellWarnings.ts";

/* The preview's warnings in the order `selling.py` builds them: skipped, unpriced, wanted
   quantities, expected revenue, then the exit breaker's word. The dialog showed the first that
   was not a skipped line — the expected revenue, nearly always — and the exits warning, said
   nowhere else before a run that cannot be undone, never. */
const SERVER = [
  "2 skipped — no buyer pays for KG",
  "no price for TJ",
  "Wants 5 KG — 3 more would most likely come back country full",
  "expected revenue $3.05",
  "proxy health has not been checked in over a day",
];

test("every warning but the skipped lines and the expected revenue is shown", () => {
  assert.deepEqual(previewWarnings(SERVER), [
    "no price for TJ",
    "Wants 5 KG — 3 more would most likely come back country full",
    "proxy health has not been checked in over a day",
  ]);
});

test("the exits warning is shown when it is the only one left", () => {
  assert.deepEqual(previewWarnings(["expected revenue $1.00", "no exit has been tested with its credentials"]), [
    "no exit has been tested with its credentials",
  ]);
});

test("a preview with nothing to warn about shows nothing", () => {
  assert.deepEqual(previewWarnings(["expected revenue $1.00", "1 skipped — held"]), []);
});

test("a tick given while ready does not survive the run stopping being ready", () => {
  assert.equal(keepsArmed(true, true, true), true);
  assert.equal(keepsArmed(true, false, true), false);
  assert.equal(keepsArmed(true, true, false), false);
  assert.equal(keepsArmed(false, true, true), false);
});
