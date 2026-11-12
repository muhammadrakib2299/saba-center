import assert from "node:assert/strict";
import { test } from "node:test";

import { STATE_TONE, STATE_WORD, lapsesIn, namedNumbers, splitRequests } from "./approvalWords.ts";

const row = (id, state) => ({ id, state });

test("what is waiting comes in the order it was asked", () => {
  const { waiting } = splitRequests([row(5, "pending"), row(2, "pending"), row(4, "approved")]);
  assert.deepEqual(waiting.map((r) => r.id), [2, 5]);
});

test("what was decided comes newest first, and only the last few", () => {
  const rows = [1, 2, 3, 4, 5, 6, 7, 8].map((id) => row(id, "refused"));
  const { decided } = splitRequests(rows, 3);
  assert.deepEqual(decided.map((r) => r.id), [8, 7, 6]);
});

test("nothing asked is two empty lists", () => {
  assert.deepEqual(splitRequests([]), { waiting: [], decided: [] });
});

test("every state the server sends has a word and a tone", () => {
  for (const state of ["pending", "approved", "refused", "failed", "expired"]) {
    assert.ok(STATE_WORD[state], state);
    assert.ok(STATE_TONE[state], state);
  }
});

test("a yes that could not be carried out does not read as a yes", () => {
  assert.notEqual(STATE_WORD.failed, STATE_WORD.approved);
  assert.equal(STATE_TONE.failed, "bad");
});

test("when a request lapses", () => {
  const now = Date.parse("2026-11-12T12:00:00Z");
  assert.equal(lapsesIn("2026-11-12T12:12:00Z", now), "in 12 minutes");
  assert.equal(lapsesIn("2026-11-12T12:01:00Z", now), "in 1 minute");
  assert.equal(lapsesIn("2026-11-12T12:00:20Z", now), "in under a minute");
  assert.equal(lapsesIn("2026-11-12T11:59:00Z", now), "any moment");
});

test("a long list of numbers is cut and counted", () => {
  assert.equal(namedNumbers(["a", "b"]), "a, b");
  assert.equal(namedNumbers(["a", "b", "c", "d", "e", "f"]), "a, b, c, d and 2 more");
});
