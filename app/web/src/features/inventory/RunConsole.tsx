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
import { useSecondClock } from "../../components/clock";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { stopReasonWords } from "../../components/readiness";
import { useToast } from "../../components/toast";
import { Button, ConfirmDialog, Flag, IconButton, Modal, cx, money, plural, problemOf, timeLabel } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { readMessage, type ChatLine, type ChatTone } from "./chat";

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
  asserted: "Checks passed — the sign-out is next.",
  archived: "A hash-verified copy of the credential is archived.",
  sold: "The sale is on the books; logging out of Telegram.",
  signed_out: "Signed out from Telegram — session preserved in vault.",
  purged: "The working copy is verified.",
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

// `info` is the theme's own info ink, the violet the Status stamps and the tab counts use; this
// file and the Note dots had it as the accent blue, so one word meant two colours (§271).
const TONE_SOFT: Record<StickerTone, string> = {
  good: "bg-good-soft text-good",
  warn: "bg-warn-soft text-warn",
  bad: "bg-bad-soft text-bad",
  info: "bg-info-soft text-info",
  neutral: "bg-neutral-soft text-neutral",
};
const TONE_DOT: Record<StickerTone, string> = {
  good: "bg-good",
  warn: "bg-warn",
  bad: "bg-bad",
  info: "bg-info",
  neutral: "bg-line-strong",
};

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
    refetchInterval: (query) => (LIVE_RUN_STATES.has(query.state.data?.state ?? "") ? 1500 : false),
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
  const [isInternalMinimized, setIsInternalMinimized] = useState(false);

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

  const [confirmEmergencyStop, setConfirmEmergencyStop] = useState(false);

  const emergencyStop = useMutation({
    mutationFn: () => api.emergencyStopRun(runId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["live-run", runId] });
      queryClient.invalidateQueries({ queryKey: ["live-runs"] });
      queryClient.invalidateQueries({ queryKey: ["inventory"] });
      setConfirmEmergencyStop(false);
      toast.info("Emergency Stop Triggered", "Run halted immediately. Uncontacted accounts released back to stock.");
    },
    onError: (error) => toast.error("Could not emergency stop", problemOf(error)?.detail),
  });

  const running = LIVE_RUN_STATES.has(run?.state ?? "");

  /* What actually happened, counted from the sales rather than from `run.sold` — both chat
     buyers acknowledge a number long before they credit it, so the ledger's counter answered a
     different question. A refused sale is not a sale (D62), here or on the server: this is the
     rule `run.booked` counts by, so the money beside it — `run.booked_cents`, the figure the
     board, the Dashboard and the bell print too — is the money of exactly these. It was not,
     and the console read *1 sold · $1.20 pending* over one $0.60 sale (§271). */
  const booked = useMemo(
    () => offers.filter((offer) => offer.sale && offer.verdict !== "rejected"),
    [offers],
  );
  const money_cents = run?.booked_cents ?? 0;
  const confirmed = booked.filter((offer) => offer.sale?.verified_at).length;

  /* What has actually finished, for the plane. `offered` counts what went *out*, which runs
     ahead of what has come back, so a bar built on it reads complete while the buyer types. */
  const done = offers.filter((offer) => !offer.stage || offer.stage === "done").length;
  const total = Math.max(run?.candidate_count ?? 0, offers.length);

  /* A sale landing while the console is open is worth a moment: confetti over the phone. Only
     one that *lands* — a run opened after the fact shows its stickers, not a party. */
  const seenBooked = useRef<Set<number> | null>(null);
  const [cheer, setCheer] = useState<number | null>(null);
  useEffect(() => {
    if (!run) return;
    const now = new Set(booked.map((offer) => offer.offer_id));
    if (seenBooked.current === null) {
      seenBooked.current = now;
      return;
    }
    const fresh = [...now].find((id) => !seenBooked.current?.has(id));
    seenBooked.current = now;
    if (fresh !== undefined) setCheer(fresh);
  }, [run, booked]);
  /* The party ends on its own clock. The timer used to belong to the effect above, whose
     cleanup runs on every poll: the next one, 1.5s into a 2.4s party, cancelled the timer that
     ends it, the cheer never cleared, and the sale after it got no confetti at all (§271). A
     new sale restarts the clock, and the confetti — keyed on the sale — plays again. */
  useEffect(() => {
    if (cheer === null) return;
    const timer = window.setTimeout(() => setCheer(null), 2400);
    return () => window.clearTimeout(timer);
  }, [cheer]);

  const tally = useMemo(() => {
    const count = (test: (offer: LiveOffer) => boolean) => offers.filter(test).length;
    /* Each account in exactly one chip, the one its sticker would put it in. A blocked account
       with a sale booked is sold and waiting on a sign-out, and it was counted as failed as well
       — *1 sold* and *1 failed* about one account. A rehearsal is not *no sale* (§271). */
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

  if (isInternalMinimized) {
    return (
      <div className="fixed bottom-5 right-6 z-50 flex items-center gap-3.5 rounded-full border border-accent/40 bg-surface/95 px-4 py-2.5 shadow-[0_12px_36px_rgba(0,0,0,0.5)] backdrop-blur-md animate-in slide-in-from-bottom-5">
        <div className="flex items-center gap-2.5">
          <span className="relative flex h-8 w-8 items-center justify-center rounded-full bg-accent/15">
            <img src="/saba_logo.svg" alt="Saba" className="h-5 w-5 object-contain" />
            <span className="absolute -top-0.5 -right-0.5 flex h-2.5 w-2.5">
              <span className={cx("animate-ping absolute inline-flex h-full w-full rounded-full opacity-75", running ? "bg-good" : "bg-muted")} />
              <span className={cx("relative inline-flex rounded-full h-2.5 w-2.5", running ? "bg-good" : "bg-muted")} />
            </span>
          </span>
          <div>
            <p className="text-xs font-bold text-ink">
              Selling to {run?.display_name ?? run?.buyer ?? "Buyer"}
            </p>
            <p className="text-2xs text-muted">
              {done}/{total} done · <span className="font-mono text-good font-semibold">{booked.length} sold ({money(money_cents)})</span>
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1.5 pl-2 border-l border-line">
          <Button size="sm" variant="soft" onClick={() => setIsInternalMinimized(false)}>
            <Icon.OpenExternal size={12} {...ICON} />
            Restore
          </Button>
          <IconButton label="Close" onClick={onClose} size="sm">
            <Icon.X size={13} {...ICON} />
          </IconButton>
        </div>
      </div>
    );
  }

  return (
    <Modal
      width={isFullscreen ? "full" : "3xl"}
      isFullscreen={isFullscreen}
      onFullscreen={() => setIsFullscreen((prev) => !prev)}
      title={run ? `Automated Selling Workflow · ${run.display_name ?? run.buyer}` : "Automated Selling Workflow"}
      subtitle={
        run
          ? [
              booked.length
                ? `${booked.length} sold · ${money(money_cents)}${confirmed < booked.length ? " pending" : " confirmed"}`
                : run.dry_run
                  ? "Rehearsal mode — live offers simulated"
                  : running
                    ? "Automatic code relay & settlement verification in progress"
                    : "Run completed",
              stopReasonWords(run.stop_reason) ?? "",
            ]
              .filter(Boolean)
              .join(" · ")
          : "Loading selling run…"
      }
      icon={<Icon.Sell size={16} {...ICON} />}
      onClose={onClose}
      onMinimize={() => {
        if (onMinimize) onMinimize();
        else setIsInternalMinimized(true);
      }}
      head={
        run ? (
          <Journey
            offers={offers}
            total={total}
            done={done}
            running={running}
            failed={run.state === "failed"}
            activeId={activeId}
            via={run.seller_label ?? run.seller_phone}
            onPick={setPicked}
          />
        ) : null
      }
      footer={
        <>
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
              <span className="hidden text-xs text-faint lg:inline">
                {freeSellers.length ? `${plural(freeSellers.length, "account")} free` : "every account is busy"}
              </span>
            </span>
          )}
          <Button onClick={onClose}>Close</Button>
          {running && (
            <>
              <Button variant="default" loading={stop.isPending} onClick={() => stop.mutate()} title="Finish current account cleanly, then stop">
                <Icon.Fail size={12} {...ICON} />
                Stop gracefully
              </Button>
              <Button
                variant="danger"
                loading={emergencyStop.isPending}
                onClick={() => setConfirmEmergencyStop(true)}
                title="Immediately halt the run and release remaining accounts"
              >
                <Icon.Alert size={12} {...ICON} />
                Emergency Stop
              </Button>
            </>
          )}
        </>
      }
    >
      <div className="space-y-3">
        {run?.dry_run && (
          <p className="flex items-center gap-1.5 rounded-[8px] border border-line bg-sunken px-3 py-2 text-sm text-muted">
            <Icon.Lab size={14} {...ICON} className="shrink-0 text-accent" />
            <span>A rehearsal — the buyer is greeted, and the number and the login code are never sent.</span>
          </p>
        )}
        {run?.state === "failed" && (
          <p className="flex items-start gap-1.5 rounded-[8px] border border-bad-line bg-bad-soft px-3 py-2 text-sm text-bad">
            <Icon.Fail size={14} {...ICON} className="shrink-0 text-bad mt-0.5" />
            <span>
              <span className="font-semibold">The run failed.</span>{" "}
              {run.error ?? "Every account below says where it got to; nothing was handed over after the error."}
            </span>
          </p>
        )}
        {run?.stop_reason === "emergency_stopped" && (
          <p className="flex items-center gap-1.5 rounded-[8px] border border-bad-line bg-bad-soft px-3 py-2 text-sm text-bad">
            <Icon.Alert size={14} {...ICON} className="shrink-0 text-bad" />
            <span>
              <span className="font-semibold">Emergency Stopped:</span> Workflow was halted immediately by operator request.
            </span>
          </p>
        )}
        {/* Ticked, but never taken — otherwise the strip shows three stops for five numbers. */}
        {(run?.skipped?.length ?? 0) > 0 && (
          <details className="rounded-[8px] border border-line bg-sunken px-3 py-2 text-sm">
            <summary className="flex cursor-pointer items-center gap-1.5 text-muted">
              <Icon.Pending size={13} {...ICON} className="shrink-0 text-faint" />
              <span>{plural(run!.skipped.length, "ticked account")} not offered</span>
            </summary>
            <ul className="mt-1.5 space-y-0.5">
              {run!.skipped.map((entry) => (
                <li key={entry.phone_masked} className="flex items-baseline justify-between gap-3">
                  <span className="font-mono text-ink">{entry.phone_masked}</span>
                  <span className="truncate text-faint">{entry.reason}</span>
                </li>
              ))}
            </ul>
          </details>
        )}

        {run && <Tally tally={tally} money_cents={money_cents} confirmed={confirmed} />}

        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_300px]">
          <div className="flex min-w-0 flex-col gap-3">
            <AccountList
              offers={offers}
              loading={live.isLoading}
              selectedId={picked ?? activeId}
              activeId={running ? activeId : null}
              running={running}
              onPick={setPicked}
            />
            {/* Keyed: *Mark as read* pressed for one account is not an answer for the next,
                and the button stayed hidden for every account after it (§271). */}
            {current && <Facts key={current.offer_id} offer={current} />}
          </div>
          <Phone
            buyer={run?.display_name ?? run?.buyer ?? "Buyer"}
            offer={current}
            running={running}
            cheer={cheer}
          />
        </div>
      </div>

      {confirmEmergencyStop && (
        <ConfirmDialog
          title="Emergency Stop Workflow"
          tone="danger"
          confirmLabel="Halt Immediately"
          loading={emergencyStop.isPending}
          onConfirm={() => emergencyStop.mutate()}
          onCancel={() => setConfirmEmergencyStop(false)}
          body={
            <div className="space-y-2 text-sm">
              <p className="font-medium text-ink">
                Are you sure you want to trigger an immediate emergency halt?
              </p>
              <p className="text-xs text-muted leading-relaxed">
                This will abort the selling loop immediately. Any accounts queued or not yet handed over to the buyer bot will be instantly unreserved and released back to active inventory.
              </p>
            </div>
          }
        />
      )}
    </Modal>
  );
}

/* --------------------------------------------------------------- the strip */

/** The run's road: a stop per account, coloured by how it went, and a paper plane that flies to
 *  the one in flight — or lands at the end. The fill is what has *come back*, not what went out. */
function Journey({
  offers,
  total,
  done,
  running,
  failed,
  activeId,
  via,
  onPick,
}: {
  offers: LiveOffer[];
  total: number;
  done: number;
  running: boolean;
  failed: boolean;
  activeId: number | null;
  via: string | null;
  onPick: (id: number) => void;
}) {
  const stops = Math.max(total, 1);
  const activeIndex = offers.findIndex((offer) => offer.offer_id === activeId);
  // Where the plane is: over the account in flight, or at the end once the run has finished.
  const at = running && activeIndex >= 0 ? (activeIndex + 0.5) / stops : done >= stops ? 1 : done / stops;
  const drawStops = stops <= 30;
  return (
    <div className="flex items-center gap-3">
      <div className="relative h-8 min-w-0 flex-1">
        {/* The road is a progress bar to a screen reader too, as the `Progress` bar it
            replaced was (§271): how many of the run's accounts have come back. */}
        <div
          role="progressbar"
          aria-label="Accounts finished"
          aria-valuemin={0}
          aria-valuemax={stops}
          aria-valuenow={Math.min(done, stops)}
          aria-valuetext={`${done} of ${total}`}
          className="absolute inset-x-3 top-1/2 h-[5px] -translate-y-1/2 overflow-hidden rounded-full bg-sunken"
        >
          <div
            className={cx(
              "h-full rounded-full transition-[width] duration-700 ease-out",
              failed ? "bg-bad" : running ? "journey-fill" : "bg-good",
            )}
            style={{ width: `${(done / stops) * 100}%` }}
          />
        </div>
        {drawStops && (
          <div className="absolute inset-x-3 top-1/2 flex -translate-y-1/2 justify-around">
            {Array.from({ length: stops }, (_, index) => {
              const offer = offers[index];
              const look = offer ? sticker(offer, running) : null;
              return offer ? (
                // The tip is the stop's name, which its `aria-label` already says — described
                // as well, every stop was read out twice (§271).
                <Tooltip key={offer.offer_id} tip={`${offer.phone_masked} · ${look?.word}`} describes={false}>
                  <button
                    type="button"
                    aria-label={`${offer.phone_masked}: ${look?.word}`}
                    onClick={() => onPick(offer.offer_id)}
                    className={cx(
                      "h-[11px] w-[11px] rounded-full border-2 border-raised transition-transform hover:scale-125",
                      TONE_DOT[look?.tone ?? "neutral"],
                      look?.busy && "journey-now",
                    )}
                  />
                </Tooltip>
              ) : (
                <span key={`stop-${index}`} className="h-[11px] w-[11px] rounded-full border-2 border-raised bg-line" />
              );
            })}
          </div>
        )}
        <span
          aria-hidden
          className={cx("journey-plane absolute top-1/2 -translate-y-1/2 flex items-center justify-center leading-none", !running && "journey-landed")}
          style={{ left: `calc(12px + (100% - 24px) * ${Math.min(1, Math.max(0, at))})` }}
        >
          {running ? (
            <Icon.Sell size={16} {...ICON} className="text-accent -rotate-45" />
          ) : failed ? (
            <Icon.Fail size={16} {...ICON} className="text-bad" />
          ) : (
            <Icon.Ok size={16} {...ICON} className="text-good" />
          )}
        </span>
      </div>
      <span className="shrink-0 tabular-nums text-sm text-muted">
        <span className="font-semibold text-ink">{done}</span> of {total}
      </span>
      {via && (
        <Tooltip tip="The connected account this run is speaking through" focusable>
          <span className="hidden shrink-0 truncate text-xs text-faint sm:block">via {via}</span>
        </Tooltip>
      )}
    </div>
  );
}

/** The run so far, in stickers — only the ones that have happened. */
function Tally({
  tally,
  money_cents,
  confirmed,
}: {
  tally: {
    sold: number;
    duplicate: number;
    refused: number;
    failed: number;
    rehearsed: number;
    nothing: number;
  };
  money_cents: number;
  confirmed: number;
}) {
  const chips: { key: string; icon: ReactNode; text: string; tone: StickerTone }[] = [];
  if (tally.sold)
    chips.push({
      key: "sold",
      icon: <Icon.Sparkles size={13} {...ICON} />,
      text: `${tally.sold} sold · ${money(money_cents)} ${
        confirmed >= tally.sold ? "confirmed" : confirmed === 0 ? "pending" : `· ${confirmed} confirmed`
      }`,
      tone: "good",
    });
  if (tally.duplicate) chips.push({ key: "dup", icon: <Icon.Copy size={13} {...ICON} />, text: `${tally.duplicate} already had`, tone: "neutral" });
  if (tally.refused) chips.push({ key: "ref", icon: <Icon.Blocked size={13} {...ICON} />, text: `${tally.refused} refused`, tone: "bad" });
  if (tally.failed) chips.push({ key: "fail", icon: <Icon.Fail size={13} {...ICON} />, text: `${tally.failed} failed`, tone: "bad" });
  if (tally.rehearsed)
    chips.push({ key: "reh", icon: <Icon.Lab size={13} {...ICON} />, text: `${tally.rehearsed} rehearsed`, tone: "neutral" });
  if (tally.nothing) chips.push({ key: "none", icon: <Icon.Minus size={13} {...ICON} />, text: `${tally.nothing} no sale`, tone: "neutral" });
  if (chips.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {chips.map((chip) => (
        <span
          // Keyed on the words, so a count that moves pops.
          key={`${chip.key}:${chip.text}`}
          className={cx("sticker-pop inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-sm font-medium", TONE_SOFT[chip.tone])}
        >
          <span aria-hidden className="inline-flex shrink-0 items-center">{chip.icon}</span>
          {chip.text}
        </span>
      ))}
    </div>
  );
}

/** Every account in the run, as a card with its sticker. The one in flight breathes; the one
 *  shown on the phone is outlined. */
function AccountList({
  offers,
  loading,
  selectedId,
  activeId,
  running,
  onPick,
}: {
  offers: LiveOffer[];
  loading: boolean;
  selectedId: number | null;
  activeId: number | null;
  running: boolean;
  onPick: (id: number) => void;
}) {
  if (offers.length === 0)
    return (
      <p className="rounded-[10px] border border-dashed border-line px-3 py-6 text-center text-sm text-muted">
        {loading ? "Reading the run…" : "🕐 The run has not reached an account yet."}
      </p>
    );
  return (
    <ol className="console-scroll grid max-h-[272px] gap-1.5 pr-1 sm:grid-cols-2">
      {offers.map((offer, index) => {
        const look = sticker(offer, running);
        const selected = offer.offer_id === selectedId;
        return (
          <li key={offer.offer_id}>
            <button
              type="button"
              onClick={() => onPick(offer.offer_id)}
              aria-pressed={selected}
              className={cx(
                "press flex w-full items-center gap-2 rounded-[10px] border px-2.5 py-2 text-left transition-colors",
                selected ? "border-accent-line bg-accent-soft" : "border-line bg-surface hover:border-line-strong hover:bg-sunken",
                offer.offer_id === activeId && "console-live",
              )}
            >
              <span className="w-4 shrink-0 text-right font-mono text-2xs text-faint">{index + 1}</span>
              <Flag iso={offer.country_iso} />
              <span className="min-w-0 flex-1 truncate font-mono text-sm text-ink">{offer.phone_masked}</span>
              <span
                key={look.word}
                className={cx("sticker-pop inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-2xs font-semibold", TONE_SOFT[look.tone])}
              >
                <span aria-hidden className="inline-flex shrink-0 items-center">{look.icon}</span>
                {look.word}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

/** The four facts about the account on the phone, and the one act it may need. */
function Facts({ offer }: { offer: LiveOffer }) {
  const dim = dimensions(offer);
  const toast = useToast();
  const queryClient = useQueryClient();
  /* A reply nobody could place is "waiting on a person" until somebody says they read it. Not a
     receipt: the server's own count has excluded an acknowledged hand-over since D29, and a
     button on every successful one moved no number anywhere. */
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
      toast.success("Marked as read", "It no longer counts as a reply nobody has looked at.");
    },
    onError: (error) => toast.error("Could not mark it", problemOf(error)?.detail),
  });

  const facts: [ReactNode, string, string][] = [
    [<Icon.Inventory size={12} {...ICON} className="inline mr-1 text-faint shrink-0" />, "Account", dim.account],
    [<Icon.Buyers size={12} {...ICON} className="inline mr-1 text-faint shrink-0" />, "Buyer", dim.buyer],
    [<Icon.Verify size={12} {...ICON} className="inline mr-1 text-faint shrink-0" />, "Verification", dim.verification],
    [<Icon.Money size={12} {...ICON} className="inline mr-1 text-faint shrink-0" />, "Money", dim.revenue],
  ];
  const settlement = offer.detail?.startsWith("settlement:")
    ? (SETTLEMENT_STEP[offer.detail.slice("settlement:".length)] ?? "Going through the one-way door.")
    : null;

  return (
    <section className="rounded-[12px] border border-line bg-surface p-3">
      <header className="mb-2 flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-2">
          <Flag iso={offer.country_iso} />
          <span className="truncate font-mono text-md font-semibold text-ink">{offer.phone_masked}</span>
        </span>
        {needsReading && (
          <Button size="sm" loading={review.isPending} onClick={() => review.mutate()}>
            <Icon.Check size={11} {...ICON} />
            Mark as read
          </Button>
        )}
      </header>
      <dl className="grid grid-cols-2 gap-1.5">
        {facts.map(([icon, name, value]) => (
          <div key={name} className="rounded-[8px] bg-sunken px-2.5 py-1.5">
            <dt className="flex items-center text-2xs uppercase tracking-wide text-faint">
              <span aria-hidden>{icon}</span>
              {name}
            </dt>
            <dd className="mt-0.5 truncate text-sm font-medium text-ink" title={value}>
              {value}
            </dd>
          </div>
        ))}
      </dl>
      {(settlement || (offer.detail && !settlement)) && (
        // The hover repeats a detail the two lines may have cut — never the settlement's own
        // token, which is a resume marker for the worker and not a sentence (§271).
        <p className="mt-2 line-clamp-2 text-xs text-muted" title={settlement ? undefined : (offer.detail ?? undefined)}>
          {settlement ?? offer.detail}
        </p>
      )}
    </section>
  );
}

/* ---------------------------------------------------------------- the phone */

/** The account's conversation with the buyer, on a phone. */
function Phone({
  buyer,
  offer,
  running,
  cheer,
}: {
  buyer: string;
  offer: LiveOffer | null;
  running: boolean;
  /** The sale that just landed, while its confetti plays. */
  cheer: number | null;
}) {
  const lines = useMemo(
    () =>
      (offer?.timeline ?? []).map((entry, index) => ({
        // This account's own number, so a verdict about the one before it says whose it is.
        ...readMessage(entry, offer?.phone_masked),
        at: entry.at,
        key: `${index}:${entry.at}`,
      })),
    [offer],
  );
  // The buyer is "typing" while it is the buyer's turn in a run that is still going.
  const typing = !!(running && offer?.stage && WAITING.has(offer.stage));

  /* Which lines were already there when this conversation came on screen: those arrive as a
     quick cascade, and anything after them pops in on its own, when it lands. */
  const view = useRef<{ id: number | null; first: number }>({ id: null, first: 0 });
  if (view.current.id !== (offer?.offer_id ?? null)) view.current = { id: offer?.offer_id ?? null, first: lines.length };

  /* Keep the newest line in view — unless the operator has scrolled *up* to read. Only an upward
     move lets go: the first cut asked "am I near the bottom?" on every scroll event, and its own
     smooth scroll to the bottom starts from the top, so the first event said *no* and the chat
     stopped short of the receipt it was scrolling to. A new conversation lands at the bottom at
     once; a line arriving in one already open glides there. */
  const scroller = useRef<HTMLDivElement | null>(null);
  const stick = useRef(true);
  const lastTop = useRef(0);
  const shown = useRef<number | null>(null);
  useEffect(() => {
    const box = scroller.current;
    if (!box) return;
    const fresh = shown.current !== (offer?.offer_id ?? null);
    shown.current = offer?.offer_id ?? null;
    if (fresh) stick.current = true;
    if (!stick.current) return;
    const bottom = () => box.scrollTo({ top: box.scrollHeight, behavior: fresh ? "auto" : "smooth" });
    bottom();
    // Again once the cascade has laid itself out and any emoji has taken its width.
    const frame = requestAnimationFrame(bottom);
    const later = window.setTimeout(bottom, 700);
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(later);
    };
  }, [lines.length, typing, offer?.offer_id]);

  return (
    <div className="phone mx-auto" role="group" aria-label={`The conversation with ${buyer}`}>
      <div className="phone-screen">
        <span className="phone-island" aria-hidden />
        <StatusBar />
        <div className="phone-head">
          <Icon.ChevronLeft size={16} {...ICON} className="shrink-0 text-accent" />
          <span className="phone-avatar flex items-center justify-center" aria-hidden>
            <Icon.Buyers size={16} {...ICON} />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-semibold text-ink">{buyer}</span>
            <span className={cx("block truncate text-2xs", typing ? "text-accent" : "text-faint")}>
              {offer ? (
                typing ? (
                  "typing…"
                ) : offer.stage && offer.stage !== "done" ? (
                  <>
                    {label(offer.stage)}
                    {offer.stage_at && <Elapsed since={offer.stage_at} />}
                  </>
                ) : (
                  "bot"
                )
              ) : (
                "bot"
              )}
            </span>
          </span>
          {offer && <Flag iso={offer.country_iso} />}
        </div>

        <div
          ref={scroller}
          role="log"
          aria-label={`Messages with ${buyer}`}
          className="phone-chat"
          onScroll={(event) => {
            const box = event.currentTarget;
            // At the bottom is at the bottom, however it got there. A conversation that gets
            // shorter clamps the scroll *up* with nobody touching it — the next account coming
            // on, the typing dots going — and read as the operator scrolling away, it left the
            // chat behind for good (§271). Only a move up from above the last lines lets go.
            if (box.scrollHeight - box.scrollTop - box.clientHeight < 48) stick.current = true;
            else if (box.scrollTop < lastTop.current - 1) stick.current = false;
            lastTop.current = box.scrollTop;
          }}
        >
          {!offer ? (
            <p className="chat-note flex items-center justify-center gap-1.5">
              <Icon.Clock size={13} {...ICON} className="shrink-0 text-faint" />
              Waiting for the run to reach an account
            </p>
          ) : lines.length === 0 ? (
            <p className="chat-note flex items-center justify-center gap-1.5">
              <Icon.Email size={13} {...ICON} className="shrink-0 text-faint" />
              Nothing sent yet
            </p>
          ) : (
            lines.map((line, index) => (
              <Bubble
                key={`${offer.offer_id}:${line.key}`}
                line={line}
                at={line.at}
                delay={index < view.current.first ? Math.min(index, 12) * 55 : 0}
              />
            ))
          )}
          {typing && (
            <div className="flex justify-start">
              <span className="chat-bubble chat-in chat-pop flex items-center gap-1 py-2.5" aria-label={`${buyer} is typing`}>
                <span className="typing-dot" />
                <span className="typing-dot" />
                <span className="typing-dot" />
              </span>
            </div>
          )}
        </div>

        <div className="phone-input" aria-hidden>
          <span className="min-w-0 flex-1 truncate rounded-full bg-sunken px-3 py-1.5 text-xs text-faint">
            {running ? "Selling on its own…" : "Message"}
          </span>
          <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-accent text-accent-ink">
            <Icon.Sell size={13} {...ICON} />
          </span>
        </div>

        {cheer !== null && <Confetti key={cheer} />}
      </div>
    </div>
  );
}

/** The phone's clock. It and the stage's `Elapsed` are the only parts of the console that move
 *  every second, and each asks the shared clock itself — no host re-renders the console for
 *  them (the Runs page's page-wide ticker did, until §271). */
function StatusBar() {
  const now = useSecondClock();
  return (
    <div className="phone-status" aria-hidden>
      <span className="tabular-nums">{timeLabel(new Date(now).toISOString())}</span>
      <span className="flex items-center gap-1">
        <span className="phone-signal">
          <i />
          <i />
          <i />
          <i />
        </span>
        <span className="phone-battery">
          <i />
        </span>
      </span>
    </div>
  );
}

/** How long the account has been at its stage, ticking. */
function Elapsed({ since }: { since: string }) {
  const now = useSecondClock();
  return <span className="ml-1 font-mono tabular-nums">{mmss(now - Date.parse(since))}</span>;
}

/** One line of the conversation. */
function Bubble({ line, at, delay }: { line: ChatLine; at: string; delay: number }) {
  const style = delay ? { animationDelay: `${delay}ms` } : undefined;
  const when = Number.isNaN(Date.parse(at)) ? "" : timeLabel(at);
  if (line.side === "note")
    return (
      <Tooltip tip={line.original}>
        <p className={cx("chat-note chat-pop", NOTE_TONE[line.tone])} style={style}>
          {line.emoji && <span aria-hidden className="mr-1">{line.emoji}</span>}
          {line.text}
        </p>
      </Tooltip>
    );
  const mine = line.side === "out";
  return (
    <div className={cx("flex", mine ? "justify-end" : "justify-start")}>
      <Tooltip tip={line.original}>
        <div
          className={cx("chat-bubble chat-pop", mine ? "chat-out" : cx("chat-in", IN_TONE[line.tone]))}
          style={style}
        >
          <BubbleBody line={line} />
          <span className="chat-time">
            {when}
            {mine && <Icon.CheckCheck size={12} {...ICON} className="ml-0.5 inline" />}
          </span>
        </div>
      </Tooltip>
    </div>
  );
}

const IN_TONE: Record<ChatTone, string> = {
  good: "chat-in-good",
  warn: "chat-in-warn",
  bad: "chat-in-bad",
  info: "",
  neutral: "",
};
const NOTE_TONE: Record<ChatTone, string> = {
  good: "text-good",
  warn: "text-warn",
  bad: "text-bad",
  info: "text-info",
  neutral: "",
};

function BubbleBody({ line }: { line: ChatLine }) {
  switch (line.kind) {
    case "command":
      return <span className="font-mono text-xs font-semibold opacity-90">{line.text}</span>;
    case "number":
      return (
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="inline-flex shrink-0 text-faint"><Icon.Mobile size={13} {...ICON} /></span>
          <span className="font-mono text-md font-semibold tracking-wide">{line.text}</span>
        </span>
      );
    case "code":
      return (
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="inline-flex shrink-0 text-faint"><Icon.Otp size={13} {...ICON} /></span>
          <span className="code-dots" aria-label="the login code, never shown">
            ● ● ● ● ●
          </span>
        </span>
      );
    case "receipt":
      return (
        <span className="block">
          <span className="flex items-center gap-1.5 font-semibold text-good">
            <span aria-hidden className="inline-flex shrink-0"><Icon.Ok size={14} {...ICON} /></span>
            {line.text}
          </span>
          {(line.price || line.confirmsIn) && (
            <span className="mt-1 flex flex-wrap gap-1">
              {line.price && (
                <span className="chat-chip inline-flex items-center gap-1">
                  <Icon.Money size={11} {...ICON} /> {line.price}
                </span>
              )}
              {line.confirmsIn && (
                <span className="chat-chip inline-flex items-center gap-1">
                  <Icon.Clock size={11} {...ICON} /> confirms in {line.confirmsIn}
                </span>
              )}
            </span>
          )}
        </span>
      );
    case "wait":
      return (
        <span className="flex items-center gap-1.5 italic opacity-80">
          <span aria-hidden>⏳</span>
          {line.text}
        </span>
      );
    default:
      return (
        <span className={cx("flex items-start gap-1.5", line.kind === "paid" && "font-semibold")}>
          {line.emoji && <span aria-hidden>{line.emoji}</span>}
          <span className="min-w-0">{line.text}</span>
        </span>
      );
  }
}

/** A sale that landed while the console was open. Colours from the theme, pieces spread by a
 *  fixed pattern rather than at random, so two renders never disagree. */
function Confetti() {
  const colours = ["var(--c-good)", "var(--c-accent)", "var(--c-warn)", "var(--c-bad)", "var(--c-info)"];
  return (
    <div className="pointer-events-none absolute inset-0 z-10 overflow-hidden" aria-hidden>
      {Array.from({ length: 22 }, (_, index) => {
        const angle = (index / 22) * Math.PI * 2;
        const reach = 70 + ((index * 37) % 60);
        return (
          <span
            key={index}
            className="confetti-piece"
            style={
              {
                background: colours[index % colours.length],
                "--dx": `${Math.round(Math.cos(angle) * reach)}px`,
                "--dy": `${Math.round(Math.sin(angle) * reach + 90)}px`,
                "--rot": `${(index * 97) % 540 - 270}deg`,
                animationDelay: `${(index % 5) * 30}ms`,
              } as React.CSSProperties
            }
          />
        );
      })}
      <span className="cheer inline-flex items-center gap-1.5">
        <Icon.Sparkles size={16} {...ICON} /> Sold!
      </span>
    </div>
  );
}
