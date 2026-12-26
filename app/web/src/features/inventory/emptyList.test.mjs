import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { emptyWords, otherTabs } from "./emptyList.ts";

const facets = {
  availabilities: [
    { value: "sold", label: "Sold", count: 1 },
    { value: "quarantined", label: "Set aside", count: 6 },
    { value: "locked_2fa", label: "2FA Waiting", count: 1 },
  ],
  dispositions: [
    { value: "dead", label: "Dead", count: 2 },
    { value: "waiting", label: "Waiting", count: 1 },
    { value: "frozen", label: "Frozen", count: 1 },
    { value: "banned", label: "Banned", count: 1 },
  ],
};

test("a number under another tab is found, and the tab is named", () => {
  assert.deepEqual(
    otherTabs(facets, "sellable").map((other) => `${other.label} ${other.count}`),
    // *Set aside* is the one with no fate; the other five of the six show under theirs.
    ["2FA Waiting 2", "Dead 2", "Frozen & banned 2", "Sold 1", "Set aside 1"],
  );
});

test("the tab one is on is not named, and nothing is made up before the counts are in", () => {
  assert.ok(!otherTabs(facets, "dead").some((other) => other.value === "dead"));
  assert.deepEqual(otherTabs(undefined, "sold"), []);
});

test("an empty tab does not ask for a filter to be cleared where there is none", () => {
  assert.equal(emptyWords({ tab: "sold", filters: 0, stock: 9, elsewhere: [] }).title, "Nothing sold yet");
  assert.doesNotMatch(emptyWords({ tab: "held", filters: 0, stock: 9, elsewhere: [] }).hint, /filter/);
  assert.match(emptyWords({ tab: "sellable", filters: 1, stock: 9, elsewhere: [] }).hint, /clearing a filter/);
  assert.match(emptyWords({ tab: "sellable", filters: 1, stock: 9, elsewhere: otherTabs(facets, "sellable") }).hint, /another tab/);
  assert.equal(emptyWords({ tab: "", filters: 0, stock: 0, elsewhere: [] }).title, "No accounts yet");
});

test("the page draws it", () => {
  const page = readFileSync(new URL("./InventoryPage.tsx", import.meta.url), "utf8");
  assert.match(page, /emptyWords\(/);
  assert.match(page, /elsewhere\.map\(/);
});
