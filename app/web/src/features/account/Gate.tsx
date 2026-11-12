/**
 * The gate: everything in front of the shell.
 *
 * Five faces, decided by one fact each from `/auth/session`: **set up** (no vault yet),
 * **sign in** (people exist), **vault** (a password proven, the vault still shut), **code**
 * (a second factor owed), and **unlock** (a vault nobody has claimed, where the vault key
 * is still the whole sign-in). The shell is this component's children and is not built until
 * the session says the browser may act — nor while the **screen lock** is drawn over a
 * session that is otherwise perfectly signed in (`ScreenLock.tsx`, **D80**). Which face is
 * `gateFace.ts`'s answer, and the node tests hold its order.
 *
 * **Nothing stands in front of the first face** (D111, 2026-11-12). A new PC used to open on
 * a device-access wizard before anybody could sign in; `start.bat`'s Administrator prompt is
 * the consent now, and *My account → Device access* is where it is changed.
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

import { useEffect, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Session } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BrandMark } from "../../components/brand";
import {
  Button,
  Callout,
  Checkbox,
  CopyButton,
  Field,
  SecretInput,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";
import { EMPTY_OWNER, OwnerFields, ownerReady, type OwnerForm } from "./Claim";
import { PinInput, ScreenLockScreen } from "./ScreenLock";
import { gateFace } from "./gateFace";
import { Stepper } from "../../components/stepper";

/* ============================================================== the face picker */

export function Gate({ children }: { children: ReactNode }) {
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 30_000 });

  // What the person typed at step one, and whether this browser was asked for the vault key.
  // Neither is on the wire — `user` is null until a session exists — and both are what make
  // the later screens able to say "rakib06, password accepted" and draw three steps rather
  // than two. Cleared whenever the flow starts again from the form.
  const [identity, setIdentity] = useState("");
  const [viaVault, setViaVault] = useState(false);
  // The recovery key of a vault the first run just made, held on screen until the person says
  // it is saved — the session has signed in by then, and would otherwise draw the app over it.
  const [recoveryKey, setRecoveryKey] = useState<string | null>(null);
  const queryClient = useQueryClient();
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
      <div className="flex h-full items-center justify-center gap-2 bg-app text-base text-muted">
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
        <p className="text-base font-medium text-ink">The app is not answering</p>
        <p className="max-w-xs text-sm leading-relaxed text-muted">
          {problemOf(session.error)?.detail ??
            "The server did not respond; it may still be starting"}
        </p>
        <Button variant="primary" className="mt-1" onClick={() => void session.refetch()}>
          Try again
        </Button>
      </div>
    );
  }

  if (recoveryKey !== null) {
    return (
      <RecoveryKeyScreen
        session={state}
        recoveryKey={recoveryKey}
        onDone={() => {
          setRecoveryKey(null);
          void queryClient.invalidateQueries();
        }}
      />
    );
  }

  switch (gateFace(state)) {
    case "setup":
      return <SetupScreen session={state} onCreated={setRecoveryKey} />;
    case "vault":
      return <VaultScreen session={state} identity={identity} />;
    case "code":
      return <CodeScreen session={state} pendingId={state.twofa_pending_id} viaVault={viaVault} />;
    case "signin":
      return <SignInScreen session={state} onIdentity={setIdentity} />;
    case "unlock":
      return <UnlockScreen session={state} />;
    case "screen-locked":
      // Signed in, and the curtain is drawn (D80). The shell is not built behind it: nothing of
      // the session's data stays in the DOM, and its polls and live stream never start.
      return <ScreenLockScreen />;
    case "set-pin":
      return <SetPinScreen session={state} />;
    case "app":
      return <>{children}</>;
  }
}

/* ==================================================================== the frame */

type Step = {
  key: string;
  label: string;
  hint: string;
};

/** Clean, modern desktop security frame */
function GateFrame({
  session,
  title,
  lead,
  icon,
  steps,
  current,
  children,
  maxWidth = "max-w-[480px]",
}: {
  session: Session;
  title: string;
  lead?: ReactNode;
  icon: ReactNode;
  steps?: Step[];
  current?: string;
  aside?: ReactNode;
  children: ReactNode;
  maxWidth?: string;
}) {
  const showSteps = (steps?.length ?? 0) > 1;
  return (
    <div className="h-full overflow-y-auto bg-app select-none flex items-center justify-center p-4 sm:p-6">
      <div className={cx("w-full flex flex-col items-center my-auto transition-all", maxWidth)}>
        {/* Brand Header */}
        <div className="flex flex-col items-center text-center mb-5">
          <BrandMark size={50} className="mb-3" />
          <h2 className="text-xl font-semibold text-ink">TG Sell Automation</h2>
        </div>

        {/* Security Card */}
        <div className="w-full rounded-float border border-line bg-surface p-6 sm:p-8 shadow-pop">
          {showSteps && (
            <div className="mb-5 pb-3.5 border-b border-line">
              <Stepper
                steps={steps!}
                current={Math.max(0, steps!.findIndex((step) => step.key === current))}
              />
            </div>
          )}

          <div className="flex items-center gap-3 mb-2">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-control bg-accent-soft text-accent">
              {icon}
            </span>
            <div className="min-w-0">
              <h1 className="text-lg font-semibold leading-tight text-ink">{title}</h1>
              {lead && <p className="mt-0.5 text-sm text-muted">{lead}</p>}
            </div>
          </div>

          <div className="mt-4">{children}</div>
        </div>

        {/* Minimal Clean Footer */}
        <p className="mt-5 text-center font-mono text-2xs text-faint">
          {session.client_ip || "127.0.0.1"}
        </p>
      </div>
    </div>
  );
}

function GateError({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <div role="alert">
      <Callout tone="bad" compact icon={<Icon.Alert size={13} {...ICON} />}>
        {error}
      </Callout>
    </div>
  );
}

/** A fact already settled, restated so the next screen does not feel like a fresh start. */
function Settled({ children }: { children: ReactNode }) {
  return (
    <Callout tone="good" compact className="mt-4" icon={<Icon.Ok size={13} {...ICON} />}>
      {children}
    </Callout>
  );
}

const FIELD = "h-[38px] text-md";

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
      // One step: the password opens the vault too (D112). An installation made before is
      // asked for its vault key once more, on a screen that draws the second step itself.
      steps={[SIGN_IN_STEP]}
      current="who"
      lead="Your username and password"
    >
      <form
        className="mt-4 space-y-3.5"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit.mutate();
        }}
      >
        <Field label="Username or email">
          <input
            autoFocus
            autoComplete="username"
            placeholder="Username or email"
            className={cx(inputClass, FIELD)}
            value={identifier}
            onChange={(event) => setIdentifier(event.target.value)}
          />
        </Field>
        <Field label="Password">
          <SecretInput
            capsHint
            autoComplete="current-password"
            placeholder="Password"
            className={FIELD}
            value={password}
            onChange={setPassword}
          />
        </Field>
        <GateError error={error} />
        <Button
          variant="primary"
          size="lg"
          className="w-full mt-2"
          type="submit"
          loading={submit.isPending}
          disabled={!ready}
        >
          Sign in
        </Button>
      </form>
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
      lead="Your vault key, one last time — from now on your password opens it"
    >
      {identity && (
        <Settled>
          <span>
            <span className="font-mono font-semibold">{identity}</span> — credentials verified
          </span>
        </Settled>
      )}
      <form
        className="mt-4 space-y-3.5"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit.mutate();
        }}
      >
        <Field
          label="Vault key"
          hint="Or the recovery key. Keep it afterwards: it is what opens the vault if a password is forgotten"
          error={short ? "At least 8 characters" : null}
        >
          <SecretInput
            autoFocus
            capsHint
            autoComplete="off"
            placeholder="Vault key"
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
          className="w-full mt-2"
          type="submit"
          loading={submit.isPending}
          disabled={!ready}
        >
          Unlock and sign in
        </Button>
        <Button type="button" size="sm" variant="link" className="w-full justify-center" onClick={() => restart.mutate()}>
          Switch account
        </Button>
      </form>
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
      title="Two-factor verification"
      steps={steps}
      current="code"
      lead="The 6-digit code from your authenticator, or a recovery code"
    >
      <form
        className="mt-4 space-y-3.5"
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
            placeholder="000000"
            className={cx(inputClass, "h-[42px] text-center font-mono text-xl tracking-[0.35em]")}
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
          className="w-full mt-2"
          type="submit"
          loading={verify.isPending}
          disabled={code.trim().length < 6}
        >
          Verify & Continue
        </Button>
        <button
          type="button"
          className="press w-full text-center text-xs text-muted hover:text-ink pt-1"
          onClick={() => api.logout().finally(() => queryClient.invalidateQueries())}
        >
          Start over
        </button>
      </form>
    </GateFrame>
  );
}

/** An installation with a vault and no people: the vault key alone, exactly as before. */
/**
 * A person signed in with no screen-lock PIN chooses one before the app opens (A3).
 *
 * The PIN is the curtain over a session left at the desk, and every sign-in after this one ends
 * on it (§217). Choosing it asks for the account password too — the rule since D80, so that a
 * session found unattended cannot mint the secret that guards it. Nothing else is asked here:
 * the second factor is the Saba Center account's own code (D113).
 */
function SetPinScreen({ session }: { session: Session }) {
  const queryClient = useQueryClient();
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => api.setScreenPin(password, pin),
    onSuccess: () => {
      setError(null);
      void queryClient.invalidateQueries();
    },
    onError: (err) => {
      setPassword("");
      setError(problemOf(err)?.detail ?? "That did not work.");
    },
  });

  const mismatch = again.length === SETUP_PIN_LENGTH && again !== pin;
  const ready = pin.length === SETUP_PIN_LENGTH && again === pin && password.length > 0;
  const name = session.user?.full_name || session.user?.username || "";

  return (
    <GateFrame
      session={session}
      icon={<Icon.Lock size={16} {...ICON} />}
      title="Choose your screen-lock PIN"
      lead="It covers the screen when you step away, and each sign-in ends on it"
    >
      {name && (
        <Settled>
          <span>
            <span className="font-semibold">{name}</span> — signed in
          </span>
        </Settled>
      )}
      <form
        className="mt-4 space-y-3.5"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) save.mutate();
        }}
      >
        <Field label="PIN" hint={`${SETUP_PIN_LENGTH} digits`}>
          <PinInput
            className={cx(inputClass, FIELD, "text-center font-mono tracking-widest")}
            value={pin}
            onChange={setPin}
          />
        </Field>
        <Field label="PIN, again" error={mismatch ? "These do not match." : null}>
          <PinInput
            className={cx(inputClass, FIELD, "text-center font-mono tracking-widest")}
            value={again}
            onChange={setAgain}
          />
        </Field>
        <Field label="Your password" hint="To show it is you choosing it">
          <SecretInput
            autoComplete="current-password"
            className={FIELD}
            value={password}
            onChange={(next) => {
              setError(null);
              setPassword(next);
            }}
          />
        </Field>
        <GateError error={error} />
        <Button
          variant="primary"
          size="lg"
          className="mt-2 w-full"
          type="submit"
          loading={save.isPending}
          disabled={!ready}
        >
          Save the PIN and continue
        </Button>
      </form>
    </GateFrame>
  );
}

function UnlockScreen({ session }: { session: Session }) {
  const queryClient = useQueryClient();
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: () => api.unlock(passphrase),
    onSuccess: (result) => {
      setError(null);
      if (!result.twofa_required) queryClient.invalidateQueries();
      else queryClient.setQueryData(["session"], result);
    },
    onError: (err) => setError(problemOf(err)?.detail ?? "That did not work."),
  });

  return (
    <GateFrame
      session={session}
      icon={<Icon.Lock size={16} {...ICON} />}
      title="Unlock"
      lead="The vault key opens the encrypted store"
    >
      <form
        className="mt-4 space-y-3.5"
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
            placeholder="Vault key"
            className={FIELD}
            value={passphrase}
            onChange={setPassphrase}
          />
        </Field>
        <GateError error={error} />
        <Button
          variant="primary"
          size="lg"
          className="w-full mt-2"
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
  { key: "recovery", label: "The recovery key", hint: "Shown once" },
];

/**
 * The first run since D112: the owner and their PIN, and nothing to choose for the vault.
 *
 * Until 2026-11-12 it was three steps — the owner, a vault key typed twice, a review with a box
 * to tick for having written the key down — and the vault key was typed again after every start
 * of the app. Each person's own password opens the vault now; the app makes the vault's key and
 * a *recovery key* for when no password can, and `RecoveryKeyScreen` shows that once, next.
 */
function SetupScreen({
  session,
  onCreated,
}: {
  session: Session;
  onCreated: (recoveryKey: string) => void;
}) {
  const [owner, setOwner] = useState<OwnerForm>(EMPTY_OWNER);
  const [pin, setPin] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: () =>
      api.setup(
        {
          username: owner.username,
          email: owner.email,
          phone: owner.phone,
          password: owner.password,
          full_name: owner.full_name,
        },
        pin,
      ),
    onSuccess: (result: Session) => {
      setError(null);
      if (result.recovery_key) onCreated(result.recovery_key);
    },
    onError: (err) => setError(problemOf(err)?.detail ?? "That did not work."),
  });

  const ready = ownerReady(owner) && pin.length === SETUP_PIN_LENGTH;

  return (
    <GateFrame
      session={session}
      icon={<Icon.Vault size={16} {...ICON} />}
      title="Create owner account"
      steps={SETUP_STEPS}
      current="owner"
      lead="The person who signs in here first"
    >
      <form
        className="mt-4 space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit.mutate();
        }}
      >
        <OwnerFields value={owner} onChange={setOwner} />
        {/* The person's third credential, beside their password where it belongs. From
            §217 every sign-in ends on the lock screen, so this is not optional here: an
            owner created without one would meet a curtain with no key. */}
        <div className="border-t border-line pt-4">
          <Field
            label="Screen-lock PIN"
            hint={`${SETUP_PIN_LENGTH} digits, asked at each sign-in and whenever you lock the screen`}
          >
            <PinInput
              className={cx(inputClass, FIELD, "text-center font-mono tracking-widest")}
              value={pin}
              onChange={setPin}
            />
          </Field>
        </div>
        <p className="text-sm leading-relaxed text-muted">
          Your password also opens the encrypted store on this PC — there is no vault key to
          choose. The app makes a recovery key for the day a password is forgotten, and shows
          it once, next.
        </p>
        <GateError error={error} />
        <Button
          variant="primary"
          size="lg"
          className="w-full"
          type="submit"
          loading={submit.isPending}
          disabled={!ready}
        >
          Create and sign in
        </Button>
      </form>
    </GateFrame>
  );
}

/**
 * The recovery key, shown once (D112).
 *
 * It is the vault's key in the form a person can keep: it opens the encrypted store when no
 * password can — a forgotten one, one reset from a terminal — and it opens a backup on a new
 * PC. The server hands it over in the one answer that made it and keeps it nowhere in the
 * clear, so this screen is the only chance to save it. The gate holds it open until the box
 * is ticked, whatever the session says in the meantime.
 */
export function RecoveryKeyScreen({
  session,
  recoveryKey,
  onDone,
}: {
  session: Session;
  recoveryKey: string;
  onDone: () => void;
}) {
  const [saved, setSaved] = useState(false);

  const download = () => {
    const text = [
      "TG Sell — recovery key",
      "",
      recoveryKey,
      "",
      "It opens this installation's encrypted store when no password can, and a backup on a new PC.",
      `Made ${new Date().toISOString().slice(0, 10)}. Keep it away from the PC it opens.`,
      "",
    ].join("\r\n");
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "tg-sell-recovery-key.txt";
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <GateFrame
      session={session}
      icon={<Icon.Vault size={16} {...ICON} />}
      title="Save your recovery key"
      steps={SETUP_STEPS}
      current="recovery"
      lead="Shown once — it opens the vault when no password can"
    >
      <div className="mt-4 space-y-4">
        <p
          className="select-all rounded-control border border-line bg-sunken px-3 py-3 text-center font-mono text-md tracking-wider text-ink"
          aria-label="Recovery key"
        >
          {recoveryKey}
        </p>
        <div className="flex gap-2">
          <CopyButton value={recoveryKey}>Copy</CopyButton>
          <Button size="sm" onClick={download}>
            <Icon.Download size={14} {...ICON} />
            Download as a file
          </Button>
        </div>
        <Callout tone="warn" compact icon={<Icon.Alert size={14} {...ICON} />}>
          With a forgotten password and no recovery key, the stored secrets cannot be read
        </Callout>
        <Checkbox
          checked={saved}
          onChange={setSaved}
          label="I have saved the recovery key somewhere safe"
          description="A password manager, or paper kept away from this PC"
        />
        <Button variant="primary" size="lg" className="w-full" disabled={!saved} onClick={onDone}>
          Open TG Sell
        </Button>
      </div>
    </GateFrame>
  );
}
