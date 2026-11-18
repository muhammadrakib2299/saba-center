import assert from "node:assert/strict";
import { test } from "node:test";

import { readerWords } from "./readerWords.ts";

/* The read task, as `GET /tasks/{id}` sends it while the screen polls. */

test("a read that has not started says it is waiting for its turn, with no clock", () => {
  // Queued behind another task that holds the account — a verification, a run's dial.
  const words = readerWords({ state: "pending", started_at: null, last_error: null });
  assert.match(words.text, /waiting for its turn/i);
  assert.doesNotMatch(words.text, /listening/i);
  assert.equal(words.clock, false);
});

test("a read put back by the worker says why, and is not listening", () => {
  const words = readerWords({
    state: "pending",
    started_at: "2026-11-18T10:00:00.000Z",
    last_error: "Telegram asked us to wait 517s before trying again.",
  });
  assert.equal(words.text, "Telegram asked us to wait 517s before trying again.");
  assert.equal(words.clock, false);
  assert.equal(words.tone, "warn");
});

test("a read the worker has started is listening, and counts", () => {
  const words = readerWords({ state: "leased", started_at: "2026-11-18T10:00:00.000Z", last_error: null });
  assert.equal(words.text, "Listening for the code…");
  assert.equal(words.clock, true);
});

test("before the first answer it is starting, not listening", () => {
  const words = readerWords(null);
  assert.doesNotMatch(words.text, /listening/i);
  assert.equal(words.clock, false);
});
