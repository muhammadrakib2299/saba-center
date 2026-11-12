/**
 * The live stream's connection, apart from the screen that uses it: open, listen, and come
 * back after a failure — on a slowing clock, and having said that it failed.
 *
 * It lived inside `useLiveEvents` and reopened the stream five seconds after every failure,
 * for ever (review **L1**). A failure is one of two things from here and they look the same:
 * the network blinked, or the server refused — the vault is locked, the session is gone. For
 * the second, the screen's own answer is to re-read the session every thirty seconds and draw
 * the unlock screen, which takes this stream down with it. But that timer does not run while
 * the window is in the background, so a window left open behind another went on asking:
 * on 2026-11-04 the app locked itself at 11:27 UTC and `run.logs` holds 301 `auth.locked`
 * warnings on `/api/v1/events` for the half hour after — a third of the file.
 *
 * Two changes, and both are here so they can be tested without a browser:
 *
 * - **A failure is reported** (`onFailure`). The hook answers by re-reading the session, at
 *   once and in the background too; a locked app then draws its unlock screen and stops
 *   asking altogether.
 * - **The wait doubles**, five seconds to a minute, and starts over once the stream is live.
 *   For the failure that is *not* a refusal — the server is down, or restarting — which the
 *   session cannot explain and nothing but patience mends.
 */

export const FIRST_RETRY_MS = 5_000;
export const LONGEST_RETRY_MS = 60_000;

/** How long to wait before trying again, after `failures` in a row (1 is the first). */
export function retryDelayMs(failures: number): number {
  // Capped before the power is taken: 2 ** 1000 is Infinity, and a timer told to wait
  // Infinity milliseconds fires at once.
  const doublings = Math.min(Math.max(failures, 1) - 1, 10);
  return Math.min(LONGEST_RETRY_MS, FIRST_RETRY_MS * 2 ** doublings);
}

export type StreamState = "off" | "connecting" | "live" | "reconnecting";

/** As much of an `EventSource` as this needs — so a test can stand in for one. */
export type StreamSource = {
  onopen: ((event: Event) => unknown) | null;
  onerror: ((event: Event) => unknown) | null;
  addEventListener(type: string, listener: () => void): void;
  close(): void;
};

export type StreamDeps = {
  connect: () => StreamSource;
  /** The event types to listen for. */
  events: string[];
  onEvent: (type: string) => void;
  onState: (state: StreamState) => void;
  /** The stream was refused, or dropped. Called once per failure, before the wait. */
  onFailure: () => void;
  setTimer: (run: () => void, ms: number) => unknown;
  clearTimer: (timer: unknown) => void;
};

/** Open the stream and keep it open. Returns the function that stops it for good. */
export function followStream(deps: StreamDeps): () => void {
  let source: StreamSource | null = null;
  let timer: unknown;
  let waiting = false;
  let failures = 0;
  let stopped = false;

  const open = () => {
    waiting = false;
    if (stopped) return;
    deps.onState("connecting");
    const current = deps.connect();
    source = current;
    current.onopen = () => {
      failures = 0;
      deps.onState("live");
    };
    for (const type of deps.events) current.addEventListener(type, () => deps.onEvent(type));
    current.onerror = () => {
      // EventSource retries on its own for a network blip; after a refusal (401, 423) it
      // would go on every few seconds for ever. Close it, and come back on our own clock.
      current.close();
      if (source === current) source = null;
      if (stopped || waiting) return;
      failures += 1;
      deps.onState("reconnecting");
      deps.onFailure();
      waiting = true;
      timer = deps.setTimer(open, retryDelayMs(failures));
    };
  };

  open();
  return () => {
    stopped = true;
    if (waiting) deps.clearTimer(timer);
    source?.close();
    source = null;
    deps.onState("off");
  };
}
