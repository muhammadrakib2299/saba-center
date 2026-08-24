/**
 * Prices — the screen that decides where stock goes.
 *
 * Three ways in, all ending in the same table:
 *
 *   * **Hourly**, on its own, through the connected account.
 *   * **On demand**, with the refresh button, when you cannot wait an hour.
 *   * **Pasted**, when a buyer answers somewhere the app cannot reach.
 *
 * Every price shows its source, its age and — where the buyer publishes one — how many
 * accounts they still want. A stale price routes stock to the wrong buyer, which is the
 * expensive mistake, so age is never hidden and a line that failed to parse appears at the
 * top rather than disappearing: the old price was kept, and that is worth knowing (**B29**).
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type BuyerSummary, type PriceRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  CountryCell,
  EmptyState,
  Field,
  Modal,
  Page,
  PageHeader,
  PageTable,
  Panel,
  Pill,
  SearchInput,
  Segmented,
  SkeletonRows,
  Td,
  Th,
  cx,
  inputClass,
  money,
  problemOf,
} from "../../components/ui";

type Sort = "country" | "best" | "spread";

export function PricesPage() {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [pasting, setPasting] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>("country");
  const [refreshing, setRefreshing] = useState<string | null>(null);

  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const prices = useQuery({ queryKey: ["prices"], queryFn: () => api.prices(), refetchInterval: 120_000 });
  const alerts = useQuery({ queryKey: ["price-alerts"], queryFn: api.priceAlerts });
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });

  const connected = (sellers.data ?? []).some((seller) => seller.authorized && seller.active);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["prices"] });
    queryClient.invalidateQueries({ queryKey: ["price-alerts"] });
    queryClient.invalidateQueries({ queryKey: ["sell-overview"] });
  };

  const ingest = useMutation({
    mutationFn: () => api.ingestPrices(pasting as string, text),
    onSuccess: (data) => {
      setResult(data as Record<string, unknown>);
      setText("");
      invalidate();
    },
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
          `${report.updated} changed${report.listened.length ? ` · from ${report.listened.length} channel post(s)` : ""}${report.unreadable ? ` · ${report.unreadable} line(s) unreadable` : ""}`,
        );
      }
    },
    onError: (error) =>
      toast.error("Could not refresh", problemOf(error)?.detail ?? (error as Error).message),
  });

  const active = useMemo(() => (buyers.data ?? []).filter((buyer) => buyer.active), [buyers.data]);

  /** country → buyer → price, so the grid reads the way the decision is made. */
  const grid = useMemo(() => {
    const rows = new Map<string, Record<string, PriceRow>>();
    for (const row of prices.data ?? []) {
      const bucket = rows.get(row.country_iso) ?? {};
      bucket[row.buyer] = row;
      rows.set(row.country_iso, bucket);
    }

    const needle = query.trim().toLowerCase();
    const entries = [...rows.entries()]
      .filter(([iso]) => !needle || iso.toLowerCase().includes(needle))
      .map(([iso, byBuyer]) => {
        const usable = active
          .map((buyer) => byBuyer[buyer.key])
          .filter((row): row is PriceRow => !!row && row.capacity !== "full");
        const cents = usable.map((row) => row.price_cents);
        const best = cents.length ? Math.max(...cents) : 0;
        const worst = cents.length ? Math.min(...cents) : 0;
        const bestBuyer =
          usable.find((row) => row.price_cents === best)?.buyer ?? null;
        return { iso, byBuyer, best, bestBuyer, spread: best - worst };
      });

    if (sort === "best") entries.sort((a, b) => b.best - a.best);
    else if (sort === "spread") entries.sort((a, b) => b.spread - a.spread || b.best - a.best);
    else entries.sort((a, b) => a.iso.localeCompare(b.iso));

    return entries;
  }, [prices.data, active, query, sort]);

  /** How stale the freshest price from each buyer is — the header's honesty check. */
  const freshness = useMemo(() => {
    const newest = new Map<string, number>();
    for (const row of prices.data ?? []) {
      const at = new Date(row.observed_at).getTime();
      newest.set(row.buyer, Math.max(newest.get(row.buyer) ?? 0, at));
    }
    return newest;
  }, [prices.data]);

  const wanted = useMemo(
    () =>
      (prices.data ?? []).reduce(
        (sum, row) => sum + (row.qty_wanted && row.capacity !== "full" ? row.qty_wanted : 0),
        0,
      ),
    [prices.data],
  );

  return (
    <Page>
      <PageHeader
        title="Prices"
        icon={<Icon.Tag size={18} />}
        subtitle={
          prices.isLoading
            ? "Loading the matrix"
            : `${grid.length} countries across ${active.length} active buyers${wanted ? ` · ${wanted} accounts wanted right now` : ""}`
        }
        actions={
          <>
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
              <Icon.Refresh size={13} />
              Refresh all
            </Button>
          </>
        }
      >
        <SearchInput value={query} onChange={setQuery} placeholder="Country code" className="w-44" />
        <Segmented
          value={sort}
          onChange={setSort}
          options={[
            { value: "country", label: "A–Z" },
            { value: "best", label: "Best paid", title: "Highest price first" },
            { value: "spread", label: "Widest spread", title: "Where the buyer choice matters most" },
          ]}
        />
        <span className="ml-auto flex flex-wrap items-center gap-2">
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
      </PageHeader>

      <PageTable>
        <div className="flex h-full min-h-0 flex-col gap-4">
          {!connected && !sellers.isLoading && (
            <Panel title="No Telegram account is connected" icon={<Icon.Alert size={14} />}>
              <p className="text-[12.5px] leading-relaxed text-muted">
                Prices are read through your own Telegram account — that is how the hourly sync
                and the refresh button work. Until one is connected, prices can only be pasted in
                by hand.
              </p>
            </Panel>
          )}

          {!!alerts.data?.length && (
            <Panel
              title="Needs a look"
              icon={<Icon.Alert size={14} />}
              hint={`${alerts.data.length} alert(s)`}
              bodyClassName="p-0"
            >
              <ul className="max-h-[132px] overflow-auto">
                {alerts.data.slice(0, 12).map((alert) => (
                  <li
                    key={alert.id}
                    className="flex items-center gap-2 border-b border-line px-4 py-1.5 text-[12.5px] last:border-0"
                  >
                    <Pill
                      value={alert.code === "price_drop" ? "drop" : "unreadable"}
                      kind="plain"
                      tone={alert.code === "price_drop" ? "warn" : "neutral"}
                    />
                    <span className="font-medium text-ink">{alert.buyer}</span>
                    {alert.code === "price_drop" ? (
                      <span className="text-muted">
                        {alert.country?.toUpperCase()} fell from {money(alert.from_cents)} to{" "}
                        {money(alert.to_cents)}
                      </span>
                    ) : (
                      <span className="min-w-0 truncate font-mono text-[11.5px] text-muted">
                        {alert.detail}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </Panel>
          )}

          <Panel
            title="The matrix"
            icon={<Icon.Globe size={14} />}
            hint="crossed-out means the buyer is full · ×n is how many they still want"
            fill
            loading={prices.isLoading}
            busy={prices.isFetching}
            error={prices.error}
            onRetry={() => prices.refetch()}
            skeleton={<SkeletonRows rows={12} cols={4} />}
            bodyClassName="p-0"
          >
            {grid.length === 0 ? (
              <EmptyState
                title={query ? "No country matches" : "No prices yet"}
                hint={
                  query
                    ? "Clear the filter to see the whole matrix."
                    : "Refresh to ask every buyer, or paste a /list reply from Telegram."
                }
                icon={<Icon.Tag size={20} />}
                action={
                  !query && connected ? (
                    <Button variant="primary" onClick={() => refresh.mutate(undefined)}>
                      <Icon.Refresh size={13} />
                      Refresh all
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <table className="w-full border-collapse">
                <thead className="thead">
                  <tr>
                    <Th width="120px">Country</Th>
                    {active.map((buyer) => (
                      <Th key={buyer.key} align="right" width="130px">
                        {buyer.display_name}
                      </Th>
                    ))}
                    <Th width="160px">Best</Th>
                    <Th align="right" width="90px">
                      Spread
                    </Th>
                  </tr>
                </thead>
                <tbody>
                  {grid.map((entry) => (
                    <tr key={entry.iso} className="row-hover">
                      <Td>
                        <CountryCell iso={entry.iso} />
                      </Td>
                      {active.map((buyer) => (
                        <Td key={buyer.key} align="right">
                          <PriceCell
                            row={entry.byBuyer[buyer.key]}
                            isBest={entry.bestBuyer === buyer.key}
                          />
                        </Td>
                      ))}
                      <Td>
                        {entry.bestBuyer ? (
                          <span className="text-[12.5px]">
                            <span className="font-medium text-ink">{entry.bestBuyer}</span>
                            <span className="ml-1.5 tabular-nums text-good">
                              {money(entry.best)}
                            </span>
                          </span>
                        ) : (
                          <span className="text-faint">no usable price</span>
                        )}
                      </Td>
                      <Td align="right">
                        {entry.spread > 0 ? (
                          <span
                            className={cx(
                              "tabular-nums",
                              entry.spread >= 20 ? "font-semibold text-warn" : "text-muted",
                            )}
                            title="How much the buyer choice is worth for this country"
                          >
                            +{money(entry.spread)}
                          </span>
                        ) : (
                          <span className="text-faint">—</span>
                        )}
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>
        </div>
      </PageTable>

      {pasting && (
        <Modal
          width="lg"
          title={`Paste the price list for ${pasting}`}
          subtitle="For when a buyer answers somewhere the app cannot reach. Flags, dashes, → Full and quantities are all understood; anything else is reported, never guessed."
          icon={<Icon.Copy size={17} />}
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
                <Icon.Check size={13} />
                Read prices
              </Button>
            </>
          }
        >
          <Field label="The buyer's reply, verbatim">
            <textarea
              autoFocus
              className={cx(inputClass, "h-56 resize-y py-2 font-mono text-[12px] leading-5")}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder={"🇺🇿+998–UZ: 0.40$\n🇰🇬+996–KG: 0.80$ → Full\n+7 | 🇷🇺 | Russia | x25 | 1.4$"}
            />
          </Field>

          {result && (
            <div className="mt-4 rounded-[8px] border border-line bg-sunken p-3 text-[12.5px]">
              <p className="text-ink">
                <strong className="tabular-nums">{String(result.parsed)}</strong> prices read ·{" "}
                <strong className="tabular-nums">{String(result.updated)}</strong> changed ·{" "}
                {(result.full_countries as string[])?.length ?? 0} full
              </p>
              {!!(result.unparsed as string[])?.length && (
                <div className="mt-2">
                  <p className="text-warn">
                    {(result.unparsed as string[]).length} line(s) could not be read — the old
                    prices were kept:
                  </p>
                  <ul className="mt-1 space-y-0.5 font-mono text-[11.5px] text-muted">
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
    <span className="inline-flex items-center gap-1.5 rounded-[6px] border border-line-strong bg-surface py-[3px] pl-2.5 pr-[3px] text-[12px]">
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
              ? "No price command is configured for this buyer"
              : `Ask ${buyer.display_name} now`
        }
        className="inline-flex h-[20px] w-[20px] items-center justify-center rounded text-muted hover:bg-sunken hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
      >
        {refreshing ? <Icon.Spinner size={12} /> : <Icon.Refresh size={12} />}
      </button>
      <button
        type="button"
        onClick={onPaste}
        title={`Paste a price list for ${buyer.display_name}`}
        className="inline-flex h-[20px] w-[20px] items-center justify-center rounded text-muted hover:bg-sunken hover:text-ink"
      >
        <Icon.Copy size={12} />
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
      className="inline-flex items-center justify-end gap-1.5"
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
        <span
          className="rounded bg-accent-soft px-1 py-px text-[10.5px] font-semibold tabular-nums text-accent"
          title={`${row.qty_wanted} account(s) wanted`}
        >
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
      {full && <span className="text-[10px] font-semibold uppercase text-faint">full</span>}
    </span>
  );
}

export type { BuyerSummary };
