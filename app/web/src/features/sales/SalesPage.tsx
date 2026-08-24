/**
 * Sales — the money, defensibly.
 *
 * The date range is always visible and always applied; the predecessor hid history behind a
 * config date and nobody noticed (**C8**). Quoted and paid sit side by side, because a
 * buyer that quotes $0.65 and credits $0.40 is a fact worth seeing rather than absorbing —
 * the shortfall column is the whole reason this screen is not just a list.
 */

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import { Bars, HBars } from "../../components/charts";
import * as Icon from "../../components/icons";
import {
  Button,
  CountryCell,
  EmptyState,
  Grid,
  Page,
  PageBody,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Segmented,
  SkeletonChart,
  SkeletonRows,
  Stat,
  Td,
  Th,
  cx,
  Flag,
  money,
} from "../../components/ui";

const RANGES = [
  { value: "7", label: "7d", days: 7 },
  { value: "30", label: "30d", days: 30 },
  { value: "90", label: "90d", days: 90 },
  { value: "3650", label: "All", days: 3650 },
] as const;

const DAY_MS = 86_400_000;

export function SalesPage() {
  const [range, setRange] = useState<string>("30");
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

  const rows = sales.data?.items ?? [];

  /** Daily revenue over the window, capped at 30 bars — beyond that the axis is unreadable
   *  and the shape is what matters, not the individual day. */
  const daily = useMemo(() => {
    const buckets = Math.min(days, 30);
    const points: { label: string; value: number; hint: string }[] = [];
    const totals = new Map<string, number>();
    for (const sale of rows) totals.set(sale.sold_at.slice(0, 10), 0);
    for (const sale of rows) {
      const key = sale.sold_at.slice(0, 10);
      totals.set(key, (totals.get(key) ?? 0) + sale.price_cents);
    }
    for (let index = buckets - 1; index >= 0; index--) {
      const date = new Date(Date.now() - index * DAY_MS);
      const key = date.toISOString().slice(0, 10);
      const value = totals.get(key) ?? 0;
      points.push({ label: `${date.getDate()}`, value, hint: `${key}: ${money(value)}` });
    }
    return points;
  }, [rows, days]);

  const shortfalls = useMemo(
    () =>
      rows.filter(
        (sale) =>
          sale.quoted_price_cents !== null &&
          sale.quoted_price_cents > 0 &&
          sale.price_cents < sale.quoted_price_cents,
      ),
    [rows],
  );

  const shortfallCents = shortfalls.reduce(
    (sum, sale) => sum + ((sale.quoted_price_cents ?? 0) - sale.price_cents),
    0,
  );

  const pendingVerification = rows.filter((sale) => !sale.verified_at).length;

  return (
    <Page>
      <PageHeader
        title="Sales"
        icon={<Icon.Receipt size={18} />}
        subtitle={
          summary.data
            ? `${summary.data.count} sales since ${new Date(from).toLocaleDateString()}`
            : "Adding it up"
        }
        actions={
          <Button onClick={() => window.open(`/api/v1/sales/export.csv?from_=${from}`, "_blank")}>
            <Icon.Upload size={13} />
            Export CSV
          </Button>
        }
      >
        <Segmented
          value={range}
          onChange={setRange}
          options={RANGES.map((entry) => ({ value: entry.value, label: entry.label }))}
        />
        <span className="text-[11.5px] text-faint">
          {new Date(from).toLocaleDateString()} → today
        </span>
      </PageHeader>

      <PageBody className="space-y-4">
        <Grid cols={4}>
          <Stat
            label="Sales"
            value={summary.data?.count ?? 0}
            icon={<Icon.Receipt size={14} />}
            loading={summary.isLoading}
          />
          <Stat
            label="Net"
            value={summary.data?.net_display ?? "—"}
            tone="good"
            icon={<Icon.Dollar size={14} />}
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
            icon={<Icon.TrendingUp size={14} />}
            loading={sales.isLoading}
            sub={
              shortfalls.length
                ? `${shortfalls.length} sale${shortfalls.length === 1 ? "" : "s"} credited less than quoted`
                : "every sale paid what was quoted"
            }
          />
          <Stat
            label="Awaiting verification"
            value={pendingVerification}
            tone={pendingVerification > 0 ? "warn" : "good"}
            icon={<Icon.Clock size={14} />}
            loading={sales.isLoading}
            sub="money the buyer can still claw back"
          />
        </Grid>

        <Grid cols={2}>
          <Panel
            title="Revenue by day"
            icon={<Icon.BarChart size={14} />}
            loading={sales.isLoading}
            busy={sales.isFetching}
            error={sales.error}
            onRetry={() => sales.refetch()}
            skeleton={<SkeletonChart />}
          >
            <Bars data={daily} height={170} format={(cents) => money(cents)} />
          </Panel>

          <Panel
            title="By buyer, and by country"
            icon={<Icon.Globe size={14} />}
            loading={summary.isLoading}
            error={summary.error}
            onRetry={() => summary.refetch()}
          >
            {(summary.data?.per_buyer.length ?? 0) === 0 ? (
              <EmptyState title="Nothing sold in this range" compact icon={<Icon.Receipt size={18} />} />
            ) : (
              <div className="space-y-4">
                <div>
                  <p className="mb-2 text-[11px] font-semibold uppercase tracking-[0.04em] text-faint">
                    Buyer
                  </p>
                  <HBars
                    data={(summary.data?.per_buyer ?? []).map((row) => ({
                      label: buyers.data?.find((b) => b.key === row.buyer)?.display_name ?? row.buyer,
                      value: row.gross_cents,
                      hint: `${row.sales} sale(s)`,
                    }))}
                    format={(cents) => money(cents)}
                  />
                </div>
                <div>
                  <p className="mb-2 text-[11px] font-semibold uppercase tracking-[0.04em] text-faint">
                    Country
                  </p>
                  <HBars
                    data={(summary.data?.per_country ?? []).slice(0, 6).map((row) => ({
                      label: row.country.toUpperCase(),
                      value: row.gross_cents,
                      hint: `${row.sales} sale(s)`,
                    }))}
                    format={(cents) => money(cents)}
                    leading={(point) => <Flag iso={point.label} />}
                  />
                </div>
              </div>
            )}
          </Panel>
        </Grid>

        {/* -------------------------------------------------- buyer balances */}
        {!!buyers.data?.some((buyer) => buyer.their_balance_cents !== null) && (
          <Panel
            title="What the buyers say they owe"
            icon={<Icon.Bot size={14} />}
            hint="their books, next to ours"
            bodyClassName="p-0"
          >
            <table className="w-full border-collapse">
              <thead className="thead">
                <tr>
                  <Th>Buyer</Th>
                  <Th align="right" width="120px">
                    Our record
                  </Th>
                  <Th align="right" width="120px">
                    Their balance
                  </Th>
                  <Th align="right" width="110px">
                    Their count
                  </Th>
                  <Th width="120px">Checked</Th>
                </tr>
              </thead>
              <tbody>
                {(buyers.data ?? [])
                  .filter((buyer) => buyer.their_balance_cents !== null)
                  .map((buyer) => (
                    <tr key={buyer.key} className="row-hover">
                      <Td className="font-medium">{buyer.display_name}</Td>
                      <Td align="right">{buyer.revenue_display}</Td>
                      <Td align="right">{money(buyer.their_balance_cents)}</Td>
                      <Td align="right" className="text-muted">
                        {buyer.their_sold_count ?? "—"}
                      </Td>
                      <Td className="text-muted">
                        <RelativeTime value={buyer.their_balance_at} />
                      </Td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </Panel>
        )}

        {/* --------------------------------------------------------- ledger */}
        <Panel
          title="Every sale"
          icon={<Icon.Receipt size={14} />}
          hint={`${rows.length} shown${(sales.data?.total ?? 0) > rows.length ? ` of ${sales.data?.total}` : ""}`}
          loading={sales.isLoading}
          busy={sales.isFetching}
          error={sales.error}
          onRetry={() => sales.refetch()}
          skeleton={<SkeletonRows rows={10} cols={6} />}
          bodyClassName="p-0"
          footer="Prices are stored as integer cents at the moment of sale, with the buyer's own line kept as evidence. Nothing here is re-derived from text."
        >
          {rows.length === 0 ? (
            <EmptyState
              title="No sales in this range"
              hint="Widen the date range, or sell something."
              icon={<Icon.Receipt size={20} />}
            />
          ) : (
            <table className="w-full border-collapse">
              <thead className="thead">
                <tr>
                  <Th width="100px">When</Th>
                  <Th width="140px">Number</Th>
                  <Th width="100px">Country</Th>
                  <Th width="110px">Buyer</Th>
                  <Th align="right" width="90px">
                    Quoted
                  </Th>
                  <Th align="right" width="90px">
                    Paid
                  </Th>
                  <Th width="110px">Verification</Th>
                  <Th>Source</Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((sale) => {
                  const shortfall =
                    sale.quoted_price_cents !== null &&
                    sale.quoted_price_cents > 0 &&
                    sale.price_cents < sale.quoted_price_cents;
                  return (
                    <tr key={sale.id} className="row-hover">
                      <Td className="text-muted">
                        <RelativeTime value={sale.sold_at} />
                      </Td>
                      <Td className="font-mono text-[12px]">{sale.phone_masked}</Td>
                      <Td>
                        <CountryCell iso={sale.country_iso} />
                      </Td>
                      <Td className="text-muted">{sale.buyer}</Td>
                      <Td align="right" className="text-muted">
                        {sale.quoted_price_cents !== null ? money(sale.quoted_price_cents) : "—"}
                      </Td>
                      <Td
                        align="right"
                        className={cx("font-medium", shortfall ? "text-warn" : "text-ink")}
                        title={
                          shortfall
                            ? `Quoted ${money(sale.quoted_price_cents)}, paid ${sale.price_display}`
                            : undefined
                        }
                      >
                        {sale.price_display}
                      </Td>
                      <Td>
                        {sale.verified_at ? (
                          <Pill value="verified" kind="plain" tone="good" />
                        ) : (
                          <Pill value="pending" kind="plain" tone="warn" />
                        )}
                      </Td>
                      <Td className="text-[11.5px] text-faint">{sale.source}</Td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Panel>
      </PageBody>
    </Page>
  );
}
