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

import { api, type BuyerSummary, type PriceRow } from "../../api/client";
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
  cx,
  inputClass,
  money,
  problemOf,
  useTicker,
} from "../../components/ui";

type MatrixRow = {
  iso: string;
  byBuyer: Record<string, PriceRow>;
  stock: number;
  best: number;
  bestBuyer: string | null;
  spread: number;
  wanted: number | null;
};

/** The three codes `price_sync` actually writes.
 *
 *  Everything except `price_drop` was labelled "unreadable" before, so a country the buyer
 *  had *delisted* — read perfectly well, and a reason to stop routing stock there — was
 *  reported to the operator as a parse failure. */
const ALERT_LABEL: Record<string, { label: string; tone: "warn" | "bad" | "neutral" }> = {
  price_drop: { label: "drop", tone: "warn" },
  delisted: { label: "delisted", tone: "bad" },
  parse_failed: { label: "unreadable", tone: "neutral" },
};

export function PricesPage() {
  useTicker(60_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  const [pasting, setPasting] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [query, setQuery] = useState("");
  const [refreshing, setRefreshing] = useState<string | null>(null);
  const [onlyStocked, setOnlyStocked] = useState(false);

  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const prices = useQuery({
    queryKey: ["prices"],
    queryFn: () => api.prices(),
    refetchInterval: 120_000,
  });
  const alerts = useQuery({ queryKey: ["price-alerts"], queryFn: api.priceAlerts });
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });
  const overview = useQuery({ queryKey: ["sell-overview"], queryFn: () => api.sellOverview({}) });

  const connected = (sellers.data ?? []).some((seller) => seller.authorized && seller.active);
  const active = useMemo(() => (buyers.data ?? []).filter((b) => b.active), [buyers.data]);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["prices"] });
    queryClient.invalidateQueries({ queryKey: ["price-alerts"] });
    queryClient.invalidateQueries({ queryKey: ["sell-overview"] });
    queryClient.invalidateQueries({ queryKey: ["notifications"] });
  };

  // `acknowledged_at` is filtered on by the endpoint that lists these and was written by
  // nothing, so this panel could only ever grow. A counter that cannot go down stops being
  // read, which is the failure mode an alert panel has to avoid above all others.
  const ack = useMutation({
    mutationFn: (alertId: number) => api.ackAlert(alertId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["price-alerts"] }),
    onError: (error) => toast.error("Could not dismiss that", problemOf(error)?.detail),
  });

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
          .filter((row): row is PriceRow => !!row && row.capacity !== "full");
        const cents = usable.map((row) => row.price_cents);
        const best = cents.length ? Math.max(...cents) : 0;
        const worst = cents.length ? Math.min(...cents) : 0;
        const wanted = usable.reduce<number | null>(
          (sum, row) => (row.qty_wanted === null ? sum : (sum ?? 0) + row.qty_wanted),
          null,
        );
        return {
          iso,
          byBuyer,
          stock: stock.get(iso) ?? 0,
          best,
          bestBuyer: usable.find((row) => row.price_cents === best)?.buyer ?? null,
          spread: best - worst,
          wanted,
        };
      })
      .filter((row) => !onlyStocked || row.stock > 0);
  }, [prices.data, active, query, stock, onlyStocked]);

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
  const newestAt = useMemo(() => {
    const stamps = [...freshness.values()].filter((value) => value > 0);
    return stamps.length ? Math.max(...stamps) : null;
  }, [freshness]);

  const totalWanted = rows.reduce((sum, row) => sum + (row.wanted ?? 0), 0);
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
    {
      key: "stock",
      header: "Held",
      width: "62px",
      align: "right",
      sortable: true,
      title: "Sellable accounts we hold for this country",
      value: (row) => row.stock,
      total: (shown) => shown.reduce((sum, row) => sum + row.stock, 0),
      render: (row) =>
        row.stock > 0 ? (
          <span className="font-medium tabular-nums text-ink">{row.stock}</span>
        ) : (
          <span className="text-faint">0</span>
        ),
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
        <PriceCell row={row.byBuyer[buyer.key]} isBest={row.bestBuyer === buyer.key} />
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
            <span className="ml-1.5 font-semibold tabular-nums text-good">{money(row.best)}</span>
          </span>
        ) : (
          <span className="text-faint">no usable price</span>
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
              "tabular-nums",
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
    {
      key: "wanted",
      header: "Wanted",
      width: "76px",
      align: "right",
      sortable: true,
      title: "How many the buyers say they still want, added up",
      value: (row) => row.wanted ?? -1,
      total: (shown) => shown.reduce((sum, row) => sum + (row.wanted ?? 0), 0),
      render: (row) =>
        row.wanted === null ? (
          <span className="text-faint" title="Not published">
            —
          </span>
        ) : (
          <span
            className={cx(
              "tabular-nums",
              row.wanted === 0
                ? "text-faint"
                : row.stock > 0
                  ? "font-medium text-accent"
                  : "text-muted",
            )}
          >
            {row.wanted}
          </span>
        ),
    },
  ];

  return (
    <Page>
      <PageHeader
        title="Prices"
        icon={<Icon.Prices size={17} {...ICON} />}
        subtitle={
          prices.isLoading
            ? "Loading the matrix"
            : refresh.isPending
              ? "Reading the latest prices…"
              : `${rows.length} countries · ${active.length} active buyers${totalWanted ? ` · ${totalWanted} accounts wanted` : ""}${newestAt ? ` · updated ${humanAge(newestAt)}` : ""}`
        }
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

      <PageFill>
        <div className="grid h-full min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-3">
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

          {!!alerts.data?.length && (
            <Panel
              title="Needs a look"
              icon={<Icon.Alert size={13} {...ICON} />}
              hint={`${alerts.data.length} alert(s)`}
              bodyClassName="p-0"
              rise={1}
            >
              <ul className="scroll-area max-h-[104px]">
                {alerts.data.slice(0, 20).map((alert) => (
                  <li
                    key={alert.id}
                    className="flex items-center gap-2 border-b border-line px-3 py-1 text-[12px] last:border-0"
                  >
                    <Pill
                      value={ALERT_LABEL[alert.code]?.label ?? alert.code}
                      kind="plain"
                      tone={ALERT_LABEL[alert.code]?.tone ?? "neutral"}
                    />
                    <span className="font-medium text-ink">{alert.buyer}</span>
                    {alert.code === "price_drop" ? (
                      <span className="text-muted">
                        {alert.country?.toUpperCase()} fell from {money(alert.from_cents)} to{" "}
                        {money(alert.to_cents)}
                      </span>
                    ) : alert.code === "delisted" ? (
                      <span className="text-muted">
                        {alert.country?.toUpperCase()} is no longer on {alert.buyer}'s list — it
                        was {money(alert.from_cents)}
                      </span>
                    ) : (
                      <span className="min-w-0 truncate font-mono text-[11px] text-muted">
                        {alert.detail}
                      </span>
                    )}
                    <Button
                      size="sm"
                      variant="ghost"
                      className="ml-auto shrink-0"
                      loading={ack.isPending && ack.variables === alert.id}
                      onClick={() => ack.mutate(alert.id)}
                    >
                      Dismiss
                    </Button>
                  </li>
                ))}
              </ul>
            </Panel>
          )}

          <Panel
            title="The matrix"
            icon={<Icon.Globe size={13} {...ICON} />}
            hint="crossed out means full · ×n is how many that buyer still wants"
            fill
            bodyClassName="p-0"
            rise={2}
            busy={prices.isFetching}
            tourId="prices-matrix"
          >
            <DataTable
              id="prices"
              rows={rows}
              columns={columns}
              getKey={(row) => row.iso}
              totals
              striped
              title={`${rows.length} countr${rows.length === 1 ? "y" : "ies"}`}
              search={query}
              onSearchChange={setQuery}
              searchPlaceholder="Country name or code"
              toolbarLeft={
                <Button
                  size="sm"
                  variant={onlyStocked ? "soft" : "default"}
                  onClick={() => setOnlyStocked((value) => !value)}
                  title="Only countries we actually hold stock in"
                >
                  <Icon.Inventory size={11} {...ICON} />
                  Held only
                </Button>
              }
              loading={prices.isLoading}
              error={prices.error}
              onRetry={() => prices.refetch()}
              dense
              empty={
                <EmptyState
                  title={query || onlyStocked ? "No country matches" : "No prices yet"}
                  hint={
                    query || onlyStocked
                      ? "Clear the filter to see the whole matrix."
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
                    {rows.length} row{rows.length === 1 ? "" : "s"}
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
            <div className="mt-3 rounded-[8px] border border-line bg-sunken p-2.5 text-[12px]">
              <p className="text-ink">
                <strong className="tabular-nums">{String(result.parsed)}</strong> read ·{" "}
                <strong className="tabular-nums">{String(result.updated)}</strong> changed ·{" "}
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
    <span className="inline-flex items-center gap-1 rounded-[7px] border border-line-strong bg-surface py-[2px] pl-2 pr-[2px] text-[11.5px]">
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

function PriceCell({ row, isBest }: { row?: PriceRow; isBest: boolean }) {
  if (!row) return <span className="text-faint">—</span>;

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
        <span className="rounded bg-accent-soft px-1 text-[10px] font-semibold tabular-nums text-accent">
          ×{row.qty_wanted}
        </span>
      )}
      {ageSeconds > 6 * 3600 && !full && <Age seconds={ageSeconds} />}
      <span
        className={cx(
          "tabular-nums",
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

/** Same shape of words the accounts page uses, so "3m" means the same thing on both. */
function humanAge(at: number): string {
  const seconds = Math.max(0, (Date.now() - at) / 1000);
  if (seconds < 90) return "just now";
  if (seconds < 5400) return `${Math.round(seconds / 60)}m ago`;
  if (seconds < 172800) return `${Math.round(seconds / 3600)}h ago`;
  return `${Math.round(seconds / 86400)}d ago`;
}
