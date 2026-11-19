/**
 * The gate: everything in front of the shell.
 *
 * Two faces before a session, decided by `/auth/session`: **sign in** — the Saba MoBeLa
 * account's email, password and authenticator code, checked by Saba Center (**D115**) — and
 * **vault** (a password proven, the vault still shut, so the recovery key or the previous
 * password opens it once). The first sign-in on a new PC makes the vault and the gate holds its
 * recovery key on screen until it is saved. The shell is this component's children and is not
 * built until the session says the browser may act — nor while the **screen lock** is drawn
 * over a session that is otherwise perfectly signed in (`ScreenLock.tsx`, **D80**). Which face
 * is `gateFace.ts`'s answer, and the node tests hold its order.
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
import { LoadingScreen } from "../../components/motion";
import {
  Button,
  Callout,
  Checkbox,
  CopyButton,
  Field,
  IconButton,
  SecretInput,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";
import { JourneyFrame, JourneyHelp, JourneySignOut } from "../onboarding/JourneyFrame";
import { PinInput, ScreenLockScreen } from "./ScreenLock";
import {
  HANDOFF_START,
  HANDOFF_TRIED,
  gateFace,
  goesToTheSignInServer,
  pinStep,
  signinNotice,
  vaultHelp,
  type SigninNotice,
} from "./gateFace";
import { thisPlace } from "./onAServer";

/* ============================================= one sign-in for both sites (D128) */

/** Whether this tab was already sent to the sign-in server. A browser that will not say
 *  (storage switched off) is taken as *yes*: it is then never sent by itself, only by the
 *  button, which is the side that cannot go in a circle. */
function alreadySent(): boolean {
  try {
    return window.sessionStorage.getItem(HANDOFF_TRIED) !== null;
  } catch {
    return true;
  }
}

/** Mark this tab as one that is not sent by itself again: it went, or it was signed in. */
function markSent(): void {
  try {
    window.sessionStorage.setItem(HANDOFF_TRIED, "1");
  } catch {
    // Nothing to remember it in; `alreadySent` then answers yes anyway.
  }
}

/** Leave for the sign-in server. A whole page load, not a request: the browser itself has to
 *  arrive there, with its session at the website, and come back. */
function leaveForTheSignInServer(): void {
  markSent(); // It still goes if this could not be kept. It only cannot remember that it went.
  window.location.assign(HANDOFF_START);
}

/* ============================================================== the face picker */

export function Gate({ children }: { children: ReactNode }) {
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 30_000 });

  // What the person typed at step one, and whether this browser was asked for the vault key.
  // Neither is on the wire — `user` is null until a session exists — and both are what make
  // the later screens able to say "rakib06, password accepted" and draw three steps rather
  // than two. Cleared whenever the flow starts again from the form.
  const [identity, setIdentity] = useState("");
  // The recovery key of a vault the first run just made, held on screen until the person says
  // it is saved — the session has signed in by then, and would otherwise draw the app over it.
  const [recoveryKey, setRecoveryKey] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const state = session.data;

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

  // A hand-off that ended at the gate comes back as `/?signin=<reason>` (D128). The reason is
  // read once, as the page arrives, and taken off the address at once: it is not this page's
  // address, and a reload should not say it again to somebody who has since signed in.
  const [handoffReason] = useState<string | null>(() =>
    new URLSearchParams(window.location.search).get("signin"),
  );
  useEffect(() => {
    if (new URLSearchParams(location.search).has("signin")) navigate("/", { replace: true });
  }, [location.search, navigate]);

  // A tab that has been signed in is not sent away by itself afterwards: signing out, or a
  // session that ran out, must end on the form — not back at the website, which would sign
  // the person straight in again. The button is still there.
  const authenticated = state?.authenticated === true;
  useEffect(() => {
    if (authenticated) markSent();
  }, [authenticated]);

  // Somebody already signed in at the website is not asked to sign in again here: a
  // signed-out arrival on a server goes to the sign-in server by itself — once per tab, and
  // never when it has just come back from there (`goesToTheSignInServer`).
  const leaving =
    state !== undefined &&
    goesToTheSignInServer({
      offered: state.handoff_offered,
      authenticated: state.authenticated,
      vaultRequired: state.vault_required,
      reason: handoffReason,
      tried: alreadySent(),
    });
  useEffect(() => {
    if (leaving) leaveForTheSignInServer();
  }, [leaving]);

  if (session.isLoading || leaving) {
    return (
      <LoadingScreen label={leaving ? "Signing in" : "Starting"} />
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
        recoveryKey={recoveryKey}
        onDone={() => {
          setRecoveryKey(null);
          void queryClient.invalidateQueries();
        }}
      />
    );
  }

  switch (gateFace(state)) {
    case "vault":
      return <VaultScreen session={state} identity={identity} />;
    case "signin":
      return (
        <SignInScreen
          onIdentity={setIdentity}
          onCreated={setRecoveryKey}
          handoffOffered={state.handoff_offered === true}
          notice={signinNotice(handoffReason)}
        />
      );
    case "screen-locked":
      // Signed in, and the curtain is drawn (D80). The shell is not built behind it: nothing of
      // the session's data stays in the DOM, and its polls and live stream never start.
      return <ScreenLockScreen />;
    case "set-pin":
      return <SetPinScreen passwordKnown={state.password_known} />;
    case "app":
      return <>{children}</>;
  }
}

/* =============================================================== shared pieces */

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

const FIELD = "h-[46px] text-md";

/* =================================================================== signing in */

/**
 * Step one of the journey (journey.ts): the Saba MoBeLa account (D115). The email, the password
 * and the authenticator code go to the Saba Center sign-in gateway through this app's own server;
 * it checks all three, then whether the person's team manager has switched this app on for them.
 * When the gateway cannot be reached, somebody who signed in on this PC within the last seven days
 * still can, without the code.
 *
 * **On a server there is a way that asks for nothing** (D128): *Continue with your Saba MoBeLa
 * account* sends the browser to the sign-in server, which vouches for somebody already signed
 * in at the website. It is the first button there, and the form stays under it, because the
 * form is what a first sign-in and a shut vault still need — `notice` says so when a hand-off
 * came back for one of those reasons, in the server's own closed list of them.
 */
function SignInScreen({
  onIdentity,
  onCreated,
  handoffOffered = false,
  notice = null,
}: {
  onIdentity: (value: string) => void;
  onCreated: (recoveryKey: string) => void;
  handoffOffered?: boolean;
  notice?: SigninNotice | null;
}) {
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: () => api.login(email.trim(), password, code.trim()),
    onSuccess: (result: Session) => {
      setError(null);
      onIdentity(email.trim());
      // The first sign-in on this PC made the vault: its recovery key is in this answer only.
      if (result.recovery_key) onCreated(result.recovery_key);
      // A step is not a session. Seed the query so the next face draws at once; the poll
      // reads the same thing back from the pending cookie.
      if (result.vault_required) queryClient.setQueryData(["session"], result);
      else queryClient.invalidateQueries();
    },
    onError: (err) => {
      const problem = problemOf(err);
      setCode("");
      if (problem?.code !== "auth.code_invalid") setPassword("");
      setError(problem?.detail ?? "That did not work.");
    },
  });

  const ready = email.trim().includes("@") && password.length > 0;

  return (
    <JourneyFrame
      step="signin"
      icon={<Icon.SignIn size={18} {...ICON} />}
      title="Sign in"
      lead="Saba MoBeLa account"
      actions={<JourneyHelp tip="Your team manager turns on access for you in the Admin Portal." />}
    >
      {notice ? (
        <div role={notice.tone === "bad" ? "alert" : "status"} className="mb-3.5">
          <Callout
            tone={notice.tone}
            compact
            icon={
              notice.tone === "bad" ? (
                <Icon.Alert size={13} {...ICON} />
              ) : (
                <Icon.SignIn size={13} {...ICON} />
              )
            }
          >
            {notice.text}
          </Callout>
        </div>
      ) : null}
      {handoffOffered ? (
        <div className="mb-4 space-y-4">
          <Button variant="primary" size="lg" bar onClick={leaveForTheSignInServer}>
            Continue with your Saba MoBeLa account
            <Icon.ArrowRight size={16} {...ICON} />
          </Button>
          <div className="flex items-center gap-3 text-sm text-muted">
            <span className="h-px flex-1 bg-line" aria-hidden="true" />
            or sign in here
            <span className="h-px flex-1 bg-line" aria-hidden="true" />
          </div>
        </div>
      ) : null}
      <form
        className="space-y-3.5"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit.mutate();
        }}
      >
        <Field label="Email">
          <input
            // Where the first button is the hand-off, the form does not take the keyboard
            // from it; where the form is all there is — every PC — it does, as before.
            autoFocus={!handoffOffered}
            type="email"
            autoComplete="username"
            placeholder="you@example.com"
            className={cx(inputClass, FIELD)}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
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
        <Field label="Authenticator code">
          <input
            inputMode="numeric"
            autoComplete="one-time-code"
            placeholder="000000"
            maxLength={8}
            className={cx(inputClass, FIELD, "font-mono tracking-widest")}
            value={code}
            onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
          />
        </Field>
        <GateError error={error} />
        <Button
          // One primary button to a screen: where the hand-off is offered it is that one.
          variant={handoffOffered ? "secondary" : "primary"}
          size="lg"
          bar className="mt-2"
          type="submit"
          loading={submit.isPending}
          disabled={!ready}
        >
          Sign in
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </form>
    </JourneyFrame>
  );
}

/**
 * Secure, when needed: the vault, for a password proven a moment ago that cannot open it here
 * yet. Either it was changed on Saba MoBeLa — this PC's copy of the vault's key is still under
 * the one before — or this person has never opened it on this PC. The recovery key opens it, or
 * the password they had before; from then on their password does (D112, D115).
 *
 * **It says who else can open it** (2026-11-18). The step used to ask for the key and nothing
 * more, and the person in front of it on the server had never been given one: the recovery key
 * is shown once, to whoever makes the vault. What would have let them in was that person
 * signing in first. The API names the people whose sign-in opens the vault — to this waiting
 * sign-in and to nobody else — and `vaultHelp` puts it in two sentences.
 */
function VaultScreen({ session, identity }: { session: Session; identity: string }) {
  const queryClient = useQueryClient();
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);
  const help = vaultHelp(session.vault_openers);

  const submit = useMutation({
    mutationFn: () => api.vaultStep(passphrase, session.vault_pending_id),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries();
    },
    onError: (err) => {
      setPassphrase("");
      setError(problemOf(err)?.detail ?? "That did not work.");
    },
  });

  const short = passphrase.trim().length > 0 && passphrase.trim().length < 8;
  const ready = passphrase.trim().length >= 8;
  // *This PC* in the desktop app; on the copy on a server the person is at a website.
  const place = thisPlace(session.on_a_server);

  return (
    <JourneyFrame
      step="secure"
      icon={<Icon.Vault size={18} {...ICON} />}
      title="Unlock the vault"
      lead={identity ? `${identity} · once on ${place}` : `Once on ${place}`}
      actions={
        <>
          <JourneyHelp tip={`Your password changed on Saba MoBeLa, or this is your first time on ${place}.`} />
          <JourneySignOut label="Use another account" />
        </>
      }
    >
      <form
        className="space-y-3.5"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit.mutate();
        }}
      >
        <Callout tone={help.ask ? "info" : "warn"} compact icon={<Icon.Vault size={14} {...ICON} />}>
          {help.ask ? <span className="block">{help.ask}</span> : null}
          <span className="block">{help.key}</span>
        </Callout>
        <Field label="Recovery key or previous password" error={short ? "At least 8 characters" : null}>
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
          bar className="mt-2"
          type="submit"
          loading={submit.isPending}
          disabled={!ready}
        >
          Unlock
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </form>
    </JourneyFrame>
  );
}

/** Kept in step with `auth.PIN_LENGTH` on the server, which is what actually enforces it. */
const SETUP_PIN_LENGTH = 5;

/**
 * Secure: a person signed in with no screen-lock PIN chooses one before the app opens (A3).
 *
 * The PIN is the curtain over a session left at the desk, and every sign-in after this one ends
 * on it (§217). Choosing it asks for the account password too — the rule since D80, so that a
 * session found unattended cannot mint the secret that guards it. Nothing else is asked here:
 * the second factor is the Saba MoBeLa account's own code (D113).
 */
function SetPinScreen({ passwordKnown }: { passwordKnown?: boolean }) {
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
  const pinClass = cx(inputClass, FIELD, "text-center font-mono tracking-widest");

  // Came in from the website and never signed in on the form here (D128): a PIN is chosen with
  // the password, and this app has not seen it. Say so, and offer the way to the form.
  const step = pinStep(passwordKnown);
  if (step.kind === "form-first") {
    return (
      <JourneyFrame
        step="secure"
        icon={<Icon.Lock size={18} {...ICON} />}
        title="Choose a PIN"
        lead="Locks the screen when you step away"
        actions={<JourneySignOut />}
      >
        <div role="status">
          <Callout tone="info" compact icon={<Icon.SignIn size={13} {...ICON} />}>
            {step.text}
          </Callout>
        </div>
      </JourneyFrame>
    );
  }

  return (
    <JourneyFrame
      step="secure"
      icon={<Icon.Lock size={18} {...ICON} />}
      title="Choose a PIN"
      lead="Locks the screen when you step away"
      actions={<JourneySignOut />}
    >
      <form
        className="space-y-3.5"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) save.mutate();
        }}
      >
        <div className="grid grid-cols-2 gap-3">
          <Field label="PIN" hint={`${SETUP_PIN_LENGTH} digits`}>
            <PinInput className={pinClass} value={pin} onChange={setPin} />
          </Field>
          <Field label="Repeat PIN" error={mismatch ? "Does not match" : null}>
            <PinInput className={pinClass} value={again} onChange={setAgain} />
          </Field>
        </div>
        <Field label="Password" hint="Confirms it is you">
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
          bar className="mt-2"
          type="submit"
          loading={save.isPending}
          disabled={!ready}
        >
          Continue
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </form>
    </JourneyFrame>
  );
}

/* ================================================================== the first sign-in */

const RECOVERY_NOTE =
  "It opens this installation's encrypted store when no password can, and a backup on a new PC.";

function recoveryText(recoveryKey: string): string[] {
  return [
    "Saba Center — recovery key",
    "",
    recoveryKey,
    "",
    RECOVERY_NOTE,
    `Made ${new Date().toISOString().slice(0, 10)}. Keep it away from the PC it opens.`,
  ];
}

/** Print through a frame of its own, so the printout is the key and nothing of the app. Built
 *  with DOM calls and `textContent` only — no markup is ever parsed from a string. */
function printRecoveryKey(recoveryKey: string): void {
  const frame = document.createElement("iframe");
  frame.setAttribute("aria-hidden", "true");
  Object.assign(frame.style, { position: "fixed", width: "0", height: "0", border: "0" });
  document.body.appendChild(frame);
  const target = frame.contentWindow;
  const doc = frame.contentDocument;
  if (!target || !doc) {
    frame.remove();
    return;
  }
  const [heading, , key, , ...rest] = recoveryText(recoveryKey);
  doc.title = heading;
  Object.assign(doc.body.style, { fontFamily: "sans-serif", padding: "32px" });
  const add = (tag: string, text: string, style?: Partial<CSSStyleDeclaration>) => {
    const node = doc.createElement(tag);
    node.textContent = text;
    if (style) Object.assign(node.style, style);
    doc.body.appendChild(node);
  };
  add("h2", heading);
  add("p", key, { fontFamily: "monospace", fontSize: "20px", letterSpacing: "2px" });
  rest.forEach((line) => add("p", line));
  target.focus();
  target.print();
  window.setTimeout(() => frame.remove(), 1000);
}

/**
 * Secure, on the first sign-in on a new PC: the recovery key, shown once (D112).
 *
 * It is the vault's key in the form a person can keep: it opens the encrypted store when no
 * password can — a forgotten one, one reset from a terminal — and it opens a backup on a new
 * PC. The server hands it over in the one answer that made it and keeps it nowhere in the
 * clear, so this screen is the only chance to save it. The gate holds it open until the box
 * is ticked, whatever the session says in the meantime.
 */
export function RecoveryKeyScreen({
  recoveryKey,
  onDone,
}: {
  recoveryKey: string;
  onDone: () => void;
}) {
  const [saved, setSaved] = useState(false);

  const download = () => {
    const text = [...recoveryText(recoveryKey), ""].join("\r\n");
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "saba-center-recovery-key.txt";
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <JourneyFrame
      step="secure"
      icon={<Icon.Vault size={18} {...ICON} />}
      title="Save your recovery key"
      lead="Shown once · opens the vault if a password is lost"
      actions={<JourneyHelp tip={RECOVERY_NOTE} />}
    >
      <div className="space-y-4">
        <div className="flex items-center gap-1 rounded-control border border-line bg-sunken py-2 pl-3 pr-1.5">
          {/* Wraps between the groups, never inside one: a group split over two lines is a
              group copied wrong by hand. */}
          <p
            className="min-w-0 flex-1 select-all font-mono text-md tracking-wider text-ink"
            aria-label="Recovery key"
          >
            {recoveryKey.split("-").map((group, index, groups) => (
              <span key={index} className="inline-block whitespace-nowrap">
                {group}
                {index < groups.length - 1 ? "-" : ""}
              </span>
            ))}
          </p>
          <CopyButton value={recoveryKey} label="Copy" size="md" />
          <IconButton label="Download" onClick={download}>
            <Icon.Download {...ICON} />
          </IconButton>
          <IconButton label="Print" onClick={() => printRecoveryKey(recoveryKey)}>
            <Icon.Printer {...ICON} />
          </IconButton>
        </div>
        <Callout tone="warn" compact icon={<Icon.Alert size={14} {...ICON} />}>
          Without it, a lost password locks the vault for good
        </Callout>
        <Checkbox checked={saved} onChange={setSaved} label="I saved it somewhere safe" />
        <Button variant="primary" size="lg" bar disabled={!saved} onClick={onDone}>
          Continue
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </div>
    </JourneyFrame>
  );
}
