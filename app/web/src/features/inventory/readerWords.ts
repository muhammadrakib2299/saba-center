/**
 * What the login-code reader says while it waits for its task.
 *
 * Pure, so `readerWords.test.mjs` can pin it under Node.
 *
 * **Listening is a fact about the task, not about the click** (the audit's F12, 2026-11-18).
 * The hand-sale drawer and the account drawer said *Listening for the code… Ns* from the moment
 * the button was pressed, counting all the while — and the read task may not have started at
 * all: another task holds the account (a verification, a run dialling it), so the worker has
 * not claimed it; or it was put back with a reason (Telegram asked for a wait, the vault is
 * locked). A buyer is waiting on the other side of this line, so it says which of those it is.
 */

import type { Task } from "../../api/client";

export type ReaderWords = {
  text: string;
  /** Whether the seconds-listening clock belongs beside the words. It counts from when the
   *  reader was first seen running, on this browser's own clock — never from the click. */
  clock: boolean;
  tone: "info" | "warn";
};

export function readerWords(task: Pick<Task, "state" | "started_at" | "last_error"> | null | undefined): ReaderWords {
  // Asked, and not yet answered about.
  if (!task) return { text: "Starting the reader…", clock: false, tone: "info" };
  if (task.state === "pending") {
    // Put back by the worker: its own sentence says why, and that it will try again by itself.
    const why = task.last_error?.trim();
    if (why) return { text: why[0].toUpperCase() + why.slice(1), clock: false, tone: "warn" };
    // Not claimed yet (`started_at` is written when it is): something else has the account.
    return { text: "Waiting for its turn — the reader has not started yet", clock: false, tone: "info" };
  }
  return { text: "Listening for the code…", clock: true, tone: "info" };
}
