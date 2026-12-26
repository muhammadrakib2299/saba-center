/**
 * Several folders at once (**D264**): what was typed, the queue they wait in, and the words
 * for how far each has got.
 *
 * A delivery day is ten or twelve folders, and the page took one: type a path, pre-scan it,
 * import it, wait for the copy, then the next. The folder box takes them all now, one a line;
 * each is still its own import with its own report. Everything the page decides about them is
 * here as plain functions, so it can be held to on Node without a DOM (`manyFolders.test.mjs`).
 */

import type { ActiveImport, ImportBatch, ImportPreview, Prescan } from "../../api/client";
import { needsALook } from "./scanWords.ts";

const thousands = (n: number) => n.toLocaleString("en-US");

/**
 * The folders in the box: one a line, in the order typed, each once.
 *
 * Explorer's *Copy as path* wraps a path in double quotes, so those come off. A folder named
 * twice is taken once, compared as typed apart from a closing slash: whether two spellings
 * are one folder is the file system's to say, and the server answers a folder that is already
 * queued by naming its import instead of queueing a second.
 */
export function foldersTyped(text: string): string[] {
  const seen = new Set<string>();
  const folders: string[] = [];
  for (const line of text.split(/\r?\n/)) {
    const path = line.trim().replace(/^"(.*)"$/, "$1").trim();
    if (!path) continue;
    // `D:\in\a\` is `D:\in\a`; `D:\` and `/` are themselves.
    const bare = path.replace(/[\\/]+$/, "");
    const key = bare === "" || /^[A-Za-z]:$/.test(bare) ? path : bare;
    if (seen.has(key)) continue;
    seen.add(key);
    folders.push(path);
  }
  return folders;
}

/** The most folders one request takes (`ImportBatchRequest.source_paths`), which is also the
 *  most the server reads at once (`prescans.AT_MOST`). A test on the server holds the three
 *  numbers together. */
export const FOLDERS_AT_MOST = 50;

/**
 * Why the folders in the box cannot be asked about, or `null` when they can.
 *
 * Sixty lines were pre-scanned, every one of them, and only then refused by the import that
 * takes fifty (review, 2026-12-23). Said under the box before anything is read.
 */
export function tooManyFoldersSaid(count: number): string | null {
  if (count <= FOLDERS_AT_MOST) return null;
  const over = count - FOLDERS_AT_MOST;
  return `${FOLDERS_AT_MOST} folders at most at a time — ${thousands(count)} are typed. Take ${thousands(over)} out, and give ${over === 1 ? "it" : "them"} once these are queued.`;
}

/**
 * The pre-scans to give up when the panel lets them go: those the server is still reading.
 *
 * *Stop* and *Start over* did this; *Watch* on a queue row took the panel without it, so the
 * server read twelve folders to the end for nobody, and the next folder asked about waited
 * behind them with nothing to say why (review, 2026-12-23).
 */
export function prescansToGiveUp(
  asked: readonly { id: string | null }[],
  stageOf: (id: string) => string | undefined,
): string[] {
  const ids: string[] = [];
  for (const one of asked) {
    if (one.id === null) continue;
    const stage = stageOf(one.id);
    if (stage === "done" || stage === "failed") continue;
    ids.push(one.id);
  }
  return ids;
}

/**
 * Ask for a pre-scan of each folder, in the order typed. `null` when *Stop* was pressed meanwhile:
 * what had been asked for is given up, the request still on its way with it, and no more is asked.
 * *Stop* gave up only what was on screen, and nothing is on screen until the last folder has been
 * asked about: pressed before that it did nothing, and the pre-scans then appeared (`todo.md` §50).
 */
export async function startEach<T extends { id: string }>(
  inputs: readonly string[],
  by: {
    start: (input: string) => Promise<T>;
    giveUp: (id: string) => Promise<unknown>;
    wanted: () => boolean;
    onError: (error: unknown) => string;
  },
): Promise<{ input: string; id: string | null; error: string | null; raw?: unknown }[] | null> {
  const started: { input: string; id: string | null; error: string | null; raw?: unknown }[] = [];
  for (const input of inputs) {
    try {
      const { id } = await by.start(input);
      started.push({ input, id, error: null });
    } catch (error) {
      started.push({ input, id: null, error: by.onError(error), raw: error });
    }
    if (!by.wanted()) {
      for (const one of started) if (one.id !== null) await by.giveUp(one.id).catch(() => undefined);
      return null;
    }
  }
  return started;
}

/** How many times a pre-scan that could not be asked about is asked about again. */
const PRESCAN_ASKED_AGAIN = 4;

/**
 * Whether a pre-scan that could not be asked about is asked about again.
 *
 * One request that failed used to end the row — *could not be read* — while the server went
 * on reading the folder, and the way back was to read all twelve again (review, 2026-12-23).
 * Not after an answer that will not change: the server does not know the pre-scan (it was
 * started again), or this operator may not read it.
 */
export function askPrescanAgain(failures: number, status: number | undefined): boolean {
  if (status === 404 || status === 403 || status === 401) return false;
  return failures < PRESCAN_ASKED_AGAIN;
}

/**
 * Whether pre-scans this tab found again are gone, and the panel goes back to the folder box
 * without a word: only when the server knows none of them, which is a server started again.
 * One forgotten among several used to take the finished ones off the panel with it.
 */
export function prescansLost(foundAgain: boolean, failed: readonly boolean[]): boolean {
  return foundAgain && failed.length > 0 && failed.every(Boolean);
}

/**
 * What the tab keeps of the pre-scans on the panel, to find them again after the page is left
 * or reloaded: the folders as typed and the ids the server answered with.
 *
 * **Nothing once an import was started from them.** The pre-scan stays in the panel's own
 * state while the import runs (it is how the rail knows the folder was pre-scanned), but a
 * page opened again would have drawn it as the thing to do next: the review of a folder being
 * imported, "nothing copied yet" (seen on the screen, 2026-12-23). With nothing kept, a page
 * opened again follows the import, as it did before pre-scans were kept at all.
 */
export function prescansKept<T>(panel: {
  asked: readonly T[];
  text: string;
  taskId: number | null;
  importId: number | null;
}): { text: string; asked: T[] } | null {
  if (panel.asked.length === 0) return null;
  if (panel.taskId !== null || panel.importId !== null) return null;
  return { text: panel.text, asked: [...panel.asked] };
}

/** A folder by its own name, and where it is.
 *
 *  The folders of one delivery differ in their last part, and a column that cuts a long path
 *  at its end showed twelve of them alike (seen on the screen, 2026-12-23). The name is drawn
 *  whole and the rest beneath it, as History draws a source. */
export function folderParts(path: string): { name: string; parent: string } {
  const trimmed = path.trim().replace(/[\\/]+$/, "");
  const at = Math.max(trimmed.lastIndexOf("\\"), trimmed.lastIndexOf("/"));
  if (at < 0) return { name: trimmed, parent: "" };
  return { name: trimmed.slice(at + 1), parent: trimmed.slice(0, at) };
}

/* ================================================================== the queue */

export type QueueRow = {
  taskId: number;
  /** The run row, once the worker has opened the folder. */
  importId: number | null;
  path: string;
  /** `running` · `starting` (claimed, folder not opened yet) · `paused` (begun, and put back
   *  to wait: for the vault, or to be tried again) · `queued`. */
  state: "running" | "starting" | "paused" | "queued";
  processed: number | null;
  total: number | null;
  /** Its place among the folders still waiting, from 1. Null for one that has begun. */
  place: number | null;
};

/**
 * `GET /imports/active` as a queue: what is being copied first, then the folders waiting, in
 * the order the import lane will take them (the oldest task first). The server answers newest
 * first, which is the order a page reconnecting after a refresh wants and the opposite of the
 * order a person waiting reads. A run with no task is one nothing is writing any more: there
 * is nothing to watch or stop, so it is not in the queue.
 */
export function queueRows(active: readonly ActiveImport[] | undefined): QueueRow[] {
  const begun: QueueRow[] = [];
  const waiting: QueueRow[] = [];
  for (const entry of active ?? []) {
    if (entry.task_id === null) continue;
    const leased = entry.task_state === "leased";
    const opened = entry.import_id !== null;
    const row: QueueRow = {
      taskId: entry.task_id,
      importId: entry.import_id,
      path: entry.source_path,
      state: leased ? (opened ? "running" : "starting") : opened ? "paused" : "queued",
      processed: entry.processed ?? null,
      total: entry.total ?? null,
      place: null,
    };
    (row.state === "queued" ? waiting : begun).push(row);
  }
  const rank = { running: 0, starting: 1, paused: 2, queued: 3 } as const;
  begun.sort((a, b) => rank[a.state] - rank[b.state] || a.taskId - b.taskId);
  waiting.sort((a, b) => a.taskId - b.taskId);
  waiting.forEach((row, index) => (row.place = index + 1));
  return [...begun, ...waiting];
}

/** One queue row's state, in the operator's words. */
export function queueSaid(row: QueueRow): string {
  const far = row.total ? `${thousands(row.processed ?? 0)} of ${thousands(row.total)}` : "";
  switch (row.state) {
    case "running":
      return far ? `Importing ${far}` : "Reading the folder";
    case "starting":
      return "Opening the folder";
    case "paused":
      return far ? `Waiting to go on · ${far}` : "Waiting to go on";
    case "queued":
      return row.place === 1 ? "Next" : `Waiting · ${(row.place ?? 1) - 1} ahead`;
  }
}

/* =============================================================== the pre-scan */

/** How far a pre-scan is, in one line. */
export function prescanSaid(
  at: { stage: Prescan["stage"]; done?: number; total?: number } | undefined,
): string {
  if (!at) return "Starting";
  switch (at.stage) {
    case "waiting":
      // One folder is read at a time; a second one asked for waits its turn.
      return "Waiting for another folder to be read";
    case "reading":
      return (at.total ?? 0) > 0
        ? `Read ${thousands(at.done ?? 0)} of ${thousands(at.total ?? 0)} pairs`
        : "Listing the folder";
    case "exits":
      return "Trying the exits";
    case "done":
      return "Read";
    default:
      return "Stopped";
  }
}

/** The line over a list whose answer does not carry every row, or `""` when it does: a
 *  pre-scan's review (the counts are of the folder) or an import's report (of the import). */
export function rowsLeftOutSaid(
  answer: { items: readonly unknown[]; items_left_out?: number },
  of: "folder" | "import" = "folder",
): string {
  const leftOut = answer.items_left_out ?? 0;
  if (leftOut <= 0) return "";
  const shown = answer.items.length;
  return `Showing ${thousands(shown)} of ${thousands(shown + leftOut)} rows, those that need attention first — the counts are of the whole ${of}`;
}

/**
 * The counts on the groups of an import's report, of the whole import (**D264**).
 *
 * `refused` is the server's count of the accounts Telegram threw out afterwards, not the size
 * of the page of them that was fetched: past 200 the tab read *Refused 200*, and *Taken in*
 * was too many by the rest (review, 2026-12-23).
 */
export function reportGroupCounts(
  report: {
    items: readonly unknown[];
    items_left_out?: number;
    imported: number;
    duplicates_skipped: number;
    quarantined: number;
  },
  refused: number,
) {
  return {
    all: report.items.length + (report.items_left_out ?? 0),
    // Minus the ones Telegram threw out afterwards: `imported` is what the copy did and never
    // changes, the group is what is still standing.
    imported: Math.max(0, report.imported - refused),
    duplicate: report.duplicates_skipped,
    quarantined: report.quarantined,
    refused,
  };
}

/**
 * What a group's table says when it draws no row.
 *
 * A group's count is of the whole folder or import, and every one of its rows can be among
 * those left out: 38,000 *taken in* beneath a thousand rows that are all broken. *Nothing in
 * this group* under a badge of 38,000 was the table contradicting its own tab (review,
 * 2026-12-23).
 */
export function emptyGroupSaid(count: number, leftOut: number, of: "folder" | "import" = "folder"): string {
  if (count <= 0 || leftOut <= 0) return "Nothing in this group";
  const none = `None of these ${thousands(count)} is among the rows shown here`;
  return of === "import"
    ? `${none} — every row is in the spreadsheet above`
    : `${none} — the rows that need attention come first`;
}

/** One folder of a pre-scan of several: what was typed, and how far its reading is. */
export type BatchRow = {
  input: string;
  stage: Prescan["stage"];
  done?: number;
  total?: number;
  preview: Pick<
    ImportPreview,
    "found" | "new" | "duplicates" | "orphans" | "incomplete" | "unreadable" | "proxy_failing"
  > &
    Partial<Pick<ImportPreview, "two_numbers">> | null;
  error?: string | null;
};

/** The folders of a batch, added up: the line under the table, and the button's number. */
export function batchTotals(rows: readonly BatchRow[]) {
  const read = rows.filter((row) => row.stage === "done" && row.preview !== null);
  const sum = (pick: (preview: NonNullable<BatchRow["preview"]>) => number) =>
    read.reduce((total, row) => total + pick(row.preview as NonNullable<BatchRow["preview"]>), 0);
  const failed = rows.filter((row) => row.stage === "failed").length;
  return {
    folders: rows.length,
    read: read.length,
    reading: rows.length - read.length - failed,
    failed,
    found: sum((preview) => preview.found),
    new: sum((preview) => preview.new),
    duplicates: sum((preview) => preview.duplicates),
    attention: sum(needsALook),
  };
}

/** What a batch that was just queued says: the toast's title and its line. */
export function batchSaid(result: ImportBatch): { title: string; body: string } {
  const already = result.items.filter((item) => item.already_queued).length;
  const notRead = result.items.filter((item) => item.error !== null).length;
  const parts: string[] = [];
  if (already > 0) parts.push(`${already} already in the queue`);
  if (notRead > 0) {
    parts.push(
      `${notRead} could not be read, and ${notRead === 1 ? "is" : "are"} back in the folder box with the reason`,
    );
  }
  if (parts.length === 0) parts.push("Taken one after another, in the order given");
  const title =
    result.queued > 0
      ? `${result.queued} ${result.queued === 1 ? "folder" : "folders"} queued`
      : already > 0
        ? "Already in the queue"
        : "Nothing was queued";
  return { title, body: parts.join(" · ") };
}
