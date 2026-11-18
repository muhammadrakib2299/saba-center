/**
 * The Sell dialog between the click and the console: what it follows, and when it re-asks.
 *
 * Pure, so `sellQueue.test.mjs` can pin it under Node.
 *
 * **No clock is compared with another here** (the audit's F7, 2026-11-18). `POST /sell/runs`
 * answers with a task, and the worker makes the run row when it claims it — so the dialog used
 * to find "its" run on the run list: the newest for this buyer whose `started_at` was no earlier
 * than five seconds before the click. That is the server's clock against the browser's, which on
 * a hosted copy are two machines; and a hand sale to the same buyer in that window matched as
 * well. The run now names itself on its task the moment it exists
 * (`selling._name_the_run_on_its_task`), and the dialog follows the task alone. The same mistake
 * timed the confirmation's refresh: the server's expiry less the browser's `Date.now()`, which a
 * browser a few minutes ahead read as already lapsed — and re-asked the preview every second.
 */

import type { RunPreview, Task } from "../../api/client";

/** What the dialog does with the task `POST /sell/runs` answered with. */
export type Follow = { kind: "wait" } | { kind: "open"; runId: number } | { kind: "failed"; reason: string };

/** The run the task names, if it names one. */
export function runIdOf(task: Pick<Task, "result"> | null | undefined): number | null {
  const id = task?.result?.run_id;
  return typeof id === "number" && Number.isInteger(id) && id > 0 ? id : null;
}

/** Follow the task, and only the task.
 *
 *  A task that names a run opens that run's console **whatever state the task is in**: a run
 *  that began and then died (a lost lease, a crash) has a console that says why, and that is the
 *  answer — not a toast saying the run could not be launched. A task that failed before any run
 *  existed (no connected account, the accounts changed since the confirmation) says why. */
export function followTask(task: Pick<Task, "state" | "result" | "last_error"> | null | undefined): Follow {
  if (!task) return { kind: "wait" };
  const runId = runIdOf(task);
  if (runId !== null) return { kind: "open", runId };
  if (task.state === "dead" || task.state === "failed")
    return { kind: "failed", reason: task.last_error ?? "The worker could not start the run." };
  return { kind: "wait" };
}

/** How long after a preview arrives the dialog asks for another: four minutes, a minute inside
 *  the five a confirmation lives (`settlement.CONFIRM_TTL`; the tie is pinned by
 *  `tests/test_a_running_run_names_itself_on_its_task.py`). */
export const TOKEN_REFRESH_MS = 4 * 60_000;

/** When to preview again, so the confirmation the preview mints never lapses under an open
 *  dialog. Measured from when the answer arrived — a query's interval runs on this browser's
 *  own clock from its last fetch — and never as the server's expiry against `Date.now()`. A
 *  preview that minted nothing is not re-asked on a timer: nothing it holds can lapse. */
export function previewRefreshMs(
  preview: Pick<RunPreview, "confirm_token"> | null | undefined,
): number | false {
  return preview?.confirm_token ? TOKEN_REFRESH_MS : false;
}

/** How long a queued run reads *Starting…* before the dialog says what it is waiting for. */
export const STARTING_FOR_MS = 25_000;

export type QueuedWords = { text: string; tone: "info" | "warn"; cancellable: boolean };

const STARTING = "Starting… the console opens when the worker picks it up";

/** What the dialog — and Inventory's strip, once the dialog is put away — says about a run it
 *  has queued and not yet seen start; and whether it can still be cancelled.
 *
 *  Read from the task, never assumed (the audit's F6, 2026-11-18). At 25 seconds the dialog
 *  used to close with *"The run continues in the background — its progress is on the Live runs
 *  board"*, whatever the task was doing: when every connected account is mid-run the balancer
 *  holds a run back until one is free, so there was no run, the board showed nothing, and
 *  nothing could take it back. Now:
 *
 *  - **waiting, with the worker's own reason** — a run put back because its selling account was
 *    in use, the vault was locked, Telegram asked for a wait — says that reason, at once;
 *  - **waiting, past 25 seconds** — says it is waiting for a free connected account;
 *  - **taken by the worker** — is starting, and is no longer cancelled from here: it may be
 *    talking to the buyer, and is stopped from its console (`POST /tasks/{id}/cancel` refuses);
 *  - **anything before the first answer** — is starting.
 *
 *  Cancellable exactly while the server would cancel it: `pending`. */
export function queuedRunWords(
  task: Pick<Task, "state" | "last_error"> | null | undefined,
  waitedMs: number,
): QueuedWords {
  if (task?.state !== "pending") return { text: STARTING, tone: "info", cancellable: false };
  const why = task.last_error?.trim();
  if (why) return { text: why[0].toUpperCase() + why.slice(1), tone: "warn", cancellable: true };
  if (waitedMs < STARTING_FOR_MS) return { text: STARTING, tone: "info", cancellable: true };
  return {
    text: "Waiting for a free connected account — the run starts as soon as one is free",
    tone: "warn",
    cancellable: true,
  };
}
