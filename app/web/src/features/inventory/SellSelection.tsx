/**
 * Sell the accounts the operator ticked.
 *
 * The Sell page starts from a *filter* — pick a country, pick a buyer, take the first N.
 * This starts from a **selection**: the operator has looked at rows and ticked them, and
 * wants those exact numbers sold. Same machinery underneath, so every guard still holds —
 * the buyer's `live_runs_enabled`, the pinned peer, a connected seller account, and a
 * `confirm_token` bound to this exact set of numbers.
 *
 * Nothing here can sign an account out. The run classifies replies; **settlement** is what
 * opens the one-way door, and only on the buyer's own acknowledgement of this number
 * (**D29**) — which is also why the sign-out has to happen at all: the bots will not credit
 * an account while our session is still live on it.
 *
 * Safe mode stays on. A live run opens the door for exactly the accounts confirmed here,
 * one at a time, for as long as each is being sold — the same account-scoped window a
 * hand-sale uses (**D48**) — so what stands between a reviewed dry run and a sale is the
 * buyer's live-runs switch, the token, and one tick here that names the buyer and the count.
 *
 * **One tick, not a typed name** (**D90**, 2026-09-18, the operator: *"firstly user need to
 * type the buyer bot name, this so disturbing … confirm by click a checkbox … simple and
 * fast"*). The typed name was only ever checked here, in the browser; what the server enforces
 * is the buyer's switch and a single-use token over exactly the numbers previewed, and both
 * stand. The tick says what it arms — *Sell 9 accounts to TG-LioN | API*, and that each is
 * signed out on the buyer's receipt — and it is taken back whenever the buyer, the account
 * that speaks or the set of numbers changes, so it can never arm a run it did not describe.
 * The hand sale made the same trade in 2026-08 for the same reason: the first operator to meet
 * a typed phrase typed `RG GET` for `TG GET` — a phrase buys a retry, not care.
 *
 * **One dialog, one deliberate act, no rehearsal step.** This used to be three: a page of
 * explanation with a *Dry run* button beside *Start selling*, then a
 * second modal stacked on top of it that repeated the count, the worth and the warning and
 * asked for the buyer's name. The operator read the same three facts twice and pressed
 * *Start selling* twice, and said the double stop was disturbing the work — which it was,
 * and worse: a warning shown twice is a warning read once. The typed name stays, because it
 * is the guard on the only irreversible thing this app does (**D48**, UI-UX §9), but it now
 * sits in the dialog that already lists what it is guarding, directly above the button it
 * arms.
 *
 * The *Dry run* button went with it. It was never a gate — the server's live blockers are the
 * buyer's `live_runs_enabled` switch and manual settlement, and a rehearsal lifts neither —
 * so it was a third choice on a screen whose whole job is one decision. Dry runs still exist
 * everywhere else they did: the API takes `dry_run`, the console still reads a rehearsal back,
 * and every historical one is unchanged.
 */

import { useEffect, useId, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { api, ApiError, type RunPreview, type Task } from "../../api/client";
import { useSecondClock } from "../../components/clock";
import { countryName } from "../../components/countries";
import { shortReason } from "../../components/format";
import { keepsArmed, previewWarnings } from "./sellWarnings";
import { followTask, previewRefreshMs, queuedRunWords } from "./sellQueue";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { Tooltip } from "../../components/tooltip";
import { RunConsole } from "./RunConsole";
import { runIfInventoryActionable } from "./inventorySnapshot.js";
import {
  Banner,
  Button,
  Callout,
  Checkbox,
  Field,
  Flag,
  Modal,
  Stat,
  Toggle,
  cx,
  money,
  problemOf,
  selectClass,
} from "../../components/ui";

export function SellSelectionModal({
  phones,
  preferBuyer,
  onClose,
  onStarted,
  canSubmit,
  onUpdatePhones,
  initialRunId,
  onMinimize,
  onStartAnother,
  onQueued,
}: {
  phones: string[];
  /** The buyer the Inventory table already names as best for these rows. Passed rather than
   *  recomputed so the two screens cannot disagree about "best" — when several buyers pay
   *  the same, each was breaking the tie its own way and naming a different one. */
  preferBuyer?: string;
  onClose: () => void;
  onStarted?: (runId?: number) => void;
  /** The dialog is put away while its run is still queued: the task, and when it was queued
   *  (this browser's clock), so the page can keep following it. */
  onQueued?: (taskId: number, since: number) => void;
  canSubmit: boolean;
  onUpdatePhones?: (phones: string[]) => void;
  initialRunId?: number;
  onMinimize?: () => void;
  onStartAnother?: () => void;
}) {
  const toast = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [activePhones, setActivePhones] = useState<string[]>(phones);
  useEffect(() => {
    setActivePhones(phones);
  }, [phones]);

  const [activeRunId, setActiveRunId] = useState<number | null>(initialRunId ?? null);
  const [waitingForRun, setWaitingForRun] = useState(false);
  const [waitSince, setWaitSince] = useState<number | null>(null);
  const [queuedTaskId, setQueuedTaskId] = useState<number | null>(null);

  useEffect(() => {
    if (initialRunId) {
      setActiveRunId(initialRunId);
    }
  }, [initialRunId]);

  const [buyer, setBuyer] = useState<string>("");
  /* Which connected account does the talking. Empty means "whichever the server would pick",
     which is the first able one, oldest first. That was always the behaviour and, with one
     account connected, always invisible — but `sellers_for` orders by `created_at`, so the
     moment a second account is connected the newer one never sells anything and no screen
     says so. The preview names the resolved account either way. */
  const [sellerPhone, setSellerPhone] = useState<string>("");

  /* Once queued, the dialog follows the task `POST /sell/runs` answered with, and nothing else.
     The run names itself on that task the moment it exists (`selling._name_the_run_on_its_task`),
     so there is no run list to search and no clock to compare: it used to take the newest run
     for this buyer whose server-stamped `started_at` was no earlier than five seconds before the
     browser's click — two machines' clocks on a hosted copy, and a hand sale to the same buyer in
     that window matched too (the audit's F7, 2026-11-18). */
  const taskQuery = useQuery({
    queryKey: ["task", queuedTaskId],
    queryFn: () => (queuedTaskId ? api.task(queuedTaskId) : null),
    enabled: waitingForRun && queuedTaskId !== null,
    refetchInterval: 800,
  });

  useEffect(() => {
    if (!waitingForRun || !taskQuery.data) return;
    const next = followTask(taskQuery.data);
    if (next.kind === "wait") return;
    setWaitingForRun(false);
    setWaitSince(null);
    setQueuedTaskId(null);
    if (next.kind === "failed") {
      toast.error("Could not launch run", next.reason);
      return;
    }
    setActiveRunId(next.runId);
    onStarted?.(next.runId);
  }, [taskQuery.data, waitingForRun, toast, onStarted]);

  /* A run still queued is said as it is, from its task (`sellQueue.queuedRunWords`). At 25
     seconds this dialog used to close itself with *"The run continues in the background — its
     progress is on the Live runs board"*, whatever the task was doing; when every connected
     account is mid-run there is no run yet, the board shows nothing, and nothing could take it
     back (the audit's F6, 2026-11-18). Now the words change in place, *Cancel the run* stands
     while the run is still waiting, and putting the dialog away hands the task to Inventory's
     strip, which follows it to its console. */
  const leaveWaiting = () => {
    if (queuedTaskId !== null && waitSince !== null) onQueued?.(queuedTaskId, waitSince);
    onClose();
  };
  const cancelQueued = useMutation({
    mutationFn: () => api.cancelTask(queuedTaskId as number),
    onSuccess: () => {
      setWaitingForRun(false);
      setWaitSince(null);
      setQueuedTaskId(null);
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      toast.success("Run cancelled", "It had not started: nothing was sent.");
      // The confirmation was spent at the click; a fresh preview mints another over the same
      // numbers, so the dialog is ready to start again.
      void preview.refetch();
    },
    // Refused once the worker has taken it: it is starting, and its console opens by itself.
    onError: (error) => toast.info("It has started", problemOf(error)?.detail),
  });

  /* **B6** — one number, one offer, and the re-offer is the operator's to make.
     `retry_tried` has existed end to end on the server since the beginning and nothing in the
     browser ever sent it, so a number burnt by an offer that achieved nothing (a `settled`
     row with an `unknown` verdict, where the buyer acknowledged nothing and no account
     changed hands) was closed to its best-paying buyer for ever, with no way back from
     inside the app. Off by default and reset with the buyer, because a repeat costs an OTP
     and can hand over an account that is already gone. */
  const [retryTried, setRetryTried] = useState(false);
  /* The operator's choice of *when* the run signs out: off, each account on its own receipt —
     the way the buyers that pay only after a sign-out want it (D29); on, all of them once the
     whole batch has been handed over, and only the ones the buyer received. */
  const [signOutAtEnd, setSignOutAtEnd] = useState(false);
  const signOutAtEndId = useId();
  //: The one deliberate act: a tick that names the buyer and the count. Taken back whenever
  //: what it named changes (below), so a tick given for one run can never arm another.
  const [confirmed, setConfirmed] = useState(false);
  const confirmId = useId();

  const buyers = useQuery({ queryKey: ["buyers", true], queryFn: () => api.buyers(true) });

  /** Buyers that could actually take a run, best candidate first.
   *
   *  Ordering matters because the first one is what the modal opens on, and opening on a
   *  buyer that settles manually and has no price for this country shows three blockers
   *  and a $0.00 valuation before the operator has chosen anything. */
  const sellable = useMemo(
    () =>
      (buyers.data ?? [])
        .filter((row) => row.active && row.peer_id)
        .sort(
          (a, b) =>
            Number(b.live_runs_enabled) - Number(a.live_runs_enabled) ||
            Number(b.supports_automated_settlement) - Number(a.supports_automated_settlement) ||
            // Then money: the buyer the table already named as best for these rows.
            Number(b.key === preferBuyer) - Number(a.key === preferBuyer) ||
            a.display_name.localeCompare(b.display_name),
        ),
    [buyers.data, preferBuyer],
  );

  useEffect(() => {
    if (!buyer && sellable.length) setBuyer(sellable[0].key);
  }, [sellable, buyer]);

  // A re-offer agreed for one buyer's numbers must not carry over to the next — "already
  // offered" is a fact about a *pair*, so the answer to it cannot outlive the buyer it was
  // given for.
  useEffect(() => {
    setRetryTried(false);
  }, [buyer]);

  // The server decides what is sellable, what it is worth, and what stands in the way.
  // Asking it is also what mints the confirm token, so the token always describes exactly
  // the set shown here.
  const preview = useQuery<RunPreview>({
    queryKey: ["sell-selection-preview", buyer, sellerPhone, retryTried, activePhones.join(",")],
    queryFn: () =>
      api.previewRun({
        buyer,
        phones: activePhones,
        dry_run: false,
        limit: activePhones.length,
        seller_phone: sellerPhone || undefined,
        retry_tried: retryTried,
      }),
    enabled: !!buyer && activePhones.length > 0,
    // The token is minted here and lives five minutes (`settlement.CONFIRM_TTL`). A dialog
    // left open longer used to press Start into "That confirmation has expired" with nothing
    // on screen re-previewing; a fresh preview over the same set re-mints it, and the tick —
    // which names the set, not the token — stands. Four minutes from the answer, on this
    // browser's own clock: the server's expiry less `Date.now()` read a token as lapsed on a
    // browser a few minutes ahead of the server, and re-asked every second (`sellQueue.ts`).
    refetchInterval: (query) => previewRefreshMs(query.state.data),
  });

  const start = useMutation({
    mutationFn: () =>
      runIfInventoryActionable({ canBulkAct: canSubmit }, () =>
        api.startRun({
          buyer,
          phones: activePhones,
          dry_run: false,
          limit: activePhones.length,
          confirm_token: preview.data?.confirm_token ?? undefined,
          seller_phone: sellerPhone || undefined,
          // Must match the preview that issued the token: it is minted over the accounts the
          // preview named, and the run verifies it against the accounts *it* takes.
          retry_tried: retryTried,
          sign_out_at_end: signOutAtEnd,
        }),
      ),
    onSuccess: (task) => {
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account-stats"] });
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      toast.success(
        "Selling queued",
        `${preview.data?.count ?? activePhones.length} account(s) to ${preview.data?.display_name ?? buyer}`,
      );
      if (task?.id) {
        setQueuedTaskId(task.id);
      }
      setWaitingForRun(true);
      setWaitSince(Date.now());
    },
    onError: (error) => {
      toast.error("Could not start", problemOf(error)?.detail ?? (error as ApiError).message);
      // A spent or lapsed confirmation: the preview mints another over the same set.
      if (problemOf(error)?.code === "run.confirm_token_invalid") preview.refetch();
    },
  });

  const selectedBuyerObj = useMemo(
    () => (buyers.data ?? []).find((b) => b.key === buyer),
    [buyers.data, buyer],
  );

  const data = preview.data;
  const blockers = data?.blockers ?? [];
  const liveBlockers = data?.live_blockers ?? [];
  const skipped = data?.skipped ?? [];

  const pruneSkipped = () => {
    if (data?.eligible_phones && data.eligible_phones.length > 0) {
      setActivePhones(data.eligible_phones);
      onUpdatePhones?.(data.eligible_phones);
      toast.success("Kept the sellable ones", `${data.eligible_phones.length} left, ${skipped.length} removed`);
    }
  };

  /** How many of the ticked numbers a re-offer would recover. Read from the skip's `kind`
   *  rather than its sentence: the sentence names the buyer, so matching on it would break
   *  the day a buyer is renamed. Counted from the *un-retried* preview — once `retryTried`
   *  is on they are in `count` instead, so the control keeps its own tally. */
  const [recoverable, setRecoverable] = useState(0);
  useEffect(() => {
    if (!data || retryTried) return;
    setRecoverable(skipped.filter((entry) => entry.kind === "already_offered").length);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, retryTried]);
  useEffect(() => setRecoverable(0), [buyer]);
  const perCountry = Object.entries(data?.per_country ?? {}).sort((a, b) => b[1] - a[1]);
  const ready =
    !!data && blockers.length === 0 && data.count > 0 && liveBlockers.length === 0
    && !!data.confirm_token;
  /** The deliberate act: the tick. `ready` says the run *could* go; this says somebody meant
   *  it. Both, or the button stays dead. */
  const armed = ready && confirmed && canSubmit;
  /* Taken back whenever what it named changes: another buyer, another account speaking, the
     re-offer switched, or the numbers the preview will take. Not on every preview — the preview
     refetches when the window regains focus and mints a fresh token each time, over the same
     set, and a tick that vanished whenever the operator glanced at another window would be a
     tick that has to be given twice.

     *The account speaking* is the one the preview names, not only the one picked here: left on
     "whichever the server picks", that pick moves when the account it named starts another run
     or cools down, and a tick given under one account must not arm a run through another. */
  const namedSet = `${buyer}|${sellerPhone}|${data?.seller_phone ?? ""}|${retryTried}|${signOutAtEnd}|${(data?.candidates ?? []).join(",")}`;
  useEffect(() => setConfirmed(false), [namedSet]);
  /* …and whenever the run stops being ready. The box is drawn only while it is, so a blocker
     that flickers in on a refetch unmounts it; ticked across that, it came back ticked and
     focused, and a single Enter started the run. */
  useEffect(() => {
    if (!keepsArmed(true, ready, canSubmit)) setConfirmed(false);
  }, [ready, canSubmit]);
  const count = data?.count ?? activePhones.length;
  const buyerName = data?.display_name ?? selectedBuyerObj?.display_name ?? buyer;
  if (activeRunId !== null) {
    return (
      <RunConsole
        runId={activeRunId}
        onClose={onClose}
        onMinimize={onMinimize}
        onStartAnother={onStartAnother}
      />
    );
  }

  const blocker = blockers[0] ?? liveBlockers[0];
  const warnings = previewWarnings(data?.warnings ?? []);
  /** A server sentence cut to its fact; the buyer's name is already in the select above. */
  const short = (sentence: string) => shortReason(sentence, [buyerName]);
  const liveRunsOff = selectedBuyerObj?.live_runs_enabled === false;
  const moreBlockers = blockers.length + liveBlockers.length - 1;
  const title = `Sell ${count} account${count === 1 ? "" : "s"}`;

  if (waitingForRun) {
    const cancellable = taskQuery.data?.state === "pending";
    return (
      <Modal
        width="md"
        title={title}
        icon={<Icon.Sell {...ICON} />}
        onClose={leaveWaiting}
        footer={
          <>
            {cancellable && (
              <Button
                variant="danger"
                className="mr-auto"
                loading={cancelQueued.isPending}
                onClick={() => cancelQueued.mutate()}
                title="It has not started: nothing has been sent"
              >
                Cancel the run
              </Button>
            )}
            <Button onClick={leaveWaiting} title="Inventory keeps following it and opens its console when it starts">
              Wait on Inventory
            </Button>
          </>
        }
      >
        <QueuedRunCallout task={taskQuery.data ?? null} since={waitSince ?? Date.now()} />
      </Modal>
    );
  }

  return (
    <Modal
      width="md"
      title={title}
      icon={<Icon.Sell {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="danger"
            loading={start.isPending}
            disabled={!armed || !canSubmit || start.isPending}
            title={
              !canSubmit
                ? "Wait for the inventory to settle before starting a run"
                : ready
                  ? armed
                    ? undefined
                    : "Tick the box above to confirm"
                  : blocker
                    ? short(blocker)
                    : "Working out what can be sold"
            }
            onClick={() => start.mutate()}
          >
            Start selling {count}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Buyer">
          <select
            className={selectClass}
            value={buyer}
            onChange={(event) => setBuyer(event.target.value)}
            disabled={sellable.length === 0}
          >
            {sellable.length === 0 && <option value="">No buyer can take a run</option>}
            {sellable.map((row) => (
              <option key={row.key} value={row.key}>
                {row.display_name}
                {row.live_runs_enabled ? "" : " — live runs off"}
              </option>
            ))}
          </select>
        </Field>

        {(data?.sellers?.length ?? 0) > 1 && (
          <Field label="Through">
            <select className={selectClass} value={sellerPhone} onChange={(event) => setSellerPhone(event.target.value)}>
              <option value="">
                {data?.seller_label || data?.seller_phone
                  ? `Whichever is free — ${data.seller_label ?? data.seller_phone}`
                  : "Whichever is free"}
              </option>
              {data?.sellers?.map((row) => (
                <option key={row.phone} value={row.phone} disabled={!row.eligible}>
                  {row.label || row.username || row.phone_masked}
                  {row.is_default ? " · default" : ""}
                  {row.eligible ? "" : ` — ${row.reason ?? "busy"}`}
                </option>
              ))}
            </select>
          </Field>
        )}

        {preview.isError && (
          <Callout
            tone="bad"
            action={
              <Button size="sm" onClick={() => preview.refetch()}>
                Retry
              </Button>
            }
          >
            {problemOf(preview.error)?.detail ?? "The preview could not be read"}
          </Callout>
        )}

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Stat label="Accounts" value={String(data?.count ?? activePhones.length)} loading={preview.isLoading} />
          <Stat label="Worth" value={money(data?.expected_revenue_cents ?? 0)} tone="good" loading={preview.isLoading} />
          <Stat
            label="Countries"
            loading={preview.isLoading}
            value={
              perCountry.length ? (
                <span className="flex flex-wrap gap-1">
                  {perCountry.map(([iso, n]) => (
                    <Tooltip key={iso} tip={`${countryName(iso)} · ${n}`}>
                      <span className="inline-flex">
                        <Flag iso={iso} />
                      </span>
                    </Tooltip>
                  ))}
                </span>
              ) : (
                "—"
              )
            }
          />
          <Stat label="Skipped" value={String(skipped.length)} tone={skipped.length ? "warn" : "neutral"} loading={preview.isLoading} />
        </div>

        {skipped.length > 0 && (
          <div className="rounded-control border border-line">
            <div className="flex items-center justify-between gap-2 border-b border-line bg-sunken px-3 py-1.5">
              <span className="text-sm text-muted">
                {skipped.length} of {activePhones.length} will be skipped
              </span>
              {data?.eligible_phones && data.eligible_phones.length > 0 && (
                <Button size="sm" onClick={pruneSkipped}>
                  Keep sellable only ({data.count})
                </Button>
              )}
            </div>
            <ul className="scroll-area max-h-28 divide-y divide-line">
              {skipped.map((entry) => (
                <li key={entry.phone_masked} className="flex items-baseline justify-between gap-3 px-3 py-1 text-xs">
                  <span className="font-mono text-muted">{entry.phone_masked}</span>
                  <Tooltip tip={entry.reason} whenClipped>
                    <span className="truncate text-faint">{short(entry.reason)}</span>
                  </Tooltip>
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="flex items-center gap-2.5">
          <Toggle
            size="sm"
            checked={signOutAtEnd}
            onChange={setSignOutAtEnd}
            label="Sign out at the end of the batch"
          />
          <Tooltip
            tip={
              signOutAtEnd
                ? "All handed over first; then only the accounts the buyer received are signed out"
                : "Off: each account is signed out as soon as the buyer has received it"
            }
          >
            <span id={signOutAtEndId} className="text-sm text-ink">
              Sign out at the end of the batch
            </span>
          </Tooltip>
        </div>

        {(recoverable > 0 || retryTried) && (
          <Checkbox
            checked={retryTried}
            onChange={setRetryTried}
            label={`Re-offer ${recoverable === 1 ? "1 account" : `${recoverable} accounts`} already offered to ${buyerName}`}
          />
        )}

        {blocker && (
          <Tooltip tip={[...blockers, ...liveBlockers].join("\n")}>
            <div>
              <Callout
                tone="bad"
                action={
                  liveRunsOff ? (
                    <Button
                      size="sm"
                      onClick={() => {
                        onClose();
                        navigate("/buyers");
                      }}
                    >
                      Turn on
                    </Button>
                  ) : undefined
                }
              >
                {short(blocker)}
                {moreBlockers > 0 ? ` · +${moreBlockers}` : ""}
              </Callout>
            </div>
          </Tooltip>
        )}
        {/* Every warning but the skipped lines and the expected revenue, whole: the exits
            warning is last in the server's list and said nowhere else before the run. */}
        {!blocker && warnings.length > 0 && (
          <Callout tone="warn">
            <ul className="space-y-0.5">
              {warnings.map((line) => (
                <li key={line}>{line[0].toUpperCase() + line.slice(1)}</li>
              ))}
            </ul>
          </Callout>
        )}

        {ready && (
          <label
            htmlFor={confirmId}
            className={cx(
              "motion-fast flex cursor-pointer items-center gap-2.5 rounded-control border px-3 py-2.5",
              confirmed ? "border-bad bg-bad-soft" : "border-bad-line hover:bg-bad-soft",
            )}
          >
            {/* Space ticks it, Enter on it starts the run — one deliberate act. */}
            <input
              id={confirmId}
              type="checkbox"
              autoFocus
              className="h-4 w-4 shrink-0 cursor-pointer accent-[var(--c-bad)]"
              checked={confirmed}
              onChange={(event) => setConfirmed(event.target.checked)}
              onKeyDown={(event) => {
                if (event.key !== "Enter") return;
                event.preventDefault();
                if (event.repeat || !armed || start.isPending) return;
                start.mutate();
              }}
            />
            <span className="text-sm text-ink">
              Sell {count} account{count === 1 ? "" : "s"} to {buyerName} · each is signed out on the buyer&apos;s receipt
            </span>
          </label>
        )}
      </div>
    </Modal>
  );
}

/** What a queued run is waiting for, read from its task and said again each second
 *  (`sellQueue.queuedRunWords`). Its own component so the one-second clock re-renders this line
 *  and not the whole dialog. */
export function QueuedRunCallout({ task, since }: { task: Task | null; since: number }) {
  const now = useSecondClock();
  const words = queuedRunWords(task, now - since);
  return (
    <Callout tone={words.tone} icon={<Icon.Spinner {...ICON} className="animate-spin" />}>
      {words.text}
    </Callout>
  );
}

/** Inventory's strip for a run whose dialog was put away before it started: the same words,
 *  from the same task, and *Cancel the run* while the server would still cancel it. The page
 *  follows the task to its console (`sellQueue.followTask`). Until 2026-11-18 this strip was
 *  keyed on a time nothing set any more, so it never showed (the audit's F6). */
export function QueuedRunStrip({
  task,
  since,
  queued,
  cancelling,
  onCancel,
  onDismiss,
}: {
  task: Task | null;
  since: number;
  /** Tasks waiting in the whole queue, from `/health`. */
  queued: number;
  cancelling: boolean;
  onCancel: () => void;
  onDismiss: () => void;
}) {
  const now = useSecondClock();
  const words = queuedRunWords(task, now - since);
  return (
    <Banner
      tone={words.tone}
      icon={<Icon.Clock size={13} {...ICON} />}
      action={
        <>
          {words.cancellable && (
            <Button size="sm" variant="ghost" loading={cancelling} onClick={onCancel} title="It has not started: nothing has been sent">
              Cancel the run
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            onClick={onDismiss}
            title="Hide this. The run still starts when it can, and is on Live runs from then"
          >
            Stop waiting
          </Button>
        </>
      }
      onDismiss={onDismiss}
    >
      {words.text}
      {queued > 1 ? ` · ${queued} tasks queued` : ""}
    </Banner>
  );
}
