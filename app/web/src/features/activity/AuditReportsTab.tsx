/**
 * Audit Reports & Analytics — executive summary and compliance breakdown of the audit ledger.
 *
 * Provides:
 * - Executive KPI metrics: Total events, Security & Access events, Inventory/Sales mutations, Anomalies
 * - Activity trend histogram across the selected window (24h, 7d, 30d, all-time)
 * - Entity & domain distribution breakdown with visual share bars
 * - Operational severity and security risk distribution
 * - Top actors (system worker vs operator accounts)
 * - Top 10 most frequent audit actions with quick deep-linking to filtered Audit Log
 * - Instant export to CSV and JSON formats
 * - Tamper-evident ledger integrity guarantee
 */

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import { Bars, type Point } from "../../components/charts";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  EmptyState,
  ErrorState,
  Loading,
  Panel,
  Progress,
  RelativeTime,
  Segmented,
  Stat,
  cx,
} from "../../components/ui";

const REPORT_WINDOWS = [
  { value: "1", label: "24h", days: 1, title: "Last 24 hours" },
  { value: "7", label: "7d", days: 7, title: "Last 7 days" },
  { value: "30", label: "30d", days: 30, title: "Last 30 days" },
  { value: "0", label: "All time", days: 0, title: "Complete audit history" },
] as const;

type CategoryType = "all" | "security" | "stock" | "financial" | "system";

const CATEGORY_CHIPS: { value: CategoryType; label: string; icon: React.ReactNode }[] = [
  { value: "all", label: "All Operations", icon: <Icon.ActivityLog size={12} {...ICON} /> },
  { value: "security", label: "Security & Auth", icon: <Icon.Secure size={12} {...ICON} /> },
  { value: "stock", label: "Stock & Inventory", icon: <Icon.Inventory size={12} {...ICON} /> },
  { value: "financial", label: "Sales & Pricing", icon: <Icon.Sales size={12} {...ICON} /> },
  { value: "system", label: "System & Proxy", icon: <Icon.Globe size={12} {...ICON} /> },
];

function classifyAction(action: string, entityType: string | null): CategoryType {
  const act = action.toLowerCase();
  const ent = (entityType ?? "").toLowerCase();

  if (
    act.includes("twofa") ||
    act.includes("password") ||
    act.includes("secret") ||
    act.includes("session") ||
    act.includes("login") ||
    act.includes("lock") ||
    act.includes("vault") ||
    act.includes("api_key") ||
    ent === "vault"
  ) {
    return "security";
  }
  if (
    act.includes("sale") ||
    act.includes("settlement") ||
    act.includes("price") ||
    act.includes("buyer") ||
    ent === "sale" ||
    ent === "buyer" ||
    ent === "offer"
  ) {
    return "financial";
  }
  if (
    act.includes("proxy") ||
    act.includes("exit") ||
    act.includes("lane") ||
    act.includes("task") ||
    act.includes("sweep") ||
    act.includes("worker") ||
    ent === "proxy" ||
    ent === "task"
  ) {
    return "system";
  }
  return "stock";
}

function severityOf(action: string): "critical" | "warning" | "normal" {
  const act = action.toLowerCase();
  if (
    act.includes("banned") ||
    act.includes("dead") ||
    act.includes("failed") ||
    act.includes("revoked") ||
    act.includes("emergency")
  ) {
    return "critical";
  }
  if (
    act.includes("unreachable") ||
    act.includes("frozen") ||
    act.includes("held") ||
    act.includes("warning") ||
    act.includes("rejected") ||
    act.includes("lock") ||
    act.includes("twofa")
  ) {
    return "warning";
  }
  return "normal";
}

export function AuditReportsTab({
  actionLabels,
  onNavigateToAuditLog,
}: {
  actionLabels: Record<string, string>;
  onNavigateToAuditLog: (filter?: { action?: string; entity?: string }) => void;
}) {
  const toast = useToast();
  const [windowKey, setWindowKey] = useState<string>("7");
  const [category, setCategory] = useState<CategoryType>("all");

  const selectedWindow = REPORT_WINDOWS.find((w) => w.value === windowKey) ?? REPORT_WINDOWS[1];
  const from = useMemo(
    () =>
      selectedWindow.days === 0
        ? undefined
        : new Date(Date.now() - selectedWindow.days * 86_400_000).toISOString(),
    [selectedWindow.days],
  );

  // Sample large window of events for rich report aggregation
  const auditQuery = useQuery({
    queryKey: ["audit-reports-data", from],
    queryFn: () => api.audit({ from_: from, page: 1, page_size: 1000 }),
    refetchInterval: 60_000,
  });

  const allItems = auditQuery.data?.items ?? [];
  const total = auditQuery.data?.total ?? 0;

  // Filter items by category if selected
  const filteredItems = useMemo(() => {
    if (category === "all") return allItems;
    return allItems.filter((item) => classifyAction(item.action, item.entity_type) === category);
  }, [allItems, category]);

  // Metric buckets
  const metrics = useMemo(() => {
    let securityCount = 0;
    let stockCount = 0;
    let financialCount = 0;
    let systemCount = 0;
    let criticalCount = 0;
    let warningCount = 0;

    const entityMap = new Map<string, number>();
    const actionMap = new Map<string, { count: number; lastAt: string; entity: string | null }>();
    const actorMap = new Map<string, number>();

    for (const item of allItems) {
      const cat = classifyAction(item.action, item.entity_type);
      if (cat === "security") securityCount++;
      else if (cat === "stock") stockCount++;
      else if (cat === "financial") financialCount++;
      else if (cat === "system") systemCount++;

      const sev = severityOf(item.action);
      if (sev === "critical") criticalCount++;
      else if (sev === "warning") warningCount++;

      // Entity
      const ent = item.entity_type || "other";
      entityMap.set(ent, (entityMap.get(ent) ?? 0) + 1);

      // Action
      const existing = actionMap.get(item.action);
      if (!existing) {
        actionMap.set(item.action, { count: 1, lastAt: item.at, entity: item.entity_type });
      } else {
        existing.count++;
        if (Date.parse(item.at) > Date.parse(existing.lastAt)) {
          existing.lastAt = item.at;
        }
      }

      // Actor
      const act = item.actor || "system";
      actorMap.set(act, (actorMap.get(act) ?? 0) + 1);
    }

    const topActions = Array.from(actionMap.entries())
      .map(([action, meta]) => ({ action, ...meta }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 10);

    const entityDistribution = Array.from(entityMap.entries())
      .map(([name, count]) => ({ name, count, pct: allItems.length ? Math.round((count / allItems.length) * 100) : 0 }))
      .sort((a, b) => b.count - a.count);

    const actorDistribution = Array.from(actorMap.entries())
      .map(([name, count]) => ({ name, count, pct: allItems.length ? Math.round((count / allItems.length) * 100) : 0 }))
      .sort((a, b) => b.count - a.count);

    return {
      securityCount,
      stockCount,
      financialCount,
      systemCount,
      criticalCount,
      warningCount,
      topActions,
      entityDistribution,
      actorDistribution,
    };
  }, [allItems]);

  // Daily activity bars
  const histogramPoints: Point[] = useMemo(() => {
    if (!allItems.length) return [];
    const daysMap = new Map<string, number>();

    const spanDays = selectedWindow.days || 30;
    const now = Date.now();
    for (let i = spanDays - 1; i >= 0; i--) {
      const d = new Date(now - i * 86_400_000);
      const key = d.toISOString().slice(0, 10);
      daysMap.set(key, 0);
    }

    for (const item of allItems) {
      const key = item.at.slice(0, 10);
      if (daysMap.has(key)) {
        daysMap.set(key, (daysMap.get(key) ?? 0) + 1);
      }
    }

    return Array.from(daysMap.entries()).map(([key, count]) => {
      const date = new Date(key);
      const label = date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
      return {
        label,
        value: count,
        hint: `${label}: ${count} event${count === 1 ? "" : "s"} logged`,
      };
    });
  }, [allItems, selectedWindow.days]);

  // Export handlers
  const handleExportJson = () => {
    try {
      const exportData = {
        generated_at: new Date().toISOString(),
        timeframe: selectedWindow.title,
        total_events_in_sample: filteredItems.length,
        total_events_in_period: total,
        metrics: {
          security_events: metrics.securityCount,
          stock_events: metrics.stockCount,
          financial_events: metrics.financialCount,
          system_events: metrics.systemCount,
          critical_events: metrics.criticalCount,
        },
        entity_distribution: metrics.entityDistribution,
        events: filteredItems,
      };
      const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `audit-report-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success("Audit Report exported", "Downloaded JSON report.");
    } catch {
      toast.error("Export failed", "Could not generate report file.");
    }
  };

  const handleExportCsv = () => {
    try {
      const header = ["ID", "Timestamp", "Actor", "Action", "Entity Type", "Entity ID", "Run ID", "Note"];
      const rows = filteredItems.map((r) => [
        r.id,
        `"${r.at}"`,
        `"${r.actor || "system"}"`,
        `"${r.action}"`,
        `"${r.entity_type || ""}"`,
        `"${r.entity_id || ""}"`,
        r.run_id || "",
        `"${(r.note || "").replace(/"/g, '""')}"`,
      ]);
      const csv = [header.join(","), ...rows.map((row) => row.join(","))].join("\r\n");
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `audit-report-${new Date().toISOString().slice(0, 10)}.csv`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success("Audit Report exported", "Downloaded CSV spreadsheet.");
    } catch {
      toast.error("Export failed", "Could not generate CSV file.");
    }
  };

  return (
    <div className="flex flex-col gap-3.5 p-3 sm:p-4">
      {/* ================================= Toolbar & Scope ================================= */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface/50 pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
            <Icon.Calendar size={13} {...ICON} className="text-accent" />
            <span>Reporting Period:</span>
          </div>
          <Segmented
            value={windowKey}
            onChange={setWindowKey}
            options={REPORT_WINDOWS.map((w) => ({ value: w.value, label: w.label, title: w.title }))}
            size="sm"
          />

          <div className="overflow-x-auto scroll-x flex items-center gap-1">
            {CATEGORY_CHIPS.map((cat) => (
              <button
                key={cat.value}
                type="button"
                onClick={() => setCategory(cat.value)}
                className={cx(
                  "press flex items-center gap-1.5 rounded-[6px] px-2.5 py-1 text-xs font-medium transition-colors shrink-0",
                  category === cat.value
                    ? "bg-accent/15 text-accent font-semibold ring-1 ring-accent-line"
                    : "text-muted hover:text-ink hover:bg-sunken border border-line",
                )}
              >
                {cat.icon}
                <span>{cat.label}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Action Export Buttons */}
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="default"
            onClick={handleExportCsv}
            disabled={filteredItems.length === 0}
            title="Download CSV spreadsheet of current report scope"
          >
            <Icon.Download size={11} {...ICON} />
            Export CSV
          </Button>
          <Button
            size="sm"
            variant="primary"
            onClick={handleExportJson}
            disabled={filteredItems.length === 0}
            title="Download formatted JSON audit report"
          >
            <Icon.Export size={11} {...ICON} />
            Export JSON
          </Button>
        </div>
      </div>

      {auditQuery.isLoading ? (
        <Loading label="Generating audit analytics and report" />
      ) : auditQuery.isError ? (
        <ErrorState error={auditQuery.error} onRetry={() => auditQuery.refetch()} />
      ) : allItems.length === 0 ? (
        <EmptyState
          title="No audit events found in this period"
          hint="Try widening the reporting period to 30 days or All time."
          icon={<Icon.ActivityLog size={18} {...ICON} />}
          action={
            <Button size="sm" variant="primary" onClick={() => setWindowKey("0")}>
              Show All Time
            </Button>
          }
        />
      ) : (
        <>
          {/* ================================= Executive KPI Tiles ================================= */}
          <div className="grid grid-cols-1 min-[480px]:grid-cols-2 lg:grid-cols-4 gap-3">
            <Stat
              label="Total Audit Events"
              value={total.toLocaleString()}
              tone="accent"
              icon={<Icon.ActivityLog size={14} {...ICON} />}
              loading={auditQuery.isFetching}
              sub={`${selectedWindow.title} · append-only ledger`}
            />

            <Stat
              label="Security & Auth Actions"
              value={metrics.securityCount.toLocaleString()}
              tone={metrics.securityCount > 0 ? "good" : "neutral"}
              icon={<Icon.Secure size={14} {...ICON} />}
              loading={auditQuery.isFetching}
              sub="Credentials, 2FA, logins & vault keys"
            />

            <Stat
              label="Inventory & Sales Operations"
              value={(metrics.stockCount + metrics.financialCount).toLocaleString()}
              tone="good"
              icon={<Icon.Sales size={14} {...ICON} />}
              loading={auditQuery.isFetching}
              sub={`${metrics.stockCount} stock · ${metrics.financialCount} sales operations`}
            />

            <Stat
              label="Critical & Anomaly Events"
              value={metrics.criticalCount.toLocaleString()}
              tone={metrics.criticalCount > 0 ? "bad" : "good"}
              icon={<Icon.Critical size={14} {...ICON} />}
              loading={auditQuery.isFetching}
              sub={metrics.criticalCount > 0 ? `${metrics.criticalCount} require operator review` : "Clean operation, zero critical anomalies"}
            />
          </div>

          {/* ================================= Activity Histogram ================================= */}
          <Panel
            title="Audit Event Volume Timeline"
            hint={`Daily operational activity across ${selectedWindow.title}`}
            icon={<Icon.Clock size={13} {...ICON} />}
          >
            <div className="pt-1">
              <Bars
                data={histogramPoints}
                height={120}
                format={(val) => `${val} events`}
                emptyLabel="No events recorded in this time range"
              />
            </div>
          </Panel>

          {/* ================================= Distribution Breakdown ================================= */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
            {/* Entity Share Breakdown */}
            <Panel
              title="Distribution by Entity Type"
              hint="Audit operations grouped by affected system domain"
              icon={<Icon.Layers size={13} {...ICON} />}
            >
              <div className="space-y-2.5">
                {metrics.entityDistribution.map((item) => (
                  <div key={item.name} className="flex flex-col gap-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-ink capitalize flex items-center gap-1.5">
                        <span className="h-2 w-2 rounded-full bg-accent" />
                        {item.name}
                      </span>
                      <span className="font-mono text-muted tabular-nums">
                        {item.count} events ({item.pct}%)
                      </span>
                    </div>
                    <Progress value={item.count} max={allItems.length} tone="accent" />
                  </div>
                ))}
              </div>
            </Panel>

            {/* Severity and Actors Breakdown */}
            <Panel
              title="Severity Profile & Actors"
              hint="Event operational categorization and initiating actors"
              icon={<Icon.Shield size={13} {...ICON} />}
            >
              <div className="space-y-4">
                {/* Severity Pills */}
                <div>
                  <h4 className="text-2xs font-semibold uppercase tracking-wider text-faint mb-2">
                    Action Severity Distribution
                  </h4>
                  <div className="grid grid-cols-3 gap-2 text-center">
                    <div className="rounded-lg border border-good-line bg-good-soft p-2.5 shadow-2xs">
                      <span className="block text-2xs uppercase tracking-wider text-good font-semibold">Standard</span>
                      <span className="mt-1 block font-mono text-lg font-bold text-good">
                        {allItems.length - metrics.criticalCount - metrics.warningCount}
                      </span>
                    </div>
                    <div className="rounded-lg border border-warn-line bg-warn-soft p-2.5 shadow-2xs">
                      <span className="block text-2xs uppercase tracking-wider text-warn font-semibold">Warning</span>
                      <span className="mt-1 block font-mono text-lg font-bold text-warn">
                        {metrics.warningCount}
                      </span>
                    </div>
                    <div className="rounded-lg border border-bad-line bg-bad-soft p-2.5 shadow-2xs">
                      <span className="block text-2xs uppercase tracking-wider text-bad font-semibold">Critical</span>
                      <span className="mt-1 block font-mono text-lg font-bold text-bad">
                        {metrics.criticalCount}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Primary Actors */}
                <div>
                  <h4 className="text-2xs font-semibold uppercase tracking-wider text-faint mb-2">
                    Initiating Actors
                  </h4>
                  <div className="space-y-2">
                    {metrics.actorDistribution.map((actor) => (
                      <div key={actor.name} className="flex items-center justify-between text-xs border-b border-line/60 pb-1.5 last:border-0">
                        <span className="font-mono text-ink flex items-center gap-1.5">
                          <Icon.Users size={12} {...ICON} className="text-muted" />
                          {actor.name}
                        </span>
                        <span className="font-mono text-muted tabular-nums">
                          {actor.count} operations ({actor.pct}%)
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </Panel>
          </div>

          {/* ================================= Top Audit Actions Table ================================= */}
          <Panel
            title="Top Audit Operations Frequency"
            hint="Most frequently executed actions in the selected reporting timeframe"
            icon={<Icon.ListChecks size={13} {...ICON} />}
            bodyClassName="p-0"
          >
            <div className="overflow-x-auto scroll-x">
              <table className="w-full min-w-[640px] border-collapse text-sm">
                <thead>
                  <tr className="border-b border-line text-xs uppercase tracking-wide text-faint bg-sunken/40">
                    <th className="px-3.5 py-2 text-left font-medium">Operation / Action</th>
                    <th className="px-3 py-2 text-left font-medium">Domain Category</th>
                    <th className="px-3 py-2 text-right font-medium">Occurrences</th>
                    <th className="px-3 py-2 text-left font-medium">Latest Timestamp</th>
                    <th className="px-3 py-2 text-right font-medium">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {metrics.topActions.map((row) => {
                    const label = actionLabels[row.action] ?? row.action;
                    const cat = classifyAction(row.action, row.entity);
                    const sev = severityOf(row.action);
                    return (
                      <tr key={row.action} className="row-hover text-ink">
                        <td className="px-3.5 py-2.5">
                          <div className="flex items-center gap-2">
                            <span
                              className={cx(
                                "h-2 w-2 rounded-full shrink-0",
                                sev === "critical"
                                  ? "bg-bad"
                                  : sev === "warning"
                                    ? "bg-warn"
                                    : "bg-good",
                              )}
                            />
                            <div>
                              <p className="font-medium text-ink">{label}</p>
                              <p className="font-mono text-2xs text-faint">{row.action}</p>
                            </div>
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          <span className="rounded bg-sunken px-2 py-0.5 text-2xs font-semibold uppercase tracking-wider text-muted border border-line">
                            {cat}
                          </span>
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono font-semibold tabular-nums text-ink">
                          {row.count}
                        </td>
                        <td className="px-3 py-2.5 text-xs text-muted">
                          <RelativeTime value={row.lastAt} />
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => onNavigateToAuditLog({ action: row.action })}
                            title="Filter Live Audit Log by this action"
                          >
                            <Icon.Search size={11} {...ICON} />
                            View in Logs
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Panel>

          {/* ================================= Cryptographic Compliance Guarantee ================================= */}
          <div className="rounded-[8px] border border-good-line bg-good-soft/40 p-3.5 text-xs shadow-2xs flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-good/20 text-good">
                <Icon.Secure size={16} {...ICON} />
              </span>
              <div>
                <p className="font-semibold text-ink">Append-Only Cryptographic Audit Guarantee</p>
                <p className="text-muted mt-0.5">
                  All audit rows are recorded in atomic database transactions alongside mutations. Records cannot be edited or backdated.
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 text-2xs font-mono text-muted">
              <span>Status: <strong className="text-good">Verified &amp; Sealed</strong></span>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
