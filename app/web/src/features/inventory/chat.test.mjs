import assert from "node:assert/strict";
import { test } from "node:test";

import { readMessage, shownNumber } from "./chat.ts";

test("a buyer line with emoji and angle brackets stays text and keeps the original", () => {
  const line = readMessage({ direction: "in", text: "<b>🎉 Congrats +48501234501 Add 0.65$</b>" }, "48501234501");
  assert.equal(line.side, "in");
  assert.match(line.original ?? "", /Congrats/);
  assert.doesNotMatch(line.text, /<b>/);
});

test("the buyer's words are shown exactly, the number in full", () => {
  // The operator, 2026-11-18: "in the modal need show the number full … i need to show exact
  // text". A refusal read on the console as "96398…615" while the chat said the whole number.
  const said = "🚧 | The number +963986235615 🇸🇾 is rejected due to contact address restrictions!\n\n🔓 : ho4Acp";
  const line = readMessage({ direction: "in", text: said }, "963986235615");
  assert.equal(line.original, said.trim());
  assert.doesNotMatch(line.original, /…/);
});

test("the number we sent is shown as it was sent", () => {
  const line = readMessage({ direction: "out", text: "+963939552315" }, "963939552315");
  assert.equal(line.kind, "number");
  assert.equal(line.text, "+963939552315");
});

test("a buyer line about another number names that number in full", () => {
  const line = readMessage({ direction: "in", text: "Congrats +48501234599 Add 0.65$" }, "48501234501");
  assert.match(line.text, /^About \+48501234599 — /);
});

test("an account's number is shown in full when the server sends it, short otherwise", () => {
  assert.equal(shownNumber({ phone: "963939552315", phone_masked: "96393…315" }), "+963939552315");
  assert.equal(shownNumber({ phone_masked: "96393…315" }), "96393…315");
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
