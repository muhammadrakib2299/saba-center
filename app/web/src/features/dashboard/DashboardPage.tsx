/**
 * The morning screen.
 *
 * It answers, in order: is anything wrong, what is stock worth, what did it earn, and what
 * is stopping it earning more. Every panel links to the screen where the thing can actually
 * be acted on — a dashboard that only tells you is a dashboard you stop opening.
 *
 * It fits the window. The tiles are a fixed band; below them two columns each fill the rest
 * and scroll inside themselves. The previous version was a tall stack that pushed half its
 * panels below the fold, which meant the "what is in the way" list — the one panel with a
 * job to do — was the one you had to scroll to find.
 *
 * Composed from endpoints that already exist rather than one bespoke aggregate, so each
 * panel loads, fails and refreshes on its own and one slow query cannot blank the screen.
 */

import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api, type SellOverview } from "../../api/client";
import { AreaLine, Donut, HBars, Sparkline } from "../../components/charts";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  AVAILABILITY_LABEL,
  Age,
  Button,
  EmptyState,
  Flag,
  Grid,
  Page,
  PageFill,
  PageHeader,
  Panel,
  SkeletonChart,
  SkeletonTiles,
  Stat,
  cx,
  money,
  plural,
  useTicker,
} from "../../components/ui";
import { effectiveDefault } from "../profile/accounts";
import {
  GettingStarted,
  checklistHidden,
  setChecklistHidden,
  useOnboarding,
} from "../onboarding/GettingStarted";
import { Tooltip } from "../../components/tooltip";

/** A server figure as the screen spells it; not known yet is a dash, not zero. */
function figure(value: number | null | undefined, format: (value: number) => string): string {
  return typeof value === "number" && Number.isFinite(value) ? format(value) : "—";
}

const DAY_MS = 86_400_000;

/** Who would take a country's accounts. The best buyer alone when it takes them all; otherwise
 *  each buyer's share — what it says it still wants — and what nobody wants right now, so the
 *  worth beside it reads as the sum it is rather than best price × every account. */
function whoTakes(row: SellOverview["countries"][number]): string {
  const shares = row.allocation ?? [];
  if (shares.length <= 1 && !row.unplaced) return `best: ${row.best_buyer ?? "no price"}`;
  const parts = shares.map((share) => `${share.buyer} ${share.count}`);
  if (row.unplaced) parts.push(`${row.unplaced} not wanted now`);
  return parts.join(", ");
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

export function DashboardPage() {
  useTicker(60_000);
  const navigate = useNavigate();
  const onboarding = useOnboarding();
  const [hidden, setHidden] = useState(checklistHidden);
  // Help → *Getting-started checklist* arrives with `?checklist=1` (todo.md §10): the panel is
  // drawn again even when every step is done — its footer promises exactly that — and un-hidden
  // even when this page was already open, since `hidden` is read from storage once, on mount.
  const [params, setParams] = useSearchParams();
  const [asked, setAsked] = useState(false);
  useEffect(() => {
    if (params.get("checklist") !== "1") return;
    setChecklistHidden(false);
    setHidden(false);
    setAsked(true);
    const next = new URLSearchParams(params);
    next.delete("checklist");
    setParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.get("checklist")]);
  const showChecklist = !!onboarding.data && !hidden && (!onboarding.data.complete || asked);

  /* Which account this screen is about.
   *
   * The Sales page has opened on the default connected account since §175. The Dashboard
   * counted **every sale on the books** and said so nowhere, so while every account existed
   * the two agreed and on the day one was deleted they did not: 809 of 941 sales stopped
   * being traceable, and the tiles read $566.17 over thirty days where the Sales page read
   * $85.28. Same rule, same account, same numbers now (§199). */
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });
  const followed = effectiveDefault(sellers.data ?? []);
  // `here` — every account the app still holds — until the seller list has arrived or there
  // is no default to follow. Never omitted: that means *every sale ever booked*, which is the
  // reading this page has just stopped doing.
  const seller = followed?.phone ?? "here";

  const dashboard = useQuery({
    queryKey: ["dashboard", seller],
    queryFn: () => api.dashboard(seller),
    refetchInterval: 60_000,
  });
  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats });
  const overview = useQuery({
    queryKey: ["sell-overview", "dashboard"],
    queryFn: () => api.sellOverview({}),
    refetchInterval: 120_000,
  });
  const notices = useQuery({
    queryKey: ["notifications"],
    queryFn: api.notifications,
    refetchInterval: 60_000,
  });
  /* Standing states only. The feed also carries the news (D65) — a run finished, a buyer
     credited — and that is the bell's; this panel is "what is in the way". */
  const blocking = useMemo(
    () => (notices.data ?? []).filter((notice) => notice.kind !== "event"),
    [notices.data],
  );

  const since = useMemo(() => new Date(Date.now() - 13 * DAY_MS).toISOString(), []);
  /* The fortnight, aggregated by the server.
   *
   * This asked for `page_size: 200` raw sales and bucketed them here — and two hundred is the
   * page size, so a fortnight holding more than that produced a chart, a footer and a
   * week-over-week badge all built from a truncated page. The footer said so and nobody
   * read it: *"200 sold in 14 days"*, exactly the limit, on a screen whose own tile claimed
   * 281 in seven days. `/sales/summary` has carried a per-day series all along, over the
   * whole window and by the same definitions the table filter uses (§199). */
  const fortnight = useQuery({
    queryKey: ["sales-summary", "14d", seller],
    queryFn: () => api.salesSummary({ from_: since, seller }),
  });
  // The thirty days are asked for, not inherited.
  //
  // This passed no `from_` and leant on the endpoint's own default being 30 days, while the
  // tile below it says "30-day net" out loud. The default is now the whole ledger (a window
  // that silently truncates is the C8 bug the sales module was written to avoid), so the one
  // caller that genuinely wants a month has to name it — otherwise the label would quietly
  // start describing ten years.
  const thirtyDays = useMemo(() => new Date(Date.now() - 30 * DAY_MS).toISOString(), []);
  const summary = useQuery({
    queryKey: ["sales-summary", "30d", seller],
    // Same account as the chart it labels and the tiles above it (§199).
    queryFn: () => api.salesSummary({ from_: thirtyDays, seller }),
  });
  const runs = useQuery({ queryKey: ["runs"], queryFn: api.runs, refetchInterval: 30_000 });

  /* ---- derived ---------------------------------------------------------- */

  const daily = useMemo(() => byDay(fortnight.data?.daily ?? []), [fortnight.data]);

  /* The slices carry the app's own words, not the enum's. `id` stays the state, because
     that is what the colour and the link to Inventory are chosen by. */
  const availability = useMemo(() => {
    const source = stats.data?.by_availability ?? {};
    return ["sellable", "unverified", "held", "locked_2fa", "offered", "sold", "quarantined"]
      .filter((key) => (source[key] ?? 0) > 0)
      .map((key) => ({ id: key, label: AVAILABILITY_LABEL[key] ?? key, value: source[key] }));
  }, [stats.data]);

  const topCountries = useMemo(
    () =>
      [...(overview.data?.countries ?? [])]
        .filter((row) => row.expected_cents > 0)
        .sort((a, b) => b.expected_cents - a.expected_cents)
        .slice(0, 10)
        .map((row) => ({
          label: countryName(row.country),
          iso: row.country,
          value: row.expected_cents,
          hint: `${row.count} account(s) · ${whoTakes(row)} · ${money(row.expected_cents)}`,
        })),
    [overview.data],
  );

  /** Week over week, so the headline number has a direction as well as a size.
   *
   *  Off the same fourteen buckets the chart draws, which is what makes the badge and the
   *  line agree. It used to be summed from a 200-row page while the headline above it came
   *  from a different population entirely, and read **↗2794%**. */
  const weekDelta = useMemo(() => {
    const points = daily.points;
    if (points.length < 14) return null;
    const thisWeek = points.slice(7).reduce((sum, point) => sum + point.value, 0);
    const lastWeek = points.slice(0, 7).reduce((sum, point) => sum + point.value, 0);
    if (!lastWeek) return null;
    return {
      value: Math.round(((thisWeek - lastWeek) / lastWeek) * 100),
      label: `${money(thisWeek)} this week against ${money(lastWeek)} the week before`,
    };
  }, [daily]);

  const unpriced = overview.data?.unpriced_countries ?? [];
  const lastRun = runs.data?.[0];

  return (
    <Page>
      <PageHeader
        title={<h1 className="sr-only">Dashboard</h1>}
        // No actions. *Prices* and *Plan a run* were both a click to a page the rail already
        // reaches in one, so the header spent its most valuable corner repeating the
        // navigation. The route into a run that is *not* duplicated — straight from the
        // country worth running — is still on "Where the money is" below.
      />

      <PageFill flush className="scroll-area flex-1">
        <div className="flex min-h-full flex-col">
          {showChecklist && onboarding.data && (
            <div className="border-b border-line bg-surface/30 px-3 sm:px-4 py-2.5">
              <GettingStarted
                data={onboarding.data}
                onHide={() => {
                  setChecklistHidden(true);
                  setHidden(true);
                }}
              />
            </div>
          )}

          {/* ------------------------------------------------------- tiles */}
          <div className="border-b border-line bg-surface/40 px-3 sm:px-4 py-2.5 sm:py-3">
            {dashboard.isLoading || stats.isLoading ? (
              <SkeletonTiles count={5} />
            ) : (
              <Grid cols={5}>
                <Stat
                  label="Sellable now"
                  value={String(stats.data?.by_availability.sellable ?? 0)}
                  tone="good"
                  icon={<Icon.Inventory size={13} {...ICON} />}
                  breakdown={[
                    { label: "Not yet verified", value: stats.data?.by_availability.unverified ?? 0 },
                    {
                      label: "Held back",
                      value:
                        (stats.data?.by_availability.held ?? 0) +
                        (stats.data?.by_availability.locked_2fa ?? 0),
                      tone: "warn",
                    },
                    { label: "Alive in total", value: dashboard.data?.alive ?? 0, tone: "good" },
                  ]}
                  onClick={() => navigate("/inventory?availability=sellable")}
                />
                <Stat
                  label="Stock is worth"
                  value={figure(overview.data?.expected_total_cents, money)}
                  tone="accent"
                  icon={<Icon.Money size={13} {...ICON} />}
                  sub="each country routed to whoever pays most"
                  loading={overview.isLoading}
                  onClick={() => navigate("/inventory")}
                />
                <Stat
                  label="Received today"
                  value={figure(dashboard.data?.verified_today_cents, money)}
                  tone="good"
                  icon={<Icon.Up size={13} {...ICON} />}
                  delta={weekDelta}
                  breakdown={[
                    { label: "Sold today", value: dashboard.data?.sold_today ?? 0 },
                    {
                      label: "Awaiting confirmation",
                      value: money(
                        (dashboard.data?.earned_today_cents ?? 0) -
                          (dashboard.data?.verified_today_cents ?? 0),
                      ),
                      tone:
                        (dashboard.data?.earned_today_cents ?? 0) >
                        (dashboard.data?.verified_today_cents ?? 0)
                          ? "warn"
                          : undefined,
                    },
                    {
                      label: "This week, received",
                      value: `${dashboard.data?.sold_week ?? 0} · ${money(dashboard.data?.verified_week_cents)}`,
                    },
                  ]}
                  chart={<Sparkline values={daily.points.map((point) => point.value)} height={22} />}
                  onClick={() => navigate("/sales")}
                />
                <Stat
                  label="Price age"
                  value={
                    overview.data?.price_age_seconds !== null &&
                    overview.data?.price_age_seconds !== undefined ? (
                      <Age seconds={overview.data.price_age_seconds} />
                    ) : (
                      "—"
                    )
                  }
                  icon={<Icon.Clock size={13} {...ICON} />}
                  loading={overview.isLoading}
                  sub={
                    unpriced.length
                      ? `${plural(unpriced.length, "country", "countries")} ${
                          unpriced.length === 1 ? "holds" : "hold"
                        } stock with no usable price`
                      : "every country with stock is priced"
                  }
                  onClick={() => navigate("/prices")}
                />
                <Stat
                  label="Needs attention"
                  value={String(
                    (dashboard.data?.needs_attention ?? 0) + (dashboard.data?.unreviewed_unknowns ?? 0),
                  )}
                  tone={
                    (dashboard.data?.needs_attention ?? 0) > 0
                      ? "bad"
                      : (dashboard.data?.unreviewed_unknowns ?? 0) > 0
                        ? "warn"
                        : "good"
                  }
                  icon={<Icon.Alert size={13} {...ICON} />}
                  breakdown={[
                    {
                      label: "Flagged in a run",
                      value: dashboard.data?.needs_attention ?? 0,
                      tone: (dashboard.data?.needs_attention ?? 0) > 0 ? "bad" : undefined,
                    },
                    {
                      label: "Replies unread",
                      value: dashboard.data?.unreviewed_unknowns ?? 0,
                      tone: (dashboard.data?.unreviewed_unknowns ?? 0) > 0 ? "warn" : undefined,
                    },
                    {
                      label: "Unconfirmed money",
                      value: money(dashboard.data?.unverified_money_cents),
                    },
                  ]}
                  onClick={() => navigate("/runs")}
                />
              </Grid>
            )}
          </div>

          {/* ------------------------------------------------ the two columns */}
          <div className="flex-1 p-2.5 sm:p-3 md:p-3.5">
            <div
              className="grid min-h-0 grid-cols-1 gap-2.5 sm:gap-3 lg:grid-cols-[1.45fr_1fr] 2xl:grid-cols-[1.5fr_1fr] lg:min-h-[480px]"
            >
            {/* left */}
            <div className="grid min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-3">
              <Panel
                title="Revenue, last 14 days"
                icon={<Icon.Sales size={13} {...ICON} />}
                // Received and owed, not one figure. `net_display` is every sale in the window
                // added together, which includes money still inside a verification window and
                // still refusable — on a dashboard hint that reads as cash in hand.
                hint={
                  summary.data
                    ? `30 days · ${money(summary.data.verified_cents)} received${
                        summary.data.pending_cents
                          ? ` · ${money(summary.data.pending_cents)} pending`
                          : ""
                      }`
                    : undefined
                }
                loading={fortnight.isLoading}
                busy={fortnight.isFetching}
                error={fortnight.error}
                onRetry={() => fortnight.refetch()}
                skeleton={<SkeletonChart height={140} />}
                actions={
                  <Button variant="ghost" size="sm" onClick={() => navigate("/sales")}>
                    Open
                    <Icon.ArrowRight size={12} {...ICON} />
                  </Button>
                }
                footer={
                  daily.total > 0
                    ? `${daily.count} sold in 14 days · ${money(daily.total)} · best day ${money(daily.best)}`
                    : "No sales in the last 14 days."
                }
              >
                <AreaLine data={daily.points} height={142} format={(cents) => money(cents)} />
              </Panel>

              <Panel
                title="Where the money is"
                icon={<Icon.Globe size={13} {...ICON} />}
                hint="expected revenue by country, at the best buyer"
                fill
                loading={overview.isLoading}
                busy={overview.isFetching}
                error={overview.error}
                onRetry={() => overview.refetch()}
                actions={
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => navigate("/inventory?availability=sellable")}
                  >
                    Plan a run
                    <Icon.ArrowRight size={12} {...ICON} />
                  </Button>
                }
                footer={
                  unpriced.length > 0
                    ? `No usable price for ${unpriced.slice(0, 10).join(", ").toUpperCase()}${unpriced.length > 10 ? "…" : ""}`
                    : "Every country with stock has a price."
                }
              >
                {topCountries.length === 0 ? (
                  <EmptyState
                    title="Nothing priced yet"
                    hint="Refresh prices, then this ranks where the value sits."
                    icon={<Icon.Prices size={16} {...ICON} />}
                    compact
                  />
                ) : (
                  /* Clickable, like every slice of the donut in the column beside it.
                     This panel answers *which country is worth running next* and then left
                     the operator to find that country themselves in a list of everything —
                     while its own action button, **Plan a run**, went to the same unfiltered
                     page. A bar now opens Inventory on its own country's sellable stock,
                     which is the run it was recommending (§198). */
                  <HBars
                    data={topCountries}
                    format={(cents) => money(cents)}
                    leading={(point) => (
                      <Flag iso={(point as { iso?: string }).iso ?? null} size={16} className="mr-1.5 align-middle" />
                    )}
                    labelWidth={118}
                    onBar={(point) => {
                      const iso = (point as { iso?: string }).iso;
                      navigate(
                        iso
                          ? `/inventory?availability=sellable&country=${encodeURIComponent(iso)}`
                          : "/inventory?availability=sellable",
                      );
                    }}
                  />
                )}
              </Panel>
            </div>

            {/* right */}
            <div className="grid min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-3">
              <Panel
                title="Inventory mix"
                icon={<Icon.Inventory size={13} {...ICON} />}
                hint={stats.data ? `${stats.data.total} accounts` : undefined}
                loading={stats.isLoading}
                busy={stats.isFetching}
                error={stats.error}
                onRetry={() => stats.refetch()}
                footer={
                  stats.data
                    ? `${stats.data.twofa_gap} with a 2FA gap · ${stats.data.imports} import(s)`
                    : undefined
                }
              >
                {availability.length === 0 ? (
                  <EmptyState
                    title="Nothing imported yet"
                    hint="Import a folder of session files and it appears here."
                    icon={<Icon.Inventory size={16} {...ICON} />}
                    compact
                  />
                ) : (
                  <Donut
                    data={availability}
                    centerValue={stats.data?.total ?? 0}
                    centerLabel="accounts"
                    colorFor={(point) => AVAILABILITY_COLOR[point.id ?? point.label] ?? "var(--c-neutral)"}
                    onSlice={(point) => {
                      const state = point.id ?? point.label;
                      // 2FA-locked stock is one half of Inventory's *2FA Waiting* tab (D59) and
                      // has no tab of its own; linked as a bare availability, it opened a table
                      // with no tab lit and nothing on screen naming the filter (§271).
                      navigate(
                        state === "locked_2fa"
                          ? "/inventory?twofa_waiting=true"
                          : `/inventory?availability=${state}`,
                      );
                    }}
                  />
                )}
              </Panel>

              <Panel
                title="What is in the way"
                icon={<Icon.Alert size={13} {...ICON} />}
                hint={blocking.length ? `${blocking.length} open` : undefined}
                fill
                bodyClassName="p-0"
                loading={notices.isLoading}
                busy={notices.isFetching}
                error={notices.error}
                onRetry={() => notices.refetch()}
                footer={
                  lastRun ? (
                    <Tooltip tip="Open this run in the console">
                      <button
                        type="button"
                        className="press text-left hover:text-ink"
                        onClick={() => navigate(`/inventory?run=${lastRun.id}`)}
                      >
                        {/* `booked`, not `sold`. A sold *verdict* is the buyer saying it has
                            paid, and TG-Lion says that eighteen hours after the receipt — so
                            this line read "0/1 sold" over a run that handed an account over,
                            signed it out and booked $0.40. The console has counted it this way
                            all along; the server now answers the question once, for both. */}
                        Last run: {lastRun.buyer} #{lastRun.id}, {lastRun.dry_run ? "dry" : "live"},{" "}
                        {lastRun.state} — {lastRun.booked}/{lastRun.candidate_count} sold
                        {lastRun.booked > 0 ? ` · ${money(lastRun.booked_cents)}` : ""}
                        <Icon.ChevronRight size={11} {...ICON} className="ml-0.5 inline align-[-1px] text-faint" />
                      </button>
                    </Tooltip>
                  ) : (
                    "No runs yet."
                  )
                }
              >
                {blocking.length === 0 ? (
                  <EmptyState
                    title="Nothing is blocked"
                    hint="No flagged offers, no unread replies, no stale prices, no dead exits."
                    icon={<Icon.Ok size={16} {...ICON} />}
                  />
                ) : (
                  <ul>
                    {blocking.map((notice) => (
                      <li key={notice.key}>
                        <button
                          type="button"
                          onClick={() => navigate(notice.to)}
                          className="press row-hover flex w-full items-start gap-2.5 border-b border-line px-3 py-2 text-left last:border-0"
                        >
                          <span
                            className={cx(
                              "mt-[5px] h-[6px] w-[6px] shrink-0 rounded-full",
                              notice.severity === "critical"
                                ? "bg-bad"
                                : notice.severity === "warning"
                                  ? "bg-warn"
                                  : "bg-accent",
                            )}
                          />
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-base font-medium text-ink">
                              {notice.title}
                            </span>
                            <span className="mt-0.5 block text-xs leading-snug text-muted">
                              {notice.detail}
                            </span>
                          </span>
                          <span
                            className={cx(
                              "shrink-0 text-base font-semibold font-mono tabular-nums",
                              notice.severity === "critical"
                                ? "text-bad"
                                : notice.severity === "warning"
                                  ? "text-warn"
                                  : "text-accent",
                            )}
                          >
                            {notice.count || ""}
                          </span>
                          <Icon.ChevronRight
                            size={13}
                            {...ICON}
                            className="mt-0.5 shrink-0 text-faint"
                          />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
            </div>
          </div>
        </div>
      </div>
    </PageFill>
  </Page>
  );
}

/** 14 buckets, one per day, including the empty ones — a missing day and a zero day look
 *  different on the chart, and only one of them is interesting.
 *
 *  Takes the server's own per-day series (`/sales/summary`.`daily`), which is already net of
 *  adjustments and already covers the whole window. It used to take a page of raw sales and
 *  add them up here, which worked until the window held more than one page (§199). */
function byDay(rows: { day: string; net_cents: number; count: number }[]) {
  const buckets = new Map<string, number>();
  const labels: { key: string; label: string }[] = [];

  for (let index = 13; index >= 0; index--) {
    const date = new Date(Date.now() - index * DAY_MS);
    const key = date.toISOString().slice(0, 10);
    buckets.set(key, 0);
    // UTC, like the key: the server buckets by the UTC date of `sold_at`.
    labels.push({ key, label: `${date.getUTCDate()}` });
  }

  let count = 0;
  for (const row of rows) {
    const key = row.day.slice(0, 10);
    if (!buckets.has(key)) continue;
    // Net, like /sales/summary and the Sales table. A corrected sale is worth what it
    // earned, not what the buyer first said.
    buckets.set(key, buckets.get(key)! + row.net_cents);
    count += row.count;
  }

  const points = labels.map(({ key, label }) => ({
    label,
    value: buckets.get(key) ?? 0,
    hint: new Date(key).toLocaleDateString(undefined, { day: "numeric", month: "short" }),
  }));

  return {
    points,
    count,
    total: points.reduce((sum, point) => sum + point.value, 0),
    best: Math.max(0, ...points.map((point) => point.value)),
  };
}
