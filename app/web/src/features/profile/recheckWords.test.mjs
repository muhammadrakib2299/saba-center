import { test } from "node:test";
import assert from "node:assert/strict";

import * as card from "./providerCardState.ts";

/* The connect dialog's last step, after a proxy account is connected (bugs.md, 2026-11-18). It
   counted Kookeey's stranded accounts whichever vendor was connected, and hid *Verify them now*
   for NodeMaven behind a nought — while the 49 accounts waiting were NodeMaven's. The words now
   name the vendor whose accounts they are, and say what the connect itself queued. */

function words(name) {
  assert.equal(typeof card[name], "function", `the dialog has no words for ${name}`);
  return card[name];
}

test("the accounts waiting are named by the vendor whose exits left them", () => {
  const waiting = words("waitingWords");
  assert.equal(waiting("nodemaven", 49), "49 NodeMaven accounts were unreachable");
  assert.equal(waiting("kookeey", 1), "1 Kookeey account was unreachable");
});

test("what a connect or the button queued is named by its vendor", () => {
  const rechecked = words("recheckedWords");
  assert.equal(
    rechecked("nodemaven", 49, 0),
    "49 NodeMaven accounts are being checked again · Inventory shows each verdict",
  );
  assert.equal(
    rechecked("kookeey", 1, 2),
    "1 Kookeey account is being checked again · 2 skipped · Inventory shows each verdict",
  );
  assert.equal(rechecked("nodemaven", 0, 3), "No NodeMaven account was queued · 3 skipped");
});
