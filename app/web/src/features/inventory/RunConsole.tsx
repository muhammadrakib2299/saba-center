/**
 * Watching a run happen — as a conversation on a phone (§270).
 *
 * A run is a conversation with a bot, and the bot sets the pace: the number goes over, **then
 * the buyer asks for the login code**, then the code is sent, and only then does "Account
 * received" come back. "Account received" is a later answer, not the reply to submitting a
 * number — a run that treats them as the same thing reads a five-minute wait as a hang, which
 * is exactly what §77 found the hard way.
 *
 * **Drawn as what it is** (2026-09-18, the operator: *"the selling modal also looking so boring
 * and showing too much text … make it like a mobile device, and our system nicely sent numbers
 * and otp code like nice way chatting or conversation, add cartoon type vibes with animations —
 * it feel good to user when he watching the selling workflows"*). The run's accounts are a strip
 * of stickers and a paper plane that flies to the one in flight; the account you are looking at
 * is a chat on a phone — ours on the right, the buyer's on the left, the app's own notes as small
 * pills in the middle — every line read short by `chat.ts`, with the buyer's exact words on the
 * hover. The login code is a masked key bubble, never the code (**D44**: the transcript never
 * held it). The buyer "types" while it is the buyer's turn, and a sale lands with confetti.
 *
 * **Nothing here is invented to make it move.** Every sticker is a real verdict or a real stage,
 * every bubble a line of the transcript the run wrote, and the plane sits on what has actually
 * come back. The states are still kept apart because they answer different questions — an
 * account can be *handed over* while the buyer is *still processing* while the money is
 * *pending* — and the Facts under the list keep all four.
 */

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type LiveOffer, type LiveRun } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { stopReasonWords } from "../../components/readiness";
import { useToast } from "../../components/toast";
import { shortReason } from "../../components/format";
import {
  Button,
  Callout,
  ConfirmDialog,
  Flag,
  Modal,
  Pill,
  Progress,
  cx,
  money,
  plural,
  problemOf,
  timeLabel,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { readMessage, type ChatLine, type ChatTone } from "./chat";
import { emergencyStopWords, ordinaryStopWords } from "./stopWords";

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
  // the operator's. The whole rest of the app calls it a **login code**, and `classifying` is
  // our own machinery: what the operator waits for is us to read what the buyer said.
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
 *  from this file — the other direction would be a module cycle. */
export const LIVE_RUN_STATES = new Set(["queued", "running", "stopping", "paused"]);

/** The settlement journal, in the operator's words — `settlement:archived` is a resume token
 *  the worker stamps into the offer, not a sentence. */
const SETTLEMENT_STEP: Record<string, string> = {
  asserted: "Checks passed — the sale is written next.",
  sale_written: "The sale is on the books; archiving the credential.",
  archived: "A hash-verified copy of the credential is archived; logging out of Telegram.",
};

/** Stages where we are waiting on the buyer rather than doing something.
 *  Exported so the runs board reads a stalled workflow the same way this does. */
export const WAITING = new Set(["awaiting_prompt", "awaiting_otp_request", "awaiting_receipt", "buyer_processing"]);
/** Stages after which the buyer can sign in as the account. */
const HANDED_OVER = new Set(["code_sent", "awaiting_receipt", "account_received", "buyer_processing", "classifying", "signing_out"]);

/** One stage in the operator's words. Exported so the board and the console cannot drift
 *  into two vocabularies for the same step. */
export const label = (stage: string | null) => (stage ? (STAGE_LABEL[stage] ?? stage.replace(/_/g, " ")) : "—");

/** The four dimensions, derived from the fields the run actually writes — `stage`, `state`,
 *  `verdict`, `handover_ack`/`signed_out` and the sale — and turned into words in one place. */
function dimensions(offer: LiveOffer) {
  const stage = offer.stage ?? "";

  // Signed out is the sale: `log_out()` ends the authorisation at Telegram. The `.session`
  // file is kept on disk since 2026-10-19 — the operator's rule — so the words say so.
  const account = offer.signed_out
    ? "Signed out · session preserved"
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
            // revoked — is not the buyer answering; the buyer never heard of the number. And a
            // rehearsal transmits nothing.
            (!offer.contacted && offer.state === "aborted") || offer.verdict === "rehearsed"
            ? "Not contacted"
            : offer.verdict
              ? "Answered"
              : WAITING.has(stage)
                ? "Waiting"
                : "—";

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

type StickerTone = ChatTone;

/** One account's outcome as a sticker: an emoji and a word, in the tone of what happened.
 *
 *  **The buyer's word outranks our sign-out** (D62): an account handed back — "rejected due to
 *  spam!", edited over the receipt after we had signed out — is not a sale, whatever became of
 *  the credential. And a duplicate is not a sale either: the buyer already had the number, and
 *  nothing changed hands. */
function sticker(
  offer: LiveOffer,
  running: boolean,
): { icon: ReactNode; word: string; tone: StickerTone; busy?: boolean } {
  if (offer.verdict === "rejected") return { icon: <Icon.Blocked size={12} {...ICON} />, word: "Refused", tone: "bad" };
  if (offer.sale?.verified_at) return { icon: <Icon.Ok size={12} {...ICON} />, word: "Paid", tone: "good" };
  if (offer.sale?.blocked_at) return { icon: <Icon.Alert size={12} {...ICON} />, word: "Blocked", tone: "bad" };
  if (offer.sale || offer.verdict === "sold") return { icon: <Icon.Sparkles size={12} {...ICON} />, word: "Sold", tone: "good" };
  if (offer.verdict === "duplicate") return { icon: <Icon.Copy size={12} {...ICON} />, word: "Duplicate", tone: "neutral" };
  // A connection that never completed is not a refusal: the buyer said nothing at all.
  if (offer.verdict === "failed") return { icon: <Icon.Fail size={12} {...ICON} />, word: "Failed", tone: "bad" };
  if (offer.verdict === "blocked") return { icon: <Icon.Alert size={12} {...ICON} />, word: "Blocked", tone: "bad" };
  if (offer.verdict === "country_full") return { icon: <Icon.Globe size={12} {...ICON} />, word: "Full", tone: "warn" };
  if (offer.verdict === "needs_2fa") return { icon: <Icon.Password size={12} {...ICON} />, word: "2FA", tone: "warn" };
  if (offer.verdict === "rehearsed") return { icon: <Icon.Lab size={12} {...ICON} />, word: "Rehearsed", tone: "neutral" };
  if (offer.verdict === "skipped_already_tried") return { icon: <Icon.Pending size={12} {...ICON} />, word: "Skipped", tone: "neutral" };
  if (offer.stage === "done") return { icon: <Icon.Minus size={12} {...ICON} />, word: "No sale", tone: "neutral" };
  // A run that has ended is talking to nobody. An account it left part-way — a stop, a crash, a
  // power cut, which recovery closes as *stopped* without touching the stage — is where the run
  // ended, and it read *Buyer's turn* and pulsed as if the chat were still going (§271).
  if (!running)
    return !offer.stage || offer.stage === "queued"
      ? { icon: <Icon.Clock size={12} {...ICON} />, word: "Not reached", tone: "neutral" }
      : { icon: <Icon.Minus size={12} {...ICON} />, word: "Stopped here", tone: "neutral" };
  if (!offer.stage || offer.stage === "queued") return { icon: <Icon.Clock size={12} {...ICON} />, word: "Queued", tone: "neutral" };
  if (WAITING.has(offer.stage)) return { icon: <Icon.Hourglass size={12} {...ICON} />, word: "Buyer's turn", tone: "warn", busy: true };
  return { icon: <Icon.MessageSquare size={12} {...ICON} />, word: "Talking", tone: "info", busy: true };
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

  const live = useQuery<LiveRun>({
    queryKey: ["live-run", runId],
    queryFn: () => api.liveRun(runId),
    // Fast while it is running, then stop: a finished run does not change. `paused` is live —
    // a console that stopped refreshing the moment settlement paused would go quietly stale.
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return 1500;
      // An emergency stop marks the row `stopped` at once; the account in the door still
      // finishes, and its sale, sign-out and the run's `ended_at` land minutes later.
      return LIVE_RUN_STATES.has(data.state) || (data.state === "stopped" && !data.ended_at)
        ? 1500
        : false;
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
  const [isFullscreen, setIsFullscreen] = useState(false);

  /* Is there another connected account to run through? Runs overlap one per connected account
     (§148), so *start another* is only an honest offer when one is actually free — the same
     arithmetic `run_offers` does server-side, said early enough to be useful. */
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
        .filter(
          (entry) =>
            (LIVE_RUN_STATES.has(entry.state) || (entry.state === "stopped" && !entry.ended_at)) &&
            entry.seller_phone,
        )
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
      // What the stop does to the account in front of the buyer, as the server does it (F4).
      const words = ordinaryStopWords(live.data);
      toast.success(words.toastTitle, words.toastBody);
    },
    onError: (error) => toast.error("Could not stop it", problemOf(error)?.detail),
  });

  const [confirmEmergencyStop, setConfirmEmergencyStop] = useState(false);

  const emergencyStop = useMutation({
    mutationFn: () => api.emergencyStopRun(runId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["live-run", runId] });
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account-stats"] });
      setConfirmEmergencyStop(false);
      // What the stop did to the accounts the buyer already has, in the run's own mode (F1).
      const words = emergencyStopWords(live.data);
      toast.info(words.toastTitle, words.toastBody);
    },
    onError: (error) => toast.error("Could not stop it", problemOf(error)?.detail),
  });

  const running = LIVE_RUN_STATES.has(run?.state ?? "");

  /* What actually happened, counted from the sales rather than from `run.sold` — both chat
     buyers acknowledge a number long before they credit it, so the ledger's counter answered a
     different question. A refused sale is not a sale (D62), here or on the server: this is the
     rule `run.booked` counts by, so the money beside it — `run.booked_cents` — is the money of
     exactly these. */
  const booked = useMemo(
    () => offers.filter((offer) => offer.sale && offer.verdict !== "rejected"),
    [offers],
  );
  const money_cents = run?.booked_cents ?? 0;
  const confirmed = booked.filter((offer) => offer.sale?.verified_at).length;

  /* What has actually finished. `offered` counts what went *out*, which runs ahead of what has
     come back, so a bar built on it reads complete while the buyer types. */
  const done = offers.filter((offer) => !offer.stage || offer.stage === "done").length;
  const total = Math.max(run?.candidate_count ?? 0, offers.length);

  const tally = useMemo(() => {
    const count = (test: (offer: LiveOffer) => boolean) => offers.filter(test).length;
    /* Each account in exactly one count, the one its stamp would put it in. A blocked account
       with a sale booked is sold and waiting on a sign-out, not failed as well. */
    const sold = new Set(booked.map((offer) => offer.offer_id));
    const unsold = (offer: LiveOffer) => !sold.has(offer.offer_id);
    return {
      sold: booked.length,
      duplicate: count((o) => unsold(o) && o.verdict === "duplicate"),
      refused: count((o) => o.verdict === "rejected"),
      failed: count((o) => unsold(o) && (o.verdict === "failed" || o.verdict === "blocked")),
      rehearsed: count((o) => o.verdict === "rehearsed"),
      nothing: count(
        (o) =>
          unsold(o) &&
          o.stage === "done" &&
          !o.verdict?.match(/^(duplicate|rejected|failed|blocked|sold|rehearsed)$/),
      ),
    };
  }, [offers, booked]);

  const buyer = run?.display_name ?? run?.buyer ?? "the buyer";
  const via = run?.seller_label ?? run?.seller_phone;
  const subtitle = run
    ? [
        `${booked.length} sold`,
        money(money_cents) + (booked.length ? (confirmed < booked.length ? " pending" : " confirmed") : ""),
        via ? `via ${via}` : "",
        stopReasonWords(run.stop_reason) ?? "",
      ]
        .filter(Boolean)
        .join(" · ")
    : "Reading the run…";

  return (
    <Modal
      width={isFullscreen ? "full" : "lg"}
      isFullscreen={isFullscreen}
      onFullscreen={() => setIsFullscreen((prev) => !prev)}
      onMinimize={onMinimize}
      title={`Selling to ${buyer}`}
      subtitle={subtitle}
      icon={<Icon.Sell {...ICON} />}
      onClose={onClose}
      head={
        run ? (
          <div className="flex items-center gap-3">
            <Progress value={done} max={Math.max(total, 1)} tone={run.state === "failed" ? "bad" : "accent"} className="flex-1" />
            <span className="shrink-0 font-mono text-xs text-muted">
              {done} / {total}
            </span>
          </div>
        ) : null
      }
      footer={
        <>
          {running && onStartAnother && (
            <Button
              onClick={onStartAnother}
              disabled={freeSellers.length === 0}
              title={
                freeSellers.length
                  ? `Sell another set through ${freeSellers[0].label || freeSellers[0].phone_masked}`
                  : "Every connected account is already selling"
              }
              className="mr-auto"
            >
              <Icon.Plus {...ICON} />
              Start another
            </Button>
          )}
          <Button onClick={onClose}>Close</Button>
          {running && (
            <>
              <Button loading={stop.isPending} onClick={() => stop.mutate()} title={ordinaryStopWords(run).tip}>
                {ordinaryStopWords(run).button}
              </Button>
              <Button
                variant="danger"
                loading={emergencyStop.isPending}
                onClick={() => setConfirmEmergencyStop(true)}
                title={
                  run?.sign_out_at_end
                    ? "Stops now; what the buyer received stays held and signed in"
                    : "Stops now; numbers not yet handed over go back in stock"
                }
              >
                Emergency stop
              </Button>
            </>
          )}
        </>
      }
    >
      <div className="space-y-3">
        {run?.dry_run && (
          <Callout tone="neutral" icon={<Icon.Lab {...ICON} />}>
            A rehearsal — the number and the login code are never sent
          </Callout>
        )}
        {run?.state === "failed" && (
          <Tooltip tip={run.error ?? undefined}>
            <div>
              <Callout tone="bad" icon={<Icon.Fail {...ICON} />}>
                The run failed{run.error ? ` · ${shortReason(run.error)}` : ""}
              </Callout>
            </div>
          </Tooltip>
        )}
        {run?.stop_reason === "emergency_stopped" && (
          <Callout tone="bad" icon={<Icon.Alert {...ICON} />}>
            Emergency stopped
          </Callout>
        )}
        {(run?.skipped?.length ?? 0) > 0 && (
          <details className="rounded-control border border-line bg-sunken px-3 py-2 text-sm">
            <summary className="cursor-pointer text-muted">
              {plural(run!.skipped.length, "ticked account")} not offered
            </summary>
            <ul className="mt-1.5 space-y-0.5">
              {run!.skipped.map((entry) => (
                <li key={entry.phone_masked} className="flex items-baseline justify-between gap-3">
                  <span className="font-mono text-ink">{entry.phone_masked}</span>
                  <Tooltip tip={entry.reason} whenClipped>
                    <span className="truncate text-faint">{shortReason(entry.reason, [buyer])}</span>
                  </Tooltip>
                </li>
              ))}
            </ul>
          </details>
        )}

        {run && <Tally tally={tally} />}

        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
          <div className="flex min-w-0 flex-col gap-3">
            <AccountList
              offers={offers}
              loading={live.isLoading}
              selectedId={picked ?? activeId}
              running={running}
              onPick={setPicked}
            />
            {current && <Facts key={current.offer_id} offer={current} />}
          </div>
          <Conversation buyer={buyer} offer={current} running={running} />
        </div>
      </div>

      {confirmEmergencyStop && (() => {
        /* One set of words for the console and the board (`stopWords.ts`), in the run's own
           mode: a run that signs out at the end of the batch leaves what the buyer received held
           and signed in, and *the rest go back in stock* was not true of those (F1). */
        const words = emergencyStopWords(run);
        return (
          <ConfirmDialog
            title={words.title}
            tone="danger"
            confirmLabel={words.confirm}
            cancelLabel={words.cancel}
            loading={emergencyStop.isPending}
            onConfirm={() => emergencyStop.mutate()}
            onCancel={() => setConfirmEmergencyStop(false)}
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
    </Modal>
  );
}

/* --------------------------------------------------------------- the tally */

/** What the run has done so far, one stamp per outcome. */
function Tally({
  tally,
}: {
  tally: { sold: number; duplicate: number; refused: number; failed: number; rehearsed: number; nothing: number };
}) {
  const stamps: [string, number, StickerTone][] = [
    ["sold", tally.sold, "good"],
    ["refused", tally.refused, "bad"],
    ["failed", tally.failed, "bad"],
    ["duplicate", tally.duplicate, "neutral"],
    ["rehearsed", tally.rehearsed, "neutral"],
    ["no sale", tally.nothing, "neutral"],
  ];
  const shown = stamps.filter(([, n]) => n > 0);
  if (shown.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {shown.map(([word, n, tone]) => (
        <Pill key={word} value={`${n} ${word}`} kind="plain" tone={tone} />
      ))}
    </div>
  );
}

/* ---------------------------------------------------------- the accounts */

/** The buyer's reason for an account that is done without a sale — refused, failed, blocked,
 *  a duplicate, a cloud password, a full country — cut to its fact. `null` while it is still
 *  going, or sold, or when the run recorded no reason. */
export function reasonOf(offer: Pick<LiveOffer, "stage" | "verdict" | "detail" | "sale">): string | null {
  if (offer.stage !== "done" || !offer.detail) return null;
  if (offer.sale || offer.verdict === "sold") return null;
  if (!offer.verdict || offer.verdict === "rehearsed") return null;
  // A settlement step is machinery, not the buyer's word; the Facts under the list read it.
  if (offer.detail.startsWith("settlement:")) return null;
  return shortReason(offer.detail);
}

/** Every account in the run: flag, masked number, where it stands, and its stamp. */
function AccountList({
  offers,
  loading,
  selectedId,
  running,
  onPick,
}: {
  offers: LiveOffer[];
  loading: boolean;
  selectedId: number | null;
  running: boolean;
  onPick: (id: number) => void;
}) {
  if (offers.length === 0)
    return (
      <div className="rounded-panel border border-dashed border-line p-6 text-center text-sm text-muted">
        {loading ? "Reading the run…" : "The run has not reached an account yet"}
      </div>
    );

  return (
    <ol className="scroll-area max-h-[260px] divide-y divide-line overflow-y-auto rounded-panel border border-line">
      {offers.map((offer) => {
        const look = sticker(offer, running);
        const selected = offer.offer_id === selectedId;
        return (
          <li key={offer.offer_id}>
            <button
              type="button"
              onClick={() => onPick(offer.offer_id)}
              aria-pressed={selected}
              className={cx(
                "motion-fast flex h-9 w-full items-center gap-2.5 px-3 text-left",
                selected ? "bg-accent-soft" : "hover:bg-sunken",
              )}
            >
              <Flag iso={offer.country_iso} />
              <span className="shrink-0 font-mono text-sm text-ink">{offer.phone_masked}</span>
              {/* A finished account says *why* here, not only on the Facts of the one picked:
                  a run that reads "Done · Refused" eighteen times told the operator nothing
                  about the eighteen refusals (2026-11-09). The buyer's own reason, cut to its
                  fact; the whole sentence is on the row's Facts and in the conversation. */}
              <Tooltip tip={reasonOf(offer) ?? undefined} whenClipped>
                <span className="min-w-0 flex-1 truncate text-xs text-muted">
                  {reasonOf(offer) ?? label(offer.stage)}
                </span>
              </Tooltip>
              <Pill value={look.word} kind="plain" size="sm" tone={look.tone} />
            </button>
          </li>
        );
      })}
    </ol>
  );
}

/** The four facts about the selected account, and the one act it may need. */
function Facts({ offer }: { offer: LiveOffer }) {
  const dim = dimensions(offer);
  const toast = useToast();
  const queryClient = useQueryClient();
  const [read, setRead] = useState(false);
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
      toast.success("Marked as read");
    },
    onError: (error) => toast.error("Could not mark it", problemOf(error)?.detail),
  });

  const settlement = offer.detail?.startsWith("settlement:")
    ? (SETTLEMENT_STEP[offer.detail.slice("settlement:".length)] ?? "Going through the one-way door")
    : null;
  const facts: [string, string][] = [
    ["Account", dim.account],
    ["Buyer", dim.buyer],
    ["Verification", dim.verification],
    ["Money", dim.revenue],
  ];

  return (
    <section className="rounded-panel border border-line">
      <dl>
        {facts.map(([name, value]) => (
          <div key={name} className="flex items-baseline gap-3 border-b border-line px-3 py-1.5 text-sm last:border-0">
            <dt className="w-24 shrink-0 text-muted">{name}</dt>
            <dd className="min-w-0 flex-1 truncate text-ink">
              <Tooltip tip={value} whenClipped>
                <span>{value}</span>
              </Tooltip>
            </dd>
          </div>
        ))}
      </dl>
      {(settlement || offer.detail || needsReading) && (
        <div className="flex items-center gap-2 border-t border-line bg-sunken px-3 py-1.5 text-xs text-muted">
          <Tooltip tip={settlement ? undefined : (offer.detail ?? undefined)} whenClipped>
            <span className="min-w-0 flex-1 truncate">{settlement ?? (offer.detail ? shortReason(offer.detail) : "")}</span>
          </Tooltip>
          {needsReading && (
            <Button size="sm" loading={review.isPending} onClick={() => review.mutate()}>
              Mark as read
            </Button>
          )}
        </div>
      )}
    </section>
  );
}

/* ------------------------------------------------------- the conversation */

/** The selected account's conversation with the buyer, as plain chat bubbles. */
function Conversation({ buyer, offer, running }: { buyer: string; offer: LiveOffer | null; running: boolean }) {
  const lines = useMemo(
    () =>
      (offer?.timeline ?? []).map((entry, index) => ({
        ...readMessage(entry, offer?.phone_masked),
        at: entry.at,
        key: `${index}:${entry.at}`,
      })),
    [offer],
  );
  const typing = !!(running && offer?.stage && WAITING.has(offer.stage));

  /* Follows the newest line while the reader is at the bottom; scrolled up, it stays put. */
  const scroller = useRef<HTMLDivElement | null>(null);
  const stick = useRef(true);
  const shown = useRef<number | null>(null);
  useEffect(() => {
    const box = scroller.current;
    if (!box) return;
    const fresh = shown.current !== (offer?.offer_id ?? null);
    shown.current = offer?.offer_id ?? null;
    if (fresh) stick.current = true;
    if (stick.current) box.scrollTop = box.scrollHeight;
  }, [lines.length, typing, offer?.offer_id]);

  return (
    <section
      role="group"
      aria-label={`The conversation with ${buyer}`}
      className="flex min-h-[320px] flex-col overflow-hidden rounded-panel border border-line bg-sunken"
    >
      <header className="flex h-9 shrink-0 items-center gap-2 border-b border-line bg-surface px-3 text-sm">
        <Icon.Bot size={14} {...ICON} className="text-muted" />
        <span className="truncate font-medium text-ink">{buyer}</span>
        {offer && <span className="ml-auto shrink-0 font-mono text-xs text-muted">{offer.phone_masked}</span>}
      </header>
      <div
        ref={scroller}
        onScroll={(event) => {
          const box = event.currentTarget;
          stick.current = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
        }}
        className="scroll-area h-[min(420px,calc(100vh-320px))] min-h-[260px] space-y-2 overflow-y-auto p-3"
      >
        {!offer ? (
          <p className="py-10 text-center text-sm text-muted">Pick an account to read its conversation</p>
        ) : lines.length === 0 && !typing ? (
          <p className="py-10 text-center text-sm text-muted">Nothing said yet</p>
        ) : (
          lines.map((line) => <Bubble key={line.key} line={line} at={line.at} />)
        )}
        {typing && (
          <div className="flex justify-start" aria-label={`${buyer} is typing`}>
            <span className="inline-flex items-center gap-1 rounded-float border border-line bg-surface px-3 py-2">
              <span className="h-1.5 w-1.5 rounded-full bg-faint" />
              <span className="h-1.5 w-1.5 rounded-full bg-faint" />
              <span className="h-1.5 w-1.5 rounded-full bg-faint" />
            </span>
          </div>
        )}
      </div>
    </section>
  );
}

const IN_EDGE: Record<ChatTone, string> = {
  good: "border-l-good",
  warn: "border-l-warn",
  bad: "border-l-bad",
  info: "border-l-accent",
  neutral: "border-l-line-strong",
};
const NOTE_TEXT: Record<ChatTone, string> = {
  good: "text-good",
  warn: "text-warn",
  bad: "text-bad",
  info: "text-accent",
  neutral: "text-muted",
};

/** One line of the conversation: the words as they were sent, under the short reading.
 *
 *  Until 2026-11-09 only the short reading was drawn and the words sat on the hover — the
 *  operator, watching a run refuse seventeen numbers: *"I need all real actual conversations
 *  and text to show in that modal"*. So the whole line is in the bubble now, exactly as the
 *  buyer or the app wrote it (numbers masked as the list masks them), and the short reading
 *  with its emoji is the caption over it. The login code is still never shown (D44). */
function Bubble({ line, at }: { line: ChatLine; at: string }) {
  const when = Number.isNaN(Date.parse(at)) ? "" : timeLabel(at);
  if (line.side === "note")
    return (
      <p className={cx("whitespace-pre-wrap text-center text-xs", NOTE_TEXT[line.tone])}>
        {line.emoji && <span className="mr-1">{line.emoji}</span>}
        {line.original || line.text}
      </p>
    );
  const mine = line.side === "out";
  return (
    <div className={cx("flex", mine ? "justify-end" : "justify-start")}>
      <div
        className={cx(
          "max-w-[85%] break-words rounded-float px-3 py-2 text-sm",
          mine ? "bg-accent-soft text-ink" : cx("border border-l-2 border-line bg-surface text-ink", IN_EDGE[line.tone]),
        )}
      >
        <BubbleBody line={line} />
        <span className="mt-0.5 block text-right font-mono text-2xs text-faint">{when}</span>
      </div>
    </div>
  );
}

/** The short reading, as a caption over the words themselves. Drawn only when it adds
 *  something — a bubble whose reading *is* its text does not say it twice. */
function Caption({ line, className }: { line: ChatLine; className?: string }) {
  if (!line.text || line.text === line.original) return null;
  return (
    <span className={cx("mb-0.5 block text-xs font-medium", className)}>
      {line.emoji && <span className="mr-1">{line.emoji}</span>}
      {line.text}
    </span>
  );
}

function BubbleBody({ line }: { line: ChatLine }) {
  switch (line.kind) {
    case "command":
      return <span className="font-mono font-semibold text-accent">{line.original || line.text}</span>;
    case "number":
      return <span className="font-mono">{line.text}</span>;
    case "code":
      return (
        <span className="font-mono tracking-widest text-accent" aria-label="the login code, never shown">
          ● ● ● ● ●
        </span>
      );
    case "receipt":
      return (
        <span className="block">
          <span className="font-medium text-good">
            {line.emoji && <span className="mr-1">{line.emoji}</span>}
            {line.text}
          </span>
          {(line.price || line.confirmsIn) && (
            <span className="mt-1 flex flex-wrap gap-1.5">
              {line.price && <Pill value={line.price} kind="plain" size="sm" tone="good" />}
              {line.confirmsIn && <Pill value={`confirms in ${line.confirmsIn}`} kind="plain" size="sm" tone="neutral" />}
            </span>
          )}
          <span className="mt-1 block whitespace-pre-wrap text-xs text-muted">{line.original}</span>
        </span>
      );
    case "wait":
      return (
        <span className="block">
          <Caption line={line} className="italic text-muted" />
          <span className="block whitespace-pre-wrap">{line.original || line.text}</span>
        </span>
      );
    default:
      return (
        <span className="block">
          <Caption
            line={line}
            className={cx(
              line.kind === "paid" && "text-good",
              line.kind === "refusal" && "text-bad",
              (line.kind === "duplicate" || line.kind === "full") && "text-warn",
            )}
          />
          <span className="block whitespace-pre-wrap">{line.original || line.text}</span>
        </span>
      );
  }
}
