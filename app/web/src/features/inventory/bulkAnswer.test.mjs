import { test } from "node:test";
import assert from "node:assert/strict";

import {
  WITH_A_BUYER,
  askedBeforeRelease,
  bulkHint,
  bulkSaid,
  notMoved,
  notReleased,
  pruneSelection,
  releaseQuestion,
} from "./bulkAnswer.ts";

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
  const question = releaseQuestion([A_BUYERS], "release");
  assert.equal(question.title, "Release a number TG-LioN | API may have?");
  assert.deepEqual(question.lines, ["+526862462272 — with TG-LioN | API (offer #7 is not closed)"]);
  assert.match(question.meaning, /back on sale/);
  assert.match(question.meaning, /another buyer/);
  assert.match(question.meaning, /TG-LioN \| API's chat/);
  assert.equal(question.confirm, "The buyer does not have it — release");
  // The other button, true wherever the number is: held, set aside or already waiting.
  assert.equal(question.keep, "Leave it as it is");
  // And the way out for a buyer that does have it. *Sell by hand* takes a held number, and a
  // number that is set aside only after *Hold back*.
  assert.match(question.meaning, /If the buyer has it, leave it.*Sell by hand.*Hold back first/);
});

test("several numbers are asked about at once, each with its own buyer", () => {
  const other = { ...A_BUYERS, phone: "526862462275", buyer: "TG GET", offer_id: 9 };
  const question = releaseQuestion([A_BUYERS, other], "release");
  assert.equal(question.title, "Release 2 numbers buyers may have?");
  assert.equal(question.lines.length, 2);
  assert.match(question.lines[1], /with TG GET \(offer #9/);
  assert.match(question.meaning, /the buyer's chat/);
  assert.equal(question.keep, "Leave them as they are");
});

/* 2026-12-26 (`todo.md` §53.1): *Waiting* puts a number back on sale too, a week later, and it
   asked nothing. The server now leaves such a number where it is, as it does for a release. */
test("Waiting asks the same question, and says that the sale comes later", () => {
  const question = releaseQuestion([A_BUYERS], "waiting");
  // The move first: a dialog cuts a long title at its end.
  assert.equal(question.title, "Move to Waiting? TG-LioN | API may have it");
  assert.deepEqual(question.lines, releaseQuestion([A_BUYERS], "release").lines);
  assert.match(question.meaning, /^When the wait ends, in seven days, it is back on sale/);
  assert.match(question.meaning, /another buyer/);
  assert.match(question.meaning, /TG-LioN \| API's chat/);
  assert.equal(question.confirm, "The buyer does not have it — set to Waiting");
  const two = releaseQuestion([A_BUYERS, { ...A_BUYERS, phone: "526862462275" }], "waiting");
  assert.equal(two.title, "Move to Waiting? Buyers may have them");
  assert.match(two.meaning, /they are back on sale/);
  assert.equal(two.confirm, "The buyers do not have them — set to Waiting");
});

/* The sale window said *Moved to waiting* whatever the server answered. */
test("a move the server refused is not reported as done", () => {
  assert.equal(notMoved({ changed: 1, skipped: [] }), null);
  assert.equal(notMoved({ changed: 0, skipped: [A_RUNS] }), A_RUNS.reason);
  assert.match(notMoved({ changed: 0, skipped: [A_BUYERS] }), /offer #7 is not closed.*row's own menu/s);
  assert.match(notMoved({ changed: 0, skipped: [] }), /did not say why/);
});

/* The window closed after a login code was read. The number is held, or stays where the person
   put it, and either way the buyer is asked about before it is on sale again. */
test("a closed sale window says where the number is and what is left to answer", () => {
  const said = "A login code was read for TG GET in this sale.";
  assert.deepEqual(notReleased("526862462272", { availability: "held", detail: said }), {
    title: "+526862462272 is held, not released",
    body: said,
  });
  assert.equal(
    notReleased("526862462272", { availability: "quarantined", detail: said }).title,
    "+526862462272 is set aside, not released",
  );
  assert.equal(notReleased("526862462272", { availability: "sellable", detail: null }), null);
});

/* `todo.md` §53, 14: every one refused was a green tick, *0 accounts queued*. */
test("a click that changed nothing is not a success", () => {
  const refused = { changed: 0, skipped: [{ phone: "1", reason: "That account is working on the exit it has." }] };
  assert.deepEqual(bulkSaid(refused, "queued", "Each gets a new exit"), {
    tone: "error",
    title: "Nothing was changed",
    body: "1 skipped: That account is working on the exit it has.",
  });
  assert.deepEqual(bulkSaid({ changed: 2, skipped: [] }, "queued", "Each gets a new exit"), {
    tone: "success",
    title: "2 accounts queued",
    body: "Each gets a new exit",
  });
  const some = bulkSaid({ changed: 1, skipped: refused.skipped }, "queued", null);
  assert.deepEqual([some.tone, some.title, some.body], ["success", "1 account queued", "1 skipped: That account is working on the exit it has."]);
});

test("a new exit is offered only where the server gives one, and says why it does not", async () => {
  const { readFileSync } = await import("node:fs");
  const page = readFileSync(new URL("./InventoryPage.tsx", import.meta.url), "utf8");
  assert.match(page, /canTakeNewExit = \(row: AccountSummary\) =>\s*canDial\(row\) && !row\.new_exit_refused/);
  assert.equal(page.match(/disabled=\{!canTakeNewExit\(row\)\}/g)?.length, 1);
  assert.match(page, /picked\.filter\(canTakeNewExit\)/);
  const panel = readFileSync(new URL("./AccountActions.tsx", import.meta.url), "utf8");
  assert.match(panel, /disabled=\{sold \|\| offered \|\| noCredentials \|\| !!account\.new_exit_refused\}/);
});
