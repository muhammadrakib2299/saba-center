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

test("a layer that may not be dismissed takes the Escape, and nothing under it closes", () => {
  // A sign-in waiting for its code ignores Escape (the setup review's S4); the drawer under it
  // must not close in its place.
  const s = new OverlayStack();
  const log = [];
  s.push(() => log.push("drawer"));
  s.push(() => {});
  assert.equal(s.closeTop(), true, "the key was taken");
  assert.deepEqual(log, []);
});
