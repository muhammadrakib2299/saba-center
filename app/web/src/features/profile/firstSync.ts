/**
 * What the first sync's screen draws, from the tasks the server reports (`FirstSyncProgress`).
 *
 * Every line on that screen is a real task in the worker's queue, polled by the ids
 * `POST /sellers/{phone}/first-sync` returned. Nothing advances on a timer: a stage that says
 * "done" has a task whose own report says it did its work (S2), and a stage that did not says
 * so. The mapping from tasks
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
  // Read, not imported: *Import* is the accounts' import, Ready's button (S12).
  { kind: "seller_history_sync", label: "Reading 90 days of buyer history" },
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
   *  it found that the stages after it depend on. While it waits, why the worker put it back;
   *  while it runs, which buyer it is on and for how long. */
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

/** The worker writes its reasons as the middle of a sentence; under a stage they stand alone. */
const capitalised = (text: string): string => text[0].toUpperCase() + text.slice(1);

/** What a pass that goes buyer by buyer is doing to the one it is on. */
const DOING: Record<string, string> = {
  seller_history_sync: "Reading",
  sync_prices_all: "Asking",
  sync_buyer_books: "Asking",
};

/** `48 s` · `1m 52s`: how long a step has been running. */
export function took(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  const whole = Math.round(seconds);
  if (whole < 60) return `${whole} s`;
  return `${Math.floor(whole / 60)}m ${String(whole % 60).padStart(2, "0")}s`;
}

/** Under a running stage: which buyer it is on, of how many, and for how long it has run —
 *  `Asking TG-Lion · 2 of 4 · 1m 35s`. *Getting buyer prices* said *Working…* and nothing else
 *  for minutes, so a slow bot and a stuck screen looked the same (the setup review's S5). */
function runningWords(task: TaskState): string | null {
  const parts: string[] = [];
  const progress = task.progress;
  if (progress && progress.total > 0) {
    const on = DOING[task.kind] ? `${DOING[task.kind]} ${progress.current}` : progress.current;
    parts.push(`${on} · ${Math.min(progress.done + 1, progress.total)} of ${progress.total}`);
  }
  if (task.running_s !== null && task.running_s !== undefined) parts.push(took(task.running_s));
  return parts.length > 0 ? parts.join(" · ") : null;
}

/** How long a sync runs before its screen says that it can go on in the background. */
export const SLOW_AFTER_MS = 2 * 60 * 1000;

/** Whether a sync has been running long enough to say it can be left: *Continue in the
 *  background* is there from the start, and after two minutes the screen says what it does. */
export function isSlow(view: FirstSyncView, since: number | null, now: number): boolean {
  return !view.settled && since !== null && now - since >= SLOW_AFTER_MS;
}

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
  const scanEnded = TERMINAL.has(byKind.get("seller_conversation_scan")?.state ?? "");
  const noteOf = (task: TaskState | undefined, status: StageStatus): string | null => {
    if (!task) return null;
    if (status === "running") return runningWords(task);
    // A task the worker put back says why on its row, and it was drawn as a grey *Waiting* with
    // nothing under it: Telegram asked for a wait, the account was in use, or it waits for the
    // scan it reads along (the setup review's S6). One not yet started has nothing to say.
    // Nor one that was put back for the scan, once the scan has ended: the row keeps its words
    // until its turn comes, and they stood under a scan that read *Done* for minutes.
    if (status === "waiting") {
      const why = task.error?.trim();
      if (!why || (scanEnded && why.startsWith("waiting for the scan"))) return null;
      return capitalised(why);
    }
    return status === "failed" ? (task.note ?? task.error) : task.note;
  };
  const stages = SYNC_STAGES.map((stage): Stage => {
    const task = byKind.get(stage.kind);
    const status = statusOf(task);
    return {
      kind: stage.kind,
      label: stage.label,
      status,
      note: noteOf(task, status),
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

/**
 * Whether what is missing is a chat with a buyer's bot, which only the person can start.
 *
 * The history step is also *skipped* when the scan failed, and when the account was found signed
 * out: *open each bot and press Start* helps with neither. The scan says it in its own note, the
 * only one it has when it did its work.
 */
export function noBuyerYet(stages: Pick<Stage, "kind" | "status" | "note">[]): boolean {
  const of = (kind: string) => stages.find((stage) => stage.kind === kind);
  const scan = of("seller_conversation_scan");
  return of("seller_history_sync")?.status === "skipped" && scan?.status === "done" && !!scan.note;
}

/**
 * The steps *Try again* runs: every one that did not do its work, and the scan with any step
 * after it that is run again.
 *
 * A sync that settled with problems used to move on after 650 ms to a green *Signed in; prices
 * are read through this account from now on*, and its toast pointed at the card's *Sync now*,
 * which runs the account check alone (the setup review's S7). The history, prices and books read
 * along the routes the scan finds: on the common first run the account has never chatted with a
 * buyer's bot, and once the person has opened the bots in Telegram only a fresh scan finds them.
 */
export function retryKinds(stages: Stage[]): string[] {
  const again = new Set(
    stages.filter((stage) => stage.status === "partial" || stage.status === "skipped" || stage.status === "failed").map((stage) => stage.kind),
  );
  const order = SYNC_STAGES.map((stage) => stage.kind as string);
  const scanAt = order.indexOf("seller_conversation_scan");
  if (order.some((kind, at) => at > scanAt && again.has(kind))) again.add("seller_conversation_scan");
  return order.filter((kind) => again.has(kind));
}

/** The ids to follow once *Try again* has answered: the task the server gave each step run again
 *  (a scan already running for the account is the one it gives, S9), and the one before for the
 *  rest, in the screen's order. A step the answer does not name keeps the task it had. */
export function afterRetry(before: TaskState[], again: TaskState[]): number[] {
  const newest = new Map(before.map((task) => [task.kind, task.id]));
  for (const task of again) newest.set(task.kind, task.id);
  return SYNC_STAGES.flatMap((stage) => {
    const id = newest.get(stage.kind);
    return id === undefined ? [] : [id];
  });
}

/** How long a first sync that did not go through keeps its line, after it was last asked for.
 *  The scheduler runs every one of its steps within the hour; a day on, the line is history. */
export const SHOWN_AFTER_MS = 24 * 60 * 60 * 1000;

/**
 * The line a first sync leaves where its account is shown — the journey's next steps, the
 * account's card and its page — or `null` when there is nothing to open again.
 *
 * Closing the dialog never stopped the sync, but its ids lived only there, so the ✕, a click on
 * the dimmed page or Escape lost the progress for good: no toast, no way back to it, and the
 * number refused if connected again (the setup review's S4). The line shows while the sync runs,
 * and for a day after if it did not go through; *View* opens the same screen again.
 */
export function firstSyncLine(
  answer: { tasks: TaskState[]; requested_at: string | null } | undefined,
  now: number,
): { running: boolean; text: string } | null {
  if (!answer || answer.tasks.length === 0) return null;
  const view = firstSyncView({
    ids: answer.tasks.map((task) => task.id),
    tasks: answer.tasks,
    answered: true,
    startError: null,
  });
  if (!view.settled) return { running: true, text: `First sync · ${view.ended} of ${view.stages.length} steps` };
  if (view.succeeded) return null;
  const asked = answer.requested_at ? Date.parse(answer.requested_at) : Number.NaN;
  if (!(now - asked < SHOWN_AFTER_MS)) return null;
  const count = view.incomplete.length;
  return { running: false, text: `First sync · ${count} ${count === 1 ? "step needs" : "steps need"} a look` };
}
