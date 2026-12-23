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
import { Button, Callout, Pill, Progress, cx, plural } from "../../components/ui";
import { batchTotals, prescanSaid } from "./manyFolders";
import type { ScanRow, useImportRun } from "./useImportRun";
import { FolderName, Tile } from "./vocabulary";

type Run = ReturnType<typeof useImportRun>;

const number = (n: number) => n.toLocaleString("en-US");

/** A count in a cell: faint when it is nothing, in its tone when it is something. */
function Cell({ value, tone = "text-ink" }: { value: number | null; tone?: string }) {
  if (value === null) return <td className="px-2 py-1.5 text-right font-mono text-sm text-faint">—</td>;
  return (
    <td className={cx("px-2 py-1.5 text-right font-mono text-sm tabular-nums", value ? tone : "text-faint")}>
      {number(value)}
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

/** What a folder's pre-scan had to say besides its counts, in one clipped line. */
function Notes({ row }: { row: ScanRow }) {
  if (row.stage === "failed") {
    return <span className="block truncate text-sm text-bad">{shortReason(row.error ?? "")}</span>;
  }
  const warnings = row.preview?.warnings ?? [];
  if (warnings.length === 0) return <span className="text-sm text-faint">—</span>;
  return (
    <Tooltip tip={warnings.join("\n")}>
      <span className="block truncate text-sm text-warn">
        {shortReason(warnings[0])}
        {warnings.length > 1 ? ` · +${warnings.length - 1}` : ""}
      </span>
    </Tooltip>
  );
}

export function BatchReview({ run }: { run: Run }) {
  const rows = run.scanRows;
  const totals = batchTotals(rows);
  const stale = run.pathChanged;
  /** The folders an import would take: those that were read. */
  const readable = rows.filter((row) => row.stage === "done").map((row) => row.input);

  return (
    <div className={cx("flex flex-col gap-3", stale && "opacity-60")}>
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        <Tile
          label="Folders"
          value={`${totals.read} / ${totals.folders}`}
          sub={run.reading ? "read so far, one after another" : "read"}
        />
        <Tile label="Pairs found" value={number(totals.found)} sub="in the folders read" />
        <Tile
          label="New"
          value={number(totals.new)}
          tone={totals.new ? "good" : "faint"}
          sub={totals.duplicates ? `${number(totals.duplicates)} already held, skipped` : "would enter stock"}
        />
        <Tile
          label="Needs attention"
          value={number(totals.attention)}
          tone={totals.attention ? "warn" : "faint"}
          sub="would go to quarantine"
        />
      </div>

      {stale ? (
        <Callout tone="warn" compact>The folders changed since the scan — pre-scan again</Callout>
      ) : run.reading ? (
        <Callout tone="info" compact icon={<Icon.Spinner size={13} {...ICON} className="animate-spin" />}>
          Reading {plural(totals.reading, "folder")} — nothing is copied
        </Callout>
      ) : totals.failed > 0 ? (
        <Callout tone="warn" compact>
          {plural(totals.failed, "folder")} could not be read and would be left out — the line says why
        </Callout>
      ) : (
        <Callout tone="good" compact>
          {number(totals.new)} new in {plural(totals.read, "folder")} · nothing copied yet
        </Callout>
      )}

      <div className="scroll-area max-h-[min(300px,36vh)] rounded-control border border-line">
        <table className="w-full border-collapse">
          <thead className="sticky top-0 bg-sunken text-xs font-medium text-muted">
            <tr>
              <th className="px-2 py-1.5 text-right font-medium">#</th>
              <th className="px-2 py-1.5 text-left font-medium">Folder</th>
              <th className="px-2 py-1.5 text-left font-medium">Pre-scan</th>
              <th className="px-2 py-1.5 text-right font-medium">Pairs</th>
              <th className="px-2 py-1.5 text-right font-medium">New</th>
              <th className="px-2 py-1.5 text-right font-medium">Already held</th>
              <th className="px-2 py-1.5 text-right font-medium">Attention</th>
              <th className="px-2 py-1.5 text-right font-medium">Exit failing</th>
              <th className="px-2 py-1.5 text-left font-medium">Says</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((row, index) => {
              const preview = row.stage === "done" ? row.preview : null;
              return (
                <tr key={row.input}>
                  <td className="px-2 py-1.5 text-right font-mono text-xs text-faint">{index + 1}</td>
                  <td className="max-w-[320px] px-2 py-1.5">
                    <FolderName path={row.input} />
                  </td>
                  <td className="px-2 py-1.5">
                    <StateCell row={row} />
                  </td>
                  <Cell value={preview ? preview.found : null} />
                  <Cell value={preview ? preview.new : null} tone="text-good" />
                  <Cell value={preview ? preview.duplicates : null} tone="text-muted" />
                  <Cell
                    value={preview ? preview.orphans + preview.incomplete + preview.unreadable : null}
                    tone="text-warn"
                  />
                  <Cell value={preview ? preview.proxy_failing : null} tone="text-bad" />
                  <td className="max-w-[260px] px-2 py-1.5">
                    <Notes row={row} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
        <p className="text-sm text-muted">
          Each folder is its own import, taken one after another in this order
        </p>
        <div className="flex items-center gap-2">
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
                  ? "Still reading — or go back and import without the pre-scan"
                  : undefined
            }
            onClick={() => run.startMany.mutate(readable)}
          >
            <Icon.Imports size={12} {...ICON} />
            Import {plural(readable.length, "folder")}
          </Button>
        </div>
      </div>
    </div>
  );
}
