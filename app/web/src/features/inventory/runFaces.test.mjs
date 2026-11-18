import assert from "node:assert/strict";
import { test } from "node:test";

import { moneyFact, reasonOf, stickerOf, tallyOf } from "./runFaces.ts";

/** One account as `GET /sell/runs/{id}/live` sends it; each case changes only what it is about. */
const offer = (over = {}) => ({
  offer_id: 1,
  phone_masked: "52686…272",
  country_iso: "mx",
  country_name: "Mexico",
  buyer: "tg_get",
  stage: "done",
  stage_at: "2026-11-18T10:00:00.000Z",
  state: "settled",
  verdict: null,
  quoted_price_cents: null,
  price_cents: null,
  otp_received: true,
  handover_ack: false,
  reviewed: false,
  sign_out_required: true,
  signed_out: false,
  contacted: true,
  detail: null,
  dry_run: false,
  sale: null,
  timeline: [],
  ...over,
});

const sale = (over = {}) => ({
  id: 9,
  price_cents: 40,
  verification_deadline_at: "2026-11-18T12:00:00.000Z",
  verified_at: null,
  blocked_at: null,
  rejected_at: null,
  ...over,
});

/* The buyer's receipt was read and our session is still on the account: the run holds the
   sign-out to the end of the batch, or the sign-out did not go through. A receipt is always
   `unknown` to the classifier — *no marker matched* — and no sale is written until the door. */
const RECEIVED = offer({
  verdict: "unknown",
  state: "needs_attention",
  handover_ack: true,
  quoted_price_cents: 40,
  detail: "no marker matched",
});

test("a received account says the sign-out is still owed, in amber", () => {
  for (const running of [true, false]) {
    assert.deepEqual(stickerOf(RECEIVED, running), { word: "Received — sign-out owed", tone: "warn" });
  }
});

test("its row does not say no marker matched about a receipt", () => {
  assert.equal(reasonOf(RECEIVED), null);
});

test("it has a tally chip of its own, and is in no other", () => {
  const tally = tallyOf([RECEIVED]);
  assert.equal(tally.received, 1);
  assert.equal(tally.nothing, 0);
  assert.equal(tally.sold, 0);
});

test("signed out, with its sale written, it is sold like any other", () => {
  const settled = { ...RECEIVED, signed_out: true, state: "settled", sale: sale() };
  assert.deepEqual(stickerOf(settled, true), { word: "Sold", tone: "good" });
  const tally = tallyOf([settled]);
  assert.equal(tally.sold, 1);
  assert.equal(tally.received, 0);
});

test("an account the buyer handed back after the receipt is refused, not owed a sign-out", () => {
  const refused = { ...RECEIVED, verdict: "rejected" };
  assert.deepEqual(stickerOf(refused, true), { word: "Refused", tone: "bad" });
  assert.equal(tallyOf([refused]).received, 0);
});

test("a sale the buyer refused is not money pending", () => {
  const refused = offer({
    verdict: "rejected",
    handover_ack: true,
    signed_out: true,
    sale: sale({ rejected_at: "2026-11-18T10:01:00.000Z" }),
  });
  assert.deepEqual(moneyFact(refused), { word: "Refused — nothing will be paid", cents: null });
  // Nor is it sold, even before the offer's own verdict has caught up with the sale.
  const caughtFirst = { ...refused, verdict: "unknown" };
  assert.deepEqual(moneyFact(caughtFirst), { word: "Refused — nothing will be paid", cents: null });
  assert.equal(stickerOf(caughtFirst, false).word, "Refused");
  assert.equal(tallyOf([caughtFirst]).sold, 0);
});

test("a sale inside its window is pending, and a credited one confirmed", () => {
  assert.deepEqual(moneyFact(offer({ sale: sale() })), { word: "Pending", cents: 40 });
  assert.deepEqual(moneyFact(offer({ sale: sale({ verified_at: "2026-11-18T11:00:00.000Z" }) })), {
    word: "Confirmed",
    cents: 40,
  });
  assert.deepEqual(moneyFact(RECEIVED), { word: "Quoted", cents: 40 });
});

test("every account is in exactly one chip", () => {
  const offers = [
    RECEIVED,
    offer({ offer_id: 2, verdict: "unknown", sale: sale(), signed_out: true }),
    offer({ offer_id: 3, verdict: "duplicate" }),
    offer({ offer_id: 4, verdict: "rejected", sale: sale({ rejected_at: "2026-11-18T10:01:00.000Z" }) }),
    offer({ offer_id: 5, verdict: "failed" }),
    offer({ offer_id: 6, verdict: "unknown", detail: "the login code never reached this account's Telegram" }),
  ];
  const tally = tallyOf(offers);
  const chips = Object.values(tally).reduce((sum, n) => sum + n, 0);
  assert.equal(chips, offers.length);
  assert.deepEqual(tally, {
    sold: 1,
    received: 1,
    duplicate: 1,
    refused: 1,
    failed: 1,
    rehearsed: 0,
    nothing: 1,
  });
});

test("a sale the buyer re-checks in 24 hours reads waiting, not blocked", () => {
  // TG GET: "❗️ Cannot verify the account … you have an active session you haven't logged out
  // from. Please wait 24 hours to verify the number". On the record of both connected accounts,
  // 437 of the 457 such sales that ended were paid exactly 24 hours later (2026-11-18). The
  // operator: "that means they will payment us after 24 hours".
  const blocked = offer({
    stage: "done",
    sale: sale({ blocked_at: "2026-11-18T04:56:45Z", verification_deadline_at: "2026-11-19T04:56:45Z" }),
  });
  for (const running of [true, false]) {
    assert.deepEqual(stickerOf(blocked, running), { word: "Waiting 24h", tone: "warn" });
  }
  assert.equal(moneyFact({ ...blocked, quoted_price_cents: 80 }).word, "Pending · re-check");
});
