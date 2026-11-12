import assert from "node:assert/strict";
import { test } from "node:test";

import { gateFace } from "./gateFace.ts";

const signedOut = {
  authenticated: false,
  vault_required: false,
  screen_locked: false,
  screen_pin_set: false,
  user: null,
};

test("every PC opens on signing in — there is no account of the app's own to make first (D115)", () => {
  assert.equal(gateFace(signedOut), "signin");
});

test("a password proven with the vault still shut asks for the recovery key next", () => {
  assert.equal(gateFace({ ...signedOut, vault_required: true }), "vault");
});

test("signed in, it is the app — unless the screen is locked", () => {
  const person = { id: 1, username: "rakib" };
  const signedIn = { ...signedOut, authenticated: true, user: person, screen_pin_set: true };
  assert.equal(gateFace(signedIn), "app");
  assert.equal(gateFace({ ...signedIn, screen_locked: true }), "screen-locked");
});

test("a person with no screen-lock PIN chooses one before the app opens", () => {
  const person = { id: 1, username: "rakib" };
  const signedIn = { ...signedOut, authenticated: true, user: person };
  assert.equal(gateFace({ ...signedIn, screen_pin_set: false }), "set-pin");
  assert.equal(gateFace({ ...signedIn, screen_pin_set: true }), "app");
  // Locked comes first: a locked screen has a PIN by definition.
  assert.equal(gateFace({ ...signedIn, screen_pin_set: true, screen_locked: true }), "screen-locked");
});

test("a session with nobody behind it is never asked for a PIN", () => {
  assert.equal(gateFace({ ...signedOut, authenticated: true, user: null }), "app");
});
