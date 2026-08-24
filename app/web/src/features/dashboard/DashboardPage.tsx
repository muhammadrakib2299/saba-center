/**
 * Dashboard — "is anything wrong, and what is worth doing now" in five seconds.
 *
 * P0 shows what P0 knows: inventory shape, the 2FA gap, staleness, quarantine. Prices,
 * sales and OTP success rates arrive with the phases that produce them; a tile with no
 * data behind it is worse than no tile.
 */

import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import { ErrorState, Skeleton, cx } from "../../components/ui";

export function DashboardPage() {
  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats });
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });

  if (stats.isLoading) return <Skeleton rows={6} />;
  if (stats.isError) return <ErrorState error={stats.error} onRetry={() => stats.refetch()} />;
  const data = stats.data!;

  const alerts: { tone: "warn" | "info"; text: string; to: string }[] = [];
  if (data.twofa_gap > 0)
    alerts.push({
      tone: "warn",
      text: `${data.twofa_gap} account${data.twofa_gap === 1 ? " has" : "s have"} 2FA set with no stored password — a buyer that checks it will refuse them.`,
      to: "/inventory?has_2fa=true",
    });
  if (data.open_quarantine > 0)
    alerts.push({
      tone: "warn",
      text: `${data.open_quarantine} artefact${data.open_quarantine === 1 ? "" : "s"} in quarantine waiting to be paired or discarded.`,
      to: "/imports",
    });
  if (data.country_ambiguous > 0)
    alerts.push({
      tone: "info",
      text: `${data.country_ambiguous} account${data.country_ambiguous === 1 ? "" : "s"} without a reliable country — they can only be sold in an all-countries run.`,
      to: "/inventory?ambiguous=true",
    });
  if (data.stale > 0)
    alerts.push({
      tone: "info",
      text: `${data.stale} sellable account${data.stale === 1 ? "" : "s"} have not been verified recently.`,
      to: "/inventory?stale=true",
    });

  const countries = Object.entries(data.by_country).slice(0, 12);

  return (
    <div className="h-full overflow-auto p-5">
      <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Dashboard</h1>

      {data.total === 0 ? (
        <section className="mt-6 max-w-xl rounded border border-slate-200 p-5 dark:border-slate-800">
          <h2 className="text-sm font-semibold text-slate-800 dark:text-slate-100">Start here</h2>
          <ol className="mt-3 space-y-2 text-sm text-slate-600 dark:text-slate-300">
            <li>
              1. <Link to="/imports" className="font-medium text-indigo-600 hover:underline">Import a folder</Link> of{" "}
              <code className="font-mono text-xs">.session</code> + <code className="font-mono text-xs">.json</code> pairs.
            </li>
            <li>2. Review anything that landed in quarantine.</li>
            <li className="text-slate-400">3. Verification, buyers and prices arrive in P1 and P2.</li>
          </ol>
        </section>
      ) : (
        <>
          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Tile label="Accounts" value={data.total} hint="in the vault" to="/inventory" />
            <Tile
              label="Unverified"
              value={data.by_availability.unverified ?? 0}
              hint="nothing is sellable until it proves it signs in"
              to="/inventory?availability=unverified"
            />
            <Tile
              label="2FA gap"
              value={data.twofa_gap}
              tone={data.twofa_gap ? "warn" : undefined}
              hint="set, but no password stored"
              to="/inventory?has_2fa=true"
            />
            <Tile
              label="Quarantine"
              value={data.open_quarantine}
              tone={data.open_quarantine ? "warn" : undefined}
              hint="orphans and unreadable files"
              to="/imports"
            />
          </div>

          {alerts.length > 0 && (
            <section className="mt-6">
              <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">Worth a look</h2>
              <ul className="space-y-2">
                {alerts.map((alert) => (
                  <li key={alert.text}>
                    <Link
                      to={alert.to}
                      className={cx(
                        "block rounded border px-3 py-2 text-sm hover:bg-slate-50 dark:hover:bg-slate-800/60",
                        alert.tone === "warn"
                          ? "border-amber-300 bg-amber-50/60 text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200"
                          : "border-slate-200 text-slate-700 dark:border-slate-800 dark:text-slate-300",
                      )}
                    >
                      {alert.text}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="mt-6">
            <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">Stock by country</h2>
            <div className="flex flex-wrap gap-2">
              {countries.map(([iso, count]) => (
                <Link
                  key={iso}
                  to={`/inventory?country=${iso}`}
                  className="rounded border border-slate-200 px-2 py-1 text-sm hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/60"
                >
                  <span className="uppercase text-slate-600 dark:text-slate-300">{iso}</span>{" "}
                  <span className="font-medium tabular-nums text-slate-900 dark:text-slate-100">{count}</span>
                </Link>
              ))}
            </div>
          </section>
        </>
      )}

      {health.data && (
        <p className="mt-8 text-xs text-slate-400">
          v{health.data.version} · data in {health.data.data_dir} ·{" "}
          {health.data.safe_mode ? "safe mode on — no destructive call can run" : "safe mode OFF"}
        </p>
      )}
    </div>
  );
}

function Tile({
  label,
  value,
  hint,
  tone,
  to,
}: {
  label: string;
  value: number;
  hint?: string;
  tone?: "warn";
  to: string;
}) {
  return (
    <Link
      to={to}
      className="block rounded border border-slate-200 p-4 transition-colors hover:border-indigo-400 dark:border-slate-800"
    >
      <p className="text-xs uppercase tracking-wide text-slate-500">{label}</p>
      <p
        className={cx(
          "mt-1 text-2xl font-semibold tabular-nums",
          tone === "warn" ? "text-amber-700 dark:text-amber-400" : "text-slate-900 dark:text-slate-100",
        )}
      >
        {value}
      </p>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </Link>
  );
}
