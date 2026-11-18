import assert from "node:assert/strict";
import { test } from "node:test";

import { STARTING_FOR_MS, followTask, previewRefreshMs, queuedRunWords } from "./sellQueue.ts";

/* -------------------------------------------------------- following the task */

test("a running task that names its run opens that run's console", () => {
  assert.deepEqual(followTask({ state: "leased", result: { run_id: 412 }, last_error: null }), {
    kind: "open",
    runId: 412,
  });
});

test("a run that began and then died still opens its console, which says why", () => {
  // The task is dead (a lost lease, a crash) but the run exists: its console is the answer,
  // not a toast saying the run could not be launched.
  assert.deepEqual(
    followTask({ state: "dead", result: { run_id: 412 }, last_error: "the lease expired after the last attempt" }),
    { kind: "open", runId: 412 },
  );
});

test("a task refused before any run existed says why", () => {
  assert.deepEqual(
    followTask({
      state: "dead",
      result: null,
      last_error: "No connected Telegram account to sell through.",
    }),
    { kind: "failed", reason: "No connected Telegram account to sell through." },
  );
});

test("a task still waiting is waited on, whatever any clock says", () => {
  assert.deepEqual(followTask({ state: "pending", result: null, last_error: null }), { kind: "wait" });
  assert.deepEqual(followTask(null), { kind: "wait" });
});

/* ---------------------------------------------------- the confirmation's life */

const SERVER_NOW = Date.parse("2026-11-18T10:00:00.000Z");
const PREVIEW = {
  confirm_token: "token",
  // Five minutes from the server's own clock, as `POST /sell/runs/preview` mints it.
  confirm_expires_at: "2026-11-18T10:05:00.000Z",
};

test("the preview is asked again four minutes after it arrived, on any machine's clock", () => {
  // The browser's clock is the browser's: ten minutes ahead of the server, or six behind.
  for (const skew of [0, 10 * 60_000, -6 * 60_000]) {
    assert.equal(previewRefreshMs(PREVIEW, SERVER_NOW + skew), 4 * 60_000, `skew ${skew / 60_000} min`);
  }
});

test("a preview that minted no confirmation is not asked again on a timer", () => {
  assert.equal(previewRefreshMs({ confirm_token: null, confirm_expires_at: null }, SERVER_NOW), false);
  assert.equal(previewRefreshMs(undefined, SERVER_NOW), false);
});

/* ------------------------------------------------------- a run still queued */

const PENDING = { state: "pending", last_error: null };

test("a run nothing has started says what it is waiting for, and that it can be cancelled", () => {
  // Every connected account is mid-run: the balancer holds the run back until one is free.
  const words = queuedRunWords(PENDING, STARTING_FOR_MS + 1_000);
  assert.match(words.text, /waiting for a free connected account/i);
  assert.doesNotMatch(words.text, /continues in the background|Live runs/i, "no run exists to show there");
  assert.equal(words.tone, "warn");
  assert.equal(words.cancellable, true);
});

test("the first seconds read as starting, and can already be cancelled", () => {
  const words = queuedRunWords(PENDING, 3_000);
  assert.match(words.text, /^Starting/);
  assert.equal(words.cancellable, true);
});

test("a run put back by the worker says the worker's own reason, whenever it is read", () => {
  const words = queuedRunWords(
    { state: "pending", last_error: "the connected account was in use; waiting for it" },
    2_000,
  );
  assert.equal(words.text, "The connected account was in use; waiting for it");
  assert.equal(words.cancellable, true);
});

test("a run the worker has taken is starting, and is stopped from its console, not cancelled", () => {
  const words = queuedRunWords({ state: "leased", last_error: null }, STARTING_FOR_MS + 60_000);
  assert.match(words.text, /^Starting/);
  assert.equal(words.cancellable, false);
});
