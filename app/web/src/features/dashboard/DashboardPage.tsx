/**
 * The morning screen.
 *
 * It answers, in this order: is anything wrong, what is stock worth right now, what did it
 * earn, and what is stopping it earning more. Every panel is a link to the screen where
 * the thing can actually be acted on — a dashboard that only tells you is a dashboard you
 * stop opening.
 *
 * Composed from endpoints that already exist rather than one bespoke `/dashboard/everything`:
 * each panel then loads, fails and refreshes on its own, and one slow query cannot blank
 * the screen.
 */

import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { SaleRow } from "../../api/client";
import { Bars, Donut, HBars, useTicker } from "../../components/charts";
import * as Icon from "../../components/icons";
import {
  Age,
  Button,
  EmptyState,
  Grid,
  Page,
  PageBody,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  SkeletonChart,
  SkeletonText,
  SkeletonTiles,
  Stat,
  cx,
  Flag,
  money,
} from "../../components/ui";

const DAY_MS = 86_400_000;

export function DashboardPage() {
  useTicker(60_000);
  const navigate = useNavigate();

  const dashboard = useQuery({
    queryKey: ["dashboard"],
    queryFn: api.dashboard,
    refetchInterval: 60_000,
  });
  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats });
  const overview = useQuery({
    queryKey: ["sell-overview", "dashboard"],
    queryFn: () => api.sellOverview({}),
    refetchInterval: 120_000,
  });
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });

  const since = useMemo(() => new Date(Date.now() - 13 * DAY_MS).toISOString(), []);
  const recentSales = useQuery({
    queryKey: ["sales", "recent-14d"],
    queryFn: () => api.sales({ from_: since, page_size: 200 }),
  });
  const summary = useQuery({
    queryKey: ["sales-summary", "30d"],
    queryFn: () => api.salesSummary({}),
  });
  const runs = useQuery({ queryKey: ["runs"], queryFn: api.runs, refetchInterval: 30_000 });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs, refetchInterval: 60_000 });
  const alerts = useQuery({ queryKey: ["price-alerts"], queryFn: api.priceAlerts });

  /* ---- derived ---------------------------------------------------------- */

  const daily = useMemo(() => byDay(recentSales.data?.items ?? []), [recentSales.data]);

  const availability = useMemo(() => {
    const source = stats.data?.by_availability ?? {};
    const order = [
      "sellable",
      "unverified",
      "held",
      "locked_2fa",
      "offered",
      "sold",
      "quarantined",
    ];
    return order
      .filter((key) => (source[key] ?? 0) > 0)
      .map((key) => ({ label: key, value: source[key] }));
  }, [stats.data]);

  const topCountries = useMemo(() => {
    const rows = overview.data?.countries ?? [];
    return [...rows]
      .filter((row) => row.expected_cents > 0)
      .sort((a, b) => b.expected_cents - a.expected_cents)
      .slice(0, 8)
      .map((row) => ({
        label: row.country.toUpperCase(),
        value: row.expected_cents,
        hint: `${row.count} account(s) · best: ${row.best_buyer ?? "no price"}`,
      }));
  }, [overview.data]);

  const unpriced = overview.data?.unpriced_countries ?? [];
  const staleJobs = (jobs.data ?? []).filter((job) => job.due);
  const lastRun = runs.data?.[0];

  const blockers = useMemo(() => {
    const list: { label: string; count: number; to: string; tone: "warn" | "bad" }[] = [];
    if ((dashboard.data?.needs_attention ?? 0) > 0)
      list.push({
        label: "Sold but still signed in",
        count: dashboard.data!.needs_attention,
        to: "/sell",
        tone: "bad",
      });
    if ((dashboard.data?.unreviewed_unknowns ?? 0) > 0)
      list.push({
        label: "Replies nobody has read",
        count: dashboard.data!.unreviewed_unknowns,
        to: "/sell",
        tone: "warn",
      });
    if ((stats.data?.open_quarantine ?? 0) > 0)
      list.push({
        label: "Quarantined files",
        count: stats.data!.open_quarantine,
        to: "/imports",
        tone: "warn",
      });
    if ((stats.data?.stale ?? 0) > 0)
      list.push({
        label: "Not verified recently",
        count: stats.data!.stale,
        to: "/inventory",
        tone: "warn",
      });
    if ((stats.data?.country_ambiguous ?? 0) > 0)
      list.push({
        label: "No reliable country",
        count: stats.data!.country_ambiguous,
        to: "/inventory",
        tone: "warn",
      });
    if (unpriced.length > 0)
      list.push({ label: "Countries with no price", count: unpriced.length, to: "/prices", tone: "warn" });
    if ((alerts.data?.length ?? 0) > 0)
      list.push({ label: "Price alerts", count: alerts.data!.length, to: "/prices", tone: "warn" });
    if (staleJobs.length > 0)
      list.push({ label: "Scheduled jobs overdue", count: staleJobs.length, to: "/settings", tone: "warn" });
    return list;
  }, [dashboard.data, stats.data, unpriced.length, alerts.data, staleJobs.length]);

  return (
    <Page>
      <PageHeader
        title="Dashboard"
        icon={<Icon.Gauge size={18} />}
        subtitle={
          health.data
            ? `${health.data.accounts} accounts · worker ${health.data.worker_running ? "running" : "stopped"} · safe mode ${health.data.safe_mode ? "on" : "OFF"}`
            : "Loading status"
        }
        actions={
          <>
            <Button onClick={() => navigate("/prices")}>
              <Icon.Tag size={13} />
              Prices
            </Button>
            <Button variant="primary" onClick={() => navigate("/sell")}>
              <Icon.Send size={13} />
              Sell
            </Button>
          </>
        }
      />

      <PageBody className="space-y-4">
        {/* ---------------------------------------------------------- tiles */}
        {dashboard.isLoading || stats.isLoading ? (
          <SkeletonTiles count={4} />
        ) : (
          <Grid cols={4}>
            <Stat
              label="Sellable now"
              value={stats.data?.by_availability.sellable ?? 0}
              tone="good"
              icon={<Icon.Package size={14} />}
              sub={`${dashboard.data?.alive ?? 0} confirmed alive · ${stats.data?.total ?? 0} held in total`}
              onClick={() => navigate("/inventory")}
            />
            <Stat
              label="Stock is worth"
              value={money(overview.data?.expected_total_cents)}
              tone="accent"
              icon={<Icon.Dollar size={14} />}
              sub={
                overview.data
                  ? `best buyer per country · ${overview.data.sellable_total} accounts priced`
                  : "Pricing…"
              }
              loading={overview.isLoading}
              onClick={() => navigate("/sell")}
            />
            <Stat
              label="Earned today"
              value={money(dashboard.data?.earned_today_cents)}
              icon={<Icon.TrendingUp size={14} />}
              sub={`${dashboard.data?.sold_today ?? 0} sold today · ${dashboard.data?.sold_week ?? 0} this week (${money(dashboard.data?.earned_week_cents)})`}
              onClick={() => navigate("/sales")}
            />
            <Stat
              label="Needs attention"
              value={(dashboard.data?.needs_attention ?? 0) + (dashboard.data?.unreviewed_unknowns ?? 0)}
              tone={
                (dashboard.data?.needs_attention ?? 0) > 0
                  ? "bad"
                  : (dashboard.data?.unreviewed_unknowns ?? 0) > 0
                    ? "warn"
                    : "good"
              }
              icon={<Icon.Alert size={14} />}
              sub={`${money(dashboard.data?.unverified_money_cents)} still inside the verification window`}
              onClick={() => navigate("/sell")}
            />
          </Grid>
        )}

        {/* ------------------------------------------------- revenue + mix */}
        <Grid cols={2}>
          <Panel
            title="Revenue, last 14 days"
            icon={<Icon.BarChart size={14} />}
            hint={summary.data ? `30-day net ${summary.data.net_display}` : undefined}
            loading={recentSales.isLoading}
            busy={recentSales.isFetching}
            error={recentSales.error}
            onRetry={() => recentSales.refetch()}
            skeleton={<SkeletonChart />}
            actions={
              <Button variant="ghost" onClick={() => navigate("/sales")}>
                Open
                <Icon.ArrowRight size={13} />
              </Button>
            }
            footer={
              daily.total > 0
                ? `${daily.count} sold in 14 days · ${money(daily.total)} · best day ${money(daily.best)}`
                : "No sales in the last 14 days."
            }
          >
            <Bars
              data={daily.points}
              height={180}
              format={(cents) => money(cents)}
              emptyLabel="No sales in the last 14 days"
            />
          </Panel>

          <Panel
            title="Inventory mix"
            icon={<Icon.Package size={14} />}
            hint={stats.data ? `${stats.data.total} accounts` : undefined}
            loading={stats.isLoading}
            busy={stats.isFetching}
            error={stats.error}
            onRetry={() => stats.refetch()}
            actions={
              <Button variant="ghost" onClick={() => navigate("/inventory")}>
                Open
                <Icon.ArrowRight size={13} />
              </Button>
            }
            footer={
              stats.data
                ? `${stats.data.twofa_gap} with 2FA and no stored password · ${stats.data.imports} imports`
                : undefined
            }
          >
            {availability.length === 0 ? (
              <EmptyState
                title="Nothing imported yet"
                hint="Import a folder of session files and they will appear here."
                icon={<Icon.Package size={20} />}
                compact
              />
            ) : (
              <Donut
                data={availability}
                centerValue={stats.data?.total ?? 0}
                centerLabel="accounts"
                colorFor={(point) => AVAILABILITY_COLOR[point.label] ?? "var(--c-neutral)"}
              />
            )}
          </Panel>
        </Grid>

        {/* ------------------------------------------- opportunity + blockers */}
        <Grid cols={2}>
          <Panel
            title="Where the money is"
            icon={<Icon.Globe size={14} />}
            hint="expected revenue by country, at the best buyer"
            loading={overview.isLoading}
            busy={overview.isFetching}
            error={overview.error}
            onRetry={() => overview.refetch()}
            actions={
              <Button variant="ghost" onClick={() => navigate("/sell")}>
                Plan a run
                <Icon.ArrowRight size={13} />
              </Button>
            }
            footer={
              unpriced.length > 0
                ? `${unpriced.length} countries have stock but no usable price: ${unpriced.slice(0, 8).join(", ").toUpperCase()}${unpriced.length > 8 ? "…" : ""}`
                : "Every country with stock has a price."
            }
          >
            <HBars
              data={topCountries}
              format={(cents) => money(cents)}
              leading={(point) => <Flag iso={point.label} />}
            />
          </Panel>

          <Panel
            title="What is in the way"
            icon={<Icon.Alert size={14} />}
            loading={dashboard.isLoading || stats.isLoading}
            error={dashboard.error}
            onRetry={() => dashboard.refetch()}
            bodyClassName="p-0"
          >
            {blockers.length === 0 ? (
              <EmptyState
                title="Nothing is blocked"
                hint="No unread replies, no quarantine, no stale prices, no overdue jobs."
                icon={<Icon.Check size={20} />}
                compact
              />
            ) : (
              <ul>
                {blockers.map((item) => (
                  <li key={item.label}>
                    <button
                      type="button"
                      onClick={() => navigate(item.to)}
                      className="row-hover flex w-full items-center gap-3 border-b border-line px-4 py-2.5 text-left last:border-0"
                    >
                      <span
                        className={cx(
                          "h-[6px] w-[6px] shrink-0 rounded-full",
                          item.tone === "bad" ? "bg-bad" : "bg-warn",
                        )}
                      />
                      <span className="min-w-0 flex-1 truncate text-[13px] text-ink">
                        {item.label}
                      </span>
                      <span
                        className={cx(
                          "shrink-0 text-[13px] font-semibold tabular-nums",
                          item.tone === "bad" ? "text-bad" : "text-warn",
                        )}
                      >
                        {item.count}
                      </span>
                      <Icon.ChevronRight size={14} className="shrink-0 text-faint" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </Grid>

        {/* --------------------------------------------- buyers + runs + jobs */}
        <Grid cols={3}>
          <Panel
            title="Buyers, last 30 days"
            icon={<Icon.Bot size={14} />}
            loading={summary.isLoading}
            error={summary.error}
            onRetry={() => summary.refetch()}
            actions={
              <Button variant="ghost" onClick={() => navigate("/buyers")}>
                <Icon.ArrowRight size={13} />
              </Button>
            }
          >
            {(summary.data?.per_buyer.length ?? 0) === 0 ? (
              <EmptyState title="No sales in the window" compact icon={<Icon.Receipt size={18} />} />
            ) : (
              <HBars
                data={(summary.data?.per_buyer ?? []).map((row) => ({
                  label: row.buyer,
                  value: row.gross_cents,
                  hint: `${row.sales} sale(s)`,
                }))}
                format={(cents) => money(cents)}
              />
            )}
          </Panel>

          <Panel
            title="Recent runs"
            icon={<Icon.Activity size={14} />}
            loading={runs.isLoading}
            busy={runs.isFetching}
            error={runs.error}
            onRetry={() => runs.refetch()}
            bodyClassName="p-0"
            footer={
              lastRun
                ? `Last run ${lastRun.dry_run ? "was a dry run" : "was live"}, ${lastRun.state}.`
                : undefined
            }
          >
            {(runs.data?.length ?? 0) === 0 ? (
              <EmptyState
                title="No runs yet"
                hint="A dry run is free and tells you what a live one would do."
                icon={<Icon.Play size={18} />}
                compact
              />
            ) : (
              <ul>
                {(runs.data ?? []).slice(0, 6).map((run) => (
                  <li
                    key={run.id}
                    className="row-hover flex items-center gap-2 border-b border-line px-4 py-2 last:border-0"
                  >
                    <Pill
                      value={run.dry_run ? "dry" : "live"}
                      kind="plain"
                      tone={run.dry_run ? "neutral" : "accent"}
                    />
                    <span className="min-w-0 flex-1 truncate text-[12.5px] text-ink">
                      {run.buyer}
                      <span className="ml-1.5 text-faint">#{run.id}</span>
                    </span>
                    <span className="shrink-0 text-[12px] tabular-nums text-muted">
                      {run.sold}/{run.candidate_count}
                    </span>
                    <span className="w-[62px] shrink-0 text-right text-[12px] tabular-nums text-ink">
                      {money(run.earned_cents)}
                    </span>
                    <span className="w-[56px] shrink-0 text-right text-[11px] text-faint">
                      <RelativeTime value={run.started_at} />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          <Panel
            title="Scheduled work"
            icon={<Icon.Clock size={14} />}
            loading={jobs.isLoading}
            busy={jobs.isFetching}
            error={jobs.error}
            onRetry={() => jobs.refetch()}
            bodyClassName="p-0"
            footer={
              staleJobs.length > 0
                ? `${staleJobs.length} overdue — is the worker running?`
                : "Everything has run on time."
            }
          >
            {(jobs.data?.length ?? 0) === 0 ? (
              <SkeletonText lines={3} />
            ) : (
              <ul>
                {(jobs.data ?? []).map((job) => (
                  <li
                    key={job.kind}
                    className="row-hover flex items-center gap-2 border-b border-line px-4 py-2 last:border-0"
                    title={job.description}
                  >
                    <span
                      className={cx(
                        "h-[6px] w-[6px] shrink-0 rounded-full",
                        job.due ? "bg-warn" : "bg-good",
                      )}
                    />
                    <span className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-ink">
                      {job.kind}
                    </span>
                    <span className="shrink-0 text-[11px] text-faint">
                      every {formatEvery(job.every_seconds)}
                    </span>
                    <span className="w-[42px] shrink-0 text-right text-[11.5px]">
                      <Age seconds={job.age_seconds} warnAfter={job.every_seconds} badAfter={job.every_seconds * 3} />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </Grid>
      </PageBody>
    </Page>
  );
}

const AVAILABILITY_COLOR: Record<string, string> = {
  sellable: "var(--c-good)",
  unverified: "var(--c-neutral)",
  held: "var(--c-warn)",
  locked_2fa: "var(--c-warn)",
  offered: "var(--c-accent)",
  sold: "var(--c-info)",
  quarantined: "var(--c-bad)",
};

/** 14 buckets, one per day, including the empty ones — a missing day and a zero day look
 *  different on the chart, and only one of them is interesting. */
function byDay(sales: SaleRow[]) {
  const buckets = new Map<string, number>();
  const labels: { key: string; label: string }[] = [];

  for (let index = 13; index >= 0; index--) {
    const date = new Date(Date.now() - index * DAY_MS);
    const key = date.toISOString().slice(0, 10);
    buckets.set(key, 0);
    labels.push({ key, label: `${date.getDate()}` });
  }

  let count = 0;
  for (const sale of sales) {
    const key = sale.sold_at.slice(0, 10);
    if (!buckets.has(key)) continue;
    buckets.set(key, buckets.get(key)! + sale.price_cents);
    count += 1;
  }

  const points = labels.map(({ key, label }) => ({
    label,
    value: buckets.get(key) ?? 0,
    hint: `${key}: ${money(buckets.get(key) ?? 0)}`,
  }));

  return {
    points,
    count,
    total: points.reduce((sum, point) => sum + point.value, 0),
    best: Math.max(0, ...points.map((point) => point.value)),
  };
}

function formatEvery(seconds: number): string {
  if (seconds % 86400 === 0) return `${seconds / 86400}d`;
  if (seconds % 3600 === 0) return `${seconds / 3600}h`;
  if (seconds % 60 === 0) return `${seconds / 60}m`;
  return `${seconds}s`;
}
