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

/** Where a stage got to. *done* is a task that ended done **and did its work** (outcome `ok`):
 *  a task can end done having declined, or having met a problem with every buyer it asked, and
 *  the screen drew those as *Done* too (the setup review's S2). */
export type StageStatus = "waiting" | "running" | "done" | "partial" | "skipped" | "failed";

/** A task in one of these states will not change again. */
export const TERMINAL = new Set(["done", "dead", "failed"]);

/** Whether a poll's answer has nothing left to wait for: some tasks, every one of them ended. */
export function allEnded(tasks: TaskState[]): boolean {
  return tasks.length > 0 && tasks.every((task) => TERMINAL.has(task.state));
}

export type Stage = {
  kind: string;
  label: string;
  status: StageStatus;
  /** What the task said once it ended: why it was skipped or failed, its first problem, or what
   *  it found that the stages after it depend on. */
  note: string | null;
  /** How many problems a partial pass met. */
  problems: number;
};

export type FirstSyncView = {
  stages: Stage[];
  /** Nothing left to wait for. */
  settled: boolean;
  /** Settled, and every stage did its work: the only answer that is *Account connected*. */
  succeeded: boolean;
  /** The stages that ended without doing all their work, in order. */
  incomplete: Stage[];
  /** Stages that have ended, and the bar's share of them. */
  ended: number;
  percentage: number;
};

const BY_OUTCOME: Record<string, StageStatus> = { ok: "done", partial: "partial", skipped: "skipped", failed: "failed" };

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
  // Settled when the start failed, when the server knows none of the ids (pruned, or another
  // installation's), or when every task it returned has ended.
  const settled = (ids !== null && ids.length === 0) || (answered && tasks.length === 0) || allEnded(tasks);
  const byKind = new Map(tasks.map((task) => [task.kind, task]));
  const statusOf = (task: TaskState | undefined): StageStatus => {
    if (startError) return "failed";
    // A stage the answer has no task for, once the rest have ended, did not run in this sync.
    if (!task) return settled ? "skipped" : "waiting";
    if (task.state === "done") return BY_OUTCOME[task.outcome ?? "ok"] ?? "done";
    if (TERMINAL.has(task.state)) return "failed";
    return task.state === "leased" ? "running" : "waiting";
  };
  const stages = SYNC_STAGES.map((stage): Stage => {
    const task = byKind.get(stage.kind);
    const status = statusOf(task);
    const ended = status !== "waiting" && status !== "running";
    return {
      kind: stage.kind,
      label: stage.label,
      status,
      note: !task || !ended ? null : status === "failed" ? (task.note ?? task.error) : task.note,
      problems: status === "partial" ? task?.problems ?? 0 : 0,
    };
  });
  const ended = stages.filter((stage) => stage.status !== "waiting" && stage.status !== "running").length;
  return {
    stages,
    settled,
    succeeded: settled && !startError && stages.every((stage) => stage.status === "done"),
    incomplete: stages.filter((stage) => ["partial", "skipped", "failed"].includes(stage.status)),
    ended,
    percentage: Math.round((ended / SYNC_STAGES.length) * 100),
  };
}
