/**
 * One buyer's whole published price list, as they published it.
 *
 * The matrix answers *what is this country worth, and to whom* — a country per row, a buyer
 * per column, the best price marked. That is the routing decision and it is what the page is
 * for. It is a poor way to answer the other question an operator has about a buyer: **what
 * does this one pay, across everything**, and *what did it actually say*.
 *
 * Reading a buyer's list off a column means scrolling 235 rows past four other buyers to
 * collect twenty numbers that are next to each other in the source. So this is that column,
 * on its own, ordered by what it pays, with the buyer's **own line** beside every price —
 * `[🇦🇪]+971–AE: 1.8$`, `62 | 🇮🇩 | Indonesia | 0.20$`, `-Croatia: 🇭🇷 - $0.80 - +385`. Five
 * formats, four rulebooks, and the parser's reading of each one sitting next to the text it
 * read. That is the pair worth seeing when a price looks wrong.
 *
 * No endpoint was added for it. `GET /prices` already carries `raw_line`, `capacity`,
 * `qty_wanted`, `source` and `observed_at` for every buyer × country row — the data was on
 * the wire and the view was missing.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { api, type BuyerSummary, type PriceRow } from "../../api/client";
import { countryName } from "../../components/countries";
import { Flag } from "../../components/flag";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Age,
  Drawer,
  EmptyState,
  Pill,
  RelativeTime,
  Segmented,
  cx,
  inputClass,
  money,
  problemOf,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

type Sort = "price" | "country" | "read";

export function BuyerPriceList({
  buyer,
  rows,
  changes,
  onClose,
}: {
  buyer: BuyerSummary;
  /** Every price row the page already holds; this narrows them to one buyer. */
  rows: PriceRow[];
  /** The last move per country for this buyer, so a price that shifted says so. */
  changes: Map<string, { from_cents: number; to_cents: number; direction: string; at: string }>;
  onClose: () => void;
}) {
  const [sort, setSort] = useState<Sort>("price");
  const [query, setQuery] = useState("");

  /* Shut a country for this buyer, or open it again (§242). The price stays on record and
     is drawn struck through with *not offered* on it; the hourly sync cannot undo the close.
     Run 29 sent four numbers to a buyer that has never delivered a login code for their
     country, and there was no control anywhere to stop the next run doing the same.

     **A close that fails says so, twice: on the row and in a toast.** This declared
     `onSuccess` alone, so a 403 from `buyers.manage`, a 409, or a dropped request left the
     button re-enabling and nothing else happening — and the operator walked away believing
     the country was shut while the next run sent numbers into it. That is the outcome §242
     exists to prevent, produced by the screen that prevents it. */
  const queryClient = useQueryClient();
  const toast = useToast();
  /** Which country is in flight, so one click greys out one row and not all 240 of them. */
  const [moving, setMoving] = useState<string | null>(null);
  /** The last failure, kept on the row: a toast goes, and this is what the country still is. */
  const [failed, setFailed] = useState<{ iso: string; words: string } | null>(null);
  const toggle = useMutation({
    mutationFn: (row: PriceRow) =>
      row.closed_by
        ? api.openCountry(buyer.key, row.country_iso)
        : api.closeCountry(buyer.key, row.country_iso),
    onSuccess: () => {
      setFailed(null);
      queryClient.invalidateQueries({ queryKey: ["prices"] });
      queryClient.invalidateQueries({ queryKey: ["sell-overview"] });
    },
    onError: (error: unknown, row: PriceRow) => {
      const problem = problemOf(error);
      const words =
        problem?.detail ||
        (error instanceof Error ? error.message : "The server did not answer.");
      setFailed({ iso: row.country_iso, words });
      toast.error(
        row.closed_by
          ? `${countryName(row.country_iso)} is still closed for ${buyer.display_name}`
          : `${countryName(row.country_iso)} is still open for ${buyer.display_name}`,
        words,
      );
    },
    onSettled: () => setMoving(null),
  });

  const mine = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return rows
      .filter((row) => row.buyer === buyer.key)
      .filter(
        (row) =>
          !needle ||
          row.country_iso.toLowerCase().includes(needle) ||
          countryName(row.country_iso).toLowerCase().includes(needle) ||
          (row.raw_line ?? "").toLowerCase().includes(needle),
      )
      .sort((a, b) =>
        sort === "price"
          ? b.price_cents - a.price_cents
          : sort === "country"
            ? countryName(a.country_iso).localeCompare(countryName(b.country_iso))
            : Date.parse(b.observed_at) - Date.parse(a.observed_at),
      );
  }, [rows, buyer.key, query, sort]);

  /* What the list is worth knowing at a glance: how many countries, the top price, and how
     many of them this buyer has stopped taking. A full country is still a published price
     and is not a price you can sell at. */
  const full = mine.filter((row) => row.capacity === "full" && !row.closed_by).length;
  const closed = mine.filter((row) => !!row.closed_by).length;
  const top = mine.reduce((best, row) => Math.max(best, row.price_cents), 0);
  const newest = mine.reduce((latest, row) => Math.max(latest, Date.parse(row.observed_at)), 0);

  return (
    <Drawer
      title={buyer.display_name}
      subtitle={
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-mono text-xs">{buyer.bot_handle || buyer.key}</span>
          <span className="text-faint">·</span>
          <span>
            {mine.length} {mine.length === 1 ? "country" : "countries"}
          </span>
          {top > 0 && (
            <>
              <span className="text-faint">·</span>
              <span>
                up to <span className="font-mono text-ink">{money(top)}</span>
              </span>
            </>
          )}
          {newest > 0 && (
            <>
              <span className="text-faint">·</span>
              <Age seconds={Math.round((Date.now() - newest) / 1000)} />
            </>
          )}
        </span>
      }
      onClose={onClose}
      width="max-w-2xl"
    >
      <div className="flex h-full min-h-0 flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Country, code, or the buyer's own line"
            aria-label="Search this price list"
            className={cx(inputClass, "h-[28px] min-w-0 flex-1 text-sm")}
          />
          <Segmented
            size="sm"
            ariaLabel="Order"
            value={sort}
            onChange={setSort}
            options={[
              { value: "price", label: "Price", title: "Highest first — what this buyer pays most for" },
              { value: "country", label: "Country", title: "Alphabetical" },
              { value: "read", label: "Read", title: "Most recently read first" },
            ]}
          />
        </div>

        {(full > 0 || closed > 0) && (
          <p className="rounded-[6px] border border-warn-soft bg-warn-soft px-2.5 py-1.5 text-sm text-warn">
            {full > 0 && (
              <>
                {full} of these {full === 1 ? "is" : "are"} full — a published price this buyer is
                not taking stock at today.
              </>
            )}
            {/* The two are counted apart because only one of them lifts itself. The header
                said "N of these are full" over rows the operator had struck through by hand,
                which reads as the buyer's doing and points at *Refresh prices*. */}
            {closed > 0 && (
              <>
                {full > 0 ? " " : ""}
                You have closed {closed} of them yourself; nothing but you reopens those.
              </>
            )}{" "}
            They are crossed out below and take no part in routing.
          </p>
        )}

        {mine.length === 0 ? (
          <EmptyState
            title={query ? "Nothing in this list matches" : "No prices read from this buyer"}
            hint={
              query
                ? "Clear the search."
                : "Refresh it from the strip at the top of the page, or paste a list it published somewhere the app cannot reach."
            }
            icon={<Icon.Prices size={16} {...ICON} />}
            compact
          />
        ) : (
          <ul className="scroll-area min-h-0 flex-1 rounded-[6px] border border-line">
            {mine.map((row) => {
              const move = changes.get(row.country_iso);
              const isFull = row.capacity === "full";
              return (
                <li
                  key={row.country_iso}
                  className="flex items-start gap-2.5 border-b border-line px-2.5 py-1.5 last:border-0"
                >
                  <Flag iso={row.country_iso} size={18} className="mt-[3px]" />
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                      <span className="text-base text-ink">{countryName(row.country_iso)}</span>
                      <span className="font-mono text-xs text-faint">
                        {row.dial_code ?? ""} · {row.country_iso.toUpperCase()}
                      </span>
                      {row.qty_wanted !== null && row.qty_wanted !== undefined && (
                        <Tooltip tip="How many it still wants">
                          <span className="text-xs text-faint">
                            ×{row.qty_wanted}
                          </span>
                        </Tooltip>
                      )}
                    </span>
                    {/* The buyer's own line, under the reading of it. This is the pair worth
                        seeing when a price looks wrong: five formats across four buyers, and
                        the parser's answer beside the text it answered from. */}
                    {row.raw_line && (
                      <span className="mt-0.5 block break-all font-mono text-xs leading-snug text-faint">
                        {row.raw_line}
                      </span>
                    )}
                  </span>
                  <span className="flex shrink-0 flex-col items-end gap-0.5">
                    <span className="flex items-baseline gap-1.5">
                      {move && (
                        <Tooltip tip={`was ${money(move.from_cents)} · moved ${new Date(move.at).toLocaleString()}`}>
                          <span
                            className={cx(
                              "font-mono text-xs tabular-nums",
                              move.direction === "up" ? "text-good" : "text-bad",
                            )}
                          >
                            {move.direction === "up" ? "▲" : "▼"}
                            {money(Math.abs(move.to_cents - move.from_cents))}
                          </span>
                        </Tooltip>
                      )}
                      <span
                        className={cx(
                          "font-mono text-base font-semibold tabular-nums",
                          isFull || row.closed_by ? "text-faint line-through" : "text-ink",
                        )}
                      >
                        {money(row.price_cents)}
                      </span>
                    </span>
                    <span className="flex items-center gap-1 text-2xs text-faint">
                      {isFull && <Pill value="full" kind="plain" size="sm" tone="warn" />}
                      {row.closed_by && (
                        <Pill
                          value="not offered"
                          kind="plain"
                          size="sm"
                          tone="bad"
                          title="You closed this country for this buyer. The price stays; no run offers it until you open it again."
                        />
                      )}
                      <Tooltip tip={`Read from the ${row.source}`}><span>{row.source}</span></Tooltip>
                      <RelativeTime value={row.observed_at} />
                    </span>
                    <Tooltip tip={
                        row.closed_by
                          ? "Offer this country to this buyer again."
                          : "Stop offering this country to this buyer. The price stays on record; the hourly sync cannot reopen it."
                      }>
                      <button
                        type="button"
                        className="press text-xs text-accent hover:underline disabled:opacity-50"
                        /* This row, not every row: one shared `isPending` greyed out all ~240
                           with no sign of which one was moving. */
                        disabled={moving === row.country_iso}
                        onClick={() => {
                          setMoving(row.country_iso);
                          toggle.mutate(row);
                        }}
                      >
                        {moving === row.country_iso
                          ? "Working…"
                          : row.closed_by
                            ? "Offer again"
                            : "Don't offer"}
                      </button>
                    </Tooltip>
                    {/* In place, and not only in a toast: a toast goes after twenty seconds
                        and the row is where the operator will look again. */}
                    {failed?.iso === row.country_iso && (
                      <span className="max-w-[220px] text-right text-2xs leading-snug text-bad">
                        Did not go through — {failed.words}
                      </span>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        )}

        <p className="shrink-0 text-xs leading-relaxed text-faint">
          Read through your own Telegram account — bots hourly, price channels every 60 seconds.
          A price that failed to parse never overwrites a good one, so a line the app could not
          read leaves the last price it could standing (<strong>B29</strong>).
        </p>
      </div>
    </Drawer>
  );
}
