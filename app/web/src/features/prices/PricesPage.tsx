/**
 * Prices — the screen that decides where stock goes.
 *
 * Every price shows its source and its age, because a stale price routes an account to the
 * wrong buyer and that is the expensive mistake. A line that failed to parse appears at the
 * top rather than disappearing: the old price was kept, and that is worth knowing.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type BuyerSummary, type PriceRow } from "../../api/client";
import {
  Button,
  CountryCell,
  EmptyState,
  ErrorState,
  Field,
  Modal,
  RelativeTime,
  Skeleton,
  cx,
  inputClass,
  money,
} from "../../components/ui";

export function PricesPage() {
  const queryClient = useQueryClient();
  const [pasting, setPasting] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [result, setResult] = useState<Record<string, unknown> | null>(null);

  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const prices = useQuery({ queryKey: ["prices"], queryFn: () => api.prices() });
  const alerts = useQuery({ queryKey: ["price-alerts"], queryFn: api.priceAlerts });

  const ingest = useMutation({
    mutationFn: () => api.ingestPrices(pasting as string, text),
    onSuccess: (data) => {
      setResult(data as Record<string, unknown>);
      setText("");
      queryClient.invalidateQueries({ queryKey: ["prices"] });
      queryClient.invalidateQueries({ queryKey: ["price-alerts"] });
      queryClient.invalidateQueries({ queryKey: ["sell-overview"] });
    },
  });

  /** country → buyer → price, so the grid reads the way the decision is made. */
  const grid = useMemo(() => {
    const rows = new Map<string, Record<string, PriceRow>>();
    for (const row of prices.data ?? []) {
      const bucket = rows.get(row.country_iso) ?? {};
      bucket[row.buyer] = row;
      rows.set(row.country_iso, bucket);
    }
    return [...rows.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [prices.data]);

  const active = (buyers.data ?? []).filter((b) => b.active);

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Prices</h1>
          <p className="text-sm text-slate-500">
            {grid.length} countries priced across {active.length} active buyers
          </p>
        </div>
        <p className="mt-1 text-sm text-slate-500">
          Paste a buyer's <code className="font-mono text-xs">/list</code> or{" "}
          <code className="font-mono text-xs">/cap</code> reply. A line that cannot be read never
          overwrites a good price.
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          {active.map((buyer) => (
            <Button key={buyer.key} onClick={() => setPasting(buyer.key)}>
              Paste {buyer.display_name}
            </Button>
          ))}
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-auto">
        {!!alerts.data?.length && (
          <section className="border-b border-amber-200 bg-amber-50/60 px-5 py-3 dark:border-amber-900 dark:bg-amber-950/30">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-amber-800 dark:text-amber-300">
              Needs a look
            </h2>
            <ul className="mt-1 space-y-1 text-sm text-amber-900 dark:text-amber-200">
              {alerts.data.slice(0, 8).map((alert) => (
                <li key={alert.id}>
                  <span className="font-medium">{alert.buyer}</span>{" "}
                  {alert.code === "price_drop" ? (
                    <>
                      {alert.country?.toUpperCase()} fell from {money(alert.from_cents)} to{" "}
                      {money(alert.to_cents)}
                    </>
                  ) : (
                    <>could not read: <span className="font-mono text-xs">{alert.detail}</span></>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        {prices.isLoading && <Skeleton rows={10} />}
        {prices.isError && <ErrorState error={prices.error} onRetry={() => prices.refetch()} />}
        {prices.isSuccess && grid.length === 0 && (
          <EmptyState
            title="No prices yet"
            hint="Send /list or /cap to a buyer in Telegram and paste the reply here."
          />
        )}

        {grid.length > 0 && (
          <table className="w-full text-sm">
            <thead className="sticky top-0 z-10 bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500 dark:bg-slate-900">
              <tr className="border-b border-slate-200 dark:border-slate-800">
                <th className="px-4 py-2 font-medium">Country</th>
                {active.map((buyer) => (
                  <th key={buyer.key} className="px-4 py-2 font-medium">
                    {buyer.display_name}
                  </th>
                ))}
                <th className="px-4 py-2 font-medium">Best</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {grid.map(([iso, byBuyer]) => {
                const best = active.reduce<{ key: string; cents: number } | null>((acc, buyer) => {
                  const row = byBuyer[buyer.key];
                  if (!row || row.capacity === "full") return acc;
                  return !acc || row.price_cents > acc.cents
                    ? { key: buyer.key, cents: row.price_cents }
                    : acc;
                }, null);

                return (
                  <tr key={iso} className="h-9 hover:bg-slate-50 dark:hover:bg-slate-800/60">
                    <td className="px-4">
                      <CountryCell iso={iso} />
                    </td>
                    {active.map((buyer) => (
                      <td key={buyer.key} className="px-4">
                        <PriceCell row={byBuyer[buyer.key]} isBest={best?.key === buyer.key} />
                      </td>
                    ))}
                    <td className="px-4 text-slate-500">
                      {best ? `${best.key} ${money(best.cents)}` : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {pasting && (
        <Modal
          wide
          title={`Paste the price list for ${pasting}`}
          onClose={() => {
            setPasting(null);
            setResult(null);
          }}
          footer={
            <>
              <Button onClick={() => setPasting(null)}>Close</Button>
              <Button
                variant="primary"
                disabled={!text.trim() || ingest.isPending}
                onClick={() => ingest.mutate()}
              >
                {ingest.isPending ? "Reading…" : "Read prices"}
              </Button>
            </>
          }
        >
          <Field
            label="The buyer's reply, verbatim"
            hint="Flags, dashes and → Full are all understood. Anything else is reported, not guessed."
          >
            <textarea
              className={cx(inputClass, "h-56 resize-y py-2 font-mono text-xs leading-5")}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder={"🇺🇿+998–UZ: 0.40$\n🇰🇬+996–KG: 0.80$ → Full"}
            />
          </Field>

          {result && (
            <div className="mt-4 rounded border border-slate-200 p-3 text-sm dark:border-slate-800">
              <p>
                <strong>{String(result.parsed)}</strong> prices read ·{" "}
                <strong>{String(result.updated)}</strong> changed ·{" "}
                {(result.full_countries as string[])?.length ?? 0} full
              </p>
              {!!(result.unparsed as string[])?.length && (
                <div className="mt-2">
                  <p className="text-amber-700 dark:text-amber-300">
                    {(result.unparsed as string[]).length} line(s) could not be read — the old
                    prices were kept:
                  </p>
                  <ul className="mt-1 space-y-0.5 font-mono text-xs text-slate-500">
                    {(result.unparsed as string[]).slice(0, 8).map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </Modal>
      )}
    </div>
  );
}

function PriceCell({ row, isBest }: { row?: PriceRow; isBest: boolean }) {
  if (!row) return <span className="text-slate-300 dark:text-slate-700">—</span>;

  const ageMs = Date.now() - new Date(row.observed_at).getTime();
  const stale = ageMs > 6 * 3600 * 1000;
  const full = row.capacity === "full";

  return (
    <span
      className={cx(
        "inline-flex items-center gap-1.5 tabular-nums",
        full && "text-slate-400 line-through",
        !full && isBest && "font-semibold text-emerald-700 dark:text-emerald-400",
        !full && !isBest && "text-slate-700 dark:text-slate-300",
      )}
      title={row.raw_line ?? undefined}
    >
      {money(row.price_cents)}
      {full && <span className="text-[10px] uppercase text-slate-400">full</span>}
      {stale && !full && (
        <span className="text-[10px] text-amber-600 dark:text-amber-400">
          <RelativeTime value={row.observed_at} />
        </span>
      )}
    </span>
  );
}

export type { BuyerSummary };
