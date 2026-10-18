/**
 * Activity → Reports tab — Coming Soon placeholder.
 */

import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Pill } from "../../components/ui";

export function AuditReportsTab() {
  return (
    <div className="flex h-full min-h-[420px] flex-col items-center justify-center p-6 text-center">
      <div className="relative flex h-16 w-16 items-center justify-center rounded-2xl bg-accent-soft text-accent ring-1 ring-accent-line shadow-sm mb-4">
        <Icon.Report size={28} {...ICON} />
        <span className="absolute -bottom-1 -right-1 flex h-5 w-5 items-center justify-center rounded-full bg-surface ring-2 ring-surface">
          <Icon.Sparkles size={11} {...ICON} className="text-accent animate-pulse" />
        </span>
      </div>

      <div className="flex items-center gap-2 mb-2">
        <h2 className="text-xl font-bold tracking-tight text-ink">Coming Soon</h2>
        <Pill size="sm" kind="plain" tone="accent" value="In Development" />
      </div>

      <p className="max-w-md text-sm leading-relaxed text-muted mb-6">
        Executive audit summaries, automated compliance reports, and advanced operational analytics are coming soon.
      </p>

      <div className="flex flex-wrap items-center justify-center gap-2 max-w-lg">
        <span className="rounded-full bg-sunken px-3 py-1 text-xs font-medium text-muted ring-1 ring-line">
          Executive KPI Dashboards
        </span>
        <span className="rounded-full bg-sunken px-3 py-1 text-xs font-medium text-muted ring-1 ring-line">
          Automated Scheduled Exports
        </span>
        <span className="rounded-full bg-sunken px-3 py-1 text-xs font-medium text-muted ring-1 ring-line">
          Compliance & Anomaly Detection
        </span>
        <span className="rounded-full bg-sunken px-3 py-1 text-xs font-medium text-muted ring-1 ring-line">
          Ledger Integrity Verification
        </span>
      </div>
    </div>
  );
}
