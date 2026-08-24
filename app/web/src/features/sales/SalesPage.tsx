/**
 * Sales — the money, defensibly.
 *
 * The date range is always visible and always applied. Quoted and paid sit side by side,
 * because a buyer that quotes 0.65 and credits 0.40 is a fact worth seeing rather than
 * absorbing.
 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import {
  Button,
  CountryCell,
  EmptyState,
  ErrorState,
  RelativeTime,
  Skeleton,
  cx,
  money,
} from "../../components/ui";

const RANGES = [
  { label: "7 days", days: 7 },
  { label: "30 days", days: 30 },
  { label: "90 days", days: 90 },
  { label: "All time", days: 3650 },
];

export function SalesPage() {
  const [days, setDays] = useState(30);
  const from = new Date(Date.now() - days * 86_400_000).toISOString();

  const sales = useQuery({ queryKey: ["sales", days], queryFn: () => api.sales({ from_: from }) });
  const summary = useQuery({
    queryKey: ["sales-summary", days],
    queryFn: () => api.salesSummary({ from_: from }),
  });
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Sales</h1>
          <div className="flex gap-1">
            {RANGES.map((range) => (
              <button
                key={range.days}
                type="button"
                onClick={() => setDays(range.days)}
                className={cx(
                  "rounded px-2 py-1 text-xs font-medium ring-1 ring-inset transition-colors",
                  days === range.days
                    ? "bg-indigo-600 text-white ring-indigo-600"
                    : "bg-white text-slate-600 ring-slate-300 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-300 dark:ring-slate-700",
                )}
              >
                {range.label}
              </button>
            ))}
          </div>
        </div>
        {summary.data && (
          <p className="mt-2 text-sm text-slate-500">
            <strong className="text-slate-800 dark:text-slate-100">{summary.data.count}</strong>{" "}
            sales · gross{" "}
            <strong className="text-slate-800 dark:text-slate-100">
              {money(summary.data.gross_cents)}
            </strong>
            {summary.data.quoted_cents > 0 && (
              <> · quoted {money(summary.data.quoted_cents)}</>
            )}
            {summary.data.adjustments_cents !== 0 && (
              <> · adjustments {money(summary.data.adjustments_cents)}</>
            )}
            {" · net "}
            <strong className="text-slate-800 dark:text-slate-100">{summary.data.net_display}</strong>
          </p>
        )}
      </header>

      <div className="min-h-0 flex-1 overflow-auto p-5">
        {summary.data && summary.data.per_buyer.length > 0 && (
          <section className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {summary.data.per_buyer.map((row) => {
              const buyer = buyers.data?.find((b) => b.key === row.buyer);
              return (
                <div
                  key={row.buyer}
                  className="rounded border border-slate-200 p-3 dark:border-slate-800"
                >
                  <p className="text-xs uppercase tracking-wide text-slate-500">
                    {buyer?.display_name ?? row.buyer}
                  </p>
                  <p className="mt-1 text-xl font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                    {money(row.gross_cents)}
                  </p>
                  <p className="text-xs text-slate-500">{row.sales} sales</p>
                  {buyer?.their_balance_cents !== null && buyer?.their_balance_cents !== undefined && (
                    <p className="mt-1 text-xs text-slate-500">
                      their books: {money(buyer.their_balance_cents)}
                      {buyer.their_sold_count !== null && <> · {buyer.their_sold_count} accounts</>}
                    </p>
                  )}
                </div>
              );
            })}
          </section>
        )}

        {sales.isLoading && <Skeleton rows={10} />}
        {sales.isError && <ErrorState error={sales.error} onRetry={() => sales.refetch()} />}
        {sales.data?.items.length === 0 && (
          <EmptyState title="No sales in this range" hint="Widen the date range, or sell something." />
        )}

        {!!sales.data?.items.length && (
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
              <tr className="border-b border-slate-200 dark:border-slate-800">
                <th className="py-2 font-medium">When</th>
                <th className="py-2 font-medium">Number</th>
                <th className="py-2 font-medium">Country</th>
                <th className="py-2 font-medium">Buyer</th>
                <th className="py-2 font-medium text-right">Quoted</th>
                <th className="py-2 font-medium text-right">Paid</th>
                <th className="py-2 font-medium">Verification</th>
                <th className="py-2 font-medium">Source</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {sales.data.items.map((sale) => {
                const shortfall =
                  sale.quoted_price_cents !== null &&
                  sale.quoted_price_cents > 0 &&
                  sale.price_cents < sale.quoted_price_cents;
                return (
                  <tr key={sale.id} className="h-9">
                    <td className="text-slate-500">
                      <RelativeTime value={sale.sold_at} />
                    </td>
                    <td className="font-mono text-[13px] text-slate-700 dark:text-slate-200">
                      {sale.phone_masked}
                    </td>
                    <td>
                      <CountryCell iso={sale.country_iso} />
                    </td>
                    <td className="text-slate-600 dark:text-slate-300">{sale.buyer}</td>
                    <td className="text-right tabular-nums text-slate-500">
                      {sale.quoted_price_cents !== null ? money(sale.quoted_price_cents) : "—"}
                    </td>
                    <td
                      className={cx(
                        "text-right tabular-nums font-medium",
                        shortfall
                          ? "text-amber-700 dark:text-amber-400"
                          : "text-slate-800 dark:text-slate-100",
                      )}
                      title={shortfall ? "Paid less than quoted" : undefined}
                    >
                      {sale.price_display}
                    </td>
                    <td>
                      {sale.verified_at ? (
                        <span className="text-emerald-700 dark:text-emerald-400">verified</span>
                      ) : (
                        <span className="text-amber-700 dark:text-amber-400">pending</span>
                      )}
                    </td>
                    <td className="text-xs text-slate-400">{sale.source}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}

        <p className="mt-6 text-xs text-slate-400">
          Prices are stored as integer cents at the moment of sale, with the buyer's own line
          kept as evidence. Nothing here is re-derived from text.
        </p>
        <Button
          className="mt-2"
          onClick={() => window.open(`/api/v1/sales/export.csv?from_=${from}`, "_blank")}
        >
          Export CSV
        </Button>
      </div>
    </div>
  );
}
