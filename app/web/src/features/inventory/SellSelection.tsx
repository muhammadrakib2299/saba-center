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
 * buyer's live-runs switch, the token, and the buyer's name typed into the dialog below.
 */

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type RunPreview } from "../../api/client";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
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
}: {
  phones: string[];
  /** The buyer the Inventory table already names as best for these rows. Passed rather than
   *  recomputed so the two screens cannot disagree about "best" — when several buyers pay
   *  the same, each was breaking the tie its own way and naming a different one. */
  preferBuyer?: string;
  onClose: () => void;
  onStarted: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [buyer, setBuyer] = useState<string>("");
  const [confirming, setConfirming] = useState(false);

  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers(true) });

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

  // The server decides what is sellable, what it is worth, and what stands in the way.
  // Asking it is also what mints the confirm token, so the token always describes exactly
  // the set shown here.
  const preview = useQuery<RunPreview>({
    queryKey: ["sell-selection-preview", buyer, phones.join(",")],
    queryFn: () => api.previewRun({ buyer, phones, dry_run: false, limit: phones.length }),
    enabled: !!buyer && phones.length > 0,
  });

  /** The rehearsal the blocker demands, from the screen that demands it.
   *
   *  A dry run needs no confirm token — it opens the conversation with `/sell` and
   *  deliberately never submits the number or the login code — so it is offered here
   *  whenever the run itself is possible, whatever still stands in the way of a live one. */
  const dryRun = useMutation({
    mutationFn: () => api.startRun({ buyer, phones, dry_run: true, limit: phones.length }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      // "Queued", not "started": `startRun` enqueues, and the worker creates the run when it
      // claims the task. Saying it began when it has not is how fifteen silent minutes read
      // as a broken button.
      toast.success(
        "Dry run queued",
        "The buyer is greeted; no number and no login code are sent. The console opens on the run as soon as the worker picks it up.",
      );
      onStarted();
      onClose();
    },
    onError: (error) =>
      toast.error("Could not dry-run", problemOf(error)?.detail ?? (error as ApiError).message),
  });

  const start = useMutation({
    mutationFn: () =>
      api.startRun({
        buyer,
        phones,
        dry_run: false,
        limit: phones.length,
        confirm_token: preview.data?.confirm_token ?? undefined,
      }),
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
  const perCountry = Object.entries(data?.per_country ?? {}).sort((a, b) => b[1] - a[1]);
  const canRehearse = !!data && blockers.length === 0 && data.count > 0;
  const ready = canRehearse && liveBlockers.length === 0 && !!data.confirm_token;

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
              loading={dryRun.isPending}
              disabled={!canRehearse || dryRun.isPending || start.isPending}
              title="Greet the buyer and record the conversation. The number and the login code are never sent."
              onClick={() => dryRun.mutate()}
            >
              <Icon.Scan size={12} {...ICON} />
              Dry run
            </Button>
            <Button
              variant="danger"
              loading={start.isPending}
              disabled={!ready || start.isPending}
              title={
                ready
                  ? "Type the buyer's name to confirm, then sell."
                  : liveBlockers[0] ?? blockers[0] ?? "Working out what can be sold"
              }
              onClick={() => setConfirming(true)}
            >
              Start selling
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

          {/* ---- what is actually going ------------------------------------ */}
          <div className="rounded-[6px] border border-line bg-sunken px-3 py-2.5">
            <div className="flex items-baseline justify-between">
              <span className="text-[12.5px] text-muted">
                <span className="font-mono text-[15px] font-medium text-ink">
                  {data?.count ?? phones.length}
                </span>{" "}
                number{(data?.count ?? phones.length) === 1 ? "" : "s"}
              </span>
              {data && (
                <span className="text-[12.5px] text-muted">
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
                  <li key={iso} className="flex items-center justify-between text-[12px]">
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
                <p className="text-[11.5px] text-warn">
                  {skipped.length} of the {phones.length} you ticked will not go:
                </p>
                <ul className="mt-1 space-y-0.5">
                  {skipped.map((entry) => (
                    <li
                      key={entry.phone_masked}
                      className="flex items-baseline justify-between gap-3 text-[11.5px]"
                    >
                      <span className="font-mono text-muted">{entry.phone_masked}</span>
                      <span className="truncate text-faint">{entry.reason}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {/* ---- why nothing can run --------------------------------------- */}
          {blockers.length > 0 && (
            <div className="rounded-[6px] border border-bad-line bg-bad-soft px-3 py-2.5">
              <p className="text-[12px] font-medium text-bad">Nothing can run yet</p>
              <ul className="mt-1 space-y-0.5">
                {blockers.map((reason) => (
                  <li key={reason} className="text-[12px] text-bad">
                    · {reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* ---- what still stands between a rehearsal and a sale ------------ */}
          {blockers.length === 0 && liveBlockers.length > 0 && (
            <div className="rounded-[6px] border border-line bg-warn-soft px-3 py-2.5">
              <p className="text-[12px] font-medium text-warn">
                A dry run can start now. Before it can run live:
              </p>
              <ul className="mt-1 space-y-0.5">
                {liveBlockers.map((reason) => (
                  <li key={reason} className="text-[12px] text-warn">
                    · {reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {data?.warnings?.length ? (
            <ul className="space-y-0.5">
              {data.warnings.map((warning) => (
                <li key={warning} className="text-[11.5px] text-muted">
                  · {warning}
                </li>
              ))}
            </ul>
          ) : null}

          {/* ---- what will happen, in order --------------------------------- */}
          <ol className="space-y-1 rounded-[6px] border border-line px-3 py-2.5 text-[11.5px] leading-relaxed text-muted">
            <li>
              <span className="text-ink">1.</span> Each number is sent to{" "}
              {data?.display_name ?? "the buyer"} in turn, and the login code is read and passed
              on when it asks.
            </li>
            <li>
              <span className="text-ink">2.</span> When the buyer confirms it has taken an
              account, that account is archived and{" "}
              <span className="text-bad">signed out permanently</span> — the buyers will not pay
              while our session is still live on the number.
            </li>
            <li>
              <span className="text-ink">3.</span> The sale is recorded at the buyer&apos;s
              quoted price, pending.
            </li>
            <li>
              <span className="text-ink">4.</span> It is marked verified when the buyer&apos;s
              own credit message reaches the record — read automatically, every few hours —
              and the account reads <span className="text-ink">sold</span>.
            </li>
          </ol>

          <p
            className={cx(
              "text-[11.5px] leading-relaxed",
              ready ? "text-bad" : "text-faint",
            )}
          >
            Signing out deletes each account&apos;s session file. That cannot be undone. Safe
            mode stays on: the run opens the door for these accounts only, one at a time, and
            shuts it after each.
          </p>
        </div>
      </Modal>

      {/* The deliberate act. A run destroys a batch, so the buyer's name is typed: it is the
          only moment anyone reads the list (UI-UX §9). A hand-sale asks yes/cancel instead,
          because there the number is on the screen in front of the operator. */}
      {confirming && data && (
        <ConfirmDialog
          tone="danger"
          title={`Sell ${data.count} account${data.count === 1 ? "" : "s"} to ${data.display_name}?`}
          confirmLabel="Start selling"
          cancelLabel="Not yet"
          phrase={data.confirmation_phrase}
          loading={start.isPending}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            start.mutate();
          }}
          body={
            <div className="space-y-2">
              <p>
                {data.count} account{data.count === 1 ? "" : "s"} across{" "}
                {perCountry.length} countr{perCountry.length === 1 ? "y" : "ies"}, worth{" "}
                <span className="font-mono font-medium text-good">
                  {money(data.expected_revenue_cents)}
                </span>{" "}
                at today&apos;s prices, offered to {data.display_name} one at a time.
              </p>
              <p className="text-muted">
                Each one the buyer takes is{" "}
                <span className="text-bad">signed out and its session file deleted</span>. That
                cannot be undone. Stop after the current account at any time from the console.
              </p>
            </div>
          }
        />
      )}
    </>
  );
}
