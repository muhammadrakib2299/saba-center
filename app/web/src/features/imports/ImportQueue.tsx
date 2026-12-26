/**
 * The imports in flight, in the order they will be taken (**D264**).
 *
 * Several folders can be queued at once now, and one import is copied at a time. The panel
 * above follows one run; this is all of them: the one being copied with how far it is, then
 * the folders waiting, each with its place. Drawn from `/imports/active`, the one request the
 * page already polls — a folder's line costs no request of its own.
 *
 * A line can be watched on the panel, or cancelled. A folder still waiting is simply never
 * started; the one being copied stops at the next pair and what it copied stays, exactly as
 * *Stop importing* does. With one import in flight that the panel already shows, there is
 * nothing here to add and the card is not drawn.
 */

import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Panel, Progress, cx } from "../../components/ui";
import { batchId } from "../../components/batchId";
import { queueSaid, type QueueRow } from "./manyFolders";
import type { useImportRun } from "./useImportRun";
import { FolderName } from "./vocabulary";

type Run = ReturnType<typeof useImportRun>;

function Mark({ row }: { row: QueueRow }) {
  if (row.state === "running" || row.state === "starting") {
    return <Icon.Spinner size={12} {...ICON} className="shrink-0 animate-spin text-accent" />;
  }
  if (row.state === "paused") return <Icon.Hourglass size={12} {...ICON} className="shrink-0 text-warn" />;
  return <Icon.Pending size={12} {...ICON} className="shrink-0 text-faint" />;
}

export function ImportQueue({ run }: { run: Run }) {
  const rows = run.queue;
  if (rows.length === 0 || (rows.length === 1 && rows[0].taskId === run.taskId)) return null;
  const waiting = rows.filter((row) => row.state === "queued");

  return (
    <Panel
      title="Queue"
      icon={<Icon.Layers size={13} {...ICON} />}
      meta={String(rows.length)}
      hint="every import in flight, in the order it will be taken"
      bodyClassName="p-0"
      className="shrink-0"
      actions={
        waiting.length > 1 && (
          <Button
            size="sm"
            variant="ghost"
            loading={run.cancelQueued.isPending}
            onClick={() => run.cancelQueued.mutate(waiting.map((row) => row.taskId))}
            title="The folders still waiting are not started. The one being copied goes on"
          >
            <Icon.Fail size={11} {...ICON} />
            Cancel the {waiting.length} waiting
          </Button>
        )
      }
    >
      <ul className="scroll-area max-h-[min(264px,32vh)] divide-y divide-line">
        {rows.map((row) => {
          const begun = row.state !== "queued";
          const onPanel = row.taskId === run.taskId;
          return (
            <li key={row.taskId} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5">
              <Mark row={row} />
              <FolderName path={row.path} className="min-w-[160px] flex-1" />
              {row.importId !== null && (
                <span className="font-mono text-xs font-semibold tabular-nums text-ink">{batchId(row.importId)}</span>
              )}
              <span className={cx("text-sm", begun ? "text-ink" : "text-muted")}>{queueSaid(row)}</span>
              {row.state === "running" && row.total ? (
                <Progress value={row.processed ?? 0} max={row.total} className="w-[120px] shrink-0" />
              ) : (
                <span className="hidden w-[120px] shrink-0 sm:block" />
              )}
              <span className="flex shrink-0 items-center gap-1">
                {onPanel ? (
                  <span className="px-1.5 text-xs text-faint">on the panel</span>
                ) : (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => run.track(row.taskId, row.path)}
                    title="Follow this import on the panel above"
                  >
                    Watch
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={run.cancelQueued.isPending}
                  onClick={() => run.cancelQueued.mutate([row.taskId])}
                  title={
                    begun
                      ? "Stops after the pair it is on. What was copied stays; the folder is untouched"
                      : "This folder is not started. Nothing was copied"
                  }
                >
                  {begun ? <Icon.Stop size={11} {...ICON} /> : <Icon.Fail size={11} {...ICON} />}
                  {begun ? "Stop" : "Cancel"}
                </Button>
              </span>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}
