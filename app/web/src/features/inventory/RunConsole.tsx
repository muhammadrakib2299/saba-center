/**
 * Watching a run happen.
 *
 * A run is a conversation with a bot, and the bot sets the pace: the number goes over, **then
 * the buyer asks for the login code**, then the code is sent, and only then does "Account
 * received" come back. "Account received" is a later answer, not the reply to submitting a
 * number — a run that treats them as the same thing reads a five-minute wait as a hang, which
 * is exactly what §77 found the hard way.
 *
 * So this shows the buyer's own sequence, from the stage the dialogue publishes as it walks the
 * script. Nothing here is invented to make a progress bar move: every stage is a real dialogue
 * step or a parsed buyer event, and the timeline is the transcript the run wrote.
 *
 * The states are kept apart because they answer different questions. An account can be *handed
 * over* while the buyer is *still processing* while the money is *pending* — three facts, three
 * answers, and one "Status" column can only carry one of them.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type LiveOffer, type LiveRun } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { stopReasonWords } from "../../components/readiness";
import { useToast } from "../../components/toast";
import {
  Button,
  CountryCell,
  Modal,
  Pill,
  Progress,
  cx,
  money,
  plural,
  problemOf,
  useTicker,
} from "../../components/ui";

/** The buyer's sequence, in the operator's words. Keys are `OfferStage` values, so this cannot
 *  drift from what the backend publishes without failing loudly (an unknown key shows raw). */
const STAGE_LABEL: Record<string, string> = {
  queued: "Queued",
  preflight: "Pre-flight",
  taking_possession: "Signing other devices out",
  opening: "Opening the chat",
  awaiting_prompt: "Waiting for the prompt",
  submitting_number: "Sending number",
  awaiting_otp_request: "Waiting for the buyer to ask",
  // "OTP requested" and "Classifying" were the last two words on this panel that were not
  // the operator's. The whole rest of the app calls it a **login code** — the row action, the
  // hold setting, the dimensions two functions below, which already read "Asked for the code"
  // off this very stage — so the console was the one screen still saying OTP. And
  // `classifying` is the app matching the buyer's reply against that buyer's markers, which
  // is a name for our own machinery: what the operator is waiting for is us to read what the
  // buyer said.
  otp_requested: "The buyer asked for the code",
  reading_code: "Reading the code",
  code_sent: "Code sent",
  awaiting_receipt: "Waiting for receipt",
  account_received: "Account received",
  buyer_processing: "Buyer processing",
  classifying: "Reading the buyer's reply",
  signing_out: "Signing out",
  done: "Done",
};

/** Run states where the workflow is still going.
 *
 *  Lives here rather than in `RunsPage` because both need it and the board already imports
 *  from this file — the other direction would be a module cycle. "Live" is a fact about the
 *  run: a run mid-`stopping` is still talking to a buyer, and a `queued` one is the workflow
 *  somebody just started. */
export const LIVE_RUN_STATES = new Set(["queued", "running", "stopping", "paused"]);

/** The settlement journal, in the operator's words.
 *
 *  `settlement._journal` stamps each step of the irreversible sequence into the offer so a
 *  worker that dies part-way through can resume exactly where it stopped. The steps are real
 *  and worth showing — this is the minute in which an account stops being ours — but
 *  `settlement:archived` is a resume token, not a sentence. */
const SETTLEMENT_STEP: Record<string, string> = {
  asserted: "Checks passed — the sign-out will be attempted.",
  archived: "A hash-verified copy of the credential is safely archived.",
  sold: "The sale is on the books; the credential goes next.",
  signed_out: "Signed out. The session file is deleted.",
  purged: "The working copy has been purged.",
};

/** Stages where we are waiting on the buyer rather than doing something.
 *  Exported so the runs board reads a stalled workflow the same way this does. */
export const WAITING = new Set(["awaiting_prompt", "awaiting_otp_request", "awaiting_receipt", "buyer_processing"]);
/** Stages after which the buyer can sign in as the account. */
const HANDED_OVER = new Set(["code_sent", "awaiting_receipt", "account_received", "buyer_processing", "classifying", "signing_out"]);

/** One stage in the operator's words. Exported so the board and the console cannot drift
 *  into two vocabularies for the same step. */
export const label = (stage: string | null) => (stage ? (STAGE_LABEL[stage] ?? stage.replace(/_/g, " ")) : "—");

/** The four dimensions, derived from the fields the run actually writes.
 *
 *  Derived here rather than stored: the backend keeps them as separate columns (`stage`,
 *  `state`, `verdict`, `handover_ack`/`signed_out`, and the sale), and this is the one place
 *  that turns them into words. */
function dimensions(offer: LiveOffer) {
  const stage = offer.stage ?? "";

  // Two facts, not one. `log_out()` ends the authorisation *and* deletes the `.session`
  // file — that deletion is the sale, and it is the thing that cannot be undone — so a panel
  // that says only "Signed out" is reporting half of what just happened. The hash-verified
  // archive copy is kept for the retention window and purged after it.
  const account = offer.signed_out
    ? "Signed out · session deleted"
    : offer.verdict === "rejected" && offer.handover_ack
      ? "Handed back · still ours"
      : offer.handover_ack || ["account_received", "buyer_processing", "classifying", "signing_out"].includes(stage)
      ? "Held by buyer"
      : HANDED_OVER.has(stage)
        ? "Code sent"
        : ["submitting_number", "awaiting_otp_request", "otp_requested", "reading_code"].includes(stage)
          ? "Submitted"
          : "Not sent";

  const buyer =
    stage === "otp_requested"
      ? "Asked for the code"
      : stage === "awaiting_otp_request"
        ? "Signing in"
        : stage === "account_received" || stage === "buyer_processing"
          ? "Processing"
          : // A verdict with no conversation behind it — the exit was down, the session was
            // revoked — is not the buyer answering; the buyer never heard of the number.
            !offer.contacted && offer.state === "aborted"
            ? "Not contacted"
            : // A rehearsal transmits nothing: `dry_run` skips `submit_account`, which is
              // where both remaining buyer dialogues open. `rehearsed` is a verdict about
              // *us*, so falling through to the line below had this column reporting that a
              // buyer which was never messaged had replied — while VERIFICATION, reading the
              // same field two branches down, said "Rehearsed" correctly.
              offer.verdict === "rehearsed"
              ? "Not contacted"
              : offer.verdict
                ? "Answered"
                : WAITING.has(stage)
                  ? "Waiting"
                  : "—";

  // The buyer's verdict on the account, and then the sale's own verification.
  const verification = offer.sale?.verified_at
    ? "Verified"
    : offer.sale?.blocked_at
      ? "Blocked — sign out"
      : offer.verdict === "duplicate"
        ? "Already sent"
        : offer.verdict === "rejected"
          ? offer.detail
            ? `Refused — ${offer.detail}`
            : "Refused"
          : offer.verdict === "blocked"
            ? "Blocked"
            : offer.verdict === "country_full"
              ? "Country full"
              : offer.verdict === "needs_2fa"
                ? "Needs 2FA"
                : offer.sale
                  ? "Pending"
                  : offer.verdict === "rehearsed"
                    ? "Rehearsed"
                    : "—";

  const revenue = offer.sale?.verified_at
    ? `Confirmed ${money(offer.sale.price_cents)}`
    : offer.sale
      ? `Pending ${money(offer.sale.price_cents)}`
      : offer.quoted_price_cents
        ? `Quoted ${money(offer.quoted_price_cents)}`
        : "—";

  return { account, buyer, verification, revenue };
}

/** One word for the table, and how it should read. */
function overall(offer: LiveOffer): { text: string; tone: "good" | "warn" | "bad" | "accent" | "neutral" | "info" } {
  // The column is one word wide; the whole fact is on the row's title and in the panel.
  // The buyer's refusal outranks our sign-out. An account handed back — "rejected due to
  // spam!", edited over the receipt after we had already signed out — is not a sale, whatever
  // became of the credential. A row reading "Signed out" for it was true and was not the news
  // (D62); the panel keeps both facts.
  if (offer.verdict === "rejected") return { text: "Refused", tone: "bad" };
  if (offer.signed_out) return { text: "Signed out", tone: "info" };
  if (offer.sale?.verified_at) return { text: "Verified", tone: "good" };
  if (offer.sale?.blocked_at) return { text: "Blocked", tone: "bad" };
  if (offer.verdict === "sold") return { text: "Sold", tone: "good" };
  // A duplicate is not a sale. Every buyer we talk to answers "already exists" without taking
  // the account, and all three ship with the door shut on it (`signout_on_duplicate`), so the
  // number is spent with that buyer and nothing else happened — no hand-over, no money. A row
  // reading "Sold" for it was the console counting revenue that is not coming. A duplicate a
  // buyer *does* sign out on never reaches here: it has a sale, and the branches above it win.
  if (offer.verdict === "duplicate") return { text: "Already sent", tone: "neutral" };
  // A connection that never completed is not a refusal: the buyer said nothing at all.
  if (offer.verdict === "failed") return { text: "Failed", tone: "bad" };
  if (offer.verdict === "blocked") return { text: "Blocked", tone: "bad" };
  if (offer.verdict === "country_full") return { text: "Country full", tone: "warn" };
  if (offer.verdict === "needs_2fa") return { text: "Needs 2FA", tone: "warn" };
  if (offer.verdict === "rehearsed") return { text: "Rehearsed", tone: "neutral" };
  if (offer.verdict === "skipped_already_tried") return { text: "Skipped", tone: "neutral" };
  if (offer.stage === "done") return { text: "Done", tone: "neutral" };
  if (!offer.stage || offer.stage === "queued") return { text: "Queued", tone: "neutral" };
  if (WAITING.has(offer.stage)) return { text: "Waiting", tone: "warn" };
  return { text: "Processing", tone: "accent" };
}

export const mmss = (ms: number) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
};

export function RunConsole({
  runId,
  onClose,
  onMinimize,
  onStartAnother,
}: {
  runId: number;
  onClose: () => void;
  /** Put it away and keep watching. See `Modal.onMinimize`. */
  onMinimize?: () => void;
  /** Begin a second workflow while this one runs. Absent when there is nothing to begin it
   *  with — see `freeSellers` below, which is the same rule `run_offers` enforces. */
  onStartAnother?: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  useTicker(1000); // the elapsed clock, and nothing else

  const live = useQuery<LiveRun>({
    queryKey: ["live-run", runId],
    queryFn: () => api.liveRun(runId),
    // Fast while it is running, then stop: a finished run does not change.
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      // `paused` is in LIVE_RUN_STATES and was missing from this list, so the console
      // stopped refreshing the moment settlement paused a run -- the board still showed
      // it live while this modal quietly went stale.
      return LIVE_RUN_STATES.has(state ?? "") ? 1500 : false;
    },
  });

  const run = live.data;
  const offers = useMemo(() => run?.offers ?? [], [run]);

  // The account the run is actually on — the first that has not finished, else the last one.
  const activeId = useMemo(() => {
    const inFlight = offers.find((o) => o.stage && o.stage !== "done");
    return (inFlight ?? offers[offers.length - 1])?.offer_id ?? null;
  }, [offers]);

  const [picked, setPicked] = useState<number | null>(null);
  const current = offers.find((o) => o.offer_id === (picked ?? activeId)) ?? null;

  /* Is there another connected account to run through?
   *
   * Runs overlap one-per-connected-account (§148), so *start another* is only an honest offer
   * when an account is actually free — and if it is not, the reason is worth saying rather
   * than greying a button. Both halves are already on screen elsewhere: the connected accounts
   * and the runs that hold them. This is the same arithmetic `run_offers` does server-side;
   * it is not a second rule, it is the same rule said early enough to be useful.
   *
   * Only asked while a run is live, which is the only time the button is drawn. */
  const sellers = useQuery({
    queryKey: ["sellers"],
    queryFn: api.sellers,
    enabled: !!onStartAnother,
    staleTime: 30_000,
  });
  const liveRuns = useQuery({
    queryKey: ["runs", "live"],
    queryFn: () => api.runs(),
    enabled: !!onStartAnother,
    refetchInterval: 8000,
  });
  const freeSellers = useMemo(() => {
    const busy = new Set(
      (liveRuns.data ?? [])
        .filter((entry) => LIVE_RUN_STATES.has(entry.state) && entry.seller_phone)
        .map((entry) => entry.seller_phone as string),
    );
    return (sellers.data ?? []).filter(
      (seller) => seller.authorized && seller.active && !busy.has(seller.phone),
    );
  }, [sellers.data, liveRuns.data]);

  const stop = useMutation({
    mutationFn: () => api.stopRun(runId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["live-run", runId] });
      toast.success("Stopping", "It finishes the account it is on — never mid-settlement — then halts.");
    },
    onError: (error) => toast.error("Could not stop it", problemOf(error)?.detail),
  });

  // Same list, one source. A paused run hid its own Stop button, which is the one
  // control an operator wants while a run is paused.
  const running = LIVE_RUN_STATES.has(run?.state ?? "");

  /* What actually happened, counted from the sales rather than from `run.sold`.
     `sold` counts a **sold verdict**, and both chat buyers acknowledge a number long before
     they credit it — so a run that handed over an account, signed it out and booked $0.55
     pending reported "0 sold · $0.00" next to a row reading SIGNED OUT. The ledger's counter
     is right about what it counts; the header was asking it the wrong question.

     The count itself now comes from the server as `run.booked`, so the Dashboard's last-run
     line answers with the same number: this used to be the only place that knew, and the
     Dashboard printed "0/1 sold" over a real sale for want of it. `confirmed` still reads the
     offers, because whether the money has *landed* is per-sale and already in hand here. */
  const booked = offers.filter((offer) => offer.sale);
  const money_cents = run?.booked_cents ?? 0;
  const confirmed = booked.filter((offer) => offer.sale?.verified_at).length;

  /* What has actually finished, for the bar.
     `offered` counts what went *out*, which runs ahead of what has come back — the last
     account is mid-conversation when that counter moves — so a bar built on it reads complete
     while the buyer is still typing. The board draws the same distinction the same way. */
  const done = offers.filter((offer) => !offer.stage || offer.stage === "done").length;
  const total = Math.max(run?.candidate_count ?? 0, offers.length);

  return (
    <Modal
      width="lg"
      title={run ? `${run.dry_run ? "Dry run" : "Selling"} · ${run.display_name ?? run.buyer}` : "Run"}
      subtitle={
        run
          ? [
              // `booked`, not `sold`: both chat buyers acknowledge a number hours before they
              // credit it. This line used to read "0 of 3 offered · 1 sold" over the operator's
              // own screen — a sale it had already booked, above a count that had not moved,
              // because every counter on the run row was written once at the end (§155).
              booked.length
                ? `${booked.length} sold · ${money(money_cents)}${confirmed < booked.length ? " pending" : " confirmed"}`
                : run.dry_run
                  ? "a rehearsal — nothing sold"
                  : "nothing sold yet",
              stopReasonWords(run.stop_reason) ?? "",
            ]
              .filter(Boolean)
              .join(" · ")
          : "Loading the run"
      }
      icon={<Icon.Sell size={16} {...ICON} />}
      onClose={onClose}
      onMinimize={onMinimize}
      /* The one line that must not scroll away. The accounts table below it grows with the
         run, and on a batch of twenty the header figures were the first thing off the top —
         so "how far through is this" became a scroll. */
      head={
        run ? (
          <div className="flex items-center gap-3">
            <Progress
              value={done}
              max={Math.max(total, 1)}
              tone={run.state === "failed" ? "bad" : running ? "accent" : "good"}
              className="flex-1"
            />
            <span className="shrink-0 tabular-nums text-[11.5px] text-muted">
              <span className="font-semibold text-ink">{done}</span> of {total}
            </span>
            {run.seller_label || run.seller_phone ? (
              <span
                className="hidden shrink-0 truncate text-[11px] text-faint sm:block"
                title="The connected account this run is speaking through"
              >
                via {run.seller_label ?? run.seller_phone}
              </span>
            ) : null}
          </div>
        ) : null
      }
      footer={
        <>
          {/* On the left, away from the two that end things.
              Runs overlap one-per-connected-account, and the moment an operator learns that is
              the moment they are watching one — so the offer belongs here rather than only
              back on a table they would have to close this to reach. Drawn only while this run
              is live and another account is genuinely free; a greyed button teaches nothing,
              and the sentence beside it is the same reason `run_offers` would give. */}
          {running && onStartAnother && (
            <span className="mr-auto flex items-center gap-2">
              <Button
                onClick={onStartAnother}
                disabled={freeSellers.length === 0}
                title={
                  freeSellers.length
                    ? `Pick another set of accounts and sell them through ${
                        freeSellers[0].label || freeSellers[0].phone_masked
                      }${freeSellers.length > 1 ? ` or ${freeSellers.length - 1} other` : ""}`
                    : "Every connected account is already selling — one run each"
                }
              >
                <Icon.Plus size={12} {...ICON} />
                Start another run
              </Button>
              <span className="hidden text-[11px] text-faint lg:inline">
                {freeSellers.length
                  ? `${plural(freeSellers.length, "account")} free`
                  : "every account is busy"}
              </span>
            </span>
          )}
          <Button onClick={onClose}>Close</Button>
          {running && (
            <Button variant="danger" loading={stop.isPending} onClick={() => stop.mutate()}>
              <Icon.Fail size={12} {...ICON} />
              Stop after this account
            </Button>
          )}
        </>
      }
    >
      <div className="space-y-3">
        {run?.dry_run && (
          <p className="rounded-[6px] border border-line bg-sunken px-3 py-2 text-[11.5px] text-muted">
            A rehearsal. The buyer is greeted; the number and the login code are never sent.
            Read the timeline below, then allow live runs for this buyer from the Buyers page.
          </p>
        )}

        {run?.state === "failed" && (
          <p className="rounded-[6px] border border-bad-line bg-bad-soft px-3 py-2 text-[11.5px] text-bad">
            <span className="font-semibold">The run failed.</span>{" "}
            {run.error ?? "Every account below says where it got to; nothing was handed over after the error."}
          </p>
        )}

        {/* Ticked, but never taken — the console would otherwise show three rows for five
            numbers and leave the operator to guess where the other two went. */}
        {(run?.skipped?.length ?? 0) > 0 && (
          <div className="rounded-[6px] border border-line bg-sunken px-3 py-2 text-[11.5px]">
            <p className="text-muted">
              {run!.skipped.length} ticked account{run!.skipped.length === 1 ? " was" : "s were"} not offered:
            </p>
            <ul className="mt-1 space-y-0.5">
              {run!.skipped.map((entry) => (
                <li key={entry.phone_masked} className="flex items-baseline justify-between gap-3">
                  <span className="font-mono text-ink">{entry.phone_masked}</span>
                  <span className="truncate text-faint">{entry.reason}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* ---- the accounts, and where each one is ------------------------- */}
        <div className="overflow-hidden rounded-[8px] border border-line">
          <table className="w-full text-[12px]">
            <thead className="thead">
              <tr className="border-b border-line text-left text-[11px] text-faint">
                <th className="w-[34px] px-2 py-1.5">#</th>
                <th className="px-2 py-1.5">Number</th>
                <th className="px-2 py-1.5">Stage</th>
                <th className="w-[120px] px-2 py-1.5">Status</th>
              </tr>
            </thead>
            <tbody>
              {offers.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-3 py-4 text-center text-[12px] text-muted">
                    {live.isLoading ? "Reading the run…" : "The run has not reached an account yet."}
                  </td>
                </tr>
              )}
              {offers.map((offer, index) => {
                const status = overall(offer);
                const active = offer.offer_id === (picked ?? activeId);
                return (
                  <tr
                    key={offer.offer_id}
                    onClick={() => setPicked(offer.offer_id)}
                    className={cx(
                      "cursor-pointer border-b border-line last:border-0",
                      active ? "bg-accent-soft" : "hover:bg-sunken",
                    )}
                  >
                    <td className="px-2 py-1.5 text-faint font-mono tabular-nums">{index + 1}</td>
                    <td className="px-2 py-1.5">
                      <span className="font-mono text-ink">{offer.phone_masked}</span>
                    </td>
                    <td className="px-2 py-1.5 text-muted">{label(offer.stage)}</td>
                    <td className="px-2 py-1.5">
                      <Pill value={status.text} kind="plain" tone={status.tone} size="sm" dot />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* ---- the account it is on ---------------------------------------- */}
        {current && <CurrentAccount offer={current} />}
      </div>
    </Modal>
  );
}

function CurrentAccount({ offer }: { offer: LiveOffer }) {
  const dim = dimensions(offer);
  const toast = useToast();
  const queryClient = useQueryClient();
  const elapsed = offer.stage_at ? Date.now() - Date.parse(offer.stage_at) : null;
  const waiting = offer.stage ? WAITING.has(offer.stage) : false;
  const first = offer.timeline[0]?.at ? Date.parse(offer.timeline[0].at) : null;

  /* The review the dry-run ritual asks for, where the transcript actually is. A reply the
     classifier could not place, or an offer that ended flagged, is "waiting on a person"
     until somebody says they have read it — and until now nothing in the UI could say so,
     so the Dashboard's *Replies unread* count only ever grew. */
  const [read, setRead] = useState(false);
  /* A receipt is not an unread reply.
   *
   * The server's own count of this has had a third clause since D29 — *"A receipt reads
   * `unknown` by design; it is not an unread reply"* — and the browser did not, so **Mark as
   * read** appeared on every successful hand-over: eleven of them on one twelve-account run,
   * each a button whose press moved no number anywhere, because the dashboard had already
   * excluded them. Three offers in this database carry a `reviewed_at` that was spent that
   * way. `handover_ack` was on the payload the whole time.
   *
   * `offer.reviewed` is the other half: the local flag alone meant a reload re-armed the
   * button on an offer somebody had already read. */
  const needsReading =
    !read &&
    !offer.reviewed &&
    !offer.dry_run &&
    !offer.handover_ack &&
    (offer.verdict === "unknown" || offer.state === "needs_attention");
  const review = useMutation({
    mutationFn: () => api.reviewOffer(offer.offer_id),
    onSuccess: () => {
      setRead(true);
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      toast.success("Marked as read", "It no longer counts as a reply nobody has looked at.");
    },
    onError: (error) => toast.error("Could not mark it", problemOf(error)?.detail),
  });

  return (
    <section className="rounded-[7px] border border-line bg-surface p-3.5">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-2.5">
          <CountryCell iso={offer.country_iso} name={offer.country_name} compact />
          <span className="font-mono text-[15px] font-semibold text-ink">{offer.phone_masked}</span>
        </span>
        <span className="flex items-center gap-2 text-[11.5px] text-muted">
          <span className="text-ink">{label(offer.stage)}</span>
          {elapsed !== null && offer.stage !== "done" && (
            <span className="font-mono tabular-nums text-faint">{mmss(elapsed)}</span>
          )}
          {needsReading && (
            <Button size="sm" loading={review.isPending} onClick={() => review.mutate()}>
              <Icon.Check size={11} {...ICON} />
              Mark as read
            </Button>
          )}
        </span>
      </header>

      {waiting && (
        <p className="mt-1.5 text-[11.5px] text-muted">
          Waiting on {offer.buyer} — nothing is wrong; the next move is the buyer&apos;s.
        </p>
      )}

      {/* The four dimensions, side by side. One status field cannot say all of this. */}
      <dl className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[
          ["Account", dim.account],
          ["Buyer", dim.buyer],
          ["Verification", dim.verification],
          ["Revenue", dim.revenue],
        ].map(([name, value]) => (
          <div key={name} className="rounded-[7px] border border-line bg-sunken px-2.5 py-1.5">
            <dt className="text-[10.5px] uppercase tracking-wide text-faint">{name}</dt>
            <dd className="mt-0.5 text-[12px] font-medium text-ink">{value}</dd>
          </div>
        ))}
      </dl>

      {offer.otp_received && (
        <p className="mt-2.5 flex items-center gap-2 rounded-[7px] border border-good bg-good-soft px-3 py-2 text-[11.5px] text-good">
          <Icon.Check size={12} {...ICON} />
          The login code arrived and went to the buyer. It is never shown here and never
          written down.
        </p>
      )}

      {/* `settlement:archived` is a **crash-recovery journal marker**, not a sentence.
          `settlement._journal` writes each step of the one-way door into `error_detail` so a
          worker that dies mid-settlement resumes where it stopped — which is load-bearing and
          must keep being written. What it must not do is appear on screen raw, under the
          heading where an error would go: an operator reading `settlement:archived` beside a
          live sale has no way to know it is progress rather than a fault. */}
      {offer.detail &&
        (offer.detail.startsWith("settlement:") ? (
          <p className="mt-2 text-[11.5px] text-muted">
            {SETTLEMENT_STEP[offer.detail.slice("settlement:".length)] ??
              "Going through the one-way door."}
          </p>
        ) : (
          <p className="mt-2 text-[11.5px] text-muted">{offer.detail}</p>
        ))}

      {/* ---- the timeline, from the transcript the run wrote ---------------
          Boxed and scrolled inside itself. A buyer's receipt is not one line: TG-Lion's is
          six, with a rule and three bulleted facts, and TG GET's is four — so a two-account
          run pushed the console past the window and the operator lost the table, the stages
          and the stop control off the top of the screen. The transcript is the part that
          grows without bound, so it is the part that gets a bound. */}
      <h4 className="mt-3 text-[11px] uppercase tracking-wide text-faint">Timeline</h4>
      <ol className="console-scroll mt-1.5 max-h-[260px] space-y-1 rounded-[6px] border border-line bg-sunken px-2.5 py-2">
        {offer.timeline.length === 0 && (
          <li className="text-[11.5px] text-faint">Nothing sent yet.</li>
        )}
        {offer.timeline.map((entry, index) => {
          const at = Date.parse(entry.at);
          const offset = first !== null && !Number.isNaN(at) ? mmss(at - first) : "";
          return (
            <li key={index} className="flex items-baseline gap-2 text-[11.5px]">
              <span className="w-[42px] shrink-0 font-mono tabular-nums text-faint">{offset}</span>
              <span
                className={cx(
                  "w-[52px] shrink-0 text-[10.5px] uppercase tracking-wide",
                  entry.direction === "in" ? "text-accent" : entry.direction === "out" ? "text-good" : "text-faint",
                )}
              >
                {entry.direction === "in" ? "buyer" : entry.direction === "out" ? "sent" : "system"}
              </span>
              <span className="min-w-0 flex-1 whitespace-pre-wrap break-words text-muted">{entry.text}</span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
