/**
 * What a button looks like: its variant, pressed as a toggle, or one that cannot be pressed.
 *
 * Pure, so the node tests hold the one rule this lives apart for: **a button that cannot be
 * pressed looks it, in both themes** (the vault review's A2, photo 4). It used to be the variant
 * at 45% opacity. Over the dark canvas the accent bar came out a filled brick-orange bar with its
 * label at about 2:1 — *Continue* on *Save your recovery key* read as a button to press while
 * the box above it was unticked, and a press did nothing. Opacity also takes text off the
 * contrast table (`styles.css`). Now such a button is drawn in neutral tokens: a filled one goes
 * flat grey, an outlined one keeps a quiet outline, and every label is `faint`, which is on the
 * table on every surface.
 *
 * Busy is not the same: a `loading` button keeps its look and shows its spinner, because it is
 * the button the person has just pressed.
 */

export const BUTTON_VARIANTS = {
  // The website's buttons: a solid accent bar in the display face, an outlined secondary,
  // links underlined in the accent.
  primary: "border border-transparent bg-accent font-display font-extrabold text-accent-ink hover:bg-accent-hover",
  secondary: "border border-line-strong bg-transparent text-ink hover:bg-sunken",
  ghost: "border border-transparent text-muted hover:bg-sunken hover:text-ink",
  danger: "border border-transparent bg-bad font-display font-extrabold text-bad-ink hover:opacity-90",
  link: "border border-transparent px-0 text-accent underline decoration-1 underline-offset-2 hover:text-accent-hover",
} as const;

export type ButtonVariant = keyof typeof BUTTON_VARIANTS;

/** A toggle-like button that is pressed: an accent tint over the variant. */
const BUTTON_ACTIVE = "border border-accent-line bg-accent-soft text-accent hover:bg-accent-soft";

/** One that cannot be pressed. Whole looks, not additions: two utilities for one property are
 *  decided by the stylesheet's order, not by the order they are written in (`IconButton`), so the
 *  variant's colours are left out rather than overridden. `opacity-100` undoes the dim
 *  `styles.css` gives every other `aria-disabled` button. */
const FILLED_OFF = "border border-line bg-sunken font-display font-extrabold text-faint opacity-100";
const BUTTON_OFF: Record<ButtonVariant, string> = {
  // Flat grey, in the same face and weight, so the label does not jump when it turns on.
  primary: FILLED_OFF,
  danger: FILLED_OFF,
  secondary: "border border-line bg-transparent text-faint opacity-100",
  ghost: "border border-transparent text-faint opacity-100",
  link: "border border-transparent px-0 text-faint underline decoration-1 underline-offset-2 opacity-100",
};

export function buttonLook(variant: ButtonVariant, state: { active?: boolean; off?: boolean }): string {
  if (state.off) return BUTTON_OFF[variant];
  if (state.active) return BUTTON_ACTIVE;
  return BUTTON_VARIANTS[variant];
}
