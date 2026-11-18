import assert from "node:assert/strict";
import { test } from "node:test";

import { gateFace, vaultHelp } from "./gateFace.ts";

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

// The vault step, for a person who cannot open the vault with what they have. On 2026-11-17
// the screen asked for a key and said nothing else, to somebody who had never been given one:
// what would have opened it was the first person signing in.

test("the vault step says whose sign-in opens the vault, and what to do about it", () => {
  assert.deepEqual(vaultHelp(["Pat First"]), {
    ask: "Pat First can open the vault. Ask them to sign in here first, then sign in again.",
    key: "Otherwise it takes the vault's recovery key: the one shown once, when the vault was made.",
  });
});

test("with several people it asks for one of them", () => {
  assert.equal(
    vaultHelp(["Pat First", "second.person"]).ask,
    "Pat First or second.person can open the vault. Ask one of them to sign in here first, then sign in again.",
  );
  assert.equal(
    vaultHelp(["Pat First", "second.person", "Sam Third"]).ask,
    "Pat First, second.person or Sam Third can open the vault. Ask one of them to sign in here first, then sign in again.",
  );
});

test("when nobody's sign-in opens it, it says only the recovery key does", () => {
  assert.deepEqual(vaultHelp([]), {
    ask: null,
    key: "Nobody's sign-in opens the vault now. It takes the vault's recovery key: the one shown once, when the vault was made.",
  });
  // An answer from before the field existed is one with nobody named.
  assert.deepEqual(vaultHelp(undefined), vaultHelp([]));
});
