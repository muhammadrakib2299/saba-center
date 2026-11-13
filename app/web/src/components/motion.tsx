/**
 * Saba Center's own motion — loading and welcome — made from the brand's four squares.
 *
 * Worked out from anime.js's vocabulary (2026-11-13, the operator: *"create our own animations or
 * moves for loading purpose and also welcome"*): a staggered wave across a grid, a spring that
 * overshoots and settles, letters that arrive one after another, a line that draws itself. Kept
 * to the brand: the mark's squares, the accent and the ink, square corners, no gradient. CSS only
 * (`styles.css`, *the mark moves*), so nothing is added to the bundle, and the reduced-motion rule
 * stops all of it — a person who asked for stillness sees the mark and the words, still.
 */

import { cx } from "./cx";
import { BRAND_NAME } from "./brand";

/** The four squares, sized: two accent on the diagonal, two ink. */
function Squares({ size, className }: { size: number; className: string }) {
  const square = Math.round(size * 0.42);
  const gap = size - square * 2;
  return (
    <span
      aria-hidden="true"
      className={cx("grid shrink-0", className)}
      style={{ gridTemplateColumns: `${square}px ${square}px`, gap, width: size, height: size }}
    >
      <span className="bg-accent" />
      <span className="bg-current" />
      <span className="bg-current" />
      <span className="bg-accent" />
    </span>
  );
}

/** Waiting: the squares take turns, clockwise. For a whole screen, a page, a panel. */
export function MarkLoader({ size = 24, className }: { size?: number; className?: string }) {
  return <Squares size={size} className={cx("mark-wave text-ink", className)} />;
}

/** A screen that is waiting on something: the loader and one word under it. */
export function LoadingScreen({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" className="flex h-full flex-col items-center justify-center gap-4 bg-app">
      <MarkLoader size={32} />
      <span className="text-sm text-muted">{label}</span>
    </div>
  );
}

/* The welcome plays once per opening of the app, not on every screen that draws the brand. */
let welcomed = false;

/** The brand arriving: the squares assemble with a spring, then the name rises letter by
 *  letter. Plays the first time it is drawn after the app opens; after that it is the still
 *  brand, so moving between steps does not replay it. */
export function BrandIntro({ size = 19, className }: { size?: number; className?: string }) {
  const play = !welcomed;
  welcomed = true;
  return (
    <span
      aria-label={BRAND_NAME}
      className={cx("inline-flex select-none items-center gap-2.5 whitespace-nowrap", className)}
    >
      <Squares size={size} className={play ? "mark-assemble" : ""} />
      <span aria-hidden="true" className="font-display font-extrabold tracking-tight">
        {play
          ? [...BRAND_NAME].map((letter, index) => (
              <span key={index} className="letter-rise" style={{ ["--i" as string]: index }}>
                {letter}
              </span>
            ))
          : BRAND_NAME}
      </span>
    </span>
  );
}

/** Done: a tick that draws itself inside a square — for the end of setup, a step completed. */
export function DrawCheck({ size = 56, className }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 56 56"
      aria-hidden="true"
      focusable="false"
      className={cx("shrink-0 text-accent", className)}
    >
      <rect
        x="2"
        y="2"
        width="52"
        height="52"
        fill="none"
        stroke="currentColor"
        strokeWidth="3"
        strokeDasharray="208"
        strokeDashoffset="208"
        className="draw"
      />
      <path
        d="M16 29 L25 38 L41 19"
        fill="none"
        stroke="currentColor"
        strokeWidth="4"
        strokeLinecap="square"
        strokeDasharray="42"
        strokeDashoffset="42"
        className="draw"
        style={{ animationDelay: "450ms" }}
      />
    </svg>
  );
}
