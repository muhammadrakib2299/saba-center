import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { BLOCKER_LABEL, BLOCKER_SENTENCE } from "./readiness.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

/** Every check the server can answer with, read off the server itself. */
const KEYS = [
  ...new Set(
    [...read("../../../server/services/readiness.py").matchAll(/Check\(\s*"(\w+)"/g)].map((match) => match[1]),
  ),
];

test("every reason an account is not ready has its words, on every page that shows one", () => {
  assert.ok(KEYS.length >= 11 && KEYS.includes("stale"), KEYS.join());
  const menu = read("../../../server/services/inventory.py");
  const chips = read("../features/inventory/inventoryFilters.ts");
  for (const key of KEYS) {
    assert.ok(chips.includes(`\n  ${key}: "`), `no words on the chip for ${key}`);
    assert.ok(BLOCKER_LABEL[key], `no pill for ${key}`);
    assert.ok(BLOCKER_SENTENCE[key], `no sentence for ${key}`);
    assert.ok(menu.includes(`"${key}": "`), `no line in the filter menu for ${key}`);
  }
});

test("the side panel's Ready to sell? is asked again whenever the account changes", () => {
  // After *Verify now* had passed it still read *never verified*, until the panel was opened again.
  const live = read("../api/live.ts");
  for (const event of ["account.updated", "sale.updated", "run.finished", "price.updated"]) {
    const keys = live.slice(live.indexOf(`"${event}": [`)).split("\n  ],")[0];
    assert.match(keys, /\["account-readiness"\]/, event);
  }
});
