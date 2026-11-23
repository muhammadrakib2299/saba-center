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
  denied: "Sign-in was declined in the browser.",
  password_first: "The first sign-in on this PC uses your password.",
  unreachable: "Saba MoBeLa could not be reached — check the connection, or use your password.",
  expired: "That sign-in timed out. Try again.",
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
