/**
 * Sentences about an account that were not true, in one place (`bugs.md`, 2026-11-18, F14).
 *
 * - **A sign-out does not delete anything.** Since 2026-10-19 (`c812f31`) a sign-out ends our
 *   session at Telegram and keeps the `.session` file; the archived copy is kept too, and the
 *   retention pass no longer shreds either. Four screens still said *deletes its session file
 *   permanently*, *credential deleted*, *signed out and deleted*, *the session file is gone*.
 *   What cannot be undone is the session at Telegram, and that is what they now say.
 * - **A countdown that has run out is not "in due now".** The Waiting pill read
 *   `in ${countdown}`, and the countdown's own word for a date that has passed is *due now*.
 * - **A fate is not always set by hand.** A verification files *dead* and *banned*, a buyer's
 *   refusal *frozen*, a run *duplicate*, the possession sweep *waiting*; the Status pill said
 *   *set aside by hand* on every one.
 */

import { centsOf } from "../sales/saleMoney.ts";

/** What a sign-out ends, and what it keeps. */
export const SIGN_OUT_ENDS = "Our session on it ends at Telegram for good. This cannot be undone.";
export const SIGN_OUT_KEEPS =
  "A hash-verified copy is archived first, and the session file is kept: it no longer signs in.";
/** The hand-sale's box, and the row menu's item. */
export const SIGN_OUT_TIP = "Ends our session on it at Telegram for good; the session file is kept";
export const SIGN_OUT_MANY_TIP = "Ends our session on each at Telegram for good; the files are kept";
/** The toast once the resume is queued. */
export const SIGN_OUT_QUEUED = "Archived and signed out when the worker reaches it; the session file is kept";
/** The drawer's Session row on a sold account. */
export function sessionWords(signedOut: boolean): string {
  return signedOut
    ? "signed out at Telegram — the session file is kept and no longer signs in"
    : "still signed in — the sale is not finished";
}

/** A deadline as the two largest units that still fit a 132px cell — `2d 4h`, `6h 12m`, `8m` —
 *  or *due now* once it has passed. */
export function countdown(value: string, now: number = Date.now()): string {
  const minutes = Math.floor((new Date(value).getTime() - now) / 60_000);
  if (minutes <= 0) return "due now";
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  if (days) return hours ? `${days}d ${hours}h` : `${days}d`;
  return hours ? `${hours}h ${minutes % 60}m` : `${minutes}m`;
}

/** The Waiting pill: *in 3h 12m*, or *due now* — never *in due now*. */
export function waitingPill(value: string, now: number = Date.now()): string {
  const left = countdown(value, now);
  return left === "due now" ? left : `in ${left}`;
}

/** The Status pill's tip on a set-aside row: what the fate means, never who set it — the
 *  drawer's notes and timeline say who. */
export function fateTip(disposition: string): string {
  return `Set aside as ${disposition}. The notes and the timeline in the drawer say who filed it and why.`;
}

/** The hand-sale's price box, as cents: read as strictly as a correction (`centsOf`), and only
 *  above zero — a sale is not recorded for nothing, or for less. `null` is not a price. */
export function salePriceCents(typed: string): number | null {
  const cents = centsOf(typed);
  return cents !== null && cents > 0 ? cents : null;
}
