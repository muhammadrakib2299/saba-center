import assert from "node:assert/strict";
import { test } from "node:test";

import { deliveryContents, deliveryState, hubState, isForTheHub, waitingCount } from "./deliveryWords.ts";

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

test("a client's delivery says where it is on its way to the hub", () => {
  const hub = (state, more = {}) => delivery({ hub: { state, ...more } });
  assert.equal(deliveryState(hub("waiting")).label, "going to the hub");
  assert.equal(deliveryState(hub("waiting")).tone, "neutral");
  assert.equal(deliveryState(hub("sent", {})).label, "sent to the hub");
  assert.equal(isForTheHub(hub("waiting")), true);
  assert.equal(isForTheHub(delivery()), false);
});

test("a hand-off that is being tried again says why", () => {
  const state = deliveryState(delivery({ hub: { state: "waiting", error: "The hub did not answer." } }));
  assert.equal(state.tone, "warn");
  assert.equal(state.hint, "Trying again: The hub did not answer.");
});

test("a parked delivery gives the hub's own sentence", () => {
  const state = deliveryState(delivery({ hub: { state: "parked", error: "This client is suspended at the hub." } }));
  assert.equal(state.label, "parked");
  assert.equal(state.hint, "This client is suspended at the hub.");
});

test("once the hub has checked it, the counts are the hint", () => {
  const state = deliveryState(
    delivery({
      status: "sent_to_hub",
      hub: { state: "done", accounts: { accepted: 5, duplicate: 1, rejected: 0, quarantined: 2 } },
    }),
  );
  assert.equal(state.label, "at the hub");
  assert.equal(state.hint, "5 accepted · 1 already there · 0 refused · 2 held");
});

test("a client's delivery waits for nobody, unless it is parked", () => {
  const list = [
    delivery(),
    delivery({ hub: { state: "waiting" } }),
    delivery({ hub: { state: "parked", error: "x" } }),
    delivery({ status: "sent_to_hub", hub: { state: "sent" } }),
  ];
  assert.equal(waitingCount(list), 2);
});

test("a number the hub already held keeps the files on center too, and the card says so", () => {
  const kept = delivery({
    hub: { state: "done", kept: 1, accounts: { accepted: 3, duplicate: 1, rejected: 0, quarantined: 0 } },
  });
  const state = deliveryState(kept);
  assert.equal(state.label, "at the hub, some already there");
  assert.equal(state.tone, "warn");
  assert.match(state.hint, /1 number was already at the hub: this delivery's files are kept here/);
});

test("what the hub refused is kept on center, and the card says so and still counts", () => {
  const kept = delivery({
    hub: { state: "done", kept: 2, accounts: { accepted: 5, duplicate: 0, rejected: 2, quarantined: 0 } },
  });
  const state = deliveryState(kept);
  assert.equal(state.label, "at the hub, some refused");
  assert.equal(state.tone, "warn");
  assert.match(state.hint, /The hub refused 2: this delivery's files are kept here/);
  assert.equal(waitingCount([kept, delivery({ hub: { state: "sent" } })]), 1);
});

test("while the hub is closed, what waits for it says so", () => {
  const waiting = hubState({ state: "waiting" }, true);
  assert.equal(waiting.label, "waits for the hub");
  assert.match(waiting.hint, /closed/);
  assert.equal(waiting.tone, "neutral");
  // An error from before it closed is not a fault to look at now, and what is there stays there.
  assert.equal(hubState({ state: "waiting", error: "no answer" }, true).tone, "neutral");
  assert.equal(hubState({ state: "done" }, true).label, "at the hub");
  assert.equal(hubState({ state: "waiting" }).label, "going to the hub");
});
