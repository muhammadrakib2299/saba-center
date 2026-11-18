/**
 * The sign-out a row still owes, and the offer that pays it.
 *
 * *Sign out* on an Inventory row is the resume that already existed, `POST /offers/{id}/settle`,
 * and it was drawn only for a **sold** row whose sign-out had not happened — from its sale. A
 * received account an emergency stop left **held** (`bugs.md`, 2026-11-18, F1) has no sale yet:
 * the sign-out is what writes it. Its held reason said *sign it out by hand*, and nothing on the
 * row could. The server now names the open offer the buyer sent its receipt for
 * (`owed_sign_out_offer_id`); this reads either.
 */

export type SignOutRow = {
  availability: string;
  sold_offer_id: number | null;
  sold_signed_out: boolean;
  sold_to: string | null;
  owed_sign_out_offer_id?: number | null;
  owed_sign_out_to?: string | null;
};

export type OwedSignOut = {
  offerId: number;
  /** The buyer's key, for the dialog to name. */
  buyerKey: string | null;
  /** `true` for a sold row whose sale is written; `false` for a held one the buyer received. */
  sold: boolean;
};

export function owedSignOut(row: SignOutRow): OwedSignOut | null {
  if (row.sold_offer_id !== null && !row.sold_signed_out)
    return { offerId: row.sold_offer_id, buyerKey: row.sold_to, sold: true };
  if (row.availability === "held" && row.owed_sign_out_offer_id != null)
    return { offerId: row.owed_sign_out_offer_id, buyerKey: row.owed_sign_out_to ?? null, sold: false };
  return null;
}
