/**
 * The amount typed into *Correct this sale*, as cents.
 *
 * A correction is a row in a money ledger, so what is typed is read strictly: dollars, with at
 * most two decimals, and a sign. Anything else — a comma, three decimals, a word — is not an
 * amount, and zero is not a correction. The cents are rounded, never truncated: `0.29 * 100`
 * is `28.999999999999996` in floating point, and a ledger that lost a cent to that would be
 * wrong in the one column nobody re-adds by hand.
 */
export function centsOf(typed: string): number | null {
  const text = typed.trim().replace(/^\$/, "").replace(/^\+/, "");
  if (!/^-?\d+(\.\d{1,2})?$/.test(text)) return null;
  const cents = Math.round(Number(text) * 100);
  return cents === 0 ? null : cents;
}
