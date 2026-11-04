import assert from "node:assert/strict";
import { test } from "node:test";

import { readMessage } from "./chat.ts";

test("a buyer line with emoji and angle brackets stays text and keeps the original", () => {
  const line = readMessage({ direction: "in", text: "<b>🎉 Congrats +48501234501 Add 0.65$</b>" }, "48501…501");
  assert.equal(line.side, "in");
  assert.match(line.original ?? "", /Congrats/);
  assert.doesNotMatch(line.text, /<b>/);
  // The number inside the buyer's words is masked in the hover text too.
  assert.doesNotMatch(line.original, /48501234501/);
});

test("a 200-line body reads short", () => {
  const long = Array.from({ length: 200 }, (_, i) => `line ${i}`).join("\n");
  const line = readMessage({ direction: "in", text: long }, "x");
  assert.ok(line.text.length < 160, `short form was ${line.text.length} characters`);
  assert.ok(!line.text.includes("\n"));
});

test("markup in our own line is not interpreted either", () => {
  const line = readMessage({ direction: "out", text: "<script>alert(1)</script>" }, null);
  assert.equal(line.side, "out");
  assert.ok(line.text.length <= 49);
});

test("a note from the app reads as a note", () => {
  assert.equal(readMessage({ direction: "note", text: "login code received" }, null).side, "note");
});
