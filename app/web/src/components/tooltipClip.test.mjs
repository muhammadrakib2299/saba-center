import { test } from "node:test";
import assert from "node:assert/strict";

import { staysShut } from "./tooltipClip.ts";

/* `whenClipped` meant "open only while the text is cut short". A reason shortened by
   `shortReason` is rarely cut short, and its tip holds the sentence it was cut from — so the
   whole sentence the copy pass promised on hover never opened. */

test("a tip without whenClipped never stays shut", () => {
  assert.equal(staysShut(false, false, "Anything", "Anything"), false);
});

test("a clipped trigger opens its tip", () => {
  assert.equal(staysShut(true, true, "A long name", "A long name"), false);
});

test("an unclipped trigger whose tip repeats it stays shut", () => {
  assert.equal(staysShut(true, false, "  Kyrgyzstan ", "Kyrgyzstan"), true);
});

test("an unclipped trigger whose tip says more opens", () => {
  const full = "another device is signed in; this session can sign it out from 05 Nov 14:50 UTC";
  assert.equal(staysShut(true, false, full, "Another device is signed in"), false);
});

test("a tip that is not text keeps the old rule", () => {
  assert.equal(staysShut(true, false, { node: true }, "Anything"), true);
});
