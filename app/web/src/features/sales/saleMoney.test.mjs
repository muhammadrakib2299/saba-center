import { test } from "node:test";
import assert from "node:assert/strict";

import { centsOf, confirmedCents } from "./saleMoney.ts";

/* A correction is a row in a money ledger (B19). What is typed is read strictly, and the cents
   are rounded: a cent lost to floating point would be wrong in the one column nobody re-adds. */

test("dollars become cents, with a sign", () => {
  assert.equal(centsOf("-0.50"), -50);
  assert.equal(centsOf("1"), 100);
  assert.equal(centsOf("+2.5"), 250);
  assert.equal(centsOf("$1.25"), 125);
  assert.equal(centsOf("  -0.3 "), -30);
});

test("an amount floating point cannot hold exactly is still the cents that were typed", () => {
  // 0.29 * 100 === 28.999999999999996, and 1.15 * 100 === 114.99999999999999.
  assert.equal(centsOf("0.29"), 29);
  assert.equal(centsOf("1.15"), 115);
  assert.equal(centsOf("-1.15"), -115);
});

test("what is not an amount is not guessed at", () => {
  for (const typed of ["", "abc", "1,50", "1.234", "1.", ".5", "--1", "1 2", "1e2", "$"]) {
    assert.equal(centsOf(typed), null, `${JSON.stringify(typed)} was read as an amount`);
  }
});

test("nothing is not a correction", () => {
  assert.equal(centsOf("0"), null);
  assert.equal(centsOf("0.00"), null);
  assert.equal(centsOf("-0"), null);
});

/* The Verified tile's ▲/▼ compared this window's confirmed money with the last one's plus every
   correction in it. `verified_cents` is already net — the server sums `ledger.net_sql()`, the
   price and the sale's own corrections — so a correction was counted twice, and one on a sale
   still waiting or refused was counted as money confirmed (the money audit, 2026-11-18). */
test("the money a window confirmed is its verified figure, already net of its corrections", () => {
  assert.equal(confirmedCents({ verified_cents: 100, adjustments_cents: 40 }), 100);
  assert.equal(confirmedCents({ verified_cents: 0, adjustments_cents: -60 }), 0);
});
