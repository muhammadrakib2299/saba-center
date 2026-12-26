import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { OverlayStack, layerFor } from "./overlayStack.ts";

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

test("a layer asks at the moment of the key whether it may close", () => {
  const s = new OverlayStack();
  const log = [];
  let may = false;
  s.push(layerFor(() => may, () => log.push("dialog")));
  assert.equal(s.closeTop(), true);
  assert.deepEqual(log, [], "it waits for a code");
  may = true;
  s.closeTop();
  assert.deepEqual(log, ["dialog"]);
});

test("every overlay is made with that rule, and its dimmed page follows it too", () => {
  const ui = readFileSync(new URL("./ui.tsx", import.meta.url), "utf8");
  assert.match(ui, /overlays\.push\(layer\)/);
  assert.match(ui, /const layer = layerFor\(\(\) => dismissibleRef\.current, \(\) => closeRef\.current\(\)\);/);
  assert.match(ui, /\{\.\.\.\(dismissible \? outside : \{\}\)\}/);
});
