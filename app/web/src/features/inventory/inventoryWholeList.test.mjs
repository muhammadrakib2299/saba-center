import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  ONCE_IN_THE_BROWSER,
  SERVER_SORT,
  VALUE_LABEL,
  activeFilterCount,
  applySort,
  buildAccountQuery,
  buildServerFilterChips,
  clearFilters,
} from "./inventoryFilters.ts";

const at = (search) => new URLSearchParams(search);
const ask = (search, defaultSort = "-imported_at") => buildAccountQuery(at(search), { page: 1, pageSize: 50, defaultSort });
const page = readFileSync(new URL("./InventoryPage.tsx", import.meta.url), "utf8").replace(/\r\n/g, "\n");
const server = readFileSync(new URL("../../../../server/services/inventory_facts.py", import.meta.url), "utf8");

test("worth and the sale's figures are filtered by the server", () => {
  const query = ask("worth=tier_high&worth=lion&sold_quoted=mid&sold_price=underquote&sold_window=overdue");
  assert.deepEqual(query.worth, ["tier_high", "lion"]);
  assert.deepEqual(query.sold_quoted, ["mid"]);
  assert.deepEqual(query.sold_price, ["underquote"]);
  assert.deepEqual(query.sold_window, ["overdue"]);
});

test("an address saved when the browser did it still means what it said", () => {
  const query = ask("col.worth=tier_high,Lion&col.sort=-worth");
  assert.deepEqual(query.worth, ["tier_high", "Lion"]);
  assert.equal(query.sort, "-worth");
  assert.equal(activeFilterCount(at("col.worth=tier_high")), 1);
  assert.equal(clearFilters(at("worth=lion&col.worth=tier_high&sold_window=open")).toString(), "");
});

test("each has one chip, in words, and the chip takes it off", () => {
  let left;
  const chips = buildServerFilterChips(at("worth=tier_high&worth=lion"), { worth: [{ value: "lion", label: "Lion", count: 0 }] }, (next) => {
    left = next.toString();
  });
  assert.deepEqual(chips.map((chip) => [chip.key, chip.value]), [["worth", "High value ($1.50+), Lion"]]);
  chips[0].onRemove();
  assert.equal(left, "");
});

test("no column orders or narrows one page of a longer list without saying so", () => {
  const columns = page.split(/\n\s+key: "/).slice(1).filter((part) => /\n\s+header:/.test(part));
  assert.ok(columns.length >= 13, `${columns.length} columns read`);
  for (const text of columns) {
    const key = text.slice(0, text.indexOf('"'));
    if (key === "sold_how") {
      assert.match(text, /sortable: wholeListHere,/);
      assert.match(text, /\(this page\)/);
      continue;
    }
    if (/\n\s+sortable: true/.test(text)) {
      assert.match(text, /\n\s+serverSort: true/, `${key} is sorted in the browser`);
      assert.ok(SERVER_SORT[key], `${key} has no server order`);
    }
    if (/\n\s+filter: /.test(text)) assert.match(text, /\n\s+serverFilter: true/, `${key} is filtered in the browser`);
  }
});

test("the figures under the table are the whole list's until something is ticked", () => {
  const footer = page.slice(page.indexOf("footer={({ visible"));
  for (const total of ["quoted_cents", "paid_cents", "worth_cents", "worth_stale_count"]) {
    assert.match(footer, new RegExp(`whole\\?\\.${total} \\?\\?`), total);
  }
  assert.doesNotMatch(page, /readyRows/);
});

test("a click on the heading a tab is already ordered by turns the order round", () => {
  const twice = applySort(at("availability=sellable"), null, "-imported_at");
  assert.equal(twice.get("sort"), "imported_at");
  assert.equal(applySort(at("availability=sold"), null, "-sold_at").get("sort"), "sold_at");
  // Every other heading still goes up, down, and back to the tab's own order.
  assert.equal(applySort(at("sort=-phone"), null, "-imported_at").get("sort"), null);
});

test("every price tier the server can answer has its words here", () => {
  const tiers = [...server.matchAll(/^ {4}"(tier_\w+)":/gm)].map((match) => match[1]);
  assert.ok(tiers.length === 5, tiers.join());
  for (const tier of tiers) assert.ok(VALUE_LABEL[tier], tier);
  assert.deepEqual([...ONCE_IN_THE_BROWSER], ["worth", "sold_quoted", "sold_price", "sold_window"]);
});
