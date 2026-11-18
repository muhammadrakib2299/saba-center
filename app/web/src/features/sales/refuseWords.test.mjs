import { test } from "node:test";
import assert from "node:assert/strict";

import { MARK_REFUSED_WORDS } from "./refuseWords.ts";

/* The review of the merge of 2026-11-18, finding 3. Marking a sale refused writes `rejected_at`
   and leaves the account where it is (`refusals.refuse_by_hand`): a sold number stays sold —
   `sold` is terminal — and nothing is offered it again. The dialog promised the number was
   free for another buyer. */
test("marking a sale refused does not promise the number to another buyer", () => {
  for (const words of [MARK_REFUSED_WORDS.section, MARK_REFUSED_WORDS.confirm]) {
    assert.doesNotMatch(words, /free for another buyer|can go to another buyer|is free/);
  }
});

test("it says what is true of the number: it stays where it is, and a sold one stays sold", () => {
  for (const words of [MARK_REFUSED_WORDS.section, MARK_REFUSED_WORDS.confirm]) {
    assert.match(words, /stays where it is/);
    assert.match(words, /sold number stays sold/);
  }
  // What it does do is still said.
  assert.match(MARK_REFUSED_WORDS.section, /stops counting as money owed/);
  assert.match(MARK_REFUSED_WORDS.confirm, /nothing is signed out/);
  assert.equal(MARK_REFUSED_WORDS.toast("52686…272"), "52686…272 no longer counts as money owed.");
});
