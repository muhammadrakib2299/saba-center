import assert from "node:assert/strict";
import { test } from "node:test";

import { consoleReadWords, liveRunRefetchMs } from "./liveRunRead.ts";

/** What `GET /sell/runs/{id}/live` answers for a run this installation does not have. */
const NOT_HERE = { problem: { status: 404, code: "resource.not_found" } };
/** What the client throws when the server does not answer at all. */
const NOT_ANSWERING = { problem: { status: 0, code: "network.unreachable" } };
const RUNNING = { state: "running", ended_at: null };

test("a run this installation does not have is not asked for again", () => {
  assert.equal(liveRunRefetchMs(undefined, NOT_HERE), false);
});

test("and the console says so, in place of reading it for ever", () => {
  const words = consoleReadWords({ runId: 412, hasRun: false, loading: false, error: NOT_HERE, lastReadAt: null });
  assert.equal(words.headline, "No run #412 here");
  assert.equal(words.empty, "No run #412 here");
});

test("a server that stops answering is asked again, and what is shown says when it was read", () => {
  assert.equal(liveRunRefetchMs(RUNNING, NOT_ANSWERING), 1500);
  const words = consoleReadWords({ runId: 7, hasRun: true, loading: false, error: NOT_ANSWERING, lastReadAt: "10:41:07" });
  assert.equal(words.stale, "last read at 10:41:07");
  assert.equal(words.headline, null);
});

test("a run never read because the server is not answering says that, and keeps asking", () => {
  assert.equal(liveRunRefetchMs(undefined, NOT_ANSWERING), 1500);
  const words = consoleReadWords({ runId: 7, hasRun: false, loading: false, error: NOT_ANSWERING, lastReadAt: null });
  assert.match(words.headline ?? "", /could not be read/i);
  assert.doesNotMatch(words.headline ?? "", /^Reading/);
});

test("a run read and going is read again; a finished one is not", () => {
  assert.equal(liveRunRefetchMs(RUNNING, null), 1500);
  assert.equal(liveRunRefetchMs({ state: "completed", ended_at: "2026-11-18T10:00:00.000Z" }, null), false);
  // An emergency stop marks the row stopped at once; the account in the door still finishes.
  assert.equal(liveRunRefetchMs({ state: "stopped", ended_at: null }, null), 1500);
  const fresh = consoleReadWords({ runId: 7, hasRun: true, loading: false, error: null, lastReadAt: "10:41:07" });
  assert.deepEqual(fresh, { headline: null, empty: "The run has not reached an account yet", stale: null });
});

test("the first read in flight reads as reading", () => {
  const words = consoleReadWords({ runId: 7, hasRun: false, loading: true, error: null, lastReadAt: null });
  assert.equal(words.headline, "Reading the run…");
  assert.equal(words.empty, "Reading the run…");
});
