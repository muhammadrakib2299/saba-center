import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { SYNC_STAGES, allEnded, firstSyncView } from "./firstSync.ts";

/* The first sync's screen, from the tasks the server reports (the setup review's S13: the mapping
   lived in the component, where no test reached it). */

let next = 1;
const task = (kind, state, error = null) => ({ id: next++, kind, state, error });
/** One task per stage the screen draws, each in the state given, in the screen's order. */
const tasksIn = (...states) => SYNC_STAGES.map((stage, index) => task(stage.kind, states[index] ?? "pending"));
const view = (tasks, { ids = tasks.map((t) => t.id), answered = true, startError = null } = {}) =>
  firstSyncView({ ids, tasks, answered, startError });
const statuses = (result) => result.stages.map((stage) => stage.status);

/** The kinds `POST /sellers/{phone}/first-sync` queues, in its order, read from the route. */
function queuedKinds() {
  const source = readFileSync(new URL("../../../../server/api/routes/sellers.py", import.meta.url), "utf8");
  const block = /FIRST_SYNC_KINDS = \(([^)]*)\)/.exec(source);
  assert.ok(block, "routes/sellers.py is not being read");
  return [...block[1].matchAll(/"([a-z_]+)"/g)].map((match) => match[1]);
}

test("the screen draws every task the server queues, in the server's order", () => {
  const queued = queuedKinds();
  const drawn = SYNC_STAGES.map((stage) => stage.kind);
  // A stage with no task behind it would wait for ever, and a task with no stage held the screen
  // on "Setting up" under a full bar while it ran unseen (the setup review's S3: the books pass).
  // One drawn out of order would read as the work running backwards.
  assert.deepEqual(drawn, queued, `the screen draws ${drawn.join(", ")}; the server queues ${queued.join(", ")}`);
});

test("the bar is full only when nothing is left to wait for", () => {
  // Every task the server queued, all ended but the last, which is still running.
  const tasks = queuedKinds().map((kind) => task(kind, "done"));
  tasks[tasks.length - 1].state = "leased";
  const running = view(tasks);
  assert.equal(running.settled, false);
  assert.ok(running.percentage < 100, `the bar reads ${running.percentage}% while a task runs`);

  tasks[tasks.length - 1].state = "done";
  const ended = view(tasks);
  assert.equal(ended.settled, true);
  assert.equal(ended.percentage, 100);
});

test("before the start answers, every stage waits and nothing is settled", () => {
  const result = firstSyncView({ ids: null, tasks: [], answered: false, startError: null });
  assert.deepEqual(statuses(result), SYNC_STAGES.map(() => "waiting"));
  assert.equal(result.settled, false);
  assert.equal(result.complete, 0);
  assert.equal(result.percentage, 0);
});

test("each stage shows its own task: queued waits, leased runs, done is done", () => {
  const result = view(tasksIn("done", "leased", "pending"));
  assert.deepEqual(statuses(result).slice(0, 3), ["done", "running", "waiting"]);
  assert.equal(result.settled, false, "work is still running");
  assert.equal(result.complete, 1);
  assert.equal(result.percentage, Math.round((1 / SYNC_STAGES.length) * 100));
  assert.deepEqual(result.failures, []);
});

test("the answer's order does not matter: a stage is matched to its task by kind", () => {
  const tasks = tasksIn("done", "leased").reverse();
  assert.deepEqual(statuses(view(tasks)).slice(0, 2), ["done", "running"]);
});

test("a task that ended other than done is a failed stage, and a failure for the closing toast", () => {
  const tasks = tasksIn("done", "dead", "failed", "done");
  tasks[1].error = "The scan stopped: Telegram asked us to wait";
  const result = view(tasks);
  assert.deepEqual(statuses(result).slice(0, 4), ["done", "failed", "failed", "done"]);
  assert.deepEqual(
    result.failures.map((failed) => [failed.kind, failed.error]),
    [
      ["seller_conversation_scan", "The scan stopped: Telegram asked us to wait"],
      ["seller_history_sync", null],
    ],
  );
});

test("settled once every task the server returned has ended, and not before", () => {
  assert.equal(view(tasksIn(...SYNC_STAGES.map(() => "done"))).settled, true);
  assert.equal(view(tasksIn(...SYNC_STAGES.map((_, index) => (index === 2 ? "dead" : "done")))).settled, true);
  const oneLeft = tasksIn(...SYNC_STAGES.map(() => "done"));
  oneLeft[oneLeft.length - 1].state = "leased";
  assert.equal(view(oneLeft).settled, false);
  assert.equal(allEnded([]), false, "no answer yet is not an ended sync");
});

test("when every stage is done the bar is full", () => {
  const result = view(tasksIn(...SYNC_STAGES.map(() => "done")));
  assert.equal(result.complete, SYNC_STAGES.length);
  assert.equal(result.percentage, 100);
});

test("a sync that could not start is settled at once, and every stage says it failed", () => {
  const result = firstSyncView({ ids: [], tasks: [], answered: false, startError: "The vault is locked." });
  assert.equal(result.settled, true);
  assert.deepEqual(statuses(result), SYNC_STAGES.map(() => "failed"));
});

test("ids the server no longer knows leave nothing to wait for", () => {
  // Pruned, or another installation's: the poll answers with no tasks at all.
  const result = firstSyncView({ ids: [901, 902], tasks: [], answered: true, startError: null });
  assert.equal(result.settled, true);
  assert.equal(result.complete, 0);
});
