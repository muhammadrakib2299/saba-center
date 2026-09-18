/**
 * Clocks that tick every second, and share one timer between them.
 *
 * Asked for by the operator on 2026-09-18, looking at a sale's *Window* reading `16h 4m left`:
 * make it a clock — hours, minutes, seconds — and let the seconds run down where they can be
 * watched. A countdown people watch has to move when the second moves, not when the page's
 * minute ticker happens to come round.
 *
 * **One timer for the whole screen.** A per-cell `setInterval` is twenty timers on twenty rows,
 * drifting apart; a page-level ticker re-renders the whole table every second, sorting and all.
 * `useSecondClock` is neither: one timeout, set for the next whole second, and only the
 * components that ask for the time are re-rendered — the countdown cells, and nothing around
 * them. The timer stops when the last clock leaves the screen.
 *
 * **Whole seconds.** The shared value is floored to the second, so every clock on the page turns
 * over in the same frame and two cells showing the same deadline never disagree by one.
 */

import { useState, useSyncExternalStore } from "react";

import { cx } from "./cx";

const second = () => Math.floor(Date.now() / 1000) * 1000;

let now = second();
let timer: ReturnType<typeof setTimeout> | null = null;
const listeners = new Set<() => void>();

function schedule() {
  // Aimed a few milliseconds past the boundary, so `second()` has certainly moved when it fires.
  timer = setTimeout(
    () => {
      now = second();
      listeners.forEach((listener) => listener());
      schedule();
    },
    1000 - (Date.now() % 1000) + 8,
  );
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  if (timer === null) {
    now = second();
    schedule();
  }
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };
}

/** Milliseconds since the epoch, floored to the second, re-rendering the caller once a second.
 *
 *  While no clock is subscribed there is no timer, so the snapshot is read fresh — still floored,
 *  so two reads inside one second return the same value, which `useSyncExternalStore` needs. */
export function useSecondClock(): number {
  return useSyncExternalStore(
    subscribe,
    () => (timer === null ? second() : now),
    second,
  );
}

/** One character of a clock face. When the digit changes it rolls: the old one drops out of the
 *  bottom of its slot and the new one drops in from the top, the way a countdown's digits turn
 *  over. The slot is one character wide in the mono, so nothing beside it moves.
 *
 *  The outgoing digit leaves the page when its roll ends. Kept, it was invisible and still in
 *  the text — `15:39:154` to anything that read or copied the cell. */
function Slot({ char }: { char: string }) {
  // What is showing, what it replaced, and which turn this is. Updated during render when the
  // digit has moved on — React's own pattern for state that follows a prop — so the roll starts
  // in the same frame as the new digit rather than one render later.
  const [roll, setRoll] = useState({ char, previous: null as string | null, turn: 0 });
  if (roll.char !== char) setRoll({ char, previous: roll.char, turn: roll.turn + 1 });
  const { previous, turn } = roll;
  return (
    <span className="roll-slot">
      {previous !== null && (
        <span
          key={`out-${turn}`}
          className="roll-out"
          onAnimationEnd={() =>
            setRoll((now) => (now.turn === turn ? { ...now, previous: null } : now))
          }
        >
          {previous}
        </span>
      )}
      <span key={`in-${turn}`} className={turn > 0 ? "roll-in" : undefined}>
        {char}
      </span>
    </span>
  );
}

/** Text whose digits roll as they change. Anything that is not a digit stands still. */
export function Rolling({ text, className }: { text: string; className?: string }) {
  return (
    <span className={cx("inline-flex", className)}>
      {[...text].map((char, index) =>
        /\d/.test(char) ? <Slot key={index} char={char} /> : <span key={index}>{char}</span>,
      )}
    </span>
  );
}

/** Hours, minutes and seconds out of a length of time. Days only when there are some. */
export function clockParts(ms: number) {
  const total = Math.max(0, Math.floor(ms / 1000));
  return {
    days: Math.floor(total / 86_400),
    hours: Math.floor((total % 86_400) / 3_600),
    minutes: Math.floor((total % 3_600) / 60),
    seconds: total % 60,
  };
}

const two = (value: number) => String(value).padStart(2, "0");

/**
 * A countdown drawn as a watch face: `15 : 51 : 07`, each pair in a cell of its own, every
 * digit rolling as it turns over. `1d 02:11:09` once there is a day in it.
 *
 * It draws; it does not know what it is counting down to. The words go on the caller — the cell
 * is `aria-hidden`, because a screen reader must not be handed a new number every second.
 */
export function Countdown({
  ms,
  tone = "neutral",
  size = "sm",
  className,
}: {
  ms: number;
  tone?: "neutral" | "warn" | "bad" | "good";
  size?: "sm" | "md";
  className?: string;
}) {
  const { days, hours, minutes, seconds } = clockParts(ms);
  return (
    <span
      aria-hidden
      className={cx(
        "clock",
        size === "md" && "clock-md",
        tone === "warn" && "clock-warn",
        tone === "bad" && "clock-bad",
        tone === "good" && "clock-good",
        className,
      )}
    >
      {days > 0 && (
        <>
          <span className="clock-cell">
            <Rolling text={String(days)} />
          </span>
          <span className="clock-unit">d</span>
        </>
      )}
      <span className="clock-cell">
        <Rolling text={two(hours)} />
      </span>
      <span className="clock-colon">:</span>
      <span className="clock-cell">
        <Rolling text={two(minutes)} />
      </span>
      <span className="clock-colon">:</span>
      <span className="clock-cell clock-seconds">
        <Rolling text={two(seconds)} />
      </span>
    </span>
  );
}
