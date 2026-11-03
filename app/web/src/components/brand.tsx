/**
 * The mark: a flat robot head — helmet, visor, two eyes, antenna — in one colour.
 *
 * Drawn on a 24 × 24 grid with `currentColor`, so it takes the colour of the text around it
 * (the rail's accent, the gate's ink). The visor is cut out in the surface colour. No gradient,
 * no glow, no animation: the mark is a signature, not a show. `public/favicon.svg` and
 * `public/saba_logo.svg` repeat these shapes by hand, because a file cannot read a token.
 */

import { cx } from "./cx";

/** The shapes, shared by the component and (by hand) the two public SVG files. */
export const BRAND_SHAPES = {
  antennaStem: { x: 11.25, y: 3, width: 1.5, height: 3.5, rx: 0.75 },
  antennaTip: { cx: 12, cy: 2.75, r: 1.75 },
  helmet: { x: 3, y: 6, width: 18, height: 15, rx: 4.5 },
  earLeft: { x: 1, y: 11, width: 2.5, height: 5, rx: 1.25 },
  earRight: { x: 20.5, y: 11, width: 2.5, height: 5, rx: 1.25 },
  visor: { x: 6, y: 10, width: 12, height: 7.5, rx: 3.75 },
  eyeLeft: { cx: 9.5, cy: 13.75, r: 1.6 },
  eyeRight: { cx: 14.5, cy: 13.75, r: 1.6 },
} as const;

export function BrandMark({ size = 24, className }: { size?: number; className?: string }) {
  const s = BRAND_SHAPES;
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      aria-hidden="true"
      focusable="false"
      className={cx("shrink-0 text-accent", className)}
    >
      <rect {...s.antennaStem} fill="currentColor" />
      <circle {...s.antennaTip} fill="currentColor" />
      <rect {...s.earLeft} fill="currentColor" />
      <rect {...s.earRight} fill="currentColor" />
      <rect {...s.helmet} fill="currentColor" />
      <rect {...s.visor} fill="var(--c-surface)" />
      <circle {...s.eyeLeft} fill="currentColor" />
      <circle {...s.eyeRight} fill="currentColor" />
    </svg>
  );
}
