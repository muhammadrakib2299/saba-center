/* `todo.md` §53, 15: what the page and the panel say has to be so. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { BLOCKER_LABEL, BLOCKER_SENTENCE } from "../../components/readiness.ts";
import { noExitWords } from "./stuckWords.ts";
import { verifyWords } from "./verifyWords.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("no buyer now is not no buyer wants it: the prices can only be old", () => {
  assert.equal(BLOCKER_LABEL.buyer, "no buyer now");
  assert.match(BLOCKER_SENTENCE.buyer, /too old/);
  for (const path of ["../../components/readiness.ts", "./inventoryFilters.ts", "../../../../server/services/inventory.py"])
    assert.doesNotMatch(read(path), /no buyer wants it/i, path);
});

test("an account with no exit says that, and not that it was never proved", () => {
  const row = { proxy_id: null, availability: "unverified" };
  assert.equal(noExitWords(row).text, "no exit");
  assert.match(noExitWords(row).tip, /nothing dials it/i);
  assert.equal(noExitWords({ ...row, proxy_id: 4 }), null);
  assert.equal(noExitWords({ ...row, availability: "sold" }), null, "a sold number needs none");
  assert.equal(noExitWords({ ...row, availability: "quarantined" }), null);
});

test("the last check's answer is said in words", () => {
  assert.equal(verifyWords("no_exit"), "no exit, so it was not dialled");
  assert.equal(verifyWords("alive"), "signed in");
  assert.equal(verifyWords("needs_2fa"), "Telegram asks for its cloud password");
  assert.equal(verifyWords("something_new"), "something new");
  assert.equal(verifyWords(null), null);
  assert.match(read("./AccountDrawer.tsx"), /verifyWords\(data\.verify_result\)/);
});

test("nothing says that an account with no exit is dialled from this PC", () => {
  for (const path of ["./AccountActions.tsx", "../../../../server/services/readiness.py", "../../../../server/services/selling.py", "../../../../server/api/routes/accounts.py"])
    assert.doesNotMatch(read(path), /would dial from (this machine|your own IP)|would be dialled from this machine|Dial this account from this machine/, path);
});

test("the panel names the buyer as the person knows it", () => {
  const drawer = read("./AccountDrawer.tsx");
  assert.doesNotMatch(drawer, /at \{data\.best_buyer\}/);
  assert.match(drawer, /buyerName\(data\.best_buyer\)/);
});
