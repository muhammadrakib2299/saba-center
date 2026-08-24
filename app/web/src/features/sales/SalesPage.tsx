/**
 * Sales — the money, defensibly.
 *
 * The date range is always visible and always applied; the predecessor hid history behind a
 * config date and nobody noticed (**C8**).
 *
 * Quoted, paid and the difference sit side by side. A buyer that quotes $0.65 and credits
 * $0.40 is a fact worth seeing rather than absorbing, and the Δ column is the whole reason
 * this screen is not just a list — it is the only place a buyer quietly paying less than it
 * promised becomes visible.
 */

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api, type SaleRow } from "../../api/client";
import { AreaLine, HBars } from "../../components/charts";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import {
  Button,
  CountryCell,
  EmptyState,
  Flag,
  Grid,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  SearchInput,
  Segmented,
  SkeletonChart,
  Stat,
  cx,
  money,
  useTicker,
} from "../../components/ui";

const RANGES = [
  { value: "7", label: "7d" },
  { value: "30", label: "30d" },
  { value: "90", label: "90d" },
  { value: "3650", label: "All" },
] as const;

const DAY_MS = 86_400_000;

export function SalesPage() {
  useTicker(60_000);

  const [range, setRange] = useState<string>("30");
  const [query, setQuery] = useState("");
  const days = Number(range);
  const from = useMemo(() => new Date(Date.now() - days * DAY_MS).toISOString(), [days]);

  const sales = useQuery({
    queryKey: ["sales", days],
    queryFn: () => api.sales({ from_: from, page_size: 200 }),
  });
  const summary = useQuery({
    queryKey: ["sales-summary", days],
    queryFn: () => api.salesSummary({ from_: from }),
  });
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });

  const all = sales.data?.items ?? [];
  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return all;
    return all.filter(
      (sale) =>
        sale.phone_masked.toLowerCase().includes(needle) ||
        sale.buyer.toLowerCase().includes(needle) ||
        (sale.country_iso ?? "").toLowerCase().includes(needle),
    );
  }, [all, query]);

  const daily = useMemo(() => {
    const buckets = Math.min(days, 30);
    const totals = new Map<string, number>();
    for (const sale of all) {
      const key = sale.sold_at.slice(0, 10);
      totals.set(key, (totals.get(key) ?? 0) + sale.price_cents);
    }
    const points = [];
    for (let index = buckets - 1; index >= 0; index--) {
      const date = new Date(Date.now() - index * DAY_MS);
      const key = date.toISOString().slice(0, 10);
      points.push({
        label: `${date.getDate()}`,
        value: totals.get(key) ?? 0,
        hint: date.toLocaleDateString(undefined, { day: "numeric", month: "short" }),
      });
    }
    return points;
  }, [all, days]);

  const shortfalls = useMemo(() => all.filter(delta), [all]);
  const shortfallCents = shortfalls.reduce(
    (sum, sale) => sum + ((sale.quoted_price_cents ?? 0) - sale.price_cents),
    0,
  );
  const pending = all.filter((sale) => !sale.verified_at).length;

  const columns: Column<SaleRow>[] = [
    {
      key: "when",
      header: "When",
      width: "104px",
      sortable: true,
      value: (row) => row.sold_at,
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.sold_at} />
        </span>
      ),
    },
    {
      key: "phone",
      header: "Number",
      width: "132px",
      filter: "text",
      pin: true,
      required: true,
      value: (row) => row.phone_masked,
      render: (row) => <span className="font-mono text-[11.5px] text-ink">{row.phone_masked}</span>,
    },
    {
      key: "country",
      header: "Country",
      width: "88px",
      filter: "select",
      value: (row) => (row.country_iso ?? "").toUpperCase(),
      render: (row) => <CountryCell iso={row.country_iso} />,
    },
    {
      key: "buyer",
      header: "Buyer",
      width: "116px",
      filter: "select",
      sortable: true,
      value: (row) => row.buyer,
      render: (row) => <span className="text-muted">{row.buyer}</span>,
    },
    {
      key: "quoted",
      header: "Quoted",
      width: "82px",
      align: "right",
      sortable: true,
      value: (row) => row.quoted_price_cents ?? 0,
      render: (row) =>
        row.quoted_price_cents !== null ? (
          <span className="tabular-nums text-muted">{money(row.quoted_price_cents)}</span>
        ) : (
          <span className="text-faint">—</span>
        ),
      total: (shown) =>
        money(shown.reduce((sum, row) => sum + (row.quoted_price_cents ?? 0), 0)),
      hideBelow: "md",
    },
    {
      key: "paid",
      header: "Paid",
      width: "82px",
      align: "right",
      sortable: true,
      value: (row) => row.price_cents,
      render: (row) => (
        <span className={cx("font-medium tabular-nums", delta(row) ? "text-warn" : "text-ink")}>
          {row.price_display}
        </span>
      ),
      total: (shown) => money(shown.reduce((sum, row) => sum + row.price_cents, 0)),
    },
    {
      key: "delta",
      header: "Δ",
      width: "74px",
      align: "right",
      sortable: true,
      title: "Paid minus quoted. Negative means the buyer credited less than it promised.",
      value: (row) => (row.quoted_price_cents ? row.price_cents - row.quoted_price_cents : 0),
      total: (shown) => {
        const sum = shown.reduce(
          (acc, row) =>
            acc + (row.quoted_price_cents ? row.price_cents - row.quoted_price_cents : 0),
          0,
        );
        return (
          <span className={sum < 0 ? "text-bad" : sum > 0 ? "text-good" : "text-faint"}>
            {sum === 0 ? "0" : `${sum > 0 ? "+" : ""}${money(sum)}`}
          </span>
        );
      },
      render: (row) => {
        if (!row.quoted_price_cents) return <span className="text-faint">—</span>;
        const difference = row.price_cents - row.quoted_price_cents;
        if (difference === 0) return <span className="text-faint">0</span>;
        return (
          <span
            className={cx(
              "font-semibold tabular-nums",
              difference < 0 ? "text-bad" : "text-good",
            )}
          >
            {difference > 0 ? "+" : ""}
            {money(difference)}
          </span>
        );
      },
    },
    {
      key: "verification",
      header: "Verified",
      width: "96px",
      filter: "select",
      value: (row) => (row.verified_at ? "verified" : "pending"),
      render: (row) =>
        row.verified_at ? (
          <Pill value="verified" kind="plain" tone="good" />
        ) : (
          <Pill value="pending" kind="plain" tone="warn" />
        ),
    },
    {
      key: "source",
      header: "Source",
      width: "80px",
      filter: "select",
      value: (row) => row.source,
      render: (row) => <span className="text-[11px] text-faint">{row.source}</span>,
      hideBelow: "xl",
    },
  ];

  return (
    <Page>
      <PageHeader
        title="Sales"
        icon={<Icon.Sales size={17} {...ICON} />}
        subtitle={
          summary.data
            ? `${summary.data.count} sales since ${new Date(from).toLocaleDateString()}`
            : "Adding it up"
        }
        actions={
          <Button onClick={() => window.open(`/api/v1/sales/export.csv?from_=${from}`, "_blank")}>
            <Icon.Download size={12} {...ICON} />
            Export CSV
          </Button>
        }
        tools={
          <>
            <SearchInput
              className="w-52"
              value={query}
              onChange={setQuery}
              placeholder="Number, buyer or country"
            />
            <Segmented
              value={range}
              onChange={setRange}
              options={RANGES.map((entry) => ({ value: entry.value, label: entry.label }))}
            />
            <span className="text-[11px] text-faint">
              {new Date(from).toLocaleDateString()} → today
            </span>
            <span className="ml-auto text-[11px] tabular-nums text-faint">
              {rows.length} of {all.length} shown
            </span>
          </>
        }
      />

      <PageFill>
        <div className="grid h-full min-h-0 grid-rows-[auto_auto_minmax(0,1fr)] gap-3">
          <Grid cols={4}>
            <Stat
              label="Sales"
              value={summary.data?.count ?? 0}
              icon={<Icon.Sales size={13} {...ICON} />}
              loading={summary.isLoading}
              sub={`${pending} still inside the verification window`}
            />
            <Stat
              label="Net"
              value={summary.data?.net_display ?? "—"}
              tone="good"
              icon={<Icon.Money size={13} {...ICON} />}
              loading={summary.isLoading}
              sub={
                summary.data
                  ? `gross ${money(summary.data.gross_cents)}${summary.data.adjustments_cents !== 0 ? ` · adjustments ${money(summary.data.adjustments_cents)}` : ""}`
                  : undefined
              }
            />
            <Stat
              label="Paid under quote"
              value={money(shortfallCents)}
              tone={shortfallCents > 0 ? "warn" : "good"}
              icon={<Icon.Down size={13} {...ICON} />}
              loading={sales.isLoading}
              sub={
                shortfalls.length
                  ? `${shortfalls.length} sale${shortfalls.length === 1 ? "" : "s"} credited less than quoted`
                  : "every sale paid what was quoted"
              }
            />
            <Stat
              label="Average sale"
              value={money(
                summary.data && summary.data.count
                  ? Math.round(summary.data.gross_cents / summary.data.count)
                  : 0,
              )}
              icon={<Icon.Up size={13} {...ICON} />}
              loading={summary.isLoading}
              sub="gross, across the whole window"
            />
          </Grid>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-[1.6fr_1fr]">
            <Panel
              title="Revenue by day"
              icon={<Icon.Sales size={13} {...ICON} />}
              rise={1}
              loading={sales.isLoading}
              busy={sales.isFetching}
              error={sales.error}
              onRetry={() => sales.refetch()}
              skeleton={<SkeletonChart height={116} />}
            >
              <AreaLine data={daily} height={118} format={(cents) => money(cents)} />
            </Panel>

            <Panel
              title="By buyer, and by country"
              icon={<Icon.Globe size={13} {...ICON} />}
              rise={2}
              loading={summary.isLoading}
              error={summary.error}
              onRetry={() => summary.refetch()}
              bodyClassName="scroll-area p-3"
              className="max-h-[186px]"
            >
              {(summary.data?.per_buyer.length ?? 0) === 0 ? (
                <EmptyState title="Nothing sold in this range" compact />
              ) : (
                <div className="space-y-2.5">
                  <HBars
                    data={(summary.data?.per_buyer ?? []).map((row) => ({
                      label:
                        buyers.data?.find((b) => b.key === row.buyer)?.display_name ?? row.buyer,
                      value: row.gross_cents,
                      hint: `${row.sales} sale(s) · ${money(row.gross_cents)}`,
                    }))}
                    format={(cents) => money(cents)}
                    labelWidth={78}
                  />
                  <div className="border-t border-line pt-2">
                    <HBars
                      data={(summary.data?.per_country ?? []).slice(0, 6).map((row) => ({
                        label: row.country.toUpperCase(),
                        value: row.gross_cents,
                        hint: `${row.sales} sale(s) · ${money(row.gross_cents)}`,
                      }))}
                      format={(cents) => money(cents)}
                      leading={(point) => <Flag iso={point.label} />}
                      labelWidth={62}
                    />
                  </div>
                </div>
              )}
            </Panel>
          </div>

          <Panel
            title="Every sale"
            icon={<Icon.Sales size={13} {...ICON} />}
            fill
            bodyClassName="p-0"
            rise={3}
            busy={sales.isFetching}
            footer="Integer cents at the moment of sale, with the buyer's own line kept as evidence. Nothing here is re-derived from text."
          >
            <DataTable
              id="sales"
              rows={rows}
              columns={columns}
              getKey={(row) => row.id}
              totals
              title={`${rows.length} sale${rows.length === 1 ? "" : "s"} shown`}
              loading={sales.isLoading}
              error={sales.error}
              onRetry={() => sales.refetch()}
              rowTone={(row) => (delta(row) ? "warn" : undefined)}
              dense
              empty={
                <EmptyState
                  title="No sales in this range"
                  hint="Widen the date range, or sell something."
                  icon={<Icon.Sales size={16} {...ICON} />}
                />
              }
            />
          </Panel>
        </div>
      </PageFill>
    </Page>
  );
}

/** True when the buyer credited less than it quoted. */
function delta(sale: SaleRow): boolean {
  return (
    sale.quoted_price_cents !== null &&
    sale.quoted_price_cents > 0 &&
    sale.price_cents < sale.quoted_price_cents
  );
}
