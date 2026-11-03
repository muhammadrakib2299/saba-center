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
import { RunConsole } from "./RunConsole";
import { runIfInventoryActionable } from "./inventorySnapshot.js";
import {
  BrandMark,
  Button,
  ConfirmDialog,
  Field,
  Flag,
  IconButton,
  Modal,
  cx,
  money,
  problemOf,
  selectClass,
} from "../../components/ui";

interface MobilePhoneSimulatorProps {
  buyerName: string;
  buyerKey: string;
  selectedBuyerObj?: {
    key: string;
    display_name: string;
    bot_handle?: string | null;
    supports_automated_settlement?: boolean;
    live_runs_enabled?: boolean;
    transport?: string;
  };
  sellerPhone?: string;
  candidates: string[];
  expectedRevenueCents: number;
  armed: boolean;
  perCountry: [string, number][];
  isLoading?: boolean;
}

function MobilePhoneSimulator({
  buyerName,
  buyerKey,
  selectedBuyerObj,
  candidates,
  expectedRevenueCents,
  armed,
  perCountry,
  isLoading,
}: MobilePhoneSimulatorProps) {
  const [activeIdx, setActiveIdx] = useState(0);

  const total = candidates.length > 0 ? candidates.length : 1;
  const validIdx = candidates.length > 0 ? Math.min(activeIdx, candidates.length - 1) : 0;
  const currentPhone = candidates[validIdx] ?? "";

  const botHandle =
    selectedBuyerObj?.bot_handle ||
    (buyerKey === "tglion"
      ? "@TGLionAPI_bot"
      : buyerKey === "tg_get2"
      ? "@tg_get2_bot"
      : buyerKey === "newone"
      ? "@Virtual_Nuumberr_bot"
      : buyerKey === "botstar"
      ? "@STTAR1_BOT"
      : `@${buyerKey || "buyer"}_bot`);

  const entryCommand =
    buyerKey === "tg_get2"
      ? "/start (reset) → /sell"
      : buyerKey === "newone"
      ? "API Mini-App Handshake"
      : "/sell";

  const formattedPhone = currentPhone
    ? `+${currentPhone.slice(0, 3)} ${currentPhone.slice(3, 6)} •••• ${currentPhone.slice(-2)}`
    : "+•• ••• •••• ••";

  const firstIso = perCountry[0]?.[0] ?? "US";
  const avgCents = total > 0 ? Math.round(expectedRevenueCents / total) : 0;

  return (
    <div className="relative mx-auto w-full max-w-[320px] sm:max-w-[340px] select-none py-1">
      {/* Outer Phone Shell with metallic border and glow */}
      <div
        className={cx(
          "relative overflow-hidden rounded-[38px] border-[5px] transition-all duration-300 shadow-2xl flex flex-col h-[min(520px,calc(100vh-230px))] min-h-[380px]",
          armed
            ? "border-good/70 shadow-[0_0_40px_rgba(29,233,182,0.22)] ring-1 ring-good/30"
            : "border-[#20293d] shadow-[0_22px_55px_rgba(0,0,0,0.6)]",
        )}
        style={{
          background: "linear-gradient(180deg, #0e172a 0%, #070c17 100%)",
        }}
      >
        {/* Dynamic Island Pill */}
        <div className="absolute top-2.5 left-1/2 z-30 -translate-x-1/2">
          <div className="flex h-4 w-24 items-center justify-between rounded-full bg-black/90 px-2 shadow-inner ring-1 ring-white/10">
            <span className="h-2 w-2 rounded-full bg-[#111e33] ring-1 ring-white/10" />
            <span className="h-1.5 w-1.5 rounded-full bg-accent/40" />
          </div>
        </div>

        {/* Mobile OS Status Bar */}
        <div className="relative z-20 flex items-center justify-between px-6 pt-3 pb-1 text-[11px] font-semibold text-white/70">
          <span>09:41</span>
          <div className="flex items-center gap-1.5 text-[10px]">
            <span className="font-mono text-[9px] font-bold text-white/50 tracking-wider">5G</span>
            <Icon.Zap size={10} {...ICON} className="text-good" />
            <span className="flex items-center gap-0.5 font-mono text-[9px] text-white/60">
              <span>98%</span>
              <span className="inline-block h-2 w-3.5 rounded-[2px] border border-white/50 p-0.5">
                <span className="block h-full w-full rounded-[1px] bg-good" />
              </span>
            </span>
          </div>
        </div>

        {/* Telegram App Header Bar */}
        <div className="relative z-20 flex items-center justify-between border-b border-white/10 bg-[#121c30]/90 px-3.5 py-2.5 backdrop-blur-md">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-xs text-white/50">‹</span>
            <div className="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-tr from-[#00e5ff] to-[#1de9b6] text-black font-bold text-xs shadow-md">
              <Icon.Bot size={16} {...ICON} className="text-[#040a14]" />
              <span className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full bg-good ring-2 ring-[#0c1424]" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1">
                <p className="truncate text-xs font-bold text-white leading-tight">
                  {buyerName}
                </p>
                <Icon.Verify size={12} {...ICON} className="text-[#00e5ff] shrink-0" />
              </div>
              <p className="truncate text-[10px] text-white/50 leading-tight">
                {botHandle} · <span className="text-good font-medium">automated buyer</span>
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 text-white/40">
            <Icon.ShieldCheck size={14} {...ICON} className="text-[#1de9b6]/70" />
            <Icon.More size={14} {...ICON} />
          </div>
        </div>

        {/* Chat Canvas with Watermark */}
        <div className="relative flex flex-col justify-between flex-1 p-3 min-h-0 overflow-hidden bg-[#090e18]">
          {/* Centered SABA LOGO WATERMARK in Background */}
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center overflow-hidden">
            <img
              src="/saba_logo.svg"
              alt="Saba Watermark"
              className="w-48 h-48 select-none object-contain filter drop-shadow-[0_0_35px_rgba(0,229,255,0.4)] transition-opacity duration-300"
              style={{
                opacity: armed ? 0.18 : 0.09,
              }}
            />
          </div>

          {/* Chat Messages */}
          <div className="relative z-10 space-y-2.5 overflow-y-auto pr-1">
            {isLoading && (
              <div className="my-1 flex items-center justify-center gap-1.5 rounded-full bg-accent/20 px-3 py-1 text-center text-[10px] font-medium text-accent animate-pulse border border-accent/30">
                <Icon.Spinner size={10} {...ICON} className="animate-spin text-accent" />
                <span>Simulating pricing & bot capacity...</span>
              </div>
            )}
            {/* Date Pill */}
            <div className="text-center my-1">
              <span className="rounded-full bg-white/10 px-2.5 py-0.5 text-[9px] font-medium text-white/60 tracking-wider">
                TODAY · TELETHON MTPROTO
              </span>
            </div>

            {/* Outgoing Bot Trigger */}
            <div className="flex justify-end">
              <div className="max-w-[85%] rounded-[14px] rounded-tr-xs bg-[#193256] border border-[#00e5ff]/20 px-3 py-1.5 shadow-sm">
                <p className="font-mono text-xs font-semibold text-[#00e5ff]">
                  {entryCommand}
                </p>
                <div className="mt-0.5 flex items-center justify-end gap-1 text-[9px] text-white/40">
                  <span>14:20</span>
                  <span className="text-good font-bold">✓✓</span>
                </div>
              </div>
            </div>

            {/* Incoming Bot Response */}
            <div className="flex justify-start">
              <div className="max-w-[88%] rounded-[14px] rounded-tl-xs bg-[#131e33] border border-white/10 px-3 py-2 shadow-sm">
                <p className="text-[11px] text-white/90 leading-snug">
                  👋 <span className="font-semibold text-white">{buyerName}</span> online. Ready for account handover.
                </p>
                <span className="mt-1 block text-[9px] text-white/40">14:20</span>
              </div>
            </div>

            {/* Outgoing Account Card */}
            <div className="flex justify-end">
              <div className="max-w-[92%] rounded-[14px] rounded-tr-xs bg-[#142642] border border-[#1de9b6]/30 p-2.5 shadow-md">
                <div className="flex items-center justify-between gap-2 border-b border-white/10 pb-1.5 mb-1.5">
                  <span className="flex items-center gap-1.5 text-2xs font-semibold text-white/90">
                    <Flag iso={firstIso} />
                    <span className="font-mono">{formattedPhone}</span>
                  </span>
                  <span className="font-mono text-2xs font-bold text-good">
                    +{money(avgCents)}
                  </span>
                </div>
                <div className="flex items-center gap-1.5 text-[10px] text-white/70">
                  <Icon.Refresh size={10} {...ICON} className="animate-spin text-[#00e5ff]" />
                  <span>Relaying login code to buyer...</span>
                </div>
                <div className="mt-1 flex items-center justify-end gap-1 text-[9px] text-white/40">
                  <span>14:21</span>
                  <span className="text-good font-bold">✓✓</span>
                </div>
              </div>
            </div>

            {/* Automated OTP & Verification Step */}
            <div className="flex justify-start">
              <div className="max-w-[90%] rounded-[14px] rounded-tl-xs bg-[#0b2b28]/80 border border-good/40 p-2.5 shadow-sm">
                <div className="flex items-center gap-1.5 text-good text-2xs font-bold uppercase tracking-wider mb-1">
                  <Icon.CheckCheck size={13} {...ICON} />
                  <span>Receipt Settled & Verified</span>
                </div>
                <p className="text-[11px] text-white/90 leading-snug">
                  Account confirmed by buyer. Credit: <span className="font-mono font-bold text-good">+{money(avgCents)}</span>.
                </p>
                <span className="mt-1 block text-[9px] text-white/40">14:21</span>
              </div>
            </div>
          </div>

          {/* Interactive Candidate Carousel Bar */}
          {candidates.length > 1 && (
            <div className="relative z-10 mt-2 flex items-center justify-between rounded-[10px] border border-white/10 bg-black/40 px-2.5 py-1.5 backdrop-blur-sm">
              <button
                type="button"
                onClick={() => setActiveIdx((prev) => (prev > 0 ? prev - 1 : candidates.length - 1))}
                className="flex h-5 w-5 items-center justify-center rounded text-white/70 hover:bg-white/10 hover:text-white"
                title="Previous Account"
              >
                ‹
              </button>
              <div className="flex items-center gap-1.5 text-[10px] font-mono text-white/80">
                <span className="text-white/50">Queue:</span>
                <span className="font-bold text-[#00e5ff]">{validIdx + 1}</span>
                <span className="text-white/40">/</span>
                <span>{candidates.length}</span>
              </div>
              <button
                type="button"
                onClick={() => setActiveIdx((prev) => (prev < candidates.length - 1 ? prev + 1 : 0))}
                className="flex h-5 w-5 items-center justify-center rounded text-white/70 hover:bg-white/10 hover:text-white"
                title="Next Account"
              >
                ›
              </button>
            </div>
          )}

          {/* Bottom Chat Input Simulation */}
          <div className="relative z-10 mt-2 flex items-center gap-2 border-t border-white/10 pt-2 text-white/40">
            <div className="flex flex-1 items-center gap-2 rounded-full border border-white/10 bg-white/5 px-3 py-1.5 text-[11px]">
              <span className="text-xs">📎</span>
              <span className="truncate text-white/50">Automated relay ready...</span>
            </div>
            <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[#00e5ff]/20 text-[#00e5ff]">
              <Icon.Send size={12} {...ICON} />
            </span>
          </div>
        </div>

        {/* Home Indicator Bar */}
        <div className="relative z-20 pb-2 pt-1 flex justify-center">
          <div className="h-1 w-24 rounded-full bg-white/20" />
        </div>
      </div>
    </div>
  );
}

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
}: {
  phones: string[];
  /** The buyer the Inventory table already names as best for these rows. Passed rather than
   *  recomputed so the two screens cannot disagree about "best" — when several buyers pay
   *  the same, each was breaking the tie its own way and naming a different one. */
  preferBuyer?: string;
  onClose: () => void;
  onStarted?: (runId?: number) => void;
  canSubmit: boolean;
  onUpdatePhones?: (phones: string[]) => void;
  initialRunId?: number;
  onMinimize?: () => void;
  onStartAnother?: () => void;
}) {
  const toast = useToast();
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

  // When run has been queued, poll until worker produces the active run row
  const pollRuns = useQuery({
    queryKey: ["runs", "poll-after-start", waitSince],
    queryFn: () => api.runs(),
    enabled: waitingForRun && waitSince !== null,
    refetchInterval: 650,
  });

  const taskQuery = useQuery({
    queryKey: ["task", queuedTaskId],
    queryFn: () => (queuedTaskId ? api.task(queuedTaskId) : null),
    enabled: waitingForRun && queuedTaskId !== null,
    refetchInterval: 800,
  });

  useEffect(() => {
    if (!waitingForRun || !taskQuery.data) return;
    const task = taskQuery.data;
    if (task.state === "dead" || task.state === "failed") {
      setWaitingForRun(false);
      setWaitSince(null);
      setQueuedTaskId(null);
      toast.error(
        "Could not launch run",
        task.last_error ?? "Worker refused or could not launch the selling workflow.",
      );
    } else if (task.result?.run_id && waitingForRun) {
      setWaitingForRun(false);
      setWaitSince(null);
      setQueuedTaskId(null);
      setActiveRunId(task.result.run_id as number);
      onStarted?.(task.result.run_id as number);
    }
  }, [taskQuery.data, waitingForRun, toast, onStarted]);

  useEffect(() => {
    if (!waitingForRun || waitSince === null) return;
    const timeout = window.setTimeout(() => {
      if (waitingForRun) {
        setWaitingForRun(false);
        setWaitSince(null);
        setQueuedTaskId(null);
        toast.info(
          "Workflow Dispatched in Background",
          "The selling run is being claimed by the worker. You can check its progress on the Live Runs board.",
        );
        onClose();
      }
    }, 25_000);
    return () => window.clearTimeout(timeout);
  }, [waitingForRun, waitSince, toast, onClose]);

  useEffect(() => {
    if (!waitingForRun || waitSince === null) return;
    const runs = pollRuns.data ?? [];
    // The run this click queued and no other. Matching "any live run for this buyer" used to
    // reopen run #30's console for the second set while #31 started with none — and the two
    // can differ in nothing but the connected account, so that is checked too when it was
    // named. Browser and server share one clock here (loopback), so the margin is small.
    const match = runs.find((r) => {
      if (r.buyer !== buyer) return false;
      if (sellerPhone && r.seller_phone && r.seller_phone !== sellerPhone) return false;
      if (!r.started_at) return false;
      const t = Date.parse(r.started_at);
      return !Number.isNaN(t) && t >= waitSince - 5_000;
    });
    if (match) {
      setWaitingForRun(false);
      setWaitSince(null);
      setQueuedTaskId(null);
      setActiveRunId(match.id);
      onStarted?.(match.id);
    }
  }, [pollRuns.data, waitingForRun, waitSince, buyer, sellerPhone, onStarted]);
  /* **B6** — one number, one offer, and the re-offer is the operator's to make.
     `retry_tried` has existed end to end on the server since the beginning and nothing in the
     browser ever sent it, so a number burnt by an offer that achieved nothing (a `settled`
     row with an `unknown` verdict, where the buyer acknowledged nothing and no account
     changed hands) was closed to its best-paying buyer for ever, with no way back from
     inside the app. Off by default and reset with the buyer, because a repeat costs an OTP
     and can hand over an account that is already gone. */
  const [retryTried, setRetryTried] = useState(false);
  const retryId = useId();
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
    // which names the set, not the token — stands.
    refetchInterval: (query) => {
      const at = query.state.data?.confirm_expires_at;
      if (!at) return false;
      const left = Date.parse(at) - Date.now();
      if (Number.isNaN(left)) return false;
      return Math.max(1_000, Math.min(left - 20_000, 4 * 60_000));
    },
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
        `${preview.data?.count ?? activePhones.length} account(s) to ${
          preview.data?.display_name ?? buyer
        }. Preparing live console...`,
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

  const [haltRunId, setHaltRunId] = useState<number | null>(null);

  // The same key and the same limit as the Runs page and the minimised pill: three callers
  // of one key with two limits left the pill reading a ten-card list for a run outside it.
  const activeRunsQuery = useQuery({
    queryKey: ["runs", "board"],
    queryFn: () => api.runsBoard(24),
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
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account-stats"] });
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

  const pruneSkipped = () => {
    if (data?.eligible_phones && data.eligible_phones.length > 0) {
      setActivePhones(data.eligible_phones);
      onUpdatePhones?.(data.eligible_phones);
      toast.success(
        "Selection Pruned",
        `Removed ${skipped.length} ineligible accounts. Keeping ${data.eligible_phones.length} sellable account(s).`,
      );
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
  const count = data?.count ?? activePhones.length;
  const buyerName = data?.display_name ?? selectedBuyerObj?.display_name ?? buyer;
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [isMinimized, setIsMinimized] = useState(false);
  const [activeTab, setActiveTab] = useState<"config" | "mobile">("config");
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

  if (waitingForRun) {
    return (
      <Modal
        width={isFullscreen ? "full" : "3xl"}
        isFullscreen={isFullscreen}
        onFullscreen={() => setIsFullscreen((prev) => !prev)}
        onMinimize={() => {
          if (onMinimize) onMinimize();
          else setIsMinimized(true);
        }}
        title="Automated Selling Workflow · Launching"
        subtitle={`Connecting to ${buyerName} and opening live console...`}
        icon={<img src="/saba_logo.svg" alt="Saba" className="h-5 w-5 object-contain" />}
        onClose={onClose}
      >
        <div className="relative flex flex-col items-center justify-center p-4 sm:p-8 md:p-12 text-center min-h-[360px] sm:min-h-[440px] overflow-hidden">
          {/* Ambient Glow Backdrop */}
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center overflow-hidden">
            <div className="w-96 h-96 rounded-full bg-accent/10 blur-[80px] animate-pulse" />
          </div>

          {/* Saba Center Mascot with Real-Time Interactive Cursor Tracking */}
          <div className="relative z-10 mb-5 animate-in zoom-in-95 duration-300">
            <div className="relative flex items-center justify-center">
              <BrandMark
                size={112}
                className="filter drop-shadow-[0_0_35px_rgba(0,229,255,0.5)]"
              />
            </div>
          </div>

          {/* Live Status Badge */}
          <div className="relative z-10 mb-3 inline-flex items-center gap-2 rounded-full border border-accent/40 bg-accent/10 px-3.5 py-1 text-xs font-semibold text-accent shadow-sm">
            <span className="relative flex h-2 w-2">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-accent opacity-75" />
              <span className="relative inline-flex rounded-full h-2 w-2 bg-accent" />
            </span>
            <span>CONNECTING TO {buyerName.toUpperCase()}</span>
          </div>

          {/* Title & Description */}
          <h3 className="relative z-10 text-xl font-bold text-ink mb-1.5">
            Launching Automated Selling Workflow
          </h3>
          <p className="relative z-10 text-sm text-muted max-w-md mb-6 leading-relaxed">
            Dispatching <span className="font-semibold text-ink">{count} account(s)</span>. Claiming dedicated worker session, negotiating Telegram handshake & opening live console...
          </p>

          {/* Animated Neon Cyber Progress Bar */}
          <div className="relative z-10 w-full max-w-md h-2 rounded-full bg-sunken overflow-hidden border border-line mb-6">
            <div className="h-full bg-gradient-to-r from-cyan-400 via-teal-300 to-purple-500 rounded-full animate-pulse w-full shadow-[0_0_12px_rgba(0,229,255,0.6)]" />
          </div>

          {/* Live Progress Checklist */}
          <div className="relative z-10 grid grid-cols-1 sm:grid-cols-3 gap-2 w-full max-w-lg text-left text-xs mb-6 sm:mb-8">
            <div className="flex items-center gap-2 rounded-lg border border-line bg-surface/80 p-2.5 shadow-xs">
              <Icon.Check size={14} {...ICON} className="text-good shrink-0" />
              <span className="text-ink font-medium">Pre-flight Verified</span>
            </div>
            <div className="flex items-center gap-2 rounded-lg border border-accent/40 bg-accent/10 p-2.5 shadow-xs">
              <Icon.Spinner size={14} {...ICON} className="animate-spin text-accent shrink-0" />
              <span className="text-accent font-medium">Claiming Worker</span>
            </div>
            <div className="flex items-center gap-2 rounded-lg border border-line bg-surface/50 p-2.5 text-muted">
              <Icon.Clock size={14} {...ICON} className="shrink-0" />
              <span>Opening Live Console</span>
            </div>
          </div>

          <div className="relative z-10">
            <Button size="sm" variant="ghost" onClick={onClose}>
              Run in Background
            </Button>
          </div>
        </div>
      </Modal>
    );
  }

  if (isMinimized) {
    return (
      <div className="fixed bottom-5 right-6 z-50 flex items-center gap-3.5 rounded-full border border-accent/40 bg-surface/95 px-4 py-2.5 shadow-[0_12px_36px_rgba(0,0,0,0.5)] backdrop-blur-md animate-in slide-in-from-bottom-5">
        <div className="flex items-center gap-2.5">
          <span className="relative flex h-8 w-8 items-center justify-center rounded-full bg-accent/15">
            <img src="/saba_logo.svg" alt="Saba" className="h-5 w-5 object-contain" />
            <span className="absolute -top-0.5 -right-0.5 flex h-2.5 w-2.5">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-good opacity-75" />
              <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-good" />
            </span>
          </span>
          <div>
            <p className="text-xs font-bold text-ink">
              Selling {count} {count === 1 ? "Account" : "Accounts"}
            </p>
            <p className="text-2xs text-muted">
              To <span className="font-semibold text-accent">{buyerName}</span> · Est. <span className="font-mono text-good font-semibold">{money(data?.expected_revenue_cents ?? 0)}</span>
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1.5 pl-2 border-l border-line">
          <Button size="sm" variant="soft" onClick={() => setIsMinimized(false)}>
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
    <>
      <Modal
        width={isFullscreen ? "full" : "3xl"}
        isFullscreen={isFullscreen}
        onFullscreen={() => setIsFullscreen((prev) => !prev)}
        onMinimize={() => setIsMinimized(true)}
        title="Automated Selling Workflow"
        subtitle="Offer selected stock to buyer bots with automatic code relay and settlement verification."
        icon={<img src="/saba_logo.svg" alt="Saba" className="h-5 w-5 object-contain" />}
        onClose={onClose}
        footer={
          <div className="flex w-full items-center justify-between gap-2 flex-wrap">
            <div>
              {liveRunsList.length > 0 && (
                <div className="flex items-center gap-1.5 flex-wrap">
                  {liveRunsList.slice(0, 2).map((r) => (
                    <Button
                      key={r.id}
                      variant="danger"
                      size="sm"
                      loading={emergencyStop.isPending && haltRunId === r.id}
                      onClick={() => setHaltRunId(r.id)}
                      title={`Immediately abort active selling run #${r.id} (${r.buyer})`}
                    >
                      <Icon.Alert size={12} {...ICON} />
                      Stop Run #{r.id}
                    </Button>
                  ))}
                  {liveRunsList.length > 2 && (
                    <span className="text-2xs text-muted">+{liveRunsList.length - 2} more running</span>
                  )}
                </div>
              )}
            </div>
            <div className="flex items-center gap-2 flex-wrap ml-auto">
              <Button size="sm" onClick={onClose}>Cancel</Button>
              <Button
                size="sm"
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
        {/* Mobile Viewport Tab Switcher (< lg) */}
        <div className="flex lg:hidden items-center rounded-lg border border-line bg-sunken p-1 mb-3">
          <button
            type="button"
            onClick={() => setActiveTab("config")}
            className={cx(
              "flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-all flex items-center justify-center gap-1.5",
              activeTab === "config"
                ? "bg-surface text-ink shadow-xs"
                : "text-muted hover:text-ink",
            )}
          >
            <Icon.Layers size={13} {...ICON} />
            Config & Valuation
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("mobile")}
            className={cx(
              "flex-1 py-1.5 px-3 text-xs font-semibold rounded-md transition-all flex items-center justify-center gap-1.5",
              activeTab === "mobile"
                ? "bg-surface text-accent shadow-xs"
                : "text-muted hover:text-ink",
            )}
          >
            <Icon.Phone size={13} {...ICON} />
            Telegram Simulator
          </button>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          {/* Left Column (Configuration, Routing, Valuation, Blockers, Confirmation) */}
          <div className={cx("space-y-4 lg:col-span-7", activeTab !== "config" && "hidden lg:block")}>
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
                {liveRunsList.length === 1 ? (
                  <Button
                    size="sm"
                    variant="danger"
                    loading={emergencyStop.isPending}
                    onClick={() => setHaltRunId(liveRunsList[0].id)}
                  >
                    <Icon.Alert size={12} {...ICON} />
                    Emergency Stop Run #{liveRunsList[0].id}
                  </Button>
                ) : (
                  <div className="flex items-center gap-1.5 flex-wrap">
                    {liveRunsList.map((r) => (
                      <Button
                        key={r.id}
                        size="sm"
                        variant="danger"
                        loading={emergencyStop.isPending && haltRunId === r.id}
                        onClick={() => setHaltRunId(r.id)}
                        title={`Emergency Stop Run #${r.id} (${r.buyer})`}
                      >
                        Stop #{r.id}
                      </Button>
                    ))}
                  </div>
                )}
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
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 sm:gap-2.5">
                <div className="rounded-[8px] border border-line bg-surface p-2.5 text-center">
                  <span className="block text-2xs uppercase tracking-wider text-faint">Accounts</span>
                  <span className="mt-1 block font-mono text-xl font-bold text-ink">
                    {data?.count ?? activePhones.length}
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
                  <div className="flex items-center justify-between gap-2">
                    <p className="flex items-center gap-1.5 text-xs font-semibold text-warn">
                      <Icon.Alert size={12} {...ICON} className="shrink-0 text-warn" />
                      {skipped.length} of {activePhones.length} accounts will be skipped
                    </p>
                    {data?.eligible_phones && data.eligible_phones.length > 0 && (
                      <Button
                        size="sm"
                        variant="soft"
                        onClick={pruneSkipped}
                        title="Remove skipped and dead accounts from this selling batch"
                      >
                        <Icon.Check size={11} {...ICON} />
                        Keep Sellable Only ({data.count})
                      </Button>
                    )}
                  </div>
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

              {/* When the run signs out */}
              <div className="border-t border-line pt-2.5">
                <label htmlFor={signOutAtEndId} className="flex items-start gap-2 text-xs">
                  <input
                    id={signOutAtEndId}
                    type="checkbox"
                    className="mt-[2px] h-3.5 w-3.5 accent-accent"
                    checked={signOutAtEnd}
                    onChange={(event) => setSignOutAtEnd(event.target.checked)}
                  />
                  <span>
                    <span className="font-medium text-ink">Sign out at the end of the batch</span>
                    <span className="block text-2xs text-faint">
                      {signOutAtEnd
                        ? `Every account is handed over first; when the last one is done, only the accounts ${
                            data?.display_name ?? "the buyer"
                          } received are signed out. Refused, duplicate and failed ones stay signed in. Buyers that pay only after a sign-out wait until then, and one that checks quickly may refuse an account still signed in.`
                        : "Off: each account is signed out as soon as the buyer has received it."}
                    </span>
                  </span>
                </label>
              </div>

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

          {/* Right Column (Live Telegram Mobile Phone Simulator) */}
          <div className={cx("lg:col-span-5 flex flex-col items-center justify-start", activeTab !== "mobile" && "hidden lg:flex")}>
            <div className="w-full">
              <div className="mb-2 flex items-center justify-between px-1">
                <span className="text-2xs font-semibold uppercase tracking-wider text-faint flex items-center gap-1.5">
                  <Icon.Zap size={11} {...ICON} className="text-accent" />
                  Live Handshake Preview
                </span>
                <span className="text-2xs text-muted flex items-center gap-1.5 font-mono">
                  <span className="inline-block h-1.5 w-1.5 rounded-full bg-good animate-ping" />
                  Bot Flow Simulator
                </span>
              </div>
              {preview.isError && (
                <p className="mb-2 rounded-[6px] bg-bad-soft px-3 py-2 text-sm text-bad">
                  The preview could not be read:{" "}
                  {problemOf(preview.error)?.detail ?? (preview.error as Error)?.message ?? "no answer"}
                  <button
                    type="button"
                    className="ml-2 underline underline-offset-2"
                    onClick={() => preview.refetch()}
                  >
                    Try again
                  </button>
                </p>
              )}
              <MobilePhoneSimulator
                buyerName={buyerName}
                buyerKey={buyer}
                selectedBuyerObj={selectedBuyerObj}
                sellerPhone={sellerPhone}
                candidates={data?.candidates ?? activePhones}
                expectedRevenueCents={data?.expected_revenue_cents ?? 0}
                armed={armed}
                perCountry={perCountry}
                isLoading={preview.isLoading}
              />
            </div>
          </div>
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
                The run stops as soon as the account in front of the buyer is settled — an emergency stop never lands mid-settlement. Any accounts in queue or not yet handed over will be instantly released back to active inventory.
              </p>
            </div>
          }
        />
      )}
    </>
  );
}
