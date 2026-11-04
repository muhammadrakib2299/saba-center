import { test } from "node:test";
import assert from "node:assert/strict";

import { canDisconnect, disconnectedToast, providerState } from "./providerCardState.ts";

const exits = { total: 0, ok: 0, degraded: 0, dead: 0, unknown: 0 };

/* The server cannot disconnect an identity read from `.env` (`proxy_provider.disconnect` raises
   "No proxy account is connected in the app."): the card offered it anyway, and the confirm
   ended in an error toast. */

test("a Kookeey identity from the environment cannot be disconnected here", () => {
  assert.equal(canDisconnect("kookeey", { connected: true, source: "env", exits }), false);
});

test("an identity connected in the app can be disconnected", () => {
  assert.equal(canDisconnect("kookeey", { connected: true, source: "app", exits }), true);
  assert.equal(canDisconnect("nodemaven", { connected: true, exits }), true);
});

test("nothing connected offers no disconnect", () => {
  assert.equal(canDisconnect("kookeey", { connected: false, exits }), false);
});

test("the state word tells the environment apart from the app", () => {
  assert.equal(providerState({ connected: true, source: "env", exits }).word, "from the environment");
  assert.equal(providerState({ connected: true, source: "app", exits }).word, "connected");
  assert.equal(providerState({ connected: false, exits }).word, "not connected");
  assert.equal(providerState({ connected: true, locked: true, exits }).word, "vault locked");
});

test("disconnecting the app identity over an environment one says dials fall back to it", () => {
  assert.deepEqual(disconnectedToast("kookeey", { source: "env" }), {
    title: "Kookeey disconnected",
    detail: "Dials use the environment's identity again",
  });
  assert.deepEqual(disconnectedToast("nodemaven", null), { title: "NodeMaven disconnected", detail: undefined });
});
