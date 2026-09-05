/**
 * What a country is worth, over time — the price the buyers advertised, and what we were
 * actually paid, on one axis (D58).
 *
 * The operator asked for "a pricing up and down graph" on the Sales page. The question it
 * answers is *is this country still worth selling into, and to whom*: a step line per buyer
 * out of `buyer_price_history`, which had taken a row on every observation since June and
 * had been drawn nowhere, with each priced sale in that country dotted at the price paid.
 * A dot under its line is a buyer paying less than it promised — the same fact the *Paid
 * under quote* tile counts, seen where it happened.
 *
 * The country comes from the window: the four with the most sales are one click each, and
 * the rest are a list. The range follows the page's own, never shorter than a week — a
 * 24-hour ledger window is the right question for money and the wrong one for a price line.
 */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import { Lines, type LineDot, type LineSeries } from "../../components/charts";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  EmptyState,
  Flag,
  Panel,
  Segmented,
  SkeletonChart,
  cx,
  money,
  selectClass,
} from "../../components/ui";

export function PricePanel({
  countries,
  days,
  seller,
}: {
  /** The window's countries, most sales first. `??` is a sale with no country. */
  countries: { country: string; sales: number }[];
  days: number;
  seller?: string;
}) {
  const [picked, setPicked] = useState<string | null>(null);
  const known = countries.filter((row) => row.country !== "??");
  const top = known.slice(0, 4);
  const iso = picked ?? top[0]?.country ?? null;
  const chartDays = Math.min(Math.max(days, 7), 365);

  const history = useQuery({
    queryKey: ["price-history", iso, chartDays, seller ?? ""],
    queryFn: () => api.priceHistory(iso as string, chartDays, seller),
    enabled: iso !== null,
  });

  const series: LineSeries[] = (history.data?.series ?? []).map((row) => ({
    key: row.buyer,
    label: row.display_name,
    points: row.points.map((point) => ({ t: Date.parse(point.at), value: point.price_cents })),
  }));
  const dots: LineDot[] = (history.data?.sales ?? []).map((sale) => ({
    t: Date.parse(sale.at),
    value: sale.price_cents,
    series: sale.buyer,
    label: `${money(sale.price_cents)} paid`,
    hint: [
      history.data?.series.find((row) => row.buyer === sale.buyer)?.display_name ?? sale.buyer,
      sale.quoted_price_cents !== null && sale.quoted_price_cents !== sale.price_cents
        ? `quoted ${money(sale.quoted_price_cents)}`
        : null,
      sale.verified ? "verified" : "pending",
      new Date(sale.at).toLocaleString(),
    ]
      .filter(Boolean)
      .join(" · "),
    hollow: !sale.verified,
  }));

  return (
    <Panel
      title={iso ? `What ${countryName(iso)} is worth` : "What a country is worth"}
      hint="each buyer's advertised price as a step, and every sale there at the price paid"
      icon={<Icon.Prices size={13} {...ICON} />}
      rise={2}
      loading={history.isLoading && iso !== null}
      busy={history.isFetching}
      error={history.error}
      onRetry={() => history.refetch()}
      skeleton={<SkeletonChart height={150} />}
      actions={
        known.length > 0 && (
          <span className="flex items-center gap-2">
            <Segmented
              size="sm"
              ariaLabel="Country"
              value={iso ?? ""}
              onChange={(next) => setPicked(next)}
              options={top.map((row) => ({
                value: row.country,
                label: (
                  <span className="inline-flex items-center gap-1">
                    <Flag iso={row.country} />
                    {row.country.toUpperCase()}
                  </span>
                ),
                title: `${countryName(row.country)} · ${row.sales} sale(s) in this range`,
                count: row.sales,
              }))}
            />
            {known.length > top.length && (
              <select
                className={cx(selectClass, "h-[26px] py-0 text-[11.5px]")}
                value={iso ?? ""}
                onChange={(event) => setPicked(event.target.value)}
                aria-label="Another country"
              >
                {known.map((row) => (
                  <option key={row.country} value={row.country}>
                    {countryName(row.country)} · {row.sales}
                  </option>
                ))}
              </select>
            )}
          </span>
        )
      }
      footer={
        history.data && history.data.series.length > 0 ? (
          <span className="flex flex-wrap gap-x-4 gap-y-1">
            {history.data.series.map((row) => (
              <span key={row.buyer}>
                {row.display_name}{" "}
                <span className="font-mono tabular-nums text-ink">
                  {row.current_cents !== null ? money(row.current_cents) : "—"}
                </span>
                {row.change_cents ? (
                  <span
                    className={cx(
                      "ml-1 font-mono tabular-nums",
                      row.change_cents > 0 ? "text-good" : "text-bad",
                    )}
                    title={
                      row.changed_at
                        ? `last moved ${new Date(row.changed_at).toLocaleString()}`
                        : undefined
                    }
                  >
                    {row.change_cents > 0 ? "▲" : "▼"} {money(Math.abs(row.change_cents))} over{" "}
                    {history.data?.days}d
                  </span>
                ) : (
                  <span className="ml-1 text-faint">flat over {history.data?.days}d</span>
                )}
              </span>
            ))}
            {dots.length > 0 && (
              <span className="text-faint">
                {dots.length} sale{dots.length === 1 ? "" : "s"} dotted · hollow is still pending
              </span>
            )}
          </span>
        ) : undefined
      }
    >
      {iso === null ? (
        <EmptyState title="Nothing sold in this range" compact />
      ) : history.data && series.length === 0 ? (
        <EmptyState
          title={`No price on record for ${countryName(iso)}`}
          hint="No buyer has published a price for it in this range."
          compact
        />
      ) : history.data ? (
        <Lines
          series={series}
          dots={dots}
          height={150}
          format={(cents) => money(cents)}
          from={Date.parse(history.data.since)}
          to={Date.now()}
        />
      ) : null}
    </Panel>
  );
}
