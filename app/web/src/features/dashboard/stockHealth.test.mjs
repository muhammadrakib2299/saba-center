import { test } from "node:test";
import assert from "node:assert/strict";

import { ENOUGH, healthRows } from "./stockHealth.ts";

/* Two reports the server kept and no screen read (5c-3), as one table. A rate over three checks
   is not a trend, so a country waits until it has enough of either to mean something. */

const decay = (rows) => ({ window_days: 30, checks: 0, deaths: 0, death_rate: null, note: "", by_country: rows });

test("one row a country, from both reports", () => {
  const rows = healthRows(
    decay([{ country: "DE", checks: 10, deaths: 2, death_rate: 0.2 }]),
    [{ country: "DE", offers: 8, received: 6, rate: 0.75 }],
  );
  assert.deepEqual(rows, [
    { country: "DE", checks: 10, lost: 2, lossRate: 0.2, asked: 8, arrived: 6, arrivalRate: 0.75 },
  ]);
});

test("a country with too little of both is not listed", () => {
  const rows = healthRows(
    decay([{ country: "BD", checks: ENOUGH - 1, deaths: 1, death_rate: 0.25 }]),
    [{ country: "BD", offers: ENOUGH - 1, received: 0, rate: 0 }],
  );
  assert.deepEqual(rows, []);
});

test("enough of one is enough to be listed, and the thin half has no percentage", () => {
  const [row] = healthRows(
    decay([{ country: "US", checks: ENOUGH, deaths: 1, death_rate: 0.2 }]),
    [{ country: "US", offers: 2, received: 1, rate: 0.5 }],
  );
  assert.equal(row.lossRate, 0.2);
  assert.equal(row.asked, 2);
  assert.equal(row.arrivalRate, null, "one of two is not 50%, it is two");
});

test("worst first: most gone, then the fewest codes arriving", () => {
  const rows = healthRows(
    decay([
      { country: "AA", checks: 10, deaths: 1, death_rate: 0.1 },
      { country: "BB", checks: 10, deaths: 5, death_rate: 0.5 },
      { country: "CC", checks: 10, deaths: 1, death_rate: 0.1 },
    ]),
    [
      { country: "AA", offers: 10, received: 9, rate: 0.9 },
      { country: "CC", offers: 10, received: 2, rate: 0.2 },
    ],
  );
  assert.deepEqual(
    rows.map((row) => row.country),
    ["BB", "CC", "AA"],
  );
});

test("a report that has not arrived yet is no rows, not an error", () => {
  assert.deepEqual(healthRows(undefined, undefined), []);
});
