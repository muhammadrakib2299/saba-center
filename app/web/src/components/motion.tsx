/**
 * The one place the app reaches for anime.js (v4), so motion has a single policy.
 *
 * Rules, in order of weight:
 *  - **Nothing moves for someone who asked their machine to stop moving things.**
 *    `prefers-reduced-motion` is read at the moment a figure changes, and the figure then
 *    simply changes, exactly as it did before this file existed.
 *  - **Motion reports a change; it never invents one.** A figure is drawn as the server
 *    sent it on first paint and after every animation; what moves is the half-second between
 *    one true value and the next, so an operator watching the dashboard sees *which* tile
 *    changed rather than reading five tiles twice.
 *  - Short, eased out, cancelled on unmount. A tile that is gone has nothing to count.
 */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { animate, utils } from "animejs";

function reducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * A number that counts from the value it showed to the value it was given.
 *
 * `value` is the server's figure — integer cents, a count — and `format` is how the screen
 * has always spelled it (`money`, `String`). Null or undefined draws `empty`, with no
 * motion: a figure that is not known yet is not zero.
 */
export function AnimatedNumber({
  value,
  format = (n: number) => String(Math.round(n)),
  duration = 650,
  empty = "—",
}: {
  value: number | null | undefined;
  format?: (value: number) => string;
  /** Milliseconds. Long enough to be seen, short enough that the next poll never overlaps. */
  duration?: number;
  empty?: ReactNode;
}) {
  const target = typeof value === "number" && Number.isFinite(value) ? value : null;
  const [shown, setShown] = useState<number | null>(target);
  const last = useRef<number | null>(target);

  useEffect(() => {
    const from = last.current;
    last.current = target;
    if (target === null || from === null || from === target || reducedMotion()) {
      setShown(target);
      return;
    }
    const counter = { v: from };
    const run = animate(counter, {
      v: target,
      duration,
      ease: "outCubic",
      modifier: utils.round(0),
      onUpdate: () => setShown(counter.v),
      onComplete: () => setShown(target),
    });
    return () => {
      run.cancel();
    };
  }, [target, duration]);

  if (shown === null) return <>{empty}</>;
  return <>{format(shown)}</>;
}
