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
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type AccountFate,
  type AccountSummary,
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

type Phase = "idle" | "waiting" | "found" | "none" | "failed";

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
   * starting another. */
  const reserved = useRef(false);
  const settled = useRef(false);
  const reserve = useMutation({
    mutationFn: (key: string) => api.startManualSale(account.phone, key),
    onSuccess: () => {
      reserved.current = true;
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
    },
  });
  useEffect(() => {
    if (!buyer || reserved.current || reserve.isPending) return;
    reserve.mutate(buyer);
  }, [buyer]);

  // Closing without recording gives the account back. `cancel` is a no-op once the sale is
  // written (the reservation has a verdict and is no longer open), so this is safe either way.
  const close = useCallback(() => {
    if (reserved.current && !settled.current) {
      void api.cancelManualSale(account.phone).finally(() => {
        queryClient.invalidateQueries({ queryKey: ["accounts"] });
        queryClient.invalidateQueries({ queryKey: ["account-stats"] });
      });
    }
    onClose();
  }, [account.phone, onClose, queryClient]);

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
    mutationFn: () => api.handedOverManualSale(account.phone),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["manual-sale-state", account.phone] }),
  });
  const sentAt = watched.data?.stage === "submitting_number" ? watched.data.stage_at : null;

  // D57 — the other devices are signed out before the number goes out. The reservation
  // queues it on its own; this is the button for a second try, or for the policy being off.
  const endSessions = useMutation({
    mutationFn: () => api.endOtherSessions(account.phone),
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

  /* ---- the login code -------------------------------------------------- */
  const [phase, setPhase] = useState<Phase>("idle");
  const [taskId, setTaskId] = useState<number | null>(null);
  const [code, setCode] = useState<string | null>(null);
  const [codeNote, setCodeNote] = useState<string>("");
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [revealedAt, setRevealedAt] = useState<number | null>(null);
  const [now, setNow] = useState(Date.now());

  // The clock runs while the reader is listening *and* while a code is on screen. A code used
  // to sit there indefinitely, looking exactly as valid on minute six as on second one —
  // Telegram's own expire in minutes, so a stale code reads as a buyer problem rather than the
  // clock it actually is.
  useEffect(() => {
    if (phase !== "waiting" && phase !== "found") return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [phase]);

  // Resume where the sale actually got to. The reservation carries its stage, and asking for
  // the code is what moves it past `submitting_number` — so a reload that finds it further on
  // opens at step 2 instead of sending the operator back to "copy the number". It does not
  // resume a *code*: codes are never persisted, and pretending one is still in hand would be
  // worse than asking for another.
  useEffect(() => {
    const stage = reserve.data?.stage;
    if (!stage || stage === "submitting_number" || phase !== "idle") return;
    setPhase("none");
    setCodeNote("The buyer had already asked for a code in this sale. Read a fresh one.");
  }, [reserve.data?.stage]);

  const fetchCode = useMutation({
    mutationFn: () => api.loginCode(account.phone),
    onMutate: () => {
      setPhase("waiting");
      setCode(null);
      setCodeNote("");
      setStartedAt(Date.now());
    },
    onSuccess: (task) => setTaskId(task.id),
    onError: (error) => {
      setPhase("failed");
      setCodeNote(problemOf(error)?.detail ?? (error as Error).message);
    },
  });

  const task = useQuery({
    queryKey: ["task", taskId],
    queryFn: () => api.task(taskId as number),
    enabled: taskId !== null && phase === "waiting",
    refetchInterval: (query) =>
      query.state.data && ["done", "failed", "dead"].includes(query.state.data.state) ? false : 1000,
  });

  // The code is never in the task result — a task result is written to the database and served
  // by GET, which is no place for a login code. The reader reports that one arrived; this takes
  // it from the server's short-lived memory, once, through an audited endpoint.
  const reveal = useMutation({
    mutationFn: () => api.revealLoginCode(account.phone),
    onSuccess: (secret) => {
      setCode(secret.value);
      setRevealedAt(Date.now());
      setPhase("found");
    },
    onError: (error) => {
      setPhase("none");
      setCodeNote(
        problemOf(error)?.detail ??
          "The code could not be read back. Ask the buyer to send another.",
      );
    },
  });

  useEffect(() => {
    const finished = task.data;
    if (!finished || phase !== "waiting") return;
    if (finished.state === "done") {
      const result = finished.result ?? {};
      setTaskId(null);
      if (result.code_available) {
        setCodeNote(
          result.source === "recent"
            ? "It was already waiting in the account's service chat."
            : `It arrived after ${result.waited_s ?? 0}s.`,
        );
        reveal.mutate();
        return;
      }
      setPhase("none");
      setCodeNote(
        result.detail
          ? String(result.detail)
          : `Nothing arrived in ${result.waited_s ?? 0}s. Ask the buyer to try again, then click once more.`,
      );
    } else if (finished.state === "dead" || finished.state === "failed") {
      setPhase("failed");
      setCodeNote(finished.last_error ?? "The reader gave up.");
      setTaskId(null);
    }
  }, [task.data, phase]);

  /* ---- recording ------------------------------------------------------- */
  const [price, setPrice] = useState<string>("");
  const [note, setNote] = useState("");
  useEffect(() => {
    if (shown?.suggested_price_cents !== null && shown?.suggested_price_cents !== undefined && !price) {
      setPrice((shown.suggested_price_cents / 100).toFixed(2));
    }
  }, [shown?.suggested_price_cents, price]);

  const priceCents = Math.round((parseFloat(price || "0") || 0) * 100);

  const record = useMutation({
    // A sign-out mints its confirmation here and nowhere else — one token, for one attempt the
    // operator has just confirmed, instead of a fresh live token on every preview refetch.
    mutationFn: async () => {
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
        offer_id: reserve.data?.offer_id ?? null,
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
  const waitedSeconds = startedAt ? Math.round((now - startedAt) / 1000) : 0;
  const codeAgeSeconds = revealedAt ? Math.round((now - revealedAt) / 1000) : 0;
  //: Past this, say so. Telegram does not publish the lifetime and it varies, so this is a
  //: prompt to check rather than a claim that the code is dead — hence "may have expired".
  const codeIsStale = codeAgeSeconds >= 120;

  return (
    <Drawer
      title="Sell by hand"
      subtitle={
        <span className="flex items-center gap-2">
          <span className="font-mono text-ink">+{account.phone}</span>
          <CountryCell iso={account.country_iso} name={account.country_name} dial={account.dial_code} compact />
          {/* While the drawer is open the account really is `offered` — reserved by this sale.
              Saying so is friendlier than showing the raw state and letting the operator wonder
              who else is selling it. */}
          {reserve.isSuccess ? (
            <span className="text-[11.5px] text-muted">held for this sale</span>
          ) : (
            <Pill value={account.availability} size="sm" dot />
          )}
        </span>
      }
      icon={<Icon.SellByHand size={16} {...ICON} />}
      onClose={close}
      width="max-w-xl"
      footer={
        <>
          <Button onClick={close}>Close</Button>
          <Button
            variant={willSignOut ? "danger" : "primary"}
            loading={record.isPending}
            disabled={
              blocked ||
              !buyer ||
              priceCents <= 0 ||
              (willSignOut && shown !== undefined && !shown.can_sign_out_now)
            }
            onClick={() => (willSignOut ? setConfirming(true) : record.mutate())}
          >
            <Icon.Check size={12} {...ICON} />
            {willSignOut ? "Record sale and sign out" : "Record sale"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {/* ------------------------------------------------------ the buyer */}
        {/* Locked once the account is reserved, and this is not tidiness.
            `manual_sales.start` returns the *existing* reservation whatever `buyer_key` says,
            so changing this afterwards left the code watcher listening to buyer A while
            `record` booked the sale against buyer B -- a sale on the wrong books, with the
            login code being read from a chat nobody was selling in. The reservation is the
            commitment; cancel the drawer to change your mind. */}
        <Field
          label="Sold to"
          hint={
            reserve.isSuccess
              ? "Reserved with this buyer. Cancel and start again to sell it to another."
              : "Which bot or app you are selling in. The entry method differs per buyer."
          }
        >
          <select
            className={selectClass}
            value={buyer}
            disabled={reserve.isSuccess || reserve.isPending}
            onChange={(event) => setBuyer(event.target.value)}
          >
            {sellable.map((entry) => (
              <option key={entry.key} value={entry.key}>
                {entry.display_name} — {entry.bot_handle}
              </option>
            ))}
          </select>
        </Field>

        {reserve.isError && (
          <Callout tone="bad" compact>
            {problemOf(reserve.error)?.detail ??
              "This account could not be reserved for a hand-sale — something else is selling it."}
          </Callout>
        )}
        {shown?.blockers.map((blocker) => (
          <Callout key={blocker} tone="bad" compact>
            {blocker}
          </Callout>
        ))}
        {shown?.warnings.map((warning) => (
          <Callout key={warning} tone="warn" compact>
            {warning}
          </Callout>
        ))}

        {/* Before step 1, because step 1 sends the number to a buyer.
            This panel used to open with "copy the number and paste it to the buyer" and
            reach Telegram only at step 2, so an account with a dead exit let the operator
            hand over a number and *then* fail: "Could not connect as …: Connection to
            Telegram failed 5 time(s)", with the number already sent (2026-08-31). The row
            on Inventory knew; this panel never asked. It is a warning and not a blocker —
            recording a sale never dials, and a sale agreed out of band is still a sale. */}
        {shown && !shown.ready && shown.blockers.length === 0 && (
          <NotReady checks={shown.readiness_checks} blocker={shown.readiness_blocker} />
        )}

        {/* --------------------------------------------------------- step 1 */}
        <StepCard
          number={1}
          title="Copy the number and paste it to the buyer"
          done={phase !== "idle"}
        >
          <div className="flex items-center justify-between gap-3 rounded-[7px] border border-line bg-sunken px-3 py-2.5">
            <span className="font-mono text-[18px] font-semibold tracking-wide text-ink">+{account.phone}</span>
            <span onClickCapture={() => handedOver.mutate()}>
              <CopyButton value={`+${account.phone}`}>Copy number</CopyButton>
            </span>
          </div>
          {sentAt && (
            <p className="mt-2 flex items-center gap-1.5 text-[12px] text-muted">
              <Icon.Spinner size={12} {...ICON} className="animate-spin text-accent" />
              Sent <RelativeTime value={sentAt} /> — watching{" "}
              {shown?.display_name ?? "the buyer"} for the code request.
            </p>
          )}
          {shown && (
            <p className="mt-2 flex items-start gap-2 text-[12px] leading-relaxed text-muted">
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
          title="When the buyer asks for the code, get it here"
          done={phase === "found"}
          active={phase !== "idle" && phase !== "found"}
        >
          <div>
            {phase === "idle" && otpRequested ? (
              /* Detected, not asserted. The button below still exists for the case this
                 cannot see — a sale made from a Telegram account the app does not hold — but
                 it is no longer the way the workflow moves, and it no longer claims to be the
                 thing that *makes* the code readable. */
              <div className="space-y-2">
                <Callout tone="good" compact>
                  <span className="font-medium">Buyer asked for the code.</span> Seen in{" "}
                  {shown?.display_name ?? "the buyer"}&apos;s chat.
                </Callout>
                <Button
                  variant="primary"
                  onClick={() => fetchCode.mutate()}
                  loading={fetchCode.isPending}
                >
                  <Icon.Otp size={12} {...ICON} />
                  Read the code now
                </Button>
              </div>
            ) : phase === "idle" ? (
              /* The buyer's turn comes first, and the button used to pretend otherwise.
                 "Get the login code" invites a click the moment the drawer opens — but
                 Telegram only sends a code once the *buyer* starts the sign-in, so a click
                 before that dials the account, listens to silence and spends a rate-limited
                 action for nothing. §77 is what learning this cost on the automated path: a
                 run that read the OTP straight after submitting hunted for a code nobody had
                 caused. The wording now states whose turn it is and makes the click an
                 affirmation. It is not a lock — an operator who knows better can still press
                 it — because the earlier lesson here is that friction without matching risk
                 buys nothing (the typed-phrase gate, §4.2). */
              <div className="space-y-2">
                <p className="text-[12px] text-muted">
                  Telegram sends the code once the buyer starts login. Reading early finds
                  nothing.
                </p>
                {/* Secondary now. The primary path is the watcher above; this is the fallback
                    for a sale the app cannot see, and it writes the same stage. */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 text-[12px] text-muted">
                    <Icon.Spinner size={12} {...ICON} className="animate-spin text-accent" />
                    Watching {shown?.display_name ?? "the buyer"}&apos;s chat…
                  </span>
                  <Button size="sm" onClick={() => fetchCode.mutate()} loading={fetchCode.isPending}>
                    <Icon.Otp size={12} {...ICON} />
                    It asked already — read it
                  </Button>
                </div>
              </div>
            ) : phase === "none" || phase === "failed" ? (
              /* A miss gets a paragraph, not a caption. It used to read "Nothing arrived in
                 122s" beside the button, which is a fact and not an answer: on 2026-08-31 ten
                 reads on this laptop ended exactly there and every one of the numbers went
                 unsold. The reader now reports what the account's own Telegram actually held —
                 a code it called stale, traffic without codes (SMS delivery, from in here), or
                 an empty chat — and those need different things from the operator, so they need
                 the room to say so. */
              <div className="space-y-2">
                <Callout tone={phase === "failed" ? "bad" : "warn"} compact>
                  {codeNote}
                </Callout>
                <Button variant="primary" onClick={() => fetchCode.mutate()} loading={fetchCode.isPending}>
                  <Icon.Otp size={12} {...ICON} />
                  Try again
                </Button>
              </div>
            ) : phase === "waiting" ? (
              <div className="flex items-center gap-2.5 rounded-[7px] border border-accent-line bg-accent-soft px-3 py-2.5 text-[12px] text-accent">
                <Icon.Spinner size={14} {...ICON} className="animate-spin" />
                <span>
                  Listening for the code… <span className="font-mono tabular-nums">{waitedSeconds}s</span>
                </span>
                <span className="ml-auto text-[11px] opacity-70">the account is dialled through its own exit</span>
              </div>
            ) : (
              <div
                className={cx(
                  "rounded-[7px] border px-3 py-3",
                  codeIsStale ? "border-warn bg-warn-soft" : "border-good bg-good-soft",
                )}
              >
                <div className="flex items-center justify-between gap-3">
                  <span
                    className={cx(
                      "font-mono text-[30px] font-semibold tracking-[0.25em]",
                      codeIsStale ? "text-warn" : "text-good",
                    )}
                  >
                    {code}
                  </span>
                  <div className="flex items-center gap-2.5">
                    {/* How old this code is, counting up. It used to sit here looking as valid
                        on minute six as on second one. */}
                    <span
                      className={cx(
                        "font-mono tabular-nums text-[11.5px]",
                        codeIsStale ? "text-warn" : "text-muted",
                      )}
                    >
                      {codeAgeSeconds}s old
                    </span>
                    <CopyButton value={code ?? ""}>Copy code</CopyButton>
                  </div>
                </div>
                <p className={cx("mt-1 text-[11.5px]", codeIsStale ? "text-warn" : "text-good")}>
                  {codeIsStale
                    ? "This code may have expired — Telegram's last minutes. Ask the buyer to request another and read a new one."
                    : `${codeNote} Paste it to the buyer now — codes expire in minutes.`}
                </p>
                <button
                  type="button"
                  onClick={() => fetchCode.mutate()}
                  className="mt-1.5 text-[11.5px] text-muted hover:text-ink hover:underline"
                >
                  The buyer asked again — read a new code
                </button>
              </div>
            )}
          </div>

          {shown?.twofa_present && (
            <CloudPassword phone={account.phone} stored={shown.twofa_password_stored} />
          )}
        </StepCard>

        {/* --------------------------------------------------------- step 3 */}
        <StepCard
          number={3}
          title="Record what the buyer said"
          active={phase === "found"}
          id="hand-sale-record"
        >
          <div className="grid grid-cols-2 gap-2.5">
            <Field
              label="Price paid (USD)"
              hint={
                shown?.suggested_price_cents !== null && shown?.suggested_price_cents !== undefined ? (
                  <>
                    Listed at {money(shown.suggested_price_cents)}
                    {shown.price_age_seconds !== null && (
                      <>
                        {" "}
                        (<Age seconds={shown.price_age_seconds} /> old)
                      </>
                    )}
                  </>
                ) : (
                  "No listed price for this country"
                )
              }
            >
              <input
                type="number"
                step="0.01"
                min={0}
                className={cx(inputClass, "font-mono")}
                value={price}
                onChange={(event) => setPrice(event.target.value)}
              />
            </Field>
            <Field label="Verification" hint="Money inside the window is not yours yet.">
              <div className="flex h-[30px] items-center text-[12.5px] text-muted">
                {shown?.verification_seconds
                  ? `${humanWindow(shown.verification_seconds)} at this buyer`
                  : "immediate"}
              </div>
            </Field>
          </div>
          <Field label="Note (optional)">
            <textarea
              className={cx(textareaClass, "min-h-[56px]")}
              value={note}
              placeholder="e.g. paste the buyer's confirmation line"
              onChange={(event) => setNote(event.target.value)}
            />
          </Field>

          <label className="mt-3 flex cursor-pointer items-start gap-2.5 rounded-[7px] border border-line bg-sunken px-3 py-2.5">
            <input
              type="checkbox"
              className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-[var(--color-bad)]"
              checked={willSignOut}
              onChange={(event) => setSignOut(event.target.checked)}
            />
            <span className="text-[12px] leading-relaxed text-muted">
              <span className="font-medium text-ink">Sign this account out</span>
              {shown?.requires_sign_out ? (
                <>
                  {" "}
                  — <span className="text-bad">{shown.display_name} requires it</span> · deletes the
                  session, permanent.
                </>
              ) : (
                <> — optional for {shown?.display_name ?? "this buyer"} · deletes the session, permanent.</>
              )}
            </span>
          </label>
        </StepCard>

        {/* Didn't sell? Record the fate. The buyer that refused +5356672616 with "frozen by
            the company" is exactly this path — not a sale, and no longer sellable, but frozen.
            A reversible re-label: it makes no Telegram call and Release puts it back. */}
        <FateSection
          account={account}
          note={note}
          suggested={fateFromNote(note)}
          onDone={close}
          onRecordSale={() =>
            document.getElementById("hand-sale-record")?.scrollIntoView({ behavior: "smooth", block: "center" })
          }
        />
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
            <div className="space-y-2 text-[12.5px] leading-relaxed">
              <p>
                <span className="font-mono text-ink">+{account.phone}</span> will be archived and
                then signed out. <span className="text-bad">That deletes its session file
                permanently and cannot be undone.</span>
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

/** What stands between this account and a sale, before the number is handed to anyone.
 *
 *  The same seven checks, in the same words, as the readiness panel in the account drawer and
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
  alive: "Verify it — that alone makes it sellable.",
  credentials: "The pair arrived incomplete. Nothing here can fix it.",
  twofa:
    "Check the sidecar under Files for the password, or reset it from the account drawer — Telegram removes it after seven days and the account comes back on its own.",
  country: "The number does not resolve to a country, so no price applies.",
  buyer: "No buyer pays for this country today. It may sell tomorrow.",
};

const FALLBACK_WHAT_NOW = "You can still record a sale agreed another way.";

/** Whether the account is ours alone, in the drawer's own words, with the one button it needs.
 *
 *  Six states, each a sentence: nothing to do; being done; done and alone; done and not alone;
 *  could not be done; and *not yet* — Telegram lets a session sign the others out only a day
 *  after it was created, and the date is the whole of what the operator needs then. The task
 *  is queued by the reservation itself (`manual_sales.start`), so most of the time this reads
 *  "done" before step 1 has been read. */
function PossessionNote({
  state,
  preview,
  fallback,
  pending,
  onEnd,
}: {
  state: ManualSaleReservation | null;
  preview: ManualSalePreview | null;
  fallback: number | null;
  pending: boolean;
  onEnd: () => void;
}) {
  const others = state?.other_sessions ?? fallback;
  const taskState = state?.possession_task_state ?? null;
  const result = state?.possession ?? null;
  const endable = state?.sessions_endable_at ?? preview?.sessions_endable_at ?? null;
  const policyOn = preview?.sole_possession_policy ?? true;
  const sharedAllowed = preview?.shared_allowed ?? false;

  if (taskState === "pending" || taskState === "leased") {
    return (
      <Callout tone="info" compact className="mt-2">
        <span className="flex items-center gap-2">
          <Icon.Spinner size={12} {...ICON} className="animate-spin text-accent" />
          Signing {others ?? "the"} other device{others === 1 ? "" : "s"} out before you hand
          it over…
        </span>
      </Callout>
    );
  }
  if (taskState === "done" && result?.alone) {
    return (
      <Callout tone="good" compact className="mt-2">
        {result.ended
          ? `Signed ${result.ended} other device${result.ended === 1 ? "" : "s"} out — this account is yours alone.`
          : "No other device is signed in — this account is yours alone."}
      </Callout>
    );
  }
  if (taskState === "done" && result && !result.alone && result.too_young_until) {
    return (
      <Callout
        tone="warn"
        compact
        className="mt-2"
        action={
          <Button size="sm" onClick={onEnd} loading={pending}>
            Try again
          </Button>
        }
      >
        Another device is signed in, and Telegram lets this session sign it out only from{" "}
        {new Date(result.too_young_until).toLocaleString()}.{" "}
        {sharedAllowed
          ? "You can still hand it over; the buyer will wait a day before it verifies."
          : "Hand it over after that, or the buyer will refuse and wait a day."}
      </Callout>
    );
  }
  if (taskState === "done" && result && !result.alone) {
    return (
      <Callout
        tone="warn"
        compact
        className="mt-2"
        action={
          <Button size="sm" onClick={onEnd} loading={pending}>
            Try again
          </Button>
        }
      >
        {result.others_after ?? "Some"} other device(s) are still signed in after the reset.
      </Callout>
    );
  }
  if (taskState === "failed" || taskState === "dead") {
    return (
      <Callout
        tone="bad"
        compact
        className="mt-2"
        action={
          <Button size="sm" onClick={onEnd} loading={pending}>
            Try again
          </Button>
        }
      >
        The other devices could not be signed out{result?.detail ? `: ${result.detail}` : ""}.
      </Callout>
    );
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
  return (
    <Callout
      tone="warn"
      compact
      className="mt-2"
      action={
        <Button size="sm" variant="primary" onClick={onEnd} loading={pending}>
          Sign {others === 1 ? "it" : "them"} out
        </Button>
      }
    >
      {others === 1 ? "One other device is" : `${others} other devices are`} signed in to this
      account. A buyer that checks will refuse it
      {policyOn ? " — sign them out before you copy the number." : "."}
    </Callout>
  );
}

function NotReady({ checks, blocker }: { checks: ReadinessCheck[]; blocker: string | null }) {
  const failed = checks.filter((check) => !check.ok);
  const passed = checks.filter((check) => check.ok);
  return (
    <section className="rounded-[9px] border border-line bg-warn-soft p-3.5">
      {/* The reason, in the heading.
          This said "This account cannot be sold right now" and put the *why* in a list below
          it. The heading is the part that gets read, and it was the one part carrying no
          information: every blocked account said the same eleven words whether it was waiting
          on a dead exit or on a session somebody forgot to close. The first failed check is
          already computed — `readiness_blocker` — and already has an English sentence in the
          shared vocabulary. It belongs here. */}
      {/* Heading, reason, what to do — three lines the eye takes in at once, rather than one
          sentence carrying all three. */}
      <h3 className="flex items-center gap-2 text-[13px] font-semibold text-ink">
        <Icon.Alert size={14} {...ICON} className="shrink-0 text-warn" />
        Can&apos;t sell
      </h3>
      <p className="mt-1 text-[12.5px] font-medium text-warn">
        {(blocker && (BLOCKER_SENTENCE[blocker] ?? blocker)) ?? "a check has not passed"}
      </p>
      <p className="mt-0.5 text-[12px] text-muted">{WHAT_NOW[blocker ?? ""] ?? FALLBACK_WHAT_NOW}</p>
      <ul className="mt-2.5 space-y-1.5">
        {failed.map((check) => (
          <li key={check.key} className="flex items-baseline gap-2 text-[12px]">
            <Icon.Fail size={12} {...ICON} className="shrink-0 translate-y-[2px] text-bad" />
            <span className="w-[104px] shrink-0 font-medium text-ink">{check.label}</span>
            <span className="min-w-0 flex-1 text-muted">{check.detail}</span>
            {check.key === blocker && failed.length > 1 && (
              <span className="shrink-0 text-[11px] font-semibold text-warn">fix this first</span>
            )}
          </li>
        ))}
        {passed.length > 0 && (
          <li className="flex items-baseline gap-2 pt-0.5 text-[11.5px] text-faint">
            <Icon.Check size={11} {...ICON} className="shrink-0 translate-y-[2px] text-good" />
            <span>{passed.map((check) => check.label).join(" · ")} — all fine</span>
          </li>
        )}
      </ul>
    </section>
  );
}

function StepCard({
  number,
  title,
  done,
  active,
  children,
  id,
}: {
  number: number;
  title: string;
  done?: boolean;
  active?: boolean;
  children: React.ReactNode;
  id?: string;
}) {
  return (
    <section
      id={id}
      className={cx("rounded-[9px] border p-3.5", active ? "border-accent-line bg-surface" : "border-line bg-surface")}
    >
      <h3 className="mb-2.5 flex items-center gap-2.5 text-[13px] font-semibold text-ink">
        <span
          className={cx(
            "flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-[11px] font-bold",
            done ? "bg-good text-good-ink" : active ? "bg-accent text-accent-ink" : "bg-sunken text-faint ring-1 ring-line-strong",
          )}
        >
          {done ? <Icon.Check size={12} {...ICON} /> : number}
        </span>
        {title}
      </h3>
      {children}
    </section>
  );
}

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

/** "Didn't sell? Set its fate." The alternative outcome to recording a sale: the buyer
 *  refused it (the ❄️ frozen reply that motivated this), or the account is otherwise gone. */
function FateSection({
  account,
  note,
  suggested,
  onDone,
  onRecordSale,
}: {
  onRecordSale: () => void;
  account: AccountSummary;
  /** Whatever the operator typed in step 3. It travels with the fate as its reason — for
   *  `waiting` especially, where *"timer ends 17 Aug 14:50"* is the whole point of the
   *  bucket and a date nobody wrote down is a bucket nobody can empty. */
  note: string;
  suggested: AccountFate | null;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const setFate = useMutation({
    mutationFn: (fate: FateChoice) => api.bulk(fate, [account.phone], note.trim() || undefined),
    onSuccess: (_result, fate) => {
      ["accounts", "account-stats", "readiness-summary", "dashboard", "onboarding"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
      toast.success(
        fate === "quarantine" ? "Set aside" : `Moved to ${fate}`,
        "Release from the row menu to undo.",
      );
      onDone();
    },
    onError: (error) => toast.error("Couldn't move account", problemOf(error)?.detail),
  });

  return (
    <section className="rounded-[9px] border border-line bg-surface p-3.5">
      <h3 className="flex items-center gap-2 text-[13px] font-semibold text-ink">
        <Icon.Alert size={14} {...ICON} className="shrink-0 text-warn" />
        Didn&apos;t sell? Set what happened to it
      </h3>
      <p className="mt-1 text-[12px] text-muted">
        Moves it out of Sellable. Nothing is dialled, and you can put it back.{" "}
        <span className="text-faint">If it sold, record it in step 3 instead.</span>
      </p>
      {note.trim() && (
        <p className="mt-2 text-[11.5px] text-muted">
          Your note in step 3 is kept with whichever you pick.
        </p>
      )}
      {/* Sold, asked for twice and built the only way it can safely be built.
          A sale is money: the price, the buyer and the verification window all belong on it,
          and step 3 above is what writes them to the books. A second button that marked an
          account sold without them would let inventory and the ledger disagree, which is the
          one thing this schema exists to prevent. So it takes you there rather than doing it
          here — one click, same place, nothing lost. */}
      <button
        type="button"
        onClick={onRecordSale}
        className="press mt-2.5 flex w-full items-center gap-2 rounded-[7px] border border-good-line bg-good-soft px-3 py-2 text-left hover:border-good"
      >
        <Icon.Money size={14} {...ICON} className="shrink-0 text-good" />
        <span>
          <span className="block text-[12.5px] font-medium text-ink">It sold</span>
          <span className="block text-[11px] text-muted">
            Record the price in step 3 — that is what books it
          </span>
        </span>
      </button>

      <p className="mt-3 text-[10.5px] font-semibold uppercase tracking-[0.05em] text-faint">
        it will not be sold
      </p>
      <div className="mt-1.5 grid grid-cols-2 gap-2">
        {FATE_OPTIONS.filter((opt) => opt.gone).map((opt) => (
          <button
            key={opt.key}
            type="button"
            disabled={setFate.isPending}
            onClick={() => setFate.mutate(opt.key)}
            className={cx(
              "flex flex-col items-start gap-0.5 rounded-[7px] border px-3 py-2 text-left transition disabled:opacity-60",
              suggested === opt.key
                ? "border-line-strong bg-warn-soft"
                : "border-line bg-sunken hover:border-line-strong hover:bg-surface",
            )}
          >
            <span className="text-[12.5px] font-medium text-ink">
              {opt.label}
              {suggested === opt.key && (
                <span className="ml-1.5 text-[10px] font-semibold text-warn">suggested</span>
              )}
            </span>
            <span className="text-[11px] text-muted">{opt.blurb}</span>
          </button>
        ))}
      </div>
      <p className="mt-3 text-[10.5px] font-semibold uppercase tracking-[0.05em] text-faint">
        not yet, or not its fault
      </p>
      <div className="mt-1.5 grid grid-cols-2 gap-2">
        {FATE_OPTIONS.filter((opt) => !opt.gone).map((opt) => (
          <button
            key={opt.key}
            type="button"
            disabled={setFate.isPending}
            onClick={() => setFate.mutate(opt.key)}
            className={cx(
              "flex flex-col items-start gap-0.5 rounded-[7px] border px-3 py-2 text-left transition disabled:opacity-60",
              suggested === opt.key
                ? "border-line-strong bg-warn-soft"
                : "border-line bg-sunken hover:border-line-strong hover:bg-surface",
            )}
          >
            <span className="text-[12.5px] font-medium text-ink">
              {opt.label}
              {suggested === opt.key && (
                <span className="ml-1.5 text-[10px] font-semibold text-warn">suggested</span>
              )}
            </span>
            <span className="text-[11px] text-muted">{opt.blurb}</span>
          </button>
        ))}
      </div>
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
        Two-step verification is set and no password is stored. If the buyer asks for it, this
        sale will stall — there is nothing to send them.
      </Callout>
    );
  }

  return (
    <div className="mt-2.5 rounded-[7px] border border-line bg-sunken px-3 py-2.5">
      <p className="text-[12px] font-medium text-ink">This account has a cloud password</p>
      {value === null ? (
        <div className="mt-1.5 flex items-center gap-2">
          <Button size="sm" onClick={() => reveal.mutate()} loading={reveal.isPending}>
            <Icon.Eye size={12} {...ICON} />
            Show it
          </Button>
          <span className="text-[11px] text-faint">
            asked for by name, and written to the activity log
          </span>
        </div>
      ) : (
        <div className="mt-1.5 flex items-center justify-between gap-3">
          <span className="break-all font-mono text-[15px] font-semibold tracking-wide text-ink">
            {value}
          </span>
          <CopyButton value={value}>Copy password</CopyButton>
        </div>
      )}
    </div>
  );
}

export type { ManualSalePreview };
