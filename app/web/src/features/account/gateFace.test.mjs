import assert from "node:assert/strict";
import { test } from "node:test";

import { gateFace } from "./gateFace.ts";

const newPc = {
  authenticated: false,
  initialised: false,
  vault_required: false,
  twofa_required: false,
  users_exist: false,
  screen_locked: false,
};

test("a new PC opens on setting the app up — there is no device-access wizard in front of it", () => {
  assert.equal(gateFace(newPc), "setup");
});

test("signed out, the faces come in the order a sign-in walks them", () => {
  const known = { ...newPc, initialised: true, users_exist: true };
  assert.equal(gateFace(known), "signin");
  assert.equal(gateFace({ ...known, vault_required: true }), "vault");
  assert.equal(gateFace({ ...known, twofa_required: true }), "code");
  // A vault nobody has claimed: the vault key is still the whole sign-in (D55).
  assert.equal(gateFace({ ...known, users_exist: false }), "unlock");
});

test("signed in, it is the app — unless the screen is locked", () => {
  const signedIn = { ...newPc, initialised: true, users_exist: true, authenticated: true };
  assert.equal(gateFace(signedIn), "app");
  assert.equal(gateFace({ ...signedIn, screen_locked: true }), "screen-locked");
});
