/**
 * Lanes — how much of each kind of work is running, and what is holding the rest back.
 *
 * The queue used to have one door. An import ran alone and a selling run held the whole
 * batch window, so the two could not overlap in either direction — and nothing on any screen
 * said so. The operator saw *"Import started"* and *"Dry run started"* and then two spinners,
 * one of which was going to sit still for as long as the other took.
 *
 * **D74** gives each kind of work its own lane. This is the screen that makes that legible,
 * and it is built around one question the old Scheduled-work tab could not answer: *is this
 * lane idle because there is nothing to do, or because something is in its way?* Those look
 * identical from a task count and need opposite reactions, so the difference is the point of
 * every column here:
 *
 * * **the bar and `n / w`** — how full the lane is, against the width it may use *now*. When
 *   the balancer has narrowed it, the width it was configured with is struck through beside
 *   it rather than hidden, because a lane quietly running at half is the thing this panel
 *   exists to stop.
 * * **Queued** is work due now. **Later** is work deliberately not due yet — a deferred
 *   retry, a flood wait being sat out — and they are separate columns because a lane with
 *   fifty of the second is idle *correctly*.
 * * **Done/h** is the only figure here that is not instantaneous, and it is what separates
 *   *busy* from *moving*: four slots all stuck on a dead exit look exactly like four slots
 *   working, until this column reads zero.
 * * **the note** is the balancer in words — *all 2 connected accounts are mid-run*,
 *   *narrowed to 1 of 4 — Telegram asked for 517s; takes a slot back in 41s*.
 */

import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { api } from "../../api/client";
import type { LaneRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { Banner, ErrorState, Loading, Panel, Pill, Progress, cx, plural } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { DeadTasksPanel } from "./DeadTasks";

/** How full a lane is, as a tone. Full is not a warning — it is a lane doing its job. */
function toneOf(row: LaneRow): "accent" | "good" | "warn" {
  if (row.note) return "warn";
  return row.running > 0 ? "accent" : "good";
}

const COLUMNS: Column<LaneRow>[] = [
  {
    key: "lane",
    header: "Lane",
    grow: true,
    value: (row) => row.label,
    render: (row) => {
      const kinds = Object.entries(row.running_kinds);
      return (
        <span className="block min-w-0">
          <span className="flex items-center gap-1.5">
            <Tooltip tip={row.description} focusable>
              <span className="cursor-help font-medium text-ink">{row.label}</span>
            </Tooltip>
            {row.exclusive && (
              <Pill kind="plain" value="alone" tone="neutral" size="sm" title="Waits for every other lane to empty, then runs alone" />
            )}
          </span>
          {kinds.length > 0 && (
            <span className="mt-0.5 block font-mono text-xs text-muted">
              {kinds.map(([kind, count]) => `${kind}${count > 1 ? ` ×${count}` : ""}`).join(" · ")}
            </span>
          )}
          {row.note && <span className="mt-0.5 block text-xs text-warn">{row.note}</span>}
        </span>
      );
    },
  },
  {
    key: "flight",
    header: "In flight",
    width: "140px",
    value: (row) => row.running,
    render: (row) => (
      <span className="block">
        <Progress value={row.running} max={Math.max(1, row.width)} tone={toneOf(row)} />
        <span className="mt-1 block font-mono text-xs text-muted">
          {row.running} / {row.width}
        </span>
      </span>
    ),
  },
  {
    key: "queued",
    header: "Queued",
    width: "72px",
    align: "right",
    value: (row) => row.queued,
    render: (row) => <span className={cx("font-mono", row.queued > 0 ? "text-ink" : "text-faint")}>{row.queued}</span>,
  },
  {
    key: "later",
    header: "Later",
    width: "64px",
    align: "right",
    value: (row) => row.scheduled_later,
    render: (row) => <span className="font-mono text-faint">{row.scheduled_later || "—"}</span>,
  },
  {
    key: "done",
    header: "Done/h",
    width: "72px",
    align: "right",
    value: (row) => row.done_last_hour,
    render: (row) => (
      <span className={cx("font-mono", row.done_last_hour > 0 ? "text-ink" : "text-faint")}>{row.done_last_hour}</span>
    ),
  },
  {
    key: "width",
    header: "Width",
    width: "72px",
    align: "right",
    value: (row) => row.width,
    render: (row) => {
      const narrowed = row.width < row.configured;
      return (
        <Tooltip tip={narrowed ? `Set to ${row.configured}, running at ${row.width}` : "Change it on Site Settings"}>
          <Link
            to={`/settings?tab=site#${row.setting}`}
            className={cx("font-mono hover:underline", narrowed ? "text-warn" : "text-muted")}
          >
            {narrowed && <s className="mr-1 text-faint">{row.configured}</s>}
            {row.width}
          </Link>
        </Tooltip>
      );
    },
  },
];

export function LanesTab() {
  // Two and a half seconds, the same pace as the runs board: fast enough that starting a run
  // and watching its lane fill reads as one action, slow enough to be one small query.
  const lanes = useQuery({ queryKey: ["lanes"], queryFn: api.lanes, refetchInterval: 2_500 });

  if (lanes.isLoading) return <Loading label="Reading the queue" />;
  if (lanes.error) return <ErrorState error={lanes.error} onRetry={() => lanes.refetch()} />;

  const data = lanes.data;
  if (!data) return null;

  const busy = data.lanes.filter((row) => row.running > 0).length;
  const held = data.lanes.filter((row) => row.note).length;
  const waiting = data.lanes.reduce((total, row) => total + row.queued, 0);

  return (
    <div className="flex flex-col gap-3">
      {!data.worker_running && (
        // Without this line the panel below is a lie of omission: every lane reads idle,
        // every queue reads deep, and nothing distinguishes that from a quiet afternoon.
        <Banner tone="bad" icon={<Icon.Alert size={12} {...ICON} />}>
          The worker is not running: nothing starts, and queued work waits safely
        </Banner>
      )}

      <Panel
        title="Lanes"
        icon={<Icon.Activity size={13} {...ICON} />}
        hint="Each kind of work has its own slots, so one never waits on another"
        flush
        bodyClassName="p-0"
        footer={
          held > 0
            ? `${plural(held, "lane")} narrower than set; the reason is on the row`
            : `${busy} of ${data.lanes.length} working${waiting ? ` · ${waiting} waiting for a slot` : ""}`
        }
      >
        <DataTable id="lanes" rows={data.lanes} columns={COLUMNS} getKey={(row) => row.name} dense searchable={false} />
      </Panel>

      {/* Where the bell's "background work gave up" sends you (`/settings?tab=lanes`). */}
      <DeadTasksPanel />

      <p className="text-sm text-muted">
        {data.sellers.connected === 0 ? (
          <>
            No connected Telegram account, so a run is refused by name.{" "}
            <Link className="text-accent hover:underline" to="/profile">
              Connect one
            </Link>
          </>
        ) : (
          <>
            Sell lane: <span className="font-mono text-ink">{data.sellers.free}</span> free of{" "}
            {plural(data.sellers.connected, "connected account")}
            {data.sellers.busy > 0 ? `, ${data.sellers.busy} mid-run` : ""}
          </>
        )}
      </p>
    </div>
  );
}
