/**
 * The gate: everything in front of the shell.
 *
 * Five faces, decided by one fact each from `/auth/session`: **set up** (no vault yet),
 * **sign in** (people exist), **vault** (a password proven, the vault still shut), **code**
 * (a second factor owed), and **unlock** (a vault nobody has claimed, where the vault key
 * is still the whole sign-in). The shell is this component's children and is not built until
 * the session says the browser may act — nor while the **screen lock** is drawn over a
 * session that is otherwise perfectly signed in (`ScreenLock.tsx`, **D80**).
 *
 * The screens call it the **vault key**; the wire, the database and the Python still call it
 * the passphrase (`/auth/vault {passphrase}`, `login_events.bad_passphrase`). One rename of
 * a field name across forty tests and a CLI buys nothing a person can see.
 *
 * **One secret per screen** (§216). The old form asked for a username, a password *and* the
 * vault key at once, and a refusal never said which of the three was wrong. Now the
 * password says who you are; if that lands and the vault is shut, a screen of its own asks
 * for the vault key, which is the machine's key rather than anybody's credential. The split
 * is a real server step — `/auth/login` answers a shut vault with `vault_required` and a
 * pending id rather than a refusal — so a good sign-in is never written down as a failure.
 *
 * The frame is two columns, not a card adrift in a window: the rail's own dark paper on the
 * left carrying the mark, what the screen is for and where you are in it, and the form on the
 * page's paper to the right. Below `md` the left column goes and its head becomes a strip,
 * because at 400px a form is the only thing that fits.
 */

import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Session } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  BrandMark,
  Button,
  Checkbox,
  Field,
  SecretInput,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";
import { EMPTY_OWNER, OwnerFields, ownerReady, type OwnerForm } from "./Claim";
import { ScreenLockScreen } from "./ScreenLock";

/* ============================================================== the face picker */

export function Gate({ children }: { children: ReactNode }) {
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 30_000 });

  // What the person typed at step one, and whether this browser was asked for the vault key.
  // Neither is on the wire — `user` is null until a session exists — and both are what make
  // the later screens able to say "rakib06, password accepted" and draw three steps rather
  // than two. Cleared whenever the flow starts again from the form.
  const [identity, setIdentity] = useState("");
  const [viaVault, setViaVault] = useState(false);
  const state = session.data;
  useEffect(() => {
    if (state?.vault_required) setViaVault(true);
    else if (state?.login_required) setViaVault(false);
  }, [state?.vault_required, state?.login_required]);

  // Nobody is signed in, so nothing on screen belongs to the page in the address bar. A
  // sign-out from `/inventory?availability=sellable` left that address standing over a
  // sign-in form: it contradicts what is drawn, it says what the last person was doing, and
  // the next sign-in would land on somebody else's filter.
  const navigate = useNavigate();
  const location = useLocation();
  const signedOut = state !== undefined && !state.authenticated;
  useEffect(() => {
    if (signedOut && location.pathname !== "/") navigate("/", { replace: true });
  }, [signedOut, location.pathname, navigate]);

  if (session.isLoading) {
    return (
      <div className="flex h-full items-center justify-center gap-2 bg-app text-[12.5px] text-muted">
        <Icon.Spinner size={14} {...ICON} className="animate-spin" />
        Starting
      </div>
    );
  }
  // An *error* is not the same as "not authenticated". Falling through to the Shell here
  // rendered the whole application with every panel failing, which reads as the app being
  // broken rather than the backend being down.
  if (session.isError || !state) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 bg-app px-6 text-center">
        <Icon.Alert size={20} {...ICON} className="text-bad" />
        <p className="text-[13px] font-medium text-ink">The app is not answering</p>
        <p className="max-w-xs text-[12px] leading-relaxed text-muted">
          {problemOf(session.error)?.detail ??
            "The server did not respond. It may still be starting, or it may have stopped."}
        </p>
        <Button variant="primary" className="mt-1" onClick={() => void session.refetch()}>
          Try again
        </Button>
      </div>
    );
  }

  if (!state.authenticated) {
    if (!state.initialised) return <SetupScreen session={state} />;
    if (state.vault_required) return <VaultScreen session={state} identity={identity} />;
    if (state.twofa_required)
      return <CodeScreen session={state} pendingId={state.twofa_pending_id} viaVault={viaVault} />;
    if (state.users_exist) return <SignInScreen session={state} onIdentity={setIdentity} />;
    return <UnlockScreen session={state} />;
  }
  // Signed in, and the curtain is drawn (D80). The shell is not built behind it: nothing of
  // the session's data stays in the DOM, and its polls and live stream never start.
  if (state.screen_locked) return <ScreenLockScreen />;
  return <>{children}</>;
}

/* ==================================================================== the frame */

type Step = {
  key: string;
  label: string;
  hint: string;
};

/** The two-column door. `steps` is drawn only when there is more than one of them. */
function GateFrame({
  session,
  title,
  lead,
  icon,
  steps,
  current,
  aside,
  children,
}: {
  session: Session;
  title: string;
  /** One or two sentences under the title. The screen's whole explanation. */
  lead: ReactNode;
  icon: ReactNode;
  steps?: Step[];
  /** The `key` of the step being asked for now. Everything before it reads as done. */
  current?: string;
  /** What the dark column says this door is for. */
  aside: ReactNode;
  children: ReactNode;
}) {
  const showSteps = (steps?.length ?? 0) > 1;
  return (
    <div className="h-full overflow-y-auto bg-app">
      <div className="flex min-h-full items-center justify-center p-4 sm:p-6">
        {/* A floor under the card, not a fixed height. The code step is one field and a
            button: at the full width and its own natural height it drew a letterbox, and the
            widest screen here — the owner's six fields — is taller than the floor anyway, so
            one number keeps every face the same shape. */}
        <div className="panel dialog-in w-full max-w-[840px] overflow-hidden p-0">
          <div className="md:grid md:min-h-[482px] md:grid-cols-[288px_1fr]">
            {/* The binding. Same paper as the rail, in both themes, so the door is
                recognisably the front of this app rather than a generic form. The hairline
                earns its place at night, where the rail and the page are two dark greens a
                few points apart. */}
            <aside className="flex flex-col gap-5 border-b border-rail-line bg-rail p-6 md:border-b-0 md:border-r md:p-7">
              <div className="flex items-center gap-3">
                <BrandMark size={36} />
                <div className="min-w-0">
                  <p className="truncate text-[14px] font-semibold leading-tight text-rail-ink">
                    TG Sell Automations
                  </p>
                  <p className="truncate font-mono text-[9.5px] uppercase leading-tight tracking-[0.06em] text-rail-muted">
                    Inventory · prices · sales
                  </p>
                </div>
              </div>

              <p className="hidden text-[12px] leading-relaxed text-rail-muted md:block">{aside}</p>

              {showSteps && (
                <div className="hidden md:block">
                  <StepRail steps={steps!} current={current} />
                </div>
              )}

              {/* One line, and only facts: where this is listening and what is looking at
                  it. The old two-line version spent its first sentence on a promise the
                  address itself already makes. */}
              <div className="mt-auto hidden items-center gap-2 border-t border-rail-line pt-4 md:flex">
                <Icon.Secure size={13} {...ICON} className="shrink-0 text-rail-muted" />
                {/* No `truncate`: a longer device name should wrap rather than vanish. */}
                <p className="text-[11px] leading-snug text-rail-muted">
                  {[`${session.client_ip || "127.0.0.1"} only`, session.device]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              </div>
            </aside>

            <section className="flex flex-col justify-center p-6 sm:p-8">
              {showSteps && (
                <div className="mb-5 md:hidden">
                  <StepDots steps={steps!} current={current} />
                </div>
              )}
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[7px] bg-accent-soft text-accent">
                  {icon}
                </span>
                <h1 className="text-[15px] font-semibold leading-tight text-ink">{title}</h1>
              </div>
              <div className="mt-3 text-[12.5px] leading-relaxed text-muted">{lead}</div>
              {children}
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}

/** How far along, as a list. The dark column's version. */
function StepRail({ steps, current }: { steps: Step[]; current?: string }) {
  const at = Math.max(0, steps.findIndex((step) => step.key === current));
  return (
    <ol className="space-y-0">
      {steps.map((step, index) => {
        const done = index < at;
        const now = index === at;
        return (
          <li key={step.key} className="flex gap-2.5">
            <div className="flex flex-col items-center">
              <span
                className={cx(
                  "flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full font-mono text-[10px] font-semibold",
                  done
                    ? "bg-rail-accent text-rail"
                    : now
                      ? "bg-rail-accent text-rail"
                      : "border border-rail-line text-rail-muted",
                )}
              >
                {done ? <Icon.Check size={12} {...ICON} strokeWidth={2.5} /> : index + 1}
              </span>
              {index < steps.length - 1 && (
                <span
                  className={cx("my-1 w-px flex-1", done ? "bg-rail-accent" : "bg-rail-line")}
                />
              )}
            </div>
            <div className={cx("min-w-0", index < steps.length - 1 && "pb-3")}>
              <p
                className={cx(
                  "text-[12px] font-medium leading-[22px]",
                  now ? "text-rail-ink" : done ? "text-rail-muted" : "text-rail-muted",
                )}
              >
                {step.label}
              </p>
              {now && <p className="text-[11px] leading-snug text-rail-muted">{step.hint}</p>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** The same fact in one line, for a window too narrow for the dark column. */
function StepDots({ steps, current }: { steps: Step[]; current?: string }) {
  const at = Math.max(0, steps.findIndex((step) => step.key === current));
  return (
    <div className="flex items-center gap-2">
      {steps.map((step, index) => (
        <div key={step.key} className="flex flex-1 items-center gap-2">
          <span
            className={cx(
              "h-[3px] flex-1 rounded-full",
              index <= at ? "bg-accent" : "bg-line",
            )}
          />
        </div>
      ))}
      <span className="shrink-0 font-mono text-[10px] uppercase tracking-[0.08em] text-muted">
        {at + 1}/{steps.length} · {steps[at]?.label}
      </span>
    </div>
  );
}

function GateError({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p
      role="alert"
      className="flex items-start gap-2 rounded-[6px] bg-bad-soft px-2.5 py-2 text-[11.5px] text-bad"
    >
      <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
      {error}
    </p>
  );
}

/** A fact already settled, restated so the next screen does not feel like a fresh start. */
function Settled({ children }: { children: ReactNode }) {
  return (
    <p className="mt-4 flex items-center gap-2 rounded-[7px] bg-good-soft px-2.5 py-2 text-[11.5px] text-good">
      <Icon.Ok size={13} {...ICON} className="shrink-0" />
      {children}
    </p>
  );
}

const FIELD = "h-[38px] text-[14px]";

/* =================================================================== signing in */

const SIGN_IN_STEP: Step = { key: "who", label: "Your account", hint: "Username and password" };
const VAULT_STEP: Step = { key: "vault", label: "The vault", hint: "The vault key" };
const CODE_STEP: Step = { key: "code", label: "Your code", hint: "From your authenticator" };

/** Step one: who you are. Never the vault key — that is its own screen. */
function SignInScreen({
  session,
  onIdentity,
}: {
  session: Session;
  onIdentity: (value: string) => void;
}) {
  const queryClient = useQueryClient();
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const locked = !session.unlocked;

  const submit = useMutation({
    mutationFn: () => api.login(identifier.trim(), password),
    onSuccess: (result: Session) => {
      setError(null);
      onIdentity(identifier.trim());
      // A step is not a session. Seed the query so the next face draws at once; the poll
      // reads the same thing back from the pending cookie.
      if (result.vault_required || result.twofa_required)
        queryClient.setQueryData(["session"], result);
      else queryClient.invalidateQueries();
    },
    onError: (err) => {
      setPassword("");
      setError(problemOf(err)?.detail ?? "That did not work.");
    },
  });

  const ready = identifier.trim().length > 0 && password.length > 0;

  return (
    <GateFrame
      session={session}
      icon={<Icon.SignIn size={16} {...ICON} />}
      title="Sign in"
      steps={locked ? [SIGN_IN_STEP, VAULT_STEP] : [SIGN_IN_STEP]}
      current="who"
      aside={
        locked
          ? "Two keys, two jobs. Your password says who you are; the vault key opens the machine's secrets. You are asked for them one at a time."
          : "Your password says who you are. The vault is already open on this machine, so it is the only thing asked for."
      }
      lead="Your username or email, and your password. Every attempt is written down."
    >
      <form
        className="mt-4 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit.mutate();
        }}
      >
        <Field label="Username or email">
          <input
            autoFocus
            autoComplete="username"
            className={cx(inputClass, FIELD)}
            value={identifier}
            onChange={(event) => setIdentifier(event.target.value)}
          />
        </Field>
        <Field label="Password">
          <SecretInput
            capsHint
            autoComplete="current-password"
            className={FIELD}
            value={password}
            onChange={setPassword}
          />
        </Field>
        <GateError error={error} />
        <Button
          variant="primary"
          size="lg"
          className="w-full"
          type="submit"
          loading={submit.isPending}
          disabled={!ready}
        >
          {locked ? "Continue" : "Sign in"}
        </Button>
      </form>
      <p className="mt-4 border-t border-line pt-3 text-[11px] text-faint">
        Forgotten it? An owner resets it on Users, or{" "}
        <code className="font-mono">tgsell users reset-password</code>.
      </p>
    </GateFrame>
  );
}

/** Step two: the machine's key, for a password proven a moment ago. */
function VaultScreen({ session, identity }: { session: Session; identity: string }) {
  const queryClient = useQueryClient();
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: () => api.vaultStep(passphrase, session.vault_pending_id),
    onSuccess: (result: Session) => {
      setError(null);
      if (result.twofa_required) queryClient.setQueryData(["session"], result);
      else queryClient.invalidateQueries();
    },
    onError: (err) => {
      setPassphrase("");
      setError(problemOf(err)?.detail ?? "That did not work.");
    },
  });

  const restart = useMutation({
    mutationFn: api.logout,
    onSettled: () => queryClient.invalidateQueries(),
  });

  const short = passphrase.trim().length > 0 && passphrase.trim().length < 8;
  const ready = passphrase.trim().length >= 8;

  return (
    <GateFrame
      session={session}
      icon={<Icon.Vault size={16} {...ICON} />}
      title="Open the vault"
      steps={[SIGN_IN_STEP, VAULT_STEP]}
      current="vault"
      aside="The vault key is not your password, and it belongs to this machine rather than to you. It is what decrypts the store — session files, proxies, tokens — and one person opening it opens it for the whole app."
      lead={
        <>
          The vault key chosen when this installation was set up. Without it the app can read
          nothing sensitive.
        </>
      }
    >
      {identity && (
        <Settled>
          <span>
            <span className="font-mono font-semibold">{identity}</span> — password accepted
          </span>
        </Settled>
      )}
      <form
        className="mt-4 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit.mutate();
        }}
      >
        <Field
          label="Vault key"
          hint="At least 8 characters."
          error={short ? "At least 8 characters." : null}
        >
          <SecretInput
            autoFocus
            capsHint
            autoComplete="off"
            className={FIELD}
            value={passphrase}
            onChange={(next) => {
              setError(null);
              setPassphrase(next);
            }}
          />
        </Field>
        <GateError error={error} />
        <Button
          variant="primary"
          size="lg"
          className="w-full"
          type="submit"
          loading={submit.isPending}
          disabled={!ready}
        >
          Unlock and sign in
        </Button>
        <button
          type="button"
          className="press w-full text-center text-[11.5px] text-muted hover:text-ink"
          onClick={() => restart.mutate()}
        >
          Not you? Start over
        </button>
      </form>
      {/* This screen allows five wrong keys and then a hard stop until the app is restarted,
          and writes every one of them down. Someone *remembering* a key should not be
          spending that budget, so they are pointed at the reader that costs nothing. */}
      <p className="mt-4 border-t border-line pt-3 text-[11px] leading-relaxed text-faint">
        Trying to remember it? This screen allows five wrong keys and then a restart. Testing a
        guess costs nothing from the machine itself:{" "}
        <code className="font-mono">python scripts/check_vault_key.py</code>. There is no way to
        reset it — that is the point of it.
      </p>
    </GateFrame>
  );
}

/** The code step — a person's own second factor, or the unclaimed installation's. */
function CodeScreen({
  session,
  pendingId,
  viaVault,
}: {
  session: Session;
  pendingId: string | null;
  viaVault: boolean;
}) {
  const queryClient = useQueryClient();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);

  const verify = useMutation({
    mutationFn: () => api.verify2fa(code.trim(), pendingId),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries();
    },
    onError: (err) => {
      setCode("");
      setError(problemOf(err)?.detail ?? "That code did not work.");
    },
  });

  const steps = session.users_exist
    ? viaVault
      ? [SIGN_IN_STEP, VAULT_STEP, CODE_STEP]
      : [SIGN_IN_STEP, CODE_STEP]
    : [VAULT_STEP, CODE_STEP];

  return (
    <GateFrame
      session={session}
      icon={<Icon.Secure size={16} {...ICON} />}
      title="Enter your code"
      steps={steps}
      current="code"
      aside="A code from your phone, so a stolen password is not a way in. A recovery code works instead, once each."
      lead="Open your authenticator app and enter the 6-digit code. Lost your phone? Enter one of your recovery codes instead."
    >
      <form
        className="mt-4 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (code.trim()) verify.mutate();
        }}
      >
        <Field label="Authentication code">
          <input
            autoFocus
            inputMode="text"
            autoComplete="one-time-code"
            placeholder="123456"
            className={cx(inputClass, "h-[38px] text-center font-mono text-[16px] tracking-[0.3em]")}
            value={code}
            onChange={(event) => {
              setError(null);
              setCode(event.target.value);
            }}
          />
        </Field>
        <GateError error={error} />
        <Button
          variant="primary"
          size="lg"
          className="w-full"
          type="submit"
          loading={verify.isPending}
          disabled={code.trim().length < 6}
        >
          Verify
        </Button>
        <button
          type="button"
          className="press w-full text-center text-[11.5px] text-muted hover:text-ink"
          onClick={() => api.logout().finally(() => queryClient.invalidateQueries())}
        >
          Start over
        </button>
      </form>
    </GateFrame>
  );
}

/** An installation with a vault and no people: the vault key alone, exactly as before. */
function UnlockScreen({ session }: { session: Session }) {
  const queryClient = useQueryClient();
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: () => api.unlock(passphrase),
    onSuccess: (result) => {
      setError(null);
      // The key was accepted. If a second factor is now required, stay on this screen — the
      // session refetch flips it to the code step; otherwise we are in.
      if (!result.twofa_required) queryClient.invalidateQueries();
      else queryClient.setQueryData(["session"], result);
    },
    onError: (err) => setError(problemOf(err)?.detail ?? "That did not work."),
  });

  return (
    <GateFrame
      session={session}
      icon={<Icon.Lock size={16} {...ICON} />}
      title="Unlock the vault"
      aside="Nobody has claimed this installation yet, so the vault key is still the whole sign-in. The screen inside invites you to become its owner."
      lead="The vault key decrypts the stored secrets. Without it the app can read nothing sensitive. Nobody has an account here yet, so it is also the whole sign-in — for now."
    >
      <form
        className="mt-4 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          submit.mutate();
        }}
      >
        <Field label="Vault key">
          <SecretInput
            autoFocus
            capsHint
            autoComplete="current-password"
            className={FIELD}
            value={passphrase}
            onChange={setPassphrase}
          />
        </Field>
        <GateError error={error} />
        <Button
          variant="primary"
          size="lg"
          className="w-full"
          type="submit"
          loading={submit.isPending}
          disabled={passphrase.trim().length < 8}
        >
          Unlock
        </Button>
      </form>
    </GateFrame>
  );
}

/* ================================================================== the first run */

/** Kept in step with `auth.PIN_LENGTH` on the server, which is what actually enforces it. */
const SETUP_PIN_LENGTH = 5;

const SETUP_STEPS: Step[] = [
  { key: "owner", label: "The owner", hint: "Who signs in here" },
  { key: "vault", label: "The vault key", hint: "Encrypts every stored secret" },
  { key: "done", label: "Create", hint: "Check it, then confirm" },
];

/**
 * How much key there is. Not an entropy claim — a length-and-variety read, said
 * plainly, because the honest advice for the one key with no recovery is *make it longer*.
 */
function strengthOf(value: string): { score: number; label: string; note: string } {
  const v = value.trim();
  if (v.length < 8)
    return { score: 0, label: "Too short", note: "At least 8 characters." };
  const kinds = [/[a-z]/, /[A-Z]/, /\d/, /[^a-zA-Z0-9]/].filter((rule) => rule.test(v)).length;
  let score = 1;
  if (v.length >= 12) score += 1;
  if (v.length >= 16) score += 1;
  if (score >= 2 && kinds >= 3) score += 1;
  const label = ["Too short", "Short", "Fair", "Good", "Strong"][score];
  const note =
    score >= 3
      ? "Long enough to be worth writing down carefully."
      : "Length helps more than anything else — four unrelated words beat a short jumble.";
  return { score, label, note };
}

function StrengthMeter({ value }: { value: string }) {
  const { score, label, note } = strengthOf(value);
  const tone = score <= 1 ? "bg-bad" : score === 2 ? "bg-warn" : "bg-good";
  const ink = score <= 1 ? "text-bad" : score === 2 ? "text-warn" : "text-good";
  return (
    <div className="mt-2">
      <div className="flex items-center gap-2">
        <div className="flex flex-1 gap-1">
          {[1, 2, 3, 4].map((slot) => (
            <span
              key={slot}
              className={cx("h-[3px] flex-1 rounded-full", slot <= score ? tone : "bg-line")}
            />
          ))}
        </div>
        <span className={cx("shrink-0 text-[11px] font-medium", ink)}>{label}</span>
      </div>
      <p className="mt-1 text-[11px] leading-snug text-muted">{note}</p>
    </div>
  );
}

function ReviewRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line py-1.5 last:border-0">
      <span className="shrink-0 text-[11.5px] text-muted">{label}</span>
      <span className="min-w-0 truncate text-right text-[12px] text-ink">{children}</span>
    </div>
  );
}

/**
 * First run, in three: the person, the key, and one look at both before anything is written.
 *
 * It used to be a single form of seven fields with the vault key at the top and **no confirm
 * box beside it** — a typo in the one secret this app cannot recover, caught by nothing. The
 * order is deliberate too: creating your own account is the least alarming way to start, and
 * it puts the warning that matters directly before the button that cannot be taken back.
 */
function SetupScreen({ session }: { session: Session }) {
  const queryClient = useQueryClient();
  const [step, setStep] = useState<"owner" | "vault" | "done">("owner");
  const [owner, setOwner] = useState<OwnerForm>(EMPTY_OWNER);
  const [pin, setPin] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [confirm, setConfirm] = useState("");
  const [written, setWritten] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: () =>
      api.setup(
        passphrase,
        {
          username: owner.username,
          email: owner.email,
          phone: owner.phone,
          password: owner.password,
          full_name: owner.full_name,
        },
        pin,
      ),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries();
    },
    onError: (err) => {
      setStep("owner");
      setError(problemOf(err)?.detail ?? "That did not work.");
    },
  });

  const ownerDone = ownerReady(owner) && pin.length === SETUP_PIN_LENGTH;
  const mismatch = confirm.length > 0 && confirm !== passphrase;
  const vaultDone = passphrase.trim().length >= 8 && confirm === passphrase;
  const lead = useMemo(
    () =>
      ({
        owner: "You become the owner: the one account that may do everything, including add other people later.",
        vault: "One key encrypts every secret this app stores. It is not your password, and there is no way to recover it.",
        done: "Nothing has been written yet. Check both, then create them.",
      })[step],
    [step],
  );

  return (
    <GateFrame
      session={session}
      icon={<Icon.Vault size={16} {...ICON} />}
      title={
        { owner: "Create the owner account", vault: "Choose the vault key", done: "Ready to create" }[
          step
        ]
      }
      steps={SETUP_STEPS}
      current={step}
      aside="Nothing has been set up on this machine yet. Two things are made here, once: the person who signs in, and the key that encrypts what the app stores."
      lead={lead}
    >
      {step === "owner" && (
        <form
          className="mt-4 space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (ownerDone) setStep("vault");
          }}
        >
          <OwnerFields value={owner} onChange={setOwner} />
          {/* The person's third credential, beside their password where it belongs. From
              §217 every sign-in ends on the lock screen, so this is not optional here: an
              owner created without one would meet a curtain with no key. */}
          <div className="border-t border-line pt-4">
            <Field
              label="Screen-lock PIN"
              hint={`${SETUP_PIN_LENGTH} digits, asked each time you sign in and whenever you lock the screen.`}
            >
              <input
                inputMode="numeric"
                autoComplete="off"
                maxLength={SETUP_PIN_LENGTH}
                className={cx(inputClass, FIELD, "text-center font-mono tracking-[0.4em]")}
                value={"*".repeat(pin.length)}
                onChange={(event) => {
                  const shown = event.target.value;
                  const kept = shown.replace(/[^*]/g, "").length;
                  const typed = shown.replace(/\*/g, "").replace(/\D/g, "");
                  setPin((pin.slice(0, kept) + typed).slice(0, SETUP_PIN_LENGTH));
                }}
              />
            </Field>
          </div>
          <GateError error={error} />
          <Button
            variant="primary"
            size="lg"
            className="w-full"
            type="submit"
            disabled={!ownerDone}
          >
            Continue
          </Button>
        </form>
      )}

      {step === "vault" && (
        <form
          className="mt-4 space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (vaultDone) setStep("done");
          }}
        >
          <div>
            <Field label="Vault key">
              <SecretInput
                autoFocus
                capsHint
                autoComplete="new-password"
                className={FIELD}
                value={passphrase}
                onChange={setPassphrase}
              />
            </Field>
            {passphrase.length > 0 && <StrengthMeter value={passphrase} />}
          </div>
          <Field
            label="Vault key, again"
            error={mismatch ? "These do not match." : null}
            hint={mismatch ? null : "Typed twice because a typo here cannot be undone."}
          >
            <SecretInput
              capsHint
              autoComplete="new-password"
              className={cx(FIELD, mismatch && "border-bad")}
              value={confirm}
              onChange={setConfirm}
            />
          </Field>
          <div className="flex gap-2">
            <Button size="lg" className="flex-1" onClick={() => setStep("owner")}>
              Back
            </Button>
            <Button
              variant="primary"
              size="lg"
              className="flex-[2]"
              type="submit"
              disabled={!vaultDone}
            >
              Continue
            </Button>
          </div>
        </form>
      )}

      {step === "done" && (
        <form
          className="mt-4 space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (written) submit.mutate();
          }}
        >
          <div className="rounded-[7px] border border-line bg-sunken px-3 py-1.5">
            <ReviewRow label="Username">
              <span className="font-mono">{owner.username}</span>
            </ReviewRow>
            {owner.full_name.trim() && <ReviewRow label="Name">{owner.full_name}</ReviewRow>}
            <ReviewRow label="Email">{owner.email}</ReviewRow>
            <ReviewRow label="Phone">
              <span className="font-mono">{owner.phone}</span>
            </ReviewRow>
            <ReviewRow label="Password">{owner.password.length} characters</ReviewRow>
            <ReviewRow label="Screen PIN">{SETUP_PIN_LENGTH} digits · set</ReviewRow>
            <ReviewRow label="Vault key">
              {passphrase.trim().length} characters · {strengthOf(passphrase).label.toLowerCase()}
            </ReviewRow>
          </div>

          <div className="flex items-start gap-2.5 rounded-[7px] bg-warn-soft px-3 py-2.5 text-[12px] text-warn">
            <Icon.Alert size={14} {...ICON} className="mt-px shrink-0" />
            <p className="leading-relaxed">
              <strong className="font-semibold">There is no recovery.</strong> Lose the vault key
              and every stored secret on this machine — session files, proxies, tokens — is
              unreadable. Nobody can reset it, including whoever wrote this app.
            </p>
          </div>

          <Checkbox
            checked={written}
            onChange={setWritten}
            label="I have written the vault key down somewhere safe."
            description="A password manager, or paper that does not live next to this PC."
          />

          <GateError error={error} />
          <div className="flex gap-2">
            <Button size="lg" className="flex-1" onClick={() => setStep("vault")}>
              Back
            </Button>
            <Button
              variant="primary"
              size="lg"
              className="flex-[2]"
              type="submit"
              loading={submit.isPending}
              disabled={!written}
            >
              Create and sign in
            </Button>
          </div>
        </form>
      )}
    </GateFrame>
  );
}
