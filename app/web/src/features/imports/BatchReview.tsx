/**
 * Several folders, pre-scanned together: one line a folder, filling in as each is read.
 *
 * A delivery day is ten or twelve folders (**D264**). Each was typed, pre-scanned and reviewed
 * by itself, and a pre-scan was one request that lasted as long as its folder was large. Here
 * they are asked for together and read one after another by the server, and this table says
 * how far each is and then what it holds — the same counts as the review of a single folder,
 * a line each, added up underneath. *Import* queues one import a folder, in this order; a
 * folder that could not be read stays out of it and says why in its line.
 *
 * The rows of one folder are not drawn here: a folder whose count needs a look is pre-scanned
 * by itself, and its review lists them.
 */

import { shortReason } from "../../components/format";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Tooltip } from "../../components/tooltip";
import { Button, Pill, Progress, cx, plural } from "../../components/ui";
import { BatchCard } from "./BatchCard";
import { folderNotes, foldersToImport } from "./batchWords";
import { batchTotals, prescanSaid } from "./manyFolders";
import type { ScanRow, useImportRun } from "./useImportRun";
import { FolderName } from "./vocabulary";

type Run = ReturnType<typeof useImportRun>;

const number = (n: number) => n.toLocaleString("en-US");

/** A count in a cell: faint when it is nothing, in its tone when it is something. */
function Cell({ value, tone = "text-ink" }: { value: number | null; tone?: string }) {
  return (
    <td className={cx("px-3 py-2 text-right font-mono text-sm tabular-nums", value ? tone : "text-faint")}>
      {value === null ? "—" : number(value)}
    </td>
  );
}

function StateCell({ row }: { row: ScanRow }) {
  if (row.stage === "done") {
    return <Pill size="sm" kind="plain" tone="good" value="read" />;
  }
  if (row.stage === "failed") {
    return (
      <Tooltip tip={row.error ?? undefined}>
        <span>
          <Pill size="sm" kind="plain" tone="bad" value="could not be read" />
        </span>
      </Tooltip>
    );
  }
  return (
    <span className="flex min-w-[150px] flex-col gap-1">
      <span className="flex items-center gap-1.5 text-sm text-muted">
        {row.stage === "waiting" ? (
          <Icon.Pending size={11} {...ICON} className="shrink-0 text-faint" />
        ) : (
          <Icon.Spinner size={11} {...ICON} className="shrink-0 animate-spin text-accent" />
        )}
        {prescanSaid(row)}
      </span>
      {row.stage !== "waiting" && (row.total ?? 0) > 0 && <Progress value={row.done ?? 0} max={row.total ?? 1} />}
    </span>
  );
}

const NOTE_TONE = { neutral: "text-muted", warn: "text-warn", bad: "text-bad" };

/** What a person has to know about a folder, in one line: its counts that are not zero, and its
 *  first warning. Four columns of figures said this, and in most folders they were zeros. */
function Notes({ row }: { row: ScanRow }) {
  if (row.stage === "failed") {
    return <span className="block truncate text-sm text-bad">{shortReason(row.error ?? "")}</span>;
  }
  if (row.stage !== "done" || !row.preview) return null;
  const notes = folderNotes(row.preview);
  const warnings = row.preview.warnings;
  if (notes.length === 0 && warnings.length === 0) return <span className="text-sm text-faint">nothing</span>;
  return (
    <span className="flex min-w-0 flex-wrap gap-x-3 gap-y-0.5 text-sm">
      {notes.map((note) => (
        <span key={note.text} className={cx("whitespace-nowrap", NOTE_TONE[note.tone])}>
          {note.text}
        </span>
      ))}
      {warnings.length > 0 && (
        <Tooltip tip={warnings.join("\n")}>
          <span className="truncate text-warn">
            {shortReason(warnings[0])}
            {warnings.length > 1 ? ` · +${warnings.length - 1}` : ""}
          </span>
        </Tooltip>
      )}
    </span>
  );
}

export function BatchReview({ run }: { run: Run }) {
  const rows = run.scanRows;
  const totals = batchTotals(rows);
  const stale = run.pathChanged;
  const readable = foldersToImport(rows);

  return (
    <div className={cx("flex flex-col gap-3", stale && "opacity-60")}>
      <BatchCard
        tone={stale || totals.failed > 0 ? "warn" : run.reading || totals.new === 0 ? "neutral" : "good"}
        icon={
          run.reading ? (
            <Icon.Spinner size={18} {...ICON} className="animate-spin text-accent" />
          ) : stale || totals.failed > 0 ? (
            <Icon.Alert size={18} {...ICON} />
          ) : (
            <Icon.Ok size={18} {...ICON} />
          )
        }
        title={
          run.reading
            ? `Reading ${plural(totals.folders, "folder")}, ${totals.read} read`
            : totals.new === 0
              ? `Nothing new in ${plural(totals.read, "folder")}`
              : `${number(totals.new)} new ${totals.new === 1 ? "account" : "accounts"} in ${plural(totals.read, "folder")}`
        }
        body={
          stale
            ? "The folders changed since the scan. Pre-scan them again"
            : totals.failed > 0
              ? `${plural(totals.failed, "folder")} could not be read and will be left out. The line says why`
              : "Nothing is copied yet. Each folder becomes a batch of its own, taken in this order"
        }
        actions={
          <>
            <Button variant="ghost" onClick={run.reset}>
              {run.reading ? <Icon.Stop size={12} {...ICON} /> : <Icon.ChevronLeft size={12} {...ICON} />}
              {run.reading ? "Stop" : "Back"}
            </Button>
            <Button
              variant="primary"
              loading={run.startMany.isPending}
              disabled={stale || run.reading || readable.length === 0}
              title={
                stale
                  ? "Pre-scan the folders in the box first"
                  : run.reading
                    ? "Still reading. Or go back and import without the pre-scan"
                    : undefined
              }
              onClick={() => run.startMany.mutate(readable)}
            >
              <Icon.Imports size={12} {...ICON} />
              Import {plural(readable.length, "folder")}
            </Button>
          </>
        }
        parts={[
          { key: "new", label: "new", value: totals.new, tone: "good" as const, color: "var(--c-good)" },
          { key: "held", label: "already held", value: totals.duplicates, tone: "neutral" as const, color: "var(--c-line-strong)" },
          { key: "look", label: "need a look", value: totals.attention, tone: "warn" as const, color: "var(--c-warn)" },
        ].filter((one) => one.value > 0)}
      />

      <div className="scroll-area max-h-[min(300px,36vh)] rounded-control border border-line">
        <table className="w-full border-collapse">
          <thead className="sticky top-0 bg-sunken text-xs font-medium text-muted">
            <tr>
              <th className="px-3 py-2 text-left font-medium">Folder</th>
              <th className="px-3 py-2 text-left font-medium">Status</th>
              <th className="px-3 py-2 text-right font-medium">Accounts</th>
              <th className="px-3 py-2 text-right font-medium">New</th>
              <th className="px-3 py-2 text-left font-medium">To know</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((row, index) => {
              const preview = row.stage === "done" ? row.preview : null;
              return (
                <tr key={row.input}>
                  <td className="max-w-[320px] px-3 py-2">
                    <span className="flex min-w-0 items-center gap-2.5">
                      {/* The order they will be taken in. */}
                      <span className="w-4 shrink-0 text-right font-mono text-xs text-faint">{index + 1}</span>
                      <FolderName path={row.input} />
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <StateCell row={row} />
                  </td>
                  <Cell value={preview ? preview.found : null} />
                  <Cell value={preview ? preview.new : null} tone="text-good" />
                  <td className="max-w-[420px] px-3 py-2">
                    <Notes row={row} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

    </div>
  );
}
