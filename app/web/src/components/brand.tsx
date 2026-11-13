/**
 * The brand, for now: the name itself, "Saba Center", set in the interface's own type.
 *
 * Until 2026-11-13 the app was *TG Sell Automations* and its mark was a flat robot head. The
 * operator renamed it and asked for the full name as the logo until a drawn one exists — so
 * there is no image here, only text that takes the colour of whatever surrounds it (the rail's
 * ink, the gate's ink). `public/favicon.svg` still draws the old robot, because a browser tab
 * and a taskbar need a picture and text does not fit there; it goes when a real logo arrives.
 */

import { cx } from "./cx";

export const BRAND_NAME = "Saba Center";

/** Two letters for the places the full name cannot fit — the collapsed rail. */
export const BRAND_INITIALS = "SC";

export function BrandWord({ compact = false, className }: { compact?: boolean; className?: string }) {
  return (
    <span
      aria-label={BRAND_NAME}
      className={cx("select-none whitespace-nowrap font-semibold tracking-tight", className)}
    >
      {compact ? BRAND_INITIALS : BRAND_NAME}
    </span>
  );
}
