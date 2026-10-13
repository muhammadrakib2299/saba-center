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
import {
  Banner,
  ErrorState,
  Loading,
  Panel,
  Pill,
  Progress,
  cx,
  plural,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

/** How full a lane is, as a tone. Full is not a warning — it is a lane doing its job. */
function toneOf(row: LaneRow): "accent" | "good" | "warn" {
  if (row.note) return "warn";
  return row.running > 0 ? "accent" : "good";
}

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
          The worker is not running — nothing in any lane will start. Everything queued is
          safe; a task is a database row and it is picked up when the worker comes back.
        </Banner>
      )}

      <Panel
        title="Lanes"
        icon={<Icon.Activity size={13} {...ICON} />}
        hint="each kind of work has its own slots, so one never waits on another"
        bodyClassName="p-0"
        footer={
          held > 0
            ? `${held} ${plural(held, "lane")} narrower than configured — the reason is on the row.`
            : `${busy} of ${data.lanes.length} lanes working${waiting ? `, ${waiting} ${plural(waiting, "task")} waiting for a slot` : ""}.`
        }
      >
        <div className="overflow-x-auto scroll-x">
          <table className="w-full min-w-[500px] border-collapse text-sm">
            <thead>
              <tr className="border-b border-line text-xs uppercase tracking-wide text-faint">
                <th className="px-3 py-1.5 text-left font-medium">Lane</th>
                <th className="w-[132px] px-2 py-1.5 text-left font-medium">In flight</th>
                <th className="w-[64px] px-2 py-1.5 text-right font-medium">Queued</th>
                <th className="w-[56px] px-2 py-1.5 text-right font-medium">Later</th>
                <th className="w-[64px] px-2 py-1.5 text-right font-medium">Done/h</th>
                <th className="w-[60px] px-3 py-1.5 text-right font-medium">Width</th>
              </tr>
            </thead>
            <tbody>
              {data.lanes.map((row) => (
                <LaneLine key={row.name} row={row} />
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel
        title="What the sell lane is really bounded by"
        icon={<Icon.Users size={13} {...ICON} />}
        hint="a run needs a connected account nobody else is holding"
      >
        {data.sellers.connected === 0 ? (
          <p className="text-sm text-muted">
            No connected Telegram account.{" "}
            <Link className="text-accent hover:underline" to="/profile">
              Connect one
            </Link>{" "}
            — until then a run is claimed and refused by name rather than held, so it fails
            with a sentence instead of a spinner.
          </p>
        ) : (
          <p className="text-sm text-muted">
            <strong className="text-ink">{data.sellers.free}</strong> of{" "}
            <strong className="text-ink">{data.sellers.connected}</strong>{" "}
            {plural(data.sellers.connected, "connected account")} free to take a run
            {data.sellers.busy > 0 ? `, ${data.sellers.busy} mid-run` : ""}. A wider sell lane
            than this buys nothing: two runs through one account would interleave in the same
            buyer chat.
          </p>
        )}
      </Panel>
    </div>
  );
}

function LaneLine({ row }: { row: LaneRow }) {
  const narrowed = row.width < row.configured;
  const kinds = Object.entries(row.running_kinds);

  return (
    <tr className="border-b border-line/60 align-top last:border-0">
      <td className="px-3 py-2">
        <div className="flex items-center gap-1.5">
          <span className="font-medium text-ink">{row.label}</span>
          {row.exclusive && (
            <Pill
              kind="plain"
              value="alone"
              tone="neutral"
              size="sm"
              title="Waits for every other lane to empty, then runs alone"
            />
          )}
        </div>
        <div className="mt-0.5 text-xs leading-snug text-faint">{row.description}</div>
        {kinds.length > 0 && (
          <div className="mt-1 font-mono text-xs text-muted">
            {kinds.map(([kind, count]) => `${kind}${count > 1 ? ` ×${count}` : ""}`).join(" · ")}
          </div>
        )}
        {row.note && (
          <div className="mt-1 text-xs leading-snug text-warn-ink">{row.note}</div>
        )}
      </td>

      <td className="px-2 py-2">
        <Progress value={row.running} max={Math.max(1, row.width)} tone={toneOf(row)} />
        <div className="mt-1 font-mono text-xs text-muted">
          {row.running} / {row.width}
        </div>
      </td>

      <td className="px-2 py-2 text-right font-mono text-sm">
        <span className={row.queued > 0 ? "text-ink" : "text-faint"}>{row.queued}</span>
      </td>
      <td className="px-2 py-2 text-right font-mono text-sm text-faint">
        {row.scheduled_later || "—"}
      </td>
      <td className="px-2 py-2 text-right font-mono text-sm">
        <span className={row.done_last_hour > 0 ? "text-ink" : "text-faint"}>
          {row.done_last_hour}
        </span>
      </td>

      <td className="px-3 py-2 text-right">
        <Tooltip tip={
            narrowed
              ? `Set to ${row.configured}, running at ${row.width}`
              : `Change this on Site Settings (${row.setting})`
          }>
          <Link
            to={`/settings?tab=site#${row.setting}`}
            className={cx(
              "font-mono text-sm hover:underline",
              narrowed ? "text-warn-ink" : "text-muted",
            )}
          >
            {narrowed && <s className="mr-1 text-faint">{row.configured}</s>}
            {row.width}
          </Link>
        </Tooltip>
      </td>
    </tr>
  );
}
