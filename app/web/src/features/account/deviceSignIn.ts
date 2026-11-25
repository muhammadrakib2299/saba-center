/**
 * *Sign in with Saba MoBeLa* (D210): waiting for the browser, and what its answer says.
 *
 * Pure and free of React, so the node tests hold it. The gate starts the sign-in
 * (`api.deviceStart`), sends the person to the system browser, and then asks this app's server
 * every moment or so whether the browser has finished (`pollUntilSettled`). Erasable TypeScript
 * only: the tests run this file through Node's type stripping.
 */

import { signinNotice } from "./gateFace.ts";

export const POLL_INTERVAL_MS = 1500;
export const POLL_TIMEOUT_MS = 15 * 60 * 1000;

export type DeviceStatus = {
  status: "waiting" | "completed" | "failed" | "unknown";
  reason: string | null;
};

export type Settled = {
  outcome: "completed" | "failed" | "timeout" | "cancelled";
  reason: string | null;
};

function sleepFor(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal?.aborted) return resolve();
    const done = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal?.addEventListener("abort", done);
  });
}

/**
 * Ask until the browser's answer is in: `completed`, `failed` (with the gate's word for why),
 * `timeout` once `timeoutMs` has gone, or `cancelled` when `signal` aborts. A sign-in the
 * server no longer knows (`unknown`) is one that ran out: it settles `failed` as `expired`.
 */
export async function pollUntilSettled(
  status: (state: string) => Promise<DeviceStatus>,
  state: string,
  opts: {
    intervalMs: number;
    timeoutMs: number;
    signal?: AbortSignal;
    sleep?: (ms: number) => Promise<void>;
    now?: () => number;
  },
): Promise<Settled> {
  const now = opts.now ?? Date.now;
  const sleep = opts.sleep ?? ((ms: number) => sleepFor(ms, opts.signal));
  const started = now();
  for (;;) {
    if (opts.signal?.aborted) return { outcome: "cancelled", reason: null };
    const answer = await status(state);
    if (opts.signal?.aborted) return { outcome: "cancelled", reason: null };
    if (answer.status === "completed") return { outcome: "completed", reason: null };
    if (answer.status === "failed") return { outcome: "failed", reason: answer.reason };
    if (answer.status === "unknown") return { outcome: "failed", reason: "expired" };
    if (now() - started >= opts.timeoutMs) return { outcome: "timeout", reason: null };
    await sleep(opts.intervalMs);
  }
}

const PLAIN = "Sign-in did not finish. Try again, or use your password.";

const OWN: Record<string, string> = {
  // The website sends `access_denied` for the person's own *Deny* and for an account that is not
  // switched on alike (the sign-in review's SI8): it says both, rather than blame the click.
  denied: "Sign-in was declined in the browser, or this account is not switched on for Saba Center.",
  password_first: "The first sign-in on this PC uses your password.",
  unreachable: "Saba MoBeLa could not be reached — check the connection, or use your password.",
  expired: "That sign-in timed out. Try again.",
  // The sign-in review's SI5: the person clicked Allow, and the website refused this PC's key for
  // good. The server has made a new one; a new computer signs in on the form (D210).
  revoked:
    "This PC's access to Saba Center was revoked on sabamobela.com, so it has been set up as a new computer. Sign in with your password and code to register it.",
};

// The gate's other words, already said in words by the hand-off (`signinNotice`).
const FROM_THE_HANDOFF = new Set([
  "busy",
  "suspended",
  "wait",
  "new_installation",
  "vault_shut",
  "switched_off",
  "unknown_app",
]);

/** A failure word (the gate's closed list, `auth.HANDOFF_REASONS`) as a sentence. Own keys
 *  only: nothing that is not on the list is ever shown as it came. */
export function deviceSignInMessage(reason: string | null): string {
  if (!reason) return PLAIN;
  if (Object.hasOwn(OWN, reason)) return OWN[reason];
  if (FROM_THE_HANDOFF.has(reason)) return signinNotice(reason)?.text ?? PLAIN;
  return PLAIN;
}

export type DeviceSteps<S> = {
  start: () => Promise<{ state: string; authorize_url: string }>;
  open: (url: string) => void;
  status: (state: string) => Promise<DeviceStatus>;
  claim: (state: string) => Promise<S>;
  /** Ends a session the claim made after the person had already left. */
  signOut: () => Promise<unknown>;
  /** Tells the server this window gave up on the sign-in (D218), so a late *Allow* in the
   *  browser opens nothing. Best effort: the server's own sweep ends it otherwise. */
  cancel: (state: string) => Promise<unknown>;
  onWaiting: () => void;
  /** The poll said completed: one request is left, and it cannot be cancelled. */
  onClaiming: () => void;
};

export type DeviceRun<S> =
  | { outcome: "signed-in"; session: S }
  | { outcome: "failed" | "timeout"; reason: string | null }
  | { outcome: "cancelled" }
  | { outcome: "error"; stage: "start" | "poll" | "claim"; error: unknown };

/**
 * The whole browser sign-in, in order, and never leaving anybody signed in who left: nothing is
 * opened or polled once `signal` has aborted, no claim is made after it, and a session a claim
 * made after it is ended again (the claim's answer sets the session cookie).
 */
export async function runDeviceSignIn<S>(
  steps: DeviceSteps<S>,
  opts: { intervalMs: number; timeoutMs: number; signal: AbortSignal; sleep?: (ms: number) => Promise<void>; now?: () => number },
): Promise<DeviceRun<S>> {
  const { signal } = opts;
  let started: { state: string; authorize_url: string };
  try {
    started = await steps.start();
  } catch (error) {
    return signal.aborted ? { outcome: "cancelled" } : { outcome: "error", stage: "start", error };
  }
  if (signal.aborted) return { outcome: "cancelled" };
  steps.open(started.authorize_url);
  steps.onWaiting();
  let settled: Settled;
  const giveUp = async () => {
    try {
      await steps.cancel(started.state);
    } catch {
      // The server's own sweep ends it.
    }
  };
  try {
    settled = await pollUntilSettled(steps.status, started.state, opts);
  } catch (error) {
    await giveUp();
    return signal.aborted ? { outcome: "cancelled" } : { outcome: "error", stage: "poll", error };
  }
  if (settled.outcome === "cancelled" || signal.aborted) {
    await giveUp();
    return { outcome: "cancelled" };
  }
  if (settled.outcome === "timeout") {
    await giveUp();
    return { outcome: settled.outcome, reason: settled.reason };
  }
  if (settled.outcome === "failed") {
    return { outcome: settled.outcome, reason: settled.reason };
  }
  steps.onClaiming();
  let session: S;
  try {
    session = await steps.claim(started.state);
  } catch (error) {
    return { outcome: "error", stage: "claim", error };
  }
  if (signal.aborted) {
    try {
      await steps.signOut();
    } catch {
      // Nothing more can be done from here; the server's own sweep ends it.
    }
    return { outcome: "cancelled" };
  }
  return { outcome: "signed-in", session };
}
