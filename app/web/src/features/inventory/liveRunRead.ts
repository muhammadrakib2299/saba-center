/**
 * How the run console keeps reading its run, and what it says about the reading itself.
 *
 * Pure, so `liveRunRead.test.mjs` can pin it under Node.
 *
 * **The reading can fail, and the console used to not know** (the audit's F9, 2026-11-18). It
 * read `GET /sell/runs/{id}/live` every 1.5 s while it had no answer and never looked at the
 * query's error. So `/inventory?run=412` for a run this installation does not have — a link
 * from another copy of the app, a run since cleared — asked every 1.5 s for ever, saying
 * *Reading the run…* and then *The run has not reached an account yet*; and a server that
 * stopped answering left the last figures on screen, the buyer still typing, with nothing to
 * say how old they were.
 */

import type { LiveRun } from "../../api/client";

/** Run states where the workflow is still going.
 *
 *  Lives here, beside the rule that reads it, and is re-exported by `RunConsole` for the board
 *  and Inventory, which import it from there. */
export const LIVE_RUN_STATES = new Set(["queued", "running", "stopping", "paused"]);

/** A failed read, as the client throws it: an `ApiError` carries the server's problem. */
export type ReadError = { problem?: { status?: number; code?: string } } | null | undefined;

/** The server has no such run — not a read that failed, an answer. */
export function runIsNotHere(error: unknown): boolean {
  const problem = (error as ReadError)?.problem;
  return problem?.status === 404 || problem?.code === "resource.not_found";
}

/** How soon to read the run again, or `false` to stop.
 *
 *  A run this installation does not have is not asked for again: the answer will not change.
 *  Any other failure — the server restarting, the network gone — is asked again at the same
 *  pace, because it will. */
export function liveRunRefetchMs(
  data: Pick<LiveRun, "state" | "ended_at"> | undefined,
  error: unknown,
): number | false {
  if (runIsNotHere(error)) return false;
  if (!data) return 1500;
  // An emergency stop marks the row `stopped` at once; the account in the door still
  // finishes, and its sale, sign-out and the run's `ended_at` land minutes later.
  return LIVE_RUN_STATES.has(data.state) || (data.state === "stopped" && !data.ended_at) ? 1500 : false;
}

export type ConsoleRead = {
  runId: number;
  /** A run has been read at least once. */
  hasRun: boolean;
  /** The first read is still in flight. */
  loading: boolean;
  /** The last read's failure, while the last read failed. */
  error: unknown;
  /** When what is on screen was read, as a clock label. */
  lastReadAt: string | null;
};

/** What the console says about the reading: the header while there is no run to describe,
 *  the account list's empty line, and a note for the header when what is shown is old. */
export function consoleReadWords(read: ConsoleRead): { headline: string | null; empty: string; stale: string | null } {
  if (runIsNotHere(read.error)) {
    const words = `No run #${read.runId} here`;
    return { headline: words, empty: words, stale: null };
  }
  const failing = !!read.error;
  if (!read.hasRun) {
    const words = read.loading ? "Reading the run…" : failing ? "The run could not be read — trying again" : "Reading the run…";
    return { headline: words, empty: words, stale: null };
  }
  return {
    headline: null,
    empty: "The run has not reached an account yet",
    // What is on screen is the last answer there was; say when that was, while it is old.
    stale: failing && read.lastReadAt ? `last read at ${read.lastReadAt}` : null,
  };
}
