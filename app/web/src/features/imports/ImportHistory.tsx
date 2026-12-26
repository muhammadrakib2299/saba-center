/**
 * Every batch this installation has taken, and how it went.
 *
 * The row's job is one question: *did I gain stock?* It had nine columns, and four of them (*Taken
 * in*, *Admitted*, *Dead* and the figures under the *Outcome* bar) said the same thing twice. It
 * opens on five now (D270): which batch, when, which folder, how many accounts, and what became of
 * them. The rest is in the column menu.
 */

import { useMemo } from "react";
import { useMutation } from "@tanstack/react-query";
import type { UseQueryResult } from "@tanstack/react-query";

import { api, type ImportSummary } from "../../api/client";
import { MiniStack } from "../../components/charts";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import { EmptyState, Pill, RelativeTime, cx, dayLabel, problemOf, timeLabel } from "../../components/ui";
import { momentLabel } from "../../components/format";
import { batchId } from "../../components/batchId";
import { batchResult } from "./batchWords";
import { cancelledSummary, duration, importStatus } from "./vocabulary";
import { hubState } from "./deliveryWords";
import { Tooltip } from "../../components/tooltip";
import { offeredHere } from "../account/onAServer";
import { useLocalMode, useOnAServer } from "../account/session";

/**
 * The glyph at the left of the Source cell, which now opens the folder it names.
 *
 * It was an `Icon.File` that did nothing — decoration in front of a path the operator could
 * read but not reach. A browser cannot open a file manager, but this app's server is on the
 * operator's own machine and is the process that read the folder in the first place, so the
 * click goes there and `explorer` opens here.
 *
 * **Only the id is sent.** The server reads that row's own `source_path`; there is no path in
 * the request to get wrong or to point somewhere else.
 *
 * A delivery folder is routinely gone — these arrive on removable drives and get tidied up
 * after importing — so the refusal is the ordinary case and is worth saying properly: the
 * toast names the path it looked for, because *which* drive to plug back in is the actual
 * question. The glyph stays enabled either way: whether a folder is still there is not
 * something this table knows until it asks.
 */
function OpenFolderButton({ id, path }: { id: number; path: string }) {
  const onAServer = useOnAServer();
  const toast = useToast();
  const open = useMutation({
    mutationFn: () => api.openImportFolder(id),
    onSuccess: (result) => toast.success("Opened the folder", result.path),
    onError: (error) =>
      toast.error("Couldn't open it", problemOf(error)?.detail ?? "That folder is not reachable."),
  });
  // Explorer is a Windows PC's; the copy on a server has no desktop to show a folder on (V2b).
  if (!offeredHere("showFolder", onAServer)) return null;
  return (
    <Tooltip tip={path ? `Show ${path} in Explorer` : "No folder was recorded for this delivery"}>
      <button
        type="button"
        aria-label="Show this delivery's folder"
        onClick={(event) => {
          event.stopPropagation();
          open.mutate();
        }}
        className="press shrink-0 rounded p-0.5 text-faint hover:bg-sunken hover:text-ink"
      >
        {/* `OpenExternal` rather than the `File` glyph it replaces: the cell already says what
            the thing is, and what the button needs to say is that pressing it leaves the app. */}
        <Icon.OpenExternal size={12} {...ICON} />
      </button>
    </Tooltip>
  );
}

const number = (n: number) => n.toLocaleString("en-US");

/** The two figures the eye looks for have their colour; what was here before is plain. */
const FIGURE: Record<string, string> = {
  kept: "text-good",
  dead: "text-bad",
  aside: "text-warn",
  held: "text-muted",
  gone: "text-muted",
};

export function ImportHistory({
  query,
  onOpenReport,
  activeImportId,
  controlsPortal,
}: {
  query: UseQueryResult<ImportSummary[]>;
  onOpenReport: (id: number) => void;
  /** The run the wizard is standing on, drawn highlighted so the two agree. */
  activeImportId: number | null;
  /** The tab bar slot the view menu is drawn into. */
  controlsPortal?: Element | null;
}) {
  const onAServer = useOnAServer();
  /** The server is closed and this PC works alone (D261): nothing is on its way to the hub. */
  const hubClosed = useLocalMode();
  const toast = useToast();
  const rows = useMemo(() => query.data ?? [], [query.data]);
  // D235: on a desktop, what an import added goes to the hub too. A parked one waits for a
  // person, who sends it again here once what the hub refused is put right.
  const sendAgain = useMutation({
    mutationFn: (id: number) => api.sendImportToHubAgain(id),
    onSuccess: () => {
      void query.refetch();
      toast.success("Back in line", "It is sent to the hub within a minute");
    },
    onError: (error) =>
      toast.error("Could not send it again", problemOf(error)?.detail ?? "Try again in a moment."),
  });

  /* No toolbar on the left. A search box, a row of state tabs and a Filters panel are what a
     long table needs; this one holds a handful of deliveries, newest first, and every control
     was a way to hide two of the three rows on screen. The state tabs went with the Status
     column: a run that did not complete says so in its Outcome cell. The View menu stays —
     it is the column chooser, and it is one button at the far right. */

  /** Where the batch is on its way to the hub, and *Send again* where the hub refused it. */
  const hubCell = (row: ImportSummary) => {
    const state = hubState(row.hub!, hubClosed);
    return (
      <span className="inline-flex items-center gap-1.5">
        <Pill kind="plain" size="sm" value={state.label} tone={state.tone} title={state.hint} />
        {row.hub!.state === "parked" && (
          <button
            type="button"
            className="press rounded px-1 text-xs font-medium text-accent hover:underline"
            disabled={sendAgain.isPending}
            onClick={(event) => {
              event.stopPropagation();
              sendAgain.mutate(row.id);
            }}
          >
            Send again
          </button>
        )}
      </span>
    );
  };

  const columns: Column<ImportSummary>[] = [
    {
      key: "batch",
      header: "Batch ID",
      title: "This batch's own number: five digits, never another batch's, and the same on every screen and in every file.",
      width: "96px",
      sortable: true,
      required: true,
      value: (row) => row.id,
      render: (row) => (
        <span className="font-mono font-semibold tabular-nums text-ink">{batchId(row.id)}</span>
      ),
    },
    {
      key: "when",
      header: "Imported",
      width: "168px",
      sortable: true,
      required: true,
      value: (row) => row.started_at,
      // Three facts, two lines. The day answers "which delivery was that?", the clock
      // separates two runs of the same folder on the same day, and the relative age is what
      // the eye actually reads when scanning for the newest.
      render: (row) => (
        <Tooltip tip={momentLabel(row.started_at)}>
          <span className="flex flex-col leading-tight">
            <span className="text-ink">{dayLabel(row.started_at)}</span>
            <span className="text-xs text-faint">
              <span className="font-mono tabular-nums">{timeLabel(row.started_at)}</span>
              {" · "}
              <RelativeTime value={row.started_at} />
            </span>
          </span>
        </Tooltip>
      ),
    },
    {
      key: "source",
      header: "Folder",
      ellipsis: true,
      // The folder's own name leads, and the path it came from sits under it in the faint ink.
      //
      // This used to print the full path and truncate it, which on a real machine put every
      // delivery's identity past the ellipsis: seven imports of
      // `D:\projects\SB Pro\Telegram Accounts\Active\Batch01…07` rendered as seven identical
      // rows reading `D:\projects\SB Pro\Telegram Accounts\Activ…`, and the only thing that
      // told them apart was the timestamp (§131). A batch is named by its last segment.
      grow: true,
      width: "200px",
      value: (row) => `${row.source_path} ${row.operator_note ?? ""}`,
      render: (row) => {
        const segments = row.source_path.split(/[\\/]/).filter(Boolean);
        const folder = segments[segments.length - 1] || row.source_path;
        const parent = segments.slice(0, -1).join("\\");
        return (
          <Tooltip tip={row.source_path}>
            <span className="flex min-w-0 items-center gap-2">
              <OpenFolderButton id={row.id} path={row.source_path} />
              <span className="min-w-0">
                <span className="block truncate font-mono text-xs text-ink">
                  {folder}
                  {row.operator_note && (
                    <span className="ml-2 text-faint">— {row.operator_note}</span>
                  )}
                </span>
                {parent && (
                  <span className="block truncate text-2xs leading-tight text-faint">
                    {parent}
                  </span>
                )}
              </span>
            </span>
          </Tooltip>
        );
      },
    },
    {
      key: "found",
      header: "Accounts",
      title: "Pairs found in the folder.",
      width: "96px",
      align: "right",
      sortable: true,
      value: (row) => row.found_pairs,
      render: (row) => <span className="font-mono tabular-nums text-ink">{number(row.found_pairs)}</span>,
      total: (all) => number(all.reduce((sum, row) => sum + row.found_pairs, 0)),
    },
    {
      key: "outcome",
      header: "Result",
      title:
        "What became of them, counted now and not at import time: kept in stock, already held, dead, held aside at the import for you to look at, or no longer here (sold and cleaned up, deleted, or taken in again by a later batch).",
      grow: true,
      width: "300px",
      total: (all) => {
        const kept = all.reduce((sum, row) => sum + row.admitted, 0);
        const dead = all.reduce((sum, row) => sum + row.refused, 0);
        return `${number(kept)} kept · ${number(dead)} dead`;
      },
      render: (row) => {
        const state = importStatus(row, row.error);
        // A run that did not complete has no result to draw: the state *is* the result there.
        if (state.key !== "completed") {
          return (
            <span className="flex items-center gap-2">
              <Pill size="sm" kind="plain" value={state.label} tone={state.tone} dot={state.key === "running"} />
              <span className="truncate text-xs text-muted">
                {state.key === "running"
                  ? "copying the folder"
                  : state.key === "cancelled"
                    ? cancelledSummary(row.error)
                    : row.error || "the worker gave up"}
              </span>
            </span>
          );
        }
        const parts = batchResult(row);
        return (
          <span className="flex w-full min-w-0 flex-col gap-1.5 py-0.5">
            <MiniStack parts={parts} height={5} />
            <span className="flex items-center gap-x-3 whitespace-nowrap text-xs leading-none text-muted">
              {parts.length === 0 && <span className="text-faint">no accounts</span>}
              {parts.map((one) => (
                <span key={one.key}>
                  <b className={cx("font-mono tabular-nums", FIGURE[one.key] ?? "text-ink")}>{number(one.value)}</b>{" "}
                  {one.label}
                </span>
              ))}
              {/* The hub only where a person has something to do: *going to the hub* on every row
                  was a column that said nothing. */}
              {row.hub?.state === "parked" && hubCell(row)}
            </span>
          </span>
        );
      },
    },
    {
      key: "kept",
      header: "Kept",
      defaultHidden: true,
      title: "Accounts of this batch that Telegram accepted and that are still in Inventory.",
      width: "80px",
      align: "right",
      sortable: true,
      value: (row) => row.admitted,
    },
    {
      // Its own column, and not a figure in *Result*: these are kept or dead too, and a count of
      // accounts already counted made the parts come to more than the batch.
      key: "wall",
      header: "Password wall",
      defaultHidden: true,
      title: "Saved at the password wall and never signed in: a fault the delivery arrived with.",
      width: "120px",
      align: "right",
      sortable: true,
      value: (row) => row.twofa_wall,
    },
    {
      key: "refused",
      header: "Dead",
      defaultHidden: true,
      title: "Accounts of this batch set aside as dead or banned, whether Telegram refused them or you did.",
      width: "80px",
      align: "right",
      sortable: true,
      value: (row) => row.refused,
    },
    // The hub column is a desktop's: center imports nothing of its own into the hub.
    ...(onAServer
      ? []
      : [
          {
            key: "hub",
            header: "Hub",
            defaultHidden: true,
            title:
              "Where the accounts this batch added are on their way to the hub. They stay this computer's accounts.",
            width: "170px",
            value: (row: ImportSummary) => (row.hub ? hubState(row.hub, hubClosed).label : ""),
            render: (row: ImportSummary) => (row.hub ? hubCell(row) : <span className="text-faint">—</span>),
          } satisfies Column<ImportSummary>,
        ]),
    {
      key: "duration",
      header: "Took",
      defaultHidden: true,
      width: "78px",
      align: "right",
      sortable: true,
      // Sorted on the elapsed milliseconds, not on the rendered "1m 52s" — which sorts
      // lexically and puts 9 s after 1m.
      value: (row) =>
        row.finished_at ? new Date(row.finished_at).getTime() - new Date(row.started_at).getTime() : -1,
      render: (row) => {
        const took = duration(row.started_at, row.finished_at);
        return took ? (
          <span className="font-mono text-xs text-muted">{took}</span>
        ) : (
          <span className="text-faint">—</span>
        );
      },
    },
  ];

  return (
    <DataTable
      // A new id with the new columns: what somebody hid or widened in the old nine is not theirs.
      id="import-batches"
      rows={rows}
      columns={columns}
      getKey={(row) => row.id}
      loading={query.isLoading}
      error={query.error}
      onRetry={() => query.refetch()}
      // No actions column. The row *is* the button — it opens the report, and the pinned
      // column beside it held one more way to do the same thing plus a shortcut the report's
      // own footer already carries. `onRowClick` gives the row a pointer, a hover wash and a
      // leading hairline, and the table's `keyboard` mode opens it with Enter.
      onRowClick={(row) => onOpenReport(row.id)}
      activeKey={activeImportId}
      // A failed run is the only thing worth tinting a whole row for. A cancelled one was the
      // operator's own decision, and "some of this delivery was dead" is the ordinary case.
      rowTone={(row) => (importStatus(row, row.error).key === "failed" ? "bad" : undefined)}
      dense
      totals
      keyboard
      searchable={false}
      controlsPortal={controlsPortal}
      empty={
        <EmptyState
          title="Nothing imported yet"
          hint={onAServer ? "Upload a ZIP or account folder above to start" : "Pre-scan a folder above to start"}
          icon={<Icon.Imports size={16} {...ICON} />}
        />
      }
    />
  );
}

