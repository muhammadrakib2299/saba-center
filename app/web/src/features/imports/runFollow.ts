/**
 * Which import the wizard follows, and when its run is over.
 *
 * `useImportRun` has two effects that undo each other: one follows an import the list of active
 * imports names, the other hands the panel back when the health scan settles. On the owner's
 * installed app (2026-11-29, 0.2.3) they took turns for ever. The wizard was following an import
 * still copying; `GET /imports/{id}/scan` answered `done: true` for it, since the dials are
 * queued when the copy ends and none was queued yet; the panel was handed back; the list still
 * named the run, so it was followed again; the scan's cached answer still said done. Each turn
 * changed the panel's stage, and React stopped the page at its fiftieth: *This page could not be
 * drawn*.
 *
 * Both decisions are here, pure, so the node tests can take the same turns by hand
 * (`runFollow.test.mjs`). Two rules end the loop, and either alone would:
 *
 *  - a scan settles a run only once the copy's task is no longer followed. While it is, the run
 *    is not over, whatever the scan says; the stage already read it that way (`importing` wins);
 *  - the run this panel has just handed back is not followed again. The list of active imports
 *    is a poll old at the moment a run ends.
 */

/** One line of `GET /imports/active`, as much of it as the decision reads. */
export type ActiveEntry = {
  import_id: number | null;
  task_id: number | null;
};

/** What the panel is standing on. */
export type Following = {
  /** The `import_path` task being polled, while the copy runs. */
  taskId: number | null;
  /** The run whose health scan is being read. */
  importId: number | null;
  /** The run that settled on this panel most recently, and was handed back. */
  finished: number | null;
  /** The operator has taken the panel back (*Start over*, *Import another folder*) while
   *  imports are still in flight: to add folders to the queue, or to read a pre-scan. Nothing
   *  is followed until they ask for one. Absent on a page just opened, which follows what is
   *  running (**D264**: with a dozen folders queued the panel was taken away again at the
   *  next poll, for as long as the queue lasted). */
  letGo?: boolean;
};

/**
 * The active import a panel that follows nothing should follow, or `null`.
 *
 * An entry with no task is a run nothing is writing any more: there is nothing to poll. An
 * entry still queued has a task and no run row yet, and is followed by its task.
 */
export function runToFollow<Entry extends ActiveEntry>(
  active: readonly Entry[] | undefined,
  { taskId, importId, finished, letGo }: Following,
): Entry | null {
  if (letGo || taskId !== null || importId !== null) return null;
  return (
    active?.find((entry) => entry.task_id !== null && (finished === null || entry.import_id !== finished)) ??
    null
  );
}

/** Whether the health scan's answer ends the run on this panel. */
export function scanSettles({
  importId,
  taskId,
  scanDone,
}: {
  importId: number | null;
  taskId: number | null;
  scanDone: boolean;
}): boolean {
  return importId !== null && taskId === null && scanDone;
}


/**
 * How often a run's health scan is asked about, in milliseconds, from how many accounts the
 * run took (**D264**).
 *
 * The answer is read from every account of the import. A second and a half suits forty
 * accounts, whose dials end while the operator watches. Forty thousand are dialled for hours:
 * the number moves by a handful between two looks, and each look costs the one process that
 * is also doing the dialling.
 */
export function scanPollMs(total: number): number {
  if (total > 3000) return 10_000;
  if (total > 300) return 4000;
  return 1500;
}

/**
 * How often the page re-reads what background work is still changing — the history's counts,
 * the files held aside, the app's own health — from how many tasks are waiting (**D264**).
 *
 * Every three seconds, for work that ends while the operator watches. A health scan of forty
 * thousand accounts is waiting for hours: three requests every three seconds for all of that
 * time is the page taking the server from the very work it is waiting on.
 */
export function workPollMs(pendingTasks: number): number {
  return pendingTasks > 3000 ? 10_000 : 3000;
}
