import test from "node:test";
import assert from "node:assert/strict";

import {
  NO_FILTERS,
  checkSaid,
  everyExitIsShown,
  exitQuery,
  exitTabs,
  exitsLeftOutSaid,
  filtering,
  orderOfExits,
  ticksStillShown,
} from "./exitList.ts";

/* Connects → Proxy read every exit in service and filtered, counted and searched them in the
   browser. After an import of 40,000 accounts that list is 40,000 rows: the request for it
   took the server a minute, every thirty seconds, and the table could not be drawn (D264).
   The list is now a page of rows, the counts are the server's, and a filter is a question to
   the server — decided here, in plain functions, so it can be held to on Node. */

test("no filter asks for nothing", () => {
  assert.deepEqual(exitQuery(NO_FILTERS), {});
  assert.equal(filtering(NO_FILTERS), false);
});

test("each filter becomes what the server is asked", () => {
  assert.deepEqual(exitQuery({ ...NO_FILTERS, tab: "ok" }), { health: "ok" });
  assert.deepEqual(exitQuery({ ...NO_FILTERS, tab: "failing" }), { health: "failing" });
  assert.deepEqual(exitQuery({ ...NO_FILTERS, tab: "untested" }), { health: "untested" });
  assert.deepEqual(exitQuery({ ...NO_FILTERS, tab: "saved" }), { saved: true });
  assert.deepEqual(
    exitQuery({ tab: "failing", protocol: "http", provider: "nodemaven", usage: "idle", search: "  gate.x:1080 " }),
    { health: "failing", kind: "http", provider: "nodemaven", usage: "idle", q: "gate.x:1080" },
  );
  assert.equal(filtering({ ...NO_FILTERS, search: "   " }), false, "spaces are not a search");
  assert.equal(filtering({ ...NO_FILTERS, usage: "in_use" }), true);
});

const counts = (over = {}) => ({
  total: 40000,
  ok: 31000,
  degraded: 40,
  dead: 960,
  unknown: 8000,
  saved: 0,
  matching: 40000,
  ...over,
});

test("the tabs carry the counts of every exit, not of the rows on screen", () => {
  assert.deepEqual(exitTabs(counts()), [
    { value: "all", label: "All", count: 40000 },
    { value: "ok", label: "Answering", count: 31000, tone: "good" },
    // Dead and degraded, which is also what the tab lists: its figure and its rows agree.
    { value: "failing", label: "Failing", count: 1000, tone: "bad" },
    { value: "untested", label: "Not tested", count: 8000 },
  ]);
});

test("a tab with nothing in it stays plain, and the two that are sometimes empty stay away", () => {
  assert.deepEqual(exitTabs(counts({ total: 3, ok: 0, degraded: 0, dead: 0, unknown: 0, saved: 2 })), [
    { value: "all", label: "All", count: 3 },
    { value: "ok", label: "Answering", count: 0, tone: undefined },
    { value: "failing", label: "Failing", count: 0, tone: undefined },
    { value: "saved", label: "Saved", count: 2 },
  ]);
  assert.deepEqual(
    exitTabs(undefined).map((tab) => [tab.value, tab.count]),
    [
      ["all", 0],
      ["ok", 0],
      ["failing", 0],
    ],
    "before the first answer",
  );
});

test("a list that does not carry every exit says so, and what it put first", () => {
  assert.equal(exitsLeftOutSaid(500, 500, false), "");
  assert.equal(exitsLeftOutSaid(21, 21, true), "");
  assert.equal(
    exitsLeftOutSaid(500, 40000, false),
    "Showing 500 of 40,000 exits, the failing first — the counts are of every exit",
  );
  assert.equal(
    exitsLeftOutSaid(500, 8000, true),
    "Showing 500 of the 8,000 exits that match, the failing first — search or filter to narrow them",
  );
});

test("a check says what it found, or that it was queued", () => {
  const row = (health) => ({ health });
  assert.deepEqual(checkSaid([row("ok"), row("ok"), row("degraded")]), {
    ok: true,
    title: "Exits answering",
    body: "3 checked",
  });
  assert.deepEqual(checkSaid([row("ok"), row("dead"), row("dead")]), {
    ok: false,
    title: "Exits are down",
    body: "2 of 3 not answering",
  });
  // More exits than one request can dial: the server queues the check and says so.
  assert.deepEqual(checkSaid({ queued: 80, exits: 40000, already_queued: false }), {
    ok: true,
    title: "Checking 40,000 exits",
    body: "Queued in 80 parts, the failing first — each row says when it was last checked",
  });
  assert.deepEqual(checkSaid({ queued: 1, exits: 320, already_queued: false }), {
    ok: true,
    title: "Checking 320 exits",
    body: "Queued — each row says when it was last checked",
  });
  assert.deepEqual(checkSaid({ queued: 0, exits: 40000, already_queued: true }), {
    ok: true,
    title: "Already checking",
    body: "An earlier check of the 40,000 exits is still being worked through",
  });
});

/* Found in review, 2026-12-23: the columns still sorted and filtered in the browser, over a
   list the server had cut to five hundred. */

test("the table puts its own rows in order only when every matching exit is on screen", () => {
  // 40,000 exits, 500 on screen: "the busiest" would be the busiest of those 500.
  assert.equal(everyExitIsShown(500, 40_000), false);
  assert.equal(everyExitIsShown(60, 60), true);
  assert.equal(everyExitIsShown(0, 0), true);
  // The counts have not arrived yet: nothing is known to be left out.
  assert.equal(everyExitIsShown(12, undefined), true);
});

test("an order chosen over a whole list is not kept over a list that is cut", () => {
  // Sorted by *Accounts* while sixty exits were all on screen; then a filter is cleared and
  // five hundred of forty thousand arrive. The table kept the order it had been given, with no
  // heading left to clear it by: the busiest of those five hundred, read as the busiest.
  const chosen = { key: "accounts", dir: "desc" };
  assert.equal(orderOfExits(chosen, true), chosen);
  assert.equal(orderOfExits(chosen, false), null);
  assert.equal(orderOfExits(null, true), null);
  assert.equal(orderOfExits(null, false), null);
});

test("a tick goes with a row that has left the list", () => {
  const rows = [{ id: 1 }, { id: 2 }, { id: 3 }];
  const ticked = new Set(["2", "3", "9"]); // 9 was filtered away, or retired by someone else
  assert.deepEqual([...ticksStillShown(ticked, rows)].sort(), ["2", "3"]);
  // Nothing to take away: the same set, so the page does not draw itself again for nothing.
  const same = new Set(["1", "2"]);
  assert.equal(ticksStillShown(same, rows), same);
  const none = new Set();
  assert.equal(ticksStillShown(none, []), none);
});
