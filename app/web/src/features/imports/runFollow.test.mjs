import assert from "node:assert/strict";
import { test } from "node:test";

import { runToFollow, scanPollMs, scanSettles, workPollMs } from "./runFollow.ts";

/* Found on the owner's installed app, 2026-11-29 (0.2.3): *This page could not be drawn* on
   Imports, React's "Maximum update depth exceeded", thrown from the title of *Take delivery*.

   The wizard was following an import that was still copying. `GET /imports/{id}/scan` answered
   `done: true` for it, because the dials are queued when the copy ends and nothing was queued
   yet. The panel read that as the end of the run and handed the folder step back; the list of
   active imports still named the run, so the panel followed it again; the scan, cached, still
   said done; and so on, each turn changing the panel's stage and the tooltip on its title, until
   React stopped it. The same turns are taken here by hand. */

const live = { import_id: 1, task_id: 7, task_state: "leased", source_path: "E:\\active-2", status: "running" };
const queued = { import_id: null, task_id: 9, task_state: "pending", source_path: "E:\\next", status: "queued" };
const nothing = { taskId: null, importId: null, finished: null };

test("a page that follows nothing follows the import that is running", () => {
  assert.equal(runToFollow([live], nothing), live);
  assert.equal(runToFollow([queued], nothing), queued, "one still waiting its turn has no run row yet");
});

test("a page already following a run follows no other", () => {
  assert.equal(runToFollow([live], { ...nothing, taskId: 7 }), null);
  assert.equal(runToFollow([live], { ...nothing, importId: 1 }), null);
});

test("a run with no task left is not one to follow", () => {
  assert.equal(runToFollow([{ ...live, task_id: null, task_state: null }], nothing), null);
  assert.equal(runToFollow(undefined, nothing), null);
  assert.equal(runToFollow([], nothing), null);
});

test("the run this panel has just handed back is not followed again", () => {
  assert.equal(runToFollow([live], { ...nothing, finished: 1 }), null);
  assert.equal(runToFollow([live, queued], { ...nothing, finished: 1 }), queued, "another import is");
});

test("a scan settles a run only once its copy has ended", () => {
  assert.equal(scanSettles({ importId: 1, taskId: null, scanDone: true }), true);
  assert.equal(scanSettles({ importId: 1, taskId: 7, scanDone: true }), false, "the copy is still running");
  assert.equal(scanSettles({ importId: 1, taskId: null, scanDone: false }), false);
  assert.equal(scanSettles({ importId: null, taskId: null, scanDone: true }), false);
});

/** The hook's two effects, turn about, against a server that does not change its answers:
 *  follow what is active, and hand the panel back when the scan settles. Returns how many
 *  times the panel's state changed before it stopped changing. */
function turns(active, scanDone, limit = 60) {
  let state = { ...nothing };
  for (let count = 0; count < limit; count += 1) {
    const follow = runToFollow(active, state);
    if (follow) {
      state = { ...state, taskId: follow.task_id, importId: follow.import_id };
      continue;
    }
    if (scanSettles({ ...state, scanDone })) {
      state = { taskId: null, importId: null, finished: state.importId };
      continue;
    }
    return { count, state };
  }
  return { count: limit, state };
}

test("a page opened during the copy follows the import and stays there", () => {
  // The scan's cached answer for a run still copying said done: the loop's fuel.
  const { count, state } = turns([live], true);

  assert.equal(count, 1, "followed once, and not handed back and followed again");
  assert.deepEqual(state, { taskId: 7, importId: 1, finished: null });
});

test("a run handed back while the list still names it is not picked up again", () => {
  // The task has ended and the scan has settled, and the list of active imports is a poll old.
  let state = { taskId: null, importId: 1, finished: null };
  assert.equal(scanSettles({ ...state, scanDone: true }), true);
  state = { taskId: null, importId: null, finished: 1 };

  assert.equal(runToFollow([live], state), null);
});

/* With a dozen folders queued (D264) the copy goes on for an hour, and the panel followed
   whatever was running: *Start over* handed the folder step back and the next poll took it
   away again, so nothing could be added to the queue until the queue was empty. */

test("a panel the operator has taken back follows nothing until asked to", () => {
  assert.equal(runToFollow([live, queued], { ...nothing, letGo: true }), null);
  assert.equal(runToFollow([live], { ...nothing, letGo: false }), live);
});

/* The scan's answer is read from every account of the import. Every second and a half is
   right for forty accounts, whose dials end while the operator watches; for forty thousand it
   was a question that takes the server a moment, asked for hours. */

test("a large import's health scan is asked about less often", () => {
  assert.equal(scanPollMs(0), 1500);
  assert.equal(scanPollMs(40), 1500);
  assert.equal(scanPollMs(300), 1500);
  assert.equal(scanPollMs(301), 4000);
  assert.equal(scanPollMs(3000), 4000);
  assert.equal(scanPollMs(3001), 10000);
  assert.equal(scanPollMs(40000), 10000);
});

/* While anything is pending the page re-reads the history, the held-aside files and the health
   of the app every three seconds, to keep counts that are moving true. A health scan of forty
   thousand accounts is pending for hours, and three requests every three seconds for hours is
   the page keeping the server from the work it is waiting on. */

test("with a great deal waiting, the page looks less often", () => {
  assert.equal(workPollMs(0), 3000);
  assert.equal(workPollMs(40), 3000);
  assert.equal(workPollMs(3000), 3000);
  assert.equal(workPollMs(3001), 10000);
  assert.equal(workPollMs(40008), 10000);
});
