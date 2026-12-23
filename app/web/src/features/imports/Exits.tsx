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
import { ProviderBadge } from "../../components/provider";
import { exitGroups } from "./exitGroups";

export function Exits({ rows }: { rows: ImportExit[] }) {
  // Added up by endpoint, and counted by what each row says it stands for (`exitGroups.ts`):
  // the scan answers with one row for all the exits alike, not a row each (D264).
  const groups = useMemo(() => exitGroups(rows), [rows]);

  return (
    <div className="flex flex-col gap-1.5">
      {groups.map((group) => (
        <div key={group.label} className="rounded-control border border-line bg-sunken px-2.5 py-1.5">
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
              return <ProviderBadge provider={p} />;
            })()}
            <span className="text-faint">
              {group.accounts.toLocaleString("en-US")} account{group.accounts === 1 ? "" : "s"}
              {group.credentials > 1 && ` · ${group.credentials.toLocaleString("en-US")} credentials`}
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
              {group.said}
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
