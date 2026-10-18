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
 *
 * **The order of the page is the order of the questions.** How fresh are these prices (the
 * strip in the header), what is each country worth and to whom (the matrix, which takes
 * every pixel the window can spare), and then why — what moved, and what one country has
 * done (the pair below, at a fixed height). It ran the other way until §182: the feed and
 * the chart came first and the matrix sat under them at a fixed height, so on the operator's
 * own 1270px window a repeating feed and a chart of one flat line held 1,340 pixels above a
 * three-row answer table, and the page's reason was the part you had to scroll for.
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
  Segmented,
  cx,
  inputClass,
  money,
  problemOf,
  useTicker,
} from "../../components/ui";
import { BuyerPriceList } from "./BuyerPriceList";
import { LiveDot, PricePulse } from "./PricePulse";
import { Tooltip } from "../../components/tooltip";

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
  /** Whose list is open. The matrix answers "what is this country worth"; this answers "what
   *  does this buyer pay", which is the same data read the other way round. */
  const [listing, setListing] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [query, setQuery] = useState("");
  const [refreshing, setRefreshing] = useState<string | null>(null);

  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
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
  /** Key → the name the operator uses. Every buyer, not just the active ones: a country's
   *  best price can still belong to a buyer that has since been switched off. */
  const buyerName = useMemo(
    () => new Map((buyers.data ?? []).map((buyer) => [buyer.key, buyer.display_name])),
    [buyers.data],
  );

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["prices"] });
    queryClient.invalidateQueries({ queryKey: ["sell-overview"] });
    queryClient.invalidateQueries({ queryKey: ["dashboard"] });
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
          .filter(
            (row): row is PriceRow =>
              !!row && row.capacity !== "full" && !row.closed_by && row.price_cents > 0,
          );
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
      /* No totals row. Country was the only column that defined one, and what it defined
         was the word "Total" — so the table ruled off a double line under eleven empty
         cells. Prices do not add: the sum of what four buyers pay across 235 countries is
         not a number anybody wants. The one true aggregate is already in the footer, where
         it belongs — how much of this matrix we can actually reach today. */
    },
    ...active.map<Column<MatrixRow>>((buyer) => ({
      key: `b_${buyer.key}`,
      header: buyer.display_name,
      width: "118px",
      align: "right" as const,
      sortable: true,
      /* No group heading. It read "WHAT EACH BUYER PAYS", which is now the panel's own
         title seventy-five pixels above it — the same sentence twice, and a whole row of
         the table spent saying it. What the heading encoded is already on the screen: the
         four columns are headed with the four buyers' names, and everything to their right
         is plainly derived from them. The row it gives back goes to the matrix. */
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
          <span className="flex items-baseline gap-1.5 text-sm">
            {/* The buyer's name, not its key. This printed `row.bestBuyer` straight, which
                is the column in the database — so the cell read `tg_get2` two columns
                along from a heading that reads *TG GET*, and `newone` beside *NewOne
                Receiver*. The operator has never called a buyer by either string. */}
            <span className="min-w-0 truncate font-medium text-ink">
              {buyerName.get(row.bestBuyer) ?? row.bestBuyer}
            </span>
            <span className="shrink-0 font-mono font-semibold tabular-nums text-good">
              {money(row.best)}
            </span>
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
          <Sparkline values={row.trend} height={18} baseline="range" />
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
            <span className="text-sm text-muted">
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
                  onOpen={() => setListing(buyer.key)}
                />
              ))}
            </span>
          </>
        }
      />

      {/* The answer first, the evidence under it.
          Three bands that fit the window, in the order the questions are asked: how fresh
          are these prices (the header strip), what is each country worth and to whom (the
          matrix, which fills and scrolls in place), and then why — what moved, and what one
          country has done (the pair below, at a fixed height).

          It used to run the other way. The feed and the chart came first at 2/5 and 3/5 of
          the width, the matrix sat under them at a fixed 520px, and the page scrolled to
          reach it — so on the operator's own screen a repeating feed and a chart of one flat
          line took 1,340px above a three-row answer table. The page's reason was the part
          you had to scroll for. Nothing is removed: both live sections are still here, at
          the same eye level as the table, and the window no longer scrolls at all — which is
          what every other screen in this app already does.

          The *Needs a look* strip that stood here for an afternoon (§170) is gone at the
          operator's request: the parser reads the lines it listed, and an alert about a line
          the parser has since learned retires itself on the next pass (§172). */}
      <PageFill flush className="flex min-h-0 flex-1 flex-col">
        {!connected && !sellers.isLoading && (
          <div className="border-b border-line bg-surface p-2.5 sm:p-3">
            <Panel
              title="No Telegram account is connected"
              icon={<Icon.Alert size={13} {...ICON} />}
            >
              <p className="text-sm leading-relaxed text-muted">
                Prices are read through your own Telegram account — that is how the hourly sync and
                the refresh button work. Until one is connected they can only be pasted in by hand.
              </p>
            </Panel>
          </div>
        )}

        <Panel
          title="What each buyer pays"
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
          fill
          /* Takes the slack, but never gives up its last row.
             `flex-1` alone let it shrink to nothing: on a 1270x900 window the pair below it
             claims 612 fixed pixels, and the matrix collapsed to a header, a search box and
             no rows at all — the page's whole answer, gone, on the one screen size the
             operator actually uses. The floor is about seven rows; below that the window
             scrolls, which is the right thing to give up. */
          className="min-h-[400px] flex-1 rounded-none border-x-0 border-t-0 shadow-none"
          busy={prices.isFetching}
          tourId="prices-matrix"
        >
          <DataTable
            id="prices"
            rows={shownRows}
            columns={columns}
            getKey={(row) => row.iso}
            onRowClick={(row) => setChartIso(row.iso)}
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

        {/* Why the numbers above are what they are: what moved, and what one country has
            done. A fixed band, so the matrix keeps every pixel the window can spare. */}
        <div className="shrink-0 border-t border-line bg-surface/50 p-2 sm:p-2.5">
          <PricePulse
            countries={rows.map((row) => ({ iso: row.iso, stock: row.stock }))}
            country={chartIso}
            onCountry={setChartIso}
            live={live}
          />
        </div>
      </PageFill>

      {listing && (
        <BuyerPriceList
          buyer={active.find((b) => b.key === listing) ?? (buyers.data ?? []).find((b) => b.key === listing)!}
          rows={prices.data ?? []}
          changes={
            new Map(
              (changes.data ?? [])
                .filter((move) => move.buyer === listing)
                .map((move) => [move.country_iso, move]),
            )
          }
          onClose={() => setListing(null)}
        />
      )}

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
              className={cx(inputClass, "h-52 resize-y py-2 font-mono text-sm leading-5")}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder={"🇺🇿+998–UZ: 0.40$\n🇰🇬+996–KG: 0.80$ → Full\n+7 | 🇷🇺 | Russia | x25 | 1.4$"}
            />
          </Field>

          {result && (
            <div className="mt-3 rounded-[6px] border border-line bg-sunken p-2.5 text-sm">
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
                  <ul className="mt-1 space-y-0.5 font-mono text-xs text-muted">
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
  onOpen,
}: {
  buyer: BuyerSummary;
  newest: number | null;
  connected: boolean;
  refreshing: boolean;
  onRefresh: () => void;
  onPaste: () => void;
  /** Open this buyer's whole published list. */
  onOpen: () => void;
}) {
  const age = newest ? Math.round((Date.now() - newest) / 1000) : null;
  const hasCommand = !!buyer.commands?.prices;

  return (
    <span className="inline-flex items-center gap-1 rounded-[6px] border border-line-strong bg-surface py-[2px] pl-2 pr-[2px] text-sm">
      {/* The name is the way in. It was a label on a chip whose only controls were *ask
          again* and *paste* — and the chip is where the operator already looks to find out
          how fresh a buyer is, so it is where they would look to find out what it pays. */}
      <Tooltip tip={`What ${buyer.display_name} pays, everywhere`}>
        <button
          type="button"
          onClick={onOpen}
          className="press rounded px-0.5 font-medium text-ink hover:text-accent"
        >
          {buyer.display_name}
        </button>
      </Tooltip>
      <Age seconds={age} />
      {/* Named by what they do; the tooltip adds why, when the ask cannot be made. Their
          `title` was the only name these two icons had, so the name is said here. */}
      <Tooltip
        tip={
          !connected
            ? "Connect a Telegram account first"
            : !hasCommand
              ? "No price command configured for this buyer"
              : `Ask ${buyer.display_name} now`
        }
        describes={!connected || !hasCommand}
      >
        <button
          type="button"
          aria-label={`Ask ${buyer.display_name} now`}
          onClick={onRefresh}
          disabled={!connected || !hasCommand || refreshing}
          className="press inline-flex h-[19px] w-[19px] items-center justify-center rounded text-muted hover:bg-sunken hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
        >
          {refreshing ? (
            <Icon.Spinner size={11} {...ICON} className="animate-spin" />
          ) : (
            <Icon.Refresh size={11} {...ICON} />
          )}
        </button>
      </Tooltip>
      <Tooltip tip={`Paste a price list for ${buyer.display_name}`} describes={false}>
        <button
          type="button"
          aria-label={`Paste a price list for ${buyer.display_name}`}
          onClick={onPaste}
          className="press inline-flex h-[19px] w-[19px] items-center justify-center rounded text-muted hover:bg-sunken hover:text-ink"
        >
          <Icon.Copy size={11} {...ICON} />
        </button>
      </Tooltip>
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
      <Tooltip tip={row.raw_line ?? "the line could not be read"}>
        <span className="text-xs text-faint">
          unreadable
        </span>
      </Tooltip>
    );
  }

  const ageSeconds = Math.round((Date.now() - new Date(row.observed_at).getTime()) / 1000);
  // **Two flags, because one was driving two different things.** `shut` decides the strike,
  // the greyed price and the chatter that is pointless on a price nobody can sell at — and
  // an operator's close is all of those. It was also driving the *word* under the cell, so
  // a country the operator shut read `0.90 FULL`, indistinguishable from a Full the buyer
  // published, and the answer to Full is *Refresh prices* — the one thing the sync is now
  // specifically forbidden from undoing. `readiness.py` states the requirement for exactly
  // this case: a country shut here reads **closed by you**, not **full**.
  const closed = !!row.closed_by;
  const shut = row.capacity === "full" || closed;

  return (
    <Tooltip tip={
        [
          closed ? "You closed this country for this buyer; only you reopen it" : null,
          row.raw_line,
          `read from the ${row.source}`,
          row.qty_wanted !== null ? `wants ${row.qty_wanted}` : null,
        ]
          .filter(Boolean)
          .join(" · ") || undefined
      }>
      <span
        className="inline-flex items-center justify-end gap-1"
      >
        {row.qty_wanted !== null && !shut && (
          <span className="rounded bg-accent-soft px-1 text-2xs font-semibold font-mono tabular-nums text-accent">
            ×{row.qty_wanted}
          </span>
        )}
        {ageSeconds > 6 * 3600 && !shut && <Age seconds={ageSeconds} />}
        {change && !shut && (
          <Tooltip tip={`${money(change.from_cents)} → ${money(change.to_cents)} · ${new Date(change.at).toLocaleString()}`}>
            <span
              className={cx(
                "text-2xs font-semibold",
                change.direction === "up" ? "text-good" : "text-bad",
              )}
            >
              {change.direction === "up" ? "▲" : "▼"}
            </span>
          </Tooltip>
        )}
        <span
          className={cx(
            "font-mono tabular-nums",
            shut && "text-faint line-through",
            !shut && isBest && "font-semibold text-good",
            !shut && !isBest && "text-ink",
          )}
        >
          {money(row.price_cents)}
        </span>
        {closed ? (
          <span className="text-2xs font-semibold uppercase text-bad">closed by you</span>
        ) : (
          row.capacity === "full" && (
            <span className="text-2xs font-semibold uppercase text-faint">full</span>
          )
        )}
      </span>
    </Tooltip>
  );
}
