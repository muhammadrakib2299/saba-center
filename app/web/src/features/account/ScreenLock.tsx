/**
 * The screen lock: a curtain over your own session, and the PIN that draws it back (**D80**).
 *
 * Not the vault lock, and the difference is the whole design. The vault lock drops the data
 * key and ends *everyone's* session — the security boundary, and a heavy thing to do to other
 * people. This covers **this** screen while its owner is away from the desk: the process keeps
 * its key, the worker keeps running, the browser in the next window never notices, and a short
 * PIN is enough to come back because a short PIN is opening nothing at rest.
 *
 * **The lock is on the server, on the session.** A PIN held in `localStorage` is defeated by
 * F5 and by devtools, which makes the whole thing theatre; the server marks this session
 * locked and refuses every route but the three that undo it. So the curtain survives a reload,
 * a second tab, and a cleared cache.
 *
 * **And the shell unmounts behind it.** The overlay is not laid over a live application: the
 * `Gate` draws this *instead of* the shell, so nothing of the session's data is left in the
 * DOM to be read over a shoulder or dumped from a console, and the polls and the live stream
 * stop on their own. The URL survives — every page here is addressed by one — so unlocking
 * lands where it left off.
 */

import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { BrandMark } from "../../components/brand";
import {
  Button,
  Field,
  Kbd,
  Modal,
  Panel,
  Pill,
  SecretInput,
  SkeletonText,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";

/** Five digits, chosen by the operator. One length, so the field is either full or not. */
const PIN_LENGTH = 5;

/**
 * Where the address bar goes while the curtain is drawn.
 *
 * The page you were on stays in memory and you land back on it, but it does **not** stay in
 * the address bar: `…/inventory?availability=sellable` over a locked screen both contradicts
 * what is on the screen and tells anyone walking past what you were doing. No route answers
 * this path — the gate draws the lock whatever the path is, and the shell's catch-all sends
 * a stray `/locked` to the dashboard once there is a shell again.
 */
const LOCKED_PATH = "/locked";

/**
 * Where the page you were on is kept while the curtain is drawn.
 *
 * `sessionStorage` rather than a ref, because this component is remounted whenever the gate
 * re-decides which face to draw, and a ref that survives none of that sent every unlock to
 * the dashboard. Per tab, gone when the tab closes, and it holds a path and nothing else —
 * the reason the address bar was cleared is that a locked screen is *read over a shoulder*,
 * which storage is not.
 */
const RETURN_KEY = "tgsell.locked.from";

function rememberReturn(path: string): void {
  try {
    sessionStorage.setItem(RETURN_KEY, path);
  } catch {
    // A forgotten page means landing on the dashboard. Not worth failing a lock over.
  }
}

function takeReturn(): string | null {
  try {
    const path = sessionStorage.getItem(RETURN_KEY);
    sessionStorage.removeItem(RETURN_KEY);
    return path;
  } catch {
    return null;
  }
}

/**
 * Put the shell back on the page the curtain came down over. Called by the shell itself.
 *
 * Not by the lock screen on its way out, which is where this started: the shell's catch-all
 * route sees `/locked`, is not a route, and sends it to the dashboard — and because a child's
 * effect runs before its parent's, that redirect landed *after* the lock screen's and won.
 * The shell is the last effect in the tree, so from here it wins instead.
 */
export function useReturnAfterUnlock(): void {
  const navigate = useNavigate();
  useEffect(() => {
    const back = takeReturn();
    if (back) navigate(back, { replace: true });
    // Once, when the shell comes back. Anything later is the operator navigating.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}

/**
 * A PIN field that masks with asterisks.
 *
 * `type="password"` draws whatever dot the browser fancies and there is no way to ask it for
 * an asterisk — `-webkit-text-security` offers disc, circle and square and nothing else. So
 * the field holds the mask and the digits live in React state beside it: whatever comes back
 * that is *not* an asterisk is what was just typed, and the asterisks that survived say how
 * much of the old value to keep. Editing in the middle of five characters degrades to
 * trimming the end, which at this length nobody will ever notice.
 */
export function PinInput({
  value,
  onChange,
  className,
  ...props
}: Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "onChange" | "type"> & {
  value: string;
  onChange: (next: string) => void;
}) {
  return (
    <input
      {...props}
      type="text"
      inputMode="numeric"
      autoComplete="off"
      spellCheck={false}
      maxLength={PIN_LENGTH}
      value={"*".repeat(value.length)}
      onChange={(event) => {
        const shown = event.target.value;
        // The asterisks that survived say how many old digits to keep; anything else in the
        // box is what was just typed.
        const kept = shown.replace(/[^*]/g, "").length;
        const typed = shown.replace(/\*/g, "").replace(/\D/g, "");
        onChange((value.slice(0, kept) + typed).slice(0, PIN_LENGTH));
      }}
      className={className}
    />
  );
}

/* =================================================================== the curtain */

export function ScreenLockScreen() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const [pin, setPin] = useState("");
  const [password, setPassword] = useState("");
  // The way back when the PIN is gone. Not a weaker door — anyone holding the password can
  // open a session of their own at the sign-in form — and from §217 a sign-in *ends* on this
  // screen, so "sign out and try again" would be a loop rather than an escape.
  const [usePassword, setUsePassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date());
  /** True while a submission is in flight: the fifth digit submits on its own, and an Enter
   *  straight after it must not send the same PIN again and burn a second of the five tries. */
  const autoSubmitting = useRef(false);

  // Remember the page, hide it from the address bar, and go back to it on the way out.
  useEffect(() => {
    if (location.pathname !== LOCKED_PATH) {
      rememberReturn(location.pathname + location.search);
      navigate(LOCKED_PATH, { replace: true });
    }
    // Once, on the way in. Later renders must not re-read a path this effect just replaced.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A clock, because the first thing anyone wants from a locked screen is how long they have
  // been away from it. One tick a second and nothing else moves.
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);

  const unlock = useMutation({
    mutationFn: (secret: { pin: string } | { password: string }) => api.unlockScreen(secret),
    onSettled: () => {
      autoSubmitting.current = false;
    },
    onSuccess: (result) => {
      setError(null);
      setPin("");
      setPassword("");
      // Where to land is the shell's own business (`useReturnAfterUnlock`): its catch-all
      // route would overrule anything decided here.
      // The answer *is* the session, so seed it rather than asking again: the shell is
      // waiting on this one query and a second round trip is a second of black screen.
      queryClient.setQueryData(["session"], result);
      queryClient.invalidateQueries();
    },
    onError: (err) => {
      setPin("");
      setPassword("");
      setError(problemOf(err)?.detail ?? "That did not unlock it");
    },
  });

  const signOut = useMutation({
    mutationFn: api.logout,
    onSuccess: (result) => {
      // `clear()` and then `invalidateQueries()` meant a refetch of /session before the
      // sign-in form could draw — a visible wait on a button whose whole job is to get out
      // of the way. The logout answer is the new session state; seed it and the form is
      // there in the same frame.
      takeReturn();
      navigate("/", { replace: true });
      queryClient.clear();
      queryClient.setQueryData(["session"], result);
    },
  });

  const ready = usePassword ? password.length > 0 : pin.length === PIN_LENGTH;

  return (
    <div className="flex h-full flex-col items-center justify-center p-4 sm:p-6 bg-app select-none overflow-y-auto">
      <div className="w-full max-w-[360px] flex flex-col items-center my-auto">
        {/* Security Status & Brand Mark */}
        <div className="flex flex-col items-center text-center mb-5">
          <BrandMark size={50} className="mb-3" />
          <Pill value="locked" kind="plain" tone="neutral" />
        </div>

        {/* Clock Display */}
        <div className="text-center mb-6">
          <p className="font-mono text-5xl font-semibold leading-none text-ink tabular-nums">
            {now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
          </p>
          <p className="mt-2 text-sm text-muted">
            {now.toLocaleDateString([], { weekday: "long", day: "numeric", month: "short" })}
          </p>
        </div>

        {/* Unlock Card */}
        <div className="w-full rounded-float border border-line bg-surface p-6 shadow-pop">
          <form
            className="w-full flex flex-col items-center"
            onSubmit={(event) => {
              event.preventDefault();
              // The fifth digit submits on its own below; Enter straight after it used to
              // send the same PIN again and burn a second of the five attempts.
              if (ready && !autoSubmitting.current) {
                autoSubmitting.current = true;
                unlock.mutate(usePassword ? { password } : { pin });
              }
            }}
          >
            {usePassword ? (
              <div className="w-full">
                <Field label="Password">
                  <input
                    autoFocus
                    type="password"
                    autoComplete="current-password"
                    placeholder="Your password"
                    value={password}
                    onChange={(event) => {
                      setError(null);
                      setPassword(event.target.value);
                    }}
                    className={cx(
                      inputClass,
                      "h-10 border-line bg-sunken text-center text-md",
                      "text-ink placeholder:text-muted focus:border-accent focus:shadow-none w-full",
                    )}
                  />
                </Field>
              </div>
            ) : (
              <div className="w-full flex flex-col items-center gap-3">
                <div className="relative w-full flex justify-center py-1">
                  {/* Visual 5-PIN bubbles */}
                  <div className="flex items-center gap-2.5">
                    {Array.from({ length: PIN_LENGTH }).map((_, idx) => {
                      const filled = idx < pin.length;
                      const active = idx === pin.length;
                      return (
                        <div
                          key={idx}
                          className={cx(
                            "h-12 w-10 rounded-control border flex items-center justify-center transition-colors duration-150",
                            filled
                              ? "border-accent bg-accent-soft"
                              : active
                                ? "border-accent ring-2 ring-accent-soft bg-surface"
                                : "border-line bg-sunken",
                          )}
                        >
                          {filled ? (
                            <span className="h-3.5 w-3.5 rounded-full bg-accent" />
                          ) : (
                            <span className="h-2 w-2 rounded-full bg-line" />
                          )}
                        </div>
                      );
                    })}
                  </div>
                  {/* Real transparent input capturing keyboard/numpad */}
                  <input
                    autoFocus
                    type="text"
                    inputMode="numeric"
                    autoComplete="off"
                    maxLength={PIN_LENGTH}
                    value={pin}
                    onChange={(event) => {
                      setError(null);
                      const next = event.target.value.replace(/\D/g, "").slice(0, PIN_LENGTH);
                      setPin(next);
                      if (next.length === PIN_LENGTH && !autoSubmitting.current) {
                        autoSubmitting.current = true;
                        unlock.mutate({ pin: next });
                      }
                    }}
                    className="absolute inset-0 opacity-0 cursor-pointer w-full h-full"
                    aria-label="PIN"
                  />
                </div>
                <p className="text-xs text-muted">Your 5-digit PIN</p>
              </div>
            )}

            {error && (
              <p
                role="alert"
                className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-control bg-bad-soft px-3 py-1.5 text-center text-xs text-bad"
              >
                <Icon.Alert size={12} {...ICON} className="shrink-0" />
                {error}
              </p>
            )}

            <Button
              variant="primary"
              size="lg"
              className="mt-4 w-full"
              type="submit"
              loading={unlock.isPending}
              disabled={!ready}
            >
              Unlock
            </Button>

            <Button
              type="button"
              size="sm"
              variant="link"
              className="mt-3"
              onClick={() => {
                setError(null);
                setPin("");
                setPassword("");
                setUsePassword((current) => !current);
              }}
            >
              {usePassword ? "Use the PIN" : "Use the password"}
            </Button>
          </form>
        </div>

        {/* Sign out link */}
        <Button size="sm" variant="ghost" className="mt-4" loading={signOut.isPending} onClick={() => signOut.mutate()}>
          <Icon.LogOut {...ICON} />
          Sign out
        </Button>
      </div>
    </div>
  );
}

/* ============================================================== choosing the PIN */

/**
 * Set, change, or give up the PIN.
 *
 * The account password is asked for the same reason enrolling a second factor asks for it: a
 * session found unattended must not be able to mint the secret that guards it.
 */
export function ScreenPinDialog({
  mode,
  onClose,
  onDone,
}: {
  mode: "set" | "change" | "clear";
  onClose: () => void;
  /** Called after the server agrees. The rail uses it to lock the moment a PIN exists. */
  onDone?: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [password, setPassword] = useState("");
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const clearing = mode === "clear";

  const save = useMutation({
    mutationFn: () =>
      clearing ? api.clearScreenPin(password) : api.setScreenPin(password, pin),
    onSuccess: () => {
      toast.success(clearing ? "PIN removed" : mode === "change" ? "PIN changed" : "PIN set", clearing ? undefined : "Ctrl+Shift+L locks the screen");
      queryClient.invalidateQueries();
      onClose();
      onDone?.();
    },
    onError: (err) => setError(problemOf(err)?.detail ?? "That did not save"),
  });

  const mismatch = again.length > 0 && again !== pin;
  const ready = clearing
    ? password.length > 0
    : password.length > 0 && pin.length === PIN_LENGTH && again === pin;

  return (
    <Modal
      width="sm"
      title={
        { set: "Set a screen-lock PIN", change: "Change your PIN", clear: "Remove your PIN" }[mode]
      }
      icon={<Icon.Lock size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant={clearing ? "danger" : "primary"}
            loading={save.isPending}
            disabled={!ready}
            onClick={() => save.mutate()}
          >
            {clearing ? "Remove it" : mode === "change" ? "Change it" : "Set it"}
          </Button>
        </>
      }
    >
      <p className="mb-4 text-base text-muted">
        {clearing
          ? "The screen lock goes, and a screen of yours locked now is let back in"
          : "Covers this screen while you are away; five wrong tries end the session"}
      </p>

      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) save.mutate();
        }}
      >
        {!clearing && (
          <>
            <Field
              label="New PIN"
              hint={`${PIN_LENGTH} digits, not one repeated and not a run`}
            >
              <PinInput
                autoFocus
                className={cx(inputClass, "h-9 text-center font-mono text-lg tracking-widest")}
                value={pin}
                onChange={(next) => {
                  setError(null);
                  setPin(next);
                }}
              />
            </Field>
            <Field label="PIN, again" error={mismatch ? "These do not match" : null}>
              <PinInput
                className={cx(inputClass, "h-9 text-center font-mono text-lg tracking-widest")}
                value={again}
                onChange={setAgain}
              />
            </Field>
          </>
        )}
        <Field label="Your password" hint="Proves it is you, not whoever found the screen">
          <SecretInput
            autoFocus={clearing}
            capsHint
            autoComplete="current-password"
            value={password}
            onChange={(next) => {
              setError(null);
              setPassword(next);
            }}
          />
        </Field>
        {error && (
          <p className="flex items-start gap-2 rounded-control bg-bad-soft px-2.5 py-2 text-sm text-bad">
            <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
            {error}
          </p>
        )}
      </form>
    </Modal>
  );
}


/* ============================================================ the account page card */

/**
 * *My account → Security*: whether there is a PIN, and the two buttons that change it.
 *
 * Deliberately beside the second factor rather than under the vault's settings: this is a
 * property of **the person**, like their password and their authenticator, and it protects
 * their screen rather than the machine's store.
 */
export function ScreenLockCard() {
  const status = useQuery({ queryKey: ["screen-pin"], queryFn: api.screenPin });
  const [dialog, setDialog] = useState<null | "set" | "change" | "clear">(null);
  const set = status.data?.pin_set ?? false;

  return (
    <Panel
      title="Screen lock"
      icon={<Icon.Lock size={13} {...ICON} />}
      actions={
        status.isLoading ? null : set ? (
          <Pill value="PIN set" kind="plain" tone="good" dot />
        ) : (
          <Pill value="No PIN" kind="plain" tone="neutral" dot />
        )
      }
    >
      {status.isLoading ? (
        <SkeletonText lines={3} />
      ) : (
        <>
          <p className="text-base text-muted">
            Covers this screen while you are away: the padlock in the rail, or <Kbd>Ctrl</Kbd> <Kbd>Shift</Kbd>{" "}
            <Kbd>L</Kbd>
          </p>
          {set && status.data?.pin_set_at && (
            <p className="mt-2 text-sm text-faint">
              Set {new Date(status.data.pin_set_at).toLocaleDateString()}
            </p>
          )}
          <div className="mt-4 flex flex-wrap gap-2">
            {set ? (
              <>
                <Button onClick={() => setDialog("change")}>Change PIN</Button>
                <Button variant="ghost" onClick={() => setDialog("clear")}>
                  Remove it
                </Button>
              </>
            ) : (
              <Button variant="primary" onClick={() => setDialog("set")}>
                Set a PIN
              </Button>
            )}
          </div>
        </>
      )}
      {dialog && <ScreenPinDialog mode={dialog} onClose={() => setDialog(null)} />}
    </Panel>
  );
}
