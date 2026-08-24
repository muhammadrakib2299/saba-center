/**
 * Sell — the matrix, the gate, and the run.
 *
 * The dry-run toggle defaults to dry, the limit starts small, and a live run cannot be
 * started until the server hands back a confirmation token naming the exact accounts. If
 * the server lists any blocker, the button is replaced by the reasons rather than being
 * greyed out with no explanation.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type RunPreview, type SellOverview } from "../../api/client";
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

export function SellPage() {
  const queryClient = useQueryClient();
  const [buyer, setBuyer] = useState<string | null>(null);
  const [country, setCountry] = useState<string | null>(null);
  const [limit, setLimit] = useState(10);
  const [dryRun, setDryRun] = useState(true);
  const [preview, setPreview] = useState<RunPreview | null>(null);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);

  const overview = useQuery({
    queryKey: ["sell-overview"],
    queryFn: () => api.sellOverview({}),
  });
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => api.runs(), refetchInterval: 5000 });

  const previewMutation = useMutation({
    mutationFn: async () => {
      const accounts = await api.accounts({
        availability: ["sellable"],
        country: country ? [country] : undefined,
        page_size: limit,
      });
      return api.previewRun({
        buyer: buyer as string,
        phones: accounts.items.map((a) => a.phone),
        dry_run: dryRun,
        limit,
      });
    },
    onSuccess: (data) => {
      setPreview(data);
      setError(null);
    },
    onError: (err) => setError((err as ApiError).problem?.detail ?? "Preview failed."),
  });

  const startRun = useMutation({
    mutationFn: async () => {
      const accounts = await api.accounts({
        availability: ["sellable"],
        country: country ? [country] : undefined,
        page_size: limit,
      });
      return api.startRun({
        buyer: buyer as string,
        phones: accounts.items.map((a) => a.phone),
        dry_run: dryRun,
        limit,
        confirm_token: preview?.confirm_token ?? undefined,
      });
    },
    onSuccess: () => {
      setPreview(null);
      setTyped("");
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
    },
    onError: (err) => setError((err as ApiError).problem?.detail ?? "The run was refused."),
  });

  const data: SellOverview | undefined = overview.data;
  const activeBuyers = (buyers.data ?? []).filter((b) => b.active);

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Sell</h1>
          {data && (
            <p className="text-sm text-slate-500">
              {data.sellable_total} sellable · expected{" "}
              <strong className="text-slate-700 dark:text-slate-200">
                {money(data.expected_total_cents)}
              </strong>{" "}
              at best prices
              {data.price_age_seconds !== null && (
                <> · prices {Math.round(data.price_age_seconds / 60)} min old</>
              )}
            </p>
          )}
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-auto p-5">
        {overview.isLoading && <Skeleton rows={8} />}
        {overview.isError && <ErrorState error={overview.error} onRetry={() => overview.refetch()} />}
        {data && data.countries.length === 0 && (
          <EmptyState
            title="Nothing sellable"
            hint="Import and verify accounts first, then pull buyer prices."
          />
        )}

        {data && data.countries.length > 0 && (
          <section>
            <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
              Buyer × country
            </h2>
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                <tr className="border-b border-slate-200 dark:border-slate-800">
                  <th className="py-2 font-medium">Country</th>
                  <th className="py-2 font-medium text-right">Held</th>
                  {activeBuyers.map((b) => (
                    <th key={b.key} className="py-2 font-medium">
                      {b.display_name}
                    </th>
                  ))}
                  <th className="py-2 font-medium text-right">Expected</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {data.countries.map((row) => (
                  <tr key={row.country} className="h-10">
                    <td>
                      <CountryCell iso={row.country} />
                    </td>
                    <td className="text-right tabular-nums text-slate-600 dark:text-slate-300">
                      {row.count}
                    </td>
                    {activeBuyers.map((b) => {
                      const cell = row.per_buyer.find((p) => p.buyer === b.key);
                      const isBest = row.best_buyer === b.key;
                      const blocked = cell?.capacity === "full" || cell?.price_cents === null;
                      return (
                        <td key={b.key}>
                          <button
                            type="button"
                            disabled={blocked || !cell}
                            onClick={() => {
                              setBuyer(b.key);
                              setCountry(row.country);
                              setLimit(Math.min(row.count, 10));
                            }}
                            title={row.reason}
                            className={cx(
                              "rounded px-2 py-1 text-sm tabular-nums transition-colors",
                              blocked && "cursor-not-allowed text-slate-400 line-through",
                              !blocked && isBest &&
                                "bg-emerald-500/10 font-semibold text-emerald-700 hover:bg-emerald-500/20 dark:text-emerald-300",
                              !blocked && !isBest &&
                                "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800",
                            )}
                          >
                            {cell?.price_cents !== null && cell?.price_cents !== undefined
                              ? `${row.count} · ${money(cell.price_cents)}`
                              : "—"}
                          </button>
                        </td>
                      );
                    })}
                    <td className="text-right tabular-nums font-medium text-slate-800 dark:text-slate-100">
                      {money(row.expected_cents)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}

        {buyer && (
          <section className="mt-6 max-w-2xl rounded border border-slate-200 p-4 dark:border-slate-800">
            <h2 className="text-sm font-semibold text-slate-800 dark:text-slate-100">
              Offer {country?.toUpperCase()} to {buyer}
            </h2>
            <div className="mt-3 grid gap-3 sm:grid-cols-3">
              <Field label="How many">
                <input
                  type="number"
                  min={1}
                  className={inputClass}
                  value={limit}
                  onChange={(event) => setLimit(Math.max(1, Number(event.target.value)))}
                />
              </Field>
              <Field label="Mode" hint="Dry runs talk to the buyer but destroy nothing.">
                <select
                  className={inputClass}
                  value={dryRun ? "dry" : "live"}
                  onChange={(event) => setDryRun(event.target.value === "dry")}
                >
                  <option value="dry">Dry run</option>
                  <option value="live">Live — signs accounts out</option>
                </select>
              </Field>
              <div className="flex items-end">
                <Button
                  variant={dryRun ? "primary" : "danger"}
                  className="w-full justify-center"
                  disabled={previewMutation.isPending}
                  onClick={() => previewMutation.mutate()}
                >
                  {previewMutation.isPending ? "Checking…" : "Preview"}
                </Button>
              </div>
            </div>
            {error && <p className="mt-3 text-sm text-rose-700 dark:text-rose-300">{error}</p>}
          </section>
        )}

        <section className="mt-8">
          <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">Runs</h2>
          {runs.data?.length === 0 && <EmptyState title="No runs yet" />}
          {!!runs.data?.length && (
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                <tr className="border-b border-slate-200 dark:border-slate-800">
                  <th className="py-2 font-medium">When</th>
                  <th className="py-2 font-medium">Buyer</th>
                  <th className="py-2 font-medium">Mode</th>
                  <th className="py-2 font-medium">State</th>
                  <th className="py-2 font-medium text-right">Offered</th>
                  <th className="py-2 font-medium text-right">Sold</th>
                  <th className="py-2 font-medium text-right">Unknown</th>
                  <th className="py-2 font-medium text-right">Earned</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {runs.data.map((run) => (
                  <tr key={run.id} className="h-9">
                    <td className="text-slate-500">
                      <RelativeTime value={run.started_at} />
                    </td>
                    <td>{run.buyer}</td>
                    <td>
                      <span
                        className={cx(
                          "rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset",
                          run.dry_run
                            ? "bg-slate-500/10 text-slate-600 ring-slate-500/25 dark:text-slate-300"
                            : "bg-rose-500/10 text-rose-700 ring-rose-500/25 dark:text-rose-300",
                        )}
                      >
                        {run.dry_run ? "dry" : "live"}
                      </span>
                    </td>
                    <td className="text-slate-500">
                      {run.state}
                      {run.stop_reason && run.stop_reason !== "completed" && (
                        <span className="ml-1 text-amber-600 dark:text-amber-400">
                          ({run.stop_reason})
                        </span>
                      )}
                    </td>
                    <td className="text-right tabular-nums">{run.offered}</td>
                    <td className="text-right tabular-nums text-emerald-700 dark:text-emerald-400">
                      {run.sold}
                    </td>
                    <td className="text-right tabular-nums text-amber-700 dark:text-amber-400">
                      {run.unknown}
                    </td>
                    <td className="text-right tabular-nums">{money(run.earned_cents)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      {preview && (
        <Modal
          wide
          title={preview.dry_run ? "Dry run" : "This cannot be undone"}
          onClose={() => {
            setPreview(null);
            setTyped("");
          }}
          footer={
            <>
              <Button
                onClick={() => {
                  setPreview(null);
                  setTyped("");
                }}
              >
                Cancel
              </Button>
              {preview.blockers.length === 0 && (
                <Button
                  variant={preview.dry_run ? "primary" : "danger"}
                  disabled={
                    startRun.isPending ||
                    (!preview.dry_run && typed.trim() !== preview.confirmation_phrase)
                  }
                  onClick={() => startRun.mutate()}
                >
                  {preview.dry_run ? "Start dry run" : `Sell ${preview.count} accounts`}
                </Button>
              )}
            </>
          }
        >
          <p className="text-sm text-slate-700 dark:text-slate-200">
            <strong>{preview.count}</strong> account{preview.count === 1 ? "" : "s"} will be offered
            to <strong>{preview.display_name}</strong>.
          </p>
          {preview.expected_revenue_cents > 0 && (
            <p className="mt-1 text-sm text-slate-500">
              Expected revenue {money(preview.expected_revenue_cents)}.
            </p>
          )}

          {!preview.dry_run && preview.blockers.length === 0 && (
            <div className="mt-4 rounded border border-rose-300 bg-rose-50 p-3 dark:border-rose-900 dark:bg-rose-950/40">
              <p className="text-sm font-medium text-rose-800 dark:text-rose-200">
                Each confirmed sale signs that account out and deletes its session file
                permanently. This cannot be undone.
              </p>
              <Field label={`Type “${preview.confirmation_phrase}” to continue`}>
                <input
                  className={inputClass}
                  value={typed}
                  autoFocus
                  onChange={(event) => setTyped(event.target.value)}
                />
              </Field>
            </div>
          )}

          {preview.blockers.length > 0 && (
            <div className="mt-4 rounded border border-amber-300 bg-amber-50 p-3 dark:border-amber-900 dark:bg-amber-950/30">
              <p className="text-sm font-medium text-amber-900 dark:text-amber-200">
                This run cannot start:
              </p>
              <ul className="mt-1 list-inside list-disc text-sm text-amber-900 dark:text-amber-200">
                {preview.blockers.map((blocker) => (
                  <li key={blocker}>{blocker}</li>
                ))}
              </ul>
            </div>
          )}

          {preview.warnings.length > 0 && (
            <ul className="mt-3 space-y-1 text-sm text-slate-500">
              {preview.warnings.map((warning) => (
                <li key={warning}>· {warning}</li>
              ))}
            </ul>
          )}

          <div className="mt-4 max-h-48 overflow-auto rounded border border-slate-200 p-2 dark:border-slate-800">
            <p className="mb-1 text-xs uppercase tracking-wide text-slate-500">
              Exactly these accounts
            </p>
            <ul className="grid grid-cols-2 gap-x-4 font-mono text-xs text-slate-600 dark:text-slate-300 sm:grid-cols-3">
              {preview.candidates.map((phone) => (
                <li key={phone}>{phone}</li>
              ))}
            </ul>
          </div>
        </Modal>
      )}
    </div>
  );
}
