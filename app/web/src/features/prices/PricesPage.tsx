/**
 * Prices — the screen that decides where stock goes.
 *
 * Three ways in, all ending in the same table: **hourly** on its own through the connected
 * account, **on demand** with the refresh button, and **pasted** when a buyer answers
 * somewhere the app cannot reach.
 *
 * The matrix carries one column per active buyer, built at render time — adding a fourth
 * buyer widens the table rather than needing a release. Beside the prices sit the two facts
 * that turn a price list into a decision: how many accounts we **hold** for that country,
 * and how many that buyer still **wants**. A high price for a country we hold nothing in is
 * not an opportunity, and neither is a good price from a buyer who wants two.
 *
 * A stale price routes stock to the wrong buyer, so age is never hidden, and a line that
 * failed to parse appears rather than disappearing: the old price was kept (**B29**).
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type BuyerSummary, type PriceChange, type PriceRow } from "../../api/client";
import { useLiveState } from "../../api/live";
import { Sparkline } from "../../components/charts";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  CountryCell,
  EmptyState,
  Field,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Segmented,
  cx,
  inputClass,
  money,
  problemOf,
  useTicker,
} from "../../components/ui";
import { LiveDot, PricePulse } from "./PricePulse";

/** The parser's codes, in the operator's words. */
const ALERT_WORD: Record<string, string> = {
  parse_failed: "unreadable",
  delisted: "delisted",
  price_drop: "price cut",
};

type MatrixRow = {
  iso: string;
  byBuyer: Record<string, PriceRow>;
  stock: number;
  best: number;
  bestBuyer: string | null;
  spread: number;
  wanted: number | null;
  /** Thirty daily closes of the best buyer's price — a line for the Trend cell. */
  trend: number[];
};

/** The three codes `price_sync` actually writes.
 *
 *  Everything except `price_drop` was labelled "unreadable" before, so a country the buyer
 *  had *delisted* — read perfectly well, and a reason to stop routing stock there — was
 *  reported to the operator as a parse failure. */
export function PricesPage() {
  useTicker(60_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  const [pasting, setPasting] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [query, setQuery] = useState("");
  const [refreshing, setRefreshing] = useState<string | null>(null);

  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const prices = useQuery({
    queryKey: ["prices"],
    queryFn: () => api.prices(),
    // Thirty seconds, down from two minutes — and the live feed invalidates this the moment
    // a channel post is read, so the timer is the fallback rather than the pace.
    refetchInterval: 30_000,
  });
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });
  const overview = useQuery({ queryKey: ["sell-overview"], queryFn: () => api.sellOverview({}) });
  /* What moved in the last day, and thirty days of closes per cell — the two readings of the
     history table that fit in a matrix (D58). Both are refetched by the live feed. */
  const changes = useQuery({
    queryKey: ["price-changes"],
    queryFn: () => api.priceChanges(24),
    refetchInterval: 60_000,
  });
  const sparks = useQuery({
    queryKey: ["price-sparklines"],
    queryFn: () => api.priceSparklines(30),
    refetchInterval: 300_000,
  });
  const live = useLiveState();
  /* The alerts the parser and the channel pass write — a line that looked like a price and
     was not understood, a country a buyer delisted. `POST /prices/alerts/{id}/ack` existed
     since §130 and nothing in the app called it, so the bell's "Price lines that could not
     be read" had no exit and counted for ever (§170). */
  const alerts = useQuery({
    queryKey: ["price-alerts"],
    queryFn: api.priceAlerts,
    refetchInterval: 120_000,
  });
  const ack = useMutation({
    mutationFn: (id: number) => api.acknowledgeAlert(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["price-alerts"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
    onError: (error) => toast.error("Could not mark that", problemOf(error)?.detail),
  });
  /* The matrix opens on the countries we hold stock in — the question it is opened with —
     and offers the whole list one click away. With no stock at all there is nothing to
     narrow to, and it shows everything. */
  const [scope, setScope] = useState<"stock" | "all">("stock");
  const [chartIso, setChartIso] = useState<string | null>(null);
  const changeMap = useMemo(() => {
    const map = new Map<string, PriceChange>();
    for (const move of changes.data ?? []) map.set(`${move.buyer}:${move.country_iso}`, move);
    return map;
  }, [changes.data]);

  const connected = (sellers.data ?? []).some((seller) => seller.authorized && seller.active);
  const active = useMemo(() => (buyers.data ?? []).filter((b) => b.active), [buyers.data]);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["prices"] });
    queryClient.invalidateQueries({ queryKey: ["sell-overview"] });
    queryClient.invalidateQueries({ queryKey: ["notifications"] });
  };

  const ingest = useMutation({
    mutationFn: () => api.ingestPrices(pasting as string, text),
    onSuccess: (data) => {
      setResult(data as Record<string, unknown>);
      setText("");
      invalidate();
    },
    // Without this the spinner stopped and nothing at all happened — no toast, no message
    // in the modal. A paste that failed looked identical to one that did nothing.
    onError: (error) => toast.error("Could not read that list", problemOf(error)?.detail),
  });

  const refresh = useMutation({
    mutationFn: (buyer?: string) => {
      setRefreshing(buyer ?? "all");
      return api.refreshPrices(buyer);
    },
    onSettled: () => setRefreshing(null),
    onSuccess: (report) => {
      invalidate();
      if (report.errors.length) {
        toast.error(
          `${report.parsed} prices read, with problems`,
          report.errors.slice(0, 2).join(" · "),
        );
      } else if (report.skipped.length && report.parsed === 0) {
        toast.info("Nothing to read", report.skipped.slice(0, 2).join(" · "));
      } else {
        toast.success(
          `${report.parsed} prices read`,
          `${report.updated} changed${report.listened.length ? ` · ${report.listened.length} from channels` : ""}${report.unreadable ? ` · ${report.unreadable} unreadable` : ""}`,
        );
      }
    },
    onError: (error) =>
      toast.error("Could not refresh", problemOf(error)?.detail ?? (error as Error).message),
  });

  /** How many sellable accounts we hold per country — the other half of the decision. */
  const stock = useMemo(() => {
    const map = new Map<string, number>();
    for (const row of overview.data?.countries ?? []) map.set(row.country, row.count);
    return map;
  }, [overview.data]);

  const rows = useMemo<MatrixRow[]>(() => {
    const byCountry = new Map<string, Record<string, PriceRow>>();
    for (const row of prices.data ?? []) {
      const bucket = byCountry.get(row.country_iso) ?? {};
      bucket[row.buyer] = row;
      byCountry.set(row.country_iso, bucket);
    }

    const needle = query.trim().toLowerCase();
    return [...byCountry.entries()]
      .filter(
        ([iso]) =>
          !needle || iso.toLowerCase().includes(needle) || countryName(iso).toLowerCase().includes(needle),
      )
      .map(([iso, byBuyer]) => {
        const usable = active
          .map((buyer) => byBuyer[buyer.key])
          // A zero is a parse failure wearing a number, never a price: it is drawn as
          // "unreadable" in its cell and takes no part in best, spread or the total.
          .filter((row): row is PriceRow => !!row && row.capacity !== "full" && row.price_cents > 0);
        const cents = usable.map((row) => row.price_cents);
        const best = cents.length ? Math.max(...cents) : 0;
        const worst = cents.length ? Math.min(...cents) : 0;
        const wanted = usable.reduce<number | null>(
          (sum, row) => (row.qty_wanted === null ? sum : (sum ?? 0) + row.qty_wanted),
          null,
        );
        const bestBuyer = usable.find((row) => row.price_cents === best)?.buyer ?? null;
        const trendOf = bestBuyer ?? Object.keys(byBuyer)[0];
        return {
          iso,
          byBuyer,
          stock: stock.get(iso) ?? 0,
          best,
          bestBuyer,
          spread: best - worst,
          wanted,
          trend: (trendOf && sparks.data?.[`${trendOf}:${iso}`]) || [],
        };
      });
  }, [prices.data, active, query, stock, sparks.data]);

  const stocked = useMemo(() => rows.filter((row) => row.stock > 0), [rows]);
  const shownRows = scope === "stock" && stocked.length > 0 ? stocked : rows;

  /** Freshness per buyer — the header's honesty check. */
  const freshness = useMemo(() => {
    const newest = new Map<string, number>();
    for (const row of prices.data ?? []) {
      newest.set(
        row.buyer,
        Math.max(newest.get(row.buyer) ?? 0, new Date(row.observed_at).getTime()),
      );
    }
    return newest;
  }, [prices.data]);

  /** The freshest observation anywhere on the page.
   *
   *  The per-buyer chips answer "is *this* buyer stale". They do not answer "is this screen
   *  worth trusting right now", which is the question the moment a sync finishes. */
  const opportunity = rows.reduce((sum, row) => sum + row.best * Math.min(row.stock, row.wanted ?? row.stock), 0);

  const columns: Column<MatrixRow>[] = [
    {
      key: "country",
      header: "Country",
      width: "176px",
      sortable: true,
      pin: true,
      required: true,
      value: (row) => `${countryName(row.iso)} ${row.iso}`,
      render: (row) => (
        <CountryCell
          iso={row.iso}
          dial={Object.values(row.byBuyer).find((entry) => entry.dial_code)?.dial_code}
        />
      ),
      total: () => "Total",
    },
    ...active.map<Column<MatrixRow>>((buyer) => ({
      key: `b_${buyer.key}`,
      header: buyer.display_name,
      width: "118px",
      align: "right" as const,
      sortable: true,
      group: "What each buyer pays",
      value: (row) => row.byBuyer[buyer.key]?.price_cents ?? 0,
      render: (row) => (
        <PriceCell
          row={row.byBuyer[buyer.key]}
          isBest={row.bestBuyer === buyer.key}
          change={changeMap.get(`${buyer.key}:${row.iso}`)}
        />
      ),
    })),
    {
      key: "best",
      header: "Best",
      width: "134px",
      sortable: true,
      value: (row) => row.best,
      render: (row) =>
        row.bestBuyer ? (
          <span className="text-[12px]">
            <span className="font-medium text-ink">{row.bestBuyer}</span>
            <span className="ml-1.5 font-semibold font-mono tabular-nums text-good">{money(row.best)}</span>
          </span>
        ) : (
          <span className="text-faint">no usable price</span>
        ),
      hideBelow: "lg",
    },
    {
      key: "trend",
      header: "Trend",
      width: "96px",
      title: "Thirty days of the best buyer's price. Click the row for every buyer's line.",
      render: (row) =>
        row.trend.length > 1 ? (
          <Sparkline values={row.trend} height={18} />
        ) : (
          <span className="text-faint">—</span>
        ),
      hideBelow: "lg",
    },
    {
      key: "spread",
      header: "Spread",
      width: "80px",
      align: "right",
      sortable: true,
      title: "What choosing the right buyer is worth for this country",
      value: (row) => row.spread,
      render: (row) =>
        row.spread > 0 ? (
          <span
            className={cx(
              "font-mono tabular-nums",
              row.spread >= 20 ? "font-semibold text-warn" : "text-muted",
            )}
          >
            +{money(row.spread)}
          </span>
        ) : (
          <span className="text-faint">—</span>
        ),
      hideBelow: "md",
    },
  ];

  return (
    <Page>
      <PageHeader
        title="Prices"
        actions={
          <Button
            variant="primary"
            loading={refresh.isPending && refreshing === "all"}
            disabled={!connected || refresh.isPending}
            title={
              connected
                ? "Ask every buyer now, and read their channels"
                : "Connect a Telegram account in Settings first"
            }
            onClick={() => refresh.mutate(undefined)}
          >
            <Icon.Refresh size={12} {...ICON} />
            Refresh all
          </Button>
        }
        tools={
          <>
            <LiveDot state={live} />
            <span className="text-[11.5px] text-muted">
              Freshness per buyer — refresh one, or paste a list the app could not reach:
            </span>
            <span className="ml-auto flex flex-wrap items-center gap-1.5">
              {active.map((buyer) => (
                <BuyerChip
                  key={buyer.key}
                  buyer={buyer}
                  newest={freshness.get(buyer.key) ?? null}
                  connected={connected}
                  refreshing={refresh.isPending && refreshing === buyer.key}
                  onRefresh={() => refresh.mutate(buyer.key)}
                  onPaste={() => {
                    setResult(null);
                    setPasting(buyer.key);
                  }}
                />
              ))}
            </span>
          </>
        }
      />

      {/* Natural flow, like Sales: the pulse and the trace above, the matrix at a fixed
          height that scrolls its own body, and the page scrolling to reach it. */}
      <PageFill>
        <div className="flex flex-col gap-3">
          {!connected && !sellers.isLoading && (
            <Panel
              title="No Telegram account is connected"
              icon={<Icon.Alert size={13} {...ICON} />}
              rise={1}
            >
              <p className="text-[12px] leading-relaxed text-muted">
                Prices are read through your own Telegram account — that is how the hourly sync
                and the refresh button work. Until one is connected they can only be pasted in
                by hand.
              </p>
            </Panel>
          )}

          {(alerts.data?.length ?? 0) > 0 && (
            <Panel
              title="Needs a look"
              icon={<Icon.Alert size={13} {...ICON} />}
              hint="a line that looked like a price and was not read, or a country a buyer delisted — the old price was kept"
              rise={1}
              bodyClassName="p-0"
            >
              <ul>
                {(alerts.data ?? []).map((alert) => (
                  <li
                    key={alert.id}
                    className="flex items-center gap-3 border-b border-line px-3 py-1.5 text-[12px] last:border-0"
                  >
                    <span className="w-[110px] shrink-0 truncate font-medium text-ink">
                      {buyers.data?.find((buyer) => buyer.key === alert.buyer)?.display_name ??
                        alert.buyer}
                    </span>
                    <span className="w-[110px] shrink-0 truncate text-muted">
                      {alert.country ? countryName(alert.country) : "—"}
                    </span>
                    <Pill
                      value={ALERT_WORD[alert.code] ?? alert.code}
                      kind="plain"
                      size="sm"
                      tone={alert.code === "price_drop" ? "bad" : "warn"}
                    />
                    <span
                      className="min-w-0 flex-1 truncate font-mono text-[11px] text-muted"
                      title={alert.detail}
                    >
                      {alert.detail}
                    </span>
                    <span className="shrink-0 text-[11px] text-faint">
                      <RelativeTime value={alert.created_at} />
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      loading={ack.isPending && ack.variables === alert.id}
                      onClick={() => ack.mutate(alert.id)}
                      title="Looked at — take it off the list"
                    >
                      Seen
                    </Button>
                  </li>
                ))}
              </ul>
            </Panel>
          )}

          <PricePulse
            countries={rows.map((row) => ({ iso: row.iso, stock: row.stock }))}
            country={chartIso}
            onCountry={setChartIso}
            live={live}
          />

          <Panel
            title="The matrix"
            icon={<Icon.Globe size={13} {...ICON} />}
            hint="crossed out means full · ×n is how many that buyer still wants · click a row to trace it above"
            actions={
              <Segmented
                size="sm"
                ariaLabel="Which countries"
                value={scope}
                onChange={setScope}
                options={[
                  {
                    value: "stock",
                    label: "Where we hold stock",
                    count: stocked.length,
                    title: "Only the countries with sellable accounts in Inventory",
                  },
                  { value: "all", label: "All", count: rows.length },
                ]}
              />
            }
            bodyClassName="p-0"
            className="h-[560px] shrink-0"
            rise={3}
            busy={prices.isFetching}
            tourId="prices-matrix"
          >
            <DataTable
              id="prices"
              rows={shownRows}
              columns={columns}
              getKey={(row) => row.iso}
              onRowClick={(row) => setChartIso(row.iso)}
              totals
              striped
              title={`${shownRows.length} countr${shownRows.length === 1 ? "y" : "ies"}`}
              search={query}
              onSearchChange={setQuery}
              searchPlaceholder="Country name or code"
              loading={prices.isLoading}
              error={prices.error}
              onRetry={() => prices.refetch()}
              dense
              empty={
                <EmptyState
                  title={query ? "No country matches" : "No prices yet"}
                  hint={
                    query
                      ? "Clear the search to see the whole matrix."
                      : "Refresh to ask every buyer, or paste a price list from Telegram."
                  }
                  icon={<Icon.Prices size={16} {...ICON} />}
                  action={
                    !query && connected ? (
                      <Button size="sm" variant="primary" onClick={() => refresh.mutate(undefined)}>
                        <Icon.Refresh size={11} {...ICON} />
                        Refresh all
                      </Button>
                    ) : undefined
                  }
                />
              }
              footer={
                <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
                  <span>
                    {shownRows.length} row{shownRows.length === 1 ? "" : "s"}
                    {scope === "stock" && stocked.length > 0 && rows.length > stocked.length
                      ? ` · ${rows.length - stocked.length} more without stock`
                      : ""}
                  </span>
                  {opportunity > 0 && (
                    <span>
                      Reachable now:{" "}
                      <strong className="font-semibold text-ink">{money(opportunity)}</strong>{" "}
                      <span className="text-faint">
                        (best price × the smaller of what we hold and what they want)
                      </span>
                    </span>
                  )}
                </span>
              }
            />
          </Panel>
        </div>
      </PageFill>

      {pasting && (
        <Modal
          width="lg"
          title={`Paste the price list for ${pasting}`}
          subtitle="For when a buyer answers somewhere the app cannot reach. Flags, dashes, → Full and quantities are all understood; anything else is reported, never guessed."
          icon={<Icon.Copy size={16} {...ICON} />}
          onClose={() => {
            setPasting(null);
            setResult(null);
          }}
          footer={
            <>
              <Button onClick={() => setPasting(null)}>Close</Button>
              <Button
                variant="primary"
                loading={ingest.isPending}
                disabled={!text.trim()}
                onClick={() => ingest.mutate()}
              >
                <Icon.Check size={12} {...ICON} />
                Read prices
              </Button>
            </>
          }
        >
          <Field label="The buyer's reply, verbatim">
            <textarea
              autoFocus
              className={cx(inputClass, "h-52 resize-y py-2 font-mono text-[11.5px] leading-5")}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder={"🇺🇿+998–UZ: 0.40$\n🇰🇬+996–KG: 0.80$ → Full\n+7 | 🇷🇺 | Russia | x25 | 1.4$"}
            />
          </Field>

          {result && (
            <div className="mt-3 rounded-[6px] border border-line bg-sunken p-2.5 text-[12px]">
              <p className="text-ink">
                <strong className="font-mono tabular-nums">{String(result.parsed)}</strong> read ·{" "}
                <strong className="font-mono tabular-nums">{String(result.updated)}</strong> changed ·{" "}
                {(result.full_countries as string[])?.length ?? 0} full
              </p>
              {!!(result.unparsed as string[])?.length && (
                <div className="mt-1.5">
                  <p className="text-warn">
                    {(result.unparsed as string[]).length} line(s) could not be read — the old
                    prices were kept:
                  </p>
                  <ul className="mt-1 space-y-0.5 font-mono text-[11px] text-muted">
                    {(result.unparsed as string[]).slice(0, 8).map((line) => (
                      <li key={line} className="truncate">
                        {line}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </Modal>
      )}
    </Page>
  );
}

/** One buyer's freshness, with its own refresh and paste controls. */
function BuyerChip({
  buyer,
  newest,
  connected,
  refreshing,
  onRefresh,
  onPaste,
}: {
  buyer: BuyerSummary;
  newest: number | null;
  connected: boolean;
  refreshing: boolean;
  onRefresh: () => void;
  onPaste: () => void;
}) {
  const age = newest ? Math.round((Date.now() - newest) / 1000) : null;
  const hasCommand = !!buyer.commands?.prices;

  return (
    <span className="inline-flex items-center gap-1 rounded-[6px] border border-line-strong bg-surface py-[2px] pl-2 pr-[2px] text-[11.5px]">
      <span className="font-medium text-ink">{buyer.display_name}</span>
      <Age seconds={age} />
      <button
        type="button"
        onClick={onRefresh}
        disabled={!connected || !hasCommand || refreshing}
        title={
          !connected
            ? "Connect a Telegram account first"
            : !hasCommand
              ? "No price command configured for this buyer"
              : `Ask ${buyer.display_name} now`
        }
        className="press inline-flex h-[19px] w-[19px] items-center justify-center rounded text-muted hover:bg-sunken hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
      >
        {refreshing ? (
          <Icon.Spinner size={11} {...ICON} className="animate-spin" />
        ) : (
          <Icon.Refresh size={11} {...ICON} />
        )}
      </button>
      <button
        type="button"
        onClick={onPaste}
        title={`Paste a price list for ${buyer.display_name}`}
        className="press inline-flex h-[19px] w-[19px] items-center justify-center rounded text-muted hover:bg-sunken hover:text-ink"
      >
        <Icon.Copy size={11} {...ICON} />
      </button>
    </span>
  );
}

function PriceCell({
  row,
  isBest,
  change,
}: {
  row?: PriceRow;
  isBest: boolean;
  change?: PriceChange;
}) {
  if (!row) return <span className="text-faint">—</span>;
  if (row.price_cents <= 0) {
    // A zero is a parse failure wearing a number (TODO §130): say so rather than price it.
    return (
      <span className="text-[11px] text-faint" title={row.raw_line ?? "the line could not be read"}>
        unreadable
      </span>
    );
  }

  const ageSeconds = Math.round((Date.now() - new Date(row.observed_at).getTime()) / 1000);
  const full = row.capacity === "full";

  return (
    <span
      className="inline-flex items-center justify-end gap-1"
      title={
        [
          row.raw_line,
          `read from the ${row.source}`,
          row.qty_wanted !== null ? `wants ${row.qty_wanted}` : null,
        ]
          .filter(Boolean)
          .join(" · ") || undefined
      }
    >
      {row.qty_wanted !== null && !full && (
        <span className="rounded bg-accent-soft px-1 text-[10px] font-semibold font-mono tabular-nums text-accent">
          ×{row.qty_wanted}
        </span>
      )}
      {ageSeconds > 6 * 3600 && !full && <Age seconds={ageSeconds} />}
      {change && !full && (
        <span
          className={cx(
            "text-[10px] font-semibold",
            change.direction === "up" ? "text-good" : "text-bad",
          )}
          title={`${money(change.from_cents)} → ${money(change.to_cents)} · ${new Date(change.at).toLocaleString()}`}
        >
          {change.direction === "up" ? "▲" : "▼"}
        </span>
      )}
      <span
        className={cx(
          "font-mono tabular-nums",
          full && "text-faint line-through",
          !full && isBest && "font-semibold text-good",
          !full && !isBest && "text-ink",
        )}
      >
        {money(row.price_cents)}
      </span>
      {full && <span className="text-[9.5px] font-semibold uppercase text-faint">full</span>}
    </span>
  );
}
