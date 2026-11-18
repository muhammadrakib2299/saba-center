import { test } from "node:test";
import assert from "node:assert/strict";

import { WITH_A_BUYER, askedBeforeRelease, bulkHint, pruneSelection, releaseQuestion } from "./bulkAnswer.ts";

const rows = (...phones) => phones.map((phone) => ({ phone }));

/* F8: the selection was cleared when the view changed and never when a poll took a row off the
   tab, so the bar's next click acted on a number nobody could see — one a run had just taken. */
test("a tick goes with its row when a poll takes the row off the tab", () => {
  const ticked = new Set(["526862462272", "526862462273"]);
  const after = pruneSelection(ticked, rows("526862462273", "526862462274"));
  assert.deepEqual([...after], ["526862462273"]);
});

test("a poll that takes nothing away keeps the very same selection", () => {
  const ticked = new Set(["526862462272"]);
  assert.equal(pruneSelection(ticked, rows("526862462272", "526862462273")), ticked);
  const none = new Set();
  assert.equal(pruneSelection(none, rows()), none);
});

const A_BUYERS = {
  phone: "526862462272",
  reason: "526862462272 is with TG-LioN | API (offer #7 is not closed). Released, it is back on sale…",
  code: WITH_A_BUYER,
  buyer: "TG-LioN | API",
  offer_id: 7,
};
const A_RUNS = {
  phone: "526862462273",
  reason: "526862462273 is being sold to TG GET right now.",
  code: "account.in_a_sale",
};

/* F2: a release of a number a buyer may be signed in to comes back from the server as a skip.
   The page used to fold it into the toast's "1 skipped"; now it is a question for a person. */
test("a release the server left for a person is asked, not folded into the toast", () => {
  assert.deepEqual(askedBeforeRelease([A_BUYERS, A_RUNS]), [A_BUYERS]);
  assert.equal(bulkHint([A_BUYERS], "Back in the pool"), "Back in the pool");
  assert.equal(bulkHint([A_BUYERS, A_RUNS], null), `1 skipped: ${A_RUNS.reason}`);
});

test("the question names the buyer, the offer and what releasing means", () => {
  const question = releaseQuestion([A_BUYERS]);
  assert.equal(question.title, "Release a number TG-LioN | API may have?");
  assert.deepEqual(question.lines, ["+526862462272 — with TG-LioN | API (offer #7 is not closed)"]);
  assert.match(question.meaning, /back on sale/);
  assert.match(question.meaning, /another buyer/);
  assert.match(question.meaning, /TG-LioN \| API's chat/);
  assert.equal(question.confirm, "The buyer does not have it — release");
});

test("several numbers are asked about at once, each with its own buyer", () => {
  const other = { ...A_BUYERS, phone: "526862462275", buyer: "TG GET", offer_id: 9 };
  const question = releaseQuestion([A_BUYERS, other]);
  assert.equal(question.title, "Release 2 numbers buyers may have?");
  assert.equal(question.lines.length, 2);
  assert.match(question.lines[1], /with TG GET \(offer #9/);
  assert.match(question.meaning, /the buyer's chat/);
});
