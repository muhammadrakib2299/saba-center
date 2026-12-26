import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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

test("a connection that drops while Ready is on the screen does not take the journey back", () => {
  assert.equal(setupStep({ telegram: false, proxy: true, done: true }), "ready");
  assert.equal(setupStep({ telegram: false, proxy: true, done: false }), "telegram");
  assert.equal(setupStep({ telegram: true, proxy: false, done: false }), "proxy");
});

test("the tour and the palette name both proxy accounts", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  assert.doesNotMatch(read("./tourSteps.tsx"), /through a kookeey exit/);
  assert.match(read("./tourSteps.tsx"), /kookeey or NodeMaven/);
  assert.match(read("../../App.tsx"), /keywords: "kookeey nodemaven /);
});
