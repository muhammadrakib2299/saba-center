import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { pressesItself, rowKey } from "./rowKeys.ts";

const inside = (selector) => ({ closest: (asked) => (asked.split(",").some((s) => s.trim() === selector) ? {} : null) });
const nowhere = { closest: () => null };

test("j and k move the row, and stop at both ends", () => {
  assert.deepEqual(rowKey("j", { target: nowhere, cursor: null, rows: 3 }), { move: 0 });
  assert.deepEqual(rowKey("ArrowDown", { target: nowhere, cursor: 2, rows: 3 }), { move: 2 });
  assert.deepEqual(rowKey("k", { target: nowhere, cursor: 0, rows: 3 }), { move: 0 });
  assert.equal(rowKey("j", { target: nowhere, cursor: null, rows: 0 }), null);
});

test("Enter opens the row, and on a button it presses the button", () => {
  assert.deepEqual(rowKey("Enter", { target: nowhere, cursor: 1, rows: 3 }), { open: 1 });
  assert.equal(rowKey("Enter", { target: inside("button"), cursor: 1, rows: 3 }), null);
  assert.equal(rowKey("Enter", { target: inside("a[href]"), cursor: 1, rows: 3 }), null);
  assert.equal(rowKey("Enter", { target: nowhere, cursor: null, rows: 3 }), null);
  assert.equal(rowKey("Enter", { target: nowhere, cursor: 5, rows: 3 }), null, "that row is gone");
});

test("Escape lets the row go", () => {
  assert.deepEqual(rowKey("Escape", { target: nowhere, cursor: 1, rows: 3 }), { move: null });
});

test("what is not an element presses nothing", () => {
  assert.equal(pressesItself(null), false);
  assert.equal(pressesItself({}), false);
});

test("a key that something else has used is not the table's as well", () => {
  // ↓ on *All · Alive · Dead* above the table went to the next choice, and the table moved its
  // row with the same key and took the focus from the choice (review of 2026-12-26).
  const table = readFileSync(new URL("./table.tsx", import.meta.url), "utf8");
  assert.match(table, /const onKey = \(event: KeyboardEvent\) => \{\s+(?:\/\/[^\n]*\s+)*if \(event\.defaultPrevented\) return;/);
});

test("the table asks here, and lets go of the button it left behind", () => {
  // Click a tab, then j, j, Enter: the tab still had the focus, so Enter would press it again.
  const table = readFileSync(new URL("./table.tsx", import.meta.url), "utf8");
  assert.match(table, /rowKey\(event\.key, /);
  assert.match(table, /pressesItself\(document\.activeElement\)[\s\S]{0,80}\.blur\(\)/);
});
