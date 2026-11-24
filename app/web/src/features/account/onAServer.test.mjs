/* What the copy on a server leaves off the screens (todo.md, V2b). */
import assert from "node:assert/strict";
import { test } from "node:test";

import { PC_ONLY, offeredHere, shownHere, thisPlace } from "./onAServer.ts";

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

test("on a PC Account Lab is there, and an answer from before the field means a PC", () => {
  assert.equal(shownHere("/tglab", false), true);
  assert.equal(shownHere("/tglab", undefined), true);
});

test("on a PC everything but API keys is there", () => {
  for (const path of ["/dashboard", "/inventory", "/imports", "/profile", "/settings", "/account", "/tglab"]) {
    assert.equal(shownHere(path, false), true, path);
  }
  // A page whose name only starts the same is not API keys.
  assert.equal(shownHere("/api-keys-help", false), true);
});

test("the parts left out are the ones the server refuses", () => {
  // `deps.pc_only` on the server: Account Lab, device access, the window, showing a folder,
  // and since 2026-11-19 the screen lock and a tunnel.
  assert.deepEqual([...PC_ONLY].sort(), ["accountLab", "deviceAccess", "screenLock", "showFolder", "window"]);
});

test("the screen lock is the desktop app's, and only there; remote access is nobody's (D219)", () => {
  assert.equal(PC_ONLY.has("remoteAccess"), false);
  for (const part of ["screenLock"]) {
    assert.equal(offeredHere(part, true), false, part);
    assert.equal(offeredHere(part, false), true, part);
    // An answer from before the field means a PC.
    assert.equal(offeredHere(part, undefined), true, part);
  }
});

test("API keys is the site's page, and not the desktop app's (2026-11-23)", () => {
  assert.equal(shownHere("/api-keys", true), true);
  assert.equal(shownHere("/api-keys", false), false);
  assert.equal(shownHere("/api-keys/anything", false), false);
  // An answer from before the field existed means a PC.
  assert.equal(shownHere("/api-keys", undefined), false);
});

test("the hub and the assistant are the site's, not the desktop app's (D220, D221)", () => {
  for (const page of ["/hub", "/hub/installations", "/hub/log", "/assistant", "/users", "/teams"]) {
    assert.equal(shownHere(page, true), true, page);
    assert.equal(shownHere(page, false), false, page);
    assert.equal(shownHere(page, undefined), false, page);
  }
  // A page whose name only begins the same is not one of them.
  assert.equal(shownHere("/hubbub", false), true);
});

test("a sentence says this PC in the desktop app and this site on a server", () => {
  assert.equal(thisPlace(true), "this site");
  assert.equal(thisPlace(false), "this PC");
  // An answer from before the field means a PC.
  assert.equal(thisPlace(undefined), "this PC");
});
