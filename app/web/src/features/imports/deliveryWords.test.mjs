import assert from "node:assert/strict";
import { test } from "node:test";

import { deliveryContents, deliveryState, waitingCount } from "./deliveryWords.ts";

const delivery = (over = {}) => ({ status: "pending", stopped_at: null, pairs_count: 3, file_count: 6, ...over });

test("each state has its word", () => {
  assert.equal(deliveryState(delivery()).label, "waiting");
  assert.equal(deliveryState(delivery({ status: "accepted" })).label, "imported");
  assert.equal(deliveryState(delivery({ status: "rejected" })).label, "refused");
});

test("a pending delivery whose import stopped says so, and how to finish it", () => {
  const state = deliveryState(delivery({ stopped_at: "2026-11-24T10:00:00Z" }));
  assert.equal(state.label, "stopped");
  assert.equal(state.tone, "warn");
  assert.match(state.hint, /import the rest/);
});

test("what came in it: pairs, and any files outside a pair", () => {
  assert.equal(deliveryContents(delivery()), "3 pairs");
  assert.equal(deliveryContents(delivery({ pairs_count: 1, file_count: 2 })), "1 pair");
  assert.equal(deliveryContents(delivery({ pairs_count: 2, file_count: 5 })), "2 pairs · 1 more file");
  assert.equal(deliveryContents(delivery({ pairs_count: 0, file_count: 3 })), "0 pairs · 3 more files");
});

test("the badge counts what is waiting, stopped ones included", () => {
  const list = [
    delivery(),
    delivery({ stopped_at: "2026-11-24T10:00:00Z" }),
    delivery({ status: "accepted" }),
    delivery({ status: "rejected" }),
  ];
  assert.equal(waitingCount(list), 2);
  assert.equal(waitingCount([]), 0);
});
