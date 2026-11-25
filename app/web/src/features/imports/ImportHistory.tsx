/**
 * Every delivery this installation has taken, and how it went.
 *
 * The row's job is one question: *did I gain stock?* It used to answer with four bare
 * numbers, one of which — "Imported" — was the number an operator counts as stock gained and
 * was wrong by 57 on the day this was rewritten. Custody and admission are separate
 * (**D41**), so the row shows the split as a bar and names all three parts under it.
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
import { EmptyState, Pill, RelativeTime, dayLabel, problemOf, timeLabel } from "../../components/ui";
import { cancelledSummary, duration, importStatus, outcomeParts } from "./vocabulary";
import { hubState } from "./deliveryWords";
import { Tooltip } from "../../components/tooltip";
import { offeredHere } from "../account/onAServer";
import { useOnAServer } from "../account/session";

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

  const columns: Column<ImportSummary>[] = [
    {
      key: "batch",
      header: "Batch",
      title: "The delivery's own number — what every other screen, report and log line calls it.",
      width: "68px",
      sortable: true,
      value: (row) => row.id,
      // Asked for 2026-09-15. The number was on the row object all along and on no column: the
      // report modal is reached by clicking the row, the report CSV is named for it, the
      // quarantine rows cite it and `GET /imports/{id}` is the whole API — so *import #11* was
      // the app's own way of naming a delivery, and the one screen listing deliveries never
      // said it. Two runs of the same folder on the same day are otherwise told apart only by
      // a clock, which is a worse handle than a number that never repeats.
      render: (row) => <span className="font-mono tabular-nums text-muted">#{row.id}</span>,
    },
    {
      key: "when",
      header: "Date & time",
      width: "168px",
      sortable: true,
      required: true,
      value: (row) => row.started_at,
      // Three facts, two lines. The day answers "which delivery was that?", the clock
      // separates two runs of the same folder on the same day, and the relative age is what
      // the eye actually reads when scanning for the newest.
      render: (row) => (
        <Tooltip tip={new Date(row.started_at).toLocaleString()}>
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
      header: "Source",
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
      key: "outcome",
      header: "Outcome",
      title:
        "Where this delivery ended up, counted now rather than at import time: admitted to inventory, already held, dead and broken, or cleared — no longer in either list.",
      grow: true,
      width: "268px",
      render: (row) => {
        const state = importStatus(row, row.error);
        // A run that did not complete has no outcome to draw: the bar would be three empty
        // segments over a row that never got as far as an answer. The state *is* the outcome
        // there, so it stands in the same cell rather than in a column of dashes beside every
        // ordinary row. The quick tabs above still filter on it.
        if (state.key !== "completed") {
          return (
            <span className="flex items-center gap-2">
              <Pill size="sm" kind="plain" value={state.label} tone={state.tone} dot={state.key === "running"} />
              <span className="truncate text-xs text-faint">
                {state.key === "running"
                  ? "copying the folder"
                  : state.key === "cancelled"
                    ? cancelledSummary(row.error)
                    : row.error || "the worker gave up"}
              </span>
            </span>
          );
        }
        const parts = outcomeParts(row);
        // Custody, minus every number still countable somewhere. It is **not** "still being
        // checked": a refused account is deleted from inventory and quarantined in the same
        // breath, so the three parts always sum to `found_pairs` while a scan runs. The gap
        // opens later — when a quarantined number is marked as seen, or an account is deleted
        // — and calling that "in progress" would be a spinner over finished work.
        const gone = Math.max(0, row.found_pairs - row.admitted - row.duplicates_skipped - row.refused);
        return (
          <span className="flex w-full min-w-0 flex-col gap-1 py-0.5">
            <MiniStack
              parts={[
                ...parts.filter((part) => part.value > 0),
                ...(gone > 0
                  ? [{ label: "no longer listed", value: gone, color: "var(--c-line-strong)" }]
                  : []),
              ]}
              height={5}
            />
            <span className="flex items-baseline gap-x-2 whitespace-nowrap text-xs leading-none text-faint">
              <span className={row.admitted ? "text-good" : undefined}>
                <b className="font-mono tabular-nums">{row.admitted}</b> admitted
              </span>
              {row.duplicates_skipped > 0 && (
                <span>
                  <b className="font-mono tabular-nums">{row.duplicates_skipped}</b> held
                </span>
              )}
              <span className={row.refused ? "text-warn" : undefined}>
                <b className="font-mono tabular-nums">{row.refused}</b> dead
              </span>
              {row.twofa_wall > 0 && (
                <Tooltip tip="Saved at the password wall and never signed in — a fault the delivery arrived with">
                  <span>
                    <b className="font-mono tabular-nums">{row.twofa_wall}</b> at the password wall
                  </span>
                </Tooltip>
              )}
              {gone > 0 && (
                <Tooltip tip="Numbers this import took in that are in neither list any more — marked as seen in quarantine, or deleted from inventory.">
                  <span>
                    <b className="font-mono tabular-nums">{gone}</b> cleared
                  </span>
                </Tooltip>
              )}
              <span>of {row.found_pairs}</span>
            </span>
          </span>
        );
      },
    },
    {
      key: "found",
      header: "Taken in",
      title:
        "Pairs this import copied into the vault. Taking custody is not the same as being allowed to keep it — see Admitted.",
      width: "82px",
      align: "right",
      sortable: true,
      value: (row) => row.found_pairs,
      total: (all) => all.reduce((sum, row) => sum + row.found_pairs, 0),
    },
    {
      key: "admitted",
      header: "Admitted",
      title:
        "Accounts from this import that Telegram accepted and that are still in inventory. Counted now, not at import time.",
      width: "88px",
      align: "right",
      sortable: true,
      value: (row) => row.admitted,
      render: (row) => (
        <span className={row.admitted ? "font-semibold text-good" : "text-faint"}>{row.admitted}</span>
      ),
      total: (all) => all.reduce((sum, row) => sum + row.admitted, 0),
    },
    {
      key: "duplicates",
      header: "Already held",
      width: "100px",
      align: "right",
      sortable: true,
      defaultHidden: true,
      value: (row) => row.duplicates_skipped,
      render: (row) => <span className="text-muted">{row.duplicates_skipped}</span>,
    },
    {
      key: "refused",
      header: "Dead",
      title:
        "Numbers from this delivery that turned out to be no good — set aside as dead or banned, whether Telegram refused them or the operator did. Counted now, not at import time.",
      width: "72px",
      align: "right",
      sortable: true,
      value: (row) => row.refused,
      render: (row) => (
        <span className={row.refused ? "font-semibold text-warn" : "text-faint"}>{row.refused}</span>
      ),
      total: (all) => all.reduce((sum, row) => sum + row.refused, 0),
    },
    // The hub column is a desktop's: center imports nothing of its own into the hub.
    ...(onAServer
      ? []
      : [
          {
            key: "hub",
            header: "Hub",
            title:
              "Where the accounts this import added are on their way to the hub: sealed on this computer and sent, then checked there. They stay this computer's accounts.",
            width: "150px",
            value: (row: ImportSummary) => (row.hub ? hubState(row.hub).label : ""),
            render: (row: ImportSummary) => {
              if (!row.hub) return <span className="text-faint">—</span>;
              const state = hubState(row.hub);
              return (
                <span className="inline-flex items-center gap-1.5">
                  <Pill kind="plain" size="sm" value={state.label} tone={state.tone} title={state.hint} />
                  {row.hub.state === "parked" && (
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
            },
          } satisfies Column<ImportSummary>,
        ]),
    {
      key: "duration",
      header: "Took",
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
      id="import-history"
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

