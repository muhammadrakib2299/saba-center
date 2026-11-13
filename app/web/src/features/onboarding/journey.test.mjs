import assert from "node:assert/strict";
import { test } from "node:test";

import { JOURNEY, journeyIndex, setupStep } from "./journey.ts";

test("the journey is five steps, in the order a first run walks them", () => {
  assert.deepEqual(
    JOURNEY.map((step) => step.key),
    ["signin", "secure", "telegram", "proxy", "ready"],
  );
});

test("every step has a short label — one or two words, nothing to read", () => {
  for (const step of JOURNEY) {
    assert.ok(step.label.split(" ").length <= 2, `${step.key}: "${step.label}" is too long`);
  }
});

test("a step's index is its place in the strip", () => {
  assert.equal(journeyIndex("signin"), 0);
  assert.equal(journeyIndex("secure"), 1);
  assert.equal(journeyIndex("ready"), JOURNEY.length - 1);
});

test("setup asks for Telegram first, then the proxy account, then is ready", () => {
  assert.equal(setupStep({ telegram: false, proxy: false }), "telegram");
  // A proxy account connected before the Telegram one still waits for Telegram: it is first.
  assert.equal(setupStep({ telegram: false, proxy: true }), "telegram");
  assert.equal(setupStep({ telegram: true, proxy: false }), "proxy");
  assert.equal(setupStep({ telegram: true, proxy: true }), "ready");
});
