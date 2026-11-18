import { test } from "node:test";
import assert from "node:assert/strict";

import {
  SIGN_OUT_ENDS,
  SIGN_OUT_KEEPS,
  SIGN_OUT_MANY_TIP,
  SIGN_OUT_QUEUED,
  SIGN_OUT_TIP,
  fateTip,
  salePriceCents,
  sessionWords,
  waitingPill,
} from "./accountWords.ts";

/* F14: since 2026-10-19 a sign-out ends our session at Telegram and keeps the session file. Four
   screens still promised deletion: "deletes its session file permanently", "credential deleted",
   "signed out and deleted", "the session file is gone". */
test("nothing about a sign-out promises a deletion", () => {
  for (const line of [SIGN_OUT_ENDS, SIGN_OUT_KEEPS, SIGN_OUT_TIP, SIGN_OUT_MANY_TIP, SIGN_OUT_QUEUED, sessionWords(true)]) {
    assert.doesNotMatch(line, /delet|shred|is gone/i, line);
  }
  assert.match(SIGN_OUT_ENDS, /cannot be undone/);
  assert.match(SIGN_OUT_KEEPS, /kept/);
});

const NOW = Date.parse("2026-11-18T07:00:00Z");

/* F14: a Waiting date that has passed read "in due now". */
test("a wait that has run out says due now, and one still running says when", () => {
  assert.equal(waitingPill("2026-11-18T06:00:00Z", NOW), "due now");
  assert.equal(waitingPill("2026-11-18T09:30:00Z", NOW), "in 2h 30m");
  assert.equal(waitingPill("2026-11-20T10:00:00Z", NOW), "in 2d 3h");
});

/* F14: every fate's pill said "set aside by hand"; a verification, a buyer and a run file fates too. */
test("a fate's pill does not say who filed it", () => {
  for (const fate of ["dead", "banned", "frozen", "duplicate", "waiting", "deleted"]) {
    assert.doesNotMatch(fateTip(fate), /by hand/);
    assert.match(fateTip(fate), new RegExp(fate));
  }
});

/* F14: the hand-sale's price box was read with parseFloat, so "12abc" recorded $12.00 and
   "1,50" recorded $1.00. It is read as strictly as a correction is. */
test("the hand-sale price is read strictly", () => {
  assert.equal(salePriceCents("0.45"), 45);
  assert.equal(salePriceCents("$1.2"), 120);
  assert.equal(salePriceCents("12abc"), null);
  assert.equal(salePriceCents("1,50"), null);
  assert.equal(salePriceCents("0.455"), null);
  assert.equal(salePriceCents("-1"), null);
  assert.equal(salePriceCents("0"), null);
  assert.equal(salePriceCents(""), null);
});
