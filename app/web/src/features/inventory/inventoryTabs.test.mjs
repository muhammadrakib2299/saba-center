import assert from "node:assert/strict";
import { test } from "node:test";

import { TAB_FROZEN_BANNED, applyTab, tabCountFor, tabFromParams } from "./inventoryTabs.ts";

test("frozen_banned sets both dispositions and clears the rest", () => {
  const p = applyTab(new URLSearchParams("availability=sellable&page=3&sort=-worth&col.sort=worth"), "frozen_banned");
  assert.deepEqual(p.getAll("disposition"), ["frozen", "banned"]);
  assert.equal(p.get("availability"), null);
  assert.equal(p.get("page"), null);
  assert.equal(p.get("sort"), null);
  assert.equal(p.get("col.sort"), null);
  assert.equal(TAB_FROZEN_BANNED, "frozen_banned");
});

test("a lone frozen or banned bookmark still lands on the merged tab", () => {
  assert.equal(tabFromParams(new URLSearchParams("disposition=frozen")), "frozen_banned");
  assert.equal(tabFromParams(new URLSearchParams("disposition=banned")), "frozen_banned");
  assert.equal(tabFromParams(new URLSearchParams("disposition=frozen&disposition=banned")), "frozen_banned");
});

test("other axes are untouched", () => {
  assert.equal(tabFromParams(new URLSearchParams("ready=true")), "ready");
  assert.equal(tabFromParams(new URLSearchParams("twofa_waiting=true")), "twofa_waiting");
  assert.equal(tabFromParams(new URLSearchParams("disposition=dead")), "dead");
  assert.equal(tabFromParams(new URLSearchParams("availability=sold")), "sold");
  assert.equal(tabFromParams(new URLSearchParams("availability=quarantined&undispositioned=true")), "quarantined");
  assert.equal(tabFromParams(new URLSearchParams("availability=sold&availability=held")), "multi");
  assert.equal(tabFromParams(new URLSearchParams("")), "");
});

test("each tab writes its own axis and nothing else", () => {
  assert.equal(applyTab(new URLSearchParams("disposition=frozen"), "ready").toString(), "ready=true");
  assert.equal(applyTab(new URLSearchParams(""), "twofa_waiting").toString(), "twofa_waiting=true");
  assert.equal(applyTab(new URLSearchParams("ready=true"), "dead").toString(), "disposition=dead");
  assert.equal(applyTab(new URLSearchParams(""), "quarantined").toString(), "availability=quarantined&undispositioned=true");
  assert.equal(applyTab(new URLSearchParams("q=380"), "sold").toString(), "q=380&availability=sold");
  assert.equal(applyTab(new URLSearchParams("availability=sold"), "").toString(), "");
});

test("the merged tab round-trips", () => {
  assert.equal(tabFromParams(applyTab(new URLSearchParams(""), "frozen_banned")), "frozen_banned");
});

test("count sums the two fates", () => {
  assert.equal(tabCountFor("frozen_banned", { by_disposition: { frozen: 1, banned: 2 }, by_availability: {} }), 3);
  assert.equal(tabCountFor("frozen_banned", { by_disposition: {}, by_availability: {} }), 0);
});

test("the page opens on Active Stock only when the link names no tab at all", async () => {
  const { opensOnActiveStock } = await import("./inventoryTabs.ts");
  assert.equal(opensOnActiveStock(new URLSearchParams(""), 25), true);
  assert.equal(opensOnActiveStock(new URLSearchParams("q=380"), 25), true);
  assert.equal(opensOnActiveStock(new URLSearchParams(""), 0), false);
  // A bell link or an old bookmark is a tab already; adding `availability=sellable` to it
  // turned "frozen" into "frozen and sellable", which matches nothing.
  assert.equal(opensOnActiveStock(new URLSearchParams("disposition=frozen"), 25), false);
  assert.equal(opensOnActiveStock(new URLSearchParams("twofa_waiting=true"), 25), false);
  assert.equal(opensOnActiveStock(new URLSearchParams("ready=true"), 25), false);
  assert.equal(opensOnActiveStock(new URLSearchParams("availability=sold"), 25), false);
});
