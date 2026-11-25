import { test } from "node:test";
import assert from "node:assert/strict";

import { CONNECT_STEPS, codeHelp, dismissibleAt, stepOf } from "./connectFlow.ts";

/* The connect flow's phases (the setup review's S4): a click on the dimmed page, or Escape,
   closed the dialog at any phase. On the code step that cancelled the sign-in and threw the typed
   code away; during the first sync it hid the progress with no way back to it. */

test("a stray click or Escape cannot cancel a sign-in waiting for its code or password", () => {
  assert.equal(dismissibleAt("code"), false);
  assert.equal(dismissibleAt("password"), false);
});

test("nor hide a first sync on screen", () => {
  assert.equal(dismissibleAt("syncing"), false);
});

test("before anything is typed, and once it is all done, the dialog closes as any other", () => {
  for (const phase of ["qr", "phone", "done"]) assert.equal(dismissibleAt(phase), true, phase);
});

test("each phase sits on the strip, which keeps its length", () => {
  assert.equal(CONNECT_STEPS.length, 4);
  assert.deepEqual(
    ["qr", "phone", "code", "password", "syncing", "done"].map(stepOf),
    [0, 0, 1, 1, 2, CONNECT_STEPS.length],
  );
});

/* The words (the setup review's S12). */

test("the strip names the sign-in code Code: Verify is the accounts' health check", () => {
  // The Proxy step's tip, two screens on: "Without it nothing can be verified or sold".
  assert.deepEqual(CONNECT_STEPS, ["Connect", "Code", "Sync", "Done"]);
});

test("a PC is not told about the Telegram app on this server", () => {
  assert.doesNotMatch(codeHelp(false), /server/);
  assert.match(codeHelp(false), /QR code tab/);
  assert.match(codeHelp(true), /QR code tab/);
});
