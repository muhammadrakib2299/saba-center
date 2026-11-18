import { test } from "node:test";
import assert from "node:assert/strict";

import { emergencyStopWords, ordinaryStopWords } from "./stopWords.ts";
import { owedSignOut } from "./owedSignOut.ts";

/* F1: an emergency stop of a run that signs out at the end of the batch leaves every account
   the buyer received held and signed in. The console's dialog said "the rest go back in stock",
   the toast "accounts not yet handed over are back in stock", the board "halted immediately". */
test("a stop of an end-of-batch run says the received accounts stay held and signed in", () => {
  const words = emergencyStopWords({ sign_out_at_end: true });
  const said = [...words.lines, words.toastBody].join(" ");
  assert.match(said, /stays? held and (still )?signed in/);
  assert.match(said, /Inventory/);
  assert.match(words.toastBody, /held/);
});

test("an ordinary run's stop says what happens to the account in front of the buyer", () => {
  const words = emergencyStopWords({ sign_out_at_end: false });
  assert.equal(words.title, "Stop the run now?");
  assert.match(words.lines.join(" "), /kept back unless its login code has gone/);
  assert.doesNotMatch(words.lines.join(" "), /held and signed in/);
  assert.equal(words.confirm, "Stop now");
});

test("the board and the console say the same thing, whoever asks", () => {
  assert.deepEqual(emergencyStopWords(null), emergencyStopWords({ sign_out_at_end: false }));
  assert.doesNotMatch(JSON.stringify(emergencyStopWords({ sign_out_at_end: true })), /[Hh]alt/);
});

const SOLD = {
  availability: "sold",
  sold_offer_id: 11,
  sold_signed_out: false,
  sold_to: "tglion",
  owed_sign_out_offer_id: null,
  owed_sign_out_to: null,
};

/* F1: a received account left held has no sale yet, so it had no Sign out on its row. */
test("a held account the buyer received is offered its sign-out", () => {
  const held = {
    ...SOLD,
    availability: "held",
    sold_offer_id: null,
    sold_to: null,
    owed_sign_out_offer_id: 12,
    owed_sign_out_to: "tglion",
  };
  assert.deepEqual(owedSignOut(held), { offerId: 12, buyerKey: "tglion", sold: false });
});

test("a sold row whose sign-out never happened keeps its sign-out; a finished one has none", () => {
  assert.deepEqual(owedSignOut(SOLD), { offerId: 11, buyerKey: "tglion", sold: true });
  assert.equal(owedSignOut({ ...SOLD, sold_signed_out: true }), null);
  assert.equal(owedSignOut({ ...SOLD, availability: "sellable", sold_offer_id: null }), null);
});

/* F4: *Stop after this account* was described as finishing the account in flight — "Finishes the
   account it is on, then stops", "never mid-settlement". The server keeps back a number not yet
   sent and a login code not yet sent; the account finishes only if its code had already gone. */
test("an ordinary stop finishes the account whose number has gone, and sends no new one", () => {
  /* D130 made the server do what the button always said, for an account whose number has gone:
     these words say that, and what an ordinary stop still keeps back. */
  const words = ordinaryStopWords({ sign_out_at_end: false });
  assert.equal(words.button, "Stop after this account");
  assert.match(words.tip, /finishes if its number has gone/);
  assert.match(words.toastBody, /No new number is sent/);
  assert.match(ordinaryStopWords({ sign_out_at_end: true }).toastBody, /what the buyer received is signed out/);
});
