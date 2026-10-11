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

import { api, ApiError, type RunPreview } from "../../api/client";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { runIfInventoryActionable } from "./inventorySnapshot.js";
import {
  Button,
  ConfirmDialog,
  Field,
  Flag,
  Modal,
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
}: {
  phones: string[];
  /** The buyer the Inventory table already names as best for these rows. Passed rather than
   *  recomputed so the two screens cannot disagree about "best" — when several buyers pay
   *  the same, each was breaking the tie its own way and naming a different one. */
  preferBuyer?: string;
  onClose: () => void;
  onStarted: () => void;
  canSubmit: boolean;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [buyer, setBuyer] = useState<string>("");
  /* Which connected account does the talking. Empty means "whichever the server would pick",
     which is the first able one, oldest first. That was always the behaviour and, with one
     account connected, always invisible — but `sellers_for` orders by `created_at`, so the
     moment a second account is connected the newer one never sells anything and no screen
     says so. The preview names the resolved account either way. */
  const [sellerPhone, setSellerPhone] = useState<string>("");
  /* **B6** — one number, one offer, and the re-offer is the operator's to make.
     `retry_tried` has existed end to end on the server since the beginning and nothing in the
     browser ever sent it, so a number burnt by an offer that achieved nothing (a `settled`
     row with an `unknown` verdict, where the buyer acknowledged nothing and no account
     changed hands) was closed to its best-paying buyer for ever, with no way back from
     inside the app. Off by default and reset with the buyer, because a repeat costs an OTP
     and can hand over an account that is already gone. */
  const [retryTried, setRetryTried] = useState(false);
  const retryId = useId();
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
    queryKey: ["sell-selection-preview", buyer, sellerPhone, retryTried, phones.join(",")],
    queryFn: () =>
      api.previewRun({
        buyer,
        phones,
        dry_run: false,
        limit: phones.length,
        seller_phone: sellerPhone || undefined,
        retry_tried: retryTried,
      }),
    enabled: !!buyer && phones.length > 0,
  });

  const start = useMutation({
    mutationFn: () =>
      runIfInventoryActionable({ canBulkAct: canSubmit }, () =>
        api.startRun({
          buyer,
          phones,
          dry_run: false,
          limit: phones.length,
          confirm_token: preview.data?.confirm_token ?? undefined,
          seller_phone: sellerPhone || undefined,
          // Must match the preview that issued the token: it is minted over the accounts the
          // preview named, and the run verifies it against the accounts *it* takes.
          retry_tried: retryTried,
        }),
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      toast.success(
        "Selling queued",
        `${preview.data?.count ?? phones.length} account(s) to ${
          preview.data?.display_name ?? buyer
        }. The console opens on the run as soon as the worker picks it up.`,
      );
      onStarted();
      onClose();
    },
    onError: (error) =>
      toast.error("Could not start", problemOf(error)?.detail ?? (error as ApiError).message),
  });

  const [haltRunId, setHaltRunId] = useState<number | null>(null);

  const activeRunsQuery = useQuery({
    queryKey: ["runs", "board"],
    queryFn: () => api.runsBoard(10),
    refetchInterval: 3000,
  });

  const liveRunsList = useMemo(
    () => (activeRunsQuery.data ?? []).filter((r) => ["queued", "running", "stopping", "paused"].includes(r.state)),
    [activeRunsQuery.data],
  );

  const emergencyStop = useMutation({
    mutationFn: (id: number) => api.emergencyStopRun(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["live-runs"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      setHaltRunId(null);
      toast.info("Emergency Stop Executed", "Active selling workflow was halted immediately.");
    },
    onError: (error) => toast.error("Could not halt workflow", problemOf(error)?.detail),
  });

  const selectedBuyerObj = useMemo(
    () => (buyers.data ?? []).find((b) => b.key === buyer),
    [buyers.data, buyer],
  );

  const data = preview.data;
  const blockers = data?.blockers ?? [];
  const liveBlockers = data?.live_blockers ?? [];
  const skipped = data?.skipped ?? [];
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
  const namedSet = `${buyer}|${sellerPhone}|${data?.seller_phone ?? ""}|${retryTried}|${(data?.candidates ?? []).join(",")}`;
  useEffect(() => setConfirmed(false), [namedSet]);
  /* …and whenever the run stops being ready. The box is drawn only while it is, so a blocker
     that flickers in on a refetch unmounts it; ticked across that, it came back ticked and
     focused, and a single Enter started the run. */
  useEffect(() => {
    if (!ready || !canSubmit) setConfirmed(false);
  }, [ready, canSubmit]);
  const buyerName = data?.display_name ?? buyer;
  const count = data?.count ?? phones.length;

  return (
    <>
      <Modal
        width="lg"
        title="Automated Selling Workflow"
        subtitle="Offer selected stock to buyer bots with automatic code relay and settlement verification."
        icon={<Icon.Sell size={16} {...ICON} />}
        onClose={onClose}
        footer={
          <div className="flex w-full items-center justify-between gap-2">
            <div>
              {liveRunsList.length > 0 && (
                <Button
                  variant="danger"
                  size="sm"
                  loading={emergencyStop.isPending}
                  onClick={() => setHaltRunId(liveRunsList[0].id)}
                  title="Immediately abort the currently active selling run"
                >
                  <Icon.Alert size={12} {...ICON} />
                  Emergency Stop Run #{liveRunsList[0].id}
                </Button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <Button onClick={onClose}>Cancel</Button>
              <Button
                variant="danger"
                loading={start.isPending}
                disabled={!armed || !canSubmit || start.isPending}
                title={
                  !canSubmit
                    ? "Inventory is loading, stale, or inconsistent. Wait for a reconciled snapshot before starting a run."
                    : ready
                    ? armed
                      ? `Sell ${count} account(s) to ${buyerName}.`
                      : "Tick the box above to confirm."
                    : liveBlockers[0] ?? blockers[0] ?? "Working out what can be sold"
                }
                onClick={() => start.mutate()}
              >
                {ready ? `Start Selling ${count}` : "Start selling"}
              </Button>
            </div>
          </div>
        }
      >
        <div className="space-y-4">
          {/* Active Workflows Emergency Alert */}
          {liveRunsList.length > 0 && (
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 rounded-[10px] border border-bad/30 bg-bad/10 p-3 shadow-sm">
              <div className="flex items-center gap-2.5 min-w-0">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-bad text-bad-ink text-xs font-bold animate-pulse">
                  <Icon.Zap size={14} {...ICON} />
                </span>
                <div className="min-w-0">
                  <p className="text-xs font-bold text-bad uppercase tracking-wider">
                    {liveRunsList.length} Active Selling Workflow{liveRunsList.length > 1 ? "s" : ""} Running
                  </p>
                  <p className="text-xs text-ink/80 truncate">
                    Run #{liveRunsList[0].id} · {liveRunsList[0].buyer} · {liveRunsList[0].done}/{liveRunsList[0].candidate_count} accounts processed
                  </p>
                </div>
              </div>
              <Button
                size="sm"
                variant="danger"
                loading={emergencyStop.isPending}
                onClick={() => setHaltRunId(liveRunsList[0].id)}
              >
                <Icon.Alert size={12} {...ICON} />
                Emergency Stop Run #{liveRunsList[0].id}
              </Button>
            </div>
          )}

          {/* Configuration Routing Card */}
          <div className="rounded-[10px] border border-line bg-surface p-3.5 space-y-3 shadow-sm">
            <h4 className="text-2xs font-semibold uppercase tracking-wider text-faint">
              Workflow Routing & Destination
            </h4>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <Field label="Target Buyer Bot" hint="Active Telegram buyer peer">
                  <select
                    className={selectClass}
                    value={buyer}
                    onChange={(event) => setBuyer(event.target.value)}
                    disabled={sellable.length === 0}
                  >
                    {sellable.length === 0 && <option value="">No buyer is configured to run</option>}
                    {sellable.map((row) => (
                      <option key={row.key} value={row.key}>
                        {row.display_name}
                        {row.live_runs_enabled ? "" : " — live runs off"}
                      </option>
                    ))}
                  </select>
                </Field>
                {selectedBuyerObj && (
                  <div className="mt-2 flex flex-wrap gap-1.5 text-2xs">
                    <span className={cx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium", selectedBuyerObj.supports_automated_settlement ? "bg-good/15 text-good" : "bg-sunken text-muted")}>
                      {selectedBuyerObj.supports_automated_settlement ? (
                        <>
                          <Icon.Zap size={11} {...ICON} className="text-good shrink-0" />
                          Auto-Settlement
                        </>
                      ) : (
                        <>
                          <Icon.SellByHand size={11} {...ICON} className="text-muted shrink-0" />
                          Manual Settlement
                        </>
                      )}
                    </span>
                    <span className={cx("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 font-medium", selectedBuyerObj.live_runs_enabled ? "bg-good/15 text-good" : "bg-bad/15 text-bad")}>
                      <span className={cx("inline-block size-1.5 rounded-full shrink-0", selectedBuyerObj.live_runs_enabled ? "bg-good" : "bg-bad")} />
                      {selectedBuyerObj.live_runs_enabled ? "Live Selling Active" : "Live Runs Disabled"}
                    </span>
                  </div>
                )}
              </div>

              <div>
                <Field
                  label="Selling Telegram Sender"
                  hint={
                    (data?.sellers?.length ?? 0) > 1
                      ? "Connected account that handles OTP and chat"
                      : "Default connected session talks to buyer"
                  }
                >
                  <select
                    className={selectClass}
                    value={sellerPhone}
                    onChange={(event) => setSellerPhone(event.target.value)}
                    disabled={(data?.sellers?.length ?? 0) <= 1}
                  >
                    <option value="">
                      {data?.seller_label || data?.seller_phone
                        ? `${
                            data.sellers?.some((row) => row.is_default) ? "Default" : "Whichever is free"
                          } — ${data.seller_label ?? data.seller_phone}`
                        : "Whichever is free"}
                    </option>
                    {data?.sellers?.map((row) => (
                      <option key={row.phone} value={row.phone} disabled={!row.eligible}>
                        {row.label || row.username || row.phone_masked}
                        {row.is_default ? " · default" : ""}
                        {row.eligible ? "" : ` — ${row.reason ?? "busy/cooling down"}`}
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
            </div>
          </div>

          {/* Valuation & Accounts Card */}
          <div className="rounded-[10px] border border-line bg-sunken p-3.5 space-y-3">
            <h4 className="text-2xs font-semibold uppercase tracking-wider text-faint">
              Valuation & Stock Scope
            </h4>
            <div className="grid grid-cols-3 gap-2.5">
              <div className="rounded-[8px] border border-line bg-surface p-2.5 text-center">
                <span className="block text-2xs uppercase tracking-wider text-faint">Accounts</span>
                <span className="mt-1 block font-mono text-xl font-bold text-ink">
                  {data?.count ?? phones.length}
                </span>
              </div>
              <div className="rounded-[8px] border border-line bg-surface p-2.5 text-center">
                <span className="block text-2xs uppercase tracking-wider text-faint">Est. Revenue</span>
                <span className="mt-1 block font-mono text-xl font-bold text-good">
                  {money(data?.expected_revenue_cents ?? 0)}
                </span>
              </div>
              <div className="rounded-[8px] border border-line bg-surface p-2.5 text-center">
                <span className="block text-2xs uppercase tracking-wider text-faint">Avg / Acc</span>
                <span className="mt-1 block font-mono text-xl font-bold text-ink">
                  {data && data.count ? money(Math.round(data.expected_revenue_cents / data.count)) : "$0.00"}
                </span>
              </div>
            </div>

            {/* Country distribution */}
            {perCountry.length > 0 && (
              <div className="space-y-1.5 border-t border-line pt-2.5">
                <span className="text-2xs font-medium text-muted">Country Breakdown</span>
                <div className="flex flex-wrap gap-1.5">
                  {perCountry.map(([iso, c]) => (
                    <span
                      key={iso}
                      className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-2.5 py-1 text-xs font-medium text-ink shadow-2xs"
                    >
                      <Flag iso={iso} />
                      <span>{countryName(iso)}</span>
                      <span className="font-mono text-muted tabular-nums font-semibold">({c})</span>
                    </span>
                  ))}
                </div>
              </div>
            )}

            {/* Skipped accounts */}
            {skipped.length > 0 && (
              <div className="border-t border-line pt-2.5">
                <p className="flex items-center gap-1.5 text-xs font-semibold text-warn">
                  <Icon.Alert size={12} {...ICON} className="shrink-0 text-warn" />
                  {skipped.length} of {phones.length} accounts will be skipped:
                </p>
                <ul className="mt-1.5 max-h-24 overflow-y-auto space-y-1 text-xs">
                  {skipped.map((entry) => (
                    <li
                      key={entry.phone_masked}
                      className="flex items-baseline justify-between gap-3 text-2xs"
                    >
                      <span className="font-mono text-muted">{entry.phone_masked}</span>
                      <span className="truncate text-faint">{entry.reason}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Retry previously offered numbers */}
            {(recoverable > 0 || retryTried) && (
              <div className="border-t border-line pt-2.5">
                <label htmlFor={retryId} className="flex items-start gap-2 text-xs">
                  <input
                    id={retryId}
                    type="checkbox"
                    className="mt-[2px] h-3.5 w-3.5 accent-accent"
                    checked={retryTried}
                    onChange={(event) => setRetryTried(event.target.checked)}
                  />
                  <span>
                    <span className="font-medium text-ink">
                      Re-offer {recoverable === 1 ? "1 account" : `${recoverable} accounts`} previously offered to {data?.display_name ?? "this buyer"}
                    </span>
                    <span className="block text-2xs text-faint">
                      Resets prior offer state. Useful for numbers where the buyer previously did not conclude purchase.
                    </span>
                  </span>
                </label>
              </div>
            )}
          </div>

          {/* Blockers */}
          {blockers.length > 0 && (
            <div className="rounded-[8px] border border-bad-line bg-bad-soft p-3">
              <p className="text-xs font-bold text-bad uppercase tracking-wider">Blocked from running</p>
              <ul className="mt-1 space-y-0.5 text-xs text-bad">
                {blockers.map((reason) => (
                  <li key={reason}>• {reason}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Live Blockers */}
          {blockers.length === 0 && liveBlockers.length > 0 && (
            <div className="rounded-[8px] border border-line bg-warn-soft p-3">
              <p className="text-xs font-bold text-warn uppercase tracking-wider">Required before start</p>
              <ul className="mt-1 space-y-0.5 text-xs text-warn">
                {liveBlockers.map((reason) => (
                  <li key={reason}>• {reason}</li>
                ))}
              </ul>
            </div>
          )}

          {data?.warnings?.length ? (
            <ul className="space-y-0.5 text-xs text-muted">
              {data.warnings.map((warning) => (
                <li key={warning} className="flex items-start gap-1.5">
                  <Icon.Alert size={12} {...ICON} className="shrink-0 text-warn mt-0.5" />
                  <span>{warning}</span>
                </li>
              ))}
            </ul>
          ) : null}

          {/* Confirmation Guard */}
          {ready ? (
            <label
              htmlFor={confirmId}
              className={cx(
                "flex cursor-pointer items-start gap-2.5 rounded-[10px] border p-3 transition-colors",
                confirmed
                  ? "border-bad bg-bad-soft"
                  : "border-bad-line bg-bad-soft/40 hover:bg-bad-soft/70",
              )}
            >
              <input
                id={confirmId}
                type="checkbox"
                autoFocus
                className="mt-[2px] h-4 w-4 shrink-0 cursor-pointer accent-[var(--c-bad)]"
                checked={confirmed}
                onChange={(event) => setConfirmed(event.target.checked)}
                onKeyDown={(event) => {
                  if (event.key !== "Enter") return;
                  event.preventDefault();
                  if (event.repeat || !armed || start.isPending) return;
                  start.mutate();
                }}
              />
              <span className="text-xs leading-snug">
                <span className="font-bold text-ink block text-sm">
                  Confirm Selling {count} account{count === 1 ? "" : "s"} to {buyerName}
                </span>
                <span className="mt-1 block text-muted">
                  Each account will be automatically offered, OTP codes transferred, and session files permanently deleted upon buyer confirmation receipt.
                </span>
              </span>
            </label>
          ) : (
            <p className="text-xs leading-relaxed text-faint">
              Each account taken by {data?.display_name ?? "the buyer"} is signed out and archived upon valid receipt confirmation.
            </p>
          )}
        </div>
      </Modal>

      {/* Emergency Stop Confirmation Dialog */}
      {haltRunId !== null && (
        <ConfirmDialog
          title={`Emergency Stop Workflow #${haltRunId}`}
          tone="danger"
          confirmLabel="Halt Immediately"
          loading={emergencyStop.isPending}
          onConfirm={() => emergencyStop.mutate(haltRunId)}
          onCancel={() => setHaltRunId(null)}
          body={
            <div className="space-y-2 text-sm">
              <p className="font-medium text-ink">
                Are you sure you want to emergency stop this active selling run?
              </p>
              <p className="text-xs text-muted leading-relaxed">
                The selling workflow will abort immediately. Any accounts in queue or not yet handed over will be instantly released back to active inventory.
              </p>
            </div>
          }
        />
      )}
    </>
  );
}
