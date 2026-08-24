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

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type AccountSummary, type ManualSalePreview } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  Callout,
  Checkbox,
  CopyButton,
  CountryCell,
  Drawer,
  Field,
  Pill,
  cx,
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

  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const sellable = useMemo(() => (buyers.data ?? []).filter((buyer) => buyer.active), [buyers.data]);
  const [buyer, setBuyer] = useState<string>("");
  useEffect(() => {
    if (buyer || !sellable.length) return;
    const preferred = sellable.find((entry) => entry.key === defaultBuyer);
    setBuyer((preferred ?? sellable[0]).key);
  }, [buyer, sellable, defaultBuyer]);

  const [signOut, setSignOut] = useState(false);
  const preview = useQuery({
    queryKey: ["manual-sale-preview", account.phone, buyer, signOut],
    queryFn: () => api.manualSalePreview(account.phone, buyer, signOut),
    enabled: !!buyer,
  });
  const shown = preview.data;

  // Default the sign-out to what the buyer needs, once we know it.
  useEffect(() => {
    if (shown && shown.requires_sign_out && shown.can_sign_out_now && !signOut) setSignOut(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown?.buyer]);

  /* ---- the login code -------------------------------------------------- */
  const [phase, setPhase] = useState<Phase>("idle");
  const [taskId, setTaskId] = useState<number | null>(null);
  const [code, setCode] = useState<string | null>(null);
  const [codeNote, setCodeNote] = useState<string>("");
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    if (phase !== "waiting") return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [phase]);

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

  useEffect(() => {
    const finished = task.data;
    if (!finished || phase !== "waiting") return;
    if (finished.state === "done") {
      const result = finished.result ?? {};
      if (result.code) {
        setCode(String(result.code));
        setPhase("found");
        setCodeNote(
          result.source === "recent"
            ? "It was already waiting in the account's service chat."
            : `It arrived after ${result.waited_s ?? 0}s.`,
        );
      } else {
        setPhase("none");
        setCodeNote(
          result.detail
            ? String(result.detail)
            : `Nothing arrived in ${result.waited_s ?? 0}s. Ask the buyer to try again, then click once more.`,
        );
      }
      setTaskId(null);
    } else if (finished.state === "dead" || finished.state === "failed") {
      setPhase("failed");
      setCodeNote(finished.last_error ?? "The reader gave up.");
      setTaskId(null);
    }
  }, [task.data, phase]);

  /* ---- recording ------------------------------------------------------- */
  const [price, setPrice] = useState<string>("");
  const [note, setNote] = useState("");
  const [typed, setTyped] = useState("");
  useEffect(() => {
    if (shown?.suggested_price_cents !== null && shown?.suggested_price_cents !== undefined && !price) {
      setPrice((shown.suggested_price_cents / 100).toFixed(2));
    }
  }, [shown?.suggested_price_cents, price]);

  const priceCents = Math.round((parseFloat(price || "0") || 0) * 100);
  const needsPhrase = signOut && !!shown?.confirmation_phrase;
  const phraseOk = !needsPhrase || typed.trim() === shown?.confirmation_phrase;

  const record = useMutation({
    mutationFn: () =>
      api.manualSale(account.phone, {
        buyer,
        price_cents: priceCents,
        note: note || null,
        sign_out: signOut,
        confirm_token: signOut ? shown?.confirm_token : null,
      }),
    onSuccess: (result) => {
      ["accounts", "account-stats", "sales", "sales-summary", "dashboard", "notifications", "onboarding", "runs"].forEach(
        (key) => queryClient.invalidateQueries({ queryKey: [key] }),
      );
      toast.success(
        "Sale recorded",
        result.sign_out_task_id
          ? `${money(priceCents)} to ${shown?.display_name ?? buyer}. The sign-out is queued — watch the row.`
          : `${money(priceCents)} to ${shown?.display_name ?? buyer}. The account is marked sold.`,
      );
      onClose();
    },
    onError: (error) => toast.error("Could not record that", problemOf(error)?.detail),
  });

  const blocked = !!shown?.blockers.length;
  const waitedSeconds = startedAt ? Math.round((now - startedAt) / 1000) : 0;

  return (
    <Drawer
      title="Sell by hand"
      subtitle={
        <span className="flex items-center gap-2">
          <span className="font-mono text-ink">+{account.phone}</span>
          <CountryCell iso={account.country_iso} name={account.country_name} dial={account.dial_code} compact />
          <Pill value={account.availability} size="sm" dot />
        </span>
      }
      icon={<Icon.SellByHand size={16} {...ICON} />}
      onClose={onClose}
      width="max-w-xl"
      footer={
        <>
          <Button onClick={onClose}>Close</Button>
          <Button
            variant={signOut ? "danger" : "primary"}
            loading={record.isPending}
            disabled={blocked || !buyer || priceCents < 0 || !phraseOk || (signOut && !shown?.confirm_token)}
            onClick={() => record.mutate()}
          >
            <Icon.Check size={12} {...ICON} />
            {signOut ? "Record sale and sign out" : "Record sale"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {/* ------------------------------------------------------ the buyer */}
        <Field label="Sold to" hint="Which bot or app you are selling in. The entry method differs per buyer.">
          <select className={selectClass} value={buyer} onChange={(event) => setBuyer(event.target.value)}>
            {sellable.map((entry) => (
              <option key={entry.key} value={entry.key}>
                {entry.display_name} — {entry.bot_handle}
              </option>
            ))}
          </select>
        </Field>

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

        {/* --------------------------------------------------------- step 1 */}
        <StepCard
          number={1}
          title="Copy the number and paste it to the buyer"
          done={phase !== "idle"}
        >
          <div className="flex items-center justify-between gap-3 rounded-[9px] border border-line bg-sunken px-3 py-2.5">
            <span className="font-mono text-[18px] font-semibold tracking-wide text-ink">+{account.phone}</span>
            <CopyButton value={`+${account.phone}`}>Copy number</CopyButton>
          </div>
          {shown && (
            <p className="mt-2 flex items-start gap-2 text-[12px] leading-relaxed text-muted">
              <Icon.Info size={13} {...ICON} className="mt-0.5 shrink-0 text-faint" />
              <span>{shown.entry_hint}</span>
            </p>
          )}
        </StepCard>

        {/* --------------------------------------------------------- step 2 */}
        <StepCard
          number={2}
          title="When the buyer asks for the code, get it here"
          done={phase === "found"}
          active={phase !== "idle" && phase !== "found"}
        >
          <p className="text-[12px] leading-relaxed text-muted">
            The buyer signs in as the account and Telegram sends a login code{" "}
            <em>to the account being sold</em>. The app reads it from that account's own service
            chat and shows it once. It waits up to two minutes.
          </p>

          <div className="mt-2.5">
            {phase === "idle" || phase === "none" || phase === "failed" ? (
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="primary" onClick={() => fetchCode.mutate()} loading={fetchCode.isPending}>
                  <Icon.Otp size={12} {...ICON} />
                  {phase === "idle" ? "Get the login code" : "Try again"}
                </Button>
                {phase !== "idle" && (
                  <span className="text-[11.5px] text-muted">{codeNote}</span>
                )}
              </div>
            ) : phase === "waiting" ? (
              <div className="flex items-center gap-2.5 rounded-[9px] border border-accent-line bg-accent-soft px-3 py-2.5 text-[12px] text-accent">
                <Icon.Spinner size={14} {...ICON} className="animate-spin" />
                <span>
                  Listening for the code… <span className="tabular-nums">{waitedSeconds}s</span>
                </span>
                <span className="ml-auto text-[11px] opacity-70">the account is dialled through its own exit</span>
              </div>
            ) : (
              <div className="rounded-[9px] border border-good bg-good-soft px-3 py-3">
                <div className="flex items-center justify-between gap-3">
                  <span className="font-mono text-[30px] font-semibold tracking-[0.25em] text-good">{code}</span>
                  <CopyButton value={code ?? ""}>Copy code</CopyButton>
                </div>
                <p className="mt-1 text-[11.5px] text-good">{codeNote} Paste it to the buyer now — codes expire in minutes.</p>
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
            <Callout tone={shown.twofa_password_stored ? "info" : "warn"} compact className="mt-2.5">
              {shown.twofa_password_stored
                ? "This account has a cloud password stored. If the buyer asks for it, it is in the account's sidecar — the app never displays it."
                : "Two-step verification is set and no password is stored. If the buyer asks for it, this sale will stall."}
            </Callout>
          )}
        </StepCard>

        {/* --------------------------------------------------------- step 3 */}
        <StepCard number={3} title="Record what the buyer said" active={phase === "found"}>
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
                  ? `${Math.round(shown.verification_seconds / 60)} min at this buyer`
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

          <div className="mt-3 rounded-[9px] border border-line p-3">
            <Checkbox
              checked={signOut}
              onChange={setSignOut}
              label={
                <span className="flex items-center gap-2">
                  Sign this account out now
                  {shown?.requires_sign_out && (
                    <Pill value="this buyer needs it to pay" kind="plain" tone="warn" size="sm" />
                  )}
                </span>
              }
              description="Deletes the credential after archiving the pair — the one step that cannot be undone. It goes through the same door as an automated run."
            />
            {signOut && shown && !shown.can_sign_out_now && (
              <Callout tone="bad" compact className="mt-2.5">
                {shown.sign_out_blockers.join(" ")} You can still record the sale; the sign-out can be done later from the Sell screen.
              </Callout>
            )}
            {signOut && shown?.confirmation_phrase && (
              <div className="mt-2.5">
                <Field label={`Type “${shown.confirmation_phrase}” to allow the sign-out`}>
                  <input className={inputClass} value={typed} onChange={(event) => setTyped(event.target.value)} autoComplete="off" />
                </Field>
              </div>
            )}
          </div>
        </StepCard>
      </div>
    </Drawer>
  );
}

function StepCard({
  number,
  title,
  done,
  active,
  children,
}: {
  number: number;
  title: string;
  done?: boolean;
  active?: boolean;
  children: React.ReactNode;
}) {
  return (
    <section className={cx("rounded-[11px] border p-3.5", active ? "border-accent-line bg-surface" : "border-line bg-surface")}>
      <h3 className="mb-2.5 flex items-center gap-2.5 text-[13px] font-semibold text-ink">
        <span
          className={cx(
            "flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-[11px] font-bold",
            done ? "bg-good text-white" : active ? "bg-accent text-accent-ink" : "bg-sunken text-faint ring-1 ring-line-strong",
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

export type { ManualSalePreview };
