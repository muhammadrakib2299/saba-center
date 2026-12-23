import { test } from "node:test";
import assert from "node:assert/strict";

import { answeredWords, bannerWords, rowKey, tickedRows } from "./withABuyerWords.ts";

const row = (phone, evidence = "sold on Monday") => ({ phone, evidence });
const ticked = (rows, openedWith, byHand = []) =>
  tickedRows(rows, new Set(openedWith.map(rowKey)), new Map(byHand.map(([one, on]) => [rowKey(one), on]))).map((r) => r.phone);

test("every number the list opened with is ticked until a person unticks it", () => {
  const list = [row("1"), row("2")];
  assert.deepEqual(ticked(list, list), ["1", "2"]);
  assert.deepEqual(ticked(list, list, [[row("2"), false]]), ["1"]);
});

test("a number that a poll adds is not ticked until somebody ticks it", () => {
  const list = [row("1"), row("2")];
  assert.deepEqual(ticked(list, [row("1")]), ["1"]);
  assert.deepEqual(ticked(list, [row("1")], [[row("2"), true]]), ["1", "2"]);
});

test("a number whose reason changed while the list was open loses its tick: nobody read the new one", () => {
  assert.deepEqual(ticked([row("1", "paid on Tuesday")], [row("1")]), []);
  assert.deepEqual(ticked([row("1", "paid on Tuesday")], [row("1")], [[row("1"), true]]), []);
});

test("a number that left the list is not answered for", () => {
  assert.deepEqual(ticked([row("2")], [row("1"), row("2")]), ["2"]);
});

test("the banner counts in words a person would use", () => {
  assert.equal(bannerWords(1), "A buyer already has 1 number for sale");
  assert.equal(bannerWords(5), "Buyers already have 5 numbers for sale");
});

test("an answer says what it did, and first of all what it left out", () => {
  assert.deepEqual(answeredWords("aside", { changed: ["1"], skipped: [] }), {
    title: "1 number set aside",
    hint: "Release one by hand if its buyer gave it back",
  });
  const said = answeredWords("keep", { changed: ["1", "2"], skipped: [{ reason: "it was sold" }] });
  assert.equal(said.title, "2 numbers kept for sale");
  assert.equal(said.hint, "1 left out: it was sold");
  assert.deepEqual(answeredWords("keep", { changed: [], skipped: [{ reason: "a sale stands" }] }), {
    title: "No number was kept",
    hint: "a sale stands",
  });
});
