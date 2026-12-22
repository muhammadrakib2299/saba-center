/**
 * What the *From center* panel says above its list (D259).
 *
 * In a file of its own so that the words are tested without drawing the panel.
 */

/** No pass has had an answer yet. */
const LOOKING = "Looking for the Telegram and proxy accounts you connected on center…";

/** Center answered, and this PC has all of it. */
const NOTHING_NEW = "Everything you connected on center is connected here too.";

/**
 * Local mode (D261): center is the server that gives no answer. *Looking…* would promise an
 * answer that cannot come, for as long as the screen is left open (2026-12-22).
 */
const NOT_NOW =
  "The sign-in server is not answering, so nothing can be brought from center now. Connect your accounts here on this PC.";

/** The line above the list, or `null` when what a pass brought is listed and says it all. */
export function fromCenterLead({
  asked,
  brought,
  localMode,
}: {
  /** Whether a pass has had an answer from center. */
  asked: boolean;
  /** How many accounts the last pass has something to say of. */
  brought: number;
  localMode: boolean;
}): string | null {
  if (!asked) return localMode ? NOT_NOW : LOOKING;
  return brought === 0 ? NOTHING_NEW : null;
}
