/* AI on center: the words and shapes of its screens (D221). */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  blocks,
  boldRuns,
  formatDurationMs,
  groupThreadsByDate,
  inlineRuns,
  stoppedWords,
  toolChips,
  toolLabel,
  tokens,
} from "./aiView.ts";

test("a lookup has a short name on screen, and an unknown one reads as words", () => {
  assert.equal(toolLabel("sales_summary"), "Sales");
  assert.equal(toolLabel("something_new"), "something new");
});

test("each lookup is shown once, and failed if any try of it failed", () => {
  assert.deepEqual(
    toolChips([
      { name: "stock", ok: true, ms: 10 },
      { name: "account", ok: true, ms: 5 },
      { name: "stock", ok: false, ms: 7 },
    ]),
    [
      { name: "stock", label: "Stock", ok: false, ms: 17 },
      { name: "account", label: "Account", ok: true, ms: 5 },
    ],
  );
});

test("tokens and durations format compactly", () => {
  assert.equal(tokens(950), "950");
  assert.equal(tokens(1240), "1.2k");
  assert.equal(tokens(48_000), "48k");
  assert.equal(tokens(3_100_000), "3.1M");
  assert.equal(formatDurationMs(420), "420ms");
  assert.equal(formatDurationMs(1480), "1.5s");
  assert.equal(formatDurationMs(null), null);
});

test("an answer that stopped short says why; one that did not, says nothing", () => {
  assert.match(stoppedWords("refusal"), /declined/);
  assert.equal(stoppedWords(null), null);
  assert.equal(stoppedWords("end_turn"), null);
});

test("an answer is drawn as headings, paragraphs, lists, tables, and code blocks", () => {
  assert.deepEqual(blocks("Sales are up.\n\n- 12 sold\n- 2 refused\n1. Open Inventory\n2. Sell"), [
    { kind: "p", text: "Sales are up." },
    { kind: "ul", items: ["12 sold", "2 refused"] },
    { kind: "ol", items: ["Open Inventory", "Sell"] },
  ]);
  assert.deepEqual(blocks("• one\n• two"), [{ kind: "ul", items: ["one", "two"] }]);
  assert.deepEqual(
    blocks("## Summary\n| Country | Price |\n| --- | --- |\n| DE | $1.20 |\n```json\n{\"ok\":1}\n```"),
    [
      { kind: "h", level: 2, text: "Summary" },
      { kind: "table", headers: ["Country", "Price"], rows: [["DE", "$1.20"]] },
      { kind: "code", lang: "json", text: "{\"ok\":1}" },
    ],
  );
});

test("bold runs and inline code runs within a line", () => {
  assert.deepEqual(boldRuns("Sell **Syria** first"), [
    { text: "Sell ", bold: false },
    { text: "Syria", bold: true },
    { text: " first", bold: false },
  ]);
  assert.deepEqual(boldRuns("plain"), [{ text: "plain", bold: false }]);
  assert.deepEqual(inlineRuns("Check **DE** via `best_prices`"), [
    { kind: "text", text: "Check " },
    { kind: "bold", text: "DE" },
    { kind: "text", text: " via " },
    { kind: "code", text: "best_prices" },
  ]);
});

test("groupThreadsByDate places threads into Today, Yesterday, This week, and Earlier", () => {
  const now = new Date("2026-11-29T12:00:00");
  const grouped = groupThreadsByDate(
    [
      { id: 1, updated_at: "2026-11-29T09:00:00" },
      { id: 2, updated_at: "2026-11-28T15:00:00" },
      { id: 3, updated_at: "2026-11-25T10:00:00" },
      { id: 4, updated_at: "2026-11-10T10:00:00" },
    ],
    now,
  );
  assert.deepEqual(
    grouped.map((g) => [g.label, g.items.map((x) => x.id)]),
    [
      ["Today", [1]],
      ["Yesterday", [2]],
      ["This week", [3]],
      ["Earlier", [4]],
    ],
  );
});
