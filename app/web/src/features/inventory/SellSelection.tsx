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
  CountryCell,
  Field,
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
        width="md"
        title="Start selling these accounts"
        subtitle="Each one is offered to the buyer in turn. Nothing else is touched."
        icon={<Icon.Sell size={16} {...ICON} />}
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
                  ? "Inventory is loading, stale, or inconsistent. Wait for a reconciled snapshot before starting a run."
                  : ready
                  ? armed
                    ? `Sell ${count} account(s) to ${buyerName}.`
                    : "Tick the box above to confirm."
                  : liveBlockers[0] ?? blockers[0] ?? "Working out what can be sold"
              }
              onClick={() => start.mutate()}
            >
              {ready ? `Start selling ${count}` : "Start selling"}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="Sell to" hint="Only buyers that are active and have a pinned peer id.">
            <select
              className={selectClass}
              value={buyer}
              onChange={(event) => setBuyer(event.target.value)}
              disabled={sellable.length === 0}
            >
              {sellable.length === 0 && <option value="">no buyer is configured to run</option>}
              {sellable.map((row) => (
                <option key={row.key} value={row.key}>
                  {row.display_name}
                  {row.live_runs_enabled ? "" : " — live runs are off"}
                </option>
              ))}
            </select>
          </Field>

          {/* Which account speaks. Drawn only when there is more than one to speak with —
              a single-account machine has no choice to make and the row would be furniture.
              Every connected account is listed, including the ones that cannot sell right
              now, each with its reason: a picker that silently omits the account the operator
              is looking for gives the one answer a screen must never give. */}
          {(data?.sellers?.length ?? 0) > 1 && (
            <Field
              label="Sell through"
              hint="The connected account that talks to the buyer. Its Telegram sends the number and reads the reply."
            >
              <select
                className={selectClass}
                value={sellerPhone}
                onChange={(event) => setSellerPhone(event.target.value)}
              >
                {/* The first option is what happens if nothing is chosen, and it now has a
                    reason rather than an accident behind it: the default set on Profile leads
                    `sellers_for`, and only falls through to the next account when it cannot
                    sell. Before there was a default this said "whichever is free" about an
                    ordering by `created_at` that nobody had picked. */}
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
                    {row.eligible ? "" : ` — ${row.reason ?? "cannot sell now"}`}
                  </option>
                ))}
              </select>
            </Field>
          )}

          {/* ---- what is actually going ------------------------------------ */}
          <div className="rounded-[6px] border border-line bg-sunken px-3 py-2.5">
            <div className="flex items-baseline justify-between">
              <span className="text-base text-muted">
                <span className="font-mono text-lg font-medium text-ink">
                  {data?.count ?? phones.length}
                </span>{" "}
                number{(data?.count ?? phones.length) === 1 ? "" : "s"}
              </span>
              {data && (
                <span className="text-base text-muted">
                  worth{" "}
                  <span className="font-mono font-medium text-good">
                    {money(data.expected_revenue_cents)}
                  </span>{" "}
                  at today&apos;s prices
                </span>
              )}
            </div>

            {perCountry.length > 0 && (
              <ul className="mt-2 space-y-1 border-t border-line pt-2">
                {perCountry.map(([iso, count]) => (
                  <li key={iso} className="flex items-center justify-between text-sm">
                    <CountryCell iso={iso} name={countryName(iso)} />
                    <span className="font-mono tabular-nums text-muted">{count}</span>
                  </li>
                ))}
              </ul>
            )}

            {/* Named, not counted. "3 of 5 will be skipped" was the sentence; which three and
                why is the information — and the token covers only the rest. */}
            {skipped.length > 0 && (
              <div className="mt-2 border-t border-line pt-2">
                <p className="text-sm text-warn">
                  {skipped.length} of the {phones.length} you ticked will not go:
                </p>
                <ul className="mt-1 space-y-0.5">
                  {skipped.map((entry) => (
                    <li
                      key={entry.phone_masked}
                      className="flex items-baseline justify-between gap-3 text-sm"
                    >
                      <span className="font-mono text-muted">{entry.phone_masked}</span>
                      <span className="truncate text-faint">{entry.reason}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* The way back from "already offered".
                **B6** blocks a second offer of one number to one buyer, and reserves the
                deliberate re-offer to the operator — who had no way to make it: `retry_tried`
                was on `RunRequest`, in `preflight` and in `eligible`, and nothing in the
                browser sent it. Nor would sending it have been enough: `RunPreviewRequest`
                did not carry the flag at all, so the token would have been minted over the
                un-retried set and the run would have refused it as a different one (**B15**).
                It sits here because this is where the numbers it recovers are already named,
                and it is a checkbox rather than a mode: it changes what the preview counts,
                and the preview is what mints the token. */}
            {(recoverable > 0 || retryTried) && (
              <div className="mt-2 border-t border-line pt-2">
                <label htmlFor={retryId} className="flex items-start gap-2 text-sm">
                  <input
                    id={retryId}
                    type="checkbox"
                    className="mt-[2px]"
                    checked={retryTried}
                    onChange={(event) => setRetryTried(event.target.checked)}
                  />
                  <span>
                    <span className="text-ink">
                      Offer {recoverable === 1 ? "the one" : `the ${recoverable}`}{" "}
                      {data?.display_name ?? "this buyer"} has already seen
                    </span>
                    <span className="block text-faint">
                      A repeat costs a login code and can hand over an account that is already
                      gone. Worth it for a number whose first offer achieved nothing.
                    </span>
                  </span>
                </label>
              </div>
            )}
          </div>

          {/* ---- why nothing can run --------------------------------------- */}
          {blockers.length > 0 && (
            <div className="rounded-[6px] border border-bad-line bg-bad-soft px-3 py-2.5">
              <p className="text-sm font-medium text-bad">Nothing can run yet</p>
              <ul className="mt-1 space-y-0.5">
                {blockers.map((reason) => (
                  <li key={reason} className="text-sm text-bad">
                    · {reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* ---- what still stands between a rehearsal and a sale ------------ */}
          {blockers.length === 0 && liveBlockers.length > 0 && (
            <div className="rounded-[6px] border border-line bg-warn-soft px-3 py-2.5">
              <p className="text-sm font-medium text-warn">Before this can run:</p>
              <ul className="mt-1 space-y-0.5">
                {liveBlockers.map((reason) => (
                  <li key={reason} className="text-sm text-warn">
                    · {reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {data?.warnings?.length ? (
            <ul className="space-y-0.5">
              {data.warnings.map((warning) => (
                <li key={warning} className="text-sm text-muted">
                  · {warning}
                </li>
              ))}
            </ul>
          ) : null}

          {/* ---- the consequence and the deliberate act, in one place ----------
              The consequence is said once, on the tick that accepts it — not in a paragraph
              above a second control. Space ticks it, Enter then starts: two keys from the
              keyboard, two clicks from the mouse. Until the run can go at all, the sentence
              stands alone and faint, so what a tick would mean is readable before it is
              offered. */}
          {ready ? (
            <label
              htmlFor={confirmId}
              className={cx(
                "flex cursor-pointer items-start gap-2.5 rounded-[8px] border px-3 py-2.5 transition-colors",
                confirmed
                  ? "border-bad bg-bad-soft"
                  : "border-bad-line bg-bad-soft/50 hover:bg-bad-soft",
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
                  // Space ticks it, Enter then starts — never both from one key. Enter used to
                  // tick an unticked box too, so a double press, or one Enter held long enough
                  // to repeat, ticked *and* started an irreversible run. A repeat is never a
                  // second decision.
                  if (event.repeat || !armed || start.isPending) return;
                  start.mutate();
                }}
              />
              <span className="text-sm leading-snug">
                <span className="font-medium text-ink">
                  Sell {count} account{count === 1 ? "" : "s"} to {buyerName}
                </span>
                <span className="mt-0.5 block text-muted">
                  Each is signed out on the buyer&apos;s receipt — its session file is deleted,
                  and that cannot be undone. Stop after any account from the console.
                </span>
              </span>
            </label>
          ) : (
            <p className="text-sm leading-relaxed text-faint">
              Each account {data?.display_name ?? "the buyer"} takes is signed out on its
              receipt — its session file is deleted, and that cannot be undone.
            </p>
          )}
        </div>
      </Modal>
    </>
  );
}
