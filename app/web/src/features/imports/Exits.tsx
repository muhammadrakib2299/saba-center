/**
 * The import's exits, one line per endpoint rather than one chip per credential.
 *
 * A provider that varies only the password — kookeey puts the country there — produces a row
 * per account with an identical `host:port` and an identical username. The report used to
 * render each as its own chip: seven copies of "gate.kookeey.info:1000 · dead · 1 account",
 * which tells an operator nothing and hides that it is one outage, not seven. Grouped by
 * endpoint, with the countries the credentials dial for and one shared reason.
 */

import { useMemo } from "react";

import type { ImportExit } from "../../api/client";
import { Flag } from "../../components/flag";
import { cx } from "../../components/ui";

export function Exits({ rows }: { rows: ImportExit[] }) {
  const groups = useMemo(() => {
    const byEndpoint = new Map<string, { label: string; rows: ImportExit[] }>();
    for (const row of rows) {
      const label = `${row.host}:${row.port}`;
      const group = byEndpoint.get(label) ?? { label, rows: [] };
      group.rows.push(row);
      byEndpoint.set(label, group);
    }
    return [...byEndpoint.values()].map((group) => {
      const accounts = group.rows.reduce((sum, row) => sum + row.accounts, 0);
      const countries = [...new Set(group.rows.flatMap((row) => row.countries))].sort();
      const healths = [...new Set(group.rows.map((row) => row.health))];
      // The worst health wins the dot: one dead exit in a group is an outage to look at.
      const health = healths.includes("dead")
        ? "dead"
        : healths.includes("degraded")
          ? "degraded"
          : healths.includes("unknown")
            ? "unknown"
            : "ok";
      // "Not checked yet" is not "rejected". A proxy row is created by the import and starts
      // `unknown` until `check_proxies` dials it — and that task queues *behind* every
      // verification, so for the whole of a 40-account scan the exits are simply unexamined.
      // Reading `health !== "ok"` as failure made the report announce "all rejected" about
      // exits the preview had just proved reachable (2026-08-31).
      const failing = group.rows.filter((row) => row.health === "dead" || row.health === "degraded");
      const unchecked = group.rows.filter((row) => row.health === "unknown");
      const reasons = [...new Set(failing.map((row) => row.detail).filter(Boolean))];
      return {
        ...group,
        accounts,
        countries,
        health,
        credentials: group.rows.length,
        failingCount: failing.length,
        uncheckedCount: unchecked.length,
        reason: reasons.length === 1 ? reasons[0] : "",
        authFailed: failing.some((row) => row.code === "auth_failed"),
      };
    });
  }, [rows]);

  return (
    <div className="flex flex-col gap-1.5">
      {groups.map((group) => (
        <div key={group.label} className="rounded-[6px] border border-line bg-sunken px-2.5 py-1.5">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
            <span
              className={cx(
                "h-[6px] w-[6px] shrink-0 rounded-full",
                group.health === "ok"
                  ? "bg-good"
                  : group.health === "dead"
                    ? "bg-bad"
                    : group.health === "degraded"
                      ? "bg-warn"
                      : "bg-line-strong",
              )}
            />
            <span className="font-mono text-muted">{group.label}</span>
            {(() => {
              const p = group.label.includes("nodemaven")
                ? "NodeMaven"
                : group.label.includes("kookeey")
                  ? "Kookeey"
                  : group.label.includes("oxylabs")
                    ? "Oxylabs"
                    : null;
              if (!p) return null;
              return (
                <span
                  className={cx(
                    "rounded px-1.5 py-0.5 text-[10px] font-semibold tracking-wider uppercase",
                    p === "NodeMaven"
                      ? "bg-purple-500/10 text-purple-600 dark:text-purple-400 border border-purple-500/20"
                      : p === "Kookeey"
                        ? "bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20"
                        : "bg-sunken text-muted border border-line",
                  )}
                >
                  {p}
                </span>
              );
            })()}
            <span className="text-faint">
              {group.accounts} account{group.accounts === 1 ? "" : "s"}
              {group.credentials > 1 && ` · ${group.credentials} credentials`}
            </span>
            {group.countries.length > 0 && (
              <span className="flex flex-wrap items-center gap-1">
                {group.countries.map((iso) => (
                  <Flag key={iso} iso={iso} size={12} />
                ))}
              </span>
            )}
            <span
              className={cx(
                "ml-auto",
                group.failingCount > 0
                  ? "text-bad"
                  : group.uncheckedCount > 0
                    ? "text-faint"
                    : "text-good",
              )}
            >
              {group.failingCount === 0 && group.uncheckedCount === 0
                ? "reachable"
                : group.failingCount === 0
                  ? "not dialled yet"
                  : group.failingCount === group.credentials
                    ? "all rejected"
                    : `${group.failingCount} of ${group.credentials} failing`}
            </span>
          </div>
          {group.reason && <p className="mt-1 text-xs text-muted">{group.reason}</p>}
          {group.authFailed && (
            <p className="mt-1 text-xs text-warn">
              Rejected credentials are an identity change, not a broken exit — update provider
              credentials under <span className="font-mono">Profile → Proxy</span>, then re-associate the accounts.
            </p>
          )}
        </div>
      ))}
    </div>
  );
}
