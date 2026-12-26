import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  noBuyerYet,
  SHOWN_AFTER_MS,
  SLOW_AFTER_MS,
  SYNC_STAGES,
  afterRetry,
  allEnded,
  firstSyncLine,
  firstSyncView,
  isSlow,
  retryKinds,
  took,
} from "./firstSync.ts";

/* The first sync's screen, from the tasks the server reports (the setup review's S13: the mapping
   lived in the component, where no test reached it). */

let next = 1;
/** A task as the server reports it; one that ended done did its work unless told otherwise. */
const task = (kind, state, error = null, said = {}) => ({
  id: next++,
  kind,
  state,
  error,
  outcome: state === "done" ? "ok" : state === "dead" || state === "failed" ? "failed" : null,
  note: state === "dead" || state === "failed" ? error : null,
  problems: 0,
  ...said,
});
/** One task per kind the server queues, each in the state given, in the server's order: the
 *  answer the route gives, not one shaped after the screen, so a kind the screen leaves out is
 *  a task here that no row draws (the second review of the setup work). */
const tasksIn = (...states) => queuedKinds().map((kind, index) => task(kind, states[index] ?? "pending"));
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

test("any task the server returned that has not ended keeps the bar short of full", () => {
  // The setup review's S3: the books were queued and not drawn, so with the four drawn steps
  // done and the books still pending the bar read 100% under a spinning *Setting up*.
  const kinds = queuedKinds();
  for (const at of kinds.keys()) {
    for (const state of ["pending", "leased"]) {
      const tasks = kinds.map((kind) => task(kind, "done"));
      Object.assign(tasks[at], { state, outcome: null });
      const result = view(tasks);
      assert.equal(result.settled, false, `${kinds[at]} is ${state}`);
      assert.ok(result.percentage < 100, `the bar reads ${result.percentage}% while ${kinds[at]} is ${state}`);
    }
  }
});

test("a task the server returned that did not do its work is a row the screen shows", () => {
  // A failure with no row of its own read *one step incomplete* about a step the list never
  // showed, while every row it did show read *Done*.
  const kinds = queuedKinds();
  for (const at of kinds.keys()) {
    for (const ending of [{ state: "dead", outcome: "failed" }, { state: "done", outcome: "skipped" }]) {
      const tasks = kinds.map((kind) => task(kind, "done"));
      Object.assign(tasks[at], ending);
      const result = view(tasks);
      assert.deepEqual(
        result.incomplete.map((stage) => stage.kind),
        [kinds[at]],
        `${kinds[at]} ${ending.outcome} is not on a row of its own`,
      );
      assert.equal(result.succeeded, false);
    }
  }
});

test("before the start answers, every stage waits and nothing is settled", () => {
  const result = firstSyncView({ ids: null, tasks: [], answered: false, startError: null });
  assert.deepEqual(statuses(result), SYNC_STAGES.map(() => "waiting"));
  assert.equal(result.settled, false);
  assert.equal(result.ended, 0);
  assert.equal(result.percentage, 0);
});

test("each stage shows its own task: queued waits, leased runs, done is done", () => {
  const result = view(tasksIn("done", "leased", "pending"));
  assert.deepEqual(statuses(result).slice(0, 3), ["done", "running", "waiting"]);
  assert.equal(result.settled, false, "work is still running");
  assert.equal(result.ended, 1);
  assert.equal(result.percentage, Math.round((1 / SYNC_STAGES.length) * 100));
  assert.deepEqual(result.incomplete, []);
});

test("a step the worker put back says why under its stage; one not started yet says nothing", () => {
  // The setup review's S6: a deferred step was a grey *Waiting* with nothing under it, though the
  // server sent its reason with every poll.
  const tasks = tasksIn("done", "pending", "pending", "pending", "leased");
  tasks[1].error = "Telegram asked us to wait 480s before trying again.";
  tasks[2].error = "waiting for the scan of this account's chats to finish";
  tasks[4].error = "the connected account was in use; waiting for it";
  const result = view(tasks);
  assert.deepEqual(
    result.stages.map((stage) => [stage.status, stage.note]),
    [
      ["done", null],
      ["waiting", "Telegram asked us to wait 480s before trying again."],
      ["waiting", "Waiting for the scan of this account's chats to finish"],
      ["waiting", null],
      // A reason left from before it was claimed again is not what it is doing now.
      ["running", null],
    ],
  );
  assert.equal(result.ended, 1, "a waiting step with a reason has not ended");
  assert.deepEqual(result.incomplete, []);
});

test("a running pass says which buyer it is on, of how many, and for how long", () => {
  // The setup review's S5: *Getting buyer prices* said *Working…* and nothing else for minutes.
  const tasks = tasksIn("done", "done", "done", "leased", "pending");
  tasks[3].progress = { done: 1, total: 4, current: "TG-Lion" };
  tasks[3].running_s = 95;
  assert.equal(view(tasks).stages[3].note, "Asking TG-Lion · 2 of 4 · 1m 35s");

  const history = tasksIn("done", "done", "leased");
  history[2].progress = { done: 0, total: 3, current: "TG GET" };
  history[2].running_s = 12;
  assert.equal(view(history).stages[2].note, "Reading TG GET · 1 of 3 · 12 s");

  // A step that does not go buyer by buyer says how long it has run, and nothing more.
  const scan = tasksIn("done", "leased");
  scan[1].running_s = 40;
  assert.equal(view(scan).stages[1].note, "40 s");
});

test("how long a step has run reads as seconds, then minutes and seconds", () => {
  assert.equal(took(0), "0 s");
  assert.equal(took(59), "59 s");
  assert.equal(took(60), "1m 00s");
  assert.equal(took(135), "2m 15s");
  assert.equal(took(-1), "");
});

test("after two minutes a sync still running says it can be left to run", () => {
  const started = Date.parse("2026-11-25T12:00:00Z");
  const running = view(tasksIn("done", "leased"));
  assert.equal(isSlow(running, started, started + SLOW_AFTER_MS - 1000), false);
  assert.equal(isSlow(running, started, started + SLOW_AFTER_MS), true);
  assert.equal(isSlow(running, null, started + SLOW_AFTER_MS), false, "not yet started");
  const ended = view(tasksIn(...SYNC_STAGES.map(() => "done")));
  assert.equal(isSlow(ended, started, started + 10 * SLOW_AFTER_MS), false, "nothing left to wait for");
});

test("the answer's order does not matter: a stage is matched to its task by kind", () => {
  const tasks = tasksIn("done", "leased").reverse();
  assert.deepEqual(statuses(view(tasks)).slice(0, 2), ["done", "running"]);
});

test("a task that ended other than done is a failed stage, with its error", () => {
  const tasks = tasksIn("done", "dead", "failed", "done");
  tasks[1].error = "The scan stopped: Telegram asked us to wait";
  const result = view(tasks);
  assert.deepEqual(statuses(result).slice(0, 4), ["done", "failed", "failed", "done"]);
  assert.deepEqual(
    result.incomplete.map((stage) => [stage.kind, stage.note]),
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
  assert.equal(result.ended, SYNC_STAGES.length);
  assert.equal(result.percentage, 100);
  assert.equal(result.succeeded, true);
});

test("a sync that could not start is settled at once, and every stage says it failed", () => {
  const result = firstSyncView({ ids: [], tasks: [], answered: false, startError: "The vault is locked." });
  assert.equal(result.settled, true);
  assert.deepEqual(statuses(result), SYNC_STAGES.map(() => "failed"));
});

test("ids the server no longer knows leave nothing to wait for, and nothing done", () => {
  // Pruned, or another installation's: the poll answers with no tasks at all.
  const result = firstSyncView({ ids: [901, 902], tasks: [], answered: true, startError: null });
  assert.equal(result.settled, true);
  assert.equal(result.succeeded, false);
  assert.deepEqual(statuses(result), SYNC_STAGES.map(() => "skipped"));
});

/* What each stage did (the setup review's S2): a task that ended done is a stage that is done
   only when its report says it did the work. */

test("an ended task is drawn by what it did: done, done with problems, skipped or failed", () => {
  const tasks = tasksIn("done", "done", "done", "done", "done");
  tasks[1].note = "No buyer's bot is in this account's chats yet";
  Object.assign(tasks[2], { outcome: "skipped", note: "no buyer bot or price channel is reachable" });
  Object.assign(tasks[3], { outcome: "partial", note: "tgget: no reply to /list", problems: 3 });
  Object.assign(tasks[4], { outcome: "failed", note: "seller: Could not reach Telegram" });

  const result = view(tasks);

  assert.deepEqual(
    result.stages.map((stage) => [stage.status, stage.note, stage.problems]),
    [
      ["done", null, 0],
      ["done", "No buyer's bot is in this account's chats yet", 0],
      ["skipped", "no buyer bot or price channel is reachable", 0],
      ["partial", "tgget: no reply to /list", 3],
      ["failed", "seller: Could not reach Telegram", 0],
    ],
  );
  assert.equal(result.settled, true);
  assert.equal(result.succeeded, false, "a pass that read nothing is not a connected account's sync");
  assert.deepEqual(
    result.incomplete.map((stage) => stage.kind),
    ["seller_history_sync", "sync_prices_all", "sync_buyer_books"],
  );
  assert.equal(result.percentage, 100, "nothing is left to wait for");
});

test("succeeded only when every stage did its work", () => {
  assert.equal(view(tasksIn(...SYNC_STAGES.map(() => "done"))).succeeded, true);
  for (const outcome of ["partial", "skipped", "failed"]) {
    const tasks = tasksIn(...SYNC_STAGES.map(() => "done"));
    tasks[3].outcome = outcome;
    assert.equal(view(tasks).succeeded, false, `a ${outcome} price pass`);
  }
  const running = tasksIn(...SYNC_STAGES.map(() => "done"));
  running[4].state = "leased";
  running[4].outcome = null;
  assert.equal(view(running).succeeded, false, "the books are still being read");
  assert.equal(
    firstSyncView({ ids: [], tasks: [], answered: false, startError: "The vault is locked." }).succeeded,
    false,
  );
});

test("a stage the server returned no task for has not been done once the rest have ended", () => {
  // Every step comes back with a task, a scan already running included (S9); one the server no
  // longer has (finished tasks are pruned) leaves its stage with none. The screen must not read
  // the sync as a success, nor wait for ever on it.
  const tasks = tasksIn(...SYNC_STAGES.map(() => "done")).filter((t) => t.kind !== "seller_conversation_scan");
  const result = view(tasks);
  assert.equal(result.settled, true);
  assert.equal(result.stages[1].status, "skipped");
  assert.equal(result.succeeded, false);
  // While the others still run, it waits like any other stage.
  tasks[tasks.length - 1].state = "leased";
  assert.equal(view(tasks).stages[1].status, "waiting");
});

/* Running steps again (the setup review's S7): a sync that settled with steps that did not do
   their work stays on screen with *Try again*, which runs those steps and no others. */

/** Every stage settled, each with the outcome given (ok when not named). */
const settledWith = (outcomes) =>
  view(tasksIn(...SYNC_STAGES.map(() => "done")).map((t) => ({ ...t, outcome: outcomes[t.kind] ?? "ok" })));

test("nothing to run again when every step did its work", () => {
  assert.deepEqual(retryKinds(settledWith({}).stages), []);
});

test("a step that failed on its own is run again alone", () => {
  assert.deepEqual(retryKinds(settledWith({ seller_sync: "failed" }).stages), ["seller_sync"]);
  assert.deepEqual(retryKinds(settledWith({ seller_conversation_scan: "failed" }).stages), [
    "seller_conversation_scan",
  ]);
});

test("a step that reads along the scan's routes is run again with a fresh scan", () => {
  // The common first run: the account has never chatted with a buyer's bot. Once the person has
  // opened the bots in Telegram, only a new scan finds them; the history, prices and books read
  // along what it finds.
  assert.deepEqual(
    retryKinds(settledWith({ seller_history_sync: "skipped", sync_prices_all: "partial", sync_buyer_books: "skipped" }).stages),
    ["seller_conversation_scan", "seller_history_sync", "sync_prices_all", "sync_buyer_books"],
  );
  assert.deepEqual(retryKinds(settledWith({ sync_prices_all: "failed" }).stages), [
    "seller_conversation_scan",
    "sync_prices_all",
  ]);
});

test("after a retry, each stage follows its newest task, in the screen's order", () => {
  const before = tasksIn("done", "done", "done", "done", "done");
  before[2].outcome = "skipped";
  const again = [task("seller_conversation_scan", "pending"), task("seller_history_sync", "pending")];

  assert.deepEqual(afterRetry(before, again), [before[0].id, again[0].id, again[1].id, before[3].id, before[4].id]);
  // A step the answer does not name keeps the task it had.
  assert.deepEqual(afterRetry(before, [again[1]]), [before[0].id, before[1].id, again[1].id, before[3].id, before[4].id]);
});

/* The line a first sync leaves where its account is shown (the setup review's S4): closing its
   dialog lost the progress for good. The line opens it again while it runs, and for a day after it
   did not go through. */

const NOW = Date.parse("2026-11-25T12:00:00Z");
const answer = (tasks, requestedAt = "2026-11-25T11:58:00Z") => ({ tasks, requested_at: requestedAt });

test("no first sync, no line", () => {
  assert.equal(firstSyncLine(undefined, NOW), null);
  assert.equal(firstSyncLine(answer([], null), NOW), null);
});

test("a first sync still running says how far it has got", () => {
  const line = firstSyncLine(answer(tasksIn("done", "done", "leased")), NOW);
  assert.deepEqual(line, { running: true, text: `First sync · 2 of ${SYNC_STAGES.length} steps` });
});

test("one that went through leaves no line", () => {
  assert.equal(firstSyncLine(answer(tasksIn(...SYNC_STAGES.map(() => "done"))), NOW), null);
});

test("one that did not go through says so for a day, then the hourly passes have it", () => {
  const tasks = tasksIn(...SYNC_STAGES.map(() => "done"));
  tasks[2].outcome = "skipped";
  tasks[4].outcome = "skipped";
  assert.deepEqual(firstSyncLine(answer(tasks), NOW), { running: false, text: "First sync · 2 steps need a look" });
  const dayOld = new Date(NOW - SHOWN_AFTER_MS - 1000).toISOString();
  assert.equal(firstSyncLine(answer(tasks, dayOld), NOW), null);
});

test("the first sync reads the buyer history: Import is the accounts' import", () => {
  // Ready's button is "Import accounts"; a stage called "Importing 90 days of buyer history"
  // read as the import the person had not started yet (S12).
  assert.deepEqual(
    SYNC_STAGES.filter((stage) => /import/i.test(stage.label)).map((stage) => stage.label),
    [],
  );
  assert.equal(SYNC_STAGES.find((stage) => stage.kind === "seller_history_sync").label, "Reading 90 days of buyer history");
});

test("'open each bot and press Start' is said only when the scan found no buyer's bot", () => {
  const stages = (scan, history) => [
    { kind: "seller_conversation_scan", ...scan },
    { kind: "seller_history_sync", ...history },
  ];
  const skipped = { status: "skipped", note: "no buyer bot or price channel is reachable" };
  assert.equal(noBuyerYet(stages({ status: "done", note: "No buyer's bot is in this account's chats yet" }, skipped)), true);
  // The scan failed, or the account was signed out: the bots are not what is missing.
  assert.equal(noBuyerYet(stages({ status: "failed", note: "Telegram asked for a wait" }, skipped)), false);
  assert.equal(noBuyerYet(stages({ status: "done", note: null }, skipped)), false);
  assert.equal(noBuyerYet(stages({ status: "done", note: null }, { status: "done", note: null })), false);
});

test("a step does not say it waits for the scan once the scan has ended", () => {
  const waits = "waiting for the scan of this account's chats to finish";
  const row = (id, kind, state, error = null) => ({ id, kind, state, error, outcome: state === "done" ? "ok" : null, note: null, problems: 0 });
  const note = (scan) =>
    firstSyncView({
      ids: [1, 2],
      tasks: [row(1, "seller_conversation_scan", scan), row(2, "sync_prices_all", "pending", waits)],
      answered: true,
      startError: null,
    }).stages.find((stage) => stage.kind === "sync_prices_all").note;
  assert.match(note("leased"), /^Waiting for the scan/);
  assert.equal(note("done"), null, "it waits for its turn now, not for the scan");
});
