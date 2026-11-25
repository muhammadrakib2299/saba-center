/**
 * What the first sync's screen draws, from the tasks the server reports (`FirstSyncProgress`).
 *
 * Every line on that screen is a real task in the worker's queue, polled by the ids
 * `POST /sellers/{phone}/first-sync` returned. Nothing advances on a timer: a stage that says
 * "done" has a task row that says done, and a stage that fails says so. The mapping from tasks
 * to stages, the bar and *settled* lived inside the component, where no test could reach it
 * (the setup review's S13). Pure here, so the node tests hold it; the component only draws what
 * comes out.
 */

import type { TaskState } from "../../api/client";

/** The tasks a first sync is made of, in the order they are shown: every kind the server queues
 *  (`FIRST_SYNC_KINDS`), which the node tests hold. The scan also links the buyers and price
 *  channels the account already has to what the app knows; the history step then reads the last
 *  90 days of what those buyers said. The books pass came last and unseen: the screen settled
 *  only once it ended, so "Setting up" spun under a full bar while it asked each buyer (the setup
 *  review's S3). */
export const SYNC_STAGES = [
  { kind: "seller_sync", label: "Checking the account" },
  { kind: "seller_conversation_scan", label: "Reading bots and channels, linking known buyers" },
  { kind: "seller_history_sync", label: "Importing 90 days of buyer history" },
  { kind: "sync_prices_all", label: "Getting buyer prices" },
  { kind: "sync_buyer_books", label: "Reading your balance with each buyer" },
] as const;

export type StageStatus = "waiting" | "running" | "done" | "failed";

/** A task in one of these states will not change again. */
export const TERMINAL = new Set(["done", "dead", "failed"]);

/** Whether a poll's answer has nothing left to wait for: some tasks, every one of them ended. */
export function allEnded(tasks: TaskState[]): boolean {
  return tasks.length > 0 && tasks.every((task) => TERMINAL.has(task.state));
}

export type FirstSyncView = {
  stages: { kind: string; label: string; status: StageStatus }[];
  /** Nothing left to wait for: the screen may say so and move on. */
  settled: boolean;
  /** The tasks that ended other than done, for the closing toast. */
  failures: TaskState[];
  /** Stages done, and the bar's share of them. */
  complete: number;
  percentage: number;
};

export function firstSyncView({
  ids,
  tasks,
  answered,
  startError,
}: {
  /** The ids the start returned: ``null`` while it is being asked, empty when it failed. */
  ids: number[] | null;
  /** The last poll's tasks; empty before the first answer. */
  tasks: TaskState[];
  /** Whether any poll has answered yet. */
  answered: boolean;
  /** Why the sync could not be started, when it could not. */
  startError: string | null;
}): FirstSyncView {
  const byKind = new Map(tasks.map((task) => [task.kind, task]));
  const statusOf = (kind: string): StageStatus => {
    if (startError) return "failed";
    const task = byKind.get(kind);
    if (!task) return "waiting";
    if (task.state === "done") return "done";
    if (TERMINAL.has(task.state)) return "failed";
    return task.state === "leased" ? "running" : "waiting";
  };
  const stages = SYNC_STAGES.map((stage) => ({ kind: stage.kind, label: stage.label, status: statusOf(stage.kind) }));
  const complete = stages.filter((stage) => stage.status === "done").length;
  return {
    stages,
    // Settled when the start failed, when the server knows none of the ids (pruned, or another
    // installation's), or when every task it returned has ended.
    settled: (ids !== null && ids.length === 0) || (answered && tasks.length === 0) || allEnded(tasks),
    failures: tasks.filter((task) => task.state !== "done" && TERMINAL.has(task.state)),
    complete,
    percentage: Math.round((complete / SYNC_STAGES.length) * 100),
  };
}
