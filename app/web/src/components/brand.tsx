/**
 * The brand, shared with sabamobela.com (2026-11-13): the four-square mark — two accent, two
 * ink, on the diagonal — and the name in the display face.
 *
 * The mark is drawn with the tokens, so it takes the accent and ink of whatever theme and
 * surface it sits on (the rail's, the gate's). `public/favicon.svg` repeats the four squares by
 * hand, because a file cannot read a token. Until this date the app was *TG Sell Automations*
 * with a robot head for a mark; the operator renamed it and chose the website's mark so the two
 * read as one company.
 */

import { cx } from "./cx";

export const BRAND_NAME = "Saba Center";

/** The four squares: 2 × 2, a gap of a third of a square, accent top-left and bottom-right. */
export function BrandMark({ size = 19, className }: { size?: number; className?: string }) {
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

/** Mark and name together. `compact` is the mark alone, for the collapsed rail. */
export function BrandWord({
  compact = false,
  size = 19,
  className,
}: {
  compact?: boolean;
  /** The mark's side; the name is set at about the same height. */
  size?: number;
  className?: string;
}) {
  return (
    <span
      aria-label={BRAND_NAME}
      className={cx("inline-flex select-none items-center gap-2.5 whitespace-nowrap", className)}
    >
      <BrandMark size={size} />
      {!compact && <span className="font-display font-extrabold tracking-tight">{BRAND_NAME}</span>}
    </span>
  );
}
