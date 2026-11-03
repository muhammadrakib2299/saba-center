import assert from "node:assert/strict";
import { test } from "node:test";

import { stripText } from "./statusStripText.ts";

const health = { version: "0.1.0", safe_mode: true, accounts: 48, sellable: 26, worker_running: true };

test("ok", () => {
  const t = stripText({ ...health, alive: 36 }, "ok", 8765);
  assert.equal(t.left, "online :8765 · worker running · safe mode on");
  assert.equal(t.right, "36 alive / 48 accounts · v0.1.0");
  assert.equal(t.tone, "good");
});

test("a stopped worker and safe mode off say so", () => {
  const t = stripText({ ...health, worker_running: false, safe_mode: false, alive: 36 }, "ok", 8766);
  assert.equal(t.left, "online :8766 · worker stopped · safe mode off");
});

test("alive not known yet reads accounts only", () => {
  assert.equal(stripText(health, "ok", 8765).right, "48 accounts · v0.1.0");
});

test("error says not answering and nothing else", () => {
  assert.deepEqual(stripText(undefined, "error", 8765), { left: "not answering", right: "", tone: "bad" });
});

test("error after a good answer still shows no stale counts", () => {
  assert.deepEqual(stripText({ ...health, alive: 36 }, "error", 8765), { left: "not answering", right: "", tone: "bad" });
});

test("loading says checking", () => {
  const t = stripText(undefined, "loading", 8765);
  assert.equal(t.left, "checking…");
  assert.equal(t.tone, "muted");
});

test("the query's state: pending is loading, an error is an error", async () => {
  const { stripState } = await import("./statusStripText.ts");
  assert.equal(stripState({ isPending: true, isError: false, dataUpdatedAt: 0 }, 1_000), "loading");
  assert.equal(stripState({ isPending: false, isError: true, dataUpdatedAt: 1_000 }, 2_000), "error");
  assert.equal(stripState({ isPending: false, isError: false, dataUpdatedAt: 1_000 }, 2_000), "ok");
});

test("an answer older than three polls is not answering, even with no error yet", async () => {
  const { stripState, STALE_AFTER_MS } = await import("./statusStripText.ts");
  assert.equal(stripState({ isPending: false, isError: false, dataUpdatedAt: 0 }, STALE_AFTER_MS + 1), "error");
  assert.equal(stripState({ isPending: false, isError: false, dataUpdatedAt: 0 }, STALE_AFTER_MS - 1), "ok");
});
