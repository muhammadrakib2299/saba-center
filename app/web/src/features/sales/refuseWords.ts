/**
 * What *Mark refused* says it does — the sale dialog's words, in one place (D142).
 *
 * They promised *the number is free for another buyer* (the review of the merge of 2026-11-18,
 * finding 3). It is not. A refusal by hand writes the sale's `rejected_at` and leaves the
 * account where it is (`refusals.refuse_by_hand`): a sold number stays sold — `sold` is
 * terminal, and only settlement reaches it — so nothing is offered it again. What the refusal
 * does lift is D140's hold: a number set aside because this sale stood is no longer kept from
 * other buyers for it, and it is still set aside until a person releases it in Inventory.
 */

export const MARK_REFUSED_WORDS = {
  /** Beside *Mark refused*, on a sale still waiting on the buyer. */
  section:
    "Mark it refused: it stops counting as money owed and leaves the overdue list. The number " +
    "stays where it is — a sold number stays sold, and one held back or set aside goes back " +
    "on sale only when you release it in Inventory. You can take it back here.",
  /** The confirmation behind it. */
  confirm:
    "The sale stops counting as money owed and leaves the overdue list. Nothing is sent to the " +
    "buyer and nothing is signed out, and the number stays where it is: a sold number stays " +
    "sold; one held back or set aside goes back on sale only when you release it in Inventory.",
  /** The toast once the server has taken it. */
  toast: (phoneMasked: string) => `${phoneMasked} no longer counts as money owed.`,
};
