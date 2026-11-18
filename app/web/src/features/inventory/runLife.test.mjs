import { test } from "node:test";
import assert from "node:assert/strict";

import { pillMark, runsPollMs, stillMoving } from "./runLife.ts";

const AT = "2026-11-18T07:00:00Z";

/* F13: an emergency stop marks the run `stopped` at once; the account in the door, its sale,
   its sign-out and the run's own end land minutes later. The board dropped to its slow poll the
   moment no card was live, and the minimised pill did the same. */
test("a stopped run that has not ended is still moving, and the board keeps asking", () => {
  const settling = { state: "stopped", ended_at: null };
  assert.equal(stillMoving(settling), true);
  assert.equal(runsPollMs([settling, { state: "completed", ended_at: AT }], 2500), 2500);
});

test("runs that have all ended are asked about slowly", () => {
  assert.equal(stillMoving({ state: "stopped", ended_at: AT }), false);
  assert.equal(runsPollMs([{ state: "completed", ended_at: AT }, { state: "failed", ended_at: AT }], 2500), 20_000);
  assert.equal(runsPollMs([{ state: "running", ended_at: null }], 3000), 3000);
});

/* F13: the minimised pill drew the same green tick for every run that was no longer live. */
test("the pill's mark says how the run ended", () => {
  assert.equal(pillMark({ state: "failed", ended_at: AT }), "failed");
  assert.equal(pillMark({ state: "stopped", ended_at: AT }), "stopped");
  assert.equal(pillMark({ state: "completed", ended_at: AT }), "finished");
  assert.equal(pillMark({ state: "stopped", ended_at: null }), "moving");
  assert.equal(pillMark(undefined), "unknown");
});
