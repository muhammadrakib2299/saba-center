/**
 * The gate: everything in front of the shell.
 *
 * The faces before a session, decided by `/auth/session`:
 *
 * - **sign in** — the Saba MoBeLa account, checked by Saba Center (**D115**), in **two screens**
 *   since 2026-11-23 (**D207**, the owner: "user first provider their email and password first,
 *   if email and password verified then show the 2FA field"). The email and the password first;
 *   when the sign-in server says they are right, the authenticator code on a screen of its own.
 *   A wrong password is said before anybody has opened their authenticator for nothing;
 * - **welcome back** — a window that ticked *Keep me signed in* and was closed since (**D208**,
 *   the owner: "if the app user close then reopen the app then need again login ... need save
 *   cookies or sessions"). The person's name, and their PIN: nothing else is asked;
 * - **vault** — a password proven, the vault still shut, so the recovery key or the previous
 *   password opens it once.
 *
 * The first sign-in on a new PC makes the vault and the gate holds its recovery key on screen
 * until it is saved. A window that closed first is asked about it as the person comes in again:
 * the server keeps that nobody said the key was saved (**D244**). The shell is this component's
 * children and is not built until the session says the browser may act — nor while the
 * **screen lock** is drawn over a session that is otherwise perfectly signed in
 * (`ScreenLock.tsx`, **D80**). Which face is `gateFace.ts`'s answer, and the node tests hold
 * its order.
 *
 * **Nothing stands in front of the first face** (D111, 2026-11-12). A new PC used to open on
 * a device-access wizard before anybody could sign in; `start.bat`'s Administrator prompt is
 * the consent now, and *My account → Device access* is where it is changed.
 *
 * The screens call it the **recovery key**, every one of them (the vault review's A7): since
 * D112 it is what opens the vault when no password can, and the first run hands it over as
 * *Save your recovery key*. The wire, the database and the Python still call it the passphrase
 * (`/auth/vault {passphrase}`, `login_events.bad_passphrase`). One rename of a field name across
 * forty tests and a CLI buys nothing a person can see.
 *
 * **One secret per screen** (§216). The old form asked for a username, a password *and* the
 * vault key at once, and a refusal never said which of the three was wrong. The password says
 * who you are; the authenticator code is a screen of its own (D207); and if the vault is shut, a
 * screen of its own asks for the recovery key or the previous password, which open the machine's
 * vault rather than prove anybody's identity. Each split is a real server step — `/auth/login` with no code answers
 * `code_required`, and a shut vault answers `vault_required` and a pending id — so a good
 * sign-in is never written down as a failure.
 *
 * Every face stands in `JourneyFrame`: the brand across the top, the form in the middle of the
 * window, a quiet line at the foot — laid out as sabamobela.com's sign-in is.
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { api, ApiError, type KeptSignIn, type Session } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { LoadingScreen } from "../../components/motion";
import {
  Button,
  Callout,
  Checkbox,
  Field,
  SecretInput,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { JourneyFrame, JourneyHelp, JourneySignOut } from "../onboarding/JourneyFrame";
import { keepPageAsked, pageToGoOnTo, THEN } from "./afterSignIn";
import { Avatar } from "./Avatar";
import { DigitCells } from "./DigitCells";
import { PinInput, ScreenLockScreen } from "./ScreenLock";
import {
  ACCESS_SWITCH,
  BROWSER_HELP,
  HANDOFF_START,
  HANDOFF_TRIED,
  codeRefusal,
  gateFace,
  goesToTheSignInServer,
  keepNote,
  keptSignInEnded,
  keptUntil,
  keyAskedNext,
  type LocalFace,
  localFace,
  PIN_LEAD,
  pinMissing,
  pinStep,
  repeatProblem,
  RESET_TIP,
  resetNote,
  signinHelp,
  signinMissing,
  signinNotice,
  VAULT_STEP_ENDED,
  vaultHelp,
  vaultStepMissing,
  vaultStepWaits,
  type CodeRefusal,
  type SigninMissing,
  type SigninNotice,
} from "./gateFace";
import { thisPlace } from "./onAServer";
import { whatsNew } from "./whatsNew";
import { RecoveryKeyBox } from "./RecoveryKeyBox";
import {
  ASKED_KEY_REPLACED,
  RECOVERY_NOTE,
  SAVED_LABEL,
  TICK_FIRST,
  holdTheKeyOnScreen,
  keyInAnswer,
  savedRefusal,
  unsavedKeyLead,
  whatTheOldKeyStillOpens,
  type MadeKey,
  type ShownKey,
} from "./recoveryKey";
import {
  POLL_INTERVAL_MS,
  POLL_TIMEOUT_MS,
  deviceSignInMessage,
  runDeviceSignIn,
} from "./deviceSignIn";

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

/* ============================================================ keep me signed in */

/** Whether this person ticked *Keep me signed in* the last time — a preference, never a
 *  secret: the box comes up as they left it, so a person who keeps their sign-in does not have
 *  to remember to tick it again. */
const KEEP_CHOICE = "tgsell.keep-signed-in";

function keptChoice(): boolean {
  try {
    return window.localStorage.getItem(KEEP_CHOICE) === "1";
  } catch {
    return false;
  }
}

function keepChoice(keep: boolean): void {
  try {
    window.localStorage.setItem(KEEP_CHOICE, keep ? "1" : "0");
  } catch {
    // A forgotten tick costs one click next time.
  }
}

/* ============================================================== the face picker */

export function Gate({ children }: { children: ReactNode }) {
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 30_000 });

  // What the person typed at step one, and whether this browser was asked for the recovery key.
  // Neither is on the wire — `user` is null until a session exists — and both are what make
  // the later screens able to say "rakib06, password accepted" and draw three steps rather
  // than two. Cleared whenever the flow starts again from the form.
  const [identity, setIdentity] = useState("");
  // The recovery key of a vault the first run just made, held on screen until the person says
  // it is saved — the session has signed in by then, and would otherwise draw the app over it.
  // Or a new one, made at the gate for a key nobody said was saved (`keyReplaces`, D244).
  const [recoveryKey, setRecoveryKey] = useState<MadeKey | null>(null);
  const [keyReplaces, setKeyReplaces] = useState(false);
  // Whether this person has been asked about an unsaved recovery key since they came in, or let
  // into the app (D244, `gateFace`): asked once each time, and never pulled over the app.
  const [keyAsked, setKeyAsked] = useState(false);
  // A kept sign-in that could not bring anybody back (D208): what to tell the form it fell
  // back to, and whose address to put in it.
  const [ended, setEnded] = useState<{ text: string; email: string } | null>(null);
  // *Sign in with a password instead* (D210): the person chose the form over the browser, or the
  // browser could not be started and said why.
  const [formChosen, setFormChosen] = useState(false);
  const [browserNotice, setBrowserNotice] = useState<SigninNotice | null>(null);
  // Whether the vault step is on screen, and how it went if it was (the vault review's A8):
  // `left` is the person's own *Use another account*, and `ended` a step that ran out, or that a
  // restart or a locked vault took away. That one fell back to the form with nothing said.
  const [vaultStep, setVaultStep] = useState<"on" | "left" | "ended" | null>(null);
  const queryClient = useQueryClient();
  const state = session.data;
  // A newer Saba Center ready to install, and the first start of one (2026-12-09). Asked of this
  // PC's own server only: the copy on a server never updates itself.
  const update = useQuery({
    queryKey: ["update"],
    queryFn: api.updateState,
    enabled: state !== undefined && state.on_a_server !== true,
    refetchInterval: 60_000,
    retry: false,
  });
  // *Not now* on the update, and *Continue* on what it brought: for this window's life.
  const [updateLater, setUpdateLater] = useState(false);
  const [whatsNewDone, setWhatsNewDone] = useState(false);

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
    // A page of the server's own asked for on the way here, center's API reference (D240), is
    // kept for the tab first, and gone to once the person is in (`afterSignIn`).
    keepPageAsked(location.search, () => window.sessionStorage);
    const search = new URLSearchParams(location.search);
    if (search.has("signin") || search.has(THEN)) navigate("/", { replace: true });
  }, [location.search, navigate]);

  // A tab that has been signed in is not sent away by itself afterwards: signing out, or a
  // session that ran out, must end on the form — not back at the website, which would sign
  // the person straight in again. The button is still there.
  const authenticated = state?.authenticated === true;
  useEffect(() => {
    if (authenticated) {
      markSent();
      setEnded(null);
    }
  }, [authenticated]);

  const onTheVaultStep = state !== undefined && !state.authenticated && state.vault_required;
  useEffect(() => {
    if (onTheVaultStep) setVaultStep("on");
    else if (authenticated) setVaultStep(null);
    else setVaultStep((was) => (was === "on" ? "ended" : was));
  }, [onTheVaultStep, authenticated]);

  // An unsaved recovery key is asked about once each time somebody comes in (D244): signed out,
  // the next person in is asked afresh; let into the app, nobody is asked again until then
  // (`keyAskedNext`).
  const faceNow = state !== undefined ? gateFace(state, keyAsked) : null;
  useEffect(() => {
    setKeyAsked((was) => keyAskedNext(was, authenticated, faceNow));
  }, [authenticated, faceNow]);
  // The page kept on the way in, gone to once the person is in, and not before (`afterSignIn`).
  const inTheApp = faceNow === "app";
  useEffect(() => {
    const page = pageToGoOnTo(inTheApp, () => window.sessionStorage);
    if (page !== null) window.location.assign(page);
  }, [inTheApp]);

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
    return <LoadingScreen label={leaving ? "Signing in" : "Starting"} />;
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
        recoveryKey={recoveryKey.key}
        madeAt={recoveryKey.madeAt}
        onAServer={state.on_a_server === true}
        replaces={keyReplaces}
        oldKey={recoveryKey.oldKey}
        onDone={(next) => {
          // The answer is the session with nothing left to ask: seeded, so the next face draws
          // at once rather than a question about the key that has just been saved.
          if (next) queryClient.setQueryData(["session"], next);
          setRecoveryKey(null);
          setKeyReplaces(false);
          void queryClient.invalidateQueries();
        }}
      />
    );
  }

  const face = gateFace(state, keyAsked);
  // Before anybody signs in on this PC: a ready update is offered first, and the first start of
  // one says what it brought (2026-12-09). Never over a step already begun -- the vault, a code.
  const signedOutFace = face === "browser" || face === "signin" || face === "welcome-back";
  const installedNote = update.data?.installed ?? null;
  if (signedOutFace && installedNote && !whatsNewDone) {
    return (
      <WhatsNewScreen
        version={installedNote.version}
        previous={installedNote.previous ?? null}
        onDone={() => {
          setWhatsNewDone(true);
          void update.refetch();
        }}
      />
    );
  }
  if (signedOutFace && update.data?.ready && update.data.version && (!updateLater || update.data.install)) {
    return (
      <UpdateScreen
        version={update.data.version}
        current={update.data.current ?? null}
        onLater={() => setUpdateLater(true)}
      />
    );
  }

  switch (face === "browser" ? "signin" : face) {
    case "vault":
      return (
        <VaultScreen session={state} identity={identity} onLeave={() => setVaultStep("left")} />
      );
    case "welcome-back":
      return state.kept_sign_in ? (
        <WelcomeBackScreen
          kept={state.kept_sign_in}
          onEnded={(text, email) => setEnded({ text, email })}
        />
      ) : null;
    case "signin":
      return (
        <SignInScreen
          // A form that a kept sign-in fell back to starts afresh, with that person's address.
          key={ended?.email ?? "form"}
          onIdentity={setIdentity}
          onCreated={setRecoveryKey}
          handoffOffered={state.handoff_offered === true}
          browser={
            face === "browser" && !formChosen
              ? {
                  onSignedIn: (result) => finishSignIn(queryClient, result, setRecoveryKey),
                  onUnavailable: (notice) => {
                    setBrowserNotice(notice);
                    setFormChosen(true);
                  },
                }
              : null
          }
          initialised={state.initialised}
          place={thisPlace(state.on_a_server)}
          keepOffered={state.on_a_server !== true}
          resetUrl={state.password_reset_url ?? null}
          local={state.local_mode === true ? localFace(state.users_exist) : null}
          initialEmail={ended?.email ?? ""}
          onBegin={() => setVaultStep(null)}
          notice={
            ended
              ? { text: ended.text, tone: "info" }
              : vaultStep === "ended"
                ? { text: VAULT_STEP_ENDED, tone: "info" }
                : (browserNotice ?? signinNotice(handoffReason))
          }
        />
      );
    case "screen-locked":
      // Signed in, and the curtain is drawn (D80). The shell is not built behind it: nothing of
      // the session's data stays in the DOM, and its polls and live stream never start.
      return <ScreenLockScreen />;
    case "unsaved-key":
      return (
        <UnsavedKeyScreen
          madeAt={state.recovery_key_unsaved ?? null}
          place={thisPlace(state.on_a_server)}
          onMade={(made) => {
            setKeyReplaces(true);
            setRecoveryKey(made);
          }}
          onSaid={(next) => queryClient.setQueryData(["session"], next)}
          onLater={() => setKeyAsked(true)}
        />
      );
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

/** The foot of the sign-in's screens: who gives a person access, and where, by the name the
 *  Admin Portal gives the page (`ACCESS_SWITCH`, the sign-in review's SI8). */
function AccessFooter() {
  return <span>{ACCESS_SWITCH}</span>;
}

/** The account a sign-in is for, at its second screen: the address, whether the password was
 *  accepted, and the way back to change it. */
function AccountChip({
  email,
  passwordChecked,
  onChange,
}: {
  email: string;
  passwordChecked: boolean;
  onChange: () => void;
}) {
  return (
    <div className="flex items-center gap-3 rounded-control border border-line bg-surface px-3 py-2.5">
      <Avatar user={{ username: email.split("@")[0] || email }} size={34} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-base font-medium text-ink">{email}</p>
        {passwordChecked ? (
          <p className="mt-0.5 flex items-center gap-1 text-sm text-good">
            <Icon.Check size={12} {...ICON} strokeWidth={2.5} />
            Password accepted
          </p>
        ) : null}
      </div>
      <Button variant="link" size="sm" onClick={onChange}>
        Change
      </Button>
    </div>
  );
}

/* =================================================================== signing in */

/** A sign-in that got somewhere — in, or to the vault's step — as the form and the browser
 *  sign-in both end it, so the two cannot drift. */
function finishSignIn(
  queryClient: QueryClient,
  result: Session,
  onCreated: (made: ShownKey) => void,
): void {
  // The first sign-in on this PC made the vault: its recovery key is in this answer only, with
  // the moment it was made, which *Continue* says it of.
  const made = keyInAnswer(result);
  if (made) onCreated(made);
  // A step is not a session. Seed the query so the next face draws at once; the poll
  // reads the same thing back from the pending cookie.
  if (result.vault_required) queryClient.setQueryData(["session"], result);
  else void queryClient.invalidateQueries();
}

/** The six digits an authenticator shows. Kept in step with the sign-in server, which checks. */
const CODE_LENGTH = 6;

/**
 * Step one of the journey (journey.ts): the Saba MoBeLa account (D115), on **two screens**
 * (D207). The email and the password go to the Saba Center sign-in gateway through this app's
 * own server with no code; it checks the password and says the code is next. The second screen
 * asks for the code and sends all three — a whole sign-in, checked whole, which then asks whether
 * the person's team manager has switched this app on for them. Nothing waits on the server
 * between the two screens, and nothing is written down for the first.
 *
 * When the gateway cannot be reached, somebody who signed in on this PC within the last seven
 * days is signed in by the first screen alone, without the code. *Keep me signed in* (D208, on
 * a PC) keeps the sign-in, so that opening the app again asks for the PIN and nothing else.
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
  browser = null,
  initialised,
  place,
  keepOffered,
  resetUrl,
  local = null,
  initialEmail = "",
  notice = null,
  onBegin,
}: {
  onIdentity: (value: string) => void;
  onCreated: (made: ShownKey) => void;
  handoffOffered?: boolean;
  /** *Sign in with Saba MoBeLa* through the browser (D210), drawn above the form on a PC that
   *  can do it; null where it cannot (a first sign-in, which makes the vault, is the password's). */
  browser?: {
    onSignedIn: (session: Session) => void;
    onUnavailable: (notice: SigninNotice | null) => void;
  } | null;
  /** This installation has a vault: the first sign-in here has happened. */
  initialised: boolean;
  /** *This PC*, or *this site* on the copy on a server. */
  place: "this PC" | "this site";
  /** *Keep me signed in*: a PC's, never a server's (D208). */
  keepOffered: boolean;
  /** The website's page for a forgotten password, when the server knows it. */
  resetUrl: string | null;
  /** This PC checks the sign-in itself while the sign-in server is closed (D261): what the
   *  screen says then, in place of the website's words. Null everywhere else. */
  local?: LocalFace | null;
  initialEmail?: string;
  notice?: SigninNotice | null;
  /** A new sign-in has begun: what is said of the last one goes. */
  onBegin?: () => void;
}) {
  const queryClient = useQueryClient();
  const [stage, setStage] = useState<"account" | "code">("account");
  const [email, setEmail] = useState(initialEmail);
  const [password, setPassword] = useState("");
  const [keep, setKeep] = useState(() => keepOffered && keptChoice());
  const [code, setCode] = useState("");
  const [passwordChecked, setPasswordChecked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // *Forgot password?* was pressed, and the website opened in the browser (SI9).
  const [resetOpened, setResetOpened] = useState(false);
  // What a press found missing on the first screen, and the fields the caret is sent to (SI10).
  const [missingNow, setMissingNow] = useState<SigninMissing | null>(null);
  const emailField = useRef<HTMLInputElement | null>(null);
  const passwordField = useRef<HTMLInputElement | null>(null);
  // A first sign-in in local mode chooses its password, with nothing to check it against: it is
  // typed twice, and what the second one lacks is said here (`repeatProblem`).
  const [again, setAgain] = useState("");
  const [repeatNow, setRepeatNow] = useState<ReturnType<typeof repeatProblem>>(null);
  const againField = useRef<HTMLInputElement | null>(null);
  // How the code screen says its last refusal (`codeRefusal`, the sign-in review's SI2): a wrong
  // code in red cells, and anything another code cannot change above neutral ones.
  const [codeProblem, setCodeProblem] = useState<(CodeRefusal & { text: string }) | null>(null);
  const remember = keepOffered && keep;
  const viaBrowser = useBrowserSignIn({
    onSignedIn: (result) => browser?.onSignedIn(result),
    onUseForm: (notice) => browser?.onUnavailable(notice),
  });

  /** A sign-in that got somewhere: in, or to the vault's step. */
  const finish = (result: Session) => {
    setError(null);
    setCodeProblem(null);
    onIdentity(email.trim());
    finishSignIn(queryClient, result, onCreated);
  };

  const checkPassword = useMutation({
    mutationFn: () => api.login(email.trim(), password, undefined, remember),
    onMutate: () => onBegin?.(),
    onSuccess: (result: Session) => {
      if (result.code_required) {
        setError(null);
        setCodeProblem(null);
        setCode("");
        setPasswordChecked(result.password_checked === true);
        setStage("code");
        return;
      }
      // The sign-in server could not be reached and this person signed in here this week
      // (D115), or the vault is shut and its step is next.
      finish(result);
    },
    onError: (err) => {
      setPassword("");
      setAgain("");
      setError(problemOf(err)?.detail ?? "That did not work.");
    },
  });

  const signIn = useMutation({
    mutationFn: (typed: string) => api.login(email.trim(), password, typed, remember),
    onSuccess: finish,
    onError: (err) => {
      const problem = problemOf(err);
      const text = problem?.detail ?? "That did not work.";
      const refusal = codeRefusal(problem?.code);
      setCode("");
      if (refusal.kind === "password") {
        // The password stopped being right between the two screens — changed on the website,
        // or a sign-in server too old to check it before the code. Back to it.
        setPassword("");
        setCodeProblem(null);
        setStage("account");
        setError(text);
        return;
      }
      setCodeProblem({ ...refusal, text });
    },
  });

  /** *Use another account*, after a refusal no code can change: the first screen, empty. */
  const useAnother = () => {
    setEmail("");
    setPassword("");
    setCode("");
    setError(null);
    setCodeProblem(null);
    setStage("account");
  };

  const submitCode = (typed: string) => {
    if (signIn.isPending) return;
    if (typed.length !== CODE_LENGTH) {
      setCodeProblem({
        kind: "try-again",
        cellsInvalid: false,
        text: "Enter the six digits from your authenticator app.",
      });
      return;
    }
    setCodeProblem(null);
    signIn.mutate(typed);
  };
  // A refusal that is not about the code stands above the cells, as what it is: one no code
  // changes, and a PC set up anew, whose next code signs it in. The rest under them.
  const above = codeProblem?.kind === "final" || codeProblem?.kind === "new-code" ? codeProblem : null;
  // Nothing a code can change: the keyboard and the first button go to the way that is left. They
  // stayed on the cells, and each code typed there was one more refused sign-in (SI2).
  const final = above?.kind === "final";
  const under = codeProblem && !above ? codeProblem.text : null;

  if (browser && (viaBrowser.phase === "waiting" || viaBrowser.phase === "claiming")) {
    return <BrowserWaitingScreen phase={viaBrowser.phase} onCancel={viaBrowser.cancel} />;
  }

  if (stage === "code") {
    return (
      <JourneyFrame
        step="signin"
        view="code"
        title="Enter your code"
        lead="From the authenticator app on your phone"
        actions={
          <JourneyHelp tip="The six-digit code your authenticator app shows for your Saba MoBeLa account. It changes every 30 seconds." />
        }
        footer={<AccessFooter />}
      >
        <AccountChip
          email={email.trim()}
          passwordChecked={passwordChecked}
          onChange={() => {
            setError(null);
            setCodeProblem(null);
            setCode("");
            setStage("account");
          }}
        />
        {above?.kind === "final" ? (
          <div className="mt-4 space-y-2">
            <GateError error={above.text} />
            <Button variant="primary" autoFocus onClick={useAnother}>
              Use another account
            </Button>
          </div>
        ) : above ? (
          <div role="status" className="mt-4">
            <Callout tone="info" compact icon={<Icon.SignIn size={13} {...ICON} />}>
              {above.text}
            </Callout>
          </div>
        ) : null}
        <form
          className="mt-6 space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            submitCode(code);
          }}
        >
          <Field label="Authenticator code">
            <DigitCells
              length={CODE_LENGTH}
              value={code}
              onChange={(next) => {
                // A wrong code's red goes as the next one is typed; what stands above stays said.
                if (!above) setCodeProblem(null);
                setCode(next);
              }}
              onComplete={submitCode}
              autoFocus={!final}
              autoComplete="one-time-code"
              invalid={codeProblem?.cellsInvalid === true}
            />
          </Field>
          <GateError error={under} />
          <Button
            variant={final ? "secondary" : "primary"}
            size="xl"
            bar
            className="mt-2"
            type="submit"
            disabled={final && !code}
            loading={signIn.isPending}
          >
            Sign in
            <Icon.ArrowRight size={16} {...ICON} />
          </Button>
        </form>
      </JourneyFrame>
    );
  }

  const emailWrong = missingNow?.tone === "bad" && missingNow.field === "email" ? missingNow.text : null;
  return (
    <JourneyFrame
      step="signin"
      view="account"
      title="Sign in"
      lead={local ? local.lead : "Use your Saba MoBeLa account"}
      actions={
        local ? (
          <JourneyHelp tip={local.help} />
        ) : (
          <JourneyHelp tip={browser ? BROWSER_HELP : signinHelp(initialised, place)} />
        )
      }
      footer={local ? <span>{local.foot}</span> : <AccessFooter />}
    >
      {local ? (
        // Why this is not the usual screen, before anything is typed into it (D261).
        <div role="status" className="mb-4">
          <Callout tone="info" compact icon={<Icon.SignIn size={13} {...ICON} />}>
            {local.note}
          </Callout>
        </div>
      ) : null}
      {notice ? (
        <div role={notice.tone === "bad" ? "alert" : "status"} className="mb-4">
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
        <div className="mb-5 space-y-4">
          <Button variant="primary" size="xl" bar onClick={leaveForTheSignInServer}>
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
      {browser ? (
        // Both ways in on one screen (2026-12-09): the browser first, where a password manager
        // and passkeys are; the form under it, for the offline day and a browser that will not.
        <div className="mb-5 space-y-4">
          <GateError error={viaBrowser.error} />
          <Button
            variant="primary"
            size="xl"
            bar
            loading={viaBrowser.phase === "starting"}
            onClick={() => {
              setError(null);
              void viaBrowser.begin(keep);
            }}
          >
            Sign in with Saba MoBeLa
            <Icon.ArrowRight size={16} {...ICON} />
          </Button>
          <div className="flex items-center gap-3 text-sm text-muted">
            <span className="h-px flex-1 bg-line" aria-hidden="true" />
            or use your email and password
            <span className="h-px flex-1 bg-line" aria-hidden="true" />
          </div>
        </div>
      ) : null}
      <form
        // The app's own sentences are the only ones (SI10): the browser's bubble for an email
        // field came first, in the system's language, and the app's never showed.
        noValidate
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (checkPassword.isPending) return;
          // What is missing is said, and the caret goes where it is to be typed: Enter after
          // the email moves on to the password.
          const missing = signinMissing(email, password);
          if (missing) {
            setError(null);
            setMissingNow(missing);
            setRepeatNow(null);
            (missing.field === "password" ? passwordField : emailField).current?.focus();
            return;
          }
          setMissingNow(null);
          const repeat = local?.choosing ? repeatProblem(password, again) : null;
          setRepeatNow(repeat);
          if (repeat) {
            setError(null);
            againField.current?.focus();
            return;
          }
          if (keepOffered) keepChoice(keep);
          checkPassword.mutate();
        }}
      >
        <Field label="Email address" error={emailWrong}>
          <input
            ref={emailField}
            // Where the first button is the hand-off or the browser, the form does not take the
            // keyboard from it; where the form is all there is, it does. A form a kept
            // sign-in fell back to has the address already, so the password takes it.
            autoFocus={!handoffOffered && !browser && !initialEmail}
            type="email"
            autoComplete="username"
            placeholder="you@example.com"
            className={cx(inputClass, FIELD)}
            value={email}
            onChange={(event) => {
              setError(null);
              setMissingNow(null);
              setEmail(event.target.value);
            }}
          />
        </Field>
        <Field label="Password">
          <SecretInput
            autoFocus={!handoffOffered && !browser && !!initialEmail}
            capsHint
            autoComplete={local?.choosing ? "new-password" : "current-password"}
            className={FIELD}
            inputRef={passwordField}
            value={password}
            onChange={(next) => {
              setError(null);
              setMissingNow(null);
              setRepeatNow(null);
              setPassword(next);
            }}
          />
        </Field>
        {local?.choosing ? (
          <Field label="Repeat password">
            <SecretInput
              autoComplete="new-password"
              className={FIELD}
              inputRef={againField}
              value={again}
              onChange={(next) => {
                setError(null);
                setRepeatNow(null);
                setAgain(next);
              }}
            />
          </Field>
        ) : null}
        {keepOffered || resetUrl ? (
          <div className="flex items-start justify-between gap-4">
            {keepOffered ? (
              <Checkbox
                checked={keep}
                onChange={setKeep}
                label="Keep me signed in"
                description={keepNote(initialised)}
              />
            ) : (
              <span />
            )}
            {resetUrl ? (
              // It leaves the app for the website, in the system browser (SI9): marked, said on
              // hover and focus, and said again once pressed, with what the next sign-in may ask.
              <Tooltip tip={RESET_TIP}>
                <a
                  href={resetUrl}
                  target="_blank"
                  rel="noreferrer"
                  onClick={() => setResetOpened(true)}
                  className="inline-flex shrink-0 items-center gap-1 text-sm text-accent underline decoration-1 underline-offset-2 hover:text-accent-hover"
                >
                  Forgot password?
                  <Icon.ExternalLink size={12} {...ICON} aria-hidden="true" />
                </a>
              </Tooltip>
            ) : null}
          </div>
        ) : null}
        {missingNow?.tone === "info" ? (
          <div role="status">
            <Callout tone="info" compact icon={<Icon.SignIn size={13} {...ICON} />}>
              {missingNow.text}
            </Callout>
          </div>
        ) : null}
        {repeatNow?.tone === "info" ? (
          <div role="status">
            <Callout tone="info" compact icon={<Icon.SignIn size={13} {...ICON} />}>
              {repeatNow.text}
            </Callout>
          </div>
        ) : null}
        {resetOpened ? (
          <div role="status">
            <Callout tone="info" compact icon={<Icon.ExternalLink size={13} {...ICON} />}>
              {resetNote(initialised, place)}
            </Callout>
          </div>
        ) : null}
        <GateError
          error={
            error ??
            (missingNow?.tone === "bad" && !emailWrong ? missingNow.text : null) ??
            (repeatNow?.tone === "bad" ? repeatNow.text : null)
          }
        />
        <Button
          // One primary button to a screen: where the hand-off or the browser is offered it is
          // that one.
          variant={handoffOffered || browser ? "secondary" : "primary"}
          size="xl"
          bar
          className="mt-2"
          type="submit"
          loading={checkPassword.isPending}
        >
          Continue
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
        {keepOffered && !initialised && !local ? (
          // A first sign-in on a PC is the password's: it makes the vault (D210). Said, so the
          // browser's button, missing here, is not a mystery the next time. Not in local mode:
          // the browser's way is the website's, and that is what is closed (D261).
          <p className="text-center text-sm leading-relaxed text-muted">
            The first sign-in on this PC uses your password. After it, you can also sign in with
            Saba MoBeLa in your browser.
          </p>
        ) : null}
      </form>
    </JourneyFrame>
  );
}

/* ====================================================== sign in through the browser */

/**
 * *Sign in with Saba MoBeLa* (**D210**): one button. The person finishes on sabamobela.com in
 * their own browser, where their password manager and passkeys are, and comes back here: a
 * waiting panel asks this app's server until the browser is done, then takes the sign-in.
 * The form is one click away at every point (`onUseForm`).
 */
type BrowserPhase = "idle" | "starting" | "waiting" | "claiming";

/**
 * The browser's way in, as a hook (2026-12-09): the sign-in screen draws its button above the
 * form, so both ways are on one screen (the owner: "after install user need login, there need to
 * show login with and also email and password"). `onUseForm` is a browser that cannot do it here
 * -- revoked, or the server says it is unavailable -- and hides the button with the reason.
 */
function useBrowserSignIn({
  onSignedIn,
  onUseForm,
}: {
  onSignedIn: (session: Session) => void;
  onUseForm: (notice: SigninNotice | null) => void;
}) {
  const [phase, setPhase] = useState<BrowserPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const stop = useRef<AbortController | null>(null);

  // Leaving the screen stops everything, and signs out what a late claim made.
  useEffect(() => () => stop.current?.abort(), []);

  const begin = async (keep: boolean) => {
    if (phase !== "idle") return;
    setPhase("starting");
    setError(null);
    keepChoice(keep);
    // Made and registered before anything is asked, so leaving at any moment reaches it.
    const controller = new AbortController();
    stop.current = controller;
    const run = await runDeviceSignIn(
      {
        start: () => api.deviceStart(keep),
        open: (url) => {
          window.open(url, "_blank", "noopener");
        },
        status: api.deviceStatus,
        claim: api.deviceClaim,
        signOut: api.logout,
        cancel: api.deviceCancel,
        onWaiting: () => setPhase("waiting"),
        onClaiming: () => setPhase("claiming"),
      },
      { intervalMs: POLL_INTERVAL_MS, timeoutMs: POLL_TIMEOUT_MS, signal: controller.signal },
    );
    if (run.outcome === "cancelled") return;
    if (run.outcome === "signed-in") {
      window.focus();
      onSignedIn(run.session);
      return;
    }
    setPhase("idle");
    if (run.outcome === "failed" && run.reason === "revoked") {
      // The website revoked this PC and the server set it up as a new computer (SI5): the form
      // signs a new computer in, with the password that opens the vault (D210).
      onUseForm({ text: deviceSignInMessage("revoked"), tone: "info" });
      return;
    }
    if (run.outcome !== "error") {
      setError(deviceSignInMessage(run.outcome === "timeout" ? "expired" : run.reason));
      return;
    }
    const problem = problemOf(run.error);
    if (run.stage === "start" && problem?.code === "auth.browser_sign_in_unavailable") {
      // The server cannot do it here: say why, in words, and leave the form.
      onUseForm({
        text: deviceSignInMessage((run.error as ApiError).problem.errors?.[0]?.reason ?? null),
        tone: "info",
      });
    } else if (run.stage === "poll") {
      setError(deviceSignInMessage(problem?.code === "network.unreachable" ? "unreachable" : null));
    } else {
      setError(problem?.detail ?? "That did not work.");
    }
  };

  const cancel = () => {
    stop.current?.abort();
    setPhase("idle");
    setError(null);
  };

  return { phase, error, begin, cancel, clearError: () => setError(null) };
}

/** While the browser is out: waiting for it, then the one request that takes the sign-in. */
function BrowserWaitingScreen({
  phase,
  onCancel,
}: {
  phase: "waiting" | "claiming";
  onCancel: () => void;
}) {
  if (phase === "claiming") {
    // One request is left, and it is not cancelled half-way: Cancel would leave a session.
    return (
      <JourneyFrame step="signin" view="account" title="Signing you in…" lead="Just a moment." footer={<AccessFooter />}>
        <div role="status" />
      </JourneyFrame>
    );
  }
  return (
    <JourneyFrame
      step="signin"
      view="account"
      title="Waiting for your browser…"
      lead="Finish signing in on sabamobela.com, then come back here."
      footer={<AccessFooter />}
    >
      <div role="status" className="space-y-4">
        <Button variant="secondary" size="xl" bar onClick={onCancel}>
          Cancel
        </Button>
        <div className="text-center">
          <Button variant="link" size="sm" onClick={onCancel}>
            Use a password instead
          </Button>
        </div>
      </div>
    </JourneyFrame>
  );
}

/* ================================================= an update, before the sign-in */

/**
 * A newer Saba Center is downloaded and checked, and nobody has signed in yet (2026-12-09, the
 * owner: "before login page show the app update UI page and workflows"). *Update now* asks the
 * window to install it: the app closes, installs and opens again on the new version, whose first
 * start says what changed (`WhatsNewScreen`). *Not now* goes on to the sign-in; the update stays
 * ready, and is installed the next time the app is closed anyway (D247).
 */
function UpdateScreen({
  version,
  current,
  onLater,
}: {
  version: string;
  current: string | null;
  onLater: () => void;
}) {
  const queryClient = useQueryClient();
  const install = useMutation({
    mutationFn: api.installUpdate,
    onSuccess: (next) => queryClient.setQueryData(["update"], next),
  });
  const installing = install.isSuccess;

  if (installing) {
    return (
      <JourneyFrame
        step="signin"
        view="update"
        title={`Updating to ${version}…`}
        lead="Saba Center closes, installs the new version and opens again by itself. This takes about a minute."
        footer={<AccessFooter />}
      >
        <div role="status" className="space-y-3 text-sm text-muted">
          <p>Your accounts, settings and sign-in are kept.</p>
        </div>
      </JourneyFrame>
    );
  }
  return (
    <JourneyFrame
      step="signin"
      view="update"
      title="Update Saba Center"
      lead={
        current
          ? `Version ${version} is ready to install. You have ${current}.`
          : `Version ${version} is ready to install.`
      }
      footer={<AccessFooter />}
    >
      <div className="space-y-4">
        <Callout tone="neutral" compact icon={<Icon.Shield size={13} {...ICON} />}>
          Downloaded from sabamobela.com and checked. Installing takes about a minute; your data is
          kept, and the app opens again by itself.
        </Callout>
        <GateError error={install.isError ? (problemOf(install.error)?.detail ?? "That did not work.") : null} />
        <Button variant="primary" size="xl" bar loading={install.isPending} onClick={() => install.mutate()}>
          Update now
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
        <div className="text-center">
          <Button variant="link" size="sm" onClick={onLater}>
            Not now, sign in
          </Button>
        </div>
      </div>
    </JourneyFrame>
  );
}

/** The first start of an update, before the sign-in: what it brought, said once. */
function WhatsNewScreen({
  version,
  previous,
  onDone,
}: {
  version: string;
  previous: string | null;
  onDone: () => void;
}) {
  const said = whatsNew(version, previous);
  const seen = useMutation({ mutationFn: api.updateInstalledSeen, onSettled: onDone });
  return (
    <JourneyFrame
      step="signin"
      view="whats-new"
      title="Saba Center is up to date"
      lead={said.title}
      footer={<AccessFooter />}
    >
      <div className="space-y-5">
        {said.items.length ? (
          <ul className="space-y-2.5 text-sm leading-relaxed text-ink">
            {said.items.map((item) => (
              <li key={item} className="flex gap-2.5">
                <Icon.Check size={14} {...ICON} className="mt-[3px] shrink-0 text-good" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        ) : null}
        <Button variant="primary" size="xl" bar loading={seen.isPending} onClick={() => seen.mutate()}>
          Continue to sign in
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </div>
    </JourneyFrame>
  );
}

/* =================================================================== welcome back */

/** Kept in step with `auth.PIN_LENGTH` on the server, which is what actually enforces it. */
const SETUP_PIN_LENGTH = 5;

/**
 * Welcome back (**D208**): a window that ticked *Keep me signed in* and was closed since.
 *
 * The person's name and their PIN, and nothing else: the password and the code were given when
 * the sign-in was kept. The server checks the PIN before it opens anything, asks the sign-in
 * server again before it lets anybody in, and ends the kept sign-in after five wrong tries —
 * the form is the way in after that, and this screen hands it the address. The password stands
 * in for a forgotten PIN, as on the locked screen. *Use another account* forgets the kept
 * sign-in, which is what signing out does too.
 */
function WelcomeBackScreen({
  kept,
  onEnded,
}: {
  kept: KeptSignIn;
  onEnded: (text: string, email: string) => void;
}) {
  const queryClient = useQueryClient();
  const [byPassword, setByPassword] = useState(!kept.pin_set);
  const [pin, setPin] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  const resume = useMutation({
    mutationFn: (secret: { pin?: string; password?: string }) => api.resume(secret),
    onSuccess: (result: Session) => {
      setError(null);
      // The answer *is* the session: seed it, so the app draws without a second round trip.
      queryClient.setQueryData(["session"], result);
      void queryClient.invalidateQueries();
    },
    onError: (err) => {
      const problem = problemOf(err);
      setPin("");
      setPassword("");
      if (keptSignInEnded(problem?.code)) {
        onEnded(
          problem?.detail ?? "Sign in with your email, password and authenticator code.",
          kept.email,
        );
        void queryClient.invalidateQueries({ queryKey: ["session"] });
        return;
      }
      setError(problem?.detail ?? "That did not unlock it.");
    },
  });

  const another = useMutation({
    mutationFn: api.logout,
    // The answer is the new state: no kept sign-in, so the form draws in the same frame.
    onSuccess: (result: Session) => queryClient.setQueryData(["session"], result),
  });

  const until = keptUntil(kept.until);
  const submit = () => {
    if (resume.isPending) return;
    if (byPassword ? !password : pin.length !== SETUP_PIN_LENGTH) {
      setError(byPassword ? "Enter your password." : `Enter your ${SETUP_PIN_LENGTH}-digit PIN.`);
      return;
    }
    resume.mutate(byPassword ? { password } : { pin });
  };

  return (
    <JourneyFrame
      step="signin"
      view={byPassword ? "welcome-password" : "welcome-pin"}
      title="Welcome back"
      lead={byPassword ? "Enter your password to open Saba Center" : "Enter your PIN to open Saba Center"}
      actions={
        <JourneyHelp tip="This PC kept your sign-in. Your PIN opens it again; Use another account forgets it." />
      }
      footer={until ? <span>{until}</span> : undefined}
    >
      <div className="flex items-center gap-3">
        <Avatar user={{ username: kept.email.split("@")[0] || kept.email, full_name: kept.name }} size={42} />
        <div className="min-w-0">
          <p className="truncate text-md font-semibold text-ink">{kept.name}</p>
          <p className="truncate text-sm text-muted">{kept.email}</p>
        </div>
      </div>
      <form
        className="mt-6 space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        {byPassword ? (
          <Field label="Password">
            <SecretInput
              autoFocus
              capsHint
              autoComplete="current-password"
              className={FIELD}
              value={password}
              onChange={(next) => {
                setError(null);
                setPassword(next);
              }}
            />
          </Field>
        ) : (
          <Field label="PIN">
            <DigitCells
              length={SETUP_PIN_LENGTH}
              masked
              value={pin}
              onChange={(next) => {
                setError(null);
                setPin(next);
              }}
              onComplete={(full) => {
                if (!resume.isPending) resume.mutate({ pin: full });
              }}
              autoFocus
              invalid={!!error}
            />
          </Field>
        )}
        <GateError error={error} />
        <Button variant="primary" size="xl" bar className="mt-2" type="submit" loading={resume.isPending}>
          Unlock
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </form>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        {kept.pin_set ? (
          <Button
            variant="link"
            size="sm"
            onClick={() => {
              setError(null);
              setPin("");
              setPassword("");
              setByPassword((current) => !current);
            }}
          >
            {byPassword ? "Use your PIN instead" : "Use your password instead"}
          </Button>
        ) : (
          <span />
        )}
        <Button variant="link" size="sm" loading={another.isPending} onClick={() => another.mutate()}>
          Not you? Use another account
        </Button>
      </div>
    </JourneyFrame>
  );
}

/* =================================================================== the vault */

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
 *
 * **A wrong answer stays to be corrected** (the vault review's A8). The key is thirty characters
 * read off paper, and one wrong one emptied the field: the whole key to type again, at a step
 * that allows five tries. What was typed now stays, selected, with the eye to show it; it goes
 * on success, or with a sign-in that ran out. **And the step says how long it waits**: thirty
 * minutes from the password, long enough to fetch the key, and the time is under the form.
 */
function VaultScreen({
  session,
  identity,
  onLeave,
}: {
  session: Session;
  identity: string;
  /** *Use another account*: leaving on purpose, which the form does not need to explain. */
  onLeave: () => void;
}) {
  const queryClient = useQueryClient();
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);
  const field = useRef<HTMLInputElement | null>(null);
  const help = vaultHelp(session.vault_openers);
  const waits = vaultStepWaits(session.vault_pending_until);

  const submit = useMutation({
    mutationFn: () => api.vaultStep(passphrase, session.vault_pending_id),
    onSuccess: () => {
      setError(null);
      setPassphrase("");
      queryClient.invalidateQueries();
    },
    onError: (err) => {
      if (err instanceof ApiError && err.problem.status === 409) {
        // The step ran out while the answer was being typed: what was typed belongs to a sign-in
        // that is gone. The session says so, and the form comes back saying it too.
        setPassphrase("");
        void queryClient.invalidateQueries({ queryKey: ["session"] });
        return;
      }
      setError(problemOf(err)?.detail ?? "That did not work.");
      field.current?.focus();
      field.current?.select();
    },
  });

  const short = passphrase.trim().length > 0 && passphrase.trim().length < 8;
  const ready = passphrase.trim().length >= 8;
  // *This PC* in the desktop app; on the copy on a server the person is at a website.
  const place = thisPlace(session.on_a_server);

  return (
    <JourneyFrame
      step="secure"
      title="Unlock the vault"
      lead={identity ? `For ${identity}, once on ${place}` : `Once on ${place}`}
      actions={
        <>
          <JourneyHelp tip={`Your password changed on Saba MoBeLa, or this is your first time on ${place}.`} />
          <JourneySignOut label="Use another account" onSignOut={onLeave} />
        </>
      }
      footer={waits ? <span>{waits}</span> : undefined}
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (submit.isPending) return;
          // The button stays a button (A2): an empty field is told what to type, and a short one
          // is already said under the field.
          const missing = vaultStepMissing(passphrase);
          if (missing) {
            setError(missing);
            return;
          }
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
            inputRef={field}
            value={passphrase}
            onChange={(next) => {
              setError(null);
              setPassphrase(next);
            }}
          />
        </Field>
        <GateError error={error} />
        <Button variant="primary" size="xl" bar className="mt-2" type="submit" loading={submit.isPending}>
          Unlock
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </form>
    </JourneyFrame>
  );
}

/**
 * Secure: a person signed in with no screen-lock PIN chooses one before the app opens (A3).
 *
 * The PIN is the curtain over a session left at the desk, and every sign-in after this one ends
 * on it (§217) — and, for a sign-in kept on this PC, what opens the app the next time (D208).
 * Choosing it asks for the account password too — the rule since D80, so that a session found
 * unattended cannot mint the secret that guards it. Nothing else is asked here: the second
 * factor is the Saba MoBeLa account's own code (D113).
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
      // Too many wrong passwords end this session (A10): the gate draws what comes next.
      void queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  const mismatch = again.length === SETUP_PIN_LENGTH && again !== pin;
  const pinClass = cx(inputClass, FIELD, "text-center font-mono tracking-widest");

  // Came in from the website and never signed in on the form here (D128): a PIN is chosen with
  // the password, and this app has not seen it. Say so, and offer the way to the form.
  const step = pinStep(passwordKnown);
  if (step.kind === "form-first") {
    return (
      <JourneyFrame
        step="secure"
        title="Choose a PIN"
        lead={PIN_LEAD}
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
      title="Choose a PIN"
      lead={PIN_LEAD}
      actions={<JourneySignOut />}
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (save.isPending) return;
          // The button stays a button (A2): a press is told what is missing.
          const missing = pinMissing({ pin, again, password }, SETUP_PIN_LENGTH);
          if (missing) {
            setError(missing);
            return;
          }
          save.mutate();
        }}
      >
        <div className="grid grid-cols-2 gap-3">
          <Field label="PIN" hint={`${SETUP_PIN_LENGTH} digits`}>
            <PinInput
              className={pinClass}
              value={pin}
              onChange={(next) => {
                setError(null);
                setPin(next);
              }}
            />
          </Field>
          <Field label="Repeat PIN" error={mismatch ? "Does not match" : null}>
            <PinInput
              className={pinClass}
              value={again}
              onChange={(next) => {
                setError(null);
                setAgain(next);
              }}
            />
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
        <Button variant="primary" size="xl" bar className="mt-2" type="submit" loading={save.isPending}>
          Continue
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </form>
    </JourneyFrame>
  );
}

/* ================================================================== the first sign-in */

/**
 * Secure, on the first sign-in on a new PC: the recovery key, shown once (D112).
 *
 * It is the vault's key in the form a person can keep: it opens the encrypted store when no
 * password can — a forgotten one, one reset from a terminal — and it opens a backup on a new
 * PC. The server hands it over in the one answer that made it and keeps it nowhere in the
 * clear, so this screen is the only chance to save it. The gate holds it open until the box
 * is ticked, whatever the session says in the meantime.
 *
 * **Saved is the server's fact** (D244). *Continue* tells it, and only then does the screen go.
 * A window that closes, reloads or crashes before that leaves the server still waiting to be
 * told, and the next sign-in asks (`UnsavedKeyScreen`) instead of going quietly on to the PIN
 * with nobody holding the key. The same screen shows a key made there (`replaces`).
 */
export function RecoveryKeyScreen({
  recoveryKey,
  madeAt,
  onAServer = false,
  replaces = false,
  oldKey = [],
  onDone,
}: {
  recoveryKey: string;
  /** When the server made it: what *Continue* says is saved, and what the file and printout say. */
  madeAt: string | null;
  /** The copy on a server, where a closed tab is asked about first (`holdTheKeyOnScreen`). */
  onAServer?: boolean;
  /** A new key made at the gate, in place of one nobody said was saved (D244). */
  replaces?: boolean;
  /** What the key it replaces still opens, in sentences. */
  oldKey?: string[];
  /** The session the server answered with, or `null` when the session ended meanwhile. */
  onDone: (session: Session | null) => void;
}) {
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A newer key was made after this one was shown (another tab, another session): this one opens
  // nothing now, and *Continue* goes on to be asked about the newer one.
  const [replaced, setReplaced] = useState(false);
  const box = useRef<HTMLInputElement | null>(null);

  // While the key is on screen it is its only copy: the page says so to the installed window's
  // *Exit*, and on a server a closed tab asks first.
  useEffect(() => holdTheKeyOnScreen(document, window, onAServer), [onAServer]);

  const done = useMutation({
    mutationFn: () => api.recoveryKeySaved(madeAt ?? ""),
    onSuccess: (next: Session) => onDone(next),
    onError: (err) => {
      // Signed out meanwhile (left here past the idle timeout, the session ends): nothing can be
      // said now, and the next sign-in asks about the key instead. Kept here, it would be a
      // *Continue* that could never work.
      const refusal = savedRefusal(err instanceof ApiError ? err.problem : problemOf(err));
      if (refusal.kind === "signed-out") {
        onDone(null);
        return;
      }
      if (refusal.kind === "replaced") setReplaced(true);
      setError(refusal.text);
    },
  });

  return (
    <JourneyFrame
      step="secure"
      title="Save your recovery key"
      lead="Shown once. It opens the vault if a password is lost."
      actions={<JourneyHelp tip={RECOVERY_NOTE} />}
      footer={<span>Lost it later? An owner can make a new one in My account → Security.</span>}
    >
      <div className="space-y-4">
        <RecoveryKeyBox recoveryKey={recoveryKey} madeAt={madeAt} />
        <Callout tone="warn" compact icon={<Icon.Alert size={14} {...ICON} />}>
          Without it, a lost password locks the vault for good
          {replaces ? (
            <span className="block">
              It takes the place of the one made before, which no longer opens this vault.
            </span>
          ) : null}
        </Callout>
        {/* What My account's dialog says under a new key: what the old one still opens (A3). */}
        {oldKey.map((line) => (
          <p key={line} className="break-words text-sm text-muted">
            {line}
          </p>
        ))}
        <Checkbox
          inputRef={box}
          checked={saved}
          onChange={(next) => {
            setSaved(next);
            if (next) setError(null);
          }}
          label={SAVED_LABEL}
          description="Copied, downloaded or printed, and kept offline"
        />
        <GateError error={error} />
        <Button
          variant="primary"
          size="xl"
          bar
          // Not `disabled`: a disabled button swallows the press and says nothing, and closing the
          // app there lost the key (A2). Drawn as one that cannot be pressed, it says why on hover
          // and on a press, and hands the keyboard to the box.
          aria-disabled={!saved || undefined}
          title={saved ? undefined : TICK_FIRST}
          loading={done.isPending}
          onClick={() => {
            if (replaced) {
              // Nothing to say of this key now: the gate asks about the newer one.
              onDone(null);
              return;
            }
            if (!saved) {
              setError(TICK_FIRST);
              box.current?.focus();
              return;
            }
            setError(null);
            done.mutate();
          }}
        >
          Continue
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </div>
    </JourneyFrame>
  );
}

/**
 * Secure, for an owner whose vault's newest recovery key nobody has said is saved (**D244**).
 *
 * The window that showed it closed, reloaded or crashed before *Continue* — or a new key's dialog
 * was closed before *I have saved it*. The key is kept nowhere, so it cannot be shown again, and
 * until now the next start went on to the PIN and the app as if nothing had happened. Two ways
 * on: the person kept it after all, and says so, as the box on the first run had them say; or
 * they make a new one here, with their password (D127), and save that. Asked once each time they
 * come in (`gateFace`); *Sign out* is the way out, as on every step.
 */
function UnsavedKeyScreen({
  madeAt,
  place,
  onMade,
  onSaid,
  onLater,
}: {
  /** `recovery_key_unsaved`: when the key asked about was made. */
  madeAt: string | null;
  /** `thisPlace`'s word: where the old key's copies are. */
  place: string;
  onMade: (made: MadeKey) => void;
  onSaid: (session: Session) => void;
  /** Into the app without an answer. The key may be another owner's, and somebody who came in
   *  through the browser has no password here to make a new one with; *My account* keeps asking. */
  onLater: () => void;
}) {
  const queryClient = useQueryClient();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  const make = useMutation({
    mutationFn: () => api.newRecoveryKey(password),
    onSuccess: (answer) => {
      setPassword("");
      setError(null);
      onMade({
        key: answer.recovery_key,
        madeAt: answer.made_at,
        oldKey: whatTheOldKeyStillOpens(answer, place),
      });
    },
    onError: (err) => {
      setPassword("");
      setError(problemOf(err)?.detail ?? "That did not work.");
      // Too many wrong passwords lock this screen or end this session (A10): drawn at once.
      void queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });
  // Said of the key this screen names (`madeAt`), never of one made since (D244).
  const kept = useMutation({
    mutationFn: () => api.recoveryKeySaved(madeAt ?? ""),
    onSuccess: onSaid,
    onError: (err) => {
      const refusal = savedRefusal(problemOf(err));
      setError(
        refusal.kind === "replaced" ? ASKED_KEY_REPLACED : refusal.kind === "error" ? refusal.text : null,
      );
      // A newer key, or a session that ended: the screen asks about what is there now.
      void queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  return (
    <JourneyFrame
      step="secure"
      title="Recovery key not saved"
      lead={unsavedKeyLead(madeAt)}
      actions={
        <>
          <JourneyHelp tip={RECOVERY_NOTE} />
          <JourneySignOut />
        </>
      }
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (make.isPending) return;
          if (!password) {
            setError("Enter your password to make a new one.");
            return;
          }
          make.mutate();
        }}
      >
        <Callout tone="warn" compact icon={<Icon.Alert size={14} {...ICON} />}>
          Without it, a lost password locks the vault for good. A new one takes its place, and the
          one before no longer opens this vault.
        </Callout>
        <Field label="Your password" hint="Proves it is you, not whoever found the screen">
          <SecretInput
            autoFocus
            capsHint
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
        <Button variant="primary" size="xl" bar className="mt-2" type="submit" loading={make.isPending}>
          Make a new recovery key
          <Icon.ArrowRight size={16} {...ICON} />
        </Button>
      </form>
      <div className="mt-4 text-center">
        <Button
          variant="link"
          size="sm"
          loading={kept.isPending}
          // Not while a new key is being made: *saved* would be said as that key arrives, of the
          // one it has just replaced.
          disabled={make.isPending}
          onClick={() => {
            setError(null);
            kept.mutate();
          }}
        >
          I saved that one somewhere safe
        </Button>
        <span className="mx-1 text-faint">·</span>
        <Button variant="link" size="sm" disabled={make.isPending || kept.isPending} onClick={onLater}>
          Not now
        </Button>
      </div>
    </JourneyFrame>
  );
}
