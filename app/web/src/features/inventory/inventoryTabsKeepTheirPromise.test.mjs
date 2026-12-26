import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { applyTab, opensOnActiveStock, tabFromParams } from "./inventoryTabs.ts";

const at = (search) => new URLSearchParams(search);
const tabOf = (search) => tabFromParams(at(search));

test("a link that filters shows what it was for, whatever state it is in", () => {
  // *Open these accounts* after an import showed 27 of 38, and *saved at the password wall* none of 2.
  for (const link of ["import=12", "import_id=12", "twofa_wall=true", "country=de", "stale=true", "has_notes=true"]) {
    assert.equal(opensOnActiveStock(at(link), 25), false, link);
  }
  // Ctrl+K on a dead or a sold number found nothing.
  assert.equal(opensOnActiveStock(at("q=8801712345678"), 25), false);
});

test("a link that only says how to show the page still opens on Active", () => {
  for (const link of ["", "run=4", "size=100", "sort=-imported_at", "page=2"]) {
    assert.equal(opensOnActiveStock(at(link), 25), true, link);
  }
});

test("a new tab does not keep a filter that only the one before can answer", () => {
  const sale = "sold_to=lion&sold_by=me&sale_status=waiting&sold_from=2026-12-01&sold_until=2026-12-20";
  assert.equal(applyTab(at("availability=sellable&blocker=ready&blocker=exit"), "sold").toString(), "availability=sold");
  assert.equal(applyTab(at(`availability=sold&${sale}`), "sellable").toString(), "availability=sellable");
  assert.equal(applyTab(at("availability=sellable&col.x=high&worth=lion&sort=worth"), "sold").toString(), "availability=sold");
});

test("a new tab keeps the filters that mean the same on it", () => {
  assert.equal(
    applyTab(at("availability=sellable&country=de&q=44&import=3&run=9&size=100"), "sold").toString(),
    "country=de&q=44&import=3&run=9&size=100&availability=sold",
  );
  assert.equal(applyTab(at("availability=sellable&worth=lion"), "held").toString(), "worth=lion&availability=held");
});

test("two states picked together are no single tab", () => {
  // *Dead* was lit over rows that are for sale.
  assert.equal(tabOf("availability=sellable&disposition=dead"), "multi");
  assert.equal(tabOf("availability=sellable&disposition=frozen&disposition=banned"), "multi");
  assert.equal(tabOf("availability=sellable&twofa_waiting=true"), "multi");
  assert.equal(tabOf("disposition=dead&twofa_waiting=true"), "multi");
  assert.equal(tabOf("availability=sellable&availability=quarantined&undispositioned=true"), "multi");
});

test("one state written in two words is still its own tab", () => {
  assert.equal(tabOf("availability=quarantined&disposition=dead"), "dead");
  assert.equal(tabOf("availability=quarantined&undispositioned=true"), "quarantined");
  assert.equal(tabOf("undispositioned=true"), "quarantined");
  assert.equal(tabOf("availability=locked_2fa&twofa_waiting=true"), "twofa_waiting");
  assert.equal(tabOf("disposition=waiting&twofa_waiting=true"), "twofa_waiting");
});

test("a click made while a search is still being typed is not undone by it", () => {
  // The search is sent a quarter of a second after the last key. It was written over the address
  // as that stood when the key was pressed, so the tab clicked meanwhile was gone again.
  const page = readFileSync(new URL("./InventoryPage.tsx", import.meta.url), "utf8");
  const typing = page.slice(page.indexOf("const onTypeQuery ="), page.indexOf("const rows = accounts.data"));
  assert.match(typing, /setTimeout\([\s\S]*latestParams\.current/);
  assert.match(page, /latestParams\.current = params;/);
  // And the words stay in the box while they wait to be sent.
  assert.match(page, /if \(searchTimer\.current !== undefined\) return;\s*setTypedQuery/);
});
