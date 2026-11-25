/* Where a browser goes once it is in, when it was sent to sign in on its way to a page of the
 * server's own: center's API reference, from a PC's Help (afterSignIn.ts, D240). */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  THEN_KEPT,
  keepPageAsked,
  pageAsked,
  pageToGoOnTo,
  takePageKept,
} from "./afterSignIn.ts";

/** A tab's session storage. */
function aTab() {
  const held = new Map();
  const storage = {
    getItem: (name) => (held.has(name) ? held.get(name) : null),
    setItem: (name, value) => void held.set(name, String(value)),
    removeItem: (name) => void held.delete(name),
  };
  return { held, storage: () => storage };
}

/** A browser whose storage is switched off: every use throws, as Chromium's does then. */
const refusing = () => {
  throw new Error("SecurityError: access is denied for this document");
};

test("the address the server sends a signed-out browser to asks for the reference", () => {
  // `main.py`'s REFERENCE_AFTER_SIGN_IN; the Python test holds the two together.
  assert.equal(pageAsked("?then=api-reference"), "/api/docs");
  assert.equal(pageAsked("?signin=cancelled&then=api-reference"), "/api/docs");
});

test("only a page of the list is asked for: an address a link wrote is nobody's", () => {
  for (const search of [
    "",
    "?then=",
    "?then=https://evil.example/",
    "?then=//evil.example",
    "?then=/api/docs",
    "?then=javascript:alert(1)",
    "?then=constructor",
    "?then=toString",
    "?then=__proto__",
    "?signin=cancelled",
  ]) {
    assert.equal(pageAsked(search), null, search);
  }
});

test("kept for the tab through the sign-in, and gone to once", () => {
  const tab = aTab();

  keepPageAsked("?then=api-reference", tab.storage);
  // The hand-off comes back to `/` alone, which keeps what was kept.
  keepPageAsked("", tab.storage);
  assert.equal(tab.held.get(THEN_KEPT), "/api/docs");

  assert.equal(takePageKept(tab.storage), "/api/docs");
  assert.equal(takePageKept(tab.storage), null, "once");
  assert.equal(tab.held.size, 0);
});

test("signed out, the gate goes nowhere and the page stays kept for when the person is in", () => {
  // The gate asks on every change of whether the person is in, the first as the page arrives,
  // signed out. Gone to then, `/api/docs` sent the browser to sign in again, kept the page again
  // and went to it again: a loop (install review, second round).
  const tab = aTab();
  keepPageAsked("?then=api-reference", tab.storage);

  for (let asked = 0; asked < 3; asked += 1) {
    assert.equal(pageToGoOnTo(false, tab.storage), null);
  }
  assert.equal(tab.held.get(THEN_KEPT), "/api/docs", "still kept");

  assert.equal(pageToGoOnTo(true, tab.storage), "/api/docs");
  assert.equal(pageToGoOnTo(true, tab.storage), null, "once");
  assert.equal(tab.held.size, 0);
});

test("in the app with nothing kept, or no storage, the person stays where they are", () => {
  assert.equal(pageToGoOnTo(true, aTab().storage), null);
  assert.equal(pageToGoOnTo(true, refusing), null);
  assert.equal(pageToGoOnTo(false, refusing), null);
});

test("a tab that was asked for nothing goes nowhere", () => {
  const tab = aTab();

  keepPageAsked("?then=somewhere-else", tab.storage);

  assert.equal(takePageKept(tab.storage), null);
  assert.equal(tab.held.size, 0);
});

test("whatever else the storage holds under the name is not gone to, and is cleared", () => {
  const tab = aTab();
  tab.held.set(THEN_KEPT, "https://evil.example/");

  assert.equal(takePageKept(tab.storage), null);
  assert.equal(tab.held.size, 0);
});

test("a browser with its storage switched off signs in and stays where it lands", () => {
  assert.doesNotThrow(() => keepPageAsked("?then=api-reference", refusing));
  assert.equal(takePageKept(refusing), null);
});
