/**
 * Every selling workflow at once — live monitoring & run history.
 *
 * Designed around multi-account parallel selling workflows:
 * - KPI summary strip across live & historical workflows
 * - Instant filtering by status, buyer, or search query
 * - High-clarity live cards with active account spotlight, live stage clock, and outcome metrics
 * - Card or compact table view for finished runs, keeping full console transcripts one click away
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api, type RunCard } from "../../api/client";
import { useSecondClock } from "../../components/clock";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { stopReasonWords } from "../../components/readiness";
import { useToast } from "../../components/toast";
import { Tooltip } from "../../components/tooltip";
import {
  Button,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Flag,
  Page,
  PageFill,
  PageHeader,
  Pill,
  Progress,
  RelativeTime,
  SearchInput,
  Segmented,
  SkeletonTiles,
  cx,
  money,
  plural,
  problemOf,
  selectClass,
  type Tone,
} from "../../components/ui";
import { RecoveryButton } from "./RecoveryPass";
import { LIVE_RUN_STATES, RunConsole, WAITING, label, mmss } from "./RunConsole";
import { runsPollMs } from "./runLife";
import { emergencyStopWords, ordinaryStopWords } from "./stopWords";

const LIVE = LIVE_RUN_STATES;
const HISTORY_VIEW_KEY = "saba.runs.historyView";

const STATE_TONE: Record<string, Tone> = {
  queued: "neutral",
  running: "accent",
  paused: "warn",
  stopping: "warn",
  stopped: "neutral",
  completed: "good",
  failed: "bad",
};

const STATE_LABEL: Record<string, string> = {
  queued: "Waiting for worker",
  running: "Running",
  paused: "Paused",
  stopping: "Stopping after account",
  stopped: "Stopped",
  completed: "Finished",
  failed: "Failed",
};

type StatusFilter = "all" | "live" | "finished" | "failed";
type HistoryLayout = "cards" | "table";

function readHistoryLayout(): HistoryLayout {
  try {
    return localStorage.getItem(HISTORY_VIEW_KEY) === "table" ? "table" : "cards";
  } catch {
    return "cards";
  }
}

function writeHistoryLayout(layout: HistoryLayout): void {
  try {
    localStorage.setItem(HISTORY_VIEW_KEY, layout);
  } catch {
    // Ignore storage quota issues.
  }
}

function ending(run: RunCard): string | null {
  if (LIVE.has(run.state)) return null;
  return stopReasonWords(run.stop_reason);
}

/** Live elapsed timer at the current stage, isolated so the rest of the board stays calm. */
function HeldFor({ since }: { since: string }) {
  const now = useSecondClock();
  return <>{mmss(now - Date.parse(since))}</>;
}

function KpiTile({
  label: tileLabel,
  value,
  sub,
  tone = "neutral",
  highlight = false,
  icon,
}: {
  label: string;
  value: string;
  sub: string;
  tone?: "neutral" | "accent" | "good" | "bad";
  highlight?: boolean;
  icon: React.ReactNode;
}) {
  const bar =
    tone === "accent"
      ? "bg-accent"
      : tone === "good"
        ? "bg-good"
        : tone === "bad"
          ? "bg-bad"
          : "bg-line";
  const valueClass =
    tone === "accent"
      ? "text-accent"
      : tone === "good"
        ? "text-good"
        : tone === "bad"
          ? "text-bad"
          : "text-ink";

  return (
    <div
      className={cx(
        "panel flex min-w-0 flex-col overflow-hidden",
        highlight && "border-accent-line",
      )}
    >
      <div className={cx("h-[2px] w-full shrink-0", bar)} />
      <div className="flex flex-1 flex-col justify-between gap-1.5 px-3.5 py-2.5">
        <div className="flex items-center justify-between gap-2 text-xs text-muted">
          <span className="truncate font-medium">{tileLabel}</span>
          <span className="shrink-0 text-faint">{icon}</span>
        </div>
        <div className={cx("font-mono text-2xl font-semibold tabular-nums leading-tight", valueClass)}>
          {value}
        </div>
        <p className="truncate text-xs text-faint">{sub}</p>
      </div>
    </div>
  );
}

function RunTile({
  run,
  onOpen,
  onStop,
  onEmergencyStop,
  stopping,
}: {
  run: RunCard;
  onOpen: () => void;
  onStop?: () => void;
  onEmergencyStop?: () => void;
  stopping: boolean;
}) {
  const live = LIVE.has(run.state);
  const current = live ? run.current : null;
  const waiting = current?.stage ? WAITING.has(current.stage) : false;
  const total = Math.max(run.candidate_count, run.offered, run.done);
  const pct = total > 0 ? Math.min(100, Math.round((run.done / total) * 100)) : 0;

  const topBarClass = live
    ? "bg-accent"
    : run.state === "failed"
      ? "bg-bad"
      : run.state === "completed"
        ? "bg-good"
        : "bg-line";

  return (
    <section
      className={cx(
        "panel flex min-w-0 flex-col overflow-hidden",
        live && "border-accent-line",
      )}
    >
      <div className={cx("h-[2px] w-full shrink-0", topBarClass)} />

      <div className="flex flex-1 flex-col gap-3 p-3.5">
        {/* ---- Header: buyer, run id, connected seller account, state ---- */}
        <div className="flex min-w-0 items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
            <div className="flex min-w-0 flex-wrap items-center gap-1.5">
              {live && run.state === "running" ? (
                <Icon.Spinner size={13} {...ICON} className="shrink-0 animate-spin text-accent" />
              ) : (
                <Icon.Buyers size={13} {...ICON} className="shrink-0 text-faint" />
              )}
              <h2 className="truncate text-base font-semibold text-ink">
                {run.display_name ?? run.buyer}
              </h2>
              <span className="rounded-control border border-line bg-sunken px-1.5 py-px font-mono text-2xs tabular-nums text-muted">
                #{run.id}
              </span>
              {run.dry_run && (
                <Pill
                  value="rehearsal"
                  kind="plain"
                  tone="neutral"
                  size="sm"
                  title="A dry run — the number and the login code are never sent."
                />
              )}
            </div>
            <Tooltip tip={run.seller_phone ?? undefined}>
              <p className="mt-1 truncate text-xs text-muted">
                {run.seller_label || run.seller_phone ? (
                  <>via {run.seller_label ?? run.seller_phone}</>
                ) : (
                  <span className="text-faint">no connected account recorded</span>
                )}
              </p>
            </Tooltip>
          </div>
          <Pill
            value={STATE_LABEL[run.state] ?? run.state}
            kind="plain"
            tone={STATE_TONE[run.state] ?? "neutral"}
            dot={run.state === "running"}
            size="sm"
          />
        </div>

        {/* ---- Progress ---- */}
        <div className="space-y-1.5">
          <div className="flex items-baseline justify-between gap-2 text-xs">
            <span className="tabular-nums text-muted">
              <span className="font-semibold text-ink">{run.done}</span> of {total} processed
              <span className="ml-1.5 text-faint">· {run.offered} sent</span>
            </span>
            <span className="font-mono font-semibold tabular-nums text-ink">{pct}%</span>
          </div>
          <Progress
            value={run.done}
            max={total}
            tone={run.state === "failed" ? "bad" : live ? "accent" : "good"}
          />
        </div>

        {/* ---- Active account spotlight / Ending summary ---- */}
        {current ? (
          <div className="rounded-control border border-line bg-sunken px-3 py-2">
            <div className="flex min-w-0 items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                <Flag iso={current.country_iso} size={16} />
                <span className="truncate font-mono text-sm font-medium text-ink">
                  {current.phone_masked}
                </span>
              </div>
              {current.stage_at && (
                <Tooltip tip="How long this account has been at the current step" focusable>
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-control border border-line bg-surface px-1.5 py-0.5 font-mono text-2xs tabular-nums text-muted">
                    <Icon.Clock size={10} {...ICON} />
                    <HeldFor since={current.stage_at} />
                  </span>
                </Tooltip>
              )}
            </div>
            <p className={cx("mt-1.5 truncate text-xs", waiting ? "font-medium text-warn" : "text-muted")}>
              {label(current.stage)}
            </p>
          </div>
        ) : (
          <div className="rounded-control border border-dashed border-line bg-sunken px-3 py-2 text-xs text-faint">
            {live
              ? "Waiting for worker to pick up the first account."
              : (ending(run) ?? "Completed all queued accounts.")}
          </div>
        )}

        {/* ---- Outcome stats ---- */}
        <dl className="grid grid-cols-3 divide-x divide-line rounded-control border border-line bg-sunken text-xs">
          <div className="px-2.5 py-1.5">
            <dt className="text-2xs text-faint">Booked</dt>
            <dd className="mt-0.5 flex flex-wrap items-baseline gap-1 font-mono tabular-nums font-semibold text-ink">
              <span>{run.booked}</span>
              {run.booked_cents > 0 && (
                <span className="text-2xs font-medium text-good">{money(run.booked_cents)}</span>
              )}
            </dd>
          </div>
          <div className="px-2.5 py-1.5">
            <dt className="text-2xs text-faint">Already sent</dt>
            <dd className="mt-0.5 font-mono tabular-nums font-semibold text-ink">{run.duplicate}</dd>
          </div>
          <div className="px-2.5 py-1.5">
            <dt className="text-2xs text-faint">Failed</dt>
            <dd
              className={cx(
                "mt-0.5 font-mono tabular-nums font-semibold",
                run.failed > 0 ? "text-bad" : "text-ink",
              )}
            >
              {run.failed}
            </dd>
          </div>
        </dl>

        {/* ---- Footer controls ---- */}
        <div className="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2.5">
          <span className="truncate text-xs text-faint">
            {run.ended_at ? (
              <>
                ended <RelativeTime value={run.ended_at} />
              </>
            ) : (
              <>
                started <RelativeTime value={run.started_at} />
              </>
            )}
          </span>
          <div className="flex shrink-0 items-center gap-1.5">
            {live && onStop && (
              <>
                <Button size="sm" loading={stopping} onClick={onStop} title={ordinaryStopWords(run).tip}>
                  Stop
                </Button>
                {onEmergencyStop && (
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={onEmergencyStop}
                    title={
                      run.sign_out_at_end
                        ? "Stops now; what the buyer received stays held and signed in"
                        : "Stops now; numbers not yet handed over go back in stock"
                    }
                  >
                    Emergency stop
                  </Button>
                )}
              </>
            )}
            <Button size="sm" variant={live ? "primary" : "secondary"} onClick={onOpen}>
              <Icon.Scan size={12} {...ICON} />
              Console
            </Button>
          </div>
        </div>
      </div>
    </section>
  );
}

function PastRunsTable({
  runs,
  onOpen,
}: {
  runs: RunCard[];
  onOpen: (id: number) => void;
}) {
  return (
    <div className="panel overflow-hidden">
      <div className="table-scroll">
        <table className="w-full min-w-[760px] border-collapse text-left text-sm">
          <thead className="thead border-b border-line bg-sunken text-xs font-medium text-muted">
            <tr>
              <th className="px-3.5 py-2">Run</th>
              <th className="px-3.5 py-2">Buyer & account</th>
              <th className="px-3.5 py-2">State</th>
              <th className="px-3.5 py-2">Progress</th>
              <th className="px-3.5 py-2 text-right">Booked</th>
              <th className="px-3.5 py-2 text-right">Skipped / Failed</th>
              <th className="px-3.5 py-2">Ended</th>
              <th className="px-3.5 py-2 text-right">Transcript</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {runs.map((run) => {
              const total = Math.max(run.candidate_count, run.offered, run.done);
              return (
                <tr
                  key={run.id}
                  onClick={() => onOpen(run.id)}
                  className="row-hover cursor-pointer"
                >
                  <td className="whitespace-nowrap px-3.5 py-2.5 font-mono text-xs text-muted">
                    #{run.id}
                  </td>
                  <td className="min-w-[180px] px-3.5 py-2.5">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate font-semibold text-ink">
                        {run.display_name ?? run.buyer}
                      </span>
                      {run.dry_run && (
                        <Pill value="rehearsal" kind="plain" tone="neutral" size="sm" />
                      )}
                    </div>
                    <p className="truncate text-xs text-faint">
                      {run.seller_label || run.seller_phone || "No account recorded"}
                    </p>
                  </td>
                  <td className="whitespace-nowrap px-3.5 py-2.5">
                    <Pill
                      value={STATE_LABEL[run.state] ?? run.state}
                      kind="plain"
                      tone={STATE_TONE[run.state] ?? "neutral"}
                      size="sm"
                    />
                  </td>
                  <td className="whitespace-nowrap px-3.5 py-2.5 font-mono text-xs tabular-nums text-muted">
                    {run.done}/{total}
                    {ending(run) && (
                      <span className="ml-2 font-sans text-faint">· {ending(run)}</span>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-3.5 py-2.5 text-right font-mono tabular-nums">
                    <span className="font-semibold text-ink">{run.booked}</span>
                    {run.booked_cents > 0 && (
                      <span className="ml-1.5 text-xs text-good">{money(run.booked_cents)}</span>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-3.5 py-2.5 text-right font-mono text-xs tabular-nums">
                    <span className="text-muted">{run.duplicate} dup</span>
                    <span className="mx-1 text-faint">/</span>
                    <span className={run.failed > 0 ? "font-semibold text-bad" : "text-muted"}>
                      {run.failed} fail
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-3.5 py-2.5 text-xs text-faint">
                    {run.ended_at ? <RelativeTime value={run.ended_at} /> : "—"}
                  </td>
                  <td
                    className="whitespace-nowrap px-3.5 py-2.5 text-right"
                    onClick={(event) => event.stopPropagation()}
                  >
                    <Button size="sm" variant="ghost" onClick={() => onOpen(run.id)}>
                      <Icon.Scan size={12} {...ICON} />
                      Open
                    </Button>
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

export function RunsPage() {
  const toast = useToast();
  const queryClient = useQueryClient();

  const [params, setParams] = useSearchParams();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [buyerFilter, setBuyerFilter] = useState<string>("all");
  const [search, setSearch] = useState<string>("");
  const [historyLayout, setHistoryLayout] = useState<HistoryLayout>(readHistoryLayout);
  const [haltRunId, setHaltRunId] = useState<number | null>(null);

  const openId = params.get("run") ? Number(params.get("run")) : null;
  const openConsole = (id: number | null) => {
    const next = new URLSearchParams(params);
    if (id === null) next.delete("run");
    else next.set("run", String(id));
    setParams(next, { replace: true });
  };

  const changeLayout = (next: HistoryLayout) => {
    setHistoryLayout(next);
    writeHistoryLayout(next);
  };

  const board = useQuery({
    queryKey: ["runs", "board"],
    queryFn: () => api.runsBoard(36),
    refetchInterval: (query) => runsPollMs(query.state.data ?? [], 2500),
  });

  const stop = useMutation({
    mutationFn: (id: number) => api.stopRun(id),
    onSuccess: (_run, id) => {
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      const words = ordinaryStopWords(board.data?.find((entry) => entry.id === id));
      toast.success(words.toastTitle, words.toastBody);
    },
    onError: (error) => toast.error("Could not stop it", problemOf(error)?.detail),
  });

  const emergencyStop = useMutation({
    mutationFn: (id: number) => api.emergencyStopRun(id),
    onSuccess: (_run, id) => {
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      setHaltRunId(null);
      const words = emergencyStopWords(board.data?.find((entry) => entry.id === id));
      toast.info(words.toastTitle, words.toastBody);
    },
    onError: (error) => toast.error("Could not emergency stop", problemOf(error)?.detail),
  });

  const runs = useMemo(() => board.data ?? [], [board.data]);
  const live = useMemo(() => runs.filter((run) => LIVE.has(run.state)), [runs]);
  const past = useMemo(() => runs.filter((run) => !LIVE.has(run.state)), [runs]);

  const buyerOptions = useMemo(() => {
    const map = new Map<string, string>();
    for (const run of runs) {
      map.set(run.buyer, run.display_name ?? run.buyer);
    }
    return [...map.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  }, [runs]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return runs.filter((run) => {
      const isLive = LIVE.has(run.state);
      if (statusFilter === "live" && !isLive) return false;
      if (statusFilter === "finished" && (isLive || run.state === "failed")) return false;
      if (statusFilter === "failed" && run.state !== "failed" && run.failed === 0) return false;
      if (buyerFilter !== "all" && run.buyer !== buyerFilter) return false;
      if (q) {
        const hay = `${run.id} ${run.buyer} ${run.display_name ?? ""} ${run.seller_label ?? ""} ${run.seller_phone ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [runs, statusFilter, buyerFilter, search]);

  const filteredLive = filtered.filter((run) => LIVE.has(run.state));
  const filteredPast = filtered.filter((run) => !LIVE.has(run.state));

  /* ---- Aggregate KPI metrics ---- */
  const inFlight = live.reduce((sum, run) => sum + Math.max(run.candidate_count - run.done, 0), 0);
  const liveRevenue = live.reduce((sum, run) => sum + run.booked_cents, 0);
  const totalCandidates = runs.reduce((sum, run) => sum + Math.max(run.candidate_count, run.done), 0);
  const totalDone = runs.reduce((sum, run) => sum + run.done, 0);
  const totalBooked = runs.reduce((sum, run) => sum + run.booked, 0);
  const totalBookedCents = runs.reduce((sum, run) => sum + run.booked_cents, 0);
  const totalDuplicate = runs.reduce((sum, run) => sum + run.duplicate, 0);
  const totalFailed = runs.reduce((sum, run) => sum + run.failed, 0);
  const failedRunsCount = runs.filter((run) => run.state === "failed" || run.failed > 0).length;
  const overallPct = totalCandidates > 0 ? Math.min(100, Math.round((totalDone / totalCandidates) * 100)) : 0;

  const grid = "grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4";
  const hasFilters = statusFilter !== "all" || buyerFilter !== "all" || search.trim() !== "";

  return (
    <Page>
      <PageHeader
        title="Live runs"
        lead={
          live.length > 0 ? (
            <span className="hidden items-center gap-1.5 text-sm text-muted sm:inline-flex">
              <span className="h-2 w-2 rounded-full bg-accent" />
              {plural(live.length, "workflow")} active · {inFlight} remaining
              {liveRevenue > 0 && <span className="font-medium text-good">· {money(liveRevenue)} booked</span>}
            </span>
          ) : (
            <span className="hidden text-sm text-faint sm:inline">
              Monitor parallel runs and review completed buyer sessions
            </span>
          )
        }
        actions={
          <>
            <RecoveryButton />
            <Button onClick={() => board.refetch()} disabled={board.isFetching}>
              <Icon.Refresh
                size={12}
                {...ICON}
                className={board.isFetching ? "animate-spin" : undefined}
              />
              Refresh
            </Button>
          </>
        }
      />

      <PageFill flush className="scroll-area flex-1">
        <div className="min-h-full space-y-4 p-3 sm:p-4">
          {board.isError ? (
            <ErrorState error={board.error} onRetry={() => board.refetch()} />
          ) : board.isLoading ? (
            <SkeletonTiles count={4} />
          ) : runs.length === 0 ? (
            <EmptyState
              icon={<Icon.Sell size={18} {...ICON} />}
              title="No selling workflow has run yet"
              hint="Select accounts on Inventory and press Sell; each run appears live here."
            />
          ) : (
            <>
              {/* ---- KPI Strip ---- */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
                <KpiTile
                  label="Active workflows"
                  value={String(live.length)}
                  sub={
                    live.length > 0
                      ? `${inFlight.toLocaleString()} account${inFlight === 1 ? "" : "s"} in flight`
                      : "All workflows idle"
                  }
                  tone={live.length > 0 ? "accent" : "neutral"}
                  highlight={live.length > 0}
                  icon={<Icon.LiveRun size={14} {...ICON} />}
                />
                <KpiTile
                  label="Processed"
                  value={`${totalDone.toLocaleString()} / ${totalCandidates.toLocaleString()}`}
                  sub={`${overallPct}% complete across ${plural(runs.length, "run")}`}
                  icon={<Icon.ListChecks size={14} {...ICON} />}
                />
                <KpiTile
                  label="Booked revenue"
                  value={money(totalBookedCents)}
                  sub={`${plural(totalBooked, "account")} booked${liveRevenue > 0 ? ` · ${money(liveRevenue)} live` : ""}`}
                  tone={totalBookedCents > 0 ? "good" : "neutral"}
                  icon={<Icon.Money size={14} {...ICON} />}
                />
                <KpiTile
                  label="Already sent"
                  value={totalDuplicate.toLocaleString()}
                  sub="Skipped duplicates across buyers"
                  icon={<Icon.Layers size={14} {...ICON} />}
                />
                <KpiTile
                  label="Failed"
                  value={totalFailed.toLocaleString()}
                  sub={
                    failedRunsCount > 0
                      ? `Across ${plural(failedRunsCount, "run")}`
                      : "Zero run errors"
                  }
                  tone={totalFailed > 0 ? "bad" : "neutral"}
                  icon={<Icon.Alert size={14} {...ICON} />}
                />
              </div>

              {/* ---- Filter & View Toolbar ---- */}
              <div className="panel flex flex-wrap items-center gap-2.5 px-3 py-2">
                <div className="scroll-x max-w-full overflow-x-auto">
                  <Segmented
                    size="sm"
                    ariaLabel="Filter runs by status"
                    value={statusFilter}
                    onChange={(next) => setStatusFilter(next as StatusFilter)}
                    options={[
                      { value: "all", label: "All", count: runs.length },
                      { value: "live", label: "Live", count: live.length, tone: "accent" },
                      {
                        value: "finished",
                        label: "Finished",
                        count: past.filter((r) => r.state !== "failed").length,
                        tone: "good",
                      },
                      {
                        value: "failed",
                        label: "With errors",
                        count: failedRunsCount,
                        tone: failedRunsCount > 0 ? "bad" : "neutral",
                      },
                    ]}
                  />
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label="Filter by buyer"
                    value={buyerFilter}
                    onChange={(event) => setBuyerFilter(event.target.value)}
                    className={cx(selectClass, "h-[28px] w-full text-xs sm:w-[168px]")}
                  >
                    <option value="all">All buyers</option>
                    {buyerOptions.map(([key, name]) => (
                      <option key={key} value={key}>
                        {name}
                      </option>
                    ))}
                  </select>

                  <SearchInput
                    value={search}
                    onChange={setSearch}
                    placeholder="Filter buyer, account or #id…"
                    className="w-full sm:w-[220px]"
                  />

                  {hasFilters && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setStatusFilter("all");
                        setBuyerFilter("all");
                        setSearch("");
                      }}
                    >
                      <Icon.FunnelX size={12} {...ICON} />
                      Reset
                    </Button>
                  )}
                </div>

                <div className="ml-auto flex items-center gap-2">
                  <Segmented
                    size="sm"
                    ariaLabel="History layout"
                    value={historyLayout}
                    onChange={(next) => changeLayout(next as HistoryLayout)}
                    options={[
                      { value: "cards", label: "Cards" },
                      { value: "table", label: "Table" },
                    ]}
                  />
                </div>
              </div>

              {/* ---- Filtered Empty ---- */}
              {filtered.length === 0 ? (
                <EmptyState
                  compact
                  icon={<Icon.Search size={18} {...ICON} />}
                  title="No runs match these filters"
                  hint="Change the status tab, buyer selection, or search query."
                  action={
                    <Button
                      size="sm"
                      onClick={() => {
                        setStatusFilter("all");
                        setBuyerFilter("all");
                        setSearch("");
                      }}
                    >
                      Clear filters
                    </Button>
                  }
                />
              ) : (
                <div className="space-y-4">
                  {/* ---- Live Workflows ---- */}
                  {(statusFilter === "all" || statusFilter === "live") && (
                    <section className="space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
                          <span
                            className={cx(
                              "h-2 w-2 rounded-full",
                              filteredLive.length > 0 ? "bg-accent" : "bg-line-strong",
                            )}
                          />
                          Live right now
                          <span className="font-mono text-xs font-normal text-faint">
                            ({filteredLive.length})
                          </span>
                        </h2>
                      </div>
                      {filteredLive.length > 0 ? (
                        <div className={grid}>
                          {filteredLive.map((run) => (
                            <RunTile
                              key={run.id}
                              run={run}
                              onOpen={() => openConsole(run.id)}
                              onStop={() => stop.mutate(run.id)}
                              onEmergencyStop={() => setHaltRunId(run.id)}
                              stopping={stop.isPending && stop.variables === run.id}
                            />
                          ))}
                        </div>
                      ) : (
                        <EmptyState
                          compact
                          icon={<Icon.Pending size={16} {...ICON} />}
                          title="Nothing is selling right now"
                          hint="Start a run from Inventory and watch its progress live here."
                        />
                      )}
                    </section>
                  )}

                  {/* ---- Finished / Earlier Workflows ---- */}
                  {filteredPast.length > 0 && statusFilter !== "live" && (
                    <section className="space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <h2 className="text-sm font-semibold text-muted">
                          Earlier runs
                          <span className="ml-1.5 font-mono text-xs font-normal text-faint">
                            ({filteredPast.length})
                          </span>
                        </h2>
                      </div>
                      {historyLayout === "table" ? (
                        <PastRunsTable runs={filteredPast} onOpen={openConsole} />
                      ) : (
                        <div className={grid}>
                          {filteredPast.map((run) => (
                            <RunTile
                              key={run.id}
                              run={run}
                              onOpen={() => openConsole(run.id)}
                              stopping={false}
                            />
                          ))}
                        </div>
                      )}
                    </section>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </PageFill>

      {openId !== null && !Number.isNaN(openId) && (
        <RunConsole
          runId={openId}
          onClose={() => openConsole(null)}
          onMinimize={() => openConsole(null)}
        />
      )}

      {haltRunId !== null &&
        (() => {
          const words = emergencyStopWords(runs.find((entry) => entry.id === haltRunId));
          return (
            <ConfirmDialog
              title={words.title}
              tone="danger"
              confirmLabel={words.confirm}
              cancelLabel={words.cancel}
              loading={emergencyStop.isPending}
              onConfirm={() => emergencyStop.mutate(haltRunId)}
              onCancel={() => setHaltRunId(null)}
              body={
                <div className="space-y-1.5">
                  {words.lines.map((line) => (
                    <p key={line}>{line}</p>
                  ))}
                </div>
              }
            />
          );
        })()}
    </Page>
  );
}
