import { test } from "node:test";
import assert from "node:assert/strict";

import { asksBeforeClosing, codeHelp, connectSteps, dismissibleAt, stepOf } from "./connectFlow.ts";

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
  for (const phase of ["qr", "code", "password", "done"]) assert.equal(connectSteps(phase).length, 4);
  assert.deepEqual(
    ["qr", "phone", "code", "password", "syncing", "done"].map((phase) => stepOf(phase, true)),
    [0, 0, 1, 1, 2, 4],
  );
});

/* The words (the setup review's S12). */

test("the strip names the sign-in code Code: Verify is the accounts' health check", () => {
  // The Proxy step's tip, two screens on: "Without it nothing can be verified or sold".
  assert.deepEqual(connectSteps("code"), ["Connect", "Code", "Sync", "Done"]);
  assert.deepEqual(connectSteps("password"), ["Connect", "Password", "Sync", "Done"], "not Code over a password box");
});

test("a PC is not told about the Telegram app on this server", () => {
  assert.doesNotMatch(codeHelp(false), /server/);
  assert.match(codeHelp(false), /QR code tab/);
  assert.match(codeHelp(true), /QR code tab/);
});

test("a sync that did not go through is not ticked on the strip", () => {
  // *Continue* leaves its steps undone, and the strip ticked all four.
  assert.equal(stepOf("done", false), 2);
  assert.equal(stepOf("done", true), 4);
});

test("closing on the code or the password asks first: it cancels the sign-in", () => {
  assert.deepEqual(
    ["qr", "phone", "code", "password", "syncing", "done"].filter(asksBeforeClosing),
    ["code", "password"],
  );
});
