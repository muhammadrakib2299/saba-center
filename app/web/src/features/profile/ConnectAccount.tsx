/**
 * Connecting one of the operator's own Telegram accounts.
 *
 * One screen at a time, because a login that shows you every field at once is a login you
 * get wrong:
 *
 *   phone → code → (cloud password, only if the account has one) → first sync → connected
 *
 * The sync phase is not decoration. Signing in leaves an account that knows none of its own
 * chats and none of its buyers' prices, and the old flow ended there — the operator had to
 * find a Sync button to make the account useful. Now the three tasks that do that are queued
 * automatically and reported by id as they run.
 *
 * The code arrives in the operator's own Telegram app, is typed here, and is used once.
 * It is not stored, not logged and never written to the database — the backend holds it
 * for the moment it takes Telegram to accept it and then forgets it (**I7**). Same for the
 * cloud password.
 *
 * The last phase is not a dead end: it lists every bot, channel and group the account can
 * already reach, so a new buyer is added by picking it out of a list rather than by hunting
 * for a peer id.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "../../api/client";
import type { BuyerSummary, Dialog, SellerLogin } from "../../api/client";
import * as Icon from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  EmptyState,
  Field,
  Loading,
  Modal,
  Pill,
  SearchInput,
  SecretInput,
  cx,
  inputClass,
  problemOf,
  selectClass,
} from "../../components/ui";

type Phase = "phone" | "code" | "password" | "syncing" | "done";

const CODE_LENGTH = 5; // what Telegram sends

export function ConnectAccountModal({
  onClose,
  initialPhone,
}: {
  onClose: () => void;
  /** Prefilled when reconnecting a known number, so the operator does not retype a number
   *  the app is showing two inches away. */
  initialPhone?: string;
}) {
  const queryClient = useQueryClient();

  const [phase, setPhase] = useState<Phase>("phone");
  const [phone, setPhone] = useState(initialPhone ?? "");
  const [loginId, setLoginId] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [hint, setHint] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expiresAt, setExpiresAt] = useState<number | null>(null);
  const [connected, setConnected] = useState<SellerLogin | null>(null);

  // Signing in is not the end of the job. An account that is authorised but never synced
  // knows none of its chats and none of its buyers' prices — so the flow goes on to do that
  // itself rather than leaving a Sync button for the operator to discover.
  const finish = (result: SellerLogin) => {
    setConnected(result);
    setError(null);
    queryClient.invalidateQueries({ queryKey: ["sellers"] });
    setPhase("syncing");
  };

  const fail = (err: unknown) => {
    const problem = problemOf(err);
    setError(problem?.detail ?? (err as ApiError)?.message ?? "That did not work.");
  };

  const start = useMutation({
    mutationFn: () => api.sellerStart(phone),
    onSuccess: (result) => {
      setError(null);
      if (result.status === "already_authorized") {
        finish(result);
        return;
      }
      setLoginId(result.login_id);
      setPhone(result.phone ?? phone);
      setExpiresAt(result.expires_in_s ? Date.now() + result.expires_in_s * 1000 : null);
      setCode("");
      setPhase("code");
    },
    onError: fail,
  });

  const submitCode = useMutation({
    mutationFn: () => api.sellerCode(loginId!, code),
    onSuccess: (result) => {
      setError(null);
      if (result.status === "password_needed") {
        setHint(result.hint ?? null);
        setPassword("");
        setPhase("password");
        return;
      }
      finish(result);
    },
    onError: (err) => {
      setCode("");
      fail(err);
    },
  });

  const submitPassword = useMutation({
    mutationFn: () => api.sellerPassword(loginId!, password),
    onSuccess: (result) => {
      setError(null);
      finish(result);
    },
    onError: fail,
  });

  const cancel = () => {
    if (loginId && phase !== "done") api.sellerCancel(loginId).catch(() => undefined);
    onClose();
  };

  const titles: Record<Phase, { title: string; subtitle: string; icon: React.ReactNode }> = {
    phone: {
      title: "Connect a Telegram account",
      subtitle: "Sign in with the Telegram account you sell from.",
      icon: <Icon.Phone size={17} />,
    },
    code: {
      title: "Enter your code",
      subtitle: `Telegram sent a ${CODE_LENGTH}-digit code to ${phone}.`,
      icon: <Icon.Vault size={17} />,
    },
    password: {
      title: "Two-step verification",
      subtitle: "This account has a password. Enter it to finish signing in.",
      icon: <Icon.Secure size={17} />,
    },
    syncing: {
      title: "Setting up your account",
      subtitle: "Finding your buyers and getting their latest prices.",
      icon: <Icon.Refresh size={17} />,
    },
    done: {
      title: "Account connected",
      subtitle: "Choose which bots and channels this account should work with.",
      icon: <Icon.Check size={17} />,
    },
  };

  const current = titles[phase];

  return (
    <Modal
      title={current.title}
      subtitle={current.subtitle}
      icon={current.icon}
      onClose={cancel}
      width={phase === "done" ? "lg" : "md"}
      footer={
        phase === "phone" ? (
          <>
            <Button onClick={cancel}>Cancel</Button>
            <Button
              variant="primary"
              loading={start.isPending}
              disabled={phone.replace(/\D/g, "").length < 7}
              onClick={() => start.mutate()}
            >
              <Icon.Sell size={13} />
              Send code
            </Button>
          </>
        ) : phase === "code" ? (
          <>
            <Button onClick={() => setPhase("phone")} disabled={submitCode.isPending}>
              Change number
            </Button>
            <Button
              variant="primary"
              loading={submitCode.isPending}
              disabled={code.length < CODE_LENGTH}
              onClick={() => submitCode.mutate()}
            >
              <Icon.Check size={13} />
              Verify
            </Button>
          </>
        ) : phase === "password" ? (
          <>
            <Button onClick={cancel}>Cancel</Button>
            <Button
              variant="primary"
              loading={submitPassword.isPending}
              disabled={password.length < 1}
              onClick={() => submitPassword.mutate()}
            >
              <Icon.Secure size={13} />
              Sign in
            </Button>
          </>
        ) : phase === "syncing" ? (
          // No cancel: the tasks are already queued and the worker owns them. Closing here
          // would only hide honest progress, and the sync would finish anyway.
          <Button variant="primary" disabled loading>
            Setting up
          </Button>
        ) : (
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        )
      }
    >
      <Steps phase={phase} />

      {error && (
        <p className="mb-4 flex items-start gap-2 rounded-[6px] bg-bad-soft px-3 py-2 text-base text-bad">
          <Icon.Alert size={14} className="mt-px shrink-0" />
          <span>{error}</span>
        </p>
      )}

      {phase === "phone" && (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (phone.replace(/\D/g, "").length >= 7) start.mutate();
          }}
        >
          <Field
            label="Telegram number"
            hint="With the country code. Spaces and dashes are fine — they are stripped."
          >
            <input
              autoFocus
              type="tel"
              inputMode="tel"
              placeholder="+44 7700 900123"
              className={cx(inputClass, "h-[38px] font-mono text-lg tracking-wide")}
              value={phone}
              onChange={(event) => setPhone(event.target.value)}
            />
          </Field>

          {/* Each item is exactly two flex children — icon, then one span. Letting the
              sentence itself be several children would space its words apart by the gap. */}
          <ul className="space-y-1.5 rounded-[6px] bg-sunken px-3.5 py-3 text-sm leading-relaxed text-muted">
            <li className="flex gap-2">
              <Icon.Info size={13} className="mt-0.5 shrink-0 text-faint" />
              <span>
                Telegram sends the code to the{" "}
                <strong className="font-semibold text-ink">Telegram app</strong>, not by SMS. You
                may need another device where you are already signed in.
              </span>
            </li>
            <li className="flex gap-2">
              <Icon.Secure size={13} className="mt-0.5 shrink-0 text-faint" />
              <span>Your code and password are used to sign in once. Neither is saved.</span>
            </li>
            <li className="flex gap-2">
              <Icon.Prices size={13} className="mt-0.5 shrink-0 text-faint" />
              <span>This account is used to find your buyers and keep their prices up to date.</span>
            </li>
          </ul>
        </form>
      )}

      {phase === "code" && (
        <div className="space-y-4">
          <CodeInput
            value={code}
            onChange={setCode}
            onComplete={() => !submitCode.isPending && submitCode.mutate()}
            disabled={submitCode.isPending}
          />
          <Countdown
            expiresAt={expiresAt}
            onResend={() => start.mutate()}
            resending={start.isPending}
          />
        </div>
      )}

      {phase === "password" && (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (password) submitPassword.mutate();
          }}
        >
          {/* The app's own secret field — typed blind before, then a toggle of its own here;
              one control now, so the label, the hint and Caps Lock all reach it (§253). */}
          <Field label="Cloud password" hint={hint ? `Hint: ${hint}` : undefined}>
            <SecretInput autoFocus autoComplete="off" capsHint className="h-[38px]" value={password} onChange={setPassword} />
          </Field>
          <p className="flex gap-2 rounded-[6px] bg-sunken px-3.5 py-3 text-sm leading-relaxed text-muted">
            <Icon.Secure size={13} className="mt-0.5 shrink-0 text-faint" />
            Telegram verifies this without the password itself leaving your machine in a
            readable form. It is not written to the database.
          </p>
        </form>
      )}

      {phase === "syncing" && (
        <FirstSyncProgress
          phone={connected?.phone ?? phone}
          name={connected?.name || connected?.username || connected?.phone || phone}
          onFinished={() => setPhase("done")}
        />
      )}

      {phase === "done" && connected && <ConnectedSummary login={connected} phone={phone} />}
    </Modal>
  );
}

/* ================================================================== first sync */

/** The tasks a first sync is made of, in the order they are shown. The scan also links the
 *  buyers and price channels the account already has to what the app knows; the history step
 *  then reads the last 90 days of what those buyers said. */
const SYNC_STAGES = [
  { kind: "seller_sync", label: "Checking the account" },
  { kind: "seller_conversation_scan", label: "Reading bots and channels, linking known buyers" },
  { kind: "seller_history_sync", label: "Importing 90 days of buyer history" },
  { kind: "sync_prices_all", label: "Getting buyer prices" },
] as const;

type StageStatus = "waiting" | "running" | "done" | "failed";

const TERMINAL = new Set(["done", "dead", "failed"]);

/**
 * The first synchronisation, run for the operator instead of left as a button to find.
 *
 * Every line here is a real task in the worker's queue, polled by id. Nothing advances on a
 * timer: a stage that says "done" has a task row that says done, and a stage that fails says
 * so rather than completing quietly — which matters, because the whole point of the screen is
 * to be believed.
 */
function FirstSyncProgress({
  phone,
  name,
  onFinished,
}: {
  phone: string;
  name: string;
  onFinished: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [ids, setIds] = useState<number[] | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const kicked = useRef(false);
  const announced = useRef(false);

  useEffect(() => {
    if (kicked.current) return; // StrictMode double-invokes effects; two syncs is not a retry
    kicked.current = true;
    api
      .startFirstSync(phone)
      .then((result) => setIds(result.tasks.map((task) => task.id)))
      .catch((error) => {
        setStartError(problemOf(error)?.detail ?? "The sync could not be started.");
        setIds([]);
      });
  }, [phone]);

  const status = useQuery({
    queryKey: ["first-sync", phone, ids],
    queryFn: () => api.firstSyncStatus(phone, ids ?? []),
    enabled: !!ids && ids.length > 0,
    refetchInterval: (query) => {
      const tasks = query.state.data?.tasks;
      // An answer with no tasks at all means the ids are unknown to the server (pruned, or
      // another installation's): there is nothing to wait for. A failed poll slows down
      // rather than asking every second for as long as the modal is open.
      if (tasks && tasks.length === 0) return false;
      const settled = !!tasks && tasks.length > 0 && tasks.every((task) => TERMINAL.has(task.state));
      if (settled) return false;
      return query.state.status === "error" ? 5000 : 1000;
    },
  });

  const tasks = status.data?.tasks ?? [];
  const byKind = new Map(tasks.map((task) => [task.kind, task]));
  const settled =
    (!!ids && ids.length === 0) ||
    (status.data !== undefined && tasks.length === 0) ||
    (tasks.length > 0 && tasks.every((t) => TERMINAL.has(t.state)));
  const failures = tasks.filter((task) => task.state !== "done" && TERMINAL.has(task.state));

  useEffect(() => {
    if (!settled || announced.current) return;
    announced.current = true;

    // Everything the sync could have changed, refreshed at once. Prices and Buyers are the
    // two screens the operator is most likely to open next, and a page that still shows the
    // pre-sync world is worse than one that says it is loading.
    for (const key of [
      ["sellers"],
      ["buyers"],
      ["prices"],
      ["price-alerts"],
      ["sell-overview"],
      ["dashboard"],
      ["onboarding"],
      ["notifications"],
    ]) {
      queryClient.invalidateQueries({ queryKey: key });
    }

    if (startError) {
      // The account is connected — that happened before this screen — but nothing was
      // synced, and a green "prices are up to date" over a red callout was a lie.
      toast.error(
        "Connected, but the first sync did not start",
        `${name} is connected. ${startError} Start the sync from the account's card.`,
      );
    } else if (failures.length) {
      toast.error(
        "Connected, with one step incomplete",
        `${name} is connected. ${failures[0].error ?? "A sync step did not finish"} — you can retry it from the account's card.`,
      );
    } else {
      toast.success(
        "Account connected successfully",
        `${name} is connected. Its buyers are linked, 90 days of their history are on record, and prices are up to date.`,
      );
    }
    const timer = setTimeout(onFinished, 650); // let the last tick land before the screen changes
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settled]);

  const statusOf = (kind: string): StageStatus => {
    if (startError) return "failed";
    const task = byKind.get(kind);
    if (!task) return "waiting";
    if (task.state === "done") return "done";
    if (TERMINAL.has(task.state)) return "failed";
    return task.state === "leased" ? "running" : "waiting";
  };

  const complete = SYNC_STAGES.filter((stage) => statusOf(stage.kind) === "done").length;
  const percentage = Math.round((complete / SYNC_STAGES.length) * 100);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 rounded-[6px] bg-sunken px-4 py-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accent text-accent-ink">
          {settled && !failures.length ? <Icon.Check size={18} /> : <Icon.Refresh size={17} className="animate-spin" />}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-base font-semibold text-ink">{name}</p>
          <p className="text-sm text-muted">
            {settled ? "Setup complete." : "Signed in. Setting the account up now."}
          </p>
        </div>
      </div>

      {/* One bar, moving in thirds, so "how much longer" has an answer at a glance. */}
      <div className="h-[5px] w-full overflow-hidden rounded-full bg-sunken" role="progressbar" aria-valuenow={percentage} aria-valuemin={0} aria-valuemax={100}>
        <div
          className="h-full rounded-full bg-accent transition-[width] duration-500 ease-out motion-reduce:transition-none"
          style={{ width: `${Math.max(percentage, 4)}%` }}
        />
      </div>

      <ul className="space-y-px overflow-hidden rounded-[6px] border border-line">
        {SYNC_STAGES.map((stage) => {
          const state = statusOf(stage.kind);
          return (
            <li key={stage.kind} className="flex items-center gap-2.5 border-b border-line bg-surface px-3.5 py-2.5 last:border-0">
              <StageMark state={state} />
              <span className={cx("flex-1 text-base", state === "waiting" ? "text-faint" : "text-ink")}>
                {stage.label}
              </span>
              <span className={cx("text-sm", state === "failed" ? "text-bad" : "text-faint")}>
                {state === "done" ? "Done" : state === "running" ? "Working…" : state === "failed" ? "Failed" : "Waiting"}
              </span>
            </li>
          );
        })}
      </ul>

      {startError && (
        <Callout tone="bad" icon={<Icon.Alert size={14} />}>
          {startError} The account is connected — you can start the sync from its card.
        </Callout>
      )}
    </div>
  );
}

function StageMark({ state }: { state: StageStatus }) {
  if (state === "done") {
    return (
      <span className="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-good text-good-ink">
        <Icon.Check size={11} />
      </span>
    );
  }
  if (state === "failed") {
    return (
      <span className="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-bad text-bad-ink">
        <Icon.Alert size={11} />
      </span>
    );
  }
  if (state === "running") {
    return <Icon.Spinner size={16} className="shrink-0 animate-spin text-accent" />;
  }
  return <span className="h-[18px] w-[18px] shrink-0 rounded-full border border-dashed border-line-strong" />;
}

/* ======================================================================= steps */

function Steps({ phase }: { phase: Phase }) {
  const order: Phase[] = ["phone", "code", "syncing", "done"];
  const labels: Record<string, string> = {
    phone: "Number",
    code: "Code",
    syncing: "Sync",
    done: "Done",
  };
  // The password phase is not a step of its own: most accounts skip it, and a step list
  // that changes length halfway through is worse than one that stays put.
  const index = phase === "password" ? 1 : order.indexOf(phase);

  return (
    <ol className="mb-5 flex items-center gap-2">
      {order.map((step, position) => {
        const done = position < index;
        const active = position === index;
        return (
          <li key={step} className="flex flex-1 items-center gap-2">
            <span
              className={cx(
                "flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-xs font-bold",
                done
                  ? "bg-good text-good-ink"
                  : active
                    ? "bg-accent text-accent-ink"
                    : "bg-sunken text-faint",
              )}
            >
              {done ? <Icon.Check size={12} /> : position + 1}
            </span>
            <span
              className={cx(
                "text-sm font-medium",
                active ? "text-ink" : done ? "text-muted" : "text-faint",
              )}
            >
              {labels[step]}
            </span>
            {position < order.length - 1 && (
              <span className={cx("h-px flex-1", done ? "bg-good" : "bg-line")} />
            )}
          </li>
        );
      })}
    </ol>
  );
}

/* ================================================================== code input */

/** One box per digit. Paste fills every box, backspace walks back, and only digits get in
 *  — a code field that lets you type a letter is a code field that wastes an attempt. */
function CodeInput({
  value,
  onChange,
  onComplete,
  disabled,
}: {
  value: string;
  onChange: (next: string) => void;
  onComplete: () => void;
  disabled?: boolean;
}) {
  const refs = useRef<(HTMLInputElement | null)[]>([]);

  useEffect(() => {
    refs.current[Math.min(value.length, CODE_LENGTH - 1)]?.focus();
  }, [value.length]);

  const set = (next: string) => {
    const digits = next.replace(/\D/g, "").slice(0, CODE_LENGTH);
    onChange(digits);
    if (digits.length === CODE_LENGTH) onComplete();
  };

  return (
    <div role="group" aria-label="Login code" className="flex justify-center gap-2.5" onPaste={(event) => {
      event.preventDefault();
      set(event.clipboardData.getData("text"));
    }}>
      {Array.from({ length: CODE_LENGTH }).map((_, index) => (
        <input
          key={index}
          ref={(element) => {
            refs.current[index] = element;
          }}
          aria-label={`Digit ${index + 1} of ${CODE_LENGTH}`}
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={1}
          disabled={disabled}
          value={value[index] ?? ""}
          onChange={(event) => {
            const digit = event.target.value.replace(/\D/g, "").slice(-1);
            if (!digit) return;
            set(value.slice(0, index) + digit + value.slice(index + 1));
          }}
          onKeyDown={(event) => {
            if (event.key === "Backspace") {
              event.preventDefault();
              set(value.slice(0, Math.max(0, value.length - 1)));
            }
          }}
          className={cx(
            "h-[52px] w-[46px] rounded-[6px] border text-center font-mono text-2xl font-semibold text-ink outline-none transition-colors",
            "bg-surface disabled:opacity-60",
            value[index] ? "border-accent" : "border-line-strong",
            // A filled box already has the accent border, so focus needs a mark of its own.
            "focus:border-accent focus:shadow-[0_0_0_3px_var(--c-accent-soft)]",
          )}
        />
      ))}
    </div>
  );
}

function Countdown({
  expiresAt,
  onResend,
  resending,
}: {
  expiresAt: number | null;
  onResend: () => void;
  resending: boolean;
}) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  const left = expiresAt ? Math.max(0, Math.round((expiresAt - now) / 1000)) : null;
  const expired = left !== null && left === 0;

  return (
    <p className="flex items-center justify-center gap-2 text-sm text-muted">
      {expired ? (
        <>
          <Icon.Alert size={13} className="text-warn" />
          That code has expired.
        </>
      ) : (
        <>
          <Icon.Clock size={13} className="text-faint" />
          {left === null
            ? "Waiting for the code"
            : `Expires in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`}
        </>
      )}
      <button
        type="button"
        onClick={onResend}
        disabled={resending}
        className="font-medium text-accent hover:underline disabled:opacity-50"
      >
        {resending ? "Sending…" : "Send a new one"}
      </button>
    </p>
  );
}

/* ============================================================ connected summary */

function ConnectedSummary({ login, phone }: { login: SellerLogin; phone: string }) {
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 rounded-[6px] bg-good-soft px-4 py-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-good text-good-ink">
          <Icon.Check size={18} />
        </span>
        <div className="min-w-0">
          <p className="truncate text-base font-semibold text-good">
            {login.name || login.phone || phone}
            {login.username && <span className="ml-1.5 font-normal">@{login.username}</span>}
          </p>
          <p className="text-sm text-good">
            Signed in. Prices will be read through this account from now on.
          </p>
        </div>
      </div>

      <DialogPicker phone={login.phone ?? phone} initial={login.dialogs} />
    </div>
  );
}

/* ================================================================ dialog picker */

/* --------------------------------------------------------- recognising buyers */

type Recognition = { buyerKey: string; buyerName: string; strength: "exact" | "likely" };

const handleRoot = (handle: string | null | undefined): string =>
  (handle ?? "").replace(/^@/, "").toLowerCase().trim();

/**
 * Does this reachable chat look like one of our own buyers, so we can pre-select it?
 *
 * A bot is matched *exactly* — same pinned peer id, or same @handle — because there is no
 * guessing involved and the match is safe to act on. A channel or group is only ever
 * "likely": we accept it when the buyer's whole display name sits inside the chat title, or
 * the buyer's handle survives inside the chat's @username/title once punctuation is stripped.
 * We keep that deliberately strict — a wrong channel would feed the wrong prices in — and we
 * still leave the final click to the operator, with the guessed buyer shown pre-filled.
 */
function recognizeBuyer(dialog: Dialog, buyers: BuyerSummary[]): Recognition | null {
  const uname = handleRoot(dialog.username);
  if (dialog.kind === "bot") {
    for (const buyer of buyers) {
      const root = handleRoot(buyer.bot_handle);
      if ((buyer.peer_id && buyer.peer_id === dialog.peer_id) || (root && uname && root === uname))
        return { buyerKey: buyer.key, buyerName: buyer.display_name, strength: "exact" };
    }
    return null;
  }
  const title = dialog.title.toLowerCase();
  const titleAlnum = title.replace(/[^a-z0-9]/g, "");
  for (const buyer of buyers) {
    const name = buyer.display_name.toLowerCase().trim();
    const root = handleRoot(buyer.bot_handle);
    const nameHit = name.length >= 4 && title.includes(name);
    const handleHit = root.length >= 4 && (uname.includes(root) || titleAlnum.includes(root));
    if (nameHit || handleHit)
      return { buyerKey: buyer.key, buyerName: buyer.display_name, strength: "likely" };
  }
  return null;
}

/**
 * Everything the account can already reach. A bot becomes a buyer; a channel becomes a
 * price feed for one. Both start switched off — nothing added here can sell anything until
 * someone reviews a transcript and turns it on.
 */
export function DialogPicker({
  phone,
  initial,
  source = "live",
  bounded = true,
  onReconnect,
}: {
  phone: string;
  initial?: Dialog[];
  /**
   * Where the list comes from before anyone asks for anything.
   *
   * `"live"` dials the account and enumerates up to 500 conversations — the most
   * flood-wait-prone call in the app. That is the right thing during a connect, where there
   * is no scan yet, and it is the wrong thing on a tab: clicking *Bots & channels* was
   * spending that call to redraw a list the hourly scan had already written down, and the
   * Conversations tab beside it was already drawing from the record.
   *
   * `"stored"` reads the scan. A *Read from Telegram* button is still there for the operator
   * who has just joined a channel and does not want to wait an hour for it.
   */
  source?: "live" | "stored";
  /** Cap the list at 360px and scroll it internally — right in a modal, wrong in a panel
   *  on a page that scrolls perfectly well by itself. */
  bounded?: boolean;
  /** Called from the dead-session error state, so the operator can fix it in place. */
  onReconnect?: (phone: string) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<"all" | "bot" | "channel" | "group">("all");
  const [buyerFor, setBuyerFor] = useState<Record<number, string>>({});
  const [live, setLive] = useState(source === "live");

  const dialogs = useQuery({
    queryKey: live ? ["seller-dialogs", phone] : ["seller-reachable", phone],
    queryFn: () => (live ? api.sellerDialogs(phone) : api.sellerReachable(phone)),
    initialData: live ? initial : undefined,
    staleTime: 60_000,
  });
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers(false) });

  // Which reachable chats look like our own buyers. Computed once from both reads and reused
  // for the pre-fill, the ordering and the row badges below.
  const recognitionOf = useMemo(() => {
    const map = new Map<number, Recognition>();
    const known = buyers.data ?? [];
    for (const dialog of dialogs.data ?? []) {
      const match = recognizeBuyer(dialog, known);
      if (match) map.set(dialog.peer_id, match);
    }
    return map;
  }, [dialogs.data, buyers.data]);

  const attach = useMutation({
    mutationFn: ({ dialog, buyerKey }: { dialog: Dialog; buyerKey?: string }) =>
      api.sellerAttach(phone, {
        peer_id: dialog.peer_id,
        kind: dialog.kind,
        title: dialog.title,
        username: dialog.username,
        buyer_key: buyerKey ?? null,
      }),
    onSuccess: (result, variables) => {
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      const messages: Record<string, string> = {
        buyer_added: `${variables.dialog.title} is now a buyer — inactive, with live runs off.`,
        already_a_buyer: `${variables.dialog.title} was already a buyer.`,
        channel_attached: `${variables.dialog.title} will be read for prices.`,
        already_attached: `${variables.dialog.title} was already attached.`,
      };
      toast.success("Added", messages[result.status] ?? result.status);
    },
    onError: (error) =>
      toast.error("Could not add that", problemOf(error)?.detail ?? (error as Error).message),
  });

  const filtered = useMemo(() => {
    const rows = dialogs.data ?? [];
    const needle = query.trim().toLowerCase();
    const rank = (row: Dialog) => {
      const match = recognitionOf.get(row.peer_id);
      if (!match) return 2;
      return match.strength === "exact" ? 0 : 1;
    };
    return rows
      .filter(
        (row) =>
          (kind === "all" || row.kind === kind) &&
          (!needle ||
            row.title.toLowerCase().includes(needle) ||
            (row.username ?? "").toLowerCase().includes(needle)),
      )
      .sort((a, b) => rank(a) - rank(b));
  }, [dialogs.data, query, kind, recognitionOf]);

  const counts = useMemo(() => {
    const rows = dialogs.data ?? [];
    return {
      all: rows.length,
      bot: rows.filter((row) => row.kind === "bot").length,
      channel: rows.filter((row) => row.kind === "channel").length,
      group: rows.filter((row) => row.kind === "group").length,
    };
  }, [dialogs.data]);

  const knownPeers = useMemo(
    () => new Set((buyers.data ?? []).map((buyer) => buyer.peer_id).filter(Boolean) as number[]),
    [buyers.data],
  );

  // Price channels already attached to a buyer, by channel id: a followed channel the scan
  // linked on its own shows as the feed it is, rather than being offered for attaching again.
  const feedFor = useMemo(() => {
    const map = new Map<number, string>();
    for (const buyer of buyers.data ?? [])
      for (const channel of buyer.channels ?? [])
        if (channel.peer_id) map.set(channel.peer_id, buyer.display_name);
    return map;
  }, [buyers.data]);

  // The recognised chats we have not already added — what the banner offers to add in one go.
  const recognized = useMemo(
    () =>
      (dialogs.data ?? [])
        .map((dialog) => ({ dialog, match: recognitionOf.get(dialog.peer_id) }))
        .filter((row): row is { dialog: Dialog; match: Recognition } => {
          return (
            Boolean(row.match) &&
            !knownPeers.has(row.dialog.peer_id) &&
            !feedFor.has(row.dialog.peer_id)
          );
        }),
    [dialogs.data, recognitionOf, knownPeers, feedFor],
  );

  // Pre-select the guessed buyer for each recognised channel, once, without ever overwriting a
  // choice the operator has since made.
  const prefilled = useRef(false);
  useEffect(() => {
    if (prefilled.current || !dialogs.data || !buyers.data) return;
    prefilled.current = true;
    const seed: Record<number, string> = {};
    for (const { dialog, match } of recognized)
      if (dialog.kind !== "bot") seed[dialog.peer_id] = match.buyerKey;
    if (Object.keys(seed).length) setBuyerFor((current) => ({ ...seed, ...current }));
  }, [dialogs.data, buyers.data, recognized]);

  const [addingAll, setAddingAll] = useState(false);
  const addAllRecognized = async () => {
    setAddingAll(true);
    let added = 0;
    try {
      for (const { dialog, match } of recognized) {
        const needsBuyer = dialog.kind !== "bot";
        const buyerKey = needsBuyer ? (buyerFor[dialog.peer_id] ?? match.buyerKey) : null;
        if (needsBuyer && !buyerKey) continue; // operator cleared the guess - leave it for them
        await api.sellerAttach(phone, {
          peer_id: dialog.peer_id,
          kind: dialog.kind,
          title: dialog.title,
          username: dialog.username,
          buyer_key: buyerKey,
        });
        added += 1;
      }
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      if (added)
        toast.success(
          "Added",
          `${added} recognised ${added === 1 ? "chat" : "chats"} added - all inactive, with live runs off.`,
        );
    } catch (error) {
      toast.error("Could not add them all", problemOf(error)?.detail ?? (error as Error).message);
    } finally {
      setAddingAll(false);
    }
  };

  if (dialogs.isLoading) return <Loading label="Reading this account's chats" />;
  // A dead session answers 409, not an empty list. Drawing "Nothing matches" for that read as
  // "this account has no bots" — the error state says what actually happened, and offers a
  // reconnect, which is the only thing that fixes it.
  if (dialogs.isError) {
    const problem = problemOf(dialogs.error);
    const gone = problem?.code === "resource.conflict";
    return (
      <div className="space-y-3">
        <Callout tone={gone ? "warn" : "bad"} icon={<Icon.Alert size={14} />}>
          {gone
            ? (problem?.detail ??
              "This account is no longer authorised. Reconnect it to read its chats again.")
            : (problem?.detail ?? "This account's chats could not be read.")}
        </Callout>
        <div className="flex gap-2">
          <Button onClick={() => dialogs.refetch()} loading={dialogs.isFetching}>
            <Icon.Refresh size={13} />
            Try again
          </Button>
          {gone && onReconnect && (
            <Button variant="primary" onClick={() => onReconnect(phone)}>
              <Icon.Refresh size={13} />
              Reconnect this account
            </Button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput value={query} onChange={setQuery} placeholder="Find a bot or channel" className="w-56" />
        <div className="inline-flex rounded-[6px] border border-line-strong bg-sunken p-[2px]">
          {(["all", "bot", "channel", "group"] as const).map((option) => (
            <button
              key={option}
              type="button"
              onClick={() => setKind(option)}
              className={cx(
                "inline-flex h-[24px] items-center gap-1 rounded-[4px] px-2.5 text-sm font-medium capitalize transition-colors",
                kind === option ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink",
              )}
            >
              {option}
              <span className="font-mono tabular-nums text-faint">{counts[option]}</span>
            </button>
          ))}
        </div>
        <Button
          variant="ghost"
          className="ml-auto"
          onClick={() => (live ? dialogs.refetch() : setLive(true))}
          loading={dialogs.isFetching}
          title={
            live
              ? "Ask Telegram for this account's chat list again"
              : "Ask Telegram directly. Use it when you have just joined a channel — the record catches up on its own within the hour."
          }
        >
          <Icon.Refresh size={13} />
          {live ? "Refresh" : "Read from Telegram"}
        </Button>
      </div>

      {!live && (
        <p className="flex items-center gap-1.5 text-xs text-faint">
          <Icon.History size={11} />
          From this account's chat list on record, re-read every hour. Nothing was dialled to
          draw this.
        </p>
      )}

      {recognized.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-[6px] border border-accent/30 bg-accent-soft px-3 py-2">
          <Icon.Check size={15} className="shrink-0 text-accent" />
          <p className="text-sm text-ink">
            Recognised <strong className="font-semibold">{recognized.length}</strong> from your
            buyers
            {(() => {
              const bots = recognized.filter((row) => row.dialog.kind === "bot").length;
              const feeds = recognized.length - bots;
              const bits = [
                bots ? `${bots} bot${bots === 1 ? "" : "s"}` : null,
                feeds ? `${feeds} price feed${feeds === 1 ? "" : "s"}` : null,
              ].filter(Boolean);
              return bits.length ? ` \u2014 ${bits.join(" and ")}, pre-selected below.` : ".";
            })()}
          </p>
          <Button
            variant="primary"
            className="ml-auto"
            loading={addingAll}
            onClick={addAllRecognized}
          >
            <Icon.Plus size={13} />
            Add all recognised
          </Button>
        </div>
      )}

      <div className={cx("rounded-[6px] border border-line", bounded && "max-h-[360px] overflow-auto")}>
        {filtered.length === 0 ? (
          <EmptyState
            title={counts.all === 0 && !live ? "This account's chats have not been read yet" : "Nothing matches"}
            hint={
              counts.all === 0 && !live
                ? "The list is read every hour on its own. Read from Telegram now if you would rather not wait."
                : "Only bots, channels and groups are listed — private chats are skipped."
            }
            icon={<Icon.Search size={18} />}
            compact
            action={
              counts.all === 0 && !live ? (
                <Button variant="primary" onClick={() => setLive(true)}>
                  <Icon.Refresh size={13} />
                  Read from Telegram
                </Button>
              ) : undefined
            }
          />
        ) : (
          <ul>
            {filtered.map((dialog) => {
              const feed = feedFor.get(dialog.peer_id);
              const already = knownPeers.has(dialog.peer_id) || !!feed;
              const needsBuyer = dialog.kind !== "bot";
              const chosen = buyerFor[dialog.peer_id] ?? "";
              return (
                <li
                  key={dialog.peer_id}
                  className="row-hover flex items-center gap-2.5 border-b border-line px-3 py-2 last:border-0"
                >
                  <span className="shrink-0 text-faint">
                    {dialog.kind === "bot" ? (
                      <Icon.Buyers size={15} />
                    ) : dialog.kind === "channel" ? (
                      <Icon.Megaphone size={15} />
                    ) : (
                      <Icon.Users size={15} />
                    )}
                  </span>

                  <div className="min-w-0 flex-1">
                    <p className="truncate text-base font-medium text-ink">
                      {dialog.title}
                      {dialog.verified && (
                        <Icon.Check size={11} className="ml-1 inline text-accent" />
                      )}
                    </p>
                    <p className="truncate text-xs text-faint">
                      {dialog.username ? `@${dialog.username}` : `id ${dialog.peer_id}`}
                      {dialog.participants ? ` · ${dialog.participants.toLocaleString()} members` : ""}
                    </p>
                  </div>

                  {feed ? (
                    <Pill value={`prices for ${feed}`} kind="plain" tone="info" />
                  ) : already ? (
                    <Pill value="known" kind="plain" tone="info" />
                  ) : null}
                  {!already &&
                    (() => {
                      const match = recognitionOf.get(dialog.peer_id);
                      if (!match) return null;
                      return match.strength === "exact" ? (
                        <Pill value="recognised" kind="plain" tone="good" />
                      ) : (
                        <Pill value="suggested" kind="plain" tone="warn" />
                      );
                    })()}

                  {/* The select is boxed rather than given a width class: `selectClass`
                      already carries `w-full`, and a second width utility on the same
                      element is a coin toss over which one the stylesheet emits last. */}
                  {needsBuyer && !already && (
                    <div className="w-[160px] shrink-0">
                      <select
                        aria-label={`The buyer behind ${dialog.title || "this chat"}`}
                        value={chosen}
                        onChange={(event) =>
                          setBuyerFor((current) => ({
                            ...current,
                            [dialog.peer_id]: event.target.value,
                          }))
                        }
                        className={selectClass}
                      >
                        <option value="">Prices for…</option>
                        {(buyers.data ?? []).map((buyer) => (
                          <option key={buyer.key} value={buyer.key}>
                            {buyer.display_name}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}

                  {/* `already` covers a peer that is a buyer as well as one that is a feed.
                      Only `feed` used to suppress this, so the four buyers this account
                      talks to every day each carried a **known** pill and a live *Add
                      buyer* beside it — the most prominent control on the tab, on four rows
                      where pressing it can only answer *already a buyer*. */}
                  {!already && (
                    <Button
                      variant={needsBuyer ? "secondary" : "primary"}
                      className="shrink-0"
                      disabled={needsBuyer && !chosen}
                      loading={
                        attach.isPending && attach.variables?.dialog.peer_id === dialog.peer_id
                      }
                      onClick={() =>
                        attach.mutate({ dialog, buyerKey: needsBuyer ? chosen : undefined })
                      }
                    >
                      <Icon.Plus size={13} />
                      {dialog.kind === "bot" ? "Add buyer" : "Attach"}
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <p className="flex gap-2 text-sm leading-relaxed text-muted">
        <Icon.Info size={13} className="mt-px shrink-0 text-faint" />
        The buyer bots and price channels the app already knows are linked on their own every
        time this account is scanned — only a new one needs adding here. A buyer added here
        starts inactive, with live runs off and no phrases learned, so every reply classifies
        as unknown. Teach it on the Buyers screen, watch one dry run, then turn it on.
      </p>
    </div>
  );
}
