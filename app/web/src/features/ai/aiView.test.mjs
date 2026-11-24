/* AI on center: the words and shapes of its screens (D221). */
import assert from "node:assert/strict";
import { test } from "node:test";

import { blocks, boldRuns, stoppedWords, toolChips, toolLabel, tokens } from "./aiView.ts";

test("a lookup has a short name on screen, and an unknown one reads as words", () => {
  assert.equal(toolLabel("sales_summary"), "Sales");
  assert.equal(toolLabel("something_new"), "something new");
});

test("each lookup is shown once, and failed if any try of it failed", () => {
  assert.deepEqual(
    toolChips([
      { name: "stock", ok: true },
      { name: "account", ok: true },
      { name: "stock", ok: false },
    ]),
    [
      { name: "stock", label: "Stock", ok: false },
      { name: "account", label: "Account", ok: true },
    ],
  );
});

test("tokens in a few characters", () => {
  assert.equal(tokens(950), "950");
  assert.equal(tokens(1240), "1.2k");
  assert.equal(tokens(48_000), "48k");
  assert.equal(tokens(3_100_000), "3.1M");
});

test("an answer that stopped short says why; one that did not, says nothing", () => {
  assert.match(stoppedWords("refusal"), /declined/);
  assert.equal(stoppedWords(null), null);
  assert.equal(stoppedWords("end_turn"), null);
});

test("an answer is drawn as paragraphs and lists", () => {
  assert.deepEqual(blocks("Sales are up.\n\n- 12 sold\n- 2 refused\n1. Open Inventory\n2. Sell"), [
    { kind: "p", text: "Sales are up." },
    { kind: "ul", items: ["12 sold", "2 refused"] },
    { kind: "ol", items: ["Open Inventory", "Sell"] },
  ]);
  assert.deepEqual(blocks("• one\n• two"), [{ kind: "ul", items: ["one", "two"] }]);
});

test("bold runs within a line", () => {
  assert.deepEqual(boldRuns("Sell **Syria** first"), [
    { text: "Sell ", bold: false },
    { text: "Syria", bold: true },
    { text: " first", bold: false },
  ]);
  assert.deepEqual(boldRuns("plain"), [{ text: "plain", bold: false }]);
});
