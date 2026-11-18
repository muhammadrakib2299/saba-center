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

/**
 * What a window's *Verified* tile reads: the money the buyers confirmed in it.
 *
 * `verified_cents` is already net — the server sums `ledger.net_sql()`, each sale's price and
 * its own corrections — so nothing is added to it. The ▲/▼ added the window's
 * `adjustments_cents` to the window before, which counted every correction twice and counted
 * one made on a sale still waiting as money confirmed (the money audit, 2026-11-18). One
 * function for the window on screen and the one before it, so the figure and the mark under
 * it cannot be counted two ways again.
 */
export function confirmedCents(summary: { verified_cents: number }): number {
  return summary.verified_cents;
}

/** One sale as a *Paid* total reads it: its figure, and whether the buyer refused it. */
export type PaidFigure = { cents: number; rejected_at?: string | null };

/**
 * What one sale adds to a *Paid* total: its figure, or nothing once the buyer refused it.
 *
 * **Money is never a refused sale's** — the Sales summary's rule since the money audit
 * (2026-11-18), and the server's (`routes/sales.py`, `earning`). The two tables kept adding the
 * refused rows into their own *Paid* totals: on the operator's PC that day, two Syrian numbers
 * TG GET refused put $1.60 into a Sold-view footer reading "Paid $15.20". A refused sale is still
 * a row — it was sold, and the buyer said no — so it stays in the table, drawn struck through,
 * and only its money leaves the total. Refused means `rejected_at` is set, whatever else is:
 * the server's test, so the footer and the summary cannot disagree about one sale.
 */
export function paidCents(sale: PaidFigure): number {
  return sale.rejected_at ? 0 : sale.cents;
}

/** The *Paid* column's total — {@link paidCents} over the rows shown. */
export function paidTotal(sales: readonly PaidFigure[]): number {
  return sales.reduce((sum, sale) => sum + paidCents(sale), 0);
}

/** The tooltip on a refused sale's struck-through figure. */
export const REFUSED_FIGURE_TIP =
  "Refused — the buyer will not pay this, so it is not in the Paid total.";
