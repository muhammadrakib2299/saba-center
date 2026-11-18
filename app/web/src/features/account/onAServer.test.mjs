/* What the copy on a server leaves off the screens (todo.md, V2b). */
import assert from "node:assert/strict";
import { test } from "node:test";

import { PC_ONLY, shownHere } from "./onAServer.ts";

test("on a server, Account Lab is left off — the page and everything under it", () => {
  assert.equal(shownHere("/tglab", true), false);
  assert.equal(shownHere("/tglab/anything", true), false);
});

test("on a server, everything else is still there", () => {
  for (const path of ["/dashboard", "/inventory", "/imports", "/profile", "/settings", "/account"]) {
    assert.equal(shownHere(path, true), true, path);
  }
  // A page whose name only starts the same is not Account Lab.
  assert.equal(shownHere("/tglabs", true), true);
});

test("on a PC nothing is left out, and an answer from before the field means a PC", () => {
  assert.equal(shownHere("/tglab", false), true);
  assert.equal(shownHere("/tglab", undefined), true);
});

test("the parts left out are the ones the server refuses", () => {
  // `deps.pc_only` on the server: Account Lab, device access, the window, showing a folder.
  assert.deepEqual([...PC_ONLY].sort(), ["accountLab", "deviceAccess", "showFolder", "window"]);
});
