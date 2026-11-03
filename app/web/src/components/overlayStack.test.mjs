import assert from "node:assert/strict";
import { test } from "node:test";

import { OverlayStack } from "./overlayStack.ts";

test("escape closes only the top layer", () => {
  const s = new OverlayStack();
  const log = [];
  const a = s.push(() => log.push("modal"));
  const b = s.push(() => log.push("menu"));
  assert.equal(s.closeTop(), true);
  assert.deepEqual(log, ["menu"]);
  b(); // the menu unregisters itself after closing
  assert.equal(s.closeTop(), true);
  assert.deepEqual(log, ["menu", "modal"]);
  a();
  assert.equal(s.closeTop(), false);
});

test("a layer removed out of order does not break the top", () => {
  const s = new OverlayStack();
  const a = s.push(() => {});
  const b = s.push(() => {});
  a();
  assert.equal(s.size, 1);
  assert.equal(s.isTop(b), true);
});

test("isTop answers for the close function too", () => {
  const s = new OverlayStack();
  const closeModal = () => {};
  const closeTip = () => {};
  s.push(closeModal);
  s.push(closeTip);
  assert.equal(s.isTop(closeTip), true);
  assert.equal(s.isTop(closeModal), false);
});

test("unregistering twice is harmless", () => {
  const s = new OverlayStack();
  const a = s.push(() => {});
  a();
  a();
  assert.equal(s.size, 0);
});
