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
};

/**
 * The active import a panel that follows nothing should follow, or `null`.
 *
 * An entry with no task is a run nothing is writing any more: there is nothing to poll. An
 * entry still queued has a task and no run row yet, and is followed by its task.
 */
export function runToFollow<Entry extends ActiveEntry>(
  active: readonly Entry[] | undefined,
  { taskId, importId, finished }: Following,
): Entry | null {
  if (taskId !== null || importId !== null) return null;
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
