/**
 * Whether a run is still moving, and what its minimised pill draws (`bugs.md`, 2026-11-18, F13).
 *
 * An emergency stop marks the run `stopped` at once, and the account in the door still finishes:
 * its sale, its sign-out and the run's own `ended_at` land minutes later. The console already
 * kept watching such a run. The board did not: it dropped to a 20-second poll the moment no
 * card was in a live state, and the pill Inventory keeps for a minimised run did the same, so
 * the last minutes of a stop — the ones the operator is watching for — arrived late or not at all.
 * And the pill drew the same green tick for every run that was no longer live, a failed one too.
 */

/** Run states where the workflow is still going — `LIVE_RUN_STATES`, repeated here so this file
 *  stands alone for its test. */
const LIVE = new Set(["queued", "running", "stopping", "paused"]);

export type RunLife = { state: string; ended_at: string | null };

/** Live, or stopped and not yet ended: the account in the door is still going through. */
export function stillMoving(run: RunLife): boolean {
  return LIVE.has(run.state) || (run.state === "stopped" && !run.ended_at);
}

/** How often a screen of runs asks again: fast while any of them is still moving. */
export function runsPollMs(runs: readonly RunLife[], fast: number): number {
  return runs.some(stillMoving) ? fast : 20_000;
}

/** The pill's mark, in the tone of how the run ended. */
export function pillMark(run: RunLife | undefined): "moving" | "finished" | "failed" | "stopped" | "unknown" {
  if (!run) return "unknown";
  if (stillMoving(run)) return "moving";
  if (run.state === "failed") return "failed";
  if (run.state === "stopped") return "stopped";
  return "finished";
}
