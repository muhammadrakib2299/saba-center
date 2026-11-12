import { test } from "node:test";
import assert from "node:assert/strict";

import { FIRST_RETRY_MS, LONGEST_RETRY_MS, followStream, retryDelayMs } from "./liveStream.ts";

/* The live stream after a refusal (review L1). It was reopened five seconds after every
   failure, for ever: on 2026-11-04 the app locked itself at 11:27 and `run.logs` holds 301
   `auth.locked` warnings on `/api/v1/events` for the half hour after it — a third of the file —
   because the window was in the background, where the screen's own 30-second look at the
   session does not run. So: a failure asks for the session to be read again, which is what
   takes the screen down and the stream with it; and the wait doubles, up to a minute. */

function rig() {
  const sources = [];
  const timers = [];
  const seen = { states: [], failures: 0, events: [] };
  const stop = followStream({
    connect: () => {
      const source = {
        onopen: null,
        onerror: null,
        listeners: new Map(),
        closed: false,
        addEventListener(type, listener) {
          this.listeners.set(type, listener);
        },
        close() {
          this.closed = true;
        },
      };
      sources.push(source);
      return source;
    },
    events: ["price.updated", "sale.recorded"],
    onEvent: (type) => seen.events.push(type),
    onState: (state) => seen.states.push(state),
    onFailure: () => {
      seen.failures += 1;
    },
    setTimer: (run, ms) => {
      const timer = { run, ms, cancelled: false };
      timers.push(timer);
      return timer;
    },
    clearTimer: (timer) => {
      timer.cancelled = true;
    },
  });
  /** The newest connection is refused; returns how long the stream then waits. */
  const refuse = () => {
    sources.at(-1).onerror();
    return timers.at(-1).ms;
  };
  /** The wait is over. */
  const wake = () => timers.at(-1).run();
  return { sources, timers, seen, stop, refuse, wake };
}

test("the wait doubles from five seconds to a minute, and stays there", () => {
  assert.deepEqual(
    [1, 2, 3, 4, 5, 6, 40].map(retryDelayMs),
    [5_000, 10_000, 20_000, 40_000, 60_000, 60_000, 60_000],
  );
  assert.equal(retryDelayMs(1), FIRST_RETRY_MS);
  assert.equal(retryDelayMs(1_000), LONGEST_RETRY_MS, "a long outage must not overflow into no wait");
});

test("a refused stream is retried on a slowing clock, not every five seconds", () => {
  const { refuse, wake, sources } = rig();
  const waits = [];
  for (let i = 0; i < 6; i += 1) {
    waits.push(refuse());
    wake();
  }
  assert.deepEqual(waits, [5_000, 10_000, 20_000, 40_000, 60_000, 60_000]);
  assert.equal(sources.length, 7, "one connection per try, and no more");
});

test("every failure asks for the session to be read again", () => {
  // What takes the screen down when the app has locked itself: the gate draws the unlock
  // screen, the shell goes, and the stream stops with it — in a background window too.
  const { refuse, wake, seen } = rig();
  refuse();
  assert.equal(seen.failures, 1, "the first refusal did not ask");
  wake();
  refuse();
  assert.equal(seen.failures, 2);
});

test("a refused connection is closed, so the browser does not retry it by itself", () => {
  const { refuse, sources } = rig();
  refuse();
  assert.equal(sources[0].closed, true);
});

test("once the stream is live again the clock starts over", () => {
  const { refuse, wake, sources, seen } = rig();
  refuse();
  wake();
  refuse();
  wake();
  sources.at(-1).onopen();
  assert.equal(seen.states.at(-1), "live");
  assert.equal(refuse(), 5_000, "a blip after an hour of health waited as long as the outage before it");
});

test("the states are the ones the dot beside the heading draws", () => {
  const { refuse, wake, sources, seen, stop } = rig();
  sources[0].onopen();
  refuse();
  wake();
  stop();
  assert.deepEqual(seen.states, ["connecting", "live", "reconnecting", "connecting", "off"]);
});

test("an event names what went stale", () => {
  const { sources, seen } = rig();
  sources[0].listeners.get("sale.recorded")();
  assert.deepEqual(seen.events, ["sale.recorded"]);
  assert.deepEqual([...sources[0].listeners.keys()], ["price.updated", "sale.recorded"]);
});

test("stopping cancels the wait and closes the connection", () => {
  const { refuse, wake, sources, timers, stop } = rig();
  refuse();
  stop();
  assert.equal(timers.at(-1).cancelled, true);
  wake(); // a timer that fires anyway must not open a connection
  assert.equal(sources.length, 1, "it reconnected after it was stopped");

  const live = rig();
  live.stop();
  assert.equal(live.sources[0].closed, true);
  live.sources[0].onerror(); // an error from a closed source is not a reason to come back
  assert.equal(live.timers.length, 0);
});
