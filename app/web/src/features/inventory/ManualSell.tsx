/**
 * Selling one account by hand.
 *
 * Three steps in one drawer, because that is the shape of doing it in a buyer's bot:
 *
 *   1. Copy the number and paste it to the buyer.
 *   2. When the buyer signs in, get the login code — the app reads it from the account's
 *      own Telegram and shows it once.
 *   3. Record what happened, so the books and the inventory agree with the buyer.
 *
 * Step 3 can also sign the account out — TG GET will not pay until that happens — and it
 * does so through settlement: the same confirmation, archive and single `log_out` call
 * site as an automated run. Nothing here has a quieter way to destroy a credential.
 *
 * ---- what the drawer is for, and what had got in front of it ---------------
 *
 * **The operator is not looking at this screen.** They are in a buyer's bot in another
 * window, and they glance back here for two things: **the number** and **the code**.
 * Everything else is preparation or bookkeeping, and the drawer had stopped saying so.
 * Opening it you met a form field, up to three callouts and a seven-row readiness panel
 * before the number — below the fold on this laptop — and under step 3 sat five more
 * buttons for the outcome where nothing sells at all.
 *
 * Reported by the operator as *"lots of duplicate, like button same button multiple
 * button"*, and it was all four of these at once:
 *
 *   * **One fact, one place.** *Never verified* was a warning callout **and** a failed
 *     readiness row. *No cloud password stored* was a warning callout **and** a readiness
 *     row **and** step 2's own panel — one fact, three wordings, all on screen together.
 *     `SAID_ELSEWHERE` drops a preview warning wherever another part of this drawer
 *     already says it nearer the button that fixes it.
 *   * **One button, one name.** Reading the code was four buttons in four branches —
 *     *Read the code now*, *It asked already — read it*, *Try again*, *The buyer asked
 *     again — read a new code* — for one call. It is one button whose label follows the
 *     state. Signing the other devices out was three identical *Try again* buttons in
 *     three branches of the possession note; that note now returns a sentence and at most
 *     one action, and is drawn once.
 *   * **One way out.** The footer's *Close* was the header's ✕ a second time (Esc and the
 *     scrim are two more). The footer keeps the one button that writes something, and the
 *     space beside it says **why that button is disabled** — which nothing did.
 *   * **The unlikely outcome stops shouting.** *Didn't sell?* is a line you open rather
 *     than a third of the drawer, and its *It sold* shortcut is gone: it existed only to
 *     point back at the primary button that is on screen the whole time.
 *
 * What is left, top to bottom, is the sale itself — who is buying, anything in the way,
 * the number, the code, the price.
 */

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type AccountFate,
  type AccountSummary,
  type BuyerSummary,
  type ManualSalePreview,
  type ManualSaleReservation,
  type ReadinessCheck,
} from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BLOCKER_SENTENCE } from "../../components/readiness";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  Callout,
  CopyButton,
  CountryCell,
  ConfirmDialog,
  Drawer,
  Field,
  Pill,
  RelativeTime,
  cx,
  humanWindow,
  inputClass,
  money,
  problemOf,
  selectClass,
  textareaClass,
} from "../../components/ui";
import { useLoginCode, type LoginCodeReader } from "./useLoginCode";
import { SIGN_OUT_ENDS, SIGN_OUT_TIP, salePriceCents } from "./accountWords";
import { notMoved, notReleased } from "./bulkAnswer";
import { Tooltip } from "../../components/tooltip";
import { shortReason, momentLabel } from "../../components/format";

export function ManualSellDrawer({
  account,
  onClose,
  defaultBuyer,
}: {
  account: AccountSummary;
  onClose: () => void;
  /** The buyer paying most for this country right now — the sensible first choice. */
  defaultBuyer?: string | null;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
  const sellable = useMemo(() => (buyers.data ?? []).filter((buyer) => buyer.active), [buyers.data]);
  const [buyer, setBuyer] = useState<string>("");
  useEffect(() => {
    if (buyer || !sellable.length) return;
    const preferred = sellable.find((entry) => entry.key === defaultBuyer);
    setBuyer((preferred ?? sellable[0]).key);
  }, [buyer, sellable, defaultBuyer]);

  /* ---- the reservation -------------------------------------------------
   *
   * Opening this drawer used to be a purely local event: nothing on the server knew a sale was
   * under way. So a reload lost it, two tabs raced for the same number, and an automated run's
   * pre-flight could pick the account up while the operator was mid-sale. The reservation moves
   * the account to `offered` for as long as the drawer is open — which is what `offered` means —
   * and gives it back on close. It is idempotent, so a second tab joins this sale rather than
   * starting another. All of that still holds — what changed is *when* it is taken.
   *
   * **It is taken when the operator commits, not when the drawer opens** (2026-09-15, §221).
   *
   * Reserving on open made *looking* cost a sale. On this installation the operator opened the
   * drawer **25 times and cancelled 20**, most within one or two seconds — four different
   * numbers in eighty seconds at one point — because the drawer is also the only place that
   * says what a number is worth and whether it is ready. Every one of those looks moved the
   * account to `offered`, wrote an `offers` row, wrote two audit rows, and cost a `cancel` on
   * the way out: **19 of the 25 `manual` offers on this machine never became a sale**, and a
   * stray `manual` offer is exactly what §210's incident was made of.
   *
   * It also queued a **Telegram sign-out** of the account's other devices — `start` calls
   * `_queue_possession` (**D57**) — so a two-second look at a shared number signed the
   * operator's other devices out of it.
   *
   * This file already made the same fix one level down, for the same reason: the sign-out
   * confirmation token *"was minting a live token for the destruction of a credential each
   * time — for sales that mostly never happened"*, and is now minted at the moment the
   * operator confirms. The reservation is that mistake one level up.
   *
   * Nothing is lost. Resuming, the second tab and the after-a-reload case never needed the
   * POST: `watched` below is a **read** of the same reservation, already polling, and the
   * client's own note warns that *"polling a POST that reserves an account is how a refresh
   * quietly takes a number out of `sellable`"*. So the drawer adopts an open sale by reading
   * it, and creates one only when the operator does something that touches Telegram or the
   * buyer. */
  const reserved = useRef(false);
  const settled = useRef(false);
  const reserve = useMutation({
    mutationFn: (key: string) => api.startManualSale(account.phone, key),
    onSuccess: () => {
      reserved.current = true;
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
    },
  });

  // Closing without recording gives the account back. `cancel` is a no-op once the sale is
  // written (the reservation has a verdict and is no longer open), so this is safe either way.
  // After a login code was read the server holds the number instead, or leaves it where the
  // person put it — the buyer may be signed in — and says so; the drawer is gone by then, so
  // the sentence is a toast.
  const close = useCallback(() => {
    if (reserved.current && !settled.current) {
      void api
        .cancelManualSale(account.phone)
        .then((answer) => {
          const kept = notReleased(account.phone, answer);
          if (kept) toast.info(kept.title, kept.body);
        })
        .finally(() => {
          queryClient.invalidateQueries({ queryKey: ["accounts"] });
          queryClient.invalidateQueries({ queryKey: ["account-stats"] });
        });
    }
    onClose();
  }, [account.phone, onClose, queryClient, toast]);

  // Whether to sign out is the buyer's own policy, not a constant.
  //
  // This used to be a hard-coded `true` in both calls, so a buyer that does *not* require a
  // sign-out destroyed the account anyway, and there was no way to record a sale for an
  // account already signed out elsewhere — even though the API takes `sign_out: false` and
  // the preview returns `requires_sign_out` per buyer. Now the buyer's policy sets the
  // default and the operator can override it.
  /* ---- the sale watches itself ----------------------------------------
   *
   * `watch_hand_sale` reads this buyer's own chat every few seconds while the reservation is
   * open and advances the offer to `otp_requested` the moment the bot asks for the code. This
   * is the drawer noticing. It polls a plain GET rather than holding a socket — the app has
   * no SSE or WebSocket, and `ImportsPage` has polled live work at 1.5s since it was written,
   * so this is the house pattern rather than a second one.
   *
   * Polling stops as soon as the stage arrives: there is nothing after it that this query
   * answers, and a drawer left open on a finished sale should not talk to the server for ever.
   *
   * The state is on the offer row, so this also answers after a refresh, after the drawer was
   * closed and reopened, and after a backend restart. Nothing about it lives in this component. */
  const watched = useQuery({
    queryKey: ["manual-sale-state", account.phone],
    queryFn: () => api.manualSaleState(account.phone),
    refetchInterval: (query) =>
      query.state.data?.stage === "otp_requested" ? false : 3000,
  });
  const otpRequested = watched.data?.stage === "otp_requested";

  /** The reservation this sale has, if it has one: the one this drawer took, or the one it
   *  adopted by reading. Everything that used to ask `reserve.isSuccess` asks this instead,
   *  so a sale resumed after a reload reads exactly as the sale that started it did. */
  const live = reserve.data ?? watched.data ?? null;
  useEffect(() => {
    // Adopted counts as ours, which is what it meant before: `close` gives back an open sale
    // whether this drawer opened it or walked in on it.
    if (live) reserved.current = true;
  }, [live]);

  /** Take the reservation now, unless this sale already has one.
   *
   *  Idempotent on the server — `manual_sales.start` hands back the existing reservation
   *  rather than racing a second one — so a double-click costs a round trip and nothing else.
   *  Every action that touches Telegram or the buyer awaits this first, so the offer exists
   *  before the thing it is the record of, and the possession sign-out (**D57**) is queued by
   *  a sale that is actually happening. */
  const ensureReserved = useCallback(async () => {
    if (live) return live;
    return reserve.mutateAsync(buyer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live, buyer]);

  // Noticed once, not on every poll. The toast is the whole notification: the operator is
  // usually in their Telegram when this fires, and a drawer that has already moved on is the
  // thing they come back to.
  /* Copying the number *is* the hand-over. It is the operator's own act, observed because
   * they clicked it — recording it breaks no rule (**D44** forbids inferring what the buyer
   * did, not noticing what the operator did) — and it is the moment the sale actually starts.
   *
   * Fire-and-forget: the copy must never wait on a request, and a failed call costs the
   * automatic detection, not the sale. The manual button below is still there. */
  const handedOver = useMutation({
    // Reserves first: copying the number is the moment the sale starts, so it is the moment
    // the account should stop being available to a run or a second tab.
    mutationFn: async () => {
      await ensureReserved();
      return api.handedOverManualSale(account.phone);
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["manual-sale-state", account.phone] }),
  });
  /* When the number actually went to the buyer.
   *
   * `stage_at` is stamped twice — once when the reservation opens, again when the number is
   * copied — and the stage is `submitting_number` for both. Reading it alone therefore put
   * *"Sent 2m ago — watching TG-Lion for the code request"* over a number nobody had touched
   * and a watch nothing had started: `manual_sales.start` queues the possession task and
   * *not* the watch, which is `handed_over`'s own job. The click is the only thing that
   * proves a hand-over, so the click is what this waits for. */
  const sentAt = handedOver.isSuccess ? (handedOver.data?.stage_at ?? null) : null;

  // D57 — the other devices are signed out before the number goes out. The reservation
  // queues it on its own; this is the button for a second try, or for the policy being off.
  const endSessions = useMutation({
    mutationFn: async () => {
      await ensureReserved();
      return api.endOtherSessions(account.phone);
    },
    onSuccess: () => {
      toast.info("Signing the other devices out", `+${account.phone}`);
      queryClient.invalidateQueries({ queryKey: ["manual-sale-state", account.phone] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
    },
    onError: (error) => toast.error("Could not queue it", problemOf(error)?.detail),
  });

  const announced = useRef(false);
  useEffect(() => {
    if (!otpRequested || announced.current) return;
    announced.current = true;
    toast.success("Buyer asked for the code", `+${account.phone}`);
  }, [otpRequested, account.phone, toast]);

  const [signOut, setSignOut] = useState<boolean | null>(null);
  // `sign_out: false`, and that is the point: asking for the sign-out flavour of the preview
  // *mints a confirmation token*, and this query runs on mount, on every buyer change and on
  // every refetch. It was minting a live token for the destruction of a credential each time —
  // for sales that mostly never happened. The token is now minted once, at the moment the
  // operator confirms, by `mintToken` below.
  const preview = useQuery({
    queryKey: ["manual-sale-preview", account.phone, buyer],
    queryFn: () => api.manualSalePreview(account.phone, buyer, false),
    enabled: !!buyer,
  });
  const shown = preview.data;
  // Follow the buyer until the operator says otherwise; reset when the buyer changes.
  useEffect(() => setSignOut(null), [buyer]);
  const willSignOut = signOut ?? !!shown?.requires_sign_out;

  /* ---- the login code -------------------------------------------------
   *
   * The reader is `useLoginCode` (see that file): it dials the account through its own exit,
   * polls the task, and takes the code from the server's short-lived memory exactly once —
   * never from the database, never from a task result (§86). It moved out of this component
   * when the account drawer's **Session** tab needed the same three sentences: a state machine
   * that hands over a credential is not a thing to keep two copies of. What stays here is the
   * layout, and the one fact only this screen has — whether the buyer has actually asked. */
  const reader = useLoginCode(account.phone);
  const phase = reader.phase;
  /* Reading a code dials Telegram on this account's own exit, so it is a commit like the
     others: the sale takes its reservation before the call rather than after it. Wrapped here
     rather than inside `useLoginCode`, which the account drawer's **Session** tab also uses and
     where there is no sale to reserve. */
  const readCode = useCallback(async () => {
    await ensureReserved();
    reader.request({ handSale: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ensureReserved, reader.request]);
  const saleReader = useMemo(
    () => ({ ...reader, request: readCode }),
    [reader, readCode],
  );

  // Resume where the sale actually got to. The reservation carries its stage, and asking for
  // the code is what moves it past `submitting_number` — so a reload that finds it further on
  // opens at step 2 instead of sending the operator back to "copy the number". It does not
  // resume a *code*: codes are never persisted, and pretending one is still in hand would be
  // worse than asking for another.
  useEffect(() => {
    const stage = live?.stage;
    if (!stage || stage === "submitting_number" || phase !== "idle") return;
    reader.markMissed("The buyer had already asked for a code in this sale. Read a fresh one.");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live?.stage]);

  /* ---- recording ------------------------------------------------------- */
  const [price, setPrice] = useState<string>("");
  const [note, setNote] = useState("");
  useEffect(() => {
    if (shown?.suggested_price_cents !== null && shown?.suggested_price_cents !== undefined && !price) {
      setPrice((shown.suggested_price_cents / 100).toFixed(2));
    }
  }, [shown?.suggested_price_cents, price]);

  /* Read as strictly as a correction is (F14): `parseFloat` took "12abc" for $12.00 and
     "1,50" for $1.00, and the sale went on the books at that. */
  const priceCents = salePriceCents(price) ?? 0;

  const record = useMutation({
    // A sign-out mints its confirmation here and nowhere else — one token, for one attempt the
    // operator has just confirmed, instead of a fresh live token on every preview refetch.
    mutationFn: async () => {
      // The offer has to exist before the sale that cites it as its idempotency key, and on
      // the straight-through path — record a sale without reading a code — nothing above has
      // taken one yet.
      const reservation = await ensureReserved();
      let token: string | null = null;
      if (willSignOut) {
        token = (await api.manualSalePreview(account.phone, buyer, true)).confirm_token;
      }
      return api.manualSale(account.phone, {
        buyer,
        price_cents: priceCents,
        note: note || null,
        sign_out: willSignOut,
        confirm_token: token,
        // The reservation is the idempotency key: a double-click or a resent POST replays this
        // sale's own answer rather than booking the number twice.
        offer_id: reservation?.offer_id ?? null,
      });
    },
    onSuccess: (result) => {
      // The reservation *became* this sale, so there is nothing left to give back.
      settled.current = true;
      ["accounts", "account-stats", "sales", "sales-summary", "dashboard", "notifications", "onboarding", "runs"].forEach(
        (key) => queryClient.invalidateQueries({ queryKey: [key] }),
      );
      toast.success(
        result.replayed ? "Already recorded" : "Sale recorded",
        result.replayed
          ? `This sale was already booked — nothing was written twice.`
          : result.sign_out_task_id
            ? `${money(priceCents)} to ${shown?.display_name ?? buyer}. The sign-out is queued — watch the row; it must succeed for the buyer to pay.`
            : `${money(priceCents)} to ${shown?.display_name ?? buyer}. The account is marked sold.`,
      );
      onClose();
    },
    onError: (error) => toast.error("Couldn't record sale", problemOf(error)?.detail),
  });

  // A confirmation, because this drawer had none: the sign-out fired straight from an
  // always-armed footer button. It is a plain yes/cancel and not a typed phrase, which is
  // the deliberate difference from a *run*: a run destroys a batch chosen by a filter, so
  // typing the buyer's name is proportionate there. A hand-sale is one account the operator
  // picked, is looking at, and whose number is in the dialog — the phrase there was friction
  // without a matching risk, and mistyping it was the common case rather than the safe one.
  const [confirming, setConfirming] = useState(false);

  const blocked = !!shown?.blockers.length;

  /* Whose turn it is, derived once for all three cards.
   *
   * Each card used to answer that for itself, and they disagreed: step 1 was never *active*,
   * so nothing was highlighted at all until a code read began — and the moment the buyer
   * asked, which is the one moment the operator has to act on, moved nothing, because
   * `otpRequested` is the watcher's answer while the reader is still `idle`. One number, three
   * cards, and no way for two of them to light up at once. */
  const step = phase === "found" ? 3 : phase !== "idle" || otpRequested ? 2 : 1;

  /* Why the one button in the footer is grey.
   *
   * It disabled itself on four different conditions and explained none of them, so an
   * operator with the number handed over and the buyer waiting got a dead primary button and
   * no sentence anywhere on the screen. The footer had the room: it was spending it on a
   * second *Close*. */
  const whyDisabled = blocked
    ? (shown?.blockers[0] ? shortReason(shown.blockers[0], [shown.display_name ?? ""]) : null)
    : !buyer
      ? "Choose the buyer"
      : priceCents <= 0
        ? price.trim()
          ? "Not a price: dollars and cents, like 0.45"
          : "Type what the buyer paid, in step 3"
        : willSignOut && shown && !shown.can_sign_out_now
          ? (shown.sign_out_blockers[0] ? shortReason(shown.sign_out_blockers[0]) : "This account cannot be signed out right now")
          : null;
  /** The server's whole sentence behind a shortened reason, for the footer's tip. */
  const whyDisabledFull = blocked
    ? (shown?.blockers[0] ?? whyDisabled)
    : willSignOut && shown && !shown.can_sign_out_now
      ? (shown.sign_out_blockers[0] ?? whyDisabled)
      : whyDisabled;

  return (
    <Drawer
      title="Sell by hand"
      subtitle={
        <span className="flex items-center gap-2">
          <span className="font-mono text-ink">+{account.phone}</span>
          <CountryCell iso={account.country_iso} name={account.country_name} dial={account.dial_code} compact />
          {/* Once the sale is under way the account really is `offered` — reserved by it.
              Saying so is friendlier than showing the raw state and letting the operator wonder
              who else is selling it. Before that the row's own state stands, because until the
              operator commits nothing has been taken and the drawer is a place to look. */}
          {live ? (
            <span className="text-sm text-muted">held for this sale</span>
          ) : (
            <Pill value={account.availability} size="sm" dot />
          )}
        </span>
      }
      icon={<Icon.SellByHand size={16} {...ICON} />}
      onClose={close}
      width="md"
      footer={
        <>
          {/* The left of the footer is a sentence, not a button. The ✕ above, Esc and the
              scrim are three ways out already; a fourth spelled *Close* is the one thing this
              row could not afford, because the reason the button beside it is grey had
              nowhere else to live. */}
          <Tooltip tip={whyDisabledFull ?? undefined} whenClipped>
            <span className="mr-auto min-w-0 truncate text-xs text-muted">
              {whyDisabled ?? "Closing gives the number back."}
            </span>
          </Tooltip>
          <Button
            variant={willSignOut ? "danger" : "primary"}
            loading={record.isPending}
            disabled={!!whyDisabled}
            onClick={() => (willSignOut ? setConfirming(true) : record.mutate())}
          >
            <Icon.Check size={12} {...ICON} />
            {willSignOut ? "Record sale and sign out" : "Record sale"}
          </Button>
        </>
      }
    >
      <div className="space-y-3.5">
        {/* ------------------------------------------------------- the deal */}
        <DealStrip
          buyers={sellable}
          buyer={buyer}
          onBuyer={setBuyer}
          // The buyer is free to change until the sale takes its reservation — which is the
          // honest lock, since `manual_sales.start` returns the *existing* reservation whatever
          // `buyer_key` says, so after that a changed picker would be a lie.
          locked={!!live}
          pending={reserve.isPending}
          preview={shown ?? null}
        />

        {/* ------------------------------------------- anything in the way */}
        <SaleAlerts preview={shown ?? null} reserveError={reserve.isError ? reserve.error : null} />

        {/* --------------------------------------------------------- step 1 */}
        <StepCard
          number={1}
          title="Copy the number and paste it to the buyer"
          done={step > 1}
          active={step === 1}
          aside={
            sentAt ? (
              <span className="text-xs text-muted">
                sent <RelativeTime value={sentAt} />
              </span>
            ) : undefined
          }
        >
          {/* The one thing the operator came here for. It is the biggest thing in the drawer
              on purpose, and the copy is a full-size button rather than the small one it
              shared with four others. */}
          <div className="flex items-center justify-between gap-3 rounded-control border border-line-strong bg-sunken px-3 py-3">
            <span className="font-mono text-xl font-semibold tracking-wide text-ink">+{account.phone}</span>
            <span onClickCapture={() => handedOver.mutate()}>
              <CopyButton value={`+${account.phone}`} size="md">
                Copy number
              </CopyButton>
            </span>
          </div>
          {shown && (
            <p className="mt-2 flex items-start gap-2 text-sm leading-relaxed text-muted">
              <Icon.Info size={13} {...ICON} className="mt-0.5 shrink-0 text-faint" />
              <span>{shown.entry_hint}</span>
            </p>
          )}
          {/* The number that decides whether the sale completes, said before the number is
              handed over rather than after. TG GET's *"you have an active session you haven't
              logged out from"* is about these, not ours — settlement revokes ours seconds
              after the sale. Since D57 the reservation queues the sign-out of those devices
              the moment the sale opens, and this reads back what it found. */}
          <PossessionNote
            state={watched.data ?? null}
            preview={shown ?? null}
            fallback={account.other_sessions}
            pending={endSessions.isPending}
            onEnd={() => endSessions.mutate()}
          />
        </StepCard>

        {/* --------------------------------------------------------- step 2 */}
        <StepCard
          number={2}
          title="When the buyer asks for the code, read it here"
          done={phase === "found"}
          active={step === 2}
        >
          <CodeStep
            reader={saleReader}
            asked={otpRequested}
            buyerName={shown?.display_name ?? "the buyer"}
            dialable={account.dialable}
          />
          {shown?.twofa_present && (
            <CloudPassword phone={account.phone} stored={shown.twofa_password_stored} />
          )}
        </StepCard>

        {/* --------------------------------------------------------- step 3 */}
        <StepCard number={3} title="Record what the buyer paid" active={step === 3}>
          <Field
            label="Price paid (USD)"
            hint={
              shown?.suggested_price_cents !== null && shown?.suggested_price_cents !== undefined ? (
                <>
                  Listed {money(shown.suggested_price_cents)}
                  {shown.price_age_seconds !== null && (
                    <>
                      {" · "}
                      <Age seconds={shown.price_age_seconds} /> ago
                    </>
                  )}
                </>
              ) : (
                "No listed price for this country"
              )
            }
          >
            {/* The verification window used to sit beside this as a second `Field` with no
                input in it — a form control that could not be typed in, for a fact that
                belongs to the buyer rather than to the price. It is on the deal strip at the
                top, next to the buyer whose policy it is. */}
            <input
              type="number"
              step="0.01"
              min={0}
              className={cx(inputClass, "max-w-[180px] font-mono")}
              value={price}
              onChange={(event) => setPrice(event.target.value)}
            />
          </Field>
          <div className="mt-2.5">
            <Field label="Note (optional)">
              <textarea
                className={cx(textareaClass, "min-h-[52px]")}
                value={note}
                placeholder="e.g. paste the buyer's confirmation line"
                onChange={(event) => setNote(event.target.value)}
              />
            </Field>
          </div>

          <label className="mt-3 flex cursor-pointer items-start gap-2.5 rounded-control border border-line bg-sunken px-3 py-2.5">
            <input
              type="checkbox"
              className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-[var(--color-bad)]"
              checked={willSignOut}
              onChange={(event) => setSignOut(event.target.checked)}
            />
            <Tooltip tip={SIGN_OUT_TIP}>
              <span className="text-sm text-muted">
                <span className="font-medium text-ink">Sign this account out</span>
                {shown?.requires_sign_out ? (
                  <span className="text-bad"> · required by {shown.display_name}</span>
                ) : (
                  " · optional"
                )}
              </span>
            </Tooltip>
          </label>
        </StepCard>

        {/* Didn't sell? Record the fate. The buyer that refused +5356672616 with "frozen by
            the company" is exactly this path — not a sale, and no longer sellable, but frozen.
            A reversible re-label: it makes no Telegram call and Release puts it back.

            Folded shut, because it is the outcome that does not happen: open, it was five
            buttons, two headings and a paragraph — the tallest thing in a drawer whose whole
            job is the three steps above it. The same five fates are also on the row's ⋯ menu
            and over a ticked selection, so this is the third door to them, not the only one. */}
        <FateSection account={account} note={note} suggested={fateFromNote(note)} onDone={close} />
      </div>

      {confirming && (
        <ConfirmDialog
          tone="danger"
          icon={<Icon.Alert size={16} {...ICON} />}
          title="Sign this account out?"
          confirmLabel="Yes, sign it out"
          cancelLabel="Cancel"
          loading={record.isPending}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            record.mutate();
          }}
          body={
            <div className="space-y-2 text-base leading-relaxed">
              <p>
                <span className="font-mono text-ink">+{account.phone}</span> will be archived and
                then signed out of Telegram. <span className="text-bad">{SIGN_OUT_ENDS}</span>
              </p>
              <p className="text-muted">
                Recording {money(priceCents)} to {shown?.display_name ?? buyer}.
              </p>
            </div>
          }
        />
      )}
    </Drawer>
  );
}

/* ============================================================== the deal strip */

/**
 * Who is buying it, and how long their word takes to become money.
 *
 * This was a full form field with a two-line hint, sitting at the top of the drawer for the
 * whole sale — and a *disabled* one for all but the first second of it, because the
 * reservation locks the buyer as soon as it lands. Prime space, spent on a control the
 * operator cannot use.
 *
 * Locked, it is one line of fact. The verification window comes with it: it is the buyer's
 * policy, not the price's, and it was drawn in step 3 as a `Field` with no input in it.
 */
function DealStrip({
  buyers,
  buyer,
  onBuyer,
  locked,
  pending,
  preview,
}: {
  buyers: BuyerSummary[];
  buyer: string;
  onBuyer: (key: string) => void;
  locked: boolean;
  pending: boolean;
  preview: ManualSalePreview | null;
}) {
  /* Locked once the account is reserved, and this is not tidiness.
     `manual_sales.start` returns the *existing* reservation whatever `buyer_key` says, so
     changing this afterwards left the code watcher listening to buyer A while `record`
     booked the sale against buyer B — a sale on the wrong books, with the login code being
     read from a chat nobody was selling in. The reservation is the commitment; close the
     drawer to change your mind. */
  if (!locked) {
    return (
      <Field
        label="Sell it to"
      >
        <select
          className={selectClass}
          value={buyer}
          disabled={pending}
          onChange={(event) => onBuyer(event.target.value)}
        >
          {buyers.map((entry) => (
            <option key={entry.key} value={entry.key}>
              {entry.display_name} — {entry.bot_handle}
            </option>
          ))}
        </select>
      </Field>
    );
  }

  // The list this drawer chose from answers both of these before the preview lands, so the
  // strip never flashes a buyer *key* where its name goes.
  const chosen = buyers.find((entry) => entry.key === buyer) ?? null;
  const name = preview?.display_name ?? chosen?.display_name ?? buyer;
  const handle = preview?.buyer_handle ?? chosen?.bot_handle ?? null;
  // Not yet known is not the same as "immediate", which is what a bare `?.` said while the
  // preview was in flight.
  const seconds = preview?.verification_seconds ?? chosen?.verification_seconds ?? null;
  const known = !!preview || !!chosen;
  const windowLabel = seconds ? `${humanWindow(seconds)} to verify` : "verifies immediately";

  return (
    <div>
      <div className="flex items-center justify-between gap-3 rounded-panel border border-line bg-sunken px-3 py-2">
        <span className="flex min-w-0 items-center gap-2">
          <Icon.Buyers size={14} {...ICON} className="shrink-0 text-faint" />
          <span className="truncate text-base font-medium text-ink">{name}</span>
          {handle && <span className="truncate font-mono text-xs text-faint">{handle}</span>}
        </span>
        {known && (
          <Tooltip tip="Money inside the window is not yours yet." focusable>
            <span
              className="flex shrink-0 items-center gap-1.5 text-xs text-muted"
            >
              <Icon.Clock size={12} {...ICON} />
              {windowLabel}
            </span>
          </Tooltip>
        )}
      </div>
      <p className="mt-1 flex items-center gap-1.5 text-xs text-faint">
        <Icon.Lock size={11} {...ICON} />
        Reserved with this buyer — close the drawer to sell it to another.
      </p>
    </div>
  );
}

/* ================================================================== the alerts */

/**
 * Everything standing between this account and a sale, said once each.
 *
 * Three separate lists used to render here one after another: the preview's `blockers`, the
 * readiness panel, and the preview's `warnings`. The first two disagree about nothing; the
 * third repeated them. An account that had never been verified said so twice — once as an
 * amber callout, once as a failed `Signs in` row — and an account with a cloud password we
 * do not hold said so *three* times, counting step 2's own panel, in three different
 * wordings. That is what makes a screen feel like it is shouting.
 */
function SaleAlerts({
  preview,
  reserveError,
}: {
  preview: ManualSalePreview | null;
  reserveError: unknown;
}) {
  const warnings = preview ? preview.warnings.filter((text) => !saidElsewhere(text, preview)) : [];
  const notReady = preview && !preview.ready && preview.blockers.length === 0;
  if (!reserveError && !preview?.blockers.length && !notReady && !warnings.length) return null;

  return (
    <div className="space-y-2">
      {reserveError !== null && reserveError !== undefined && (
        <Callout tone="bad" compact>
          {problemOf(reserveError)?.detail ??
            "This account could not be reserved for a hand-sale — something else is selling it."}
        </Callout>
      )}
      {preview?.blockers.map((blocker) => (
        <Callout key={blocker} tone="bad" compact>
          {blocker}
        </Callout>
      ))}
      {/* Before step 1, because step 1 sends the number to a buyer.
          This panel used to open with "copy the number and paste it to the buyer" and reach
          Telegram only at step 2, so an account with a dead exit let the operator hand over a
          number and *then* fail: "Could not connect as …: Connection to Telegram failed 5
          time(s)", with the number already sent (2026-08-31). The row on Inventory knew; this
          panel never asked. It is a warning and not a blocker — recording a sale never dials,
          and a sale agreed out of band is still a sale. */}
      {notReady && preview && (
        <NotReady checks={preview.readiness_checks} blocker={preview.readiness_blocker} />
      )}
      {warnings.map((warning) => (
        <Callout key={warning} tone="warn" compact>
          {warning}
        </Callout>
      ))}
    </div>
  );
}

/**
 * Is this preview warning something the drawer already says somewhere better?
 *
 * Matched on the server's own sentences (`manual_sales.preview`). Keyed to the place that
 * wins, so a reader can check the claim: the readiness panel states a failed check *and*
 * what to do about it, and step 2's cloud-password panel offers the password itself.
 */
const SAID_ELSEWHERE: { pattern: RegExp; alsoIn: (preview: ManualSalePreview) => boolean }[] = [
  {
    // "Never verified — the buyer may find it dead." = the `alive` check, with a fix beside it.
    pattern: /never verified/i,
    alsoIn: (preview) => preview.readiness_checks.some((check) => check.key === "alive" && !check.ok),
  },
  {
    // "Two-step verification is set and no password is stored." = the `twofa` check above and
    // step 2's own panel below, which is the only one of the three that can hand it over.
    pattern: /two-step verification/i,
    alsoIn: (preview) => preview.twofa_present,
  },
];

function saidElsewhere(warning: string, preview: ManualSalePreview): boolean {
  return SAID_ELSEWHERE.some((rule) => rule.pattern.test(warning) && rule.alsoIn(preview));
}

/** What stands between this account and a sale, before the number is handed to anyone.
 *
 *  The same checks, in the same words, as the readiness panel in the account drawer and
 *  the blocker rows in the import report — one vocabulary for one question, so an operator
 *  who has read "exit not working" once does not have to learn it again here.
 *
 *  Failures first: the list exists to be acted on, and the first failure is the one worth
 *  fixing (later ones are often consequences of it). */
/** One short line per blocker: whose problem it is, and whether waiting fixes it.
 *
 *  These were paragraphs. The information was right and the shape was wrong — a person who
 *  cannot sell an account wants to know *what now*, not to read three sentences to find it.
 *  One line each, because the difference between "wait" and "press Fresh exit" is the whole
 *  of what this has to say (**Q10** for why we never close another session ourselves). */
const WHAT_NOW: Record<string, string> = {
  other_sessions:
    "Sign the other devices out from step 1 below, or wait until the date shown — Telegram only lets this session do it a day after it was created.",
  exit: "Try Fresh exit from the row menu.",
  // Telegram's own wait (review T3). The one blocker whose answer is to do nothing — and to
  // leave the exit alone, which is what a person reaches for when a dial has missed.
  flood: "Nothing to do — the app asks again once the wait is over. Leave its exit as it is.",
  alive: "Verify it — that alone makes it sellable.",
  stale: "Verify it again. A run passes over it until then.",
  credentials: "The pair arrived incomplete; nothing here fixes it",
  twofa:
    "Check the sidecar under Files for the password, or reset it from the account drawer — Telegram removes it after seven days and the account comes back on its own.",
  country: "The number does not resolve to a country, so no price applies.",
  buyer: "No buyer pays for this country today",
};

const FALLBACK_WHAT_NOW = "You can still record a sale agreed another way.";

function NotReady({ checks, blocker }: { checks: ReadinessCheck[]; blocker: string | null }) {
  const failed = checks.filter((check) => !check.ok);
  const passed = checks.filter((check) => check.ok);
  return (
    <section className="rounded-panel border border-line bg-warn-soft p-3.5">
      {/* The reason, in the heading.
          This said "This account cannot be sold right now" and put the *why* in a list below
          it. The heading is the part that gets read, and it was the one part carrying no
          information: every blocked account said the same eleven words whether it was waiting
          on a dead exit or on a session somebody forgot to close. The first failed check is
          already computed — `readiness_blocker` — and already has an English sentence in the
          shared vocabulary. It belongs here. */}
      {/* "Can't sell" was the next wording, and in *this* drawer it was not true: recording a
          sale never dials, and the panel's own comment says it is a warning rather than a
          blocker. It is the readiness vocabulary's own word instead. */}
      {/* Heading, reason, what to do — three lines the eye takes in at once, rather than one
          sentence carrying all three. */}
      <h3 className="flex items-center gap-2 text-base font-semibold text-ink">
        <Icon.Alert size={14} {...ICON} className="shrink-0 text-warn" />
        Not ready to sell
      </h3>
      <p className="mt-1 text-base font-medium text-warn">
        {(blocker && (BLOCKER_SENTENCE[blocker] ?? blocker)) ?? "a check has not passed"}
      </p>
      <p className="mt-0.5 text-sm text-muted">{WHAT_NOW[blocker ?? ""] ?? FALLBACK_WHAT_NOW}</p>
      <ul className="mt-2.5 space-y-1.5">
        {failed.map((check) => (
          <li key={check.key} className="flex items-baseline gap-2 text-sm">
            <Icon.Fail size={12} {...ICON} className="shrink-0 translate-y-[2px] text-bad" />
            <span className="w-[104px] shrink-0 font-medium text-ink">{check.label}</span>
            <span className="min-w-0 flex-1 text-muted">{check.detail}</span>
            {check.key === blocker && failed.length > 1 && (
              <span className="shrink-0 text-xs font-semibold text-warn">fix this first</span>
            )}
          </li>
        ))}
        {passed.length > 0 && (
          <li className="flex items-baseline gap-2 pt-0.5 text-sm text-faint">
            <Icon.Check size={11} {...ICON} className="shrink-0 translate-y-[2px] text-good" />
            <span>{passed.map((check) => check.label).join(" · ")} — all fine</span>
          </li>
        )}
      </ul>
    </section>
  );
}

/* =============================================================== the possession */

/** A sentence about whose account this is, and at most one thing to do about it. */
type PossessionState = {
  tone: "info" | "good" | "warn" | "bad";
  body: ReactNode;
  /** The label for the one action this note can offer — running the sign-out. */
  action?: string;
  /** The first attempt, rather than another go at one that did not take. */
  primary?: boolean;
};

/** Whether the account is ours alone, in the drawer's own words, with the one button it needs.
 *
 *  Six states, each a sentence: nothing to do; being done; done and alone; done and not alone;
 *  could not be done; and *not yet* — Telegram lets a session sign the others out only a day
 *  after it was created, and the date is the whole of what the operator needs then. The task
 *  is queued by the reservation itself (`manual_sales.start`), so most of the time this reads
 *  "done" before step 1 has been read.
 *
 *  It used to write its own `Callout` and its own `Button` in each of those branches, which
 *  meant three separate *Try again* buttons — identical label, identical handler, identical
 *  markup — plus a fourth that said *Sign them out*. The branches decide what is true; the
 *  drawing happens once, below. */
function possessionNote({
  state,
  preview,
  fallback,
}: {
  state: ManualSaleReservation | null;
  preview: ManualSalePreview | null;
  fallback: number | null;
}): PossessionState | null {
  const others = state?.other_sessions ?? fallback;
  const taskState = state?.possession_task_state ?? null;
  const result = state?.possession ?? null;
  const endable = state?.sessions_endable_at ?? preview?.sessions_endable_at ?? null;
  const policyOn = preview?.sole_possession_policy ?? true;
  const sharedAllowed = preview?.shared_allowed ?? false;

  if (taskState === "pending" || taskState === "leased") {
    return {
      tone: "info",
      body: (
        <span className="flex items-center gap-2">
          <Icon.Spinner size={12} {...ICON} className="animate-spin text-accent" />
          Signing {others ?? "the"} other device{others === 1 ? "" : "s"} out before you hand it
          over…
        </span>
      ),
    };
  }
  if (taskState === "done" && result?.alone) {
    return {
      tone: "good",
      body: result.ended
        ? `Signed ${result.ended} other device${result.ended === 1 ? "" : "s"} out — this account is yours alone.`
        : "No other device is signed in — this account is yours alone.",
    };
  }
  if (taskState === "done" && result?.left_alone) {
    /* The sale had moved on by the time the task ran — a login code had been read for the
       number, or an offer of it was still open — so nothing was signed out, on purpose: the
       buyer's own sign-in would have been one of the devices. The server's sentence says who
       has the number. No button: asking again is refused at the door with the same words. */
    return {
      tone: "info",
      body:
        result.detail ??
        "The other devices were left alone: the sale had moved past the hand-over.",
    };
  }
  if (taskState === "done" && result && !result.alone && result.too_young_until) {
    return {
      tone: "warn",
      action: "Try again",
      body: (
        <>
          Another device is signed in, and Telegram lets this session sign it out only from{" "}
          {momentLabel(result.too_young_until)}.{" "}
          {sharedAllowed
            ? "You can still hand it over; the buyer will wait a day before it verifies."
            : "Hand it over after that, or the buyer will refuse and wait a day."}
        </>
      ),
    };
  }
  if (taskState === "done" && result && !result.alone) {
    return {
      tone: "warn",
      action: "Try again",
      body: `${result.others_after ?? "Some"} other device(s) are still signed in after the reset.`,
    };
  }
  if (taskState === "failed" || taskState === "dead") {
    return {
      tone: "bad",
      action: "Try again",
      body: `The other devices could not be signed out${result?.detail ? `: ${result.detail}` : ""}.`,
    };
  }
  if (others === null || others === 0) return null;
  /* Nothing to say here when the wait is the whole answer.
     The panel at the top of this drawer already states it — *another device is still signed
     in*, with the date the wait ends and what to do about it — so this repeated the fact a
     second time inside step 1, in a second date format and a second timezone: "07 Sep 18:24
     UTC" above and "9/8/2026, 12:24:53 AM" below, one instant written two ways. The branches
     that stay are the ones with a button: a sign-out that can be tried now, and one that
     failed and can be tried again. */
  if (endable) return null;
  return {
    tone: "warn",
    action: others === 1 ? "Sign it out" : "Sign them out",
    primary: true,
    body: (
      <>
        {others === 1 ? "One other device is" : `${others} other devices are`} signed in to this
        account. A buyer that checks will refuse it
        {policyOn ? " — sign them out before you copy the number." : "."}
      </>
    ),
  };
}

function PossessionNote(props: {
  state: ManualSaleReservation | null;
  preview: ManualSalePreview | null;
  fallback: number | null;
  pending: boolean;
  onEnd: () => void;
}) {
  const note = possessionNote(props);
  if (!note) return null;
  return (
    <Callout
      tone={note.tone}
      compact
      className="mt-2"
      action={
        note.action ? (
          <Button
            size="sm"
            variant={note.primary ? "primary" : "secondary"}
            onClick={props.onEnd}
            loading={props.pending}
          >
            {note.action}
          </Button>
        ) : undefined
      }
    >
      {note.body}
    </Callout>
  );
}

/* ==================================================================== the code */

/**
 * Step 2's whole body: what the reader is doing, and the one button that drives it.
 *
 * There were four buttons here — *Read the code now*, *It asked already — read it*, *Try
 * again*, and a bare link reading *The buyer asked again — read a new code* — in four
 * branches of one `if`, all calling `reader.request()`. Only ever one on screen, and still
 * four names for one act to learn. The state decides the sentence above the button and how
 * loudly the button is drawn; the verb is always **read**.
 */
function CodeStep({
  reader,
  asked,
  buyerName,
  dialable,
}: {
  reader: LoginCodeReader;
  /** The buyer's own chat has been seen asking for it — the watcher, not a guess. */
  asked: boolean;
  buyerName: string;
  /** False for a row with no API credentials: nothing can dial it to read a code, and the
   *  task would fail three times into a dead one. The row drawer already gates on it. */
  dialable: boolean;
}) {
  const { phase, code, note, words, waitedSeconds, codeAgeSeconds, codeIsStale } = reader;
  const missed = phase === "none" || phase === "failed";

  return (
    <div className="space-y-2">
      {phase === "idle" && asked && (
        /* Detected, not asserted. The button below still exists for the case this cannot see —
           a sale made from a Telegram account the app does not hold — but it is no longer the
           way the workflow moves, and it no longer claims to be the thing that *makes* the
           code readable. */
        <Callout tone="good" compact>
          <span className="font-medium">Buyer asked for the code.</span> Seen in {buyerName}
          &apos;s chat.
        </Callout>
      )}

      {phase === "idle" && !asked && (
        /* The buyer's turn comes first, and the button used to pretend otherwise.
           "Get the login code" invites a click the moment the drawer opens — but Telegram only
           sends a code once the *buyer* starts the sign-in, so a click before that dials the
           account, listens to silence and spends a rate-limited action for nothing. §77 is
           what learning this cost on the automated path: a run that read the OTP straight
           after submitting hunted for a code nobody had caused. The wording states whose turn
           it is and makes the click an affirmation. It is not a lock — an operator who knows
           better can still press it — because the earlier lesson here is that friction without
           matching risk buys nothing (the typed-phrase gate, §4.2). */
        <>
          <p className="text-sm text-muted">Telegram sends the code once the buyer starts signing in</p>
          <p className="flex items-center gap-1.5 text-sm text-muted">
            <Icon.Spinner size={12} {...ICON} className="animate-spin text-accent" />
            Watching {buyerName}&apos;s chat…
          </p>
        </>
      )}

      {missed && (
        /* A miss gets a paragraph, not a caption. It used to read "Nothing arrived in 122s"
           beside the button, which is a fact and not an answer: on 2026-08-31 ten reads on this
           laptop ended exactly there and every one of the numbers went unsold. The reader now
           reports what the account's own Telegram actually held — a code it called stale,
           traffic without codes (SMS delivery, from in here), or an empty chat — and those need
           different things from the operator, so they need the room to say so. */
        <Callout tone={phase === "failed" ? "bad" : "warn"} compact>
          {note}
        </Callout>
      )}

      {phase === "waiting" && (
        /* What the read task is doing, not what the click hoped: waiting for its turn behind
           another task on this account, put back with Telegram's or the worker's reason, or
           listening — and only then the clock (`readerWords.ts`, the audit's F12). */
        <div
          className={cx(
            "flex items-center gap-2.5 rounded-control border px-3 py-2.5 text-sm",
            words.tone === "warn" ? "border-warn bg-warn-soft text-warn" : "border-accent-line bg-accent-soft text-accent",
          )}
        >
          <Icon.Spinner size={14} {...ICON} className="animate-spin" />
          <span>
            {words.text}
            {words.clock && (
              <>
                {" "}
                <span className="font-mono tabular-nums">{waitedSeconds}s</span>
              </>
            )}
          </span>
          {words.clock && <span className="ml-auto text-xs">the account is dialled through its own exit</span>}
        </div>
      )}

      {phase === "found" && (
        <div
          className={cx(
            "rounded-control border px-3 py-3",
            codeIsStale ? "border-warn bg-warn-soft" : "border-good bg-good-soft",
          )}
        >
          <div className="flex items-center justify-between gap-3">
            <span
              className={cx(
                "font-mono text-4xl font-semibold tracking-[0.25em]",
                codeIsStale ? "text-warn" : "text-good",
              )}
            >
              {code}
            </span>
            <div className="flex items-center gap-2.5">
              {/* How old this code is, counting up. It used to sit here looking as valid on
                  minute six as on second one. */}
              <span
                className={cx(
                  "font-mono tabular-nums text-sm",
                  codeIsStale ? "text-warn" : "text-muted",
                )}
              >
                {codeAgeSeconds}s old
              </span>
              <CopyButton value={code ?? ""} size="md">
                Copy code
              </CopyButton>
            </div>
          </div>
          <p className={cx("mt-1 text-sm", codeIsStale ? "text-warn" : "text-good")}>
            {codeIsStale
              ? "This code may have expired: ask the buyer for another and read it"
              : `${note} Paste it to the buyer now — codes expire in minutes.`}
          </p>
        </div>
      )}

      {/* One button. Its weight is the state's: loud when it is the operator's turn, quiet
          when the buyer's has not come yet or a code is already in hand. */}
      {phase !== "waiting" && (
        <Button
          variant={asked || missed ? "primary" : "secondary"}
          size={phase === "found" || (phase === "idle" && !asked) ? "sm" : "md"}
          onClick={() => reader.request({ handSale: true })}
          loading={reader.requesting}
          disabled={!dialable}
          title={
            dialable
              ? undefined
              : "No API credentials in its sidecar — nothing can dial this account to read a code."
          }
        >
          <Icon.Otp size={12} {...ICON} />
          {phase === "found"
            ? "Read a new code"
            : missed
              ? "Read the code again"
              : asked
                ? "Read the code"
                : "It asked already — read it"}
        </Button>
      )}
    </div>
  );
}

/* =================================================================== the steps */

function StepCard({
  number,
  title,
  done,
  active,
  aside,
  children,
  id,
}: {
  number: number;
  title: string;
  done?: boolean;
  active?: boolean;
  /** A fact about this step, on the heading's own line — where the sale has got to, rather
   *  than a second paragraph inside the body. */
  aside?: ReactNode;
  children: React.ReactNode;
  id?: string;
}) {
  return (
    <section
      id={id}
      className={cx(
        "rounded-panel border bg-surface p-3.5",
        // The step whose turn it is, said with a ring rather than only a border colour: at one
        // pixel of a near-neutral line, "which step am I on" was invisible on this monitor.
        active ? "border-accent-line ring-1 ring-accent-line" : "border-line",
      )}
    >
      <div className="mb-2.5 flex items-center gap-2.5">
        <span
          className={cx(
            "flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-xs font-bold",
            done ? "bg-good text-good-ink" : active ? "bg-accent text-accent-ink" : "bg-sunken text-faint ring-1 ring-line-strong",
          )}
        >
          {done ? <Icon.Check size={12} {...ICON} /> : number}
        </span>
        <h3 className="min-w-0 flex-1 text-base font-semibold text-ink">{title}</h3>
        {aside && <span className="shrink-0">{aside}</span>}
      </div>
      {children}
    </section>
  );
}

/* =================================================================== the fates */

/** Where an account can go when this sale does not end in a sale. Reversible to the last one:
 *  each moves it out of Sellable into a set-aside bucket with a disposition, makes no Telegram
 *  call, and is undone by Release from the row menu.
 *
 *  `gone` separates the two questions the grid used to blur. *Frozen · Banned · Dead · Deleted*
 *  are verdicts — the account will not be sold. *Waiting · Duplicate · Set aside* are not:
 *  waiting is a date that has not arrived yet, duplicate is a bookkeeping fact, and set aside
 *  is the honest "not now, no reason recorded" that the tab has always shown and this panel
 *  never offered. Filing a 2FA timer under `dead` because there was nowhere else to put it is
 *  how stock gets written off while it is still worth money. */
export const FATE_OPTIONS: {
  key: FateChoice;
  label: string;
  blurb: string;
  gone: boolean;
}[] = [
  /* Four buttons became two, at the operator's request.
   *
   * *Frozen*, *Banned* and spam-blocked are one decision in practice — Telegram or the buyer
   * has shut the account, and none of the three changes what happens next. Same for *Dead* and
   * *Deleted*: the session is gone either way. The stored dispositions are untouched, so the
   * tabs, the filters and every row already carrying one still read exactly as before; what
   * merged is the choice, not the data. The value each button writes is named below so a
   * future reader can see which of the pair it lands on. */
  {
    key: "frozen",
    label: "Frozen or banned",
    blurb: "Telegram or the buyer shut it (❄️, banned, spam-blocked)",
    gone: true,
  },
  { key: "dead", label: "Dead or deleted", blurb: "Session revoked, or the account is gone", gone: true },
  {
    key: "waiting",
    label: "Waiting",
    blurb: "A 2FA timer or SMS recovery that has not finished",
    gone: false,
  },
  { key: "duplicate", label: "Duplicate", blurb: "Same account twice, or wrong number", gone: false },
  {
    key: "quarantine",
    label: "Set aside",
    blurb: "Out of Sellable, no reason recorded yet",
    gone: false,
  },
];

/** A gentle guess from what the operator pasted, so the buyer's own words pre-highlight the
 *  bucket — "frozen by the company" lands on Frozen. Never auto-applies; a highlight only. */
function fateFromNote(note: string): AccountFate | null {
  const text = note.toLowerCase();
  if (!text.trim()) return null;
  // Aimed at the buttons that exist: `banned` and `deleted` are still valid dispositions and
  // still set from the row menu, but this grid now offers the pair they belong to.
  if (/frozen|freeze|❄|\bbanned?\b|spam/.test(text)) return "frozen";
  if (/\bdead\b|revoked|no authoriz|not registered|deleted|deactivat/.test(text)) return "dead";
  if (/\bwait|timer|recovery|reset_pending|flood/.test(text)) return "waiting";
  if (/duplicate|already have|same account/.test(text)) return "duplicate";
  return null;
}

/** Where this account goes when the sale does not happen. `quarantine` sits alongside the
 *  fates because it is the same move with no verdict attached — the generic *Set aside* the
 *  tab has always had and this panel could not reach. */
export type FateChoice = AccountFate | "quarantine";

/** One heading and one grid, given a list.
 *
 *  The two groups were written out twice: the same twenty lines of button markup under two
 *  headings, differing by a single `.filter()`. Two copies of a button is two buttons to keep
 *  in step, and they had already drifted apart once. */
function FateGrid({
  heading,
  options,
  suggested,
  disabled,
  onPick,
}: {
  heading: string;
  options: typeof FATE_OPTIONS;
  suggested: AccountFate | null;
  disabled: boolean;
  onPick: (key: FateChoice) => void;
}) {
  return (
    <>
      <p className="mt-3 text-xs font-medium text-faint">
        {heading}
      </p>
      <div className="mt-1.5 grid grid-cols-2 gap-2">
        {options.map((opt) => (
          <button
            key={opt.key}
            type="button"
            disabled={disabled}
            onClick={() => onPick(opt.key)}
            className={cx(
              "press flex flex-col items-start gap-0.5 rounded-control border px-3 py-2 text-left transition disabled:opacity-60",
              suggested === opt.key
                ? "border-line-strong bg-warn-soft"
                : "border-line bg-sunken hover:border-line-strong hover:bg-surface",
            )}
          >
            <span className="text-base font-medium text-ink">
              {opt.label}
              {suggested === opt.key && (
                <span className="ml-1.5 text-2xs font-semibold text-warn">suggested</span>
              )}
            </span>
            <span className="text-xs text-muted">{opt.blurb}</span>
          </button>
        ))}
      </div>
    </>
  );
}

/** "Didn't sell? Set its fate." The alternative outcome to recording a sale: the buyer
 *  refused it (the ❄️ frozen reply that motivated this), or the account is otherwise gone.
 *
 *  Shut until asked for. Open, it is five buttons, two headings and two paragraphs — which
 *  made the outcome that almost never happens the tallest thing in the drawer, pushing the
 *  price field it sat under off the screen. The same five fates are on the row's ⋯ menu and
 *  on the selection bar, so nothing is only reachable here. */
function FateSection({
  account,
  note,
  suggested,
  onDone,
}: {
  account: AccountSummary;
  /** Whatever the operator typed in step 3. It travels with the fate as its reason — for
   *  `waiting` especially, where *"timer ends 17 Aug 14:50"* is the whole point of the
   *  bucket and a date nobody wrote down is a bucket nobody can empty. */
  note: string;
  suggested: AccountFate | null;
  onDone: () => void;
}) {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const toast = useToast();
  const setFate = useMutation({
    mutationFn: (fate: FateChoice) => api.bulk(fate, [account.phone], note.trim() || undefined),
    onSuccess: (result, fate) => {
      ["accounts", "account-stats", "readiness-summary", "dashboard", "onboarding"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
      // The server can leave the number where it is. Said as it is, and the window stays open.
      const refused = notMoved(result);
      if (refused !== null) {
        toast.error("Couldn't move account", refused);
        return;
      }
      toast.success(
        fate === "quarantine" ? "Set aside" : `Moved to ${fate}`,
        "Release from the row menu to undo.",
      );
      onDone();
    },
    onError: (error) => toast.error("Couldn't move account", problemOf(error)?.detail),
  });

  return (
    <section className="rounded-panel border border-line bg-surface">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className={cx(
          "press flex w-full items-center gap-2.5 px-3.5 py-2.5 text-left hover:bg-sunken",
          // Open, the bottom corners meet the divider below; rounding them there leaves a
          // sliver of surface showing through the hover fill.
          open ? "rounded-t-panel" : "rounded-panel",
        )}
      >
        <Icon.Alert size={14} {...ICON} className="shrink-0 text-warn" />
        <span className="min-w-0 flex-1">
          <span className="block text-base font-medium text-ink">
            Didn&apos;t sell? Record what happened
          </span>
        </span>
        {open ? (
          <Icon.ChevronUp size={14} {...ICON} className="shrink-0 text-faint" />
        ) : (
          <Icon.ChevronDown size={14} {...ICON} className="shrink-0 text-faint" />
        )}
      </button>

      {open && (
        <div className="border-t border-line px-3.5 pb-3.5">
          {/* Sold is money: the price, the buyer and the verification window all belong on it,
              and step 3 is what writes them to the books. This used to be a whole green button
              here that scrolled back up to that field — a second door to a primary button that
              never leaves the screen. A sentence does the same job. */}
          <FateGrid
            heading="it will not be sold"
            options={FATE_OPTIONS.filter((opt) => opt.gone)}
            suggested={suggested}
            disabled={setFate.isPending}
            onPick={(key) => setFate.mutate(key)}
          />
          <FateGrid
            heading="not yet, or not its fault"
            options={FATE_OPTIONS.filter((opt) => !opt.gone)}
            suggested={suggested}
            disabled={setFate.isPending}
            onPick={(key) => setFate.mutate(key)}
          />
        </div>
      )}
    </section>
  );
}

/**
 * The cloud password, mid-sale.
 *
 * This panel used to say *"it is in the account's sidecar — the app never displays it"*, which
 * was simply untrue: the account drawer has revealed it through the audited
 * `POST /accounts/{phone}/reveal/twofa_password` since P1. So at the one moment the operator
 * actually needs the value — a buyer asking for it with the number already handed over — the
 * app sent them to open a JSON file on disk, past a button that would have given it to them.
 *
 * Same endpoint, same audit line, same deliberate click as the drawer. Hidden until asked for:
 * a password that is never requested is never sent, never logged in between, and never sitting
 * in a response the browser cached.
 *
 * It is also the one of the three places that said "no password is stored" which can do
 * something about it, which is why `SAID_ELSEWHERE` keeps this one and drops the other two.
 */
function CloudPassword({ phone, stored }: { phone: string; stored: boolean }) {
  const [value, setValue] = useState<string | null>(null);
  const toast = useToast();
  const reveal = useMutation({
    mutationFn: () => api.revealSecret(phone, "twofa_password"),
    onSuccess: (result) => setValue(result.value),
    onError: (error) => toast.error("Couldn't read code", problemOf(error)?.detail),
  });

  if (!stored) {
    return (
      <Callout tone="warn" compact className="mt-2.5">
        2FA is set and no password is stored: if the buyer asks, the sale stalls
      </Callout>
    );
  }

  return (
    <div className="mt-2.5 rounded-control border border-line bg-sunken px-3 py-2.5">
      <p className="text-sm font-medium text-ink">This account has a cloud password</p>
      {value === null ? (
        <div className="mt-1.5 flex items-center gap-2">
          <Button size="sm" onClick={() => reveal.mutate()} loading={reveal.isPending}>
            <Icon.Eye size={12} {...ICON} />
            Show it
          </Button>
          <span className="text-xs text-faint">
            asked for by name, and written to the activity log
          </span>
        </div>
      ) : (
        <div className="mt-1.5 flex items-center justify-between gap-3">
          <span className="break-all font-mono text-lg font-semibold tracking-wide text-ink">
            {value}
          </span>
          <CopyButton value={value}>Copy password</CopyButton>
        </div>
      )}
    </div>
  );
}

export type { ManualSalePreview };
