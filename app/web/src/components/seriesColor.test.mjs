import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { SERIES, seriesColor } from "./seriesColor.ts";

test("seven buyers have seven colours, and so have twelve", () => {
  const twelve = Array.from({ length: 12 }, (_, index) => seriesColor(index));
  assert.equal(new Set(twelve).size, 12);
  assert.deepEqual(twelve.slice(0, 6), SERIES, "the first six are as they were");
});

test("a chart asks for its colour, and does not start over at six by itself", () => {
  for (const path of ["./charts.tsx", "../features/prices/PricePulse.tsx"]) {
    assert.doesNotMatch(readFileSync(new URL(path, import.meta.url), "utf8"), /SERIES\[/, path);
  }
});
