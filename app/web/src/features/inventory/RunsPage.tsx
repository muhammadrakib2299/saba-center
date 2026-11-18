/**
 * Every selling workflow at once.
 *
 * Runs used to be singular, and the one screen that showed one was a modal you opened from a
 * row. Since §148 they overlap — one run per connected Telegram account — so twenty German
 * numbers can go through one account while thirty Venezuelan go through another, and the
 * question stopped being *"how is the run going"*. It became *"how are the three going"*,
 * which a modal cannot answer: you can only have one open, and opening the second closes the
 * first.
 *
 * So: one card per workflow, side by side. Each card answers the four things an operator
 * actually leans in to check —
 *
 *     who it is selling to      the buyer, and through which of our accounts
 *     how far it has got        offered / done, against the number ticked
 *     what it is doing now      the account in flight and the buyer's own step
 *     what it has earned        booked sales and their money
 *
 * — and carries the two controls that matter: open the console, stop the run.
 *
 * **Nothing here is a spinner standing in for a stage** (**D44**). The *Now* line prints the
 * step the dialogue published as it walked the buyer's script, with the clock since it got
 * there, because a run held for nine minutes at *waiting for the buyer to ask* and one that
 * arrived a second ago are the same card without it — and the first is the one worth looking at.
 *
 * Finished runs stay on the board underneath. §121 took the run list off Inventory and the
 * note it left behind said what that cost: no way back into a console you had closed. A board
 * that empties the moment the last run ends would cost the same thing again.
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
  SkeletonTiles,
  cx,
  money,
  plural,
  problemOf,
  type Tone,
} from "../../components/ui";
import { RecoveryButton } from "./RecoveryPass";
import { LIVE_RUN_STATES, RunConsole, WAITING, label, mmss } from "./RunConsole";
import { emergencyStopWords, ordinaryStopWords } from "./stopWords";
import { runsPollMs } from "./runLife";
import { Tooltip } from "../../components/tooltip";

/** Re-exported from the console, which is where it lives now: the console needs it too, and
 *  it already imports *from* there — the other direction would be a cycle. */
const LIVE = LIVE_RUN_STATES;

const STATE_TONE: Record<string, Tone> = {
  queued: "neutral",
  running: "accent",
  paused: "warn",
  stopping: "warn",
  stopped: "neutral",
  completed: "good",
  failed: "bad",
};

/** The run's state in the operator's words. `stopping` is the one worth spelling out: it does
 *  not mean *stopped*, it means the current account will finish first. */
const STATE_LABEL: Record<string, string> = {
  queued: "Waiting for a worker",
  running: "Running",
  paused: "Paused",
  stopping: "Stopping after this account",
  stopped: "Stopped",
  completed: "Finished",
  failed: "Failed",
};

/** Why a run ended, when that is not simply "it got to the end". The words are shared with the
 *  console, so the board and the panel behind it cannot describe one run two ways. */
function ending(run: RunCard): string | null {
  if (LIVE.has(run.state)) return null;
  return stopReasonWords(run.stop_reason);
}

/* ------------------------------------------------------------------ one card */

/** How long a run has been at its step, ticking. The one part of a card that moves every
 *  second, so it alone asks the shared clock: a page-wide one-second ticker used to drive it,
 *  and re-rendered the whole board every second — the open console with it, every stop and
 *  every bubble on the phone (§271). */
function HeldFor({ since }: { since: string }) {
  const now = useSecondClock();
  return <>{mmss(now - Date.parse(since))}</>;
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
  /** Only a live run can be stopped; a finished tile is not given one. */
  onStop?: () => void;
  onEmergencyStop?: () => void;
  stopping: boolean;
}) {
  const live = LIVE.has(run.state);
  const current = live ? run.current : null;
  // Held on the buyer rather than doing something — the distinction the console draws, drawn
  // the same way here so a stalled workflow reads stalled on both screens.
  const waiting = current?.stage ? WAITING.has(current.stage) : false;

  /* The bar counts what has *come back*, not what was sent. `offered` runs ahead of `done` on
     a live run — the last account is mid-conversation when the counter says it went out — and
     a bar built on it reads complete while the buyer is still typing. Both numbers are shown;
     only one of them fills the bar. */
  const total = Math.max(run.candidate_count, run.offered, run.done);

  return (
    <section
      className={cx(
        "panel flex min-w-0 flex-col gap-2.5 p-3",
        live && "ring-1 ring-accent-line",
      )}
    >
      {/* ---- who, and through what ---------------------------------------- */}
      <div className="flex min-w-0 items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex min-w-0 items-center gap-1.5">
            {live && run.state === "running" ? (
              <Icon.Spinner size={12} {...ICON} className="shrink-0 animate-spin text-accent" />
            ) : (
              <Icon.Buyers size={12} {...ICON} className="shrink-0 text-faint" />
            )}
            <h2 className="truncate text-base font-semibold text-ink">
              {run.display_name ?? run.buyer}
            </h2>
            {run.dry_run && (
              <Pill value="rehearsal" kind="plain" tone="neutral" size="sm" title="A dry run — the number and the login code are never sent." />
            )}
            {run.started_by === "auto-sell" && (
              <Pill
                value="auto-sell"
                kind="plain"
                tone="neutral"
                size="sm"
                title="Started by Auto-sell (App settings → Selling). Stopping it pauses Auto-sell for this buyer until you press Resume there."
              />
            )}
          </div>
          {/* The one fact that tells two live runs apart: same buyer, same minute, different
              connected account. Without it the board is a row of identical cards. */}
          <Tooltip tip={run.seller_phone ?? undefined}>
            <p className="mt-0.5 truncate text-xs text-faint">
              {run.seller_label || run.seller_phone ? (
                <>via {run.seller_label ?? run.seller_phone}</>
              ) : (
                <>no connected account recorded</>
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

      {/* ---- how far ------------------------------------------------------- */}
      <div>
        <Progress
          value={run.done}
          max={total}
          tone={run.state === "failed" ? "bad" : live ? "accent" : "good"}
        />
        <p className="mt-1 flex items-baseline justify-between gap-2 text-xs text-muted">
          <span className="tabular-nums">
            <span className="font-semibold text-ink">{run.done}</span> of {total} done
          </span>
          <span className="tabular-nums text-faint">{run.offered} sent</span>
        </p>
      </div>

      {/* ---- what it is doing this second ---------------------------------- */}
      {current ? (
        <div className="rounded-control border border-line bg-sunken px-2.5 py-2">
          <div className="flex min-w-0 items-center gap-2">
            <Flag iso={current.country_iso} size={16} />
            <span className="truncate font-mono text-sm text-ink">{current.phone_masked}</span>
          </div>
          <p className="mt-1 flex items-baseline justify-between gap-2 text-xs">
            <span className={cx("truncate", waiting ? "text-warn" : "text-muted")}>
              {label(current.stage)}
            </span>
            {current.stage_at && (
              <Tooltip tip="How long it has been at this step" focusable>
                <span
                  className="shrink-0 tabular-nums text-faint"
                >
                  <HeldFor since={current.stage_at} />
                </span>
              </Tooltip>
            )}
          </p>
        </div>
      ) : (
        <div className="rounded-control border border-dashed border-line px-2.5 py-2 text-xs text-faint">
          {live
            ? "Not on an account yet — the worker has not reached the first one."
            : (ending(run) ?? "Ran to the end of the list.")}
        </div>
      )}

      {/* ---- what came of it ------------------------------------------------ */}
      <dl className="grid grid-cols-3 gap-2 text-xs">
        <div>
          <dt className="text-faint">Booked</dt>
          {/* `booked` rather than `sold`: both chat buyers acknowledge a number long before
              they credit it, so a run that handed over sixteen accounts scores `sold = 0`
              for hours. This is what the run *did*. */}
          <dd className="tabular-nums font-semibold text-ink">
            {run.booked}
            {run.booked_cents > 0 && (
              <span className="ml-1 font-normal text-good">{money(run.booked_cents)}</span>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-faint">Already sent</dt>
          <dd className="tabular-nums font-semibold text-ink">{run.duplicate}</dd>
        </div>
        <div>
          <dt className="text-faint">Failed</dt>
          <dd
            className={cx(
              "tabular-nums font-semibold",
              run.failed > 0 ? "text-bad" : "text-ink",
            )}
          >
            {run.failed}
          </dd>
        </div>
      </dl>

      {/* ---- the two controls ----------------------------------------------- */}
      <div className="mt-auto flex items-center justify-between gap-2 border-t border-line pt-2.5">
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
          <Button size="sm" onClick={onOpen}>
            <Icon.Scan size={12} {...ICON} />
            Open
          </Button>
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ the page */

export function RunsPage() {
  const toast = useToast();
  const queryClient = useQueryClient();

  const [params, setParams] = useSearchParams();
  const openId = params.get("run") ? Number(params.get("run")) : null;
  const openConsole = (id: number | null) => {
    const next = new URLSearchParams(params);
    if (id === null) next.delete("run");
    else next.set("run", String(id));
    setParams(next, { replace: true });
  };

  /* One request draws every card. The obvious build — `liveRun` per card — re-sends every
     offer's whole transcript for every run, twice a second, to print one line of text. */
  const board = useQuery({
    queryKey: ["runs", "board"],
    queryFn: () => api.runsBoard(24),
    /* Fast while any run is still moving — a stopped one too, until it has ended: an
       emergency stop marks the row `stopped` at once and the account in the door finishes
       minutes later, which is what the operator is watching for (F13). */
    refetchInterval: (query) => runsPollMs(query.state.data ?? [], 2500),
  });

  const stop = useMutation({
    mutationFn: (id: number) => api.stopRun(id),
    onSuccess: (_run, id) => {
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      // What a stop does to the account in front of the buyer, as the server does it (F4).
      const words = ordinaryStopWords(board.data?.find((entry) => entry.id === id));
      toast.success(words.toastTitle, words.toastBody);
    },
    onError: (error) => toast.error("Could not stop it", problemOf(error)?.detail),
  });

  const [haltRunId, setHaltRunId] = useState<number | null>(null);
  const emergencyStop = useMutation({
    mutationFn: (id: number) => api.emergencyStopRun(id),
    onSuccess: (_run, id) => {
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      setHaltRunId(null);
      /* The console's words, in the run's own mode (`stopWords.ts`): *halted immediately*
         was not what happens to the account in front of the buyer, nor to what the buyer
         has already received on a run that signs out at the end (F1, F13). */
      const words = emergencyStopWords(board.data?.find((entry) => entry.id === id));
      toast.info(words.toastTitle, words.toastBody);
    },
    onError: (error) => toast.error("Could not emergency stop", problemOf(error)?.detail),
  });

  const runs = useMemo(() => board.data ?? [], [board.data]);
  const live = runs.filter((run) => LIVE.has(run.state));
  const past = runs.filter((run) => !LIVE.has(run.state));

  /* The header line: how much is in flight, across every workflow at once. This is the number
     the board exists for — no single console can report it. */
  const inFlight = live.reduce((sum, run) => sum + Math.max(run.candidate_count - run.done, 0), 0);
  const booked = live.reduce((sum, run) => sum + run.booked_cents, 0);

  const grid = "grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4";

  return (
    <Page>
      <PageHeader
        title="Live runs"
        lead={
          live.length > 0 ? (
            <span className="hidden items-center gap-1.5 text-sm text-muted sm:inline-flex">
              <span className="h-1.5 w-1.5 rounded-full bg-accent" />
              {plural(live.length, "workflow")} running · {inFlight} account
              {inFlight === 1 ? "" : "s"} still to go
              {booked > 0 && <span className="text-good">· {money(booked)} booked</span>}
            </span>
          ) : null
        }
        actions={
          <>
            {/* What the last start found in progress, and the pass itself (5c-3). */}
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
        <div className="p-2.5 sm:p-3 md:p-3.5 space-y-3.5 min-h-full">
          {board.isError ? (
            <ErrorState error={board.error} onRetry={() => board.refetch()} />
          ) : board.isLoading ? (
            <SkeletonTiles count={3} />
          ) : runs.length === 0 ? (
            <EmptyState
              icon={<Icon.Sell size={18} {...ICON} />}
              title="No selling workflow has run yet"
              hint="Tick accounts on Inventory and press Sell; each run gets a card here"
            />
          ) : (
            <div className="space-y-4">
              {live.length > 0 && (
                <div className={grid}>
                {live.map((run) => (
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
            )}

            {live.length === 0 && (
              <EmptyState
                compact
                icon={<Icon.Pending size={18} {...ICON} />}
                title="Nothing is selling right now"
                hint="Runs started from Inventory show here"
              />
            )}

            {past.length > 0 && (
              <div>
                <h2 className="mb-2 text-sm font-medium text-muted">
                  Earlier
                </h2>
                <div className={grid}>
                  {past.map((run) => (
                    <RunTile
                      key={run.id}
                      run={run}
                      onOpen={() => openConsole(run.id)}
                      stopping={false}
                    />
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </PageFill>

      {openId !== null && !Number.isNaN(openId) && (
        /* Minimising here just closes it. On this page there is nothing to minimise *to* —
           the board behind the dialog is already the list of everything running, drawn larger
           and with more of it. A dock of pills over a board of cards would be the same runs
           twice. `onStartAnother` is likewise absent: a run starts from a set of ticked
           accounts, and those live on Inventory. */
        <RunConsole runId={openId} onClose={() => openConsole(null)} onMinimize={() => openConsole(null)} />
      )}

      {haltRunId !== null && (() => {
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
